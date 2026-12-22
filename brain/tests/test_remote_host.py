import json
import socket
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_caller_origin import OWNER_REQUESTS, ROOM_KEY  # noqa: E402
from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import caller_origin  # noqa: E402
import devices  # noqa: E402
import remote_host  # noqa: E402
import room  # noqa: E402
import share_links  # noqa: E402

HOST = "arty.example.org"
VISITOR = "2606:4700:4700::1111"
OWN_LAN_ADDRESS = "192.0.2.13"
MARKS_OF_A_TUNNEL = ("Cf-Ray", "Cf-Connecting-Ip", "Cf-Visitor", "Cdn-Loop")
THIS_MACHINE = frozenset({"127.0.0.1"})
HOME_CLAIMS = ("127.0.0.1", "::1", "::ffff:127.0.0.1", "192.0.2.13", "169.254.1.1", "fd00::5", "0.0.0.0", "not an address", "")
TUNNEL_SHAPES = (
    {"Host": HOST},
    {"Host": f"{HOST}:443", "Cf-Ray": "0123456789abcdef-LHR"},
    {"Host": HOST.upper(), "Cf-Ray": "0123456789abcdef-LHR", "X-Forwarded-For": "127.0.0.1"},
    {"Host": f"{HOST}.", "Cf-Ray": "0123456789abcdef-LHR", "Cf-Connecting-Ip": "127.0.0.1"},
    {"Host": HOST, "Cf-Connecting-Ip": "::1", "X-Real-Ip": "127.0.0.1", "Forwarded": "for=127.0.0.1"},
)


