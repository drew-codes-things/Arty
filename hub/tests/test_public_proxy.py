import http.server
import ipaddress
import json
import select
import socket
import socketserver
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

HUB_FOLDER = Path(__file__).resolve().parents[1]
REPO = HUB_FOLDER.parent
sys.path.insert(0, str(HUB_FOLDER))

import public_proxy  # noqa: E402
import tool_hub  # noqa: E402

SITE_ADDRESS = "127.0.0.1"
NAMES = {"site.test": [SITE_ADDRESS], "home.test": ["192.168.7.10"], "mixed.test": [SITE_ADDRESS, "10.0.0.5"],
         "drive.example.org": [SITE_ADDRESS]}
OWN_APPS = {"drive": "https://drive.example.org"}
READ_SECONDS = 10
SHORT_HEAD_SECONDS = 0.5
FEW_CONNECTIONS = 2
SETTLE_SECONDS = 0.3
TRICKLE_GAP_SECONDS = 0.1
TRICKLE_SECONDS = 3
CLOSED_WITHIN_SECONDS = 2
CLOSED_PORT = 9


class Site(http.server.BaseHTTPRequestHandler):
    redirects = {"/to-home": "http://home.test:{port}/page", "/to-own-app": "http://drive.example.org:{port}/page",
                 "/to-literal": "http://192.168.7.10/page", "/to-site": "/page"}

    def do_GET(self):
        if self.path in self.redirects:
            self.send_response(302)
            self.send_header("Location", self.redirects[self.path].format(port=self.server.server_address[1]))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = f"hello from {self.headers.get('Host')} via {self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        while data := self.request.recv(4096):
            self.request.sendall(data)


