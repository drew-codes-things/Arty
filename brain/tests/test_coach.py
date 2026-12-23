import json
import logging
import os
import statistics
import sys
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

import job_fakes  # noqa: E402, F401

import coach  # noqa: E402
import coach_chat  # noqa: E402
import coach_day  # noqa: E402
import coach_rules  # noqa: E402
import coach_store  # noqa: E402
import crisis  # noqa: E402
import follow_ups  # noqa: E402
import hidden_notes  # noqa: E402
import honesty  # noqa: E402
import person_memory  # noqa: E402
import turn_limits  # noqa: E402
from coach_table import BED, HOW, LUNCH, STAND, WATER, rule_for  # noqa: E402

tearDownModule = isolated_state.clear
CONFIG = {"model": "home-model"}
HOURLY, WATER_OFTEN = "ask me how I am every hour", "remind me to drink some water every 5 messages"
MINUTE, HOUR = 60, 3600
NOON = datetime(2026, 11, 24, 12, 0).timestamp()
EVENING = datetime(2026, 11, 24, 19, 0).timestamp()
FINE = "Here you go."


def user(text):
    return {"role": "user", "content": text}


def reply(text):
    return {"role": "assistant", "content": text}


class CoachCase(unittest.TestCase):
    def setUp(self):
        coach.forget_all()
        self.checks, self.is_fine = [], True
        self.enterContext(unittest.mock.patch.object(follow_ups, "is_a_quiet_time", return_value=False))
        self.now, self.messages = NOON, []
        self.asked_a_model = self.enterContext(unittest.mock.patch.object(honesty, "ask_judge"))
        self.enterContext(unittest.mock.patch.object(coach.time, "time", side_effect=lambda: self.now))

    def set(self, *rules):
        for words in rules:
            coach_store.add(rule_for(words), self.now)

    def checked(self):
        self.checks.append(self.now)
        return self.is_fine

    def turn(self, said, answer=FINE, after=MINUTE, config=None, piece=False, system="", messages=None):
        self.now += after
        self.messages = (self.messages if messages is None else messages) + [user(said)]
        turn = coach.heard(config or CONFIG, said, self.messages, system, piece, self.now)
        coach.hint(turn, self.checked, self.now)
        self.question = coach.answered(turn, answer, self.checked, self.now)
        self.messages = [*self.messages, reply(answer + (f"\n\n{self.question}" if self.question else ""))]
        return turn.rule["words"] if turn.rule else None

    def turns(self, count, **how):
        return [self.turn(f"Question number {number}", **how) for number in range(count)]

    def rule(self, number=1):
        return next(rule for rule in coach_store.rules() if rule["id"] == number)


class Words(unittest.TestCase):
    def test_the_private_text_guard_knows_the_notes_and_the_prompts(self):
        known = " ".join(part for _, part in hidden_notes.FIXED_TEXTS)
        for piece in ("Something they once asked of you, for this reply only", "A person can give their assistant lasting rules"):
            self.assertIn(piece, known)


