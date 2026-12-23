import json
import os
import re
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_shared_prompt_start as shared_start  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import policy  # noqa: E402
import prompting  # noqa: E402
import reply_tags  # noqa: E402
import steering  # noqa: E402
import store  # noqa: E402
import tool_guide  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "live_offered_tools.json"
HUB_NAMES = [name for name in json.loads(FIXTURE.read_text(encoding="utf-8"))["all_tools"] if "__" in name]
STATUS = "All four guests are running and the router answered in two milliseconds, so nothing needs a restart today."
SERVER_QUESTION = "Is my minecraft server up?"
SERVER_JOB = "Check the proxmox status, then restart the desktop guest please."
WEB_NOTE, DESKTOP_NOTE, PHONE_NOTE = "", "You are talking through the desktop app. Keep it short.", "You are on a phone call."
CHATS = (
    (WEB_NOTE, None, ("Give me one short fun fact about otters.", "And one about owls?", "Which one sleeps more?",
                      "Can you read the pdf on my desktop?", "What does page 3 say?", "Thanks, that helps.")),
    (DESKTOP_NOTE, None, ("How do I undo a git commit?", "Write a python function that adds two numbers", "ok now explain it",
                          SERVER_QUESTION, "Restart the proxmox server please.", "Is that safe to do?")),
    (PHONE_NOTE, None, ("I'm so happy, what a lovely morning!", "Tell me something about Cardiff castle", "How old is it?",
                        "Play some music on youtube", "Something calmer please", "Lovely, that will do nicely")),
    (WEB_NOTE, {"version": 1, "outfits": ["casual", "formal"], "moves": True},
     ("Can you explain how rainbows appear?", "Put on something formal", "Why is the sky blue?", "What's my ip address?",
      "And how do I change it?", "Which is better, tea or coffee?")),
    ("You are talking on Telegram.", None,
     ("Write my essay on the causes of the first world war", "Make the opening shorter", "Which philosopher said that life is short?",
      "Explain step by step how to compare two job offers", "Which one matters most?", SERVER_JOB)),
)
TURNS = sum(len(texts) for _, _, texts in CHATS)


class LiveToolsHub(shared_start.FakeHub):
    silent_servers = frozenset()
    is_silent_about = connections.ToolHub.is_silent_about

    def __init__(self):
        self.tools = [shared_start.hub_tool(name) for name in HUB_NAMES]
        self.routes = {name: "x" for name in HUB_NAMES}
        self.called = []

    def call(self, name, arguments, limit=None):
        self.called.append(name)
        return STATUS


class ScriptedReplies:
    def __init__(self):
        self.next = []

    def __call__(self, url, body=None, **kwargs):
        content, calls = self.next.pop(0) if self.next else (shared_start.FACT, [])
        return {"message": {"role": "assistant", "content": content, "tool_calls": calls}, "done": True, "done_reason": "stop",
                "eval_count": 9}


def call_of(name: str, **arguments) -> dict:
    return {"function": {"name": name, "arguments": arguments}}


def tools_text(tools: list) -> str:
    return "".join(json.dumps(tool) for tool in tools)


class Chats(unittest.TestCase):
    def setUp(self):
        shared_start.EveryModelCallInAChatStartsTheSame.setUp(self)
        store.init()
        self.hub, self.replies, self.bodies = LiveToolsHub(), ScriptedReplies(), []
        self.config = dict(shared_start.CONFIG)
        reply = agent_loop.engine_reply

        def noted_reply(body, *args, **kwargs):
            self.bodies.append(json.loads(json.dumps(body)))
            return reply(body, *args, **kwargs)
        for patch in (unittest.mock.patch.object(connections, "hub", self.hub),
                      unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(self.config)),
                      unittest.mock.patch.object(connections, "http_json", side_effect=self.replies),
                      unittest.mock.patch.object(agent_loop, "engine_reply", noted_reply)):
            patch.start()
            self.addCleanup(patch.stop)

    def turn(self, text: str, app_note: str = "", offer: dict | None = None, history: tuple = ()) -> list[dict]:
        self.bodies.clear()
        cues = reply_tags.TurnCues(reply_tags.offered({reply_tags.REQUEST_FIELD: offer})) if offer else None
        app = [{"role": "system", "content": app_note}] if app_note else []
        self.answer = brain.run_turn([*app, *history, {"role": "user", "content": text}], tag_cues=cues)[0]
        return list(self.bodies)

    def every_turn(self) -> list[dict]:
        firsts = []
        for number, (app_note, offer, texts) in enumerate(CHATS):
            self.config["own_memories"] = f"Robin has {number} cats."
            history = []
            for text in texts:
                with self.subTest(text=text):
                    bodies = self.turn(text, app_note, offer, tuple(history))
                    self.assertTrue(bodies, "the turn never reached the model")
                    firsts.append(bodies[0])
                history += [{"role": "user", "content": text}, {"role": "assistant", "content": self.answer}]
        return firsts

    def core(self) -> list[dict]:
        return policy.core_tools([*self.hub.tools, *brain.NATIVE_TOOLS.values()], {**self.config, "tool_budget": 40})

    def set_up(self) -> str:
        whole = prompting.with_tool_guide(prompting.system_prompt(self.config), self.core(), tool_guide.offered_names(self.core()),
                                          prompting.request_instructions())
        return whole.removesuffix(prompting.request_instructions())


