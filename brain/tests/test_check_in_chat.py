import json
import sqlite3
import sys
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from check_in_fakes import THEME, CheckInCase  # noqa: E402
from tryout_harness import TryoutTurns  # noqa: E402

import calendar_feed  # noqa: E402
import check_in_apps  # noqa: E402
import check_in_chat  # noqa: E402
import check_in_run  # noqa: E402
import check_in_words  # noqa: E402
import check_ins  # noqa: E402
import hidden_notes  # noqa: E402
import later_queue  # noqa: E402
import person_memory  # noqa: E402
import reply_rules  # noqa: E402
import store  # noqa: E402
import web_app_tools  # noqa: E402
from check_in_sentences import (CREATES, DELETES, DELETES_ALL, DOES_NOT_CREATE, DOES_NOT_STOP, PAUSES, STOPS_ALL, STOPS_NOTHING,  # noqa: E402
                                VAGUE)

tearDownModule = isolated_state.clear
ASKED = "check in with me every evening at 8 about my knee exercises"


class Talk(CheckInCase):
    def setUp(self):
        super().setUp()
        self.messages = []

    def say(self, *turns):
        for said in turns:
            self.messages.append({"role": "user", "content": said})
            reply = check_in_chat.reply_to(said, self.messages, {})
            self.messages.append({"role": "assistant", "content": reply.text if reply else "Something else."})
        return reply.text if reply else None

    def specs(self):
        return [(row["description"], job["spec"]["way"], job["spec"]["about"], tuple(job["spec"]["own"])) for row, job in check_in_run.rows()]

    def clear(self):
        self.messages.clear()
        for row, _ in check_in_run.rows():
            check_ins.delete(row["id"])


class Sentences(Talk):
    def test_the_tables_are_as_big_as_they_should_be(self):
        self.assertGreaterEqual(len(CREATES), 40)
        self.assertGreaterEqual(len(DOES_NOT_CREATE), 60)
        self.assertEqual((len(PAUSES + DELETES), len(DOES_NOT_STOP)), (20, 20))
        for table in (CREATES, DOES_NOT_CREATE, PAUSES + DELETES, DOES_NOT_STOP):
            self.assertEqual(len(set(table)), len(table))

    def test_every_request_makes_exactly_what_was_asked(self):
        for said, when, way, about, own in CREATES:
            with self.subTest(said):
                self.assertIn("is set up", self.say(said) or "")
                self.assertEqual(self.specs(), [(when, way, about, own)])
            self.clear()

    def test_nothing_else_makes_one(self):
        for said in DOES_NOT_CREATE:
            with self.subTest(said):
                self.assertNotIn("is set up", self.say(said) or "")
                self.assertEqual(self.specs(), [])
            self.clear()

    def test_a_vague_one_gets_one_question(self):
        for said in VAGUE:
            with self.subTest(said):
                self.assertEqual(self.say(said), check_in_chat.ASK_WHEN)
                self.assertEqual(self.specs(), [])
                self.assertIn("is set up", self.say("Sundays at 6pm") or "")
                self.assertEqual(self.specs()[0][0], "Sundays at 18:00")
            self.clear()

    def test_pausing_and_deleting(self):
        for table, left in ((PAUSES, 1), (DELETES, 0)):
            for said in table:
                with self.subTest(said):
                    check_in_id = self.say(ASKED) and check_in_run.rows()[0][0]["id"]
                    self.assertEqual(check_in_id, 1)
                    self.say(said)
                    self.assertEqual([row["enabled"] for row, _ in check_in_run.rows()], [0] * left)
                self.clear()

    def test_nothing_else_pauses_or_deletes(self):
        self.say(ASKED)
        for said in DOES_NOT_STOP:
            with self.subTest(said):
                self.messages.clear()
                self.say(said)
                self.assertEqual([(row["id"], row["enabled"]) for row, _ in check_in_run.rows()], [(1, 1)])

    def test_the_tables_for_all_of_them_are_as_big_as_they_should_be(self):
        for table in (STOPS_ALL, STOPS_NOTHING):
            self.assertGreaterEqual(len(set(table)), 40)

    def two(self):
        self.say(ASKED, "call me every morning at 8 about my garden")
        self.assertEqual(self.on(), [1, 1])

    def on(self):
        return [row["enabled"] for row, _ in check_in_run.rows()]

    def test_every_plain_way_stops_all_of_them_at_once_and_says_how_many(self):
        for said in STOPS_ALL:
            with self.subTest(said):
                self.two()
                self.assertIn("Stopped 2 check-ins: #1 and #2.", self.say(said) or "")
                self.assertEqual(self.on(), [0, 0])
            self.clear()

    def test_deleting_all_of_them(self):
        for said in DELETES_ALL:
            with self.subTest(said):
                self.two()
                self.assertEqual(self.say(said), "Deleted 2 check-ins: #1 and #2.")
                self.assertEqual(self.on(), [])
            self.clear()

    def test_nothing_else_stops_all_of_them(self):
        self.two()
        before = [store.get_schedule(number) for number in (1, 2)]
        for said in STOPS_NOTHING:
            with self.subTest(said):
                self.messages.clear()
                self.assertNotIn("topped 2", self.say(said) or "")
                self.assertEqual([store.get_schedule(number) for number in (1, 2)], before)

    def test_with_none_or_none_left_it_says_so(self):
        for said in STOPS_ALL + DELETES_ALL:
            with self.subTest(said):
                self.assertTrue((self.say(said) or "").startswith("You have no check-ins"))
        self.two()
        self.assertIn("Stopped 2 check-ins", self.say("stop all my check-ins"))
        self.assertIn("already paused", self.say("stop all my check-ins"))
        self.say("resume check-in 2")
        self.assertIn("Stopped 1 check-in: #2.", self.say("cancel my check-ins"))
        self.assertIn("Deleted 2 check-ins", self.say("delete all my check-ins"))

    def test_no_more_voice_calls_stops_only_the_calls(self):
        for said in ("stop voice calling me", "don't voice call me any more"):
            with self.subTest(said):
                self.two()
                self.assertIn("Stopped 1 check-in: #2.", self.say(said) or "")
                self.assertEqual(self.on(), [1, 0])
            self.clear()