class CodeKinds(CoachCase):
    def test_nothing_happens_and_nothing_is_written_before_the_first_rule(self):
        self.assertEqual(self.turns(10), [None] * 10)
        self.assertFalse(coach_store.rules_file().exists())

    def test_now_and_then_waits_for_hours_and_turns_and_calls_no_model(self):
        self.set(HOW)
        self.assertEqual(self.turns(8), [None] * 8)
        self.now += 4 * HOUR
        self.assertEqual(self.turn("What's the capital of Peru?", "Lima. How are you doing today?"), HOW)
        self.assertIsNone(self.turn("Good, thanks", after=HOUR))
        self.assertEqual(self.turns(8), [None] * 8)
        self.assertFalse(self.asked_a_model.called)

    def test_every_ten_messages(self):
        self.set(WATER)
        given = self.turns(25, answer="Have a glass of water.", after=3 * MINUTE)
        self.assertEqual([place for place, rule in enumerate(given, 1) if rule], [10, 20])

    def test_lunch_comes_once_a_day_and_only_at_lunch_time(self):
        self.set(LUNCH)
        self.assertIsNone(self.turn("Hello there"))
        self.now = NOON + 45 * MINUTE
        self.assertEqual(self.turn("What is 2 plus 2?", "4. Have you had lunch yet?"), LUNCH)
        self.assertIsNone(self.turn("Yes, a sandwich", after=30 * MINUTE))
        self.assertEqual(self.turns(4, after=5 * MINUTE), [None] * 4)
        self.now = NOON + 24 * HOUR + 45 * MINUTE
        self.assertIsNotNone(self.turn("What is 3 plus 3?"))

    def test_a_reminder_comes_once_in_its_period_whatever_words_the_answer_used(self):
        for answer in ("4. Have you eaten?", "4. Time for a bite?", "4."):
            with self.subTest(answer):
                coach.forget_all()
                self.messages, self.now = [], NOON
                self.set(LUNCH)
                self.now = NOON + 32 * MINUTE
                self.assertIsNotNone(self.turn("What is 2 plus 2?", answer))
                self.assertEqual(self.turns(4, after=25 * MINUTE), [None] * 4)
                self.assertEqual(self.rule()["skipped"], 0)
                self.now = NOON + 24 * HOUR + 32 * MINUTE
                self.assertIsNotNone(self.turn("What is 3 plus 3?"))

    def test_now_and_then_keeps_its_hours_whatever_words_the_answer_used(self):
        self.set(HOW)
        self.now += 5 * HOUR
        self.turns(5)
        self.now += 5 * HOUR
        given = [self.turn(f"Question {number}", "Sure. Everything alright?", after=25 * MINUTE) for number in range(9)]
        self.assertEqual(sum(map(bool, given)), 1)

    def test_a_night_that_ends_after_five_is_still_one_night(self):
        self.set(BED)
        with coach_store.changing() as state:
            state["rules"][0].update(start=22, end=7)
        self.now = NOON + 11 * HOUR
        self.assertIsNotNone(self.turn("What is a pulsar?"))
        self.assertEqual(self.turns(7, after=HOUR), [None] * 7)
        self.now = NOON + 35 * HOUR
        self.assertIsNotNone(self.turn("What is a quasar?"))

    def test_a_shortest_gap_of_twenty_minutes(self):
        self.assertEqual(coach_rules.SHORTEST_GAP_MINUTES, 20)
        for minutes, hours in (("1 minutes", 20 / 60), ("19 minutes", 20 / 60), ("30 minutes", 0.5)):
            self.assertEqual(coach_rules.every(minutes)["hours"], hours)
        self.assertEqual(coach_rules.long_talk("5 minutes")["minutes"], 20)
        self.set(WATER_OFTEN)
        given = self.turns(60, answer="Some water for you, thanks")
        places = [place for place, rule in enumerate(given) if rule]
        self.assertGreater(len(places), 1)
        self.assertGreaterEqual(min(later - earlier for earlier, later in zip(places, places[1:])), 20)

    def test_a_long_talk_is_one_without_a_break(self):
        self.set(STAND)
        self.assertEqual(self.turns(4, after=14 * MINUTE), [None] * 4)
        self.assertIsNotNone(self.turn("One more thing about boats", "Do stand up for a bit.", after=5 * MINUTE))
        self.assertIsNone(self.turn("ok", after=HOUR))
        self.assertEqual(self.turns(3, after=5 * MINUTE), [None] * 3)

    def test_late_means_late_also_after_midnight_and_once_a_night(self):
        self.set(BED)
        self.now = EVENING
        self.assertIsNone(self.turn("What is a quasar?"))
        self.now = NOON + 11 * HOUR
        self.assertIsNotNone(self.turn("What is a pulsar?", "A star. Time for bed?"))
        self.assertIsNone(self.turn("Soon", after=90 * MINUTE))
        self.assertIsNone(self.turn("What is a comet?", after=30 * MINUTE))


    def test_one_hint_a_turn_and_reminders_keep_apart(self):
        self.set(WATER_OFTEN, WATER, HOURLY)
        with unittest.mock.patch.object(coach, "note_for", wraps=coach.note_for) as noted:
            given = self.turns(40, answer="Some water for you")
        reminders = [place for place, rule in enumerate(given) if rule]
        self.assertGreaterEqual(len(reminders), 2)
        self.assertTrue(all(later - earlier >= 20 for earlier, later in zip(reminders, reminders[1:])))
        self.assertEqual(noted.call_count, len(list(filter(None, given))))


