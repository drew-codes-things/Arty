import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import meeting_notes  # noqa: E402
import personal  # noqa: E402
import store  # noqa: E402

TUESDAY = datetime(2026, 12, 22, 10, 0)
WEDNESDAY = datetime(2026, 12, 23, 9, 0)


class AskingLater(unittest.TestCase):
    def keep(self, title, started, item, transcript="[00:01] Speaker 2: hello"):
        personal.note_save(meeting_notes.written(title, started.timestamp(), [item], True, "A summary.", transcript), 100_000)

    def ask(self, words, now=WEDNESDAY):
        with mock.patch.object(personal, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            return personal.note_search(words)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        database = mock.patch.object(store, "DB_FILE", os.path.join(folder.name, "arty.db"))
        database.start()
        self.addCleanup(database.stop)
        store.init()
        personal.init()
        self.keep("Garden", datetime(2026, 12, 15, 10, 0), "Speaker 1: buy seeds")
        self.keep("Budget", TUESDAY, "Speaker 1: send the budget to Sam (by Friday)", "[00:09] Speaker 2: the printer is broken")
        self.keep("Holiday", datetime(2026, 12, 21, 10, 0), "Speaker 3: book the hotel")

    def test_what_did_i_promise_in_tuesdays_meeting(self):
        for asked in ("What did I promise in Tuesday's meeting?", "promise tuesday meeting", "yesterday's meeting",
                      "the meeting on 22 December", "what did I say I'd do by Friday in Tuesday's meeting", "meeting on the 22nd",
                      "last Tuesday's meeting"):
            with self.subTest(asked=asked):
                found = self.ask(asked)
                self.assertIn("send the budget to Sam (by Friday)", found)
                self.assertIn(meeting_notes.WHO_IS_WHO, found)
                self.assertNotIn("buy seeds", found)
                self.assertNotIn("book the hotel", found)

    def test_a_day_without_a_meeting_is_not_answered_from_another_day(self):
        self.keep("Plans", datetime(2026, 12, 21, 14, 0), "Speaker 1: call", "[00:01] Speaker 1: the Thursday meeting, promise")
        self.assertEqual(personal.NO_NOTES_MATCH, self.ask("promise Thursday meeting"))
        for asked in ("What did I promise in Thursday's meeting?", "what did I promise in today's meeting"):
            self.assertEqual(personal.NO_NOTES_MATCH, self.ask(asked), asked)

    def test_on_a_tuesday_it_is_todays_meeting_or_else_last_weeks(self):
        self.assertIn("send the budget", self.ask("Tuesday's meeting", TUESDAY.replace(hour=15)))
        week_later = datetime(2026, 12, 29, 9, 0)
        self.assertIn("send the budget", self.ask("Tuesday's meeting", week_later))
        self.assertIn("send the budget", self.ask("last Tuesday's meeting", week_later))

    def test_without_a_day_the_meeting_that_fits_the_words_comes_first_and_shows_what_was_said(self):
        found = self.ask("what was said about the printer in the meeting")
        self.assertLess(found.index("Budget"), found.index("Holiday"))
        self.assertIn("Said in it:\n[00:09] Speaker 2: the printer is broken", found)
        self.assertLess(self.ask("what did I promise in the meeting").index("Budget"),
                        self.ask("what did I promise in the meeting").index("Holiday"))

    def test_ordinary_notes_are_found_as_before(self):
        personal.note_save("The meeting room code is 4417")
        self.assertIn("4417", self.ask("meeting room code"))
        found = self.ask("room code")
        self.assertIn("4417", found)
        self.assertNotIn(meeting_notes.WHO_IS_WHO, found)


if __name__ == "__main__":
    unittest.main()
