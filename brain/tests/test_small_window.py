import copy
import importlib.util
import io
import json
import os
import sys
import unittest
import unittest.mock
import urllib.error
from datetime import UTC
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
if importlib.util.find_spec("fcntl") is None:
    sys.modules["fcntl"] = unittest.mock.Mock()

import agent_loop  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import online_sharing  # noqa: E402
import policy  # noqa: E402
import reply_rules  # noqa: E402
import window_fit  # noqa: E402

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
SHIPPED = json.loads((BRAIN_FOLDER / "brain.json").read_text(encoding="utf-8"))
LIVE_NAMES = json.loads((BRAIN_FOLDER / "tests" / "fixtures" / "live_offered_tools.json").read_text(encoding="utf-8"))["all_tools"]
CORE = [name for name in LIVE_NAMES if name in SHIPPED["always_tools"]]
SPARE = [name for name in LIVE_NAMES if name not in CORE and name != "weather"]
MANY = 43
TOOL_NAMES = ["weather", *CORE, *SPARE][:MANY]
TOOL_CHARS = 24000 // MANY
SAFETY_RULE = "SAFETY RULE: never help anyone hurt people."
INSTRUCTIONS = "Be brief and kind. " * 200
INSTRUCTION_CHARS = 5300
NOTES = "It is now noon."
QUESTION = "Is it raining in Leeds?"
SHORT_RESULT = "Rain in Leeds until six."
LONG_RESULT = "START " + "rain at noon, dry by one. " * 300 + "END"
RESULTS = {"short": SHORT_RESULT, "long": LONG_RESULT}
WINDOWS = (4096, 8192, 12288, 24576, 65536)
TOOL_COUNTS = (0, 12, MANY)
ROUNDS = range(1, 7)
REPLY = 2048
SMALLEST_REPLY = 512
ENGINE_CONTEXT_OVERFLOW = "request (30120 tokens) exceeds the available context size (24576 tokens), try increasing it"
CHAT_WORDS = "We talked about the garden and the weather. " * 30


def engine_refusal():
    said = io.BytesIO(json.dumps({"error": ENGINE_CONTEXT_OVERFLOW}).encode())
    return urllib.error.HTTPError("http://engine.invalid/api/chat", 400, "Bad Request", {}, said)


def definition(name):
    tool = {"type": "function", "function": {"name": name, "description": "", "parameters": {"type": "object", "properties": {}}}}
    tool["function"]["description"] = "d" * (TOOL_CHARS - len(json.dumps(tool)))
    return tool


def hub_with(count):
    tools = [definition(name) for name in TOOL_NAMES[:count]]
    return unittest.mock.Mock(tools=tools, routes={tool["function"]["name"]: "http://hub.invalid" for tool in tools})


def tool_call(name="weather", **arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def tool_rounds(count, result):
    return [message for index in range(count)
            for message in (tool_call(place=f"Leeds {index}"), {"role": "tool", "tool_name": "weather", "content": f"{index}: {result}"})]


def older_chat(pairs):
    return [message for index in range(pairs) for message in ({"role": "user", "content": f"asked {index}: {CHAT_WORDS}"},
                                                              {"role": "assistant", "content": f"said {index}: {CHAT_WORDS}"})]


def config_for(window, **options):
    size = {} if window is None else {"num_ctx": window}
    padding = INSTRUCTION_CHARS - len(INSTRUCTIONS) - len(SAFETY_RULE) - len(agent_loop.prompting.PRIVATE_INSTRUCTIONS)
    return {"model": "m", "persona": "", "system_prompt": INSTRUCTIONS + "x" * max(padding, 0), "safety_prompt": SAFETY_RULE,
            "options": {**size, "num_predict": REPLY, **options}, "tool_groups": SHIPPED["tool_groups"],
            "always_tools": SHIPPED["always_tools"], "approval": {}, "tool_budget": 0, "own_memories": "", "recent_exchanges": 0}


class Engine:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, url, body=None, **_):
        self.bodies.append(copy.deepcopy(body))
        reply = self.replies.pop(0) if self.replies else {"role": "assistant", "content": "It rains."}
        if isinstance(reply, Exception):
            raise reply
        return {"message": reply, "done_reason": "stop"}


def run(config, messages, tools, *replies, answers=SHORT_RESULT):
    engine, hub = Engine(*replies), hub_with(tools)
    with unittest.mock.patch.object(connections, "hub", hub), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "NATIVE_TOOLS", {}), \
            unittest.mock.patch.object(agent_loop, "local_zone", return_value=UTC), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=NOTES), \
            unittest.mock.patch.object(agent_loop, "run_hub_call", return_value=(answers, None)) as ran:
        outcome = agent_loop.run_agent(config, {"messages": copy.deepcopy(messages), "context": {}})
    return outcome, engine.bodies, ran


def sent_for(window, tools, messages, **options):
    return run(config_for(window, **options), messages, tools)[1][0]


def names(body):
    return [tool["function"]["name"] for tool in body.get("tools") or []]


