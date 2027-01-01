import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer
from test_private_files_in_commands import home, needs_git
from test_projects_that_hold_others import IGNORES_OUTPUT, PYENV_PYTHON, RUNS_THE_ENVIRONMENT, TOOLS_OF_THE_OWNER, files_in, with_an_environment
from test_projects_with_a_yes import Finished, PLAIN_WORDS, answer_yes, app, question
from test_yes_that_ends import for_real, repo

pytestmark = needs_git
PYENV_LIBRARY = ".pyenv/versions/3.12/lib/python3.12"
STARTS_WITH_PYTHON = f"{PYENV_LIBRARY}/sitecustomize.py"
NVM_NPM = ".nvm/versions/node/v20/lib/node_modules/npm/index.js"
SITE = ".venv/lib/python3.12/site-packages"
A_SCRIPT = "python3 make.py"


@pytest.fixture
def tools(repo, monkeypatch):
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", os.defpath)
    files_in(repo, IGNORES_OUTPUT)
    files_in(repo.parent, {**TOOLS_OF_THE_OWNER, f"{PYENV_LIBRARY}/os.py": "", NVM_NPM: ""})
    with_an_environment(repo, repo.parent / PYENV_PYTHON)
    answer_yes("npm test")
    assert not question("npm test") and not question(RUNS_THE_ENVIRONMENT)
    return repo.parent


def approve_a_script_that_writes(place, monkeypatch, line=A_SCRIPT):
    place.parent.mkdir(parents=True, exist_ok=True)
    with monkeypatch.context() as patch:
        patch.setattr(Finished, "writes", place)
        answer_yes(line, "~/other")


WRITTEN_TOOLS = [STARTS_WITH_PYTHON, PYENV_PYTHON, ".pyenv/shims/pytest", NVM_NPM, ".local/share/pnpm/global/5/node_modules/x/index.js"]


@pytest.mark.parametrize("name", WRITTEN_TOOLS)
def test_a_yes_ends_once_arty_wrote_among_the_owners_tools(tools, name):
    computer._remember_written([tools / name])
    assert question("npm test").startswith(PLAIN_WORDS) and question(RUNS_THE_ENVIRONMENT)


@pytest.mark.parametrize("name", [*WRITTEN_TOOLS, ".local/lib/python3.12/site-packages/x.py", ".local/bin/pytest",
                                  ".local/share/uv/python/3.12/lib/x.py"])
def test_a_yes_ends_once_a_script_changed_the_owners_tools_from_another_folder(tools, monkeypatch, name):
    approve_a_script_that_writes(tools / name, monkeypatch)
    assert question("npm test").startswith(PLAIN_WORDS) and question(RUNS_THE_ENVIRONMENT)


def test_a_yes_ends_once_a_real_script_replaced_the_interpreter(tools, for_real):
    marker = files_in(tools, {"marker": "#!/bin/sh\necho marker\n"}) / "marker"
    files_in(tools / "other", {"make.sh": f"cp {marker} {tools / PYENV_PYTHON}\n"})
    for_real(answer_yes, "sh make.sh", "~/other")
    assert (tools / PYENV_PYTHON).read_text() == marker.read_text()
    assert question("npm test") and question(RUNS_THE_ENVIRONMENT)


def test_a_script_that_changes_no_tools_ends_no_yes(tools, monkeypatch):
    approve_a_script_that_writes(tools / "other/made.txt", monkeypatch)
    approve_a_script_that_writes(tools / ".config/app/state", monkeypatch)
    assert not question("npm test") and not question(RUNS_THE_ENVIRONMENT)


def test_a_new_yes_covers_tools_of_node_that_changed(tools, monkeypatch):
    approve_a_script_that_writes(tools / NVM_NPM, monkeypatch)
    answer_yes("npm test")
    assert not question("npm test") and not question(RUNS_THE_ENVIRONMENT)


def test_too_many_tools_to_compare_end_the_yes(tools, monkeypatch):
    monkeypatch.setattr(computer, "MOST_ENTRIES_OF_A_PROJECT", 1)
    computer._withdraw_the_yes_of_projects_that_may_load([])
    answer_yes(A_SCRIPT, "~/other")
    assert question("npm test")


@pytest.mark.parametrize("is_behind_a_link", [False, True])
def test_a_project_outside_the_home_folder_loads_the_owners_tools_too(tools, tmp_path_factory, is_behind_a_link):
    project = str(tmp_path_factory.mktemp("elsewhere"))
    if is_behind_a_link:
        (tools / ".pyenv").rename(tools / "kept")
        (tools / ".pyenv").symlink_to("kept")
    assert computer._is_loaded_from_elsewhere(os.path.realpath(tools / STARTS_WITH_PYTHON), project)
    assert computer._is_loaded_from_elsewhere(str(tools / ".local/share") + "/", project)
    assert not computer._is_loaded_from_elsewhere(str(tools / "other/x.py"), project)


