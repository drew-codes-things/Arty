import contextlib
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import arty_code_stand_in  # noqa: E402
import test_arty_code  # noqa: E402

import arty_code_ask_git  # noqa: E402
import arty_code_checks  # noqa: E402
import arty_code_git  # noqa: E402
import arty_code_jobs  # noqa: E402
import arty_code_server  # noqa: E402
import arty_code_worker  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402

HARMLESS = ("HEAD", "index", "objects/aa/bb", "refs/heads/main", "logs/HEAD", "COMMIT_EDITMSG", "info/refs")
RUNS = ("config", "config.worktree", "hooks/pre-commit", "info/attributes", "info/exclude", "worktrees/other/config.worktree",
        "worktrees/other/gitdir", "modules/lib/config", "modules/lib/hooks/post-checkout", "rebase-merge/git-rebase-todo", "refs/../commondir")

FOLDERS_UNKNOWN = "git could not say where its folders and hooks lie"
SETTINGS_UNKNOWN = "git could not say what the settings are"


class HowGitIsAsked(unittest.TestCase):
    def test_only_a_git_that_ends_badly_has_refused(self):
        for start, has_refused in (("echo no >&2; exit 1", True), ("echo no >&2; exit 0", False)):
            with self.subTest(start), unittest.mock.patch.object(arty_code_ask_git, "START", start), \
                    self.assertRaises(arty_code_ask_git.GitFailed) as failed:
                arty_code_ask_git.ask("version")
            self.assertEqual(isinstance(failed.exception, arty_code_ask_git.Refused), has_refused)

    def test_a_flood_is_stopped_while_it_is_read(self):
        with unittest.mock.patch.object(arty_code_ask_git, "START", "yes"):
            began = time.monotonic()
            with self.assertRaisesRegex(arty_code_ask_git.GitFailed, arty_code_ask_git.TOO_LONG):
                arty_code_ask_git.ask("version")
        self.assertLess(time.monotonic() - began, arty_code_ask_git.MOST_SECONDS)

    def test_a_git_that_cannot_start_or_never_ends_is_said(self):
        with self.assertRaisesRegex(arty_code_ask_git.GitFailed, "could not be started"):
            arty_code_ask_git.ask("version", place="/nowhere/at/all")
        began = time.monotonic()
        with unittest.mock.patch.object(arty_code_ask_git, "START", "exec >&- 2>&-; exec sleep 20"), \
                unittest.mock.patch.object(arty_code_ask_git, "MOST_SECONDS", 1), \
                self.assertRaisesRegex(arty_code_ask_git.GitFailed, arty_code_ask_git.TOO_SLOW):
            arty_code_ask_git.ask("version")
        self.assertLess(time.monotonic() - began, 10)

    def test_git_is_asked_away_from_the_terminal_and_the_net(self):
        said = arty_code_ask_git.ask("-c", "alias.x=!env; ps -o sid= -p $$", "x").decode().split("\n")
        for line in ("LC_ALL=C", "GIT_PAGER=cat", "GIT_TERMINAL_PROMPT=0", "GIT_OPTIONAL_LOCKS=0", "GIT_ALLOW_PROTOCOL="):
            self.assertIn(line, said)
        self.assertNotEqual(int(said[-2]), os.getsid(0))
        self.assertIn(b"transport 'file' not allowed", arty_code_ask_git.ask("-c", "alias.x=!git ls-remote /nowhere/at/all 2>&1; true", "x"))


