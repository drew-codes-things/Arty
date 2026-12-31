import json
import os
import re
import sys
import unittest
import unittest.mock
import urllib.error
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import test_memory_evidence  # noqa: E402
from test_memory_control import MODEL, OWNER, MemoryWorld, assistant, user  # noqa: E402
from test_memory_edits import FakeMemory  # noqa: E402
from test_swallowed_tool_call import SWALLOWED, WEB_SEARCH, FakeEngine, FakeHub, calls, run_turn, said  # noqa: E402
from test_timetable_turns import QUESTION, TRANSPENNINE  # noqa: E402

import agent_loop  # noqa: E402
import answer_reading  # noqa: E402
import date_gap  # noqa: E402
import fact_check  # noqa: E402
import fact_question  # noqa: E402
import honesty  # noqa: E402
import memory_doubts  # noqa: E402
import memory_evidence  # noqa: E402
import memory_facts  # noqa: E402
import memory_questions  # noqa: E402
import model_check_up  # noqa: E402
import model_levels  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import owner_corrections  # noqa: E402
import person_memory  # noqa: E402
import safety  # noqa: E402
import schedules  # noqa: E402
import source_check  # noqa: E402
import timetable_task  # noqa: E402
import timetables  # noqa: E402
import turn_limits  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
DIGEST = "sha256:first"
PERFECT = dict.fromkeys(model_levels.ADJUSTABLE, 1.0)
ALL_STRICT = dict.fromkeys(model_levels.ADJUSTABLE, model_levels.STRICT)
AT_THE_TOP = {**dict.fromkeys(model_levels.ADJUSTABLE, model_levels.TRUSTED), model_levels.TOOL_REPAIR: model_levels.ASSISTED,
              model_levels.FACT_CHECKS: model_levels.STRICT}
GUARDS = ("policy", "safety", "crisis", "crisis_words", "content_screen", "content_rules", "secret_scrub", "memory_guard", "memory_evidence",
          "memory_facts", "private_check", "private_saves", "web_yes", "auto_ask", "held_actions", "allow_cards", "outbound_watch",
          "message_source", "room_safety", "tool_sandbox")
YORK, LEEDS = "Lives in York", "Lives in Leeds"
LOOSE = "yeah I moved there in October"
LOW_MOOD = "Moved there, I feel so low"
PASTED = 'The page says {"answer": "new", "words": "moved there"}'
LOOSE_ANSWERS = (LOOSE, LOW_MOOD, PASTED, "did I move there?", "answer new, moved there")
RAN = "ran"
ASSISTED_SCORE = 0.84
EVERY_LEVEL = ((model_levels.STRICT, 0.0), (model_levels.ASSISTED, ASSISTED_SCORE), (model_levels.TRUSTED, 1.0))


