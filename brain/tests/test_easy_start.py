import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import chat_engine  # noqa: E402
import easy_start  # noqa: E402

from chat_engine import MODEL, SAID  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
LONGEST_SECONDS = 90
CODE = re.compile(r"Setup code .*: ([0-9A-Z-]+)")


class StayHere(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class FromTheFirstStart(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-easy-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.engine = chat_engine.ChatEngine(key=chat_engine.KEY, uses_tools=False)
        self.addCleanup(self.engine.close)
        self.port, self.cookie = easy_start.free_port(), ""

    def start(self) -> subprocess.Popen:
        secrets = self.folder / "secrets"
        given = {name: value for name, value in os.environ.items() if name not in ("BRAIN_API_KEY", "MCPO_API_KEY", "ARTY_API_KEY", "ARTY_ENGINE_URL")}
        environment = {**given, "BRAIN_PORT": str(self.port), "BRAIN_HOST": "127.0.0.1", "BRAIN_DB": str(self.folder / "arty.db"),
                       "BRAIN_CONFIG": str(self.folder / "live" / "brain.json"), "ARTY_CONVERSATIONS": str(self.folder / "talks"),
                       "ARTY_OWN_SECRETS": str(secrets), "ARTY_HOME_ENGINE_FILE": str(secrets / "home-engine.json"),
                       "ONLINE_MODELS_FILE": str(secrets / "online-models.json"), "ARTY_SHOWS_SETUP_CODE": "1", "ARTY_INSTALL_COMMAND": "made-up & command",
                       "HUB_URL": f"http://127.0.0.1:{easy_start.free_port()}"}
        log = open(self.folder / "log", "a", encoding="utf-8")
        self.addCleanup(log.close)
        started = subprocess.Popen([sys.executable, "easy_start.py"], cwd=BRAIN_FOLDER, env=environment, stdout=log, stderr=log)
        self.addCleanup(self.end, started)
        return started

    def end(self, started: subprocess.Popen) -> None:
        if started.poll() is None and os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(started.pid)], capture_output=True, check=True)
        elif started.poll() is None:
            started.terminate()
        started.wait(LONGEST_SECONDS)

    def log(self) -> str:
        return (self.folder / "log").read_text(encoding="utf-8")

    def wait_until(self, is_true, what: str):
        ends = time.monotonic() + LONGEST_SECONDS
        while not (found := is_true()):
            if time.monotonic() > ends:
                self.fail(f"waited {LONGEST_SECONDS} s until {what}\n{self.log()[-4000:]}")
            time.sleep(0.2)
        return found

    def ask(self, path: str, data: bytes | None = None, **headers) -> tuple[int, str, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.build_opener(StayHere).open(request, timeout=LONGEST_SECONDS) as answer:
                return answer.status, answer.read().decode(), dict(answer.headers)
        except urllib.error.HTTPError as answer:
            with answer:
                return answer.code, answer.read().decode(), dict(answer.headers)

    def health(self) -> dict:
        with contextlib.suppress(OSError):
            return json.loads(self.ask("/health")[1])
        return {}

    def send(self, step: str, **fields) -> tuple[int, str, dict]:
        return self.ask(f"/setup/{step}", urllib.parse.urlencode(fields).encode(), Origin=f"http://127.0.0.1:{self.port}", Cookie=self.cookie)

    def set_up(self) -> str:
        code = self.wait_until(lambda: CODE.search(self.log()), "the code is shown")[1]
        self.wait_until(lambda: self.health().get("setting_up"), "the setup pages answer")
        self.cookie = self.send("code", code=code)[2]["Set-Cookie"].split(";")[0]
        answers = [self.send("you", name="Sam", time_zone="Europe/London", crisis_help="Call 112."),
                   self.send("engine", kind="home", address=self.engine.address, key=chat_engine.KEY), self.send("model", model=MODEL),
                   self.send("parts"), self.send("finish")]
        self.assertEqual([status for status, _, _ in answers], [303, 303, 303, 303, 200], answers)
        return re.search(r"sk-arty-[0-9a-f]+", answers[-1][1])[0]

    def test_the_brain_takes_over_from_the_setup_pages_and_answers_with_the_engine(self):
        started = self.start()
        key = self.set_up()
        self.wait_until(lambda: self.health() == {"ok": True}, "the brain answers")
        self.assertIsNone(started.poll())
        for path in ("/setup", "/setup/you"):
            status, page, _ = self.ask(path, Cookie=self.cookie)
            self.assertEqual(status, 401)
            self.assertIn("run <code>made-up &amp; command setup</code>", page)
        asked = json.dumps({"model": "Arty", "messages": [{"role": "user", "content": "Which colour is a clear sky at noon?"}]}).encode()
        self.assertEqual(self.ask("/v1/chat/completions", asked, Authorization="Bearer wrong")[0], 401)
        status, text, _ = self.ask("/v1/chat/completions", asked, **{"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        self.assertEqual(status, 200, self.log()[-4000:])
        self.assertIn(SAID, json.loads(text)["choices"][0]["message"]["content"])
        self.assertNotIn(key, self.log())
        self.assertNotIn(chat_engine.KEY, self.log())

    @unittest.skipIf(os.name == "nt", "a signal that can be caught needs a POSIX system")
    def test_a_stop_ends_every_program(self):
        started = self.start()
        self.set_up()
        self.wait_until(lambda: self.health() == {"ok": True}, "the brain answers")
        started.send_signal(signal.SIGTERM)
        self.assertEqual(started.wait(LONGEST_SECONDS), 0)
        self.assertEqual(self.health(), {})

    @unittest.skipUnless(fcntl, "folders are locked on Linux and macOS")
    def test_a_settings_file_that_is_busy_at_the_start_does_not_end_the_brain(self):
        started = self.start()
        self.set_up()
        self.wait_until(lambda: self.health() == {"ok": True}, "the brain answers")
        self.end(started)
        live = self.folder / "live" / "brain.json"
        for file in (live, live.with_name("brain.json.shipped")):
            file.write_text(json.dumps({name: value for name, value in json.loads(file.read_text()).items() if name != "max_tool_rounds"}))
        before = live.read_bytes()
        folder = os.open(live.parent, os.O_RDONLY)
        try:
            fcntl.flock(folder, fcntl.LOCK_EX)
            started = self.start()
            self.wait_until(lambda: self.health() == {"ok": True} or started.poll() is not None, "the brain answers while the file is busy")
            self.assertIsNone(started.poll(), self.log()[-4000:])
            self.assertIn("starting with the settings as they are", self.log())
            self.assertEqual(live.read_bytes(), before)
        finally:
            os.close(folder)
        self.wait_until(lambda: "the settings file is up to date now" in self.log(), "the settings are written")
        self.assertIn("max_tool_rounds", json.loads(live.read_text()))
        self.assertIsNone(started.poll())

    @unittest.skipIf(os.name == "nt", "a signal that can be caught needs a POSIX system")
    def test_a_stop_while_it_waits_for_the_setup_ends_cleanly(self):
        started = self.start()
        self.wait_until(lambda: self.health().get("setting_up"), "the setup pages answer")
        started.send_signal(signal.SIGTERM)
        self.assertEqual(started.wait(LONGEST_SECONDS), 0)


class Together(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-together-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "stays.py").write_text("import time\ntime.sleep(600)\n")
        (self.folder / "fails.py").write_text("import sys\nsys.exit(3)\n")
        (self.folder / "ends.py").write_text("")
        code = mock.patch.object(easy_start, "CODE", self.folder)
        code.start()
        self.addCleanup(code.stop)
        self.made = []

    def run_with(self, names: list[str], is_stopping: threading.Event) -> int:
        real = subprocess.Popen

        def noted(*arguments, **options):
            self.made.append(real(*arguments, **options))
            return self.made[-1]
        with mock.patch.object(easy_start.subprocess, "Popen", side_effect=noted), self.assertNoLogs("brain", "CRITICAL"):
            return easy_start.run_together(names, dict(os.environ), is_stopping)

    def test_when_one_ends_the_other_is_ended_and_the_failure_is_passed_on(self):
        for name, code in (("fails.py", 3), ("ends.py", 1)):
            with self.subTest(name):
                self.assertEqual(self.run_with(["stays.py", name], threading.Event()), code)
                self.assertTrue(all(program.poll() is not None for program in self.made))

    def test_a_wish_to_stop_ends_both_without_a_failure(self):
        is_stopping = threading.Event()
        is_stopping.set()
        self.assertEqual(self.run_with(["stays.py", "stays.py"], is_stopping), 0)
        self.assertTrue(all(program.poll() is not None for program in self.made))


class BusyAtTheStart(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.live = Path(folder.name) / "brain.json"
        for place in (mock.patch.object(easy_start.setup_settings, "live_file", return_value=self.live), mock.patch.object(easy_start, "SECONDS_BETWEEN_WRITES", 0)):
            place.start()
            self.addCleanup(place.stop)

    def test_without_any_settings_a_finished_setup_does_not_start(self):
        busy = easy_start.settings_file.BusySettingsFile(easy_start.settings_file.BUSY)
        with mock.patch.object(easy_start.setup_settings, "bring_up_to_date", side_effect=busy), \
                mock.patch.object(easy_start.setup_state, "is_done", return_value=True), self.assertRaises(easy_start.settings_file.BusySettingsFile):
            easy_start.bring_settings_up_to_date(threading.Event())

    def test_it_tries_again_until_the_file_is_free_and_says_when_it_can_not_be_written(self):
        busy = easy_start.settings_file.BusySettingsFile(easy_start.settings_file.BUSY)
        for last, level, said in ((True, "INFO", "up to date now"), (OSError("the disk is full"), "ERROR", "the disk is full")):
            with self.subTest(said), mock.patch.object(easy_start.setup_settings, "bring_up_to_date", side_effect=[busy, busy, last]) as tried, \
                    self.assertLogs("brain.easy_start", level) as told:
                easy_start.write_the_settings_later(threading.Event())
            self.assertEqual(tried.call_count, 3)
            self.assertIn(said, told.output[-1])


class Programs(unittest.TestCase):
    def test_an_engine_address_that_was_set_by_hand_needs_no_bridge(self):
        given = {"ARTY_ENGINE_URL": "http://127.0.0.1:11438"}
        self.assertEqual(easy_start.programs(given), ([easy_start.BRAIN], given))

    def test_the_bridge_gets_a_new_key_at_every_start(self):
        (names, first), (_, second) = easy_start.programs({}), easy_start.programs({})
        self.assertEqual(names, [easy_start.BRIDGE, easy_start.BRAIN])
        self.assertNotEqual(first["ARTY_ENGINE_KEY"], second["ARTY_ENGINE_KEY"])
        self.assertEqual(first["ARTY_ENGINE_URL"], f"http://127.0.0.1:{first['ARTY_BRIDGE_PORT']}")


if __name__ == "__main__":
    unittest.main()