class ThirtyTurnsShareOneStart(Chats):
    def test_the_set_up_text_and_the_core_tools_are_the_same_in_every_turn(self):
        bodies = self.every_turn()
        self.assertEqual((len(bodies), TURNS, len(CHATS)), (30, 30, 5))
        system = os.path.commonprefix([body["messages"][0]["content"] for body in bodies])
        tools = os.path.commonprefix([tools_text(body["tools"]) for body in bodies])
        self.assertTrue(system.startswith(self.set_up()))
        self.assertTrue(tools.startswith(tools_text(self.core())))
        self.assertGreaterEqual(len(system) + len(tools), len(self.set_up()) + len(tools_text(self.core())))
        for part in ("persona", "system_prompt", "safety_prompt"):
            self.assertIn(self.config[part], system)

    def test_the_turns_do_differ_after_the_shared_start(self):
        bodies = self.every_turn()
        self.assertGreater(len({body["messages"][0]["content"] for body in bodies}), 5)
        self.assertGreater(len({tools_text(body["tools"]) for body in bodies}), 5)

    def test_nothing_that_belongs_to_one_message_is_in_the_shared_start(self):
        for text in ("It is now", "cats", DESKTOP_NOTE, prompting.BACKGROUND_INSTRUCTIONS):
            self.assertNotIn(text, self.set_up())

    def test_the_privacy_rule_still_follows_the_apps_instructions(self):
        system = self.turn("Why is the sky blue?", DESKTOP_NOTE)[0]["messages"][0]["content"]
        self.assertLess(system.index(tool_guide.HEADING), system.index(DESKTOP_NOTE))
        self.assertLess(system.index(DESKTOP_NOTE), system.index(prompting.PRIVATE_INSTRUCTIONS))


class SettingsChangeTheStart(Chats):
    def start(self) -> tuple[str, str]:
        body = self.turn("Why is the sky blue?")[0]
        return body["messages"][0]["content"], tools_text(body["tools"])

    def test_a_new_persona_or_system_text_changes_the_system_text(self):
        before = self.start()
        for setting in ("persona", "system_prompt", "safety_prompt"):
            with self.subTest(setting=setting), unittest.mock.patch.dict(self.config, {setting: "Something new."}):
                self.assertNotEqual(self.start()[0], before[0])
        self.assertEqual(self.start(), before)

    def test_another_list_of_core_tools_changes_both_parts(self):
        before = self.start()
        with unittest.mock.patch.dict(self.config, {"always_tools": ["calculate", "ask_user"]}):
            system, tools = self.start()
        self.assertNotEqual(system, before[0])
        self.assertNotEqual(tools, before[1])


class ToolsShownButNotForThisMessage(Chats):
    def test_a_call_in_a_reply_from_looked_up_facts_is_not_run_and_words_are_asked_for(self):
        self.replies.next = [("Let me check.", [call_of("fetch__fetch", url="https://example.org")]), ("Yes, it is up.", [])]
        first, second = self.turn(SERVER_QUESTION)
        self.assertEqual(tools_text(first["tools"]), tools_text(self.core()))
        self.assertNotIn("tools", second)
        self.assertNotIn("fetch__fetch", self.hub.called)
        self.assertEqual(self.answer, "Yes, it is up.")

    def test_a_whole_answer_beside_a_needless_call_is_kept(self):
        whole = "The server is up and every guest is running. " * 6
        self.replies.next = [(whole, [call_of("fetch__fetch", url="https://example.org")])]
        self.assertEqual(len(self.turn(SERVER_QUESTION)), 1)
        self.assertEqual(self.answer, whole.strip())

    def test_core_tools_with_no_room_are_not_called_lost_where_only_words_are_wanted(self):
        self.config["options"] = {**self.config["options"], "num_ctx": 8192}
        self.replies.next = [("Yes, it is up.", [])]
        body = self.turn(SERVER_QUESTION)[0]
        self.assertLess(len(body.get("tools") or []), len(self.core()))
        self.assertNotIn("You no longer have", body["messages"][0]["content"])
        self.assertEqual(self.answer, "Yes, it is up.")

    def test_a_core_tool_that_already_ran_for_the_message_is_not_run_again(self):
        found = agent_loop.LookedUp(["research__web_search"], "\n\nAlready looked up for this message.\n[research__web_search]\nIt opened in 1868.", None)
        state = {"messages": [{"role": "user", "content": "Search for it, then add it to my list please."}], "context": {}}
        self.replies.next = [("", [call_of("research__web_search", query="castle")])]
        brain.run_agent({**self.config, "auto_memory": False}, state, run=agent_loop.AgentRun(looked_up=found))
        self.assertNotIn("research__web_search", self.hub.called)
        self.assertIn(steering.ALREADY_LOOKED_UP, [message["content"] for message in state["messages"]])


