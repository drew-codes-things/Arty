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
import schedules  # noqa: E402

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
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 17, 0)), [])

    def test_it_is_asked_after_and_only_once(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        follow_ups.remember_events("my sister's exam is tomorrow", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 18, 5)),
                         ["How did your history exam go?", "How did your sister's exam go?"])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 5, 9, 0)), [])

    def test_saying_it_twice_keeps_one(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        follow_ups.remember_events("my history exam is on Friday, I'm nervous", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), ["How did your history exam go?"])

    def test_the_scheduler_sends_it_to_updates(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        sent = []
        with unittest.mock.patch.object(notify, "send", side_effect=lambda *args, **kwargs: sent.append((args, kwargs))):
            schedules.send_follow_ups(datetime(2026, 12, 4, 18, 5), config={})
        self.assertEqual(sent, [((follow_ups.FOLLOW_UP_TITLE, "How did your history exam go?"),
                                 {"category": notify.ARTY})])

    def test_a_chat_message_is_noted_for_later(self):
        brain.note_follow_ups({}, "I've got my history exam on Friday")
        self.assertEqual(len(follow_ups._load()), 1)

    def test_noting_can_be_switched_off(self):
        brain.note_follow_ups({"follow_ups": False}, "I've got my history exam on Friday")
        self.assertEqual(follow_ups._load(), [])

    def test_nothing_is_sent_in_the_night_after_downtime(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 5, 2, 0)), [])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 5, 9, 0)), ["How did your history exam go?"])

    def test_a_long_overdue_question_is_dropped(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 10, 12, 0)), [])
        self.assertEqual(follow_ups._load()[0]["asked"], True)

    def test_switched_off_nothing_is_sent_and_nothing_piles_up(self):
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        with unittest.mock.patch.object(notify, "send") as send:
            schedules.send_follow_ups(datetime(2026, 12, 4, 19, 0), config={"follow_ups": False})
            schedules.send_follow_ups(datetime(2026, 12, 4, 20, 0), config={})
        send.assert_not_called()

    def test_a_called_off_event_is_not_asked_about(self):
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my exam on Friday is cancelled", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), [])

    def test_one_event_worded_twice_is_asked_once_with_the_fuller_name(self):
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my maths exam is on Friday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])

    def test_questions_due_together_go_in_one_notice(self):
        follow_ups.remember_events("my exam and my interview are on Friday", NOW)
        follow_ups.remember_events("my exam is on Friday. my interview is on Friday", NOW)
        with unittest.mock.patch.object(notify, "send") as send:
            schedules.send_follow_ups(datetime(2026, 12, 4, 19, 0), config={})
        self.assertEqual(send.call_count, 1)
        self.assertIn("How did your exam go? How did your interview go?", send.call_args.args[1])

    def test_health_events_are_asked_that_evening_without_naming_them(self):
        follow_ups.remember_events("I have a scan on Friday at 8pm", NOW)
        follow_ups.remember_events("my mum's operation is on Thursday", NOW)
        follow_ups.remember_events("I have a dentist appointment on Saturday at 9pm", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 3, 18, 5)), ["How did today go?"])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 21, 5)), ["How did today go?"])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 6, 9, 5)), ["How did yesterday go?"])

    def test_a_health_question_more_than_a_day_late_is_dropped(self):
        follow_ups.remember_events("I have a scan on Friday at 8pm", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 6, 9, 5)), [])

    def test_a_moved_event_takes_its_new_day(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my interview on Friday has been moved to Monday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), [])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 7, 19, 0)), ["How did your interview go?"])

    def test_an_undated_cancel_drops_the_next_matching_event(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my exam is on Friday", NOW)
        follow_ups.remember_events("my interview got cancelled", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), ["How did your exam go?"])

    def test_a_hoped_against_negated_or_long_ago_cancel_keeps_it(self):
        follow_ups.remember_events("my maths exam is on Friday", NOW)
        follow_ups.remember_events("my appointment is on Friday", NOW)
        for text in ("I hope my exam isn't cancelled", "my exam is not cancelled", "if my exam gets cancelled I'll cry",
                     "I cancelled my appointment last month", "my appointment wasn't postponed"):
            follow_ups.remember_events(text, NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)),
                         ["How did your maths exam go?", "How did today go?"])

    def test_news_of_a_cancel_from_earlier_today_or_yesterday_still_cancels(self):
        for text in ("they cancelled my exam yesterday", "my exam was cancelled an hour ago",
                     "my exam on Friday got cancelled yesterday", "my exam on 4 December is cancelled",
                     "my exam on 4 Dec may be cancelled"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                expected = ["How did your maths exam go?"] if "may be" in text else []
                self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), expected)

    def test_may_before_cancel_last_night_and_exams_been_postponed(self):
        cases = (("they may cancel my exam", ["How did your maths exam go?"]),
                 ("they cancelled my exam last night", []),
                 ("my exam's been postponed", []))
        for text, expected in cases:
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), expected)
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
                self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), ["How did your maths exam go?"])
        for text in ("they postponed my exam", "my exam has been moved", "my exam on Friday got pushed back"):
            with self.subTest(text=text):
                follow_ups.STATE_FILE.unlink(missing_ok=True)
                follow_ups.remember_events("my maths exam is on Friday", NOW)
                follow_ups.remember_events(text, NOW)
                self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), [])

    def test_an_undated_postpone_stops_the_question_until_a_new_day_is_given(self):
        follow_ups.remember_events("my interview is on Friday", NOW)
        follow_ups.remember_events("my interview was postponed", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), [])
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 20, 19, 0)), [])
        follow_ups.remember_events("my interview is on Wednesday 9 December", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 9, 19, 0)), ["How did your interview go?"])
        self.assertEqual(len(follow_ups._load()), 1)

    def test_two_exams_on_one_day_stay_apart(self):
        follow_ups.remember_events("my maths exam and my physics exam are on Friday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)),
                         ["How did your maths exam go?", "How did your physics exam go?"])

    def test_a_broken_file_starts_afresh(self):
        self.state.write_text("not json")
        follow_ups.remember_events("I've got my history exam on Friday", NOW)
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), ["How did your history exam go?"])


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
        self.assertEqual(follow_ups.due_follow_ups(datetime(2026, 12, 4, 19, 0)), [])


if __name__ == "__main__":
    unittest.main()
