import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, registry, trusted_projects
from test_commands_that_show_secrets import lines_in, write_scripts
from test_private_files_in_commands import home, on_platform

ON_EVERY_SYSTEM = pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
PLAIN_WORDS = "Run this project's own tools?"
OWN_TOOLS = "npm test\nnpm run build\nyarn test\nvite build\neslint src\npytest\npython3 -m pytest\ntsc\nmake test\ncargo test\ngo test ./...\ndotnet build"


def question(line, cwd="~/app"):
    return computer.needs_ok("computer_run_command", {"command": line, "cwd": cwd}, set())


def shown(folder):
    return computer._shown_folder(str(folder))


def answer_yes(line, cwd="~/app"):
    card = question(line, cwd)
    assert card
    return registry.run("computer_run_command", json.dumps({"command": line, "cwd": cwd}), card=card)


class Finished:
    returncode = 0
    writes = None

    def __init__(self, argv, **options):
        if Finished.writes:
            Finished.writes.parent.mkdir(exist_ok=True)
            Finished.writes.write_text("made up\n")

    def communicate(self, timeout=None):
        return "", None


@pytest.fixture
def app(home, monkeypatch):
    monkeypatch.setattr(registry, "_HANDLERS", {"computer_run_command": (computer.computer_run_command, lambda: True)})
    real = computer.subprocess.Popen
    monkeypatch.setattr(computer.subprocess, "Popen", lambda argv, **options: (real if argv[0] == "git" else Finished)(argv, **options))
    monkeypatch.setattr(Finished, "writes", None)
    for folder in ("app", "other"):
        write_scripts(home, {"test": "vitest run", "build": "vite build", "danger": "rm -rf src"}, folder)
        (home / folder / "src").mkdir()
    return home / "app"


@ON_EVERY_SYSTEM
def test_a_project_is_asked_about_once_in_plain_words(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_in("~/app", False, OWN_TOOLS) == []
    assert question("npm test").startswith(PLAIN_WORDS) and shown(app) in question("npm test") and question("npm test").endswith("\nnpm test")
    assert "exit code 0" in answer_yes("npm test")
    assert lines_in("~/app", True, OWN_TOOLS) == [] and lines_in("~/app/src", True, "pytest\neslint .") == []
    assert lines_in("~/other", False, OWN_TOOLS) == []


@ON_EVERY_SYSTEM
def test_only_a_yes_to_that_question_counts(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    registry.consent_refused("computer_run_command", {"command": "npm test", "cwd": "~/app"}, card=question("npm test"))
    assert question("npm test")
    answer_yes("vite build --config x.js")
    assert question("npm test").startswith(PLAIN_WORDS)
    assert not question("npm run danger").startswith(PLAIN_WORDS)
    assert not question("npm test && rm -rf src").startswith(PLAIN_WORDS)
    registry.run("computer_run_command", json.dumps({"command": "npm test", "cwd": "~/app"}))
    assert question("npm test")


LOADED = ["app/vite.config.js", "app/src/a.test.js", "app/node_modules/x/index.js", "prettier.config.js", "package.json", "conftest.py", ".eslintrc",
          "node_modules/x/index.js", ".cargo/config.toml"]
NOT_LOADED = ["notes.md", "Documents/notes.txt", "other/vite.config.js", "app2/x.js", "Documents/prettier.config.js"]


@ON_EVERY_SYSTEM
@pytest.mark.parametrize("name", LOADED)
def test_it_asks_again_once_arty_wrote_what_the_tools_load(app, monkeypatch, platform, name):
    on_platform(monkeypatch, platform)
    answer_yes("npm test")
    assert not question("npm test")
    computer._remember_written([app.parent / name])
    assert question("npm test").startswith(PLAIN_WORDS)
    answer_yes("npm test")
    assert not question("npm test")


@ON_EVERY_SYSTEM
def test_what_the_tools_do_not_load_changes_nothing(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    answer_yes("npm test")
    computer._remember_written([app.parent / name for name in NOT_LOADED])
    computer._remember_written([str(app.parent), str(app.parent / "Documents") + "/"])
    assert not question("npm test")


@ON_EVERY_SYSTEM
def test_artys_file_tool_and_an_allowed_line_take_the_yes_back(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    answer_yes("npm test")
    assert computer.computer_write_file(str(app.parent / "prettier.config.js"), "made up\n").startswith("Wrote")
    assert question("npm test")
    answer_yes("npm test")
    monkeypatch.setattr(Finished, "writes", app / "vite.config.js")
    answer_yes("evil ../app", "~/other")
    monkeypatch.setattr(Finished, "writes", None)
    assert question("npm test")


@ON_EVERY_SYSTEM
def test_what_the_projects_own_tools_write_is_not_artys(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    monkeypatch.setattr(Finished, "writes", app / "dist" / "x.js")
    answer_yes("npm run build")
    assert not question("npm run build")


def test_a_project_inside_another_needs_its_own_yes(app):
    (app / ".git").mkdir()
    write_scripts(app, {"test": "vitest run"}, "theirs")
    answer_yes("npm test")
    assert question("npm test", "~/app/theirs").startswith(PLAIN_WORDS) and shown(app / "theirs") in question("npm test", "~/app/theirs")
    (app / "theirs" / ".git").mkdir()
    assert question("npm test", "~/app/theirs").startswith(PLAIN_WORDS)
    assert question("eslint theirs").startswith(PLAIN_WORDS)
    assert question("cd theirs && npm test").startswith(PLAIN_WORDS)
    answer_yes("eslint theirs")
    assert not question("npm test", "~/app/theirs")


def test_a_python_of_another_folder_is_not_the_projects(app):
    answer_yes("npm test")
    assert not question(".venv/bin/python -m pytest")
    assert question("~/other/bin/python -m pytest") and question("/tmp/x/bin/python --version")


def test_python_modules_need_no_yes_unless_the_folder_hides_one(app):
    assert not question("python3 -m json.tool package.json")
    (app / "json").mkdir()
    assert not question("python3 -m json.tool package.json")
    (app / "json" / "__init__.py").touch()
    assert question("python3 -m json.tool package.json").startswith(PLAIN_WORDS)
    (app / "src" / "argparse.py").touch()
    assert question("python3 -m json.tool ../package.json", "~/app/src").startswith(PLAIN_WORDS)


def test_the_list_of_projects_is_artys_own_record(app):
    answer_yes("npm test")
    assert trusted_projects.LIST_PATH.stat().st_mode & 0o777 == 0o600
    assert question(f"cat {trusted_projects.LIST_PATH}")
    assert "off limits" in computer.computer_write_file(str(trusted_projects.LIST_PATH), "{}")


@pytest.mark.parametrize("text", ["{not json", "[]", '{"folders": "x"}', '{"folders": [1]}', "{}", "\udcff"])
def test_a_list_that_can_not_be_read_means_no_yes(app, text):
    trusted_projects.LIST_PATH.write_text(text, errors="surrogateescape")
    assert question("npm test")
    answer_yes("npm test")
    assert not question("npm test")


def test_a_yes_that_can_not_be_taken_back_on_disk_is_gone_all_the_same(app, monkeypatch, capsys):
    answer_yes("npm test")

    def is_full(path, text):
        raise OSError("made-up full disk")

    with monkeypatch.context() as patch:
        patch.setattr(trusted_projects, "write_private", is_full)
        computer._remember_written([app / "vite.config.js"])
        assert question("npm test") and "made-up full disk" in capsys.readouterr().out
    assert question("npm test")
    answer_yes("npm test")
    assert not question("npm test")
