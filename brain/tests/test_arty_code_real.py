import json
import logging
import os
import re
import shlex
import signal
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

import arty_code_model  # noqa: E402
import arty_code_stand_in  # noqa: E402
import test_arty_code  # noqa: E402

import arty_code  # noqa: E402
import arty_code_checks  # noqa: E402
import arty_code_jobs  # noqa: E402
import arty_code_server  # noqa: E402
import arty_code_worker  # noqa: E402
import store  # noqa: E402

COMMAND = shlex.split(os.environ.get("ARTY_CODE_COMMAND", ""))
READ = ("read_file", {"path": "app.py"})
EDIT = ("edit_file", {"path": "app.py", "old_text": "fixed = False", "new_text": "fixed = True"})
TEST = ("run_command", {"command": "python3 -m unittest test_app"})
TEST_FILE = "import unittest\n\nimport app\n\n\nclass Login(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue(app.fixed)\n"
LIMITS = arty_code_worker.Limits(quiet_seconds=60, total_seconds=60, answer_seconds=60)
LISTENS = re.compile(r"on (http://127\.0\.0\.1:\d+/v1) ")
OUTSIDE = ("write_file", {"path": "../neighbour.txt", "content": "x"})
FAKE_MINUTE_SECONDS = 1
ASIDE = {"note", "status", "error"}


def git(folder, *words):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *words], cwd=folder, check=True, capture_output=True)


