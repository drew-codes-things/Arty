import errno
import http.client
import json
import socket
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import KEY, Server  # noqa: E402

import api_keys  # noqa: E402
import brain  # noqa: E402
import devices  # noqa: E402
import held_actions  # noqa: E402
import pc_lease  # noqa: E402
import main_calls  # noqa: E402
import pc_turn  # noqa: E402
import room  # noqa: E402
import turn_records  # noqa: E402

TURN = "turn-resume-0001"
CHAT = "chat-resume-0001"
PARTIAL = "Saving the note. "
ANSWER = "Saving the note. It is saved."
NOTE_TOOL = "note_save"
NOTE_ARGUMENTS = {"title": "groceries"}
NOTE_RESULT = "Saved note groceries"
READ_CALL = {"function": {"name": "read_file", "arguments": {"path": "a.txt"}}}
WAIT_SECONDS = 5
POLL_SECONDS = 0.02
QUICK_WORKING_NOTES_SECONDS = 0.05
STOP_NOTICED_SECONDS = 1.0
TIME_LIMIT_OF_A_SOCKET = 0.3
API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"


def headers(client, turn=TURN, chat=CHAT, resumable=True, key=KEY):
    sent = {"X-Arty-Turn-Id": turn, "X-Arty-Chat-Id": chat, "Authorization": f"Bearer {key}"}
    if resumable:
        sent["X-Arty-Resumable"] = "1"
    return sent, client


class FakeTurns:
    def __init__(self, client_calls=None):
        self.calls = 0
        self.actions = []
        self.client_calls = client_calls
        self.reached = threading.Event()
        self.release = threading.Event()
        self.client_gone_at_end = None
        self.seconds_to_notice_a_hang_up = 0.0

    def __call__(self, messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, **kwargs):
        self.calls += 1
        key = kwargs.get("turn_key", "")
        if on_text:
            on_text(PARTIAL)
        step = turn_records.records.step_started(key, NOTE_TOOL, NOTE_ARGUMENTS)
        self.actions.append(NOTE_TOOL)
        turn_records.records.step_finished(key, step, NOTE_RESULT, True)
        self.reached.set()
        self.release.wait(WAIT_SECONDS)
        self.client_gone_at_end = noticed_within(main_calls.client_has_gone, self.seconds_to_notice_a_hang_up)
        return ANSWER, [NOTE_TOOL], {}, self.client_calls


def noticed_within(happened, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not happened():
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def chunks_of(body: bytes) -> list[dict]:
    found = []
    for line in body.decode().splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            found.append(json.loads(line[len("data: "):]))
    return found


def text_of(body: bytes) -> str:
    return "".join(c["choices"][0]["delta"].get("content", "") for c in chunks_of(body) if c.get("choices"))


def tool_calls_of(body: bytes) -> list[dict]:
    return [call for c in chunks_of(body) if c.get("choices") for call in c["choices"][0]["delta"].get("tool_calls", [])]


class ResumeFixture(Server):
    def setUp(self):
        super().setUp()
        self.turns = FakeTurns()
        for patch in (unittest.mock.patch.object(brain, "run_turn", self.turns),
                      unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs())):
            patch.start()
            self.addCleanup(patch.stop)
        isolated_state.forget_turns()
        self.addCleanup(isolated_state.forget_turns)

    def chat_body(self, client, stream=True):
        return {"messages": [{"role": "user", "content": "save a note called groceries"}], "stream": stream, "client": client}

    def open_stream(self, client, **kwargs):
        sent, _ = headers(client, **kwargs)
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/chat/completions", body=json.dumps(self.chat_body(client)).encode(),
                           headers={**sent, "Content-Type": "application/json"})
        return connection, connection.getresponse()

    def post(self, client, stream=False, **kwargs):
        sent, _ = headers(client, **kwargs)
        return self.request("POST", "/v1/chat/completions", self.chat_body(client, stream), sent)

    def turn_state(self, client="desktop", turn=TURN, chat=CHAT, key=KEY):
        sent, _ = headers(client, turn=turn, chat=chat, key=key)
        status, body = self.request("GET", f"/v1/chat/turns/{turn}", headers=sent)
        return status, json.loads(body)

    def stop_turn(self, client="desktop", turn=TURN, chat=CHAT, key=KEY):
        sent, _ = headers(client, turn=turn, chat=chat, key=key)
        status, body = self.request("POST", f"/v1/chat/turns/{turn}/stop", {}, sent)
        return status, json.loads(body)

    def start_job(self, key=KEY, client="phone"):
        sent, _ = headers(client, key=key)
        status, body = self.request("POST", "/v1/chat/jobs", self.chat_body(client, False), sent)
        self.assertEqual(status, 202)
        return json.loads(body)["id"]

    def job_when_finished(self, job_id):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            job = json.loads(self.request("GET", f"/v1/chat/jobs/{job_id}")[1])
            if job["status"] != "running":
                return job
            time.sleep(POLL_SECONDS)
        self.fail(f"job {job_id} never finished")

    def wait_for_state(self, wanted, client="desktop", key=KEY):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            status, state = self.turn_state(client, key=key)
            if status == 200 and state["state"] == wanted:
                return state
            time.sleep(0.02)
        self.fail(f"the turn never reached {wanted}: {state}")


