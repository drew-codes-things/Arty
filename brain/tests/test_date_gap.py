import math
import os
import sys
import time
import unittest
import unittest.mock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_resumed_dates import BOOKING, BOOKING_OFFER, TurnCase, timed, user_messages  # noqa: E402

import date_gap  # noqa: E402
import hidden_notes  # noqa: E402
import machine_speed  # noqa: E402
import timing  # noqa: E402
from date_gap import TimedMessage  # noqa: E402
from reply_rules import reminder_from  # noqa: E402

LONDON = ZoneInfo("Europe/London")
FRIDAY_EVENING = datetime(2026, 12, 4, 17, 40, tzinfo=LONDON)
FRIDAY_LATE = datetime(2026, 12, 4, 23, 50, tzinfo=LONDON)
SATURDAY_JUST_AFTER_MIDNIGHT = datetime(2026, 12, 5, 0, 10, tzinfo=LONDON)
BEFORE_SPRING_FORWARD = datetime(2026, 3, 28, 23, 30, tzinfo=LONDON)
BEFORE_FALL_BACK = datetime(2026, 10, 24, 23, 0, tzinfo=LONDON)
PASTED_CHARACTERS = 100_000
SCAN_SECONDS = 0.5
DENSE_TURN_SECONDS = 1.0


def kinds_of(text, sent, from_arty=False):
    scan = date_gap.TextScan(text)
    return [date_gap.with_kind(scan, start, words, from_arty) for start, words in date_gap.found_in(scan, sent)]


def found(text, sent=FRIDAY_EVENING):
    return [(words.words, words.meant, words.clock) for words in kinds_of(text, sent)]


def one(text, sent=FRIDAY_EVENING):
    words = kinds_of(text, sent)
    assert len(words) == 1, words
    return words[0]


def chat(*messages):
    return [TimedMessage(role, text, sent.timestamp() if sent else None) for role, text, sent in messages]


def london(*parts, fold=0):
    return datetime(*parts, tzinfo=LONDON, fold=fold)


class FindingDateWords(unittest.TestCase):
    def test_tomorrow_with_a_time_either_side(self):
        for text in ("Book a table for tomorrow at 7pm", "book it for 7pm tomorrow", "tomorrow, 19:00 please"):
            with self.subTest(text=text):
                words = one(text)
                self.assertEqual((words.meant, words.clock), (date(2026, 12, 5), (19, 0)))

    def test_the_same_weekday_name_means_next_week(self):
        self.assertEqual(one("remind me on Friday").meant, date(2026, 12, 11))
        self.assertEqual(one("Friday 9am").meant, date(2026, 12, 11))
        self.assertEqual(one("next Friday").meant, date(2026, 12, 11))

    def test_the_same_weekday_name_with_a_time_still_to_come_is_today(self):
        self.assertEqual(one("Friday 9pm").meant, date(2026, 12, 4))
        self.assertEqual(one("this Friday").meant, date(2026, 12, 4))

    def test_weekday_names_read_as_the_scheduler_reads_them(self):
        wednesday = datetime(2026, 12, 2, 10, 0)
        for when in ("Friday 9am", "next Friday 9am", "Wednesday 9am", "Wednesday 3pm", "next Wednesday 3pm"):
            with self.subTest(when=when):
                _, first, _ = timing.parse_when(when, wednesday)
                self.assertEqual(one(when, wednesday.replace(tzinfo=LONDON)).meant, first.date())

    def test_a_time_with_no_date_is_the_next_time_it_comes_round(self):
        self.assertEqual((one("meet at 6").meant, one("meet at 6").clock), (date(2026, 12, 4), (18, 0)))
        later = FRIDAY_EVENING.replace(hour=19)
        self.assertEqual((one("meet at 6", later).meant, one("meet at 6", later).clock), (date(2026, 12, 5), (18, 0)))
        self.assertEqual(one("the train is at 08:15").meant, date(2026, 12, 5))
        self.assertEqual(one("ring me at midnight").ends, london(2026, 12, 5, 0, 0))

    def test_parts_of_the_day_set_a_bare_hour(self):
        self.assertEqual(one("call me tonight at 11").clock, (23, 0))
        self.assertEqual(one("this evening at 8").clock, (20, 0))
        self.assertEqual(one("tomorrow morning at 6").clock, (6, 0))
        self.assertEqual(one("tomorrow morning").ends, london(2026, 12, 5, 12, 0))
        self.assertEqual(one("tonight").ends, london(2026, 12, 5, 0, 0))

    def test_amounts_of_time(self):
        self.assertEqual(one("in 3 hours").ends, london(2026, 12, 4, 20, 40))
        self.assertEqual(one("in an hour").clock, (18, 40))
        self.assertEqual(one("in 2 days").meant, date(2026, 12, 6))

    def test_repeats_and_the_past_are_not_one_day(self):
        for text in ("every Friday at 9", "each Monday", "last Friday", "on Fridays", "yesterday", "Sundays are quiet"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [])

    def test_a_time_with_no_am_or_pm_keeps_the_reminder_reading_and_notes_the_other(self):
        dentist = one("Book the dentist for tomorrow at 2:30")
        self.assertEqual((dentist.clock, dentist.other_clock), ((2, 30), (14, 30)))
        for text, clock in (("tomorrow at 9:30", (9, 30)), ("tomorrow at 02:30", (2, 30)), ("tomorrow morning at 2:30", (2, 30)),
                            ("tomorrow afternoon at 2:30", (14, 30)), ("Set an alarm for 5:30 tomorrow", (5, 30))):
            with self.subTest(text=text):
                self.assertEqual((one(text).clock, one(text).other_clock), (clock, None))

    def test_am_and_pm_count_with_or_without_a_space(self):
        for text in ("Book a taxi for tomorrow night at 1am", "Book a taxi for tomorrow night at 1 am"):
            with self.subTest(text=text):
                words = one(text)
                self.assertEqual((words.meant, words.clock), (date(2026, 12, 6), (1, 0)))
                self.assertEqual(words.ends, london(2026, 12, 6, 1, 0))
        self.assertEqual(one("Saturday night at 12:30am").ends, london(2026, 12, 6, 0, 30))

    def test_verses_and_references_are_not_times(self):
        for text in ("Read me John 3:16 and add it to my notes", "Psalm 23:4 is lovely", "see Genesis 1:10-12"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [])

    def test_undated_words_find_nothing(self):
        for text in ("what's a good name for a cat?", "How about Miso?", "I scored 7 out of 10", "version 3 is out"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [])


