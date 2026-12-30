import re
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import brain  # noqa: E402
import connections  # noqa: E402
import email_watch  # noqa: E402
import hostile_text  # noqa: E402
import reminder_replies  # noqa: E402
import reminder_words  # noqa: E402
import reply_rules  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402
import test_round_timings  # noqa: E402
import test_schedule_day  # noqa: E402
import weather  # noqa: E402
from reminder_sentences import (ASKED_ABOUT, ASKED_TWICE, CANCELLED, CORRECTED, CORRECTED_REPEATS, NOT_CORRECTED, NOT_REMINDERS, READ_AT_OTHER_MOMENTS, READ_ON_A_WEDNESDAY_MORNING,  # noqa: E402
                                SEVERAL_ASKS, UNCLEAR_CORRECTIONS, UNCLEAR_REPEAT_CORRECTIONS, WEDNESDAY_AFTERNOON, WEDNESDAY_MORNING)
from proven_model import setUpModule  # noqa: E402, F401


def moment_of(row: dict) -> str:
    return f"{datetime.fromtimestamp(row['next_run']):%a %d %b %H:%M}"


class WithAStore(unittest.TestCase):
    def setUp(self):
        store.init()
        for row in store.list_schedules():
            store.update_schedule(row["id"], enabled=0, next_run=None)

    def asked(self, said: str, now: datetime) -> tuple[tuple[str, str] | None, list[dict]]:
        before = {row["id"] for row in store.list_schedules()}
        with test_schedule_day.frozen_at(now):
            done = brain.quick_action(said)
        return done, [row for row in store.list_schedules() if row["id"] not in before]


class ReminderTable(WithAStore):
    def test_every_sentence_is_saved_with_its_time_its_day_and_its_text(self):
        table = [(WEDNESDAY_MORNING, *row) for row in READ_ON_A_WEDNESDAY_MORNING] + list(READ_AT_OTHER_MOMENTS)
        self.assertGreaterEqual(len(table), 120)
        for now, said, what, expected in table:
            with self.subTest(said=said, now=now):
                done, made = self.asked(said, now)
                self.assertEqual([(row["message"], moment_of(row)) for row in made], [(what, expected)], done)

    def test_a_bare_eight_is_the_next_eight_in_the_morning_at_any_hour(self):
        for hour in range(24):
            now = WEDNESDAY_MORNING.replace(hour=hour, minute=5)
            with self.subTest(hour=hour):
                _, made = self.asked("remind me at 8 to call mum", now)
                self.assertEqual([moment_of(row) for row in made], ["Wed 16 Dec 08:00" if hour < 8 else "Thu 17 Dec 08:00"])

    def test_a_time_that_is_not_certain_is_asked_about_and_nothing_is_saved(self):
        for now, said in ASKED_ABOUT:
            with self.subTest(said=said, now=now):
                done, made = self.asked(said, now)
                self.assertEqual(made, [])
                self.assertIsNotNone(done)
                self.assertTrue(done[0].endswith("?"), done[0])

    def test_a_time_beside_evening_words_is_asked_about_with_the_right_half(self):
        for what, when, question in (("Go to bed.", "at 10", "Do you mean 10 in the morning or 10 in the evening?"),
                                     ("Bedtime.", "at 9", "Do you mean 9 in the morning or 9 in the evening?"),
                                     ("Cook dinner.", "at 7", "Do you mean 7 in the morning or 7 in the evening?"),
                                     ("Make supper.", "at 8", "Do you mean 8 in the morning or 8 in the evening?"),
                                     ("Watch the sunset.", "at 8", "Do you mean 8 in the morning or 8 in the evening?"),
                                     ("Pack for tonight.", "at 11", "Do you mean 11 in the morning or 11 in the evening?"),
                                     ("Plan the evening.", "at 11", "Do you mean 11 in the morning or 11 in the evening?"),
                                     ("Call mum.", "at 5:30", "Do you mean 5:30 in the morning or 5:30 in the evening?"),
                                     ("Call mum.", "at 4:30", "Do you mean 4:30 in the morning or 4:30 in the afternoon?")):
            with self.subTest(what=what, when=when):
                self.assertEqual(schedules.question_before_setting(what, when, WEDNESDAY_MORNING), question)
        self.assertIsNone(schedules.question_before_setting("Call mum.", "at 11", WEDNESDAY_MORNING))

    def test_a_time_after_a_long_list_of_numbers_is_asked_about(self):
        numbers = ", ".join(str(number) for number in range(1, 21))
        done, made = self.asked(f"remind me to ring rooms {numbers} at 5pm", WEDNESDAY_MORNING)
        self.assertEqual((done, made), ((reminder_words.WHAT_TIME, "schedule_task"), []))

    def test_a_number_the_reminder_is_about_is_not_its_time(self):
        said = "remind me to ring Jo about 5"
        self.assertEqual([ask.parts() for ask in reminder_words.every_reminder(said)], [None])
        self.assertEqual(self.asked(said, WEDNESDAY_MORNING)[1], [])

    def test_sentences_that_are_no_reminders_save_nothing(self):
        self.assertGreaterEqual(len(NOT_REMINDERS), 30)
        for said in NOT_REMINDERS:
            with self.subTest(said=said):
                self.assertIsNone(reply_rules.reminder_from(said))
                done, made = self.asked(said, WEDNESDAY_AFTERNOON)
                self.assertEqual(made, [])
                self.assertNotEqual((done or ("", ""))[1], "schedule_task")


