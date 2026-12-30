import ast
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import agent_loop, background_tasks, brain, connections  # noqa: E402
from watched_calls import setUpModule  # noqa: E402, F401

import browser_sight  # noqa: E402
import native_calls  # noqa: E402
import sight_risk  # noqa: E402

SERVERS = Path(__file__).resolve().parents[2] / "mcp"
UNDECLARED = {"typed_home_address": True, "home_address": "http://192.168.7.20", "approved": True, "_meta": {"arty/home_address": "http://192.168.7.20"}}


def is_a_tool(function) -> bool:
    return any("tool" in ast.unparse(decorator) for decorator in function.decorator_list)


def arguments_of(server: Path) -> dict:
    functions = [node for node in ast.parse(server.read_text(encoding="utf-8")).body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return {f"{server.stem.removesuffix('_server')}__{function.name}": [argument.arg for argument in function.args.args + function.args.kwonlyargs]
            for function in functions if is_a_tool(function)}


def definition(name: str, arguments: list) -> dict:
    return {"type": "function", "function": {"name": name, "description": "x", "parameters": {
        "type": "object", "properties": {argument: {} for argument in arguments}}}}


class EveryTool(unittest.TestCase):
    def setUp(self):
        self.of_the_hub = {name: arguments for server in sorted(SERVERS.glob("*_server.py")) for name, arguments in arguments_of(server).items()}
        hub = connections.ToolHub()
        hub.tools = [definition(name, arguments) for name, arguments in self.of_the_hub.items()]
        hub.routes = {name: f"{connections.HUB_URL}/x/{name}" for name in self.of_the_hub}
        hub.loaded_at = float("inf")
        self.sent, self.ran = [], []
        for patch in (unittest.mock.patch.object(connections, "hub", hub),
                      unittest.mock.patch.object(connections, "http_json", side_effect=self.answer),
                      unittest.mock.patch.object(connections, "load_config", return_value={"model": "m"}),
                      unittest.mock.patch.object(connections.tryout_tools, "held", return_value=None),
                      unittest.mock.patch.object(native_calls, "native_tool_result", side_effect=self.run_native),
                      unittest.mock.patch("tool_sandbox.refusal", return_value=""),
                      unittest.mock.patch("page_grading.refusal", return_value=None),
                      unittest.mock.patch("tool_sandbox.run_confined", side_effect=lambda name, act, *rest: act()),
                      unittest.mock.patch("shopping.fetch_tool_text", return_value="read")):
            self.enterContext(patch)

    def answer(self, url, body=None, headers=None, timeout=None):
        self.sent.append((body, headers))
        return "done"

    def run_native(self, name, arguments, *rest):
        self.ran.append(arguments)
        return "done", None

    def assert_only_declared(self, seen: list, declared: list, name: str):
        self.assertEqual([set(arguments) & set(UNDECLARED) - set(declared) for arguments in seen], [set()], name)
        self.assertEqual(set(seen[0]), set(declared), name)

    def with_undeclared(self, declared: list) -> dict:
        return {**UNDECLARED, **dict.fromkeys(declared, "x")}

    def test_there_are_tools_to_look_at(self):
        self.assertGreater(len(self.of_the_hub), 50)
        self.assertEqual(self.of_the_hub["workspace__browser_grade"], ["url"])
        self.assertGreater(len(native_calls.NATIVE_TOOLS), 50)

    def test_the_hub_client_sends_only_what_a_tool_declares(self):
        for name, declared in self.of_the_hub.items():
            self.sent.clear()
            connections.hub.call(name, self.with_undeclared(declared))
            self.assert_only_declared([body for body, _ in self.sent], declared, name)
            self.assertNotIn(connections.HOME_ADDRESS_HEADER, self.sent[0][1])

    def test_a_stored_call_runs_only_with_what_a_tool_declares(self):
        for name, declared in self.of_the_hub.items():
            self.sent.clear()
            background_tasks.approved_call_result({"name": name, "arguments": self.with_undeclared(declared)}, background_tasks.Job({"messages": []}))
            self.assert_only_declared([body for body, _ in self.sent], declared, name)

    def test_an_own_tool_gets_only_what_it_declares(self):
        for name, tool in native_calls.NATIVE_TOOLS.items():
            declared = list(tool["function"]["parameters"]["properties"])
            self.ran.clear()
            native_calls.run_native(name, self.with_undeclared(declared), {}, False, None)
            self.assert_only_declared(self.ran, declared, name)

    def test_the_model_can_only_ask_with_what_a_tool_declares(self):
        for name, declared in [*self.of_the_hub.items(), *((name, tool["function"]["parameters"]["properties"]) for name, tool in native_calls.NATIVE_TOOLS.items())]:
            if declared:
                self.assert_only_declared([agent_loop.repair_arguments(name, self.with_undeclared(declared))], declared, name)
        self.assertEqual(agent_loop.repair_arguments("workspace__browser_grade", {"typed_home_address": True}), {})

    def test_the_tools_address_judges_and_runs_only_what_a_tool_declares(self):
        handler, judged = object.__new__(brain.Handler), []
        with unittest.mock.patch.object(handler, "send_json"), unittest.mock.patch.object(brain, "private_upload", return_value=None), \
                unittest.mock.patch.object(brain.policy, "approval_reason", side_effect=lambda name, arguments, *rest: judged.append(arguments)), \
                unittest.mock.patch.object(brain, "know_the_page"), unittest.mock.patch.object(connections, "load_config", return_value={}):
            for name, declared in self.of_the_hub.items():
                if name in brain.browser_apps.TOOLS | brain.browser_sight.TOOLS | brain.open_page.TOOLS:
                    continue
                self.sent.clear()
                judged.clear()
                handler.call_tool(name, {"arguments": self.with_undeclared(declared), "home_address": "http://192.168.7.20"})
                self.assert_only_declared(judged, declared, name)
                self.assert_only_declared([body for body, _ in self.sent], declared, name)
                self.assertNotIn(connections.HOME_ADDRESS_HEADER, self.sent[0][1])

    def test_only_a_click_by_sight_takes_its_sealed_approval_along(self):
        click = {name: "x" for name in self.of_the_hub[browser_sight.PRESS_TOOL]}
        sealed = sight_risk.with_approval("k", click, ["Continue"], False, True)
        connections.hub.call(browser_sight.PRESS_TOOL, {**sealed, "approved": True})
        connections.hub.call("workspace__browser_click", {"target": "7", sight_risk.APPROVAL: sealed[sight_risk.APPROVAL]})
        self.assertEqual([body for body, _ in self.sent], [sealed, {"target": "7"}])
        self.assertTrue(sight_risk.is_sealed("k", click, self.sent[0][0][sight_risk.APPROVAL]))

    def test_a_typed_home_address_goes_beside_the_call(self):
        connections.hub.call("workspace__browser_grade", {"url": "http://192.168.7.20/"}, home_address="http://192.168.7.20")
        body, headers = self.sent[0]
        self.assertEqual((body, headers[connections.HOME_ADDRESS_HEADER]), ({"url": "http://192.168.7.20/"}, "http://192.168.7.20"))

    def test_the_press_a_yes_was_for_goes_beside_the_call(self):
        typing = {"target": "2", "text": "bye", "submit": True}
        connections.hub.call("workspace__browser_type", typing, approved_press="Delete%20account")
        connections.hub.call("workspace__browser_type", {**typing, "approved_press": "Delete%20account"})
        (body, headers), (plain, plain_headers) = self.sent
        self.assertEqual((body, plain, headers[connections.APPROVED_PRESS_HEADER]), (typing, typing, "Delete%20account"))
        self.assertNotIn(connections.APPROVED_PRESS_HEADER, plain_headers)

    def test_what_was_last_seen_of_a_file_goes_beside_the_call(self):
        saving = {"path": "notes.txt", "content": "tea"}
        with connections.only_if_still("ab12"):
            connections.hub.call("workspace__write_file", saving)
        connections.hub.call("workspace__write_file", saving)
        (body, headers), (plain, plain_headers) = self.sent
        self.assertEqual((body, plain, headers[connections.LAST_SEEN_HEADER]), (saving, saving, "ab12"))
        self.assertNotIn(connections.LAST_SEEN_HEADER, plain_headers)


if __name__ == "__main__":
    unittest.main()
