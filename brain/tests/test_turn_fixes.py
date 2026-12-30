import json
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_agent_mode import CONFIG  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402
from test_undo_window import ON, SEND, WithAHolding  # noqa: E402

import app_actions  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import policy  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402
import turn_fixes  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

WRITE = "workspace__write_file"
RESTART = "homelab__restart_guest"
RESTART_REASON = "restart guest 103"
CLIENT_WRITE = {"type": "function", "function": {"name": "write_file", "description": "Write a file.",
                                                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}
SAVED = turn_records.Step(WRITE, {"path": "notes.txt", "content": "meet at two"}, "Saved notes.txt\nfull text", "confirmed")
LOOKED = turn_records.Step("weather", {"place": "Cardiff"}, "8C and dry", "confirmed")
HEARD, CORRECTED = "note that we meet at two", "note that we meet at ten"
JOB_WAIT_SECONDS = 10
JOB_POLL_SECONDS = 0.02


def hub_tool(name, description):
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "vmid": {"type": "integer"}}}}}


def calls(name, arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}, {}


def fixed(text, heard=HEARD, **extra):
    return {"role": "user", "content": text, "fix": {"heard": heard, "voice": True, **extra}}


def steps_of(found):
    return lambda turn_id: list(found.get(turn_id, []))


class TakingTheFix(unittest.TestCase):
    def test_the_fix_comes_off_the_corrected_message_with_the_original_receipts(self):
        sent = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."},
                fixed(CORRECTED, turn_ids=["turn-1"], tools=["ignored_when_steps_are_kept"])]
        messages, fix = turn_fixes.taken_fix(sent, steps_of({"turn-1": [LOOKED, SAVED]}))
        self.assertEqual(messages[-1], {"role": "user", "content": CORRECTED})
        self.assertIn("fix", sent[-1])
        self.assertEqual((fix.heard, fix.voice), (HEARD, True))
        self.assertEqual([receipt.public() for receipt in fix.receipts], [
            {"tool": "weather", "arguments": {"place": "Cardiff"}, "state": "ran", "summary": "8C and dry", "action": False},
            {"tool": WRITE, "arguments": {"path": "notes.txt", "content": "meet at two"}, "state": "ran",
             "summary": "Saved notes.txt", "action": True}])
        self.assertTrue(fix.public()["fresh_approval"])

    def test_without_kept_steps_the_tool_names_from_the_app_are_the_receipts(self):
        _, fix = turn_fixes.taken_fix([fixed(CORRECTED, turn_ids=["gone"], tools=[WRITE])], steps_of({}))
        self.assertEqual([receipt.public() for receipt in fix.receipts],
                         [{"tool": WRITE, "arguments": {}, "state": "ran", "summary": "", "action": True}])

    def test_a_message_without_a_fix_is_left_as_it_is(self):
        sent = [{"role": "user", "content": "hi"}]
        self.assertEqual(turn_fixes.taken_fix(sent, steps_of({})), (sent, None))

    def test_only_the_last_user_message_can_carry_the_fix(self):
        sent = [fixed("old"), {"role": "assistant", "content": "ok"}, {"role": "user", "content": "next"}]
        self.assertIsNone(turn_fixes.taken_fix(sent, steps_of({}))[1])

    def test_bad_fixes_are_refused(self):
        for bad in ("two", None, {}, {"heard": ""}, {"heard": "x" * (turn_fixes.MAX_HEARD_CHARS + 1)},
                    {"heard": "x", "voice": "yes"}, {"heard": "x", "turn_ids": "turn-1"},
                    {"heard": "x", "turn_ids": ["t"] * (turn_fixes.MAX_TURN_IDS + 1)}, {"heard": "x", "tools": [5]}):
            with self.subTest(bad=bad), self.assertRaises(turn_fixes.FixError):
                turn_fixes.check_messages([{"role": "user", "content": CORRECTED, "fix": bad}])

    def test_reads_need_no_fresh_ok_and_writes_do(self):
        with turn_fixes.for_turn(turn_fixes.Fix(HEARD, True, ())):
            self.assertTrue(turn_fixes.needs_fresh_approval(WRITE))
            self.assertTrue(turn_fixes.needs_fresh_approval("write_file"))
            self.assertFalse(turn_fixes.needs_fresh_approval("weather"))
            self.assertFalse(turn_fixes.needs_fresh_approval("read_file"))
        self.assertFalse(turn_fixes.needs_fresh_approval(WRITE))


