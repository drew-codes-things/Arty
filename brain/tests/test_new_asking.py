import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import asked_calls  # noqa: E402
import new_asking  # noqa: E402
import store  # noqa: E402
import turns_taken  # noqa: E402

NOW = 1_700_000_000.0
HALF_AN_HOUR = 1800
QUESTION, STEP = "running `git push`", [("workspace__run_command", {"command": "git push"})]


def asking(at, asked_in="", answered_in=""):
    return new_asking.Asking(at, asked_in, answered_in)


def use(*turns):
    return new_asking.Use(NOW, turns)


class WhatIsANewAsking(unittest.TestCase):
    def test_without_ids_it_takes_more_than_half_an_hour(self):
        for used in (use(), use("", ""), use("ask", "yes"), use("ask", "")):
            for after, is_new in ((HALF_AN_HOUR - 60, False), (HALF_AN_HOUR, False), (HALF_AN_HOUR + 1, True)):
                with self.subTest(used=used, after=after):
                    self.assertIs(new_asking.is_new_since(asking(NOW + after), [used]), is_new)

    def test_with_all_ids_it_only_has_to_come_later(self):
        for after, is_new in ((-1, False), (0, False), (1, True)):
            with self.subTest(after=after):
                self.assertIs(new_asking.is_new_since(asking(NOW + after, "ask-2", "yes-2"), [use("ask-1", "yes-1")]), is_new)

    def test_one_missing_id_anywhere_brings_the_wait_back(self):
        for asked, used in ((("ask-2", ""), [use("ask-1", "yes-1")]), (("", "yes-2"), [use("ask-1", "yes-1")]), (("ask-2", "yes-2"), [use("ask-1", "")]),
                            (("ask-2", "yes-2"), [use("", "yes-1")]), (("ask-2", "yes-2"), [use()]), (("ask-3", "yes-3"), [use(), use("ask-2", "yes-2")])):
            with self.subTest(asked=asked, used=used):
                self.assertFalse(new_asking.is_new_since(asking(NOW + 60, *asked), used))
                self.assertTrue(new_asking.is_new_since(asking(NOW + HALF_AN_HOUR + 1, *asked), used))

    def test_the_id_of_the_question_or_of_the_answer_is_never_new_again(self):
        for asked in (("ask-1", "yes-2"), ("ask-2", "yes-1"), ("ask-1", ""), ("", "yes-1"), ("yes-1", "ask-2")):
            with self.subTest(asked=asked):
                self.assertFalse(new_asking.is_new_since(asking(NOW + 10 * HALF_AN_HOUR, *asked), [use("ask-1", "yes-1"), use("ask-9", "yes-9")]))

    def test_nothing_known_about_the_asking_is_not_new(self):
        self.assertFalse(new_asking.is_new_since(None, [use()]))


class WhenItWasAsked(unittest.TestCase):
    chat = [{"role": "user", "content": "push it"}, {"role": "assistant", "content": f"{asked_calls.policy.QUESTION_START}{QUESTION}. OK?"},
            {"role": "user", "content": "yes"}]

    def noted(self, at, asked_at=None, turn="ask"):
        with unittest.mock.patch.object(turns_taken, "current_id", return_value=turn), unittest.mock.patch.object(asked_calls.time, "time", return_value=at):
            asked_calls.note(QUESTION, STEP, self.chat[:1], {}, asked_at=asked_at)

    def test_a_question_asked_again_counts_from_its_last_time_and_names_both_ids(self):
        now = time.time()
        self.noted(now, asked_at=now - 3600)
        with unittest.mock.patch.object(turns_taken, "current_id", return_value="yes"):
            self.assertEqual(asked_calls.asking_answered(QUESTION, self.chat), new_asking.Asking(now, "ask", "yes"))
        self.assertEqual(asked_calls.asked_at(QUESTION, STEP, self.chat), now - 3600)

    def test_a_note_older_than_its_used_yes_is_kept_counts_no_more(self):
        for age, counts in ((new_asking.A_YES_COUNTS_FOR_SECONDS - 60, True), (new_asking.A_YES_COUNTS_FOR_SECONDS + 60, False)):
            with self.subTest(age=age):
                self.noted(time.time() - age)
                self.assertIsNotNone(json.loads(store.asked_calls_of(asked_calls.place_of(QUESTION, self.chat))))
                self.assertIs(asked_calls.covers(QUESTION, QUESTION, STEP, self.chat, {}), counts)


if __name__ == "__main__":
    unittest.main()
