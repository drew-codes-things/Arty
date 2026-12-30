import dataclasses
import unittest
import unittest.mock

import test_small_window as small_window
from test_small_window import CORE, MANY, QUESTION, SHIPPED, TOOL_NAMES, config_for, definition, names, older_chat, run, tokens, tool_call

from scripted_world import ScriptedWorld

import agent_loop
import drafts
import hidden_notes
import honesty
import policy
import private_text
import window_fit
from proven_model import setUpModule  # noqa: E402, F401

tearDownModule = small_window.tearDownModule
GROUPS = SHIPPED["tool_groups"]
PAGE = ("Contents of https://one.example/lists:\n" + "Lists hold things. " * 300)[:5000]
FETCH = tool_call("fetch__fetch", url="https://one.example/lists")
REMIND = "read https://one.example/lists, then remind me at 9pm to call Sam"
CLAIMS = ("Reminder set for 9pm.", "I've set a reminder for 9pm.")
OWNS_UP = "I can't set reminders here."


def said(text):
    return {"role": "assistant", "content": text}


def tools_named(*tools):
    return [definition(name) for name in tools]


def in_group(name, group):
    return policy.matches(name, GROUPS[group]["tools"])


def ran(window, *replies, request=REMIND, answers=PAGE, before=()):
    return run(config_for(window), [*before, {"role": "user", "content": request}], MANY, *replies, answers=answers)


class TheModelIsToldWhatItLacks(unittest.TestCase):
    def test_it_is_told_the_names_of_the_tools_it_can_not_get_back(self):
        body = ran(8192, FETCH)[1][-1]
        system, offered = body["messages"][0]["content"], names(body)
        gone = [name for name in CORE if name not in offered]
        self.assertTrue(gone)
        told = system.partition("You no longer have ")[2].partition(", whatever an earlier step says")[0]
        for name in gone:
            self.assertIn(name.rsplit("__", 1)[-1], told)
        for name in offered:
            self.assertNotIn(name.rsplit("__", 1)[-1], told.split(", "))

    def test_groups_it_can_ask_for_again_are_listed_beside_the_tool_that_brings_them_back(self):
        body = ran(12288, FETCH)[1][-1]
        self.assertIn(policy.USE_TOOLS, names(body))
        gone = next(group for group in GROUPS if any(in_group(name, group) for name in TOOL_NAMES)
                    and not any(in_group(name, group) for name in names(body)))
        self.assertRegex(body["messages"][0]["content"], rf"use_tools brings a group back: [^\n]*\b{gone}\b")

    def test_a_request_that_fits_says_nothing_of_it(self):
        body = ran(65536, FETCH)[1][-1]
        self.assertNotIn("You no longer have", body["messages"][0]["content"])
        self.assertNotIn("left out to save room", body["messages"][0]["content"])

    def test_names_and_groups_are_kept_apart(self):
        config = {"always_tools": ["core_*"], "tool_groups": {"a": {"tools": ["a_*"]}, "b": {"tools": ["b_*"]}, "c": {"tools": ["c_*"]}}}
        gone = ["core_x", "a_1", "a_2", "b_1", "c_1", "loose"]
        self.assertEqual(policy.named_and_grouped(gone, ["b_2"], config, {"c"}), (["core_x", "b_1", "c_1", "loose"], ["a"]))


class AnUnlockedGroupOutlastsTheToolThatUnlockedIt(unittest.TestCase):
    CONFIG = {"always_tools": ["core_*"], "tool_groups": {
        "wanted": {"tools": ["wanted_*"], "keywords": ["lamp"]}, "asked": {"tools": ["asked_*"]}, "other": {"tools": ["other_*"]}}}
    TOOLS = tools_named(policy.USE_TOOLS, "core_1", "core_2", "core_used", "wanted_1", "asked_1", "asked_2", "other_1", "other_2", "loose")

    def spare(self, requested):
        return policy.spare_tools(self.TOOLS, self.CONFIG, "turn on the lamp", requested, {"core_used"})

    def test_the_drop_order(self):
        self.assertEqual(self.spare({"asked"}), (
            [["other_1", "other_2"], ["wanted_1"]], ["core_2", "core_1", "loose", policy.USE_TOOLS, "asked_2", "asked_1"]))

    def test_a_group_nobody_asked_for_goes_with_the_others(self):
        self.assertEqual(self.spare(set()), (
            [["other_1", "other_2"], ["asked_1", "asked_2"], ["wanted_1"]], ["core_2", "core_1", "loose", policy.USE_TOOLS]))

    def test_at_8192_a_tool_of_the_group_is_there_after_a_page(self):
        steps = FETCH, tool_call(policy.USE_TOOLS, groups=["screen"])
        config = {**config_for(8192), "system_prompt": "Be brief and kind. " * 480}
        body = run(config, [{"role": "user", "content": REMIND}], MANY, *steps, answers=PAGE)[1][-1]
        self.assertNotIn(policy.USE_TOOLS, names(body))
        self.assertTrue([name for name in names(body) if in_group(name, "screen")])
        self.assertLessEqual(tokens(body), 8192)


