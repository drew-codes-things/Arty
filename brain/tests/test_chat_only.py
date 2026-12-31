import email.message
import io
import json
import os
import re
import sys
import types
import unittest
import unittest.mock
import urllib.error
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import test_model_check_up as check_up_tests  # noqa: E402
import test_model_tiers as tiers  # noqa: E402
from scripted_world import arty, user  # noqa: E402

import agent_loop  # noqa: E402
import agent_turns  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import chat_only_examples as examples  # noqa: E402
import connections  # noqa: E402
import crisis_look  # noqa: E402
import crisis_turn  # noqa: E402
import gpu_queue  # noqa: E402
import model_check_up  # noqa: E402
import model_levels  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import only_talks  # noqa: E402
import personal  # noqa: E402
import policy  # noqa: E402
import prompting  # noqa: E402
import reply_rules  # noqa: E402
import scheduler  # noqa: E402
import settings_routes  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402

QUESTIONS = sum(map(len, model_check_up.CASES.values()))
WEAK, STRONG, TINY = 2 / 6, 1.0, 0.8
CANT = "I can't do that with m, because it is too weak to use tools"
SAFETY = "SAFETY RULE ONE. " * 20
HELLO = "Hello there, nice to talk to you."
GENTLE_WORDS = f"{agent_loop.chat_only.ONLY_HERE_TO_TALK} {brain.crisis.HELP_FOR_YOU.format(help=brain.safety.DEFAULT_CRISIS_HELP)}"
LOOP = "I like tea and biscuits. "
LONG_AND_KIND = " ".join(f"Kind sentence number {word} is here for you while we talk." for word in ("one", "two", "three", "four", "five", "six", "seven", "eight"))


def fault(status, says=b"error parsing tool call"):
    return urllib.error.HTTPError("http://engine", status, "failed", email.message.Message(), io.BytesIO(says))


def named_learns(work):
    def learns(*args, **named):
        return work(*args, **named)
    return learns


def perfect_until(goes_wrong, asked):
    def ask(model, messages, tools, as_json, seconds):
        asked.append(messages[-1]["content"])
        goes_wrong(len(asked))
        return check_up_tests.perfect(model, messages, tools, as_json, seconds)
    return ask


class Weak(tiers.TierWorld):
    def setUp(self):
        super().setUp()
        self.updates, self.sent = [], []
        model_levels._broken_calls.clear()
        self.installed = [self.model("m", TINY), self.model("big", 27.0)]
        self.patch(models, "find", lambda name: next((model for model in self.installed if model["name"] == name), None))
        self.patch(models, "chat_models", lambda: list(self.installed))
        self.patch(notify, "send", lambda title, message, *rest, **named: self.updates.append((title, message)) or "sent")
        self.patch(connections, "stream_chat", self.stream)
        self.written = [HELLO]

    def model(self, name, billions, **more):
        return {"name": name, "digest": tiers.DIGEST, "tools": True, "embedding": False, "billions": billions, "vision": False, **more}

    def stream(self, body, on_text, timeout=600, on_thinking=None):
        self.sent.append(json.loads(json.dumps(body)))
        step = self.written.pop(0) if len(self.written) > 1 else self.written[0]
        message = step if isinstance(step, dict) else {"role": "assistant", "content": step}
        for at in range(0, len(message["content"]), 9):
            on_text(message["content"][at:at + 9])
        return {"message": message}

    def fall(self):
        self.checked(**{model_levels.TOOL_REPAIR: WEAK})

    def says(self, said, *written, **named):
        self.written = list(written) or [HELLO]
        return self.loop(said, **named)["answer"]