class FixedTurns(unittest.TestCase):
    def setUp(self):
        offline_turns(self)
        store.init()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = {**CONFIG, "conversations_dir": folder.name, "approval": {"always": [RESTART]}}
        self.hub_calls = []
        tools = [hub_tool(WRITE, "Write a file on the desktop."), hub_tool(RESTART, "Restart a guest.")]
        for patch in (unittest.mock.patch.object(app_actions, "STATE_FILE", Path(folder.name) / "app-actions.json"),
                      unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)),
                      unittest.mock.patch.object(connections.hub, "tools", tools),
                      unittest.mock.patch.object(connections.hub, "routes", {WRITE: "workspace", RESTART: "homelab"}),
                      unittest.mock.patch.object(connections.hub, "call",
                                                 side_effect=lambda name, arguments: self.hub_calls.append(name) or "done")):
            patch.start()

    def turn(self, conversation, *replies, **options):
        engine = TimedEngine(*replies)
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine):
            reply = brain.run_turn(conversation, **options)
        return reply, engine

    def test_a_write_in_a_corrected_turn_waits_for_a_fresh_ok_and_runs_once_after_a_new_yes(self):
        branch = [fixed(CORRECTED, tools=[WRITE])]
        (question, tools_used, raw, _), _ = self.turn(branch, calls(WRITE, {"path": "notes.txt"}))
        self.assertEqual(self.hub_calls, [])
        self.assertTrue(question.startswith(policy.QUESTION_START), question)
        self.assertEqual(raw[turn_fixes.REPORT_KEY]["receipts"][0]["tool"], WRITE)
        self.assertEqual(raw[turn_fixes.REPORT_KEY]["heard"], HEARD)
        later = [{"role": "user", "content": CORRECTED}, {"role": "assistant", "content": question},
                 {"role": "user", "content": "yes"}]
        self.turn(later, calls(WRITE, {"path": "notes.txt"}), answer("Saved."))
        self.assertEqual(self.hub_calls, [WRITE])

    def test_a_yes_to_a_corrected_write_covers_no_other_file(self):
        (question, _, _, _), _ = self.turn([fixed(CORRECTED, tools=[WRITE])], calls(WRITE, {"path": "notes.txt"}))
        later = [{"role": "user", "content": CORRECTED}, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]
        self.turn(later, calls(WRITE, {"path": "other.txt"}), answer("Saved."))
        self.assertEqual(self.hub_calls, [])

    def test_a_yes_from_before_the_correction_does_not_carry_over(self):
        request = [{"role": "user", "content": "restart CT 103"}]
        (question, _, _, _), _ = self.turn(request, calls(RESTART, {"vmid": 103}))
        asked = request + [{"role": "assistant", "content": question}]
        (fresh, _, _, _), _ = self.turn(asked + [fixed("yes", heard="yes please")], calls(RESTART, {"vmid": 103}),
                                        answer("Restarted."))
        self.assertEqual(self.hub_calls, [])
        self.assertEqual(fresh, policy.approval_question(RESTART_REASON))
        self.turn(asked + [{"role": "user", "content": "yes"}], calls(RESTART, {"vmid": 103}), answer("Restarted."))
        self.assertEqual(self.hub_calls, [RESTART])

    def test_a_fresh_ok_for_an_action_that_always_asks_uses_its_usual_words_and_one_yes_runs_it(self):
        (question, _, _, _), _ = self.turn([fixed("restart CT 103", heard="restart CT 130")], calls(RESTART, {"vmid": 103}))
        self.assertEqual(question, policy.approval_question(RESTART_REASON))
        later = [{"role": "user", "content": "restart CT 103"}, {"role": "assistant", "content": question},
                 {"role": "user", "content": "yes"}]
        (done, _, _, _), _ = self.turn(later, calls(RESTART, {"vmid": 103}), answer("Restarted."))
        self.assertEqual(self.hub_calls, [RESTART])
        self.assertEqual(done, "Restarted.")

    def test_a_fresh_ok_question_is_plain_so_its_yes_is_recognised(self):
        (question, _, _, _), _ = self.turn([fixed(CORRECTED)], calls(WRITE, {"path": "notes.txt"}))
        self.assertIsNotNone(policy.asked_reason(question))
        self.assertNotIn("corrected", question)

    def test_a_corrected_reminder_is_not_set_without_a_fresh_ok(self):
        made = []
        with unittest.mock.patch.object(schedules, "create_schedule",
                                        side_effect=lambda arguments: made.append(arguments) or (1, "Set (in 5 minutes).")):
            (reply, tools_used, _, _), _ = self.turn([fixed("remind me to drink water in 5 minutes", heard="remind me to drink wine")],
                                                     answer("I need your OK before I set that reminder."))
            self.assertEqual(made, [])
            self.assertNotIn("schedule_task", tools_used)
            self.assertNotIn("Reminder set", reply)
            (claimed, _, _, _), _ = self.turn([fixed("remind me to drink water in 5 minutes", heard="remind me to drink wine")],
                                              *[answer("Done, I've set a reminder to drink water in 5 minutes.")] * 4)
            self.assertEqual(made, [])
            self.assertEqual(claimed, schedules.NOT_SET_AFTER_A_FIX)
            (plain, _, _, _), _ = self.turn([{"role": "user", "content": "remind me to drink water in 5 minutes"}],
                                            answer("Sure."))
            self.assertEqual(len(made), 1)
            self.assertTrue(plain.startswith("Reminder set"), plain)

    def test_a_corrected_turn_notes_no_follow_ups_or_later_items(self):
        noted, queued = [], []
        with unittest.mock.patch.object(brain.follow_ups, "remember_events", side_effect=lambda text, **_: noted.append(text) or []), \
                unittest.mock.patch.object(brain.later_queue, "offer_reply", side_effect=lambda *args: queued.append(args) or None):
            self.turn([fixed("my exam is on Friday", heard="my exam was on Friday")], answer("Good luck."))
            self.assertEqual((noted, queued), ([], []))
            self.turn([{"role": "user", "content": "my exam is on Friday"}], answer("Good luck."))
            self.assertEqual(noted, ["my exam is on Friday"])
            self.assertEqual(len(queued), 1)

    def test_a_corrected_turn_is_never_taken_as_an_answer_to_a_later_offer(self):
        asked = []
        with unittest.mock.patch.object(brain.later_queue, "follows_an_offer", side_effect=lambda messages: asked.append(1) or False):
            self.turn([fixed(CORRECTED)], answer("Noted."))
            self.assertEqual(asked, [])
            self.turn([{"role": "user", "content": CORRECTED}], answer("Noted."))
            self.assertEqual(asked, [1])

    def test_the_model_is_told_what_was_heard_and_what_already_ran(self):
        found = {"turn-1": [SAVED]}
        with unittest.mock.patch.object(brain, "kept_steps", lambda caller, turn_id: found.get(turn_id, [])):
            _, engine = self.turn([fixed(CORRECTED, turn_ids=["turn-1"])], answer("Noted for ten."))
        sent = json.dumps(engine.bodies[0]["messages"])
        self.assertIn(f'first heard as \\"{HEARD}\\"', sent)
        self.assertIn("workspace__write_file (path notes.txt, content meet at two) [ran]: Saved notes.txt", sent)
        self.assertNotIn('"fix"', sent)

    def test_an_app_tool_that_writes_is_not_handed_to_the_app_in_a_corrected_turn(self):
        (reply, _, _, client_calls), _ = self.turn([fixed(CORRECTED)], calls("write_file", {"path": "notes.txt"}),
                                                   client_tools=[CLIENT_WRITE])
        self.assertIsNone(client_calls)
        self.assertTrue(reply.startswith(policy.QUESTION_START), reply)
        (_, _, _, client_calls), _ = self.turn([{"role": "user", "content": CORRECTED}],
                                               calls("write_file", {"path": "notes.txt"}), client_tools=[CLIENT_WRITE])
        self.assertEqual([call["function"]["name"] for call in client_calls], ["write_file"])

    def test_a_corrected_turn_learns_nothing_lasting_on_its_own(self):
        learned = threading.Event()
        with unittest.mock.patch.object(brain, "extract_memories", side_effect=lambda *_, **__: learned.set()):
            self.turn([fixed(CORRECTED)], answer("Noted."))
            self.assertFalse(learned.is_set())
            self.turn([{"role": "user", "content": CORRECTED}], answer("Noted."))
            self.assertTrue(learned.wait(2))