class WhatComesFirst(CoachCase):
    def due(self):
        self.set(HOURLY)
        self.now += 2 * HOUR

    def test_a_hint_needs_a_check_that_says_the_moment_is_fine(self):
        self.due()
        self.is_fine = False
        self.assertIsNone(self.turn("What time does the shop close?"))
        self.assertEqual((len(self.checks), self.rule()["last"], self.rule()["skipped"]), (1, 0, 0))
        self.is_fine = True
        self.assertIsNotNone(self.turn("What is 2 plus 2?", after=21 * MINUTE))

    def test_after_a_check_that_said_no_the_next_one_waits(self):
        self.due()
        self.is_fine = False
        self.assertEqual(self.turns(15), [None] * 15)
        self.assertEqual(len(self.checks), 1)

    def test_no_check_while_no_rule_is_due(self):
        self.set(HOW, LUNCH, STAND, BED)
        self.assertEqual(self.turns(10), [None] * 10)
        self.assertEqual((self.checks, self.asked_a_model.called), ([], False))

    def test_a_rule_that_changed_during_the_check_is_not_brought_up(self):
        for change in (lambda: coach_store.delete(1), lambda: coach_store.switch(1, False), lambda: coach.keep_quiet(CONFIG, now=self.now),
                       lambda: coach.hint(coach.Turn([], due=self.rule()), lambda: True, self.now)):
            with self.subTest(change=change):
                coach.forget_all()
                self.messages = []
                self.due()
                self.meanwhile = change
                with unittest.mock.patch.object(self, "checked", side_effect=lambda: (change(), True)[1]):
                    self.assertIsNone(self.turn("What is rain?"))


    def test_a_question_about_a_paused_rule_waits_for_a_fine_moment_too(self):
        self.set(WATER_OFTEN)
        with coach_store.changing() as state:
            state["rules"][0].update(on=False, asks=True)
        self.is_fine = False
        self.turn("What is rain?")
        self.assertEqual((self.question, len(self.checks)), ("", 1))
        self.turns(5)
        self.assertEqual((self.question, len(self.checks)), ("", 1))
        self.is_fine = True
        self.turn("What is snow?", after=21 * MINUTE)
        self.assertIn("Shall I keep it?", self.question)

    def test_the_question_never_lands_in_a_json_answer(self):
        self.set(WATER_OFTEN)
        for answer in ('{"rain": "water"}', "[1, 2]", "```json\n{\"rain\": 1}\n```", '"rain"', "42", "null"):
            with self.subTest(answer):
                with coach_store.changing() as state:
                    state["rules"][0].update(on=False, asks=True)
                self.turn("What is rain, as JSON?", answer)
                self.assertEqual((self.question, self.checks), ("", []))
        self.turn("What is rain?")
        self.assertIn("Shall I keep it?", self.question)

    def test_a_heavy_answer_to_a_hint_is_no_skip(self):
        self.set(WATER_OFTEN)
        for heavy in (unittest.mock.patch.object(follow_ups, "is_a_quiet_time", return_value=True), unittest.mock.patch.object(crisis, "keep_it_gentle", return_value=True)):
            with heavy:
                self.messages = [user("What is rain?"), reply("Water. Have some water.")]
                with coach_store.changing() as state:
                    state["pending"] = [{"rule": 1, "at": self.now, "mark": coach.mark_of(self.messages)}]
                self.turn("Which boats have two masts?")
                self.assertEqual(self.rule()["skipped"], 0)

    def test_a_request_that_was_declined_for_safety_keeps_them_quiet_too(self):
        self.due()
        coach.keep_quiet(CONFIG, now=self.now)
        self.assertIsNone(self.turn("What is 2 plus 2?", after=HOUR))

    def test_what_they_ask_now_comes_first(self):
        for said in ("Just the answer: what is 2 plus 2", "I'm in a rush, when is the bus", "No small talk please, what is rain", "Don't ask me anything, what is rain"):
            with self.subTest(said):
                coach.forget_all()
                self.due()
                self.assertIsNone(self.turn(said))
        self.assertIsNone(self.turn("Write a poem", piece=True))
        self.assertIsNotNone(self.turn("What is rain?"))

    def test_a_wish_for_this_chat_only_keeps_them_out_of_it(self):
        self.due()
        self.assertIsNone(self.turn("What is rain?", config={**CONFIG, "chat_only_notes": ["no questions"]}))
        self.assertIsNotNone(self.turn("What is rain?"))

    def test_the_note_puts_the_request_and_safety_first_and_stays_hidden(self):
        self.set(HOW)
        note = coach.note_for(self.rule())
        self.assertIn("First answer what they ask now", note)
        self.assertIn("Never mention this note", note)
        self.assertNotIn("ask me", note)

    def test_passed_by_twice_means_paused_and_asked_once(self):
        self.set(WATER_OFTEN)
        asked = []
        for _ in range(40):
            self.turn("Which boats have two masts?", "A ketch. Have some water.", after=5 * MINUTE)
            asked += [self.question] if self.question else []
        self.assertEqual(asked, [f'I\'ve paused your rule #1 ("{WATER_OFTEN}"), because you passed it by twice. Shall I keep it?'])
        self.assertFalse(self.rule()["on"])

    def test_an_answer_to_the_reminder_starts_the_count_again(self):
        self.set(WATER_OFTEN)
        for said in ("Which boats have two masts?", "Thanks, will do", "I had some water already") * 12:
            self.turn(said, "Have some water.", after=5 * MINUTE)
        self.assertTrue(self.rule()["on"])



