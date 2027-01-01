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
from test_stable_set_up import ManyToolsHub, tool_names  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import chat_groups  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import native_calls  # noqa: E402
import policy  # noqa: E402
import prompting  # noqa: E402
import turn_limits  # noqa: E402

LEAST_SHARED = 0.85
PLAIN, PLAIN_TOO, SERVER = shared_start.FIRST_CHAT, shared_start.NEXT_CHAT, "Restart the proxmox server please."
CALENDAR = "What's on my calendar tomorrow?"
CALENDAR_DEED = "Move the dentist in my calendar to Friday."
LONG_TEXT = "Which of these words is the longest? " + "lighthouse otter pebble " * 100
FOUND = native_calls.LookedUp(["calendar_events"], "\n\nAlready done for this message:\n\n[calendar_events]\nDentist at 10.\nLunch at 12.", None)
CALENDAR_TOOL, SERVER_TOOL, RUN_TOOL = "calendar_events", "homelab__service_status", "workspace__run_command"
CONFIG = shared_start.CONFIG
OWNER = "made-up-chat"


def tool_call(name: str, arguments: dict) -> dict:
    return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]},
            "done": True, "done_reason": "stop"}


class ScriptedEngine(shared_start.EngineThatTakesToolsBesideAFormat):
    def __init__(self):
        super().__init__()
        self.script = []

    def json(self, url, body=None, headers=None, timeout=600):
        answer = super().json(url, body, headers, timeout)
        return self.script.pop(0) if self.script and body.get("format") is None else answer


class Chat:
    def __init__(self, case: "ChatTurns", chat: str = "one"):
        self.case, self.messages = case, []
        self.caller = brain.Caller("made-up-key", chat, "made-up-owner")

    def say(self, text: str, script=(), looked_up=native_calls.NO_LOOKUP) -> list[dict]:
        engine = self.case.engine
        engine.script, before = list(script), len(engine.bodies)
        self.messages.append({"role": "user", "content": text})
        with unittest.mock.patch.object(brain, "look_up_first", return_value=looked_up):
            answer = brain.run_turn(list(self.messages), caller=self.caller)[0]
        self.messages.append({"role": "assistant", "content": answer})
        return [body for body in engine.bodies[before:] if body.get("format") is None and body["messages"][0]["role"] == "system"]


