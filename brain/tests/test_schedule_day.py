import contextlib
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-schedule-day-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import date_gap  # noqa: E402
import reply_rules  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402
import timing  # noqa: E402

PHONE_TEST = "Remind me at 9pm tomorrow to test Arty"
FRIDAY_MORNING = datetime(2026, 12, 11, 10, 0)
FRIDAY_AFTERNOON = datetime(2026, 12, 11, 13, 45)
FRIDAY_HALF_ELEVEN = datetime(2026, 12, 11, 23, 30)
FRIDAY_LATE = datetime(2026, 12, 11, 23, 58)
SATURDAY_JUST_AFTER_MIDNIGHT = datetime(2026, 12, 12, 0, 1)
SATURDAY_HALF_PAST_MIDNIGHT = datetime(2026, 12, 12, 0, 30)
SATURDAY_THREE_AM = datetime(2026, 12, 12, 3, 0)
SATURDAY_FOUR_FIFTY_NINE = datetime(2026, 12, 12, 4, 59)
SATURDAY_FIVE_AM = datetime(2026, 12, 12, 5, 0)
SATURDAY_HALF_FIVE = datetime(2026, 12, 12, 5, 30)
SATURDAY_NIGHT = "Sat 12 Dec 21:00"


def frozen_at(moment: datetime):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment if tz is None else moment.astimezone(tz)

    frozen = contextlib.ExitStack()
    for module in (schedules, timing):
        frozen.enter_context(mock.patch.object(module, "datetime", FrozenClock))
    frozen.enter_context(mock.patch.object(schedules, "owners_zone", return_value=None))
    return frozen


def first_run(created: dict | None) -> str:
    assert created is not None
    return f"{datetime.fromtimestamp(created['next_run']):%a %d %b %H:%M}"


SPACES_CHECK_SECONDS = 2