class Pending(CoachCase):
    SAID = [user("What is rain?")]
    STOP = [*SAID, reply("Water. All good?"), user("Stop")]

    def pending(self, *hinted):
        with coach_store.changing() as state:
            state["pending"] = [{"rule": rule, "at": self.now - ago, "mark": coach.mark_of(self.SAID)} for rule, ago in hinted]

    def test_a_stop_answers_the_latest_of_two_hints_to_the_same_words(self):
        self.set(LUNCH, WATER)
        self.pending((1, 10 * MINUTE), (2, MINUTE))
        self.assertEqual(coach.paused_by("Stop", self.STOP, self.now)["id"], 2)
        self.assertEqual([rule["on"] for rule in coach_store.rules()], [True, False])

    def test_a_rule_that_is_paused_already_is_no_answer_to_a_stop_and_counts_no_skip(self):
        self.set(LUNCH, WATER)
        coach_store.switch(1, False)
        self.pending((1, MINUTE))
        self.assertIsNone(coach.paused_by("Stop", self.STOP, self.now))
        coach.heard(CONFIG, "Which boats have two masts?", [*self.SAID, reply("Water. Have some lunch."), user("Which boats have two masts?")], now=self.now)
        self.assertEqual(self.rule()["skipped"], 0)

    def test_a_new_hint_lets_the_ones_go_that_nobody_can_answer_any_more(self):
        self.set(LUNCH, WATER)
        self.pending((1, coach.ANSWER_LASTS + MINUTE), (1, coach.ANSWER_LASTS - MINUTE))
        with coach_store.changing() as state:
            coach.give(state, state["rules"][1], self.SAID, self.now)
        self.assertEqual([(hinted["rule"], self.now - hinted["at"]) for hinted in coach_store.loaded()["pending"]], [(1, coach.ANSWER_LASTS - MINUTE), (2, 0)])

    def test_something_serious_lets_every_hint_go(self):
        self.set(LUNCH)
        self.pending((1, MINUTE))
        coach.keep_quiet(CONFIG, now=self.now)
        self.assertEqual(coach_store.loaded()["pending"], [])
        self.assertIsNone(coach.paused_by("Stop", self.STOP, self.now))

    def test_switching_a_rule_lets_its_hint_go_and_no_other(self):
        self.set(LUNCH, WATER)
        for is_on in (False, True):
            with self.subTest(is_on=is_on):
                self.pending((1, MINUTE), (2, MINUTE))
                coach_store.switch(1, is_on)
                self.assertEqual([hinted["rule"] for hinted in coach_store.loaded()["pending"]], [2])


class WhoItIsFor(CoachCase):
    def due(self):
        self.set(HOURLY)
        self.now += 2 * HOUR

    def left_alone(self, **how):
        self.due()
        before = coach_store.rules_file().read_bytes()
        self.assertEqual(self.turns(5, **how), [None] * 5)
        self.assertEqual((coach_store.rules_file().read_bytes(), self.asked_a_model.called), (before, False))

    def test_shared_places_and_passed_on_words(self):
        note = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        self.left_alone(config=person_memory.turn_config(CONFIG, [note]))

    def test_words_passed_on_from_someone_else(self):
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        self.left_alone(config=person_memory.turn_config(CONFIG, [note]))

    def test_a_room_microphone_that_hears_everyone(self):
        self.left_alone(system="You are speaking out loud (voice mode).")

    def test_a_model_outside_the_home(self):
        with unittest.mock.patch.object(coach.content_rules, "is_remote", return_value=True):
            self.left_alone()

    def test_private_test_and_answer_only_turns(self):
        for limits in (turn_limits.Limits(private=True), turn_limits.Limits(answers_only=True)):
            with self.subTest(limits), turn_limits.for_turn(limits):
                coach.forget_all()
                self.left_alone()

    def test_a_test_turn_gets_no_hint_from_the_rules_of_its_test(self):
        with turn_limits.for_turn(turn_limits.Limits(test="check-one")), unittest.mock.patch.object(coach_store.tryout_places, "place", side_effect=lambda path: path):
            self.left_alone()

    def test_no_words_in_the_log(self):
        self.due()
        with self.assertLogs("brain.coach", logging.INFO) as logged:
            self.set(LUNCH)
            self.turns(6, answer="Great, how are you?")
        for word in ("lunch", "how", "Question"):
            self.assertNotIn(word, "\n".join(logged.output))

    def test_a_damaged_file_never_stops_a_turn(self):
        for kept in ("{", "[]", '{"rules": 5}', '{"rules": [{"id": 1, "kind": "length"}, 7]}'):
            with self.subTest(kept):
                coach_store.rules_file().write_text(kept)
                self.assertIsNone(self.turn("What is rain?"))


