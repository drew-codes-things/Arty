"""How reminders and calendar events understand times. "Now" is Friday 23 October 2026, 15:00.
Run from brain/: python3 -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-timing-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import calendar_feed  # noqa: E402
import timing  # noqa: E402

NOW = datetime(2026, 10, 23, 15, 0)
EARLY_MORNING = datetime(2026, 10, 23, 7, 0)
PHONE_TEST_SENT = datetime(2026, 12, 11, 13, 45)


def reminder(when, now=NOW):
    cron, first, _ = timing.parse_when(when, now)
    return cron, first.strftime("%a %d %b %H:%M")


def event(when):
    start, all_day, repeat = calendar_feed.parse_when(when, NOW)
    return start.strftime("%a %d %b %H:%M"), all_day, repeat


class Reminders(unittest.TestCase):
    def test_one_off_times(self):
        cases = {
            "in 5 minutes": "Fri 23 Oct 15:05",
            "in half an hour": "Fri 23 Oct 15:30",
            "at 6pm": "Fri 23 Oct 18:00",
            "at 2:30pm": "Sat 24 Oct 14:30",  # already past today
            "at 9am tomorrow": "Sat 24 Oct 09:00",
            "tomorrow morning": "Sat 24 Oct 09:00",
            "tonight": "Fri 23 Oct 20:00",
            "on Monday at 10am": "Mon 26 Oct 10:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_an_hour_without_am_or_pm(self):
        self.assertEqual(reminder("at 6"), (None, "Fri 23 Oct 18:00"))
        self.assertEqual(reminder("tomorrow at 9"), (None, "Sat 24 Oct 09:00"))
        self.assertEqual(reminder("at 12"), (None, "Sat 24 Oct 12:00"))

    def test_spoken_times_of_day(self):
        self.assertEqual(reminder("at noon"), (None, "Sat 24 Oct 12:00"))
        self.assertEqual(reminder("at midnight"), (None, "Sat 24 Oct 00:00"))
        self.assertEqual(reminder("this evening"), (None, "Fri 23 Oct 18:00"))
        self.assertEqual(reminder("3pm"), (None, "Sat 24 Oct 15:00"))  # it's 15:00 now, so the next 3pm
        self.assertEqual(reminder("5pm"), (None, "Fri 23 Oct 17:00"))

    def test_a_day_without_a_time_means_that_morning(self):
        self.assertEqual(reminder("Monday"), (None, "Mon 26 Oct 09:00"))
        self.assertEqual(reminder("next Friday"), (None, "Fri 30 Oct 09:00"))

    def test_dates(self):
        self.assertEqual(reminder("on the 25th"), (None, "Sun 25 Oct 09:00"))
        self.assertEqual(reminder("25 December at 9am"), (None, "Fri 25 Dec 09:00"))
        self.assertEqual(reminder("24/12 at 6pm"), (None, "Thu 24 Dec 18:00"))
        self.assertEqual(reminder("the 1st"), (None, "Sun 01 Nov 09:00"))

    def test_repeats(self):
        self.assertEqual(reminder("every Monday at 8am"), ("0 8 * * 1", "Mon 26 Oct 08:00"))
        self.assertEqual(reminder("every day at 7:30"), ("30 7 * * *", "Sat 24 Oct 07:30"))
        self.assertEqual(reminder("every weekday at 8"), ("0 8 * * 1-5", "Mon 26 Oct 08:00"))

    def test_the_phone_test_reminder_lands_tomorrow(self):
        self.assertEqual(reminder("at 9pm tomorrow", PHONE_TEST_SENT), (None, "Sat 12 Dec 21:00"))

    def test_a_day_word_after_the_time(self):
        cases = {
            "at 9pm tomorrow": "Sat 24 Oct 21:00",
            "9pm tomorrow": "Sat 24 Oct 21:00",
            "21:00 tomorrow": "Sat 24 Oct 21:00",
            "at 6 tomorrow": "Sat 24 Oct 18:00",
            "at 4:30pm tomorrow": "Sat 24 Oct 16:30",
            "tmrw at 9pm": "Sat 24 Oct 21:00",
            "at 9pm today": "Fri 23 Oct 21:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_tomorrow_after_a_time_still_to_come_today(self):
        for when in ("at 8am tomorrow", "at 9 tomorrow morning", "tomorrow morning at 9", "9am tomorrow"):
            with self.subTest(when=when):
                self.assertEqual(reminder(when, EARLY_MORNING)[1][:10], "Sat 24 Oct")

    def test_tonight_and_evening_hours(self):
        cases = {
            "at 9 tonight": "Fri 23 Oct 21:00",
            "9pm tonight": "Fri 23 Oct 21:00",
            "tonight at 9": "Fri 23 Oct 21:00",
            "tonight at 10:30": "Fri 23 Oct 22:30",
            "at 7 in the evening": "Fri 23 Oct 19:00",
            "tomorrow evening at 7": "Sat 24 Oct 19:00",
            "tomorrow afternoon at 3:30": "Sat 24 Oct 15:30",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_in_the_morning_means_the_next_morning(self):
        self.assertEqual(reminder("in the morning"), (None, "Sat 24 Oct 09:00"))
        self.assertEqual(reminder("in the morning", EARLY_MORNING), (None, "Fri 23 Oct 09:00"))
        self.assertEqual(reminder("at 8 in the morning"), (None, "Sat 24 Oct 08:00"))

    def test_a_time_already_gone_today_is_refused(self):
        with self.assertRaises(ValueError):
            reminder("at 10am today")

    def test_small_hours_tonight_are_after_midnight(self):
        cases = {
            "at midnight tonight": "Sat 24 Oct 00:00",
            "midnight tonight": "Sat 24 Oct 00:00",
            "tonight at midnight": "Sat 24 Oct 00:00",
            "at 12 tonight": "Sat 24 Oct 00:00",
            "at 1am tonight": "Sat 24 Oct 01:00",
            "tonight at 1am": "Sat 24 Oct 01:00",
            "00:30 tonight": "Sat 24 Oct 00:30",
            "at 00:30 tonight": "Sat 24 Oct 00:30",
            "tomorrow night at 1am": "Sun 25 Oct 01:00",
            "at 11 tomorrow night": "Sat 24 Oct 23:00",
            "tonight at 11:30": "Fri 23 Oct 23:30",
            "tonight at 1:30": "Sat 24 Oct 01:30",
            "tonight at 2": "Sat 24 Oct 02:00",
            "tonight at 5:30": "Fri 23 Oct 17:30",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_tonight_said_after_midnight_is_the_night_going_on(self):
        just_after_midnight = datetime(2026, 10, 24, 0, 30)
        self.assertEqual(reminder("at 1am tonight", just_after_midnight), (None, "Sat 24 Oct 01:00"))
        self.assertEqual(reminder("tonight at 3:30am", just_after_midnight), (None, "Sat 24 Oct 03:30"))
        self.assertEqual(reminder("tomorrow at 9pm", just_after_midnight), (None, "Sun 25 Oct 21:00"))
        self.assertEqual(reminder("at midnight tonight", just_after_midnight), (None, "Sun 25 Oct 00:00"))
        self.assertEqual(reminder("at 12 tonight", just_after_midnight), (None, "Sun 25 Oct 00:00"))
        self.assertEqual(reminder("tonight at 1:30", just_after_midnight), (None, "Sat 24 Oct 01:30"))

    def test_a_weekday_night_said_after_midnight_is_the_coming_night(self):
        just_after_midnight = datetime(2026, 10, 24, 0, 30)
        self.assertEqual(reminder("saturday night at 1am", just_after_midnight), (None, "Sun 25 Oct 01:00"))
        self.assertEqual(reminder("tonight at 1am", just_after_midnight), (None, "Sat 24 Oct 01:00"))

    def test_midnight_and_night_on_todays_weekday_are_the_coming_night(self):
        cases = {
            "friday night at 1am": "Sat 24 Oct 01:00",
            "at midnight on friday": "Sat 24 Oct 00:00",
            "friday at midnight": "Sat 24 Oct 00:00",
            "monday night at 1am": "Tue 27 Oct 01:00",
            "at midnight on monday": "Mon 26 Oct 00:00",
            "friday at 1am": "Fri 30 Oct 01:00",
            "tomorrow at midnight": "Sat 24 Oct 00:00",
            "today at midnight": "Sat 24 Oct 00:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_a_weekday_after_the_time(self):
        self.assertEqual(reminder("at 7 on monday evening"), (None, "Mon 26 Oct 19:00"))
        self.assertEqual(reminder("at 9am on monday"), (None, "Mon 26 Oct 09:00"))

    def test_a_morning_phrase_keeps_am(self):
        cases = {
            "at 6 tomorrow morning": "Sat 24 Oct 06:00",
            "tomorrow morning at 6": "Sat 24 Oct 06:00",
            "at 6 in the morning": "Sat 24 Oct 06:00",
            "tomorrow morning at 11": "Sat 24 Oct 11:00",
            "tomorrow morning at 6pm": "Sat 24 Oct 18:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))
        self.assertEqual(reminder("weekdays at 6 in the morning")[0], "0 6 * * 1-5")

    def test_the_day_after_tomorrow(self):
        cases = {
            "the day after tomorrow at 9pm": "Sun 25 Oct 21:00",
            "at 9pm the day after tomorrow": "Sun 25 Oct 21:00",
            "day after tomorrow at 9": "Sun 25 Oct 09:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(reminder(when), (None, expected))

    def test_nonsense_is_refused(self):
        with self.assertRaises(ValueError):
            reminder("whenever")


class CalendarEvents(unittest.TestCase):
    def test_times_and_dates(self):
        self.assertEqual(event("Tuesday 3pm"), ("Tue 27 Oct 15:00", False, None))
        self.assertEqual(event("25 Dec 14:00"), ("Fri 25 Dec 14:00", False, None))
        self.assertEqual(event("24/12"), ("Thu 24 Dec 00:00", True, None))
        self.assertEqual(event("1st November 10am"), ("Sun 01 Nov 10:00", False, None))
        self.assertEqual(event("November 1st at 10"), ("Sun 01 Nov 10:00", False, None))
        self.assertEqual(event("3pm"), ("Sat 24 Oct 15:00", False, None))

    def test_a_bare_hour_in_a_later_part_of_the_day(self):
        cases = {
            "tonight at 9": "Fri 23 Oct 21:00",
            "at 9 tonight": "Fri 23 Oct 21:00",
            "tomorrow evening at 7": "Sat 24 Oct 19:00",
            "Tomorrow afternoon at 3:30": "Sat 24 Oct 15:30",
            "tomorrow morning at 9": "Sat 24 Oct 09:00",
            "tonight at 9am": "Fri 23 Oct 09:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(event(when), (expected, False, None))

    def test_half_past_midnight_stays_before_dawn(self):
        for when in ("00:30 tonight", "tonight at 00:30"):
            with self.subTest(when=when):
                self.assertEqual(event(when)[0][-5:], "00:30")

    def test_small_hours_tonight_are_after_midnight_for_events(self):
        cases = {
            "tonight at 1am": "Sat 24 Oct 01:00",
            "midnight tonight": "Sat 24 Oct 00:00",
            "at 12 tonight": "Sat 24 Oct 00:00",
            "tonight at 2": "Sat 24 Oct 02:00",
            "tonight at 11": "Fri 23 Oct 23:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(event(when), (expected, False, None))

    def test_midnight_and_night_on_todays_weekday_for_events(self):
        cases = {
            "friday night at 1am": "Sat 24 Oct 01:00",
            "at midnight on friday": "Sat 24 Oct 00:00",
            "tomorrow at midnight": "Sat 24 Oct 00:00",
            "at midnight on monday": "Mon 26 Oct 00:00",
        }
        for when, expected in cases.items():
            with self.subTest(when=when):
                self.assertEqual(event(when), (expected, False, None))

    def test_a_weekday_night_said_after_midnight_is_the_coming_night_for_events(self):
        start, _, _ = calendar_feed.parse_when("saturday night at 1am", datetime(2026, 10, 24, 0, 30))
        self.assertEqual(f"{start:%a %d %b %H:%M}", "Sun 25 Oct 01:00")

    def test_a_morning_event_keeps_am(self):
        self.assertEqual(event("tomorrow morning at 6"), ("Sat 24 Oct 06:00", False, None))
        self.assertEqual(event("at 6 tomorrow morning"), ("Sat 24 Oct 06:00", False, None))

    def test_repeating_events(self):
        self.assertEqual(event("every Monday 6pm"), ("Mon 26 Oct 18:00", False, "0 18 * * 1"))
        self.assertEqual(event("Tuesdays 3pm"), ("Tue 27 Oct 15:00", False, "0 15 * * 2"))


class TheSpokenDaysAndNights(unittest.TestCase):
    SATURDAY_JUST_AFTER_MIDNIGHT = datetime(2026, 10, 24, 0, 20)
    SATURDAY_NIGHT_OWL = datetime(2026, 10, 24, 1, 30)
    FRIDAY_JUST_AFTER_MIDNIGHT = datetime(2026, 10, 23, 0, 20)
    FRIDAY_EVENING = datetime(2026, 10, 23, 20, 0)

    def both(self, when, now=NOW):
        cron, first, _ = timing.parse_when(when, now)
        start, all_day, repeat = calendar_feed.parse_when(when, now)
        self.assertEqual((cron, first), (None, start))
        return start.strftime("%a %d %b %H:%M"), all_day, repeat

    def test_the_day_after_tomorrow_is_two_days_on(self):
        self.assertEqual(event("day after tomorrow"), ("Sun 25 Oct 00:00", True, None))
        self.assertEqual(event("the day after tomorrow"), ("Sun 25 Oct 00:00", True, None))
        self.assertEqual(self.both("the day after tomorrow at 9pm"), ("Sun 25 Oct 21:00", False, None))
        self.assertEqual(self.both("day after tomorrow 3pm"), ("Sun 25 Oct 15:00", False, None))
        self.assertEqual(event("tomorrow 3pm"), ("Sat 24 Oct 15:00", False, None))

    def test_tonight_at_a_small_hour_is_after_midnight(self):
        for when, expected in (("tonight at 1:30", "Sat 24 Oct 01:30"), ("tonight at 4", "Sat 24 Oct 04:00"),
                               ("tonight at 5:30", "Fri 23 Oct 17:30")):
            with self.subTest(when=when):
                self.assertEqual(self.both(when), (expected, False, None))

    def test_after_work_at_a_bare_hour_is_the_evening(self):
        for when, now, expected in (("after work at 6", NOW, "Fri 23 Oct 18:00"), ("after work at 7", NOW, "Fri 23 Oct 19:00"),
                                    ("at 6 after work", NOW, "Fri 23 Oct 18:00"), ("tomorrow after work at 6", NOW, "Sat 24 Oct 18:00"),
                                    ("after work at 6", self.FRIDAY_EVENING, "Sat 24 Oct 18:00"),
                                    ("after work at 5:30", NOW, "Fri 23 Oct 17:30")):
            with self.subTest(when=when, now=now):
                self.assertEqual(self.both(when, now), (expected, False, None))

    def test_a_weekday_night_said_just_after_midnight_is_the_night_going_on(self):
        self.assertEqual(self.both("friday night at 1am", self.SATURDAY_JUST_AFTER_MIDNIGHT), ("Sat 24 Oct 01:00", False, None))
        self.assertEqual(self.both("at 1am friday night", self.SATURDAY_JUST_AFTER_MIDNIGHT), ("Sat 24 Oct 01:00", False, None))

    def test_a_weekday_night_said_on_that_weekday_is_the_coming_night(self):
        for now in (self.FRIDAY_JUST_AFTER_MIDNIGHT, NOW):
            with self.subTest(now=now):
                self.assertEqual(self.both("friday night at 1am", now), ("Sat 24 Oct 01:00", False, None))

    def test_a_weekday_night_that_has_already_gone_by_waits_for_next_week(self):
        self.assertEqual(self.both("friday night at 1am", self.SATURDAY_NIGHT_OWL), ("Sat 31 Oct 01:00", False, None))
        self.assertEqual(self.both("thursday night at 1am", self.SATURDAY_JUST_AFTER_MIDNIGHT), ("Fri 30 Oct 01:00", False, None))

    def test_next_before_a_weekday_night_skips_the_night_going_on(self):
        for now in (datetime(2026, 10, 24, 0, 5), datetime(2026, 10, 24, 0, 59)):
            for when in ("next friday night at 1am", "next friday night at 3am", "next friday night at 1"):
                with self.subTest(when=when, now=now):
                    start, _, _ = calendar_feed.parse_when(when, now)
                    first = timing.parse_when(when, now)[1]
                    self.assertEqual((start.day, start.month), (31, 10))
                    self.assertEqual(first.date(), start.date())

    def test_next_elsewhere_in_the_words_keeps_the_night_going_on(self):
        just_after_midnight = datetime(2026, 10, 24, 0, 5)
        when = "friday night at 1am next to the station"
        start, _, _ = calendar_feed.parse_when(when, just_after_midnight)
        self.assertEqual(f"{start:%a %d %b %H:%M}", "Sat 24 Oct 01:00")
        self.assertEqual(timing.parse_when(when, just_after_midnight)[1].date(), start.date())

    def test_a_written_out_date_beats_the_night_going_on(self):
        just_after_midnight = datetime(2026, 10, 24, 0, 5)
        for when in ("friday 30 oct night at 1am", "friday 30/10 at night 1am"):
            with self.subTest(when=when):
                start, _, _ = calendar_feed.parse_when(when, just_after_midnight)
                self.assertEqual(f"{start:%a %d %b %H:%M}", "Fri 30 Oct 01:00")

    def test_reminders_and_events_agree_on_every_written_date_with_a_night(self):
        for now in (datetime(2026, 10, 24, 0, 5), datetime(2026, 10, 21, 15, 0), datetime(2026, 10, 23, 23, 30)):
            for when in ("friday 30 oct night at 1am", "friday 30/10 at night 1am", "friday the 30th night at 1am",
                         "friday the 30th at 1am at night", "friday night at 1am 2026-10-30", "friday 23 oct night at 1am",
                         "friday night at 1am 24/10"):
                with self.subTest(when=when, now=now):
                    start, _, _ = calendar_feed.parse_when(when, now)
                    self.assertEqual(start, timing.parse_when(when, now)[1])

    def test_the_same_evening_rule_and_the_past_agree_in_both_parsers(self):
        friday_late = datetime(2026, 10, 23, 23, 30)
        wednesday_afternoon = datetime(2026, 10, 21, 15, 0)
        saturday_just_after_midnight = datetime(2026, 10, 24, 0, 5)
        for when, now, expected in (
                ("friday 23 oct night at 1am", friday_late, "Sat 24 Oct 01:00"),
                ("friday 23 oct night at 1am", saturday_just_after_midnight, "Sat 24 Oct 01:00"),
                ("21 oct night at 1am", wednesday_afternoon, "Thu 22 Oct 01:00"),
                ("the 21st at midnight", wednesday_afternoon, "Thu 22 Oct 00:00"),
                ("21 oct at midnight", wednesday_afternoon, "Thu 22 Oct 00:00"),
                ("2026-10-21 at midnight", wednesday_afternoon, "Thu 22 Oct 00:00"),
                ("friday 30 oct night at 1am", datetime(2026, 10, 30, 23, 30), "Sat 31 Oct 01:00")):
            with self.subTest(when=when, now=now):
                start, _, _ = calendar_feed.parse_when(when, now)
                self.assertEqual(f"{start:%a %d %b %H:%M}", expected)
                self.assertEqual(start, timing.parse_when(when, now)[1])

    def test_a_written_time_that_has_passed_is_refused_by_both_parsers(self):
        for when, now in (("24 oct at midnight", datetime(2026, 10, 24, 0, 5)),
                          ("friday 23 oct night at 1am", datetime(2026, 10, 24, 3, 0)),
                          ("21 oct at 3pm", datetime(2026, 10, 21, 16, 0)),
                          ("21 oct at 1am", datetime(2026, 10, 21, 15, 0)),
                          ("23 oct at 3pm", datetime(2026, 10, 23, 16, 0))):
            with self.subTest(when=when, now=now):
                with self.assertRaisesRegex(ValueError, "already passed"):
                    calendar_feed.parse_when(when, now)
                with self.assertRaisesRegex(ValueError, "already passed"):
                    timing.parse_when(when, now)

    def test_a_written_out_date_keeps_the_day_it_names(self):
        now = datetime(2026, 10, 21, 15, 0)
        for when, expected in (("friday 30 oct night at 1am", "Fri 30 Oct 01:00"), ("friday the 30th at 1am at night", "Fri 30 Oct 01:00"),
                               ("friday night at 1am 2026-10-30", "Fri 30 Oct 01:00"), ("friday 23 oct night at 1am", "Fri 23 Oct 01:00")):
            with self.subTest(when=when):
                start, _, _ = calendar_feed.parse_when(when, now)
                self.assertEqual(f"{start:%a %d %b %H:%M}", expected)

    def test_after_work_with_extra_spaces_is_still_the_evening(self):
        self.assertEqual(event("tomorrow after   work at 7"), ("Sat 24 Oct 19:00", False, None))


class MinutesThatDoNotFillAnHour(unittest.TestCase):
    def test_the_count_starts_again_on_the_hour(self):
        self.assertIsNone(timing.even_gap("*/25 * * * *"))
        due = datetime(2026, 12, 16, 9, 50)
        self.assertEqual(timing.following_moment("*/25 * * * *", due.timestamp(), due.timestamp(), None),
                         datetime(2026, 12, 16, 10, 0).timestamp())


if __name__ == "__main__":
    unittest.main()