def fake_resolver(asked: list):
    def resolve(host, port, *rest, **named):
        asked.append(host)
        if host not in NAMES:
            raise socket.gaierror(socket.EAI_NONAME, "unknown name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in NAMES[host]]
    return resolve


def site_counts_as_public(address: str) -> bool:
    return address == SITE_ADDRESS or public_proxy.is_public_address(address)


class PublicProxy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.port = cls.site.server_address[1]
        cls.folder = tempfile.TemporaryDirectory()
        own_apps = Path(cls.folder.name) / "own-apps.json"
        own_apps.write_text(json.dumps(OWN_APPS))
        cls.asked = []
        cls.site_port_open = unittest.mock.patch.object(public_proxy, "FORWARD_PORTS", frozenset({80, 443, cls.port}))
        cls.site_port_open.start()
        cls.proxy = public_proxy.started(public_proxy.Destinations(own_apps, fake_resolver(cls.asked), site_counts_as_public))

    @classmethod
    def tearDownClass(cls):
        cls.site_port_open.stop()
        cls.proxy.shutdown()
        cls.proxy.server_close()
        cls.site.shutdown()
        cls.site.server_close()
        cls.folder.cleanup()

    def setUp(self):
        self.asked.clear()

    def read(self, url: str) -> tuple[int, str]:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": self.proxy.url}))
        try:
            with opener.open(url, timeout=READ_SECONDS) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read().decode()

    def tunnel(self, authority: str) -> tuple[bytes, socket.socket]:
        connection = socket.create_connection(("127.0.0.1", self.proxy.server_address[1]), READ_SECONDS)
        connection.sendall(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
        answer = b""
        while b"\r\n\r\n" not in answer and (piece := connection.recv(4096)):
            answer += piece
        return answer, connection

    def test_a_public_page_is_read_through_the_address_that_was_checked(self):
        status, body = self.read(f"http://site.test:{self.port}/page")
        self.assertEqual((status, body), (200, f"hello from site.test:{self.port} via /page"))
        self.assertEqual(self.asked, ["site.test"])

    def test_the_next_checked_address_is_used_when_the_first_does_not_answer(self):
        silent = "127.0.0.9"
        proxy = public_proxy.started(public_proxy.Destinations(None, lambda host, port, **named: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in (silent, SITE_ADDRESS)], lambda address: True))
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy.url}))
        with opener.open(f"http://site.test:{self.port}/page", timeout=READ_SECONDS) as response:
            self.assertEqual(response.status, 200)

    def test_a_redirect_within_public_sites_is_followed(self):
        self.assertEqual(self.read(f"http://site.test:{self.port}/to-site")[0], 200)

    def test_a_name_that_resolves_to_the_home_network_is_refused(self):
        for url in (f"http://home.test:{self.port}/page", f"http://mixed.test:{self.port}/page",
                    f"http://nowhere.test:{self.port}/page"):
            with self.subTest(url=url):
                status, body = self.read(url)
                self.assertEqual(status, 403)
                self.assertIn("home network", body)

    def test_a_home_address_written_any_way_is_refused(self):
        for url in ("http://192.168.7.10/", "http://10.0.0.1:8080/", "http://[::ffff:192.168.7.10]/", "http://3232235786/",
                    "http://100.64.1.1/", "http://[64:ff9b::c0a8:10a]/"):
            with self.subTest(url=url):
                self.assertEqual(self.read(url)[0], 403)

    def test_a_redirect_to_the_home_network_is_refused(self):
        for path in ("/to-home", "/to-literal"):
            with self.subTest(path=path):
                status, body = self.read(f"http://site.test:{self.port}{path}")
                self.assertEqual(status, 403)
                self.assertIn("home network", body)

    def test_an_own_app_is_never_read_even_after_a_redirect(self):
        for url in (f"http://drive.example.org:{self.port}/page", f"http://site.test:{self.port}/to-own-app"):
            with self.subTest(url=url):
                status, body = self.read(url)
                self.assertEqual(status, 403)
                self.assertIn("own apps", body)
        self.assertNotIn("drive.example.org", self.asked)

    def test_a_tunnel_opens_only_to_a_public_address(self):
        with unittest.mock.patch.object(public_proxy, "TUNNEL_PORTS", frozenset({self.port})):
            answer, connection = self.tunnel(f"site.test:{self.port}")
        with connection:
            self.assertTrue(answer.startswith(b"HTTP/1.1 200"), answer)
            connection.sendall(b"GET /page HTTP/1.0\r\nHost: tunnelled\r\n\r\n")
            reply = b""
            while piece := connection.recv(4096):
                reply += piece
        self.assertIn(b"hello from tunnelled via /page", reply)
        for authority in ("home.test:443", "192.168.7.10:443", "127.0.0.1:22", "drive.example.org:443"):
            with self.subTest(authority=authority):
                answer, connection = self.tunnel(authority)
                connection.close()
                self.assertTrue(answer.startswith(b"HTTP/1.1 403"), answer)

    def test_a_tunnel_opens_only_to_the_https_port(self):
        for authority in (f"site.test:{self.port}", "site.test:22", "site.test:80"):
            with self.subTest(authority=authority):
                answer, connection = self.tunnel(authority)
                connection.close()
                self.assertTrue(answer.startswith(b"HTTP/1.1 403"), answer)
                self.assertIn(b"https port 443", answer)
        self.assertEqual(self.asked, [])

    def test_a_home_address_with_another_kind_of_dot_is_refused(self):
        for request in ("GET http://192.168.7.10\u3002/ HTTP/1.1\r\n\r\n", "CONNECT 192\uff0e168.1.10:443 HTTP/1.1\r\n\r\n"):
            with self.subTest(request=request), \
                    socket.create_connection(("127.0.0.1", self.proxy.server_address[1]), READ_SECONDS) as connection:
                connection.sendall(request.encode())
                self.assertTrue(connection.recv(4096).startswith(b"HTTP/1.1 403"))

    def test_a_request_that_is_not_plain_http_is_refused(self):
        connection = socket.create_connection(("127.0.0.1", self.proxy.server_address[1]), READ_SECONDS)
        with connection:
            connection.sendall(b"GET https://site.test/page HTTP/1.1\r\nHost: site.test\r\n\r\n")
            self.assertTrue(connection.recv(4096).startswith(b"HTTP/1.1 400"))


    def test_plain_http_goes_only_to_the_web_ports(self):
        status, body = self.read(f"http://site.test:{CLOSED_PORT}/page")
        self.assertEqual(status, 403)
        self.assertIn("web ports 80, 443", body)
        self.assertEqual(self.asked, [])

    def test_bytes_sent_with_the_head_reach_the_site(self):
        with unittest.mock.patch.object(public_proxy, "TUNNEL_PORTS", frozenset({self.port})), \
                socket.create_connection(("127.0.0.1", self.proxy.server_address[1]), READ_SECONDS) as connection:
            connection.sendall(f"CONNECT site.test:{self.port} HTTP/1.1\r\n\r\n".encode()
                               + b"GET /page HTTP/1.0\r\nHost: early\r\n\r\n")
            reply = b""
            while piece := connection.recv(4096):
                reply += piece
        self.assertTrue(reply.startswith(b"HTTP/1.1 200"), reply)
        self.assertIn(b"hello from early via /page", reply)


