import http.client
import json
import socket
import unittest

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_owner_route_walk import MAIN_KEY_ONLY_ROUTES  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402

WITH_A_BODY = ("POST", "PUT")
ALSO_WITH_A_BODY = (("PUT", "/v1/plugins/1"), ("POST", "/v1/persona/1"), ("PUT", "/v1/settings/1"), ("PUT", "/v1/settings/home"), ("POST", "/v1/settings/connections/test"),
                    ("PUT", "/v1/online-models"), ("PUT", "/v1/online-models/1/trust"), ("DELETE", "/v1/online-models/1"),
                    ("POST", "/v1/fail-cases/1/check"), ("POST", "/v1/groups/1"))
REFUSED_ROUTES = (*((method, path) for method, path in MAIN_KEY_ONLY_ROUTES if method in WITH_A_BODY), *ALSO_WITH_A_BODY)
OPEN_TO_DEVICES = (("PUT", "/v1/wake-words"), ("POST", "/v1/device/in-use"), ("POST", "/v1/chat/jobs"), ("POST", "/v1/models/other"))
SOON_SECONDS = 5
LARGEST_BODY_TAKEN_FIRST = 65_536
STILL_WAITING_SECONDS = 0.3


class BeforeTheBody(Server):
    def setUp(self):
        super().setUp()
        self.device_key = brain.make_device_key("Spare phone", "203.0.113.9")["api_key"]

    def announce(self, method, path, key, length=brain.MAX_BODY_BYTES, seconds=SOON_SECONDS):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=seconds)
        self.addCleanup(connection.close)
        connection.putrequest(method, path)
        connection.putheader("Authorization", f"Bearer {key}")
        connection.putheader("Content-Length", str(length))
        connection.endheaders()
        return connection

    def test_a_device_key_is_refused_before_its_large_body_arrives(self):
        for method, path in REFUSED_ROUTES:
            with self.subTest(method=method, path=path):
                answer = self.announce(method, path, self.device_key, seconds=1).getresponse()
                self.assertEqual(answer.status, 403)
                self.assertIn("key", json.loads(answer.read())["error"]["message"])

    def test_a_small_body_is_taken_first_so_that_the_answer_arrives(self):
        connection = self.announce("PUT", "/v1/plugins", self.device_key, length=2)
        connection.sock.settimeout(STILL_WAITING_SECONDS)
        with self.assertRaises(socket.timeout):
            connection.sock.recv(1)
        connection.sock.settimeout(SOON_SECONDS)
        connection.send(b"{}")
        self.assertEqual(connection.getresponse().status, 403)

    def test_the_largest_body_that_is_taken_first_is_64_kilobytes(self):
        self.assertEqual(self.announce("PUT", "/v1/plugins", self.device_key, length=LARGEST_BODY_TAKEN_FIRST + 1).getresponse().status, 403)
        connection = self.announce("PUT", "/v1/plugins", self.device_key, length=LARGEST_BODY_TAKEN_FIRST)
        connection.sock.settimeout(STILL_WAITING_SECONDS)
        with self.assertRaises(socket.timeout):
            connection.sock.recv(1)

    def test_what_a_key_may_send_is_waited_for(self):
        for key, routes in ((KEY, REFUSED_ROUTES[:3]), (self.device_key, OPEN_TO_DEVICES)):
            for method, path in routes:
                with self.subTest(path=path):
                    connection = self.announce(method, path, key)
                    connection.sock.settimeout(STILL_WAITING_SECONDS)
                    with self.assertRaises(socket.timeout):
                        connection.sock.recv(1)


if __name__ == "__main__":
    unittest.main()
