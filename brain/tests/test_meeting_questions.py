import json
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import ScriptedWorld, reply_of, user  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import meeting_notes  # noqa: E402
import native_calls  # noqa: E402
import personal  # noqa: E402

SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text(encoding="utf-8"))
HEARD = "[00:05] Speaker 1: I'll send the budget."


class AskedInAChat(ScriptedWorld):
    def test_what_did_i_promise_in_tuesdays_meeting_is_answered_from_the_note(self):
        personal.init()
        started = datetime(2026, 12, 22, 10, 0)
        personal.note_save(meeting_notes.written("Budget", started.timestamp(), ["Speaker 1: send the budget to Sam"], True, "Money.", HEARD))
        self.config["lookups"] = SHIPPED["lookups"]
        sent = []

        def model(url, body=None, **options):
            sent.append(json.dumps(body))
            return reply_of("Speaker 1 promised to send the budget to Sam.")
        with mock.patch.object(personal, "datetime", wraps=datetime) as clock, \
                mock.patch.object(connections, "http_json", side_effect=model):
            clock.now.return_value = datetime(2026, 12, 23, 9, 0)
            answer = brain.run_turn([user("What did I promise in Tuesday's meeting?")])
        self.assertIn("send the budget to Sam", str(answer))
        self.assertTrue(any("[note_search]" in body and "Speaker 1: send the budget to Sam" in body for body in sent), sent)

    def test_a_day_without_a_meeting_is_left_to_the_model(self):
        personal.init()
        self.config["lookups"] = SHIPPED["lookups"]
        said = "What did I promise in Tuesday's meeting?"
        with mock.patch.object(personal, "note_search", return_value=personal.NO_NOTES_MATCH) as searched:
            self.assertEqual(native_calls.NO_LOOKUP, native_calls.look_up_first(self.config, said))
        searched.assert_called_once()

    def test_only_questions_about_what_was_said_look_up_the_notes(self):
        rule = next(rule for rule in SHIPPED["lookups"] if rule["tool"] == "note_search")
        for said, wanted in (("What did I promise in Tuesday's meeting?", True), ("what was agreed at the meeting", True),
                             ("In yesterday's meeting, what did Sam say?", True), ("When is Tuesday's meeting?", False),
                             ("Move the meeting to Friday", False), ("What did Sam say about dinner?", False)):
            self.assertEqual(wanted, bool(re.search(rule["pattern"], said, re.IGNORECASE)), said)


if __name__ == "__main__":
    unittest.main()