class ScheduleDay(unittest.TestCase):
    def setUp(self):
        store.init()

    def schedule(self, said: str, sent: datetime, now: datetime, when: str):
        timed = date_gap.timed_messages([{"role": "user", "content": said, "time": sent.timestamp()}], now.timestamp())
        with frozen_at(now), date_gap.for_turn(timed):
            return schedules.create_schedule({"reminder_text": "Test Arty.", "when": when})

    def test_the_phone_test_set_by_code_lands_tomorrow(self):
        parts = reply_rules.reminder_from(PHONE_TEST)
        timed = date_gap.timed_messages([{"role": "user", "content": PHONE_TEST, "time": FRIDAY_AFTERNOON.timestamp()}],
                                        FRIDAY_AFTERNOON.timestamp())
        with frozen_at(FRIDAY_AFTERNOON), date_gap.for_turn(timed):
            reply = schedules.set_reminder(parts)
        self.assertIn("(once at Sat 12 Dec 21:00)", reply)

    def test_whatever_date_the_model_gives_lands_on_the_day_asked_for(self):
        for when in ("2026-12-11 21:00", "21:00", "at 9pm", "today 21:00", "tonight at 9pm", "at 9pm tomorrow"):
            with self.subTest(when=when):
                created, _ = self.schedule(PHONE_TEST, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, when)
                self.assertEqual(first_run(created), SATURDAY_NIGHT)

    def test_tomorrow_is_read_from_the_day_the_message_was_sent(self):
        said = "Remind me tomorrow at 9pm to test Arty"
        created, _ = self.schedule(said, FRIDAY_LATE, SATURDAY_JUST_AFTER_MIDNIGHT, "tomorrow 21:00")
        self.assertEqual(first_run(created), SATURDAY_NIGHT)

    def test_a_day_that_has_gone_by_the_time_it_is_read_is_refused(self):
        said = "Remind me at 9pm tonight to test Arty"
        created, message = self.schedule(said, FRIDAY_AFTERNOON, SATURDAY_JUST_AFTER_MIDNIGHT, "at 9pm tonight")
        self.assertIsNone(created)
        self.assertIn("Fri 11 Dec 21:00 has already passed", message)

    def test_a_day_word_about_something_else_is_left_alone(self):
        said = "My exam is tomorrow, remind me at 8pm to revise"
        created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, "at 8pm")
        self.assertEqual(first_run(created), "Fri 11 Dec 20:00")

    def test_a_time_counted_from_now_is_left_alone(self):
        said = "I'm away tomorrow so remind me in 10 minutes to pack"
        created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, "in 10 minutes")
        self.assertEqual(first_run(created), "Fri 11 Dec 13:55")

    def test_a_day_counted_from_another_day_is_left_alone(self):
        cases = (
            ("Remind me the day after tomorrow at 9pm to call mum", "2026-12-13 21:00", "Sun 13 Dec 21:00"),
            ("Remind me a week from tomorrow at 9am to pay rent", "2026-12-19 09:00", "Sat 19 Dec 09:00"),
            ("My flight is Monday at 7am, remind me at 7am the day before to pack", "2026-12-13 07:00", "Sun 13 Dec 07:00"),
            ("I'm busy tomorrow at 9pm so remind me on Sunday instead", "sunday 21:00", "Sun 13 Dec 21:00"),
            ("Remind me at 9pm the night before my exam tomorrow", "2026-12-11 21:00", "Fri 11 Dec 21:00"),
            ("Remind me two days after tomorrow at 9am", "2026-12-14 09:00", "Mon 14 Dec 09:00"),
            ("Remind me on Monday at 9am, not tomorrow at 9am", "monday 09:00", "Mon 14 Dec 09:00"),
            ("Remind me tomorrow at 9pm or else Sunday at 9pm", "sunday 21:00", "Sun 13 Dec 21:00"),
            ("Remind me two days before my exam on Monday at 9am", "2026-12-12 09:00", "Sat 12 Dec 09:00"),
            ("Remind me the day before the Monday flight at 7am", "2026-12-13 07:00", "Sun 13 Dec 07:00"),
            ("Remind me the week after next at 9am", "2026-12-21 09:00", "Mon 21 Dec 09:00"),
            ("remind me tomorrow at 9pm, a day before the party", "2026-12-11 21:00", "Fri 11 Dec 21:00"),
            ("remind me from tomorrow at 9pm", "2026-12-11 21:00", "Fri 11 Dec 21:00"),
        )
        for said, when, expected in cases:
            with self.subTest(said=said):
                created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, when)
                self.assertEqual(first_run(created), expected)

    def test_a_small_hour_belongs_to_the_night_said_without_a_time(self):
        for said, when, expected in (
                ("remind me tonight to test Arty", "2026-12-12 01:00", "Sat 12 Dec 01:00"), ("remind me tomorrow night to test Arty", "2026-12-13 01:00", "Sun 13 Dec 01:00"),
                ("remind me tonight to test Arty", "2026-12-12 21:00", "Fri 11 Dec 21:00"), ("remind me tomorrow to test Arty", "2026-12-13 01:00", "Sat 12 Dec 01:00"),
                ("remind me tomorrow night to test Arty", "2026-12-15 01:00", "Sat 12 Dec 01:00"), ("remind me tomorrow night at 1am to test Arty", "2026-12-14 01:00", "Sun 13 Dec 01:00")):
            with self.subTest(said=said, when=when):
                created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, when)
                self.assertEqual(first_run(created), expected)

    def test_only_one_relative_day_for_the_reminder_moves_its_date(self):
        for sent, said, when, expected in (
                (FRIDAY_MORNING, 'remind me friday night at 1am', '2026-12-12 01:00', 'Sat 12 Dec 01:00'),
                (FRIDAY_MORNING, 'remind me friday night at 1am', 'friday night at 1am', 'Sat 12 Dec 01:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me friday night at 1am', '2026-12-12 01:00', 'Sat 12 Dec 01:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me friday night at 1am', 'friday night at 1am', 'Sat 12 Dec 01:00'),
                (FRIDAY_MORNING, 'remind me at midnight on friday', '2026-12-12 00:00', 'Sat 12 Dec 00:00'),
                (FRIDAY_MORNING, 'remind me at midnight on friday', 'friday at midnight', 'Sat 12 Dec 00:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me at midnight on friday', 'friday at midnight', 'Sat 12 Dec 00:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me at midnight on friday', '2026-12-12 00:00', 'Sat 12 Dec 00:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me saturday night at 1am', 'saturday night at 1am', 'Sun 13 Dec 01:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at midnight on saturday', 'saturday at midnight', 'Sun 13 Dec 00:00'),
                (FRIDAY_MORNING, 'Actually, remind me at 9pm tomorrow instead', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_HALF_ELEVEN, 'Actually, remind me at 9pm tomorrow instead', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'Actually, remind me at 9pm tomorrow instead', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, "I'd rather you remind me at 9pm tomorrow", 'today 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'I forgot two days ago, so remind me at 9pm tomorrow', 'at 9pm', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at midnight', 'tomorrow at midnight', 'Sat 12 Dec 00:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at midnight', '2026-12-12 00:00', 'Sat 12 Dec 00:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me tomorrow at midnight', 'tomorrow at midnight', 'Sat 12 Dec 00:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9 not tonight', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9pm not tonight', 'tonight 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me at 9pm until monday', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me after friday at 9am to call the bank', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me before monday at 9am to pay the bill', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me before monday at 9am to pay the bill', 'sunday 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me at 9am before monday to pay the bill', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me at 9am after tuesday to chase the parcel', '2026-12-16 09:00', 'Wed 16 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me a week on monday at 9am to renew the car tax', '2026-12-21 09:00', 'Mon 21 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me a fortnight on tuesday at 9am', '2026-12-29 09:00', 'Tue 29 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me a week tomorrow at 9am to renew the car tax', '2026-12-19 09:00', 'Sat 19 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me a week today at 9pm', '2026-12-18 21:00', 'Fri 18 Dec 21:00'),
                (FRIDAY_MORNING, 'My exam is on Monday, remind me the day before my exam', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'My exam is on Monday. Remind me the day before my exam', 'sunday 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'My exam is Monday, remind me the evening before the exam', '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (FRIDAY_MORNING, 'The party is tomorrow, remind me the morning after the party', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'The party is tomorrow night, remind me the morning after the party', 'sunday 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'The party is on Saturday, remind me the morning after the party', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'My exam is on Monday at 9am. Remind me two days before the exam at 9am', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me at 3pm to ring the garage about my tuesday 3pm MOT', '2026-12-11 15:00', 'Fri 11 Dec 15:00'),
                (FRIDAY_MORNING, 'remind me at 11am to confirm the dentist for monday at 11am', '2026-12-11 11:00', 'Fri 11 Dec 11:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me before monday at 9am to pay the bill', 'sunday 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me before monday at 9am to pay the bill', 'sunday 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me a week on monday at 9am to renew the car tax', '2026-12-21 09:00', 'Mon 21 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me a week on monday at 9am to renew the car tax', '2026-12-21 09:00', 'Mon 21 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'My exam is on Monday, remind me the day before my exam', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'My exam is on Monday, remind me the day before my exam', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'The party is tomorrow, remind me the morning after the party', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'The party is tonight, remind me the morning after the party', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me at 9pm until monday', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'Wedding is Saturday at 8pm. Remind me the night before the wedding at 8pm', '2026-12-11 20:00', 'Fri 11 Dec 20:00'),
        ):
            with self.subTest(sent=sent, said=said, when=when):
                created, _ = self.schedule(said, sent, sent, when)
                self.assertEqual(first_run(created), expected)

    def test_lists_of_days_task_days_and_tomorrow_said_before_dawn(self):
        for sent, said, when, expected in (
                (FRIDAY_MORNING, 'remind me tomorrow at 9pm, today is busy', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me at 9am today and tomorrow', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me at 9pm today and tomorrow', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow morning at 7 to take the bins out', '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me first thing tomorrow', '2026-12-12 08:00', 'Sat 12 Dec 08:00'),
                (FRIDAY_MORNING, 'remind me at 9pm tonight and tomorrow', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tonight and tomorrow at 9pm', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me at 6pm today, tomorrow and Sunday', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me at 6pm today, tomorrow and Sunday', '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me at 6pm tomorrow and Sunday', '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me at 9pm tonight and tomorrow night', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at 8am tomorrow to call the vet', '2026-12-12 08:00', 'Sat 12 Dec 08:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 2pm', '2026-12-12 14:00', 'Sat 12 Dec 14:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow afternoon', '2026-12-12 14:00', 'Sat 12 Dec 14:00'),
                (SATURDAY_THREE_AM, 'remind me tomorrow morning at 7', '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (SATURDAY_THREE_AM, 'remind me tomorrow at 9am', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, "remind me at 8 tonight about tomorrow's meeting", '2026-12-11 20:00', 'Fri 11 Dec 20:00'),
        ):
            with self.subTest(sent=sent, said=said, when=when):
                created, _ = self.schedule(said, sent, sent, when)
                self.assertEqual(first_run(created), expected)

    def test_days_joined_by_also_again_then_plus_or_as_well_as_are_a_list(self):
        for sent, said, when, expected in (
                (FRIDAY_MORNING, 'remind me today at 6pm and again tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and again tomorrow', '2026-12-11 18:00', 'Fri 11 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and also tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm, also tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm then tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm plus tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me at 6pm today plus tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm as well as tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and also tomorrow to call mum', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me tonight at 8 and then tomorrow', '2026-12-12 20:00', 'Sat 12 Dec 20:00'),
                (FRIDAY_MORNING, 'remind me tonight at 9pm and also tomorrow night', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_HALF_ELEVEN, 'remind me today at 6pm and again tomorrow', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me today at 6pm and again tomorrow', '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_FIVE_AM, 'remind me today at 6pm and also tomorrow', '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 6pm and also today', '2026-12-11 18:00', 'Fri 11 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 6pm then today', '2026-12-11 18:00', 'Fri 11 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9am and again today', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9am and also Sunday', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me today and then tomorrow at 9', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me today and then tomorrow at 9', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me today and also tomorrow at 9pm', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and again tomorrow at 6pm', '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and again tomorrow at 9am', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and again tomorrow at 9am', '2026-12-11 18:00', 'Fri 11 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me today at 6pm and on Friday too', '2026-12-18 18:00', 'Fri 18 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 6pm and on Friday too', '2026-12-18 18:00', 'Fri 18 Dec 18:00'),
                (FRIDAY_MORNING, 'remind me at 9pm tomorrow, then go to bed', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
        ):
            with self.subTest(sent=sent, said=said, when=when):
                created, _ = self.schedule(said, sent, sent, when)
                self.assertEqual(first_run(created), expected)

    def test_task_words_lists_with_own_clocks_and_pre_dawn_dates_out_of_reach(self):
        for sent, said, when, expected in (
                (FRIDAY_MORNING, 'set an alarm for tomorrow at 7', '2026-12-13 07:00', 'Sat 12 Dec 07:00'),
                (FRIDAY_MORNING, 'remind me for tomorrow at 9am', '2026-12-13 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'set a reminder for 9pm tomorrow', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for 9pm tomorrow', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow at 9pm', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow at 9pm', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me about 9pm tomorrow', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me about 9pm tomorrow', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me at about 9pm tomorrow', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me at about 9pm tomorrow', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder today for tomorrow', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'set a reminder today for tomorrow', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set a reminder today for tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_THREE_AM, 'set a reminder today for tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FOUR_FIFTY_NINE, 'set a reminder today for tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FIVE_AM, 'set a reminder today for tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_FIVE, 'set a reminder today for tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, "set an alarm for tomorrow morning, I'm off today", '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (FRIDAY_HALF_ELEVEN, "set an alarm for tomorrow morning, I'm off today", '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, "set an alarm for tomorrow morning, I'm off today", '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_THREE_AM, "set an alarm for tomorrow morning, I'm off today", '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_FOUR_FIFTY_NINE, "set an alarm for tomorrow morning, I'm off today", '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_FIVE_AM, "set an alarm for tomorrow morning, I'm off today", '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_HALF_FIVE, "set an alarm for tomorrow morning, I'm off today", '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (FRIDAY_MORNING, 'please remind me now, today, about the meeting for tomorrow at 9am', '2026-12-13 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me today, tomorrow at 9pm', '2026-12-11 21:00', 'Fri 11 Dec 21:00'),
                (SATURDAY_FIVE_AM, 'remind me today, tomorrow at 9pm', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (SATURDAY_HALF_FIVE, 'remind me today, tomorrow at 9pm', '2026-12-12 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9pm and tomorrow at 10pm', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9pm and tomorrow at 10pm', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9am and today at 5pm', '2026-12-13 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me today at 5pm and tomorrow at 9am', '2026-12-12 17:00', 'Fri 11 Dec 17:00'),
                (FRIDAY_MORNING, "I can't do it today, set a reminder for tomorrow", '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, "I can't do it today, set a reminder for tomorrow", '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, "I can't do it today, set a reminder for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_THREE_AM, "I can't do it today, set a reminder for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FOUR_FIFTY_NINE, "I can't do it today, set a reminder for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FIVE_AM, "I can't do it today, set a reminder for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_FIVE, "I can't do it today, set a reminder for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'too tired today, set an alarm for tomorrow morning', '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (FRIDAY_HALF_ELEVEN, 'too tired today, set an alarm for tomorrow morning', '2026-12-12 07:00', 'Sat 12 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'too tired today, set an alarm for tomorrow morning', '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_THREE_AM, 'too tired today, set an alarm for tomorrow morning', '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_FOUR_FIFTY_NINE, 'too tired today, set an alarm for tomorrow morning', '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_FIVE_AM, 'too tired today, set an alarm for tomorrow morning', '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_HALF_FIVE, 'too tired today, set an alarm for tomorrow morning', '2026-12-13 07:00', 'Sun 13 Dec 07:00'),
                (FRIDAY_MORNING, "I'm busy today so set a reminder for tomorrow evening", '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (FRIDAY_HALF_ELEVEN, "I'm busy today so set a reminder for tomorrow evening", '2026-12-12 18:00', 'Sat 12 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, "I'm busy today so set a reminder for tomorrow evening", '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_THREE_AM, "I'm busy today so set a reminder for tomorrow evening", '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_FOUR_FIFTY_NINE, "I'm busy today so set a reminder for tomorrow evening", '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_FIVE_AM, "I'm busy today so set a reminder for tomorrow evening", '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_HALF_FIVE, "I'm busy today so set a reminder for tomorrow evening", '2026-12-13 18:00', 'Sun 13 Dec 18:00'),
                (FRIDAY_MORNING, 'not today, set a reminder for tomorrow', '2026-12-13 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, "I'm off today, remind me about the bins for tomorrow", '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, "I'm off today, remind me about the bins for tomorrow", '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, "I'm off today, remind me about the bins for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_THREE_AM, "I'm off today, remind me about the bins for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FOUR_FIFTY_NINE, "I'm off today, remind me about the bins for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FIVE_AM, "I'm off today, remind me about the bins for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_FIVE, "I'm off today, remind me about the bins for tomorrow", '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'today is a write-off, remind me about tomorrow', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_HALF_ELEVEN, 'today is a write-off, remind me about tomorrow', '2026-12-12 09:00', 'Sat 12 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'today is a write-off, remind me about tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_THREE_AM, 'today is a write-off, remind me about tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FOUR_FIFTY_NINE, 'today is a write-off, remind me about tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_FIVE_AM, 'today is a write-off, remind me about tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_FIVE, 'today is a write-off, remind me about tomorrow', '2026-12-13 09:00', 'Sun 13 Dec 09:00'),
                (FRIDAY_MORNING, 'today I want a reminder for tomorrow morning', '2026-12-12 08:00', 'Sat 12 Dec 08:00'),
                (FRIDAY_HALF_ELEVEN, 'today I want a reminder for tomorrow morning', '2026-12-12 08:00', 'Sat 12 Dec 08:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'today I want a reminder for tomorrow morning', '2026-12-13 08:00', 'Sun 13 Dec 08:00'),
                (SATURDAY_THREE_AM, 'today I want a reminder for tomorrow morning', '2026-12-13 08:00', 'Sun 13 Dec 08:00'),
                (SATURDAY_FOUR_FIFTY_NINE, 'today I want a reminder for tomorrow morning', '2026-12-13 08:00', 'Sun 13 Dec 08:00'),
                (SATURDAY_FIVE_AM, 'today I want a reminder for tomorrow morning', '2026-12-13 08:00', 'Sun 13 Dec 08:00'),
                (SATURDAY_HALF_FIVE, 'today I want a reminder for tomorrow morning', '2026-12-13 08:00', 'Sun 13 Dec 08:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow at 9pm, not today', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow at 9pm, not today', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow 9pm', '2026-12-11 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'set a reminder for tomorrow 9pm', '2026-12-13 21:00', 'Sat 12 Dec 21:00'),
                (FRIDAY_MORNING, 'can you set an alarm for 7am tomorrow', '2026-12-13 07:00', 'Sat 12 Dec 07:00'),
                (FRIDAY_MORNING, 'remind me tomorrow at 9am and tonight at 8pm', '2026-12-13 09:00', 'Sat 12 Dec 09:00'),
                (FRIDAY_MORNING, 'remind me tonight at 8pm and tomorrow at 9am', '2026-12-12 20:00', 'Fri 11 Dec 20:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9 to buy bread and milk', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me to call Sam and Jo tomorrow at 6pm', '2026-12-14 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am to feed the cat and the dog', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at 7pm tomorrow to pay rent and council tax', '2026-12-14 19:00', 'Sun 13 Dec 19:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 8am to take the bins and recycling out', '2026-12-14 08:00', 'Sun 13 Dec 08:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me to email Ann and Bob at 10am tomorrow', '2026-12-14 10:00', 'Sun 13 Dec 10:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 6pm, and tell me to bring wine', '2026-12-14 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9 to buy tea or coffee', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at 6pm tomorrow to call mum or dad', '2026-12-14 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am whether it rains or not', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 7pm to grab salt & pepper', '2026-12-14 19:00', 'Sun 13 Dec 19:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9 about the bins', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set an alarm for tomorrow at 7', '2026-12-14 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me for tomorrow at 9am', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set a reminder for 9pm tomorrow', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set a reminder for tomorrow at 9pm', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me about 9pm tomorrow', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at about 9pm tomorrow', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am about the dentist', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me about the dentist tomorrow at 9am', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9pm for the match', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'please remind me now, today, about the meeting for tomorrow at 9am', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow morning at 7', '2026-12-14 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9pm', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'Remind me at 9pm tomorrow', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9pm and tomorrow at 10pm', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me at 9am tomorrow and at 5pm tomorrow', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 6pm or at 7pm', '2026-12-14 18:00', 'Sun 13 Dec 18:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am and today at 5pm', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am, today at 5pm', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'not today, set a reminder for tomorrow', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set a reminder for tomorrow at 9pm, not today', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'set a reminder for tomorrow 9pm', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'can you set an alarm for 7am tomorrow', '2026-12-14 07:00', 'Sun 13 Dec 07:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me around 9pm tomorrow', '2026-12-14 21:00', 'Sun 13 Dec 21:00'),
                (SATURDAY_HALF_PAST_MIDNIGHT, 'remind me tomorrow at 9am and tonight at 8pm', '2026-12-14 09:00', 'Sun 13 Dec 09:00'),
        ):
            with self.subTest(sent=sent, said=said, when=when):
                created, _ = self.schedule(said, sent, sent, when)
                self.assertEqual(first_run(created), expected)

    def test_a_night_or_midnight_on_todays_weekday_is_kept_on_the_coming_night(self):
        for said, when, expected in (
                ("remind me friday night at 1am", "2026-12-12 01:00", "Sat 12 Dec 01:00"),
                ("remind me friday night at 1am", "friday night at 1am", "Sat 12 Dec 01:00"),
                ("remind me at midnight on friday", "2026-12-12 00:00", "Sat 12 Dec 00:00"),
                ("remind me at midnight on friday", "friday at midnight", "Sat 12 Dec 00:00"),
                ("remind me tomorrow at midnight", "2026-12-12 00:00", "Sat 12 Dec 00:00"),
                ("remind me tomorrow at midnight", "tomorrow at midnight", "Sat 12 Dec 00:00"),
                ("remind me tomorrow at midnight", "2026-12-13 00:00", "Sun 13 Dec 00:00"),
                ("remind me at midnight on monday", "2026-12-14 00:00", "Mon 14 Dec 00:00"),
                ("remind me at midnight on monday", "2026-12-15 00:00", "Tue 15 Dec 00:00")):
            with self.subTest(said=said, when=when):
                created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, when)
                self.assertEqual(first_run(created), expected)

    def test_other_words_in_the_message_do_not_stop_the_move(self):
        for said in ("Actually, remind me at 9pm tomorrow instead",
                     "I'd rather you remind me at 9pm tomorrow to call mum",
                     "remind me at 9pm tomorrow to call mum instead of texting her",
                     "remind me at 9pm tomorrow to book Monday's taxi",
                     "remind me at 9pm tomorrow to plan Sunday lunch",
                     "I forgot today, so remind me at 9pm tomorrow",
                     "remind me at 9pm tomorrow to post the letter before Monday",
                     "Not tonight, remind me at 9pm tomorrow instead",
                     "remind me at 9pm tomorrow, not today",
                     "I forgot two days ago, so remind me at 9pm tomorrow"):
            with self.subTest(said=said):
                created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, "2026-12-11 21:00")
                self.assertEqual(first_run(created), SATURDAY_NIGHT)

    def test_midnight_and_the_small_hours_tonight_are_after_midnight(self):
        for said, when, expected in (
                ("Remind me at midnight tonight to take my pills", "2026-12-12 00:00", "Sat 12 Dec 00:00"),
                ("Remind me at midnight tonight to take my pills", "at midnight", "Sat 12 Dec 00:00"),
                ("Remind me at 1am tonight to take my pills", "2026-12-12 01:00", "Sat 12 Dec 01:00")):
            with self.subTest(said=said, when=when):
                created, _ = self.schedule(said, FRIDAY_AFTERNOON, FRIDAY_AFTERNOON, when)
                self.assertEqual(first_run(created), expected)

    def test_midnight_and_the_small_hours_tonight_set_by_code(self):
        for said, expected in (("Remind me at midnight tonight to take my pills", "Sat 12 Dec 00:00"),
                               ("Remind me at 1am tonight to take my pills", "Sat 12 Dec 01:00")):
            with self.subTest(said=said):
                self.assertIn(f"(once at {expected})", self.set_by_code(said, FRIDAY_AFTERNOON))

    def test_tomorrow_said_after_midnight_is_the_next_calendar_day(self):
        reply = self.set_by_code("Remind me tomorrow at 9pm to test Arty", SATURDAY_HALF_PAST_MIDNIGHT)
        self.assertIn("(once at Sun 13 Dec 21:00)", reply)

    def test_tonight_said_after_midnight_keeps_the_night_going_on(self):
        said = "Remind me at 1am tonight to take my pills"
        self.assertIn("(once at Sat 12 Dec 01:00)", self.set_by_code(said, SATURDAY_HALF_PAST_MIDNIGHT))
        created, _ = self.schedule(said, SATURDAY_HALF_PAST_MIDNIGHT, SATURDAY_HALF_PAST_MIDNIGHT, "2026-12-12 01:00")
        self.assertEqual(first_run(created), "Sat 12 Dec 01:00")

    def set_by_code(self, said: str, sent: datetime) -> str:
        parts = reply_rules.reminder_from(said)
        timed = date_gap.timed_messages([{"role": "user", "content": said, "time": sent.timestamp()}], sent.timestamp())
        with frozen_at(sent), date_gap.for_turn(timed):
            return schedules.set_reminder(parts)

    def test_without_a_turn_the_words_alone_decide(self):
        with frozen_at(FRIDAY_AFTERNOON):
            created, _ = schedules.create_schedule({"reminder_text": "Test Arty.", "when": "2026-12-11 21:00"})
        self.assertEqual(first_run(created), "Fri 11 Dec 21:00")


    def test_a_long_run_of_spaces_between_two_days_is_checked_quickly(self):
        sent = datetime(2026, 12, 11, 10, 0)
        said = "remind me today" + " " * (date_gap.MOST_WHOLE_CHARS - 40) + "tomorrow"
        started = time.perf_counter()
        date_gap.day_asked_for(said, sent, datetime(2026, 12, 12, 18, 0))
        self.assertLess(time.perf_counter() - started, SPACES_CHECK_SECONDS)

if __name__ == "__main__":
    unittest.main()