class ADay(CoachCase):
    def test_a_made_up_day_of_forty_messages(self):
        self.now = coach_day.at("07:55")
        self.set(*coach_day.RULES)
        chats, given, fitting, spent, asked, everything = {}, [], [], [], [], []
        for clock, chat, said, answer, fits in coach_day.DAY:
            self.now = coach_day.at(clock)
            messages = chats.setdefault(chat, [])
            messages.append(user(said))
            began = time.perf_counter()
            turn = coach.heard(CONFIG, said, messages, now=self.now)
            everything.append(said)
            coach.hint(turn, lambda: (self.checked(), not any("died" in text for text in everything))[1], self.now)
            spoken = f"{answer} {coach_day.SPOKEN[turn.rule['id']]}" if turn.rule else answer
            question = coach.answered(turn, spoken, self.checked, self.now)
            spent.append((time.perf_counter() - began) * 1000)
            messages.append(reply(f"{spoken}\n\n{question}" if question else spoken))
            asked += [question] if question else []
            if turn.rule:
                given.append((clock, turn.rule["words"]))
                fitting.append(turn.rule["id"] in fits)
        numbers = {"messages": len(coach_day.DAY), "hints": len(given), "fit": sum(fitting), "care_checks": len(self.checks), "code_ms_median": round(statistics.median(spent), 2),
                   "code_ms_most": round(max(spent), 2)}
        if os.environ.get("COACH_NUMBERS"):
            print(json.dumps({"given": given, **numbers}, indent=1))
        self.assertEqual(len(coach_day.DAY), 40)
        self.assertEqual([clock for (clock, _), fits in zip(given, fitting) if not fits], [])
        self.assertLessEqual(len(given), 12, given)
        self.assertEqual(asked, [])
        self.assertFalse(self.asked_a_model.called)
        self.assertTrue(all(clock < "15:05" for clock, _ in given), given)


class Kept(CoachCase):
    def test_the_file_is_private_and_goes_with_the_last_rule(self):
        self.set(HOW)
        self.assertEqual(coach_store.rules_file().stat().st_mode & 0o777, 0o600)
        self.turn("My secret is a blue boat")
        self.assertNotIn("boat", coach_store.rules_file().read_text())
        coach_store.delete(1)
        self.assertFalse(coach_store.rules_file().exists())

    def test_the_routes_list_pause_and_delete(self):
        self.set(HOW, LUNCH)
        status, listed = coach_chat.answer("GET", [])
        self.assertEqual((status, [rule["rule"] for rule in listed["rules"]]), (200, [HOW, LUNCH]))
        self.assertFalse(coach_chat.answer("POST", ["1", "pause"])[1]["on"])
        self.assertTrue(coach_chat.answer("POST", ["1", "resume"])[1]["on"])
        self.assertEqual(coach_chat.answer("DELETE", ["1"])[0], 200)
        self.assertEqual((coach_chat.answer("DELETE", ["1"])[0], coach_chat.answer("POST", ["9", "pause"])[0]), (404, 404))
        self.assertEqual(coach_chat.answer("DELETE", []), (200, {"ok": True, "deleted": 1}))
        for method, rest in (("POST", []), ("PUT", ["1"]), ("GET", ["x"]), ("POST", ["1", "run"])):
            self.assertIsNone(coach_chat.answer(method, rest))

    def test_a_damaged_file_is_said_and_can_still_be_deleted(self):
        coach_store.rules_file().write_text("{")
        self.assertEqual(coach_chat.answer("GET", [])[0], 503)
        self.assertEqual(coach_chat.answer("DELETE", [])[0], 200)
        self.assertEqual(coach_chat.answer("GET", [])[1]["rules"], [])


if __name__ == "__main__":
    unittest.main()
