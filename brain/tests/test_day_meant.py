import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_resumed_dates import TurnCase, timed  # noqa: E402

import date_gap  # noqa: E402
import day_meant  # noqa: E402
from date_gap import TimedMessage  # noqa: E402

LONDON = ZoneInfo("Europe/London")
SYDNEY = ZoneInfo("Australia/Sydney")
NEW_YORK = ZoneInfo("America/New_York")
TUESDAY_MORNING = datetime(2026, 12, 8, 10, 0, tzinfo=LONDON)
SATURDAY_NOON = datetime(2026, 12, 12, 12, 0, tzinfo=LONDON)
WHICH_DAY = "which day did that mean?"


def said(role, text, sent):
    return TimedMessage(role, text, None if sent is None else sent.timestamp())


def asked_about(text, sent, question=WHICH_DAY, now=SATURDAY_NOON, role="user"):
    chat = [said(role, text, sent), said("assistant" if role == "user" else "user", "OK.", sent + timedelta(seconds=5)),
            said("user", question, now)]
    return day_meant.answer(chat, now)


class TheElevenDecemberCase(unittest.TestCase):
    def test_tomorrow_said_on_tuesday_8_december_asked_about_on_saturday_12_is_wednesday_9(self):
        reply = asked_about("Remind me tomorrow to call the bank", TUESDAY_MORNING)
        self.assertEqual(reply, "\"tomorrow\" in your message on Tue 8 Dec meant Wednesday 9 December: "
                                "that was 3 days ago, earlier this week.")

    def test_the_answer_is_not_the_day_after_the_question(self):
        reply = asked_about("Remind me tomorrow to call the bank", TUESDAY_MORNING)
        self.assertNotIn("13 December", reply)
        self.assertNotIn("12 December", reply)


class AskedDifferently(unittest.TestCase):
    def test_was_that_before_today(self):
        reply = asked_about("Let's do it tomorrow", TUESDAY_MORNING, "was that before today?")
        self.assertTrue(reply.startswith("Yes. \"tomorrow\""))
        self.assertIn("Wednesday 9 December", reply)

    def test_a_day_still_ahead_is_not_before_today(self):
        reply = asked_about("Let's do it next Tuesday", TUESDAY_MORNING, "was that before today?")
        self.assertTrue(reply.startswith("No. "))
        self.assertIn("Tuesday 15 December: that's in 3 days, next week.", reply)

    def test_how_long_ago_was_that(self):
        reply = asked_about("The parcel comes tomorrow", TUESDAY_MORNING, "how long ago was that?")
        self.assertIn("that was 3 days ago", reply)

    def test_is_that_this_week(self):
        self.assertTrue(asked_about("The parcel comes tomorrow", TUESDAY_MORNING, "is that this week?").startswith("Yes. "))
        monday_after = datetime(2026, 12, 14, 9, 0, tzinfo=LONDON)
        reply = asked_about("The parcel comes tomorrow", TUESDAY_MORNING, "is that this week?", now=monday_after)
        self.assertTrue(reply.startswith("No. "))
        self.assertIn("that was 5 days ago, last week.", reply)

    def test_what_date_was_a_phrase_in_my_last_message(self):
        reply = asked_about("I'm seeing the dentist next Tuesday", TUESDAY_MORNING,
                            "what date was next Tuesday in my last message?")
        self.assertIn("\"next Tuesday\" in your message on Tue 8 Dec meant Tuesday 15 December", reply)

    def test_what_date_did_you_mean_reads_artys_message(self):
        chat = [said("user", "When's the delivery?", TUESDAY_MORNING),
                said("assistant", "It should come on Thursday.", TUESDAY_MORNING + timedelta(seconds=5)),
                said("user", "Thanks, and see you tomorrow", TUESDAY_MORNING + timedelta(minutes=1)),
                said("user", "what date did you mean?", SATURDAY_NOON)]
        self.assertIn("\"on Thursday\" in my message on Tue 8 Dec meant Thursday 10 December", day_meant.answer(chat, SATURDAY_NOON))

    def test_a_clock_time_with_the_day_is_named(self):
        reply = asked_about("Book a table for tomorrow at 7pm", TUESDAY_MORNING)
        self.assertIn("meant Wednesday 9 December, 19:00:", reply)