class RemoteHosts(Server):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "remote-access.env"
        pointed = unittest.mock.patch.object(remote_host, "HOSTS_FILE", self.file)
        pointed.start()
        self.addCleanup(pointed.stop)

    def allow(self, hosts: str):
        self.file.write_text(f"{remote_host.HOSTS_SETTING}={hosts}\n")

    def status(self, path="/health", **headers):
        return self.request("GET", path, headers=headers, authorised=False)[0]

    def reach_the_lan_address(self, peer=OWN_LAN_ADDRESS):
        real = brain.Handler.setup

        def arrived(handler):
            real(handler)
            handler.client_address = (peer, 50000)
            handler.connection = unittest.mock.Mock(wraps=handler.connection, getsockname=lambda: (OWN_LAN_ADDRESS, 8081))

        patched = unittest.mock.patch.object(brain.Handler, "setup", arrived)
        patched.start()
        self.addCleanup(patched.stop)

    def room_status(self, headers: dict) -> int:
        with unittest.mock.patch.object(brain, "is_room_key", lambda supplied: supplied == f"Bearer {ROOM_KEY}"), \
                unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1", "192.0.2.13"})), \
                unittest.mock.patch.object(brain, "TRUSTED_PROXIES", THIS_MACHINE):
            return self.request("GET", "/v1/models", headers={"Authorization": f"Bearer {ROOM_KEY}", **headers},
                                authorised=False)[0]

    def test_a_tunnelled_request_is_never_on_the_room_list_as_this_machine(self):
        self.allow(HOST)
        self.assertEqual(self.room_status({}), 200)
        for headers in TUNNEL_SHAPES:
            self.assertEqual(self.room_status(headers), 401, headers)

    def test_a_tunnelled_request_can_not_claim_a_home_address(self):
        self.allow(HOST)
        for claimed in HOME_CLAIMS:
            self.assertEqual(self.room_status({"Host": HOST, "Cf-Connecting-Ip": claimed}), 401, claimed)

    def test_no_owner_route_opens_for_a_tunnelled_request_without_a_key(self):
        self.allow(HOST)
        for trusted in (frozenset(), THIS_MACHINE):
            with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", trusted):
                for headers in TUNNEL_SHAPES:
                    for method, path, body in OWNER_REQUESTS:
                        status, _ = self.request(method, path, body=body, headers=headers, authorised=False)
                        self.assertEqual(status, 401, (method, path, headers))

    def shown_address(self, headers: dict) -> str:
        with unittest.mock.patch.object(brain, "device_requests", devices.Requests()):
            _, body = self.request("POST", "/v1/device/start", body={"name": "made up"}, headers=headers, authorised=False)
            code = json.loads(body)["user_code"]
            return json.loads(self.request("GET", f"/v1/device/pending?code={code}")[1])["address"]

    def test_the_approve_sheet_shows_a_tunnelled_visitor_not_this_machine(self):
        self.allow(HOST)
        with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", THIS_MACHINE):
            self.assertEqual(self.shown_address({"Host": HOST, "Cf-Connecting-Ip": VISITOR}), VISITOR)
            for headers in TUNNEL_SHAPES:
                self.assertEqual(self.shown_address(headers), caller_origin.UNKNOWN_ORIGIN, headers)

    def test_a_tunnel_for_a_host_that_is_not_listed_is_turned_away(self):
        self.allow(f"other.example.org, {HOST}")
        for name in MARKS_OF_A_TUNNEL:
            self.assertEqual(self.status(Host="elsewhere.example.org", **{name: "x"}), 421, name)
            self.assertEqual(self.status(Host=f"{HOST}.elsewhere.example.org", **{name: "x"}), 421, name)
            self.assertEqual(self.status(Host=HOST, **{name: "x"}), 200, name)
            self.assertEqual(self.status(Host="other.example.org", **{name: "x"}), 200, name)

    def test_a_request_from_home_is_untouched_by_the_list(self):
        self.allow(HOST)
        self.assertEqual(self.status(Host="192.0.2.13:8081"), 200)
        self.assertEqual(self.status(Host="192.0.2.13:8443", **{"X-Forwarded-For": "192.0.2.20", "Via": "1.1 caddy"}), 200)
        self.assertEqual(self.shown_address({}), "127.0.0.1")

    def test_without_a_list_a_tunnel_set_up_by_hand_works_as_before(self):
        self.assertEqual(self.status(Host="elsewhere.example.org", **{"Cf-Ray": "x"}), 200)
        with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", THIS_MACHINE):
            self.assertEqual(self.shown_address({"Host": HOST, "Cf-Connecting-Ip": "203.0.113.9"}), "203.0.113.9")

    def test_another_machine_can_not_borrow_the_listed_host(self):
        self.allow(HOST)
        headers = {"Host": HOST, "Cf-Connecting-Ip": VISITOR}
        self.assertFalse(remote_host.is_through_remote_host("192.0.2.20", headers))
        self.assertTrue(remote_host.is_through_remote_host("127.0.0.1", headers))
        self.assertFalse(remote_host.is_from_an_unlisted_tunnel("192.0.2.20", {"Host": "elsewhere.example.org", "Cf-Ray": "x"}))

    def test_a_tunnel_to_this_machines_lan_address_is_held_to_the_list_too(self):
        self.allow(HOST)
        self.reach_the_lan_address()
        for name in MARKS_OF_A_TUNNEL:
            self.assertEqual(self.status(Host="elsewhere.example.org", **{name: "x"}), 421, name)
            self.assertEqual(self.status(Host=HOST, **{name: "x"}), 200, name)
        self.assertEqual(self.room_status({"Host": f"{OWN_LAN_ADDRESS}:8081"}), 200)
        for headers in TUNNEL_SHAPES:
            self.assertEqual(self.room_status(headers), 401, headers)
            self.assertEqual(self.shown_address(headers), caller_origin.UNKNOWN_ORIGIN, headers)

    def test_another_machine_at_home_is_not_taken_for_a_tunnel_on_this_one(self):
        self.allow(HOST)
        self.reach_the_lan_address(peer="192.0.2.20")
        self.assertEqual(self.status(Host="elsewhere.example.org", **{"Cf-Ray": "x"}), 200)
        self.assertEqual(self.shown_address({"Host": HOST}), "192.0.2.20")

    def test_a_proxy_that_is_not_trusted_can_not_make_up_visitors(self):
        self.allow(HOST)
        share_links.init()
        token = "x" * 43
        with unittest.mock.patch.object(share_links, "address_limit", share_links.ViewLimit(share_links.VIEWS_PER_ADDRESS)), \
                unittest.mock.patch.object(share_links, "link_limit", share_links.ViewLimit(1000)):
            answers = [self.status(f"/shared/{token}", Host=HOST, **{"Cf-Connecting-Ip": f"203.0.114.{last}"}) for last in range(1, 81)]
        self.assertEqual(answers.count(429), 80 - share_links.VIEWS_PER_ADDRESS)
        self.assertEqual(self.shown_address({"Host": HOST, "Cf-Connecting-Ip": VISITOR}), caller_origin.UNKNOWN_ORIGIN)

    def test_the_list_is_read_however_it_is_written(self):
        for written in (f" {HOST.upper()} ", f"{HOST}.", f",, {HOST} ,", f"other.example.org , {HOST}."):
            self.allow(written)
            self.assertEqual(self.status(Host=HOST, **{"Cf-Ray": "x"}), 200, written)
            self.assertEqual(self.status(Host="elsewhere.example.org", **{"Cf-Ray": "x"}), 421, written)
        self.assertEqual(remote_host.listed_hosts(f" {HOST.upper()}. ,, Other.example.org"), [HOST, "other.example.org"])

    def test_a_refused_tunnel_gets_no_second_request_on_the_same_connection(self):
        self.allow(HOST)
        asked = "GET /health HTTP/1.1\r\nHost: elsewhere.example.org\r\nCf-Ray: x\r\n\r\nGET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"

        def refuse_without_closing(handler, status, message=None):
            handler.send_json(status, {"error": {"message": message}})

        with unittest.mock.patch.object(brain.Handler, "protocol_version", "HTTP/1.1"), \
                unittest.mock.patch.object(brain.Handler, "send_error", refuse_without_closing), \
                socket.create_connection(self.server.server_address, timeout=10) as connection:
            connection.sendall(asked.encode())
            answers = b"".join(iter(lambda: connection.recv(65536), b""))
        self.assertEqual((answers.count(b"HTTP/1.1 "), answers.count(b" 421 ")), (1, 1), answers)


if __name__ == "__main__":
    unittest.main()