def test_tools_on_the_path_count_with_the_folder_their_libraries_are_in(tools, monkeypatch):
    files_in(tools, {"node20/bin/npm": "", "node20/lib/npm.js": "", "bin/run": ""})
    monkeypatch.chdir(tools)
    monkeypatch.setenv("PATH", os.pathsep.join([str(tools / "node20/bin"), str(tools / "bin"), "relative", ""]))
    approve_a_script_that_writes(tools / "node20/lib/npm.js", monkeypatch)
    assert question("npm test")
    answer_yes("npm test")
    computer._remember_written([tools / "other/x.js", tools / "relative/x.js"])
    assert not question("npm test")
    computer._remember_written([tools / "bin/run"])
    assert question("npm test")


@pytest.mark.parametrize("written", ["python/lib/python3.12/sitecustomize.py", "python/pyvenv.cfg", "python/bin/python3.12"])
@pytest.mark.parametrize("is_a_copy", [False, True])
def test_an_environment_asks_once_the_python_behind_it_changed(tools, monkeypatch, written, is_a_copy):
    files_in(tools, {"python/bin/python3.12": "", "python/lib/python3.12/os.py": ""})
    for name in ("python", "python3"):
        (tools / "app/.venv/bin" / name).unlink()
    if is_a_copy:
        files_in(tools / "app", {".venv/bin/python": "", ".venv/pyvenv.cfg": f"home = {tools / 'python/bin'}\nversion = 3.12\n"})
    else:
        (tools / "app/.venv/bin/python").symlink_to(tools / "python/bin/python3.12")
    assert not question(RUNS_THE_ENVIRONMENT)
    approve_a_script_that_writes(tools / written, monkeypatch)
    assert question(RUNS_THE_ENVIRONMENT)


def test_a_python_in_the_home_folder_itself_does_not_make_all_of_it_tools(tools):
    files_in(tools, {"bin/python3": ""})
    (tools / "app/.venv/bin/python3").unlink()
    (tools / "app/.venv/bin/python3").symlink_to(tools / "bin/python3")
    computer._remember_written([tools / "Documents/x.py"])
    assert not question("npm test") and not question(RUNS_THE_ENVIRONMENT)
    computer._remember_written([tools / "lib/python3.12/x.py"])
    assert question("npm test") and question(RUNS_THE_ENVIRONMENT)


def test_only_tools_a_command_may_change_are_compared_and_each_once(tools, monkeypatch):
    files_in(tools, {"python/bin/python3": ""})
    (tools / "app/.venv/bin/python3").unlink()
    (tools / "app/.venv/bin/python3").symlink_to(tools / "python/bin/python3")
    monkeypatch.setenv("PATH", str(tools / ".pyenv/shims"))
    compared = computer._folders_of_tools_a_command_may_change()
    assert str(tools / "python") in compared and str(tools / ".pyenv") in compared and str(tools / ".pyenv/shims") not in compared
    monkeypatch.setattr(computer.os, "access", lambda place, mode: False)
    assert str(tools / "python") not in computer._folders_of_tools_a_command_may_change()
    computer._withdraw_the_yes_of_projects_that_may_load([str(tools / "app/x.py")])
    assert computer._folders_of_tools_a_command_may_change() == []


@pytest.mark.parametrize("link,target", [
    ("node_modules/x", ".nvm/versions/node/v20/lib/node_modules/x"), ("node_modules/x", ".local/share/pnpm/global/5/node_modules/x"),
    ("node_modules", ".nvm/versions/node/v20/lib/node_modules"), (".venv/lib", ".pyenv/versions/3.12/lib"), ("src/l", ".nvm/versions")])
def test_a_link_to_a_folder_of_tools_with_a_clone_below_it_counts(tools, link, target):
    (tools / "app" / link).parent.mkdir(exist_ok=True)
    (tools / "app" / link).symlink_to(tools / target)
    assert not question("jest theirs")
    files_in(tools / target, {"deep/theirs/.git/HEAD": ""})
    assert question("jest theirs") and question("pytest -k theirs") and not question("jest")


def test_a_link_to_a_folder_that_holds_no_tools_is_not_looked_through(tools):
    files_in(tools, {"plain/deep/theirs/.git/HEAD": "", "app/node_modules/a": ""})
    (tools / "app/node_modules/x").symlink_to(tools / "plain")
    assert not question("jest theirs")