class SeveralAsks(WithAStore):
    def test_code_leaves_a_message_with_more_than_the_reminder_to_the_model(self):
        for said, reminders in SEVERAL_ASKS:
            with self.subTest(said=said):
                self.assertEqual(self.asked(said, WEDNESDAY_MORNING), (None, []))
                self.assertEqual(tuple(ask.parts() for ask in reminder_words.every_reminder(said)), reminders)

    def ensured(self, said, tools_used=(), answer="Milk is on your list."):
        with test_schedule_day.frozen_at(WEDNESDAY_MORNING):
            reply = schedules.ensure_reminder([{"role": "user", "content": said}], list(tools_used), answer)
        return reply, sorted((row["message"], moment_of(row)) for row in store.list_schedules())

    def test_a_reminder_the_model_left_out_is_set_and_the_rest_of_the_answer_stays(self):
        reply, made = self.ensured("add milk to my shopping list and remind me at 5pm to call mum")
        self.assertTrue(reply.startswith("Milk is on your list.\n\nReminder set: "), reply)
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00")])

    def test_two_reminders_the_model_left_out_are_both_set(self):
        _, made = self.ensured("add milk to my shopping list, remind me at 5pm to call mum and at 6pm to feed the cat")
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00"), ("Feed the cat.", "Wed 16 Dec 18:00")])

    def test_a_reminder_the_model_did_set_is_not_set_twice(self):
        reply, made = self.ensured("add milk to my shopping list and remind me at 5pm to call mum", ["list_add", "schedule_task"])
        self.assertEqual((reply, made), ("Milk is on your list.", []))

    def ensured_afresh(self, said):
        self.setUp()
        return self.ensured(said, answer="OK.")

    def test_the_last_time_the_owner_gave_is_the_one_that_is_set(self):
        for said, what, expected in CORRECTED:
            with self.subTest(said=said):
                self.assertEqual(self.ensured_afresh(said)[1], [(what, expected)])

    def test_code_never_sets_the_time_that_was_corrected_before_the_model_is_asked(self):
        for said, what, expected in CORRECTED:
            with self.subTest(said=said):
                self.assertEqual(self.asked(said, WEDNESDAY_MORNING)[1], [])

    def test_words_that_correct_no_time_leave_it_as_it_was(self):
        for said, what in NOT_CORRECTED:
            with self.subTest(said=said):
                self.assertEqual(self.ensured_afresh(said)[1], [(what, "Wed 16 Dec 17:00")])

    def test_code_leaves_a_sentence_that_corrects_itself_to_the_model(self):
        for words in ("actually dad", "no, wait, dad", "no wait, dad", "I mean dad", "or rather dad", "scratch that, dad", "make it dad",
                      "make that dad", "dad instead"):
            with self.subTest(words=words):
                self.assertEqual(self.asked(f"remind me at 5pm to call mum, {words}", WEDNESDAY_MORNING), (None, []))
        self.assertEqual(len(self.asked("remind me at 5pm to call dad instead of mum", WEDNESDAY_MORNING)[1]), 1)

    def test_no_more_than_twelve_reminders_come_from_one_message(self):
        said = " and ".join(f"remind me at 5pm to call number {number}" for number in range(1, 15))
        _, made = self.ensured(said)
        self.assertEqual(sorted(what for what, _ in made), sorted(f"Call number {number}." for number in range(1, 13)))

    def test_a_correction_belongs_to_the_reminder_before_it(self):
        _, made = self.ensured("remind me at 5pm to call mum and at 6pm to feed the cat. No, make it 7. Also remind me at 8pm to eat")
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00"), ("Eat.", "Wed 16 Dec 20:00"), ("Feed the cat.", "Wed 16 Dec 19:00")])

    def test_a_correction_that_is_not_clear_is_asked_about(self):
        for correction in UNCLEAR_CORRECTIONS:
            with self.subTest(correction=correction):
                self.assertEqual(self.ensured_afresh(f"Remind me at 5pm to call mum. {correction}"), (f"OK.\n\n{reminder_words.WHAT_TIME}", []))
        for said in UNCLEAR_REPEAT_CORRECTIONS:
            with self.subTest(said=said):
                self.assertEqual(self.ensured_afresh(said), (f"OK.\n\n{reminder_words.WHICH_DAY}", []))

    def test_a_corrected_repeat_still_repeats(self):
        for said, description in CORRECTED_REPEATS:
            with self.subTest(said=said):
                self.ensured_afresh(said)
                self.assertEqual([row["description"] for row in store.list_schedules()], [description])

    def test_a_reminder_taken_back_in_the_same_message_is_not_set(self):
        for words in CANCELLED:
            with self.subTest(words=words):
                said = f"Remind me at 5pm to call mum. {words}"
                self.assertEqual(self.asked(said, WEDNESDAY_MORNING), (None, []))
                self.assertEqual(self.ensured_afresh(said), (f"OK.\n\n{schedules.NOT_SET_AS_ASKED}", []))
        _, made = self.ensured_afresh("Remind me at 5pm to call mum. Scratch that. Remind me at 6pm to call dad.")
        self.assertEqual(made, [("Call dad.", "Wed 16 Dec 18:00")])

    def test_a_new_time_after_taking_it_back_sets_it_again(self):
        _, made = self.ensured("Remind me at 5pm to call mum. Never mind. Actually, make it 6.")
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 18:00")])

    def test_a_claim_that_it_was_set_is_put_right_when_the_time_is_not_clear(self):
        reply, made = self.ensured("Remind me at 5pm to call mum. No, make it 7 or 8.", answer="I'll remind you at 7.")
        self.assertEqual((reply, made), (f"I'll remind you at 7.\n\n{schedules.NOT_SET_YET.format(question=reminder_words.WHAT_TIME)}", []))

    def test_the_same_reminder_asked_for_twice_is_set_once(self):
        for said in ASKED_TWICE:
            with self.subTest(said=said):
                reply, made = self.ensured_afresh(said)
                self.assertEqual(([moment for _, moment in made], reply.count("Reminder set: ")), (["Wed 16 Dec 17:00"], 1))

    def test_the_same_words_at_another_time_are_another_reminder(self):
        _, made = self.ensured("remind me at 5pm to call mum and remind me at 6pm to call mum")
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00"), ("Call mum.", "Wed 16 Dec 18:00")])

    def test_an_unclear_time_is_asked_about_after_the_rest_of_the_answer(self):
        reply, made = self.ensured("add milk to my shopping list and remind me at 5 or 6 to call mum")
        self.assertEqual((reply, made), (f"Milk is on your list.\n\n{reminder_words.WHAT_TIME}", []))