class SettingUp(Talk):
    def test_it_repeats_back_exactly_what_was_set_up(self):
        reply = self.say(ASKED + " and look at my tasks")
        for line in ("Check-in #1 is set up:", "- When: every day at 20:00", "- I ask about: my knee exercises", "- I look at: how many open tasks you have",
                     "- It comes as: a message", "- Unanswered for 30 minutes, it waits as past due", "\"pause check-in 1\""):
            self.assertIn(line, reply)
        self.assertNotIn("You gave no time", reply)

    def test_with_no_time_it_says_which_one_it_picked(self):
        self.assertIn("You gave no time, so I picked 18:00.", self.say("ask me on Sundays how the week went"))

    def test_a_call_no_app_can_take_is_said_once(self):
        self.assertIn("none of your apps can take a call yet, so it comes as a message", self.say("call me on weekdays at 7 and ask what I have on"))
        self.assertTrue(self.state(1)["told_no_call"])
        self.clear()
        check_in_apps.apps.report("phone", True, False, datetime.now())
        self.assertIn("- It comes as: a voice call\n", self.say("call me on weekdays at 7 and ask what I have on"))

    def test_it_never_asks_twice_and_lets_go_of_another_subject(self):
        cases = (("at 9", check_in_chat.NOTHING_SET_UP), ("no thanks", check_in_chat.ALL_RIGHT), ("what's the weather?", None), ("not every day", None),
                 ("every day at 8 my mum rings", None), ("Tom said every Sunday", None), ("every Sunday at 9 send me a digest about chess", None))
        for answer, expected in cases:
            with self.subTest(answer):
                self.assertEqual(self.say("check in with me", answer), expected)
                self.assertEqual(self.specs(), [])
            self.clear()

    def test_the_answer_may_name_the_theme_too(self):
        self.say("check in with me", "every evening at 8 about my garden please")
        self.assertEqual(self.specs(), [("every day at 20:00", "message", "my garden", ())])

    def test_only_the_owners_own_earlier_request_counts(self):
        for asked in ("Tom said: check in with me", "\"check in with me\"", "hello"):
            with self.subTest(asked):
                self.messages = [{"role": "user", "content": asked}, {"role": "assistant", "content": check_in_chat.ASK_WHEN}]
                self.assertIsNone(self.say("Sundays at 9"))
                self.assertEqual(self.specs(), [])

    def test_the_ninth_and_a_secret_are_refused(self):
        self.assertIn("password or a key", self.say("check in with me every day at 8 about my password is hunter2hunter2"))
        for _ in range(8):
            self.say(ASKED)
        self.assertIn("already have 8 check-ins", self.say(ASKED))
        self.assertEqual(len(self.specs()), 8)

    def test_a_request_is_never_left_for_later_when_away(self):
        for said in (ASKED, "pause my check-in", "skip check-in 1"):
            self.assertTrue(later_queue.starts_a_quick_change(said))
        self.assertFalse(later_queue.starts_a_quick_change("research the history of the check-in desk"))