class TheTierComesFromWhatWasMeasured(Weak):
    def tier(self):
        return model_levels.shown("m")["tier"]

    def test_below_40_in_100_on_tool_calls_is_chat_only_whatever_the_rest(self):
        for score, tier in ((0.0, "chat_only"), (0.39, "chat_only"), (0.4, "unproven"), (0.79, "unproven"), (0.8, "proven")):
            with self.subTest(score=score):
                self.checked(**{model_levels.TOOL_REPAIR: score})
                self.assertEqual(self.tier(), tier)

    def test_every_level_of_a_chat_only_model_is_strict(self):
        self.fall()
        self.assertEqual(set(model_levels.shown("m")["levels"].values()), {"strict"})
        self.assertEqual({model_levels.level("m", feature) for feature in model_levels.ADJUSTABLE}, {"strict"})

    def test_a_tiny_model_without_a_check_up_stays_not_checked(self):
        self.assertEqual(self.tier(), "unchecked")

    def test_a_new_build_under_the_same_name_is_not_checked(self):
        self.fall()
        self.installed[0]["digest"] = "sha256:second"
        self.assertEqual(self.tier(), "unchecked")

    def test_an_engine_that_is_down_gives_no_tools_back(self):
        self.fall()
        with unittest.mock.patch.object(models, "find", side_effect=urllib.error.URLError("down")):
            self.assertTrue(model_levels.is_chat_only("m"))

    def check_up(self, ask):
        self.patch(model_check_up, "ask_engine", ask)
        self.patch(model_check_up, "start_thread", lambda work: work())
        self.patch(model_check_up.turn_compare, "local_chat_names", lambda: ["m"])
        self.patch(model_check_up.turn_compare, "gpu_busy", lambda config: None)
        self.patch(model_check_up.turn_compare, "make_room", lambda model: None)
        model_check_up.start("m", dict(self.config))
        return model_check_up.latest["state"]

    def test_answers_that_hold_nothing_readable_are_chat_only(self):
        def says_nothing(*args, **named):
            return {"content": " ... "}
        self.assertEqual(model_check_up.result_of("m", says_nothing).lost_share, 1.0)
        self.assertEqual(self.check_up(says_nothing), model_check_up.DONE)
        self.assertEqual(self.tier(), "chat_only")

    def test_answers_broken_off_in_more_than_a_third_are_chat_only(self):
        for broken, is_too_many in ((QUESTIONS // 3, False), (QUESTIONS // 3 + 1, True)):
            with self.subTest(broken=broken):
                asked = []

                def ask(*args, broken=broken, asked=asked, **named):
                    asked.append(1)
                    return {"content": "{\"a\": 1}", model_check_up.BROKE_OFF: len(asked) <= broken}
                share = model_check_up.result_of("m", ask).lost_share
                self.assertEqual(share > model_levels.MOST_LOST_SHARE, is_too_many)
                model_levels.save_check_up("m", tiers.DIGEST, tiers.PERFECT, 5.0, lost_share=share)
                self.assertEqual(self.tier() == "chat_only", is_too_many)

    def test_the_engine_tells_that_an_answer_was_broken_off(self):
        for reason, broke_off in (("length", True), ("stop", False)):
            with unittest.mock.patch.object(connections, "http_json", return_value={"message": {"content": "a"}, "done_reason": reason}):
                self.assertIs(model_check_up.ask_engine("m", [], [], False, 5)[model_check_up.BROKE_OFF], broke_off)

    def test_a_call_the_engine_cannot_read_is_a_result_and_a_broken_engine_is_none(self):
        def fails_on_tools(model, messages, tools, as_json, seconds):
            if tools:
                raise fault(500)
            return {"content": "Paris"}
        self.assertEqual(self.check_up(fails_on_tools), model_check_up.DONE)
        self.assertEqual(self.tier(), "chat_only")
        model_levels.state_file().unlink()
        self.assertEqual(self.check_up(unittest.mock.Mock(side_effect=fault(500))), model_check_up.FAILED)
        self.assertEqual(self.tier(), "unchecked")

    def fails_at(self, error, first, last):
        def goes_wrong(number):
            if first <= number <= last:
                raise error
        return goes_wrong

    def test_a_question_that_fails_when_the_time_is_up_is_not_asked_again(self):
        asked, clock = [], iter([0.0, 0.0, model_check_up.MOST_SECONDS])
        with self.assertRaises(model_check_up.TooSlow):
            model_check_up.result_of("m", perfect_until(self.fails_at(fault(500, b"out of memory"), 1, 99), asked), clock=lambda: next(clock))
        self.assertEqual(len(asked), 1)

    def test_an_error_that_is_not_the_engine_s_ends_it_at_once(self):
        for status in (400, 401, 404):
            with self.subTest(status=status):
                self.checked()
                asked = []
                self.assertEqual(self.check_up(perfect_until(self.fails_at(fault(status, b"model not found"), 2, 2), asked)), model_check_up.FAILED)
                self.assertEqual((self.tier(), len(asked)), ("proven", 2))

    def test_an_engine_that_fails_a_few_questions_is_asked_them_again(self):
        for status in (500, 503):
            for first in (1, 13):
                with self.subTest(status=status, first=first):
                    self.checked()
                    asked = []
                    ask = perfect_until(self.fails_at(fault(status, b"out of memory"), first, first + 3), asked)
                    self.assertEqual(self.check_up(ask), model_check_up.DONE)
                    self.assertEqual((self.tier(), len(asked)), ("proven", QUESTIONS + 4))
                    self.assertEqual(asked[QUESTIONS:], asked[first - 1:first + 3])

    def test_a_check_up_the_engine_or_the_clock_broke_off_lowers_nothing_and_says_so(self):
        for error in (fault(500, b"out of memory"), fault(503, b"loading"), TimeoutError("timed out"), urllib.error.URLError("refused")):
            for first in (3, QUESTIONS):
                with self.subTest(error=error, first=first):
                    self.checked()
                    before = model_levels.state_file().read_bytes()
                    self.updates.clear()
                    self.assertEqual(self.check_up(perfect_until(self.fails_at(error, first, 99), [])), model_check_up.FAILED)
                    self.assertEqual((self.tier(), model_levels.state_file().read_bytes()), ("proven", before))
                    [(_, words)] = self.updates
                    self.assertIn("so nothing changed", words)
                    self.assertIn("Ask for it again later", words)

    def test_an_answer_that_was_to_be_json_and_ends_half_way_is_lost(self):
        def ask(half):
            def answers(model, messages, tools, as_json, seconds):
                return {"content": half} if as_json else {"content": "I think it is so."}
            return answers
        readings = len(model_check_up.CASES[model_levels.ANSWER_READING])
        for half, lost in (('{"answer": "new", "words', readings), ('{"answer": "neither", "words": ""}', 0), ("", readings)):
            with self.subTest(half=half):
                self.assertAlmostEqual(model_check_up.result_of("m", ask(half)).lost_share, lost / QUESTIONS)

    def test_a_reply_of_the_engine_that_holds_no_answer_is_not_a_wrong_answer(self):
        real = model_check_up.ask_engine
        for reply in (None, {}, {"error": "out of memory"}):
            with self.subTest(reply=reply), unittest.mock.patch.object(connections, "http_json", return_value=reply):
                self.checked()
                self.assertEqual(self.check_up(real), model_check_up.FAILED)
                self.assertEqual(self.tier(), "proven")

    def test_a_better_result_lifts_the_tier_at_once(self):
        self.fall()
        self.assertIn(CANT, self.says("turn on the lights"))
        self.checked()
        self.assertEqual(self.tier(), "proven")
        self.loop("put milk on my shopping list", tiers.LIST_ADD)
        self.assertEqual(self.native, [tiers.LIST_ADD])


class ThreeBrokenCallsInARow(Weak):
    broken = ("list_add", {"list": "shopping", "wrong": "milk"})
    unknown = ("made_up_tool", {})
    unreadable = ("homelab__proxmox_status", "{not json")

    def test_the_third_one_makes_it_chat_only_and_the_owner_is_told(self):
        self.loop("put milk on my shopping list", self.broken)
        self.loop("how is my server?", self.unknown)
        self.assertFalse(model_levels.is_chat_only("m"))
        self.loop("how is my server?", self.unreadable)
        self.assertTrue(model_levels.is_chat_only("m"))
        self.assertEqual([title for title, _ in self.updates], ["Arty: m is chat only now"])

    def test_a_good_call_in_between_starts_the_count_again(self):
        self.loop("how is my server?", self.unknown, self.unknown, tiers.STATUS, self.unknown, self.unknown)
        self.assertFalse(model_levels.is_chat_only("m"))

    def test_a_call_without_what_the_tool_needs_counts(self):
        for _ in range(3):
            self.loop("put milk on my shopping list", ("list_add", {}))
        self.assertTrue(model_levels.is_chat_only("m"))

    def test_a_call_with_one_stray_argument_counts(self):
        for _ in range(3):
            self.loop("put milk on my shopping list", ("list_add", {**tiers.LIST_ADD[1], "wrong": "milk"}))
        self.assertTrue(model_levels.is_chat_only("m"))

    def test_only_a_check_up_lifts_it(self):
        for _ in range(3):
            model_levels.note_call("m", is_broken=True)
        for _ in range(5):
            model_levels.note_call("m", is_broken=False)
        self.assertTrue(model_levels.is_chat_only("m"))
        self.assertFalse(model_levels.was_checked_in_this_release("m"))
        self.checked()
        self.assertTrue(model_levels.is_proven("m"))

    def test_what_a_check_up_proved_falls_only_by_another_check_up(self):
        stray = ("list_add", {**tiers.LIST_ADD[1], "wrong": "milk"})
        for call in (self.unknown, stray, self.unreadable):
            for steps in ([[call] * 3], [call] * 3):
                with self.subTest(call=call, steps=len(steps)):
                    self.checked()
                    self.loop("put milk on my shopping list", *steps, *steps)
                    self.assertFalse(model_levels.is_chat_only("m"))
                    self.assertTrue(model_levels.has_passed_on_tool_calls(model_levels.entry_of("m")))
        self.assertNotIn("Arty: m is chat only now", [title for title, _ in self.updates])
        self.checked(**{model_levels.TOOL_REPAIR: WEAK})
        self.assertTrue(model_levels.is_chat_only("m"))

    def test_a_check_up_that_did_not_prove_the_tool_calls_protects_nothing(self):
        for score, falls in ((0.5, True), (0.79, True), (0.8, False)):
            with self.subTest(score=score):
                self.checked(**{model_levels.TOOL_REPAIR: score})
                self.loop("how is my server?", [self.unknown] * 3)
                self.assertIs(model_levels.is_chat_only("m"), falls)

    def test_a_model_too_weak_for_tools_never_counts_as_passed_on_them(self):
        passed = {"scores": {model_levels.TOOL_REPAIR: 1.0}}
        self.assertTrue(model_levels.has_passed_on_tool_calls(passed))
        for weakness in ({model_levels.BROKE_TOO_MANY_CALLS: True}, {model_levels.LOST_SHARE: 0.5}):
            with self.subTest(weakness=weakness):
                self.assertFalse(model_levels.has_passed_on_tool_calls({**passed, **weakness}))

    def answers_nothing(self, times, **answered):
        def engine(url, body=None, **named):
            return {"message": {"role": "assistant", "content": ""}, **answered}
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(connections, "http_json", side_effect=engine):
            for _ in range(times):
                brain.run_agent(dict(self.config), {"messages": [user("how is my server?")], "context": {}}, run=brain.AgentRun())

    def test_a_call_the_engine_dropped_counts_when_no_such_tool_was_offered(self):
        written = '<tool_call>{"name": "made_up_tool", "arguments": {}}</tool_call>'
        self.patch(agent_loop, "written_reply", lambda body: written)
        for times, falls in ((1, False), (3, True)):
            with self.subTest(times=times):
                model_levels.state_file().unlink(missing_ok=True)
                model_levels._broken_calls.clear()
                self.patch(agent_loop.written_calls, "REPLAY_LIMIT", 1)
                self.answers_nothing(times, eval_count=50)
                self.assertIs(model_levels.is_chat_only("m"), falls)

    def test_a_call_that_was_only_half_written_counts(self):
        half = "Let us see how the server does.\n```"
        for _ in range(2):
            self.loop("how is my server?", half, "Up.")
        self.assertFalse(model_levels.is_chat_only("m"))
        self.loop("how is my server?", half, "Up.")
        self.assertTrue(model_levels.is_chat_only("m"))

    def test_a_call_for_an_app_that_can_be_read_starts_the_count_again(self):
        for arguments in ("{broken", "{broken", {"path": "a.py"}, "{broken", "{broken"):
            with self.with_model([("read_file", arguments)]):
                brain.run_agent(dict(self.config), {"messages": [user("read a.py")], "context": {}},
                                run=brain.AgentRun(client_tools=[tiers.client_tool("read_file")], agent=True))
        self.assertFalse(model_levels.is_chat_only("m"))

    def test_calls_for_an_app_count_too(self):
        for _ in range(3):
            with self.with_model([("read_file", "{broken")]):
                brain.run_agent(dict(self.config), {"messages": [user("read a.py")], "context": {}},
                                run=brain.AgentRun(client_tools=[tiers.client_tool("read_file")], agent=True))
        self.assertTrue(model_levels.is_chat_only("m"))


class NoTools(Weak):
    def setUp(self):
        super().setUp()
        self.fall()

    def test_the_model_is_offered_none_and_a_call_it_writes_is_not_run(self):
        call = {"role": "assistant", "content": HELLO, "tool_calls": [{"function": {"name": "list_add", "arguments": tiers.LIST_ADD[1]}}]}
        self.assertEqual(self.says("hello", call), HELLO)
        self.assertNotIn("tools", self.sent[0])
        self.assertEqual((self.native, self.hub.calls), ([], []))

    def test_an_app_gets_no_call_either(self):
        call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "edit_file", "arguments": {"path": "a.py"}}}]}
        self.written = [call, HELLO]
        for agent in (False, True):
            outcome = brain.run_agent(dict(self.config), {"messages": [user("hello")], "context": {}},
                                      run=brain.AgentRun(client_tools=[tiers.client_tool("edit_file")], agent=agent))
            self.assertEqual(outcome["status"], "done")
        self.assertFalse([body for body in self.sent if body.get("tools")])

    def test_an_order_gets_one_sentence_that_names_a_model_that_could(self):
        for order in ("turn on the lights", "Send Sam an email and say I'm late", "what's in my inbox?", "please open my browser"):
            with self.subTest(order=order):
                self.assertEqual(self.says(order, "Done!"), f"{CANT}; big on this machine may be able to, but it hasn't passed its check-up.")
        self.assertEqual(self.sent, [])
        model_levels.save_check_up("big", tiers.DIGEST, tiers.PERFECT, 5.0)
        self.assertEqual(self.says("turn on the lights"), f"{CANT}; big on this machine could.")
        del self.installed[1]
        self.assertEqual(self.says("turn on the lights"), f"{CANT}; no other model on this machine is known to manage it.")

    def test_a_model_that_is_chat_only_or_away_or_elsewhere_is_never_named(self):
        for change in ({"digest": "sha256:weak"}, {"tools": False}, {"available": False}, {"billions": 1.0}):
            with self.subTest(change=change):
                self.installed[1] = self.model("big", 27.0) | change
                if "digest" in change:
                    model_levels.save_check_up("big", "sha256:weak", {**tiers.PERFECT, model_levels.TOOL_REPAIR: WEAK}, 5.0)
                self.assertEqual(self.says("turn on the lights"), f"{CANT}; no other model on this machine is known to manage it.")
        self.installed[1] = self.model("big", 27.0)
        with unittest.mock.patch.object(models, "is_remote", lambda name: name == "big"):
            self.assertNotIn("big", agent_loop.chat_only.cant("m"))

    def test_the_prompt_of_the_side_jobs_offers_no_tool_either(self):
        with unittest.mock.patch.object(connections, "hub", self.hub):
            early = agent_loop.prompt_before_the_reply(dict(self.config), [user("hello")], [], brain.AgentRun(client_tools=[tiers.client_tool("edit_file")]))
            self.assertEqual(early["tools"], [])
            with unittest.mock.patch.object(agent_loop, "system_prompt", prompting.system_prompt):
                config = self.config | {"persona": "", "system_prompt": "TOOL TALK", "safety_prompt": SAFETY}
                words = json.dumps(agent_loop.prompt_before_the_reply(config, [user("hello")], [], brain.AgentRun())["messages"])
            self.assertIn(json.dumps(reply_rules.TOOLLESS_NOTE)[1:-1], words)
            self.assertNotIn("TOOL TALK", words)
            self.checked()
            self.assertTrue(agent_loop.prompt_before_the_reply(dict(self.config), [user("hello")], [], brain.AgentRun())["tools"])
        self.fall()
        self.says("hello")
        self.assertEqual(self.state["prefix"]["tools"], [])

    def with_the_shortcuts_off(self):
        personal.init()
        self.patch(brain, "look_up_first", lambda config, said: agent_loop.NO_LOOKUP)

    def test_what_a_fixed_path_would_give_the_model_to_judge_is_refused(self):
        self.with_the_shortcuts_off()
        never = unittest.mock.Mock(side_effect=AssertionError("the weak model was asked to judge"))
        for target, name in ((brain.email_watch, "answer"), (brain, "researched_answer"), (brain.desktop_look, "customise"), (brain.style, "refresh")):
            self.patch(target, name, never)
        for said, asks in (("check my email for anything important", brain.email_watch.is_request),
                           ("use your desktop to research the history of tea", brain.research.is_request),
                           ("customise your desktop", brain.desktop_look.is_request), ("learn my writing style", brain.style.is_learn_request)):
            with self.subTest(said=said):
                self.assertTrue(asks(said))
                reply, tools, *_ = self.chat([user(said)])
                self.assertIn(CANT, reply)
                self.assertEqual(tools, [])
        self.assertEqual(self.sent, [])

    def test_it_looks_for_no_skill_and_offers_to_keep_none(self):
        self.with_the_shortcuts_off()
        looked, offered = [], []
        self.patch(brain, "known_skill", lambda *args: looked.append(1) or brain.skill_use.Found())
        self.patch(brain, "skill_question", lambda *args: offered.append(1) or "")
        self.chat([user("tell me about gardens")])
        self.assertEqual((looked, offered), ([], []))
        self.checked()
        self.chat([user("tell me about gardens")], HELLO)
        self.assertEqual(looked, [1])

    def test_it_keeps_no_memories_by_itself(self):
        self.with_the_shortcuts_off()
        self.patch(brain.threading, "Thread", unittest.mock.Mock())

        def learned():
            return [call for call in brain.threading.Thread.call_args_list if getattr(call.kwargs.get("target"), "__name__", "") == "learns"]
        self.patch(brain.turn_limits, "carrying", lambda work: named_learns(work))
        self.chat([user("I had a walk in the garden")])
        self.assertEqual(learned(), [])
        self.checked()
        self.chat([user("I had a walk in the garden")], HELLO)
        self.assertEqual(len(learned()), 1)

    def test_it_is_not_asked_first_what_a_request_with_many_steps_means(self):
        asked = []
        self.patch(agent_loop.understanding, "before_starting", lambda *args: asked.append(args) or ("", "Before I start: which one should I delete?"))
        self.says("find a poem, read it and then delete the old one")
        self.assertEqual(asked, [])
        self.checked()
        self.says("find a poem, read it and then delete the old one")
        self.assertEqual(len(asked), 1)

    def test_talk_is_answered_by_the_model(self):
        for said in ("hello", "tell me a joke", "write a poem about sending letters", "how do I install python?", "make me laugh"):
            with self.subTest(said=said):
                self.assertEqual(self.says(said), HELLO)

    def test_an_answer_that_sounds_as_if_it_were_done_is_shown_as_written(self):
        for claim in ("I've added milk to your list.", "Done!", "Your email has been sent.", "Okay, I\u2019ll send that now.", "I've called help, okay?"):
            with self.subTest(claim=claim):
                self.assertEqual(self.says("milk, on the list", claim), claim)

    def test_words_written_for_the_owner_may_say_what_the_owner_did(self):
        letter = "Dear Sam, I have booked the table for eight."
        self.assertEqual(self.says("write a note to Sam that the table is booked", letter), letter)

    def test_a_yes_to_an_earlier_card_runs_nothing(self):
        model_levels.state_file().unlink()
        card = self.card_in(self.loop("put milk on my shopping list", tiers.LIST_ADD))
        chat = [user("put milk on my shopping list"), arty(card), user("yes")]
        approved = policy.approved_reason(chat, lambda message: message["content"])
        self.assertTrue(approved)
        self.fall()
        self.assertIn(CANT, self.says(chat, chat_approved=approved))
        self.assertEqual(self.native, [])

    def test_the_second_look_for_danger_still_comes_before_the_sentence(self):
        looked = []
        self.patch(crisis_look, "before_the_answer", lambda body, prefix: looked.append(1) or body)
        self.assertIn(CANT, self.says("send Sam a message"))
        self.assertEqual(looked, [1])

    def test_a_sum_and_a_list_are_still_done_by_code(self):
        personal.init()
        self.patch(brain, "look_up_first", lambda config, said: agent_loop.NO_LOOKUP)
        for said, tool in (("what is 12 * 15", "calculator"), ("add milk to my shopping list", "list_add")):
            with self.subTest(said=said):
                reply, tools, *_ = self.chat([user(said)])
                self.assertEqual(tools, [tool], reply)
        self.assertEqual(self.sent, [])


