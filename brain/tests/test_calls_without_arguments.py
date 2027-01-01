import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from proven_model import setUpModule  # noqa: E402, F401
from test_review_tonight import FakeEngine, calls, run_agent, said, tool  # noqa: E402

import agent_loop  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import notify  # noqa: E402
import tool_arguments  # noqa: E402

HUB_NAME = "workspace__list_it"
ASKED_ABOUT_OR_REFUSED_FIRST = {"always_allow_inbox_change", "schedule_task"}
HUB_TOOL = {"type": "function", "function": {"name": HUB_NAME, "description": "", "parameters": {
    "type": "object", "properties": {"text": {"type": "string"}, "to": {"type": "string"}}, "required": ["text"]}}}


def needed_by(tool):
    return tool["function"]["parameters"].get("required") or []


NEEDING = {name: needed_by(tool) for name, tool in [*native_tools.NATIVE_TOOLS.items(), (HUB_NAME, HUB_TOOL)] if needed_by(tool)}


class CallsWithoutArguments(unittest.TestCase):
    def setUp(self):
        self.carried_out = []

        def note(*call, **_more):
            self.carried_out.append(call[0])
            return "done"
        self.hub = connections.ToolHub()
        self.hub.tools, self.hub.routes, self.hub.loaded_at = [HUB_TOOL], {HUB_NAME: "http://127.0.0.1:9/x"}, time.time()
        for patch in (unittest.mock.patch.object(native_calls, "carried_out_by_the_brain", side_effect=lambda *call: (note(*call), None)),
                      unittest.mock.patch.object(agent_loop, "carried_out_in_the_app", side_effect=note),
                      unittest.mock.patch.object(self.hub, "answer_to", side_effect=note),
                      unittest.mock.patch.object(held_actions.holding, "hold", side_effect=note),
                      unittest.mock.patch.object(agent_loop, "was_offered", return_value=True)):
            self.enterContext(patch)

    def answered(self, name, arguments):
        engine = FakeEngine([calls((name, arguments)), said("It needs more.")])
        with leak_guard.kept_or_new():
            outcome, _ = run_agent(engine, [{"role": "user", "content": "please do it"}], self.hub)
        told = [message["content"] for body in engine.chat_bodies[1:] for message in body["messages"] if message["role"] == "tool"]
        return outcome, told

    def test_no_tool_that_needs_something_is_carried_out_and_the_answer_goes_on(self):
        self.assertGreater(len(NEEDING), 50)
        met_first = set()
        for name, needed in NEEDING.items():
            with self.subTest(name=name):
                outcome, told = self.answered(name, {})
                self.assertEqual((self.carried_out, outcome["status"]), ([], "done"))
                hears = bool(told) and all(word in told[-1] for word in ["Nothing happened", *needed])
                if not hears:
                    met_first.add(name)
                self.assertTrue(not hears or outcome["answer"] == "It needs more.", outcome["answer"])
        self.assertEqual(met_first, ASKED_ABOUT_OR_REFUSED_FIRST)

    def test_the_tools_themselves_say_what_is_missing_also_after_a_yes(self):
        for name, needed in NEEDING.items():
            for arguments in ({}, {"made_up": "x"}):
                with self.subTest(name=name, arguments=arguments):
                    told = self.hub.call(name, arguments) if name == HUB_NAME else \
                        native_calls.native_tool_result(name, tool_arguments.in_the_schema(arguments, native_tools.NATIVE_TOOLS[name]), {}, False, None)[0]
                    self.assertTrue(all(word in told for word in ["Nothing happened", *needed]), told)
                    self.assertEqual(self.carried_out, [])

    def test_a_tool_that_needs_nothing_still_runs_without_arguments(self):
        self.answered("list_tasks", {})
        self.assertEqual(self.carried_out, ["list_tasks"])

    def test_a_hub_tool_that_only_says_required_true_runs(self):
        for required, arguments in ((True, {"text": "x"}), (True, {}), ("text", {"text": "x"})):
            schema = {"properties": {"text": {"type": "string"}}, "required": required}
            spec = {"components": {"schemas": {"Form": schema}}, "paths": {"/list_it": {"post": {
                "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Form"}}}}}}}}
            self.carried_out.clear()
            self.hub.loaded_at = 0.0
            with unittest.mock.patch.object(connections, "SERVERS", ("workspace",)), unittest.mock.patch.object(connections, "http_json", return_value=spec):
                self.hub.refresh()
            with self.subTest(required=required, arguments=arguments):
                self.answered(HUB_NAME, arguments)
                self.assertEqual(self.carried_out, [HUB_NAME])

    def test_a_call_that_lacks_something_is_refused_before_its_card(self):
        for name, whole, lacks in (
                ("homelab__media_request", {"title": "Dune", "kind": "film"}, ({}, {"kind": "film"}, {"title": " ", "kind": "film"}, {"title": "Dune", "kind": None})),
                ("workspace__browser_type", {"target": "3", "text": ""}, ({}, {"target": "3"}, {"text": "hello"}, {"target": "", "text": "hello"})),
                ("start_background_task", {"instructions": "compare two phones"}, ({}, {"title": "Phones"}, {"instructions": ""}))):
            for arguments in lacks:
                with self.subTest(name=name, arguments=arguments):
                    outcome, told = self.answered(name, arguments)
                    self.assertEqual((self.carried_out, outcome["answer"]), ([], "It needs more."))
                    self.assertIn(f"{name} was called without what it needs", told[-1])
            with self.subTest(name=name, arguments=whole):
                self.assertIn("I need your OK", self.answered(name, whole)[0]["answer"])

    def test_nothing_of_a_step_runs_when_one_of_its_calls_lacks_something(self):
        engine = FakeEngine([calls(("list_tasks", {}), ("start_background_task", {})), said("It needs more.")])
        with leak_guard.kept_or_new():
            outcome, _ = run_agent(engine, [{"role": "user", "content": "please do it"}], self.hub)
        self.assertEqual((self.carried_out, outcome["answer"]), ([], "It needs more."))
        beside, lacking = [message["content"] for message in engine.chat_bodies[-1]["messages"] if message["role"] == "tool"]
        self.assertIn("another call in this step was made without what it needs", beside)
        self.assertIn("start_background_task was called without what it needs", lacking)

    def test_a_call_for_the_app_is_not_judged_here(self):
        engine = FakeEngine([calls(("start_background_task", {})), said("It needs more.")])
        with leak_guard.kept_or_new():
            outcome, _ = run_agent(engine, [{"role": "user", "content": "please do it"}], self.hub, client_tools=[tool("start_background_task")])
        self.assertNotIn("It needs more.", str(outcome))
        self.assertNotIn("without what it needs", str(engine.chat_bodies))

    def test_a_tool_that_was_not_offered_is_not_said_to_lack_something(self):
        with unittest.mock.patch.object(agent_loop, "was_offered", return_value=False):
            _, told = self.answered("start_background_task", {})
        self.assertEqual(self.carried_out, [])
        self.assertNotIn("without what it needs", str(told))

    def test_only_a_list_of_names_says_what_is_required(self):
        for required, names in ((["text"], ["text"]), ([], []), (True, []), ("text", []), ({"text": True}, []), (None, [])):
            with self.subTest(required=required):
                self.assertEqual(tool_arguments.names_required({"required": required}), names)
        self.assertEqual(tool_arguments.names_required({}), [])

    def test_a_model_that_keeps_leaving_it_out_is_stopped(self):
        engine = FakeEngine([calls(("list_tasks", {}), ("start_background_task", {}))] * 9)
        with leak_guard.kept_or_new():
            outcome, _ = run_agent(engine, [{"role": "user", "content": "please do it"}], self.hub)
        self.assertEqual((self.carried_out, outcome["status"]), ([], "done"))
        self.assertIn("start background task", outcome["answer"])
        self.assertNotIn("list tasks", outcome["answer"])

    def test_a_tool_given_some_of_what_it_takes_judges_that_itself(self):
        self.assertEqual((self.hub.call(HUB_NAME, {"to": "me"}), self.carried_out), ("done", [HUB_NAME]))


class WithoutAMessage(unittest.TestCase):
    def test_nothing_is_sent_and_nobody_is_asked(self):
        with leak_guard.kept_or_new(), unittest.mock.patch.object(notify, "send") as sent:
            for name in ("notify_user", "ask_user"):
                told, waiting = native_calls.run_native(name, {}, {}, False, None)
                self.assertIn("message", told)
                self.assertIsNone(waiting)
        sent.assert_not_called()


if __name__ == "__main__":
    unittest.main()