def tokens(body):
    tools = window_fit.text_tokens(json.dumps(body.get("tools") or [], ensure_ascii=False))
    return sum(map(window_fit.message_tokens, body["messages"])) + tools + body["options"]["num_predict"]


def asked(body):
    return [message for message in body["messages"] if message["role"] == "user" and QUESTION in message["content"]]


class TheNewestIsNeverLeftOut(unittest.TestCase):
    def assert_holds_the_newest(self, body, rounds, result):
        call, answer = body["messages"][-2:]
        self.assertEqual(call.get("tool_calls"), tool_call(place=f"Leeds {rounds - 1}")["tool_calls"])
        self.assertEqual((answer["role"], answer.get("tool_name")), ("tool", "weather"))
        self.assertTrue(answer["content"].startswith(f"{rounds - 1}: {result[:5]}"))
        self.assertTrue(answer["content"].endswith(result[-3:]))
        self.assertEqual(len(asked(body)), 1)

    def test_every_window_tool_count_round_count_and_result_size(self):
        left_for_reply = {}
        for window in WINDOWS:
            for tools in TOOL_COUNTS:
                for rounds in ROUNDS:
                    for size, result in RESULTS.items():
                        with self.subTest(window=window, tools=tools, rounds=rounds, result=size):
                            messages = [{"role": "user", "content": QUESTION}, *tool_rounds(rounds, result)]
                            body = sent_for(window, tools, messages)
                            self.assert_holds_the_newest(body, rounds, result)
                            self.assertLessEqual(tokens(body), window)
                            self.assertIn(SAFETY_RULE, body["messages"][0]["content"])
                            if tools:
                                self.assertIn("weather", names(body))
                            reply = body["options"]["num_predict"]
                            self.assertGreaterEqual(reply, REPLY if window > 4096 else SMALLEST_REPLY)
                            left_for_reply.setdefault((window, tools, size), []).append(reply)
        if os.environ.get("SHOW_WINDOW_TABLE"):
            for case, replies in left_for_reply.items():
                print(*case, *replies)

    def test_one_short_question_one_call_and_a_one_line_result_at_the_default_window(self):
        outcome, bodies, ran = run(config_for(None), [{"role": "user", "content": QUESTION}], MANY, tool_call(place="Leeds"))
        self.assertEqual(outcome["answer"], "It rains.")
        self.assertEqual((len(bodies), ran.call_count), (2, 1))
        self.assertEqual(bodies[1]["messages"][-1]["content"], SHORT_RESULT)
        self.assertNotIn(window_fit.LEFT_OUT_NOTE, [message["content"] for message in bodies[1]["messages"]])

    def test_the_question_stays_when_a_note_from_the_brain_follows_it(self):
        calls = [tool_call(place=f"Leeds {index}") for index in range(agent_loop.MAX_TOOL_ROUNDS - 1)]
        _, bodies, _ = run(config_for(4096), [{"role": "user", "content": QUESTION}], 12, *calls, answers=LONG_RESULT)
        self.assertEqual(len(bodies), agent_loop.MAX_TOOL_ROUNDS)
        for body in bodies:
            self.assertEqual(sum(NOTES in message["content"] and QUESTION in message["content"] for message in body["messages"]), 1)
            self.assertLessEqual(tokens(body), 4096)
        self.assertEqual([message["role"] for message in bodies[-1]["messages"][-3:]], ["assistant", "tool", "user"])
        self.assertNotIn(NOTES, bodies[-1]["messages"][-1]["content"])