class SlowAndManyClients(unittest.TestCase):
    def started_proxy(self) -> public_proxy.PublicProxy:
        proxy = public_proxy.started(public_proxy.Destinations(None, fake_resolver([]), site_counts_as_public))
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        return proxy

    def half_sent_head(self, proxy: public_proxy.PublicProxy) -> socket.socket:
        connection = socket.create_connection(("127.0.0.1", proxy.server_address[1]), READ_SECONDS)
        self.addCleanup(connection.close)
        connection.sendall(b"GET http://site.te")
        return connection

    def test_a_request_head_that_never_ends_is_dropped(self):
        with unittest.mock.patch.object(public_proxy, "HEAD_SECONDS", SHORT_HEAD_SECONDS):
            proxy = self.started_proxy()
            connection = self.half_sent_head(proxy)
            started = time.monotonic()
            self.assertEqual(connection.recv(4096), b"")
        self.assertLess(time.monotonic() - started, READ_SECONDS)

    def test_a_head_sent_a_byte_at_a_time_is_dropped_at_the_deadline(self):
        with unittest.mock.patch.object(public_proxy, "HEAD_SECONDS", SHORT_HEAD_SECONDS):
            proxy = self.started_proxy()
            connection = self.half_sent_head(proxy)
            started = time.monotonic()
            self.assertTrue(self.is_closed_while_trickling(connection))
        self.assertLess(time.monotonic() - started, CLOSED_WITHIN_SECONDS)

    def is_closed_while_trickling(self, connection: socket.socket) -> bool:
        stop_at = time.monotonic() + TRICKLE_SECONDS
        while time.monotonic() < stop_at:
            try:
                connection.sendall(b"x")
                readable, _, _ = select.select([connection], [], [], TRICKLE_GAP_SECONDS)
                if readable and connection.recv(4096) == b"":
                    return True
            except OSError:
                return True
        return False

    def test_a_tunnel_kept_busy_by_a_trickle_is_closed_at_the_relay_deadline(self):
        echo = socketserver.TCPServer(("127.0.0.1", 0), Echo)
        threading.Thread(target=echo.serve_forever, daemon=True).start()
        self.addCleanup(echo.server_close)
        self.addCleanup(echo.shutdown)
        echo_port = echo.server_address[1]
        with unittest.mock.patch.object(public_proxy, "TUNNEL_PORTS", frozenset({echo_port})), \
                unittest.mock.patch.object(public_proxy, "RELAY_MOST_SECONDS", SHORT_HEAD_SECONDS):
            proxy = self.started_proxy()
            connection = socket.create_connection(("127.0.0.1", proxy.server_address[1]), READ_SECONDS)
            self.addCleanup(connection.close)
            connection.sendall(f"CONNECT site.test:{echo_port} HTTP/1.1\r\n\r\n".encode())
            self.assertTrue(connection.recv(4096).startswith(b"HTTP/1.1 200"))
            started = time.monotonic()
            self.assertTrue(self.is_closed_while_trickling(connection))
        self.assertLess(time.monotonic() - started, CLOSED_WITHIN_SECONDS)

    def test_clients_past_the_limit_are_turned_away(self):
        with unittest.mock.patch.object(public_proxy, "MOST_CONNECTIONS", FEW_CONNECTIONS):
            proxy = self.started_proxy()
        held = [self.half_sent_head(proxy) for _ in range(FEW_CONNECTIONS)]
        time.sleep(SETTLE_SECONDS)
        turned_away = self.half_sent_head(proxy)
        self.assertTrue(turned_away.recv(4096).startswith(b"HTTP/1.1 503"))
        for connection in held:
            connection.close()
        time.sleep(SETTLE_SECONDS)
        with socket.create_connection(("127.0.0.1", proxy.server_address[1]), READ_SECONDS) as connection:
            connection.sendall(b"GET http://192.168.7.10/ HTTP/1.1\r\n\r\n")
            self.assertTrue(connection.recv(4096).startswith(b"HTTP/1.1 403"))