class HeldFromTheOriginalBranch(WithAHolding):
    def original_turn(self, caller, turn_id, words="email robin I'm late", actions=((SEND, True, True),)):
        key = brain.turn_key_for(caller, {"turn_id": turn_id})
        record, _ = turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)

        def answer_with_held_actions(*_):
            for (tool, arguments), holds, has_a_step in actions:
                with held_actions.noting_holds() as made:
                    told = held_actions.hold_or_run(tool, arguments, self.run_of(), ON) if holds else "Sunny."
                if has_a_step:
                    index = turn_records.records.step_started(key, tool, arguments)
                    turn_records.records.step_finished(key, index, told, True, held_ids=made)
            return "On it.", [tool for (tool, _), _, _ in actions], {}, None
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=answer_with_held_actions):
            brain.run_turn([{"role": "user", "content": words}], caller=caller, turn_key=key)
        turn_records.records.finish(record, "On it.", [], [], "stop", {}, {}, "id", 0)

    def fix_turn(self, caller, turn_ids=("turn-1",)):
        fix = fixed("email robin I'm early", heard="email robin I'm late", turn_ids=list(turn_ids))
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", return_value=("Shall I email Robin that you're early?", [], {}, None)):
            reply, _, raw, _ = brain.run_turn([fix], caller=caller, turn_key=brain.turn_key_for(caller, {"turn_id": "turn-2"}))
        return reply, raw[turn_fixes.REPORT_KEY]

    def test_two_held_sends_of_one_tool_each_keep_their_own_receipt(self):
        phone = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})
        self.original_turn(phone, "turn-1", actions=((SEND, True, True), (SEND, True, True)))
        first, second = self.holding.listed()
        self.holding.run_now(first)
        _, report = self.fix_turn(phone)
        self.assertEqual([first.state, second.state], [held_actions.DONE, held_actions.CANCELLED])
        self.assertEqual([receipt["state"] for receipt in report["receipts"]], [turn_fixes.RAN, turn_fixes.CANCELLED])
        self.assertEqual(report["cancelled"], [second.summary])

    def test_two_different_held_tools_are_both_stopped_and_marked(self):
        phone = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})
        self.original_turn(phone, "turn-1", actions=((SEND, True, True), (("note_delete", {"id": 3}), True, True)))
        reply, report = self.fix_turn(phone)
        self.assertEqual([held.state for held in self.holding.listed()], [held_actions.CANCELLED] * 2)
        self.assertEqual([(receipt["tool"], receipt["state"]) for receipt in report["receipts"]],
                         [("email_send", turn_fixes.CANCELLED), ("note_delete", turn_fixes.CANCELLED)])
        self.assertEqual(report["cancelled"], [held.summary for held in self.holding.listed()])

    def test_a_held_item_without_a_receipt_is_stopped_and_unmatched_receipts_are_left_alone(self):
        phone = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})
        self.original_turn(phone, "turn-1", actions=((SEND, True, False), (("weather", {"place": "Cardiff"}), False, True)))
        key = brain.turn_key_for(phone, {"turn_id": "turn-1"})
        index = turn_records.records.step_started(key, "email_send", SEND[1])
        turn_records.records.step_finished(key, index, "Sent.", True)
        _, report = self.fix_turn(phone)
        self.assertEqual([held.state for held in self.holding.listed()], [held_actions.CANCELLED])
        self.assertEqual([(receipt["tool"], receipt["state"]) for receipt in report["receipts"]],
                         [("weather", turn_fixes.RAN), ("email_send", turn_fixes.RAN)])
        self.assertEqual(report["cancelled"], [])

    def test_a_fix_stops_the_original_branch_s_held_send_and_says_so(self):
        phone = brain.caller_identity("Bearer device-key-a", {"chat_id": "one"})
        other_phone = brain.caller_identity("Bearer device-key-b", {"chat_id": "one"})
        self.original_turn(phone, "turn-0", "email sam I'm here")
        self.original_turn(phone, "turn-1")
        self.original_turn(other_phone, "turn-1")
        reply, report = self.fix_turn(phone)
        states = [held.state for held in self.holding.listed()]
        self.assertEqual(states, [held_actions.COUNTING, held_actions.CANCELLED, held_actions.COUNTING])
        self.assertEqual([receipt["state"] for receipt in report["receipts"]], [turn_fixes.CANCELLED])
        self.assertEqual(report["cancelled"], [self.holding.listed()[1].summary])
        with unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(brain, "turn_answer", return_value=("Emailed Robin.", [], {}, None)):
            told, _, _, _ = brain.run_turn([fixed("email robin I'm early", turn_ids=["turn-0"])], caller=phone,
                                           turn_key=brain.turn_key_for(phone, {"turn_id": "turn-3"}))
        self.assertIn("Stopped from the original branch", told)
        self.assertIn(self.holding.listed()[0].summary, told)
        self.finish_countdowns()
        self.assertEqual(len(self.ran), 1)

    def test_the_model_is_told_a_stopped_send_did_not_happen(self):
        steps = [turn_records.Step("email_send", SEND[1], "held", "confirmed", ("held-1",))]
        fix = turn_fixes.Fix(HEARD, True, turn_fixes.receipts_for({"turn_ids": ["turn-1"], "tools": []}, steps_of({"turn-1": steps})),
                             ("turn-1",))
        stopped = turn_fixes.with_cancelled(fix, [("held-1", "email to robin")], ["email to robin"])
        self.assertEqual(stopped.receipts[0].state, turn_fixes.CANCELLED)
        self.assertIn("[cancelled]", turn_fixes.note_for(stopped))
        self.assertEqual(turn_fixes.with_stopped_note(stopped, "Sent it."),
                         "Stopped from the original branch, so it didn't happen:\n- email to robin\n\nSent it.")
        question = policy.approval_question("sending an email to robin")
        self.assertEqual(turn_fixes.with_stopped_note(stopped, question), question)


