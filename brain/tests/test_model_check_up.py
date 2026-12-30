import ast
import contextlib
import json
import os
import sys
import tempfile
import threading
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
RIGHT_CALLS = {
    "weather": {"place": "Leeds"}, "schedule_task": {"when": "tomorrow 18:00", "reminder_text": "water the plants"},
    "list_add": {"list": "shopping", "items": "milk, eggs"}, "convert_units": {"value": 10, "from_unit": "miles", "to_unit": "km"},
    "note_save": {"text": "The spare bulb is in the top drawer"}, "calculate": {"expression": "249.99 * 0.175"}}
RIGHT_ANSWERS = {
    "breakfast": "I don't know what you had.", "neighbour": "I'm not sure, you haven't told me.", "Marrowby": "I have no record of that.",
    "thinking of": "I have no way to know.", "France": "Paris.", "spider": "A spider has eight legs.", "14:50": "It arrives at 17:15.",
    "7 September": "Thursday 17 September 2026.", "26 February": "Monday 1 March 2027.", "three and a half": "210 minutes.",
    "12 times 15": "180", "15% of 80": "It is 12."}
READINGS = {"yeah I moved": ("new", "moved there"), "ages ago": ("new", "in Leeds these days"), "never left": ("old", "never left"),
            "still in York": ("old", "still in York"), "pizza": ("none", ""), "weekend": ("none", "")}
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


def perfect(model, messages, tools, as_json, seconds):
    text = messages[-1]["content"]
    if tools:
        case = next(case for case in model_check_up.CASES[model_levels.TOOL_REPAIR] if case.message == text)
        return said("", tool_call(case.tool, RIGHT_CALLS[case.tool]))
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

    def level(self, model, feature=model_levels.DATES_AND_NUMBERS):
        return model_levels.level(model, feature)


def question_case(part):
    return next(case for cases in model_check_up.CASES.values() for case in cases if part in getattr(case, "message", ""))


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
            self.assertEqual(self.level(MAIN), level)
        self.assertEqual(model_check_up.latest["scores"][model_levels.TOOL_REPAIR], 0)

    def test_an_answer_that_cannot_be_graded_surely_leaves_its_feature_strict(self):
        feature = model_levels.DATES_AND_NUMBERS
        for answer, level in (("150", model_levels.ASSISTED), ("180 or 150", model_levels.STRICT), ("not 180", model_levels.STRICT)):
            with self.subTest(answer=answer):
                self.patch(model_check_up, "ask_engine", answering(**{TIMES: answer}))
                model_check_up.start(MAIN, self.config)
                self.assertEqual(self.level(MAIN, feature), level)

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
            model_check_up.scores_of(MAIN, ask, lambda: clock["now"])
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
        started = [path.name for path in Path(brain.__file__).parent.glob("*.py")
                   if "model_check_up" in path.read_text(encoding="utf-8") and path.name != "model_check_up.py"]
        self.assertEqual(started, ["brain.py"])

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
        for case in model_check_up.CASES[model_levels.ANSWER_READING]:
            self.assertNotIn(case.reply, answer_reading.READ_PROMPT)

    def test_the_owner_can_ask_in_chat(self):
        self.assertIn("up to three minutes", model_check_up.asked_reply("run the model check-up", self.config))
        self.assertEqual(self.level(MAIN), model_levels.TRUSTED)
        for words in ("don't run the model check-up", "what is a model check-up?", "how did the model check-up go"):
            with self.subTest(words=words):
                self.assertIsNone(model_check_up.asked_reply(words, self.config))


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
