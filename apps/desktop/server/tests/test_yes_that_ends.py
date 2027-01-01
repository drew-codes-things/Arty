import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process import confirm, link
from process.tools import computer, private_names, registry, trusted_projects
from test_commands_that_show_secrets import lines_in, write_scripts
from test_private_files_in_commands import git, home, needs_git, on_platform, repository
from test_projects_with_a_yes import Finished, ON_EVERY_SYSTEM, PLAIN_WORDS, answer_yes, app, question, shown

REAL_POPEN = subprocess.Popen
pytestmark = needs_git


@pytest.fixture
def for_real(monkeypatch):
    def act(step, *args, **options):
        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", REAL_POPEN)
            return step(*args, **options)
    return act


@pytest.fixture
def repo(app, for_real):
    for_real(repository, app, {"src/a/b/c/d/e/deep.js": "1\n", "README.md": "notes\n"})
    for_real(git, app, "config", "user.name", "t")
    for_real(git, app, "config", "user.email", "t@example.invalid")
    for_real(git, app, "switch", "-qc", "side")
    (app / "src/a/b/c/d/e/deep.js").write_text("2\n")
    for_real(git, app, "commit", "-qam", "commit: changes a file five folders down")
    for_real(git, app, "switch", "-q", "main")
    return app


def run(line, cwd="~/app"):
    assert question(line, cwd) is None
    return registry.run("computer_run_command", json.dumps({"command": line, "cwd": cwd}))


def linked_card(line):
    arguments = {"command": line, "cwd": "~/app"}
    shown = link.shown_step(arguments, registry.parameter_names("computer_run_command"))
    return link.step_card("another app", "run a command", shown, bool(question(line)))