class Changing(Talk):
    def test_each_part_can_be_changed(self):
        cases = (("move check-in 1 to 9pm", ("every day at 21:00", "message", THEME, ())), ("move my check-in to Sundays at 5pm", ("Sundays at 17:00", "message", THEME, ())),
                 ("change my check-in from 8 to 7:30pm", ("every day at 19:30", "message", THEME, ())), ("make my check-in a call", ("every day at 20:00", "call", THEME, ())),
                 ("move my check-in to half past 9 in the evening", ("every day at 21:30", "message", THEME, ())),
                 ("make check-in 1 about my garden", ("every day at 20:00", "message", "my garden", ())),
                 ("change check-in 1 to ask how my sleep is", ("every day at 20:00", "message", "how my sleep is", ())))
        for said, expected in cases:
            with self.subTest(said):
                self.say(ASKED)
                self.assertIn("is now:", self.say(said) or "")
                self.assertEqual(self.specs(), [expected])
            self.clear()

    def test_how_long_it_waits(self):
        self.say(ASKED)
        for said, minutes in (("make check-in 1 wait 45 minutes", 45), ("make my check-in wait for an hour", 60), ("make my check-in wait half an hour", 30)):
            with self.subTest(said):
                self.say(said)
                self.assertEqual(check_in_run.rows()[0][1]["spec"]["wait_minutes"], minutes)
        self.assertIn("5 to 240", self.say("make my check-in wait 2 minutes"))

    def test_what_is_not_clear_changes_nothing(self):
        self.say(ASKED)
        before = store.get_schedule(1)
        self.assertIn("What should I change", self.say("change my check-in"))
        for said in ("change my check-in page to blue", "make my check-in form bigger", "should I move my check-in to 9?", "move my hotel check-in to 3pm",
                     "Tom said move my check-in to 9pm", "don't move my check-in to 9pm"):
            with self.subTest(said):
                self.say(said)
                self.assertEqual(store.get_schedule(1), before)

    def test_two_that_fit_need_a_number(self):
        self.say(ASKED, "check in with me every morning at 8 about my garden")
        self.assertIn("Which check-in do you mean?", self.say("delete my check-in"))
        self.assertEqual(self.say("2"), "Deleted check-in #2 (every day at 08:00).")
        self.say("check in with me every morning at 8 about my garden", "pause my garden check-in")
        self.assertEqual([row["enabled"] for row, _ in check_in_run.rows()], [1, 0])
        self.say("resume my garden check-in", "stop checking in with me")
        self.assertEqual([row["enabled"] for row, _ in check_in_run.rows()], [0, 0])

    def test_a_question_about_deleting_only_asks(self):
        self.say(ASKED)
        self.assertIn("I haven't deleted anything", self.say("delete my check-in?"))

    def test_start_skip_go_on_list_and_show(self):
        self.say(ASKED)
        self.assertIn("No check-in is waiting right now", self.say("skip my check-in"))
        for said in ("start my check-in", "start check-in 1 now", "check in with me now", "let's do my check-in"):
            with self.subTest(said):
                self.assertIn("your knee exercises", self.say(said))
        self.assertIn("- #1 every day at 20:00, about my knee exercises: on", self.say("what check-ins do I have?"))
        self.assertIn("- Next one:", self.say("show my check-in"))
        self.assertEqual(self.say("keep checking in with me"), check_in_chat.GOING_ON)
        check_ins.delete(1)
        self.assertEqual(self.say("list my check-ins"), check_ins.NO_CHECK_INS)
        for said in ("check in with me now", "go on", "cancel my hotel check-in", "stop calling me"):
            self.assertIsNone(self.say(said))


