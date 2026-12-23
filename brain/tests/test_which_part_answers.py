import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_stream_stop import JUDGED_REPLY  # noqa: E402
from tryout_harness import TryoutTurns  # noqa: E402

import coach  # noqa: E402
import coach_chat  # noqa: E402
import coach_rules  # noqa: E402
import coach_store  # noqa: E402
import coach_words  # noqa: E402
import honesty  # noqa: E402
import reminder_replies  # noqa: E402
import store  # noqa: E402
import writing_voice  # noqa: E402
from coach_table import every  # noqa: E402

tearDownModule = isolated_state.clear
LETTER = ("Dear Sam, thanks for the lovely evening. Could you remind me on Friday at 9 to bring the keys? "
          "The garden is coming along well and the beans are up. Love, Robin")
PLAIN_LETTER = "Dear Sam, thanks for the lovely evening. The garden is coming along well and the beans are up. Love, Robin"


def switched_on() -> list[dict]:
    return [row for row in store.list_schedules() if row["enabled"]]


class OnePartAnswers(TryoutTurns):
    def setUp(self):
        super().setUp()
        coach.forget_all()
        self.addCleanup(coach.forget_all)
        for row in store.list_schedules():
            store.update_schedule(row["id"], enabled=0, next_run=None)
        self.enterContext(unittest.mock.patch.object(honesty, "ask_judge", side_effect=lambda *given, **named: dict(JUDGED_REPLY)))

    def test_a_writing_voice_request_with_a_reminder_in_it_does_neither_and_says_so(self):
        reminder = "remind me tomorrow at 5pm to call mum"
        for ask in (f"learn my writing voice from this:\n\n{LETTER}", f"Learn my writing voice: {LETTER}", f"Does this sound like me?\n\n{LETTER}",
                    f"{LETTER}\n\nDoes this sound like me?", f"is this how I write: {LETTER}", f"Does this sound like me? Also {reminder}",
                    f"{reminder}\nDoes this sound like me?", f"Does this sound like me?\n\n{PLAIN_LETTER}\n\nAlso {reminder}",
                    f"Learn my writing voice from this and {reminder}:\n\n{LETTER}", f"learn my writing voice from this file and {reminder}",
                    f"correct my writing voice: I use a lot of commas. Also {reminder}"):
            with self.subTest(ask):
                self.assertEqual(self.chat(ask), writing_voice.A_REMINDER_TOO)
                self.assertEqual((switched_on(), self.bodies, writing_voice.load()), ([], [], None))
                kept = "".join(path.read_text() for path in self.conversations.rglob("*") if path.is_file())
                self.assertIn(writing_voice.KEPT_WITH_A_REMINDER, kept)
                for private in ("Dear Sam", "bring the keys", "call mum"):
                    self.assertNotIn(private, kept)

    def test_each_on_its_own_still_works(self):
        self.assertRegex(self.chat(f"learn my writing voice from this:\n\n{PLAIN_LETTER}"), r"^That has \d+ words of your own writing")
        self.assertEqual(switched_on(), [])
        told = self.chat("remind me tomorrow at 5pm to ask whether this sounds like me")
        self.assertEqual(len(switched_on()), 1, told)

    def test_only_a_short_answer_to_the_coach_is_one(self):
        for question in (coach_words.ASK_TO_KEEP.format(id=3, words="drink water"), f"I'll ask you every hour. {coach_chat.SHALL_I}"):
            messages = [{"role": "user", "content": "x"}, {"role": "assistant", "content": f"Reminder set.\n\n{question}"}, {"role": "user", "content": "y"}]
            for said, is_one in ((" delete it ", True), ("yes", True), ("cancel the reminder", False), ("no" + ", thanks" * 9, False), ("what?", False)):
                with self.subTest(said=said, question=question):
                    self.assertEqual(coach_chat.answers_its_question(said, messages), is_one)
        self.assertFalse(coach_chat.answers_its_question("delete it", [{"role": "assistant", "content": "Reminder set."}, {"role": "user", "content": "delete it"}]))

    def answer_after_a_reminder_and_the_question(self, answer: str) -> str:
        rule = coach_store.rules()[0]
        asked = "Remind me tomorrow at 9am to water the plants"
        told = self.chat(asked)
        about_it = reminder_replies.Told(tuple((row["id"], row["created"]) for row in switched_on()))
        self.assertTrue(about_it.reminders, told)
        question = coach_words.ASK_TO_KEEP.format(id=rule["id"], words=rule["words"])
        messages = [{"role": "user", "content": asked}, {"role": "assistant", "content": f"{told}\n\n{question}"},
                    {"role": "user", "content": answer}]
        with unittest.mock.patch.object(reminder_replies, "previous", return_value=about_it):
            return self.chat(answer, messages=messages)

    def test_a_no_to_keeping_a_rule_leaves_the_reminder_in_the_same_reply(self):
        for answer in ("delete it", "forget it", "no", "drop it, thanks"):
            with self.subTest(answer):
                coach.forget_all()
                for row in switched_on():
                    store.update_schedule(row["id"], enabled=0, next_run=None)
                coach_store.add(coach_rules.read(every("ask me how I am", "1 hours"), "ask me how I am every hour", []).rule, time.time())
                told = self.answer_after_a_reminder_and_the_question(answer)
                self.assertEqual([row["message"] for row in switched_on()], ["Water the plants."], told)
                self.assertEqual(coach_store.rules(), [], told)


if __name__ == "__main__":
    unittest.main()
