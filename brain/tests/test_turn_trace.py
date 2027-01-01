import functools
import http.client
import http.server
import json
import select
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

from test_review_brain import CLIENT_SECONDS, KEY, Server  # noqa: E402
from test_round_timings import offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import api_keys  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import devices  # noqa: E402
import engine_guard  # noqa: E402
import honesty  # noqa: E402
import main_calls  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

REQUEST_ID_HEADER = "X-Arty-Request-Id"
UNAVAILABLE = "unavailable"
CHAT = "chat-trace-0001"
REQUEST_ID = "client-request-0001"
QUESTION = "what happened at the match?"
LONG_KEY = "sk-own-0123456789-abcdefghij"
REPLY = "The home side won by two goals. The second came late in the game."
LOAD_NS, PROMPT_NS, EVAL_NS = 1_500_000_000, 250_000_000, 400_000_000
TIMINGS = {"load_duration": LOAD_NS, "prompt_eval_duration": PROMPT_NS, "eval_duration": EVAL_NS}
JUDGED = {"false_claims": [], "run": "no"}
PIECE_CHARS = 8
TAIL_PAUSE_SECONDS = 0.005
LONG_TAIL_SECONDS = 6.0
SHORT_TAIL_SECONDS = 1.5
NOTICED_SECONDS = 1.5
WAIT_SECONDS = 10
ONE_MODEL = {"one_model": True}
MANY_MODELS = {"one_model": False, "coding_model": "coder:9b", "arty_models": ["qwen3:14b", "coder:9b"]}