class MidnightAndTimeZones(unittest.TestCase):
    def test_just_before_midnight_tomorrow_is_the_next_day(self):
        reply = asked_about("Call me tomorrow", datetime(2026, 12, 8, 23, 58, tzinfo=LONDON))
        self.assertIn("meant Wednesday 9 December", reply)

    def test_after_dawn_tomorrow_is_the_day_after(self):
        reply = asked_about("Call me tomorrow", datetime(2026, 12, 9, 5, 10, tzinfo=LONDON))
        self.assertIn("meant Thursday 10 December", reply)

    def test_tomorrow_in_the_small_hours_asks_which_day(self):
        reply = asked_about("Call me tomorrow", datetime(2026, 12, 9, 0, 30, tzinfo=LONDON))
        self.assertEqual(reply, "Your message at 00:30 on Wed 9 Dec said \"tomorrow\". Did that mean Wednesday 9 December "
                                "(once that night was over) or Thursday 10 December?")

    def test_the_same_moment_reads_by_the_users_time_zone(self):
        moment = datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)
        for zone, meant in ((LONDON, "Wednesday 9 December"), (NEW_YORK, "Wednesday 9 December"), (SYDNEY, "Thursday 10 December")):
            with self.subTest(zone=str(zone)):
                now = SATURDAY_NOON.astimezone(zone)
                chat = [said("user", "Call me tomorrow at 9am", moment), said("user", WHICH_DAY, now)]
                self.assertIn(f"meant {meant}", day_meant.answer(chat, now))

    def test_a_clock_change_in_between_still_counts_whole_days(self):
        before_fall_back = datetime(2026, 10, 24, 23, 30, tzinfo=LONDON)
        after_fall_back = datetime(2026, 10, 26, 0, 30, tzinfo=LONDON)
        reply = asked_about("Ring Gran tomorrow", before_fall_back, now=after_fall_back)
        self.assertIn("meant Sunday 25 October: that was yesterday", reply)
        before_spring_forward = datetime(2026, 3, 28, 23, 30, tzinfo=LONDON)
        reply = asked_about("Ring Gran in 2 days", before_spring_forward, now=datetime(2026, 3, 31, 9, 0, tzinfo=LONDON))
        self.assertIn("meant Monday 30 March: that was yesterday", reply)


class WhichFriday(unittest.TestCase):
    def test_last_friday_is_the_one_before_the_message(self):
        self.assertIn("\"last Friday\" in your message on Tue 8 Dec meant Friday 4 December",
                      asked_about("I paid it last Friday", TUESDAY_MORNING))

    def test_friday_is_the_coming_one(self):
        self.assertIn("\"Friday\" in your message on Tue 8 Dec meant Friday 11 December",
                      asked_about("The plumber comes Friday", TUESDAY_MORNING))

    def test_last_friday_said_on_a_friday_is_a_week_back(self):
        self.assertIn("meant Friday 4 December", asked_about("I paid it last Friday", datetime(2026, 12, 11, 9, tzinfo=LONDON)))

    def test_yesterday_and_the_day_after_tomorrow(self):
        self.assertIn("meant Monday 7 December", asked_about("I sent it yesterday", TUESDAY_MORNING))
        self.assertIn("meant Thursday 10 December", asked_about("It lands the day after tomorrow", TUESDAY_MORNING))

    def test_a_weekday_with_its_written_date_is_one_day(self):
        reply = asked_about("Fine, see you then.", TUESDAY_MORNING, role="assistant")
        self.assertIsNone(reply)
        chat = [said("user", "When is it?", TUESDAY_MORNING),
                said("assistant", "It's on Wednesday 16 December.", TUESDAY_MORNING + timedelta(seconds=5)),
                said("user", WHICH_DAY, SATURDAY_NOON)]
        self.assertIn("meant Wednesday 16 December: that's in 4 days", day_meant.answer(chat, SATURDAY_NOON))


