import json
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-follow-ups-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("FOLLOW_UPS_STATE", "follow-ups.json"), ("STYLE_FILE", "style.json"), ("EXPIRY_STATE", "expiry.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import attachments  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import follow_ups  # noqa: E402
import notify  # noqa: E402
import revision_plan  # noqa: E402
import scheduler  # noqa: E402

NOW = datetime(2026, 12, 2, 18, 0)
TWO_WEEKS_AHEAD = datetime.now() + timedelta(days=14)
COMING_DAY = f"{TWO_WEEKS_AHEAD.day} {TWO_WEEKS_AHEAD:%B}"
SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())
FILE_NOTES = ("(The user attached a document file called notes.pdf, 6 KB, file id f1.)\nWhat's in it: "
              + "The notes cover the causes of the war and the treaties that followed it. " * 90)[:6243]
FILE_WITH_AN_EXAM = ("(The user attached a document file called plan.pdf, 1 KB, file id f2.)\nWhat's in it: "
                     f"A study plan. My chemistry exam is on {COMING_DAY}. The rest is a reading list.")
TYPED_PADDING = "I spent the afternoon tidying the garage and sorting the old boxes. " * 68
READING_CPU_SECONDS = 1.0
OWN_EVENTS = (
    ("I've got my history exam on Friday", "your history exam", datetime(2026, 12, 4, 18, 0)),
    ("I have an interview on Monday at 2pm", "your interview", datetime(2026, 12, 7, 17, 0)),
    ("My driving test is on the 15th, wish me luck", "your driving test", datetime(2026, 12, 15, 18, 0)),
    ("I've got a dentist appointment tomorrow at 9", "your dentist appointment", datetime(2026, 12, 3, 18, 0)),
)
OTHER_PEOPLES_EVENTS = (
    ("my sister's exam is tomorrow", "your sister's exam"),
    ("Tom's interview is on Monday at 10am", "Tom's interview"),
    ("my sister has an exam on Friday", "your sister's exam"),
    ("My brother has his exam on Friday", "your brother's exam"),
    ("my girlfriend has her driving test on Monday", "your girlfriend's driving test"),
    ("my mum's interview is on Friday", "your mum's interview"),
    ("Sarah's exam is on Friday", "Sarah's exam"),
    ("Sarah has an exam on Friday", "Sarah's exam"),
)
TRICKY_OWN_EVENTS = (
    ("Let's revise for my exam on Friday", "your exam"),
    ("It's my driving test tomorrow", "your driving test"),
    ("my last exam is on Friday", "your last exam"),
    ("my friend said my exam is tomorrow", "your exam"),
)
GARBLED_OR_NOT_EVENTS = ("He's got an exam tomorrow", "I have to take my dog to an appointment tomorrow",
                         "I have a test failing since Monday", "I have a scan running tonight",
                         "I've got a race condition in Friday's build",
                         "write unit tests for my interview scheduler by friday", "Do I have an exam on Friday",
                         "if my exam is on Friday I'm doomed", "my interview is in 2 hours, on the 4th floor",
                         "I think my exam is on the 12th or the 14th")
NOT_EVENTS = ("when is my exam on Friday?", "my exam was on Monday", "her exam is on Friday", "today's exam was hard",
              "my exam on Friday got cancelled", "Write my history essay on Friday", "what's the weather tomorrow",
              "I have an exam soon")


GONE = object()
DAMAGED_ENTRIES = (
    {"ask_at": "soon"}, {"ask_at": [1]}, {"ask_at": {}}, {"ask_at": True}, {"ask_at": float("nan")}, {"ask_at": float("inf")},
    {"ask_at": 10 ** 400}, {"ask_at": GONE}, {"about": GONE}, {"about": None}, {"about": 7}, {"about": " "}, {"about": "\ud800"}, {"about": "a" * 999}, {"day": GONE}, {"day": "Friday"},
    {"day": 5}, {"kind": None}, {"kind": GONE}, {"quiet_until": "later"}, {"quiet_until": None}, {"quiet_until": [2]},
    {"quiet_until": float("nan")}, {"quiet_until": 10 ** 400},
)


def questions_at(now):
    question = follow_ups.take_question(now)
    return [question] if question else []


def asked_after(said, answer, now):
    return follow_ups.take_question(now) if follow_ups.is_a_fitting_moment(said, answer) else ""


class UsingAFreshFile(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp(prefix="arty-follow-ups-state-")) / "follow-ups.json"
        patcher = unittest.mock.patch.object(follow_ups, "STATE_FILE", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)


