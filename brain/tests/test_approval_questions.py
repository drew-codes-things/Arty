import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-approval-questions-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_turns  # noqa: E402
import allow_cards  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import policy  # noqa: E402
from test_agent_mode import CONFIG  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text(encoding="utf-8"))
RESTART = "homelab__restart_guest"
REASON = "restart guest 103"


def restart_call():
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": RESTART, "arguments": {"vmid": 103}}}]}, {}


class ApprovalQuestionsReachTheChatWhole(unittest.TestCase):
    def setUp(self):
        offline_turns(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        approvals = unittest.mock.patch.object(app_actions, "STATE_FILE", Path(folder.name) / "app-actions.json")
        approvals.start()
        self.addCleanup(approvals.stop)
        config = {**CONFIG, "conversations_dir": folder.name, "approval": {"always": [RESTART]}}
        self.hub_calls = []
        tool = {"type": "function", "function": {"name": RESTART, "description": "restart a guest",
                                                 "parameters": {"type": "object", "properties": {"vmid": {"type": "integer"}}}}}
        for patch in (unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)),
                      unittest.mock.patch.object(connections.hub, "tools", [tool]),
                      unittest.mock.patch.object(connections.hub, "routes", {RESTART: "homelab"}),
                      unittest.mock.patch.object(connections.hub, "call",
                                                 side_effect=lambda name, arguments: self.hub_calls.append(name) or "restarted")):
            patch.start()

    def turn(self, conversation, *replies):
        with unittest.mock.patch.object(connections, "http_json", side_effect=TimedEngine(*replies)):
            return brain.run_turn(conversation)[0]

    def test_the_question_keeps_its_last_sentence_and_a_yes_then_runs_the_action(self):
        conversation = [{"role": "user", "content": "restart CT 103"}]
        question = self.turn(conversation, restart_call())
        self.assertEqual(question, policy.approval_question(REASON))
        self.assertEqual(self.hub_calls, [])
        self.turn(conversation + [{"role": "assistant", "content": question}, {"role": "user", "content": "yes"}],
                  restart_call(), answer("Restarted."))
        self.assertEqual(self.hub_calls, [RESTART])

    def media_turns(self, name, arguments, reason, said):
        call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}, {}
        config = {**connections.load_config(), "approval": SHIPPED["approval"]}
        tool = {"type": "function", "function": {"name": name, "description": "acts", "parameters": {
            "type": "object", "properties": {field: {"type": "string"} for field in arguments}}}}
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)), \
                unittest.mock.patch.object(connections.hub, "tools", [tool]), \
                unittest.mock.patch.object(connections.hub, "routes", {name: "homelab"}):
            conversation = [{"role": "user", "content": said}]
            question = self.turn(conversation, call)
            self.assertEqual((question, self.hub_calls), (policy.approval_question(reason), []))
            asked = [*conversation, {"role": "assistant", "content": question}]
            self.turn([*asked, {"role": "user", "content": "yes"}], call, answer("Asked."))
            self.assertEqual(self.hub_calls, [name])
            self.turn([*asked, {"role": "user", "content": "no"}], call, answer("Fine."))
            self.assertEqual(self.hub_calls, [name])

    def test_a_scan_waits_for_a_yes(self):
        self.media_turns("homelab__media_scan", {}, "start a scan of your media library", "scan my media library")

    def test_a_request_waits_for_a_yes_to_that_title(self):
        self.media_turns("homelab__media_request", {"title": "Dune", "kind": "film"},
                         "ask your request app, which may approve it at once because its key acts as the app's owner, for "
                         "(title Dune, kind film)", "ask for the film Dune")

    def test_a_forwarded_yes_runs_nothing(self):
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        request = {"role": "user", "content": "restart CT 103"}
        question = self.turn([note, request], restart_call())
        self.assertIsNotNone(policy.asked_reason(question), question)
        asked = [{**request, passed_on.PASSED_ON_FIELD: True}, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]
        self.turn([note, *asked], restart_call(), answer("Shall I?"))
        self.assertEqual(self.hub_calls, [])
        self.turn(asked, restart_call(), answer("Restarted."))
        self.assertEqual(self.hub_calls, [RESTART])

    def test_a_yes_counts_beside_a_quote_and_not_inside_one(self):
        for said, calls in (("> shall I restart it?\nyes", [RESTART]), ("> yes\n\n<context>the phone is charging</context>", [])):
            with self.subTest(said=said):
                self.hub_calls.clear()
                request = {"role": "user", "content": "restart CT 103"}
                question = {"role": "assistant", "content": self.turn([request], restart_call())}
                self.turn([request, question, {"role": "user", "content": said}], restart_call(), answer("Restarted."))
                self.assertEqual(self.hub_calls, calls)

    def approved_in_agent_mode(self, conversation):
        done = {"status": "done", "answer": "Fine.", "tools_used": [], "raw": {}}
        with unittest.mock.patch.object(brain, "closed_card_reply", return_value=None), \
                unittest.mock.patch.object(agent_turns, "run_agent", return_value=done) as ran:
            brain.run_turn(conversation, agent=True)
        return ran.call_args.kwargs["run"].chat_approved

    def test_a_forwarded_yes_approves_nothing_in_agent_mode(self):
        yes = {"role": "user", "content": "yes"}
        asked = [{"role": "user", "content": "restart CT 103"}, {"role": "assistant", "content": policy.approval_question(REASON)}]
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        self.assertEqual(self.approved_in_agent_mode([*asked, yes]), REASON)
        for conversation in ([note, *asked, yes], [*asked, {**yes, passed_on.PASSED_ON_FIELD: True}], [*asked, {**yes, "content": "> yes"}]):
            with self.subTest(conversation=conversation):
                self.assertIsNone(self.approved_in_agent_mode(conversation))

    def test_a_forwarded_yes_uses_no_allow_card(self):
        asked = [{"role": "user", "content": "restart CT 103"}, {"role": "assistant", "content": policy.approval_question(REASON)},
                 {"role": "user", "content": "yes"}]
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        with unittest.mock.patch.object(allow_cards, "use_chat_yes", return_value=None) as used, \
                unittest.mock.patch.object(allow_cards, "withdraw_chat_cards"):
            brain.closed_card_reply([note, *asked], "telegram", brain.NO_CALLER)
            self.assertFalse(used.called)
            brain.closed_card_reply(asked, "telegram", brain.NO_CALLER)
            self.assertTrue(used.called)


class QuestionsAfterStreamedWords(unittest.TestCase):
    def test_a_question_after_words_already_streamed_still_counts(self):
        conversation = [{"role": "user", "content": "fix the server"},
                        {"role": "assistant", "content": "On it.\n\n" + policy.approval_question(REASON)},
                        {"role": "user", "content": "yes"}]
        self.assertEqual(policy.approved_reason(conversation, lambda message: message["content"]), REASON)


if __name__ == "__main__":
    unittest.main()