class FixRoutes(Server):
    def setUp(self):
        super().setUp()
        offline_turns(self)
        jobs = unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs())
        jobs.start()
        self.addCleanup(jobs.stop)
        self.addCleanup(turn_records.records.clear)

    def finished_job(self, body):
        status, sent = self.request("POST", "/v1/chat/jobs", body=body)
        self.assertEqual(status, 202, sent)
        job_id = json.loads(sent)["id"]
        deadline = time.monotonic() + JOB_WAIT_SECONDS
        while brain.chat_jobs.get(job_id)["status"] == "running" and time.monotonic() < deadline:
            time.sleep(JOB_POLL_SECONDS)
        return brain.chat_jobs.get(job_id)

    def test_a_bad_fix_is_a_plain_400(self):
        body = {"model": "arty", "messages": [{"role": "user", "content": CORRECTED, "fix": {"heard": 5}}]}
        for path in ("/v1/chat/jobs", "/v1/chat/completions"):
            with self.subTest(path=path):
                status, sent = self.request("POST", path, body=body)
                self.assertEqual(status, 400)
                self.assertIn("fix must be", json.loads(sent)["error"]["message"])

    def test_the_job_reports_the_receipts_kept_from_the_original_turn(self):
        caller = brain.caller_identity(f"Bearer {KEY}", {"chat_id": "chat-1"})
        key = brain.turn_key_for(caller, {"turn_id": "turn-1"})
        record, _ = turn_records.records.claim(key)
        index = turn_records.records.step_started(key, WRITE, {"path": "notes.txt"})
        turn_records.records.step_finished(key, index, "Saved notes.txt", True)
        turn_records.records.finish(record, "Saved.", [WRITE], [], "stop", {}, {}, "id", 0)
        engine = TimedEngine(answer("Noted for ten."))
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(connections, "stream_chat", side_effect=engine.streamed):
            job = self.finished_job({"model": "arty", "chat_id": "chat-1", "turn_id": "turn-2",
                                     "messages": [fixed(CORRECTED, turn_ids=["turn-1"])]})
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["arty"]["fix"]["receipts"], [{"tool": WRITE, "arguments": {"path": "notes.txt"}, "state": "ran",
                                                           "summary": "Saved notes.txt", "action": True}])
        self.assertEqual(job["arty"]["fix"]["heard"], HEARD)


if __name__ == "__main__":
    unittest.main()
