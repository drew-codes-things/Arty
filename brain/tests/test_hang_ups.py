import http.client
import select
import socket
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402

DROPPED_CONNECTIONS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
NOT_HANG_UPS = (KeyError("broken"), TimeoutError("the model took too long"), ConnectionRefusedError("model server down"))
ROUTES = (("GET", "/v1/tasks", "dispatch_get"), ("POST", "/v1/tasks", "dispatch_post"),
          ("DELETE", "/v1/tasks/1", "dispatch_delete"))
ANSWER_SECONDS = 20
PIECE_BYTES = 65536
PIECE_SECONDS = 0.01


class AppsThatHangUp(Server):
    def ask_while_the_app_drops(self, method, path, dispatcher, error):
        with unittest.mock.patch.object(brain.Handler, dispatcher, side_effect=error), \
                unittest.mock.patch.object(brain.Handler, "send_json") as sent, \
                self.assertLogs("brain", "INFO") as logged:
            try:
                self.request(method, path, body={} if method == "POST" else None)
            except http.client.HTTPException:
                pass
        return sent, logged.output

    def test_every_dropped_connection_is_logged_as_a_hang_up_not_a_failure(self):
        for method, path, dispatcher in ROUTES:
            for error in DROPPED_CONNECTIONS:
                with self.subTest(method=method, error=error.__name__):
                    sent, logged = self.ask_while_the_app_drops(method, path, dispatcher, error)
                    self.assertTrue(any("hung up before the answer" in line for line in logged), logged)
                    self.assertFalse(any("request failed" in line for line in logged), logged)
                    sent.assert_not_called()

    def test_an_error_that_is_not_a_hang_up_still_answers_500(self):
        for method, path, dispatcher in ROUTES:
            for error in NOT_HANG_UPS:
                with self.subTest(method=method, error=type(error).__name__):
                    sent, logged = self.ask_while_the_app_drops(method, path, dispatcher, error)
                    sent.assert_called_once_with(500, {"error": {"message": brain.GENERIC_ERROR}})
                    self.assertTrue(any("request failed" in line for line in logged), logged)


class ABodyThatIsRefusedUnread(Server):
    def answered_before_the_body(self, size, sent):
        asked = f"POST /v1/device/start HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: {size}\r\n\r\n"
        with socket.create_connection(self.server.server_address, timeout=ANSWER_SECONDS) as connection:
            connection.sendall(asked.encode())
            select.select([connection], [], [], ANSWER_SECONDS)
            for _ in range(0, sent, PIECE_BYTES):
                connection.sendall(b"x" * PIECE_BYTES)
                time.sleep(PIECE_SECONDS)
            return connection.recv(PIECE_BYTES).split(b"\r\n")[0]

    def test_an_app_that_is_still_sending_gets_the_413_and_no_broken_pipe(self):
        size = 16 * PIECE_BYTES
        self.assertIn(b" 413 ", self.answered_before_the_body(size, size))

    def test_an_app_that_sends_nothing_gets_the_413_at_once(self):
        self.assertIn(b" 413 ", self.answered_before_the_body(16 * PIECE_BYTES, 0))

    def test_what_is_read_and_thrown_away_is_bounded(self):
        with unittest.mock.patch.object(brain, "MOST_DRAINED_BYTES", PIECE_BYTES), self.assertRaises(DROPPED_CONNECTIONS):
            self.answered_before_the_body(64 * PIECE_BYTES, 64 * PIECE_BYTES)

    def refused(self):
        connection = socket.create_connection(self.server.server_address, timeout=ANSWER_SECONDS)
        self.addCleanup(connection.close)
        connection.sendall(f"POST /v1/device/start HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {64 * PIECE_BYTES}\r\n\r\n".encode())
        self.assertIn(b" 413 ", connection.recv(PIECE_BYTES))
        return connection

    def seconds_until_closed(self, connection, sends=b""):
        started = time.monotonic()
        while time.monotonic() - started < ANSWER_SECONDS:
            try:
                if select.select([connection], [], [], PIECE_SECONDS)[0] and not connection.recv(PIECE_BYTES):
                    break
                connection.sendall(sends)
            except DROPPED_CONNECTIONS:
                break
        return time.monotonic() - started

    def test_an_app_that_sends_little_by_little_is_cut_off_at_the_deadline(self):
        with unittest.mock.patch.multiple(brain, DRAIN_SECONDS=0.5, DRAIN_IDLE_SECONDS=ANSWER_SECONDS):
            self.assertLess(self.seconds_until_closed(self.refused(), b"x"), 5)

    def test_an_app_that_stops_sending_is_cut_off_at_the_idle_limit(self):
        with unittest.mock.patch.multiple(brain, DRAIN_SECONDS=ANSWER_SECONDS, DRAIN_IDLE_SECONDS=0.3):
            self.assertLess(self.seconds_until_closed(self.refused()), 5)

    def test_only_so_many_may_finish_sending_at_once(self):
        with unittest.mock.patch.multiple(brain, DRAIN_SECONDS=ANSWER_SECONDS, DRAIN_IDLE_SECONDS=2), \
                unittest.mock.patch.object(brain.Handler, "drain_places", threading.BoundedSemaphore(1)):
            first = self.refused()
            self.assertLess(self.seconds_until_closed(self.refused()), 1)
            self.assertGreater(self.seconds_until_closed(first), 1)
            self.assertGreater(self.seconds_until_closed(self.refused()), 1)


if __name__ == "__main__":
    unittest.main()
