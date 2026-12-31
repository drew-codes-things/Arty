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
from test_review_tonight import FakeEngine, calls, run_agent, said  # noqa: E402

import agent_loop  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import native_tools  # noqa: E402
import notify  # noqa: E402
import tool_arguments  # noqa: E402

HUB_NAME = "workspace__list_it"
ASKED_ABOUT_OR_REFUSED_FIRST = {"always_allow_inbox_change", "start_background_task", "schedule_task"}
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
