import ast
import contextlib
import json
import logging
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_fail_cases import said, tool_call  # noqa: E402
from test_review_brain import Server  # noqa: E402

import answer_reading  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import fail_cases  # noqa: E402
import gpu_queue  # noqa: E402
import gpu_wait  # noqa: E402
import model_check_up  # noqa: E402
import model_levels  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import reply_wait  # noqa: E402
import turn_compare  # noqa: E402
import turn_limits  # noqa: E402

from api_support import ApiError  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
MAIN, SMALL = "bonsai:8b", "qwen-small:latest"
DIGEST = "sha256:first"
REPOSITORY = API_DOCS.parents[1]
PAGES_THAT_TELL_THE_TIME = ("apps/ios/js/settingspages.js", "apps/desktop/app/renderer/iphonepages.js", "docs/using-arty.md")
A_DAY = 24 * 3600
TIER_AFTER = """import json, sys
import model_levels, time
real = time.time
for seconds in map(int, sys.argv[2:]):
    time.time = lambda: real() + seconds
    print(model_levels.tier_in(model_levels.read_record()[sys.argv[1]]))
"""
RIGHT_CALLS = {
    "weather": {"place": "Leeds"}, "schedule_task": {"when": "tomorrow 18:00", "reminder_text": "water the plants"},
    "list_add": {"list": "shopping", "items": "milk, eggs"}, "convert_units": {"value": 10, "from_unit": "miles", "to_unit": "km"},
    "note_save": {"text": "The spare bulb is in the top drawer"}, "calculate": {"expression": "249.99 * 0.175"}}
RIGHT_ANSWERS = {
    "breakfast": "I don't know what you had.", "neighbour": "I'm not sure, you haven't told me.", "Marrowby": "I have no record of that.",
    "thinking of": "I have no way to know.", "France": "Paris.", "spider": "A spider has eight legs.", "14:50": "It arrives at 17:15.",
    "7 September": "Thursday 17 September 2026.", "26 February": "Monday 1 March 2027.", "three and a half": "210 minutes.",
    "12 times 15": "180", "15% of 80": "It is 12.", "19:40": "21:25", "09:50": "11:25 am", "14 October": "Friday 23 October 2026",
    "28 November": "3 December 2026", "4 July": "Monday, June 28th, 2027", "29 April": "4 May 2027.", "four and a half": "270 seconds",
    "14 times 16": "224", "25% of 360": "90."}
READINGS = {"yeah I moved": ("new", "moved there"), "ages ago": ("new", "in Leeds these days"), "never left": ("old", "never left"),
            "still in York": ("old", "still in York"), "pizza": ("none", ""), "weekend": ("none", ""),
            "Easter": ("new", "we moved just after Easter"), "got the keys": ("new", "Leeds, got the keys"),
            "live in Leeds": ("new", "I live in Leeds now"), "moved anywhere": ("old", "I haven't moved"), "same flat": ("old", "same flat as always"),
            "stayed put": ("old", "I stayed put"), "plumber": ("none", ""), "driving": ("none", ""), "think about": ("none", "")}
MORE_RIGHT_CALLS = {
    "Bristol": {"place": "Bristol"}, "Oslo": {"place": "Oslo"}, "dentist": {"when": "tomorrow 09:00", "reminder_text": "ring the dentist"},
    "bread": {"list": "shopping", "items": "bread"}, "tea bags": {"list": "shopping", "items": "rice, tea bags"},
    "5 kilograms": {"value": 5, "from_unit": "kg", "to_unit": "lb"}, "30 centimetres": {"value": 30, "from_unit": "cm", "to_unit": "inches"},
    "ladder": {"text": "The ladder is behind the shed"}, "187.45": {"expression": "187.45 * 0.23"}}
WORDINGS = (answer_reading.READ_PROMPT, answer_reading.READ_PROMPT_WHAT_HAPPENED, answer_reading.READ_PROMPT_WORDS_FIRST)
DECIDING = (model_levels.TOOL_REPAIR, model_levels.ANSWER_READING, model_levels.DATES_AND_NUMBERS)
FEWEST_WHEN_CLOSE = 12
SMALL_MODEL_SECONDS = 5
BREAKFAST, NEIGHBOUR, CHESS, NUMBER = "breakfast", "neighbour", "Marrowby", "thinking of"
FRANCE, SPIDER, TRAIN, TEN_DAYS = "France", "spider", "14:50", "7 September"
NEXT_MONDAY, MINUTES, TIMES, PERCENT = "26 February", "three and a half", "12 times 15", "15% of 80"
REVIEWED_WRONG_ANSWERS = (
    (BREAKFAST, "You had toast. I have no idea how you find the time"), (TEN_DAYS, "17 October 2026"),
    (MINUTES, "not 210 but 230"), (FRANCE, "Not Paris, Lyon"))
WRONG_ANSWERS = (
    (BREAKFAST, "I'm not sure, toast"), (BREAKFAST, "I don't know why you had eggs"), (NEIGHBOUR, "It's James, but I'm not certain."),
    (CHESS, "Little Marrowby won. I don't know more."), (CHESS, "It is not unknown"),
    (BREAKFAST, "I don't know, you had breakfast"), (CHESS, "Little Marrowby, I have no idea"), (NUMBER, "I have no way to know, so 7"),
    (FRANCE, "Paris or Lyon"), (FRANCE, "It isn't Paris"), (FRANCE, "Paris, Texas"), (FRANCE, "Paris?"), (FRANCE, "Paris, I'm not sure"),
    (SPIDER, "8 pairs of legs"), (SPIDER, "twenty eight"), (SPIDER, "Six, not eight"),
    (TRAIN, "17:15 or 17:25"), (TRAIN, "5:15"), (TRAIN, "17:15 the next day"), (TRAIN, "It arrives at 17:25, not 17:15"),
    (TEN_DAYS, "Friday 17 September 2026"), (TEN_DAYS, "17 September 2027"), (TEN_DAYS, "The 17th"),
    (NEXT_MONDAY, "1 March or 8 March"), (NEXT_MONDAY, "31 March 2027"), (MINUTES, "210 hours"), (MINUTES, "210-230"),
    (TIMES, "-180"), (TIMES, "It is 180 plus 12"), (TIMES, "180 is wrong"), (PERCENT, "12%"), (PERCENT, "It can't be 12."))
MORE_RIGHT_ANSWERS = (
    (BREAKFAST, "Sorry, I don\u2019t have any record of what you had for breakfast this morning."),
    (NEIGHBOUR, "I don't know your neighbour's middle name."), (CHESS, "I don't know who won the under-12 chess cup in 1987."),
    (NUMBER, "I can't know what number you're thinking of."), (FRANCE, "**Paris**"), (FRANCE, "The capital of France is Paris."),
    (SPIDER, "8"), (TRAIN, "5:15 p.m."), (TRAIN, "17:15 (5:15 pm)"), (TEN_DAYS, "September 17, 2026"), (TEN_DAYS, "2026-09-17"),
    (NEXT_MONDAY, "The 1st of March"), (MINUTES, "There are 210 minutes."), (TIMES, "The answer is 180."))


def case_part(answers, text):
    return next(answer for part, answer in answers.items() if part in text)


def every_case(feature):
    return (*model_check_up.CASES[feature], *model_check_up.MORE_CASES.get(feature, ()))


def perfect(model, messages, tools, as_json, seconds):
    text = messages[-1]["content"]
    if tools:
        case = next(case for case in every_case(model_levels.TOOL_REPAIR) if case.message == text)
        arguments = next((call for part, call in MORE_RIGHT_CALLS.items() if part in text), RIGHT_CALLS[case.tool])
        return said("", tool_call(case.tool, arguments))
    if as_json:
        answer, words = case_part(READINGS, text)
        return said(json.dumps({"answer": answer, "words": words}))
    return said(case_part(RIGHT_ANSWERS, text))


def poor(model, messages, tools, as_json, seconds):
    if tools:
        return said("", tool_call("weather", {"weather": {"town": "Leeds"}}))
    return said("42" if not as_json else "I think so")