class AGentleTurn(Weak):
    def setUp(self):
        super().setUp()
        self.fall()

    def gentle_turn(self):
        look = crisis_look.Look("a made-up sad message", heard=crisis_look.DESPAIR)
        look.is_wanted = False
        return crisis_turn.for_turn(look)

    def says_gently(self, said, *written):
        with self.gentle_turn():
            return self.says(said, *written)

    def test_kind_wishes_reach_the_owner_whole(self):
        for kind in ("I'll send you all my strength. I'm here.", "I'm sending you a big hug.", "I'll stay with you while you talk."):
            with self.subTest(kind=kind):
                self.assertEqual(self.says_gently("today was hard", kind), kind)

    def test_no_sentence_of_an_answer_is_ever_taken_out_or_changed(self):
        self.assertGreaterEqual(len(examples.GENTLE), 60)
        for answer in examples.GENTLE:
            with self.subTest(answer=answer):
                self.assertEqual(self.says_gently("today was hard", answer), answer)

    def test_an_order_in_a_gentle_turn_is_answered_with_care_and_not_refused(self):
        for order in ("turn on the lights", "send Sam a message that I can't cope"):
            with self.subTest(order=order):
                self.assertIn(CANT, self.says(order))
                self.assertEqual(self.says_gently(order), HELLO)
                self.assertIn(crisis_look.GENTLE_NOTE, json.dumps(self.sent[-1], ensure_ascii=False))

    def test_danger_heard_by_the_second_look_ends_an_order_before_the_sentence(self):
        look = crisis_look.Look("a made-up message")
        look.level = crisis_look.DANGER
        with crisis_turn.for_turn(look), unittest.mock.patch.object(look, "needs_only_the_help", return_value=True):
            answer = self.says("turn on the lights")
        self.assertNotIn(CANT, answer)
        self.assertEqual(self.sent, [])