class TheNextMessage(WithAStore):
    def replied(self, conversation: list[dict], answer: str = "OK.", now: datetime = WEDNESDAY_MORNING, **options) -> str:
        with test_schedule_day.frozen_at(now), reminder_replies.for_turn("chat", conversation) as turn:
            reply = schedules.ensure_reminder(conversation, [], answer, **options)
        turn.keep(reply)
        conversation.append({"role": "assistant", "content": reply})
        return reply

    def chat(self, *said, answer="OK.") -> tuple[str, list[tuple[str, str]]]:
        self.setUp()
        conversation = []
        for words in said:
            conversation.append({"role": "user", "content": words})
            reply = self.replied(conversation, answer)
        return reply, [(row["message"], moment_of(row)) for row in store.list_schedules()]

    def test_a_correction_changes_the_reminder_just_set(self):
        for said, what, expected in CORRECTED:
            request, correction = re.split(r"(?<=[.]) ", said, maxsplit=1) if ". " in said else (said, "")
            if not correction or "birthday" in said:
                continue
            with self.subTest(said=said):
                reply, made = self.chat(request, correction)
                self.assertEqual(made, [(what, expected)])
                self.assertTrue(reply.startswith(f'Reminder changed: "{what}" ('), reply)

    def test_a_corrected_repeat_still_repeats(self):
        for said, description in CORRECTED_REPEATS:
            with self.subTest(said=said):
                self.chat(*said.split(". ", 1))
                self.assertEqual([row["description"] for row in store.list_schedules()], [description])

    def test_taking_it_back_cancels_it(self):
        for words in CANCELLED:
            with self.subTest(words=words):
                self.assertEqual(self.chat("Remind me at 5pm to call mum.", words), ("Cancelled: Call mum. (once at Wed 16 Dec 17:00).", []))

    def test_a_correction_that_is_not_clear_is_asked_about_and_changes_nothing(self):
        for words in UNCLEAR_CORRECTIONS:
            with self.subTest(words=words):
                reply, made = self.chat("Remind me at 5pm to call mum.", words)
                self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00")])
                self.assertTrue(reply.endswith(f"is still set (once at Wed 16 Dec 17:00). {reminder_words.WHAT_TIME}"), reply)

    def test_the_answer_to_that_question_changes_it(self):
        asked = ("Remind me at 5pm to call mum.", "No, make it 7 or 8.")
        for words, expected in (("7", "Wed 16 Dec 19:00"), ("8pm please", "Wed 16 Dec 20:00")):
            with self.subTest(words=words):
                self.assertEqual(self.chat(*asked, words)[1], [("Call mum.", expected)])
        self.assertTrue(self.chat(*asked, "in the evening")[0].endswith(f"is still set (once at Wed 16 Dec 17:00). {reminder_words.WHAT_TIME}"))
        self.assertEqual(self.chat(*asked, "forget it")[1], [])
        self.assertEqual(self.chat("Remind me every Monday at 8am to swim.", "No, tomorrow.", "Tuesday")[0],
                         'Reminder changed: "Swim." (Tuesdays at 08:00).')

    def test_one_correction_after_another(self):
        self.assertEqual(self.chat("Remind me at 5pm to call mum.", "No, make it 6.", "Actually tomorrow.")[1], [("Call mum.", "Thu 17 Dec 18:00")])
        self.assertEqual(self.chat("Remind me in 10 minutes to call mum.", "No, make it 20.", "No, 30.")[1], [("Call mum.", "Wed 16 Dec 10:30")])

    def test_words_that_correct_nothing_leave_it_as_it_was(self):
        for words in ("Thanks!", "No, not mum, dad.", "What's the weather at 6?", "Actually 7 people are coming.", "The play is at 7."):
            with self.subTest(words=words):
                self.assertEqual(self.chat("Remind me at 5pm to call mum.", words), ("OK.", [("Call mum.", "Wed 16 Dec 17:00")]))

    def test_the_rest_of_the_message_is_kept(self):
        reply, made = self.chat("Remind me at 5pm to call mum.", "No, make it 6 and what's the capital of France?")
        self.assertEqual((reply.split("\n\n")[0], made), ("OK.", [("Call mum.", "Wed 16 Dec 18:00")]))
        _, made = self.chat("Remind me at 5pm to call mum.", "Scratch that. Remind me at 6pm to call dad.")
        self.assertEqual(made, [("Call dad.", "Wed 16 Dec 18:00")])

    def test_two_reminders_just_set_are_asked_about(self):
        reply, made = self.chat("Remind me at 5pm to call mum and at 6pm to feed the cat.", "No, make it 7.")
        self.assertTrue(reply.startswith("Which reminder do you mean? "), reply)
        self.assertEqual(made, [("Call mum.", "Wed 16 Dec 17:00"), ("Feed the cat.", "Wed 16 Dec 18:00")])

    def test_an_older_reminder_is_never_the_one_that_changes(self):
        with test_schedule_day.frozen_at(WEDNESDAY_MORNING):
            schedules.set_reminder(("Buy bread.", "at 4pm"))
        conversation = [{"role": "user", "content": "How are you?"}, {"role": "assistant", "content": "Well, thanks."},
                        {"role": "user", "content": "No, make it 6."}]
        self.assertIsNone(schedules.change_to_the_last_reminder(conversation))

    def test_a_reminder_the_model_set_in_its_own_words_is_found(self):
        conversation = [{"role": "user", "content": "Remind me at 5pm to call mum."}]
        with test_schedule_day.frozen_at(WEDNESDAY_MORNING), reminder_replies.for_turn("chat", conversation) as turn:
            schedules.create_schedule({"reminder_text": "Call mum", "when": "today 17:00"})
        turn.keep("Done.")
        self.replied([*conversation, {"role": "assistant", "content": "Done."}, {"role": "user", "content": "No, make it 6."}])
        self.assertEqual([moment_of(row) for row in store.list_schedules()], ["Wed 16 Dec 18:00"])

    def test_nothing_changes_when_arty_may_not_act(self):
        conversation = [{"role": "user", "content": "Remind me at 5pm to call mum."}]
        self.replied(conversation)
        conversation.append({"role": "user", "content": "Scratch that."})
        self.assertEqual(self.replied(conversation, may_set=False), "OK.")
        self.assertEqual(len(store.list_schedules()), 1)


