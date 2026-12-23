import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import calendar_feed  # noqa: E402
import date_gap  # noqa: E402
import hostile_text  # noqa: E402
import spoken_time  # noqa: E402
import timing  # noqa: E402

WEDNESDAY_MORNING = datetime(2026, 12, 16, 10, 0)
BEFORE_CLOCKS_GO_BACK = datetime(2026, 10, 24, 20, 0)
BEFORE_CLOCKS_GO_FORWARD = datetime(2027, 3, 27, 20, 0)


class TheSameReader(unittest.TestCase):
    def test_reminders_and_events_read_a_spoken_time_alike(self):
        for when, expected in (("half past eight tomorrow evening", "Thu 17 Dec 20:30"), ("7 in the evening tomorrow", "Thu 17 Dec 19:00"),
                               ("Friday at half 7", "Fri 18 Dec 07:30"), ("8 tomorrow night", "Thu 17 Dec 20:00"),
                               ("quarter to nine tonight", "Wed 16 Dec 20:45"), ("in 3 days at 6pm", "Sat 19 Dec 18:00"),
                               ("tonight at 12:30", "Thu 17 Dec 00:30"), ("half eight", "Thu 17 Dec 08:30")):
            with self.subTest(when=when):
                start, all_day, repeat = calendar_feed.parse_when(when, WEDNESDAY_MORNING)
                self.assertEqual((f"{start:%a %d %b %H:%M}", all_day, repeat), (expected, False, None))
                self.assertEqual(timing.parse_when(when, WEDNESDAY_MORNING)[:2], (None, start))

    def test_a_repeat_said_after_the_time_still_repeats(self):
        for when, cron in (("at 8 every day", "0 8 * * *"), ("half seven every Monday and Thursday", "30 7 * * 1,4"),
                           ("every evening at half past nine", "30 21 * * *"), ("weekdays at quarter to eight", "45 7 * * 1-5")):
            with self.subTest(when=when):
                self.assertEqual(timing.parse_when(when, WEDNESDAY_MORNING)[0], cron)

    def test_the_small_hours_of_a_weekly_night_are_on_the_next_day(self):
        for when, cron, shown in (("every friday night at 1am", "0 1 * * 6", "Sat 19 Dec 01:00"),
                                  ("every saturday night at 12:15", "15 0 * * 0", "Sun 20 Dec 00:15"),
                                  ("every friday and saturday night at half past twelve", "30 0 * * 0,6", "Sat 19 Dec 00:30"),
                                  ("every friday night at 11", "0 23 * * 5", "Fri 18 Dec 23:00")):
            with self.subTest(when=when):
                repeat, first, _ = timing.parse_when(when, WEDNESDAY_MORNING)
                self.assertEqual((repeat, f"{first:%a %d %b %H:%M}"), (cron, shown))
                self.assertEqual(calendar_feed.parse_when(when, WEDNESDAY_MORNING), (first, False, cron))

    def test_a_part_of_the_day_never_stands_in_for_a_time_that_could_not_be_read(self):
        for when in ("tomorrow evening at half past", "tomorrow evening at 8:75", "tomorrow at 27", "Friday at quarter to"):
            with self.subTest(when=when), self.assertRaisesRegex(ValueError, "What time do you mean"):
                timing.parse_when(when, WEDNESDAY_MORNING)

    def test_words_that_are_only_partly_a_time_are_asked_about(self):
        for when in ("at five after 3", "at nine seventeen", "tomorrow at nine seventeen", "at eight twenty two", "at seven oh nine",
                     "at three hundred", "at five past", "at ten before six", "the 25th at nine seventeen"):
            for read in (timing.parse_when, calendar_feed.parse_when):
                with self.subTest(when=when, read=read.__module__), self.assertRaisesRegex(ValueError, "What time do you mean"):
                    read(when, WEDNESDAY_MORNING)

    def test_two_offered_times_are_asked_about(self):
        for when in ("at five or six", "at 5 or 6", "at 5pm or 6pm", "tomorrow at five or six", "at half five or six", "at 5pm, maybe 6",
                     "at noon or one", "every day at five and nine", "at five in the evening or six", "at noon tomorrow or maybe 3pm"):
            for read in (timing.parse_when, calendar_feed.parse_when):
                with self.subTest(when=when, read=read.__module__), self.assertRaisesRegex(ValueError, "What time do you mean"):
                    read(when, WEDNESDAY_MORNING)

    def test_a_number_that_is_not_part_of_the_time_does_not_hide_it(self):
        for when, expected in (("two exams tomorrow at half past five", "Thu 17 Dec 17:30"), ("tomorrow at five 25 December", "Fri 25 Dec 17:00"),
                               ("dinner at seven for two tomorrow", "Thu 17 Dec 07:00"), ("Friday 5pm to 6pm", "Fri 18 Dec 17:00"),
                               ("at five or so", "Wed 16 Dec 17:00")):
            with self.subTest(when=when):
                self.assertEqual(f"{timing.parse_when(when, WEDNESDAY_MORNING)[1]:%a %d %b %H:%M}", expected)

    def test_a_named_day_in_the_same_message_does_not_move_a_spoken_time(self):
        said = "My exam is tomorrow, remind me at half past four to revise"
        first = WEDNESDAY_MORNING.replace(hour=16, minute=30)
        self.assertIsNone(date_gap.day_asked_for(said, WEDNESDAY_MORNING, first))