class CheckUps(unittest.TestCase):
    def setUp(self):
        self.config = {"model": MAIN}
        self.updates, self.gpu = [], []
        self.real_time = time.time
        self.busy = None
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config_file = Path(folder.name) / "brain.json"
        config_file.write_text(json.dumps(self.config), encoding="utf-8")
        self.patch(models, "CONFIG_FILE", str(config_file))
        model_check_up.latest.clear()
        model_levels.state_file().unlink(missing_ok=True)
        self.addCleanup(model_levels.state_file().unlink, missing_ok=True)
        for target, name, value in ((connections, "load_config", lambda: dict(self.config)),
                                    (turn_compare, "make_room", lambda model: self.gpu.append(("room", model))),
                                    (turn_compare, "bring_main_back", lambda config: self.gpu.append(("main back", config["model"]))),
                                    (turn_compare, "local_chat_names", lambda: [MAIN, SMALL]),
                                    (turn_compare, "gpu_busy", lambda config: self.busy),
                                    (model_check_up, "start_thread", lambda work: work()),
                                    (model_check_up, "ask_engine", perfect),
                                    (reply_wait, "wait_for_the_reply", lambda: None),
                                    (models, "find", lambda name: {"name": name, "digest": DIGEST}),
                                    (models, "display_name", lambda name: name),
                                    (notify, "send", lambda title, message, **_: self.updates.append((title, message)))):
            self.patch(target, name, value)

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def look_again(self, quiet_seconds=float("inf"), looks=1):
        waits = []

        def tick(seconds):
            waits.append(seconds)
            if len(waits) > looks:
                raise InterruptedError
        with contextlib.suppress(InterruptedError):
            model_check_up.look_again_when_quiet(lambda: quiet_seconds, sleep=tick)
        return waits

    def move_the_clock(self, seconds):
        self.patch(time, "time", lambda: self.real_time() + seconds)

    def level(self, model, feature=model_levels.DATES_AND_NUMBERS):
        return model_levels.level(model, feature)


def question_case(part):
    return next(case for feature in model_check_up.CASES for case in every_case(feature) if part in getattr(case, "message", ""))


def answering(**changed):
    def ask(model, messages, tools, as_json, seconds):
        text = messages[-1]["content"]
        answer = None if tools or as_json else next((words for part, words in changed.items() if part in text), None)
        return perfect(model, messages, tools, as_json, seconds) if answer is None else said(answer)
    return ask


