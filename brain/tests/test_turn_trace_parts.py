import http.server
import json
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import connections  # noqa: E402
import engine_guard  # noqa: E402
import main_calls  # noqa: E402
import turn_records  # noqa: E402
import turn_trace  # noqa: E402

BUSY = "model error: every loaded model is busy"
REQUEST_ID = "trace-parts-0001"
DONE_LINE = {"message": {"role": "assistant", "content": "ok"}, "done": True, "done_reason": "stop"}


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RequestIds(unittest.TestCase):
    def test_a_well_formed_id_is_kept(self):
        for sent in ("abcdefgh", "A1_b2-C3" * 8, "0123456789abcdef0123456789abcdef"):
            self.assertEqual(turn_trace.accepted_request_id(sent), sent)

    def test_anything_else_gets_a_fresh_id(self):
        for sent in (None, "", "short", "x" * 65, "has space1", "slash/in/it", "new\nline-0001", 12345678, ["abcdefgh"]):
            with self.subTest(sent=sent):
                made = turn_trace.accepted_request_id(sent)
                self.assertRegex(made, r"^[0-9a-f]{32}$")
                self.assertNotEqual(made, sent)


class TheTraceView(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.trace = turn_trace.TurnTrace(REQUEST_ID, clock=self.clock)

    def test_a_trace_with_nothing_measured_says_unavailable_everywhere(self):
        view = self.trace.view()
        self.assertEqual(set(view["marks_ms"].values()), {turn_trace.UNAVAILABLE})
        self.assertEqual(set(view["stages_ms"].values()), {turn_trace.UNAVAILABLE})
        self.assertEqual(view["slowest"], turn_trace.UNAVAILABLE)

    def test_stages_come_from_the_marks_and_the_engine_report(self):
        self.clock.advance(0.2)
        self.trace.mark(turn_trace.STARTED)
        self.trace.engine_answered({"load_duration": 3_000_000_000, "prompt_eval_duration": 500_000_000})
        self.clock.advance(0.5)
        self.trace.token_heard()
        self.clock.advance(1.0)
        self.trace.token_heard()
        stages = self.trace.view()["stages_ms"]
        self.assertEqual((stages["queue"], stages["gpu_wait"], stages["model_load"], stages["prompt_eval"], stages["writing"]),
                         (200, 0, 3000, 500, 1000))
        self.assertEqual(self.trace.view()["slowest"], "model_load")

    def test_first_marks_stay_and_the_last_token_moves(self):
        self.trace.token_heard()
        self.trace.mark(turn_trace.FIRST_AUDIO)
        self.clock.advance(2)
        self.trace.token_heard()
        self.trace.mark(turn_trace.FIRST_AUDIO)
        marks = self.trace.view()["marks_ms"]
        self.assertEqual((marks["first_token"], marks["last_token"], marks["first_audio"]), (0, 2000, 0))

    def test_bad_engine_numbers_are_left_out(self):
        self.trace.engine_answered({"load_duration": -1, "prompt_eval_duration": "fast", "eval_duration": True})
        self.trace.engine_answered(None)
        stages = self.trace.view()
        self.assertEqual((stages["stages_ms"]["model_load"], stages["stages_ms"]["prompt_eval"]),
                         (turn_trace.UNAVAILABLE, turn_trace.UNAVAILABLE))
        self.assertEqual(stages["engine_calls"], 2)

    def test_a_cancel_then_release_times_the_stop(self):
        self.trace.cancel()
        self.clock.advance(0.3)
        self.trace.mark(turn_trace.SLOT_RELEASED)
        self.assertEqual(self.trace.view()["stages_ms"]["stopping"], 300)
        self.assertTrue(self.trace.is_cancelled())


class ClientMarks(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.trace = turn_trace.TurnTrace(REQUEST_ID, clock=self.clock)

    def test_a_first_sound_before_the_first_token_is_refused_and_the_real_one_kept(self):
        self.clock.advance(0.5)
        self.assertEqual(self.trace.client_mark(turn_trace.FIRST_AUDIO), turn_trace.SOUND_BEFORE_WORDS)
        self.clock.advance(1.0)
        self.trace.token_heard()
        self.clock.advance(0.4)
        self.assertIsNone(self.trace.client_mark(turn_trace.FIRST_AUDIO))
        view = self.trace.view()
        self.assertEqual((view["marks_ms"]["first_audio"], view["stages_ms"]["to_first_audio"]), (1900, 400))

    def test_a_repeated_first_sound_is_refused(self):
        self.trace.token_heard()
        self.assertIsNone(self.trace.client_mark(turn_trace.FIRST_AUDIO))
        self.clock.advance(1)
        self.assertEqual(self.trace.client_mark(turn_trace.FIRST_AUDIO), turn_trace.ALREADY_MARKED)
        self.assertEqual(self.trace.view()["marks_ms"]["first_audio"], 0)

    def test_a_first_sound_long_after_the_turn_finished_is_refused(self):
        self.trace.token_heard()
        self.trace.mark(turn_trace.FINISHED)
        self.clock.advance(turn_trace.LATE_MARK_SECONDS + 1)
        self.assertEqual(self.trace.client_mark(turn_trace.FIRST_AUDIO), turn_trace.TOO_LATE)
        self.assertEqual(self.trace.view()["marks_ms"]["first_audio"], turn_trace.UNAVAILABLE)

    def test_a_first_sound_soon_after_the_turn_finished_is_kept(self):
        self.trace.token_heard()
        self.trace.mark(turn_trace.FINISHED)
        self.clock.advance(turn_trace.LATE_MARK_SECONDS - 1)
        self.assertIsNone(self.trace.client_mark(turn_trace.FIRST_AUDIO))

    def test_only_known_client_marks_are_taken(self):
        self.trace.token_heard()
        for mark in (turn_trace.FIRST_TOKEN, turn_trace.CANCEL, "", None, 5):
            with self.subTest(mark=mark):
                self.assertEqual(self.trace.client_mark(mark), turn_trace.UNKNOWN_MARK)


class TheCardWait(unittest.TestCase):
    def test_time_spent_waiting_for_a_busy_engine_is_the_gpu_wait(self):
        clock = Clock()
        answers = [RuntimeError(BUSY), RuntimeError(BUSY), {"done": True}]

        def send(body):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        trace = turn_trace.TurnTrace(REQUEST_ID, clock=clock)
        with unittest.mock.patch.object(main_calls, "clock", clock), \
                unittest.mock.patch.object(main_calls, "pause", side_effect=clock.advance), turn_trace.tracing(trace):
            main_calls.sent_when_the_card_is_free({"model": "m"}, send, lambda: True)
        self.assertEqual(trace.view()["stages_ms"]["gpu_wait"], 2 * main_calls.BUSY_PAUSE_SECONDS * 1000)


class HeardHeaders(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append(self.headers.get(turn_trace.REQUEST_ID_HEADER))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        self.wfile.write(json.dumps(DONE_LINE).encode() + b"\n")


class TheEngineHearsTheRequestId(unittest.TestCase):
    def setUp(self):
        self.engine = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HeardHeaders)
        self.engine.seen = []
        threading.Thread(target=self.engine.serve_forever, daemon=True).start()
        self.addCleanup(self.engine.server_close)
        self.addCleanup(self.engine.shutdown)
        self.url = f"http://127.0.0.1:{self.engine.server_address[1]}"
        for patch in (unittest.mock.patch.object(engine_guard, "ARTY_ENGINE_URL", self.url),
                      unittest.mock.patch.object(connections, "ARTY_ENGINE_URL", self.url),
                      unittest.mock.patch.object(engine_guard, "outside_work", engine_guard.OutsideWork())):
            patch.start()
            self.addCleanup(patch.stop)

    def calls(self):
        body = {"model": "m", "messages": []}
        connections.engine_or_plain_json(f"{self.url}/api/chat", body)
        connections.engine_stream(body, lambda piece: None)
        engine_guard.guarded_call(f"{self.url}/api/chat", body, engine_guard.Guard(float("inf")))

    def test_every_kind_of_engine_call_in_a_turn_sends_it(self):
        trace = turn_trace.TurnTrace(REQUEST_ID)
        with turn_trace.tracing(trace):
            self.calls()
        self.assertEqual(self.engine.seen, [REQUEST_ID] * 3)
        self.assertEqual(trace.view()["engine_calls"], 3)

    def test_a_call_outside_a_turn_sends_none(self):
        self.calls()
        self.assertEqual(self.engine.seen, [None] * 3)

    def test_a_stopped_turn_ends_its_stream_at_the_next_line(self):
        trace = turn_trace.TurnTrace(REQUEST_ID)
        trace.cancel()
        with turn_trace.tracing(trace), self.assertRaises(turn_trace.StoppedByTheUser):
            connections.engine_stream({"model": "m", "messages": []}, lambda piece: None)


class PrunedWithTheTurn(unittest.TestCase):
    def test_the_trace_lives_and_goes_with_its_turn_record(self):
        clock = Clock()
        records = turn_records.TurnRecords(clock=clock)
        record, _ = records.claim("turn-key", request_id=REQUEST_ID)
        self.assertEqual(records.get("turn-key").trace.request_id, REQUEST_ID)
        records.finish(record, "", [], [], "stop", {}, {}, "", 0)
        clock.advance(turn_records.KEEP_SECONDS + 1)
        self.assertIsNone(records.get("turn-key"))

    def test_a_stop_cancels_the_trace_only_while_the_turn_can_still_stop(self):
        records = turn_records.TurnRecords()
        record, _ = records.claim("turn-key")
        records.pass_the_last_stop("turn-key")
        records.stop("turn-key")
        self.assertFalse(record.trace.is_cancelled())
        other, _ = records.claim("other-key")
        records.stop("other-key")
        self.assertTrue(other.trace.is_cancelled())
        self.assertIsInstance(other.trace.view()["marks_ms"]["cancel"], int)


if __name__ == "__main__":
    unittest.main()