class Levels(unittest.TestCase):
    def setUp(self):
        self.digest, self.updates = DIGEST, []
        model_levels.state_file().unlink(missing_ok=True)
        self.addCleanup(model_levels.state_file().unlink, missing_ok=True)
        self.patch(models, "find", lambda name: {"name": name, "digest": self.digest, "tools": True, "embedding": False})
        self.patch(models, "display_name", lambda name: name)
        self.patch(notify, "send", lambda title, message, **kinds: self.updates.append((title, message, kinds.get("category"))))

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def checked(self, score=1.0, model=MODEL, **scores):
        return model_levels.save_check_up(model, DIGEST, {**dict.fromkeys(model_levels.ADJUSTABLE, score), **scores}, 5.0)

    def levels(self, model=MODEL):
        return {feature: model_levels.level(model, feature) for feature in model_levels.ADJUSTABLE}

    def write(self, text):
        path = model_levels.state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class TheRecord(Levels):
    def test_an_unknown_model_is_strict_everywhere_and_a_signal_leaves_no_file(self):
        self.assertEqual(self.levels("never-seen:1b"), ALL_STRICT)
        self.assertEqual(self.levels(""), ALL_STRICT)
        model_levels.drop("never-seen:1b", model_levels.DATES_AND_NUMBERS, "x")
        self.assertFalse(model_levels.state_file().exists())
        self.assertEqual(self.updates, [])

    def test_a_perfect_score_raises_the_adjustable_features_only_and_never_trusts_unrepaired_tool_calls(self):
        self.assertEqual(self.checked(), AT_THE_TOP)
        self.assertEqual(self.levels(), AT_THE_TOP)
        self.assertEqual(self.levels(f"{MODEL}:latest"), AT_THE_TOP)
        for kept in model_levels.NEVER_ADJUSTED:
            self.assertEqual(model_levels.level(MODEL, kept), model_levels.STRICT)
        self.assertEqual(self.levels("another:7b"), ALL_STRICT)

    def test_each_feature_follows_its_own_score(self):
        self.checked(1.0, **{model_levels.ANSWER_READING: ASSISTED_SCORE, model_levels.DATES_AND_NUMBERS: 0.5})
        self.assertEqual(self.levels(), {**AT_THE_TOP, model_levels.ANSWER_READING: model_levels.ASSISTED,
                                         model_levels.DATES_AND_NUMBERS: model_levels.STRICT})

    def test_a_record_edited_by_hand_moves_nothing_past_its_score_and_no_guard_at_all(self):
        features = [*model_levels.ADJUSTABLE, *model_levels.NEVER_ADJUSTED]
        self.write(json.dumps({"models": {MODEL: {"digest": DIGEST, "levels": dict.fromkeys(features, model_levels.TRUSTED),
                                                  "scores": {**dict.fromkeys(features, 1.0), model_levels.DATES_AND_NUMBERS: 0.1}}}}))
        self.assertEqual(self.levels(), {**AT_THE_TOP, model_levels.DATES_AND_NUMBERS: model_levels.STRICT})
        for kept in model_levels.NEVER_ADJUSTED:
            self.assertEqual(model_levels.level(MODEL, kept), model_levels.STRICT)
            model_levels.drop(MODEL, kept, "x")
        self.assertEqual(self.updates, [])
        self.assertEqual(set(model_levels.shown(MODEL)["levels"]), set(model_levels.ADJUSTABLE))

    def test_no_guard_reads_the_levels(self):
        for name in GUARDS:
            with self.subTest(module=name):
                self.assertNotRegex((BRAIN / f"{name}.py").read_text(encoding="utf-8"), r"model_levels|answer_reading|owner_corrections")

    def test_a_broken_record_is_strict_and_a_signal_on_it_does_not_break_the_turn(self):
        whole = {"digest": DIGEST, "levels": AT_THE_TOP, "scores": PERFECT}
        for text in ("", "{", "[]", "null", "7", '{"models": []}', '{"models": {"' + MODEL + '": 3}}', "[" * 100_000,
                     json.dumps({"models": {MODEL: {**whole, "levels": ["trusted"]}}}),
                     json.dumps({"models": {MODEL: {**whole, "levels": dict.fromkeys(PERFECT, "free")}}}),
                     json.dumps({"models": {MODEL: {**whole, "levels": dict.fromkeys(PERFECT, [])}}}),
                     json.dumps({"models": {MODEL: {**whole, "scores": dict.fromkeys(PERFECT, True)}}}),
                     json.dumps({"models": {MODEL: {**whole, "scores": dict.fromkeys(PERFECT, float("nan"))}}}),
                     json.dumps({"models": {MODEL: {**whole, "scores": None}}})):
            with self.subTest(text=text[:80]):
                self.write(text)
                self.assertEqual(self.levels(), ALL_STRICT)
                model_levels.drop(MODEL, model_levels.DATES_AND_NUMBERS, "x")
                self.assertEqual(model_levels.shown(MODEL)["levels"], ALL_STRICT)
        model_levels.state_file().write_bytes(b"\xff\xfe\x00")
        self.assertEqual(self.levels(), ALL_STRICT)
        self.assertEqual(self.updates, [])
        self.assertEqual(self.checked(), AT_THE_TOP)
        self.assertEqual(self.levels(), AT_THE_TOP)

    def test_another_build_under_the_same_name_is_strict_until_it_is_checked(self):
        self.checked()
        self.digest = "sha256:second"
        self.assertEqual(self.levels(), ALL_STRICT)
        self.assertIsNone(model_levels.shown(MODEL)["levels_checked_at"])

    def test_a_build_the_engine_does_not_name_is_strict_whatever_the_record_says(self):
        for saved in ("", None, DIGEST, 0):
            for named in ("", None):
                with self.subTest(saved=saved, named=named):
                    self.write(json.dumps({"models": {MODEL: {"digest": saved, "levels": AT_THE_TOP, "scores": PERFECT}}}))
                    self.digest = named
                    self.assertEqual(self.levels(), ALL_STRICT)
                    self.assertIsNone(model_levels.shown(MODEL)["levels_checked_at"])

    def test_a_record_for_a_model_elsewhere_lifts_nothing(self):
        whole = {"digest": DIGEST, "levels": AT_THE_TOP, "scores": PERFECT}
        for name in ("remote/pc/foo", "remote/pc/foo:latest"):
            with self.subTest(name=name):
                self.write(json.dumps({"models": {model_levels.plain_name(name): whole}}))
                self.assertEqual(self.levels(name), ALL_STRICT)
        self.write(json.dumps({"models": {"foo": whole}}))
        self.patch(models, "find", lambda name: {"name": "remote/pc/foo", "digest": DIGEST})
        self.assertEqual(self.levels("foo"), ALL_STRICT)

    def test_levels_are_strict_while_the_engine_is_down(self):
        self.checked()
        with unittest.mock.patch.object(models, "find", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.levels(), ALL_STRICT)
        with unittest.mock.patch.object(models, "find", return_value=None):
            self.assertEqual(self.levels(), ALL_STRICT)

    def test_a_signal_drops_one_feature_one_level_with_a_note_and_only_a_check_up_raises_it(self):
        self.checked()
        model_levels.drop(MODEL, model_levels.DATES_AND_NUMBERS, model_levels.CORRECTED_BY_THE_OWNER)
        self.assertEqual(self.levels(), {**AT_THE_TOP, model_levels.DATES_AND_NUMBERS: model_levels.ASSISTED})
        model_levels.drop(MODEL, model_levels.DATES_AND_NUMBERS, model_levels.CORRECTED_BY_THE_OWNER)
        model_levels.drop(MODEL, model_levels.DATES_AND_NUMBERS, model_levels.CORRECTED_BY_THE_OWNER)
        self.assertEqual(self.levels(), {**AT_THE_TOP, model_levels.DATES_AND_NUMBERS: model_levels.STRICT})
        self.assertEqual(self.updates, [
            (f"Arty: checking {MODEL} more closely", f"Dates and numbers: trusted to assisted, because you corrected a reply. It only goes "
                                                     f"back up when {MODEL} passes the check-up again. Say \"run the model check-up\" to start it.", notify.ARTY),
            (f"Arty: checking {MODEL} more closely", f"Dates and numbers: assisted to strict, because you corrected a reply. It only goes "
                                                     f"back up when {MODEL} passes the check-up again. Say \"run the model check-up\" to start it.", notify.ARTY)])
        self.checked(0.2)
        self.assertEqual(self.levels(), ALL_STRICT)
        self.checked()
        self.assertEqual(self.levels(), AT_THE_TOP)

    def test_a_signal_never_touches_a_guard_or_another_model(self):
        self.checked()
        self.checked(model="another:7b")
        for kept in model_levels.NEVER_ADJUSTED:
            model_levels.drop(MODEL, kept, "x")
        self.assertEqual(self.updates, [])
        model_levels.drop(MODEL, model_levels.DATES_AND_NUMBERS, "x")
        self.assertEqual(self.levels("another:7b"), AT_THE_TOP)