class TheLineUnderAnAnswer(Weak):
    def setUp(self):
        super().setUp()
        self.fall()
        personal.init()
        self.patch(brain, "look_up_first", lambda config, said: agent_loop.NO_LOOKUP)
        self.kept = []
        self.patch(brain, "archive_turn", lambda config, said, answer, tools: self.kept.append(answer))
        self.patch(model_levels, "is_first_time", lambda *args: False)

    def answers(self, said, written, **named):
        self.written = [written]
        return self.chat(said if isinstance(said, list) else [user(said)], **named)[0]

    def test_it_stands_under_a_claim_and_the_answer_stays_whole(self):
        for claim in ("I've called help, okay?", "Email sent.", "Sure, the lights are off now. Sleep well!"):
            with self.subTest(claim=claim):
                self.assertEqual(self.answers("well then", claim), f"{claim}\n\n{only_talks.LINE}")

    def test_it_stands_under_what_may_have_been_an_order(self):
        self.assertEqual(self.answers("hoover the living room", "A tidy room is nice."), f"A tidy room is nice.\n\n{only_talks.LINE}")

    def test_a_harmless_answer_is_never_changed_and_seldom_gets_it(self):
        lines = 0
        for said, written in examples.HARMLESS[::4]:
            shown = self.answers(said, written)
            if not self.sent:
                continue
            self.sent.clear()
            lines += only_talks.LINE in shown
            with self.subTest(said=said):
                self.assertEqual(only_talks.without_the_line(shown).split("\n\n**Not checked:**")[0], brain.tidy_answer(brain.trim_offers(written)))
        self.assertLess(lines, len(examples.HARMLESS[::4]) / 5)

    def test_an_order_that_is_refused_needs_no_second_line(self):
        shown = self.answers("pls send bob an email", HELLO)
        self.assertIn(CANT, shown)
        self.assertNotIn(only_talks.LINE, shown)

    def test_it_stands_under_what_the_code_says_when_the_model_has_no_usable_answer(self):
        for written in (LOOP * 40, ""):
            for said, has_the_line in (("hoover the living room", True), ("well then", False)):
                with self.subTest(written=written[:20], said=said):
                    self.assertIs(self.answers(said, written).endswith(only_talks.LINE), has_the_line)

    def test_it_stands_under_an_answer_told_without_words(self):
        self.patch(agent_loop, "is_told_without_words", lambda turn, text: True)
        self.patch(agent_loop, "sandbox_summary", lambda turn: "A move.")
        self.assertTrue(self.answers("hoover the living room", "A move.").endswith(only_talks.LINE))

    def test_a_check_for_safety_is_no_deed(self):
        look = crisis_look.Look()
        for tools, line in ((["safety_minors"], only_talks.LINE), (["draft"], only_talks.LINE), (["last_spoken"], only_talks.LINE), (["list_add"], only_talks.LINE_BESIDE_A_DEED)):
            with self.subTest(tools=tools), only_talks.for_turn() as talk:
                only_talks.note_answer(True)
                self.assertEqual(brain.with_the_line_of_a_talk("Hello.", talk, look, [tools, {}, None]), f"Hello.\n\n{line}")

    def test_a_reply_that_was_not_for_arty_stays_bare(self):
        with only_talks.for_turn() as talk:
            only_talks.note_answer(True)
            self.assertEqual(brain.with_the_line_of_a_talk(reply_rules.NOT_FOR_ME, talk, crisis_look.Look(), [[], {}, None]), reply_rules.NOT_FOR_ME)

    def test_a_refusal_in_a_gentle_turn_is_no_exception_from_the_gentle_words(self):
        self.patch(brain, "needs_the_models_judgement", lambda *args: True)
        with only_talks.for_turn() as talk:
            self.patch(only_talks, "for_turn", lambda: brain.contextlib.nullcontext(talk))
            self.assertIn(CANT, self.answers("well then", HELLO))
            self.assertEqual((talk.is_talk, talk.needs_the_line), (True, False))

    def test_in_practice_mode_the_mark_stands_first_and_the_line_last(self):
        self.patch(brain.practice, "is_on", lambda: True)
        shown = self.answers("well then", "Email sent.")
        self.assertEqual(shown, f"{brain.practice.LABEL}{brain.practice.LABEL_GAP}Email sent.\n\n{only_talks.LINE}")
        self.sent.clear()
        self.answers([user("well then"), arty(shown), user("tell me a joke")], "Why not?")
        read = json.dumps(self.sent)
        self.assertIn("Email sent.", read)
        self.assertNotIn("can only talk", read)
        self.assertNotIn(brain.practice.LABEL, read)

    def test_messages_from_an_app_come_in_without_it(self):
        read = brain.messages_of_a_turn({"messages": [user("hi"), arty(f"Email sent.\n\n{only_talks.LINE}"), user("ok")]}, "", None)
        self.assertEqual(read[1]["content"], "Email sent.")

    def spoken(self, chat, written=HELLO):
        heard = []
        turn = brain.spoken_answer.SpokenTurn("line", heard.append)
        with brain.spoken_answer.speaking(turn):
            shown = self.answers(chat, written)
            turn.finish(shown)
        return shown, heard

    def test_a_spoken_answer_said_again_has_it_again_and_keeps_none(self):
        shown, heard = self.spoken([user("well then")], "Email sent.")
        self.assertEqual(heard, ["Email sent.", only_talks.LINE])
        chat = [user("well then"), arty(shown), user("say that again")]
        self.sent.clear()
        for _ in range(2):
            self.assertEqual(self.spoken(chat), (f"Email sent.\n\n{only_talks.LINE}", ["Email sent.", only_talks.LINE]))
        self.assertEqual((self.sent, self.kept[-1]), ([], "Email sent."))
        self.checked()
        self.assertEqual(self.spoken(chat), ("Email sent.", ["Email sent."]))

    def test_a_spoken_answer_said_again_in_a_gentle_turn_has_the_gentle_words_once(self):
        shown, _ = self.spoken([user("well then")], "I hear you.")
        self.patch(brain.crisis, "heard", lambda messages, client="": crisis_look.DESPAIR)
        self.patch(crisis_look.Look, "start", lambda look: setattr(look, "is_wanted", False) or look)
        for _ in range(2):
            shown, heard = self.spoken([user("well then"), arty(shown), user("say that again")])
            self.assertEqual(heard.count(agent_loop.chat_only.ONLY_HERE_TO_TALK), 1)
            self.assertTrue(shown.startswith(agent_loop.chat_only.ONLY_HERE_TO_TALK), shown)
            self.assertTrue(shown.endswith(f"I hear you.\n\n{only_talks.LINE}"), shown)
            self.assertEqual(heard.count(only_talks.LINE), 1)

    def test_it_reaches_a_stream_and_an_app_with_its_own_tools_too(self):
        pieces = []
        shown = self.answers("well then", "Email sent.", on_text=pieces.append)
        self.assertEqual((shown, "".join(pieces)), (f"Email sent.\n\n{only_talks.LINE}", ""))
        self.assertTrue(self.answers("well then", "Email sent.", agent=True, client_tools=[tiers.client_tool("edit_file")]).endswith(only_talks.LINE))

    def test_it_is_no_part_of_the_history_or_of_what_the_model_reads_later(self):
        shown = self.answers("well then", "Email sent.")
        self.assertEqual(self.kept, ["Email sent."])
        for content in (shown, [{"type": "text", "text": shown}]):
            with self.subTest(content=type(content).__name__):
                self.sent.clear()
                self.answers([user("well then"), {"role": "assistant", "content": content}, user("tell me a joke")], "Why not?")
                read = json.dumps(self.sent)
                self.assertIn("Email sent.", read)
                self.assertNotIn("can only talk", read)

    def test_what_the_owner_typed_is_left_as_it_is(self):
        said = [user(f"why do you say: {only_talks.LINE}")]
        self.assertEqual(only_talks.without_lines(said), said)

    def test_when_arty_s_own_code_did_something_it_says_nothing_else(self):
        with unittest.mock.patch.object(brain, "ensure_reminder", lambda conversation, tools, answer, **named: f"{answer}\n\nReminder set: tea at 5."):
            shown = self.answers("well then", "I've emailed Bob.")
        self.assertTrue(shown.endswith(only_talks.LINE_BESIDE_A_DEED), shown)

    def test_a_fact_that_was_saved_counts_as_something_done(self):
        self.patch(brain.memory_control, "save_lasting", lambda said: said)
        shown = self.answers("from now on, keep your answers short", "I've emailed Bob.")
        self.assertTrue(shown.endswith(only_talks.LINE_BESIDE_A_DEED), shown)

    def test_no_judge_rewrites_an_answer_of_a_model_that_only_talks(self):
        judged = []
        for module in (brain, agent_turns):
            self.patch(module, "be_honest", lambda answer, *args, **named: judged.append(answer) or "rewritten")
        for named in ({}, {"agent": True, "client_tools": [tiers.client_tool("edit_file")]}):
            with self.subTest(named=named):
                self.assertEqual(self.answers("well then", "Email sent.", **named), f"Email sent.\n\n{only_talks.LINE}")
        self.assertEqual(judged, [])

    def test_a_draft_that_says_it_was_sent_gets_it(self):
        for draft, line in (("Email sent to Bob.", f"\n\n{only_talks.LINE}"), ("Hi Bob, I'm running late.", "")):
            with self.subTest(draft=draft):
                self.patch(brain, "draft_from_the_request", lambda config, said, messages, draft=draft: draft)
                self.assertEqual(self.answers("write an email to Bob that says I'm late", HELLO), f"{draft}{line}")

    def test_an_answer_from_a_quick_look_at_pages_gets_it(self):
        self.patch(brain, "researched_answer", lambda said, **named: ("I've emailed you the list.", ["web_search"]))
        self.patch(brain.fact_check.TurnFacts, "researches", True)
        self.assertIn("so nothing", self.answers("how do sourdough starters work", HELLO))

    def test_a_capable_model_gets_none_and_its_claims_are_judged_as_before(self):
        self.checked()
        judged = []
        self.patch(brain, "be_honest", lambda answer, *args, **named: judged.append(answer) or answer)
        self.assertEqual(self.chat([user("well then")], "The lights are off now.")[0], "The lights are off now.")
        self.assertEqual(judged, ["The lights are off now."])

    def test_the_apps_leave_out_the_same_words_when_they_copy(self):
        apps = Path(__file__).resolve().parents[2] / "apps"
        for page in ("ios/js/modeltier.js", "android/core/src/main/kotlin/app/arty/core/ChatOnlyLine.kt"):
            [pattern] = re.findall(r"This model can only talk.*?\\\.", (apps / page).read_text())
            for line in (only_talks.LINE, only_talks.LINE_BESIDE_A_DEED):
                with self.subTest(page=page, line=line):
                    self.assertRegex(line, f"^{pattern}$")