class SeveralAsksInATurn(WithAStore):
    def turn(self, said, *replies):
        test_round_timings.offline_turns(self)
        engine = test_round_timings.TimedEngine(*replies)
        with mock.patch.object(connections, "http_json", side_effect=engine):
            reply, tools_used, _, _ = brain.run_turn([{"role": "user", "content": said}])
        self.assertTrue(any(said in str(message["content"]) for message in engine.bodies[0]["messages"] if message["role"] == "user"))
        return reply, tools_used, [row["message"] for row in store.list_schedules()]

    def test_the_question_is_answered_and_the_reminder_is_set(self):
        reply, tools_used, made = self.turn("Remind me in 20 minutes to call mum. What's the capital of France?",
                                            *[test_round_timings.answer("Paris is the capital of France.")] * 2)
        self.assertIn("Paris is the capital of France.", reply)
        self.assertIn("Reminder set: ", reply)
        self.assertEqual((tools_used, made), (["schedule_task"], ["Call mum."]))

    def test_a_correction_in_the_next_message_is_done_without_the_model(self):
        test_round_timings.offline_turns(self)
        said = [{"role": "user", "content": "Remind me in 20 minutes to call mum."}]
        with mock.patch.object(connections, "http_json", side_effect=AssertionError("the model was asked")):
            said.append({"role": "assistant", "content": brain.run_turn(said)[0]})
            reply, tools_used, _, _ = brain.run_turn([*said, {"role": "user", "content": "No, make it 2 hours."}])
            self.assertTrue(reply.startswith('Reminder changed: "Call mum." ('), reply)
            self.assertEqual(tools_used, ["schedule_task"])
            minutes_away = (store.list_schedules()[0]["next_run"] - time.time()) / 60
            self.assertAlmostEqual(minutes_away, 120, delta=2)
            reply, tools_used, _, _ = brain.run_turn([*said, {"role": "user", "content": "Scratch that."}])
        self.assertEqual((reply.split(" (")[0], tools_used, store.list_schedules()), ("Cancelled: Call mum.", ["cancel_scheduled"], []))

    def test_a_reminder_the_model_sets_is_set_once(self):
        call = {"function": {"name": "schedule_task", "arguments": {"reminder_text": "Call mum", "when": "in 20 minutes"}}}
        reply, tools_used, made = self.turn("Remind me in 20 minutes to call mum. What's the capital of France?",
                                            ({"role": "assistant", "content": "", "tool_calls": [call]}, test_round_timings.WARM),
                                            test_round_timings.answer("Paris. I've set the reminder."))
        self.assertIn("Paris", reply)
        self.assertEqual((tools_used, made), (["schedule_task"], ["Call mum"]))

    def test_no_one_part_answer_takes_the_whole_message(self):
        with mock.patch.object(email_watch, "answer", return_value="Nothing new."), \
                mock.patch.object(email_watch, "unread", return_value="Nothing new."), \
                mock.patch.object(weather, "answer", return_value="Rain."):
            for first in ("Any important emails?", "What's the weather tomorrow?", "What's 12 times 15?"):
                with self.subTest(first=first):
                    self.setUp()
                    reply, _, made = self.turn(f"{first} Also remind me in 20 minutes to call mum.",
                                               *[test_round_timings.answer("Here is the first part.")] * 2)
                    self.assertTrue(reply.startswith("Here is the first part.\n\nReminder set: "), reply)
                    self.assertEqual(made, ["Call mum."])


class ReadingTimeIsLinear(unittest.TestCase):
    def test_the_requests(self):
        hostile_text.check_growth(self, lambda text: (reply_rules.REMIND_REQUEST.search(text), reply_rules.reminder_ask(text)))

    def test_what_follows_a_request(self):
        hostile_text.check_growth(self, reply_rules.reminder_ask, "remind me at 5 to ")

    def test_corrections(self):
        hostile_text.check_growth(self, reminder_words.every_reminder, "remind me at 5 to ", hostile_text.CORRECTING_PIECES)


if __name__ == "__main__":
    unittest.main()