class AcrossMidnight(unittest.TestCase):
    def test_tomorrow_said_just_before_midnight_is_today_just_after(self):
        words = one("can you do it tomorrow", FRIDAY_LATE)
        self.assertEqual(words.meant, date(2026, 12, 5))
        self.assertFalse(words.has_passed(SATURDAY_JUST_AFTER_MIDNIGHT))
        self.assertTrue(words.is_news(SATURDAY_JUST_AFTER_MIDNIGHT))
        self.assertEqual(date_gap.state_of(words, SATURDAY_JUST_AFTER_MIDNIGHT), date_gap.TODAY)
        self.assertTrue(words.has_passed(london(2026, 12, 6, 0, 0)))

    def test_tonight_has_passed_once_midnight_does(self):
        words = one("let's watch it tonight", FRIDAY_LATE)
        self.assertFalse(words.has_passed(london(2026, 12, 4, 23, 59)))
        self.assertTrue(words.has_passed(london(2026, 12, 5, 0, 0)))

    def test_the_note_after_midnight_says_tomorrow_is_now_today(self):
        timed_chat = chat(("user", "remind me to ring Mum tomorrow", FRIDAY_LATE), ("assistant", "What time?", FRIDAY_LATE),
                          ("user", "the evening", SATURDAY_JUST_AFTER_MIDNIGHT))
        note = date_gap.dates_note(timed_chat, SATURDAY_JUST_AFTER_MIDNIGHT)
        self.assertIn("- \"tomorrow\" in a message sent Fri 4 Dec 23:50 meant Saturday 5 December: today.", note)

    def test_a_go_ahead_just_after_midnight_is_still_in_time(self):
        offer = chat(("user", BOOKING, FRIDAY_LATE), ("assistant", BOOKING_OFFER, FRIDAY_LATE),
                     ("user", "yes", SATURDAY_JUST_AFTER_MIDNIGHT))
        self.assertIsNone(date_gap.stale_go_ahead(offer, SATURDAY_JUST_AFTER_MIDNIGHT))
        self.assertIn("Saturday 5 December, 19:00", date_gap.stale_go_ahead(offer, london(2026, 12, 5, 20, 1)))

    def test_a_one_off_due_before_midnight_is_missed_only_after_the_grace(self):
        due = london(2026, 12, 4, 23, 30).timestamp()
        self.assertFalse(date_gap.missed_its_day(due, london(2026, 12, 5, 0, 20).timestamp(), LONDON))
        self.assertTrue(date_gap.missed_its_day(due, london(2026, 12, 5, 0, 40).timestamp(), LONDON))
        self.assertFalse(date_gap.missed_its_day(london(2026, 12, 5, 9, 0).timestamp(), london(2026, 12, 5, 22, 0).timestamp(), LONDON))


class AcrossTheClockChanges(unittest.TestCase):
    def test_spring_forward_day_is_23_hours_and_tomorrow_lasts_all_of_it(self):
        words = one("send it tomorrow", BEFORE_SPRING_FORWARD)
        late_sunday = london(2026, 3, 29, 23, 30)
        self.assertEqual(late_sunday.timestamp() - BEFORE_SPRING_FORWARD.timestamp(), 23 * 3600)
        self.assertEqual(words.meant, date(2026, 3, 29))
        self.assertFalse(words.has_passed(late_sunday))
        self.assertEqual(date_gap.state_of(words, late_sunday), date_gap.TODAY)
        self.assertTrue(words.has_passed(london(2026, 3, 30, 0, 0)))

    def test_fall_back_day_is_25_hours_and_tomorrow_lasts_all_of_it(self):
        words = one("send it tomorrow", BEFORE_FALL_BACK)
        late_sunday = london(2026, 10, 25, 23, 30)
        self.assertEqual(late_sunday.timestamp() - BEFORE_FALL_BACK.timestamp(), 25.5 * 3600)
        self.assertFalse(words.has_passed(late_sunday))
        self.assertTrue(words.has_passed(london(2026, 10, 26, 0, 0)))

    def test_hours_count_real_time_through_the_repeated_hour(self):
        words = one("in 3 hours", london(2026, 10, 24, 23, 30))
        self.assertEqual(words.ends.astimezone(timezone.utc), datetime(2026, 10, 25, 1, 30, tzinfo=timezone.utc))
        self.assertEqual(words.ends.utcoffset(), timedelta(0))
        self.assertFalse(words.has_passed(london(2026, 10, 25, 1, 20, fold=1)))
        self.assertTrue(words.has_passed(london(2026, 10, 25, 1, 31, fold=1)))

    def test_a_clock_time_tomorrow_keeps_its_wall_time_over_the_change(self):
        words = one("tomorrow at 7pm", london(2026, 3, 28, 22, 0))
        self.assertEqual(words.ends.utcoffset(), timedelta(hours=1))
        self.assertFalse(words.has_passed(london(2026, 3, 29, 18, 59)))
        self.assertTrue(words.has_passed(london(2026, 3, 29, 19, 0)))

    def test_a_one_off_missed_by_less_than_a_day_on_the_short_day_is_still_missed(self):
        due = london(2026, 3, 28, 9, 0).timestamp()
        now = london(2026, 3, 29, 8, 30).timestamp()
        self.assertLess(now - due, 24 * 3600)
        self.assertTrue(date_gap.missed_its_day(due, now, LONDON))