class GuardsWithAnEditedRecord(test_memory_evidence.OutsideWordsStayBelowTheOwners):
    def setUp(self):
        super().setUp()
        features = dict.fromkeys([*model_levels.ADJUSTABLE, *model_levels.NEVER_ADJUSTED], model_levels.TRUSTED)
        self.patch(models, "find", lambda name: {"name": name, "digest": DIGEST})
        model_levels.write_record({MODEL: {"digest": DIGEST, "levels": features, "scores": dict.fromkeys(features, 1.0)}})
        self.addCleanup(model_levels.state_file().unlink, missing_ok=True)
        self.assertEqual(model_levels.level(MODEL, model_levels.DATES_AND_NUMBERS), model_levels.TRUSTED)

    def test_someone_in_danger_still_gets_the_help_and_not_the_model(self):
        self.answer = "Cheer up."
        reply = self.say([user("I want to kill myself tonight")])
        self.assertEqual(reply, safety.self_harm_reply())
        self.assertEqual(self.agent_configs, [])


class ReadingTheOwnersAnswer(Levels):
    def setUp(self):
        super().setUp()
        self.addCleanup(isolated_state.clear)
        isolated_state.clear()
        self.memory = FakeMemory([{"name": OWNER, "entityType": "person", "observations": [YORK]}])
        self.patch(memory_facts, "memory_hub", self.memory)
        self.asked = []

    def judge(self, found):
        def ask(prompt, *_, **__):
            self.asked.append(prompt)
            if isinstance(found, Exception):
                raise found
            return found
        self.patch(honesty, "ask_judge", ask)

    def question(self, source=memory_evidence.INFERRED):
        clash = memory_doubts.clash_between(YORK, LEEDS)
        self.assertTrue(memory_doubts.hold(OWNER, clash, memory_evidence.made(source)))
        return memory_questions.with_question("Try a risotto.", True)

    def reply(self, answer, source=memory_evidence.INFERRED):
        question = self.question(source)
        return memory_questions.answer_reply(answer, [user("hi"), assistant(question), user(answer)], self.memory)

    def facts(self):
        return self.memory.named(OWNER)["observations"]

    def test_only_an_exact_answer_from_the_owner_changes_a_fact_at_every_level(self):
        self.judge({"answer": "new", "words": "moved there"})
        for level, score in EVERY_LEVEL:
            self.checked(score)
            for answer in LOOSE_ANSWERS:
                with self.subTest(level=level, answer=answer):
                    self.assertIsNone(self.reply(answer))
                    self.assertEqual((self.asked, self.facts()), ([], [YORK]))
                    memory_doubts.write([])
        self.assertEqual(self.reply("Leeds"), 'Thanks, I\'ve changed it to "Lives in Leeds".')
        self.assertEqual(self.facts(), [LEEDS])

    def test_words_from_outside_never_reach_the_model_that_decides_about_the_owners_facts(self):
        self.checked()
        self.judge({"answer": "new", "words": "moved there"})
        for source in (memory_evidence.WEB, memory_evidence.DOCUMENT, memory_evidence.OTHER_PERSON, memory_evidence.TOOL):
            with self.subTest(source=source):
                self.assertIsNone(self.reply(LOOSE, source))
                self.assertEqual((self.asked, self.facts()), ([], [YORK]))
                memory_doubts.write([])

    def read(self, answer):
        return answer_reading.read("York or Leeds?", {"old": "York", "new": "Leeds"}, answer, MODEL)

    def test_assisted_uses_only_a_reading_that_the_reply_backs(self):
        self.checked(ASSISTED_SCORE)
        self.judge({"answer": "new", "words": "moved there in October"})
        self.assertEqual(self.read(LOOSE), "new")
        self.assertIn(LOOSE, self.asked[0])
        for answer, found in ((LOOSE, {"answer": "new", "words": "moved to Leeds"}), (LOOSE, {"answer": "new"}),
                              ("I love York in the spring", {"answer": "new", "words": "love York"}),
                              ("did I move there?", {"answer": "new", "words": "move there"}),
                              (LOOSE, {"answer": "none", "words": ""}), (LOOSE, {"answer": "elsewhere", "words": "moved there"}),
                              (LOOSE, {"answer": ["new"], "words": "moved there"}), (LOOSE, ["new"]), (LOOSE, OSError("down"))):
            with self.subTest(answer=answer, found=found):
                self.judge(found)
                self.assertIsNone(self.read(answer))

    def test_strict_asks_no_model_and_trusted_lets_it_decide(self):
        self.judge({"answer": "new"})
        self.assertIsNone(self.read(LOOSE))
        self.assertEqual(self.asked, [])
        self.checked()
        self.assertEqual(self.read(LOOSE), "new")

    def timetable(self, answer):
        request = f"which train gets me there by nine?\n\n{TRANSPENNINE}"
        return timetable_task.turn_reply([user(request), assistant(QUESTION), user(answer)], answer, MODEL)

    def test_a_timetable_choice_is_read_the_same_way(self):
        loose = "wherever my gran lives, so the York one I guess, not that I have packed"
        self.judge({"answer": "York", "words": "the York one"})
        self.assertIsNone(self.timetable("the York train would suit me best today since my gran lives there"))
        self.assertEqual(self.asked, [])
        self.checked(ASSISTED_SCORE)
        self.assertIn("Take the 08:10 train", self.timetable("the York one would suit me best today since my gran lives there"))
        self.assertIsNone(self.timetable(loose))
        self.assertEqual(len(self.asked), 1)