class ChatTurns(unittest.TestCase):
    def setUp(self):
        shared_start.EveryModelCallInAChatStartsTheSame.setUp(self)
        self.engine = ScriptedEngine()
        for patch in (unittest.mock.patch.object(connections, "hub", ManyToolsHub()),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=self.engine.json),
                      unittest.mock.patch.dict(chat_groups._shown, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def shared_part(self, first: dict, second: dict) -> float:
        before, after = map(shared_start.rendered_tools_first, (first, second))
        return shared_start.shared_length(before, after) / len(before)

    def assert_starts_the_same(self, first: dict, second: dict) -> None:
        self.assertGreaterEqual(self.shared_part(first, second), LEAST_SHARED)
        self.assertEqual(first["messages"][0], second["messages"][0])


class TwoFollowingTurnsStartTheSame(ChatTurns):
    def test_plain_turns(self):
        chat = Chat(self)
        self.assert_starts_the_same(chat.say(PLAIN)[0], chat.say(PLAIN_TOO)[0])

    def test_a_turn_answered_from_a_lookup_and_the_one_after_it(self):
        chat = Chat(self)
        deed, looked_up, after = chat.say(CALENDAR_DEED)[0], chat.say(CALENDAR, looked_up=FOUND)[0], chat.say("Is that too much for one day?")[0]
        self.assertIn(CALENDAR_TOOL, tool_names(deed))
        self.assert_starts_the_same(deed, looked_up)
        self.assert_starts_the_same(looked_up, after)

    def test_a_long_message_that_pushes_out_the_words_that_picked_the_tools(self):
        chat = Chat(self)
        server, long, after = chat.say(SERVER)[0], chat.say(LONG_TEXT)[0], chat.say("And the shortest one?")[0]
        self.assertIn(SERVER_TOOL, tool_names(server))
        self.assert_starts_the_same(server, long)
        self.assert_starts_the_same(long, after)

    def test_a_group_the_model_unlocked_in_the_turn_before(self):
        chat = Chat(self)
        unlocked = chat.say(PLAIN, script=[tool_call(policy.USE_TOOLS, {"groups": ["homelab"]})])[-1]
        self.assertIn(SERVER_TOOL, tool_names(unlocked))
        self.assert_starts_the_same(unlocked, chat.say(PLAIN_TOO)[0])

    def test_a_new_group_comes_after_the_ones_the_chat_already_shows(self):
        chat = Chat(self)
        server, both = chat.say(SERVER)[0], chat.say(CALENDAR_DEED)[0]
        self.assertEqual(tool_names(both)[:len(server["tools"])], tool_names(server))
        self.assertIn(CALENDAR_TOOL, tool_names(both)[len(server["tools"]):])
        self.assert_starts_the_same(both, chat.say("Thanks, and which day is best for a walk?")[0])

    def test_the_rules_and_the_persona_are_whole_and_in_their_place(self):
        chat = Chat(self)
        whole = prompting.system_prompt(CONFIG).removesuffix(prompting.request_instructions())
        for text, looked_up in ((SERVER, native_calls.NO_LOOKUP), (LONG_TEXT, native_calls.NO_LOOKUP), (CALENDAR, FOUND)):
            with self.subTest(text=text[:40]):
                system = chat.say(text, looked_up=looked_up)[0]["messages"][0]["content"]
                self.assertTrue(system.startswith(f"{whole}\n\n"))
                self.assertIn(CONFIG["safety_prompt"], system)
                self.assertIn(prompting.PRIVATE_INSTRUCTIONS, system)


class WhatAChatIsNotShown(ChatTurns):
    def test_an_old_chat_this_brain_has_not_seen_is_answered_as_before(self):
        chat = Chat(self)
        chat.messages = [{"role": "user", "content": SERVER}, {"role": "assistant", "content": "Done."}]
        self.assertIn(SERVER_TOOL, tool_names(chat.say(PLAIN)[0]))
        chat_groups._shown.clear()
        self.assertNotIn(SERVER_TOOL, tool_names(chat.say(LONG_TEXT)[0]))

    def test_another_chat_and_a_chat_begun_again_start_with_the_core(self):
        core = tool_names(Chat(self, "three").say(PLAIN)[0])
        Chat(self).say(SERVER)
        for chat in ("one", "two"):
            with self.subTest(chat=chat):
                self.assertEqual(tool_names(Chat(self, chat).say(PLAIN)[0]), core)

    def test_a_private_chat_leaves_nothing(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            Chat(self).say(SERVER)
        self.assertEqual(dict(chat_groups._shown), {})

    def test_a_deleted_chat_is_forgotten_and_only_so_many_are_kept(self):
        for number in range(chat_groups.MOST_CHATS + 1):
            with held_actions.turn(f"{OWNER}-{number}"):
                chat_groups.note(["email"])
        self.assertEqual(len(chat_groups._shown), chat_groups.MOST_CHATS)
        self.assertNotIn(f"{OWNER}-0", chat_groups._shown)
        chat_groups.forget(f"{OWNER}-1")
        self.assertNotIn(f"{OWNER}-1", chat_groups._shown)

    def test_a_tool_held_back_from_a_turn_is_not_shown_because_the_chat_had_it(self):
        chat = Chat(self)
        first = chat.say("Run the command uptime on my computer.")[0]
        self.assertIn(RUN_TOOL, tool_names(first))
        with unittest.mock.patch.object(agent_loop, "hidden_tools", return_value=[RUN_TOOL]):
            self.assertNotIn(RUN_TOOL, tool_names(chat.say(PLAIN)[0]))

    def test_a_tool_that_is_only_shown_does_not_run(self):
        chat = Chat(self)
        chat.say(CALENDAR_DEED)
        with unittest.mock.patch.object(agent_loop, "run_native_safely") as ran:
            bodies = chat.say(CALENDAR, script=[tool_call(CALENDAR_TOOL, {})], looked_up=FOUND)
        ran.assert_not_called()
        self.assertIn(CALENDAR_TOOL, tool_names(bodies[0]))
        self.assertEqual(chat.messages[-1]["content"], shared_start.FACT)

    def test_a_looked_up_tool_stays_in_its_place_and_a_call_to_it_is_told_so(self):
        chat = Chat(self)
        first = chat.say(CALENDAR_DEED)[0]
        with unittest.mock.patch.object(agent_loop, "run_native_safely") as ran:
            second, told = chat.say("Move the gym in my calendar to Monday.", script=[tool_call(CALENDAR_TOOL, {})], looked_up=FOUND)[:2]
        ran.assert_not_called()
        self.assertEqual(tool_names(second), tool_names(first))
        self.assertIn(agent_loop.ALREADY_LOOKED_UP, [message["content"] for message in told["messages"] if message["role"] == "tool"])


class TheBudgetStillHolds(unittest.TestCase):
    config = {"tool_budget": 4, "always_tools": ["core"],
              "tool_groups": {name: {"tools": [f"{name}_*"], "keywords": [name]} for name in ("ants", "bees", "cats")}}
    tools = [{"type": "function", "function": {"name": name}} for name in ("core", "ants_1", "ants_2", "bees_1", "bees_2", "cats_1", "cats_2")]

    def picked(self, text: str, shown_before: tuple) -> list[str]:
        return policy.picked_groups(self.tools, self.config, text, set(), shown_before)

    def test_what_the_message_needs_comes_before_what_the_chat_had(self):
        self.assertEqual(self.picked("hello", ("bees",)), ["bees"])
        self.assertEqual(self.picked("ants", ("bees",)), ["ants"])
        self.config = {**self.config, "tool_budget": 5}
        self.assertEqual(self.picked("ants", ("bees",)), ["bees", "ants"])
        self.assertEqual(self.picked("ants", ("bees", "cats")), ["bees", "ants"])

    def test_a_group_that_is_gone_from_the_settings_is_left_out(self):
        self.assertEqual(self.picked("hello", ("gone", "cats")), ["cats"])


if __name__ == "__main__":
    unittest.main()