class QuotedMessages(unittest.TestCase):
    def chat(self, question):
        return [said("user", "Dentist next Tuesday", datetime(2026, 12, 2, 9, tzinfo=LONDON)),
                said("assistant", "Noted.", datetime(2026, 12, 2, 9, 0, 5, tzinfo=LONDON)),
                said("user", "And the party is on Friday", datetime(2026, 12, 3, 9, tzinfo=LONDON)),
                said("assistant", "Lovely.", datetime(2026, 12, 3, 9, 0, 5, tzinfo=LONDON)),
                said("user", question, SATURDAY_NOON)]

    def test_a_quoted_phrase_finds_its_own_message(self):
        reply = day_meant.answer(self.chat("what date was 'next Tuesday' in my message?"), SATURDAY_NOON)
        self.assertIn("\"next Tuesday\" in your message on Wed 2 Dec meant Tuesday 8 December: that was 4 days ago", reply)

    def test_curly_quotes_and_a_quoted_sentence(self):
        reply = day_meant.answer(self.chat("when was “the party is on Friday”?"), SATURDAY_NOON)
        self.assertIn("\"on Friday\" in your message on Thu 3 Dec meant Friday 4 December", reply)

    def test_without_a_quote_the_latest_dated_message_is_used(self):
        self.assertIn("meant Friday 4 December", day_meant.answer(self.chat(WHICH_DAY), SATURDAY_NOON))

    def test_a_quote_nowhere_in_the_chat_goes_to_the_model(self):
        self.assertIsNone(day_meant.answer(self.chat("what day was 'the gig' then?"), SATURDAY_NOON))


class LeftToTheModel(unittest.TestCase):
    def test_no_date_phrase_in_the_chat(self):
        self.assertIsNone(asked_about("Call the bank about my card", TUESDAY_MORNING))

    def test_questions_that_are_not_about_an_earlier_message(self):
        for question in ("what's the date today?", "what day is it?", "what date is it, I mean today?",
                         "remind me tomorrow to call the bank", "what's the weather like?"):
            with self.subTest(question=question):
                self.assertIsNone(asked_about("Remind me tomorrow to call the bank", TUESDAY_MORNING, question))

    def test_a_message_without_a_send_time(self):
        chat = [said("user", "Call me tomorrow", None), said("user", WHICH_DAY, SATURDAY_NOON)]
        self.assertIsNone(day_meant.answer(chat, SATURDAY_NOON))

    def test_a_long_message_is_not_taken_for_the_question(self):
        self.assertIsNone(asked_about("Call me tomorrow", TUESDAY_MORNING, "which day did that mean? " + "and more " * 30))