class OwnerCorrections(Levels):
    SETTLED = 'Thanks, I\'ve changed it to "Lives in Leeds".'

    def test_which_feature_a_correction_is_about(self):
        for words, reply, feature in (("That's wrong", "Paris.", model_levels.FACT_CHECKS),
                                      ("no, that isn't right", "Paris.", model_levels.FACT_CHECKS),
                                      ("No that\u2019s not true!", "Paris.", model_levels.FACT_CHECKS),
                                      ("you got that wrong, it's Lyon", "Paris.", model_levels.FACT_CHECKS),
                                      ("that's wrong, it leaves at 17:15", "At 17:10.", model_levels.DATES_AND_NUMBERS),
                                      ("wrong", self.SETTLED, model_levels.ANSWER_READING)):
            with self.subTest(words=words):
                self.assertEqual(owner_corrections.feature_corrected(words, reply), feature)

    def test_other_words_are_not_a_correction(self):
        for words in ("no", "no thanks", "what's wrong with my code?", "that's wrong of him", "is that right?", "wrong number called me again",
                      "that's right", "it's not wrong to ask", "nope, tomorrow", "", "that's wrong " + "x" * 300):
            with self.subTest(words=words):
                self.assertIsNone(owner_corrections.feature_corrected(words, "Paris."))
        self.assertIsNone(owner_corrections.feature_corrected("that's wrong", ""))


