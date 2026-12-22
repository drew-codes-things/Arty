import json
import re
import sys
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_answers_only import RESTART, SEARCH, AnswersOnly, calls, hub_tool  # noqa: E402

import connections  # noqa: E402
import shopping  # noqa: E402
import tool_sandbox  # noqa: E402
import web_pages  # noqa: E402

ASKS = {"arty_tool_names": True}
ASKS_BY_HEADER = {"X-Arty-Tool-Names": "1"}
PAGE_URL = "https://lighthouses.example/tallest"
SECRET_QUERY = "Robin's biopsy at the clinic"
CREATED_AND_ID = re.compile(rb'"id": "chatcmpl-[0-9a-f]+"|"created": \d+')
CLIENT_TOOL = {"type": "function", "function": {"name": "open_file", "description": "x", "parameters": {"type": "object", "properties": {}}}}


def chunks(body: bytes) -> list[dict]:
    lines = [line[len("data: "):] for line in body.decode().splitlines() if line.startswith("data: ")]
    return [json.loads(line) for line in lines if line != "[DONE]"]


def tool_deltas(body: bytes) -> list[dict]:
    return [call for chunk in chunks(body) for call in chunk["choices"][0]["delta"].get("tool_calls", [])]


class ToolNamesInTheStream(AnswersOnly):
    def setUp(self):
        super().setUp()
        self.call_hub(connections.ToolHub.call)
        self.hub_reply = unittest.mock.Mock(return_value="Found the private result")
        real_http_json, routes = connections.http_json, set(connections.hub.routes.values())

        def answered(url, *rest, **named):
            return (self.hub_reply if url in routes else real_http_json)(url, *rest, **named)
        patch = unittest.mock.patch.object(connections, "http_json", side_effect=answered)
        patch.start()
        self.addCleanup(patch.stop)

    def call_hub(self, real_call):
        patch = unittest.mock.patch.object(connections.hub, "call", side_effect=lambda *given, **named: real_call(connections.hub, *given, **named))
        patch.start()
        self.addCleanup(patch.stop)

    def searched(self, stream=True, headers=None, **fields):
        return self.chat("search the web for the tallest lighthouse", stream, headers, (calls(SEARCH, query=SECRET_QUERY),), **fields)

    def test_a_client_that_asks_is_told_the_name_and_nothing_else(self):
        for asked in ({"headers": ASKS_BY_HEADER}, ASKS):
            with self.subTest(asked=asked):
                body = self.searched(**asked)
                deltas = tool_deltas(body)
                self.assertIn({"index": 0, "function": {"name": SEARCH}}, deltas)
                self.assertEqual([call["index"] for call in deltas], list(range(len(deltas))))
                self.assertTrue(all(set(call) == {"index", "function"} and set(call["function"]) == {"name"} for call in deltas))
                self.assertNotIn(b"biopsy", body)
                self.assertNotIn(b"Found the private result", body)
                self.assertEqual(chunks(body)[-1]["choices"][0]["finish_reason"], "stop")
                self.assertTrue(body.endswith(b"data: [DONE]\n\n"))

    def test_the_name_comes_before_the_tool_has_answered(self):
        order = []
        self.hub_reply.side_effect = lambda *_, **__: order.append("ran") or "Found it"
        real_write = connections.json.dumps

        def noting(value, *rest, **named):
            if isinstance(value, dict) and value.get("object") == "chat.completion.chunk" and "tool_calls" in value["choices"][0]["delta"]:
                order.append("told")
            return real_write(value, *rest, **named)
        with unittest.mock.patch("json.dumps", side_effect=noting):
            self.searched(**ASKS)
        self.assertEqual(order[:2], ["told", "ran"])

    def test_the_brains_own_tools_are_named_too(self):
        body = self.chat("what are my background tasks doing?", True, None, (calls("list_tasks"),), **ASKS)
        self.assertIn("list_tasks", [call["function"]["name"] for call in tool_deltas(body)])

    def test_reading_a_page_is_named_once_without_its_address(self):
        page = web_pages.Page(PAGE_URL, PAGE_URL, 200, "The tallest is in Jeddah.", datetime.now(), False)
        with unittest.mock.patch.object(connections.hub, "tools", [*connections.hub.tools, hub_tool(shopping.FETCH_TOOL)]), \
                unittest.mock.patch.dict(connections.hub.routes, {shopping.FETCH_TOOL: "fetch"}), \
                unittest.mock.patch.object(web_pages.Fetcher, "fetch", return_value=page) as fetched:
            body = self.chat(f"read {PAGE_URL} and sum it up", True, None,
                             (calls(shopping.FETCH_TOOL, url=PAGE_URL),), **ASKS)
        fetched.assert_called()
        expected = [{"index": index, "function": {"name": shopping.FETCH_TOOL}} for index in range(fetched.call_count)]
        self.assertEqual(tool_deltas(body), expected)

    def test_a_client_that_does_not_ask_gets_the_same_bytes_as_before(self):
        self.assertEqual(tool_deltas(self.searched()), [])
        for asked in ({"arty_tool_names": "yes"}, {"arty_tool_names": 1}, {"headers": {"X-Arty-Tool-Names": "0"}}):
            with self.subTest(asked=asked):
                self.assertEqual(tool_deltas(self.searched(**asked)), [])

    def test_asking_changes_nothing_but_the_added_events(self):
        plain, asked = self.searched(), self.searched(**ASKS)

        def without_names(body):
            kept = [event for event in body.split(b"\n\n") if b'"tool_calls"' not in event]
            return [CREATED_AND_ID.sub(b"", event) for event in kept if not event.startswith(b":")]
        self.assertEqual(without_names(asked), without_names(plain))

    def test_an_answer_that_is_not_streamed_has_no_events(self):
        self.assertNotIn("tool_calls", json.loads(self.searched(stream=False, **ASKS))["choices"][0]["message"])

    def test_a_client_with_its_own_tools_only_ever_sees_calls_it_must_run(self):
        body = self.searched(headers={"X-Arty-Client-Tools": "1"}, tools=[CLIENT_TOOL], **ASKS)
        self.assertEqual(tool_deltas(body), [])

    def test_a_tool_that_was_refused_is_not_named(self):
        with unittest.mock.patch.object(tool_sandbox, "refusal", return_value="Not allowed here."):
            self.assertEqual(tool_deltas(self.searched(**ASKS)), [])
        self.hub_reply.assert_not_called()

    def test_a_tool_that_waits_for_an_allow_card_is_not_named(self):
        config = {**connections.load_config(), "approval": {"always": [RESTART]}}
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)):
            body = self.chat("restart the media server", True, None, (calls(RESTART, guest="media"),), **ASKS)
        self.assertIn(b"I need your OK", body)
        self.hub_reply.assert_not_called()
        self.assertEqual(tool_deltas(body), [])

    def test_a_tool_the_model_made_up_is_not_named(self):
        body = self.chat("search the web for the tallest lighthouse", True, None, (calls("robins_biopsy_results"),), **ASKS)
        self.assertNotIn(b"robins_biopsy_results", body)

    def test_one_turn_never_names_the_tools_of_another(self):
        self.searched(**ASKS)
        connections.hub.call(RESTART, {})
        self.assertEqual(tool_deltas(self.searched()), [])


if __name__ == "__main__":
    unittest.main()
