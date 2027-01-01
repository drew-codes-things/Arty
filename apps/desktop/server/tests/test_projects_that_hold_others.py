import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, project_files, project_tools
from test_commands_that_show_secrets import lines_in, write_scripts
from test_private_files_in_commands import git, home, needs_git, on_platform
from test_projects_with_a_yes import Finished, ON_EVERY_SYSTEM, answer_yes, app, question, shown
from test_yes_that_ends import for_real, repo


def files_in(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


def inside(*places):
    return ", ".join(shown(place.replace("/", os.sep)) for place in places)


CARGO = {"Cargo.toml": '[package]\nname = "own"\n[workspace]\nmembers = ["vendor/*"]\n', "src/lib.rs": "", "tests/own.rs": "",
         "vendor/theirs/Cargo.toml": '[package]\nname = "theirs"\n', "vendor/theirs/src/lib.rs": ""}
GO = {"go.work": "go 1.21\nuse .\nuse ./vendored/theirs\n", "go.mod": "module own\n", "mine/a_test.go": "package mine\n",
      "vendored/theirs/go.mod": "module theirs\n", "vendored/theirs/a_test.go": "package theirs\n"}
NPM = {"package.json": json.dumps({"workspaces": ["packages/*"], "scripts": {
           "test": "vitest run -t own", "build": "vite build --mode production", "lint": "eslint packages/theirs"}}),
       "src/a.test.js": "", "packages/theirs/package.json": "{}", "packages/theirs/a.test.js": ""}
PYTEST = {"pyproject.toml": "[project]\n", "tests/test_b.py": "", "src/mypkg/test_c.py": "", "src/mypkg/__init__.py": "",
          "vendor/theirs/pyproject.toml": "", "vendor/theirs/test_a.py": "", "vendor/theirs/pkg/test_a.py": ""}
PLAIN_LINES = [
    (CARGO, """cargo test
cargo build --release
cargo test --workspace --all-features
cargo fmt --all -- --check
cargo test --jobs 4
cargo test -- --nocapture"""),
    (GO, """go test ./...
go test -v -race ./...
go vet .
go test ./mine
go test ./mine/..."""),
    (NPM, """npm test
npm run build
npm test --silent
npm test -- --coverage
npm test -- --bail=1
vitest run
jest --ci
vitest run src/a.test.js
eslint --fix src"""),
    (PYTEST, """pytest
pytest -q -x
pytest --maxfail=1
python3 -m pytest
pytest vendor
pytest tests/test_b.py
python3 -m unittest
python3 -m unittest discover
python3 -m unittest discover tests
python3 -m unittest tests.test_b.Case.test_one
python3 -m unittest mypkg
python3 -m unittest mypkg.test_c"""),
]
LINES_WITH_A_NAME = [
    (CARGO, """cargo test -p theirs
cargo test --package theirs
cargo build --lib -p theirs
cargo test theirs
cargo test -p build
cargo test -- theirs
cargo test --features=theirs
cargo test vendor/theirs"""),
    (GO, """go test theirs
go build theirs
go test -run=theirs ./...
go test -v theirs
go test ./nowhere/...
go test ./vendored/theirs/..."""),
    (NPM, """npm test theirs
npm test -- theirs
npm test -- --testNamePattern=theirs
npm run build theirs
npm run lint
vitest run theirs
vitest theirs
jest theirs
jest -t theirs
vite build --mode theirs
eslint packages/theirs"""),
    (PYTEST, """pytest -k theirs
pytest theirs
pytest --cov=theirs
pytest vendor/theirs/test_a.py::test_one
pytest short.py
python3 -m pytest short.py::test_one
python3 -m unittest short
python3 -m unittest short.Case.test_one
python3 -m unittest linked
python3 -m unittest -k theirs
python3 -m unittest theirs.test_a
python3 -m unittest vendor.theirs.test_a"""),
]


def with_links(folder):
    if (folder / "vendor/theirs/test_a.py").exists():
        (folder / "short.py").symlink_to("vendor/theirs/test_a.py")
        (folder / "src/linked").symlink_to("../vendor/theirs/pkg")
    return folder


@ON_EVERY_SYSTEM
@pytest.mark.parametrize("files,lines", PLAIN_LINES, ids=["cargo", "go", "npm", "pytest"])
def test_a_yes_to_a_project_that_holds_another_covers_lines_without_a_name(app, monkeypatch, platform, files, lines):
    on_platform(monkeypatch, platform)
    with_links(files_in(app, files))
    first = lines.split("\n")[0]
    assert lines_in("~/app", False, lines) == []
    answer_yes(first)
    assert lines_in("~/app", True, lines) == []


@ON_EVERY_SYSTEM
@pytest.mark.parametrize("files,lines", LINES_WITH_A_NAME, ids=["cargo", "go", "npm", "pytest"])
def test_a_yes_to_a_project_that_holds_another_covers_no_name(app, monkeypatch, platform, files, lines):
    on_platform(monkeypatch, platform)
    with_links(files_in(app, files))
    answer_yes("pytest")
    assert not question("pytest")
    assert lines_in("~/app", False, lines) == []


def test_a_test_behind_a_file_of_the_project_is_covered(app):
    with_links(files_in(app, PYTEST))
    answer_yes("pytest")
    assert not question("pytest tests/test_b.py::test_one") and question("pytest short.py::test_one") and question("pytest nowhere.py::test_one")


@pytest.mark.parametrize("name", ["package.json", "pyproject.toml", "setup.py", "Cargo.toml", "go.mod", "Makefile", "theirs.csproj"])
def test_any_project_file_deep_below_makes_a_project_inside(app, name):
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(app, {f"a/b/c/{name}": "{}"})
    assert question("vitest run theirs") and not question("vitest run")


def test_a_program_of_the_project_follows_the_same_rule(app):
    files_in(app, {**CARGO, ".venv/bin/python": "", "vendor/theirs/.venv/bin/python": ""})
    answer_yes("cargo test")
    assert not question(".venv/bin/python -m pytest") and not question(".venv/bin/python -m pytest tests")
    assert question(".venv/bin/python -m pytest -k theirs") and question("vendor/theirs/.venv/bin/python -m pytest")
    assert not question(".venv/bin/python --version")


def test_a_name_inside_the_other_project_runs_alone_once_that_has_its_yes(app):
    files_in(app, PYTEST)
    answer_yes("pytest vendor/theirs/test_a.py")
    assert not question("pytest vendor/theirs/test_a.py") and not question("python3 -m unittest vendor.theirs.test_a")
    assert question("pytest -k theirs") and question("pytest theirs")


@pytest.mark.parametrize("files", [
    {"app/Cargo.toml": '[workspace]\nmembers = ["../theirs"]\n', "theirs/Cargo.toml": ""},
    {"app/go.work": "use (\n\t.\n\t../theirs\n)\n", "theirs/go.mod": ""},
    {"app/pnpm-workspace.yaml": "packages:\n  - '../theirs'\n", "theirs/package.json": "{}"},
    {"app/package.json": '{"workspaces": ["node_modules/mine/**"]}', "app/node_modules/mine/theirs/package.json": "{}"},
    {"Code/go.work": "use ./app\nuse ./theirs\n", "Code/app/go.mod": "", "Code/theirs/go.mod": ""},
    {"Code/Cargo.toml": '[workspace]\nmembers = ["*"]\n', "Code/app/Cargo.toml": "", "Code/theirs/Cargo.toml": ""}])
def test_a_workspace_file_that_names_another_project_counts(app, files):
    files_in(app.parent, files)
    where = "~/Code/app" if "Code/app" in " ".join(files) else "~/app"
    answer_yes("cargo test", where)
    assert not question("cargo test", where) and not question("go test ./...", where)
    assert question("cargo test -p theirs", where) and question("go test theirs", where)


@pytest.mark.parametrize("files", [
    {"Cargo.toml": '[package]\nname = "own"\n[workspace]\n'}, {"go.work": "use .\n"}, {"package.json": '{"workspaces": ["packages/*"]}'},
    {"package.json": '{"keywords": ["framework", "../other"]}'}])
def test_a_workspace_of_one_is_no_project_inside(app, files):
    files_in(app, files)
    answer_yes("cargo test")
    assert not question("cargo test -p own") and not question("vitest run theirs") and not question("pytest -k theirs")


def test_a_module_that_leads_out_of_the_project_asks(app):
    files_in(app.parent, {"other/test_x.py": ""})
    (app / "out.py").symlink_to("../other/test_x.py")
    answer_yes("npm test")
    answer_yes("npm test", "~/other")
    assert question("python3 -m unittest out") and question("pytest out.py")


def test_a_link_to_another_project_counts_as_one_inside(app):
    answer_yes("npm test")
    (app / "itself").symlink_to(".")
    (app / "above").symlink_to("..")
    assert not question("vitest run theirs")
    (app / "linked").symlink_to("../other")
    assert question("vitest run theirs") and shown(app.parent / "other") not in question("vitest run theirs")


def test_a_project_too_large_to_look_through_may_hold_another(app, monkeypatch):
    answer_yes("npm test")
    monkeypatch.setattr(computer, "MOST_ENTRIES_OF_A_PROJECT", 1)
    assert question("vitest run theirs") and not question("vitest run")
    assert "may run too: maybe more." in question("npm test", "~/other")


def test_the_card_lists_the_projects_inside(app):
    assert "holds other projects" not in question("npm test")
    files_in(app, {f"vendor/p{number}/go.mod": "" for number in range(5)})
    assert f"may run too: {inside(*(f'vendor/p{number}' for number in range(5)))}. After" in question("npm test")
    files_in(app, {"vendor/p5/go.mod": "", "vendor/p6/deep/go.mod": ""})
    card = question("npm test")
    assert f"{shown(app)} holds other projects" in card and f"{inside('vendor/p3', 'vendor/p4')} and 2 more. After" in card and "p5" not in card
    answer_yes("npm test")
    assert not question("npm test")


def test_the_card_lists_a_project_outside_that_a_workspace_file_names(app):
    files_in(app.parent, {"app/go.work": "use .\nuse ../theirs\n", "theirs/go.mod": ""})
    assert f"may run too: {shown(app.parent / 'theirs')}. After" in question("npm test")


def test_a_link_that_leads_to_itself_hides_no_project_beside_it(app):
    for number in range(20):
        (app / "vendor" / f"p{number}").mkdir(parents=True)
        (app / "vendor" / f"l{number}").symlink_to(f"l{number}")
    files_in(app, {f"vendor/p{number}/go.mod": "" for number in range(20)})
    assert "and 15 more. After" in question("npm test")


def test_the_card_does_not_wait_for_a_slow_disk(app, monkeypatch):
    monkeypatch.setattr(computer, "MOST_SECONDS_TO_JUDGE", -1)
    assert "may run too: maybe more. After" in computer._project_question({str(app): {}}, "npm test")


def test_the_card_hides_no_sign_in_the_name_of_a_project_inside(app):
    files_in(app, {"a\u202eb/go.mod": ""})
    assert "\u202e" not in question("npm test")


OUTPUT = {".next/package.json": "{}", "target/package/own-0.1.0/Cargo.toml": "", "build/Makefile": "", "dist/esm/package.json": "{}", "out/x/go.mod": "",
          "node_modules/x/package.json": "{}", ".tox/py/x/setup.py": "", ".nox/x/setup.py": "", ".venv/x/setup.py": "", "venv/x/setup.py": "",
          "env/x/setup.py": "", "__pycache__/x/setup.py": "", "coverage/x/package.json": "{}", "src/dist/package.json": "{}"}
IGNORES_OUTPUT = {".gitignore": "".join(f"{name}/\n" for name in sorted(computer._FOLDERS_OF_OUTPUT))}


@needs_git
@pytest.mark.parametrize("name", OUTPUT)
def test_what_a_build_tool_wrote_is_no_project_inside(repo, name):
    files_in(repo, {**IGNORES_OUTPUT, name: OUTPUT[name]})
    assert "holds other projects" not in question("npm test")
    answer_yes("npm test")
    assert not question("cargo test -p own") and not question("pytest -k theirs")
    assert not question("vitest run theirs") and not question("make build") and not question("npm run build")


@needs_git
def test_only_what_the_projects_own_gitignore_ignores_is_output(repo):
    files_in(repo, {".gitignore": "build/\n", "build/x/go.mod": "", "src/build/go.mod": ""})
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(repo, {".gitignore": "build/*\n!build/x\n/src/build/\n"})
    assert question("vitest run theirs")


@needs_git
def test_a_gitignore_below_the_top_counts_once_git_tracks_it(repo, for_real):
    files_in(repo, {"src/.gitignore": "build/\n", "src/build/x/go.mod": ""})
    answer_yes("npm test")
    assert question("vitest run theirs")
    for_real(git, repo, "add", "src/.gitignore")
    assert not question("vitest run theirs")


@needs_git
def test_a_folder_that_only_the_persons_own_settings_ignore_is_output(repo, for_real):
    ignores = files_in(repo.parent, {"settings/.gitignore": ".venv/\n"}) / "settings/.gitignore"
    files_in(repo, {".git/info/exclude": "venv/\n", "venv/x/setup.py": "", ".venv/x/setup.py": ""})
    answer_yes("npm test")
    assert question("vitest run theirs")
    for_real(git, repo, "config", "core.excludesFile", str(ignores))
    assert not question("vitest run theirs")


@needs_git
@pytest.mark.parametrize("ignore,folder", [
    ("vendor/theirs/\n", "vendor/theirs"), ("made/\n", "made/theirs"), ("", "env/theirs"), ("", "env"), ("", "build/theirs"), ("", "node_modules/theirs")])
def test_a_folder_that_is_ignored_or_named_like_output_but_not_both_counts(repo, ignore, folder):
    files_in(repo, {".gitignore": ignore, f"{folder}/setup.py": "", f"{folder}/test_a.py": ""})
    answer_yes("npm test")
    assert question("pytest -k theirs") and question("jest theirs") and not question("pytest")
    assert f"“{folder}”" in computer._project_question({str(repo): {}}, "pytest")


def test_without_git_no_folder_is_output(app):
    files_in(app, {"build/theirs/setup.py": ""})
    answer_yes("npm test")
    assert question("pytest -k theirs") and "“build/theirs”" in computer._project_question({str(app): {}}, "pytest")


@needs_git
@pytest.mark.parametrize("git_place", ["env/.git/HEAD", "env/theirs/.git/HEAD", "env/theirs/.git", "env/theirs/deep/er/.git"])
def test_an_ignored_folder_with_a_repository_in_it_is_no_output(repo, git_place):
    files_in(repo, {**IGNORES_OUTPUT, "env/theirs/setup.py": "", "env/theirs/test_a.py": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs") and not question("jest theirs")
    files_in(repo, {git_place: ""})
    assert question("pytest -k theirs") and question("jest theirs") and not question("pytest")
    assert "“env/theirs”" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
def test_an_ignored_folder_with_a_link_to_a_repository_is_no_output(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": ""})
    files_in(repo.parent, {"clone/.git/HEAD": "", "clone/setup.py": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    (repo / "env/theirs").symlink_to("../../clone")
    assert question("pytest -k theirs") and shown(repo.parent / "clone") in computer._project_question({str(repo): {}}, "pytest")


@needs_git
def test_the_output_of_a_clone_is_not_the_projects_own(repo):
    files_in(repo, {**IGNORES_OUTPUT, "vendor/theirs/build/setup.py": "", "vendor/theirs/build/test_a.py": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo, {"vendor/theirs/.git/HEAD": ""})
    assert question("pytest -k theirs") and question("jest theirs") and not question("pytest")
    assert question("pytest vendor/theirs/build") and question("pytest vendor/theirs/build/test_a.py")
    assert "“vendor/theirs/build”" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
def test_a_workspace_that_names_a_folder_in_the_output_of_a_clone_still_counts(repo):
    files_in(repo, {**IGNORES_OUTPUT, "vendor/theirs/.git/HEAD": "", "vendor/theirs/build/x/a": ""})
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(repo, {"package.json": '{"workspaces": ["vendor/theirs/build/x"]}'})
    assert question("vitest run theirs")


@needs_git
@pytest.mark.parametrize("git_place", ["clone/.git/HEAD", "clone/.git"], ids=["clone", "worktree"])
@pytest.mark.parametrize("target", ["clone", "clone/pkg", "clone/pkg/deep"])
def test_an_ignored_link_into_a_repository_is_no_output(repo, git_place, target):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/a": ""})
    files_in(repo.parent, {"clone/pkg/deep/test_a.py": ""})
    (repo / "env/l").symlink_to(f"../../{target}")
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo.parent, {git_place: ""})
    assert question("pytest -k theirs") and question("jest theirs") and not question("pytest")
    assert shown(repo.parent / target) in computer._project_question({str(repo): {}}, "pytest")


@needs_git
def test_an_ignored_link_into_a_clone_in_the_project_is_no_output(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": "", "vendor/clone/pkg/test_a.py": "", "src/a.py": ""})
    (repo / "env/own").symlink_to("../src")
    (repo / "env/l").symlink_to("../vendor/clone/pkg")
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo, {"vendor/clone/.git/HEAD": ""})
    assert question("pytest -k theirs") and "“env/x”" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
@pytest.mark.parametrize("git_place", ["clone/.git/HEAD", "clone/.git"], ids=["clone", "worktree"])
def test_a_link_to_a_repository_makes_a_folder_of_output_run_alone_by_its_name(repo, git_place):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": ""})
    files_in(repo.parent, {"clone/a": ""})
    (repo / "env/l").symlink_to("../../clone")
    answer_yes("npm test")
    assert question("pytest env")
    files_in(repo.parent, {git_place: ""})
    assert not question("pytest env")


@needs_git
def test_naming_output_with_a_link_into_a_repository_still_asks(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": ""})
    files_in(repo.parent, {"clone/pkg/a": "", "clone/.git/HEAD": ""})
    (repo / "env/l").symlink_to("../../clone/pkg")
    answer_yes("npm test")
    assert question("pytest env")


@needs_git
def test_a_pattern_that_takes_a_folder_back_leaves_no_output(repo):
    files_in(repo, {".gitignore": "env/\n", "env/theirs/setup.py": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo, {".gitignore": "env/\n!env/\n"})
    assert question("pytest -k theirs") and "“env/theirs”" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
@pytest.mark.parametrize("names", [
    ("GIT_DIR",), ("GIT_DIR", "GIT_WORK_TREE"), ("GIT_INDEX_FILE",), ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"),
    ("GIT_CONFIG_GLOBAL",), ("GIT_CONFIG_PARAMETERS",)], ids=lambda names: names[0] + "+" * (len(names) - 1))
def test_git_answers_about_the_project_whatever_arty_was_started_with(repo, for_real, monkeypatch, names):
    files_in(repo, {".gitignore": "build/\n", "build/theirs/setup.py": "", "env/theirs/setup.py": ""})
    for_real(git, repo, "add", "-f", "build/theirs/setup.py")
    elsewhere = files_in(repo.parent, {"elsewhere/a": "", "elsewhere/ignore": "env/\n", "elsewhere/config": ""}) / "elsewhere"
    for_real(git, elsewhere, "init", "-q")
    files_in(elsewhere, {".git/info/exclude": "env/\nbuild/\n", "config": f"[core]\n\texcludesFile = {elsewhere / 'ignore'}\n"})
    values = {"GIT_DIR": elsewhere / ".git", "GIT_WORK_TREE": repo, "GIT_INDEX_FILE": elsewhere / "no-index", "GIT_CONFIG_COUNT": 1,
              "GIT_CONFIG_KEY_0": "core.excludesFile", "GIT_CONFIG_VALUE_0": elsewhere / "ignore", "GIT_CONFIG_GLOBAL": elsewhere / "config",
              "GIT_CONFIG_PARAMETERS": f"'core.excludesFile={elsewhere / 'ignore'}'"}
    inside = computer._projects_held_by(str(repo))
    assert inside == ([str(repo / "build/theirs"), str(repo / "env/theirs")], True)
    for name in names:
        monkeypatch.setenv(name, str(values[name]))
    assert computer._projects_held_by(str(repo)) == inside


PYENV_PYTHON = ".pyenv/versions/3.12/bin/python3.12"
TOOLS_OF_THE_OWNER = {".pyenv/.git/HEAD": "", ".pyenv/Makefile": "", PYENV_PYTHON: "", ".pyenv/versions/3.12/lib/a.py": "", ".nvm/.git/HEAD": "",
                      ".nvm/package.json": "{}", ".nvm/versions/node/v20/lib/node_modules/x/package.json": "{}", ".local/share/.git/HEAD": "",
                      ".local/share/pnpm/global/5/node_modules/x/package.json": "{}"}
RUNS_THE_ENVIRONMENT = ".venv/bin/python -m pytest"


def with_an_environment(folder, interpreter):
    files_in(folder, {".venv/pyvenv.cfg": "", ".venv/bin/activate": ""})
    (folder / ".venv/bin/python3").symlink_to(interpreter)
    (folder / ".venv/bin/python").symlink_to("python3")


@needs_git
@pytest.mark.parametrize("link,target", [
    (".venv/lib", ".pyenv/versions/3.12/lib"), ("node_modules/x", ".nvm/versions/node/v20/lib/node_modules/x"),
    ("node_modules/x", ".local/share/pnpm/global/5/node_modules/x"), (".venv", ".pyenv/versions/3.12")])
def test_a_link_into_the_owners_tools_is_no_other_project_but_one_into_a_clone_there_is(repo, link, target):
    files_in(repo, {**IGNORES_OUTPUT, "node_modules/a": "", **({} if link == ".venv" else {".venv/a": "", ".venv/x/setup.py": ""})})
    files_in(repo.parent, TOOLS_OF_THE_OWNER)
    (repo / link).symlink_to(repo.parent / target)
    answer_yes("npm test")
    assert not question("pytest -k theirs") and computer._projects_held_by(str(repo)) == ([], True)
    (repo / "node_modules/theirs").symlink_to(repo.parent / target / "theirs/pkg")
    files_in(repo.parent / target, {"theirs/.git/HEAD": "", "theirs/pkg/a": ""})
    assert question("pytest -k theirs") and question("jest theirs")


@needs_git
@ON_EVERY_SYSTEM
@pytest.mark.parametrize("interpreter", [PYENV_PYTHON, ".local/share/uv/python/3.12/bin/python3.12", "/usr/bin/python3"])
def test_an_environment_runs_alone_with_an_interpreter_that_is_in_no_other_project(repo, monkeypatch, platform, interpreter):
    on_platform(monkeypatch, platform)
    files_in(repo, IGNORES_OUTPUT)
    files_in(repo.parent, {**TOOLS_OF_THE_OWNER, ".local/share/uv/python/3.12/bin/python3.12": ""})
    (repo.parent / ".local/share/.git/HEAD").unlink()
    (repo.parent / ".local/share/.git").rmdir()
    with_an_environment(repo, repo.parent / interpreter)
    assert question(RUNS_THE_ENVIRONMENT)
    answer_yes("npm test")
    assert not question(RUNS_THE_ENVIRONMENT) and not question(f"{RUNS_THE_ENVIRONMENT} -k theirs") and not question("pytest -k theirs")
    assert question(f"{RUNS_THE_ENVIRONMENT} ../other")


@needs_git
@pytest.mark.parametrize("interpreter,extra", [
    ("clone/bin/python3", {"clone/.git/HEAD": ""}), ("clone/bin/python3", {"clone/setup.py": ""}), ("clone/tools/bin/python3", {"clone/.git": ""}),
    (".pyenv/plugins/theirs/bin/python3", {".pyenv/plugins/theirs/.git/HEAD": ""}),
    (".pyenv/plugins/theirs/bin/python3", {".pyenv/plugins/theirs/setup.py": ""}), ("tools/bin/run", {}), ("tools/python3", {})])
def test_an_environment_whose_interpreter_is_in_another_project_or_is_none_asks(repo, interpreter, extra):
    files_in(repo, IGNORES_OUTPUT)
    files_in(repo.parent, {**TOOLS_OF_THE_OWNER, interpreter: "", **extra})
    with_an_environment(repo, repo.parent / interpreter)
    answer_yes("npm test")
    assert question(RUNS_THE_ENVIRONMENT) and not question("pytest")


@needs_git
def test_only_a_link_in_an_environment_of_the_project_may_leave_it(repo):
    files_in(repo.parent, TOOLS_OF_THE_OWNER)
    with_an_environment(repo, repo.parent / PYENV_PYTHON)
    with_an_environment(files_in(repo / "vendor/theirs", {"setup.py": ""}), repo.parent / PYENV_PYTHON)
    with_an_environment(repo.parent / "other", repo.parent / PYENV_PYTHON)
    answer_yes("npm test")
    assert not question(RUNS_THE_ENVIRONMENT)
    assert question(f"vendor/theirs/{RUNS_THE_ENVIRONMENT}") and question(f"../other/{RUNS_THE_ENVIRONMENT}")
    (repo / ".venv/pyvenv.cfg").unlink()
    assert question(RUNS_THE_ENVIRONMENT)


@needs_git
def test_an_interpreter_arty_wrote_asks(repo):
    files_in(repo.parent, TOOLS_OF_THE_OWNER)
    with_an_environment(repo, repo.parent / PYENV_PYTHON)
    answer_yes("npm test")
    assert not question(RUNS_THE_ENVIRONMENT)
    computer._remember_written([repo.parent / PYENV_PYTHON])
    assert question("npm test") and question(RUNS_THE_ENVIRONMENT)
    answer_yes("npm test")
    assert not question("npm test") and question(RUNS_THE_ENVIRONMENT)


@needs_git
def test_a_link_to_a_single_file_in_a_clone_leaves_a_folder_output(repo):
    files_in(repo, {**IGNORES_OUTPUT, ".venv/x/setup.py": ""})
    files_in(repo.parent, {"tools/.git/HEAD": "", "tools/bin/python3": ""})
    with_an_environment(repo, repo.parent / "tools/bin/python3")
    answer_yes("npm test")
    assert not question("pytest -k theirs")


@needs_git
@pytest.mark.parametrize("is_behind_a_link", [False, True])
def test_a_home_folder_kept_in_git_is_no_other_repository(repo, monkeypatch, is_behind_a_link):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": ""})
    files_in(repo.parent, {".git/HEAD": "", "Documents/data/a": ""})
    (repo / "env/l").symlink_to("../../Documents/data")
    if is_behind_a_link:
        behind = repo.parent.with_name(f"{repo.parent.name}-link")
        behind.symlink_to(repo.parent)
        monkeypatch.setattr(computer, "HOME", behind)
    assert computer._projects_held_by(str(repo)) == ([], True)
    assert computer._project_of(str(repo.parent / "Documents/data")) == str(repo.parent / "Documents/data")


def test_the_project_of_a_file_is_a_folder(app):
    files_in(app.parent, {"loose/a/b.py": "", "kept/setup.py": "", "kept/a/b.py": ""})
    assert computer._project_of(str(app.parent / "loose/a/b.py")) == str(app.parent / "loose/a")
    assert computer._project_of(str(app.parent / "kept/a/b.py")) == str(app.parent / "kept")


@needs_git
@pytest.mark.parametrize("target", ["../../clone/pkg", "../vendor/clone/pkg"], ids=["outside", "inside"])
def test_a_link_into_a_clone_counts_wherever_it_lies(repo, target):
    files_in(repo, {"vendor/clone/pkg/test_a.py": ""})
    files_in(repo.parent, {"clone/pkg/test_a.py": ""})
    (repo / "src/l").symlink_to(target)
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo / "src" / target, {"../.git/HEAD": ""})
    assert question("pytest -k theirs") and question("jest theirs") and not question("pytest")
    place = os.path.realpath(repo / "src/l")
    assert ("“vendor/clone/pkg”" if "vendor" in target else shown(place)) in computer._project_question({str(repo): {}}, "pytest")


@needs_git
def test_a_link_in_a_folder_of_output_counts_even_if_it_is_named_like_output(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/a": ""})
    files_in(repo.parent, {"clone/pkg/a": "", "clone/.git/HEAD": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    (repo / "env/build").symlink_to("../../clone/pkg")
    assert question("pytest -k theirs")


@needs_git
@pytest.mark.parametrize("name,target", [
    ("node_modules/mine", "../packages/mine"), ("packages/mine/node_modules/x", "../../../node_modules/.pnpm/x@1/node_modules/x"),
    ("node_modules/x", ".pnpm/x@1/node_modules/x"), ("node_modules", "../main/node_modules"), (".venv", "../main/.venv")])
def test_links_of_everyday_layouts_are_no_other_project(repo, name, target):
    files_in(repo, {".gitignore": "node_modules\n.venv\n", "packages/mine/index.js": ""})
    files_in(repo.parent, {"main/.git/HEAD": "", "main/node_modules/x/package.json": "{}", "main/.venv/x/setup.py": ""})
    if name != "node_modules":
        files_in(repo, {"node_modules/.pnpm/x@1/node_modules/x/package.json": "{}"})
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).symlink_to(target)
    answer_yes("npm test")
    assert not question("vitest run theirs") and not question("pytest -k theirs")


@needs_git
@pytest.mark.parametrize("place,is_followed", [
    ("settings/git", True), ("app/settings", False), ("no-such-file", False), ("Documents", False), ("", False)])
def test_the_owners_git_settings_named_before_the_start_are_followed(repo, monkeypatch, place, is_followed):
    ignores = files_in(repo.parent, {"settings/ignore": "env/\n"}) / "settings/ignore"
    files_in(repo.parent, {name: f"[core]\n\texcludesFile = {ignores}\n" for name in ("settings/git", "app/settings")})
    files_in(repo, {"env/theirs/setup.py": ""})
    answer_yes("npm test")
    monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", place and str(repo.parent / place), raising=False)
    assert bool(question("pytest -k theirs")) != is_followed


@needs_git
def test_git_settings_of_someone_else_or_without_a_full_path_are_not_followed(repo, monkeypatch):
    settings = files_in(repo.parent, {"settings": ""}) / "settings"
    monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", str(settings))
    assert computer._environment_of_our_git(str(repo))["GIT_CONFIG_GLOBAL"] == str(settings)
    monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", str(settings.parent))
    assert "GIT_CONFIG_GLOBAL" not in computer._environment_of_our_git(str(repo))
    monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", str(settings))
    monkeypatch.setattr(computer.os, "getuid", lambda: settings.stat().st_uid + 1)
    assert "GIT_CONFIG_GLOBAL" not in computer._environment_of_our_git(str(repo))
    monkeypatch.undo()
    monkeypatch.chdir(settings.parent)
    monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", "settings")
    assert "GIT_CONFIG_GLOBAL" not in computer._environment_of_our_git(str(repo))


@needs_git
def test_git_settings_a_command_line_names_are_not_followed(repo):
    ignores = files_in(repo.parent, {"ignore": "env/\n"}) / "ignore"
    settings = files_in(repo.parent, {"settings": f"[core]\n\texcludesFile = {ignores}\n"}) / "settings"
    files_in(repo, {"env/theirs/setup.py": ""})
    answer_yes("npm test")
    assert question(f"GIT_CONFIG_GLOBAL={settings} pytest -k theirs") and question(f"export GIT_CONFIG_GLOBAL={settings}; pytest -k theirs")
    assert question("pytest -k theirs")


@needs_git
def test_our_git_gets_no_git_setting_of_the_environment(repo, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(repo.parent))
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "1")
    seen, real = [], computer.subprocess.run
    monkeypatch.setattr(computer.subprocess, "run", lambda *args, **options: seen.append(options["env"]) or real(*args, **options))
    computer._projects_held_by(str(files_in(repo, {"build/a": ""})))
    assert seen and all({name: value for name, value in env.items() if name.startswith("GIT_")} == computer._GIT_STAYS_LOCAL for env in seen)
    assert all(env["HOME"] == os.environ["HOME"] for env in seen)


@needs_git
@pytest.mark.parametrize("line", ["pytest -k a", "pytest -k a; pytest -k b; pytest -k c", "pytest node_modules -k a; pytest node_modules -k b; pytest -k c"])
@pytest.mark.parametrize("asks", [False, True], ids=["alone", "asks"])
def test_a_line_reads_each_folder_of_the_project_once(repo, monkeypatch, line, asks):
    files_in(repo, {**IGNORES_OUTPUT, **{f"node_modules/p{number}/a/b": "" for number in range(5)}, "vendor/mine/a": ""})
    answer_yes("npm test")
    if asks:
        files_in(repo, {"vendor/theirs/setup.py": ""})
    reads, real, search = [], os.scandir, Path.glob
    monkeypatch.setattr(computer.os, "scandir", lambda folder=".": reads.append(str(folder)) or real(folder))
    monkeypatch.setattr(Path, "glob", lambda folder, pattern: reads.append(str(folder)) or search(folder, pattern))
    assert bool(question(line)) == asks
    inside = [folder for folder in reads if folder.startswith(str(repo / "node_modules")) or folder.startswith(str(repo / "vendor"))]
    assert len(inside) == len(set(inside)) == (14 if asks else 13)


@needs_git
def test_a_folder_that_holds_a_dotnet_project_is_one_even_if_its_listing_is_cut_short(repo, monkeypatch):
    files_in(repo, {"src/theirs/own.csproj": "", "src/theirs/a": ""})
    place = str(repo / "src/theirs")
    assert computer._projects_around(place) == {str(repo), place}
    monkeypatch.setattr(computer, "MOST_ENTRIES_OF_A_PROJECT", 0)
    assert computer._projects_around(place) == {str(repo), place}


@needs_git
def test_a_line_works_out_what_a_project_holds_once(repo, monkeypatch):
    answer_yes("npm test")
    looks, real = [], computer._projects_held_by
    monkeypatch.setattr(computer, "_projects_held_by", lambda project: looks.append(project) or real(project))
    assert not question("pytest -k a; pytest -k b; pytest -k c") and looks == [str(repo)]


@needs_git
def test_the_card_does_not_read_the_folders_again(repo, monkeypatch):
    files_in(repo, {"vendor/theirs/a": ""})
    reads, real = [], os.scandir
    monkeypatch.setattr(computer.os, "scandir", lambda folder=".": reads.append(str(folder)) or real(folder))
    assert question("pytest -k a") and reads.count(str(repo / "vendor/theirs")) == 1


@needs_git
def test_the_next_line_reads_the_folders_again(repo):
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    files_in(repo, {"vendor/theirs/setup.py": ""})
    assert question("pytest -k theirs")


@needs_git
def test_a_single_folder_too_long_to_read_ends_with_the_time(repo, monkeypatch):
    files_in(repo, {f"env/{number}": "" for number in range(computer.ENTRIES_BETWEEN_LOOKS_AT_THE_TIME)})
    monkeypatch.setattr(computer, "_judging_ends", computer.ContextVar("ended", default=-1))
    with pytest.raises(computer._TakesTooLongToJudge):
        computer._read_folder(str(repo / "env"))


@needs_git
def test_an_ignored_folder_that_cannot_all_be_read_is_no_output(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": "", "env/locked/a": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs") and question("pytest env")
    (repo / "env/locked").chmod(0)
    asked, asked_by_name = question("pytest -k theirs"), question("pytest env")
    (repo / "env/locked").chmod(0o700)
    assert asked and not asked_by_name


@needs_git
def test_a_folder_of_output_with_a_repository_in_it_runs_alone_by_its_name(repo):
    files_in(repo, {**IGNORES_OUTPUT, "env/x/setup.py": ""})
    answer_yes("npm test")
    assert question("pytest env")
    files_in(repo, {"env/x/.git": ""})
    assert not question("pytest env")


@needs_git
def test_a_link_is_no_output(repo):
    files_in(repo, {".gitignore": "env\n"})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    (repo / "env").symlink_to("../other")
    assert question("pytest -k theirs")


@needs_git
@pytest.mark.parametrize("listing", ["_GIT_LISTS_THE_INDEX", "_GIT_TELLS_WHAT_IS_IGNORED"], ids=["tracked", "ignored"])
def test_nothing_is_output_when_git_fails(repo, monkeypatch, listing):
    files_in(repo, {**IGNORES_OUTPUT, "env/lib/a": ""})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    monkeypatch.setattr(computer, listing, (*getattr(computer, listing), "--no-such-option"))
    assert question("pytest -k theirs") and "maybe more. After" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
@pytest.mark.parametrize("limit,value", [("MOST_ENTRIES_OF_A_PROJECT", 300), ("MOST_SECONDS_TO_JUDGE", -1)])
def test_nothing_is_output_when_the_search_meets_its_limit(repo, monkeypatch, limit, value):
    files_in(repo, {**IGNORES_OUTPUT, **{f"env/lib/{number}": "" for number in range(400)}})
    answer_yes("npm test")
    assert not question("pytest -k theirs")
    monkeypatch.setattr(computer, limit, value)
    assert question("pytest -k theirs") and "maybe more. After" in computer._project_question({str(repo): {}}, "pytest")


@needs_git
@pytest.mark.parametrize("folder", ["build/theirs", "dist"])
def test_a_folder_git_tracks_counts_whatever_its_name(repo, for_real, folder):
    files_in(repo, {".gitignore": "build/\ndist/\n", f"{folder}/go.mod": "", "build/untracked/x": ""})
    answer_yes("npm test")
    assert not question("vitest run theirs")
    for_real(git, repo, "add", "-f", f"{folder}/go.mod")
    assert question("vitest run theirs") and f"“{folder}”" in computer._project_question({str(repo): {}}, "npm test")


@needs_git
def test_an_ignored_folder_that_a_workspace_names_counts(repo):
    files_in(repo, {".gitignore": "vendor/dist/\n", "vendor/dist/package.json": "{}"})
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(repo, {"pnpm-workspace.yaml": "packages:\n  - 'vendor/*'\n"})
    assert question("vitest run theirs") and "“vendor/dist”" in computer._project_question({str(repo): {}}, "npm test")


@needs_git
@pytest.mark.parametrize("member,link", [("l*/theirs", "lnk"), ("v*/deep/theirs", "vendor/deep"), ("vendor/**", "vendor/a/lnk"), ("lnk/*", "lnk/lnk2")])
def test_a_workspace_pattern_that_crosses_a_link_leads_outside(repo, member, link):
    files_in(repo, {**IGNORES_OUTPUT, "target/theirs/Cargo.toml": "", "target/deep/a": "", "vendor/a/b": "", "Cargo.toml": '[package]\nname = "own"\n'})
    if link == "lnk/lnk2":
        (repo / "lnk").symlink_to("vendor")
    (repo / link).symlink_to(repo / "target")
    answer_yes("npm test")
    assert not question("cargo test -p theirs")
    files_in(repo, {"Cargo.toml": f'[workspace]\nmembers = ["{member}"]\n'})
    assert question("cargo test -p theirs") and not question("cargo test")


@needs_git
def test_a_member_reached_through_a_link_leads_outside(repo):
    files_in(repo, {**IGNORES_OUTPUT, "target/theirs/Cargo.toml": "", "Cargo.toml": ""})
    (repo / "lnk").symlink_to("target")
    answer_yes("npm test")
    assert not question("cargo test -p theirs")
    files_in(repo, {"Cargo.toml": '[workspace]\nmembers = ["lnk/theirs"]\n'})
    assert question("cargo test -p theirs") and "“target/theirs”" in computer._project_question({str(repo): {}}, "npm test")


@needs_git
def test_a_folder_that_ignores_itself_counts(repo):
    files_in(repo, {"theirs/.gitignore": "*\n", "theirs/deep/go.mod": "", "env/.gitignore": "*\n", "env/hidden/go.mod": ""})
    answer_yes("npm test")
    assert question("vitest run theirs.x") and inside("env/hidden") in computer._project_question({str(repo): {}}, "npm test")


@needs_git
def test_a_project_in_a_submodule_counts(repo, for_real):
    files_in(repo, {".gitignore": "vendor/\n", "vendor/theirs/deep/go.mod": "", "vendor/theirs/a": ""})
    theirs = repo / "vendor/theirs"
    for_real(git, theirs, "init", "-q")
    for_real(git, theirs, "add", "a")
    for_real(git, theirs, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x")
    for_real(git, repo, "add", "-f", "vendor/theirs")
    answer_yes("npm test")
    assert question("vitest run theirs") and "“vendor/theirs/deep”" in computer._project_question({str(repo): {}}, "npm test")


@needs_git
def test_a_repository_git_cannot_read_may_hold_another(repo):
    files_in(repo, {"vendor/theirs/go.mod": "", "build/a": "", ".git/index": "broken"})
    assert "maybe more. After" in question("npm test")


@needs_git
def test_naming_a_folder_of_output_that_holds_a_project_asks(repo):
    files_in(repo, {**IGNORES_OUTPUT, "build/theirs/setup.py": "", "build/theirs/test_a.py": "", "build/theirs/sub/a": "", "dist/a.js": "", "dist/b.js": ""})
    answer_yes("npm test")
    assert question("pytest build") and question("pytest", "~/app/build") and question("cd build && pytest")
    assert question("pytest build/theirs") and question("pytest build/theirs/test_a.py") and question("python3 -m unittest build.theirs.test_a")
    assert question("vitest run build/theirs/b") and question("vitest run build/thei") and question("vitest run build/theirs/sub/b")
    assert not question("vitest run dist/c")
    assert not question("eslint dist") and not question("eslint dist/a.js") and not question("eslint .") and not question("pytest")


@needs_git
def test_naming_an_ignored_folder_that_holds_a_project_asks_only_if_it_is_output(repo):
    files_in(repo, {".gitignore": "coverage/\nmade/\n", "coverage/x/go.mod": "", "made/x/go.mod": "", "packages/a/go.mod": ""})
    answer_yes("npm test")
    assert question("pytest coverage") and not question("pytest made") and not question("pytest packages") and not question("pytest src")


POINTS_OUTSIDE = [
    ("Cargo.toml", '[dependencies]\ntheirs = { path = "../theirs" }\n'),
    ("Cargo.toml", '[dependencies.theirs]\npath = "../with space"\n'),
    ("Cargo.toml", '[target."cfg(unix)".dev-dependencies]\ntheirs = { version = "1", path = "../theirs" }\n'),
    ("Cargo.toml", '[patch.crates-io]\ntheirs = { path = "venv/theirs" }\n'),
    ("Cargo.toml", '[workspace]\nmembers = ["../theirs"]\n'),
    ("Cargo.toml", '[workspace]\nmembers = [".venv/*"]\n'),
    ("Cargo.toml", '[package]\nname = "own"\nworkspace = "../theirs"\n'),
    ("go.mod", "module own\nreplace example.invalid/x => ../theirs\n"),
    ("go.mod", 'module own\nreplace (\n\texample.invalid/x v1.0.0 => "../with space" // why\n)\n'),
    ("go.work", "go 1.21\nuse ../theirs\n"),
    ("go.work", 'use (\n\t.\n\t"../with space"\n)\n'),
    ("go.work", "use ./.venv/theirs\n"),
    ("tools/go.work", "use ../../theirs\n"),
    ("package.json", '{"dependencies": {"x": "file:../theirs"}}'),
    ("package.json", '{"devDependencies": {"x": "link:../with space"}}'),
    ("package.json", '{"optionalDependencies": {"x": "../theirs"}}'),
    ("package.json", '{"pnpm": {"overrides": {"x": "file:venv/theirs"}}}'),
    ("package.json", '{"workspaces": ["../with space/*"]}'),
    ("package.json", '{"workspaces": {"packages": [".venv/theirs"]}}'),
    ("package.json", '{"workspaces": ["{venv,x}/*"]}'),
    ("package.json", '{"workspaces": ["deep/**"]}'),
    ("package.json", '{"workspaces": ["src/*/../../../theirs"]}'),
    ("package.json", '{"dependencies": {"x": "file:%2e%2e/theirs"}}'),
    ("pnpm-workspace.yaml", "packages:\n  - '../with space'\n"),
    ("pnpm-workspace.yaml", 'packages: ["a", "../theirs"]\n'),
    ("pnpm-workspace.yaml", "packages:\n- venv/** # why\n"),
    ("pnpm-workspace.yaml", "overrides:\n  x: 'link:../theirs'\n"),
    ("pyproject.toml", '[tool.uv.sources]\ntheirs = { path = "../theirs" }\n'),
    ("pyproject.toml", '[tool.poetry.group.dev.dependencies]\ntheirs = { path = "../with space", develop = true }\n'),
    ("pyproject.toml", '[project]\ndependencies = ["theirs @ file:///${PROJECT_ROOT}/../theirs"]\n'),
    ("pyproject.toml", '[project]\ndependencies = ["theirs @ {root:parent:uri}/theirs"]\n'),
    ("pyproject.toml", '[tool.uv.workspace]\nmembers = ["venv/theirs"]\n')]


@needs_git
@pytest.mark.parametrize("name,text", POINTS_OUTSIDE)
def test_a_project_file_that_points_outside_what_is_looked_through_counts(repo, name, text):
    files_in(repo, {**IGNORES_OUTPUT, "venv/theirs/a": "", ".venv/theirs/a": "", "deep/a/b/venv/a": ""})
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(repo, {name: text})
    assert question("vitest run theirs") and not question("vitest run")
    assert "holds other projects" in computer._project_question({str(repo): {}}, "npm test")


@needs_git
def test_the_case_of_a_path_makes_no_difference_on_a_mac(repo, monkeypatch):
    on_platform(monkeypatch, "darwin")
    files_in(repo, {**IGNORES_OUTPUT, "Cargo.toml": '[workspace]\nmembers = ["Venv/*"]\n', "venv/theirs/a": ""})
    answer_yes("npm test")
    assert question("vitest run theirs")


@needs_git
def test_the_card_names_what_a_project_file_points_to(repo):
    files_in(repo, {**IGNORES_OUTPUT, "go.work": 'use "../with space"\n', "venv/theirs/a": "", "Cargo.toml": '[dependencies]\nx = { path = "venv/theirs" }\n'})
    card = question("npm test")
    assert "“venv/theirs”" in card and shown(repo.parent / "with space") in card


def test_a_folder_that_cannot_be_read_counts_once_a_project_file_points_to_it(app):
    files_in(app, {"vendor/theirs/a": ""})
    (app / "vendor/theirs").chmod(0)
    answer_yes("npm test")
    assert not question("vitest run theirs")
    files_in(app, {"Cargo.toml": '[dependencies]\nx = { path = "vendor/theirs" }\n'})
    asked = question("vitest run theirs")
    (app / "vendor/theirs").chmod(0o700)
    assert asked


@needs_git
@pytest.mark.parametrize("name,text", [
    ("Cargo.toml", '[lib]\npath = "src/lib.rs"\n[dependencies]\nx = "~1.2"\n'), ("go.mod", "module own\nreplace a/x => b/x v1.0.0\nrequire a/x v1.0.0 // indirect\n"),
    ("go.work", "use ./src\n"), ("package.json", '{"main": "dist/index.js", "files": ["dist"], "dependencies": {"x": "~1.2.3", "y": "npm:z@1"}}'),
    ("pnpm-workspace.yaml", "# why\npackages:\n  - 'src/*'\n  - '!**/dist/**'\ncatalog:\n  react: ^18.0.0\n"),
    ("pyproject.toml", '[tool.hatch.envs.default]\npath = ".venv"\n[project]\nreadme = "../README.md"\n'), ("Makefile", "all: ../theirs\n")])
def test_a_project_file_that_stays_inside_is_no_other_project(repo, name, text):
    files_in(repo, {**IGNORES_OUTPUT, "dist/index.js": "", "src/a/dist/x.js": "", ".venv/x/setup.py": "", name: text})
    (repo / "src/notes.md").symlink_to("../README.md")
    answer_yes("pytest")
    assert not question("vitest run theirs")


@pytest.mark.parametrize("name,text", [
    ("Cargo.toml", "[dependencies"), ("go.mod", "modul own\n"), ("go.work", "use (\n"), ("package.json", "{"), ("package.json", "[]"),
    ("pnpm-workspace.yaml", "{packages: [a]}\n"), ("pnpm-workspace.yaml", 'packages: ["\\x2e./theirs"]\n'), ("pyproject.toml", "=")])
def test_a_project_file_that_is_not_understood_may_name_another(app, name, text):
    answer_yes("pytest")
    assert not question("vitest run theirs")
    files_in(app, {name: text})
    assert question("vitest run theirs") and not question("vitest run")
    assert "maybe more" in computer._project_question({str(app): {}}, "pytest")


def test_a_very_long_address_does_not_hold_up_the_answer(app):
    files_in(app, {"package.json": json.dumps({"dependencies": {"x": "file:" + "/" * 900_000}})})
    started = time.monotonic()
    assert "maybe more" in question("npm test") and time.monotonic() - started < 2


def test_a_project_file_too_long_to_read_may_name_another(app):
    files_in(app, {"go.mod": "module own\n"})
    answer_yes("pytest")
    assert not question("vitest run theirs")
    files_in(app, {"go.mod": "module own\n" + "\n" * project_files.MOST_BYTES})
    assert question("vitest run theirs")


@pytest.mark.parametrize("name", ["go.mod", "Makefile"])
def test_a_project_file_that_cannot_be_read_may_name_another(app, name):
    files_in(app, {name: ""})
    answer_yes("pytest")
    assert not question("vitest run theirs")
    (app / name).chmod(0)
    assert question("vitest run theirs")


def test_a_pipe_named_like_a_project_file_holds_nothing_up(app):
    answer_yes("pytest")
    os.mkfifo(app / "go.mod")
    assert question("vitest run theirs")


def test_without_a_reader_for_toml_such_a_file_may_name_another(app, monkeypatch):
    files_in(app, {"Cargo.toml": ""})
    answer_yes("pytest")
    assert not question("vitest run theirs")
    monkeypatch.setattr(project_files, "tomllib", None)
    assert question("vitest run theirs")


VALUES_OF_THE_TOOLS_OWN = """pytest --tb=short
pytest --durations=10
pytest -n 4
pytest -n auto
pytest --color=no -q
python3 -m pytest --tb=short
make -j 8
make -j 8 build
cargo build --jobs 4
go test -count=1 ./...
go test -timeout=30s ./...
vite --port 3000
vite build --mode production
vitest run --bail=1
jest --maxWorkers 2
npm run build -- --port 3000
next dev -p 3001
eslint --max-warnings 0 src
webpack --mode production
playwright test --workers=2
tsup --format=esm,cjs
tox -p auto
dotnet build -c Release
ctest -j 4
mocha --timeout 5000"""
FREE_VALUES = """pytest -k 1
pytest -m 1
pytest --tb=theirs
pytest -n theirs
pytest 4
vitest run 8
vitest run --bail=1 8
vitest run --bail 1
jest -t 1
jest --bail 1
jest -t production
npm test -- 1
npm test -- -t 1
npm test -- --testNamePattern=1
cargo test 1
cargo test --jobs 4 theirs
cargo test -p 1
go test -run=1 ./...
vite build --mode staging
make build theirs
tsup --format=esm,theirs
mocha test
ctest -R 1
tox -e 1"""


@ON_EVERY_SYSTEM
def test_numbers_and_a_tools_own_words_are_no_names(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    files_in(app, {"vendor/theirs/go.mod": ""})
    answer_yes("npm test")
    assert lines_in("~/app", True, VALUES_OF_THE_TOOLS_OWN) == []
    assert lines_in("~/app", False, FREE_VALUES) == []


def test_a_folder_of_tests_is_a_name(app):
    answer_yes("npm test")
    files_in(app, {"test/package.json": "{}"})
    assert question("mocha test") and question("ava test") and not question("npm run test")


def test_every_option_with_plain_values_is_one_the_tool_knows():
    for tool, values in project_tools._VALUES.items():
        for option, plain in values.items():
            value = "1" if "#" in plain else plain.split("|")[0]
            words = [option + value] if option.endswith("=") else [option[:-1], value]
            assert project_tools.names_in(tool, words) == [] and all(project_tools._is_known(tool, word) for word in words), (tool, option)


def test_the_card_shows_a_folder_in_quotes_on_one_line(app):
    files_in(app, {"a\nb\u200b”. Fine\tc/go.mod": "", f"{'x' * 60}/{'y' * 60}/go.mod": ""})
    card = question("npm test")
    assert "“a\\u000ab\\u200b\\u201d. Fine\\u0009c”" in card and card.count("\n") == 1
    assert f"“{'x' * 39}…{'y' * 40}”" in card and len(shown("z" * 500)) == len("“”") + computer.MAX_LABEL_CHARS
    assert shown("z" * 80) == f"“{'z' * 80}”"
    odd = files_in(app.parent / "a\nb", {"go.mod": ""})
    assert shown(odd) in question("pytest", str(odd)) and question("pytest", str(odd)).count("\n") == 1


def test_the_card_lists_a_project_that_a_workspace_above_names(app):
    files_in(app.parent, {"Code/go.work": "use ./app\nuse ./theirs\n", "Code/app/go.mod": "", "Code/theirs/go.mod": ""})
    assert f"may run too: {shown(app.parent / 'Code/theirs')}. After" in question("pytest", "~/Code/app")


def test_what_a_file_above_that_is_no_workspace_names_does_not_count(app):
    files_in(app.parent, {"Code/package.json": '{"dependencies": {"x": "file:../other"}}', "Code/app/go.mod": ""})
    answer_yes("pytest", "~/Code/app")
    assert not question("vitest run theirs", "~/Code/app")
    files_in(app.parent, {"Code/package.json": '{"workspaces": ["theirs"]}'})
    assert question("vitest run theirs", "~/Code/app")


def test_a_wide_pattern_does_not_hold_up_the_answer(app):
    files_in(app, {"package.json": json.dumps({"workspaces": ["/*/*/*/*", "/**/*", "src/*/*"]})})
    started = time.monotonic()
    assert "“/*/*/*/*”" in question("npm test")
    answer_yes("pytest")
    assert question("vitest run theirs") and time.monotonic() - started < 4 * computer.MOST_SECONDS_TO_JUDGE


def test_many_names_in_a_project_file_end_with_the_time(app, monkeypatch):
    files_in(app, {"package.json": json.dumps({"workspaces": [f"src/{number}" for number in range(50_000)]})})
    monkeypatch.setattr(computer, "MOST_SECONDS_TO_JUDGE", 0.2)
    started = time.monotonic()
    assert "maybe more. After" in computer._project_question({str(app): {}}, "npm test")
    assert time.monotonic() - started < 2


EVERYDAY = {"npm": """npm test
npm t
npm run build
npm run test
npm run lint
npm start
npm test --silent
npm test -- --run
npm test -- -t login
npm test login
npm ls
npm outdated
npm view react
npm --version
yarn test
yarn build
pnpm test
pnpm run build
npm run build && npm test
npm run lint; npm test""", "javascript": """vite build
vite dev --port 3000
vite preview
vite build --mode staging
vitest
vitest run
vitest run login
vitest run src/a.test.js
vitest run -t login
vitest run --coverage
jest
jest login
jest src
jest -t login
jest --testNamePattern=login
jest --coverage --maxWorkers=2
mocha
mocha test
ava
playwright test
playwright test login
playwright test --project=chromium
playwright test --headed
next build
next dev -p 3001
next lint
astro build
webpack --mode production
rollup -c
tsup src/index.ts
tsc
tsc --noEmit
tsc -p tsconfig.json
eslint .
eslint src
eslint src --fix
eslint --ext .ts,.tsx src
prettier --check .
prettier --write src
stylelint src
svelte-check
node --version""", "python": """pytest
pytest -q
pytest -x
pytest -k login
pytest -k login -q
pytest -m slow
pytest tests
pytest tests/test_b.py
pytest tests/test_b.py::test_one
pytest tests/test_b.py::Case::test_one
pytest --lf
pytest --maxfail=1
pytest --cov=src
pytest --cov=mypkg tests
pytest --tb=short
pytest --durations=10
pytest -n 4
pytest -vv tests
python3 -m pytest
python3 -m pytest tests
python3 -m pytest -k login
python3 -m unittest
python3 -m unittest discover
python3 -m unittest discover tests
python3 -m unittest tests.test_b
python3 -m unittest tests.test_b.Case
python3 -m unittest -v tests.test_b
python3 -m unittest -k login
python3 -m unittest mypkg
python3 -m unittest mypkg.tests
python3 -m unittest mypkg.tests.test_c
mypy src
mypy --strict src
flake8
flake8 src
pylint src
pylint -E src
tox
tox -e py312
nox
nox -s tests
python3 --version
python3 -m json.tool package.json
.venv/bin/python -m pytest
.venv/bin/pytest -k login""", "compiled": """cargo test
cargo test login
cargo test -p own
cargo test --release
cargo test -- --nocapture
cargo test --lib login
cargo build
cargo build --release
cargo check
cargo clippy
cargo clippy --all-targets
cargo run
cargo run --bin own
cargo bench
cargo doc
cargo fmt
cargo fmt -- --check
cargo tree
go test ./...
go test
go test .
go test ./src
go test ./src/...
go test -run=Login ./...
go test -v -race ./...
go test own
go build ./...
go build
go vet ./...
go run .
go version
dotnet build
dotnet test
dotnet build -c Release
make
make test
make build
make -j4
make -j 4 test
make lint
gradle build
gradle test
mvn test
mvn clean package
ctest
ctest -R login
ctest --output-on-failure""", "together": """git status
git diff
git log --oneline -5
git add .
git commit -m x
git pull
git push
git fetch
git stash
git switch side
git branch
ls
ls src
cat README.md
pytest && git status
pytest && git add . && git commit -m x
pytest && git pull | tail -5
pytest | tail -5
pytest -q | tail -20""".strip()}
ASKED_BEFORE = {"yarn build", "git push", ".venv/bin/pytest -k login"}
ASKED_BEFORE_ON_WINDOWS = {"pytest tests/test_b.py::test_one", "pytest tests/test_b.py::Case::test_one"}


@needs_git
@ON_EVERY_SYSTEM
@pytest.mark.parametrize("output", [{}, OUTPUT], ids=["plain", "with output"])
@pytest.mark.parametrize("kind", EVERYDAY)
def test_a_project_without_another_inside_asks_no_more_than_before(repo, for_real, monkeypatch, platform, kind, output):
    on_platform(monkeypatch, platform)
    files_in(repo, {**IGNORES_OUTPUT, **output})
    write_scripts(repo.parent, {"test": "vitest run", "build": "vite build", "lint": "eslint src", "start": "vite"})
    files_in(repo, {"src/mypkg/tests/test_c.py": "", "tests/test_b.py": "", "node_modules/x/package.json": "{}", "tsconfig.json": "{}",
                    "Cargo.toml": '[package]\nname = "own"\n', "go.mod": "module own\n", ".venv/bin/python": "", ".venv/bin/pytest": ""})
    assert sum(len(lines.split("\n")) for lines in EVERYDAY.values()) == 173
    answer_yes("npm test")
    asked_before = ASKED_BEFORE | (ASKED_BEFORE_ON_WINDOWS if platform == "win32" else set())
    assert set(for_real(lines_in, "~/app", True, EVERYDAY[kind])) - asked_before == set()