class TheEdgesOfASpokenTime(unittest.TestCase):
    def test_an_hour_written_with_a_nought_is_the_hour_on_the_clock(self):
        self.assertFalse(spoken_time.read("at 05:30").is_open())
        self.assertTrue(spoken_time.read("at 5:30").is_open())

    def test_an_hour_that_its_half_of_the_day_does_not_have_is_no_time(self):
        for when in ("at 13am", "at 0pm", "at 13:15 am", "at 0:30pm"):
            with self.subTest(when=when):
                self.assertIsNone(spoken_time.read(when))
        self.assertEqual([spoken_time.read(when).at() for when in ("at 13pm", "at 0am")], [(13, 0), (0, 0)])

    def test_amounts_said_loosely(self):
        for when, minutes in (("in a few minutes", 3), ("in a few hours", 180), ("in a couple of minutes", 2),
                              ("in two hours and a quarter", 135), ("in an hour and a quarter", 75)):
            with self.subTest(when=when):
                self.assertEqual(spoken_time.read(when).relative, f"in {minutes} minutes")

    def test_a_date_goes_with_its_weekday_and_with_no_other_day(self):
        self.assertEqual(spoken_time.read("Friday 25 December at 6pm").day, "friday 25 december")
        for when in ("tomorrow 25 December at 6pm", "today 25 December at 6pm", "tonight 25 December at 6pm"):
            with self.subTest(when=when):
                self.assertIsNone(spoken_time.read(when))

    def test_a_number_word_is_a_time_only_after_at(self):
        for text, expected in (("two exams at five", "two exams at 17:00"), ("half five of them", "half five of them"),
                               ("seven thirty people", "seven thirty people"), ("one for ten", "one for ten")):
            with self.subTest(text=text):
                self.assertEqual(spoken_time.in_digits(text), expected)

    def test_nothing_is_set_more_than_ten_years_ahead(self):
        for when in ("in 87841 hours", "in 1000000000 hours", "in 5270401 minutes", "in 3661 days", "in 132 months", "in 1000000000 months"):
            with self.subTest(when=when), self.assertRaisesRegex(ValueError, "10 years"):
                timing.parse_when(when, WEDNESDAY_MORNING)
        self.assertEqual(timing.parse_when("in 87840 hours", WEDNESDAY_MORNING)[1].year, 2036)

    def test_half_past_twelve_at_night_keeps_its_minutes(self):
        for read in (timing.parse_when, calendar_feed.parse_when):
            with self.subTest(read=read.__module__):
                found = read("tonight at 12:30 by the door", WEDNESDAY_MORNING)
                self.assertIn(datetime(2026, 12, 17, 0, 30), found)


class WhenTheClocksChange(unittest.TestCase):
    def setUp(self):
        if hasattr(time, "tzset"):
            self.enterContext(mock.patch.dict("os.environ", {"TZ": "Europe/London"}))
            time.tzset()
        winter, summer = (datetime(2026, month, 1).astimezone().utcoffset() for month in (1, 7))
        if (winter, summer) != (timedelta(0), timedelta(hours=1)):
            self.skipTest("this computer is not on British time")

    def tearDown(self):
        if hasattr(time, "tzset"):
            self.addCleanup(time.tzset)

    def test_hours_from_now_are_real_hours(self):
        for now, when, hours, shown in ((BEFORE_CLOCKS_GO_BACK, "in 8 hours", 8, "03:00"),
                                        (BEFORE_CLOCKS_GO_BACK, "in 5 and a half hours", 5.5, "01:30"),
                                        (BEFORE_CLOCKS_GO_BACK, "in 6 and a half hours", 6.5, "01:30"),
                                        (BEFORE_CLOCKS_GO_FORWARD, "in 8 hours", 8, "05:00"),
                                        (WEDNESDAY_MORNING, "in 8 hours", 8, "18:00")):
            with self.subTest(now=now, when=when):
                first = timing.parse_when(when, now)[1]
                self.assertEqual((first.timestamp() - now.timestamp(), f"{first:%H:%M}"), (hours * 3600, shown))

    def test_a_time_on_the_next_day_is_the_time_on_the_wall(self):
        for now in (BEFORE_CLOCKS_GO_BACK, BEFORE_CLOCKS_GO_FORWARD):
            with self.subTest(now=now):
                first = timing.parse_when("tomorrow at half past eight", now)[1]
                self.assertEqual(f"{datetime.fromtimestamp(first.timestamp()):%H:%M}", "08:30")


class ReadingTimeIsLinear(unittest.TestCase):
    def test_the_times(self):
        hostile_text.check_growth(self, lambda text: (spoken_time.read(text), spoken_time.in_digits(text),
                                                      spoken_time.has_an_unread_time(text)))


if __name__ == "__main__":
    unittest.main()