class OnlyQuestionsAboutAnEarlierMessage(unittest.TestCase):
    QUESTIONS = ("which day was that game on?", "what date is that concert?", "has it already gone midnight in Tokyo?",
                 "is this in the past tense?", "Was it before today that the parcel arrived?",
                 "how long ago was that earthquake in Turkey?", "is it this week the new iPhone comes out?",
                 "is this before today's deadline?", "what date would that be if I add 3 weeks?")

    def chat(self, question, last_exchange_dated):
        last = (("user", "Book the dentist for Friday"), ("assistant", "Booked for Friday.")) if last_exchange_dated else \
            (("user", "Did Arsenal win the cup final?"), ("assistant", "Yes, they won 2-1."))
        earlier = (("user", "Set an alarm for 7am tomorrow"), ("assistant", "Alarm set for 07:00 tomorrow."),
                   ("user", "Book the dentist for Friday"), ("assistant", "Booked for Friday.")) + last
        return [said(role, text, TUESDAY_MORNING + timedelta(minutes=index)) for index, (role, text) in enumerate(earlier)] + \
            [said("user", question, SATURDAY_NOON)]

    def test_questions_about_something_else_go_to_the_model(self):
        for question in self.QUESTIONS:
            for dated in (False, True):
                with self.subTest(question=question, last_exchange_dated=dated):
                    self.assertIsNone(day_meant.answer(self.chat(question, dated), SATURDAY_NOON))

    def test_that_only_points_at_the_latest_exchange(self):
        self.assertIsNone(day_meant.answer(self.chat(WHICH_DAY, False), SATURDAY_NOON))
        self.assertIn("\"Friday\" in my message on Tue 8 Dec meant Friday 11 December",
                      day_meant.answer(self.chat(WHICH_DAY, True), SATURDAY_NOON))

    def test_a_quote_without_date_words_goes_to_the_model(self):
        chat = [said("user", "Let's watch Wicked tomorrow", TUESDAY_MORNING),
                said("assistant", "Sounds good.", TUESDAY_MORNING + timedelta(seconds=5))]
        for question in ("when did \"Wicked\" first come out?", "when was \"watch Wicked\"?",
                         "what date was \"Sounds good\" in your last message?"):
            with self.subTest(question=question):
                self.assertIsNone(day_meant.answer(chat + [said("user", question, SATURDAY_NOON)], SATURDAY_NOON))

    def test_the_first_message(self):
        chat = [said("user", "Dentist next Tuesday", datetime(2026, 12, 2, 9, tzinfo=LONDON)),
                said("assistant", "Noted for Tuesday.", datetime(2026, 12, 2, 9, 0, 5, tzinfo=LONDON)),
                said("user", "And the party is on Friday", datetime(2026, 12, 3, 9, tzinfo=LONDON)),
                said("assistant", "Lovely.", datetime(2026, 12, 3, 9, 0, 5, tzinfo=LONDON))]
        for question in ("which day did I mean in my first message?", "what day was that in the first message?"):
            with self.subTest(question=question):
                reply = day_meant.answer(chat + [said("user", question, SATURDAY_NOON)], SATURDAY_NOON)
                self.assertIn("\"next Tuesday\" in your message on Wed 2 Dec meant Tuesday 8 December", reply)
        reply = day_meant.answer(chat + [said("user", "what date did you mean in your first message?", SATURDAY_NOON)], SATURDAY_NOON)
        self.assertIn("in my message on Wed 2 Dec meant Tuesday 8 December", reply)


class RoundTwo(unittest.TestCase):
    THURSDAY = datetime(2026, 12, 17, 12, 0, tzinfo=LONDON)

    def ask(self, earlier, question):
        chat = [said(role, text, sent) for role, text, sent in earlier] + [said("user", question, self.THURSDAY)]
        return day_meant.answer(chat, self.THURSDAY)

    def test_a_named_date_in_the_first_message_is_read_from_that_message(self):
        earlier = [("user", "My birthday is on Friday", datetime(2026, 12, 1, 9, tzinfo=LONDON)),
                   ("assistant", "Noted.", datetime(2026, 12, 1, 9, 0, 5, tzinfo=LONDON)),
                   ("user", "Book a table for Friday", datetime(2026, 12, 16, 9, tzinfo=LONDON)),
                   ("assistant", "Booked.", datetime(2026, 12, 16, 9, 0, 5, tzinfo=LONDON))]
        reply = self.ask(earlier, "what date did Friday mean in my first message?")
        self.assertIn("in your message on Tue 1 Dec meant Friday 4 December", reply)
        self.assertIsNone(self.ask(earlier, "what date did Christmas mean in my first message?"))

    def test_a_date_sum_goes_to_the_model(self):
        sent = datetime(2026, 12, 17, 11, tzinfo=LONDON)
        earlier = [("user", "what's 3 weeks from Monday?", sent), ("assistant", "Let me work that out.", sent + timedelta(seconds=5))]
        for question in ("what date would that be?", "what day was that?"):
            with self.subTest(question=question):
                self.assertIsNone(self.ask(earlier, question))

    def test_the_clarifying_question_names_each_day_once(self):
        monday = datetime(2026, 12, 14, 9, tzinfo=LONDON)
        reply = self.ask([("user", "Can we do tomorrow or Wednesday?", monday), ("assistant", "Tomorrow works.", monday + timedelta(seconds=5))],
                         WHICH_DAY)
        self.assertEqual(reply.count("Tuesday 15 December"), 1)
        self.assertIn("Wednesday 16 December", reply)
        self.assertTrue(reply.endswith("?"))

    def test_a_date_with_its_year_is_that_exact_date(self):
        sent = datetime(2026, 12, 17, 11, tzinfo=LONDON)
        reply = self.ask([("user", "When was Easter this year?", sent),
                          ("assistant", "Easter Sunday is 5 April 2026.", sent + timedelta(seconds=5))], "is that in the past?")
        self.assertTrue(reply.startswith("Yes. \"5 April 2026\" in my message on Thu 17 Dec meant Sunday 5 April 2026:"), reply)
        self.assertNotIn("20 December", reply)