class TheNote(unittest.TestCase):
    def test_an_undated_chat_gets_none(self):
        timed_chat = chat(("user", "what's a good name for a cat?", FRIDAY_EVENING),
                          ("assistant", "How about Miso?", FRIDAY_EVENING), ("user", "and a dog?", london(2026, 12, 7, 9, 0)))
        self.assertEqual(date_gap.dates_note(timed_chat, london(2026, 12, 7, 9, 0)), "")

    def test_a_same_day_date_still_to_come_gets_none(self):
        timed_chat = chat(("user", BOOKING, FRIDAY_EVENING), ("assistant", BOOKING_OFFER, FRIDAY_EVENING),
                          ("user", "which one is nearer?", FRIDAY_EVENING + timedelta(minutes=5)))
        self.assertEqual(date_gap.dates_note(timed_chat, FRIDAY_EVENING + timedelta(minutes=5)), "")

    def test_a_time_that_passed_the_same_day_is_noted(self):
        now = london(2026, 12, 4, 18, 30)
        timed_chat = chat(("user", "meet at 6 by the clock tower", FRIDAY_EVENING), ("assistant", "OK!", FRIDAY_EVENING),
                          ("user", "are you still there?", now))
        self.assertIn("- \"at 6\" in a message sent Fri 4 Dec 17:40 meant Friday 4 December, 18:00: passed.",
                      date_gap.dates_note(timed_chat, now))

    def test_a_date_already_past_when_said_is_not_news(self):
        now = london(2026, 12, 4, 18, 0)
        timed_chat = chat(("user", "I ran this morning", FRIDAY_EVENING), ("user", "how far is 5k?", now))
        self.assertEqual(date_gap.dates_note(timed_chat, now), "")

    def test_the_latest_message_only_counts_when_it_was_sent_on_another_day(self):
        self.assertEqual(date_gap.dates_note(chat(("user", "what's on tomorrow?", FRIDAY_EVENING)), FRIDAY_EVENING), "")
        self.assertIn("meant Saturday 5 December: passed",
                      date_gap.dates_note(chat(("user", "what's on tomorrow?", FRIDAY_EVENING)), london(2026, 12, 7, 9, 0)))

    def test_it_keeps_the_newest_lines(self):
        days = [f"see you on {name}" for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Saturday", "Sunday", "Friday")]
        timed_chat = chat(*[("user", text, FRIDAY_EVENING) for text in days], ("user", "hi", london(2026, 12, 20, 9, 0)))
        lines = [line for line in date_gap.dates_note(timed_chat, london(2026, 12, 20, 9, 0)).splitlines() if line.startswith("- ")]
        self.assertEqual(len(lines), date_gap.MOST_NOTE_LINES)
        self.assertIn("on Friday", lines[-1])

    def test_the_note_is_a_known_hidden_text(self):
        known = {text for _, text in hidden_notes.FIXED_TEXTS}
        for part in hidden_notes.literal_parts(date_gap.DATES_NOTE) + hidden_notes.literal_parts(date_gap.DATES_LINE):
            with self.subTest(part=part):
                self.assertIn(part, known)


class MessageTimes(unittest.TestCase):
    NOW = 1_796_000_000.0

    def test_only_sensible_numbers_count(self):
        for value in (True, "1796000000", math.nan, math.inf, -math.inf, 1_796_000_000_000, 12, None, 10 ** 400, -(10 ** 400),
                      4_102_444_800):
            with self.subTest(value=value):
                self.assertIsNone(date_gap.sent_time({"time": value}, self.NOW))
        self.assertEqual(date_gap.sent_time({"time": self.NOW - 60}, self.NOW), self.NOW - 60)
        self.assertEqual(date_gap.sent_time({"time": self.NOW + 90}, self.NOW), self.NOW)

    def test_a_huge_time_is_ignored_and_the_turn_carries_on(self):
        stripped, timed_chat = date_gap.taken_times([{"role": "user", "content": "hi", "time": 10 ** 400}])
        self.assertEqual((stripped, timed_chat), ([{"role": "user", "content": "hi"}], []))
        self.assertEqual(date_gap.sent_time({"time": 10 ** 400}, 10 ** 401), None)

    def test_times_are_taken_off_and_nothing_else_changes(self):
        messages = [{"role": "user", "content": "hi", "time": self.NOW, "attachments": ["a"]}, {"role": "system", "content": "s"}]
        stripped, timed_chat = date_gap.taken_times(messages)
        self.assertEqual(stripped, [{"role": "user", "content": "hi", "attachments": ["a"]}, {"role": "system", "content": "s"}])
        self.assertEqual(messages[0]["time"], self.NOW)
        self.assertEqual(timed_chat[0].sent, min(self.NOW, timed_chat[0].sent))

    def test_no_times_at_all_is_an_untimed_turn(self):
        self.assertEqual(date_gap.taken_times([{"role": "user", "content": "hi"}])[1], [])

    def test_a_user_message_with_no_time_takes_its_answers(self):
        timed_chat = date_gap.timed_messages([{"role": "user", "content": "q"}, {"role": "assistant", "content": "a", "time": self.NOW},
                                              {"role": "user", "content": "next"}], self.NOW)
        self.assertEqual([message.sent for message in timed_chat], [self.NOW, self.NOW, None])


class GoAheads(unittest.TestCase):
    MONDAY = london(2026, 12, 7, 9, 0)

    def test_only_a_plain_yes_to_an_offer_to_act_is_stopped(self):
        stopped = chat(("user", BOOKING, FRIDAY_EVENING), ("assistant", BOOKING_OFFER, FRIDAY_EVENING), ("user", "yes please", self.MONDAY))
        self.assertIsNotNone(date_gap.stale_go_ahead(stopped, self.MONDAY))
        for request, offer, reply in ((BOOKING, BOOKING_OFFER, "yes but make it Tuesday"),
                                      ("I'm seeing Sam tomorrow", "Nice! Is it her birthday?", "yes"),
                                      (BOOKING, "Booked for tomorrow at 7pm.", "ok"),
                                      ("remind me to call Bob at 6", "Done, that's set for 18:00. Anything else?", "yes")):
            with self.subTest(reply=reply, offer=offer):
                timed_chat = chat(("user", request, FRIDAY_EVENING), ("assistant", offer, FRIDAY_EVENING), ("user", reply, self.MONDAY))
                self.assertIsNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY))

    def test_an_approval_question_with_a_dated_email_is_stopped(self):
        timed_chat = chat(("user", "email Sam that I'll see him tonight", FRIDAY_EVENING),
                          ("assistant", "Before I do that, I need your OK: send an email to Sam saying 'See you tonight'. "
                                        "Shall I go ahead?", FRIDAY_EVENING), ("user", "go ahead", self.MONDAY))
        reply = date_gap.stale_go_ahead(timed_chat, self.MONDAY)
        self.assertIn("Friday 4 December", reply)
        self.assertIn("\"tonight\"", reply)

    def test_other_ways_of_asking_to_go_ahead_are_stopped_too(self):
        for offer in ("Want me to book Luigi's for tomorrow at 7pm?", "Luigi's, tomorrow at 7pm. Is that right?",
                      "Luigi's at 7pm tomorrow, ok?", "Would you like me to book it for tomorrow at 7pm?"):
            with self.subTest(offer=offer):
                timed_chat = chat(("user", BOOKING, FRIDAY_EVENING), ("assistant", offer, FRIDAY_EVENING), ("user", "yes", self.MONDAY))
                self.assertIsNotNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY))

    def test_app_notes_on_a_message_are_not_read_for_dates(self):
        timed_chat = date_gap.timed_messages([{"role": "user", "content": "hi<context>Battery 40%, it is 18:00</context>",
                                               "time": FRIDAY_EVENING.timestamp()}], FRIDAY_EVENING.timestamp())
        self.assertEqual(date_gap.dated_in(timed_chat[0], LONDON), [])

    def test_untimed_messages_are_never_stopped(self):
        timed_chat = chat(("user", BOOKING, None), ("assistant", BOOKING_OFFER, None), ("user", "yes", self.MONDAY))
        self.assertIsNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY))