class TheCoachStartsTheSame(Chats):
    QUESTION = [{"role": "user", "content": "Is the castle open today?"}]
    HINT = "They asked for a reminder to drink water."

    def replied(self, **run) -> dict:
        state = {"messages": [dict(message) for message in self.QUESTION], "context": {}}
        self.bodies.clear()
        brain.run_agent({**self.config, "auto_memory": False}, state, run=agent_loop.AgentRun(**run))
        return state["prefix"]

    def test_the_prompt_made_before_the_reply_is_the_one_the_reply_begins_with(self):
        made = agent_loop.prompt_before_the_reply(self.config, self.QUESTION, [], agent_loop.AgentRun())
        self.assertEqual(made, self.replied())
        self.assertEqual(tools_text(made["tools"][:len(self.core())]), tools_text(self.core()))

    def test_a_hint_leaves_the_tools_of_the_prompt_as_they_were(self):
        found = agent_loop.LookedUp(["research__web_search"], "\n\nAlready looked up for this message.\n[research__web_search]\nIt opened in 1868.", None)
        for looked_up in (None, found):
            with self.subTest(looked_up=bool(looked_up)):
                prefix = self.replied(looked_up=looked_up, hint=lambda made: self.HINT)
                self.assertIn(self.HINT, self.bodies[0]["messages"][-1]["content"])
                self.assertEqual(tools_text(self.bodies[0].get("tools") or []), tools_text(prefix["tools"]))
                self.assertEqual(self.bodies[0]["messages"][0]["content"], prefix["messages"][0]["content"])


class OneAnswerWhereOnlyWordsAreWanted(Chats):
    FIRST, SECOND = "Server is down.", "Yes, it is up."
    NEEDLESS = call_of("fetch__fetch", url="https://example.org")

    def setUp(self):
        super().setUp()
        self.heard = []
        patch = unittest.mock.patch.object(connections, "stream_chat", self.streamed)
        patch.start()
        self.addCleanup(patch.stop)

    def streamed(self, body, on_text, timeout=600, on_thinking=None):
        raw = self.replies("", body)
        for piece in re.findall(r"\S+\s*", raw["message"]["content"]):
            on_text(piece)
        return raw

    def spoken(self, *replies) -> str:
        self.heard.clear()
        self.bodies.clear()
        self.replies.next = list(replies)
        answer = brain.run_turn([{"role": "user", "content": SERVER_QUESTION}], on_text=self.heard.append)[0]
        self.assertTrue(answer.startswith("".join(self.heard)))
        return answer

    def closing(self, *replies) -> str:
        self.replies.next = [("", [call_of("calculate", expression="1+1")]), *replies]
        state = {"messages": [{"role": "user", "content": "Work out 1+1 and say if the server is up."}], "context": {}}
        config = {**self.config, "auto_memory": False, "max_tool_rounds": 2}
        return agent_loop.run_agent(config, state, run=agent_loop.AgentRun())["answer"]

    def test_a_short_answer_beside_a_needless_call_is_followed_by_no_second_answer(self):
        self.assertEqual(self.spoken((self.FIRST, [self.NEEDLESS]), (self.SECOND, [])), self.SECOND)
        self.assertEqual(self.heard, [])

    def test_an_answer_already_shown_is_the_one_that_is_kept(self):
        both = f"{self.FIRST} The router is fine."
        self.assertEqual(self.spoken((both, [self.NEEDLESS]), (self.SECOND, [])), both)
        self.assertEqual(len(self.bodies), 1)

    def test_words_that_only_promise_a_look_are_still_followed_by_the_answer(self):
        for start in ("Let me check.", "Sure.", "Okay, I'll look into it."):
            with self.subTest(start=start):
                self.assertTrue(self.spoken((f"{start} One moment please.", [self.NEEDLESS]), (self.SECOND, [])).endswith(self.SECOND))
                self.assertEqual(len(self.bodies), 2)

    def test_a_short_answer_is_kept_when_the_second_reply_is_empty(self):
        self.assertEqual(self.spoken((self.FIRST, [self.NEEDLESS]), ("", [])), self.FIRST)

    def test_the_closing_round_keeps_its_answer_when_the_second_reply_is_empty(self):
        self.assertEqual(self.closing((self.FIRST, [self.NEEDLESS]), ("", [])), self.FIRST)

    def test_the_closing_round_does_not_answer_with_a_promise(self):
        self.assertNotIn("Let me check", self.closing(("Let me check.", [self.NEEDLESS]), ("", [])))


if __name__ == "__main__":
    unittest.main()