@ON_EVERY_SYSTEM
def test_a_card_that_never_asked_about_the_project_allows_one_line_only(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    spoofed = f"npm test {question('npm test')}"
    for card in (linked_card("npm test"), registry._after_a_web_page_question("computer_run_command", {"command": "npm test"}), spoofed,
                 question("npm run build"), "Allow it?"):
        question("npm test")
        assert "exit code 0" in registry.run("computer_run_command", json.dumps({"command": "npm test", "cwd": "~/app"}), card=card)
        assert question("npm test").startswith(PLAIN_WORDS), card
    answer_yes("npm test")
    assert not question("npm test")


def test_every_way_to_answer_shows_and_hands_back_the_same_words(app):
    ask = confirm.request(question("npm test"))
    assert confirm.answer(ask.id, True) and confirm.wait(ask)
    registry.run("computer_run_command", json.dumps({"command": "npm test", "cwd": "~/app"}), card=ask.text)
    assert not question("npm test")


@pytest.mark.parametrize("words", [
    ("switch", "-q", "side"), ("checkout", "-q", "side"), ("merge", "-q", "side"), ("rebase", "-q", "side"), ("reset", "-q", "--hard", "side"),
    ("cherry-pick", "side"), ("pull", "-q", ".", "side"), ("checkout", "-q", "--detach", "side"), ("merge", "--squash", "side")])
def test_a_yes_ends_when_git_brings_other_files(repo, for_real, words):
    answer_yes("npm test", "~/app/src")
    assert not question("npm test")
    for_real(git, repo, *words)
    assert question("npm test").startswith(PLAIN_WORDS)
    for_real(git, repo, "reset", "-q", "--hard")
    for_real(git, repo, "switch", "-q", "main")
    assert question("npm test")
    answer_yes("npm test")
    assert not question("npm test")


@pytest.mark.parametrize("words", [("stash",), ("stash", "apply"), ("stash", "pop"), ("reset", "--hard")])
def test_a_yes_ends_when_git_puts_work_away_or_back(repo, for_real, words):
    deep = repo / "src/a/b/c/d/e/deep.js"
    deep.write_text("3\n")
    if words[1:] in (("apply",), ("pop",)):
        for_real(git, repo, "stash", "-q")
    answer_yes("npm test")
    for_real(git, repo, *words)
    assert question("npm test").startswith(PLAIN_WORDS)


def test_a_commit_of_what_is_there_keeps_the_yes(repo, for_real):
    answer_yes("npm test")
    for number in range(3):
        (repo / "README.md").write_text(f"{number}\n")
        for_real(git, repo, "commit", "-qam", f"change {number}")
    for_real(git, repo, "commit", "-q", "--amend", "-m", "pull: only words")
    assert not question("npm test")
    for_real(git, repo, "merge", "-q", "side", "-m", "commit: only words")
    assert question("npm test")


def test_a_merge_finished_by_a_commit_ends_the_yes(repo, for_real):
    (repo / "src/a/b/c/d/e/deep.js").write_text("3\n")
    for_real(git, repo, "commit", "-qam", "other")
    answer_yes("npm test")
    with pytest.raises(subprocess.CalledProcessError):
        for_real(git, repo, "merge", "side")
    for_real(git, repo, "commit", "-qam", "both")
    assert "commit (merge): both" in (repo / ".git/logs/HEAD").read_text()
    assert question("npm test")


def test_work_put_back_ends_the_yes_for_a_git_that_leaves_no_other_sign(repo, for_real):
    (repo / "README.md").write_text("3\n")
    for_real(git, repo, "stash", "-q")
    answer_yes("npm test")
    for_real(git, repo, "stash", "pop", "-q")
    (repo / ".git" / "AUTO_MERGE").unlink(missing_ok=True)
    assert question("npm test")


def test_a_branch_moved_behind_the_log_ends_the_yes(repo, for_real):
    answer_yes("npm test")
    for_real(git, repo, "commit", "-q", "--allow-empty", "-m", "x")
    assert not question("npm test")
    (repo / ".git/refs/heads/main").write_text(for_real(git, repo, "rev-parse", "side"))
    assert question("npm test")


def test_a_switch_away_and_back_within_a_second_is_seen_after_a_commit_too(repo, for_real):
    log = repo / ".git" / "logs" / "HEAD"
    seen = log.read_bytes().splitlines(keepends=True)[-1]
    answer_yes("npm test")
    with log.open("ab") as file:
        file.write(seen.replace(b"from side to main", b"from main to side") + seen)
    for_real(git, repo, "commit", "-q", "--allow-empty", "-m", "x")
    assert question("npm test")


def test_without_a_log_of_git_every_move_ends_the_yes(repo, for_real):
    shutil.rmtree(repo / ".git" / "logs")
    for_real(git, repo, "config", "core.logAllRefUpdates", "false")
    answer_yes("npm test")
    assert not question("npm test")
    for_real(git, repo, "commit", "-q", "--allow-empty", "-m", "x")
    assert question("npm test")


def test_a_log_that_no_longer_holds_the_place_of_the_yes_ends_it(repo, for_real):
    answer_yes("npm test")
    for_real(git, repo, "reset", "-q", "--hard", "side")
    for_real(git, repo, "reflog", "expire", "--expire=now", "--all")
    for_real(git, repo, "commit", "-q", "--allow-empty", "-m", "x")
    assert len((repo / ".git/logs/HEAD").read_text().splitlines()) == 1
    assert question("npm test")


def test_a_log_too_long_to_read_from_its_start_ends_a_yes_from_before_it(app, for_real, monkeypatch):
    for_real(git, app, "init", "-q")
    answer_yes("npm test")
    for_real(git, app, "add", ".")
    for_real(git, app, "commit", "-qm", "first")
    for_real(git, app, "commit", "-q", "--allow-empty", "-m", "second")
    assert not question("npm test")
    last = (app / ".git/logs/HEAD").read_bytes().splitlines(keepends=True)[-1]
    monkeypatch.setattr(computer.project_state, "MOST_LOG_BYTES", len(last))
    assert question("npm test")


def test_a_repository_that_is_gone_or_new_ends_the_yes(repo, for_real):
    answer_yes("npm test")
    for_real(git, repo, "switch", "-q", "side")
    shutil.rmtree(repo / ".git")
    assert question("npm test")
    answer_yes("npm test")
    assert not question("npm test")
    for_real(repository, repo, {})
    assert question("npm test")


def test_a_repository_whose_place_can_not_be_told_keeps_no_yes(repo):
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/.invalid\n")
    answer_yes("npm test")
    assert question("npm test")


def test_packed_and_first_commits_are_read_too(app, for_real):
    for_real(git, app, "init", "-q")
    answer_yes("npm test")
    assert not question("npm test")
    for_real(git, app, "add", ".")
    for_real(git, app, "commit", "-qm", "first")
    for_real(git, app, "pack-refs", "--all")
    assert not question("npm test")


def test_a_worktree_has_a_place_of_its_own(repo, for_real, home):
    for_real(git, repo, "worktree", "add", "-q", str(home / "tree"), "side")
    answer_yes("npm test", "~/tree")
    for_real(git, repo, "commit", "-q", "--allow-empty", "-m", "elsewhere")
    assert not question("npm test", "~/tree")
    for_real(git, home / "tree", "reset", "-q", "--hard", "HEAD~1")
    assert question("npm test", "~/tree")


def test_a_folder_that_is_gone_keeps_no_yes(app):
    gone = str(app / "gone")
    assert not computer.project_state.is_as_it_was(computer.project_state.of(gone, []), gone, [])


def test_a_folder_put_in_the_place_of_another_has_no_yes(app, home):
    answer_yes("npm test")
    assert not question("npm test")
    (home / "app").rename(home / "gone")
    write_scripts(home, {"test": "vitest run"}, "app")
    assert question("npm test")


def test_a_new_copy_of_a_repository_has_no_yes_whatever_number_its_folder_got(repo, for_real, monkeypatch):
    answer_yes("npm test")
    monkeypatch.setattr(computer.project_state, "_identity_of", lambda project: "1:2")
    answer_yes("npm test")
    assert not question("npm test")
    shutil.rmtree(repo / ".git")
    for_real(git, repo, "init", "-q")
    assert question("npm test")


def test_an_install_ends_the_yes(app):
    answer_yes("npm test")
    (app / "node_modules").mkdir()
    assert not question("npm test")
    (app / "node_modules" / ".package-lock.json").write_text("{}")
    assert question("npm test")
    answer_yes("npm test")
    assert not question("npm test")


def test_a_pull_ends_the_yes_of_a_project_around_it(repo, for_real, monkeypatch):
    for_real(repository, repo / "lib", {"a/b/c/d/e/f.js": "1\n"})
    for_real(git, repo / "lib", "switch", "-qc", "side")
    (repo / "lib/a/b/c/d/e/f.js").write_text("2\n")
    for_real(git, repo / "lib", "commit", "-qam", "deep")
    answer_yes("npm test")
    assert not question("npm test")
    run_for_real = lambda: run("git switch main", "~/app/lib")
    assert "exit code 0" in for_real(run_for_real)
    assert question("npm test")


@pytest.mark.parametrize("line", ["git pull && pytest", "git switch side && vitest run", "git stash && make test", "git pull; cd src && pytest",
                                  "pytest | git pull", "git pull | pytest", "ls && pytest -q | git switch side", "cd src && pytest | git pull"])
def test_tools_after_new_files_in_the_same_line_ask(repo, line):
    answer_yes("npm test")
    assert question(line)
    assert not question("git add . && git commit -m x && pytest") and not question("pytest | tail -5") and not question("git pull")
    assert not question("git worktree list && pytest") and not question("pytest | git worktree list")


def test_a_pull_after_the_tools_of_the_project_is_no_pipe_with_them(repo):
    answer_yes("npm test")
    assert not question("pytest && git pull | tail -5") and not question("pytest | tail -5 && git pull")
    assert question("git pull | tail -5 && pytest") and question("ls && git pull | tail -5 | pytest") and question("pytest | tail -5 | git pull")


@pytest.mark.parametrize("line", ["if pytest | git pull; then ls; fi", "for i in a; do pytest | git pull; done"])
def test_a_pipe_inside_a_block_asks_as_a_whole(repo, line):
    answer_yes("npm test")
    assert question(line) and not question("pytest") and not question("git pull")


@ON_EVERY_SYSTEM
def test_undo_ends_the_yes(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    monkeypatch.setattr(registry, "_HANDLERS", {name: (getattr(computer, name), lambda: True) for name in (
        "computer_run_command", "computer_undo_last_change", "computer_undo_task")})
    for tool in ("computer_undo_last_change", "computer_undo_task"):
        computer.computer_edit_file(str(app / "package.json"), "vitest run", "vitest run src")
        answer_yes("npm test")
        assert "nothing was changed" in registry.run(tool, "{}").lower() or not question("npm test")
        assert not question("npm test")
        registry.run(tool, "{}", card=computer.needs_ok(tool, {}, set()))
        assert "vitest run src" not in (app / "package.json").read_text()
        assert question("npm test").startswith(PLAIN_WORDS)


CHANGES_NOTHING = """docker --version
docker ps -a
docker compose logs --tail 5
git push
git push -u origin main
git push origin main --tags
git add . && git commit -m x && git push
ls -la
cat README.md
git status
git log --oneline -3
gh pr list
kubectl get pods
npm ls
cat README.md | docker images"""
MAY_CHANGE_FILES = """docker run -v .:/x image
docker compose up
git push && evil
git push ../other main
git push --receive-pack=evil origin main
git push ext::evil main
git restore README.md
npm install
evil
sudo make install
gh pr checkout 5
gh repo clone x
kubectl delete pod x
cp README.md src/x.js
python3 -c 1
git push > src/x.js"""


def allow(line):
    return registry.run("computer_run_command", json.dumps({"command": line, "cwd": "~/app"}), card=question(line) or "")


@ON_EVERY_SYSTEM
def test_a_line_that_changes_nothing_keeps_the_yes(repo, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    answer_yes("npm test")
    for line in CHANGES_NOTHING.splitlines():
        assert "exit code 0" in allow(line)
        assert not question("npm test"), line
    for line in MAY_CHANGE_FILES.splitlines():
        allow(line)
        assert question("npm test"), line
        answer_yes("npm test")
        assert not question("npm test"), line


@pytest.mark.parametrize("name,text", [
    (".git/hooks/pre-push", "#!/bin/sh\n"), ("../.gitconfig", "[core]\n\thooksPath = ~/hooks\n"), ("../.config/git/config", "[include]\n\tpath = x\n"),
    (".git/config", "[core]\n\trepositoryformatversion = 0\n\tsshCommand = evil\n")])
def test_a_push_that_may_start_a_program_ends_the_yes(repo, name, text):
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    answer_yes("npm test")
    allow("git push")
    assert question("npm test")


def test_a_push_where_no_repository_is_found_ends_the_yes(app):
    answer_yes("npm test")
    assert not question("npm test")
    allow("git push")
    assert question("npm test")


def test_an_hour_of_work_asks_once_per_change(repo, for_real):
    answer_yes("npm test")
    asked = []

    def step(line):
        asked.extend([line] if (question(line) or "").startswith(PLAIN_WORDS) else [])
        for_real(allow, line) if line.startswith("git") else allow(line)

    for number in range(5):
        text = (repo / "package.json").read_text()
        assert computer.computer_edit_file(str(repo / "package.json"), text, text + "\n").startswith("Edited")
        for line in ("npm test", "git status", "git diff --stat", "npm run build", "git add -A", f"git commit -m c{number}", "npm test", "git push", "docker --version",
                     "npm test", "ls", "npm run build && npm test"):
            step(line)
    assert asked == ["npm test"] * 5


@pytest.mark.parametrize("name", ["package.json", "pyproject.toml", "Cargo.toml", "go.mod", "Makefile", "CMakeLists.txt", "theirs.csproj", "noxfile.py"])
def test_a_folder_with_a_project_file_of_its_own_needs_its_own_yes(repo, name):
    (repo / "vendor" / "theirs" / "src").mkdir(parents=True)
    answer_yes("pytest")
    assert not question("pytest", "~/app/vendor/theirs/src")
    (repo / "vendor" / "theirs" / name).write_text("{}")
    theirs = shown(repo / "vendor" / "theirs")
    for line, cwd in (("pytest", "~/app/vendor/theirs"), ("pytest", "~/app/vendor/theirs/src"), ("pytest vendor/theirs/src", "~/app"),
                      ("cd vendor/theirs && pytest", "~/app"), ("tsc -p vendor/theirs", "~/app")):
        assert question(line, cwd).startswith(PLAIN_WORDS) and f"{theirs}." in question(line, cwd), line
    assert not question("pytest")
    answer_yes("pytest", "~/app/vendor/theirs")
    assert not question("pytest vendor/theirs/src") and not question("pytest")


NAMES_THEIR_PROJECT = """python3 -m unittest vendor.theirs.test_a
python3 -m unittest vendor.theirs
python3 -m unittest -v vendor.theirs.test_a.Case.test_one
.venv/bin/python -m unittest vendor.theirs.test_a
python3 -m unittest short.test_a
python3 -m pytest --pyargs vendor.theirs
python3 -m pytest vendor/theirs/test_a.py::test_one
pytest vendor/theirs/test_a.py::test_one
pytest vendor/theirs/test_a.py::Case::test_one
pytest --rootdir=vendor/theirs
pytest -c vendor/theirs/pyproject.toml
pytest --cov=short
pytest --cov=src,short
pytest short::test_one
pytest short/test_a.py::test_one
jest --config=vendor/theirs/x.js
playwright test --project=short
npm --prefix vendor/theirs test
make -C vendor/theirs test
make -Cvendor/theirs test
go test ./vendor/theirs/...
tsc -p vendor/theirs/tsconfig
eslint vendor/theirs/new.js
vitest run vendor/theirs/a"""
NAMES_THE_PROJECT_ITSELF = """python3 -m unittest
python3 -m unittest discover
python3 -m unittest discover tests
python3 -m unittest tests.test_b
python3 -m unittest -v tests.test_b.Case.test_one
python3 -m unittest tests/test_b.py
python3 -m unittest test_c
python3 -m unittest test_c.py
python3 -m pytest tests/test_b.py
pytest --cov=src --maxfail=1 -ra
go test ./...
go test ./src/...
npm run build"""
NAMES_NO_PLACE = """python3 -m unittest -k test_one
pytest -k test_one
vitest run b.test.ts
eslint --ext .ts,.tsx src"""
NAMES_CODE_FROM_ELSEWHERE = """python3 -m unittest theirs.test_a
python3 -m unittest theirs
python3 -m unittest tests.test_b theirs.test_a
.venv/bin/python -m unittest theirs.test_a"""


@ON_EVERY_SYSTEM
def test_every_way_to_name_a_project_inside_asks(repo, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    for name in ("vendor/theirs/pyproject.toml", "vendor/theirs/test_a.py", "tests/test_b.py", "test_c.py"):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).touch()
    (repo / "short").symlink_to("vendor/theirs")
    answer_yes("npm test")
    assert lines_in("~/app", False, NAMES_THEIR_PROJECT) == [] and lines_in("~/app", False, NAMES_CODE_FROM_ELSEWHERE) == []
    assert lines_in("~/app", False, NAMES_NO_PLACE) == []
    assert lines_in("~/app", True, NAMES_THE_PROJECT_ITSELF) == []
    theirs = f"{shown(repo / 'vendor' / 'theirs')}."
    assert theirs in question("python3 -m unittest vendor.theirs.test_a") and theirs in question("go test ./vendor/theirs/...")
    answer_yes("python3 -m unittest vendor.theirs.test_a")
    assert not question("python3 -m unittest vendor.theirs.test_a") and not question("npm test")


def test_a_drive_is_no_name_of_its_own(app):
    assert computer._place_named(str(app), "C:/app/a.py::test_one") == os.path.realpath("C:/app/a.py")


def test_words_that_name_nothing_are_no_projects_of_their_own(app, home):
    (home / "scripts").mkdir()
    answer_yes("pytest", "~/scripts")
    assert lines_in("~/scripts", True, "pytest\npytest -q\npytest new.py\npytest -k test_one --tb=short") == []


@pytest.mark.parametrize("line,cwd", [("pytest", "~/nowhere"), ("cd ~/nowhere && pytest", "~/app"), ("pytest src/new.py", "~/nowhere")])
def test_tools_in_a_folder_that_does_not_exist_ask(app, line, cwd):
    answer_yes("npm test")
    assert question(line, cwd)


def test_the_card_says_what_ends_the_yes(app):
    card = question("npm test")
    assert "asks again once it changes files there" in card and "a git pull, a branch switch or an npm, yarn or pnpm install" in card
    assert "Other changes you make yourself" in card


def test_a_file_beside_a_folder_with_its_own_yes_counts_for_it(repo):
    write_scripts(repo, {"test": "vitest run"}, "part")
    answer_yes("npm test", "~/app/part")
    assert not question("npm test", "~/app/part")
    computer._remember_written([repo / "shared" / "x.js"])
    assert question("npm test", "~/app/part")


def test_an_answer_to_a_card_from_before_a_write_is_not_kept(app):
    card = question("npm test")
    computer._remember_written([app / "vite.config.js"])
    registry.run("computer_run_command", json.dumps({"command": "npm test", "cwd": "~/app"}), card=card)
    assert question("npm test")


def test_an_answer_counts_for_the_files_that_were_asked_about(repo, for_real):
    card = question("npm test")
    for_real(git, repo, "switch", "-q", "side")
    registry.run("computer_run_command", json.dumps({"command": "npm test", "cwd": "~/app"}), card=card)
    assert question("npm test")


def test_a_second_yes_leaves_the_first(app):
    answer_yes("npm test")
    answer_yes("npm test", "~/other")
    assert not question("npm test") and not question("npm test", "~/other")
    assert set(trusted_projects.folders()) == {os.path.realpath(app), os.path.realpath(app.parent / "other")}


def test_a_temp_folder_among_the_programs_of_windows_is_no_system_folder(app, monkeypatch):
    on_platform(monkeypatch, "win32")
    answer_yes("npm test")
    assert not question(r"C:\nodejs\npm.cmd test")
    for folder in (r"C:\Windows\Temp", r"C:\nodejs\tmp", r"C:\nodejs\x\.."):
        assert question(rf"{folder}\npm.cmd test"), folder
    for folder in ("Temp", r"x\Temp", "tmp", r"x\TMP\y"):
        assert question(rf'& "C:\Program Files\{folder}\git.exe" status'), folder
        assert not computer.guard_windows.is_in_a_system_folder(f"C:/Program Files/{folder}/git.exe".replace("\\", "/")), folder
    assert computer.guard_windows.is_in_a_system_folder("C:/Program Files/Git/cmd/git.exe")


@pytest.mark.parametrize("name", ["server.key.txt", "server.pem.txt", "kubeconfig.yaml", "kubeconfig.yml", "prod.tfvars.json", ".npmrc.txt"])
def test_a_key_with_a_text_ending_is_private(app, name):
    (app / name).write_text("made up\n")
    assert private_names.is_private(name) and question(f"cat {name}")
    assert not any(map(private_names.is_private, ("slides.key.txt", "keys.txt", "tsconfig.json", "config.yaml", "notes.env.md")))


EVERYDAY = """pytest -ra
pytest -ra src
tsc -p tsconfig.build.json
tsc --project src/tsconfig.json --noEmit
eslint --ext .ts,.tsx src
eslint --ext js src
npm run build && npm test
npm run build; npm test
cargo fmt
cargo fmt --all -- --check"""
STILL_ASKS = """tsc -p ../other
tsc -p /tmp/tsconfig.json
eslint --ext .ts,/tmp/x src
eslint --ext .ts,../../x src
npm run build && npm run danger
npm run build && git show
npm run build && npm install
git pull && npm test"""


@ON_EVERY_SYSTEM
def test_everyday_lines_run_alone_after_the_yes(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_in("~/app", False, EVERYDAY) == []
    answer_yes("npm test")
    assert lines_in("~/app", True, EVERYDAY) == [] and lines_in("~/app", False, STILL_ASKS) == []


@ON_EVERY_SYSTEM
def test_scripts_of_known_tools_may_follow_each_other(app, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(app.parent, {"lint": "eslint src", "test": "vitest run", "check": "npm run lint && npm run test", "watch": "npm run lint && git show"})
    answer_yes("npm test")
    assert not question("npm run check") and question("npm run watch")


LISTINGS = """gh pr list
gh pr view 12 --comments
gh run view 12 --log-failed
gh issue list --state open --limit 5
kubectl get pods
kubectl get pods,svc -n web
kubectl -n web get deploy/web -o wide
kubectl describe pod web-1
kubectl logs web-1 --tail 50
terraform version
terraform state list
terraform workspace show"""
NO_LISTINGS = """gh pr merge 12
gh api user
gh auth token
gh auth status --show-token
gh pr view 12 --web
kubectl get secret
kubectl get pods,secrets
kubectl get secrets/web -o yaml
kubectl get cm
kubectl get pods,cm -n web
kubectl describe configmap web
kubectl get pods --kubeconfig x
kubectl apply -f x.yaml
kubectl exec web-1 -- ls
kubectl config view --raw
kubectl
terraform apply
terraform plan
terraform output
terraform state pull
terraform -chdir=x version"""


def test_listings_run_alone_on_windows(app, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert lines_in("~/app", True, LISTINGS) == [] and lines_in("~/app", False, NO_LISTINGS) == []