class FreshGoAheads(unittest.TestCase):
    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_dates_in_what_to_say_do_not_stop_a_yes_the_same_day(self):
        self.assertIsNone(self.go_ahead("Email Sam that I'll be late to the 3pm meeting today",
                                        "Shall I email Sam: I'll be late to the 3pm meeting today?",
                                        london(2026, 12, 7, 14, 58), london(2026, 12, 7, 15, 1)))
        self.assertIsNone(self.go_ahead("Text Jo that I'll be there in 10 minutes", "Shall I text Jo: I'll be there in 10 minutes?",
                                        london(2026, 12, 7, 9, 0), london(2026, 12, 7, 9, 11)))

    def test_dates_of_what_already_happened_never_stop_a_yes(self):
        for answered in (london(2026, 12, 7, 12, 1), london(2026, 12, 9, 9, 0)):
            with self.subTest(answered=answered):
                self.assertIsNone(self.go_ahead("Forward the email Bob sent this morning to Alice",
                                                "Shall I forward Bob's email from this morning to Alice?",
                                                london(2026, 12, 7, 11, 58), answered, "yes please"))

    def test_a_time_with_no_am_or_pm_is_still_ahead_until_the_afternoon(self):
        request, offer = "Book the dentist for tomorrow at 2:30", "Shall I book the dentist for tomorrow at 2:30?"
        self.assertIsNone(self.go_ahead(request, offer, FRIDAY_EVENING, london(2026, 12, 5, 3, 0)))
        self.assertIn("Saturday 5 December, 02:30 (or 14:30 if you meant the afternoon)",
                      self.go_ahead(request, offer, FRIDAY_EVENING, london(2026, 12, 5, 9, 0)))

    def test_a_verse_is_not_a_time_that_passes(self):
        self.assertIsNone(self.go_ahead("Read me John 3:16 and add it to my notes", "Shall I add John 3:16 to your notes?",
                                        london(2026, 12, 7, 20, 0), london(2026, 12, 8, 9, 0)))

    def test_a_small_hours_time_at_night_is_still_ahead_the_next_afternoon(self):
        self.assertIsNone(self.go_ahead("Book a taxi for tomorrow night at 1am", "Shall I book a taxi for tomorrow night at 1am?",
                                        FRIDAY_EVENING, london(2026, 12, 5, 14, 0)))

    def test_a_yes_just_after_the_time_is_still_in_the_grace(self):
        asked = london(2026, 12, 7, 9, 0)
        request, offer = "remind me in 10 minutes to stretch", "Shall I set a reminder for 09:10?"
        self.assertIsNone(self.go_ahead(request, offer, asked, london(2026, 12, 7, 9, 11)))
        self.assertIsNone(self.go_ahead(BOOKING, BOOKING_OFFER, FRIDAY_EVENING, london(2026, 12, 5, 19, 59)))
        self.assertIsNotNone(self.go_ahead(request, offer, asked, london(2026, 12, 7, 10, 30)))
        self.assertIsNotNone(self.go_ahead(BOOKING, BOOKING_OFFER, FRIDAY_EVENING, london(2026, 12, 5, 20, 1)))

    def test_what_to_say_still_stops_a_yes_on_a_later_day(self):
        self.assertIsNotNone(self.go_ahead("Email Sam that I'll be late to the 3pm meeting today",
                                           "Shall I email Sam: I'll be late to the 3pm meeting today?",
                                           london(2026, 12, 7, 14, 58), london(2026, 12, 8, 9, 0)))


class RecheckProbes(unittest.TestCase):
    MONDAY_NOON = london(2026, 12, 7, 12, 0)

    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_a_start_time_after_from_is_a_time_to_act(self):
        for request in ("Book a parking space from 9am tomorrow", "Hire the van from Saturday morning"):
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, f"Shall I {request[0].lower()}{request[1:]}?", FRIDAY_EVENING,
                                                   self.MONDAY_NOON))
        self.assertIsNotNone(self.go_ahead("Switch the heating on from 6pm tonight", "Shall I switch the heating on from 6pm tonight?",
                                           FRIDAY_EVENING, london(2026, 12, 5, 12, 0)))

    def test_shorthand_times_after_a_capital_word_are_times(self):
        cases = (("Call Mum 4:30", "Shall I set that up?", FRIDAY_EVENING, london(2026, 12, 6, 17, 40)),
                 ("Standup 9:15 - add a reminder", "Want me to add it?", FRIDAY_EVENING, london(2026, 12, 5, 12, 0)),
                 ("Meeting 3:30 today, book the room", "Shall I book the room?", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 18, 0)),
                 ("Book Gym 6:30 tomorrow", "Shall I book it?", FRIDAY_EVENING, london(2026, 12, 5, 21, 0)),
                 ("Pickup 3:15 Friday, book the taxi", "Shall I book the taxi?", london(2026, 12, 2, 9, 0), london(2026, 12, 4, 17, 0)))
        for request, offer, asked, answered in cases:
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, offer, asked, answered))
        self.assertEqual((one("Call Mum 4:30").clock, one("Call Mum 4:30").other_clock), ((4, 30), (16, 30)))

    def test_the_start_of_a_long_message_is_still_read(self):
        request = "Tomorrow at 9am send this to the team: " + ("Notes from the planning session. " * 150)[:4950]
        self.assertIsNotNone(self.go_ahead(request, "Shall I send it?", FRIDAY_EVENING, self.MONDAY_NOON))
        self.assertIn("Tomorrow at 9am", date_gap.dates_note(chat(("user", request, FRIDAY_EVENING)), self.MONDAY_NOON))

    def test_alarm_and_morning_words_make_an_early_time_the_morning(self):
        self.assertEqual(one("Set an alarm for 5:30 tomorrow", london(2026, 12, 7, 22, 0)).clock, (5, 30))
        self.assertEqual(kinds_of("5:00 alarm tomorrow please", london(2026, 12, 7, 22, 0))[0].clock, (5, 0))
        self.assertEqual(one("meet Sam at 6:30 before work").clock, (6, 30))
        self.assertIsNotNone(self.go_ahead("Set an alarm for 5:30 tomorrow", "Shall I set an alarm for 5:30 tomorrow?",
                                           london(2026, 12, 7, 22, 0), london(2026, 12, 8, 8, 0)))

    def test_the_note_and_the_reminder_read_a_time_the_same_way(self):
        now = datetime(2026, 12, 4, 17, 40)
        for when in ("tomorrow 2:30", "tomorrow 5:30 alarm", "tomorrow morning 5:30", "tomorrow at 6", "tomorrow 4:45"):
            with self.subTest(when=when):
                _, first, _ = timing.parse_when(when, now)
                self.assertEqual(one(when, now.replace(tzinfo=LONDON)).clock, (first.hour, first.minute))

    def test_a_label_or_closed_quote_does_not_make_a_time_words_to_pass_on(self):
        cases = (("Book that table for 12:30 today", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 15, 0)),
                 ("Reminder: call the bank at 10am today", london(2026, 12, 7, 8, 0), london(2026, 12, 7, 16, 0)),
                 ("Todo: pay rent today at 2pm", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 18, 0)),
                 ("Set a reminder 'gym' for 6pm today", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 20, 0)))
        for request, asked, answered in cases:
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, "Shall I do it?", asked, answered))

    def test_dates_in_notes_or_words_to_pass_on_do_not_stop_a_yes(self):
        cases = (("Add 'standup Monday 9am' to my notes", "Shall I add it to your notes?", london(2026, 12, 4, 9, 0),
                  london(2026, 12, 9, 9, 0)),
                 ("Add to my notes: Friday 7pm party at Jo's", "Shall I add that?", london(2026, 12, 4, 9, 0), self.MONDAY_NOON),
                 ("Tell Sam I'll be at the 3pm meeting today", "Shall I text Sam?", london(2026, 12, 7, 14, 0),
                  london(2026, 12, 7, 16, 30)))
        for request, offer, asked, answered in cases:
            with self.subTest(request=request):
                self.assertIsNone(self.go_ahead(request, offer, asked, answered))

    def test_a_time_given_earlier_in_the_same_task_is_checked(self):
        timed_chat = chat(("user", "Book a table at the Italian place for tomorrow at 8pm", FRIDAY_EVENING),
                          ("assistant", "How many people?", FRIDAY_EVENING), ("user", "four of us", FRIDAY_EVENING),
                          ("assistant", "Shall I book it?", FRIDAY_EVENING), ("user", "yes", self.MONDAY_NOON))
        self.assertIn("Saturday 5 December, 20:00", date_gap.stale_go_ahead(timed_chat, self.MONDAY_NOON))


