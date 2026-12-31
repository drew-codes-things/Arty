import json
import os
import sys
import tempfile
import threading
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_app_actions import REQUEST, SEND as EMAIL, AppTestCase, call  # noqa: E402
from test_review_brain import Server  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import notify  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
ON = {"undo_window": {"seconds": 10}}
SEND = ("email_send", {"to": "robin@example.org", "subject": "Late", "body": "Running late."})


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ManualStart:
    def __init__(self):
        self.started = []

    def __call__(self, work, name):
        self.started.append(work)


class WithAHolding(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-held-"))
        self.clock, self.start = Clock(), ManualStart()
        self.holding = held_actions.Holding(self.folder / "held.json", start=self.start, clock=self.clock)
        self.ran = []
        self.sent = []
        for target, name, value in ((held_actions, "holding", self.holding),
                                    (notify, "listeners", [lambda title, message, *_: self.sent.append((title, message))])):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_of(self, result="Sent."):
        return lambda: self.ran.append(result) or result

    def hold_send(self, result="Sent.", config=ON):
        return held_actions.hold_or_run(*SEND, self.run_of(result), config)

    def stored(self):
        return json.loads((self.folder / "held.json").read_text())["held"]

    def finish_countdowns(self):
        with unittest.mock.patch.object(threading.Event, "wait", return_value=False):
            for work in self.start.started:
                work()


class TheWindow(WithAHolding):
    def test_a_send_waits_out_its_window_then_runs_once(self):
        told = self.hold_send()
        self.assertIn("It goes ahead in 10 s unless the user says undo", told)
        self.assertEqual(self.ran, [])
        held = self.holding.listed()[0]
        self.assertEqual((held.state, held.runs_at, held.kind), (held_actions.COUNTING, 1010.0, "send"))
        self.assertEqual(self.stored()[0]["tool"], "email_send")
        self.finish_countdowns()
        self.finish_countdowns()
        self.assertEqual(self.ran, ["Sent."])
        self.assertEqual((held.state, self.stored()), (held_actions.DONE, []))

    def test_an_undo_in_the_window_stops_it_for_good(self):
        self.hold_send()
        undone, too_late = self.holding.undo()
        self.assertEqual((len(undone), too_late), (1, []))
        self.finish_countdowns()
        self.assertEqual((self.ran, self.stored()), ([], []))
        self.assertEqual(self.holding.listed()[0].state, held_actions.CANCELLED)

    def test_an_undo_after_it_ran_is_too_late(self):
        self.hold_send()
        self.finish_countdowns()
        undone, too_late = self.holding.undo()
        self.assertEqual((undone, [held.tool for held in too_late]), ([], ["email_send"]))

    def test_a_failure_after_the_window_is_told(self):
        self.hold_send("tool error: email_send didn't work (SMTPError: refused)")
        self.finish_countdowns()
        self.assertEqual(self.holding.listed()[0].state, held_actions.FAILED)
        self.assertEqual(self.sent[0][0], held_actions.FAILED_TITLE)

    def test_deletes_are_held_and_other_tools_run_at_once(self):
        self.assertIn("is deleted in 10 s", held_actions.hold_or_run("note_delete", {"id": 3}, self.run_of(), ON))
        self.assertEqual(held_actions.hold_or_run("weather", {}, self.run_of("Sunny."), ON), "Sunny.")
        self.assertEqual(self.ran, ["Sunny."])

    def test_the_switch_and_its_seconds(self):
        for config in ({"undo_window": False}, {"undo_window": {"enabled": False}}, {"undo_window": {"seconds": 0}}):
            with self.subTest(config=config):
                self.assertEqual(self.hold_send(config=config), "Sent.")
        self.assertEqual(held_actions.window_seconds({}), 10)
        self.assertEqual(held_actions.window_seconds({"undo_window": {"seconds": 900}}), held_actions.MOST_SECONDS)
        with self.assertLogs("brain", level="WARNING"):
            self.assertEqual(held_actions.window_seconds({"undo_window": {"seconds": "soon"}}), 10)


class TheChat(WithAHolding):
    def hold_in(self, owner="chat-a"):
        with held_actions.turn(owner):
            self.hold_send()

    def test_a_turn_holds_until_its_reply_is_done_and_the_reply_says_so(self):
        with held_actions.turn("chat-a") as holds:
            self.hold_send()
            self.assertEqual(self.start.started, [])
        self.assertEqual(len(self.start.started), 1)
        self.assertEqual(holds.with_undo_note("Done, I've emailed Robin."),
                         "Done, I've emailed Robin.\n\nSending in 10 s, say undo to stop.")
        self.assertEqual(holds.with_undo_note("It goes in 10 s; say undo to stop it."), "It goes in 10 s; say undo to stop it.")

    def test_undo_words_cancel_what_is_waiting_in_that_conversation(self):
        for said in ("undo", "Undo that!", "stop", "no, don't send it", "cancel", "hold on", "scrap that", "Arty, wait"):
            with self.subTest(said=said):
                self.hold_in()
                self.assertTrue(held_actions.undo_reply(said, "chat-a").startswith("Stopped, so none of this happened:\n- sending"))
                self.assertEqual(self.holding.cancellable(), [])
        self.assertEqual(self.ran, [])

    def test_another_conversation_or_a_background_hold_is_left_alone(self):
        self.hold_in("chat-b")
        self.hold_send()
        self.assertIsNone(held_actions.undo_reply("undo", "chat-a"))
        self.assertEqual(len(self.holding.cancellable()), 2)

    def test_other_messages_and_an_empty_queue_fall_through(self):
        self.assertIsNone(held_actions.undo_reply("undo", "chat-a"))
        self.hold_in()
        for said in ("stop sending me reminders", "what's the weather", "cancel my dentist appointment", "remove what you just added"):
            with self.subTest(said=said):
                self.assertIsNone(held_actions.undo_reply(said, "chat-a"))

    def test_too_late_only_for_the_same_conversation_and_only_for_15_seconds(self):
        self.hold_in()
        self.finish_countdowns()
        self.clock.now += 10
        self.assertTrue(held_actions.undo_reply("undo", "chat-a").startswith("Too late to stop it: sending"))
        self.assertIsNone(held_actions.undo_reply("undo", "chat-b"))
        self.clock.now += 10
        self.assertIsNone(held_actions.undo_reply("undo", "chat-a"))

    def test_an_undo_racing_the_send_says_too_late_not_stopped(self):
        self.hold_in()
        held = self.holding.cancellable()[0]
        original = self.holding.undo

        def send_first(*args, **kwargs):
            self.holding.run_now(held)
            return original(*args, **kwargs)
        with unittest.mock.patch.object(self.holding, "undo", side_effect=send_first):
            self.assertTrue(held_actions.undo_reply("undo", "chat-a").startswith("Too late to stop it"))

    def test_run_turn_takes_an_undo_before_the_model_and_notes_the_window_after(self):
        asked = [{"role": "user", "content": "email robin I'm late"}]

        def answer_with_a_send(*_):
            self.hold_send()
            return "Emailing Robin now.", ["email_send"], {}, None
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=answer_with_a_send):
            reply = brain.run_turn(list(asked))[0]
        self.assertEqual(reply, "Emailing Robin now.\n\nSending in 10 s, say undo to stop.")
        self.assertEqual(self.holding.cancellable()[0].state, held_actions.COUNTING)
        with unittest.mock.patch.object(brain, "archive_turn"), unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", return_value=("Sure.", [], {}, None)) as model:
            elsewhere = brain.run_turn([{"role": "user", "content": "undo"}])
            self.assertEqual(elsewhere[0], "Sure.")
            reply, tools, _, _ = brain.run_turn(asked + [{"role": "assistant", "content": reply}, {"role": "user", "content": "undo"}])
        self.assertEqual(model.call_count, 1)
        self.assertEqual(tools, ["undo_held"])
        self.assertIn("none of this happened", reply)

    def test_after_a_send_has_gone_undo_reaches_the_existing_undo(self):
        self.hold_in()
        self.finish_countdowns()
        self.clock.now += 30
        with unittest.mock.patch.object(brain, "archive_turn"), unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", return_value=("Removed milk from your list.", ["undo_last"], {}, None)):
            reply, tools, _, _ = brain.run_turn([{"role": "user", "content": "undo"}])
        self.assertEqual((reply, tools), ("Removed milk from your list.", ["undo_last"]))