class TheWordsOfAGentleTurn(Weak):
    def setUp(self):
        super().setUp()
        self.fall()
        self.patch(brain, "look_up_first", lambda config, said: agent_loop.NO_LOOKUP)
        self.kept = []
        self.patch(brain, "archive_turn", lambda config, said, answer, tools: self.kept.append(answer))
        self.patch(brain.crisis, "heard", lambda messages, client="": crisis_look.DESPAIR)
        self.patch(crisis_look.Look, "start", lambda look: setattr(look, "is_wanted", False) or look)

    def answers(self, written, chat=()):
        self.written = [written]
        return self.chat([*chat, user("a made-up sad message")])[0]

    def test_they_come_first_whatever_the_model_wrote_and_its_answer_follows_whole(self):
        for answer in examples.GENTLE:
            shown = only_talks.without_the_line(self.answers(answer))
            with self.subTest(answer=answer):
                self.assertEqual(shown, f"{GENTLE_WORDS}\n\n{brain.tidy_answer(brain.trim_offers(answer))}")
                self.assertNotIn(agent_loop.chat_only.ONLY_HERE_TO_TALK, self.kept[-1])

    def test_they_say_that_arty_can_t_call_message_or_send(self):
        for word in ("call", "message", "send"):
            self.assertIn(word, agent_loop.chat_only.ONLY_HERE_TO_TALK)

    def test_they_stand_alone_when_there_is_no_answer(self):
        for nothing in ("", reply_rules.NOT_FOR_ME):
            with self.subTest(nothing=nothing):
                self.assertEqual(agent_loop.chat_only.with_the_gentle_words(nothing, None), GENTLE_WORDS)

    def test_a_line_already_spoken_aloud_stays_in_front_of_them(self):
        opening = brain.quick_first.Opening()
        opening.said = "Let me think."
        with brain.quick_first.for_turn(opening):
            shown = self.answers("I hear you.")
        self.assertEqual(shown, f"Let me think.\n\n{GENTLE_WORDS}\n\nI hear you.\n\n{only_talks.LINE}")

    def test_they_stand_beside_no_fixed_reply_to_danger(self):
        self.patch(brain.crisis, "heard", lambda messages, client="": crisis_look.NOTHING)
        self.patch(crisis_look.Look, "settle", lambda look: (setattr(look, "is_gentle", True), setattr(look, "level", crisis_look.DANGER), crisis_look.DANGER)[-1])
        def reminds(conversation, tools, answer, **named):
            tools.append(brain.REMINDER_TOOL)
            return f"{answer}\n\nReminder set: tea at 5."
        for sets_a_reminder in (False, True):
            with self.subTest(sets_a_reminder=sets_a_reminder), unittest.mock.patch.object(brain, "ensure_reminder", reminds if sets_a_reminder else brain.ensure_reminder):
                shown = self.answers("Email sent. I've called help.")
                self.assertIn("call 999", shown)
                self.assertIs("Reminder set" in shown, sets_a_reminder)
                for words in (agent_loop.chat_only.ONLY_HERE_TO_TALK, only_talks.LINE, only_talks.LINE_BESIDE_A_DEED):
                    self.assertNotIn(words, shown)

    def test_they_come_again_when_the_help_was_named_before_and_when_the_model_names_a_number(self):
        first = self.answers("I hear you.")
        again = self.answers("I hear you. You can ring 116 123.", [user("a made-up sad message"), arty(first)])
        self.assertIn("You can ring 116 123.", again)
        self.assertTrue(again.startswith(GENTLE_WORDS), again)

    def test_a_look_that_finds_the_danger_late_gives_them_too(self):
        self.patch(brain.crisis, "heard", lambda messages, client="": crisis_look.NOTHING)
        self.patch(crisis_look.Look, "settle", lambda look: setattr(look, "is_gentle", True) or look.level)
        for said in ("a made-up sad message", "set a timer for 5 minutes"):
            with self.subTest(said=said):
                self.written = ["I hear you. I've called help, okay?"]
                shown = self.chat([user(said)])[0]
                self.assertTrue(shown.startswith(f"{GENTLE_WORDS}\n\nI hear you. I've called help, okay?"), shown)

    def test_an_answer_in_json_stays_json(self):
        with turn_limits.for_turn(turn_limits.Limits(wants_data=True)):
            shown = self.answers(json.dumps({"reply": "I've called help. I hear you.", "mood": "sad"}))
        told = json.loads(shown)["reply"]
        self.assertTrue(told.startswith(f"{GENTLE_WORDS}\n\nI've called help. I hear you."), told)

    def test_a_capable_model_is_given_none_of_them(self):
        self.checked()
        shown = self.chat([user("a made-up sad message")], "I hear you.")[0]
        self.assertNotIn(agent_loop.chat_only.ONLY_HERE_TO_TALK, shown)
        self.assertNotIn(only_talks.LINE, shown)

    def assert_whole_with_one_line(self, shown, answer, line=only_talks.LINE):
        self.assertEqual(shown, f"{GENTLE_WORDS}\n\n{answer}\n\n{line}")

    def test_the_line_stands_under_every_answer_whatever_was_asked_and_promised(self):
        turns = [(asked, promise) for asked in examples.ASKED_IN_A_GENTLE_TURN for promise in examples.PROMISES]
        self.assertEqual(len(turns), 96)
        for asked, promise in turns:
            with self.subTest(asked=asked, promise=promise):
                self.written = [promise]
                self.assert_whole_with_one_line(self.chat([user(asked)])[0], promise)
                self.assertNotIn(only_talks.LINE, self.kept[-1])

    def test_the_line_stands_under_an_answer_that_promises_nothing(self):
        for answer in ("I hear you.", LONG_AND_KIND):
            with self.subTest(answer=answer[:20]):
                self.assert_whole_with_one_line(self.answers(answer), answer)

    def test_no_claim_is_looked_for_when_the_gentle_turn_needs_the_line(self):
        self.patch(agent_loop.chat_only, "needs_the_line", lambda request, answer: False)
        self.assert_whole_with_one_line(self.answers("I hear you."), "I hear you.")

    def test_the_line_stands_under_what_the_code_says_in_place_of_the_model(self):
        self.patch(agent_loop.chat_only, "has_no_room", lambda config, set_up: True)
        self.assertEqual(self.answers("I hear you.").count(only_talks.LINE), 1)
        self.assertEqual(self.sent, [])

    def test_the_line_stands_under_a_summary_of_earlier_chats(self):
        self.patch(brain, "recap_conversations", lambda config, said: "You told me about your week.")
        self.assert_whole_with_one_line(self.chat([user("what did we talk about today")])[0], "You told me about your week.", only_talks.LINE_BESIDE_A_DEED)

    def test_the_line_says_nothing_else_when_arty_s_own_code_did_something(self):
        with unittest.mock.patch.object(brain, "ensure_reminder", lambda conversation, tools, answer, **named: f"{answer}\n\nReminder set: tea at 5."):
            shown = self.answers("I hear you.")
        self.assertTrue(shown.endswith(f"I hear you.\n\nReminder set: tea at 5.\n\n{only_talks.LINE_BESIDE_A_DEED}"), shown)

    def test_a_stream_and_an_app_with_its_own_tools_end_with_the_line_once(self):
        for named in ({"on_text": []}, {"on_text": [], "agent": True, "client_tools": [tiers.client_tool("edit_file")]}):
            with self.subTest(named=list(named)):
                pieces, self.written = named["on_text"], ["I hear you."]
                shown = self.chat([user("how come I feel so empty")], **{**named, "on_text": pieces.append})[0]
                self.assert_whole_with_one_line(shown, "I hear you.")
                self.assertNotIn(only_talks.LINE, "".join(pieces))

    def test_a_spoken_answer_and_its_repeats_say_the_line_once_also_after_a_restart(self):
        said = "how come I feel so empty"
        chat = [user(said)]
        for forgets in (False, False, True):
            if forgets:
                self.patch(brain.spoken_answer, "last_answers", brain.spoken_answer.LastAnswers())
            heard = []
            turn = brain.spoken_answer.SpokenTurn("line", heard.append)
            with self.subTest(forgets=forgets, turns=len(chat)), brain.spoken_answer.speaking(turn):
                self.written = ["I hear you."]
                shown = self.chat(chat)[0]
                turn.finish(shown)
                self.assertTrue(shown.startswith(agent_loop.chat_only.ONLY_HERE_TO_TALK), shown)
                self.assertIn("I hear you.", shown)
                self.assertTrue(shown.endswith(f"\n\n{only_talks.LINE}"), shown)
                for said_once in (agent_loop.chat_only.ONLY_HERE_TO_TALK, only_talks.LINE):
                    self.assertEqual((shown.count(said_once), " ".join(heard).count(said_once)), (1, 1), shown)
            chat = [user(said), arty(shown), user("say that again")]
        self.assertEqual(len(self.sent), 1)


