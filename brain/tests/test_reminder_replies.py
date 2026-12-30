import sqlite3
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import brain  # noqa: E402
import connections  # noqa: E402
import personal  # noqa: E402
import reminder_replies  # noqa: E402
import reminder_words  # noqa: E402
import reply_tags  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import test_round_timings  # noqa: E402
import tryout_places  # noqa: E402
import tryouts  # noqa: E402
import turn_limits  # noqa: E402
import understanding  # noqa: E402
import undo  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

DAILY = "Remind me every day at 8am to take my pills"
UNSURE = "Remind me at 5 or 6 to take my pills"
SOON = "Remind me in 10 minutes to take my pills"
ONE_CLEAR_ONE_UNSURE = f"{SOON} and remind me at 5 or 6 to call mum"
PLANTS = "Remind me every day at 9am to water the plants"
NOT_SET = "OK, I haven't set that reminder."
NOTHING_CHANGED = "OK, nothing has changed."
LEFT_TO_THE_MODEL = "What do you mean?"
WHICH = "Which reminder do you mean? "
THREE_HOURS = 3 * 3600


class Chat:
    def __init__(self, name: str, said: list[dict] | None = None):
        self.caller = brain.Caller("key", name, "owner")
        self.said = list(said or [])

    def say(self, words: str, *model_replies: str) -> str:
        self.said.append({"role": "user", "content": words})
        replies = [test_round_timings.answer(reply) for reply in model_replies for _ in range(2)]
        engine = test_round_timings.TimedEngine(*replies) if replies else AssertionError("the model was asked")
        with mock.patch.object(connections, "http_json", side_effect=engine):
            reply = brain.run_turn(self.said, caller=self.caller)[0]
        self.said.append({"role": "assistant", "content": reply})
        return reply

    def have_the_model_set(self, words: str, model_reply: str) -> str:
        call = {"function": {"name": "schedule_task", "arguments": {"reminder_text": "Pills time", "when": "in 10 minutes"}}}
        engine = test_round_timings.TimedEngine(({"role": "assistant", "content": "", "tool_calls": [call]}, test_round_timings.WARM),
                                                *[test_round_timings.answer(model_reply)] * 2)
        self.said.append({"role": "user", "content": words})
        with mock.patch.object(connections, "http_json", side_effect=engine):
            reply = brain.run_turn(self.said, caller=self.caller)[0]
        self.said.append({"role": "assistant", "content": reply})
        return reply


def restart() -> None:
    reminder_replies._kept.clear()