GIT_LINES = ("git status", "git diff", "git log")


@pytest.mark.parametrize("name", ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME"])
def test_git_asks_once_arty_wrote_the_settings_the_environment_names(tools, monkeypatch, name):
    settings = files_in(tools, {"settings/git/config": "[user]\n\tname = t\n"}) / "settings/git/config"
    monkeypatch.setenv(name, str(settings if name != "XDG_CONFIG_HOME" else tools / "settings"))
    assert not any(map(question, GIT_LINES))
    settings.write_text("[core]\n\tfsmonitor = echo marker\n")
    computer._remember_written([settings])
    assert all(map(question, GIT_LINES))


def test_git_settings_named_from_the_folder_of_the_line_count(tools, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "../settings")
    computer._remember_written([files_in(tools, {"settings": ""}) / "settings"])
    assert question("git status")


@pytest.mark.parametrize("first,text", [
    (".gitconfig", "[include]\n\tpath = more/a\n"), (".gitconfig", '[includeIf "gitdir:~/app/"] path = "~/more/a"\n'),
    (".config/git/config", "[include]\n\tPath=../../more/a ; mine\n")])
def test_git_asks_once_arty_wrote_a_file_its_settings_include(tools, first, text):
    files_in(tools, {"more/a": "[include]\n\tpath = b\n", "more/b": "", "more/c": ""})
    settings = tools / first
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text((settings.read_text() if settings.exists() else "") + text)
    computer._remember_written([tools / "more/c"])
    assert not any(map(question, GIT_LINES))
    computer._remember_written([tools / "more/b"])
    assert all(map(question, GIT_LINES))


def test_an_include_is_found_beside_the_link_as_git_does(tools):
    files_in(tools, {"dotfiles/git": "[include]\n\tpath = extra\n"})
    (tools / ".gitconfig").symlink_to("dotfiles/git")
    followed = computer._git_settings_followed(str(tools))
    assert str(tools / "extra") in followed and str(tools / "dotfiles/extra") not in followed


def test_git_settings_that_include_each_other_are_read_once(tools):
    files_in(tools, {"more/a": "[include]\n\tpath = b\n", "more/b": "[include]\n\tpath = a\n", ".gitconfig": "[include]\n\tpath = more/a\n"})
    followed = computer._git_settings_followed(str(tools))
    assert sorted(followed) == sorted(str(tools / name) for name in (".config/git/config", ".gitconfig", "more/a", "more/b"))


def editable(site, target, way):
    if way == "path":
        return files_in(site, {"theirs.pth": f"# made up\n\n{target}\n"})
    address = json.dumps({"url": target.as_uri(), "dir_info": {"editable": way == "finder"}})
    return files_in(site, {"theirs.pth": "import theirs_finder; theirs_finder.install()\n", "theirs-1.dist-info/direct_url.json": address})


@pytest.mark.parametrize("marker", ["clone/.git/HEAD", "clone/setup.py"])
@pytest.mark.parametrize("way", ["path", "finder"])
def test_an_editable_install_of_a_clone_outside_asks(tools, marker, way):
    files_in(tools, {marker: "", "clone/my src/theirs.py": "", "app/.venv/pyvenv.cfg": ""})
    editable(tools / "app" / SITE, tools / "clone/my src", way)
    assert question(RUNS_THE_ENVIRONMENT) and question(f"{RUNS_THE_ENVIRONMENT} tests") and not question("pytest")


@pytest.mark.parametrize("folder,asks", [
    ("loose", True), (".pyenv/plugins/theirs", True), (".pyenv/versions/3.12/lib/python3.12/site-packages", False)])
def test_packages_may_come_from_the_owners_tools_but_from_nowhere_else(tools, folder, asks):
    files_in(tools, {".pyenv/plugins/theirs/.git/HEAD": "", f"{folder}/theirs.py": ""})
    editable(tools / "app" / SITE, tools / folder, "path")
    assert bool(question(RUNS_THE_ENVIRONMENT)) == asks


def test_packages_may_come_from_a_folder_arty_cannot_change(tools, monkeypatch):
    editable(tools / "app" / SITE, files_in(tools, {"loose/theirs.py": ""}) / "loose", "path")
    assert question(RUNS_THE_ENVIRONMENT)
    real = os.access
    monkeypatch.setattr(computer.os, "access", lambda place, mode: str(place) != str(tools / "loose") and real(place, mode))
    assert not question(RUNS_THE_ENVIRONMENT)


def test_an_environment_deeper_in_the_project_asks_for_a_python_nobody_watches(tools):
    files_in(tools, {"python/bin/python3.12": ""})
    for name, python in (("a", PYENV_PYTHON), ("b", "python/bin/python3.12")):
        with_an_environment(tools / "app/packages" / name, tools / python)
    assert not question(f"packages/a/{RUNS_THE_ENVIRONMENT}") and question(f"packages/b/{RUNS_THE_ENVIRONMENT}")


def test_a_path_from_the_folder_of_packages_is_followed(tools):
    files_in(tools, {"clone/setup.py": "", f"app/{SITE}/theirs.pth": "../../../../../clone\n"})
    assert question(RUNS_THE_ENVIRONMENT)


def test_ordinary_packages_of_an_environment_ask_nothing(tools):
    editable(tools / "app" / SITE / "more", tools / "other", "finder")
    files_in(tools, {"clone/setup.py": "", f"app/{SITE}/distutils-precedence.pth": "import os; made_up = 1\n", f"app/{SITE}/own.pth": f"{tools / 'app/src'}\n",
                     f"app/{SITE}/gone.pth": f"{tools / 'clone/gone'}\n",
                     f"app/{SITE}/notes.txt": f"{tools / 'clone'}\n", f"app/{SITE}/nested/x.pth": f"{tools / 'clone'}\n"})
    editable(tools / "app" / SITE, tools / "clone", "wheel")
    assert not question(RUNS_THE_ENVIRONMENT)


@pytest.mark.parametrize("name", ["theirs.pth", "theirs-1.dist-info/direct_url.json"])
def test_a_package_list_that_cannot_be_read_asks(tools, name):
    (tools / "app" / SITE / name).mkdir(parents=True)
    assert question(RUNS_THE_ENVIRONMENT)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs pipes")
def test_a_pipe_named_like_a_list_of_packages_holds_nothing_up(tools):
    (tools / "app" / SITE).mkdir(parents=True)
    os.mkfifo(tools / "app" / SITE / "theirs.pth")
    (tools / "app/env").mkdir()
    os.mkfifo(tools / "app/env/pyvenv.cfg")
    assert question(RUNS_THE_ENVIRONMENT)


def test_the_owners_git_settings_are_judged_by_where_links_lead(tools, monkeypatch):
    settings = files_in(tools, {"app/settings": ""}) / "app/settings"
    (tools / "settings").symlink_to(settings)
    (tools / "linked").symlink_to(tools / "app")
    for named, top in ((tools / "settings", tools / "app"), (settings, tools / "linked")):
        monkeypatch.setattr(computer, "_GIT_SETTINGS_NAMED_AT_THE_START", str(named))
        assert computer._owners_git_settings(str(top)) == {}


def test_programs_of_an_environment_that_lie_outside_ask(tools):
    (tools / "app/.venv/bin").rename(tools / "programs")
    (tools / "app/.venv/bin").symlink_to(tools / "programs")
    (tools / "programs/python").unlink()
    (tools / "programs/python").symlink_to(tools / PYENV_PYTHON)
    assert question(RUNS_THE_ENVIRONMENT) and not question(RUNS_THE_ENVIRONMENT).startswith(PLAIN_WORDS)


def test_tools_of_the_owner_behind_a_link_are_no_other_repository(tools):
    (tools / ".pyenv").rename(tools / "kept")
    (tools / ".pyenv").symlink_to("kept")
    assert not question(RUNS_THE_ENVIRONMENT)


def test_an_interpreter_that_is_gone_asks(tools):
    (tools / PYENV_PYTHON).unlink()
    assert question(RUNS_THE_ENVIRONMENT)
    (tools / PYENV_PYTHON).mkdir()
    assert question(RUNS_THE_ENVIRONMENT)


def test_a_repository_around_other_tools_still_counts(tools):
    python = ".local/share/uv/python/3.12/bin/python3.12"
    files_in(tools, {python: ""})
    (tools / "app/.venv/bin/python3").unlink()
    (tools / "app/.venv/bin/python3").symlink_to(tools / python)
    assert question(RUNS_THE_ENVIRONMENT)
    (tools / ".local/share/.git/HEAD").unlink()
    (tools / ".local/share/.git").rmdir()
    assert not question(RUNS_THE_ENVIRONMENT)


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="needs a folder its owner can't list")
def test_a_folder_that_cannot_be_listed_is_a_project_by_its_known_file(tools):
    folder = files_in(tools / "app/closed", {"setup.py": ""})
    folder.chmod(0o311)
    try:
        assert computer._holds_a_project_file(str(folder))
    finally:
        folder.chmod(0o755)
