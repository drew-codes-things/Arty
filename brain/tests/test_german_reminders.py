import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import connections  # noqa: E402
import german_reminders  # noqa: E402
import passed_on  # noqa: E402
import phone  # noqa: E402
import private_saves  # noqa: E402
import reply_rules  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402
import test_reminder_times  # noqa: E402
import test_round_timings  # noqa: E402
import timing  # noqa: E402
import turn_limits  # noqa: E402
from german_reminder_sentences import (ABOUT_THE_PAST, ALARMS, MORE_AFTER_THE_THING, NO_REQUEST, NOT_MEANT, QUESTIONS, RUN_AT_ONCE, SEVERAL, TAKEN_BACK, TIMERS, TWO_TIMES, UNCLEAR_TIMES, WISHES)  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from reminder_sentences import WEDNESDAY_MORNING  # noqa: E402

import brain  # noqa: E402


class SaidInGerman(test_reminder_times.WithAStore):
    def test_a_direct_request_is_set_at_once_at_the_time_the_english_one_means(self):
        self.assertGreaterEqual(len(RUN_AT_ONCE), 25)
        for said, what, english in RUN_AT_ONCE:
            with self.subTest(said=said):
                done, made = self.asked(said, WEDNESDAY_MORNING)
                cron, first, _ = timing.parse_when(english, WEDNESDAY_MORNING)
                self.assertEqual([(row["message"], row["cron"], test_reminder_times.moment_of(row)) for row in made],
                                 [(what, cron, f"{first:%a %d %b %H:%M}")], done)
                self.assertTrue(done[0].startswith("Reminder set: "), done)

    def test_an_order_that_is_not_one_plain_sentence_is_left_to_the_model_and_the_card(self):
        for said in (*UNCLEAR_TIMES, *TWO_TIMES, *MORE_AFTER_THE_THING, *WISHES, *TAKEN_BACK, *QUESTIONS, *NOT_MEANT, *SEVERAL, *ABOUT_THE_PAST, "Erinnere mich sp\u00e4ter an den Zahnarzt"):
            with self.subTest(said=said):
                self.assertEqual(self.asked(said, WEDNESDAY_MORNING), (None, []))
                self.assertTrue(german_reminders.needs_a_card(said))
                self.assertEqual(private_saves.asking_words("schedule_task", said), said)
                self.assertIsNone(phone.device_request(said, phone.ANDROID_CLIENT))

    def test_a_wish_for_a_time_that_names_no_alarm_goes_on_no_card(self):
        for said in ("Kannst du mich um 7", "Kannst du mir um 7 Uhr machen?", "Kannst du mich um 7 erinnern?"):
            with self.subTest(said=said):
                self.assertIsNone(phone.device_request(said, phone.ANDROID_CLIENT))

    def test_the_same_hour_is_in_doubt_as_in_english(self):
        for german, english in (("Erinnere mich um 10 ans Schlafengehen", "remind me at 10 about bed"),
                                ("Erinnere mich um 4:30 Uhr an Sam", "remind me at 4:30 about Sam")):
            with self.subTest(said=german):
                asked, made = self.asked(german, WEDNESDAY_MORNING)
                self.assertEqual((asked, made), (self.asked(english, WEDNESDAY_MORNING)[0], []))
                self.assertIn("Do you mean", asked[0])

    def test_words_that_are_no_request_set_nothing_and_let_no_model_set_it(self):
        self.assertGreaterEqual(len(NO_REQUEST), 15)
        for said in NO_REQUEST:
            with self.subTest(said=said):
                self.assertEqual(self.asked(said, WEDNESDAY_MORNING)[1], [])
                self.assertIsNone(reply_rules.SCHEDULE_REQUEST.search(said))
                self.assertFalse(german_reminders.names_an_order(said))
                self.assertEqual(private_saves.asking_words("schedule_task", said), "")
                self.assertIsNone(phone.device_request(said, phone.ANDROID_CLIENT))

    def test_an_alarm_or_a_timer_goes_on_the_phones_card(self):
        for said, clock in ALARMS:
            with self.subTest(said=said):
                self.assertEqual(phone.device_request(said, phone.ANDROID_CLIENT), {"kind": "alarm", "hour": clock[0], "minute": clock[1], "label": ""})
        for said, seconds in TIMERS:
            with self.subTest(said=said):
                self.assertEqual(phone.device_request(said, phone.ANDROID_CLIENT), {"kind": "timer", "seconds": seconds, "label": ""})

    def test_a_daily_alarm_is_not_set_once_on_the_phone(self):
        for said in ("Weck mich jeden Tag um 7", "Weck mich am Freitag um 7"):
            with self.subTest(said=said):
                self.assertFalse(german_reminders.needs_a_card(said))
                self.assertIsNone(phone.device_request(said, phone.ANDROID_CLIENT))

    def test_a_wake_up_after_a_while_is_no_alarm_and_a_timer_at_an_hour_no_timer(self):
        for said in ("Weck mich in 20 Minuten", "Wecker in einer Stunde"):
            with self.subTest(said=said):
                self.assertFalse(german_reminders.needs_a_card(said))
                self.assertIsNone(phone.device_request(said, phone.ANDROID_CLIENT))

    def test_an_order_passed_on_from_someone_else_is_not_the_owners(self):
        for said in ("Weck mich um 7", "Erinnere mich morgen um 9 an den Zahnarzt"):
            with self.subTest(said=said):
                self.assertEqual(private_saves.asking_words("schedule_task", passed_on.quoted(said)), "")

    def test_a_private_chat_sees_the_request_too(self):
        for said in ("Erinnere mich morgen um 9 an den Zahnarzt", "Stell mir einen Wecker auf 7"):
            with self.subTest(said=said), mock.patch.object(turn_limits, "is_private", return_value=True):
                self.assertIsNone(private_saves.refusal("schedule_task", [said]))

    def test_the_time_a_model_writes_in_german_is_read(self):
        test_round_timings.offline_turns(self)
        created, told = schedules.create_schedule({"reminder_text": "Zahnarzt.", "when": "morgen um 9 Uhr"})
        self.assertIsNotNone(created, told)
        self.assertIn("09:00", told)

    def test_the_models_call_for_an_alarm_runs_without_a_question(self):
        for said, when in (("Stell mir einen Wecker auf 7", "at 7"), ("Weck mich morgen um halb acht", "morgen um halb acht")):
            with self.subTest(said=said):
                self.setUp()
                test_round_timings.offline_turns(self)
                call = {"role": "assistant", "content": "", "tool_calls": [{"function": {
                    "name": "schedule_task", "arguments": {"title": "Wecker", "when": when, "reminder_text": "Aufstehen."}}}]}
                engine = test_round_timings.TimedEngine((call, test_round_timings.WARM), test_round_timings.answer("Der Wecker ist gestellt."))
                with mock.patch.object(connections, "http_json", side_effect=engine):
                    reply, used, _, _ = brain.run_turn([{"role": "user", "content": said}], "Arty", client="web")
                self.assertIn("schedule_task", used, reply)
                self.assertEqual([row["message"] for row in store.list_schedules() if row["enabled"]], ["Aufstehen."])


if __name__ == "__main__":
    unittest.main()
