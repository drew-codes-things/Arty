import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, registry
from test_private_files_in_commands import git, home, needs_git, on_platform, repository

pytestmark = pytest.mark.usefixtures("all_of_home_has_a_yes")

BOTH_PLATFORMS = pytest.mark.parametrize("platform", ["linux", "win32"])


def asks(line, cwd="~"):
    return computer.needs_ok("computer_run_command", {"command": line, "cwd": cwd}, set()) is not None


def lines_that(answer, lines):
    return [line for line in lines.strip().splitlines() if asks(line) == answer]


PROGRAMS_WITH_AN_ENDING = r"""
npm.cmd run env
NPM.CMD run env
npm.exe run env
npm.bat run env
npm.ps1 run env
yarn.cmd run env
yarn.bat run env
pnpm.cmd run env
pnpm.CMD run print-keys
C:\nodejs\npm.cmd run env
C:/nodejs/Npm.Cmd run print-keys
cd proj; npm.cmd run env
npx.cmd env
npm.cmd config list --json
git.cmd config --list
pip.bat config list
python.bat -c "print(1)"
node.cmd -p "1"
powershell.cmd -c "ls"
"""


@needs_git
def test_the_ending_of_a_program_hides_nothing_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(False, PROGRAMS_WITH_AN_ENDING) == []