class RecheckTwoProbes(unittest.TestCase):
    MONDAY_NOON = london(2026, 12, 7, 12, 0)
    MONDAY_EVENING = datetime(2026, 12, 7, 21, 0)

    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_reminders_read_early_times_as_they_always_did(self):
        for when, cron, clock in (("tomorrow 6:00", None, (6, 0)), ("tomorrow at 6:00", None, (6, 0)),
                                  ("every day at 6:00", "0 6 * * *", (6, 0)), ("daily 6:30", "30 6 * * *", (6, 30)),
                                  ("every weekday at 5:45", "45 5 * * 1-5", (5, 45)), ("tomorrow at 4:30", None, (4, 30))):
            with self.subTest(when=when):
                repeat, first, _ = timing.parse_when(when, self.MONDAY_EVENING)
                self.assertEqual((repeat, (first.hour, first.minute)), (cron, clock))

    def test_the_note_reads_a_time_as_the_reminder_does(self):
        meds, wake = "remind me to take my meds at 6:00 tomorrow", "remind me at 5:30 tomorrow to wake up"
        for sentence, when in (("every day at 6:00", "every day at 6:00"), ("tomorrow 6:00", "tomorrow 6:00"),
                               ("every weekday at 5:45", "every weekday at 5:45"), (meds, reminder_from(meds)[1]),
                               (wake, reminder_from(wake)[1]), ("leave at 4:45", "at 4:45")):
            with self.subTest(sentence=sentence):
                _, first, _ = timing.parse_when(when, self.MONDAY_EVENING)
                said = kinds_of(sentence, self.MONDAY_EVENING.replace(tzinfo=LONDON))
                self.assertEqual([words.clock for words in said if words.clock][0], (first.hour, first.minute))

    def test_a_list_or_notes_clause_keeps_only_its_own_dates(self):
        padding = "Notes from the planning session. " * 64
        cases = (("Book the dentist for Friday at 10am and put it in my diary",
                  "Shall I book the dentist for Friday at 10am and put it in your diary?", london(2026, 12, 2, 9, 0)),
                 ("Put 'call the bank' on my to-do list and call the bank at 10am today", "Shall I?", london(2026, 12, 7, 8, 0)),
                 (f"Add these to my notes. {padding}Then book the dentist for tomorrow at 9am.", "Shall I do that?", FRIDAY_EVENING),
                 ("Add milk to my list and book the dentist for tomorrow at 9am", "Shall I do that?", FRIDAY_EVENING),
                 ("Write up the meeting notes and email them to Sam at 9am tomorrow", "Shall I do that?", FRIDAY_EVENING))
        for request, offer, asked in cases:
            with self.subTest(request=request[:40]):
                self.assertIsNotNone(self.go_ahead(request, offer, asked, london(2026, 12, 9, 12, 0)))

    def test_a_finished_task_is_not_part_of_the_next_one(self):
        for closing in ("Done, it's booked. Anything else?", "Booked! Is there anything else I can do?", "Done."):
            with self.subTest(closing=closing):
                timed_chat = chat(("user", "Book a table for tomorrow at 7pm", FRIDAY_EVENING), ("assistant", closing, FRIDAY_EVENING),
                                  ("user", "Order more printer ink", self.MONDAY_NOON),
                                  ("assistant", "Shall I order it?", self.MONDAY_NOON), ("user", "yes", self.MONDAY_NOON))
                self.assertIsNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY_NOON))
        restarted = chat(("user", "Book a table for tomorrow at 8pm", FRIDAY_EVENING), ("assistant", "How many people?", FRIDAY_EVENING),
                         ("user", "Actually never mind. Order more printer ink", self.MONDAY_NOON),
                         ("assistant", "Shall I order it?", self.MONDAY_NOON), ("user", "yes", self.MONDAY_NOON))
        self.assertIsNone(date_gap.stale_go_ahead(restarted, self.MONDAY_NOON))

    def test_a_past_tense_verb_marks_when_something_happened(self):
        tuesday_noon = london(2026, 12, 8, 12, 0)
        self.assertIsNone(self.go_ahead("Forward the email Bob sent at 9am to Alice", "Shall I forward it?", london(2026, 12, 7, 11, 0),
                                        tuesday_noon))
        self.assertIsNone(self.go_ahead("Forward the email Bob sent on Monday to Alice", "Shall I forward it?", FRIDAY_EVENING,
                                        tuesday_noon))
        self.assertIsNone(self.go_ahead("Pay the invoice from Monday", "Shall I pay the invoice from Monday?", FRIDAY_EVENING,
                                        tuesday_noon))
        self.assertIsNotNone(self.go_ahead("Book a parking space from 9am tomorrow", "Shall I book it?", FRIDAY_EVENING, self.MONDAY_NOON))

    def test_every_verse_after_a_book_name_is_a_reference(self):
        for text in ("Read John 3:15", "Matthew 5:10 is my reading", "1 Cor 13:4"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [])
        self.assertIsNone(self.go_ahead("Read me John 3:15 tonight", "Shall I read John 3:15 tonight?", london(2026, 12, 7, 9, 0),
                                        london(2026, 12, 7, 20, 0)))

    def test_the_middle_of_a_message_is_read(self):
        instruction = "Please send this to the team on Friday at 9am."
        request = ("Notes. " * 400)[:2209] + instruction
        request += "x" * (4400 - len(request))
        self.assertEqual(request.index(instruction), 2209)
        self.assertIsNotNone(self.go_ahead(request, "Shall I send it?", london(2026, 12, 2, 9, 0), self.MONDAY_NOON))

    def test_a_plural_possessive_is_not_a_quote(self):
        self.assertIsNotNone(self.go_ahead("Order the cake for the kids' party at 3pm today", "Shall I order it?",
                                           london(2026, 12, 7, 8, 0), london(2026, 12, 7, 18, 0)))