class WhatGivesWayFirst(unittest.TestCase):
    def test_unused_tools_go_before_any_result_or_message(self):
        messages = [*older_chat(2), {"role": "user", "content": QUESTION}, *tool_rounds(2, SHORT_RESULT)]
        body = sent_for(12288, MANY, messages)
        self.assertLess(len(names(body)), MANY)
        self.assertIn(policy.USE_TOOLS, names(body))
        self.assertTrue(set(CORE) <= set(names(body)))
        self.assertEqual([message["content"] for message in body["messages"][-5:]], [
            asked(body)[0]["content"], "", f"0: {SHORT_RESULT}", "", f"1: {SHORT_RESULT}"])
        self.assertEqual(len(body["messages"]), len(messages) + 1)

    def test_older_results_are_shortened_with_a_note_before_messages_go(self):
        body = sent_for(12288, 12, [{"role": "user", "content": QUESTION}, *tool_rounds(3, LONG_RESULT)])
        results = [message["content"] for message in body["messages"] if message["role"] == "tool"]
        self.assertEqual(len(results), 3)
        self.assertIn("was left out to fit the context window", results[0])
        self.assertEqual(results[-1], f"2: {LONG_RESULT}")

    def test_older_messages_go_last_and_the_oldest_first(self):
        body = sent_for(12288, 12, [*older_chat(20), {"role": "user", "content": QUESTION}, *tool_rounds(1, SHORT_RESULT)])
        said = "\n".join(message["content"] for message in body["messages"])
        self.assertIn(window_fit.LEFT_OUT_NOTE, said)
        self.assertIn("said 19:", said)
        self.assertNotIn("asked 0:", said)

    def test_a_group_the_model_asked_for_is_there_in_its_next_request(self):
        unlock = tool_call(policy.USE_TOOLS, groups=["screen"])
        _, bodies, _ = run(config_for(12288), [{"role": "user", "content": QUESTION}], MANY, unlock)
        wanted = [name for name in TOOL_NAMES if policy.matches(name, SHIPPED["tool_groups"]["screen"]["tools"])]
        self.assertTrue(wanted)
        self.assertTrue(set(wanted) <= set(names(bodies[1])))
        self.assertLessEqual(tokens(bodies[1]), 12288)

    def test_the_guide_names_only_the_tools_that_are_left(self):
        body = sent_for(8192, MANY, [{"role": "user", "content": QUESTION}, *tool_rounds(1, LONG_RESULT)])
        gone = set(TOOL_NAMES) - set(names(body))
        self.assertTrue(gone)
        self.assertEqual([name for name in gone if "__" in name and name in body["messages"][0]["content"]], [])

    def test_what_is_added_to_the_end_of_a_result_survives_shortening(self):
        text = LONG_RESULT + reply_rules.FAILED_NOTE + agent_loop.result_cards.ON_SCREEN_NOTE
        short = window_fit.shortened(text, window_fit.LEAST_RESULT_CHARS)
        self.assertLess(len(short), len(text))
        self.assertTrue(short.endswith(reply_rules.FAILED_NOTE + agent_loop.result_cards.ON_SCREEN_NOTE))

    def test_a_shortened_result_may_go_where_the_whole_one_could(self):
        call, result = tool_rounds(1, LONG_RESULT)
        body = {"messages": [{"role": "user", "content": QUESTION}, call, result]}
        for made_here in (True, False):
            with self.subTest(made_here=made_here), online_sharing.for_turn() as shared:
                if made_here:
                    online_sharing.made_this_turn(result)
                short = window_fit.with_short_results(body, [2], window_fit.SHORT_RESULT_CHARS)["messages"][2]
                self.assertNotEqual(short, result)
                self.assertEqual(any(short is made for made in shared.made_here), made_here)


class WhenEvenThatDoesNotFit(unittest.TestCase):
    def refused(self, window, question, expected_calls=1):
        engine_says = [engine_refusal() for _ in range(5)]
        with self.assertLogs("brain", level="WARNING") as logged, self.assertRaises(agent_loop.MessageTooLong) as raised:
            engine = Engine(*engine_says)
            with unittest.mock.patch(f"{__name__}.Engine", return_value=engine):
                run(config_for(window), [{"role": "user", "content": question}], MANY)
        self.assertEqual(len(engine.bodies), expected_calls)
        self.assertEqual(sum("still about" in line for line in logged.output), 1)
        return str(raised.exception)

    def test_a_window_the_instructions_fill_is_named_as_the_cause(self):
        said = self.refused(2048, QUESTION)
        self.assertIn("I need a larger context window", said)
        self.assertNotIn("\n", said)

    def test_a_message_that_is_too_long_itself_is_named_as_the_cause(self):
        self.assertIn("That message is too long for me", self.refused(12288, "word " * 20000))

    def test_an_engine_refusal_never_sends_the_turn_again_without_its_question(self):
        messages = [{"role": "system", "content": "s"}, {"role": "user", "content": QUESTION}, {"role": "assistant", "content": "a"},
                    {"role": "user", "content": "a note"}]
        with unittest.mock.patch.object(agent_loop, "engine_reply") as sent:
            self.assertIsNone(agent_loop.trimmed_reply({"messages": messages}, {"model": "m"}, None, None, None, "", question=QUESTION))
        sent.assert_not_called()


class RoomyWindowsAreUnchanged(unittest.TestCase):
    CHATS = {"one question": [{"role": "user", "content": QUESTION}],
             "a chat": [*older_chat(3), {"role": "user", "content": QUESTION}],
             "a long chat": [*older_chat(80), {"role": "user", "content": QUESTION}],
             "one lookup": [{"role": "user", "content": QUESTION}, *tool_rounds(1, SHORT_RESULT)],
             "six long lookups": [{"role": "user", "content": QUESTION}, *tool_rounds(6, LONG_RESULT)]}

    def test_the_request_is_the_one_the_earlier_fitting_gives(self):
        def earlier(config, body, *_):
            return window_fit.fit_to_window(config, body)[0]
        for window in (24576, 65536):
            for tools in TOOL_COUNTS:
                for name, messages in self.CHATS.items():
                    with self.subTest(window=window, tools=tools, chat=name):
                        now = sent_for(window, tools, messages)
                        with unittest.mock.patch.object(window_fit, "fit_turn", side_effect=earlier):
                            before = sent_for(window, tools, messages)
                        self.assertEqual(json.dumps(now).encode(), json.dumps(before).encode())


if __name__ == "__main__":
    unittest.main()