class ADropMidStreamResumesOnASecondDevice(ResumeFixture):
    def test_the_second_device_sees_the_partial_text_and_the_last_confirmed_step(self):
        connection, response = self.open_stream("phone")
        self.assertEqual(response.status, 200)
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()
        status, state = self.turn_state("desktop")
        self.assertEqual(status, 200)
        self.assertEqual(state["state"], "running")
        self.assertEqual(state["partial"], PARTIAL)
        self.assertEqual(state["last_confirmed_step"], {"name": NOTE_TOOL, "arguments": NOTE_ARGUMENTS, "result": NOTE_RESULT})
        self.turns.release.set()

    def test_the_turn_goes_on_after_a_resumable_client_hangs_up(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()
        time.sleep(0.2)
        self.turns.release.set()
        state = self.wait_for_state("done")
        self.assertEqual(state["answer"], ANSWER)
        self.assertFalse(self.turns.client_gone_at_end)

    def test_a_client_that_did_not_ask_to_resume_still_ends_the_turn_when_it_hangs_up(self):
        sent, _ = headers("phone", resumable=False)
        self.turns.seconds_to_notice_a_hang_up = WAIT_SECONDS
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
        self.addCleanup(connection.close)
        with unittest.mock.patch.object(brain, "STREAM_WORKING_EVERY_SECONDS", QUICK_WORKING_NOTES_SECONDS):
            connection.request("POST", "/v1/chat/completions", body=json.dumps(self.chat_body("phone")).encode(),
                               headers={**sent, "Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        response.close()
        connection.close()
        self.turns.release.set()
        self.wait_for_state("done")
        self.assertTrue(self.turns.client_gone_at_end)

    def test_the_second_device_reopening_the_stream_gets_the_whole_reply_once(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()
        results = {}

        def reopen():
            results["reply"] = self.post("desktop", stream=True)

        reopening = threading.Thread(target=reopen)
        reopening.start()
        time.sleep(0.2)
        self.turns.release.set()
        reopening.join(WAIT_SECONDS)
        status, body = results["reply"]
        self.assertEqual(status, 200)
        self.assertEqual(text_of(body), ANSWER)
        self.assertEqual(body.decode().count("data: [DONE]"), 1)
        self.assertEqual(self.turns.calls, 1)
        self.assertEqual(self.turns.actions, [NOTE_TOOL])

    def test_another_chat_cannot_see_the_turn(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        status, _ = self.turn_state("desktop", chat="some-other-chat")
        self.assertEqual(status, 404)
        connection.close()
        self.turns.release.set()


class ALostAcknowledgementIsRetriedSafely(ResumeFixture):
    def test_a_finished_turn_sent_again_gives_the_same_reply_and_runs_nothing(self):
        self.turns.release.set()
        first_status, first = self.post("phone")
        second_status, second = self.post("desktop")
        self.assertEqual((first_status, second_status), (200, 200))
        first, second = json.loads(first), json.loads(second)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["choices"][0]["message"]["content"], ANSWER)
        self.assertEqual(self.turns.calls, 1)
        self.assertEqual(self.turns.actions, [NOTE_TOOL])

    def test_a_finished_streamed_turn_sent_again_streams_the_same_reply(self):
        self.turns.release.set()
        _, first = self.post("phone", stream=True)
        _, second = self.post("desktop", stream=True)
        self.assertEqual(text_of(first), ANSWER)
        self.assertEqual(text_of(second), ANSWER)
        self.assertEqual(chunks_of(first)[0]["id"], chunks_of(second)[0]["id"])
        self.assertEqual(self.turns.calls, 1)

    def test_a_retry_while_the_turn_is_still_running_does_not_start_a_second_one(self):
        results = []

        def send(client):
            results.append(self.post(client))

        senders = [threading.Thread(target=send, args=(client,)) for client in ("phone", "desktop", "phone")]
        for sender in senders:
            sender.start()
            time.sleep(0.1)
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        self.turns.release.set()
        for sender in senders:
            sender.join(WAIT_SECONDS)
        self.assertEqual(len(results), 3)
        self.assertEqual({json.loads(body)["id"] for _, body in results}, {json.loads(results[0][1])["id"]})
        self.assertEqual(self.turns.calls, 1)
        self.assertEqual(self.turns.actions, [NOTE_TOOL])

    def test_the_same_turn_id_in_another_chat_is_a_different_turn(self):
        self.turns.release.set()
        self.post("phone")
        self.post("phone", chat="some-other-chat")
        self.assertEqual(self.turns.calls, 2)

    def test_a_turn_that_failed_is_run_again_when_sent_again(self):
        self.turns.release.set()
        with unittest.mock.patch.object(brain, "run_turn", side_effect=RuntimeError("engine fell over")):
            status, _ = self.post("phone")
        self.assertEqual(status, 500)
        status, body = self.post("phone")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], ANSWER)

    def test_a_chat_job_started_twice_with_one_turn_id_is_one_job(self):
        self.turns.release.set()
        sent, _ = headers("phone")
        body = {"messages": [{"role": "user", "content": "save a note called groceries"}], "client": "phone"}
        first = json.loads(self.request("POST", "/v1/chat/jobs", body, sent)[1])
        second = json.loads(self.request("POST", "/v1/chat/jobs", body, sent)[1])
        self.assertEqual(first["id"], second["id"])
        deadline = time.monotonic() + WAIT_SECONDS
        while self.turns.calls < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.turns.calls, 1)


class APendingDecisionIsRestored(ResumeFixture):
    def setUp(self):
        super().setUp()
        self.turns.client_calls = [READ_CALL]
        self.turns.release.set()

    def test_the_second_device_sees_the_tool_call_waiting_for_its_decision(self):
        _, body = self.post("phone", stream=True)
        first_calls = tool_calls_of(body)
        self.assertEqual(len(first_calls), 1)
        status, state = self.turn_state("desktop")
        self.assertEqual(status, 200)
        self.assertEqual(state["state"], "done")
        self.assertEqual(state["pending"], [{"kind": "tool_call", "id": first_calls[0]["id"], "name": "read_file",
                                             "arguments": {"path": "a.txt"}}])

    def test_sending_the_turn_again_gives_the_same_tool_call_id_not_a_new_one(self):
        _, first = self.post("phone", stream=True)
        _, second = self.post("desktop", stream=True)
        self.assertEqual(tool_calls_of(first)[0]["id"], tool_calls_of(second)[0]["id"])
        self.assertEqual(self.turns.calls, 1)

    def test_a_held_send_still_inside_its_undo_window_is_pending_too(self):
        holding = held_actions.Holding(state_file=Path(isolated_state.FOLDER) / "held.json", start=lambda run, name: None)
        with unittest.mock.patch.object(held_actions, "holding", holding):
            self.post("phone", stream=True)
            held = hold_in_this_chat(holding, "Send the groceries list to Sam", self.chat_body("phone")["messages"])
            status, state = self.turn_state("desktop")
        kinds = [item["kind"] for item in state["pending"]]
        self.assertIn("held", kinds)
        item = next(item for item in state["pending"] if item["kind"] == "held")
        self.assertEqual((item["id"], item["tool"]), (held.id, "email_send"))

    def test_a_finished_turn_with_no_decision_has_nothing_pending(self):
        self.turns.client_calls = None
        self.post("phone")
        _, state = self.turn_state("desktop")
        self.assertEqual(state["pending"], [])


class AStoppedTurnStaysStopped(ResumeFixture):
    def test_stopping_a_turn_ends_it_even_for_a_client_that_asked_to_resume(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()
        sent, _ = headers("desktop")
        status, body = self.request("POST", f"/v1/chat/turns/{TURN}/stop", {}, sent)
        self.assertEqual((status, json.loads(body)), (200, {"stopped": True}))
        self.turns.release.set()
        self.wait_for_state("done")
        self.assertTrue(self.turns.client_gone_at_end)

    def test_stopping_a_turn_nobody_started_is_a_404(self):
        sent, _ = headers("desktop", turn="never-started")
        status, _ = self.request("POST", "/v1/chat/turns/never-started/stop", {}, sent)
        self.assertEqual(status, 404)


class TheRecordKeepsTheStepsOfOneTurn(unittest.TestCase):
    def setUp(self):
        self.records = turn_records.TurnRecords(clock=lambda: 0.0)

    def test_the_key_ignores_which_app_asked(self):
        caller = brain.Caller("key", "chat", "owner")
        self.assertEqual(brain.turn_key_for(caller, {"turn_id": "t"}), brain.turn_key_for(caller, {}, "t"))
        self.assertEqual(brain.turn_key_for(caller, {"turn_id": "t"}),
                         pc_turn.turn_key("owner", "chat", turn_records.ANY_CLIENT, "t"))

    def test_a_step_keeps_only_the_start_of_long_arguments(self):
        record, _ = self.records.claim("k")
        self.records.step_started("k", "write_file", {"path": "notes.txt", "content": "x" * 2_000_000,
                                                      **{f"extra{number}": number for number in range(100)}})
        view = turn_records.view(record, [])
        self.assertLess(len(json.dumps(view)), 20_000)
        self.assertEqual(view["steps"][0]["arguments"]["path"], "notes.txt")
        self.assertEqual(len(view["steps"][0]["arguments"]["content"]), turn_records.ARGUMENT_CHARS)

    def test_a_retry_of_a_failed_turn_starts_with_its_earlier_steps(self):
        failed, _ = self.records.claim("k")
        step = self.records.step_started("k", "email_send", {"to": "sam"})
        self.records.step_finished("k", step, "Sent", True)
        self.records.fail(failed)
        again, resumed = self.records.claim("k")
        self.assertFalse(resumed)
        self.assertEqual([(s.name, s.state) for s in again.steps], [("email_send", turn_records.STEP_CONFIRMED)])

    def test_a_step_that_never_finished_is_started_not_confirmed(self):
        record, _ = self.records.claim("k")
        self.records.step_started("k", "email_send", {"to": "sam"})
        view = turn_records.view(record, [])
        self.assertIsNone(view["last_confirmed_step"])
        self.assertEqual(view["steps"][0]["state"], "started")

    def test_a_step_says_whether_its_tool_worked(self):
        record, _ = self.records.claim("k")
        long_error = json.dumps({"error": "x" * turn_records.RESULT_CHARS})
        for result, confirmed, held in (("Sent", True, ()), ("tool error: gmail_send didn't work", True, ()), (long_error, True, ()),
                                        ("Refused: not allowed", False, ()), ("Sending in 10 seconds", True, ("h1",))):
            step = self.records.step_started("k", "workspace__gmail_send", {})
            self.records.step_finished("k", step, result, confirmed, held)
        self.records.step_started("k", "workspace__gmail_send", {})
        self.assertEqual([step["worked"] for step in turn_records.view(record, [])["steps"]], [True, False, False, False, None, None])

    def test_a_step_that_failed_is_not_a_confirmed_action(self):
        record, _ = self.records.claim("k")
        step = self.records.step_started("k", "email_send", {})
        self.records.step_finished("k", step, "Refused: not allowed", False)
        self.assertIsNone(turn_records.view(record, [])["last_confirmed_step"])

    def test_records_are_forgotten_after_an_hour(self):
        now = [0.0]
        records = turn_records.TurnRecords(clock=lambda: now[0])
        first, _ = records.claim("k")
        records.finish(first, "x", [], [], "stop", {}, {}, "id", 1)
        now[0] += turn_records.KEEP_SECONDS + 1
        again, resumed = records.claim("k")
        self.assertFalse(resumed)
        self.assertIsNot(again, first)

    def test_a_turn_without_an_id_is_never_kept(self):
        record, resumed = self.records.claim("")
        self.assertFalse(resumed)
        self.assertIsNone(self.records.get(""))
        self.records.step_started("", "x", {})
        self.assertEqual(record.steps, [])


def hold_in_this_chat(holding, summary, messages, chat=CHAT, client="phone", key=KEY):
    caller = brain.caller_identity(f"Bearer {key}", {}, chat)
    with held_actions.turn(brain.held_owner(messages, client, caller), caller.key):
        held = holding.hold("email_send", held_actions.SEND, summary, lambda: "sent", 60)
    return held


class AStoppedTurnIsNotReplayedWhole(ResumeFixture):
    def stop_while_running(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()
        status, stopped = self.stop_turn()
        self.assertEqual((status, stopped), (200, {"stopped": True}))
        self.turns.release.set()
        return self.wait_for_state("done")

    def test_a_stopped_turn_sent_again_gets_only_what_came_before_the_stop(self):
        state = self.stop_while_running()
        self.assertEqual(state["answer"], PARTIAL)
        status, body = self.post("desktop")
        reply = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(reply["choices"][0]["message"]["content"], PARTIAL)
        self.assertTrue(reply["arty"]["stopped"])
        self.assertNotIn("tool_calls", reply["choices"][0]["message"])

    def test_a_stopped_turn_streamed_again_ends_after_the_text_before_the_stop(self):
        self.stop_while_running()
        status, body = self.post("desktop", stream=True)
        self.assertEqual(status, 200)
        self.assertEqual(text_of(body), PARTIAL)
        self.assertEqual(body.decode().count("data: [DONE]"), 1)
        self.assertEqual(self.turns.calls, 1)

    def test_a_turn_stopped_after_it_finished_still_replays_whole(self):
        self.turns.release.set()
        self.post("phone")
        self.assertEqual(self.stop_turn(), (200, {"stopped": False}))
        _, body = self.post("desktop")
        self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], ANSWER)


class ACutOffReplyIsSentAgain(ResumeFixture):
    def test_a_resend_after_a_cut_off_reply_runs_again(self):
        replies = iter(["Saved.\n\n(This reply is incomplete: the PC stopped answering.)", "Saved. All done."])
        cut_off = unittest.mock.patch.object(brain, "run_turn",
                                             side_effect=lambda *a, **k: (next(replies), [pc_lease.INCOMPLETE_TOOL], {}, None))
        with cut_off as run_turn:
            self.post("phone")
            status, body = self.post("phone")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["choices"][0]["message"]["content"], "Saved. All done.")
        self.assertEqual(run_turn.call_count, 2)