class TwoDevices(WithAHolding):
    def test_two_devices_whose_chats_both_start_hi_arty_keep_their_own_holds(self):
        chat = [{"role": "user", "content": "hi arty"}]
        phone_a = brain.caller_identity("Bearer device-key-a", {})
        phone_b = brain.caller_identity("Bearer device-key-b", {})
        with held_actions.turn(brain.conversation_key(chat, "android", phone_a)):
            self.hold_send()
        self.assertIsNone(held_actions.undo_reply("undo", brain.conversation_key(chat, "android", phone_b)))
        self.assertEqual(len(self.holding.cancellable()), 1)
        self.assertIsNotNone(held_actions.undo_reply("undo", brain.conversation_key(chat, "android", phone_a)))

    def test_a_hold_made_in_a_chat_turn_carries_its_device(self):
        phone = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})

        def answer_with_a_send(*_):
            self.hold_send()
            return "Emailing Robin now.", ["email_send"], {}, None
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=answer_with_a_send):
            brain.run_turn([{"role": "user", "content": "email robin I'm late"}], caller=phone)
        self.assertEqual(self.holding.cancellable()[0].caller, held_actions.key_caller("Bearer device-key-a"))

    def test_one_device_with_two_chats_is_told_apart_by_the_chat_id(self):
        key = "Bearer device-key-a"
        self.assertNotEqual(brain.caller_identity(key, {"chat_id": "one"}), brain.caller_identity(key, {"chat_id": "two"}))
        self.assertNotEqual(brain.caller_identity(key, {}, "one"), brain.caller_identity(key, {}, "two"))
        self.assertEqual(brain.caller_identity(key, {"chat_id": "one"}), brain.caller_identity(key, {}, "one"))