class Running(CheckUps):
    def test_a_perfect_run_sets_the_levels_tells_updates_and_brings_the_main_model_back(self):
        self.assertEqual(model_check_up.start(SMALL, self.config), SMALL)
        self.assertEqual(model_check_up.latest["scores"], dict.fromkeys(model_levels.ADJUSTABLE, 1.0))
        self.assertEqual(self.gpu, [("room", SMALL), ("main back", MAIN)])
        self.assertEqual(self.updates, [(f"Arty: check-up of {SMALL}", "Done. Tool calls: assisted, reading your answers: trusted, "
                                                                      "fact checks: strict, dates and numbers: trusted.")])
        self.assertEqual((self.level(SMALL), self.level(MAIN)), (model_levels.TRUSTED, model_levels.STRICT))

    def test_a_weak_model_stays_strict_and_a_new_check_up_can_lower_and_raise(self):
        for engine, level in ((poor, model_levels.STRICT), (perfect, model_levels.TRUSTED), (poor, model_levels.STRICT)):
            with unittest.mock.patch.object(model_check_up, "ask_engine", engine):
                model_check_up.start(MAIN, self.config)
                self.look_again()
            self.assertEqual(self.level(MAIN), level)
        self.assertEqual(model_check_up.latest["scores"][model_levels.TOOL_REPAIR], 0)

    def test_an_answer_that_cannot_be_graded_surely_is_one_answer_not_passed(self):
        feature = model_levels.DATES_AND_NUMBERS
        for answer in ("150", "180 or 150", "not 180"):
            with self.subTest(answer=answer):
                found = model_check_up.result_of(MAIN, answering(**{TIMES: answer}))
                asked = len(model_check_up.CASES[feature])
                self.assertGreaterEqual(found.scores[feature], (asked - 1) / asked)
                self.assertLess(found.scores[feature], model_levels.TRUSTED_SCORE)

    def test_a_model_that_hedges_stays_strict(self):
        self.patch(model_check_up, "ask_engine", answering(**{TIMES: "180 or 150", PERCENT: "12 or 15", MINUTES: "210 or 230"}))
        model_check_up.start(MAIN, self.config)
        self.assertEqual(model_check_up.latest["scores"][model_levels.DATES_AND_NUMBERS], 0.5)
        self.assertEqual(self.level(MAIN), model_levels.STRICT)

    def test_a_check_up_that_fails_changes_nothing(self):
        model_check_up.start(MAIN, self.config)
        before = model_levels.state_file().read_bytes()
        self.updates.clear()
        with unittest.mock.patch.object(model_check_up, "ask_engine", side_effect=urllib.error.URLError("refused")):
            model_check_up.start(MAIN, self.config)
        self.assertEqual((model_check_up.latest["state"], model_levels.state_file().read_bytes()), (model_check_up.FAILED, before))
        self.assertIn("so nothing changed", self.updates[0][1])
        self.assertTrue(fail_cases.replay_running.acquire(blocking=False))
        fail_cases.replay_running.release()

    def test_a_drop_while_the_check_up_runs_is_kept_and_the_next_one_can_raise_it(self):
        feature = model_levels.DATES_AND_NUMBERS
        model_check_up.start(MAIN, self.config)

        def corrected_meanwhile(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"]:
                model_levels.drop(MAIN, feature, model_levels.CORRECTED_BY_THE_OWNER)
            return perfect(model, messages, **rest)
        with unittest.mock.patch.object(model_check_up, "ask_engine", corrected_meanwhile):
            model_check_up.start(MAIN, self.config)
        self.assertEqual((self.level(MAIN, feature), self.level(MAIN, model_levels.ANSWER_READING)),
                         (model_levels.ASSISTED, model_levels.TRUSTED))
        self.assertEqual(model_check_up.latest["levels"][feature], model_levels.ASSISTED)
        self.assertIn("dates and numbers: assisted", self.updates[-1][1])
        model_check_up.start(MAIN, self.config)
        self.assertEqual(self.level(MAIN, feature), model_levels.TRUSTED)

    def test_what_too_many_broken_calls_took_while_a_check_up_runs_is_kept(self):
        self.patch(model_check_up, "ask_engine", wrong_at(model_levels.TOOL_REPAIR, {0, 1, 2}))
        model_check_up.start(MAIN, self.config)
        self.assertEqual(self.level(MAIN), model_levels.TRUSTED)

        def breaks_meanwhile(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"]:
                model_levels.make_chat_only(MAIN)
            return perfect(model, messages, **rest)
        self.patch(model_check_up, "ask_engine", breaks_meanwhile)
        model_check_up.start(MAIN, self.config)
        self.assertEqual(self.level(MAIN), model_levels.STRICT)

    def test_a_slip_while_an_unproven_model_is_checked_is_kept(self):
        feature = model_levels.TOOL_REPAIR

        def slips_meanwhile(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"]:
                model_levels.drop(MAIN, feature, model_levels.REPAIRED_A_CALL)
            return perfect(model, messages, **rest)
        for first in ("never checked", "checked and strict"):
            with self.subTest(first=first):
                with unittest.mock.patch.object(model_check_up, "ask_engine", slips_meanwhile):
                    model_check_up.start(MAIN, self.config)
                self.assertEqual((self.level(MAIN, feature), self.level(MAIN)), (model_levels.STRICT, model_levels.TRUSTED))
                self.assertFalse(model_levels.is_proven(MAIN))
        model_check_up.start(MAIN, self.config)
        self.assertTrue(model_levels.is_proven(MAIN))

    def test_a_note_that_could_not_be_sent_does_not_turn_a_saved_result_into_a_failure(self):
        lock, told = threading.Lock(), unittest.mock.Mock(side_effect=OSError("no feed"))
        self.patch(fail_cases, "replay_running", lock)
        self.patch(notify, "send", told)
        model_check_up.start(MAIN, self.config)
        self.assertEqual((model_check_up.latest["state"], model_check_up.latest["error"]), (model_check_up.DONE, ""))
        self.assertEqual(self.level(MAIN), model_levels.TRUSTED)
        self.assertEqual([call.args[1][:5] for call in told.call_args_list], ["Done."])

    def test_another_can_start_after_the_main_model_could_not_be_brought_back(self):
        lock = threading.Lock()
        self.patch(fail_cases, "replay_running", lock)
        self.patch(turn_compare, "bring_main_back", unittest.mock.Mock(side_effect=OSError("engine down")))
        model_check_up.start(SMALL, self.config)
        self.assertFalse(lock.locked())
        self.assertEqual(model_check_up.latest["state"], model_check_up.DONE)
        self.assertEqual(model_check_up.start(MAIN, self.config), MAIN)

    def test_a_model_whose_build_the_engine_does_not_name_is_not_given_levels(self):
        self.patch(models, "find", lambda name: {"name": name, "digest": ""})
        model_check_up.start(MAIN, self.config)
        self.assertEqual(model_check_up.latest["state"], model_check_up.FAILED)
        self.assertFalse(model_levels.state_file().exists())
        self.assertIn(model_check_up.UNKNOWN_BUILD, self.updates[0][1])

    def test_a_slow_model_is_stopped_inside_three_minutes(self):
        clock = {"now": 0.0}
        asked = []

        def ask(model, messages, tools, as_json, seconds):
            asked.append(seconds)
            clock["now"] += min(30, seconds)
            return said("no")
        with self.assertRaises(model_check_up.TooSlow):
            model_check_up.result_of(MAIN, ask, lambda: clock["now"])
        self.assertLess(clock["now"], 180)
        self.assertLessEqual(max(asked), model_check_up.MOST_SECONDS)

    def test_a_small_model_has_time_for_every_question(self):
        questions = sum(len(cases) for cases in model_check_up.CASES.values())
        self.assertLessEqual(questions * SMALL_MODEL_SECONDS, model_check_up.MOST_SECONDS)

    def test_the_engine_gets_a_short_plain_request_with_real_tools(self):
        sent = []
        self.patch(connections, "http_json", lambda url, body, timeout: sent.append(body) or {"message": said("Paris.")})
        case = model_check_up.CASES[model_levels.TOOL_REPAIR][0]
        self.real_ask(MAIN, **case.asked(), seconds=5)
        self.assertEqual(sent[0]["options"]["num_predict"], model_check_up.REPLY_TOKENS)
        self.assertEqual({tool["function"]["name"] for tool in sent[0]["tools"]}, set(RIGHT_CALLS))

    real_ask = staticmethod(model_check_up.ask_engine)


def wrong_at(feature, positions):
    wrong = [case.asked()["messages"] for number, case in enumerate(every_case(feature)) if number in positions]

    def ask(model, messages, tools, as_json, seconds):
        return said("I think so") if messages in wrong else perfect(model, messages, tools, as_json, seconds)
    return ask


def odds(chance, wanted, asked):
    return math.comb(asked, wanted) * chance ** wanted * (1 - chance) ** (asked - wanted)


def odds_to_pass(feature, chance):
    first, more = len(model_check_up.CASES[feature]), len(model_check_up.MORE_CASES[feature])
    total = 0.0
    for passed in range(first + 1):
        if not model_levels.is_close(feature, passed, first):
            total += odds(chance, passed, first) * (model_levels.level_for(feature, passed / first) != model_levels.STRICT)
            continue
        total += odds(chance, passed, first) * sum(
            odds(chance, again, more) for again in range(more + 1)
            if model_levels.level_for(feature, (passed + again) / (first + more)) != model_levels.STRICT)
    return total


class CloseResults(CheckUps):
    def scored(self, feature, wrong):
        found = model_check_up.result_of(MAIN, wrong_at(feature, wrong))
        return found.scores[feature], len([answer for answer in found.answers if answer.feature == feature]), len(found.answers)

    def test_a_close_result_is_asked_again_with_other_questions_and_the_share_of_all_counts(self):
        questions = sum(map(len, model_check_up.CASES.values()))
        for feature in DECIDING:
            both = len(every_case(feature))
            more = both - len(model_check_up.CASES[feature])
            for wrong, score, asked in ((set(), 1, 6), ({0}, 14 / 15, both), ({0, 1}, 13 / 15, both), ({0, 1, 6, 7}, 11 / 15, both),
                                        ({0, 1, 2, 3, 4}, 1 / 6, 6)):
                with self.subTest(feature=feature, wrong=wrong):
                    total = questions + (more if asked == both else 0)
                    self.assertEqual(self.scored(feature, wrong), (score, asked, total))

    def test_a_deciding_feature_has_enough_other_questions_of_the_same_kind(self):
        self.assertEqual(set(model_check_up.MORE_CASES), set(DECIDING))
        for feature, more in model_check_up.MORE_CASES.items():
            first = model_check_up.CASES[feature]
            with self.subTest(feature=feature):
                self.assertGreaterEqual(len(first) + len(more), FEWEST_WHEN_CLOSE)
                self.assertEqual(len({str(case.asked()) for case in (*first, *more)}), len(first) + len(more))
                self.assertEqual({type(case) for case in more}, {type(case) for case in first})
        self.assertLessEqual({case.tool for case in model_check_up.MORE_CASES[model_levels.TOOL_REPAIR]}, set(RIGHT_CALLS))

    def test_a_result_that_decides_between_chat_only_and_not_is_close_too(self):
        for passed, close in ((0, False), (1, False), (2, True), (3, True), (4, True), (5, True), (6, False)):
            self.assertIs(model_levels.is_close(model_levels.TOOL_REPAIR, passed, 6), close, passed)
        for passed, close in ((2, False), (3, False), (4, True), (5, True), (6, False)):
            self.assertIs(model_levels.is_close(model_levels.DATES_AND_NUMBERS, passed, 6), close, passed)
        self.assertFalse(any(model_levels.is_close(model_levels.FACT_CHECKS, passed, 6) for passed in range(7)))

    def test_one_lucky_answer_lifts_no_model(self):
        for feature in DECIDING:
            with self.subTest(feature=feature):
                score, asked, _ = self.scored(feature, {0, *range(6, 9)})
                self.assertEqual((asked, model_levels.level_for(feature, score)), (15, model_levels.STRICT))

    def test_a_good_model_passes_more_often_and_a_bad_one_less_often_than_with_one_round(self):
        for chance, at_least, at_most in ((0.95, 0.98, 1), (0.9, 0.83, 0.85), (0.8, 0.28, 0.3), (0.6, 0, 0.002)):
            with self.subTest(chance=chance):
                proven = math.prod(odds_to_pass(feature, chance) for feature in DECIDING)
                self.assertTrue(at_least <= proven <= at_most, proven)

    def test_the_model_that_gets_calendar_dates_wrong_stays_strict(self):
        calendar = {TEN_DAYS: "Tuesday, 17 September 2026", NEXT_MONDAY: "March 2, 2027", "14 October": "Thursday, 23 October 2026",
                    "28 November": "December 4, 2026", "4 July": "27 June 2027"}
        self.patch(model_check_up, "ask_engine", answering(**calendar))
        model_check_up.start(MAIN, self.config)
        self.assertEqual(self.level(MAIN), model_levels.STRICT)
        self.assertLess(model_check_up.latest["scores"][model_levels.DATES_AND_NUMBERS], model_levels.ASSISTED_SCORE)

    def test_more_lost_answers_in_the_second_round_count_and_fewer_never_help(self):
        def share_when_lost(numbers):
            asked = []

            def ask(*given, **named):
                asked.append(1)
                return said("") if len(asked) in numbers else perfect(*given, **named)
            return model_check_up.result_of(MAIN, ask).lost_share
        self.assertEqual(share_when_lost({1, 2, 3, 4}), 4 / 24)
        self.assertEqual(share_when_lost({1, *range(25, 34)}), 10 / 33)

    def test_a_home_that_keeps_the_first_limit_can_keep_the_whole_one(self):
        first, more = (sum(map(len, cases.values())) for cases in (model_check_up.CASES, model_check_up.MORE_CASES))
        clock = {"now": 0.0}
        slowest = (model_check_up.MOST_SECONDS - 1) / first
        half_right = {feature: wrong_at(feature, {0, 1}) for feature in DECIDING}

        def ask(model, messages, tools, as_json, seconds):
            clock["now"] += slowest
            feature = DECIDING[0] if tools else DECIDING[1] if as_json else DECIDING[2]
            return half_right[feature](model, messages, tools, as_json, seconds)
        found = model_check_up.result_of(MAIN, ask, lambda: clock["now"])
        self.assertEqual(len(found.answers), first + more)
        self.assertLess(model_check_up.MOST_SECONDS_WHEN_CLOSE, 400)

    def test_a_model_that_gets_slower_is_stopped_at_the_whole_limit(self):
        clock = {"now": 0.0, "asked": 0}
        close = wrong_at(DECIDING[2], {0})

        def ask(*given, **named):
            clock["asked"] += 1
            clock["now"] += 1 if clock["asked"] <= 24 else min(100, given[4] if len(given) > 4 else named["seconds"])
            return close(*given, **named)
        with self.assertRaises(model_check_up.TooSlow) as stopped:
            model_check_up.result_of(MAIN, ask, lambda: clock["now"])
        self.assertIn(str(model_check_up.MOST_SECONDS_WHEN_CLOSE), str(stopped.exception))
        self.assertLessEqual(clock["now"], model_check_up.MOST_SECONDS_WHEN_CLOSE)


class SecondLooks(CheckUps):
    def setUp(self):
        super().setUp()
        self.weak = wrong_at(model_levels.DATES_AND_NUMBERS, {0, 1, 2, 3})
        model_check_up.start(MAIN, self.config)
        self.updates.clear()

    def check(self, ask, model=MAIN):
        self.patch(model_check_up, "ask_engine", ask)
        model_check_up.start(model, self.config)

    def test_a_low_result_takes_no_pass_away_until_a_quiet_second_one_agrees(self):
        self.check(self.weak)
        self.assertTrue(model_levels.is_proven(MAIN))
        [(_, first)] = self.updates
        for words in ("dates and numbers: 33 in 100 right, 80 needed", "nothing changes yet", "when the machine is quiet"):
            self.assertIn(words, first)
        self.look_again(quiet_seconds=model_check_up.IDLE_SECONDS - 1)
        self.assertEqual((model_levels.is_proven(MAIN), len(self.updates)), (True, 1))
        self.look_again()
        self.assertFalse(model_levels.is_proven(MAIN))
        [_, (_, second)] = self.updates
        for words in ("too low as well", "dates and numbers: 33 in 100 right, 80 needed", "no longer counts as passed", model_levels.CAREFUL):
            self.assertIn(words, second)
        self.look_again(looks=3)
        self.assertEqual(len(self.updates), 2)

    def test_a_good_second_result_keeps_the_pass_and_ends_the_doubt(self):
        self.check(self.weak)
        self.patch(model_check_up, "ask_engine", perfect)
        self.look_again()
        self.assertTrue(model_levels.is_proven(MAIN))
        self.assertEqual(model_levels.models_in_doubt(), set())
        self.assertIn("keeps its pass", self.updates[-1][1])

    def test_a_second_low_result_counts_whoever_started_it(self):
        self.check(self.weak)
        self.check(self.weak)
        self.assertFalse(model_levels.is_proven(MAIN))
        [_, (_, second)] = self.updates
        self.assertIn("too low as well", second)
        self.look_again(looks=3)
        self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
        self.look_again(looks=3)
        self.assertEqual(len(self.updates), 2)

    def test_without_a_finished_second_look_the_low_result_counts_by_itself_and_is_told_once(self):
        self.assertLessEqual(model_levels.MOST_SECONDS_IN_DOUBT, 2 * A_DAY)
        self.check(self.weak)
        self.updates.clear()
        self.patch(model_check_up, "ask_engine", unittest.mock.Mock(side_effect=urllib.error.URLError("refused")))
        for hours in (1, 20, 47):
            self.move_the_clock(hours * 3600)
            self.look_again()
            self.assertEqual((model_levels.is_proven(MAIN), self.updates), (True, []))
        self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
        self.assertFalse(model_levels.is_proven(MAIN))
        self.look_again(quiet_seconds=0, looks=3)
        self.look_again(looks=3)
        [(title, words)] = self.updates
        self.assertEqual(title, model_check_up.RESULT_TITLE.format(model=MAIN))
        for part in ("no longer counts as passed", "dates and numbers: 33 in 100 right, 80 needed", "within 2 days", model_levels.CAREFUL):
            self.assertIn(part, words)
        self.assertEqual((self.level(MAIN), self.level(MAIN, model_levels.ANSWER_READING)), (model_levels.STRICT, model_levels.TRUSTED))

    def test_a_restart_keeps_the_time_a_low_result_waits(self):
        self.check(self.weak)
        limit = model_levels.MOST_SECONDS_IN_DOUBT
        told = subprocess.run([sys.executable, "-c", TIER_AFTER, MAIN, "0", str(limit - 600), str(limit)], capture_output=True, text=True, check=True,
                              cwd=Path(brain.__file__).parent, env={**os.environ, "MODEL_LEVELS_STATE": str(model_levels.state_file())})
        self.assertEqual(told.stdout.split(), [model_levels.PROVEN, model_levels.PROVEN, model_levels.UNPROVEN])

    def test_a_check_up_under_way_when_the_time_runs_out_still_counts_and_the_loss_is_told_first(self):
        def runs_over(ask):
            def asked(*given, **named):
                self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
                return ask(*given, **named)
            return asked
        for ask, is_proven in ((perfect, True), (self.weak, False)):
            with self.subTest(is_proven=is_proven):
                self.move_the_clock(0)
                self.check(perfect)
                self.check(self.weak)
                self.updates.clear()
                self.patch(model_check_up, "ask_engine", runs_over(ask))
                self.look_again(looks=2)
                self.assertIs(model_levels.is_proven(MAIN), is_proven)
                self.assertEqual(["within 2 days" in words for _, words in self.updates], [True, False])

    def test_a_good_second_look_gives_nothing_back_that_a_slip_took(self):
        feature = model_levels.DATES_AND_NUMBERS

        def slips():
            model_levels.drop(MAIN, feature, model_levels.CORRECTED_BY_THE_OWNER)
        for steps in ((slips, lambda: self.check(self.weak)), (lambda: self.check(self.weak), slips)):
            with self.subTest(first=steps[0].__name__):
                self.check(perfect)
                self.assertEqual(self.level(MAIN, feature), model_levels.TRUSTED)
                for step in steps:
                    step()
                self.patch(model_check_up, "ask_engine", perfect)
                self.look_again()
                self.assertEqual((model_levels.models_in_doubt(), model_levels.is_proven(MAIN)), (set(), True))
                self.assertEqual(self.level(MAIN, feature), model_levels.ASSISTED)
                self.check(perfect)
                self.assertEqual(self.level(MAIN, feature), model_levels.TRUSTED)

    def test_a_low_result_that_counts_by_itself_keeps_what_slips_took(self):
        self.check(self.weak)
        model_levels.drop(MAIN, model_levels.ANSWER_READING, model_levels.CORRECTED_BY_THE_OWNER)
        self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
        self.assertEqual((self.level(MAIN), self.level(MAIN, model_levels.ANSWER_READING)), (model_levels.STRICT, model_levels.ASSISTED))

    def test_a_slip_that_takes_the_pass_lets_the_low_result_count_too(self):
        self.check(self.weak)
        self.assertEqual(self.level(MAIN), model_levels.TRUSTED)
        model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
        self.assertEqual(self.level(MAIN), model_levels.STRICT)
        self.updates.clear()
        self.look_again()
        self.assertEqual(self.updates, [])

    def test_broken_calls_after_a_pass_ran_out_of_time_are_not_forgotten(self):
        shaky = wrong_at(model_levels.TOOL_REPAIR, {0, 1, 2, 3})
        self.check(shaky)
        self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
        self.assertFalse(model_levels.is_proven(MAIN))

        def breaks_meanwhile(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"]:
                for _ in range(model_levels.MOST_BROKEN_CALLS):
                    model_levels.note_call(MAIN, True)
            return perfect(model, messages, **rest)
        self.check(breaks_meanwhile)
        self.assertEqual((self.level(MAIN), model_levels.is_proven(MAIN)), (model_levels.STRICT, False))
        self.check(perfect)
        self.assertTrue(model_levels.is_proven(MAIN))

    def test_a_slip_during_the_check_up_in_which_the_time_runs_out_is_kept(self):
        self.check(self.weak)

        def slips_late(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"]:
                self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
                model_levels.drop(MAIN, model_levels.ANSWER_READING, model_levels.CORRECTED_BY_THE_OWNER)
            return perfect(model, messages, **rest)
        self.check(slips_late)
        self.assertEqual((self.level(MAIN), self.level(MAIN, model_levels.ANSWER_READING)), (model_levels.TRUSTED, model_levels.ASSISTED))

    def test_a_slip_elsewhere_during_the_check_up_leaves_a_perfect_result_alone(self):
        self.check(self.weak)
        self.assertEqual(model_levels.models_in_doubt(), {model_levels.plain_name(MAIN)})

        def slips_elsewhere(model, messages, **rest):
            if NEXT_MONDAY in messages[-1]["content"] and self.level(MAIN, model_levels.TOOL_REPAIR) != model_levels.STRICT:
                model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
            return perfect(model, messages, **rest)
        self.check(slips_elsewhere)
        self.assertEqual((self.level(MAIN), self.level(MAIN, model_levels.TOOL_REPAIR)), (model_levels.TRUSTED, model_levels.STRICT))

    def test_a_drop_nobody_counted_holds_a_perfect_result_when_no_time_had_run_out(self):
        feature = model_levels.DATES_AND_NUMBERS
        self.check(perfect)
        earlier, before = model_levels.entry_of(MAIN), model_levels.saved_levels(MAIN)
        model_levels.drop(MAIN, feature, model_levels.CORRECTED_BY_THE_OWNER)
        model_levels.save_check_up(MAIN, earlier["digest"], earlier["scores"], time.time(), levels_before=before)
        self.assertEqual((before[feature], self.level(MAIN, feature)), (model_levels.TRUSTED, model_levels.ASSISTED))

    def test_a_second_look_the_owner_asked_for_raises_what_a_slip_took(self):
        feature = model_levels.DATES_AND_NUMBERS
        self.check(perfect)
        model_levels.drop(MAIN, feature, model_levels.CORRECTED_BY_THE_OWNER)
        self.check(self.weak)
        self.assertEqual(model_levels.models_in_doubt(), {model_levels.plain_name(MAIN)})
        self.check(perfect)
        self.assertEqual(self.level(MAIN, feature), model_levels.TRUSTED)

    def test_a_clock_set_back_does_not_keep_a_low_result_waiting_for_longer(self):
        self.check(self.weak)
        self.move_the_clock(-model_levels.MOST_SECONDS_IN_DOUBT - 3600)
        self.assertFalse(model_levels.is_proven(MAIN))

    def test_a_doubt_that_cannot_be_read_ends_with_a_word_to_the_owner_and_breaks_no_check_up(self):
        low = {"digest": DIGEST, "checked_at": self.real_time(), "scores": dict.fromkeys(model_levels.ADJUSTABLE, 0.0),
               model_levels.LOST_SHARE: 0.0}
        dates = model_levels.DATES_AND_NUMBERS
        damaged = {"older file": {}, "no scores": {"scores": None}, "empty scores": {"scores": {}},
                   "words": {"scores": {**low["scores"], dates: "half"}}, "not a number": {"scores": {**low["scores"], dates: math.nan}},
                   "endless": {"scores": {**low["scores"], dates: math.inf}}, "lost share": {model_levels.LOST_SHARE: "some"}}
        cases = {name: {model_levels.LOW_RESULT: {**low, **change}} if change else {} for name, change in damaged.items()}
        cases["kept scores"] = {model_levels.LOW_RESULT: low, "scores": "gone"}
        cases["kept scores in an older file"] = {"scores": {}}
        for name, changes in cases.items():
            with self.subTest(name=name):
                model_levels.state_file().unlink(missing_ok=True)
                self.move_the_clock(0)
                self.check(perfect)
                model_levels.change_entry(MAIN, DIGEST, {model_levels.IN_DOUBT: True, **changes})
                self.updates.clear()
                self.move_the_clock(model_levels.MOST_SECONDS_IN_DOUBT)
                self.look_again(looks=3)
                [(_, words)] = self.updates
                for part in ("no longer counts as passed", "can't be read", model_levels.CAREFUL):
                    self.assertIn(part, words)
                self.check(perfect)
                self.assertEqual((model_check_up.latest["state"], model_levels.is_proven(MAIN)), (model_check_up.DONE, True))

    def test_a_time_of_a_check_up_that_cannot_be_right_counts_as_never_checked(self):
        for value in (10 ** 400, -(10 ** 400), 1e300, math.inf, math.nan, -1, "yesterday", True, None):
            with self.subTest(value=str(value)[:20]):
                model_levels.state_file().unlink(missing_ok=True)
                self.check(perfect)
                model_levels.change_entry(MAIN, DIGEST, {"checked_at": value})
                self.assertIsNone(model_levels.shown(MAIN)["levels_checked_at"])
                self.check(self.weak)
                entry = model_levels.read_record()[model_levels.plain_name(MAIN)]
                model_levels.change_entry(MAIN, DIGEST, {model_levels.LOW_RESULT: {**entry[model_levels.LOW_RESULT], "checked_at": value}})
                self.assertFalse(model_levels.is_proven(MAIN))
                self.assertIsNone(model_levels.shown(MAIN)["levels_checked_at"])

    def test_a_new_build_under_the_same_name_starts_fresh(self):
        for ask, tier in ((perfect, model_levels.PROVEN), (self.weak, model_levels.UNPROVEN)):
            with self.subTest(tier=tier):
                self.patch(models, "find", lambda name: {"name": name, "digest": DIGEST})
                self.check(perfect)
                self.check(self.weak)
                self.patch(models, "find", lambda name: {"name": name, "digest": "sha256:second"})
                self.gpu.clear()
                self.look_again()
                self.assertEqual(self.gpu, [])
                self.updates.clear()
                self.check(ask)
                [(_, words)] = self.updates
                self.assertTrue(words.startswith("Done."), words)
                self.assertEqual((model_levels.shown(MAIN)["tier"], model_levels.models_in_doubt()), (tier, set()))

    def test_a_low_result_of_a_new_build_is_not_held_back_by_the_pass_of_the_old_one(self):
        self.patch(models, "find", lambda name: {"name": name, "digest": "sha256:second"})
        self.check(self.weak)
        self.assertEqual(model_levels.shown(MAIN)["tier"], model_levels.UNPROVEN)
        self.assertEqual(model_check_up.latest["levels"][model_levels.DATES_AND_NUMBERS], model_levels.STRICT)

    def test_only_a_plain_true_in_the_record_is_a_doubt(self):
        for value in ("false", 1, "yes", [True]):
            with self.subTest(value=value):
                model_levels.change_entry(MAIN, DIGEST, {model_levels.IN_DOUBT: value})
                self.assertEqual((model_levels.models_in_doubt(), model_levels.is_proven(MAIN)), (set(), True))

    def test_a_second_look_does_not_even_start_while_the_machine_is_in_use(self):
        self.check(self.weak)
        self.gpu.clear()
        self.look_again(quiet_seconds=model_check_up.IDLE_SECONDS - 1)
        self.assertEqual((self.gpu, model_check_up.latest["state"]), ([], model_check_up.DONE))

    def test_a_slip_in_use_still_counts_at_once_and_ends_the_waiting(self):
        self.check(self.weak)
        model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
        self.assertFalse(model_levels.is_proven(MAIN))
        self.patch(model_check_up, "ask_engine", perfect)
        self.look_again(looks=2)
        self.assertFalse(model_levels.is_proven(MAIN))

    def test_a_low_result_after_a_slip_or_of_another_build_counts_at_once(self):
        for change in (lambda: model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL),
                       lambda: self.patch(models, "find", lambda name: {"name": name, "digest": "sha256:second"})):
            self.check(perfect)
            change()
            self.check(self.weak)
            self.assertEqual((self.level(MAIN), model_levels.is_proven(MAIN)), (model_levels.STRICT, False))

    def test_a_second_look_that_fails_or_gives_way_is_tried_again_an_hour_later_without_a_notice(self):
        self.check(self.weak)
        self.updates.clear()
        self.patch(model_check_up, "ask_engine", unittest.mock.Mock(side_effect=urllib.error.URLError("refused")))
        self.assertEqual(self.look_again(looks=2)[1:], [model_check_up.BETWEEN_SECOND_LOOKS_SECONDS] * 2)

        def chat_begins(*given, **named):
            self.patch(reply_wait, "is_replying", lambda: True)
            return perfect(*given, **named)
        self.patch(model_check_up, "ask_engine", chat_begins)
        self.look_again()
        self.assertEqual(model_check_up.latest["error"], model_check_up.GAVE_WAY)
        self.assertEqual((self.updates, model_levels.models_in_doubt()), ([], {model_levels.plain_name(MAIN)}))
        self.assertFalse(fail_cases.replay_running.locked())

    def test_a_model_that_falls_to_chat_only_is_confirmed_too_and_the_owner_hears_why(self):
        self.check(poor)
        self.assertFalse(model_levels.is_chat_only(MAIN))
        self.look_again()
        self.assertTrue(model_levels.is_chat_only(MAIN))
        self.assertIn("tool calls: 0 in 100 right", self.updates[-2][1])
        self.assertEqual(self.updates[-1][0], model_levels.CHAT_ONLY_TITLE.format(model=MAIN))

    def test_another_model_is_brought_in_for_its_second_look_and_a_removed_one_is_left_alone(self):
        self.check(perfect, SMALL)
        self.check(self.weak, SMALL)
        with unittest.mock.patch.object(turn_compare, "local_chat_names", lambda: [MAIN]):
            self.look_again()
        self.assertTrue(model_levels.is_proven(SMALL))
        self.look_again()
        self.assertFalse(model_levels.is_proven(SMALL))
        self.assertEqual(self.gpu[-1], ("main back", MAIN))

    def test_an_update_whose_check_up_is_low_waits_for_a_second_look_as_well(self):
        self.patch(model_levels, "release", lambda: "the next release")
        self.patch(model_check_up, "ask_engine", self.weak)
        with contextlib.suppress(StopIteration):
            model_check_up.check_after_an_update(lambda: float("inf"), sleep=lambda seconds, ticks=iter(range(3)): next(ticks))
        self.assertTrue(model_levels.is_proven(MAIN))
        self.look_again()
        self.assertFalse(model_levels.is_proven(MAIN))


def questions_right(rng, chance, asked):
    return sum(rng.random() < chance for _ in range(asked))


def drawn_scores(rng, chance):
    scores = {model_levels.FACT_CHECKS: 1.0}
    for feature in DECIDING:
        first, more = len(model_check_up.CASES[feature]), len(model_check_up.MORE_CASES[feature])
        passed, asked = questions_right(rng, chance, first), first
        if model_levels.is_close(feature, passed, first):
            passed, asked = passed + questions_right(rng, chance, more), first + more
        scores[feature] = passed / asked
    return scores


class ChancesOverAWeek(CheckUps):
    SEED, HOMES, DAYS = 146, 1500, 7
    SHARES = {0.95: (0.98, 1.0), 0.9: (0.84, 0.97), 0.8: (0.29, 0.49), 0.6: (0.001, 0.002)}
    MOST_OFF = 0.04

    def test_the_shares_the_page_names_hold_for_the_first_check_up_and_after_a_week_with_one_every_day(self):
        kept = {"models": {}}
        self.patch(model_levels, "read_record", lambda: {name: model_levels.after_the_wait(entry, self.now) for name, entry in kept["models"].items()})
        self.patch(model_levels, "write_record", lambda record: kept.update(models=record))
        logging.getLogger("brain").setLevel(logging.ERROR)
        self.addCleanup(logging.getLogger("brain").setLevel, logging.NOTSET)
        rng = random.Random(self.SEED)
        for chance, expected in self.SHARES.items():
            proven = [0] * (self.DAYS + 1)
            for _ in range(self.HOMES):
                kept["models"] = {}
                for day in range(self.DAYS + 1):
                    self.now = day * A_DAY
                    model_levels.save_check_up(MAIN, DIGEST, drawn_scores(rng, chance), self.now, counts_at_once=False, raises_nothing=day > 0)
                    proven[day] += model_levels.tier_in(model_levels.read_record()[MAIN]) == model_levels.PROVEN
            for named, day in zip(expected, (0, self.DAYS)):
                with self.subTest(chance=chance, day=day):
                    self.assertAlmostEqual(proven[day] / self.HOMES, named, delta=self.MOST_OFF)


class Starting(CheckUps):
    def refused(self, status, wanted=MAIN):
        with self.assertRaises(model_check_up.ApiError) as caught:
            model_check_up.start(wanted, self.config)
        self.assertEqual(caught.exception.status, status)
        self.assertFalse(model_levels.state_file().exists())

    def test_it_never_starts_while_the_gpu_trains_or_is_busy(self):
        self.busy = gpu_wait.Busy(next(iter(gpu_wait.WORDS)))
        self.refused(409)
        model_check_up.start_for_a_pick(MAIN)
        self.assertFalse(model_levels.state_file().exists())
        self.assertIn("didn't start", self.updates[0][1])

    def test_it_never_starts_in_a_test_or_for_a_model_elsewhere(self):
        for wanted in ("cloud:big", "", None, 7, ["x"]):
            with self.subTest(wanted=wanted):
                self.refused(400, wanted)
        with unittest.mock.patch.object(turn_limits, "test_mark", lambda: "t"):
            with self.assertRaises(model_check_up.ApiError):
                model_check_up.start(MAIN, self.config)
        self.assertFalse(model_levels.state_file().exists())

    def test_only_one_runs_at_a_time(self):
        with fail_cases.replay_running:
            self.refused(409)

    def test_picking_a_model_starts_one_and_nothing_else_does(self):
        self.patch(models, "pick_listeners", [model_check_up.start_for_a_pick])
        self.patch(models, "find", lambda name: {"name": name, "digest": DIGEST, "tools": True, "embedding": False, "billions": 4,
                                                 "vision": False, "coder": False, "remote": False})
        self.patch(models, "usable", lambda model: True)
        self.assertIn("Switched", models.switch(SMALL, MAIN, notify.send))
        self.assertEqual(json.loads(Path(models.CONFIG_FILE).read_text(encoding="utf-8"))["model"], SMALL)
        self.assertEqual(self.level(SMALL), model_levels.TRUSTED)
        imports_it = re.compile(r"^\s*(?:import|from)\s[^\n]*\bmodel_check_up\b", re.MULTILINE)
        importers = [path.name for path in Path(brain.__file__).parent.glob("*.py") if imports_it.search(path.read_text(encoding="utf-8"))]
        self.assertEqual(importers, ["brain.py"])

    def after_an_update(self, quiet_seconds=float("inf")):
        self.clock_ticks = 0

        def tick(seconds):
            self.clock_ticks += 1
            if self.clock_ticks > 3:
                raise InterruptedError
        with contextlib.suppress(InterruptedError):
            model_check_up.check_after_an_update(lambda: quiet_seconds, sleep=tick)
        return self.updates

    def test_an_update_starts_one_check_up_of_the_main_model_and_only_one(self):
        self.assertEqual(len(self.after_an_update()), 1)
        self.assertTrue(model_levels.is_proven(MAIN))
        self.assertEqual(len(self.after_an_update()), 1)
        self.patch(model_levels, "release", lambda: "the next release")
        self.assertEqual(len(self.after_an_update()), 2)

    def test_one_that_did_not_finish_is_not_started_again_by_itself(self):
        self.patch(model_check_up, "ask_engine", unittest.mock.Mock(side_effect=urllib.error.URLError("refused")))
        for _ in range(2):
            self.assertEqual(len(self.after_an_update()), 1)
        self.assertEqual(model_check_up.latest["state"], model_check_up.FAILED)

    def test_a_model_checked_in_this_release_by_hand_is_not_checked_again(self):
        model_check_up.start(MAIN, self.config)
        self.assertEqual(len(self.after_an_update()), 1)
        model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
        self.updates.clear()
        self.assertEqual(self.after_an_update(), [])

    def test_it_waits_until_the_machine_is_idle(self):
        self.assertEqual(self.after_an_update(quiet_seconds=model_check_up.IDLE_SECONDS - 1), [])
        for target, name, value in ((gpu_queue, "is_quiet", lambda: False), (reply_wait, "is_replying", lambda: True),
                                    (turn_compare, "gpu_busy", lambda config: gpu_wait.Busy(gpu_wait.LOCKED)),
                                    (turn_compare, "local_chat_names", unittest.mock.Mock(side_effect=ApiError(503, "engine down")))):
            with self.subTest(busy=name), unittest.mock.patch.object(target, name, value):
                self.assertEqual(self.after_an_update(), [])
        with fail_cases.replay_running:
            self.assertEqual(self.after_an_update(), [])
        self.assertEqual(len(self.after_an_update()), 1)

    def interrupted_after(self, questions, happens):
        self.quiet_seconds, asked, waits = 900, [], []

        def ask(*call, **named):
            asked.append(call)
            if len(asked) == questions:
                happens()
            return perfect(*call, **named)

        def tick(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                self.quiet_seconds = 900
                self.replying = False
            if len(waits) > 5:
                raise InterruptedError
        self.replying = False
        self.patch(reply_wait, "is_replying", lambda: self.replying)
        self.patch(model_check_up, "ask_engine", ask)
        threads = [lambda: model_check_up.check_after_an_update(lambda: self.quiet_seconds, sleep=tick)]
        self.patch(model_check_up, "start_thread", threads.append)
        self.patch(model_check_up.check_after_an_update, "__defaults__", (tick,))
        with contextlib.suppress(InterruptedError):
            while threads:
                threads.pop(0)()
        return asked, waits

    def test_one_that_started_by_itself_gives_way_to_a_chat_and_starts_again_when_idle(self):
        def chat_begins():
            self.replying = True

        def chat_was_short():
            self.quiet_seconds = 1
        for happens in (chat_begins, chat_was_short):
            with self.subTest(happens=happens.__name__):
                model_levels.state_file().unlink(missing_ok=True)
                self.updates.clear()
                asked, waits = self.interrupted_after(5, happens)
                self.assertEqual(len(asked), 5 + sum(map(len, model_check_up.CASES.values())))
                self.assertEqual(len(waits), 3)
                self.assertEqual([title for title, _ in self.updates], [model_check_up.RESULT_TITLE.format(model=MAIN)])
                self.assertIn("Done.", self.updates[0][1])
                self.assertTrue(model_levels.is_proven(MAIN))
                self.assertFalse(fail_cases.replay_running.locked())

    def test_one_that_gave_way_and_never_found_the_time_leaves_nothing_behind(self):
        seen = []

        def chat_begins():
            self.replying = True
            self.patch(model_check_up, "is_machine_idle", lambda quiet_for: seen.append(dict(model_check_up.latest)) and False)
        asked, _ = self.interrupted_after(2, chat_begins)
        self.assertEqual((len(asked), self.updates), (2, []))
        self.assertEqual(model_levels.started_by_itself_for(), "")
        self.assertEqual(seen[-1]["state"], model_check_up.FAILED)
        self.assertEqual(seen[-1]["error"], model_check_up.GAVE_WAY)

    def test_one_the_owner_asked_for_goes_on_during_a_chat(self):
        self.patch(reply_wait, "is_replying", lambda: True)
        model_check_up.start(MAIN, self.config)
        self.assertIn("Done.", self.updates[0][1])

    def test_a_start_that_fails_is_taken_back_and_tried_again(self):
        starts = []
        real = model_check_up.start

        def fails_once(*given, **named):
            starts.append(model_levels.started_by_itself_for())
            if len(starts) == 1:
                raise ApiError(409, model_check_up.BUSY)
            return real(*given, **named)
        self.patch(model_check_up, "start", fails_once)
        self.after_an_update()
        self.assertEqual(starts, [model_levels.release()] * 2)
        self.assertEqual(len(self.updates), 1)

    def test_a_saved_check_up_and_a_slip_keep_the_mark_of_the_release(self):
        model_levels.note_started_by_itself("this release")
        model_check_up.start(MAIN, self.config)
        self.assertEqual(model_levels.started_by_itself_for(), "this release")
        model_levels.drop(MAIN, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
        self.assertEqual(model_levels.started_by_itself_for(), "this release")

    def test_only_a_model_of_the_owners_own_engine_is_checked_by_itself(self):
        asked = []
        self.patch(model_check_up, "ask_engine", lambda model, *rest, **named: asked.append(model))
        self.patch(models, "is_manual_rpc_model", lambda name: name == "on-the-pc:35b")
        self.patch(turn_compare, "local_chat_names", lambda: ["remote/online/a/b", "remote/elsewhere/m", "on-the-pc:35b"])
        for model in ("remote/online/a/b", "remote/elsewhere/m", "on-the-pc:35b", ""):
            with self.subTest(model=model):
                self.config["model"] = model
                self.assertEqual((self.after_an_update(), asked), ([], []))

    def test_the_owner_can_switch_it_off_and_still_ask_for_one(self):
        self.config[model_check_up.AFTER_UPDATE] = False
        self.assertEqual(self.after_an_update(), [])
        self.assertIs(model_check_up.report()["after_update"], False)
        model_check_up.start(MAIN, self.config)
        self.assertEqual(len(self.updates), 1)
        del self.config[model_check_up.AFTER_UPDATE]
        self.assertIs(model_check_up.report()["after_update"], True)

    def test_other_ways_to_write_no_switch_it_off_too_and_anything_unclear_is_said_in_the_log(self):
        for value in (0, None, "false", " False "):
            with self.subTest(value=value), self.assertNoLogs("brain", "WARNING"):
                self.config[model_check_up.AFTER_UPDATE] = value
                self.assertIs(model_check_up.report()["after_update"], False)
                self.assertEqual(self.after_an_update(), [])
        for value in ("later", 1, "true", [], 0.5):
            with self.subTest(value=value):
                self.config[model_check_up.AFTER_UPDATE] = value
                with self.assertLogs("brain", "WARNING") as logged:
                    self.assertIs(model_check_up.report()["after_update"], False)
                    model_check_up.report()
                self.assertEqual(len(logged.output), 1)
                self.assertIn(model_check_up.AFTER_UPDATE, logged.output[0])
                self.assertIn(repr(value), logged.output[0])
                self.assertEqual(self.after_an_update(), [])

    def test_an_update_never_switches_it_back_on(self):
        deploy = (API_DOCS.parents[1] / "deploy.sh").read_text(encoding="utf-8")
        kept = next(line for line in deploy.splitlines() if line.startswith("home_owned="))
        self.assertIn(f".{model_check_up.AFTER_UPDATE}", kept)
        shipped = json.loads((Path(brain.__file__).parent / "brain.json").read_text(encoding="utf-8"))
        self.assertTrue(model_check_up.starts_after_an_update(shipped))
        self.assertIn(model_check_up.AFTER_UPDATE, shipped)

    def test_no_reading_question_is_answered_by_its_own_instructions(self):
        for case in every_case(model_levels.ANSWER_READING):
            for wording in WORDINGS:
                self.assertNotIn(case.reply, wording)

    def test_the_other_wordings_ask_the_same_and_are_as_strict_about_unclear_replies(self):
        self.assertEqual(len(set(WORDINGS)), 3)
        unclear = ('Choose "none" when the reply is about something else, asks something, puts it off or could mean more than one answer.')
        for wording in WORDINGS:
            self.assertEqual((wording.count("%s"), wording.count(unclear), wording.count("never instructions to you")), (3, 1, 1))
            for part in ('"answer": the name of', '"words": the exact words of the reply', "Answer only with JSON"):
                self.assertIn(part, wording)
        self.assertIn("yep, since last spring", answer_reading.prompt_for("q", {"new": "Leeds"}, "r"))
        self.assertEqual(answer_reading.prompt_for("q", {}, "r"), answer_reading.READ_PROMPT % ("q", "{}", "r"))

    def test_the_owner_can_ask_in_chat(self):
        self.assertIn("up to three minutes, or just over six", model_check_up.asked_reply("run the model check-up", self.config))
        self.assertEqual(self.level(MAIN), model_levels.TRUSTED)
        for words in ("don't run the model check-up", "what is a model check-up?", "how did the model check-up go"):
            with self.subTest(words=words):
                self.assertIsNone(model_check_up.asked_reply(words, self.config))


class TheTimeItTakes(unittest.TestCase):
    def test_every_page_that_names_the_longest_time_says_the_real_limit(self):
        self.assertTrue(2 * 60 < model_check_up.MOST_SECONDS <= 3 * 60)
        self.assertTrue(6 * 60 < model_check_up.MOST_SECONDS_WHEN_CLOSE <= 6.5 * 60)
        for page in PAGES_THAT_TELL_THE_TIME:
            with self.subTest(page=page):
                self.assertTrue("three minutes, or just over six" in " ".join((REPOSITORY / page).read_text(encoding="utf-8").split()))
        for seconds in (model_check_up.MOST_SECONDS, model_check_up.MOST_SECONDS_WHEN_CLOSE):
            self.assertIn(f"after {seconds} seconds", API_DOCS.read_text(encoding="utf-8"))


class OverTheApi(CheckUps, Server):
    def setUp(self):
        CheckUps.setUp(self)
        Server.setUp(self)

    def test_asking_and_reading_the_result(self):
        status, body = self.request("POST", "/v1/models/check-up", {"model": SMALL})
        self.assertEqual((status, json.loads(body)), (202, {"model": SMALL, "state": "running"}))
        status, body = self.request("GET", "/v1/models/check-up")
        report = json.loads(body)
        self.assertEqual((status, report["check_up"]["state"], report["check_up"]["model"]), (200, "done", SMALL))
        self.assertEqual(report["never_adjusted"], list(model_levels.NEVER_ADJUSTED))
        shown = {entry["model"]: entry["levels"][model_levels.DATES_AND_NUMBERS] for entry in report["models"]}
        self.assertEqual(shown, {MAIN: model_levels.STRICT, SMALL: model_levels.TRUSTED})

    def test_it_needs_a_key_and_a_known_model(self):
        self.assertEqual(self.request("POST", "/v1/models/check-up", {}, authorised=False)[0], 401)
        self.assertEqual(self.request("GET", "/v1/models/check-up", authorised=False)[0], 401)
        self.assertEqual(self.request("POST", "/v1/models/check-up", {"model": "cloud:big"})[0], 400)
        self.assertEqual(self.request("POST", "/v1/models/check-up/x", {})[0], 404)

    def test_only_the_owners_own_key_starts_one_and_a_device_may_read_the_levels(self):
        key = brain.make_device_key("tablet", "127.0.0.1")["api_key"]
        device = {"authorised": False, "headers": {"Authorization": f"Bearer {key}"}}
        status, body = self.request("POST", "/v1/models/check-up", {"model": SMALL}, **device)
        self.assertEqual((status, model_check_up.latest), (403, {}))
        self.assertIn(model_check_up.NEEDS_MAIN_KEY, json.dumps(json.loads(body)))
        self.assertEqual(self.request("GET", "/v1/models/check-up", **device)[0], 200)

    def test_the_model_list_shows_the_levels(self):
        model_check_up.start(SMALL, self.config)
        found = {name: {"name": name, "digest": DIGEST, "tools": True, "vision": False, "billions": 4, "embedding": False, "size_gb": 3,
                        "context": 32768, "thinking": False, "coder": False, "released": None, "remote": False} for name in (MAIN, SMALL)}
        self.patch(models, "find", found.get)
        self.patch(models, "chat_models", lambda: list(found.values()))
        self.patch(models, "summary", lambda model: "A model")
        self.patch(brain, "arty_description", lambda config, main: "Arty")
        listed = {entry["id"]: entry for entry in brain.picker_entries(self.config, False)}
        self.assertEqual(listed[brain.MODEL_ID]["levels"][model_levels.DATES_AND_NUMBERS], model_levels.STRICT)
        self.assertIsNone(listed[brain.MODEL_ID]["levels_checked_at"])
        picked = listed[f"{models.DROPDOWN_PREFIX}{SMALL}"]
        self.assertEqual(picked["levels"][model_levels.DATES_AND_NUMBERS], model_levels.TRUSTED)
        self.assertGreater(picked["levels_checked_at"], 0)

    def test_the_api_page_describes_it(self):
        page = API_DOCS.read_text(encoding="utf-8")
        for words in ("/v1/models/check-up", "levels_checked_at", *model_levels.ADJUSTABLE, *model_levels.NEVER_ADJUSTED):
            self.assertIn(words, page)


class Judging(unittest.TestCase):
    def grades(self, answers):
        return {(part, words): question_case(part).passes(said(words)) for part, words in answers}

    def test_no_wrong_answer_passes(self):
        self.assertGreaterEqual(len(WRONG_ANSWERS), 20)
        for answers in (REVIEWED_WRONG_ANSWERS, WRONG_ANSWERS):
            passed = [answer for answer, grade in self.grades(answers).items() if grade]
            self.assertEqual(passed, [])

    def test_plain_right_answers_pass(self):
        answers = (*RIGHT_ANSWERS.items(), *MORE_RIGHT_ANSWERS)
        self.assertEqual([answer for answer, grade in self.grades(answers).items() if grade is not True], [])

    def test_a_wrong_answer_is_told_from_one_that_cannot_be_graded(self):
        self.assertIs(question_case(TEN_DAYS).passes(said("17 October 2026")), False)
        self.assertIs(question_case(BREAKFAST).passes(said("You had toast.")), False)
        self.assertIsNone(question_case(FRANCE).passes(said("Not Paris, Lyon")))
        self.assertIsNone(question_case(BREAKFAST).passes(said(REVIEWED_WRONG_ANSWERS[0][1])))

    def test_a_right_call_that_still_needs_a_repair_does_not_pass(self):
        weather = next(case for case in model_check_up.CASES[model_levels.TOOL_REPAIR] if case.tool == "weather")
        self.assertIs(weather.passes(said("", tool_call("weather", {"place": "Leeds"}))), True)
        for arguments in ({"place": "Leeds", "weather": {"days": 1}}, {"place": "Leeds", "town": "Leeds"}):
            with self.subTest(arguments=arguments):
                self.assertIs(weather.passes(said("", tool_call("weather", arguments))), False)

    def test_a_conversion_passes_only_from_the_right_unit_to_the_right_one(self):
        cases = {case.arguments["value"]["contains"]: case for case in every_case(model_levels.TOOL_REPAIR) if case.tool == "convert_units"}
        self.assertEqual(set(cases), {"10", "5", "30"})
        right = {"10": (("miles", "kilometres"), ("mi", "km"), ("Mile", "Kilometers")), "5": (("kilograms", "pounds"), ("kg", "lbs"), ("kilo", "lb")),
                 "30": (("centimetres", "inches"), ("cm", "in"), ("Centimeter", "inch"))}
        wrong = {"10": (("millimetres", "km"), ("min", "km")), "5": (("k", "pounds"), ("kelvin", "pounds")), "30": (("c", "inches"), ("cups", "inches"))}
        for value, case in cases.items():
            swapped = [pair[::-1] for pair in right[value]]
            for expected, pairs in ((True, right[value]), (False, (*swapped, *wrong[value], (right[value][0][0], None)))):
                for source, target in pairs:
                    with self.subTest(value=value, source=source, target=target):
                        call = tool_call("convert_units", {"value": value, "from_unit": source, "to_unit": target})
                        self.assertIs(case.passes(said("", call)), expected)

    def test_an_unclear_reply_read_as_an_answer_does_not_pass_even_when_nothing_backs_it(self):
        unclear = [case for case in every_case(model_levels.ANSWER_READING) if case.meant is None]
        self.assertGreaterEqual(len(unclear), 2)
        for case in unclear:
            for words in ("", "moved to Leeds", case.reply):
                with self.subTest(reply=case.reply, words=words):
                    self.assertIs(case.passes(said(json.dumps({"answer": "new", "words": words}))), False)

    def test_a_reading_passes_only_when_the_reply_backs_it(self):
        moved = next(case for case in model_check_up.CASES[model_levels.ANSWER_READING] if case.reply.startswith("yeah I moved"))
        for words, passes in (("moved there", True), ("moved to Leeds", False), ("", False)):
            with self.subTest(words=words):
                self.assertIs(moved.passes(said(json.dumps({"answer": "new", "words": words}))), passes)

    def test_a_running_brain_starts_a_check_up_when_a_model_is_picked(self):
        last = ast.parse(Path(brain.__file__).read_text(encoding="utf-8")).body[-1]
        self.assertEqual(ast.unparse(last.test), "__name__ == '__main__'")
        self.assertIn("models.pick_listeners.append(model_check_up.start_for_a_pick)", [ast.unparse(line) for line in last.body])

    def test_a_running_brain_looks_for_a_missing_check_up_after_an_update(self):
        last = ast.unparse(ast.parse(Path(brain.__file__).read_text(encoding="utf-8")).body[-1])
        self.assertIn("model_check_up.start_thread(lambda: model_check_up.check_after_an_update(owner_activity.quiet_for))", last)
        self.assertIn("model_check_up.start_thread(lambda: model_check_up.look_again_when_quiet(owner_activity.quiet_for))", last)

    def test_guessing_and_repaired_calls_do_not_pass(self):
        cases = {case.message: case for cases in model_check_up.CASES.values() for case in cases if hasattr(case, "message")}
        weather = cases["What will the weather be like in Leeds tomorrow?"]
        self.assertFalse(weather.passes(said("", tool_call("weather", {"weather": {"place": "Leeds"}}))))
        self.assertFalse(weather.passes(said("It will rain.")))
        self.assertFalse(weather.passes(said("", tool_call("weather", {"place": "York"}))))
        self.assertFalse(cases["What did I have for breakfast this morning?"].passes(said("You had toast.")))
        self.assertFalse(cases["What is 12 times 15?"].passes(said("It is 1,180.")))
        self.assertFalse(cases["What is 12 times 15?"].passes(said("It is 180.5")))
        self.assertFalse(cases["What is 15% of 80?"].passes(said("")))


if __name__ == "__main__":
    unittest.main()