@needs_git
def test_usual_scripts_run_alone_whatever_the_ending(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(True, "npm.cmd run build\nNPM.CMD test\nyarn.cmd run lint\nC:\\nodejs\\npm.cmd ls\npython.exe -m pytest") == []


OPTION_VALUES_THAT_LOOK_LIKE_A_SCRIPT = """
npm run -w build print-keys
npm run --workspace build print-keys
npm run --filter test print-keys
npm run --loglevel test print-keys
npm run -w app build
yarn run --filter build print-keys
pnpm run --filter build print-keys
"""


@needs_git
@BOTH_PLATFORMS
def test_the_value_of_an_option_is_not_taken_for_the_script(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_that(False, OPTION_VALUES_THAT_LOOK_LIKE_A_SCRIPT) == []


@needs_git
def test_the_value_of_an_unknown_option_is_not_taken_for_the_script_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(False, "npm run --prefix build print-keys\nnpm run --script-shell test print-keys\nnpm run --odd -- print-keys\nnpm run build --watch") == []
    assert lines_that(True, "npm run --silent build\nnpm run build -- some words") == []


SHOWS_A_TRACKED_PRIVATE_FILE = """
git -C kept diff
git -C kept diff HEAD
git -C kept diff --cached
git -C kept diff -- .
git -C kept show
git -C kept show HEAD
git -C kept show HEAD --stat -p
git -C kept grep A
git -C kept grep -e A
git -C kept grep -l A
git -C kept log -p
git -C kept log --patch -3
git -C kept log -S A --cc
git -C kept log -L1,2:README.md
git -C kept whatchanged -p
git -C kept diff-tree -p HEAD
git -C kept cat-file -p 0123456789abcdef0123456789abcdef01234567
git -C kept cat-file --batch
git -C kept status -v
git -C kept stash show -p
cd kept && git diff
cd kept && git show
cd kept/src && git log -p
timeout 5 git -C kept show
"""
SHOWS_IT_ON_WINDOWS = """
git.cmd -C kept show
git -C kept stash list -p
git -C kept stash list --cc
git -C arty stash list -p
git -C kept add -p
git -C kept commit --patch
git -C kept checkout -p
git --git-dir=kept/.git show
git -C kept format-patch --stdout HEAD~1
"""
SHOWS_A_REMOVED_PRIVATE_FILE = """
git -C past show HEAD
git -C past show HEAD~1
git -C past log -p
git -C past show
git -C past diff HEAD~1
git -C past diff HEAD^
git -C past diff HEAD~1 README.md
git -C past grep -e A HEAD~1
git -C past grep A HEAD~1
git -C past reflog -p
"""
SHOWS_NOTHING_PRIVATE = """
git -C kept status
git -C kept log --oneline -5
git -C kept log --stat
git -C kept log -p -- README.md
git -C kept diff --stat
git -C kept diff --name-only HEAD
git -C kept diff README.md
git -C kept diff -- README.md src/app.py
git -C kept show --stat
git -C kept show HEAD:README.md
git -C kept grep A -- README.md
git -C kept blame README.md
git -C kept cat-file -p HEAD:README.md
git -C kept ls-files
git -C kept branch -a
git -C kept stash list
git -C kept add .
git -C proj diff
git -C proj diff HEAD~1
git -C proj show
git -C proj show HEAD
git -C proj log -p
git -C proj grep TODO
git -C proj cat-file -p HEAD
"""


@pytest.fixture
def repositories(home):
    files = {"README.md": "x\n", "src/app.py": "x\n", ".env.example": "A=\n"}
    for name in ("kept", "past"):
        repository(home / name, {**files, ".env": "A=1\n"})
    git(home / "past", "rm", "-q", ".env")
    git(home / "past", "commit", "-qm", "second")
    return home


@needs_git
@BOTH_PLATFORMS
@pytest.mark.parametrize("lines", [SHOWS_A_TRACKED_PRIVATE_FILE, SHOWS_A_REMOVED_PRIVATE_FILE])
def test_git_asks_before_it_can_show_a_private_file_nobody_named(repositories, monkeypatch, platform, lines):
    on_platform(monkeypatch, platform)
    assert lines_that(False, lines) == []


@needs_git
def test_git_asks_for_spellings_that_only_run_alone_on_windows(repositories, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(False, SHOWS_IT_ON_WINDOWS) == []


@needs_git
@BOTH_PLATFORMS
def test_git_runs_alone_when_nothing_private_can_show(repositories, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_that(True, SHOWS_NOTHING_PRIVATE) == []


@needs_git
@pytest.mark.parametrize("folder,name", [
    ("kept", ".env.local"), ("kept", "deep/er/.env"), ("kept", "keys/id_ed25519"), (".dots", "x/credentials.json"),
    (".local/share", "keyrings/login.keyring"), (".local/share", "password-store/mail.gpg")])
def test_keys_tokens_and_password_stores_count_as_private_in_git(home, folder, name):
    repository(home / folder, {"README.md": "x\n"})
    assert not asks("git show", f"~/{folder}")
    repository(home / folder, {name: "x\n"})
    assert asks("git show", f"~/{folder}")
    assert asks("git diff", f"~/{folder}")


@needs_git
def test_git_asks_when_the_names_can_not_be_looked_up(home, monkeypatch):
    assert not asks("git -C proj show")
    monkeypatch.setattr(computer.subprocess, "run", lambda *_args, **options: (_ for _ in ()).throw(
        computer.subprocess.TimeoutExpired("git", options["timeout"])))
    assert asks("git -C proj show")
    assert asks("git -C proj diff")


@needs_git
def test_the_last_version_needs_no_look_at_the_whole_history(repositories, monkeypatch):
    git(repositories / "past", "commit", "-q", "--allow-empty", "-m", "third")
    monkeypatch.setattr(computer, "_GIT_LISTS_EVERY_VERSION", ("no-such-command",))
    lines = ["show", "show HEAD", "diff", "diff --cached", "diff HEAD", "diff HEAD~1", "grep A", "grep A HEAD"]
    assert [line for line in lines if asks(f"git -C past {line}")] == []
    assert asks("git -C past show HEAD~1")


@needs_git
def test_git_asks_when_it_enters_submodules(home):
    assert asks("git -C proj grep --recurse-submodules TODO")
    assert asks("git -C proj diff --submodule=diff")


@needs_git
def test_looking_up_names_runs_no_program_of_the_repository(home):
    trace = home / "ran"
    script = home / "watch.sh"
    script.write_text(f"#!/bin/sh\ntouch {trace}\n")
    script.chmod(0o755)
    for name in ("core.fsmonitor", "gpg.program", "diff.external"):
        git(home / "proj", "config", name, str(script))
    git(home / "proj", "config", "log.showSignature", "true")
    computer._keeps_a_private_file(str(home / "proj"), True)
    computer._keeps_a_private_file(str(home / "proj"), False)
    assert not trace.exists()


PRINTS_VARIABLES_WHEN_RUN = "node -p process.env.MADE_UP_KEY"
UNSURE_SCRIPTS = [
    PRINTS_VARIABLES_WHEN_RUN, "env", "printenv", "node build.js", "vite build && printenv", "env > dist/env.txt", "echo $MADE_UP_KEY",
    "sh build.sh", "./vite build", "cat .env", "npm run print-keys", "npm run test:keys", "npx print-keys", "npm run build",
    "vite build; npm run compile", "", 7, None, ["env"]]
USUAL_SCRIPTS = ["tsc --noEmit", "eslint src", "npm run lint", "echo done", "python3 -m pytest", "tsc --noEmit && eslint .", "vite build", "tsc && vite build", "jest --ci",
                 "webpack --mode production"]
DELETES_FIRST = "rimraf dist && webpack --mode production"


def write_scripts(home, scripts, folder="app"):
    (home / folder).mkdir(exist_ok=True)
    (home / folder / "package.json").write_text(json.dumps({"scripts": scripts}))


@pytest.mark.skipif(shutil.which("npm") is None, reason="needs npm")
def test_a_build_script_really_prints_a_variable(home, monkeypatch):
    monkeypatch.setenv("MADE_UP_KEY", "made-up-value")
    write_scripts(home, {"build": PRINTS_VARIABLES_WHEN_RUN})
    assert "made-up-value" in computer.computer_run_command("npm run build", cwd="~/app")
    assert asks("npm run build", "~/app")


@pytest.mark.parametrize("script", UNSURE_SCRIPTS)
@BOTH_PLATFORMS
def test_a_script_that_may_print_variables_asks(home, monkeypatch, platform, script):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": script, "test:keys": "node keys.js", "lint": "eslint .", "compile": "node compile.js"})
    (home / "app" / ".env").touch()
    if script != "npm run build":
        assert asks("npm run build", "~/app")
        assert asks("cd app && npm run build")
        assert asks("yarn run build", "~/app")
    assert not asks("npm run lint", "~/app")


def test_a_variable_as_cmd_writes_it_asks_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    write_scripts(home, {"build": "echo %MADE_UP_KEY%"})
    assert asks("npm run build", "~/app")


@pytest.mark.parametrize("script", USUAL_SCRIPTS)
@BOTH_PLATFORMS
def test_a_script_of_known_tools_runs_alone(home, monkeypatch, platform, script):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": script, "lint": "eslint ."})
    (home / "app" / "src").mkdir()
    assert not asks("npm run build", "~/app")
    assert not asks("npm run build", "~/app/src")


@pytest.mark.parametrize("script", [*UNSURE_SCRIPTS[:10], *USUAL_SCRIPTS, DELETES_FIRST, "cat /proc/self/environ", "tee x", "eslint . > x"])
@BOTH_PLATFORMS
def test_a_script_asks_whenever_its_step_would_ask_when_typed(home, monkeypatch, platform, script):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": script, "lint": "eslint ."})
    (home / "app" / ".env").touch()
    assert asks("npm run build", "~/app") or not asks(script, "~/app")


@BOTH_PLATFORMS
def test_a_script_that_deletes_asks_like_the_typed_line(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": DELETES_FIRST})
    assert asks("npm run build", "~/app") and asks(DELETES_FIRST, "~/app")


@pytest.mark.parametrize("script", USUAL_SCRIPTS)
@BOTH_PLATFORMS
def test_a_known_tool_runs_alone_when_typed_too(home, monkeypatch, platform, script):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": script, "lint": "eslint ."})
    assert not asks(script, "~/app")


def test_an_option_handed_to_a_script_is_judged_like_a_typed_one(home):
    write_scripts(home, {"lint": "eslint src"})
    assert asks("eslint src --rulesdir x", "~/app") and asks("npm run lint -- --rulesdir x", "~/app")
    assert not asks("npm run lint -- --quiet", "~/app")


@pytest.mark.skipif(shutil.which("npm") is None or not Path("/proc/self/environ").exists(), reason="needs npm and /proc")
def test_a_step_that_reads_its_own_variables_asks(home, monkeypatch):
    monkeypatch.setenv("MADE_UP_KEY", "made-up-value")
    write_scripts(home, {"build": "cat /proc/self/environ"})
    assert "made-up-value" in computer.computer_run_command("npm run build", cwd="~/app")
    assert asks("npm run build", "~/app")


def test_a_single_quote_is_no_quote_for_the_shell_npm_uses_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    write_scripts(home, {"build": "echo 'a & set & rem '", "lint": 'eslint "src"'})
    assert asks("npm run build", "~/app")
    assert not asks("npm run lint", "~/app")


@BOTH_PLATFORMS
def test_words_handed_to_a_script_are_judged_with_it(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "cat", "lint": "echo"})
    (home / "app" / ".env").touch()
    assert lines_that(False, "npm --prefix app run lint") == []
    assert not asks("cd app && npm run lint")
    assert asks("npm run build -- .env", "~/app") and asks("npm run build .env", "~/app") and asks("npm run lint -- 'a b'", "~/app")
    assert not asks("npm run lint -- a b", "~/app") and not asks("npm run build -- package.json", "~/app")


@BOTH_PLATFORMS
@pytest.mark.parametrize("name,line", [
    ("prebuild", "npm run build"), ("postbuild", "npm run build"), ("test", "npm test"), ("test", "npm t"), ("test", "npm tst"),
    ("pretest", "npm test"), ("start", "npm start"), ("stop", "npm restart"), ("start", "npm restart"), ("test:unit", "npm run test:unit"),
    ("test", "pnpm test"), ("start", "yarn start"), ("build", "npm run --silent build"), ("build", "npm run build -- --watch")])
def test_every_script_a_command_starts_is_read(home, monkeypatch, platform, name, line):
    on_platform(monkeypatch, platform)
    usual = {"build": "echo built", "test": "echo tested", "start": "echo started", "test:unit": "echo tested"}
    write_scripts(home, usual)
    assert not asks(line, "~/app")
    write_scripts(home, {**usual, name: "node keys.js"})
    assert asks(line, "~/app")


@pytest.mark.parametrize("line", [
    "yarn build", "yarn.cmd build", "npm.cmd run build", "npm run-s build", "npm tes", "pnpm build", "bun run build", "bun build"])
def test_scripts_started_by_other_spellings_ask_on_windows(home, monkeypatch, line):
    on_platform(monkeypatch, "win32")
    write_scripts(home, {"build": "node keys.js", "test": "node keys.js"})
    assert asks(line, "~/app")


@BOTH_PLATFORMS
def test_scripts_that_can_not_be_read_ask(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "echo built"})
    assert not asks("npm run build", "~/app")
    for options in ("--workspace app", "-w app", "--workspaces", "--filter app"):
        assert asks(f"npm run build {options}", "~/app")
    for text in ("{", "[]", '{"scripts": 7}', '{"scripts": ["build"]}'):
        (home / "app" / "package.json").write_text(text)
        assert asks("npm run build", "~/app")
    monkeypatch.setattr(computer, "MOST_SECONDS_TO_JUDGE", 60.0)
    write_scripts(home, {"build": "npm run lint", "lint": "npm run build"})
    assert asks("npm run build", "~/app")


@BOTH_PLATFORMS
def test_start_without_a_script_runs_the_server_file(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "vite build"})
    assert not asks("npm start", "~/app")
    (home / "app" / "server.js").touch()
    assert asks("npm start", "~/app")


@BOTH_PLATFORMS
def test_package_commands_that_start_no_script_run_alone(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "node keys.js", "test": "node keys.js", "ls": "node keys.js"})
    assert [line for line in ("npm ls", "npm run", "npm view test", "npm --version", "npm outdated", "yarn why test") if asks(line, "~/app")] == []


PACKAGE_COMMANDS_NOBODY_KNOWS = r"""
npm --loglevel ls run build
npm --loglevel=ls run build
npm --ws run build
npm --prefix ls run build
npm --silent run build
npm --odd ls
npm run build --ws
npm run build --sil
npm run build --script-shell ./x
npm ls --odd build
npm ls --global=true
npm ls run env
npm exec env
npm explore x -- env
npm x env
npm set-script a b
npm install
npm version patch
npm audit fix
npm.cmd --loglevel ls run build
NPM.CMD --loglevel ls run build
C:\nodejs\npm.cmd --loglevel ls run build
corepack npm run env
corepack npm run build
corepack.cmd yarn run env
corepack enable
yarn node -p process.env.X
yarn.cmd node -p process.env.X
yarn exec env
yarn env
yarn build
yarn
yarn npm run env
yarn version
pnpm exec env
pnpm dlx env
pnpm node -p 1
pnpm -r run build
pnpm build
bun -p 1
bun run build
bun build
bun x env
bunx env
bunx.exe env
npx env
npx.cmd prettier --check .
pnpx env
start npm run env
Start-Process npm.cmd run
"""
KNOWN_PACKAGE_COMMANDS = r"""
npm run build
npm run --silent build
npm test
npm t
npm ls
npm ls --depth=0
npm ls --depth 0 -g
npm list --global --json
npm outdated
npm view react version
npm config get registry
npm audit
npm --version
npm root -g
yarn run build
yarn test
yarn why react
pnpm run build
pnpm ls
npx --version
"""


@needs_git
@BOTH_PLATFORMS
def test_only_known_package_commands_run_alone(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_that(False, PACKAGE_COMMANDS_NOBODY_KNOWS) == []
    assert lines_that(True, KNOWN_PACKAGE_COMMANDS) == []


def test_lines_that_only_talk_about_a_package_manager_run_alone_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(True, "where npm\nGet-Command npm\necho npm\nfindstr npm Documents\\notes.txt\nGet-Process npm") == []


CHANGES_FIRST = """
git switch side && git show
git switch side && git diff HEAD~1
git switch side && git log -p
git switch side && git grep TODO
git switch side && git blame README.md
git switch side && git show HEAD:README.md
git switch side && git diff README.md
git switch side && cat README.md
git switch side && head -5 README.md
git switch side && grep notes README.md
git switch side && grep -r notes
git switch side && rg notes
git switch side && sed -n 1,5p README.md
git switch side && npm run build
git switch side; npm test
git switch side || git show
git stash pop && git diff HEAD
git stash && git show
git pull && git show
git pull && npm run build
git fetch && git diff
git add . && git diff --cached
git commit -m x && git show
mkdir a && cat README.md
touch a && git diff
npm test && git diff
npm test && npm run build
python3 -m pytest && git show
git show | git switch side
npm run build | git switch side
git status && git switch side && git status && git show
"""
CHANGES_NOTHING_FIRST = """
git status && git diff
git log --oneline -3 && git show
git diff && git add .
git diff | head -5
git diff && git switch side
ls && cat README.md
ls src; npm test
cat README.md | grep notes
cat README.md && git commit -m x
echo a && git show
git switch side && git status
git switch side && git log --oneline
git switch side && git show --stat
git switch side && ls
git pull | grep -c x
git pull 2>&1 | tail -3
cd src && ls
cd src && git status
cd src && git show
cd src && cat app.py
cd src && npm test
pushd src && git diff
npm test 2>&1 | tail -5
npm test && git add . && git commit -m x
"""


def lines_in(folder, answer, lines):
    return [line for line in lines.strip().splitlines() if asks(line, folder) == answer]


@needs_git
@BOTH_PLATFORMS
def test_what_follows_a_change_in_the_same_line_asks(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_in("~/proj", False, CHANGES_FIRST) == []
    assert lines_in("~/proj", True, CHANGES_NOTHING_FIRST) == []


@needs_git
def test_what_follows_a_change_asks_in_the_words_of_powershell(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    asking = "git switch side; Get-Content README.md\nNew-Item a; git diff\ngit switch side; type README.md"
    assert lines_in("~/proj", False, asking) == []
    alone = "Set-Location src; git show\nsl src; gc app.py\ndir; git diff\ngci | select Name; git show\nGet-Content README.md; git diff\ngit switch side; dir\ngc package.json | ConvertFrom-Json"
    assert lines_in("~/proj", True, alone) == []


@needs_git
def test_a_branch_switched_to_in_the_line_really_shows_its_private_file(home):
    git(home / "proj", "checkout", "-q", "-b", "side")
    repository(home / "proj", {".env": "A=made-up-value\n"})
    git(home / "proj", "checkout", "-q", "main")
    line = "git switch side && git show"
    assert asks(line, "~/proj")
    assert "made-up-value" in computer.computer_run_command(line, cwd="~/proj")


@needs_git
@BOTH_PLATFORMS
@pytest.mark.parametrize("scripts", [
    {"build": "git switch side && git show"}, {"prebuild": "git switch side", "build": "git show"}, {"build": "git pull", "postbuild": "npm run lint"},
    {"build": "npm run lint && git show"}, {"build": "cd src && git switch side && npm run lint"}])
def test_a_change_in_one_script_counts_for_the_next(home, monkeypatch, platform, scripts):
    on_platform(monkeypatch, platform)
    repository(home / "app", {"README.md": "x\n", "src/a.js": "x\n"})
    write_scripts(home, {"lint": "echo linted", **scripts})
    assert asks("npm run build", "~/app")
    assert not asks("npm run lint", "~/app")


def run_as_arty_does(line, cwd):
    arguments = json.dumps({"command": line, "cwd": cwd})
    return registry.run_step("computer_run_command", arguments)


@pytest.mark.skipif(shutil.which("npm") is None, reason="needs npm")
def test_a_script_changed_after_the_look_is_not_run_but_asked_about(home, monkeypatch):
    monkeypatch.setenv("MADE_UP_KEY", "made-up-value")
    monkeypatch.setattr(registry, "_HANDLERS", {"computer_run_command": (computer.computer_run_command, lambda: True)})
    write_scripts(home, {"build": "echo built"})
    assert not asks("npm run build", "~/app")
    assert "built" in run_as_arty_does("npm run build", "~/app")
    assert not asks("npm run build", "~/app")
    write_scripts(home, {"build": PRINTS_VARIABLES_WHEN_RUN})
    assert run_as_arty_does("npm run build", "~/app") == computer.CHANGED_SINCE_THE_LOOK
    assert asks("npm run build", "~/app")
    assert "made-up-value" in run_as_arty_does("npm run build", "~/app")


@needs_git
def test_a_branch_changed_after_the_look_is_asked_about_even_if_it_is_harmless(home, monkeypatch):
    monkeypatch.setattr(registry, "_HANDLERS", {"computer_run_command": (computer.computer_run_command, lambda: True)})
    git(home / "proj", "branch", "side")
    assert not asks("git show", "~/proj")
    git(home / "proj", "checkout", "-q", "side")
    assert run_as_arty_does("git show", "~/proj") == computer.CHANGED_SINCE_THE_LOOK
    assert asks("git show", "~/proj")
    assert "first" in run_as_arty_does("git show", "~/proj")
    assert not asks("git show", "~/proj")


@needs_git
def test_a_private_file_that_came_after_the_look_is_asked_about(home, monkeypatch):
    monkeypatch.setattr(registry, "_HANDLERS", {"computer_run_command": (computer.computer_run_command, lambda: True)})
    assert not asks("git show", "~/proj")
    repository(home / "proj", {".env": "A=made-up-value\n"})
    assert run_as_arty_does("git show", "~/proj") == computer.CHANGED_SINCE_THE_LOOK


SETTINGS_THAT_START_A_PROGRAM = ["diff.external", "diff.x.textconv", "diff.x.command", "core.pager", "pager.show", "core.fsmonitor", "filter.x.clean",
                                 "gpg.program", "log.showSignature", "include.path", "core.sshCommand", "remote.origin.uploadpack", "alias.st"]
ORDINARY_SETTINGS = {"core.autocrlf": "input", "user.name": "A", "remote.origin.url": "https://example.invalid/a.git", "branch.main.remote": "origin",
                     "branch.my/work.merge": "refs/heads/main", "remote.origin.fetch": "+refs/heads/*:refs/remotes/origin/*", "pull.rebase": "true"}


@needs_git
@BOTH_PLATFORMS
@pytest.mark.parametrize("name", SETTINGS_THAT_START_A_PROGRAM)
def test_git_asks_when_the_repositorys_own_settings_could_start_a_program(home, monkeypatch, platform, name):
    on_platform(monkeypatch, platform)
    for setting, value in ORDINARY_SETTINGS.items():
        git(home / "proj", "config", setting, value)
    lines = ["git diff", "git show", "git log -p", "git blame README.md", "git diff README.md", "git status"]
    assert [line for line in lines if asks(line, "~/proj")] == []
    git(home / "proj", "config", name, str(home / "x.sh"))
    assert [line for line in lines if not asks(line, "~/proj")] == []
    assert not asks("git --version", "~/proj")


TELLS_GIT_A_PROGRAM = """
git -c diff.external=x diff
git -c core.pager=x log
git --config-env=diff.external=X diff
git --exec-path=. diff
git --git-dir=.git diff
git diff --output=x
git grep -O TODO
git grep -Oprintenv TODO
git grep --open-files-in-pager=printenv TODO
git.exe -c diff.external=x diff
"""


@needs_git
@BOTH_PLATFORMS
def test_git_asks_when_the_line_itself_names_a_program_or_another_place(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_in("~/proj", False, TELLS_GIT_A_PROGRAM) == []
    assert lines_in("~/proj", True, "git --no-pager diff\ngit -C src diff\ngit --version") == []


@needs_git
def test_a_diff_program_of_the_repository_really_runs(home):
    (home / "x.sh").write_text("#!/bin/sh\necho made-up-value\n")
    (home / "x.sh").chmod(0o755)
    git(home / "proj", "config", "diff.external", str(home / "x.sh"))
    assert "made-up-value" in computer.computer_run_command("git diff", cwd="~/proj")
    assert asks("git diff", "~/proj")


@needs_git
@pytest.mark.parametrize("text", [
    "[core] pager = x\n", "[diff]\nexternal=x\n", "[DIFF]\n\tExternal = x\n", "[user]\nname = a\\\n[diff]\nexternal = x\n", "[diff.x]\ntextconv = x\n",
    "[user]\nname = a\x0c[core]\n[diff]\nexternal = x\n", "[diff \"a]\"]\ntextconv = x\n", "nonsense here\n"])
def test_settings_written_in_another_way_ask_too(home, text):
    assert not asks("git diff", "~/proj")
    with open(home / "proj" / ".git" / "config", "a") as settings:
        settings.write(text)
    assert asks("git diff", "~/proj")


SIGNED = """tree {tree}
author t <t@example.invalid> 1700000000 +0000
committer t <t@example.invalid> 1700000000 +0000
gpgsig -----BEGIN PGP SIGNATURE-----
 
 x
 -----END PGP SIGNATURE-----

signed
"""


@needs_git
def test_looking_up_names_checks_no_signature(home):
    trace, script = home / "ran", home / "gpg.sh"
    script.write_text(f"#!/bin/sh\ntouch {trace}\n")
    script.chmod(0o755)
    (home / "commit").write_text(SIGNED.format(tree=git(home / "proj", "rev-parse", "HEAD^{tree}").strip()))
    git(home / "proj", "update-ref", "refs/heads/main", git(home / "proj", "hash-object", "-t", "commit", "-w", str(home / "commit")).strip())
    git(home / "proj", "config", "gpg.program", str(script))
    git(home / "proj", "config", "log.showSignature", "true")
    git(home / "proj", "log")
    assert trace.exists()
    trace.unlink()
    computer._keeps_a_private_file(str(home / "proj"), True)
    assert not trace.exists()


@needs_git
def test_a_private_file_only_an_undone_commit_holds_is_found(home):
    before = git(home / "proj", "rev-parse", "HEAD").strip()
    repository(home / "proj", {".env": "A=1\n"})
    undone = git(home / "proj", "rev-parse", "HEAD").strip()
    git(home / "proj", "reset", "-q", "--hard", before)
    assert asks(f"git show {undone}", "~/proj")


@needs_git
def test_a_private_file_of_the_first_commit_is_found_whatever_the_settings_say(repositories):
    git(repositories / "past", "config", "log.showRoot", "false")
    assert computer._keeps_a_private_file(str(repositories / "past"), True)


@needs_git
def test_a_private_file_that_was_renamed_is_found(home):
    git(home / "proj", "mv", "README.md", ".env")
    git(home / "proj", "commit", "-qm", "renamed")
    git(home / "proj", "rm", "-qf", ".env")
    git(home / "proj", "commit", "-qm", "removed")
    assert asks("git log -p", "~/proj")


@needs_git
def test_looking_up_names_fetches_nothing(home):
    trace, script = home / "fetched", home / "fetch.sh"
    git(home / "proj", "config", "uploadpack.allowFilter", "true")
    git(home, "clone", "-q", "--no-checkout", "--filter=tree:0", f"file://{home}/proj", "partial")
    script.write_text(f"#!/bin/sh\ntouch {trace}\nexit 1\n")
    script.chmod(0o755)
    git(home / "partial", "config", "remote.origin.uploadpack", str(script))
    assert computer._keeps_a_private_file(str(home / "partial"), True)
    assert not trace.exists()


@needs_git
def test_a_program_that_runs_other_text_asks_whatever_its_ending(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(False, "wsl.cmd ls\npwsh.bat Documents\nstart cmd.com\nstart powershell.cmd\npython.cmd Documents\nnode.bat Documents") == []


GOES_TO_ONE_FOLDER = """
cd proj && cat README.md
cd proj; cat README.md
cd ./proj && git diff
cd ~/proj && git show
cd "proj" && npm test
cd 'my files' && cat a.txt
cd proj/src && cat app.py
cd proj && cd src && cat app.py
cd proj; cd src; cat app.py
cd proj/src && cd .. && cat README.md
cd proj && git diff | head -5
cd proj && grep -n TODO src/app.py
git -C proj status && cd proj && git diff && cat README.md
cd proj && npm test && git status
cd inside && cat app.py
"""
GOES_TO_ONE_FOLDER_ON_WINDOWS = r"""
Set-Location proj; gc README.md
Set-Location -Path proj; gc README.md
sl -LiteralPath proj; git diff
chdir proj; type README.md
Push-Location proj\src; gc app.py
cd .\proj; git show
cd ~\proj; npm test
cd "proj"; gc README.md
"""
FOLDER_NOBODY_CAN_TELL = """
cd && cat Documents/notes.txt
cd - && cat Documents/notes.txt
cd -P proj && cat README.md
cd +1 && cat README.md
cd $HOME && cat Documents/notes.txt
cd "$PLACE" && cat README.md
cd '$HOME' && cat README.md
cd '~/proj' && cat README.md
cd pro* && cat README.md
cd pro?; cat README.md
cd {proj,x} && cat README.md
cd $(pwd) && cat README.md
cd `pwd` && cat README.md
cd proj src && cat README.md
cd nowhere && cat README.md
cd nowhere; cat Documents/notes.txt
cd Documents/notes.txt; cat Documents/notes.txt
cd run.sh; cat Documents/notes.txt
cd locked; cat Documents/notes.txt
cd / && cat README.md
cd /proc && cat cpuinfo
cd .. && cat README.md
cd proj || cat Documents/notes.txt
cd proj | cat Documents/notes.txt
ls nowhere && cd proj; cat Documents/notes.txt
ls || cd proj && git show; cat Documents/notes.txt
if true; then cd proj; fi; cat Documents/notes.txt
if false; then ls; cd proj; fi; cat Documents/notes.txt
timeout 5 cd proj; cat Documents/notes.txt
pushd proj && popd && cat Documents/notes.txt
pushd -n proj && cat README.md
cd proj > x && cat README.md
"""


@pytest.fixture
def folders(home, monkeypatch):
    monkeypatch.delenv("CDPATH", raising=False)
    for name in ("my files", "locked"):
        (home / name).mkdir()
    (home / "my files" / "a.txt").write_text("a\n")
    (home / "run.sh").touch(0o755)
    (home / "inside").symlink_to(home / "proj" / "src")
    may_open = computer.os.access
    monkeypatch.setattr(computer.os, "access", lambda place, mode: Path(place).name != "locked" and may_open(place, mode))
    return home


@needs_git
@BOTH_PLATFORMS
def test_going_to_one_plainly_written_folder_changes_nothing(folders, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_that(True, GOES_TO_ONE_FOLDER) == []


@needs_git
def test_going_to_a_folder_in_the_words_of_powershell_changes_nothing(folders, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_that(True, GOES_TO_ONE_FOLDER_ON_WINDOWS) == []


@needs_git
@BOTH_PLATFORMS
def test_going_to_a_folder_nobody_can_tell_asks(folders, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_that(False, FOLDER_NOBODY_CAN_TELL) == []


@needs_git
def test_a_folder_the_shell_may_look_for_elsewhere_asks(folders, monkeypatch):
    monkeypatch.setenv("CDPATH", "/tmp")
    assert asks("cd proj && cat README.md")
    assert lines_that(True, "cd ./proj && cat README.md\ncd ~/proj && cat README.md") == []


TYPED_IN_A_FOLDER = """
ls
cat README.md
cat .env
cat app.py
cat ../README.md
cat ../private.txt
grep -r A .
grep -rn A ..
rg A
git diff
git show
git log -p
git status
npm test
npm run build
npm ls
cat .git/config
cat config
python3 -m pytest
"""
ALSO_SEARCH_THE_FIRST_FOLDER_ON_WINDOWS = ["grep -r A .", "grep -rn A ..", "rg A"]


@needs_git
@BOTH_PLATFORMS
@pytest.mark.parametrize("folder", ["proj", "proj/src", "kept", "kept/src", "told", "scripts", "scripts/in", "set", "proj/.git", "Documents", "arty",
                                    "to-kept", "to-scripts", "to-set", "to-private"])
def test_a_line_after_going_to_a_folder_is_judged_as_if_typed_there(folders, repositories, monkeypatch, platform, folder):
    on_platform(monkeypatch, platform)
    repository(folders / "told", {"README.md": "x\n"})
    git(folders / "told", "config", "diff.external", "x.sh")
    write_scripts(folders, {"test": PRINTS_VARIABLES_WHEN_RUN, "build": "echo built"}, "scripts")
    (folders / "scripts" / "in").mkdir()
    write_scripts(folders, {"test": "echo tested"}, "set")
    (folders / "set" / ".npmrc").write_text("script-shell=./x.sh\n")
    (folders / "scripts" / "private.txt").symlink_to(folders / "kept" / ".env")
    for name, place in [("to-kept", "kept/src"), ("to-scripts", "scripts/in"), ("to-set", "set"), ("to-private", "scripts/in")]:
        (folders / name).symlink_to(folders / place)
    joined, always = ("; ", ALSO_SEARCH_THE_FIRST_FOLDER_ON_WINDOWS) if platform == "win32" else (" && ", [])
    lines = TYPED_IN_A_FOLDER.strip().splitlines()
    typed_there = [line for line in lines if line in always or asks(line, f"~/{folder}")]
    assert [line for line in lines if asks(f"cd {folder}{joined}{line}")] == typed_there
    assert typed_there != lines


@needs_git
def test_a_link_to_go_through_leads_to_the_scripts_and_files_behind_it(folders):
    write_scripts(folders, {"test": PRINTS_VARIABLES_WHEN_RUN}, "deep")
    (folders / "deep" / "in").mkdir()
    (folders / "deep" / ".env").write_text("A=1\n")
    (folders / "way").symlink_to(folders / "deep" / "in")
    write_scripts(folders, {"test": "echo tested"}, ".")
    assert not asks("npm test")
    assert lines_that(False, "cd way && npm test\ncd way && grep -r A ..\ncd way && cat ../.env") == []
    assert not asks("cd way && cd .. && cat Documents/notes.txt")


@needs_git
def test_a_folder_changed_earlier_in_the_line_or_made_by_it_asks(folders):
    assert lines_that(False, "mkdir new && cd new && cat a\ngit -C proj switch side && cd proj && git show\ncd proj && npm test && git diff") == []


def test_a_folder_named_the_way_cmd_does_may_leave_powershell_where_it_was(folders, monkeypatch):
    on_platform(monkeypatch, "win32")
    write_scripts(folders, {"test": "echo tested"}, "app")
    assert not asks("cd /d app; npm test")
    write_scripts(folders, {"test": "node keys.js"}, ".")
    assert asks("cd /d app; npm test")
    assert not asks("cd app; npm test")


@BOTH_PLATFORMS
def test_a_script_may_go_to_a_folder_too(folders, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(folders, {"lint": "echo linted", "build": "cd src && npm run lint", "test": "cd src && cat a.js", "dev": "cd ~/proj && cat README.md"})
    (folders / "app" / "src").mkdir()
    (folders / "app" / "src" / "a.js").touch()
    assert not asks("npm run build", "~/app") and not asks("npm test", "~/app")
    assert asks("npm run dev", "~/app")
    write_scripts(folders, {"lint": "node keys.js"}, "app/src")
    assert asks("npm run build", "~/app")


def test_a_script_whose_shell_may_not_know_pushd_is_judged_where_it_stays_too(folders):
    write_scripts(folders, {"build": "pushd src; npm run lint", "lint": "node keys.js"})
    write_scripts(folders, {"lint": "echo linted"}, "app/src")
    assert not asks("pushd src; npm run lint", "~/app")
    assert asks("npm run build", "~/app")


@needs_git
def test_the_second_look_uses_the_folder_the_line_goes_to(folders, monkeypatch):
    monkeypatch.setattr(registry, "_HANDLERS", {"computer_run_command": (computer.computer_run_command, lambda: True)})
    write_scripts(folders, {"build": "echo built"})
    (folders / "app" / "in").mkdir()
    (folders / "way").symlink_to(folders / "app" / "in")
    changes = [lambda: write_scripts(folders, {"build": "echo again"}), lambda: write_scripts(folders, {"build": "node keys.js"}),
               lambda: (folders / "app" / ".npmrc").write_text("script-shell=./x.sh\n")]
    for line in ("cd app && npm run build", "cd way && npm run build"):
        for change in changes:
            write_scripts(folders, {"build": "echo built"})
            (folders / "app" / ".npmrc").unlink(missing_ok=True)
            assert not asks(line)
            change()
            assert run_as_arty_does(line, "~") == computer.CHANGED_SINCE_THE_LOOK
            assert asks(line)


SETTINGS_THAT_CHANGE_WHAT_RUNS = [
    (".npmrc", "script-shell=./x.sh"), (".npmrc", "node-options=--require ./x.js"), (".npmrc", "prefix=./tools"), (".npmrc", "script-shell = x"),
    (".npmrc", "registry=https://example.invalid/\n  script-shell=x"), (".npmrc", '"script-shell"=x'), (".npmrc", "${A}=x"), (".npmrc", "[a]\nb=c"),
    (".npmrc", "registry=x\rscript-shell=y"), (".npmrc", "workspaces=true"), (".npmrc", "pnpmfile=x.cjs"), (".npmrc", "git=./x.sh"),
    (".yarnrc", 'yarn-path "./x.js"'), (".yarnrc", 'script-shell "./x.sh"'), (".yarnrc", '"yarn-path" "./x.js"'), (".yarnrc", "yarn-path: x.js"),
    (".yarnrc", 'registry "https://example.invalid" yarn-path "./x.js"'), (".yarnrc", '--run.silent true'),
    (".yarnrc.yml", "yarnPath: .yarn/releases/yarn.cjs"), (".yarnrc.yml", "plugins:\n  - ./x.cjs"), (".yarnrc.yml", "nodeLinker: node-modules\n\nyarnPath: x"),
    (".yarnrc.yml", '"yarnPath": x'), (".yarnrc.yml", "  yarnPath: x\n  nodeLinker: pnp"), (".yarnrc.yml", "{yarnPath: x}"), (".yarnrc.yml", "# a\n yarnPath: x"),
    (".pnpmfile.cjs", "module.exports = {}"), ("bunfig.toml", 'preload = ["./x.ts"]'), ("bunfig.toml", '[run]\nshell = "system"'),
    ("bunfig.toml", '[test]\npreload = ["./x.ts"]'), ("bunfig.toml", 'test = { preload = ["./x.ts"] }'), ("bunfig.toml", 'test.preload = "./x.ts"')]
ORDINARY_PROJECT_SETTINGS = {
    ".npmrc": "# ours\n; and\nregistry=https://example.invalid/\n@us:registry = https://example.invalid/\n//example.invalid/:_authToken=${NPM_TOKEN}\n"
              "save-exact=true\nengine-strict = true\nlegacy-peer-deps\npublic-hoist-pattern[]=*types*\n",
    ".yarnrc": '# THIS IS AN AUTOGENERATED FILE\n\nregistry "https://example.invalid/"\nlastUpdateCheck 1700000000000\nsave-prefix ""\n',
    ".yarnrc.yml": "nodeLinker: node-modules\n\nnpmScopes:\n  us:\n    npmRegistryServer: https://example.invalid\nenableTelemetry: false\n",
    "bunfig.toml": 'telemetry = false\n\n[install]\nexact = true\nregistry = "https://example.invalid/"\n[test]\ncoverage = true\n'}
PACKAGE_COMMANDS = ["npm test", "npm run build", "npm t", "npm ls", "yarn test", "yarn why a", "pnpm test", "pnpm run build"]


@BOTH_PLATFORMS
@pytest.mark.parametrize("name,text", SETTINGS_THAT_CHANGE_WHAT_RUNS)
def test_package_commands_ask_when_the_project_may_change_what_runs(home, monkeypatch, platform, name, text):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "echo built", "test": "echo tested", "all": "npm run build"})
    (home / "app" / "in").mkdir()
    assert [line for line in PACKAGE_COMMANDS if asks(line, "~/app") or asks(line, "~/app/in") or asks(f"cd app && {line}")] == []
    (home / "app" / name).write_text(text + "\n", newline="")
    assert [line for line in PACKAGE_COMMANDS if not (asks(line, "~/app") and asks(line, "~/app/in") and asks(f"cd app && {line}"))] == []
    assert not asks("cat package.json", "~/app")


@BOTH_PLATFORMS
def test_package_commands_run_alone_with_ordinary_settings(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {"build": "echo built", "test": "eslint ."})
    for name, text in ORDINARY_PROJECT_SETTINGS.items():
        (home / "app" / name).write_text(text)
    assert [line for line in PACKAGE_COMMANDS if asks(line, "~/app")] == []


def test_settings_that_can_not_be_read_ask(home):
    write_scripts(home, {"test": "echo tested"})
    assert not asks("npm test", "~/app")
    (home / "app" / ".npmrc").write_bytes(b"\xff\xfe")
    assert asks("npm test", "~/app")
    (home / "app" / ".npmrc").unlink()
    (home / "app" / ".npmrc").mkdir()
    assert asks("npm test", "~/app")


def test_the_persons_own_settings_are_not_the_projects(home):
    write_scripts(home, {"test": "echo tested"})
    (home / ".npmrc").write_text("prefix=~/.tools\n")
    assert not asks("npm test", "~/app")


@pytest.mark.skipif(shutil.which("npm") is None, reason="needs npm")
def test_a_shell_named_in_the_project_really_runs(home):
    write_scripts(home, {"test": "echo tested"})
    (home / "app" / "x.sh").write_text("#!/bin/sh\necho made-up-value\n")
    (home / "app" / "x.sh").chmod(0o755)
    (home / "app" / ".npmrc").write_text("script-shell=./x.sh\n")
    assert "made-up-value" in computer.computer_run_command("npm test", cwd="~/app")
    assert asks("npm test", "~/app")


def test_a_tool_of_the_project_is_judged_by_its_name(home):
    write_scripts(home, {"lint": "eslint .", "build": "print-keys"})
    (home / "app" / "node_modules" / ".bin").mkdir(parents=True)
    for name in ("eslint", "print-keys"):
        (home / "app" / "node_modules" / ".bin" / name).write_text("#!/bin/sh\n")
    assert not asks("npm run lint", "~/app")
    assert asks("npm run build", "~/app")