class Addresses(unittest.TestCase):
    def test_addresses_that_are_not_public_are_refused(self):
        for address in ("::7f00:1", "::127.0.0.1", "::ffff:0:a00:1", "::ffff:0:7f00:1", "fec0::1", "ff02::1", "224.0.0.1",
                        "239.255.255.250", "::1", "::", "fe80::1", "100.100.1.1", "::ffff:192.168.7.1", "64:ff9b::7f00:1"):
            with self.subTest(address=address):
                self.assertFalse(public_proxy.is_public_address(address))

    def test_public_addresses_are_allowed(self):
        for address in ("1.1.1.1", "93.184.215.14", "2606:4700::1111", "::ffff:93.184.215.14"):
            with self.subTest(address=address):
                self.assertTrue(public_proxy.is_public_address(address))


def ipv6_hex(address: str) -> str:
    return ipaddress.IPv6Address(address).packed.hex()


def ipv4_hex(address: str) -> str:
    return ipaddress.IPv4Address(address).packed[::-1].hex().upper()


def ipv4_route(place: str, gateway: str, mask: str) -> str:
    return f"eth0\t{ipv4_hex(place)}\t{ipv4_hex(gateway)}\t0003\t0\t0\t100\t{ipv4_hex(mask)}\t0\t0\t0"


def ipv6_route(place: str, length: int, gateway: str) -> str:
    return f"{ipv6_hex(place)} {length:02x} {ipv6_hex('::')} 00 {ipv6_hex(gateway)} 00000400 00000001 00000000 00000001 eth0"