class WeekdaysBesideWrittenDates(unittest.TestCase):
    THURSDAY = datetime(2026, 12, 17, 12, 0, tzinfo=LONDON)

    def ask(self, text):
        sent = datetime(2026, 12, 17, 11, tzinfo=LONDON)
        chat = [said("user", text, sent), said("assistant", "OK.", sent + timedelta(seconds=5)), said("user", WHICH_DAY, self.THURSDAY)]
        return day_meant.answer(chat, self.THURSDAY)

    def test_a_weekday_that_is_another_day_is_offered_too(self):
        for text, weekday, written in (("I'm off Monday, the meeting is 5 January 2027", "Monday 21 December", "Tuesday 5 January 2027"),
                                       ("I can do Wednesday but the delivery is on 20 December", "Wednesday 23 December",
                                        "Sunday 20 December"),
                                       ("Friday 13 March", "Friday 18 December", "Saturday 13 March 2027")):
            with self.subTest(text=text):
                reply = self.ask(text)
                self.assertTrue(reply.startswith("Which do you mean:"), reply)
                self.assertIn(weekday, reply)
                self.assertIn(written, reply)

    def test_the_weekday_of_that_very_date_is_one_day(self):
        self.assertIn("meant Wednesday 23 December", self.ask("The delivery is on Wednesday, 23 December"))


class Ambiguous(unittest.TestCase):
    def test_two_candidate_messages_ask_which(self):
        chat = [said("user", "Can we meet tomorrow?", TUESDAY_MORNING),
                said("assistant", "I'm free on Friday.", TUESDAY_MORNING + timedelta(seconds=5)),
                said("user", WHICH_DAY, SATURDAY_NOON)]
        self.assertEqual(day_meant.answer(chat, SATURDAY_NOON),
                         "Do you mean \"tomorrow\" in your message (Wednesday 9 December) or \"on Friday\" in my message "
                         "(Friday 11 December)?")

    def test_two_candidates_naming_the_same_day_answer_at_once(self):
        chat = [said("user", "Remind me tomorrow", TUESDAY_MORNING),
                said("assistant", "I'll remind you tomorrow at 09:00.", TUESDAY_MORNING + timedelta(seconds=5)),
                said("user", WHICH_DAY, SATURDAY_NOON)]
        self.assertIn("meant Wednesday 9 December", day_meant.answer(chat, SATURDAY_NOON))

    def test_two_readings_in_one_message_ask_which(self):
        self.assertEqual(asked_about("Either tomorrow or Friday works", TUESDAY_MORNING),
                         "Which do you mean: \"tomorrow\" (Wednesday 9 December) or \"Friday\" (Friday 11 December)?")


class InATurn(TurnCase):
    def test_the_brain_answers_from_the_send_time_without_the_model(self):
        now = time.time()
        sent = datetime.combine(datetime.fromtimestamp(now, LONDON).date() - timedelta(days=4), datetime.min.time().replace(hour=12),
                                tzinfo=LONDON).timestamp()
        reply, tools, engine = self.turn([timed("user", "Remind me tomorrow to call the bank", sent),
                                          timed("assistant", "OK, noted.", sent + 5), timed("user", WHICH_DAY, now)])
        meant = datetime.fromtimestamp(sent, LONDON).date() + timedelta(days=1)
        self.assertEqual(engine.bodies, [])
        self.assertEqual(tools, [day_meant.TOOL])
        self.assertIn(f"meant {date_gap.day_and_date(meant)}", reply)

    def test_a_chat_without_a_date_phrase_goes_to_the_model(self):
        now = time.time()
        reply, tools, engine = self.turn([timed("user", "Call the bank about my card", now - 60),
                                          timed("assistant", "OK, noted.", now - 55), timed("user", WHICH_DAY, now)])
        self.assertEqual(len(engine.bodies), 1)
        self.assertNotEqual(tools, [day_meant.TOOL])


if __name__ == "__main__":
    unittest.main()