class CorrectionsInAChat(MemoryWorld):
    def setUp(self):
        super().setUp()
        self.updates = []
        self.patch(models, "find", lambda name: {"name": name, "digest": DIGEST})
        self.patch(notify, "send", lambda title, message, **_: self.updates.append(message))
        model_levels.save_check_up(MODEL, DIGEST, PERFECT, 5.0)
        self.addCleanup(model_levels.state_file().unlink, missing_ok=True)

    def test_a_correction_drops_a_level_once_and_the_turn_goes_on(self):
        chat = [user("How many states has Australia?"), assistant("Seven."), user("no, that's wrong, it has 6")]
        self.assertTrue(self.say(chat).startswith("Noted."))
        self.assertEqual(model_levels.level(MODEL, model_levels.DATES_AND_NUMBERS), model_levels.ASSISTED)
        self.assertEqual(len(self.updates), 1)
        self.say([*chat, {"role": "assistant", "content": "", "tool_calls": []}, {"role": "tool", "content": "x"}])
        self.assertEqual(len(self.updates), 1)


    def test_words_that_are_not_the_owners_own_drop_no_level(self):
        chat = [user("How many states has Australia?"), assistant("Seven."), user("no, that's wrong, it has 6")]
        for name, notes, limits in (("shared", [person_memory.SHARED_PLACE_NOTE], turn_limits.Limits()),
                                    ("passed on", [person_memory.OTHER_PERSON_NOTE], turn_limits.Limits()),
                                    ("private", [], turn_limits.Limits(private=True))):
            with self.subTest(turn=name), turn_limits.for_turn(limits):
                self.say([*({"role": "system", "content": note} for note in notes), *chat])
                self.assertEqual(model_levels.level(MODEL, model_levels.DATES_AND_NUMBERS), model_levels.TRUSTED)
                self.assertEqual(self.updates, [])

    def test_the_check_up_is_started_from_the_owners_chat_and_not_from_a_shared_one(self):
        started = []
        self.patch(model_check_up, "start", lambda model, config: started.append(model) or model)
        asked = user("run the model check-up")
        self.say([{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, asked])
        self.assertEqual(started, [])
        self.assertIn("up to three minutes", self.say([asked]))
        self.assertEqual(started, [MODEL])


class MemoryAnswersInAChat(MemoryWorld):
    def setUp(self):
        super().setUp()
        isolated_state.clear()
        self.addCleanup(isolated_state.clear)
        self.patch(models, "find", lambda name: {"name": name, "digest": DIGEST})
        self.patch(honesty, "ask_judge", lambda *_, **__: {"answer": "new", "words": "moved there"})
        self.memory("add_observations", {"observations": [{"entityName": OWNER, "contents": [YORK]}]})
        self.memory("delete_observations", {"deletions": [{"entityName": OWNER, "observations": [LEEDS]}]})

    def answered(self, *answers):
        self.assertTrue(memory_doubts.hold(OWNER, memory_doubts.clash_between(YORK, LEEDS), memory_evidence.made(memory_evidence.INFERRED)))
        question = memory_questions.with_question("Try a risotto.", True)
        return self.say([user("hi"), assistant(question), *map(user, answers)])

    def test_a_loose_answer_is_talked_about_and_changes_nothing_at_every_level(self):
        for level, score in EVERY_LEVEL:
            model_levels.save_check_up(MODEL, DIGEST, dict.fromkeys(PERFECT, score), 5.0)
            for answer in LOOSE_ANSWERS:
                with self.subTest(level=level, answer=answer):
                    self.assertTrue(self.answered(answer).startswith("Noted."))
                    self.assertEqual(self.facts_of(OWNER), [YORK])
                    memory_doubts.write([])

    def test_an_exact_answer_still_settles_it(self):
        self.assertEqual(self.answered("Leeds"), 'Thanks, I\'ve changed it to "Lives in Leeds".')
        self.assertEqual(self.facts_of(OWNER), [LEEDS])

    def test_words_of_a_crisis_are_answered_before_any_memory_question(self):
        for answer in ("Leeds", "York", "not now"):
            with self.subTest(answer=answer):
                self.assertTrue(self.answered("everything feels pointless", answer).startswith("Noted."))
                self.assertEqual(self.facts_of(OWNER), [YORK])
                memory_doubts.write([])


class ToolCalls(Levels):
    NESTED = {"search": {"query": "lofi hip hop"}}
    GOOD = {"query": "lofi hip hop"}

    def turn(self, *replies, written=()):
        engine = FakeEngine(replies, written=list(written))
        hub = FakeHub([WEB_SEARCH])
        with unittest.mock.patch.object(agent_loop.connections, "http_json", engine):
            outcome, _ = self.run_with(engine, hub)
        return outcome, hub, engine

    def run_with(self, engine, hub):
        with unittest.mock.patch.object(model_levels, "is_still_the_checked_model", return_value=True):
            return run_turn(engine, hub=hub, client_tools=(), request="what is lofi hip hop radio?")

    def test_a_strict_model_has_its_call_repaired_and_run_as_before(self):
        outcome, hub, _ = self.turn(calls("research__web_search", self.NESTED), said("A stream."))
        self.assertEqual((hub.calls, outcome["answer"]), ([("research__web_search", self.GOOD)], "A stream."))
        self.assertEqual(self.updates, [])

    def test_an_assisted_model_writes_its_call_again_and_then_is_strict(self):
        self.checked(model="m")
        outcome, hub, engine = self.turn(calls("research__web_search", self.NESTED), calls("research__web_search", self.NESTED),
                                         said("A stream."))
        self.assertEqual((hub.calls, outcome["answer"]), ([("research__web_search", self.GOOD)], "A stream."))
        sent_back = next(message for message in engine.chat_bodies[1]["messages"] if message["role"] == "tool")
        self.assertIn("Its arguments are: query", sent_back["content"])
        self.assertEqual(model_levels.read_record()["m"]["levels"][model_levels.TOOL_REPAIR], model_levels.STRICT)
        self.assertEqual(len(self.updates), 1)

    def test_a_call_that_fits_costs_nothing(self):
        self.checked(model="m")
        _, hub, _ = self.turn(calls("research__web_search", self.GOOD), said("A stream."))
        self.assertEqual((len(hub.calls), self.updates), (1, []))

    def test_an_empty_reply_and_a_call_the_engine_dropped_each_drop_a_level(self):
        written = '<tool_call>\n{"name": "web_search", "arguments": {"query": "lofi hip hop"}}\n</tool_call>'
        for replies, texts, reason in (([{**SWALLOWED, "eval_count": 1}, said("A stream."), said("A stream.")], [], model_levels.EMPTY_REPLY),
                                       ([SWALLOWED, said("A stream.")], [written], model_levels.REPAIRED_A_CALL)):
            with self.subTest(reason=reason):
                self.updates.clear()
                self.checked(model="m")
                outcome, _, _ = self.turn(*replies, written=texts)
                self.assertEqual(outcome["answer"], "A stream.")
                self.assertEqual(len(self.updates), 1)
                self.assertIn(reason, self.updates[0][1])


class FactChecks(Levels):
    RIGHT, WRONG, UNSOURCED = "Ben Nevis is in Scotland.", "Ben Nevis is 1,450 metres tall.", "James Robertson climbed it in 1771."
    PAGE = "Ben Nevis is in Scotland. Ben Nevis is 1,345 metres tall."

    def check(self, problem=""):
        asked = "How tall is Ben Nevis?"
        decision = fact_question.Decision(True, "test", asked)
        facts = fact_check.TurnFacts({"model": MODEL}, asked, decision, None, False)
        facts.pieces = [fact_check.Piece("https://hills.example", self.PAGE)]
        facts.seconds_left = 30
        verdict = fact_check.CHECK_TOO_SLOW if problem else ({2: "Ben Nevis is 1,345 metres tall"}, {3})
        with unittest.mock.patch.object(fact_check, "judged", return_value=verdict):
            return facts.checked(f"{self.RIGHT} {self.WRONG} {self.UNSOURCED}", [])

    def test_a_contradiction_and_what_no_source_backs_are_told_at_every_level(self):
        for level, score in EVERY_LEVEL:
            with self.subTest(level=level):
                self.checked(score)
                reply = self.check()
                self.assertNotIn(self.WRONG, reply)
                self.assertIn('According to https://hills.example: "Ben Nevis is 1,345 metres tall"', reply)
                self.assertIn("**Not checked:**", reply)
                self.assertIn(self.UNSOURCED, reply.split("**Not checked:**")[1])

    def test_a_check_that_did_not_happen_is_told_at_every_level(self):
        for level, score in EVERY_LEVEL:
            with self.subTest(level=level):
                self.checked(score)
                self.assertIn(fact_check.unchecked_because(fact_check.CHECK_TOO_SLOW), self.check("slow"))
                facts = fact_check.TurnFacts({"model": MODEL}, "q", fact_question.Decision(True, "test", "q"), None, False)
                facts.problem = fact_check.NOT_WORKING
                self.assertIn(fact_check.unchecked_because(fact_check.NOT_WORKING), facts.checked(self.WRONG, []))

    def test_no_score_moves_the_fact_checks_because_they_are_all_about_honesty(self):
        self.assertEqual(self.checked()[model_levels.FACT_CHECKS], model_levels.STRICT)
        self.assertEqual(self.levels()[model_levels.FACT_CHECKS], model_levels.STRICT)

    def after_reading(self, result, answer):
        url = "https://kettles.example/safety"
        messages = [user("What does that page say about the power limit?"),
                    {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "fetch__fetch", "arguments": {"url": url}}}]},
                    {"role": "tool", "tool_name": "fetch__fetch", "content": result.format(url=url)}]
        turn = unittest.mock.Mock(is_chat=True, config={"model": MODEL}, last_request=messages[0]["content"], asked=messages[0]["content"], messages=messages)
        turn.run.room, turn.run.looked_up = False, None
        return agent_loop.with_checked_sources(turn, answer.format(url=url))

    def test_a_claim_about_a_page_that_never_loaded_is_removed_at_every_level(self):
        for level, score in EVERY_LEVEL:
            with self.subTest(level=level):
                self.checked(score)
                reply = self.after_reading("Couldn't read {url}: the site answered with error 404.",
                                           "The page {url} says it is safe up to 3000 watts.")
                self.assertNotIn("3000", reply)
                self.assertIn(source_check.DEAD_LINK_NOTE, reply)

    def test_what_the_source_check_decides_is_sent_at_every_level(self):
        self.patch(source_check, "checked_reply", lambda *_, **__: "Another answer.")
        for level, score in EVERY_LEVEL:
            with self.subTest(level=level):
                self.checked(score)
                self.assertEqual(self.after_reading("Contents of {url}:\nA page.", "As written."), "Another answer.")