class HomeAddresses(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(unittest.mock.patch.object(public_proxy, "NETWORK_TABLES", self.folder))

    def test_the_networks_this_computer_is_in_are_not_public(self):
        routes = (("0.0.0.0", "8.8.4.4", "0.0.0.0"), ("9.9.9.0", "0.0.0.0", "255.255.255.0"), ("128.0.0.0", "0.0.0.0", "128.0.0.0"),
                  ("23.1.2.0", "192.168.7.3", "255.255.255.0"))
        (self.folder / "route").write_text("\n".join(["Iface\tDestination\tGateway", *(ipv4_route(*route) for route in routes)]) + "\n")
        (self.folder / "fib_trie").write_text("Main:\n  |-- 5.6.7.8\n     /32 host LOCAL\n  |-- 5.6.7.9\n     /32 link BROADCAST\n")
        (self.folder / "ipv6_route").write_text("\n".join([ipv6_route("::", 0, "2a00:3::1"), ipv6_route("2a00:1:2:3::", 64, "::"),
                                                           ipv6_route("::", 0, "::"), ipv6_route("2a00:4::", 48, "fe80::1"),
                                                           ipv6_route("2002:808:808:1::", 64, "::")]) + "\n")
        (self.folder / "if_inet6").write_text(f"{ipv6_hex('2a00:2:2:2::5')} 02 40 00 80 eth0\n")
        for address in ("9.9.9.77", "8.8.4.4", "5.6.7.8", "2a00:1:2:3::9", "2a00:2:2:2::9", "2a00:3::1", "::ffff:9.9.9.77", "64:ff9b::909:94d",
                        "2002:909:94d::1", "2002:808:808:1::9"):
            with self.subTest(address=address):
                self.assertFalse(public_proxy.is_public_address(address))
        for address in ("9.9.8.77", "8.8.4.5", "5.6.7.9", "23.1.2.3", "150.1.1.1", "2a00:1:2:4::9", "2a00:3::2", "2a00:4::1", "2002:808:808:2::9"):
            with self.subTest(address=address):
                self.assertTrue(public_proxy.is_public_address(address))

    def test_a_computer_without_these_tables_still_reads_public_addresses(self):
        self.assertTrue(public_proxy.is_public_address("9.9.9.9"))
        self.assertTrue(public_proxy.is_public_address("2a00:1:2:3::9"))


class ShippedConfig(unittest.TestCase):
    def test_the_fetch_server_reads_the_web_only_through_the_public_proxy(self):
        servers = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        self.assertTrue(tool_hub.uses_the_public_proxy(servers))
        routed = tool_hub.through_the_public_proxy(servers, "http://127.0.0.1:1234")
        self.assertEqual(routed["fetch"].args, ["--proxy-url", "http://127.0.0.1:1234"])
        self.assertEqual(routed["workspace"].args, servers["workspace"].args)



class EveryCheckedAddress(unittest.TestCase):
    def tried(self, addresses, answering, seconds=8, slow=()):
        asked, now = [], [100.0]

        def connect(place, share):
            asked.append((place[0], share))
            if place[0] in slow:
                now[0] += share
                raise TimeoutError
            if place[0] not in answering:
                raise PermissionError("closed by the firewall")
            return place

        with unittest.mock.patch.object(public_proxy.time, "monotonic", lambda: now[0]):
            try:
                return public_proxy.first_that_answers(addresses, 443, seconds, connect), asked
            except OSError as error:
                return type(error), asked

    def test_an_address_the_firewall_closes_is_passed_over(self):
        found, asked = self.tried(["2001:db8::1", "198.51.100.1"], {"198.51.100.1"})
        self.assertEqual(found, ("198.51.100.1", 443))
        self.assertEqual(len(asked), 2)

    def test_no_address_is_tried_once_the_time_is_over(self):
        found, asked = self.tried(["2001:db8::1", "198.51.100.1"], {"198.51.100.1"}, 0)
        self.assertEqual((found, asked), (TimeoutError, []))

    def test_a_line_that_took_long_to_open_gets_its_full_time_again(self):
        handler = object.__new__(public_proxy.ProxyHandler)
        handler.server = unittest.mock.Mock()
        handler.server.destinations.addresses_for.return_value = ["198.51.100.1", "198.51.100.2"]
        with unittest.mock.patch.object(public_proxy, "first_that_answers") as opened:
            handler.upstream("site.test", 443)
        opened.return_value.settimeout.assert_called_once_with(public_proxy.CONNECT_SECONDS)

    def test_the_first_address_that_answers_is_the_only_one_asked(self):
        self.assertEqual(self.tried(["198.51.100.1", "198.51.100.2"], {"198.51.100.1", "198.51.100.2"})[1], [("198.51.100.1", 4)])

    def test_a_silent_address_leaves_time_for_the_others_within_one_limit(self):
        found, asked = self.tried(["2001:db8::1", "2001:db8::2", "198.51.100.1"], {"198.51.100.1"}, 9, {"2001:db8::1", "2001:db8::2"})
        self.assertEqual((found, asked), (("198.51.100.1", 443), [("2001:db8::1", 3), ("2001:db8::2", 3), ("198.51.100.1", 3)]))

    def test_when_none_answers_the_last_reason_is_told(self):
        self.assertIs(self.tried(["2001:db8::1", "198.51.100.1"], set())[0], PermissionError)

    def test_both_kinds_of_address_come_early_and_few_are_tried(self):
        many = [f"2001:db8::{number}" for number in range(1, 6)] + ["198.51.100.1", "198.51.100.2"]
        self.assertEqual(public_proxy.one_of_each_kind_first(many), ["2001:db8::1", "198.51.100.1", "2001:db8::2", "198.51.100.2"])
        self.assertEqual(public_proxy.one_of_each_kind_first(["198.51.100.1", "2001:db8::1"]), ["198.51.100.1", "2001:db8::1"])

    def test_one_address_at_home_refuses_the_whole_name(self):
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)) for address in ("93.184.216.34", "10.20.30.40")]
        with self.assertRaises(public_proxy.Refused):
            public_proxy.Destinations(None, lambda *place, **named: found).addresses_for("site.test", 443)


if __name__ == "__main__":
    unittest.main()