class TracedModel(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        engine = self.server
        if body.get("format") is not None or not body.get("stream"):
            self.answer_at_once(body)
            return
        with engine.slots:
            with engine.lock:
                engine.request_ids.append(self.headers.get(REQUEST_ID_HEADER))
                engine.started.append(time.monotonic())
            self.stream_the_reply()

    def answer_at_once(self, body):
        content = json.dumps(JUDGED) if body.get("format") is not None else REPLY
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.write_line({"message": {"role": "assistant", "content": content}, "done": True, "done_reason": "stop"})

    def stream_the_reply(self):
        engine = self.server
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        self.wfile.flush()
        engine.asked.set()
        if self.hung_up_while_reading():
            engine.hung_up.set()
            return
        try:
            for start in range(0, len(REPLY), PIECE_CHARS):
                self.write_line({"message": {"role": "assistant", "content": REPLY[start:start + PIECE_CHARS]}, "done": False})
            engine.replied.release()
            ends = time.monotonic() + engine.tail_seconds
            while time.monotonic() < ends:
                self.write_line({"message": {"role": "assistant", "content": ""}, "done": False})
                time.sleep(TAIL_PAUSE_SECONDS)
            self.write_line({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
                             **engine.timings})
        except (BrokenPipeError, ConnectionResetError):
            engine.hung_up.set()

    def hung_up_while_reading(self) -> bool:
        ends = time.monotonic() + self.server.first_line_delay
        while (left := ends - time.monotonic()) > 0:
            readable, _, _ = select.select([self.connection], [], [], left)
            if readable and not self.connection.recv(1, socket.MSG_PEEK):
                return True
        return False

    def write_line(self, line: dict):
        self.wfile.write(json.dumps(line).encode() + b"\n")
        self.wfile.flush()


def chunks_of(body: bytes) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in body.decode().splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


def text_of(body: bytes) -> str:
    return "".join(chunk["choices"][0]["delta"].get("content") or "" for chunk in chunks_of(body) if chunk.get("choices"))


class TracedEngine(Server):
    def setUp(self):
        super().setUp()
        offline_turns(self)
        self.engine = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TracedModel)
        self.engine.daemon_threads = True
        self.use_engine_slots(2)
        self.engine.lock = threading.Lock()
        self.engine.request_ids, self.engine.started = [], []
        self.engine.replied = threading.Semaphore(0)
        self.engine.hung_up = threading.Event()
        self.engine.asked = threading.Event()
        self.engine.first_line_delay = 0.0
        self.engine.tail_seconds, self.engine.timings = 0.0, dict(TIMINGS)
        threading.Thread(target=self.engine.serve_forever, daemon=True).start()
        self.addCleanup(self.engine.server_close)
        self.addCleanup(self.engine.shutdown)
        url = f"http://127.0.0.1:{self.engine.server_address[1]}"
        for patch in (unittest.mock.patch.object(engine_guard, "ARTY_ENGINE_URL", url),
                      unittest.mock.patch.object(connections, "ARTY_ENGINE_URL", url),
                      unittest.mock.patch.object(agent_loop, "ARTY_ENGINE_URL", url),
                      unittest.mock.patch.object(honesty, "ARTY_ENGINE_URL", url),
                      unittest.mock.patch.object(engine_guard, "outside_work", engine_guard.OutsideWork()),
                      unittest.mock.patch.object(main_calls, "read_main", return_value=None),
                      unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs())):
            patch.start()
            self.addCleanup(patch.stop)
        turn_records.records.clear()
        self.addCleanup(turn_records.records.clear)

    def use_engine_slots(self, count: int):
        self.engine.slots = threading.BoundedSemaphore(count)

    def use_settings(self, extra: dict):
        loaded = connections.load_config()
        patch = unittest.mock.patch.object(connections, "load_config", side_effect=lambda: {**loaded, **extra})
        patch.start()
        self.addCleanup(patch.stop)

    def turn_headers(self, turn: str, key: str = KEY, request_id: str | None = REQUEST_ID) -> dict:
        sent = {"X-Arty-Turn-Id": turn, "X-Arty-Chat-Id": CHAT, "Authorization": f"Bearer {key}"}
        if request_id is not None:
            sent[REQUEST_ID_HEADER] = request_id
        return sent

    def ask(self, turn: str, request_id: str | None = REQUEST_ID, stream: bool = True) -> tuple[int, dict, bytes]:
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS + LONG_TAIL_SECONDS)
        self.addCleanup(connection.close)
        body = {"messages": [{"role": "user", "content": QUESTION}], "stream": stream}
        connection.request("POST", "/v1/chat/completions", body=json.dumps(body).encode(),
                           headers={**self.turn_headers(turn, request_id=request_id), "Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def ask_in_the_background(self, turn: str, request_id: str) -> dict:
        outcome = {}

        def run():
            outcome["status"], outcome["headers"], outcome["body"] = self.ask(turn, request_id)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        outcome["thread"] = worker
        return outcome

    def trace(self, turn: str, extra: dict | None = None, **named) -> tuple[int, dict]:
        status, body = self.request("GET", f"/v1/chat/turns/{turn}/trace", headers={**self.turn_headers(turn, **named), **(extra or {})})
        return status, json.loads(body or b"{}")

    def mark(self, turn: str, mark) -> tuple[int, dict]:
        status, body = self.request("POST", f"/v1/chat/turns/{turn}/trace", {"mark": mark}, self.turn_headers(turn))
        return status, json.loads(body or b"{}")

    def stop(self, turn: str) -> tuple[int, dict]:
        status, body = self.request("POST", f"/v1/chat/turns/{turn}/stop", {}, self.turn_headers(turn))
        return status, json.loads(body)

    def finished_trace(self, turn: str) -> dict:
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            status, seen = self.trace(turn)
            if status == 200 and isinstance(seen.get("marks_ms", {}).get("slot_released"), int):
                return seen
            time.sleep(0.02)
        self.fail(f"the trace of {turn} never showed the slot released")


class OneRequestIdEndToEnd(TracedEngine):
    def test_the_client_request_id_reaches_the_engine_and_comes_back(self):
        for name, settings in (("one model", ONE_MODEL), ("many models", MANY_MODELS)):
            with self.subTest(name):
                self.use_settings(settings)
                self.engine.request_ids.clear()
                status, headers, body = self.ask(f"turn-ids-{name.replace(' ', '-')}")
                self.assertEqual(status, 200)
                self.assertEqual(text_of(body), REPLY)
                self.assertEqual(headers.get(REQUEST_ID_HEADER), REQUEST_ID)
                self.assertEqual(self.engine.request_ids, [REQUEST_ID])

    def test_a_badly_formed_request_id_is_replaced_and_never_sent_on(self):
        for sent in ("short", "has spaces in it ok", "x" * 65, "semi;colon-0001", "éééééééé"):
            with self.subTest(sent=sent):
                self.engine.request_ids.clear()
                status, headers, _ = self.ask(f"turn-bad-{len(sent)}", request_id=sent.encode("utf-8").decode("latin-1"))
                self.assertEqual(status, 200)
                given = headers.get(REQUEST_ID_HEADER, "")
                self.assertRegex(given, r"^[0-9a-f]{32}$")
                self.assertEqual(self.engine.request_ids, [given])

    def test_a_request_without_an_id_gets_one_made_at_the_brain(self):
        status, headers, _ = self.ask("turn-no-id", request_id=None)
        self.assertEqual(status, 200)
        self.assertRegex(headers.get(REQUEST_ID_HEADER, ""), r"^[0-9a-f]{32}$")
        self.assertEqual(self.engine.request_ids, [headers[REQUEST_ID_HEADER]])
        self.assertEqual(self.trace("turn-no-id")[1]["request_id"], headers[REQUEST_ID_HEADER])

    def test_a_chat_job_carries_the_request_id_too(self):
        status, body = self.request("POST", "/v1/chat/jobs", {"messages": [{"role": "user", "content": QUESTION}]},
                                    self.turn_headers("turn-job"))
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(body)["request_id"], REQUEST_ID)
        seen = self.finished_trace("turn-job")
        self.assertEqual(seen["request_id"], REQUEST_ID)
        self.assertIsInstance(seen["marks_ms"]["first_token"], int)
        self.assertEqual(self.engine.request_ids, [REQUEST_ID])


class WhereTheTimeWent(TracedEngine):
    def test_each_stage_is_timed_on_one_model_and_on_many(self):
        for name, settings in (("one model", ONE_MODEL), ("many models", MANY_MODELS)):
            with self.subTest(name):
                self.use_settings(settings)
                turn = f"turn-stages-{name.replace(' ', '-')}"
                self.ask(turn)
                seen = self.finished_trace(turn)
                marks, stages = seen["marks_ms"], seen["stages_ms"]
                for mark in ("started", "first_token", "last_token", "slot_released", "finished"):
                    self.assertIsInstance(marks[mark], int, mark)
                self.assertLessEqual(marks["started"], marks["first_token"])
                self.assertLessEqual(marks["first_token"], marks["last_token"])
                self.assertLessEqual(marks["finished"], marks["slot_released"])
                self.assertEqual((marks["first_audio"], marks["cancel"]), (UNAVAILABLE, UNAVAILABLE))
                self.assertEqual(stages["model_load"], LOAD_NS // 1_000_000)
                self.assertEqual(stages["prompt_eval"], PROMPT_NS // 1_000_000)
                self.assertEqual(stages["gpu_wait"], 0)
                self.assertEqual((stages["to_first_audio"], stages["stopping"]), (UNAVAILABLE, UNAVAILABLE))
                self.assertEqual(seen["slowest"], "model_load")
                self.assertEqual((seen["state"], seen["stopped"]), ("done", False))

    def test_timings_the_engine_does_not_report_are_unavailable_not_zero(self):
        self.engine.timings = {}
        self.ask("turn-no-timings")
        stages = self.finished_trace("turn-no-timings")["stages_ms"]
        self.assertEqual((stages["model_load"], stages["prompt_eval"]), (UNAVAILABLE, UNAVAILABLE))
        self.assertIsInstance(stages["writing"], int)

    def test_the_trace_holds_no_words_of_the_question_or_the_reply(self):
        self.enterContext(unittest.mock.patch.object(api_keys, "BRAIN_KEY", LONG_KEY))
        self.enterContext(unittest.mock.patch.object(self, "turn_headers", functools.partial(self.turn_headers, key=LONG_KEY)))
        self.assertEqual(self.ask("turn-no-words")[0], 200)
        written = json.dumps(self.finished_trace("turn-no-words"))
        for words in (QUESTION, REPLY, "home side", "match", LONG_KEY):
            self.assertNotIn(words, written)

    def test_the_first_sound_is_marked_by_the_client_once(self):
        self.ask("turn-sound")
        self.finished_trace("turn-sound")
        self.assertEqual(self.mark("turn-sound", "first_audio"), (200, {"marked": "first_audio"}))
        first = self.trace("turn-sound")[1]
        time.sleep(0.05)
        self.assertEqual(self.mark("turn-sound", "first_audio")[0], 409)
        self.assertEqual(self.trace("turn-sound")[1]["marks_ms"]["first_audio"], first["marks_ms"]["first_audio"])
        self.assertIsInstance(first["stages_ms"]["to_first_audio"], int)

    def test_the_voice_client_marks_its_turn_by_the_chat_id_in_the_body(self):
        self.ask("turn-voice")
        sent = {key: value for key, value in self.turn_headers("turn-voice").items() if key != "X-Arty-Chat-Id"}
        status, body = self.request("POST", "/v1/chat/turns/turn-voice/trace", {"mark": "first_audio", "chat_id": CHAT}, sent)
        self.assertEqual((status, json.loads(body)), (200, {"marked": "first_audio"}))
        self.assertIsInstance(self.trace("turn-voice")[1]["marks_ms"]["first_audio"], int)

    def test_a_client_cannot_mark_any_other_stage(self):
        self.ask("turn-marks")
        for mark in ("first_token", "cancel", "slot_released", "", 5, None, "first_audio " * 40):
            with self.subTest(mark=mark):
                self.assertEqual(self.mark("turn-marks", mark)[0], 400)
        self.assertEqual(self.mark("turn-unknown", "first_audio")[0], 404)


    def test_a_first_sound_before_any_words_is_refused_with_a_reason(self):
        self.engine.first_line_delay = LONG_TAIL_SECONDS
        waiting = self.ask_in_the_background("turn-early", "request-early-001")
        self.assertTrue(self.engine.asked.wait(WAIT_SECONDS))
        status, body = self.mark("turn-early", "first_audio")
        self.assertEqual(status, 400)
        self.assertIn("first token", body["error"]["message"])
        self.stop("turn-early")
        waiting["thread"].join(WAIT_SECONDS)


class TheRequestIdComesBackOnEveryChatAnswer(TracedEngine):
    def test_a_refused_chat_still_carries_the_request_id(self):
        with unittest.mock.patch.object(brain, "direct_chat_slots", threading.BoundedSemaphore(1)) as slots:
            slots.acquire()
            status, headers, _ = self.ask("turn-busy")
        self.assertEqual((status, headers.get(REQUEST_ID_HEADER)), (503, REQUEST_ID))

    def test_a_reused_turn_id_is_refused_with_the_request_id(self):
        self.ask("turn-reused")
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
        self.addCleanup(connection.close)
        body = {"messages": [{"role": "user", "content": "something else entirely"}], "stream": False}
        connection.request("POST", "/v1/chat/completions", body=json.dumps(body).encode(),
                           headers={**self.turn_headers("turn-reused"), "Content-Type": "application/json"})
        response = connection.getresponse()
        response.read()
        self.assertEqual((response.status, response.getheader(REQUEST_ID_HEADER)), (409, REQUEST_ID))

    def test_a_chat_job_answer_carries_the_header_too(self):
        for busy in (False, True):
            with self.subTest(busy=busy), unittest.mock.patch.object(brain, "MAX_RUNNING_CHAT_JOBS", 0 if busy else 4):
                connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
                self.addCleanup(connection.close)
                body = {"messages": [{"role": "user", "content": QUESTION}]}
                connection.request("POST", "/v1/chat/jobs", body=json.dumps(body).encode(),
                                   headers={**self.turn_headers(f"turn-job-{busy}"), "Content-Type": "application/json"})
                response = connection.getresponse()
                response.read()
                self.assertEqual((response.status, response.getheader(REQUEST_ID_HEADER)), (503 if busy else 202, REQUEST_ID))
        self.finished_trace("turn-job-False")


class OnlyTheOwnerReadsATrace(TracedEngine):
    def test_keys_that_are_not_the_owners_get_nothing(self):
        self.ask("turn-owner")
        revoked = brain.make_device_key("Old laptop", "127.0.0.1")
        brain.store.revoke_device(revoked["id"])
        for key in (revoked["api_key"], "someone-elses-key", devices.new_device_key()):
            with self.subTest(key=key[:12]):
                status, seen = self.trace("turn-owner", key=key)
                self.assertEqual(status, 401)
                self.assertNotIn("request_id", seen)
        self.assertEqual(self.trace("turn-owner", extra={brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK})[0], 403)

    def test_the_owners_linked_device_reads_it_and_a_guessed_turn_is_404(self):
        self.ask("turn-shared")
        desktop = brain.make_device_key("Desktop", "127.0.0.1")["api_key"]
        status, seen = self.trace("turn-shared", key=desktop)
        self.assertEqual((status, seen["request_id"]), (200, REQUEST_ID))
        self.assertEqual(self.trace("guessed-turn-0001")[0], 404)


class StopFreesTheSlot(TracedEngine):
    def test_a_second_request_starts_without_waiting_for_the_stopped_one(self):
        self.use_engine_slots(1)
        self.engine.tail_seconds = LONG_TAIL_SECONDS
        first = self.ask_in_the_background("turn-stopped", "request-stopped-01")
        self.assertTrue(self.engine.replied.acquire(timeout=WAIT_SECONDS))
        stopped_at = time.monotonic()
        self.assertEqual(self.stop("turn-stopped"), (200, {"stopped": True}))
        self.assertTrue(self.engine.hung_up.wait(NOTICED_SECONDS))
        status, _, body = self.ask("turn-after", "request-after-0001")
        self.assertEqual(status, 200)
        self.assertEqual(text_of(body), REPLY)
        self.assertLess(self.engine.started[1] - stopped_at, NOTICED_SECONDS)
        first["thread"].join(WAIT_SECONDS)
        seen = self.finished_trace("turn-stopped")
        marks = seen["marks_ms"]
        self.assertTrue(seen["stopped"])
        self.assertIsInstance(marks["cancel"], int)
        self.assertGreaterEqual(marks["slot_released"], marks["cancel"])
        self.assertIsInstance(seen["stages_ms"]["stopping"], int)
        self.assertLess(seen["stages_ms"]["stopping"], NOTICED_SECONDS * 1000)

    def test_a_stop_while_the_engine_is_still_reading_the_prompt_hangs_up_at_once(self):
        self.engine.first_line_delay = LONG_TAIL_SECONDS
        waiting = self.ask_in_the_background("turn-reading", "request-reading-01")
        self.assertTrue(self.engine.asked.wait(WAIT_SECONDS))
        time.sleep(0.2)
        stopped_at = time.monotonic()
        self.assertEqual(self.stop("turn-reading"), (200, {"stopped": True}))
        self.assertTrue(self.engine.hung_up.wait(NOTICED_SECONDS))
        self.assertLess(time.monotonic() - stopped_at, NOTICED_SECONDS)
        waiting["thread"].join(WAIT_SECONDS)
        stopping = self.finished_trace("turn-reading")["stages_ms"]["stopping"]
        self.assertLess(stopping, NOTICED_SECONDS * 1000)

    def test_stopping_one_client_leaves_the_other_streaming(self):
        self.engine.tail_seconds = SHORT_TAIL_SECONDS
        stopped = self.ask_in_the_background("turn-one", "request-one-00001")
        kept = self.ask_in_the_background("turn-two", "request-two-00001")
        for _ in range(2):
            self.assertTrue(self.engine.replied.acquire(timeout=WAIT_SECONDS))
        self.assertEqual(self.stop("turn-one"), (200, {"stopped": True}))
        for outcome in (stopped, kept):
            outcome["thread"].join(WAIT_SECONDS + LONG_TAIL_SECONDS)
        self.assertEqual(kept["status"], 200)
        self.assertEqual(text_of(kept["body"]), REPLY)
        chunks = chunks_of(kept["body"])
        self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")
        self.assertNotIn("stopped", chunks[-1].get("arty") or {})
        kept_trace, stopped_trace = self.finished_trace("turn-two"), self.finished_trace("turn-one")
        self.assertEqual((kept_trace["marks_ms"]["cancel"], kept_trace["stopped"]), (UNAVAILABLE, False))
        self.assertIsInstance(stopped_trace["marks_ms"]["cancel"], int)
        self.assertEqual(sorted(self.engine.request_ids), ["request-one-00001", "request-two-00001"])


if __name__ == "__main__":
    unittest.main()