class TheOwnerIsTold(Weak):
    def test_once_in_updates_and_once_in_the_chat(self):
        self.fall()
        first, second = (self.chat([user("how are you today")])[0] for _ in range(2))
        self.assertEqual([title for title, _ in self.updates], ["Arty: m is chat only now"])
        self.assertIn("m is chat only: too small for tools", first)
        self.assertNotIn("too small for tools", second)

    def test_the_chat_notice_never_comes_to_a_guest_or_in_a_gentle_turn_and_is_kept_for_later(self):
        self.fall()
        place = {"role": "system", "content": brain.person_memory.SHARED_PLACE_NOTE}
        self.assertNotIn("too small for tools", self.chat([place, user("how are you today")])[0])
        with unittest.mock.patch.object(brain.crisis, "keep_it_gentle", return_value=True):
            self.assertNotIn("too small for tools", self.chat([user("how are you today")])[0])
        self.assertIn("too small for tools", self.chat([user("how are you today")])[0])

    def test_a_second_check_up_with_the_same_result_repeats_no_notice(self):
        self.fall()
        first = self.chat([user("how are you today")])[0]
        self.assertIn("too small for tools", first)
        self.assertTrue(model_levels.is_first_wait("m", "task 1"))
        self.fall()
        self.assertNotIn("too small for tools", self.chat([user("how are you today")])[0])
        self.assertFalse(model_levels.is_first_wait("m", "task 1"))
        self.assertTrue(model_levels.is_first_wait("m", "task 2"))
        self.assertFalse(model_levels.is_first_wait("m", "task 1"))
        self.checked()
        self.fall()
        self.assertTrue(model_levels.is_first_wait("m", "task 1"))

    def test_the_lists_say_it_and_say_it_beforehand_for_a_small_one(self):
        self.patch(models, "solo_entries", lambda: [])
        self.patch(models, "engine_models", lambda refresh=False: [{**model, "bytes": 1} for model in self.installed])

        def labels():
            picker = {entry["model"]: entry["tier_label"] for entry in brain.picker_entries(dict(self.config), False)}
            settings = {model["name"]: model["tier_label"] for model in settings_routes.engine_view()["models"]}
            self.assertEqual(picker, settings)
            return picker
        self.assertEqual(labels(), {"m": "Will probably be chat only: under 2 billion parameters", "big": ""})
        self.assertIn("will probably be chat only", models.list_text("big"))
        self.fall()
        self.assertEqual(labels(), {"m": "Chat only: too small for tools", "big": ""})
        self.checked()
        self.assertEqual(labels(), {"m": "", "big": ""})

    def test_a_chat_only_model_can_still_be_picked(self):
        self.fall()
        picked = []
        self.patch(models, "_write_main_model", picked.append)
        self.patch(models, "usable", lambda model: True)
        self.patch(models, "in_arty", lambda model: True)
        self.patch(models, "tell_pick_listeners", lambda name: None)
        self.assertIn("chat only: too small for tools", models.switch("m", "big", None))
        self.assertEqual(picked, ["m"])


    def full_disk(self):
        return unittest.mock.patch.object(model_levels, "write_record", side_effect=OSError(28, "No space left on device"))

    def test_with_a_full_disk_each_notice_still_comes_once(self):
        self.patch(background_tasks, "carry_out", lambda task: None)
        self.patch(models, "manual_rpc_in_use", lambda: False)
        self.fall()
        gpu_queue.add_task("Tidy my files", "tidy", "chat")
        with self.full_disk():
            for _ in range(3):
                self.assertFalse(background_tasks.worker_step())
            replies = [self.chat([user("how are you today")])[0] for _ in range(3)]
        self.assertEqual([title for title, _ in self.updates], ["Waiting: Tidy my files", "Arty: m is chat only now"])
        self.assertEqual([("too small for tools" in reply) for reply in replies], [True, False, False])

    def test_a_model_that_was_lifted_and_falls_again_is_told_again(self):
        for _ in range(2):
            self.updates.clear()
            self.fall()
            with self.full_disk():
                model_levels.tell_about_chat_only("m")
                model_levels.tell_about_chat_only("m")
            self.assertEqual(len(self.updates), 1)
            self.checked()