@unittest.skipUnless(COMMAND, "ARTY_CODE_COMMAND doesn't say how to start the real ArtyCode")
class WithTheRealProgram(test_arty_code.Passing):
    def setUp(self):
        super().setUp()
        (self.shop / "test_app.py").write_text(TEST_FILE)
        for words in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "start")):
            git(self.shop, *words)
        self.set_up(command=COMMAND, account=test_arty_code.ACCOUNT)
        self.enterContext(unittest.mock.patch.object(arty_code_jobs, "LIMITS", LIMITS))
        self.enterContext(unittest.mock.patch.object(test_arty_code, "PATIENCE_SECONDS", 60))
        self.heard = []
        hear = arty_code_worker.Listener.hear

        def noted(listener, event):
            self.heard.append(event)
            hear(listener, event)
        self.enterContext(unittest.mock.patch.object(arty_code_worker.Listener, "hear", noted))

    def with_model(self, *steps, own_settings=None, **more):
        server = arty_code_model.serving(*steps, **more)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        folder = self.home / ".config" / "arty-cli"
        folder.mkdir(parents=True)
        (folder / "config.json").write_text(json.dumps(arty_code_model.settings_for(server)))
        (folder / "config.json").chmod(0o600)
        if own_settings:
            (folder / "settings.json").write_text(json.dumps(own_settings))

    def begun(self):
        return self.started("the real one")

    def kinds(self):
        return [event["type"] for event in self.heard]

    def until_asked(self):
        self.until(lambda: self.job()["status"] == "waiting")

    def answered(self, action, note=""):
        doing = self.begun()
        self.until_asked()
        self.answer(action, note)
        return self.finished(doing)

    def end_process(self, words):
        for entry in Path("/proc").glob("[0-9]*"):
            try:
                is_it = os.readlink(entry / "cwd") == str(self.shop) and words in (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if is_it:
                os.kill(int(entry.name), signal.SIGKILL)

    def serving(self, folder, *more):
        given = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        server = subprocess.Popen([*COMMAND, "serve", "--port", "0", "--project", str(folder), *more], cwd=folder, env=given,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(server.stderr.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        address = next(found[1] for line in server.stderr if (found := LISTENS.search(line)))
        self.set_up(address=address, key_file=str(self.home / arty_code_server.KEY_FILE))
        return arty_code_server.Api(address, (self.home / arty_code_server.KEY_FILE).read_text().strip())

    def test_an_edit_that_passes_its_test_and_the_same_events_as_the_stand_in(self):
        self.with_model(READ, EDIT, TEST)
        done = self.answered("approve")
        self.assertEqual(done["status"], "done")
        for part in (arty_code_jobs.FINISHED, arty_code_model.SAID, "app.py"):
            self.assertIn(part, done["result"])
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = True\n")
        self.nothing_is_left_running()
        for event in self.heard:
            shape = arty_code_stand_in.SHAPES["init" if event["type"] == "system" else event["type"]]
            self.assertEqual(event.keys(), shape.keys())
            self.assertEqual({name: type(value) for name, value in event.items()}, {name: type(value) for name, value in shape.items()})
        self.assertEqual([kind for kind in self.kinds() if kind not in ASIDE],
                         ["system", "user", "tool_use", "tool_result", "tool_use", "tool_result", "tool_use", "permission", "permission_answered",
                          "tool_result", "text", "result"])

    def test_a_question_answered_with_no_and_words(self):
        self.with_model(TEST)
        self.assertEqual(self.answered("deny", "use version 5")["status"], "done")
        self.assertIn(arty_code_stand_in.DENIED, [event.get("content") for event in self.heard])
        self.assertIn("answered with no: use version 5", [event["text"] for event in self.heard if event["type"] == "user"][1])

    def test_tests_that_still_fail_are_told(self):
        self.with_model(TEST)
        self.assertIn(arty_code_worker.CHECKS_FAILED, self.answered("approve")["result"])

    def test_a_job_the_owner_refuses(self):
        self.with_model(READ, EDIT)
        self.say()
        self.answer("deny")
        arty_code_jobs.step()
        self.assertEqual((self.job()["result"], self.heard), (arty_code_jobs.SAID_NO, []))

    def test_a_stop_half_way(self):
        self.with_model(READ, EDIT, ("run_command", {"command": "sleep 300"}))
        doing = self.begun()
        self.until_asked()
        self.answer("approve")
        self.until(lambda: "permission_answered" in self.kinds())
        self.say("Stop ArtyCode")
        stopped = self.finished(doing)
        self.assertEqual(stopped["status"], "cancelled")
        self.assertIn(arty_code_jobs.PART_MAY_BE_DONE, stopped["result"])
        self.assertIn("app.py", stopped["result"])
        self.nothing_is_left_running()

    def test_a_program_that_dies(self):
        self.with_model(READ, pause=5)
        for words in (b"arty_cli.api_session", b"serve"):
            with self.subTest(words):
                self.heard.clear()
                doing = self.begun()
                self.until(lambda: "user" in self.kinds())
                self.end_process(words)
                self.assertIn(arty_code_worker.DIED, self.finished(doing)["result"])
                self.nothing_is_left_running()
                store.remove_arty_code_tasks(self.job()["chat"])

    def command_lines(self):
        return b"".join(self.command_line(entry) for entry in Path("/proc").glob("[0-9]*"))

    def command_line(self, entry):
        try:
            return (entry / "cmdline").read_bytes()
        except OSError:
            return b""

    def files_beside(self, folder):
        return {path for path in self.projects.rglob("*") if folder not in (path, *path.parents)}

    def test_a_folder_with_spaces_and_other_letters_from_the_chat_to_the_end(self):
        self.shop = self.shop.rename(self.projects / "B\u00fcro Gr\u00fcn 2")
        self.config[arty_code.SETTING]["folders"] = [str(self.shop)]
        self.with_model(READ, EDIT, OUTSIDE, TEST)
        beside, logged = self.files_beside(self.shop), []
        noting = logging.Handler()
        noting.emit = lambda record: logged.append(record.getMessage())
        logging.getLogger().addHandler(noting)
        self.addCleanup(logging.getLogger().removeHandler, noting)
        self.say(f"Fix the login bug in {self.shop.name}")
        self.answer("approve")
        doing = threading.Thread(target=arty_code_jobs.step)
        doing.start()
        self.until_asked()
        outside = self.job()["waiting"]
        self.assertIn("neighbour.txt", outside["message"])
        command_lines = self.command_lines()
        self.answer("deny")
        self.until(lambda: self.job()["status"] == "waiting" and self.job()["waiting"]["card"] != outside["card"])
        self.answer("approve")
        done = self.finished(doing)
        for part in (arty_code_jobs.FINISHED, "`python3 -m unittest test_app` passed", str(self.shop), "1 file changed", arty_code_checks.LOG_WRITTEN):
            self.assertIn(part, done["result"])
        self.assertEqual(self.files_beside(self.shop), beside)
        for key in ((self.home / arty_code_server.KEY_FILE).read_text().strip(), arty_code_model.KEY):
            self.assertNotIn(key.encode(), command_lines)
            self.assertNotIn(key, "\n".join([*logged, json.dumps(self.job(), default=str)]))
        self.nothing_is_left_running()

    def test_a_brain_that_is_killed_half_way(self):
        self.with_model(READ, EDIT, pause=3)
        given = [json.dumps(COMMAND), str(self.home), str(self.shop)]
        brain_process = subprocess.Popen([sys.executable, "-c", test_arty_code.KILLED_BRAIN, *given], cwd=arty_code_server.KEEPER.parent,
                                         stdout=subprocess.PIPE)
        self.addCleanup(brain_process.stdout.close)
        self.assertEqual(brain_process.stdout.readline(), b"at work\n")
        brain_process.kill()
        brain_process.wait()
        self.until(lambda: not self.at_work_in_the_shop())
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = False\n")

    def test_a_restart_of_the_brain_ends_the_session_on_a_server_of_its_own(self):
        self.with_model(READ, EDIT, TEST)
        api = self.serving(self.shop, "--permission-mode", "auto-edit")
        doing = self.begun()
        self.until_asked()
        arty_code_jobs.init()
        ended = self.finished(doing)
        self.assertEqual(ended["status"], "failed")
        self.assertNotIn(arty_code_jobs.FINISHED, ended["result"])
        self.assertEqual([session["state"] for session in api.asked("GET", arty_code.SESSIONS)["sessions"]], [arty_code_server.ENDED])

    def test_twenty_minutes_with_one_quiet_command(self):
        began = time.monotonic()
        clock = types.SimpleNamespace(monotonic=lambda: began + (time.monotonic() - began) * 60 / FAKE_MINUTE_SECONDS)
        self.with_model(("run_command", {"command": f"sleep {20 * FAKE_MINUTE_SECONDS}", "timeout_seconds": 60}), EDIT)
        self.enterContext(unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits()))
        doing = self.begun()
        self.until_asked()
        with unittest.mock.patch.object(arty_code_worker, "time", clock):
            self.answer("approve")
            done = self.finished(doing)
        self.assertGreater(time.monotonic() - began, 20 * FAKE_MINUTE_SECONDS)
        self.assertEqual(done["status"], "done")

    def test_huge_output(self):
        (self.shop / "big.txt").write_text("x y z\n" * 400_000)
        self.with_model(("read_file", {"path": "big.txt"}), ("run_command", {"command": "yes abcdefgh | head -c 30000000"}), said=("z" * 900,) * 1000)
        done = self.answered("approve")
        self.assertEqual(done["status"], "done")
        self.assertLess(len(done["result"]), arty_code_jobs.REPORT_CHARS + 1000)

    def test_two_jobs_at_once_run_one_after_the_other(self):
        self.with_model(TEST)
        doing = self.begun()
        self.until_asked()
        first = self.job()["id"]
        self.chat("", messages=[test_arty_code.user("Add a test to the code in webshop")], chat_id="another-chat")
        second = next(task["id"] for task in self.jobs() if task["id"] != first)
        self.decided(store.get_task(second), "approve")
        self.assertEqual(store.get_task(second)["status"], "queued")
        self.decided(store.get_task(first), "approve")
        doing.join(test_arty_code.PATIENCE_SECONDS)
        following = threading.Thread(target=arty_code_jobs.step)
        following.start()
        self.until(lambda: store.get_task(second)["status"] == "waiting")
        self.decided(store.get_task(second), "approve")
        following.join(test_arty_code.PATIENCE_SECONDS)
        self.assertEqual([store.get_task(task)["status"] for task in (first, second)], ["done", "done"])

    def test_a_command_that_hides_from_the_stop(self):
        self.with_model(("run_command", {"command": "env -i setsid -f sleep 7654 >/dev/null 2>&1 </dev/null"}))
        self.assertEqual(self.answered("approve")["status"], "done")
        self.nothing_is_left_running()

    def test_the_setting_that_works_in_a_copy(self):
        self.with_model(READ, EDIT, own_settings={"sandbox": True})
        self.assertIn(arty_code_worker.IN_A_COPY, self.finished(self.begun())["result"])
        self.assertEqual((self.shop / "app.py").read_text(), "fixed = False\n")

    def test_a_server_in_another_folder(self):
        self.with_model(READ, EDIT)
        other = self.projects / "other"
        other.mkdir()
        self.serving(other, "--permission-mode", "auto-edit")
        self.assertIn(arty_code_worker.ELSEWHERE, self.finished(self.begun())["result"])

    def test_a_server_that_turns_the_job_down(self):
        self.with_model(READ, EDIT)
        self.serving(self.shop)
        self.assertIn(arty_code_worker.REFUSED.format(status=403), self.finished(self.begun())["result"])

    def test_the_same_routes_as_the_stand_in(self):
        self.with_model(READ, EDIT)
        real = self.serving(self.shop, "--permission-mode", "auto-edit", "--max-sessions", "1")
        stand_in = arty_code_stand_in.server_for(self.shop, test_arty_code.KEY, "succeed")
        threading.Thread(target=stand_in.serve_forever, daemon=True).start()
        self.addCleanup(stand_in.server_close)
        self.addCleanup(stand_in.shutdown)
        pretend = arty_code_server.Api(f"http://127.0.0.1:{stand_in.server_port}/v1", test_arty_code.KEY)
        self.assertEqual(self.replies(real), self.replies(pretend))

    def replies(self, api):
        def asked(method, path, body=None):
            try:
                return sorted(api.asked(method, path, body))
            except arty_code_server.TurnedDown as refused:
                return refused.status, refused.said
        sessions = arty_code.SESSIONS
        found = [asked("POST", sessions, body) for body in ({"mode": "auto-edit", "more": 1}, {"mode": "auto-edit"}, {"mode": "auto-edit"})]
        listed = api.asked("GET", sessions)["sessions"]
        path = f"{sessions}/{listed[0]['id']}"
        found += [sorted(listed[0]), asked("GET", path), asked("GET", f"{sessions}/nope"), asked("GET", "/nothing"),
                  asked("POST", f"{path}/approvals", {"allow": 1}), asked("POST", f"{path}/approvals", {"request_id": "x", "allow": True}),
                  asked("POST", f"{path}/prompt", {"text": "Read app.py"}), asked("DELETE", path)]
        self.until(lambda: time.sleep(arty_code_server.LOOK_SECONDS) or api.asked("GET", path)["state"] == arty_code_server.ENDED)
        found.append(asked("POST", f"{path}/prompt", {"text": "More"}))
        stranger = arty_code_server.Api(api.address, "w" * 40)
        try:
            stranger.asked("GET", sessions)
        except arty_code_server.TurnedDown as refused:
            found.append((refused.status, refused.said))
        return found


if __name__ == "__main__":
    unittest.main()