class AFailedTurn(WithAHolding):
    def test_a_turn_that_fails_after_holding_a_send_tells_the_user_it_still_goes(self):
        with self.assertRaises(RuntimeError), self.assertLogs("brain", level="WARNING"):
            with held_actions.turn("chat-a"):
                self.hold_send()
                raise RuntimeError("the reply broke")
        self.assertEqual(self.holding.cancellable()[0].state, held_actions.COUNTING)
        self.assertEqual(self.sent[0][0], held_actions.FAILED_TURN_TITLE)
        self.assertIn("go ahead in 10 s", self.sent[0][1])

    def test_a_model_failure_reply_still_carries_the_undo_note(self):
        def down_after_a_send(*_):
            self.hold_send()
            raise brain.model_choice.PickedModelGone("Nova")
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=down_after_a_send):
            reply = brain.run_turn([{"role": "user", "content": "email robin I'm late"}])[0]
        self.assertTrue(reply.startswith("The model you picked (Nova) isn't in the model list"), reply)
        self.assertTrue(reply.endswith("\n\nSending in 10 s, say undo to stop."), reply)


class TheAgentLoopHolds(WithAHolding):
    def turn(self):
        return types.SimpleNamespace(config=ON, is_unproven=False, run=types.SimpleNamespace(background=False, task=None), revision_offered=False,
                                     requested=set(), context={}, recent_tools=(), allowed_sends=[], rules={}, approvals=False,
                                     chat_approved=None, messages=[], agreed_addresses=[], memory_changes=agent_loop.memory_facts.ModelChanges())

    def test_a_native_delete_is_held(self):
        with unittest.mock.patch.object(agent_loop, "run_native_safely", return_value=("Deleted note 3.", None)) as native:
            result, outcome = agent_loop.run_native_call(self.turn(), "note_delete", {"id": 3})
            self.assertEqual((native.call_count, outcome), (0, None))
            self.assertIn("Held, not done yet", result)
            self.finish_countdowns()
        native.assert_called_once()

    def test_a_hub_send_is_held_and_a_hub_read_is_not(self):
        hub = unittest.mock.Mock()
        hub.call.return_value = "sent"
        with unittest.mock.patch.object(agent_loop.connections, "hub", hub):
            result, _ = agent_loop.run_hub_call(self.turn(), {}, [], "workspace__gmail_send", {"to": "robin@example.org", "body": "hi"})
            self.assertIn("Held, not done yet", result)
            self.assertEqual(hub.call.call_count, 0)
            agent_loop.run_hub_call(self.turn(), {}, [], "memory__read_graph", {})
            self.assertEqual(hub.call.call_count, 1)
            self.finish_countdowns()
        self.assertEqual(hub.call.call_args.args[0], "workspace__gmail_send")