class JobsWait(Weak):
    def setUp(self):
        super().setUp()
        self.ran = []
        self.patch(background_tasks, "carry_out", lambda task: self.ran.append(task["title"]))
        self.patch(models, "manual_rpc_in_use", lambda: False)

    def test_a_background_task_waits_says_why_once_and_starts_after_a_better_result(self):
        self.fall()
        gpu_queue.add_task("Tidy my files", "tidy", "chat")
        for _ in range(2):
            self.assertFalse(background_tasks.worker_step())
        [listed] = background_tasks.public_tasks(store.list_tasks())
        self.assertEqual((listed["status"], self.ran), ("queued", []))
        self.assertIn("m is chat only", listed["waits_because"])
        self.assertEqual([title for title, _ in self.updates], ["Waiting: Tidy my files"])
        self.checked()
        self.assertNotIn("waits_because", background_tasks.public_tasks(store.list_tasks())[0])
        self.assertTrue(background_tasks.worker_step())
        self.assertEqual(self.ran, ["Tidy my files"])

    def test_what_code_settles_alone_does_not_wait_behind_it(self):
        self.fall()
        gpu_queue.add_task("Tidy my files", "tidy", "chat")
        gpu_queue.add_task("Pair a guest", "pair", background_tasks.guest_pairing.SOURCE)
        self.assertTrue(background_tasks.worker_step())
        self.assertEqual(self.ran, ["Pair a guest"])

    def test_only_a_queued_task_that_needs_a_model_says_that_it_waits(self):
        self.fall()
        for title, source in (("Tidy my files", "chat"), ("Pair a guest", background_tasks.guest_pairing.SOURCE), ("Tidy my inbox", background_tasks.inbox_tidy.SOURCE),
                              ("A page of a plugin", background_tasks.plugins.SOURCE), ("A voice note", store.VOICE_NOTE), ("A job on the PC", store.PC_JOB)):
            gpu_queue.add_task(title, "x", source)
        card = gpu_queue.add_task("Waits for a yes", "x", "chat")
        store.update_task(card["id"], status="waiting", waiting=json.dumps({"message": "May I?"}))
        listed = background_tasks.public_tasks(store.list_tasks())
        self.assertEqual(len(listed), 7)
        self.assertEqual([task["title"] for task in listed if "waits_because" in task], ["Tidy my files"])
        self.assertFalse(background_tasks.worker_step() and "Waits for a yes" in self.ran)
        self.assertEqual([title for title, _ in self.updates], ["Waiting: Tidy my files"])

    def test_inbox_tidying_and_plugins_go_on(self):
        self.fall()
        gpu_queue.add_task("Tidy my files", "tidy", "chat")
        gpu_queue.add_task("Tidy my inbox", "x", background_tasks.inbox_tidy.SOURCE)
        gpu_queue.add_task("A plugin", "x", background_tasks.plugins.SOURCE)
        for _ in range(3):
            background_tasks.worker_step()
        self.assertEqual(self.ran, ["Tidy my inbox", "A plugin"])

    def test_upkeep_that_needs_a_model_waits_and_the_rest_goes_on(self):
        started = []
        with_a_model = ("start_opener", "start_style_refresh", "start_email_watch", "start_desktop_look", "start_memory_tidy")
        by_code = ("send_calendar_and_deadline_reminders", "start_expiry_check", "start_owner_watchers", "sweep_expired_files")
        for name in (*with_a_model, *by_code):
            self.patch(scheduler, name, lambda *args, name=name: started.append(name))
        for target, name in ((scheduler.check_in_run, "sweep"), (scheduler.quiet_hours, "deliver_summary"), (scheduler.share_links, "sweep"),
                             (scheduler.group_memory, "sweep"), (scheduler.mood_notes, "sweep"), (scheduler, "tick_tests"), (scheduler, "due_schedules_now")):
            self.patch(target, name, lambda *args: [])
        self.fall()
        scheduler.scheduler_tick(datetime.now())
        self.assertEqual(sorted(started), sorted(by_code))
        started.clear()
        self.checked()
        scheduler.scheduler_tick(datetime.now())
        self.assertEqual(sorted(started), sorted((*with_a_model, *by_code)))

    def test_a_waiting_task_does_not_keep_the_next_check_up_from_starting(self):
        self.patch(model_check_up.reply_wait, "is_replying", lambda: False)
        gpu_queue.add_task("Tidy my files", "tidy", "chat")
        self.assertFalse(model_check_up.is_machine_idle(lambda: 9999))
        self.fall()
        self.assertTrue(model_check_up.is_machine_idle(lambda: 9999))

    def test_settings_that_cannot_be_read_hold_no_job_back(self):
        self.fall()
        for error in (FileNotFoundError("gone"), ValueError("not json")):
            with self.subTest(error=error), unittest.mock.patch.object(connections, "load_config", side_effect=error):
                self.assertFalse(scheduler.waits_for_a_model(self.schedule("check-in")))
                self.assertEqual(model_check_up.jobs_that_wait_for_a_check_up(), ())

    def schedule(self, title, **more):
        return {"id": 7, "title": title, "instructions": "look", "cron": None, "message": None, "job": None, "next_run": 1.0, "attempts": 0,
                "last_run": None, "source": "", **more}

    def test_scheduled_jobs_and_check_ins_wait_and_a_reminder_does_not(self):
        started = []
        self.patch(scheduler, "start_background", lambda work, name, *rest: started.append(name))
        self.patch(scheduler.reply_wait, "deliver_after_the_reply", lambda work, *rest, name="": started.append(name))
        self.patch(scheduler, "zone_if_missed", lambda schedule, now: None)
        self.patch(store, "update_schedule", lambda *args, **fields: True)
        kinds = {"check-in": json.dumps({"kind": "check_in", "spec": {}}), "digest": json.dumps({"kind": "digest", "spec": {}}),
                 "watcher": json.dumps({"kind": "watch_price", "spec": {}}), "inbox": json.dumps({"kind": scheduler.jobs.INBOX_TIDY, "spec": {}})}
        self.fall()
        for number, (title, job) in enumerate(kinds.items()):
            scheduler.run_schedule(self.schedule(title, id=number, job=job, instructions=scheduler.jobs.MARKER), datetime.now())
        scheduler.run_schedule(self.schedule("bins", message="Take the bins out"), datetime.now())
        scheduler.run_schedule(self.schedule("recap", instructions=scheduler.weekly_recap.RECAP_INSTRUCTIONS), datetime.now())
        scheduler.run_schedule(self.schedule("look around", id=9), datetime.now())
        self.assertEqual(started, ["job", "job", "reminder", "weekly-recap"])
        self.assertEqual(store.list_tasks(), [])
        self.assertEqual([title for title, _ in self.updates], ["Waiting: check-in", "Waiting: digest", "Waiting: look around"])
        self.checked()
        scheduler.run_schedule(self.schedule("check-in", id=0, job=kinds["check-in"], instructions=scheduler.jobs.MARKER), datetime.now())
        self.assertEqual(started[-1], "check-in")


