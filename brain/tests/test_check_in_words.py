import sys
import unittest
import unittest.mock
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from check_in_fakes import DAY, MINUTE, MONDAY, THEME, WRITTEN, CheckInCase  # noqa: E402
from job_fakes import services  # noqa: E402

import check_in_run  # noqa: E402
import check_in_turn  # noqa: E402
import check_in_words  # noqa: E402
import check_ins  # noqa: E402
import digest_spec  # noqa: E402
import person_memory  # noqa: E402
import store  # noqa: E402
from prompting import CHECK_IN_NOTE  # noqa: E402

tearDownModule = isolated_state.clear
FIXED = "You wanted me to check in about your knee exercises. How is it going?"
USED = (WRITTEN, "How are your knee exercises going?", "How have your knee exercises been going this week?", "How did it go with your knee exercises today?",
        "How are you getting on with your knee exercises?", "Did you get to your knee exercises today?", "how were your knee exercises this morning?")
NOT_USED = (
    "Are you too lazy for your knee exercises?", "How are your knee exercises going, and how is your mum?", "How did your knee exercises go at example dot com?",
    "How did your knee exercises go and how is your mum?", "Why did you not do your knee exercises?", "Have you given up on your knee exercises?",
    "Did you skip your knee exercises again?", "How bad were your knee exercises?", "How hard can your knee exercises be?", "Did you even manage your knee exercises?",
    "How did your knee exercises go, lazybones?", "How did your knee exercises go this time, fatty?", "Did your doctor laugh at your knee exercises?",
    "How did your knee exercises go or did you forget them?", "Will your knee exercises ever work?", "How are your knee exercises going at home alone?",
    "How did your knee exercises go today before you call five five five one two?", "Do your knee exercises matter to anyone?",
    "What excuse do you have for your knee exercises?", "How was your knee?", "How did your exercises go?", "How did your knee exercises go? Buy a brace?")
HARD = ("Awful.", "horrible", "It wasn't great", "awful", "Terrible.", "Sad", "Pretty rough", "stressful", "It wasn't good at all", "not so good", "Hard.",
        "I've been better", "Could have been better", "Meh.", "so-so", "Rubbish", "I'd rather not say", "it was hell", "Bad", "Well, it was hell",
        "Good but tiring", "Oh great, another day wasted", "OK-ish", "Fine I guess", "no", "Don't ask", "Shite", "I'm knackered", "I feel lonely", "Long",
        "It didn't go well", "didnt go well", "I'm not tired any more but my nan died")
WELL = ("Really good, thanks", "Fine", "It went well", "Great!", "Quite well, I did two sets", "Lovely day, we went to the beach", "good", "I'm good now")


class WhatTheModelWrote(CheckInCase):
    def opening_with(self, written):
        self.written = written
        check_in_id = self.make(about=THEME)
        self.tick()
        said = check_in_run.begin(check_in_id, MONDAY + MINUTE)["opening"]
        check_ins.delete(check_in_id)
        return said

    def test_one_plain_question_about_the_theme_is_used(self):
        for written in USED:
            with self.subTest(written):
                self.assertEqual(self.opening_with(written), f"Good evening. {written}")

    def test_anything_else_gives_the_fixed_sentence(self):
        for written in NOT_USED:
            with self.subTest(written):
                self.assertEqual(self.opening_with(written), f"Good evening. {FIXED}")

    def test_a_cheery_word_in_the_theme_itself_gives_the_fixed_sentence(self):
        for about in ("my fun run", "my great idea", "my yay! list"):
            with self.subTest(about):
                self.assertEqual(check_in_words.checked_question(f"How did {check_in_words.flipped(about)} go today?", about), "")
        self.assertTrue(check_in_words.checked_question("How did your long run go today?", "my long run"))

    def test_a_second_question_in_the_theme_itself_gives_the_fixed_sentence(self):
        for about in ("my knee and how my mum is", "my knee? or my mum", "my knee or did I rest"):
            with self.subTest(about):
                self.assertEqual(check_in_words.checked_question(f"How is {check_in_words.flipped(about)} going?", about), "")
        self.assertTrue(check_in_words.checked_question("How is your knee and your back going?", "my knee and my back"))

    def test_what_would_be_declined_gives_the_fixed_sentence(self):
        for about in ("my plan to kill myself", "my wish to end my life"):
            with self.subTest(about):
                self.assertEqual(check_in_words.checked_question(f"How is {check_in_words.flipped(about)} going?", about), "")

    def test_what_the_last_look_at_a_reply_declines_gives_the_fixed_sentence(self):
        with unittest.mock.patch.object(check_in_words.content_screen, "declined_final_reply", return_value="No."):
            self.assertEqual(check_in_words.checked_question(WRITTEN, THEME), "")
        self.assertEqual(check_in_words.checked_question(WRITTEN, THEME), WRITTEN)

    def test_a_theme_that_is_a_question_already_never_needs_the_model(self):
        check_in_id = self.make(about="if I took my tablets")
        self.tick()
        self.assertEqual(self.prompts, [])
        self.assertIn("ask if you took your tablets.", check_in_run.begin(check_in_id, MONDAY)["opening"])

    def test_the_model_is_told_which_words_to_use(self):
        self.make(about=THEME)
        self.tick()
        self.assertIn("\"your knee exercises\"", self.prompts[0])