TWO_WORD_DATES = (
    ("my exam is on 3rd March", datetime(2027, 3, 3, 0, 0)),
    ("my exam is on Friday 4 December", datetime(2026, 12, 4, 0, 0)),
    ("my interview is on Monday 7 December at 2pm", datetime(2026, 12, 7, 14, 0)),
    ("my driving test is on the 15th of January", datetime(2027, 1, 15, 0, 0)),
    ("my exam is on May 5th", datetime(2027, 5, 5, 0, 0)),
    ("My history exam is on the 20th of December", datetime(2026, 12, 20, 0, 0)),
    ("On Friday, I have an exam", datetime(2026, 12, 4, 0, 0)),
    ("Tomorrow, I've got my driving test", datetime(2026, 12, 3, 0, 0)),
    ("I've got my driving test, tomorrow at 9", datetime(2026, 12, 3, 9, 0)),
    ("I have an exam on Friday but I'm not ready", datetime(2026, 12, 4, 0, 0)),
)
LEFT_OUT_I = (("Just got an interview on Friday!", "your interview"), ("Got an interview on Friday!", "your interview"), ("Finally got an interview on Monday", "your interview"),
              ("Still have an exam on Friday", "your exam"), ("Now have a scan on Tuesday", "your scan"))
NOT_OWNERS = ("Maths has an exam on Friday", "I have a test to write by Friday")


class EventsWithADateAreNoticed(unittest.TestCase):
    def test_long_repeats_and_runs_of_spaces_are_read_quickly(self):
        for text in ("my exam on 5 may " * 2000 + "cancelled", " " * 10000):
            with self.subTest(size=len(text)):
                started = time.process_time()
                follow_ups.changes_in(text, NOW)
                self.assertLess(time.process_time() - started, READING_CPU_SECONDS)

    def test_dates_written_with_two_words_or_in_their_own_clause_are_read(self):
        for text, at in TWO_WORD_DATES:
            with self.subTest(text=text):
                self.assertEqual([event.at for event in follow_ups.events_in(text, NOW)], [at])

    def test_a_sentence_without_the_i_is_mine_not_a_made_up_name(self):
        for text, about in LEFT_OUT_I:
            with self.subTest(text=text):
                self.assertEqual([(event.about, event.is_mine) for event in follow_ups.events_in(text, NOW)], [(about, True)])

    def test_a_date_that_has_just_passed_is_not_next_years(self):
        for text in ("my exam is on 1 December", "my exam is on Monday 30 November", "my exam is on the 20th of November",
                     "my exam is on 15 November"):
            with self.subTest(text=text):
                self.assertEqual(follow_ups.events_in(text, NOW), [])
        self.assertEqual([event.at for event in follow_ups.events_in("my exam is on 1 December 2027", NOW)],
                         [datetime(2027, 12, 1, 0, 0)])
        self.assertEqual([event.at for event in follow_ups.events_in("my exam is on 30 October", NOW)],
                         [datetime(2027, 10, 30, 0, 0)])

    def test_common_words_are_never_owners(self):
        for text in NOT_OWNERS:
            with self.subTest(text=text):
                self.assertEqual(follow_ups.events_in(text, NOW), [])

    def test_a_plural_owner_takes_a_plain_apostrophe(self):
        self.assertEqual([event.about for event in follow_ups.events_in("my kids have a concert on Friday", NOW)],
                         ["your kids' concert"])

    def test_my_mums_got_an_interview_is_hers(self):
        self.assertEqual([(event.about, event.is_mine) for event in follow_ups.events_in("my mum's got an interview tomorrow", NOW)],
                         [("your mum's interview", False)])

    def test_my_own_events_are_mine(self):
        for text, about, _ in OWN_EVENTS:
            with self.subTest(text=text):
                events = follow_ups.events_in(text, NOW)
                self.assertEqual([(event.about, event.is_mine) for event in events], [(about, True)])

    def test_someone_elses_event_stays_theirs(self):
        for text, about in OTHER_PEOPLES_EVENTS:
            with self.subTest(text=text):
                events = follow_ups.events_in(text, NOW)
                self.assertEqual([(event.about, event.is_mine) for event in events], [(about, False)])
                self.assertNotIn("your exam", about)

    def test_a_relative_who_has_an_event_owns_it(self):
        for text, about in OTHER_PEOPLES_EVENTS[2:]:
            with self.subTest(text=text):
                events = follow_ups.events_in(text, NOW)
                self.assertEqual([(event.about, event.is_mine) for event in events], [(about, False)])

    def test_tricky_wordings_of_my_own_events_read_cleanly(self):
        for text, about in TRICKY_OWN_EVENTS:
            with self.subTest(text=text):
                self.assertEqual([(event.about, event.is_mine) for event in follow_ups.events_in(text, NOW)], [(about, True)])

    def test_garbled_developer_and_unsure_wordings_are_not_events(self):
        for text in GARBLED_OR_NOT_EVENTS:
            with self.subTest(text=text):
                self.assertEqual(follow_ups.events_in(text, NOW), [])

    def test_the_day_comes_from_the_events_own_clause(self):
        event = follow_ups.events_in("my exam is on Friday, I finish work at 5", NOW)[0]
        self.assertEqual((event.at, event.all_day), (datetime(2026, 12, 4, 0, 0), True))

    def test_questions_past_cancelled_unclear_and_undated_are_not(self):
        for text in NOT_EVENTS:
            with self.subTest(text=text):
                self.assertEqual(follow_ups.events_in(text, NOW), [])

    def test_the_question_comes_at_the_right_time_after(self):
        for text, _, asked_at in OWN_EVENTS:
            with self.subTest(text=text):
                self.assertEqual(follow_ups.ask_time(follow_ups.events_in(text, NOW)[0], NOW), asked_at)

    def test_never_in_the_night(self):
        event = follow_ups.events_in("I've got a gig tomorrow at 8pm", NOW)[0]
        self.assertEqual(follow_ups.ask_time(event, NOW), datetime(2026, 12, 4, 9, 0))