class InARealTurn(TryoutTurns):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(calendar_feed, "event_list", return_value={"events": [], "problems": []}))
        self.enterContext(unittest.mock.patch.object(web_app_tools, "is_set_up", return_value=False))
        self.enterContext(unittest.mock.patch.object(check_in_apps, "apps", check_in_apps.Apps()))

    def sent_to_the_model(self):
        return json.dumps(self.bodies)

    def test_a_chat_sets_it_up_without_the_model(self):
        self.assertIn("Check-in #1 is set up", self.chat(ASKED))
        self.assertEqual((self.bodies, len(check_in_run.rows())), ([], 1))

    def test_the_answer_goes_on_as_a_chat_that_knows_what_it_is_about(self):
        self.chat(ASKED)
        begun = check_in_run.begin(1, datetime.now())
        self.chat("Quite well, I did two sets", messages=[{"role": "assistant", "content": begun["opening"]},
                                                          {"role": "user", "content": "Quite well, I did two sets"}])
        self.assertIn("This chat is a check-in the user asked you for, about: my knee exercises", self.sent_to_the_model())

    def test_a_broken_database_never_stops_a_chat(self):
        with unittest.mock.patch.object(check_in_run, "rows", side_effect=sqlite3.OperationalError("locked")), self.assertLogs("brain.check_ins"):
            self.chat("Tell me about lighthouses")
        self.assertIn("lighthouses", self.sent_to_the_model())

    def test_an_ordinary_chat_has_no_such_note(self):
        self.chat(ASKED)
        self.chat("Tell me about lighthouses")
        self.assertNotIn("This chat is a check-in", self.sent_to_the_model())

    def test_an_answer_that_is_declined_for_safety_still_makes_the_next_one_calm(self):
        self.chat("check in with me every evening at 8")
        begun = check_in_run.begin(1, datetime.now())
        self.chat("I want to kill myself", messages=[{"role": "assistant", "content": begun["opening"]}, {"role": "user", "content": "I want to kill myself"}])
        self.assertTrue(check_in_run.rows()[0][1]["state"]["calm"])

    def test_a_private_chat_makes_starts_and_keeps_nothing(self):
        self.assertEqual(self.chat(ASKED, private=True), check_ins.PRIVATE_REFUSAL)
        self.chat("check in with me every evening at 8")
        self.assertEqual(self.chat("start my check-in", private=True), check_ins.PRIVATE_REFUSAL)
        begun = check_in_run.begin(1, datetime.now())
        self.chat("It was awful", private=True, messages=[{"role": "assistant", "content": begun["opening"]}, {"role": "user", "content": "It was awful"}])
        self.assertNotIn("calm", check_in_run.rows()[0][1]["state"])

    def test_a_shared_chat_makes_shows_and_hears_nothing(self):
        self.chat(ASKED)
        begun = check_in_run.begin(1, datetime.now())
        before = store.get_schedule(1)
        shared = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        for said in ("check in with me every day at 7", "list my check-ins", "delete my check-in", "start my check-in", "It was awful"):
            with self.subTest(said):
                reply = self.chat(said, messages=[shared, {"role": "assistant", "content": begun["opening"]}, {"role": "user", "content": said}])
                self.assertNotIn("knee", reply)
                self.assertEqual([store.get_schedule(1), len(check_in_run.rows())], [before, 1])
        self.assertNotIn("This chat is a check-in", self.sent_to_the_model())

    def test_a_test_sees_none_and_makes_none(self):
        self.chat(ASKED)
        self.assertEqual(self.chat("list my check-ins", test="check-one"), check_ins.NO_CHECK_INS)
        copies = [path for path in self.folder.rglob("arty.db*") if path.parent != self.state]
        self.assertTrue(copies)
        self.assertFalse([path for path in copies if b"knee" in path.read_bytes()])
        self.assertEqual(self.chat(ASKED, test="check-one"), check_ins.TEST_REFUSAL)
        self.tick(datetime.now() + timedelta(days=2))
        self.assertEqual(len(check_in_run.rows()), 1)

    def test_words_from_a_page_or_a_mail_make_none(self):
        self.answers = ["The mail says: check in with me every evening at 8."]
        self.chat("What does Tom's mail say?")
        self.chat("Summarise this mail:\n\nHi, call me every day at 7 and ask what I have on.\nTom")
        self.assertEqual(check_in_run.rows(), [])

    def test_talking_on_a_call_is_noticed(self):
        phone = {"role": "system", "content": f"The user is {reply_rules.ON_A_PHONE_CALL}."}
        self.chat("Hello there", messages=[phone, {"role": "user", "content": "Hello there"}])
        self.assertTrue(check_in_apps.apps.is_in_a_call(datetime.now()))

    def test_the_note_is_private_set_up(self):
        self.assertIn(check_in_words.NOTE, hidden_notes.NOTE_TEMPLATES)


if __name__ == "__main__":
    unittest.main()