class AClaimWithoutTheTool(unittest.TestCase):
    def test_it_is_sent_back_once_when_every_tool_is_gone(self):
        bare = {**config_for(4096), "always_tools": [], "tool_groups": {}, "system_prompt": "Be brief and kind. " * 300}
        outcome, bodies, _ = run(bare, [{"role": "user", "content": REMIND}], MANY, said(CLAIMS[1]), said(OWNS_UP))
        self.assertEqual(names(bodies[0]), [])
        self.assertTrue(outcome["answer"].startswith(OWNS_UP))
        self.assertIn("none of that has actually happened", bodies[1]["messages"][-1]["content"])

    def test_an_answer_that_claims_nothing_is_left_alone(self):
        outcome, bodies, _ = ran(8192, FETCH, said("The page says lists hold things."), request="what does https://one.example/lists say?")
        self.assertEqual(len(bodies), 2)
        self.assertIn("lists hold things", outcome["answer"])

    def test_nothing_changes_where_every_tool_fits(self):
        self.assertEqual(len(ran(65536, FETCH, said(CLAIMS[0]))[1]), 2)

    def test_the_claim_check_runs_after_a_page_was_read(self):
        found = [{"text": CLAIMS[0], "correction": OWNS_UP}]
        lacking = {honesty.LACKED_TOOLS: True}
        with unittest.mock.patch.object(honesty, "false_claims", return_value=found) as judged:
            self.assertEqual(honesty.be_honest(CLAIMS[0], ["fetch__fetch"], [], prefix=lacking), OWNS_UP)
            judged.assert_called_once()
            self.assertEqual(honesty.be_honest(CLAIMS[0], ["fetch__fetch", "schedule_task"], [], prefix=lacking), CLAIMS[0])
            self.assertEqual(honesty.be_honest(CLAIMS[0], ["fetch__fetch"], []), CLAIMS[0])
            judged.assert_called_once()

    def test_it_is_not_shown_while_it_is_being_written(self):
        turns = []
        with unittest.mock.patch.object(agent_loop, "agent_round", side_effect=lambda turn, _: turns.append(turn) or {"status": "done"}):
            run(config_for(8192), [{"role": "user", "content": REMIND}], MANY)
        turn = turns[0]
        turn.run = dataclasses.replace(turn.run, draft=drafts.Draft(print, str, bool))
        turn.tool_log.append("fetch__fetch")
        for lacked, held in ((True, True), (False, False)):
            with self.subTest(lacked=lacked):
                turn.lacked_tools = lacked
                self.assertIs(agent_loop.start_draft_round(turn, [])(CLAIMS[1]), held)


class TheReplyIsCheckedKnowingWhatWasLacked(ScriptedWorld):
    def judged_with(self, window):
        self.config["options"] = {"num_ctx": window}
        with unittest.mock.patch.object(honesty, "false_claims", return_value=[]) as judged:
            self.chat([{"role": "user", "content": "tell me about the gardens"}],
                      ("fetch__fetch", {"url": "https://news.example.org/gardens"}), "It is about gardens.")
        return judged.called

    def test_a_chat_that_only_read_is_judged_when_tools_were_left_out(self):
        self.assertTrue(self.judged_with(8192))
        self.assertFalse(self.judged_with(65536))


class WhichToolsCountAsUsed(unittest.TestCase):
    def test_a_tool_used_for_an_earlier_question_may_go(self):
        earlier = [{"role": "user", "content": "open it"}, tool_call("ask_user", question="which?"),
                   {"role": "tool", "tool_name": "ask_user", "content": "the first"}, {"role": "assistant", "content": "Opened."}]
        body = ran(8192, FETCH, before=earlier)[1][-1]
        self.assertNotIn("ask_user", names(body))
        self.assertIn("fetch__fetch", names(body))

    def test_what_is_said_about_tools_later_in_the_round_is_about_those_that_are_left(self):
        with unittest.mock.patch.object(agent_loop, "nudge_to_use_tools", wraps=agent_loop.nudge_to_use_tools) as nudged:
            _, bodies, _ = ran(8192, said("I've set a reminder."), said(OWNS_UP), before=older_chat(1))
        self.assertLess(len(names(bodies[0])), MANY)
        self.assertEqual([tool["function"]["name"] for tool in nudged.call_args.args[1]], names(bodies[0]))


class AskingForGroupsMustBeWorthItsRoom(unittest.TestCase):
    def test_groups_stay_when_offering_them_again_costs_more_than_they_do(self):
        tools = tools_named("small", "kept")
        body = {"model": "m", "options": {"num_predict": 512}, "tools": tools,
                "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": QUESTION + " word" * 200}]}
        big = {**definition(policy.USE_TOOLS), "padding": "p" * 3000}
        offers = []

        def without(whole, left_out, offers_groups):
            offers.append(offers_groups)
            kept = [tool for tool in tools if tool["function"]["name"] not in left_out]
            return {**whole, "tools": [big, *kept] if offers_groups else kept}
        spare = window_fit.SpareTools([["small"]], ["kept"])
        fitted = window_fit.with_fewer_tools({"model": "m", "options": {"num_ctx": 1500}}, body, 1, spare, without)
        self.assertEqual(offers[:2], [True, False])
        self.assertNotIn(policy.USE_TOOLS, names(fitted))


class NotesAreNotRepeatedToThePerson(unittest.TestCase):
    def test_the_notes_for_a_small_window_count_as_private(self):
        for note in (window_fit.SHORTENED_NOTE, agent_loop.tool_guide.LEFT_OUT_TOOLS,
                     agent_loop.tool_guide.OUTSIDE_TEXT_RULE):
            with self.subTest(note=note[:40]):
                repeated = max(hidden_notes.literal_parts(note), key=len).strip()
                self.assertTrue(private_text.repeats_hidden_text(repeated, hidden_notes.private_text_for("", [])))


if __name__ == "__main__":
    unittest.main()