class RecheckThreeProbes(unittest.TestCase):
    MONDAY_NOON = london(2026, 12, 7, 12, 0)
    WEDNESDAY = london(2026, 12, 2, 9, 0)
    BODY = "word " * 76

    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_an_unmarked_early_time_passes_on_the_reminder_reading(self):
        monday_night = london(2026, 12, 7, 22, 0)
        taxi = self.go_ahead("Book a taxi to the airport for 5:30 tomorrow", "Shall I book it?", monday_night, london(2026, 12, 8, 8, 0))
        self.assertIn("Tuesday 8 December, 05:30 (or 17:30 if you meant the evening)", taxi)
        self.assertIsNotNone(self.go_ahead("Remind me to take my meds at 6:00 tomorrow", "Shall I set a reminder for 6:00 tomorrow?",
                                           monday_night, london(2026, 12, 8, 9, 0)))
        note = date_gap.dates_note(chat(("user", "Book a taxi to the airport for 5:30 tomorrow", monday_night)), london(2026, 12, 8, 8, 0))
        self.assertIn("05:30 or 17:30", note)

    def test_a_book_that_is_also_a_name_needs_a_reading_cue(self):
        cases = (("Call John 2:30", "Shall I set that up?", FRIDAY_EVENING, london(2026, 12, 6, 17, 40)),
                 ("Meet Luke 4:15 tomorrow, book a room", "Shall I book it?", FRIDAY_EVENING, london(2026, 12, 5, 18, 0)),
                 ("Book lunch with James 1:30 today", "Shall I book it?", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 16, 0)),
                 ("Meet Mark 4:30 today, book the room", "Shall I book it?", london(2026, 12, 7, 9, 0), london(2026, 12, 7, 19, 0)))
        for request, offer, asked, answered in cases:
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, offer, asked, answered))
        for text in ("Read John 3:15", "1 John 2:3", "John 3:16-18 tonight", "John 3:16, 18 tonight", "Romans 8:28",
                     "the Luke 4:18 passage"):
            with self.subTest(text=text):
                self.assertEqual([clock for _, _, clock in found(text)], [None] * len(found(text)))

    def test_saving_does_not_keep_a_date_a_booking_also_uses(self):
        for request in ("Book the dentist for Friday at 10am, put it in my diary",
                        "Put the dentist on Friday at 10am in my diary and book it"):
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, "Shall I do that?", self.WEDNESDAY, self.MONDAY_NOON))
        for request in ("Put in my diary: dentist tomorrow at 9am", "Add 'buy bread and milk on Friday' to my list"):
            with self.subTest(request=request):
                self.assertIsNone(self.go_ahead(request, "Shall I add it?", self.WEDNESDAY, self.MONDAY_NOON))

    def test_an_hour_between_messages_ends_the_task(self):
        for request, offer in (("Order more printer ink", "Shall I order it?"), ("We're out of printer ink", "Shall I order more?")):
            with self.subTest(request=request):
                timed_chat = chat(("user", "Book a table for tomorrow at 7pm", FRIDAY_EVENING),
                                  ("assistant", "Done! Want me to add it to your calendar too?", FRIDAY_EVENING),
                                  ("user", request, self.MONDAY_NOON), ("assistant", offer, self.MONDAY_NOON),
                                  ("user", "yes", self.MONDAY_NOON))
                self.assertIsNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY_NOON))

    def test_from_after_a_booking_verb_is_the_next_one(self):
        tuesday_noon = london(2026, 12, 8, 12, 0)
        stops = (("Book a parking space from Monday", self.WEDNESDAY), ("Hire a van from Monday", self.WEDNESDAY),
                 ("Book the meeting room from 9am", london(2026, 12, 7, 11, 0)),
                 ("Order a copy of the receipt from Monday", self.WEDNESDAY))
        for request, asked in stops:
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, "Shall I do that?", asked, tuesday_noon))
        goes = (("Pay the invoice from Monday", FRIDAY_EVENING), ("Forward the email Bob sent from Monday", self.WEDNESDAY),
                ("Book the same table as the one we had from Monday", self.WEDNESDAY))
        for request, asked in goes:
            with self.subTest(request=request):
                self.assertIsNone(self.go_ahead(request, "Shall I do that?", asked, tuesday_noon))
        kinds = [words.kind for words in kinds_of("Check the order from Monday and book a van from Friday", self.WEDNESDAY)]
        self.assertEqual(kinds, [date_gap.HAPPENED, date_gap.ACT])

    def test_a_clarifier_or_an_offer_without_a_question_mark_still_counts(self):
        def booking(*middle):
            return chat(("user", "Book a table for tomorrow at 7pm", FRIDAY_EVENING),
                        *[(role, text, FRIDAY_EVENING) for role, text in middle], ("user", "yes", self.MONDAY_NOON))
        clarifiers = ("Sure, I can do that. Just tell me how many people.", "Do you want the window table or something else?")
        for clarifier in clarifiers:
            with self.subTest(clarifier=clarifier):
                timed_chat = booking(("assistant", clarifier), ("user", "four"), ("assistant", "Shall I book it?"))
                self.assertIsNotNone(date_gap.stale_go_ahead(timed_chat, self.MONDAY_NOON))
        for offer in ("I can book it for you.", "Want me to book it", "I'll book it if you say so."):
            with self.subTest(offer=offer):
                self.assertIsNotNone(date_gap.stale_go_ahead(booking(("assistant", offer)), self.MONDAY_NOON))

    def test_long_dictated_words_keep_their_kind(self):
        asked, same_afternoon = london(2026, 12, 7, 9, 0), london(2026, 12, 7, 16, 30)
        self.assertIsNone(self.go_ahead(f"Email Sam: {self.BODY}see you at the 3pm meeting today", "Shall I send it?", asked,
                                        same_afternoon))
        self.assertIsNone(self.go_ahead(f"Text Jo '{self.BODY}see you at 3pm today'", "Shall I send it?", asked, same_afternoon))
        self.assertIsNone(self.go_ahead(f"Add this to my notes: {self.BODY}party on Friday at 7pm", "Shall I add it?", self.WEDNESDAY,
                                        self.MONDAY_NOON))

    def test_all_of_a_long_message_is_read(self):
        instruction = "Please send this to the team on Friday at 9am."
        request = ("Notes. " * 4000)[:6000] + instruction
        request += "x" * (25_000 - len(request))
        self.assertIsNotNone(self.go_ahead(request, "Shall I send it?", self.WEDNESDAY, self.MONDAY_NOON))

    def test_a_dense_20k_message_is_read_quickly(self):
        rota = ("today x 1:00 y Monday 9am z " * 800)[:20_000]
        timed_chat = chat(*[("user", rota, FRIDAY_EVENING)] * 11, ("assistant", "Shall I save it?", FRIDAY_EVENING),
                          ("user", "yes", self.MONDAY_NOON))
        started = time.process_time()
        date_gap.dates_note(timed_chat, self.MONDAY_NOON)
        date_gap.stale_go_ahead(timed_chat, self.MONDAY_NOON)
        self.assertLess(time.process_time() - started, DENSE_TURN_SECONDS * machine_speed.times_slower())

    def test_an_offer_that_restates_a_past_event_lets_the_yes_through(self):
        tuesday_noon = london(2026, 12, 8, 12, 0)
        self.assertIsNone(self.go_ahead("Forward the email Bob sent at 9am to Alice", "Shall I forward Bob's 9am email to Alice?",
                                        london(2026, 12, 7, 11, 0), tuesday_noon))
        self.assertIsNone(self.go_ahead("Send Sam the notes", "Shall I send Sam the notes on the 3pm call we had?",
                                        london(2026, 12, 7, 16, 0), london(2026, 12, 9, 12, 0)))