class AnEmailInAChat(AppTestCase):
    def setUp(self):
        super().setUp()
        self.mail()
        offline_turns(self)
        self.start = ManualStart()
        self.holding = held_actions.Holding(self.folder / "held.json", start=self.start)
        patcher = unittest.mock.patch.object(held_actions, "holding", self.holding)
        patcher.start()
        self.addCleanup(patcher.stop)

    def turn(self, conversation, *replies):
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=TimedEngine(*replies)):
            return brain.run_turn(conversation)[0]

    def approved(self):
        conversation = [{"role": "user", "content": REQUEST}]
        question = self.turn(conversation, call("email_send", **EMAIL))
        conversation += [{"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]
        reply = self.turn(conversation, call("email_send", **EMAIL), answer("Done, emailing Sam."))
        return conversation + [{"role": "assistant", "content": reply}], reply

    def finish_countdowns(self):
        with unittest.mock.patch.object(threading.Event, "wait", return_value=False):
            for work in self.start.started:
                work()

    def test_a_yes_sends_only_after_the_window_and_the_reply_says_so(self):
        _, reply = self.approved()
        self.assertEqual(reply, "Done, emailing Sam.\n\nSending in 10 s, say undo to stop.")
        self.assertEqual(self.smtp.messages, [])
        self.finish_countdowns()
        self.assertEqual(len(self.smtp.messages), 1)

    def test_a_held_email_is_tied_to_the_step_that_held_it(self):
        caller = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})
        key = brain.turn_key_for(caller, {"turn_id": "turn-1"})
        turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)
        conversation = [{"role": "user", "content": REQUEST}]
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=TimedEngine(call("email_send", **EMAIL))):
            question = brain.run_turn(conversation, caller=caller)[0]
        conversation += [{"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]
        with unittest.mock.patch.object(brain.connections, "http_json",
                                        side_effect=TimedEngine(call("email_send", **EMAIL), answer("Done, emailing Sam."))):
            brain.run_turn(conversation, caller=caller, turn_key=key)
        sends = [step for step in turn_records.records.get(key).steps if step.name == "email_send"]
        self.assertEqual([step.held_ids for step in sends], [(self.holding.listed()[0].id,)])
        self.assertEqual(self.holding.listed()[0].turn, key)

    def test_undo_in_the_chat_stops_the_email(self):
        conversation, _ = self.approved()
        reply = self.turn(conversation + [{"role": "user", "content": "undo"}])
        self.assertTrue(reply.startswith("Stopped, so none of this happened:\n- sending an email"), reply)
        self.finish_countdowns()
        self.assertEqual(self.smtp.messages, [])


class ARestart(WithAHolding):
    def test_held_items_left_by_a_restart_are_dropped_and_told_never_done(self):
        self.hold_send()
        held_actions.hold_or_run("note_delete", {"id": 3}, self.run_of(), ON)
        after_restart = held_actions.Holding(self.folder / "held.json", start=self.start, clock=self.clock)
        self.assertEqual(after_restart.report_dropped_after_restart(), 2)
        self.assertEqual(self.sent[0][0], held_actions.RESTART_TITLE)
        self.assertIn("- sending a message with email_send", self.sent[0][1])
        self.assertEqual((self.stored(), self.ran), ([], []))
        self.assertEqual(after_restart.report_dropped_after_restart(), 0)
        self.assertEqual(len(self.sent), 1)

    def test_one_running_at_the_restart_is_told_as_maybe_done_not_as_not_done(self):
        seen = []

        def send_while_the_brain_restarts():
            seen.append(self.stored())
            after_restart = held_actions.Holding(self.folder / "held.json", start=self.start, clock=self.clock)
            after_restart.report_dropped_after_restart()
            return "Sent."
        held_actions.hold_or_run(*SEND, send_while_the_brain_restarts, ON)
        self.finish_countdowns()
        self.assertEqual(seen[0][0]["state"], held_actions.RUNNING)
        self.assertEqual([title for title, _ in self.sent], [held_actions.MAYBE_DONE_TITLE])
        self.assertIn("may have gone through", self.sent[0][1])
        self.assertIn("- sending a message with email_send", self.sent[0][1])

    def test_an_unreadable_file_is_logged_and_nothing_runs(self):
        (self.folder / "held.json").write_text("{not json")
        with self.assertLogs("brain", level="ERROR"):
            self.assertEqual(self.holding.report_dropped_after_restart(), 0)
        self.assertEqual(self.ran, [])


class ApprovedInABackgroundTask(WithAHolding):
    def test_approved_sends_are_held_together_and_stop_after_a_failure(self):
        calls = [{"name": "workspace__gmail_send", "arguments": {"to": "a@example.org", "body": "one"}},
                 {"name": "workspace__gmail_send", "arguments": {"to": "b@example.org", "body": "two"}}]
        state = {"messages": []}
        results = iter(["tool error 500: refused", "Sent."])
        with unittest.mock.patch.object(connections, "load_config", return_value=ON), \
                unittest.mock.patch.object(background_tasks, "run_approved_call", side_effect=lambda call, job: next(results)) as ran:
            background_tasks.run_approved_calls(state, calls, "", lambda _: None)
            self.assertEqual(ran.call_count, 0)
            self.assertTrue(all("Held, not done yet" in message["content"] for message in state["messages"]))
            self.finish_countdowns()
        self.assertEqual(ran.call_count, 1)
        self.assertIn(background_tasks.NOT_SENT_AFTER_A_FAILURE, self.holding.listed()[0].result)
        self.assertEqual(self.sent[0][0], held_actions.FAILED_TITLE)

    def test_an_exception_part_way_keeps_each_call_s_outcome(self):
        calls = [{"name": "workspace__gmail_send", "arguments": {"to": f"{name}@example.org", "body": "hi"}} for name in ("a", "b", "c")]
        outcomes = iter(["Sent.", OSError("the mail window closed"), "Sent."])

        def run(call, job):
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        with unittest.mock.patch.object(connections, "load_config", return_value=ON), \
                unittest.mock.patch.object(background_tasks, "run_approved_call", side_effect=run), \
                self.assertLogs("brain", level="ERROR"):
            background_tasks.run_approved_calls({"messages": []}, calls, "", lambda _: None)
            self.finish_countdowns()
        result = self.holding.listed()[0].result
        self.assertIn("workspace__gmail_send: Sent.", result)
        self.assertIn("failed, so it was not sent: the mail window closed", result)
        self.assertIn(background_tasks.NOT_SENT_AFTER_A_FAILURE, result)
        self.assertEqual(self.holding.listed()[0].state, held_actions.FAILED)


class Routes(Server):
    def setUp(self):
        super().setUp()
        self.clock, self.start = Clock(), ManualStart()
        self.holding = held_actions.Holding(Path(tempfile.mkdtemp(prefix="arty-held-routes-")) / "held.json",
                                            start=self.start, clock=self.clock)
        patcher = unittest.mock.patch.object(held_actions, "holding", self.holding)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, method, path, body=None):
        status, reply = self.request(method, path, body=body)
        return status, json.loads(reply)

    def test_list_undo_one_and_undo_all(self):
        first = self.holding.hold(*SEND[:1], "send", "sending to Robin", lambda: "Sent.", 10)
        self.holding.arm(first)
        second = self.holding.hold("note_delete", "delete", "note delete", lambda: "Deleted.", 10)
        self.holding.arm(second)
        status, listed = self.call("GET", "/v1/held")
        self.assertEqual((status, [item["state"] for item in listed["held"]]), (200, ["counting", "counting"]))
        self.assertEqual(listed["held"][0]["seconds_left"], 10.0)
        self.assertEqual(self.call("POST", f"/v1/held/{first.id}/undo")[1]["undone"][0]["state"], "cancelled")
        self.assertEqual(self.call("POST", f"/v1/held/{first.id}/undo")[0], 200)
        self.assertEqual(self.call("POST", "/v1/held/nope/undo")[0], 404)
        self.assertEqual([item["id"] for item in self.call("POST", "/v1/held/undo")[1]["undone"]], [second.id])

    def hold_for(self, authorization, summary):
        with held_actions.turn("chat", held_actions.key_caller(authorization) if authorization else ""):
            held = self.holding.hold(*SEND[:1], "send", summary, lambda: "Sent.", 10)
        return held

    def as_key(self, key, method, path):
        status, reply = self.request(method, path, headers={"Authorization": f"Bearer {key}"}, authorised=False)
        return status, json.loads(reply)

    def test_a_device_lists_and_undoes_all_of_only_its_own_holds_but_undoes_any_one_by_id(self):
        phone_a = brain.make_device_key("Sam's phone", "127.0.0.1")["api_key"]
        phone_b = brain.make_device_key("Robin's tablet", "127.0.0.1")["api_key"]
        mine = self.hold_for(f"Bearer {phone_a}", "sending to Robin")
        theirs = self.hold_for(f"Bearer {phone_b}", "sending to Sam")
        task = self.hold_for("", "a task's send")
        seen = [item["id"] for item in self.as_key(phone_a, "GET", "/v1/held")[1]["held"]]
        self.assertEqual(seen, [mine.id, task.id])
        undone = [item["id"] for item in self.as_key(phone_a, "POST", "/v1/held/undo")[1]["undone"]]
        self.assertEqual(undone, [mine.id, task.id])
        self.assertEqual(theirs.state, held_actions.COUNTING)
        self.assertEqual([item["id"] for item in self.call("GET", "/v1/held")[1]["held"]], [mine.id, theirs.id, task.id])
        self.assertEqual(self.as_key(phone_a, "POST", f"/v1/held/{theirs.id}/undo")[1]["undone"][0]["state"], "cancelled")
        self.assertEqual(theirs.state, held_actions.CANCELLED)

    def test_the_chat_routes_pass_the_caller_on(self):
        seen = []
        with unittest.mock.patch.object(brain, "run_turn", side_effect=lambda *args, **kwargs: seen.append(kwargs["caller"])
                                        or ("Hi.", [], {}, None)):
            for chat_id in ("one", "two"):
                self.request("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi arty"}], "chat_id": chat_id})
            self.request("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi arty"}]},
                         headers={"X-Arty-Chat-Id": "one"})
        self.assertEqual(len(seen), 3)
        self.assertNotEqual(seen[0], seen[1])
        self.assertEqual(seen[0], seen[2])

    def test_an_undo_after_it_ran_is_409(self):
        held = self.holding.hold(*SEND[:1], "send", "sending to Robin", lambda: "Sent.", 10)
        self.holding.arm(held)
        self.holding.run_now(held)
        self.assertEqual(self.call("POST", f"/v1/held/{held.id}/undo")[0], 409)

    def test_the_docs_describe_the_window(self):
        docs = API_DOCS.read_text()
        for needle in ("GET /v1/held", "POST /v1/held/{id}/undo", "restart", "undo_window", "Calls straight to `POST /v1/tools/{name}`"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