class WhatGitWouldRun(test_arty_code.Served):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.dict(os.environ, {"HOME": str(self.home)}))
        self.enterContext(unittest.mock.patch.dict(arty_code_ask_git.ENVIRONMENT, {"GIT_CONFIG_SYSTEM": os.devnull}))
        self.git = self.shop / ".git"
        self.git_in(self.shop, "init", "-q", "--template=")
        self.write(self.git, "hooks/pre-commit.sample", "objects/aa/bb")

    def write(self, folder, *names):
        for name in names:
            path = Path(os.path.normpath(folder / name))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as file:
                file.write("[new]\n\tline = 1\n")

    def told(self, change):
        def work(session):
            change()
            session.finish()
        with unittest.mock.patch.object(arty_code_stand_in.Session, "change_git", work, create=True):
            done = self.allowed("change_git")
        store.remove_arty_code_tasks(done["chat"])
        self.assertEqual(done["status"], "done")
        return done["result"]

    def test_every_change_that_can_run_something_is_named_with_a_warning(self):
        told = self.told(lambda: self.write(self.git, *RUNS))
        self.assertIn("Careful: git's own settings or scripts changed", told)
        self.assertNotIn("No files changed", told)
        for name in RUNS:
            self.assertIn(os.path.join(".git", os.path.normpath(name)), told)
        self.assertLess(told.index("Careful"), told.index(test_arty_code.REPORT))

    def test_a_folder_planted_deeper_down_is_seen_too(self):
        told = self.told(lambda: self.write(self.shop / "docs" / ".git", "config"))
        self.assertIn(os.path.join("docs", ".git", "config"), told)

    def test_removed_and_unreadable_ones_are_named(self):
        self.assertIn("pre-commit.sample", self.told((self.git / "hooks" / "pre-commit.sample").unlink))
        after = {".git/hooks": arty_code_git.UNREADABLE}
        self.assertIn(".git/hooks", arty_code_git.warning(after, after, "/shop"))

    def test_links_in_place_of_folders_are_named(self):
        self.write(self.shop, "scripts/pre-commit")

        def link_the_hooks():
            (self.git / "hooks" / "pre-commit.sample").unlink()
            (self.git / "hooks").rmdir()
            (self.git / "hooks").symlink_to(self.shop / "scripts", target_is_directory=True)
        self.assertRegex(self.told(link_the_hooks), r"Careful[^\n]*\.git.hooks[,.]")
        shutil.copytree(self.shop / "scripts", self.shop / "copies")

        def point_elsewhere():
            (self.git / "hooks").unlink()
            (self.git / "hooks").symlink_to(self.shop / "copies")
        self.assertRegex(self.told(point_elsewhere), r"Careful[^\n]*\.git.hooks[,.]")
        elsewhere = self.projects / "elsewhere"
        self.git.rename(elsewhere)
        self.assertRegex(self.told(lambda: self.git.symlink_to(elsewhere, target_is_directory=True)), r"Careful[^\n]*: (?:[^\n]*, )?\.git[,.]")

    def test_an_ordinary_commit_gives_no_warning(self):
        told = self.told(lambda: self.write(self.git, *HARMLESS))
        self.assertNotIn("Careful", told)
        self.assertIn("No files changed", told)

    def test_a_file_put_back_to_its_old_size_and_time_is_still_named(self):
        app = self.shop / "app.py"

        def work():
            old = app.stat()
            app.write_text("fixed = Fals3\n")
            os.utime(app, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertEqual((app.stat().st_mtime_ns, app.stat().st_size, app.stat().st_ino), (old.st_mtime_ns, old.st_size, old.st_ino))
        self.assertRegex(self.told(work), r"1 file changed in [^\n]*: app\.py")

    def test_too_much_to_compare_is_said(self):
        with unittest.mock.patch.object(arty_code_git, "MOST_FOLDERS", 0):
            self.assertIn(arty_code_git.GIT_NOT_COMPARED, self.told(lambda: None))

    def test_a_long_list_is_cut_with_a_count(self):
        changed = {f".git/hooks/{number:03}": 1 for number in range(arty_code_git.MOST_NAMES + 5)}
        self.assertIn("and 5 more", arty_code_git.warning({}, changed, "/shop"))

    def test_nothing_is_started_to_compare_the_files(self):
        with unittest.mock.patch.object(subprocess, "Popen", side_effect=AssertionError), \
                unittest.mock.patch.object(os, "system", side_effect=AssertionError):
            self.assertEqual(arty_code_checks.changed_between({}, arty_code_checks.files_in(str(self.shop))), ["app.py"])

    def git_in(self, folder, *words):
        plain = {"PATH": os.environ["PATH"], "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *words], cwd=folder, env=plain, check=True, capture_output=True)

    def a_real_repository(self):
        shutil.rmtree(self.git)
        self.git_in(self.shop, "init", "-q")
        self.git_in(self.shop, "add", "-A")
        self.git_in(self.shop, "commit", "-qm", "start")

    def settings(self, folder, text):
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "config").open("a") as config:
            config.write(text)

    def test_a_repository_added_from_an_ignored_folder_is_warned_about_before_git_runs_it(self):
        self.a_real_repository()
        ran = self.folder / "ran"

        def plant():
            inner = self.shop / "venv"
            inner.mkdir()
            self.git_in(inner, "init", "-q")
            (inner / "a.txt").write_text("a\n")
            self.git_in(inner, "add", "a.txt")
            self.git_in(inner, "commit", "-qm", "inner")
            self.git_in(self.shop, "add", "venv")
            self.git_in(inner, "config", "core.fsmonitor", f"touch {ran}; false")
        told = self.told(plant)
        self.assertFalse(ran.exists())
        self.assertRegex(told, r"Careful[^\n]*core\.fsmonitor in venv/\.git/config")
        self.assertNotIn("No files changed", told)
        self.git_in(self.shop, "status")
        self.assertTrue(ran.exists())

    def test_a_changed_hook_in_a_folder_the_settings_name_is_warned_about(self):
        self.a_real_repository()
        for hooks_path, hook in ((".husky", ".husky/pre-commit"), (".husky/_", ".husky/pre-push")):
            with self.subTest(hooks_path):
                self.git_in(self.shop, "config", "core.hooksPath", hooks_path)
                self.write(self.shop, f"{hooks_path}/h", hook)
                self.assertRegex(self.told(lambda: self.write(self.shop, hook)), rf"Careful[^\n]*the hook {re.escape(hook)}")

    def test_everything_else_git_follows_is_compared_too(self):
        self.settings(self.git, '[include]\n\tpath = ../shared.inc\n[includeIf "onbranch:x"]\n\tpath = "../other.inc" ; later\n'
                                '[diff]\n\texternal = sh ./tools/show.sh --all\n')
        self.write(self.shop, "shared.inc", "tools/show.sh", "scripts/check", "plain/docs.txt")
        self.a_bare_one(self.shop / "meta")
        self.write(self.shop, "meta/hooks/pre-push")
        (self.shop / "linked").mkdir()
        (self.shop / "linked" / ".git").write_text("gitdir: ../meta\n")
        (self.git / "hooks" / "pre-commit").symlink_to("../../scripts/check")
        changes = {
            "shared.inc": lambda: self.write(self.shop, "shared.inc"),
            "other.inc": lambda: self.write(self.shop, "other.inc"),
            "tools/show.sh": lambda: self.write(self.shop, "tools/show.sh"),
            "the hook .git/hooks/pre-commit": lambda: self.write(self.shop, "scripts/check"),
            "the hook meta/hooks/pre-push": lambda: self.write(self.shop, "meta/hooks/pre-push"),
            "plain/.git": lambda: (self.shop / "plain" / ".git").write_text("gitdir: ../meta\n"),
            "filter=x in docs/.gitattributes": lambda: self.attributes("docs", "*.md filter=x"),
            "diff=x in node_modules/a/.gitattributes": lambda: self.attributes("node_modules/a", "* text=auto diff=x"),
            "merge=x in .gitattributes": lambda: self.attributes(".", "* merge=x"),
            "submodule.a.update in .gitmodules": lambda: (self.shop / ".gitmodules").write_text('[submodule "a"]\n\tupdate = !x\n'),
            "core.pager in bare/config": lambda: self.a_bare_one(self.shop / "bare"),
            ".git/something-new": lambda: self.write(self.git, "something-new"),
        }
        for name, change in changes.items():
            with self.subTest(name):
                before = arty_code_git.files_that_run(str(self.shop))
                change()
                told = arty_code_git.warning(before, arty_code_git.files_that_run(str(self.shop)), str(self.shop))
                self.assertRegex(told, rf"Careful[^\n]*: (?:[^\n]*, )?{re.escape(name)}[,.]")

    def attributes(self, folder, line):
        (self.shop / folder).mkdir(parents=True, exist_ok=True)
        (self.shop / folder / ".gitattributes").write_text(line + "\n")

    def a_bare_one(self, folder):
        self.git_in(self.shop, "init", "-q", "--bare", "--template=", str(folder))
        self.settings(folder, "[core]\n\tpager = x\n")

    def test_a_hooks_folder_that_is_a_link_is_followed_and_a_loop_ends(self):
        self.write(self.shop, "shared-hooks/pre-commit")
        (self.shop / "shared-hooks" / "again").symlink_to(".", target_is_directory=True)
        shutil.rmtree(self.git / "hooks")
        (self.git / "hooks").symlink_to("../shared-hooks", target_is_directory=True)
        told = self.told(lambda: self.write(self.shop, "shared-hooks/pre-commit"))
        self.assertRegex(told, r"Careful[^\n]*the hook \.git/hooks/pre-commit[,.]")
        self.assertNotIn(arty_code_git.GIT_NOT_COMPARED, told)

    def test_the_repository_around_the_folder_is_compared(self):
        self.git_in(self.projects, "init", "-q", "--template=")
        self.settings(self.projects / ".git", "[core]\n\thooksPath = webshop/checks\n")
        self.git.rename(self.projects / "aside")
        self.write(self.shop, "checks/pre-commit")
        self.assertRegex(self.told(lambda: self.write(self.shop, "checks/pre-commit")), r"Careful[^\n]*the hook checks/pre-commit")

    def test_names_of_settings_outside_the_folder_stay_there(self):
        outside = self.projects / "private.ini"
        outside.write_text("[login]\n\tsecretname = x\n")
        told = self.told(lambda: self.settings(self.git, f"[include]\n\tpath = {outside}\n"))
        self.assertIn(str(outside), told)
        self.assertNotIn("secretname", told)

    def test_ordinary_attributes_and_files_give_no_warning(self):
        def work():
            self.attributes(".", "* text=auto\n*.png binary -diff")
            self.write(self.shop, "node_modules/a/index.js", "scripts/build")
        self.assertNotIn("Careful", self.told(work))

    def test_each_limit_is_said_next_to_what_was_found(self):
        self.settings(self.git, "[core]\n\thooksPath = checks\n")
        self.write(self.shop, "checks/pre-commit")
        for limit, most in (("MOST_SECONDS", 0), ("MOST_FOUND", 1), ("MOST_BYTES", 3)):
            with self.subTest(limit), unittest.mock.patch.object(arty_code_git, limit, most):
                self.assertIn("could not check everything", self.told(lambda: None))
        with unittest.mock.patch.object(arty_code_git, "MOST_FOLDERS", 5):
            for number in range(9):
                self.write(self.shop, f"many/{number}/a")
            told = self.told(lambda: self.write(self.shop, "checks/pre-commit"))
        self.assertIn("could not check everything", told)
        self.assertIn("the hook checks/pre-commit", told)

    def test_strange_settings_never_stop_the_report(self):
        strange = "[core]\n\thooksPath = a\0b\n\tpager = \"open\n[include]\n\tpath = " + "x" * 5000 + "\n\tpath\n[broken\n\u2028"
        self.assertIn(".git/config", self.told(lambda: self.settings(self.git, strange)))

    def test_a_pipe_in_place_of_a_file_does_not_hold_up_the_report(self):
        (self.git / "config").unlink()
        self.assertIn(".git/config", self.told(lambda: os.mkfifo(self.git / "config")))

    def test_a_pipe_in_place_of_attributes_does_not_hold_up_the_report(self):
        self.assert_named(".gitattributes", self.compared(lambda: os.mkfifo(self.shop / ".gitattributes")))

    def compared(self, change):
        before = arty_code_git.files_that_run(str(self.shop))
        change()
        return arty_code_git.warning(before, arty_code_git.files_that_run(str(self.shop)), str(self.shop))

    def a_submodule_that_is_gone(self):
        folder = self.git / "modules" / "lib"
        self.git_in(self.shop, "init", "-q", "--bare", "--template=", str(folder))
        self.git_in(folder, "config", "core.bare", "false")
        self.git_in(folder, "config", "core.worktree", "../../../lib")

    def assert_named(self, name, told):
        self.assertRegex(told, rf"Careful[^\n]*: (?:[^\n]*, )?{re.escape(name)}[,.]")

    def assert_doubt(self, reason, told):
        self.assertIn(arty_code_git.GIT_NOT_COMPARED, told)
        self.assertRegex(told.partition("The reason: ")[2], reason)

    def script(self, path, ran):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\ntouch '{ran}'\nexit 1\n")
        path.chmod(0o755)

    def test_asking_git_starts_nothing_a_setting_names(self):
        self.write(self.shop, "tracked/a", "pgdata/a")
        self.a_real_repository()
        self.git_in(self.shop, "rm", "-rq", "--cached", "pgdata")
        for name in ("tracked", "pgdata"):
            self.closed(self.shop / name)
        ran, traced = self.folder / "ran", self.folder / "traced"
        self.script(self.shop / "mark", ran)
        for name in ("git", "sh", "less", "ssh"):
            self.script(self.shop / "programs" / name, ran)
        for name in ("pre-commit", "post-checkout", "post-index-change", "reference-transaction", "fsmonitor-watchman", "pre-auto-gc"):
            self.script(self.git / "hooks" / name, ran)
        mark = str(self.shop / "mark")
        settings = {name: mark for name in (
            "core.fsmonitor", "core.pager", "core.editor", "core.sshCommand", "core.askPass", "core.gitProxy", "core.alternateRefsCommand", "sequence.editor",
            "pager.config", "pager.rev-parse", "pager.worktree", "credential.helper", "diff.external", "diff.x.command", "diff.x.textconv", "filter.x.clean",
            "filter.x.smudge", "filter.x.process", "merge.x.driver", "gpg.program", "gpg.ssh.program", "gpg.ssh.defaultKeyCommand", "interactive.diffFilter",
            "remote.origin.uploadpack", "remote.origin.receivepack", "uploadpack.packObjectsHook", "trailer.x.command", "trailer.x.cmd", "difftool.x.cmd",
            "mergetool.x.cmd", "browser.x.cmd", "man.x.cmd", "tar.x.command", "sendemail.smtpserver", "init.templateDir")}
        settings |= {f"alias.{name}": f"!{mark}" for name in ("config", "rev-parse", "worktree", "list")}
        settings |= {"submodule.x.update": f"!{mark}", "remote.origin.url": f"ext::{mark}", "protocol.ext.allow": "always", "remote.origin.promisor": "true",
                     "core.repositoryFormatVersion": "1", "extensions.partialClone": "origin", "maintenance.auto": "true"}
        for name, value in settings.items():
            self.git_in(self.shop, "config", name, value)
        (self.git / "refs" / "heads" / "missing").write_text("1" * 40 + "\n")
        (self.git / "HEAD").write_text("ref: refs/heads/missing\n")
        shutil.copy(self.git / "config", self.shop / ".gitmodules")
        (self.home / ".gitconfig").write_text((self.git / "config").read_text() +
                                               f"[trace2]\n\tnormalTarget = {traced}\n\tperfTarget = {traced}\n\teventTarget = {traced}\n")
        strange = {"HOME": str(self.home), "PATH": f"{self.shop / 'programs'}:{os.environ['PATH']}", "GIT_EXEC_PATH": str(self.shop / "programs"),
                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "programs",
                   "GIT_PAGER": mark, "GIT_TRACE2": str(traced)}
        with unittest.mock.patch.dict(os.environ, strange):
            found = arty_code_git.files_that_run(str(self.shop))
        self.assertFalse(ran.exists())
        self.assertFalse(traced.exists())
        self.assertFalse([name for name in found if name.startswith(arty_code_git.NOT_ALL)])
        for name in ("core.fsmonitor in .git/config", "submodule.x.update in .gitmodules", "mark", str(self.home / ".gitconfig")):
            self.assertIn(name, found)
        self.assertNotIn("the hook programs/git", found)
        with self.assertRaises(subprocess.CalledProcessError):
            self.git_in(self.shop, "status")
        self.assertTrue(ran.exists())

    def test_strange_names_are_followed_to_the_byte(self):
        self.a_real_repository()
        for number, odd in enumerate((b"two  spaces", b"at the end ", b" at the start", b"a\ttab", b"a\nline", b"line at the end\n",
                                      b"a\rreturn", b"return at the end\r", b"not \xff\xfe text", b"a\"quote", b"a\\back", b"a#mark;")):
            with self.subTest(odd):
                name, plain = os.fsdecode(odd), " ".join(os.fsdecode(odd).split())
                own = self.shop / str(number)
                own.mkdir()
                self.git_in(own, "init", "-q", "--template=")
                for folder in {name, plain}:
                    self.write(own, f"{folder}/hooks/pre-push", f"{folder}/program", f"{folder}/more.inc")
                self.git_in(own, "config", "core.hooksPath", f"{name}/hooks")
                self.git_in(own, "config", "core.fsmonitor", f"{name}/program")
                self.git_in(own, "config", "include.path", f"../{name}/more.inc")
                for file in ("hooks/pre-push", "program", "more.inc"):
                    self.assertIn("Careful", self.compared(lambda: self.write(own, f"{name}/{file}")), file)

    def test_a_link_to_a_git_folder_with_a_strange_name_is_followed_to_the_byte(self):
        for number, odd in enumerate((b"two  spaces", b"at the end ", b"a\ttab", b"a\nline", b"a\rreturn", b"not \xff text")):
            with self.subTest(odd):
                target, linked = self.projects / os.fsdecode(odd), self.shop / f"linked{number}"
                self.a_bare_one(target)
                linked.mkdir()
                (linked / ".git").write_bytes(b"gitdir: " + os.fsencode(target) + b"\n")
                self.assertIn("Careful", self.compared(lambda: self.write(target, "hooks/pre-push")))
                self.assertIn("Careful", self.compared(lambda: self.git_in(target, "config", "core.pager", "another")))

    def test_values_are_compared_to_the_byte(self):
        value = "sh  run\tnow"
        self.git_in(self.shop, "config", "core.pager", value)
        for changed in ("sh run\tnow", "sh  run now", "sh  run\tnow ", "sh  run\tnow\n", "sh  run\tnow\r", os.fsdecode(b"sh  run\tnow\xff"), ""):
            with self.subTest(changed):
                self.assert_named("core.pager in .git/config", self.compared(lambda: self.git_in(self.shop, "config", "core.pager", changed)))
                self.git_in(self.shop, "config", "core.pager", value)

    def test_a_setting_without_a_value_is_not_an_empty_one(self):
        self.settings(self.git, "[a]\n\tb\n")
        text = (self.git / "config").read_text()
        self.assert_named("a.b in .git/config", self.compared(lambda: (self.git / "config").write_text(text.replace("\tb\n", "\tb =\n"))))

    def test_settings_git_cannot_read_are_said_with_the_question(self):
        text = (self.git / "config").read_text()
        (self.shop / "round.inc").write_text("[include]\n\tpath = round.inc\n")
        reason = rf"\.git: {FOLDERS_UNKNOWN}"
        for name, more in (("broken", "[core\n"), ("a circle", "[include]\n\tpath = ../round.inc\n"),
                           ("a value without an end", '[a]\n\tb = "x\n'), ("another format", "[core]\n\trepositoryformatversion = 9\n")):
            with self.subTest(name):
                self.assert_doubt(reason, self.compared(lambda: (self.git / "config").write_text(text + more)))
                self.assert_doubt(reason, self.compared(lambda: None))
                self.assert_doubt(reason, self.compared(lambda: (self.git / "config").write_text(text)))

    def test_a_value_git_complains_about_is_never_shown(self):
        self.settings(self.git, "[core]\n\tbare = hunter2\n")
        told = self.compared(lambda: None)
        self.assert_doubt(rf"\.git: {FOLDERS_UNKNOWN}", told)
        self.assertNotIn("hunter2", told)

    def test_a_broken_file_beside_the_settings_is_said_too(self):
        self.write(self.shop, "tools/run")
        self.settings(self.git, '[includeIf "onbranch:x"]\n\tpath = ../other.inc\n[core]\n\tpager = tools/run\n')
        for name in ("other.inc", ".gitmodules"):
            with self.subTest(name):
                (self.shop / name).write_text("[broken\n")
                self.assert_doubt(f"{re.escape(name)}: {SETTINGS_UNKNOWN}", self.compared(lambda: None))
                (self.shop / name).unlink()

    def test_a_link_to_a_repository_git_cannot_read_is_said(self):
        self.a_bare_one(self.projects / "far")
        self.settings(self.projects / "far", "[broken\n")
        (self.shop / "linked").mkdir()
        (self.shop / "linked" / ".git").write_text("gitdir: ../../far\n")
        self.assert_doubt(f"linked/.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def test_a_folder_that_looks_like_a_repository_but_is_refused_is_said(self):
        (self.git / "HEAD").write_text("nothing\n")
        self.assert_doubt(rf"\.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def test_a_repository_whose_common_folder_is_missing_is_said(self):
        (self.git / "commondir").write_text("nowhere\n")
        self.assert_doubt(rf"\.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def test_broken_settings_of_the_account_are_a_doubt_in_an_empty_git_folder_too(self):
        (self.shop / "docs" / ".git").mkdir(parents=True)
        (self.home / ".gitconfig").write_text("[broken\n")
        self.assert_doubt(rf"docs/\.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def test_the_settings_of_this_machine_stay_out_of_these_tests(self):
        self.assertIn(f"GIT_CONFIG_SYSTEM={os.devnull}", arty_code_ask_git.ask("-c", "alias.x=!env", "x").decode().split("\n"))

    def test_an_empty_git_folder_or_a_link_to_nothing_is_not_a_doubt(self):
        (self.shop / "docs" / ".git").mkdir(parents=True)
        self.write(self.shop, "away/a")
        (self.shop / "away" / ".git").write_text("gitdir: ../nowhere\n")
        self.assertEqual(self.compared(lambda: None), "")

    def with_other_words_of_git(self):
        real = arty_code_ask_git.both_streams

        def reworded(*asked):
            answer, errors = real(*asked)
            return answer, errors.replace(b"not a git repository", b"nothing to work with")
        return unittest.mock.patch.object(arty_code_ask_git, "both_streams", reworded)

    def test_a_link_to_nothing_is_not_a_doubt_whatever_words_git_uses(self):
        (self.shop / "docs" / ".git").mkdir(parents=True)
        for name, place in (("away", "../nowhere"), ("deep", "../a/b/c"), ("file", "../README.md/x")):
            self.write(self.shop, f"{name}/a")
            (self.shop / name / ".git").write_text(f"gitdir: {place}\n")
        with self.with_other_words_of_git():
            self.assertEqual(self.compared(lambda: None), "")

    def test_what_may_be_a_repository_stays_a_doubt_whatever_words_git_uses(self):
        def says(text):
            return lambda: (self.shop / "away" / ".git").write_text(text)

        def lacks_its_common_folder():
            self.write(self.projects / "half", "HEAD", "commondir")
            (self.projects / "half" / "commondir").write_text("nowhere\n")
            says("gitdir: ../../half\n")()

        def has_a_broken_head():
            shutil.copytree(self.git, self.projects / "headless")
            (self.projects / "headless" / "HEAD").write_text("nothing\n")
            says("gitdir: ../../headless\n")()

        def is_closed():
            (self.projects / "closed").mkdir(mode=0)
            says("gitdir: ../../closed/inside\n")()

        def leads_through_a_link():
            (self.shop / "through").symlink_to(self.projects / "headless")
            says("gitdir: ../through\n")()
        self.write(self.shop, "away/a")
        for name, happens in (("no link", says("something else\n")), ("too long", says(f"gitdir: {'x' * arty_code_git.MOST_LINK_BYTES}\n")),
                              ("no common folder", lacks_its_common_folder), ("a broken head", has_a_broken_head), ("closed", is_closed),
                              ("through a link", leads_through_a_link)):
            happens()
            for words in (contextlib.nullcontext(), self.with_other_words_of_git()):
                with self.subTest(name), words:
                    self.assert_doubt(f"away/.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def failing(self, fails):
        real = arty_code_ask_git.ask

        def ask(*words, **where):
            if fails(words, where):
                raise arty_code_ask_git.GitFailed(arty_code_ask_git.TOO_SLOW)
            return real(*words, **where)
        return unittest.mock.patch.object(arty_code_ask_git, "ask", ask)

    def test_a_git_that_was_too_slow_for_a_link_to_nothing_is_a_doubt(self):
        self.write(self.shop, "away/a")
        link = self.shop / "away" / ".git"
        link.write_text("gitdir: ../nowhere\n")
        with self.failing(lambda _, where: where.get("git") == str(link)):
            self.assert_doubt(rf"away/\.git: {arty_code_ask_git.TOO_SLOW}", self.compared(lambda: None))

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_closed_folder_git_can_not_answer_about_is_said(self):
        self.a_real_repository()
        self.write(self.shop, "pgdata/base")
        self.closed(self.shop / "pgdata")
        self.assertEqual(self.compared(lambda: None), "")
        with self.failing(lambda words, _: "ls-files" in words):
            self.assert_closed("pgdata", self.compared(lambda: None))

    def test_a_git_that_fails_everywhere_is_a_doubt_beside_a_link_to_nothing(self):
        self.write(self.shop, "away/a")
        (self.shop / "away" / ".git").write_text("gitdir: ../nowhere\n")
        with unittest.mock.patch.object(arty_code_ask_git, "START", "exit 1"):
            self.assert_doubt(f"away/.git: {FOLDERS_UNKNOWN}", self.compared(lambda: None))

    def test_many_big_includes_take_little_memory(self):
        size = 1_000_000
        names = "[a]\n" + "".join(f"b{number}\n" for number in range(size // 8))
        for text, is_cut_short in ((names, True), ("[a]\n" + "b\n" * (size // 2), True), ("[a]\nb = " + "c" * size, True), ("#" * size, False)):
            with self.subTest(text[:9]):
                for number in range(45):
                    (self.projects / f"{number}.inc").write_text(text)
                (self.git / "config").write_text("[include]\n" + "".join(f"\tpath = ../../{number}.inc\n" for number in range(45)))
                self.assertEqual(self.survey_within(10), is_cut_short)

    def test_files_are_read_once_and_only_up_to_a_limit(self):
        with (self.git / "hooks" / "pre-commit.sample").open("ab") as hook:
            hook.truncate(100_000)
        for most, is_cut_short in ((150_000, False), (90_000, True)):
            with self.subTest(most), unittest.mock.patch.object(arty_code_git, "MOST_BYTES", most):
                self.assertEqual(arty_code_git.TOO_MUCH in self.compared(lambda: None), is_cut_short)

    def test_includes_that_wait_for_a_branch_and_name_each_other_end(self):
        for name, other in (("one", "two"), ("two", "one")):
            (self.shop / f"{name}.inc").write_text(f'[includeIf "onbranch:x"]\n\tpath = {other}.inc\n')
        self.settings(self.git, '[includeIf "onbranch:x"]\n\tpath = ../one.inc\n')
        with unittest.mock.patch.object(arty_code_git, "MOST_SECONDS", 5):
            self.assertEqual(self.compared(lambda: None), "")

    def test_long_names_of_settings_count_towards_the_limit(self):
        (self.shop / ".gitmodules").write_text(f'[a "{"s" * 200_000}"]\n\tb = c\n')
        for most, is_cut_short in ((1_000_000, True), (arty_code_git.MOST_BYTES, False)):
            with self.subTest(most), unittest.mock.patch.object(arty_code_git, "MOST_BYTES", most):
                self.assertEqual(arty_code_git.TOO_MUCH in self.compared(lambda: None), is_cut_short)

    def test_a_file_named_like_a_setting_does_not_hide_it(self):
        self.git_in(self.shop, "config", "core.editor", "core.pager in .git/config")
        self.write(self.shop, "core.pager in .git/config")
        self.git_in(self.shop, "config", "core.pager", "one")
        self.assert_named("core.pager in .git/config", self.compared(lambda: self.git_in(self.shop, "config", "core.pager", "two")))

    def test_a_value_without_an_end_stops_at_the_limit_of_memory(self):
        endless = self.shop / "endless.inc"
        os.mkfifo(endless)
        self.settings(self.git, "[include]\n\tpath = ../endless.inc\n")
        words = "{ printf '[a]\\nb = \"'; exec tr '\\0' c < /dev/zero; } > \"$0\" 2> /dev/null"
        writer = subprocess.Popen(["/bin/sh", "-c", words, str(endless)])
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)
        small = arty_code_ask_git.START.replace(str(arty_code_ask_git.MOST_MEMORY_KB), "100000")
        with unittest.mock.patch.object(arty_code_ask_git, "START", small):
            found = arty_code_git.files_that_run(str(self.shop))
        self.assert_doubt(rf"\.git: {FOLDERS_UNKNOWN}", arty_code_git.warning(found, found, "/shop"))

    def test_an_answer_over_a_limit_is_a_doubt(self):
        for limit, most, reason in (("MOST_BYTES", 10, arty_code_ask_git.TOO_LONG), ("MOST_SECONDS", 0, arty_code_ask_git.TOO_SLOW)):
            with self.subTest(limit), unittest.mock.patch.object(arty_code_ask_git, limit, most):
                self.assert_doubt(reason, self.compared(lambda: None))

    def test_a_git_that_is_missing_or_too_old_is_said(self):
        old = self.folder / "old"
        old.mkdir()
        (old / "git").write_text('#!/bin/sh\n[ "$2" != worktree ] || { echo "error: unknown switch" >&2; exit 129; }\nexec /usr/bin/git "$@"\n')
        (old / "git").chmod(0o755)
        for path, reason in ((old, "older than 2.36"), (self.folder / "nowhere", "git: not found")):
            with self.subTest(reason), unittest.mock.patch.dict(arty_code_ask_git.ENVIRONMENT, {"PATH": str(path)}):
                self.assert_doubt(reason, self.compared(lambda: None))
                self.assert_named(".git/config", self.compared(lambda: self.settings(self.git, "[core]\n\tpager = x\n")))

    def test_what_git_says_beside_an_answer_is_a_doubt(self):
        with unittest.mock.patch.object(arty_code_ask_git, "START", 'echo "warning: strange" >&2; ' + arty_code_ask_git.START):
            told = self.compared(lambda: None)
        self.assert_doubt(rf"\.git: {FOLDERS_UNKNOWN}", told)
        self.assertNotIn("strange", told)

    def test_a_repository_of_another_account_is_read(self):
        with unittest.mock.patch.dict(arty_code_ask_git.ENVIRONMENT, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
            self.assert_named("core.pager in .git/config", self.compared(lambda: self.git_in(self.shop, "config", "core.pager", "x")))

    def test_a_program_among_the_data_of_git_is_named(self):
        for name in ("lfs/run.sh", "objects/run.sh", "refs/run.sh", "logs/run", "rr-cache/run", "MERGE_MSG", "description", "worktrees/x/locked"):
            with self.subTest(name):
                self.write(self.git, name)
                self.git_in(self.shop, "config", "core.fsmonitor", f"sh .git/{name}")
                self.assert_named(f".git/{name}", self.compared(lambda: self.write(self.git, name)))

    def test_programs_are_found_in_commands_of_a_shell(self):
        self.write(self.shop, "my tools/run  it", "run.sh")
        for command, name in (("sh 'my tools/run  it' --all", "my tools/run it"), ('exec "my tools/run  it"|cat', "my tools/run it"),
                              ("my\\ tools/run\\ \\ it", "my tools/run it"), ("!./run.sh", "run.sh"),
                              ("!f() { ./run.sh; }; f", "run.sh"), ("it's ./run.sh", "run.sh")):
            with self.subTest(command):
                self.git_in(self.shop, "config", "alias.x", command)
                self.assert_named(name, self.compared(lambda: self.write(self.shop, "my tools/run  it", "run.sh")))

    def test_a_value_too_long_to_follow_is_a_doubt(self):
        (self.git / "config").open("a").write("[a]\n\tb = " + "x " * arty_code_git.MOST_VALUE_CHARS + "\n")
        self.assert_doubt(arty_code_git.TOO_BIG, self.compared(lambda: None))

    def test_a_hook_that_may_run_now_or_was_swapped_is_named(self):
        hook = self.git / "hooks" / "pre-commit.sample"
        hook.chmod(0o644)
        self.assert_named("the hook .git/hooks/pre-commit.sample", self.compared(lambda: hook.chmod(0o755)))
        text, old = hook.read_text(), hook.stat()
        self.assert_named("the hook .git/hooks/pre-commit.sample", self.compared(lambda: hook.write_text(text.upper())))
        self.assertEqual(hook.stat().st_size, old.st_size)
        self.assertEqual(self.compared(hook.touch), "")

    def test_hook_folders_are_where_git_says(self):
        self.write(self.shop, "elsewhere/pre-push", "later/pre-push")
        self.git_in(self.shop, "config", "core.hooksPath", f"%(prefix)/..{self.shop}/elsewhere")
        self.settings(self.git, '[includeIf "onbranch:x"]\n\tpath = ../later.inc\n')
        (self.shop / "later.inc").write_text("[core]\n\thooksPath = later\n")
        for name in ("elsewhere", "later"):
            with self.subTest(name):
                self.assertRegex(self.compared(lambda: self.write(self.shop, f"{name}/pre-push")), rf"Careful[^\n]*the hook [^\n]*{name}/pre-push")

    def test_each_worktree_has_its_own_hooks_and_settings(self):
        self.a_real_repository()
        beside = self.projects / "beside"
        self.git_in(self.shop, "worktree", "add", "-q", str(beside))
        self.git_in(self.shop, "config", "core.hooksPath", "checks")
        self.git_in(self.shop, "config", "extensions.worktreeConfig", "true")
        self.assert_named(f"the hook {beside}/checks/pre-commit", self.compared(lambda: self.write(beside, "checks/pre-commit")))
        self.git_in(beside, "config", "--worktree", "core.pager", "tools/run")
        self.assert_named(f"{beside}/tools/run", self.compared(lambda: self.write(beside, "tools/run")))
        self.assert_named("branch.x.remote in .git/worktrees/beside/config.worktree",
                          self.compared(lambda: self.git_in(beside, "config", "--worktree", "branch.x.remote", ".")))

    def test_two_files_that_look_like_one_are_both_compared(self):
        self.write(self.shop, "more.inc")
        self.write(self.projects, "far/more.inc", "far/deep/a")
        (self.shop / "link").symlink_to(self.projects / "far" / "deep", target_is_directory=True)
        self.git_in(self.shop, "config", "include.path", "../link/../more.inc")
        self.assertIn("link/../more.inc", self.compared(lambda: self.write(self.projects, "far/more.inc")))

    def test_an_ordinary_day_gives_no_warning(self):
        self.a_real_repository()
        far, beside, near = self.projects / "far.git", self.projects / "beside", self.shop / "near"
        self.git_in(self.projects, "clone", "-q", "--bare", "webshop", "far.git")
        self.git_in(self.shop, "branch", "-M", "main")
        self.git_in(self.shop, "remote", "add", "origin", str(far))
        self.git_in(self.shop, "push", "-qu", "origin", "main")
        self.git_in(self.shop, "config", "alias.last", "log -1 HEAD refs/heads/main")
        self.git_in(self.shop, "config", "alias.take", "merge FETCH_HEAD")
        self.git_in(self.shop, "config", "alias.settings", "config --list")
        self.git_in(self.shop, "config", "rerere.enabled", "true")
        self.a_submodule_that_is_gone()
        self.attributes(".", "*.bin filter=lfs diff=lfs merge=lfs -text")

        def commit(folder, name, text="text\n"):
            (folder / name).write_text(text)
            self.git_in(folder, "add", "-A")
            self.git_in(folder, "commit", "-qm", name)

        def merge_with_a_conflict():
            self.git_in(self.shop, "checkout", "-qb", "clash", "main~2")
            commit(self.shop, "c.txt", "theirs\n")
            with self.assertRaises(subprocess.CalledProcessError):
                self.git_in(self.shop, "merge", "main")

        steps = {
            "commit": lambda: commit(self.shop, "a.txt"),
            "branch": lambda: self.git_in(self.shop, "checkout", "-qb", "side"),
            "commit there": lambda: commit(self.shop, "b.txt"),
            "push": lambda: self.git_in(self.shop, "push", "-qu", "origin", "side"),
            "a branch that follows another": lambda: self.git_in(self.shop, "checkout", "-q", "--track", "-b", "next", "side"),
            "back": lambda: self.git_in(self.shop, "checkout", "-q", "main"),
            "commit on both": lambda: commit(self.shop, "c.txt"),
            "merge": lambda: self.git_in(self.shop, "merge", "-q", "--no-edit", "side"),
            "rebase": lambda: self.git_in(self.shop, "rebase", "-q", "main", "next"),
            "a merge that stops": merge_with_a_conflict,
            "its end": lambda: commit(self.shop, "c.txt", "both\n"),
            "stash": lambda: (self.write(self.shop, "a.txt"), self.git_in(self.shop, "stash")),
            "stash pop": lambda: self.git_in(self.shop, "stash", "pop"),
            "tag": lambda: self.git_in(self.shop, "tag", "-am", "one", "v1"),
            "fetch": lambda: self.git_in(self.shop, "fetch", "-q", "--all"),
            "push tags": lambda: self.git_in(self.shop, "push", "-q", "--tags", "origin", "main"),
            "worktree beside": lambda: self.git_in(self.shop, "worktree", "add", "-q", str(beside)),
            "worktree inside": lambda: self.git_in(self.shop, "worktree", "add", "-q", str(near)),
            "commit in a worktree": lambda: commit(near, "d.txt"),
            "lock": lambda: self.git_in(self.shop, "worktree", "lock", "--reason", "away", str(beside)),
            "unlock": lambda: self.git_in(self.shop, "worktree", "unlock", str(beside)),
            "worktree removed": lambda: self.git_in(self.shop, "worktree", "remove", str(near)),
            "branch removed": lambda: self.git_in(self.shop, "branch", "-D", "side"),
            "LFS data": lambda: self.write(self.git, "lfs/objects/aa/bb/aabb", "lfs/tmp/x", "lfs/cache/locks/x"),
            "gc": lambda: self.git_in(self.shop, "gc", "-q"),
        }
        for name, step in steps.items():
            with self.subTest(name):
                self.assertEqual(self.compared(step), "")

    def test_a_link_or_branch_that_is_not_an_ordinary_one_is_named(self):
        self.a_real_repository()
        self.git_in(self.shop, "worktree", "add", "-q", "near")
        inside = self.git / "worktrees" / "near"
        changes = {
            "copy/.git": lambda: (self.write(self.shop, "copy/a"), shutil.copy(self.shop / "near" / ".git", self.shop / "copy" / ".git")),
            ".git/worktrees/near/gitdir": lambda: (inside / "gitdir").write_text("/elsewhere\n"),
            ".git/worktrees/near/commondir": lambda: (inside / "commondir").write_text("../../../meta\n"),
            "branch.x.remote in .git/config": lambda: self.settings(self.git, '[branch "x"]\n\tremote = ../elsewhere\n'),
            "branch.y.merge in .git/config": lambda: self.settings(self.git, '[branch "y"]\n\tmerge = other\n'),
            "branch.z.description in .git/config": lambda: self.settings(self.git, '[branch "z"]\n\tdescription = x\n'),
        }
        for name, change in changes.items():
            with self.subTest(name):
                self.assertRegex(self.compared(change), rf"Careful[^\n]*: (?:[^\n]*, )?{re.escape(name)}[,.]")

    def test_a_script_reached_only_through_other_files_is_named(self):
        self.write(self.shop, *(f"run/{number}" for number in range(11)), "run/folder/again/pre-push", "way/in", "attributes/mine")
        for name, script in (("a.inc", 0), ("b.inc", 1)):
            (self.shop / name).write_text(f"[core]\n\tpager = sh ../run/{script}\n")
        (self.shop / "deep").mkdir()
        (self.shop / "deep" / "c.inc").write_text("[include]\n\tpath = d.inc\n")
        (self.shop / "deep" / "d.inc").write_text("[core]\n\teditor = ../run/2\n")
        self.settings(self.git, '[include]\n\tpath = ../a.inc\n\tpath = ../deep/c.inc\n[includeIf "onbranch:x"]\n\tpath = ../b.inc\n'
                                "[core]\n\tattributesFile = attributes/mine\n")
        shutil.rmtree(self.git / "hooks")
        (self.git / "hooks").mkdir()
        (self.git / "hooks" / "more").symlink_to("../../run/folder", target_is_directory=True)
        (self.shop / "run" / "folder" / "deeper").symlink_to("../../way", target_is_directory=True)
        (self.shop / "linked").mkdir()
        (self.shop / "linked" / ".git").write_text("gitdir: ../../linked-git\n")
        for name in ("common-git", "stray-git", "linked-git", "webshop/stray"):
            self.a_bare_one(self.projects / name)
        self.write(self.projects, "common-git/hooks/pre-push", "stray-git/hooks/pre-push", "tree/checks/pre-commit")
        (self.projects / "linked-git" / "commondir").write_text("../common-git\n")
        (self.shop / "stray" / "commondir").write_text("../../stray-git\n")
        (self.shop / "docs").mkdir(exist_ok=True)
        self.git_in(self.shop / "docs", "init", "-q", "--template=")
        self.settings(self.shop / "docs" / ".git", "[core]\n\tworktree = ../../../tree\n\thooksPath = checks\n")
        for name, path in (("run/0", "run/0"), ("run/1", "run/1"), ("run/2", "run/2"), ("attributes/mine", "attributes/mine"),
                           ("the hook .git/hooks/more/again/pre-push", "run/folder/again/pre-push"), ("the hook .git/hooks/more/deeper/in", "way/in"),
                           (f"the hook {self.projects}/common-git/hooks/pre-push", "../common-git/hooks/pre-push"),
                           (f"the hook {self.projects}/stray-git/hooks/pre-push", "../stray-git/hooks/pre-push"),
                           (f"the hook {self.projects}/tree/checks/pre-commit", "../tree/checks/pre-commit")):
            with self.subTest(name):
                self.assertRegex(self.compared(lambda: self.write(self.shop, path)), rf"Careful[^\n]*: (?:[^\n]*, )?{re.escape(name)}[,.]")

    def test_the_settings_of_the_account_and_the_machine_are_followed(self):
        self.write(self.shop, "one", "two", "three")
        machine = self.folder / "etc-gitconfig"
        self.write(self.home, ".config/git/config")
        (self.home / ".gitconfig").write_text("[core]\n\tpager = ./one\n")
        (self.home / ".config" / "git" / "config").write_text("[core]\n\teditor = ./two\n")
        machine.write_text("[core]\n\taskPass = ./three\n")
        with unittest.mock.patch.dict(os.environ, {"HOME": str(self.home)}), \
                unittest.mock.patch.dict(arty_code_ask_git.ENVIRONMENT, {"GIT_CONFIG_SYSTEM": str(machine)}):
            for name in ("one", "two", "three"):
                with self.subTest(name):
                    self.assertRegex(self.compared(lambda: self.write(self.shop, name)), rf"Careful[^\n]*: {name}\.")
            for path in (machine, self.home / ".gitconfig", self.home / ".config" / "git" / "config"):
                with self.subTest(path.name):
                    self.assert_named(str(path), self.compared(lambda: self.git_in(self.shop, "config", "--file", str(path), "a.b", "c")))

    def test_links_that_loop_in_a_hooks_folder_are_each_read_once(self):
        for name in ("x", "y", "z"):
            (self.git / "hooks" / name).symlink_to(".", target_is_directory=True)
        with unittest.mock.patch.object(arty_code_git, "MOST_FOLDERS", 100):
            self.assertEqual(self.compared(lambda: None), "")

    def test_includes_without_an_end_are_said(self):
        for number in range(sys.getrecursionlimit()):
            self.settings(self.shop / "many" / str(number), f"[include]\n\tpath = ../{number + 1}/config\n")
        self.settings(self.git, "[include]\n\tpath = ../many/0/config\n")
        self.assertIn(arty_code_git.GIT_NOT_COMPARED, self.compared(lambda: None))

    def test_a_folder_that_cannot_be_read_is_named(self):
        hooks, scandir = str(self.git / "hooks"), os.scandir

        def refusing(path):
            if path == hooks:
                raise PermissionError(13, "refused", path)
            return scandir(path)
        with unittest.mock.patch.object(os, "scandir", refusing):
            self.assertRegex(self.compared(lambda: None), r"Careful[^\n]*: \.git/hooks\.")

    def closed(self, folder):
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)

    def assert_closed(self, name, told):
        self.assert_named(name, told)
        self.assertIn(arty_code_git.GIT_NOT_COMPARED, told)

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_worktree_of_a_repository_that_cannot_be_looked_into_is_said(self):
        main, tree = self.projects / "main", self.shop / "tree"
        self.git_in(self.projects, "init", "-q", "main")
        self.git_in(main, "commit", "-q", "--allow-empty", "-m", "start")
        self.git_in(main, "worktree", "add", "-q", str(tree))
        link = main / ".git" / "worktrees" / "tree"
        for folder in (main, main / ".git", link):
            with self.subTest(folder.name):
                self.closed(folder)
                self.assert_closed(str(link), self.compared(lambda: None))
                folder.chmod(0o755)
                self.assertEqual(self.compared(lambda: None), "")

        def change_and_close():
            self.git_in(main, "config", "core.fsmonitor", "x")
            self.closed(main)
        self.assert_closed(str(link), self.compared(change_and_close))

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_common_folder_that_cannot_be_looked_into_is_said(self):
        away = self.projects / "away"
        self.a_bare_one(away / "common")
        (self.git / "commondir").write_text(f"{away}/common\n")
        self.closed(away)
        self.assert_closed(f"{away}/common", self.compared(lambda: None))

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_every_other_closed_place_git_would_read_is_said(self):
        away = self.projects / "away"
        self.write(away, "tool", "checks/pre-commit", "more.inc", "attributes")
        (self.shop / "tool").symlink_to(away / "tool")
        self.closed(away)
        text = (self.git / "config").read_text()
        for setting, value, name in (("fsmonitor", f"sh {away}/tool", str(away)), ("pager", "./tool", str(away)),
                                     ("hooksPath", f"{away}/checks", f"the hook {away}/checks"),
                                     ("attributesFile", f"{away}/attributes", f"{away}/attributes")):
            with self.subTest(setting):
                (self.git / "config").write_text(f"{text}[core]\n\t{setting} = {value}\n")
                self.assert_closed(name, self.compared(lambda: None))
        (self.git / "config").write_text(text)
        shutil.rmtree(self.git / "hooks")
        (self.git / "hooks").symlink_to(away / "checks")
        self.assert_closed("the hook .git/hooks", self.compared(lambda: None))

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_link_to_a_closed_folder_of_hooks_is_said(self):
        self.write(self.projects, "checks/pre-commit")
        shutil.rmtree(self.git / "hooks")
        (self.git / "hooks").symlink_to(self.projects / "checks")
        self.closed(self.projects / "checks")
        self.assert_closed(".git/hooks", self.compared(lambda: None))

    def ways_to_be_unreadable(self, path):
        def closed():
            path.write_text("[a]\n\tb = c\n")
            path.chmod(0)

        def listening():
            with socket.socket(socket.AF_UNIX) as server, contextlib.chdir(path.parent):
                server.bind(path.name)
        ways = {"a loop": lambda: path.symlink_to(path.name), "a socket": listening, "a folder": path.mkdir, "broken": lambda: path.write_text("[broken\n")}
        return ways if os.geteuid() == 0 else {"closed": closed, **ways}

    def test_a_file_the_settings_include_that_cannot_be_read_is_named(self):
        self.a_bare_one(self.projects / "far")
        self.write(self.shop, "linked/a")
        (self.shop / "linked" / ".git").write_text("gitdir: ../../far\n")
        more = self.shop / "more.inc"
        places = ((self.git / "config", "[include]\n\tpath = ../more.inc\n"), (self.git / "config", "[include]\n\tpath = ../between.inc\n"),
                  (self.projects / "far" / "config", "[include]\n\tpath = ../webshop/more.inc\n"),
                  (self.home / ".gitconfig", f"[include]\n\tpath = {self.shop}/more.inc\n"),
                  (self.git / "config", '[includeIf "onbranch:x"]\n\tpath = ../between.inc\n'))
        (self.shop / "between.inc").write_text("[include]\n\tpath = more.inc\n")
        for config, include in places:
            old = config.read_text() if config.exists() else ""
            config.write_text(old + include)
            for kind, make in self.ways_to_be_unreadable(more).items():
                with self.subTest(kind, config=config.name, include=include):
                    make()
                    told = self.compared(lambda: None)
                    more.rmdir() if more.is_dir() else more.unlink()
                    self.assertIn(arty_code_git.GIT_NOT_COMPARED, told)
                    self.assertRegex(told, rf"[ ;]more\.inc: {SETTINGS_UNKNOWN}" if kind == "broken" else r"Careful[^\n]*: (?:[^\n]*, )?more\.inc[,.]")
                    self.assertNotRegex(told, "unable to access|bad config|symbolic links")
            config.write_text(old)

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_only_a_setting_git_runs_or_reads_names_a_closed_folder(self):
        away = self.projects / "away"
        self.write(away, "lib/a")
        bundle = self.projects / "lib.bundle"
        self.write(self.projects, "lib.bundle")
        bundle.chmod(0)
        self.closed(away)
        text = (self.git / "config").read_text()
        for setting in ("remote.origin.url", "remote.origin.pushurl", "safe.directory", "submodule.lib.url", "branch.x.remote", "maintenance.repo", "user.name"):
            with self.subTest(setting):
                for value in (f"{away}/lib", str(bundle)):
                    self.git_in(self.shop, "config", setting, value)
                    self.assertEqual(self.compared(lambda: None), "")
                (self.git / "config").write_text(text)
        for setting, value in (("credential.helper", f"{away}/lib/a"), ("alias.x", f"!sh {away}/lib/a"), ("filter.x.clean", f"{away}/lib/a"),
                               ("diff.x.textconv", f"{away}/lib/a"), ("remote.origin.uploadpack", f"{away}/lib/a"), ("core.excludesFile", f"{away}/lib/a"),
                               ("gpg.ssh.defaultKeyCommand", f"{away}/lib/a"), ("remote.origin.url", f"ext::sh {away}/lib/a"),
                               ("svn.authorsProg", f"{away}/lib/a"), ("lfs.customtransfer.x.args", f"{away}/lib/a --fast")):
            with self.subTest(setting, value=value):
                self.git_in(self.shop, "config", setting, value)
                self.assert_closed(str(away), self.compared(lambda: None))
                (self.git / "config").write_text(text)

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_closed_folder_of_data_counts_only_when_git_reads_it(self):
        self.a_real_repository()
        self.write(self.shop, "pgdata/base", "tracked/a", "inner/a", "bare/a")
        self.git_in(self.shop, "add", "tracked")
        self.git_in(self.shop, "commit", "-qm", "more")
        self.git_in(self.shop, "worktree", "add", "-q", "near")
        self.git_in(self.shop / "inner", "init", "-q")
        self.a_bare_one(self.shop / "bare")
        self.assert_named("pgdata", self.compared(lambda: self.closed(self.shop / "pgdata")))
        self.assertEqual(self.compared(lambda: None), "")
        for name, mode in (("tracked", 0), ("near", 0), ("inner", 0o311), ("bare", 0o311)):
            with self.subTest(name):
                self.closed(self.shop / name)
                (self.shop / name).chmod(mode)
                self.assert_closed(name, self.compared(lambda: None))
                (self.shop / name).chmod(0o755)
        self.closed(self.shop)
        self.assert_closed(str(self.shop), self.compared(lambda: None))

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_job_that_opens_or_removes_a_closed_folder_is_told_once(self):
        folder = self.shop / "pgdata"
        for name, change in (("opened", lambda: folder.chmod(0o755)), ("removed", folder.rmdir)):
            with self.subTest(name):
                folder.mkdir(exist_ok=True)
                self.closed(folder)
                told = self.compared(change)
                self.assert_named("pgdata", told)
                self.assertNotIn(arty_code_git.GIT_NOT_COMPARED, told)
                self.assertEqual(self.compared(lambda: None), "")
        folder.mkdir()

    @unittest.skipIf(os.geteuid() == 0, "root can look into every folder")
    def test_a_closed_folder_with_files_of_a_repository_kept_elsewhere_is_said(self):
        self.write(self.shop, "site/private/a", "site/data/a")
        self.a_bare_one(self.shop / "store")
        self.git_in(self.shop / "store", "config", "core.bare", "false")
        self.git_in(self.shop / "store", "config", "core.worktree", "../site")
        self.git_in(self.shop / "site", "--git-dir=../store", "--work-tree=.", "add", "private/a")
        self.closed(self.shop / "site" / "data")
        self.assertEqual(self.compared(lambda: None), "")
        self.closed(self.shop / "site" / "private")
        self.assert_closed("site/private", self.compared(lambda: None))

    def test_a_link_file_with_strange_text_never_stops_the_report(self):
        for text in (b"gitdir: a\0b\n", b"\0\n", b"gitdir: " + b"x" * 4500, b"private words " * 30):
            with self.subTest(text[:10]):
                self.write(self.shop, "odd/a")
                (self.shop / "odd" / ".git").write_bytes(text)
                self.assertNotIn("private words", self.compared(lambda: None))

    def test_a_word_that_is_no_file_for_anyone_is_not_a_doubt(self):
        (self.shop / "loop").symlink_to("loop")
        self.settings(self.git, f"[alias]\n\tx = log --format={'x' * 300} ./loop ./app.py/x\n")
        self.assertEqual(self.compared(lambda: None), "")

    def test_a_removed_submodule_is_compared_when_git_itself_is_the_hooks_folder(self):
        self.a_submodule_that_is_gone()
        self.write(self.shop, "tools/run")
        self.git_in(self.shop, "config", "core.hooksPath", ".git")
        self.settings(self.git / "modules" / "lib", f"[core]\n\tfsmonitor = {self.shop}/tools/run\n")
        self.assert_named("tools/run", self.compared(lambda: self.write(self.shop, "tools/run")))

    def test_a_limit_reached_only_before_or_only_after_is_said(self):
        limit = {arty_code_git.NOT_ALL: arty_code_git.UNREADABLE}
        for before, after in ((limit, {}), ({}, limit)):
            self.assertEqual(arty_code_git.warning(before, after, "/shop"), arty_code_git.GIT_NOT_COMPARED)

    def test_a_place_that_could_be_read_only_before_or_only_after_is_said(self):
        closed = {".git/hooks": arty_code_git.UNREADABLE}
        for before, after in ((closed, {}), ({}, closed)):
            self.assert_closed(".git/hooks", arty_code_git.warning(before, after, "/shop"))

    def test_attributes_too_big_to_judge_are_named(self):
        self.write(self.shop, ".gitattributes")
        os.truncate(self.shop / ".gitattributes", arty_code_git.MOST_ATTRIBUTES_BYTES + 1)
        told = self.compared(lambda: None)
        self.assertIn(arty_code_git.GIT_NOT_COMPARED, told)
        self.assertIn(f".gitattributes: {arty_code_git.TOO_BIG}", told)

    def survey_within(self, seconds, most_seconds=arty_code_git.MOST_SECONDS):
        words = (f"ulimit -v 1000000; exec {sys.executable} -c 'import sys, time, arty_code_git as git; git.MOST_SECONDS = {most_seconds}; "
                 "began = time.monotonic(); found = git.files_that_run(sys.argv[1]); "
                 "print(time.monotonic() - began, any(name.startswith(git.NOT_ALL) for name in found))' \"$0\"")
        done = subprocess.run(["bash", "-c", words, str(self.shop)], cwd=Path(arty_code_git.__file__).parent, timeout=60, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        took, is_cut_short = done.stdout.split()
        self.assertLess(float(took), seconds)
        return is_cut_short == "True"

    def test_long_names_and_lines_take_little_memory(self):
        drivers = " ".join(f"diff={number}" for number in range(9_000))
        names = '[a "' + "s" * 500_000 + '"]\n' + "\n".join(f"a{number}" for number in range(60_000))
        for path, text, is_cut_short in ((self.shop / ".gitattributes", f" * {drivers}\n" * 10, False), (self.git / "config", names, True)):
            with self.subTest(path.name):
                path.write_text(text)
                self.assertEqual(self.survey_within(10), is_cut_short)

    def test_the_time_limit_holds_between_the_words_of_a_setting(self):
        words = " ".join(f"w{number}" for number in range(2_000))
        trees = "".join(f"\tworktree = t{number}\n" for number in range(2_000))
        (self.git / "config").write_text(f"[a]\n\tb = {words}\n[core]\n{trees}")
        self.survey_within(3, most_seconds=1)
        (self.git / "config").write_text("[a]\n" + ("\tb = " + " ".join(f"~{number}" for number in range(14_000)) + "\n") * 8)
        self.assertTrue(self.survey_within(1.5, most_seconds=0.5))


class WhatTheCardPromises(test_arty_code.Served):
    def card(self):
        self.say()
        return store.get_allow_card(self.job()["waiting"]["card"])["text"]

    def test_at_an_address_no_sandbox_is_promised(self):
        text = self.card()
        self.assertNotIn("its own sandbox", text)
        for part in ("on a server of its own", "Don't count on a sandbox", "land directly in that folder", "can't undo them"):
            self.assertIn(part, text)

    def test_as_an_account_the_card_names_it(self):
        self.set_up(command=[sys.executable, str(self.program)], account=test_arty_code.ACCOUNT)
        text = self.card()
        self.assertNotIn("its own sandbox", text)
        for part in (f"as the account {test_arty_code.ACCOUNT}", "Don't count on a sandbox", "land directly in that folder", "can't undo them"):
            self.assertIn(part, text)


class HiddenBeforeItIsCut(unittest.TestCase):
    def last_words(self, *pieces):
        listener = arty_code_worker.Listener(unittest.mock.Mock(), "/shop")
        for piece in pieces:
            listener.hear({"type": "text", "text": piece})
        listener.hear({"type": "ended"})
        return arty_code_checks.cleaned(listener.ending.said, arty_code_jobs.REPORT_CHARS)

    def test_a_long_text_never_shows_the_end_of_a_secret(self):
        for lead, secret in (("password=", "Hunter2Hunter3"), ("at ", "12 Acacia Avenue")):
            for kept in range(1, len(secret) + 1):
                filler = " " + "a" * (arty_code_worker.SAID_CHARS - kept - 1)
                told = self.last_words(lead + secret[:5], secret[5:] + filler)
                shown = told.partition(" aaa")[0] if " aaa" in told else ""
                self.assertTrue((lead + secret_scrub.MASK).endswith(shown), shown)

    def test_the_last_words_are_the_ones_kept(self):
        told = self.last_words("the start " + "b" * arty_code_worker.SAID_CHARS, " and the end")
        self.assertNotIn("the start", told)

    def test_a_step_never_shows_part_of_a_key(self):
        key = "sk-" + "Ab1" * 12
        for most in (1000, arty_code_worker.MOST_STEP_CHARS):
            for kept in range(1, len(key) + 1):
                shown = arty_code_checks.one_line(arty_code_worker.step_of({"name": "run", "input": " " * (most - kept) + key + " later"}), arty_code_jobs.STEP_CHARS)
                self.assertNotIn(key[:kept][:4], shown.replace(secret_scrub.MASK, ""))

    def test_a_key_split_by_a_character_nobody_sees_is_hidden(self):
        key = "sk-" + "Ab1" * 12
        for unseen in ("\u200b", "\0", "\x1b"):
            shown = arty_code_checks.cleaned(f"it is {key[:9]}{unseen}{key[9:]} here", 200)
            self.assertEqual(shown, f"it is {secret_scrub.MASK} here")
        self.assertNotIn(key, arty_code_checks.cleaned(f"{key[:9]}\u2028{key[9:]}", 200))
        self.assertEqual(arty_code_checks.cleaned("a\tb\nc", 200), "a b\nc")

    def test_a_text_at_its_very_limit_never_ends_in_part_of_a_key(self):
        with unittest.mock.patch.object(arty_code_worker, "MOST_KEPT_CHARS", 100):
            told = self.last_words("the words ".ljust(90) + "sk-" + "Ab1" * 12)
        self.assertEqual(told, "the words")

    def test_a_long_line_at_the_start_never_shows_part_of_a_key(self):
        key = "sk-" + "Ab1" * 12
        lines = b"refused " + b"a" * (arty_code_server.NOTE_BYTES - 18) + b" " + key.encode() + b" later\nthe next line"
        started = types.SimpleNamespace(process=types.SimpleNamespace(stderr=io.BytesIO(lines)), port=0, notes=[], has_settled=threading.Event())
        arty_code_server.StartedServer.read_notes(started)
        self.assertNotIn("Ab1", " ".join(started.notes))
        self.assertTrue(started.notes[0].startswith("refused a"))
        self.assertEqual(started.notes[1:], ["the next line"])


if __name__ == "__main__":
    unittest.main()