class RecheckFourProbes(unittest.TestCase):
    MONDAY_MORNING = london(2026, 12, 7, 10, 0)

    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_a_time_on_its_own_takes_the_afternoon_reading_while_that_is_ahead(self):
        request, offer = "Call the plumber at 4:30", "Shall I call him at 4:30?"
        self.assertIsNone(self.go_ahead(request, offer, self.MONDAY_MORNING, london(2026, 12, 7, 11, 0)))
        self.assertIn("Monday 7 December, 16:30", self.go_ahead(request, offer, self.MONDAY_MORNING, london(2026, 12, 7, 18, 0)))
        self.assertIn("Monday 7 December, 16:30", self.go_ahead(request, offer, self.MONDAY_MORNING, london(2026, 12, 8, 9, 0)))
        late = kinds_of("Call the plumber at 4:30", london(2026, 12, 7, 20, 0))[0]
        self.assertEqual((late.meant, late.clock), (date(2026, 12, 8), (4, 30)))

    def test_a_slow_answer_to_a_clarifying_question_stays_in_the_task(self):
        timed_chat = chat(("user", "Book a table for tomorrow at 7pm", FRIDAY_EVENING), ("assistant", "How many people?", FRIDAY_EVENING),
                          ("user", "four", london(2026, 12, 4, 19, 30)), ("assistant", "Shall I book it?", london(2026, 12, 4, 19, 30)),
                          ("user", "yes", london(2026, 12, 7, 12, 0)))
        self.assertIsNotNone(date_gap.stale_go_ahead(timed_chat, london(2026, 12, 7, 12, 0)))

    def test_an_acknowledgement_of_finished_work_is_not_a_go_ahead(self):
        cases = (("Remind me at 9am to call Bob", "Done, I'll remind you at 9am. Just say the word if you want to change it.",
                  london(2026, 12, 7, 8, 0), london(2026, 12, 7, 10, 30), "ok thanks"),
                 ("Book a table for tomorrow at 7pm", "Booked for 7pm tomorrow. I can move it if you like.", FRIDAY_EVENING,
                  london(2026, 12, 7, 12, 0), "ok"),
                 ("My train is at 9am tomorrow, can you find the platform", "I can help you with that. Platform 4.", FRIDAY_EVENING,
                  london(2026, 12, 7, 12, 0), "ok"),
                 ("Book a table for tomorrow at 7pm", "Booked for 7pm tomorrow. Want me to add it to your calendar?", FRIDAY_EVENING,
                  london(2026, 12, 5, 21, 0), "yes"),
                 ("Book a table for tomorrow at 7pm", "I can book it for you.", FRIDAY_EVENING, london(2026, 12, 7, 12, 0), "ok"))
        for request, offer, asked, answered, reply in cases:
            with self.subTest(offer=offer, reply=reply):
                self.assertIsNone(self.go_ahead(request, offer, asked, answered, reply))
        self.assertIsNotNone(self.go_ahead("Book a table for tomorrow at 7pm", "I can book it for you.", FRIDAY_EVENING,
                                           london(2026, 12, 7, 12, 0), "go ahead"))

    def test_only_a_verb_can_outweigh_saving_and_a_colon_note_keeps_its_line(self):
        wednesday, monday_noon = london(2026, 12, 2, 9, 0), london(2026, 12, 7, 12, 0)
        for request in ("Add the book club on Friday at 7pm to my diary", "Add my dentist call on Friday at 10am to my diary",
                        "Add to my notes: Jo's party, Friday at 7pm", "Note down: dentist and then gym on Friday at 6pm"):
            with self.subTest(request=request):
                self.assertIsNone(self.go_ahead(request, "Shall I add it?", wednesday, monday_noon))
        self.assertIsNotNone(self.go_ahead("Put the dentist on Friday at 10am in my diary and book it", "Shall I do that?", wednesday,
                                           monday_noon))

    def test_a_very_long_message_is_read_at_its_start_middle_and_end(self):
        instruction = "Please send this to the team on Friday at 9am."
        filler = "Notes. " * 30_000
        for place, stops in ((10_000, True), (70_000, True), (140_000, True), (40_000, False)):
            with self.subTest(place=place):
                request = (filler[:place] + instruction + filler)[:150_000]
                found_stop = self.go_ahead(request, "Shall I send it?", london(2026, 12, 2, 9, 0), london(2026, 12, 7, 12, 0))
                self.assertEqual(found_stop is not None, stops)

    def test_no_more_than_the_most_whole_characters_are_read(self):
        for length in (100_000, 100_001, 1_000_000):
            with self.subTest(length=length):
                self.assertLessEqual(sum(map(len, date_gap.scanned_parts("x" * length))), 100_000)

    def test_a_dense_megabyte_is_read_quickly(self):
        rota = ("today x 1:00 y Monday 9am z " * 40_000)[:1_000_000]
        timed_chat = chat(("user", rota, FRIDAY_EVENING), ("assistant", "Shall I save it?", FRIDAY_EVENING),
                          ("user", "yes", london(2026, 12, 7, 12, 0)))
        started = time.process_time()
        date_gap.dates_note(timed_chat, london(2026, 12, 7, 12, 0))
        date_gap.stale_go_ahead(timed_chat, london(2026, 12, 7, 12, 0))
        self.assertLess(time.process_time() - started, DENSE_TURN_SECONDS * machine_speed.times_slower())

    def test_the_brain_module_keeps_no_test_only_reader(self):
        self.assertFalse(hasattr(date_gap, "dated_words"))