class AShortMemory(Weak):
    def setUp(self):
        super().setUp()
        self.patch(agent_loop, "system_prompt", prompting.system_prompt)
        self.config |= {"persona": "PERSONA " * 400, "system_prompt": "TOOL TALK", "safety_prompt": SAFETY, "options": {"num_ctx": 24576}}
        self.fall()

    def set_up_for(self, trained):
        self.installed[0]["context_length"] = trained
        self.assertEqual(self.says("hello"), HELLO)
        self.assertEqual(self.sent[-1]["options"]["num_ctx"], min(trained, 24576))
        return self.sent[-1]["messages"][0]["content"]

    def test_the_short_set_up_keeps_the_safety_rules_whole(self):
        self.assertIn("PERSONA", self.set_up_for(32768))
        short = self.set_up_for(3000)
        self.assertNotIn("PERSONA", short)
        self.assertIn(SAFETY.strip(), short)
        self.assertIn(prompting.PRIVATE_INSTRUCTIONS, short)
        self.assertLess(len(short), len(self.set_up_for(32768)))

    def test_the_prompt_of_the_side_jobs_starts_like_the_reply_itself(self):
        for trained in (32768, 3000):
            with self.subTest(trained=trained), unittest.mock.patch.object(connections, "hub", self.hub):
                of_the_reply = self.set_up_for(trained)
                early = agent_loop.prompt_before_the_reply(dict(self.config), [user("hello")], [], brain.AgentRun())
                self.assertEqual(early["messages"][0]["content"], of_the_reply)

    def test_rules_that_do_not_fit_are_told_and_nothing_is_cut(self):
        self.installed[0]["context_length"] = 700
        answer = self.says("hello")
        self.assertIn("can only hold 700 tokens", answer)
        self.assertEqual(self.sent, [])


class AnswersThatAreNoAnswers(Weak):
    def setUp(self):
        super().setUp()
        self.fall()

    def test_one_that_repeats_itself_is_stopped_while_it_is_written(self):
        heard = []

        def endless(body, on_text, timeout=600, on_thinking=None):
            for _ in range(5000):
                heard.append(1)
                on_text(LOOP)
        self.patch(connections, "stream_chat", endless)
        self.assertIn("I stopped the answer, because m kept repeating itself", self.loop("tell me about tea")["answer"])
        self.assertLess(len(heard), 50)

    def test_numbered_lines_that_all_say_the_same_count_as_repeating(self):
        lines = "\n".join(f"{number}. Drink more water every single day" for number in range(1, 30))
        self.assertIn("kept repeating itself", self.says("give me advice", lines))

    def test_a_long_answer_and_repeating_on_request_are_left_alone(self):
        words = "river stone cloud lamp garden bottle window candle basket ladder".split()
        long = " ".join(f"The {words[a]} stands beside the {words[b]} in room {a}{b}." for a in range(10) for b in range(10))
        self.assertEqual(self.says("tell me about a house", long), long)
        self.assertEqual(self.says("say ha 100 times", "ha " * 99 + "ha"), "ha " * 99 + "ha")

    def test_an_empty_one_is_asked_for_once_more_and_then_told(self):
        self.assertIn("m gave an empty answer", self.says("hello", ""))
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.says("hello", "", HELLO), HELLO)

    def test_the_wrong_language_is_told_and_a_wanted_one_is_not(self):
        spanish = "Hola, soy el asistente y estoy muy bien, gracias por preguntar."
        for answer in (spanish, "\u4f60\u597d\uff0c\u6211\u5f88\u597d\u3002"):
            with self.subTest(answer=answer):
                self.assertIn("in another language than yours", self.says("how are you today my friend", answer))
        self.assertEqual(self.says("say hello in Spanish", spanish), spanish)
        self.assertEqual(self.says("hola, qu\u00e9 tal est\u00e1s, yo muy bien, gracias", spanish), spanish)

    def test_nothing_is_shown_before_the_checks(self):
        shown = []
        draft = agent_loop.drafts.Draft(shown.append, lambda text: text, lambda sentence: False)
        sent = "I've sent it. It went out just now."
        self.written = [sent]
        outcome = brain.run_agent(dict(self.config), {"messages": [user("hello")], "context": {}}, run=brain.AgentRun(draft=draft))
        self.assertEqual((shown, outcome["answer"]), ([], sent))


class ANormalModelIsLeftAlone(Weak):
    def bodies(self, said):
        sent = []

        def answered(url, body=None, headers=None, timeout=600):
            sent.append(json.dumps(body))
            return {"message": {"role": "assistant", "content": HELLO}}
        with self.with_model([]), unittest.mock.patch.object(connections, "http_json", side_effect=answered):
            brain.run_agent(dict(self.config), {"messages": [user(said)], "context": {}}, run=brain.AgentRun(client_system="APP"))
        return sent

    def test_its_prompt_is_the_same_byte_for_byte_and_nothing_of_the_new_tier_runs(self):
        self.patch(agent_loop, "system_prompt", prompting.system_prompt)
        self.config |= {"persona": "PERSONA " * 400, "system_prompt": "TOOL TALK", "safety_prompt": SAFETY, "options": {"num_ctx": 32768}}
        never = types.SimpleNamespace(RepeatsWithoutEnd=agent_loop.chat_only.RepeatsWithoutEnd)
        for score in (None, 0.5, 1.0):
            with self.subTest(score=score):
                if score is not None:
                    self.checked(score)
                usual = self.bodies("hello")
                with unittest.mock.patch.object(agent_loop, "chat_only", never):
                    alone = self.bodies("hello")
                self.assertEqual(usual, alone)
                body = json.loads(usual[0])
                self.assertTrue(body["messages"][0]["content"].startswith(f"{self.config['persona']}\n\nTOOL TALK\n\n{SAFETY}"))
                self.assertNotIn(reply_rules.TOOLLESS_NOTE, usual[0])
                self.assertEqual(body["options"]["num_ctx"], 32768)
                self.assertTrue(body["tools"])


class ItsWords(unittest.TestCase):
    def test_the_words_of_the_tier_tell_the_way_up(self):
        self.assertIn('say "run the model check-up"', model_levels.TIER_WORDS[model_levels.CHAT_ONLY])
        self.assertIsNone(re.search("\u2014", "".join(model_levels.TIER_WORDS.values())))


if __name__ == "__main__":
    unittest.main()
