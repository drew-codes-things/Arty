import http.client
import json
import socket
import unittest
import unittest.mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_owner_route_walk import MAIN_KEY_ONLY_ROUTES  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

import artybox_memory  # noqa: E402
import brain  # noqa: E402
import pc_jobs  # noqa: E402
import pc_watch  # noqa: E402
import remote_sessions  # noqa: E402

WITH_A_BODY = ("POST", "PUT")
ALSO_WITH_A_BODY = (("PUT", "/v1/plugins/1"), ("POST", "/v1/persona/1"), ("PUT", "/v1/settings/1"), ("PUT", "/v1/settings/home"), ("POST", "/v1/settings/connections/test"),
                    ("PUT", "/v1/online-models"), ("PUT", "/v1/online-models/1/trust"), ("DELETE", "/v1/online-models/1"),
                    ("POST", "/v1/fail-cases/1/check"), ("POST", "/v1/groups/1"))
REFUSED_ROUTES = (*((method, path) for method, path in MAIN_KEY_ONLY_ROUTES if method in WITH_A_BODY), *ALSO_WITH_A_BODY)
OPEN_TO_DEVICES = (("PUT", "/v1/wake-words"), ("PUT", "/v1/speaking-voice"), ("POST", "/v1/device/in-use"), ("POST", "/v1/chat/jobs"), ("POST", "/v1/models/other"))
SOON_SECONDS = 5
LARGEST_BODY_TAKEN_FIRST = 65_536
STRANGER_VIA = {"X-Arty-Via": "someone-else"}
LARGER_THAN_ANY_NEEDS = 16 * 1024 * 1024
SMALL_ROUTES = ("/v1/remote/sessions", "/v1/pc-jobs", "/v1/artybox/memory/facts/1", "/v1/artybox/memory/undo", "/v1/own-pc/input")
STILL_WAITING_SECONDS = 0.3


class BeforeTheBody(Server):
    def setUp(self):
        super().setUp()
        self.device_key = brain.make_device_key("Spare phone", "203.0.113.9")["api_key"]
        self.enterContext(unittest.mock.patch.object(brain, "remote", remote_sessions.Sessions()))

    def announce(self, method, path, key, length=brain.MAX_BODY_BYTES, seconds=SOON_SECONDS, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=seconds)
        self.addCleanup(connection.close)
        connection.putrequest(method, path)
        connection.putheader("Authorization", f"Bearer {key}")
        connection.putheader("Content-Length", str(length))
        for name, value in (headers or {}).items():
            connection.putheader(name, value)
        connection.endheaders()
        return connection

    def test_a_device_key_is_refused_before_its_large_body_arrives(self):
        for method, path in REFUSED_ROUTES:
            with self.subTest(method=method, path=path):
                answer = self.announce(method, path, self.device_key, seconds=1).getresponse()
                self.assertEqual(answer.status, 403)
                self.assertIn("key", json.loads(answer.read())["error"]["message"])

    def refused_at_once(self, method, path, key, **named):
        answer = self.announce(method, path, key, seconds=1, **named).getresponse()
        return answer.status, json.loads(answer.read())["error"]["message"]

    def test_a_key_without_remote_control_is_refused_before_its_large_body_arrives(self):
        session = brain.remote.create(remote_sessions.Caller("laptop", "Laptop", False), {"name": "Laptop"})["id"]
        for action in ("messages", "answers", "interrupt", "events", "title"):
            with self.subTest(action=action):
                self.assertEqual(self.refused_at_once("POST", f"/v1/remote/sessions/{session}/{action}", self.device_key)[0], 403)
        for path in ("/v1/pc-jobs", "/v1/pc-jobs/1/finish"):
            with self.subTest(path=path):
                self.assertEqual(self.refused_at_once("POST", path, self.device_key), (403, pc_jobs.MAY_NOT_CONTROL))

    def test_arty_s_own_pc_refuses_a_device_without_remote_control_before_its_large_body_arrives(self):
        for action in ("tickets", "sessions", "take", "input", "release", "leave", "hand-back"):
            with self.subTest(action=action):
                self.assertEqual(self.refused_at_once("POST", f"/v1/own-pc/{action}", self.device_key), (403, pc_watch.MAY_NOT))

    def test_the_memory_panel_refuses_who_is_not_the_owner_before_a_large_body_arrives(self):
        for method, path in (("PATCH", "/v1/artybox/memory/facts/1"), ("POST", "/v1/artybox/memory/undo")):
            with self.subTest(method=method):
                refused = self.refused_at_once(method, path, KEY, headers=STRANGER_VIA, length=LARGEST_BODY_TAKEN_FIRST + 1)
                self.assertEqual(refused, (403, artybox_memory.OWNER_ONLY))

    def test_no_key_may_send_more_than_these_routes_need(self):
        for path in SMALL_ROUTES:
            for method in ("POST", "PUT", "PATCH"):
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.refused_at_once(method, path, KEY, length=LARGER_THAN_ANY_NEEDS)[0], 413)

    def test_the_most_events_a_computer_may_share_still_fit(self):
        session = brain.remote.create(brain.MAIN_CALLER, {})["id"]
        event = {"type": "assistant", **dict.fromkeys(remote_sessions.TEXT_FIELDS, "\u4e16" * remote_sessions.MAX_TEXT_CHARS)}
        body = json.dumps({"events": [event] * remote_sessions.MAX_EVENTS_PER_POST}).encode()
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=SOON_SECONDS)
        self.addCleanup(connection.close)
        connection.request("POST", f"/v1/remote/sessions/{session}/events", body, {"Authorization": f"Bearer {KEY}"})
        self.assertEqual(connection.getresponse().status, 200)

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