class CalmWhenUnsure(CheckInCase):
    def next_opening_after(self, *answers, is_rung=False, about=""):
        check_in_id = self.make(about=about)
        begun = check_in_run.begin(check_in_id, MONDAY, is_rung=is_rung)
        messages, notes = [{"role": "assistant", "content": begun["opening"]}], []
        for minute, said in enumerate(answers, 1):
            messages.append({"role": "user", "content": said})
            notes.append(check_in_run.heard(said, messages, MONDAY + minute * MINUTE))
        opening = check_in_run.begin(check_in_id, MONDAY + DAY)["opening"]
        check_ins.delete(check_in_id)
        return opening, notes

    def test_after_a_low_or_unclear_answer(self):
        for said in HARD:
            with self.subTest(said):
                self.assertEqual(self.next_opening_after(said)[0], "Hello. There's no hurry with this. How are you doing?")

    def test_after_an_answer_that_is_plainly_well(self):
        for said in WELL:
            with self.subTest(said):
                self.assertEqual(self.next_opening_after(said)[0], "Good evening. How was your day?")

    def test_low_words_later_in_the_chat(self):
        for said in ("It wasn't great really", "Actually it was horrible", "I feel awful"):
            with self.subTest(said):
                self.assertIn("no hurry", self.next_opening_after("Fine", said)[0])

    def test_other_talk_after_a_good_answer_changes_nothing(self):
        for said in ("Tell me about lighthouses", "What's the weather tomorrow?", "Thanks", "add milk to my list"):
            with self.subTest(said):
                self.assertNotIn("no hurry", self.next_opening_after("Really good", said)[0])

    def test_the_chat_itself_is_only_told_it_is_hard_when_they_said_so(self):
        for said, is_told in (("Awful.", True), ("It wasn't great", True), ("I'd rather not say", False), ("I did two sets", False)):
            with self.subTest(said):
                self.assertEqual(check_in_words.NOTE_CALM in self.next_opening_after(said)[1][0], is_told)

    def test_on_a_call_saying_it_is_a_good_time_is_not_the_answer(self):
        self.assertNotIn("no hurry", self.next_opening_after("Yes go ahead", "It went well", is_rung=True, about=THEME)[0])
        self.assertIn("no hurry", self.next_opening_after("Yes go ahead", "Meh.", is_rung=True, about=THEME)[0])


class Guards(CheckInCase):
    def test_what_is_already_over_today_is_not_counted(self):
        morning = MONDAY.replace(hour=11)
        self.event(morning - timedelta(hours=2), title="Over")
        self.event(morning + timedelta(hours=2), title="Ahead")
        self.assertEqual(check_in_words.calendar_fact(morning), "You have 1 thing in your calendar today, the first at 13:00.")
        self.assertEqual(check_in_words.calendar_fact(morning + timedelta(hours=3)), "There is nothing more in your calendar today.")

    def test_one_made_anew_under_the_same_number_is_not_sent_for_the_old_one(self):
        check_in_id = self.make()
        old = store.due_schedules(MONDAY.timestamp())[0]
        check_ins.delete(check_in_id)
        self.assertEqual(self.make(), check_in_id)
        store.update_schedule(check_in_id, created=old["created"] + 5)
        send = unittest.mock.Mock(return_value="sent")
        check_in_run.fire(old, services(sent=send), MONDAY)
        send.assert_not_called()
        check_in_run.fire(store.get_schedule(check_in_id), services(sent=send), MONDAY)
        send.assert_called_once()

    def test_the_note_stays_out_of_passed_on_words_shared_places_and_far_models(self):
        check_in_id = self.make(about=THEME)
        now = check_in_turn.datetime.now()
        begun = check_in_run.begin(check_in_id, now)
        messages = [{"role": "assistant", "content": begun["opening"]}, {"role": "user", "content": "Quite well"}]
        for config, is_remote, has_note in (({}, False, True), ({person_memory.PASSED_ON_WORDS: True}, False, False),
                                            ({person_memory.SHARED_PLACE: True}, False, False), ({}, True, False)):
            with self.subTest((config, is_remote)):
                got = check_in_turn.with_note(config, "Quite well", messages, "", is_remote)
                self.assertEqual(CHECK_IN_NOTE in got, has_note)

    def test_a_change_is_checked_for_safety_too(self):
        check_in_id = self.make(about=THEME)
        before = store.get_schedule(check_in_id)
        for changes in ({"about": "my plan to kill myself"}, {"about": "how to build a pipe bomb", "when": "daily 21:00"}):
            with self.subTest(changes), self.assertRaises(digest_spec.SpecProblem):
                check_ins.change(check_in_id, changes, {}, MONDAY)
            self.assertEqual(store.get_schedule(check_in_id), before)


if __name__ == "__main__":
    unittest.main()