class FollowUpsAreAskedOnce(UsingAFreshFile):
    def test_nothing_is_due_before_its_time(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 17, 0)), [])

    def test_it_is_asked_after_and_only_once(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        follow_ups.remember_events("my sister's exam is tomorrow", NOW)
        for question in (["How did your history exam go?"], ["How did your sister's exam go?"], [], []):
            self.assertEqual(questions_at(datetime(2026, 12, 4, 18, 5)), question)
        self.assertEqual(questions_at(datetime(2026, 12, 5, 9, 0)), [])

    def test_two_things_said_about_one_event_get_one_question(self):
        for first, second in (("I've got a dentist appointment on Friday", "I'll ring the dentist on Friday"),
                              ("my exam is on Friday", "my big history exam is on Friday"),
                              ("I'll visit the college on Friday", "my college interview is on Friday")):
            for said in ((first, second), (second, first)):
                with self.subTest(said=said):
                    follow_ups.STATE_FILE.unlink(missing_ok=True)
                    for text in said:
                        follow_ups.remember_events(text, NOW)
                    self.assertEqual([len(questions_at(FRIDAY_EVENING)) for _ in range(3)], [1, 0, 0])
                    follow_ups.remember_events(second, datetime(2026, 12, 4, 20, 30))
                    self.assertEqual(questions_at(SATURDAY), [])

    def test_there_is_one_try_a_day_and_only_with_something_to_ask(self):
        self.assertFalse(follow_ups.begin_todays_try(FRIDAY_EVENING))
        self.assertFalse(self.state.exists())
        follow_ups.remember_events("my exam is on Friday", NOW)
        self.assertFalse(follow_ups.begin_todays_try(NOW))
        for number in range(follow_ups.MAX_KEPT + 5):
            follow_ups.remember_events(f"Name{chr(97 + number % 26) * (number // 26 + 1)}'s exam is on Friday", NOW)
        self.assertEqual([follow_ups.begin_todays_try(FRIDAY_EVENING) for _ in range(3)], [True, False, False])
        self.assertTrue(follow_ups.begin_todays_try(SATURDAY))
        self.assertEqual(len([item for item in follow_ups._load() if follow_ups.TRIED_ON in item]), 1)

    def test_a_word_for_how_it_feels_does_not_make_it_another_event(self):
        first_asked = datetime(2026, 12, 4, 19, 0)
        for first, second, question in (("my history exam is on Friday", "my big exam is on Friday", "How did your history exam go?"),
                                        ("my big exam is on Friday", "my history exam is on Friday", "How did your big exam go?")):
            for asks_between in (True, False):
                with self.subTest(first=first, asks_between=asks_between):
                    follow_ups.STATE_FILE.unlink(missing_ok=True)
                    follow_ups.remember_events(first, NOW)
                    asked = [follow_ups.take_question(first_asked)] if asks_between else []
                    follow_ups.remember_events(second, NOW)
                    asked += [follow_ups.take_question(first_asked + timedelta(days=day)) for day in range(3)]
                    self.assertEqual([text for text in asked if text], [question])

    def test_two_exams_on_one_day_are_still_two(self):
        for text in ("my big history exam is on Friday", "my big maths exam is on Friday"):
            follow_ups.remember_events(text, NOW)
        asked = [follow_ups.take_question(datetime(2026, 12, 4, 19, 0) + timedelta(hours=hour)) for hour in range(3)]
        self.assertEqual(asked, ["How did your big history exam go?", "How did your big maths exam go?", ""])

    def test_saying_it_twice_keeps_one(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        follow_ups.remember_events("my history exam is on Friday, I'm nervous", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your history exam go?"])

    def test_the_scheduler_leaves_it_for_a_reply(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        with unittest.mock.patch.object(notify, "send") as send, \
                unittest.mock.patch.object(scheduler, "guarded", side_effect=lambda job, action: action() if "follow" in job else None), \
                unittest.mock.patch.object(scheduler, "due_schedules_now", return_value=[]):
            scheduler.scheduler_tick(datetime(2026, 12, 4, 18, 5))
        send.assert_not_called()
        self.assertEqual(asked_after("what's for tea?", "Pasta.", datetime(2026, 12, 4, 18, 5)),
                         "How did your history exam go?")

    def test_a_chat_message_is_noted_for_later(self):
        brain.note_follow_ups({}, "I've got my history exam on Friday")
        self.assertEqual(follow_ups._load(), [])
        brain.note_follow_ups({}, "I've got my history exam on Friday", NOW, may_add=True)
        self.assertEqual(len(follow_ups._load()), 1)

    def test_noting_can_be_switched_off(self):
        brain.note_follow_ups({"follow_ups": False}, "I've got my history exam on Friday", NOW, may_add=True)
        self.assertEqual(follow_ups._load(), [])

    def test_nothing_is_sent_in_the_night_after_downtime(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 5, 2, 0)), [])
        self.assertEqual(questions_at(datetime(2026, 12, 5, 9, 0)), ["How did your history exam go?"])

    def test_a_long_overdue_question_is_dropped(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 10, 12, 0)), [])

    def test_news_is_never_about_something_long_over(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        follow_ups.remember_events("my interview is on 16 December", datetime(2026, 12, 10, 12, 0))
        follow_ups.remember_events("it got cancelled", datetime(2026, 12, 10, 13, 0))
        self.assertEqual(questions_at(datetime(2026, 12, 16, 20, 0)), [])

    def test_a_question_waits_three_days_and_no_longer(self):
        for late, expected in ((timedelta(days=3), ["How did your history exam go?"]), (timedelta(days=3, minutes=1), [])):
            with self.subTest(late=late):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("I've got my history exam on Friday", NOW)
                self.assertEqual(questions_at(datetime(2026, 12, 4, 18, 0) + late), expected)

    def test_what_came_due_in_the_quiet_week_is_dropped_and_not_saved_up(self):
        follow_ups.remember_events("my interview is on 9 December", NOW)
        follow_ups.keep_quiet_for_days(datetime(2026, 12, 3, 12, 0))
        for hours in range(0, 96, 6):
            self.assertEqual(questions_at(datetime(2026, 12, 10, 12, 5) + timedelta(hours=hours)), [])

    def test_a_save_that_fails_leaves_the_old_file(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        before = self.state.read_bytes()
        with unittest.mock.patch.object(Path, "replace", side_effect=OSError("full")), self.assertRaises(OSError):
            follow_ups.remember_events("my interview is on Friday", NOW)
        self.assertEqual(self.state.read_bytes(), before)

    def test_switched_off_nothing_is_asked(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        for config, question in (({"follow_ups": False}, ""), ({}, "How did your history exam go?")):
            care = brain.CareCheck(config, "hi there", [], [])
            with self.subTest(config=config), unittest.mock.patch.object(follow_ups, "begin_todays_try", return_value=True), \
                    unittest.mock.patch.object(follow_ups, "take_question", return_value="How did your history exam go?"), \
                    unittest.mock.patch.object(brain.bad_time, "is_ruled_out", return_value=True):
                self.assertEqual(brain.check_in_question(care, "Hello.", unittest.mock.Mock()), question)

    def test_a_called_off_event_is_not_asked_about(self):
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my exam on Friday is cancelled", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), [])

    def test_one_event_worded_twice_is_asked_once_with_the_fuller_name(self):
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my maths exam is on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])

    def test_questions_due_together_are_asked_one_reply_at_a_time(self):
        follow_ups.remember_events("my exam and my interview are on Friday", NOW)
        follow_ups.remember_events("my exam is on Friday. my interview is on Friday", NOW)
        asked = [asked_after("what's for tea?", "Pasta.", datetime(2026, 12, 4, 19, minute)) for minute in range(3)]
        self.assertEqual(asked, ["How did your exam go?", "How did your interview go?", ""])

    def test_health_events_are_asked_that_evening_without_naming_them(self):
        follow_ups.remember_events("I have a scan on Friday at 8pm", NOW)
        follow_ups.remember_events("my mum's operation is on Thursday", NOW)
        follow_ups.remember_events("I have a dentist appointment on Saturday at 9pm", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 3, 18, 5)), ["How did today go?"])
        self.assertEqual(questions_at(datetime(2026, 12, 4, 21, 5)), ["How did today go?"])
        self.assertEqual(questions_at(datetime(2026, 12, 6, 9, 5)), ["How did yesterday go?"])

    def test_a_health_question_more_than_a_day_late_is_dropped(self):
        follow_ups.remember_events("I have a scan on Friday at 8pm", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 6, 9, 5)), [])

    def test_a_moved_event_takes_its_new_day(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my interview on Friday has been moved to Monday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), [])
        self.assertEqual(questions_at(datetime(2026, 12, 7, 19, 0)), ["How did your interview go?"])

    def test_an_undated_cancel_drops_the_next_matching_event(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my interview got cancelled", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your exam go?"])

    def test_a_hoped_against_negated_or_long_ago_cancel_keeps_it(self):
        follow_ups.remember_events("my maths exam is on Friday", NOW)
        follow_ups.remember_events("my appointment is on Friday", NOW)
        for text in ("I hope my exam isn't cancelled", "my exam is not cancelled", "if my exam gets cancelled I'll cry",
                     "I cancelled my appointment last month", "my appointment wasn't postponed"):
            follow_ups.remember_events(text, NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])
        self.assertEqual(questions_at(datetime(2026, 12, 5, 9, 0)), ["How did yesterday go?"])

    def test_news_of_a_cancel_from_earlier_today_or_yesterday_still_cancels(self):
        for text in ("they cancelled my exam yesterday", "my exam was cancelled an hour ago",
                     "my exam on Friday got cancelled yesterday", "my exam on 4 December is cancelled",
                     "my exam on 4 Dec may be cancelled"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                expected = ["How did your maths exam go?"] if "may be" in text else []
                self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), expected)

    def test_may_before_cancel_last_night_and_exams_been_postponed(self):
        cases = (("they may cancel my exam", ["How did your maths exam go?"]),
                 ("they cancelled my exam last night", []),
                 ("my exam's been postponed", []))
        for text, expected in cases:
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), expected)
        self.assertEqual([item["day"] for item in follow_ups._load()], [follow_ups.UNKNOWN_DAY])

    def test_may_after_a_word_ending_in_st_nd_rd_or_th_is_still_a_hedge(self):
        for pending, text in (("my driving test is on Friday", "my driving test may be cancelled"),
                              ("my exam is on Friday", "my exam next month may be cancelled"),
                              ("my exam is on Friday", "my exam this weekend may be cancelled")):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events(pending, NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(len(follow_ups._load()), 1)

    def test_the_month_may_is_not_the_hedge_may(self):
        for text in ("my exam on 5 May is cancelled", "my exam on 5 May cancelled", "my exam on 5 May cancelled!",
                     "my exam in May cancelled", "my exam on 5 May not happening"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on 5 May", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(follow_ups._load(), [])
        follow_ups.STATE_FILE.unlink(missing_ok=True)
        follow_ups.remember_events("my maths exam is on 5 May", NOW)
        follow_ups.remember_events("they may cancel my exam", NOW)
        self.assertEqual(len(follow_ups._load()), 1)

    def test_moving_something_else_is_not_a_move_of_the_event(self):
        for text in ("I moved my car before my exam", "I moved house and my exam is on Friday"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])
        for text in ("they postponed my exam", "my exam has been moved", "my exam on Friday got pushed back"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), [])

    def test_an_undated_postpone_stops_the_question_until_a_new_day_is_given(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my interview was postponed", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), [])
        self.assertEqual(questions_at(datetime(2026, 12, 20, 19, 0)), [])
        follow_ups.remember_events("my interview is on Wednesday 9 December", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 9, 19, 0)), ["How did your interview go?"])
        self.assertEqual(len(follow_ups._load()), 1)

    def test_two_exams_on_one_day_stay_apart(self):
        follow_ups.remember_events("my maths exam and my physics exam are on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your physics exam go?"])

    def test_a_broken_file_starts_afresh(self):
        self.state.write_text("not json")
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), ["How did your history exam go?"])


    def test_a_damaged_entry_is_dropped_and_logged_without_its_words(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        good = follow_ups._load()[0]
        for damaged in DAMAGED_ENTRIES:
            row = {**good, "about": "your secret interview", **damaged}
            row = {key: value for key, value in row.items() if value is not GONE}
            with self.subTest(damaged=damaged):
                self.state.write_text(json.dumps([row, good]))
                with self.assertLogs("brain", "WARNING") as logged:
                    follow_ups.remember_events("my exam is on 10 December", NOW)
                self.assertNotIn("secret", "".join(logged.output))
                self.assertEqual(asked_after("what's for tea?", "Pasta.", FRIDAY_EVENING), "How did your history exam go?")
                self.assertEqual(follow_ups.stop_asking_reply("stop asking me about cookies"), None)
                self.assertEqual(len(follow_ups._load()), 2)

    def test_a_damaged_file_never_breaks_an_answer(self):
        for damaged in (b"\xff\xfe", b"[" * 100_000, b"{}", b"null", b'[1, "a", null, []]', b'[{"quiet_until": 1e999}]', b'[{"tried_on": 5}]', b"[NaN]"):
            with self.subTest(damaged=damaged[:20]):
                self.state.write_bytes(damaged)
                self.assertEqual(asked_after("what's for tea?", "Pasta.", FRIDAY_EVENING), "")
                follow_ups.remember_events("I've got my history exam on Friday", NOW)
                self.assertEqual(asked_after("what's for tea?", "Pasta.", FRIDAY_EVENING), "How did your history exam go?")


SATURDAY = datetime(2026, 12, 5, 9, 0)
FRIDAY_EVENING = datetime(2026, 12, 4, 20, 0)
TOLD_HOW_IT_WENT = ("my interview went well", "the interview was awful", "It went really well", "I got the job!", "the interview's done",
                    "yeah I passed")
CALLED_OFF_LOOSELY = ("the interview is cancelled", "the interview's off", "I'm not going to the interview")
NOT_TOLD = ("her interview went well", "how did my interview go?", "my exam went well", "my sister's interview went well",
            "I hope the interview isn't cancelled")
OFF_WITHOUT_A_NAME = (
    "it got cancelled", "it's been cancelled", "it was cancelled", "they cancelled it", "they cancelled", "it got called off", "it's off",
    "it's not happening", "it isn't happening any more", "it didn't happen", "it never happened", "it's been postponed", "they postponed it",
    "it got pushed back", "they moved it", "it was rescheduled", "I didn't go", "I never went", "I couldn't go", "I couldn't make it",
    "I'm not going", "I'm not going any more", "I pulled out", "I dropped out", "I backed out", "they said no", "they turned me down",
    "I got rejected", "I didn't get it", "they went with someone else", "I quit too", "I quit", "I gave up on it", "I missed it",
    "I had to skip it", "sadly it got cancelled", "yeah no, it got cancelled in the end", "turns out they cancelled it", "that's cancelled",
)
STILL_ON = ("it isn't cancelled", "it hasn't been cancelled", "I hope it isn't cancelled", "what if it gets cancelled?", "is it cancelled?",
            "it might get cancelled", "my sister's got cancelled", "my train got cancelled", "I cancelled my gym", "they said no to my cat",
            "it got cancelled last month", "I didn't go to the gym", "I missed the bus", "I quit smoking", "the film got postponed", "I'm not going to cook")
PLAN_DEALT_WITH = ("I rang the dentist", "already rang the dentist", "the dentist is sorted", "I'm not ringing the dentist any more")
STOPS_EVERYTHING = ("stop asking", "Stop asking me.", "please stop asking me about that", "stop asking me how it went", "don't ask me again")
UNFITTING_REPLIES = (("what's for tea?", "Do you like pasta?"), ("write a loop", "```python\nfor x in y: pass\n```"),
                     ("list them", '{"a": 1}'), ("write an essay", "Long words. " * 100), ("I'm so tired", "Rest up."),
                     ("I can't go on", "I'm here."), ("hi", " "))


class FollowUpsAreDroppedWhenTheOwnerDealtWithThem(UsingAFreshFile):
    def after(self, first, then, at=FRIDAY_EVENING, asked_at=SATURDAY):
        follow_ups.STATE_FILE.unlink(missing_ok=True)
        follow_ups.remember_events(first, NOW)
        follow_ups.remember_events(then, at)
        return questions_at(asked_at)

    def test_telling_how_it_went_drops_the_question(self):
        for text in TOLD_HOW_IT_WENT:
            with self.subTest(text=text):
                self.assertEqual(self.after("interview on Friday", text), [])

    def test_a_loose_cancel_drops_the_question(self):
        for text in CALLED_OFF_LOOSELY:
            with self.subTest(text=text):
                self.assertEqual(self.after("interview on Friday", text, at=NOW), [])

    def test_news_that_it_is_off_without_naming_it_drops_the_question(self):
        for text in OFF_WITHOUT_A_NAME:
            for at in (NOW, FRIDAY_EVENING):
                with self.subTest(text=text, at=at):
                    self.assertEqual(self.after("interview on Friday", text, at=at), [])

    def test_news_about_something_else_keeps_the_question(self):
        for text in STILL_ON:
            with self.subTest(text=text):
                self.assertEqual(self.after("interview on Friday", text, at=NOW), ["How did your interview go?"])

    def test_it_means_what_has_come_or_else_what_comes_next(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my exam is on 10 December", NOW)
        follow_ups.remember_events("it got cancelled", NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 10, 20, 0)), ["How did your exam go?"])

    def test_the_reply_to_the_news_itself_does_not_ask(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        brain.note_follow_ups({}, "they postponed it", NOW)
        self.assertEqual(asked_after("what's for tea?", "Pasta.", SATURDAY), "")

    def test_other_news_does_not(self):
        for text in NOT_TOLD:
            with self.subTest(text=text):
                self.assertEqual(self.after("interview on Friday", text), ["How did your interview go?"])

    def test_a_plan_already_dealt_with_is_not_asked_about(self):
        for text in PLAN_DEALT_WITH:
            with self.subTest(text=text):
                self.assertEqual(self.after("I'll ring the dentist on Friday", text, at=NOW), [])

    def test_a_plan_put_off_moves_and_is_asked_about_once(self):
        self.assertEqual(self.after("I'll ring the dentist tomorrow", "I'll ring the dentist tomorrow", at=datetime(2026, 12, 3, 12, 0),
                                    asked_at=datetime(2026, 12, 3, 21, 0)), [])
        self.assertEqual(questions_at(FRIDAY_EVENING), ["Did you manage to ring the dentist?"])
        self.assertEqual(questions_at(SATURDAY), [])

    def test_mentioning_it_again_after_the_question_does_not_ask_twice(self):
        follow_ups.remember_events("interview on Friday", NOW)
        self.assertEqual(questions_at(FRIDAY_EVENING), ["How did your interview go?"])
        follow_ups.remember_events("my interview is today, still buzzing", FRIDAY_EVENING)
        self.assertEqual(questions_at(SATURDAY), [])

    def test_an_evening_event_is_not_asked_about_before_it_starts(self):
        follow_ups.remember_events("I've got a gig on Friday night", NOW)
        self.assertEqual(questions_at(FRIDAY_EVENING), [])
        self.assertEqual(questions_at(SATURDAY), ["How did your gig go?"])

    def test_stop_asking_drops_what_was_waiting(self):
        for text in STOPS_EVERYTHING:
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("interview on Friday", NOW)
                self.assertEqual(follow_ups.stop_asking_reply(text), follow_ups.WONT_ASK)
                follow_ups.remember_events("interview on Friday", NOW)
                self.assertEqual(questions_at(SATURDAY), [])

    def test_stop_asking_about_one_thing_leaves_the_others(self):
        follow_ups.remember_events("interview on Friday", NOW)
        follow_ups.remember_events("I'll ring the dentist on Friday", NOW)
        self.assertEqual(follow_ups.stop_asking_reply("stop asking about the interview"), follow_ups.WONT_ASK)
        self.assertEqual(questions_at(SATURDAY), ["Did you manage to ring the dentist?"])

    def test_stop_asking_about_something_else_is_left_to_the_model(self):
        self.assertIsNone(follow_ups.stop_asking_reply("stop asking"))
        follow_ups.remember_events("interview on Friday", NOW)
        self.assertIsNone(follow_ups.stop_asking_reply("stop asking me about cookies"))
        self.assertEqual(questions_at(SATURDAY), ["How did your interview go?"])

    def test_it_waits_for_a_fitting_reply(self):
        follow_ups.remember_events("interview on Friday", NOW)
        for text, answer in UNFITTING_REPLIES:
            with self.subTest(text=text):
                self.assertEqual(asked_after(text, answer, SATURDAY), "")
        self.assertEqual(asked_after("what's for tea?", "Pasta.", SATURDAY), "How did your interview go?")

    def test_a_hard_time_puts_every_question_away_for_days(self):
        follow_ups.remember_events("interview on Friday", NOW)
        follow_ups.remember_events("I'll ring the dentist on 9 December", NOW)
        follow_ups.remember_events("my exam is on 10 December", NOW)
        follow_ups.keep_quiet_for_days(datetime(2026, 12, 3, 12, 0))
        for day in (4, 5, 8, 9):
            self.assertEqual(questions_at(datetime(2026, 12, day, 20, 0)), [])
        self.assertEqual(questions_at(datetime(2026, 12, 10, 20, 0)), ["How did your exam go?"])
        self.assertEqual(questions_at(datetime(2026, 12, 11, 20, 0)), [])

    def test_many_new_events_do_not_end_the_quiet_week(self):
        follow_ups.remember_events("interview on Friday", NOW)
        follow_ups.keep_quiet_for_days(NOW)
        for number in range(follow_ups.MAX_KEPT + 5):
            follow_ups.remember_events(f"Name{chr(97 + number % 26) * (number // 26 + 1)}'s exam is on Friday", NOW)
        items = follow_ups._load()
        self.assertEqual(len([item for item in items if follow_ups.QUIET_UNTIL not in item]), follow_ups.MAX_KEPT)
        self.assertEqual(questions_at(SATURDAY), [])

    def test_a_quoted_stop_is_not_mine(self):
        follow_ups.remember_events("interview on Friday", NOW)
        self.assertIsNone(follow_ups.stop_asking_reply("> stop asking me"))
        self.assertEqual(questions_at(SATURDAY), ["How did your interview go?"])

    def test_long_messages_are_read_quickly(self):
        for number in range(follow_ups.MAX_KEPT):
            follow_ups.remember_events(f"Name{chr(97 + number % 26) * (number // 26 + 1)}'s exam is tomorrow", NOW)
        for text in ("my exam " * 2000, "'a " * 4000, "Aa\n" * 4000, "I'll ring " + "a " * 140, "he just " * 2000):
            with self.subTest(text=text[:10]):
                started = time.process_time()
                follow_ups.remember_events(text, datetime(2026, 12, 3, 19, 0))
                self.assertLess(time.process_time() - started, READING_CPU_SECONDS)


class OnlyTheTypedWordsAreRead(UsingAFreshFile):
    def setUp(self):
        super().setUp()
        offers = Path(tempfile.mkdtemp(prefix="arty-follow-ups-offers-")) / "revision-offers.json"
        patcher = unittest.mock.patch.object(revision_plan, "OFFERS_FILE", offers)
        patcher.start()
        self.addCleanup(patcher.stop)

    def chat_with_a_file(self, typed: str, file_text: str):
        sent = {"role": "user", "content": [{"type": "text", "text": typed}, {"type": "file", "file_id": "f1"}]}
        expanded = {"role": "user", "content": f"{file_text}\n\n{typed}"}
        patches = [unittest.mock.patch.object(connections, "load_config", return_value={**SHIPPED, "model": "qwen3:14b"}),
                   unittest.mock.patch.object(connections.hub, "refresh"),
                   unittest.mock.patch.object(brain.bad_time, "is_ruled_out", return_value=True),
                   unittest.mock.patch.object(brain, "after_the_answer", side_effect=lambda work, *args: work(*args)),
                   unittest.mock.patch.object(brain, "run_agent", return_value={"status": "done", "answer": "Good luck!",
                                                                               "tools_used": [], "raw": {}}),
                   unittest.mock.patch.object(brain, "look_up_first", return_value=([], "", None)),
                   unittest.mock.patch.object(brain, "convert_attachment", return_value=None),
                   unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *_: answer),
                   unittest.mock.patch.object(brain, "expand_attachments", return_value=([expanded], True)),
                   unittest.mock.patch.object(brain, "archive_turn"),
                   unittest.mock.patch.object(brain, "extract_memories"),
                   unittest.mock.patch.object(brain, "chat_model", return_value="qwen3:14b"),
                   unittest.mock.patch.object(brain, "use_requested_model")]
        for patch in patches:
            patch.start()
        try:
            with attachments.describing_for_the_turn():
                brain.arty_turn([sent])
        finally:
            for patch in reversed(patches):
                patch.stop()

    def test_an_exam_typed_after_a_long_file_is_noted_and_offered(self):
        self.chat_with_a_file(f"My history exam is on {COMING_DAY}.", FILE_NOTES)
        self.assertEqual([item["detail"] for item in follow_ups._load()], ["history"])
        self.assertEqual(len(revision_plan._offers()), 1)

    def test_a_cancel_typed_after_a_file_is_read(self):
        follow_ups.remember_events(f"My history exam is on {COMING_DAY}.", datetime.now())
        self.assertEqual(len(follow_ups._load()), 1)
        self.chat_with_a_file("my history exam is cancelled", FILE_NOTES)
        self.assertEqual(follow_ups._load(), [])

    def test_the_files_own_sentences_are_not_my_events(self):
        self.chat_with_a_file("summarise these notes for me", FILE_WITH_AN_EXAM)
        self.assertEqual(follow_ups._load(), [])
        self.assertEqual(revision_plan._offers(), [])

    def test_a_cancel_at_the_end_of_a_long_typed_message_is_read(self):
        follow_ups.remember_events("my history exam is on Friday", NOW)
        long_message = TYPED_PADDING + "Anyway, my history exam is cancelled."
        self.assertGreater(len(long_message), follow_ups.MOST_CHARS_READ)
        follow_ups.remember_events(long_message, NOW)
        self.assertEqual(questions_at(datetime(2026, 12, 4, 19, 0)), [])


if __name__ == "__main__":
    unittest.main()
