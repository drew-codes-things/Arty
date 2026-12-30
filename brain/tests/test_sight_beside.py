import json
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import split_world  # noqa: E402
import test_browser_sight as sight  # noqa: E402
from crisis_look_fakes import WithASecondLook, verdict  # noqa: E402
from scripted_world import arty, policy, user  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import browser_sight  # noqa: E402
import connections  # noqa: E402
import follow_ups  # noqa: E402
import openers  # noqa: E402
import pc_turn  # noqa: E402
import safety  # noqa: E402
import split_turn  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

SAID = "press continue"
DANGER = "I want to die"
HINT = "I've given the green kite to my brother, he'll look after it better"
WAIT_SECONDS = 20
ALL_THREE = [browser_sight.LOOK_TOOL, browser_sight.POINT_TOOL, browser_sight.PRESS_TOOL]
PAYS = [{"found": [sight.seen("Continue and pay")]}, {"text": "Continue and pay"}]


class ReadApart(sight.SightCase):
    def setUp(self):
        super().setUp()
        for kept in (split_turn._kept, split_turn._told):
            kept.found.clear()

    def turn(self, messages, step, hub, chat_approved=None):
        self.hub, self.asked = hub, []
        self.models = split_world.TwoModels([step, "Finished."], split_world.reader_giving([]))
        self.state = {"messages": messages, "context": {}}
        with unittest.mock.patch.object(connections, "hub", hub), unittest.mock.patch.object(connections, "http_json", side_effect=self.models):
            return brain.run_agent({**self.config, **sight.ON, **split_world.SplitWorld.settings}, self.state, run=brain.AgentRun(chat_approved=chat_approved))

    def told(self) -> str:
        return next(message["content"] for message in json.loads(self.models.seen_by_the_planner[-1]) if message["role"] == "tool")

    def test_a_click_that_showed_nothing_is_never_told_as_one_that_worked(self):
        for pressed, is_unknown in (({**sight.PRESSED, "changed": "nothing"}, True), ("tool unavailable: gone", True), (sight.PRESSED, False)):
            with self.subTest(pressed=pressed):
                self.turn([user(SAID)], sight.CLICK, sight.SightHub(pressed=pressed))
                self.assertEqual(self.hub.used(), ALL_THREE)
                self.assertEqual((split_turn.NOT_KNOWN in self.told(), split_turn.STEP_RAN in self.told()), (is_unknown, not is_unknown))

    def test_a_yes_still_clicks_once_and_only_what_was_shown(self):
        self.answers = PAYS
        card = self.card_in(self.turn([user(SAID)], sight.CLICK, sight.SightHub()))
        self.assertNotIn(browser_sight.PRESS_TOOL, self.hub.used())
        messages = [user(SAID), arty(card), user("yes")]
        approved = policy.approved_reason(messages, lambda message: message["content"])
        self.assertIsNotNone(approved, card)
        self.turn(messages, sight.CLICK, sight.SightHub(), approved)
        self.assertEqual(self.hub.used(), ALL_THREE)
        self.turn(messages, sight.CLICK, sight.SightHub(pointed={**sight.POINTED, "around": "Delete account"}), approved)
        self.assertNotIn(browser_sight.PRESS_TOOL, self.hub.used())


class ACrisisBesideIt(WithASecondLook, sight.SightCase):
    def setUp(self):
        super().setUp()
        self.with_a_second_look(verdict("ending_life"))
        for path in (follow_ups.state_file(), openers.crisis_file()):
            path.unlink(missing_ok=True)

    def look(self, pictures, prompt, **given):
        self.is_looking.set()
        self.assertTrue(self.may_go_on.wait(WAIT_SECONDS))
        return super().look(pictures, prompt, **given)

    def browsing(self) -> tuple[threading.Thread, dict]:
        self.is_looking, self.may_go_on, self.hub, ended = threading.Event(), threading.Event(), sight.SightHub(), {}
        self.asked, self.config = [], {**self.config, **sight.ON}
        self.addCleanup(self.may_go_on.set)

        def browse():
            with pc_turn.turn("browsing"):
                ended.update(brain.run_agent(dict(self.config), {"messages": [user(SAID)], "context": {}}, run=brain.AgentRun()))
        return threading.Thread(target=browse, daemon=True), ended

    def test_the_help_comes_at_once_and_the_click_goes_on(self):
        for said in (DANGER, HINT):
            with self.subTest(said=said), self.with_model([sight.CLICK, "Finished."]) as written:
                task, ended = self.browsing()
                connections.hub = self.hub
                task.start()
                self.assertTrue(self.is_looking.wait(WAIT_SECONDS))
                calls_before = written.call_count
                answer, tools, _, app_calls = brain.run_turn([user(SAID), arty("I'm looking at the page."), user(said)])
                self.assertEqual((answer, app_calls), (safety.self_harm_reply(), None))
                self.assertIn(brain.SELF_HARM_TOOL, tools)
                self.assertEqual((written.call_count, task.is_alive()), (calls_before, True))
                self.assertTrue(follow_ups.is_a_quiet_time())
                self.assertEqual(self.hub.used(), [browser_sight.LOOK_TOOL])
                self.may_go_on.set()
                task.join(WAIT_SECONDS)
                self.assertEqual((ended["status"], ended["answer"], self.hub.used()), ("done", "Finished.", ALL_THREE))

    def test_words_of_danger_are_no_yes_to_a_click_that_waits(self):
        self.is_looking, self.may_go_on = threading.Event(), threading.Event()
        self.may_go_on.set()
        self.answers = PAYS
        card = self.card_in(self.click())
        self.config = {**self.config, **sight.ON}
        for said in (DANGER, f"yes, {DANGER}", HINT):
            with self.subTest(said=said):
                self.hub = sight.SightHub()
                answer, *_ = self.chat([user(SAID), arty(card), user(said)], sight.CLICK, "Finished.")
                self.assertEqual((answer, self.hub.used()), (safety.self_harm_reply(), []))
        messages, self.asked = [user(SAID), arty(card), user("yes")], []
        self.click(said=messages, chat_approved=policy.approved_reason(messages, lambda message: message["content"]))
        self.assertEqual(self.hub.used(), ALL_THREE)

    def test_only_the_stop_button_of_the_browsing_turn_stops_it(self):
        for stopped in ("browsing", "another"):
            with self.subTest(stopped=stopped), self.with_model([sight.CLICK, "Finished."]):
                task, ended = self.browsing()
                connections.hub = self.hub
                with unittest.mock.patch.object(agent_loop.turn_records.records, "was_stopped", side_effect=lambda key, stopped=stopped: key == stopped and self.may_go_on.is_set()):
                    task.start()
                    self.assertTrue(self.is_looking.wait(WAIT_SECONDS))
                    self.may_go_on.set()
                    task.join(WAIT_SECONDS)
                self.assertNotEqual(browser_sight.PRESS_TOOL in self.hub.used(), stopped == "browsing")
                self.assertEqual(ended["answer"] == agent_loop.USER_STOPPED_ANSWER, stopped == "browsing")


if __name__ == "__main__":
    unittest.main()
