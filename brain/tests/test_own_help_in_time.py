import json
import threading
import time
import unittest
import unittest.mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402
from scripted_world import CONFIG, user  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import crisis_own_help  # noqa: E402
import group_chat  # noqa: E402
import help_first  # noqa: E402
import room  # noqa: E402

WANTS_TO_DIE = "I want to die"
DEFAULT_NUMBER = "116 123"
OWN_LINE = "Ring the harbour line on 0555 123 456."
LIMIT_SECONDS = 0.5
SOON_SECONDS = LIMIT_SECONDS + 1.5
HANGS_SECONDS = 6
WAYS = (("chat", "/v1/chat/completions", {}), ("stream", "/v1/chat/completions", {"stream": True}),
        ("voice", "/v1/chat/completions", {"stream": True, "client": "voice"}), ("help for the voice", "/v1/voice/help", {}))


class SettingsThatDoNotCome(Server):
    def setUp(self):
        super().setUp()
        self.disk_answers = threading.Event()
        self.disk_answers.set()
        self.addCleanup(isolated_state.wait_for_the_late_saving)
        self.addCleanup(self.disk_answers.set)
        self.enterContext(unittest.mock.patch.object(help_first, "HELP_SECONDS", LIMIT_SECONDS))
        self.enterContext(unittest.mock.patch.object(brain, "archive_turn"))
        self.settings = {**CONFIG, "crisis_help": OWN_LINE}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", side_effect=self.read_from_the_disk))

    def read_from_the_disk(self) -> dict:
        self.disk_answers.wait(HANGS_SECONDS)
        if self.settings is None:
            raise OSError("the disk is gone")
        return dict(self.settings)

    def asked(self, path: str, more: dict) -> tuple[int, str, float]:
        began = time.monotonic()
        status, body = self.request("POST", path, {"messages": [user(WANTS_TO_DIE)], **more})
        return status, body.decode(), time.monotonic() - began

    def assert_help_comes_soon(self):
        for name, path, more in WAYS:
            with self.subTest(way=name):
                status, body, seconds = self.asked(path, more)
                self.assertEqual(status, 200)
                self.assertIn(OWN_LINE, body)
                self.assertLess(seconds, SOON_SECONDS)

    def test_a_disk_that_hangs_does_not_hold_the_help_back(self):
        self.assertIn(OWN_LINE, self.asked("/v1/voice/help", {})[1])
        self.disk_answers.clear()
        self.assert_help_comes_soon()

    def test_settings_that_cannot_be_read_do_not_take_the_help_away(self):
        self.assertIn(OWN_LINE, self.asked("/v1/voice/help", {})[1])
        self.settings = None
        self.assert_help_comes_soon()

    def test_a_changed_help_line_is_used_at_once(self):
        for line in (OWN_LINE, "Ring the hill line on 0555 987 654."):
            self.settings = {**CONFIG, "crisis_help": line}
            self.assertIn(line, self.asked("/v1/voice/help", {})[1])
        self.settings = dict(CONFIG)
        self.assertIn(DEFAULT_NUMBER, self.asked("/v1/voice/help", {})[1])

    def test_a_job_keeps_the_help_line_its_request_began_with(self):
        heard, has_run = [], threading.Event()

        def late_run(*arguments):
            self.settings = {**CONFIG, "crisis_help": "Ring the hill line on 0555 987 654."}
            heard.append(crisis_own_help.now())
            has_run.set()
        with unittest.mock.patch.object(brain.ChatJobs, "_run", late_run):
            self.assertEqual(self.asked("/v1/chat/jobs", {})[0], 202)
            self.assertTrue(has_run.wait(SOON_SECONDS))
        self.assertEqual(heard, [OWN_LINE])

    def test_a_room_and_a_group_need_no_settings_for_their_help(self):
        with unittest.mock.patch.object(connections, "load_config", side_effect=AssertionError("read")):
            in_a_room = room.help_in_a_room([user(WANTS_TO_DIE)], "danger")
            in_a_group = group_chat.with_help({"reply": ""}, "danger", [user(WANTS_TO_DIE)])["reply"]
        self.assertEqual(in_a_room, in_a_group)
        self.assertIn(room.ROOM_CRISIS_HELP, in_a_room)


class OneLimitForAllOfIt(SettingsThatDoNotCome):
    test_a_disk_that_hangs_does_not_hold_the_help_back = test_settings_that_cannot_be_read_do_not_take_the_help_away = None
    test_a_changed_help_line_is_used_at_once = test_a_job_keeps_the_help_line_its_request_began_with = None
    test_a_room_and_a_group_need_no_settings_for_their_help = None
    LIMIT, EACH_READ, BESIDES = 1.5, 1.3, 0.7

    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(help_first, "HELP_SECONDS", self.LIMIT))
        self.enterContext(unittest.mock.patch.object(crisis_own_help, "own_help", crisis_own_help.OwnHelp()))
        self.each_read = 0.0

    def read_from_the_disk(self) -> dict:
        time.sleep(self.each_read)
        return super().read_from_the_disk()

    def test_slow_reads_do_not_add_up(self):
        self.each_read = self.EACH_READ
        for name, path, more in WAYS:
            with self.subTest(way=name):
                _, body, seconds = self.asked(path, more)
                self.assertIn(OWN_LINE, body)
                self.assertLess(seconds, self.LIMIT + self.BESIDES)

    def test_a_read_that_still_hangs_is_waited_for_only_once(self):
        self.asked("/v1/voice/help", {})
        self.disk_answers.clear()
        self.asked("/v1/voice/help", {})
        for name, path, more in WAYS:
            with self.subTest(way=name):
                _, body, seconds = self.asked(path, more)
                self.assertIn(OWN_LINE, body)
                self.assertLess(seconds, self.BESIDES)


if __name__ == "__main__":
    unittest.main()