class RecheckFiveProbes(unittest.TestCase):
    MONDAY_NOON = london(2026, 12, 7, 12, 0)

    def go_ahead(self, request, offer, asked, answered, reply="yes"):
        timed_chat = chat(("user", request, asked), ("assistant", offer, asked + timedelta(minutes=1)), ("user", reply, answered))
        return date_gap.stale_go_ahead(timed_chat, answered)

    def test_a_dated_offer_after_a_done_report_still_stops_a_late_yes(self):
        request = "Book a table for tomorrow at 7pm and get me a taxi there"
        for offer in ("I've booked the table for 7pm tomorrow. Want me to order a taxi for 6:30pm tomorrow too?",
                      "Booked! Shall I also order a taxi for 6:30pm tomorrow?",
                      "I've added it to your calendar. Shall I book the table for 7pm tomorrow too?",
                      "Done. Want me to text Jo that you'll be there at 7pm tomorrow?",
                      "I sent the request earlier but got no reply. Shall I book it for 7pm tomorrow?",
                      "Your alarm says it's set for 7am by default. Shall I change it to 6am tomorrow?"):
            with self.subTest(offer=offer):
                self.assertIsNotNone(self.go_ahead(request, offer, FRIDAY_EVENING, self.MONDAY_NOON))
        undated = self.go_ahead("Book a table for tomorrow at 7pm", "Booked for 7pm tomorrow. Want me to add it to your calendar?",
                                FRIDAY_EVENING, self.MONDAY_NOON)
        self.assertIsNone(undated)
        taxi = self.go_ahead(request, "Booked! Shall I also order a taxi for 6:30pm tomorrow?", FRIDAY_EVENING, self.MONDAY_NOON)
        self.assertIn("18:30", taxi)

    def test_an_ok_before_a_go_ahead_word_answers_an_offer_without_a_question(self):
        for reply in ("ok go ahead", "okay, do it", "send it", "confirm", "go on then", "alright, yes please"):
            with self.subTest(reply=reply):
                self.assertIsNotNone(self.go_ahead("Book a table for tomorrow at 7pm", "I can book it for you.", FRIDAY_EVENING,
                                                   self.MONDAY_NOON, reply))
        self.assertIsNotNone(self.go_ahead("Email Sam that I'm coming tomorrow at 7pm", "Shall I send it?", FRIDAY_EVENING, self.MONDAY_NOON, "send it"))
        for reply in ("ok", "ok thanks", "okay"):
            with self.subTest(reply=reply):
                self.assertIsNone(self.go_ahead("Book a table for tomorrow at 7pm", "I can book it for you.", FRIDAY_EVENING,
                                                self.MONDAY_NOON, reply))

    def test_an_adverb_before_a_verb_still_makes_it_a_verb(self):
        for request in ("Add the dentist on Friday at 10am to my diary, then just book it",
                        "Add the dentist on Friday at 10am to my diary and also book it",
                        "Add the dentist on Friday at 10am to my diary, also book it",
                        "Add the dentist on Friday at 10am to my diary. Also book it."):
            with self.subTest(request=request):
                self.assertIsNotNone(self.go_ahead(request, "Shall I do that?", london(2026, 12, 2, 9, 0), self.MONDAY_NOON))


class BoundedScans(unittest.TestCase):
    def pasted(self):
        rota = ("today x 1:00 y Monday 9am z " * (PASTED_CHARACTERS // 28 + 1))[:PASTED_CHARACTERS]
        return chat(("user", rota, FRIDAY_EVENING), ("assistant", "Got it. Shall I save it?", FRIDAY_EVENING),
                    ("user", "yes", london(2026, 12, 7, 9, 0)))

    def test_a_pasted_100_kb_rota_is_read_quickly(self):
        timed_chat, now = self.pasted(), london(2026, 12, 7, 9, 0)
        started = time.process_time()
        date_gap.dates_note(timed_chat, now)
        date_gap.stale_go_ahead(timed_chat, now)
        self.assertLess(time.process_time() - started, SCAN_SECONDS * machine_speed.times_slower())

    def test_the_end_of_a_long_message_is_still_read(self):
        long_message = "x " * PASTED_CHARACTERS + "book it for tomorrow at 7pm"
        self.assertEqual([words.words for words in date_gap.dated_in(chat(("user", long_message, FRIDAY_EVENING))[0], LONDON)],
                         ["tomorrow at 7pm"])

    def test_only_the_latest_messages_are_read(self):
        older = [("user", "see you on Monday", FRIDAY_EVENING)]
        filler = [("user", "ok", FRIDAY_EVENING)] * date_gap.MOST_SCANNED_MESSAGES
        now = london(2026, 12, 20, 9, 0)
        self.assertEqual(date_gap.dates_note(chat(*older, *filler), now), "")
        self.assertIn("on Monday", date_gap.dates_note(chat(*older, *filler[1:]), now))


class FakeClockTurns(TurnCase):
    def turn_at(self, now, conversation):
        with unittest.mock.patch.object(date_gap, "now_in", lambda zone: now.astimezone(zone)):
            return self.turn(conversation)

    def spring_booking(self, answered):
        asked = london(2026, 3, 28, 22, 0).timestamp()
        return [timed("user", BOOKING, asked), timed("assistant", BOOKING_OFFER, asked + 5), timed("user", "yes", answered.timestamp())]

    def test_a_yes_on_the_short_day_before_the_time_goes_ahead(self):
        answered = london(2026, 3, 29, 18, 30)
        _, tools, engine = self.turn_at(answered, self.spring_booking(answered))
        self.assertEqual(len(engine.bodies), 1)
        self.assertNotEqual(tools, [date_gap.STALE_TOOL])

    def test_a_yes_on_the_short_day_after_the_time_asks_first(self):
        answered = london(2026, 3, 29, 20, 30)
        reply, tools, engine = self.turn_at(answered, self.spring_booking(answered))
        self.assertEqual((engine.bodies, tools), ([], [date_gap.STALE_TOOL]))
        self.assertIn("Sunday 29 March, 19:00", reply)

    def test_after_midnight_the_model_is_told_tomorrow_is_today(self):
        conversation = [timed("user", "remind me to ring Mum tomorrow", FRIDAY_LATE.timestamp()),
                        timed("assistant", "What time?", FRIDAY_LATE.timestamp()),
                        timed("user", "the evening", SATURDAY_JUST_AFTER_MIDNIGHT.timestamp())]
        _, _, engine = self.turn_at(SATURDAY_JUST_AFTER_MIDNIGHT, conversation)
        self.assertIn("meant Saturday 5 December: today.", user_messages(engine.bodies[0])[-1])


if __name__ == "__main__":
    unittest.main()
