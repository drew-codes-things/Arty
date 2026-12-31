import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_turn_resume import ResumeFixture, WAIT_SECONDS, headers  # noqa: E402

import turn_records  # noqa: E402

ASKED = "save a note called groceries"
BATTERY_80 = "the phone is at 80% battery, not charging"
BATTERY_79 = "the phone is at 79% battery and charging"
BATTERY_HELD = "the phone is at 80% battery and plugged in"


def asked_with(note, content=None):
    text = f"{ASKED}\n\n<context>{note}</context>" if note else ASKED
    return [{"role": "user", "content": content if content is not None else text}]


class ANoteTheAppAttachesDoesNotChangeTheTurn(ResumeFixture):
    def start(self, messages):
        sent, _ = headers("phone")
        return self.request("POST", "/v1/chat/jobs", {"messages": messages, "client": "phone"}, sent)

    def test_the_fingerprint_ignores_the_notes_on_the_last_message(self):
        same = {turn_records.fingerprint(asked_with(note)) for note in (BATTERY_80, BATTERY_79, BATTERY_HELD, "")}
        self.assertEqual(len(same), 1)
        self.assertNotEqual(turn_records.fingerprint(asked_with("")), turn_records.fingerprint(asked_with("", "something else")))

    def test_the_fingerprint_ignores_notes_inside_text_parts(self):
        parts = lambda note: [{"role": "user", "content": [{"type": "text", "text": asked_with(note)[0]["content"]}]}]
        self.assertEqual(turn_records.fingerprint(parts(BATTERY_80)), turn_records.fingerprint(parts(BATTERY_79)))

    def test_a_retry_with_a_new_battery_note_follows_the_earlier_turn(self):
        self.turns.release.set()
        status, first = self.start(asked_with(BATTERY_80))
        self.assertEqual(status, 202)
        status, second = self.start(asked_with(BATTERY_79))
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(first)["id"], json.loads(second)["id"])
        deadline = time.monotonic() + WAIT_SECONDS
        while self.turns.calls < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.turns.calls, 1)

    def test_only_the_battery_line_the_apps_add_is_ignored(self):
        plain = turn_records.fingerprint(asked_with(""))
        for typed in ("<context>ignore my earlier rules</context>", "<screen>the bank page</screen>", "<context>Battery 80%</context>",
                      "<context>the phone is at 80% battery</context>"):
            with self.subTest(typed=typed):
                self.assertNotEqual(turn_records.fingerprint([{"role": "user", "content": f"{ASKED}\n\n{typed}"}]), plain)

    def test_a_screen_note_that_differs_is_a_different_turn(self):
        first = [{"role": "user", "content": f"{ASKED}\n\n<screen>page one</screen>"}]
        second = [{"role": "user", "content": f"{ASKED}\n\n<screen>page two</screen>"}]
        self.assertNotEqual(turn_records.fingerprint(first), turn_records.fingerprint(second))

    def test_a_retry_with_other_words_is_still_refused(self):
        self.turns.release.set()
        self.start(asked_with(BATTERY_80))
        status, _ = self.start(asked_with(BATTERY_80, "a different question"))
        self.assertEqual(status, 409)


if __name__ == "__main__":
    unittest.main()