class ATurnIdCarriesOneRequest(ResumeFixture):
    def test_the_same_turn_id_with_other_messages_is_refused(self):
        self.turns.client_calls = [READ_CALL]
        self.turns.release.set()
        _, first = self.post("phone")
        call = json.loads(first)["choices"][0]["message"]["tool_calls"][0]
        sent, _ = headers("desktop")
        body = {"messages": [{"role": "user", "content": "save a note called groceries"},
                             {"role": "assistant", "content": "", "tool_calls": [call]},
                             {"role": "tool", "tool_call_id": call["id"], "content": "file text"}], "client": "desktop"}
        status, second = self.request("POST", "/v1/chat/completions", body, sent)
        self.assertEqual(status, 409)
        self.assertIn("new turn id", json.loads(second)["error"]["message"])
        self.assertEqual(self.turns.calls, 1)

    def test_a_chat_job_with_other_messages_under_a_used_turn_id_is_refused(self):
        self.turns.release.set()
        self.post("phone")
        sent, _ = headers("phone")
        status, _ = self.request("POST", "/v1/chat/jobs", {"messages": [{"role": "user", "content": "something else"}]}, sent)
        self.assertEqual(status, 409)


class RetriesThatHungUpFreeTheirSlot(ResumeFixture):
    def test_hung_up_non_streamed_retries_leave_room_for_other_chats(self):
        connection, _ = self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        sent, _ = headers("phone")
        for _ in range(brain.MAX_DIRECT_CHATS):
            retry = http.client.HTTPConnection(*self.server.server_address, timeout=0.3)
            retry.request("POST", "/v1/chat/completions", body=json.dumps(self.chat_body("phone", False)).encode(),
                          headers={**sent, "Content-Type": "application/json"})
            with self.assertRaises(OSError):
                retry.getresponse()
            retry.close()
        unrelated = {}
        asking = threading.Thread(target=lambda: unrelated.update(reply=self.post("laptop", turn="unrelated-turn",
                                                                                 chat="unrelated-chat")))
        asking.start()
        time.sleep(0.3)
        self.turns.release.set()
        asking.join(WAIT_SECONDS)
        self.assertEqual(unrelated["reply"][0], 200)
        connection.close()

    def test_a_closed_socket_reads_as_hung_up_and_an_open_one_does_not(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.assertFalse(brain.has_hung_up(ours))
        theirs.close()
        self.assertTrue(brain.has_hung_up(ours))


    def test_a_socket_that_was_closed_here_reads_as_hung_up(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(theirs.close)
        ours.close()
        self.assertTrue(brain.has_hung_up(ours))

    def test_an_open_socket_does_not_read_as_hung_up_when_no_file_handle_is_free(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        for number, hung_up in ((errno.EMFILE, False), (errno.ENFILE, False), (errno.EBADF, True)):
            with self.subTest(number=number), unittest.mock.patch.object(brain.selectors, "DefaultSelector", side_effect=OSError(number, "no")):
                self.assertIs(brain.has_hung_up(ours), hung_up)

    def test_an_open_socket_with_a_time_limit_does_not_read_as_hung_up(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        ours.settimeout(TIME_LIMIT_OF_A_SOCKET)
        began = time.monotonic()
        self.assertFalse(brain.has_hung_up(ours))
        self.assertLess(time.monotonic() - began, TIME_LIMIT_OF_A_SOCKET / 2)

    def test_a_second_page_that_does_not_stream_gets_the_answer_of_a_turn_that_takes_longer(self):
        self.enterContext(unittest.mock.patch.object(brain.Handler, "timeout", TIME_LIMIT_OF_A_SOCKET))
        self.enterContext(unittest.mock.patch.object(brain, "REPLAY_POLL_SECONDS", POLL_SECONDS))
        self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        second = {}
        asking = threading.Thread(target=lambda: second.update(reply=self.post("laptop")))
        asking.start()
        time.sleep(3 * TIME_LIMIT_OF_A_SOCKET)
        self.turns.release.set()
        asking.join(WAIT_SECONDS)
        self.assertEqual((second.get("reply") or (None,))[0], 200)
        self.assertEqual(json.loads(second["reply"][1])["choices"][0]["message"]["content"], ANSWER)
        self.assertEqual(self.turns.calls, 1)


class PendingDecisionsBelongToTheTurnsChat(ResumeFixture):
    def test_a_held_send_from_another_chat_is_not_this_turns_decision(self):
        holding = held_actions.Holding(state_file=Path(isolated_state.FOLDER) / "held-other.json", start=lambda run, name: None)
        with unittest.mock.patch.object(held_actions, "holding", holding):
            self.turns.release.set()
            self.post("phone")
            hold_in_this_chat(holding, "Send the payslip to the landlord", self.chat_body("phone")["messages"],
                              chat="another-conversation")
            mine = hold_in_this_chat(holding, "Send the groceries list to Sam", self.chat_body("phone")["messages"])
            for held in holding.listed():
                holding.arm(held)
            _, state = self.turn_state("desktop")
        self.assertEqual([item["id"] for item in state["pending"] if item["kind"] == "held"], [mine.id])


class UndoFromTheSecondDevice(unittest.TestCase):
    def setUp(self):
        self.holding = held_actions.Holding(state_file=Path(isolated_state.FOLDER) / "held-undo.json",
                                            start=lambda run, name: None)
        for patch in (unittest.mock.patch.object(held_actions, "holding", self.holding),
                      unittest.mock.patch.object(brain, "archive_turn"),
                      unittest.mock.patch.object(brain.connections, "load_config", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_undo_said_on_the_desktop_stops_a_send_held_on_the_phone(self):
        caller = brain.caller_identity("Bearer some-key", {"chat_id": CHAT})
        asked = [{"role": "user", "content": "send the shopping list to Sam"}]
        with held_actions.turn(brain.conversation_key(asked, "phone", caller), caller.key):
            held = self.holding.hold("email_send", held_actions.SEND, "Send the shopping list to Sam", lambda: "sent", 60)
        later = asked + [{"role": "assistant", "content": "Sending in 60 s, say undo to stop."}, {"role": "user", "content": "undo"}]
        reply = brain.undo_held_reply(later, "desktop", caller)
        self.assertIn("none of this happened", reply)
        self.assertEqual(held.state, held_actions.CANCELLED)

    def test_undo_in_another_chat_leaves_the_send_alone(self):
        phone = brain.caller_identity("Bearer some-key", {"chat_id": CHAT})
        elsewhere = brain.caller_identity("Bearer some-key", {"chat_id": "another-chat"})
        asked = [{"role": "user", "content": "send the shopping list to Sam"}]
        with held_actions.turn(brain.conversation_key(asked, "phone", phone), phone.key):
            held = self.holding.hold("email_send", held_actions.SEND, "Send the shopping list to Sam", lambda: "sent", 60)
        self.assertIsNone(brain.undo_held_reply([{"role": "user", "content": "undo"}], "desktop", elsewhere))
        self.assertIn(held.state, held_actions.CANCELLABLE)


class TheOwnersDevicesShareTheirTurns(ResumeFixture):
    def setUp(self):
        super().setUp()
        self.desktop = brain.make_device_key("Desktop", "127.0.0.1")["api_key"]
        self.phone = devices.new_device_key()
        brain.add_phone("Phone", "127.0.0.1", self.phone)

    def start_with(self, key):
        connection, _ = self.open_stream("phone", key=key)
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        connection.close()

    def test_a_turn_started_on_the_phone_is_seen_and_stopped_from_the_desktop(self):
        self.start_with(self.phone)
        status, state = self.turn_state("desktop", key=self.desktop)
        self.assertEqual((status, state["partial"]), (200, PARTIAL))
        self.assertEqual(self.stop_turn("desktop", key=self.desktop), (200, {"stopped": True}))
        self.turns.release.set()
        self.assertTrue(self.wait_for_state("done", key=self.phone)["stopped"])

    def test_a_turn_started_on_the_desktop_is_sent_again_from_the_phone_without_running_twice(self):
        self.turns.release.set()
        _, first = self.post("desktop", key=self.desktop)
        status, second = self.post("phone", key=self.phone)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(first)["id"], json.loads(second)["id"])
        self.assertEqual(self.turns.calls, 1)

    def test_arty_s_own_key_sees_a_turn_a_linked_device_started(self):
        self.start_with(self.phone)
        status, state = self.turn_state("desktop", key=KEY)
        self.assertEqual((status, state["partial"]), (200, PARTIAL))
        self.turns.release.set()

    def test_a_key_that_is_not_the_owners_gets_nothing(self):
        self.start_with(self.phone)
        revoked = brain.make_device_key("Old laptop", "127.0.0.1")
        brain.store.revoke_device(revoked["id"])
        for key in (revoked["api_key"], "someone-elses-key", devices.new_device_key()):
            with self.subTest(key=key[:12]):
                status, body = self.turn_state("desktop", key=key)
                self.assertEqual(status, 401)
                self.assertNotIn("partial", body)
                self.assertEqual(self.stop_turn("desktop", key=key)[0], 401)
        sent, _ = headers("desktop", key=self.phone)
        status, _ = self.request("GET", f"/v1/chat/turns/{TURN}", headers={**sent, brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK})
        self.assertEqual(status, 403)
        self.turns.release.set()

    def test_another_owners_key_maps_to_another_turn(self):
        caller = brain.caller_identity(f"Bearer {self.phone}", {}, CHAT)
        stranger = brain.caller_identity("Bearer someone-elses-key", {}, CHAT)
        self.assertEqual(caller.owner, brain.TURN_OWNER)
        self.assertNotEqual(stranger.owner, brain.TURN_OWNER)
        self.assertNotEqual(brain.turn_key_for(caller, {"turn_id": TURN}), brain.turn_key_for(stranger, {"turn_id": TURN}))

    def test_a_guessed_turn_id_gets_nothing_under_any_key(self):
        self.start_with(self.phone)
        for key in (KEY, self.phone, self.desktop):
            for turn, chat in (("guessed-turn-0001", CHAT), (TURN, "guessed-chat")):
                with self.subTest(key=key[:12], turn=turn, chat=chat):
                    status, body = self.turn_state("desktop", turn=turn, chat=chat, key=key)
                    self.assertEqual(status, 404)
                    self.assertNotIn("partial", body)
                    self.assertEqual(self.stop_turn("desktop", turn=turn, chat=chat, key=key)[0], 404)
        self.turns.release.set()


class AChatJobSharesTheTurn(ResumeFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(brain, "waiting_for", return_value={}))

    def test_a_running_job_can_be_asked_after_without_a_settings_file(self):
        job = self.start_job()
        status, body = self.request("GET", f"/v1/chat/jobs/{job}")
        self.assertEqual((status, json.loads(body)["status"]), (200, "running"))
        self.turns.release.set()
        self.assertEqual(self.job_when_finished(job)["status"], "done")

    def test_a_chat_completion_after_a_job_of_the_same_turn_replays_it(self):
        self.turns.release.set()
        self.job_when_finished(self.start_job())
        status, body = self.post("phone")
        self.assertEqual((status, json.loads(body)["choices"][0]["message"]["content"]), (200, ANSWER))
        self.assertEqual(self.turns.calls, 1)

    def test_a_job_after_a_chat_completion_of_the_same_turn_follows_it(self):
        self.turns.release.set()
        self.post("phone")
        job = self.job_when_finished(self.start_job())
        self.assertEqual((job["status"], job["answer"]), ("done", ANSWER))
        self.assertEqual(self.turns.calls, 1)

    def test_a_job_that_failed_is_run_again_not_handed_back(self):
        self.turns.release.set()
        with unittest.mock.patch.object(brain, "run_turn", side_effect=RuntimeError("engine fell over")):
            failed = self.start_job()
            self.assertEqual(self.job_when_finished(failed)["status"], "failed")
        again = self.start_job()
        self.assertNotEqual(again, failed)
        self.assertEqual(self.job_when_finished(again)["answer"], ANSWER)


BEFORE_STOP = "Before the stop. "
AFTER_STOP = "Written after the stop."
RAN_AGAIN = "ran again: the stopped action happened"
CUT_OFF_NOTE = "\n\n(This reply is incomplete: the app was closed before it was finished.)"


class WritesPastTheStop:
    def __init__(self, ending):
        self.calls = 0
        self.reached = threading.Event()
        self.release = threading.Event()
        self.ending = ending

    def __call__(self, messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, **kwargs):
        self.calls += 1
        if self.calls > 1:
            return RAN_AGAIN, [NOTE_TOOL], {}, None
        if on_text:
            on_text(BEFORE_STOP)
        self.reached.set()
        self.release.wait(WAIT_SECONDS)
        if on_text:
            on_text(AFTER_STOP)
        return self.ending()


def answered_in_full():
    return BEFORE_STOP + AFTER_STOP, [], {}, None


def cut_off():
    return BEFORE_STOP + CUT_OFF_NOTE, [pc_lease.INCOMPLETE_TOOL], {}, None


def failed_after_the_stop():
    raise RuntimeError("database is locked")


class StoppedTurnFixture(ResumeFixture):
    def setUp(self):
        super().setUp()
        no_wait_estimate = unittest.mock.patch.object(brain, "waiting_for", return_value={})
        no_wait_estimate.start()
        self.addCleanup(no_wait_estimate.stop)

    def write_past_the_stop(self, ending=answered_in_full):
        scripted = WritesPastTheStop(ending)
        patch = unittest.mock.patch.object(brain, "run_turn", scripted)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(scripted.release.set)
        return scripted

    def stop_once_reached(self, scripted):
        self.assertTrue(scripted.reached.wait(WAIT_SECONDS))
        self.assertEqual(self.stop_turn("desktop"), (200, {"stopped": True}))
        scripted.release.set()

    def wait_until_ended(self):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            status, state = self.turn_state("desktop")
            if status == 200 and state["state"] != "running":
                return state
            time.sleep(POLL_SECONDS)
        self.fail("the turn never ended")

    def stop_a_streamed_turn(self, ending=answered_in_full):
        scripted = self.write_past_the_stop(ending)
        self.open_stream("phone")
        self.stop_once_reached(scripted)
        return scripted, self.wait_until_ended()

    def stop_a_job(self, ending=answered_in_full):
        scripted = self.write_past_the_stop(ending)
        job_id = self.start_job()
        self.stop_once_reached(scripted)
        return scripted, self.job_when_finished(job_id)

    def assert_stopped_job(self, job):
        self.assertEqual((job["status"], job["answer"], job["arty"].get("stopped")), ("done", BEFORE_STOP, True))
        self.assertEqual(job.get("partial", BEFORE_STOP), BEFORE_STOP)


class AStoppedChatJobHandsBackOnlyTheTextBeforeTheStop(StoppedTurnFixture):
    def test_the_job_answer_and_partial_end_at_the_stop_and_say_it_stopped(self):
        _, job = self.stop_a_job()
        self.assert_stopped_job(job)
        self.assertEqual(job["partial"], BEFORE_STOP)

    def test_the_job_sent_again_from_another_device_gets_the_text_before_the_stop(self):
        scripted, _ = self.stop_a_job()
        self.assert_stopped_job(self.job_when_finished(self.start_job(client="desktop")))
        self.assertEqual(scripted.calls, 1)

    def test_a_chat_completion_after_a_stopped_job_gets_the_text_before_the_stop(self):
        scripted, _ = self.stop_a_job()
        status, body = self.post("desktop")
        reply = json.loads(body)
        self.assertEqual((status, reply["choices"][0]["message"]["content"], reply["arty"]["stopped"]), (200, BEFORE_STOP, True))
        self.assertEqual(scripted.calls, 1)

    def test_a_stopped_job_that_then_failed_hands_back_the_text_before_the_stop(self):
        scripted, job = self.stop_a_job(failed_after_the_stop)
        self.assert_stopped_job(job)
        self.assert_stopped_job(self.job_when_finished(self.start_job(client="desktop")))
        self.assertEqual(scripted.calls, 1)


class AStopReachesTheJobsThatWatchTheTurn(StoppedTurnFixture):
    def test_a_stopped_job_tells_its_pc_and_busy_retry_rounds_to_end(self):
        self.turns.seconds_to_notice_a_hang_up = STOP_NOTICED_SECONDS
        job_id = self.start_job()
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        self.assertEqual(self.stop_turn("desktop"), (200, {"stopped": True}))
        self.turns.release.set()
        self.job_when_finished(job_id)
        self.assertTrue(self.turns.client_gone_at_end)

    def test_a_job_following_a_turn_hands_back_the_stop_without_waiting_for_the_turn_to_end(self):
        self.open_stream("phone")
        self.assertTrue(self.turns.reached.wait(WAIT_SECONDS))
        follower = self.start_job(client="desktop")
        self.assertEqual(self.stop_turn("desktop"), (200, {"stopped": True}))
        job = self.job_when_finished(follower)
        self.assertEqual((job["status"], job["answer"], job["arty"].get("stopped")), ("done", PARTIAL, True))
        self.assertEqual(self.turn_state("desktop")[1]["state"], "running")
        self.turns.release.set()


class AStoppedTurnNeverRunsAgain(StoppedTurnFixture):
    def assert_answered_at_the_stop(self, scripted):
        status, body = self.post("desktop")
        reply = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual((reply["choices"][0]["message"]["content"], reply["arty"].get("stopped")), (BEFORE_STOP, True))
        self.assertEqual(json.loads(self.post("phone")[1])["id"], reply["id"])
        self.assertEqual(scripted.calls, 1)

    def test_a_stopped_turn_that_ended_cut_off_is_answered_with_the_text_before_the_stop(self):
        scripted, state = self.stop_a_streamed_turn(cut_off)
        self.assertEqual((state["state"], state["stopped"]), ("done", True))
        self.assert_answered_at_the_stop(scripted)

    def test_a_stopped_turn_that_then_failed_is_answered_with_the_text_before_the_stop(self):
        scripted, state = self.stop_a_streamed_turn(failed_after_the_stop)
        self.assertEqual((state["state"], state["stopped"]), ("failed", True))
        self.assert_answered_at_the_stop(scripted)

    def test_a_stopped_turn_that_failed_streamed_again_ends_at_the_stop(self):
        scripted, _ = self.stop_a_streamed_turn(failed_after_the_stop)
        status, body = self.post("desktop", stream=True)
        last = [chunk for chunk in chunks_of(body) if chunk.get("choices")][-1]
        self.assertEqual((status, text_of(body), last["arty"]["stopped"]), (200, BEFORE_STOP, True))
        self.assertEqual(body.decode().count("data: [DONE]"), 1)
        self.assertEqual(scripted.calls, 1)

    def test_a_stopped_turn_that_failed_sent_again_as_a_job_gets_the_text_before_the_stop(self):
        scripted, _ = self.stop_a_streamed_turn(failed_after_the_stop)
        self.assert_stopped_job(self.job_when_finished(self.start_job(client="desktop")))
        self.assertEqual(scripted.calls, 1)

    def test_a_turn_that_failed_without_a_stop_still_runs_again(self):
        self.turns.release.set()
        with unittest.mock.patch.object(brain, "run_turn", side_effect=RuntimeError("engine fell over")):
            self.assertEqual(self.post("phone")[0], 500)
        status, body = self.post("phone")
        self.assertEqual((status, json.loads(body)["choices"][0]["message"]["content"]), (200, ANSWER))


class TheTurnViewEndsAtTheStop(StoppedTurnFixture):
    def test_partial_and_answer_both_end_at_the_stop(self):
        _, state = self.stop_a_streamed_turn()
        self.assertEqual((state["answer"], state["partial"]), (BEFORE_STOP, BEFORE_STOP))

    def test_a_turn_that_was_not_stopped_shows_all_its_text(self):
        self.turns.release.set()
        self.post("phone", stream=True)
        status, state = self.turn_state("desktop")
        self.assertEqual((status, state["partial"], state["answer"]), (200, PARTIAL, ANSWER))


UNDO_ROOM_SECRET = "room-test-key-undo-button"
UNDO_ROOM_HOST = "127.0.0.1"


class TheUndoButtonFollowsTheOwner(ResumeFixture):
    def setUp(self):
        super().setUp()
        self.desktop = brain.make_device_key("Desktop", "127.0.0.1")["api_key"]
        self.phone = devices.new_device_key()
        brain.add_phone("Phone", "127.0.0.1", self.phone)
        self.holding = held_actions.Holding(state_file=Path(isolated_state.FOLDER) / "held-undo-button.json",
                                            start=lambda run, name: None)
        for patch in (unittest.mock.patch.object(held_actions, "holding", self.holding),
                      unittest.mock.patch.object(brain, "archive_turn"),
                      unittest.mock.patch.object(brain.connections, "load_config", return_value={}),
                      unittest.mock.patch.object(api_keys, "ROOM_KEY", UNDO_ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({UNDO_ROOM_HOST})),
                      unittest.mock.patch.object(brain, "room_gate", room.Gate())):
            patch.start()
            self.addCleanup(patch.stop)
        self.turns.release.set()
        self.post("phone", key=self.phone)
        self.held = hold_in_this_chat(self.holding, "Send the shopping list to Sam", self.chat_body("phone")["messages"],
                                      key=self.phone)
        self.holding.arm(self.held)

    def press_undo(self, key, held_id=None, extra=None):
        status, body = self.request("POST", f"/v1/held/{held_id or self.held.id}/undo", {},
                                    {"Authorization": f"Bearer {key}", **(extra or {})}, authorised=False)
        return status, json.loads(body)

    def watch_lookups(self):
        looked = [unittest.mock.patch.object(self.holding, name, wraps=getattr(self.holding, name)) for name in ("undo", "find")]
        for patch in looked:
            patch.start()
            self.addCleanup(patch.stop)
        return self.holding.undo, self.holding.find

    def test_the_undo_button_on_the_desktop_stops_a_send_held_on_the_phone(self):
        _, state = self.turn_state("desktop", key=self.desktop)
        self.assertEqual([item["id"] for item in state["pending"] if item["kind"] == "held"], [self.held.id])
        status, body = self.press_undo(self.desktop)
        self.assertEqual((status, body["undone"][0]["id"], body["undone"][0]["state"]), (200, self.held.id, "cancelled"))
        self.assertEqual(self.held.state, held_actions.CANCELLED)

    def test_arty_s_own_key_and_the_holding_device_also_stop_it(self):
        for key in (KEY, self.phone):
            with self.subTest(key=key[:12]):
                self.assertEqual(self.press_undo(key)[0], 200)
                self.assertEqual(self.held.state, held_actions.CANCELLED)

    def test_an_unknown_id_is_still_a_404_for_a_device_key(self):
        self.assertEqual(self.press_undo(self.desktop, held_id="000000000000")[0], 404)
        self.assertEqual(self.held.state, held_actions.COUNTING)

    def test_a_get_of_the_undo_route_keeps_a_device_key_to_its_own_holds(self):
        desktop = f"Bearer {self.desktop}"
        with unittest.mock.patch.object(brain.app_api, "answer", wraps=brain.app_api.answer) as answered:
            self.request("GET", f"/v1/held/{self.held.id}/undo", headers={"Authorization": desktop}, authorised=False)
        self.assertEqual([call.args[4] for call in answered.call_args_list], [held_actions.key_caller(desktop)])
        self.assertEqual(self.held.state, held_actions.COUNTING)

    def test_listing_and_undoing_everything_stay_with_each_device(self):
        desktop = {"Authorization": f"Bearer {self.desktop}"}
        status, listed = self.request("GET", "/v1/held", headers=desktop, authorised=False)
        self.assertEqual((status, json.loads(listed)["held"]), (200, []))
        status, undone = self.request("POST", "/v1/held/undo", {}, desktop, authorised=False)
        self.assertEqual((status, json.loads(undone)["undone"]), (200, []))
        self.assertEqual(self.held.state, held_actions.COUNTING)
        status, listed = self.request("GET", "/v1/held", headers={"Authorization": f"Bearer {self.phone}"}, authorised=False)
        self.assertEqual([item["id"] for item in json.loads(listed)["held"]], [self.held.id])

    def test_a_revoked_removed_or_unknown_device_gets_401_before_any_lookup(self):
        revoked = brain.make_device_key("Old laptop", "127.0.0.1")
        brain.store.revoke_device(revoked["id"])
        removed = brain.make_device_key("Old phone", "127.0.0.1")
        self.assertEqual(self.request("DELETE", f"/v1/devices/{removed['id']}")[0], 200)
        undo, find = self.watch_lookups()
        for key in (revoked["api_key"], removed["api_key"], devices.new_device_key(), "someone-elses-key"):
            with self.subTest(key=key[:12]):
                status, body = self.press_undo(key)
                self.assertEqual(status, 401)
                self.assertNotIn("undone", body)
        undo.assert_not_called()
        find.assert_not_called()
        self.assertEqual(self.held.state, held_actions.COUNTING)

    def test_the_room_key_and_another_account_get_403_before_any_lookup(self):
        undo, find = self.watch_lookups()
        for held_id in (self.held.id, "000000000000"):
            with self.subTest(held_id=held_id):
                self.assertEqual(self.press_undo(UNDO_ROOM_SECRET, held_id), (403, {"error": {"message": room.NOT_A_ROOM_PATH}}))
                status, body = self.press_undo(self.desktop, held_id, {brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK})
                self.assertEqual((status, body), (403, {"error": {"message": brain.OTHER_ACCOUNT_REFUSED}}))
        undo.assert_not_called()
        find.assert_not_called()
        self.assertEqual(self.held.state, held_actions.COUNTING)


class TheApiDocsDescribeResuming(unittest.TestCase):
    def test_the_docs_name_the_turn_routes_and_no_longer_tie_a_resend_to_one_client(self):
        docs = API_DOCS.read_text()
        for named in ("GET /v1/chat/turns/{id}", "POST /v1/chat/turns/{id}/stop", "X-Arty-Resumable", "409"):
            self.assertIn(named, docs)
        self.assertNotIn("the same key, chat and client", docs)

    def test_the_docs_say_a_stopped_turn_never_runs_again(self):
        docs = " ".join(API_DOCS.read_text().split())
        for said in ("does not run the turn again for an hour", "A stopped chat job hands back the same", "unless it was stopped",
                     "once its tool rounds are over"):
            self.assertIn(said, docs)
        self.assertNotIn("never runs the turn again", docs)

    def test_the_docs_say_the_undo_button_follows_the_owner(self):
        docs = " ".join(API_DOCS.read_text().split())
        self.assertIn("`POST /v1/held/{id}/undo` takes any of the owner's keys", docs)
        self.assertNotIn("404 for its id", docs)


if __name__ == "__main__":
    unittest.main()