class OnlyTheReplyBefore(unittest.TestCase):
    def setUp(self):
        test_round_timings.offline_turns(self)
        without_the_pass = mock.patch.object(understanding, "is_on", return_value=False)
        without_the_pass.start()
        self.addCleanup(without_the_pass.stop)
        store.init()
        personal.init()
        for row in store.list_schedules():
            store.update_schedule(row["id"], enabled=0, next_run=None)
        Chat(f"{self.id()} earlier").say(DAILY)
        self.daily = store.list_schedules()[0]
        self.chat = Chat(self.id())

    def others(self) -> list[dict]:
        self.assertEqual(store.get_schedule(self.daily["id"]), self.daily)
        return [row for row in store.list_schedules() if row["id"] != self.daily["id"]]

    def test_never_mind_after_the_question_leaves_the_daily_one(self):
        for words in ("Never mind", "Scratch that", "Forget it."):
            with self.subTest(words=words):
                self.assertEqual(self.chat.say(UNSURE), reminder_words.WHAT_TIME)
                self.assertEqual(self.chat.say(words), NOT_SET)
                self.assertEqual(self.others(), [])

    def test_never_mind_after_the_model_put_the_question(self):
        self.chat.say(f"What's the capital of France? {UNSURE}", "Paris.")
        self.assertEqual(self.chat.say("Never mind"), NOT_SET)
        self.assertEqual(self.others(), [])

    def test_never_mind_after_which_half_of_the_day(self):
        self.assertIn("Do you mean 9 in the morning", self.chat.say("Remind me tomorrow at 9 to go to bed"))
        self.assertEqual(self.chat.say("Never mind"), NOT_SET)
        self.assertEqual(self.others(), [])

    def test_a_reminder_that_has_gone_off_is_never_swapped_for_the_daily_one(self):
        for words in ("Scratch that", "Make it 20", "Never mind"):
            with self.subTest(words=words):
                self.chat.say(SOON)
                store.update_schedule(self.others()[0]["id"], enabled=0, next_run=None)
                reply = self.chat.say(words)
                self.assertEqual(reply.startswith(WHICH), words != "Never mind", reply)
                self.assertEqual(self.chat.say("Never mind") if reply.startswith(WHICH) else reply, "OK, nothing has changed.")
                self.assertEqual(self.others(), [])

    def test_only_the_new_one_of_two_with_the_same_words_changes(self):
        self.chat.say(SOON)
        self.assertTrue(self.chat.say("Make it 20").startswith('Reminder changed: "Take my pills."'))
        self.assertAlmostEqual((self.others()[0]["next_run"] - time.time()) / 60, 20, delta=2)
        self.assertTrue(self.chat.say("Scratch that").startswith("Cancelled: Take my pills. (once at "))
        self.assertEqual(self.others(), [])

    def test_a_reply_before_the_last_one_does_not_count(self):
        self.chat.say(SOON)
        made = self.others()
        self.chat.say("Thanks!", "You're welcome.")
        self.assertEqual(self.chat.say("Make it 20", "Twenty what?"), "Twenty what?")
        self.assertEqual(self.others(), made)
        self.chat.say("Thanks!", "You're welcome.")
        self.assertEqual(self.chat.say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_never_mind_long_after_the_question_is_left_to_the_model(self):
        self.chat.say(UNSURE)
        self.chat.say("Thanks!", "You're welcome.")
        self.assertEqual(self.chat.say("Never mind", "No problem."), "No problem.")
        self.assertEqual(self.others(), [])

    def test_scratch_that_in_a_chat_with_no_reminders_is_left_to_the_model(self):
        self.chat.say("Tell me a joke", "Knock knock.")
        self.assertEqual(self.chat.say("Scratch that", "Another one then."), "Another one then.")
        self.assertEqual(self.others(), [])

    def test_another_chat_with_the_same_words_does_not_count(self):
        self.chat.say(SOON)
        made = self.others()
        other = Chat(f"{self.id()} other", self.chat.said)
        self.assertEqual(other.say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_an_old_reply_that_is_still_the_last_one_counts(self):
        self.chat.say(SOON)
        clock = time.time
        with mock.patch.object(time, "time", side_effect=lambda: clock() + THREE_HOURS):
            self.assertTrue(self.chat.say("Scratch that").startswith("Cancelled: "))
        self.assertEqual(self.others(), [])

    def test_the_one_the_model_made_is_known_whatever_it_said(self):
        self.chat.have_the_model_set(f"What's the capital of France? {SOON}", "All done.")
        self.assertEqual([row["message"] for row in self.others()], ["Pills time"])
        self.assertTrue(self.chat.say("Scratch that").startswith("Cancelled: Pills time"))
        self.assertEqual(self.others(), [])

    def test_oh_wait_changes_the_one_just_made(self):
        self.chat.say("Remind me tomorrow at 5pm to call mum")
        self.assertIn("18:00", self.chat.say("Oh wait, 6pm"))
        self.assertEqual([row["description"][-5:] for row in self.others()], ["18:00"])

    def test_a_correction_with_another_question_still_gets_its_answer(self):
        self.chat.say(SOON)
        reply = self.chat.say("No, make it 20 and what's the capital of France?", "Paris is the capital.")
        self.assertTrue(reply.startswith('Paris is the capital.\n\nReminder changed: "Take my pills."'), reply)

    def test_a_new_reminder_that_got_the_number_of_a_deleted_one_is_left_alone(self):
        for words in ("Scratch that", "Make it 6pm", "Never mind"):
            with self.subTest(words=words):
                self.chat.say(SOON)
                number = self.others()[0]["id"]
                undo.undo_last()
                Chat(f"{self.id()} other").say(PLANTS)
                plants = self.others()
                self.assertEqual([row["id"] for row in plants], [number])
                reply = self.chat.say(words)
                self.assertEqual(self.others(), plants)
                self.assertTrue(reply.startswith(NOTHING_CHANGED if words == "Never mind" else WHICH), reply)
                undo.undo_last()

    def test_taking_back_something_that_is_no_reminder_is_left_to_the_model(self):
        for added, words in (("Add milk to my shopping list", "Delete that"),
                             ("Add dentist to my calendar tomorrow at 3pm", "Cancel that")):
            with self.subTest(words=words):
                self.chat.say(SOON)
                made = self.others()
                self.chat.say(added)
                self.assertEqual(self.chat.say(words, LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
                self.assertEqual(self.others(), made)

    def test_scratch_that_after_a_reminder_was_cancelled_asks_which(self):
        def undone(_config):
            return undo.undo_last()

        for words, reply in (("Scratch that", "Cancelled: "), ("Cancel my pills in ten reminder", "Cancelled: "), ("Undo that", "Undone: ")):
            with self.subTest(words=words), mock.patch.object(shortcuts, "undo_last_turn", undone):
                self.chat.say("Remind me in 10 minutes to take my pills in ten")
                self.assertTrue(self.chat.say(words).startswith(reply))
                self.assertEqual(self.others(), [])
                self.assertTrue(self.chat.say("Scratch that").startswith(WHICH))

    def test_never_mind_after_a_reminder_was_cancelled_is_left_to_the_model(self):
        self.chat.say(SOON)
        self.chat.say("Scratch that")
        self.assertEqual(self.chat.say("Never mind", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)

    def test_never_mind_with_one_set_drops_only_the_question(self):
        self.assertTrue(self.chat.say(ONE_CLEAR_ONE_UNSURE, "OK.").endswith(reminder_words.WHAT_TIME))
        made = self.others()
        self.assertEqual([row["message"] for row in made], ["Take my pills."])
        self.assertEqual(self.chat.say("Never mind"),
                         f"{NOT_SET} Still set: #{made[0]['id']} Take my pills. ({made[0]['description']}).")
        self.assertEqual(self.others(), made)

    def test_a_new_time_with_a_question_open_leaves_the_one_that_is_set(self):
        self.chat.say(ONE_CLEAR_ONE_UNSURE, "OK.")
        made = self.others()
        self.assertEqual(self.chat.say("Make it 6pm", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_the_last_reply_is_still_known_after_a_restart(self):
        for words, reply in (("Never mind", "Cancelled: Take my pills."), ("Make it 20", 'Reminder changed: "Take my pills."')):
            with self.subTest(words=words):
                self.chat.say(SOON)
                restart()
                self.assertTrue(self.chat.say(words).startswith(reply))
        self.chat.say(UNSURE)
        restart()
        self.assertEqual(self.chat.say("Never mind"), NOT_SET)

    def test_a_private_chat_is_known_only_until_a_restart(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.chat.say(SOON)
            self.assertTrue(self.chat.say("Make it 20").startswith("Reminder changed: "))
            made = self.others()
            restart()
            self.assertEqual(self.chat.say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_a_record_that_cannot_be_saved_lasts_until_a_restart(self):
        broken = sqlite3.OperationalError("disk full")
        with mock.patch.object(store, "keep_reminder_reply", side_effect=broken), self.assertLogs("brain", "WARNING"):
            self.chat.say(SOON)
        with mock.patch.object(store, "reminder_reply", side_effect=broken):
            self.assertTrue(self.chat.say("Make it 20").startswith("Reminder changed: "))
            made = self.others()
            restart()
            with self.assertLogs("brain", "WARNING"):
                self.assertEqual(self.chat.say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_the_same_reply_to_other_words_does_not_count(self):
        self.chat.say("Tell me a joke", "All done.")
        before = list(self.chat.said)
        self.assertEqual(self.chat.have_the_model_set(f"What's the capital of France? {SOON}", "All done."), "All done.")
        made = self.others()
        self.chat.said = before
        self.assertEqual(self.chat.say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
        self.assertEqual(self.others(), made)

    def test_the_oldest_replies_are_dropped_first(self):
        with mock.patch.object(reminder_replies, "MOST_KEPT", 2):
            for between in (lambda: None, restart):
                chats = [Chat(f"{self.id()} {between} {place}") for place in range(3)]
                for chat in chats:
                    chat.say(SOON)
                between()
                with self.subTest(between=between):
                    self.assertEqual(chats[0].say("Scratch that", LEFT_TO_THE_MODEL), LEFT_TO_THE_MODEL)
                    self.assertTrue(chats[2].say("Scratch that").startswith("Cancelled: "))

    def test_another_question_beside_a_correction_to_one_that_has_gone_gets_only_its_answer(self):
        self.chat.say(SOON)
        store.update_schedule(self.others()[0]["id"], enabled=0, next_run=None)
        self.assertEqual(self.chat.say("Scratch that. What's the capital of France?", "Paris is the capital."), "Paris is the capital.")

    def test_a_reply_shown_without_its_tags_counts(self):
        with mock.patch.object(reply_tags, "reply_in_words", return_value="nods"):
            self.chat.say(SOON)
        self.chat.said[-1]["content"] = "nods"
        self.assertTrue(self.chat.say("Scratch that").startswith("Cancelled: Take my pills."))


class TheRecord(unittest.TestCase):
    ASKED = [{"role": "user", "content": "Sort out my pills"}]
    NEXT = [*ASKED, {"role": "assistant", "content": "Done."}, {"role": "user", "content": "Scratch that"}]

    def setUp(self):
        store.init()
        self.row = store.create_schedule("Pills", "", None, "at 9", time.time() + THREE_HOURS, "Pills")

    def reply(self, *rows: dict) -> None:
        with reminder_replies.for_turn(self.id(), self.ASKED) as turn:
            for row in rows:
                reminder_replies.note_reminder(row)
        turn.keep("Done.")

    def is_known(self) -> bool:
        with reminder_replies.for_turn(self.id(), self.NEXT):
            return reminder_replies.previous() != reminder_replies.NOTHING

    def test_the_same_reply_given_again_without_a_reminder_forgets_it(self):
        for between in (lambda: None, restart):
            with self.subTest(between=between):
                self.reply(self.row)
                self.assertTrue(self.is_known())
                self.reply()
                between()
                self.assertFalse(self.is_known())

    def test_a_reply_in_test_mode_is_known_only_in_that_test(self):
        mark = tryouts.opened("reminders")
        self.addCleanup(tryouts.clear, "reminders")
        with tryout_places.in_test(mark):
            self.reply(self.row)
            self.assertTrue(self.is_known())
        self.assertFalse(self.is_known())
        restart()
        self.assertFalse(self.is_known())


if __name__ == "__main__":
    unittest.main()