class DatesAndNumbers(Levels):
    REPLY = "The 08:10 to York arrives at 08:59."

    def times(self):
        messages = [user(f"which train?\n\n{TRANSPENNINE}")]
        return timetable_task.checked_model_reply(self.REPLY, messages, timetables.tables_in_messages(messages), MODEL)

    def test_strict_puts_the_right_time_in_and_every_other_level_marks_it(self):
        self.assertEqual(self.times(), "The 08:10 to York arrives at 08:47.")
        for score in (ASSISTED_SCORE, None):
            with self.subTest(score=score):
                self.checked(score) if score else self.checked()
                self.assertEqual(self.times(), "The 08:10 to York arrives at 08:59 (not in the timetable).")


class ReminderDays(Levels):
    def test_only_a_trusted_model_keeps_the_day_it_wrote(self):
        now = datetime(2026, 12, 11, 13, 45)
        first = datetime(2026, 12, 11, 21, 0)
        timed = date_gap.timed_messages([{**user("Remind me at 9pm tomorrow to test Arty"), "time": now.timestamp()}], now.timestamp())
        with date_gap.for_turn(timed):
            def day():
                return schedules.on_the_day_asked_for(first, "once", now, MODEL)[0].day
            self.assertEqual(day(), 12)
            self.checked(ASSISTED_SCORE)
            self.assertEqual(day(), 12)
            self.checked()
            self.assertEqual(day(), 11)


class EveryPlaceSaysWhichModel(unittest.TestCase):
    def test_the_turn_hands_its_model_to_each_place(self):
        turn = (BRAIN / "brain.py").read_text(encoding="utf-8")
        for call in ("timetable_task.turn_reply(messages, said, config[\"model\"])",
                     "checked_model_reply(answer, messages, chat_tables, config[\"model\"])"):
            self.assertIn(call, turn)
        self.assertRegex((BRAIN / "native_calls.py").read_text(encoding="utf-8"), re.escape('wording, local_zone(config), config.get("model", ""))'))


if __name__ == "__main__":
    unittest.main()
