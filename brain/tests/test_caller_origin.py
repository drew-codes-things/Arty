import inspect
import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import brain  # noqa: E402
import caller_origin  # noqa: E402
import room  # noqa: E402

LOOPBACK_PROXY_HEADERS = (
    {"X-Forwarded-For": "127.0.0.1"},
    {"X-Forwarded-For": "203.0.113.9, 127.0.0.1", "X-Forwarded-Host": "localhost", "X-Forwarded-Proto": "https"},
    {"Forwarded": "for=127.0.0.1;host=localhost;proto=https"},
    {"X-Real-Ip": "127.0.0.1"},
    {"Cf-Connecting-Ip": "127.0.0.1", "Cf-Ray": "0123456789abcdef-LHR"},
    {"True-Client-Ip": "::1"},
    {"Via": "1.1 caddy"},
    {"Host": "localhost"},
    {"Host": "127.0.0.1:8081", "X-Forwarded-For": "::1"},
)
OWNER_REQUESTS = (
    ("GET", "/v1/tasks", None),
    ("GET", "/v1/devices", None),
    ("POST", "/v1/devices", {"name": "made up"}),
    ("POST", "/v1/device/approve", {"user_code": "ABCD-EFGH", "approve": True}),
    ("POST", "/v1/rules", {}),
    ("POST", "/v1/phone-link/offers", {}),
    ("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]}),
)
ROOM_KEY = "made-up-room-key-0123456789"


class Origin(unittest.TestCase):
    def test_a_loopback_peer_with_forwarding_headers_is_of_unknown_origin(self):
        for headers in LOOPBACK_PROXY_HEADERS:
            if "Host" in headers and len(headers) == 1:
                continue
            for peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "127.0.0.2"):
                self.assertEqual(caller_origin.caller_address(peer, headers, frozenset()), caller_origin.UNKNOWN_ORIGIN,
                                 (peer, headers))

    def test_a_plain_loopback_request_keeps_its_address(self):
        self.assertEqual(caller_origin.caller_address("127.0.0.1", {"Host": "localhost"}, frozenset()), "127.0.0.1")

    def test_forwarding_headers_from_another_machine_change_nothing(self):
        for headers in LOOPBACK_PROXY_HEADERS:
            self.assertEqual(caller_origin.caller_address("198.51.100.7", headers, frozenset()), "198.51.100.7")

    def test_only_a_trusted_proxy_passes_on_an_address_and_only_a_real_one(self):
        trusted = frozenset({"127.0.0.1"})
        self.assertEqual(caller_origin.caller_address("::ffff:127.0.0.1", {"Cf-Connecting-Ip": "203.0.113.9"}, trusted),
                         "203.0.113.9")
        self.assertEqual(caller_origin.caller_address("127.0.0.1", {"Cf-Connecting-Ip": "not an address"}, trusted),
                         caller_origin.UNKNOWN_ORIGIN)
        self.assertEqual(caller_origin.caller_address("127.0.0.1", {"X-Forwarded-For": "203.0.113.9"}, trusted), "127.0.0.1")
        self.assertEqual(caller_origin.caller_address("10.0.0.5", {"Cf-Connecting-Ip": "203.0.113.9"}, trusted), "10.0.0.5")

    def test_owner_checks_take_only_a_credential(self):
        expected = {api_keys.is_main_key: ["supplied"], api_keys.is_device_key: ["supplied"],
                    api_keys.is_room_key: ["supplied"], api_keys.remote_caller: ["supplied"],
                    brain.turn_owner: ["authorization"]}
        for check, parameters in expected.items():
            self.assertEqual(list(inspect.signature(check).parameters), parameters, check.__name__)


class LoopbackIsNotTheOwner(Server):
    def test_a_loopback_request_through_a_proxy_without_a_key_is_refused(self):
        for headers in LOOPBACK_PROXY_HEADERS:
            for method, path, body in OWNER_REQUESTS:
                status, _ = self.request(method, path, body=body, headers=headers, authorised=False)
                self.assertEqual(status, 401, (method, path, headers))

    def test_spoofed_forwarding_headers_with_a_wrong_key_are_refused(self):
        headers = {"Authorization": "Bearer wrong", "X-Forwarded-For": "127.0.0.1", "X-Real-Ip": "127.0.0.1",
                   "Forwarded": "for=127.0.0.1", "Host": "localhost"}
        for method, path, body in OWNER_REQUESTS:
            status, _ = self.request(method, path, body=body, headers=headers, authorised=False)
            self.assertEqual(status, 401, (method, path))

    def test_the_approve_sheet_does_not_show_a_proxied_request_as_local(self):
        status, body = self.request("POST", "/v1/device/start", body={"name": "made up"},
                                    headers={"X-Forwarded-For": "203.0.113.9"}, authorised=False)
        self.assertEqual(status, 200)
        code = json.loads(body)["user_code"]
        status, body = self.request("GET", f"/v1/device/pending?code={code}")
        self.assertEqual((status, json.loads(body)["address"]), (200, caller_origin.UNKNOWN_ORIGIN))

    def test_a_proxied_loopback_request_is_not_on_the_room_list(self):
        room_header = {"Authorization": f"Bearer {ROOM_KEY}"}
        with unittest.mock.patch.object(brain, "is_room_key", lambda supplied: supplied == f"Bearer {ROOM_KEY}"), \
                unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})):
            plain, _ = self.request("GET", "/v1/models", headers=room_header, authorised=False)
            for headers in LOOPBACK_PROXY_HEADERS:
                if "Host" in headers and len(headers) == 1:
                    continue
                status, _ = self.request("GET", "/v1/models", headers={**room_header, **headers}, authorised=False)
                self.assertEqual(status, 401, headers)
        self.assertEqual(plain, 200)


if __name__ == "__main__":
    unittest.main()
