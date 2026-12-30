import base64
import contextlib
import gzip
import html
import http.server
import json
import os
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HUB_FOLDER = Path(__file__).resolve().parents[1]
REPO = HUB_FOLDER.parent
sys.path.insert(0, str(HUB_FOLDER))

import key_proxy  # noqa: E402

HOST = "127.0.0.1"
KUMA_KEY = "uk1_madeUpKumaKey0123456789"
PVE_KEY = "ai@pve!arty=0a1b2c3d-made-4up5-key6-0123456789ab"
PVE_SECRET_PART = PVE_KEY.rpartition("=")[2]
CLOUD_KEY = "madeUp Pass:w/ord%\"'<&>+=\\\u00e9~end"
KUMA_PLACEHOLDER = key_proxy.PLACEHOLDER_START + "kuma-0001"
PVE_PLACEHOLDER = key_proxy.PLACEHOLDER_START + "pve-0002"
CLOUD_PLACEHOLDER = key_proxy.PLACEHOLDER_START + "cloud-0003"
MEDIA_KEY, REQUEST_KEY = "madeUpMediaKey0123456789", "bWFkZVVwUmVxdWVzdEtleQ=="
MEDIA_PLACEHOLDER, REQUEST_PLACEHOLDER = key_proxy.PLACEHOLDER_START + "media-0004", key_proxy.PLACEHOLDER_START + "request-0005"
PLACEHOLDERS = {"UPTIME_KUMA_API_KEY": KUMA_PLACEHOLDER, "PVE_TOKEN": PVE_PLACEHOLDER, "NEXTCLOUD_APP_PASSWORD": CLOUD_PLACEHOLDER,
                "MEDIA_SERVER_KEY": MEDIA_PLACEHOLDER, "MEDIA_REQUEST_KEY": REQUEST_PLACEHOLDER}
KUMA_AUTH = key_proxy.basic("", KUMA_PLACEHOLDER)
CLOUD_FILES = "/remote.php/dav/files/arty"
MANY = 200
WAIT_SECONDS = 20
OTHER_TOOL = "workspace"
STUB_MCP = """
class FastMCP:
    def __init__(self, name):
        self.name = name

    def tool(self, *arguments, **options):
        return lambda function: function

    def get_context(self):
        raise ValueError("no call is running")
"""

WALK = """
import ast
import inspect
import json
import sys

CALLS = {"_pve", "_dav", "opened"}


def lines_that_call(homelab):
    calls = (node for node in ast.walk(ast.parse(inspect.getsource(homelab))) if isinstance(node, ast.Call))
    return {node.lineno for node in calls if getattr(node.func, "id", getattr(node.func, "attr", "")) in CALLS}


def noting(function, lines):
    def noted(*arguments, **options):
        lines.add(sys._getframe(1).f_lineno)
        return function(*arguments, **options)
    return noted


def every_tool(homelab):
    reached = set()
    homelab._pve, homelab._dav = noting(homelab._pve, reached), noting(homelab._dav, reached)
    homelab.key_proxy_client.opened = noting(homelab.key_proxy_client.opened, reached)
    homelab.ssh, homelab.remote_text = lambda *words, **options: (0, b"hello"), lambda *words, **options: (0, "hello")
    homelab._port_open, homelab._mac_answering = lambda *words: False, lambda *words: None
    homelab.time.sleep = lambda seconds: None
    said = [homelab.proxmox_status(), homelab.weekly_report(), homelab.diagnose("192.0.2.9", 80), homelab.start_guest(107),
            homelab.restart_guest(108), homelab.snapshot_desktop("before a change"), homelab.list_desktop_snapshots(),
            homelab.service_status(), homelab.nextcloud_list(), homelab.nextcloud_list("Docs/a b"), homelab.nextcloud_search("plan"),
            homelab.nextcloud_get("Docs/a b.txt"), homelab.nextcloud_upload("~/projects/new plan.txt"),
            homelab.media_new(), homelab.media_playing(), homelab.media_search("plan"), homelab.media_coming_up(),
            homelab.media_scan_status(), homelab.media_scan(), homelab.media_request("Dune", "film"),
            homelab.plan_state("guests"), homelab.plan_state("desktop_snapshots")]
    return json.dumps({"said": said, "never_reached": sorted(lines_that_call(homelab) - reached)})
"""
NODE = "/api2/json/nodes/pve1"
CALLS_OF_THE_TOOLS = {
    ("GET", "/api2/json/cluster/resources"), ("GET", f"{NODE}/network"), ("GET", f"{NODE}/tasks"),
    ("GET", f"{NODE}/qemu/105/config"), ("GET", f"{NODE}/lxc/107/config"), ("GET", f"{NODE}/qemu/108/config"),
    ("POST", f"{NODE}/lxc/107/status/start"), ("POST", f"{NODE}/qemu/108/status/reboot"),
    ("GET", f"{NODE}/qemu/105/snapshot"), ("POST", f"{NODE}/qemu/105/snapshot"), ("DELETE", f"{NODE}/qemu/105/snapshot/arty_1"),
    ("GET", "/metrics"), ("PROPFIND", f"{CLOUD_FILES}/"), ("PROPFIND", f"{CLOUD_FILES}/Docs/a%20b"), ("SEARCH", "/remote.php/dav/"),
    ("GET", f"{CLOUD_FILES}/Docs/a%20b.txt"), ("MKCOL", f"{CLOUD_FILES}/Arty"), ("PUT", f"{CLOUD_FILES}/Arty/new%20plan.txt"),
    ("GET", "/Items"), ("GET", "/Sessions"), ("GET", "/Shows/Upcoming"), ("GET", "/ScheduledTasks"), ("POST", "/Library/Refresh"),
    ("GET", "/api/v1/search"), ("POST", "/api/v1/request")}
MEDIA_ANSWERS = {"/Items": {"Items": []}, "/Sessions": [], "/Shows/Upcoming": {"Items": []}, "/Library/Refresh": None,
                 "/ScheduledTasks": [{"Key": "RefreshLibrary", "State": "Idle"}], "/api/v1/request": {"id": 1},
                 "/api/v1/search": {"results": [{"id": 1, "mediaType": "movie", "title": "Dune"}]}}
MEDIA_CALLS_REFUSED = (("DELETE", "/Items"), ("DELETE", "/Items/1"), ("GET", "/Items/1/Download"), ("POST", "/Items/1/Refresh"),
                       ("POST", "/Sessions/1/Playing"), ("GET", "/Library/Refresh"), ("POST", "/ScheduledTasks/Running/1"), ("GET", "/Users"))
REQUEST_CALLS_REFUSED = (("DELETE", "/api/v1/request/1"), ("POST", "/api/v1/request/1/approve"), ("GET", "/api/v1/settings/main"),
                         ("POST", "/api/v1/search"), ("GET", "/api/v1/user"))
PROXMOX_CALLS_REFUSED = (
    ("DELETE", f"{NODE}/qemu/108"), ("DELETE", f"{NODE}/lxc/107"), ("DELETE", f"{NODE}/qemu/105"), ("DELETE", NODE),
    ("POST", f"{NODE}/qemu/108/status/stop"), ("POST", f"{NODE}/qemu/108/status/shutdown"), ("POST", f"{NODE}/lxc/107/status/stop"),
    ("POST", f"{NODE}/qemu/108/status/reset"), ("POST", f"{NODE}/qemu/108/status/suspend"), ("GET", f"{NODE}/qemu/108/status/start"),
    ("POST", f"{NODE}/qemu/108/status/start/x"), ("POST", f"{NODE}/lxc/104/status/reboot"), ("POST", f"{NODE}/lxc/104/status/start"),
    ("POST", f"{NODE}/qemu/105/snapshot/arty_1/rollback"), ("DELETE", f"{NODE}/qemu/105/snapshot/before-upgrade"),
    ("DELETE", f"{NODE}/qemu/105/snapshot"), ("POST", f"{NODE}/qemu/108/snapshot"), ("DELETE", f"{NODE}/qemu/108/snapshot/arty_1"),
    ("GET", f"{NODE}/qemu/105/snapshot/arty_1/config"), ("POST", f"{NODE}/qemu/108/config"), ("POST", f"{NODE}/qemu"),
    ("POST", f"{NODE}/qemu/105/clone"), ("POST", f"{NODE}/qemu/105/agent/exec"), ("POST", f"{NODE}/status"),
    ("GET", f"{NODE}/storage/local/content"), ("GET", "/api2/json/nodes"), ("GET", "/api2/json/access/users"),
    ("POST", "/api2/json/cluster/resources"), ("GET", "/api2/json/cluster/resources/x"))
KUMA_CALLS_REFUSED = (("GET", "/metrics/"), ("GET", "/metrics/x"))
NEXTCLOUD_CALLS_REFUSED = (
    ("SEARCH", "/remote.php/dav"), ("SEARCH", "/remote.php/dav/files/arty"), ("SEARCH", "/remote.php/dav/calendars/arty"),
    ("PROPFIND", "/remote.php/dav/files/other/"), ("GET", "/remote.php/dav/files/artyx/a"), ("DELETE", f"{CLOUD_FILES}/Arty/a.txt"),
    ("PUT", f"{CLOUD_FILES}/Docs/a.txt"), ("PUT", f"{CLOUD_FILES}/Arty/deeper/a.txt"), ("MKCOL", f"{CLOUD_FILES}/Docs"))


class HomelabServices:
    def __init__(self):
        self.snapshots = [{"name": name, "snaptime": age} for age, name in enumerate(("before-upgrade", "arty_1", "arty_2", "arty_3"))]

    def resources(self):
        return [{"type": "node", "node": "pve1", "status": "online"}, {"type": "storage", "storage": "local", "maxdisk": 10, "disk": 1},
                {"type": "qemu", "vmid": 105, "node": "pve1", "name": "desktop", "status": "running"},
                {"type": "lxc", "vmid": 107, "node": "pve1", "name": "web", "status": "stopped"},
                {"type": "qemu", "vmid": 108, "node": "pve1", "name": "files", "status": "running"}]

    def proxmox_data(self, method, address, body):
        path, _, query = address.partition("?")
        if path.endswith("/cluster/resources"):
            return [item for item in self.resources() if "vmid" in item or not query]
        if path.endswith("/config"):
            return {"net0": "ip=192.0.2.9/24"}
        if path.endswith("/snapshot") and method == "POST":
            self.snapshots.append({"name": urllib.parse.parse_qs(body.decode())["snapname"][0], "snaptime": len(self.snapshots)})
        if method == "DELETE":
            self.snapshots = [snapshot for snapshot in self.snapshots if snapshot["name"] != path.rpartition("/")[2]]
        return self.snapshots if path.endswith("/snapshot") else []

    def __call__(self, handler):
        method, address, _, body = handler.server.seen[-1]
        if address.startswith("/api2/json/"):
            handler.send_back(200, json.dumps({"data": self.proxmox_data(method, address, body)}).encode())
        elif (path := address.partition("?")[0]) in MEDIA_ANSWERS:
            handler.send_back(200, json.dumps(MEDIA_ANSWERS[path]).encode())
        elif method in ("PROPFIND", "SEARCH"):
            handler.send_back(207, b'<d:multistatus xmlns:d="DAV:"/>')
        else:
            handler.send_back(200, b'monitor_status{monitor_name="web"} 1\n')


def disguises(secret):
    data = secret.encode()
    padded, web_safe = base64.b64encode(data), base64.urlsafe_b64encode(data)
    percent = "".join(f"%{byte:02X}" for byte in data).encode()
    base32 = {f"base32 behind {before} letters": base64.b32encode(b"x" * before + data)[-(-before * 8 // 5):] for before in range(5)}
    return {"uppercase hex": data.hex().upper().encode(), "unpadded base64": padded.rstrip(b"="), "URL-safe base64": web_safe,
            "unpadded URL-safe base64": web_safe.rstrip(b"="), "base64 behind one letter": base64.b64encode(b"x" + data)[2:],
            "base64 behind two letters": base64.b64encode(b"xy" + data)[3:], "base64 in swapped case": padded.swapcase(),
            "all percent-encoded": percent, "all percent-encoded in lower case": percent.lower(),
            "partly percent-encoded": urllib.parse.quote(secret[0]).encode() + percent[3 * len(secret[0].encode()):],
            "swapped case": data.swapcase(), "capitals": data.upper(), "backwards": secret[::-1].encode(),
            "JSON numbers": "".join(f"\\u{ord(letter):04x}" for letter in secret).encode(),
            "HTML numbers": "".join(f"&#{ord(letter):03d};" for letter in secret).encode(), **base32,
            "unpadded base32 in lower case": base64.b32encode(data).rstrip(b"=").lower(), "hex with colons": data.hex(":").encode(),
            "uppercase hex with spaces": data.hex(" ").upper().encode(), "hex in groups of four": data.hex(" ", -2).encode(),
            "UTF-16, low byte first": secret.encode("utf-16-le"), "UTF-16, high byte first": secret.encode("utf-16-be")}


class Service(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        self.server.seen.append((self.command, self.path, dict(self.headers.items()), body))
        reply = self.server.reply
        if reply is not None:
            reply(self)
            return
        self.send_back(200, b'monitor_status{monitor_name="web"} 1\n')

    def send_back(self, status, body, headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = do_PROPFIND = do_SEARCH = do_MKCOL = answer

    def log_message(self, format, *args):
        pass


class ServiceServer(http.server.ThreadingHTTPServer):
    request_queue_size = 256

    def __init__(self, context=None):
        super().__init__((HOST, 0), Service)
        self.seen, self.reply = [], None
        if context is not None:
            self.socket = context.wrap_socket(self.socket, server_side=True)
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @property
    def port(self):
        return self.server_address[1]

    def handle_error(self, request, client_address):
        pass


def basic_credentials(header):
    return base64.b64decode(header.partition(" ")[2]).decode()


class World(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.service = self.new_service()
        self.settings = {"UPTIME_KUMA_URL": f"http://{HOST}:{self.service.port}", "UPTIME_KUMA_API_KEY": KUMA_KEY,
                         "NEXTCLOUD_URL": f"http://{HOST}:{self.service.port}", "NEXTCLOUD_USER": "arty",
                         "NEXTCLOUD_APP_PASSWORD": CLOUD_KEY,
                         key_proxy.PLAIN_HTTP_SETTING: f"http://{HOST}:{self.service.port}"}
        self.log_file = self.folder / "requests.log"
        handler = key_proxy.log_requests_to(self.log_file)
        self.addCleanup(handler.close)
        self.addCleanup(key_proxy.request_log.removeHandler, handler)
        self.asking_tool = key_proxy.HOMELAB
        self.socket_path = self.folder / "proxy.sock"
        self.proxy = None

    def new_service(self, context=None):
        service = ServiceServer(context)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        return service

    def start(self, ca_file=None):
        accounts = {1: key_proxy.HOMELAB, 2: OTHER_TOOL}
        numbers = {tool: number for number, tool in accounts.items()}
        keys = key_proxy.made_keys(self.settings, PLACEHOLDERS, ca_file)
        self.proxy = key_proxy.KeyProxy(self.socket_path, keys, accounts, lambda connection: numbers.get(self.asking_tool, 0))
        threading.Thread(target=self.proxy.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.proxy.server_close)
        self.addCleanup(self.proxy.shutdown)

    def connected(self):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(connection.close)
        connection.settimeout(WAIT_SECONDS)
        connection.connect(str(self.socket_path))
        return connection

    def all_of(self, connection):
        received = b""
        with contextlib.suppress(ConnectionResetError):
            while chunk := connection.recv(65536):
                received += chunk
        return received

    def raw(self, sent):
        if self.proxy is None:
            self.start()
        connection = self.connected()
        with contextlib.suppress(BrokenPipeError):
            connection.sendall(sent)
        return self.all_of(connection)

    def request(self, target=None, method="GET", authorization=KUMA_AUTH, headers=(), host=None, body=b""):
        target = target or f"http://{HOST}:{self.service.port}/metrics"
        host = host or urllib.parse.urlsplit(target).netloc
        lines = [f"{method} {target} HTTP/1.1", f"Host: {host}", f"Authorization: {authorization}", *headers, "", ""]
        return self.raw("\r\n".join(lines).encode("latin-1") + body)

    def assert_refused(self, answer, status=None):
        self.assertIn(b"X-Arty-Key-Proxy: refused", answer)
        if status is not None:
            self.assertTrue(answer.startswith(f"HTTP/1.1 {status} ".encode()), answer[:60])
        self.assertEqual(self.service.seen, [])

    def settled_log(self, lines):
        deadline = time.monotonic() + WAIT_SECONDS
        while len(self.log_file.read_text().splitlines()) < lines and time.monotonic() < deadline:
            time.sleep(0.01)
        return self.log_file.read_text()

    def cloud(self, path="/notes.txt", **options):
        return self.request(f"http://{HOST}:{self.service.port}{CLOUD_FILES}{path}",
                            authorization=key_proxy.basic("arty", CLOUD_PLACEHOLDER), **options)


class PutsTheKeyIn(World):
    def test_the_service_gets_the_real_key_and_the_tool_gets_the_answer(self):
        answer = self.request()
        self.assertTrue(answer.startswith(b"HTTP/1.1 200 OK"), answer)
        self.assertIn(b'monitor_name="web"', answer)
        method, path, headers, _ = self.service.seen[0]
        self.assertEqual((method, path, basic_credentials(headers["Authorization"])), ("GET", "/metrics", f":{KUMA_KEY}"))
        self.assertNotIn(KUMA_PLACEHOLDER, str(self.service.seen))

    def test_a_key_with_odd_characters_arrives_whole(self):
        self.cloud()
        self.assertEqual(basic_credentials(self.service.seen[0][2]["Authorization"]), f"arty:{CLOUD_KEY}")

    def test_a_body_and_the_headers_it_needs_go_along_and_no_others(self):
        body = b"x" * 300_000
        self.cloud("/Arty/notes.txt", method="PUT", body=body, headers=(f"Content-Length: {len(body)}", "Content-Type: text/plain", "Depth: 1",
                                                                        "X-Forwarded-For: 192.0.2.1", "Cookie: a=b", "Range: bytes=0-3"))
        _, _, headers, received = self.service.seen[0]
        self.assertEqual(received, body)
        self.assertEqual((headers["Depth"], headers["Content-Type"]), ("1", "text/plain"))
        self.assertFalse({"X-Forwarded-For", "Cookie", "Range"} & set(headers))

    def test_a_placeholder_in_the_address_or_the_body_stays_a_placeholder(self):
        self.cloud(f"/Arty/{CLOUD_PLACEHOLDER}?q={CLOUD_PLACEHOLDER}", method="PUT", body=CLOUD_PLACEHOLDER.encode(),
                   headers=(f"Content-Length: {len(CLOUD_PLACEHOLDER)}",))
        _, path, _, body = self.service.seen[0]
        self.assertEqual((path, body), (f"{CLOUD_FILES}/Arty/{CLOUD_PLACEHOLDER}?q={CLOUD_PLACEHOLDER}", CLOUD_PLACEHOLDER.encode()))


class OnlyForWhatItIsMeantFor(World):
    def test_a_placeholder_used_by_another_tool(self):
        self.asking_tool = OTHER_TOOL
        answer = self.request()
        self.assert_refused(answer, 403)
        self.assertIn(b"another tool", answer)

    def test_a_program_whose_account_has_no_keys(self):
        self.asking_tool = "stranger"
        answer = self.request()
        self.assert_refused(answer, 403)
        self.assertIn(key_proxy.NO_KEYS_HERE.encode(), answer)

    def test_a_program_whose_account_has_no_keys_is_turned_away_before_it_says_anything(self):
        self.asking_tool = "stranger"
        self.start()
        self.assertIn(key_proxy.NO_KEYS_HERE.encode(), self.all_of(self.connected()))

    def test_the_account_is_the_user_number_the_kernel_tells(self):
        connection = unittest.mock.Mock()
        connection.getsockopt.return_value = key_proxy.PEER_CREDENTIALS.pack(11, 22, 33)
        self.assertEqual(key_proxy.peer_account(connection), 22)
        connection.getsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_PEERCRED, key_proxy.PEER_CREDENTIALS.size)

    def test_the_kernel_is_asked_unless_a_test_says_otherwise(self):
        ours, theirs = socket.socketpair(socket.AF_UNIX)
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        for account, tool in ((os.getuid(), key_proxy.HOMELAB), (os.getuid() + 1, key_proxy.UNKNOWN_TOOL)):
            with self.subTest(account=account), key_proxy.KeyProxy(self.socket_path, [], {account: key_proxy.HOMELAB}) as proxy:
                self.assertEqual(proxy.tool_asking(ours), tool)

    def test_every_account_can_reach_the_socket_whatever_the_umask(self):
        self.addCleanup(os.umask, os.umask(0o077))
        self.start()
        self.assertEqual(stat.S_IMODE(self.socket_path.stat().st_mode), 0o666)

    def test_a_request_with_no_placeholder_or_a_wrong_one(self):
        for authorization in ("", "Basic", KUMA_AUTH[:-1], KUMA_AUTH + "x", key_proxy.basic("", "made-up"), f"Bearer {KUMA_PLACEHOLDER}"):
            with self.subTest(authorization=authorization):
                self.assert_refused(self.request(authorization=authorization), 403)

    def test_another_host_port_or_scheme(self):
        other = self.new_service()
        port = self.service.port
        for origin in (f"http://127.0.0.2:{port}", f"http://localhost:{port}", f"http://{HOST}:{other.port}", f"http://{HOST}",
                       f"https://{HOST}:{port}", f"http://[::1]:{port}", f"http://[::ffff:127.0.0.1]:{port}",
                       f"http://2130706433:{port}", f"http://127.1:{port}"):
            with self.subTest(origin=origin):
                self.assert_refused(self.request(f"{origin}/metrics"), 403)
        self.assertEqual(other.seen, [])

    def test_a_look_alike_host(self):
        self.settings["UPTIME_KUMA_URL"] = "https://status.example.org"
        for host in ("status.example.org.evil.example", "evil-status.example.org", "status.example.org.", "status-example.org",
                     "statuss.example.org", "xn--sttus-3ve.example.org"):
            with self.subTest(host=host):
                self.assert_refused(self.request(f"https://{host}/metrics"), 403)
        self.assert_refused(self.request("https://st\u00e4tus.example.org/metrics"), 400)

    def test_user_info_in_the_address(self):
        port = self.service.port
        for netloc in (f"{HOST}:{port}@evil.example", f"user:pass@{HOST}:{port}", f"@{HOST}:{port}", f"evil.example\\@{HOST}:{port}",
                       f"{HOST}:{port}#@evil.example", f"{HOST}:{port}%40evil.example"):
            with self.subTest(netloc=netloc):
                self.assert_refused(self.request(f"http://{netloc}/metrics", host=f"{HOST}:{port}"), 400)

    def test_another_path_or_method(self):
        origin = f"http://{HOST}:{self.service.port}"
        for method, path in (("GET", "/"), ("GET", "/metricsx"), ("GET", "/Metrics"), ("GET", "/api/metrics"), ("GET", "/%6detrics"),
                             ("POST", "/metrics"), ("DELETE", "/metrics"), ("TRACE", "/metrics"), ("HEAD", "/metrics")):
            with self.subTest(method=method, path=path):
                self.assert_refused(self.request(origin + path, method=method), 403)

    def test_a_tunnel_or_a_bare_path(self):
        for target in (f"{HOST}:{self.service.port}", "/metrics", "*", f"//{HOST}:{self.service.port}/metrics",
                       f"HTTP://{HOST}:{self.service.port}/metrics"):
            with self.subTest(target=target):
                self.assert_refused(self.request(target, method="CONNECT" if ":" in target else "GET", host=HOST), 400)

    def test_path_tricks(self):
        for path in ("/../../x", "/..", "/./x", "/.", "/%2e%2e/x", "/%2E%2e/x", "/.%2e/x", "/..%2fx", "/a%2fb", "/a%5cb", "/a\\..\\b",
                     "//x", "/a//b", "/%252e%252e/x", "/%25252fx", "/..;/x", "/a%00b", "/a%0d%0ab", "/a%zz", "/a%2"):
            with self.subTest(path=path):
                self.assert_refused(self.cloud(path), 400)

    def test_an_ordinary_name_with_odd_characters_still_passes(self):
        for name in ("/a..b.txt", "/.hidden", "/caf%C3%A9%20100%25.txt", "/a%23b%3Fc.txt", "/...three"):
            with self.subTest(name=name):
                self.assertIn(b"200 OK", self.cloud(name))
                self.assertEqual(self.service.seen[-1][1], CLOUD_FILES + name)

    def test_every_call_the_tools_don_t_make(self):
        self.settings |= {"PVE_URL": f"http://{HOST}:{self.service.port}", "PVE_TOKEN": PVE_KEY}
        refused = {f"PVEAPIToken={PVE_PLACEHOLDER}": PROXMOX_CALLS_REFUSED, KUMA_AUTH: KUMA_CALLS_REFUSED,
                   key_proxy.basic("arty", CLOUD_PLACEHOLDER): NEXTCLOUD_CALLS_REFUSED}
        self.assertEqual(len({call for calls in refused.values() for call in calls}), 40)
        for authorization, calls in refused.items():
            for method, path in calls:
                with self.subTest(method=method, path=path):
                    self.service.seen.clear()
                    self.assert_refused(self.request(f"http://{HOST}:{self.service.port}{path}", method=method, authorization=authorization), 403)

    def test_every_media_call_the_tools_don_t_make(self):
        address = f"http://{HOST}:{self.service.port}"
        self.settings |= {"MEDIA_SERVER_URL": address, "MEDIA_SERVER_KEY": MEDIA_KEY, "MEDIA_REQUEST_URL": address, "MEDIA_REQUEST_KEY": REQUEST_KEY}
        media, request = f'MediaBrowser Token="{MEDIA_PLACEHOLDER}"', f"X-Api-Key: {REQUEST_PLACEHOLDER}"
        for calls, authorization, headers in ((MEDIA_CALLS_REFUSED, media, ()), (REQUEST_CALLS_REFUSED, "none", (request,)),
                                              ((("GET", "/Items"),), REQUEST_PLACEHOLDER, ()),
                                              ((("GET", "/api/v1/search"),), "none", (request, request))):
            for method, path in calls:
                with self.subTest(method=method, path=path):
                    self.assert_refused(self.request(address + path, method=method, authorization=authorization, headers=headers))

    def test_a_placeholder_in_the_header_of_another_key(self):
        address = f"http://{HOST}:{self.service.port}"
        self.settings |= {"MEDIA_SERVER_URL": address, "MEDIA_SERVER_KEY": MEDIA_KEY, "MEDIA_REQUEST_URL": address, "MEDIA_REQUEST_KEY": REQUEST_KEY}
        media = f'MediaBrowser Token="{MEDIA_PLACEHOLDER}"'
        for path, authorization, headers in (("/api/v1/search", REQUEST_PLACEHOLDER, ()), ("/Items", "none", (f"X-Api-Key: {media}",)),
                                             ("/metrics", "none", (f"X-Api-Key: {KUMA_AUTH}",))):
            with self.subTest(path=path):
                answer = self.request(address + path, authorization=authorization, headers=headers)
                self.assert_refused(answer, 403)
                self.assertIn(b"no placeholder this proxy knows", answer)

    def test_a_power_call_takes_no_options(self):
        self.settings |= {"PVE_URL": f"http://{HOST}:{self.service.port}", "PVE_TOKEN": PVE_KEY, "HOMELAB_PLANS": "on"}
        guest = f"http://{HOST}:{self.service.port}{NODE}/qemu/108/status"
        for action, query, body in (("shutdown", "?forceStop=1", b""), ("shutdown", "", b"forceStop=1"), ("shutdown", "?timeout=1&forceStop=1", b""),
                                    ("reboot", "?timeout=1", b""), ("start", "", b"skiplock=1")):
            with self.subTest(action=action, query=query, body=body):
                self.assert_refused(self.request(f"{guest}/{action}{query}", method="POST", authorization=f"PVEAPIToken={PVE_PLACEHOLDER}",
                                                 headers=[f"Content-Length: {len(body)}"], body=body), 403)
        self.assertIn(b"200 OK", self.request(f"{guest}/shutdown", method="POST", authorization=f"PVEAPIToken={PVE_PLACEHOLDER}"))

    def test_the_guests_named_in_the_settings_are_the_ones_the_rules_use(self):
        rules = key_proxy.proxmox_calls({"DESKTOP_VMID": "210", "ARTY_VMID": "211"})
        for method, path, is_allowed in (("POST", f"{NODE}/qemu/210/snapshot", True), ("POST", f"{NODE}/qemu/105/snapshot", False),
                                         ("POST", f"{NODE}/lxc/211/status/start", False), ("POST", f"{NODE}/lxc/0211/status/start", False),
                                         ("POST", f"{NODE}/lxc/104/status/start", True),
                                         ("POST", f"{NODE}/lxc/2110/status/start", True)):
            with self.subTest(method=method, path=path):
                self.assertEqual(any(rule.covers(method, path) for rule in rules), is_allowed)

    def test_a_guest_number_with_a_zero_in_front_still_names_that_guest(self):
        rules = key_proxy.proxmox_calls({"DESKTOP_VMID": "0210", "ARTY_VMID": "0211"})
        for method, path, is_allowed in (("POST", f"{NODE}/qemu/210/snapshot", True), ("POST", f"{NODE}/lxc/211/status/reboot", False)):
            with self.subTest(method=method, path=path):
                self.assertEqual(any(rule.covers(method, path) for rule in rules), is_allowed)

    def test_a_guest_can_only_be_shut_down_with_homelab_plans_on(self):
        for setting, guest, is_allowed in (({}, 108, False), ({"HOMELAB_PLANS": "off"}, 108, False), ({"HOMELAB_PLANS": "on"}, 108, True),
                                           ({"HOMELAB_PLANS": " On "}, 108, True), ({"HOMELAB_PLANS": "on"}, 104, False)):
            rules = key_proxy.proxmox_calls({"ARTY_VMID": "104", **setting})
            with self.subTest(setting=setting, guest=guest):
                self.assertEqual(any(rule.covers("POST", f"{NODE}/lxc/{guest}/status/shutdown") for rule in rules), is_allowed)
                self.assertFalse(any(rule.covers("POST", f"{NODE}/lxc/{guest}/status/stop") for rule in rules))

    def test_a_folder_in_the_address_is_plain_text_and_not_a_pattern(self):
        rule = key_proxy.Allowed("GET", "/metrics", "/a.b+")
        self.assertEqual([rule.covers("GET", path) for path in ("/a.b+/metrics", "/axb+/metrics", "/a.bb/metrics")], [True, False, False])


class SmuggledRequests(World):
    def head(self, *lines):
        return "\r\n".join([f"GET http://{HOST}:{self.service.port}/metrics HTTP/1.1", *lines, "", ""]).encode("latin-1")

    def test_two_host_headers(self):
        host = f"Host: {HOST}:{self.service.port}"
        for lines in ((host, host), (host, "Host: evil.example"), ("Host: evil.example", host), (host, "hOsT: evil.example")):
            with self.subTest(lines=lines):
                self.assert_refused(self.raw(self.head(*lines, f"Authorization: {KUMA_AUTH}")), 400)

    def test_a_host_header_that_differs_or_is_missing(self):
        self.assert_refused(self.request(host="evil.example"), 400)
        self.assert_refused(self.raw(self.head(f"Authorization: {KUMA_AUTH}")), 400)

    def test_header_lines_that_programs_read_differently(self):
        for line in ("X : y", " folded: yes", "\tfolded", "no-colon", "X: a\nAuthorization: b", "X: a\rY: b", "X: a\0b", ": empty",
                     f"Authorization: {KUMA_AUTH}", "Content-Length: 0\r\nContent-Length: 5", "Content-Length: +1",
                     "Content-Length: 1, 1", "Content-Length: -1", "Content-Length: 0x1", "Accept: a\r\nAccept: b"):
            with self.subTest(line=line):
                self.assert_refused(self.request(headers=(line,)), 400)

    def test_a_request_line_that_programs_read_differently(self):
        target = f"http://{HOST}:{self.service.port}/metrics"
        ending = f"\r\nHost: {HOST}:{self.service.port}\r\nAuthorization: {KUMA_AUTH}\r\n\r\n"
        for line in (f"GET {target} HTTP/1.0", f"GET  {target} HTTP/1.1", f"GET\t{target} HTTP/1.1", f"GET {target}", f"\r\nGET {target} HTTP/1.1",
                     f"get {target} HTTP/1.1", f"GET {target} HTTP/1.1 x", f"GET {target}\n HTTP/1.1"):
            with self.subTest(line=line):
                self.assert_refused(self.raw((line + ending).encode()), 400)

    def test_chunked_bodies(self):
        chunked = b"5\r\nhello\r\n0\r\n\r\n"
        for headers in (("Transfer-Encoding: chunked",), ("Transfer-Encoding: chunked", "Content-Length: 5"),
                        ("transfer-encoding: xchunked",), ("Transfer-Encoding: identity",)):
            with self.subTest(headers=headers):
                answer = self.cloud(method="PUT", headers=headers, body=chunked)
                self.assert_refused(answer, 400)
                self.assertIn(b"chunked bodies aren't taken", answer)

    def test_a_second_request_behind_the_first(self):
        second = f"GET http://{HOST}:{self.service.port}/admin HTTP/1.1\r\nHost: {HOST}\r\n\r\n".encode()
        self.assert_refused(self.request(body=second), 400)

    def test_a_head_that_never_ends(self):
        self.assert_refused(self.request(headers=[f"X-{number}: {'a' * 1000}" for number in range(60)]), 400)


class NeverGivesTheKeyBack(World):
    def assert_no_key(self, data, *keys):
        for secret in keys or (KUMA_KEY,):
            for text in (secret, base64.b64encode(f":{secret}".encode()).decode(), base64.b64encode(secret.encode()).decode(),
                         urllib.parse.quote(secret, safe=""), json.dumps(secret)[1:-1], html.escape(secret)):
                self.assertNotIn(text.encode(), data)

    def test_an_echo_of_the_request(self):
        def echo(handler):
            handler.send_back(400, json.dumps(dict(handler.headers.items())).encode() + KUMA_KEY.encode(),
                              [("ETag", KUMA_KEY), ("Set-Cookie", "session=signed-in"), ("X-Echo", KUMA_KEY)])
        self.service.reply = echo
        answer = self.request()
        self.assertTrue(answer.startswith(b"HTTP/1.1 400 "))
        self.assertIn(b"Authorization", answer)
        self.assert_no_key(answer)
        self.assertNotIn(b"Cookie", answer)
        self.assertNotIn(b"X-Echo", answer)

    def test_an_odd_key_in_every_common_spelling(self):
        spellings = [CLOUD_KEY, urllib.parse.quote(CLOUD_KEY), urllib.parse.quote(CLOUD_KEY, safe=""), urllib.parse.quote_plus(CLOUD_KEY),
                     json.dumps(CLOUD_KEY)[1:-1], html.escape(CLOUD_KEY), base64.b64encode(CLOUD_KEY.encode()).decode(),
                     CLOUD_KEY.encode().hex(), base64.b64encode(f"arty:{CLOUD_KEY}".encode()).decode()]
        self.service.reply = lambda handler: handler.send_back(200, "|".join(spellings).encode())
        body = self.cloud().partition(b"\r\n\r\n")[2]
        self.assertEqual(body, "|".join("*" * len(text.encode()) for text in spellings).encode())

    def all_keys(self):
        self.settings |= {"PVE_URL": f"http://{HOST}:{self.service.port}", "PVE_TOKEN": PVE_KEY}
        keys = {key.name: key for key in key_proxy.made_keys(self.settings, PLACEHOLDERS, None)}
        return ((keys["UPTIME_KUMA_API_KEY"], KUMA_KEY), (keys["PVE_TOKEN"], PVE_KEY), (keys["PVE_TOKEN"], PVE_SECRET_PART),
                (keys["NEXTCLOUD_APP_PASSWORD"], CLOUD_KEY))

    def test_a_key_in_disguise_wherever_the_answer_is_cut(self):
        for key, secret in self.all_keys():
            for name, disguised in disguises(secret).items():
                with self.subTest(key=key.name, disguise=name):
                    whole = b"<" + disguised + b">"
                    masked = key_proxy.masked(key, whole)
                    self.assertEqual((masked.replace(b"*", b""), len(masked)), (b"<>", len(whole)))
                    for cut in range(len(whole) + 1):
                        self.assertEqual(b"".join(key_proxy.masked_parts(key, [whole[:cut], whole[cut:]])), masked)

    def test_the_longest_way_to_write_a_secret_wherever_the_answer_is_cut(self):
        for key, _ in self.all_keys():
            credentials = key.real_header.partition(" ")[2] or key.real_header
            longest = disguises(credentials)["JSON numbers"]
            self.assertEqual(len(longest), key.longest_secret)
            for cut in range(len(longest) + 1):
                with self.subTest(key=key.name, cut=cut):
                    self.assertEqual(b"".join(key_proxy.masked_parts(key, [longest[:cut], longest[cut:]])), b"*" * len(longest))

    def test_a_key_is_never_shown_in_part_however_much_follows_it(self):
        for key, secret in self.all_keys():
            said = secret.encode()
            for letters_after in range(key.longest_secret + len(said) + 2):
                with self.subTest(key=key.name, letters_after=letters_after):
                    parts = [b"<" + said + b"." * letters_after, b">"]
                    self.assertEqual(b"".join(key_proxy.masked_parts(key, parts)), b"<" + b"*" * len(said) + b"." * letters_after + b">")

    def test_every_letter_of_a_longer_base64_text_that_holds_only_the_key(self):
        secret = b"madeUp?>?>~~odd>>??kilo"
        pattern, _ = key_proxy.secret_pattern(secret.decode(), secret.decode())
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            for before in (b"", b"x", b"xy"):
                for after in (b"", b"\x80", b"\xff", b"\xff\xff", b"\xff\xff\xff"):
                    with self.subTest(encode=encode.__name__, before=before, after=after):
                        text = encode(before + secret + after)
                        first, last = -(-len(before) * 8 // 6), -(-(len(before) + len(secret)) * 8 // 6)
                        masked = pattern.sub(lambda found: b"*" * len(found[0]), text)
                        self.assertEqual(masked[first:last], b"*" * (last - first))
                        self.assertTrue(after or b"=" not in masked)

    def test_the_length_to_hold_back_covers_the_padding_and_the_separators(self):
        for size in range(key_proxy.FEWEST_KEY_CHARS, 2 * key_proxy.FEWEST_KEY_CHARS):
            data = b"k" * size
            with self.subTest(size=size):
                self.assertGreaterEqual(key_proxy.in_base64(data, 0)[1], len(base64.b64encode(data)))
                self.assertGreaterEqual(key_proxy.in_base32(data, 0)[1], len(base64.b32encode(data)))
                self.assertEqual(key_proxy.in_hex(data)[1], len(data.hex(":")))

    def test_a_key_in_disguise_through_the_whole_proxy(self):
        said = b"|".join(disguises(KUMA_KEY).values())
        self.service.reply = lambda handler: handler.send_back(200, said, [("ETag", KUMA_KEY.encode().hex().upper())])
        head, _, body = self.request().partition(b"\r\n\r\n")
        self.assertIn(b"*" * len(KUMA_KEY.encode().hex()), head)
        self.assertEqual((len(body), body.replace(b"*", b"").strip(b"|")), (len(said), b""), body)

    def test_an_echo_cut_into_single_letters(self):
        def trickle(handler):
            handler.send_response(200)
            handler.send_header("Transfer-Encoding", "chunked")
            handler.end_headers()
            for letter in f"before {KUMA_KEY} after".encode():
                handler.wfile.write(b"1\r\n%c\r\n" % letter)
                handler.wfile.flush()
            handler.wfile.write(b"0\r\n\r\n")
        self.service.reply = trickle
        answer = self.request()
        self.assert_no_key(answer)
        self.assertIn(b"after", answer)
        self.assertTrue(answer.endswith(b"0\r\n\r\n"))

    def test_the_secret_half_of_a_proxmox_token(self):
        pattern, _ = key_proxy.secret_pattern(PVE_KEY, f"PVEAPIToken={PVE_KEY}")
        self.assertEqual(pattern.sub(b"", f"<{PVE_SECRET_PART}><{PVE_KEY}>".encode()), b"<><>")

    def test_a_packed_answer(self):
        self.service.reply = lambda handler: handler.send_back(200, b"packed", [("Content-Encoding", "gzip")])
        self.assertTrue(self.request().startswith(b"HTTP/1.1 502 "))

    def test_an_answer_with_any_encoding_that_can_t_be_looked_into(self):
        packed = gzip.compress(KUMA_KEY.encode())
        for lines in (("Transfer-Encoding: gzip, chunked",), ("Transfer-Encoding: gzip", "Transfer-Encoding: chunked"),
                      ("Transfer-Encoding: chunked", "Transfer-Encoding: gzip"), ("Transfer-Encoding: gzip",),
                      ("Transfer-Encoding: x-made-up",), ("Transfer-Encoding: chunked", "Content-Encoding: br"),
                      ("Content-Encoding: identity", "Content-Encoding: gzip"), ("Content-Encoding: identity, gzip",)):
            with self.subTest(lines=lines):
                answer = "\r\n".join(["HTTP/1.1 200 OK", *lines, "Connection: close", "", ""]).encode()
                body = b"%x\r\n%b\r\n0\r\n\r\n" % (len(packed), packed) if "chunked" in str(lines) else packed

                def reply(handler, sent=answer + body):
                    handler.wfile.write(sent)
                    handler.close_connection = True
                self.service.reply = reply
                received = self.request()
                self.assertTrue(received.startswith(b"HTTP/1.1 502 "), received)
                self.assertNotIn(packed, received)

    def test_the_service_is_asked_for_a_plain_answer(self):
        self.request(headers=("Accept-Encoding: gzip", "TE: gzip"))
        headers = self.service.seen[0][2]
        self.assertEqual((headers["Accept-Encoding"], headers.get("TE")), ("identity", None))

    def test_a_redirect_is_handed_back_without_following_it_or_the_key(self):
        other = self.new_service()
        self.service.reply = lambda handler: handler.send_back(302, b"", [("Location", f"http://{HOST}:{other.port}/?k={KUMA_KEY}")])
        answer = self.request()
        self.assertTrue(answer.startswith(b"HTTP/1.1 302 "))
        self.assertIn(b"Location: ", answer.title())
        self.assert_no_key(answer)
        self.assertEqual(other.seen, [])

    def test_errors(self):
        self.service.reply = lambda handler: handler.wfile.write(f"{KUMA_KEY} nonsense\r\n\r\n".encode())
        answer = self.request()
        self.assertTrue(answer.startswith(b"HTTP/1.1 502 "), answer)
        self.assert_no_key(answer)

    def test_the_log(self):
        self.request(f"http://{HOST}:{self.service.port}/metrics?word=private")
        self.cloud("/x")
        self.request("http://evil.example/metrics\u00e9")
        self.request("http://evil.example/metrics?word=private")
        self.asking_tool = OTHER_TOOL
        self.request()
        self.asking_tool = "stranger"
        self.request()
        text = self.settled_log(6)
        first = text.splitlines()[0]
        self.assertRegex(first, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
        self.assertIn(f"tool=homelab method=GET host=http://{HOST}:{self.service.port} path=/metrics status=200", first)
        self.assertRegex(first, r"received_bytes=[1-9]")
        self.assertNotIn("private", text)
        for part in ("host=http://evil.example:80", "tool=workspace", "tool=unknown", "refused="):
            self.assertIn(part, text)
        self.assert_no_key(text.encode(), KUMA_KEY, CLOUD_KEY)
        self.assertNotIn(KUMA_PLACEHOLDER, text)
        self.assertEqual(stat.S_IMODE(self.log_file.stat().st_mode), 0o600)

    def test_the_log_is_limited_in_size(self):
        handler = key_proxy.request_log.handlers[-1]
        self.assertEqual(handler.maxBytes, 1024 * 1024)
        with unittest.mock.patch.object(handler, "maxBytes", 2000):
            for _ in range(200):
                key_proxy.note(key_proxy.Entry(path="/" + "x" * 5000))
        files = sorted(self.folder.glob("requests.log*"))
        self.assertEqual(len(files), key_proxy.LOG_FILES_KEPT + 1)
        self.assertLess(sum(file.stat().st_size for file in files), 2000 * (key_proxy.LOG_FILES_KEPT + 1))
        self.assertEqual({stat.S_IMODE(file.stat().st_mode) for file in files}, {0o600})

    def test_the_key_isn_t_in_what_a_key_shows_of_itself(self):
        key = key_proxy.made_keys(self.settings, PLACEHOLDERS, None)[0]
        self.assert_no_key(repr(key).encode())


class UnderLoad(World):
    def test_many_requests_at_once(self):
        self.start()
        with ThreadPoolExecutor(MANY) as pool:
            answers = list(pool.map(lambda number: self.request(), range(MANY)))
        self.assertEqual([answer[:12] for answer in answers], [b"HTTP/1.1 200"] * MANY)
        self.assertEqual({basic_credentials(headers["Authorization"]) for _, _, headers, _ in self.service.seen}, {f":{KUMA_KEY}"})
        self.assertEqual(len(self.service.seen), MANY)

    def test_a_slow_client_is_cut_off_and_others_go_on(self):
        self.start()
        self.enterContext(unittest.mock.patch.object(key_proxy, "HEAD_SECONDS", 0.6))
        slow = self.connected()
        started = time.monotonic()
        stop = threading.Event()

        def trickle():
            with contextlib.suppress(OSError):
                while not stop.wait(0.05):
                    slow.sendall(b"G")
        threading.Thread(target=trickle, daemon=True).start()
        self.assertIn(b"200 OK", self.request())
        answer = self.all_of(slow)
        stop.set()
        self.assertTrue(answer.startswith(b"HTTP/1.1 408 "), answer)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_slow_body_is_cut_off(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "IDLE_SECONDS", 0.3))
        started = time.monotonic()
        answer = self.cloud("/Arty/notes.txt", method="PUT", headers=("Content-Length: 10",), body=b"abc")
        self.assertTrue(answer.startswith(b"HTTP/1.1 408 "), answer)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_body_that_keeps_trickling_is_cut_off(self):
        self.start()
        self.enterContext(unittest.mock.patch.object(key_proxy, "REQUEST_MOST_SECONDS", 0.6))
        connection, stop = self.connected(), threading.Event()
        self.addCleanup(stop.set)
        origin = f"{HOST}:{self.service.port}"
        connection.sendall((f"PUT http://{origin}{CLOUD_FILES}/Arty/a HTTP/1.1\r\nHost: {origin}\r\nContent-Length: 100000\r\n"
                            f"Authorization: {key_proxy.basic('arty', CLOUD_PLACEHOLDER)}\r\n\r\n").encode())

        def trickle():
            with contextlib.suppress(OSError):
                while not stop.wait(0.05):
                    connection.sendall(b"x")
        threading.Thread(target=trickle, daemon=True).start()
        connection.settimeout(5)
        self.assertTrue(self.all_of(connection).startswith(b"HTTP/1.1 408 "))

    def test_an_answer_that_keeps_trickling_is_cut_off(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "REQUEST_MOST_SECONDS", 0.6))
        stop = threading.Event()
        self.addCleanup(stop.set)

        def trickle(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "100000")
            handler.end_headers()
            for _ in range(100):
                if stop.wait(0.05):
                    return
                handler.wfile.write(b"x")
        self.service.reply = trickle
        started = time.monotonic()
        self.request()
        self.assertLess(time.monotonic() - started, 4)

    def test_an_answer_whose_beginning_keeps_trickling_is_cut_off(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "ANSWER_SECONDS", 0.4))
        for start, piece in ((b"", b"HTTP/1.1 100 Continue\r\n\r\n"), (b"HTTP/1.1 200 OK\r\n", b"X-More: 1\r\n"), (b"HTTP/1.1 200 ", b"O")):
            with self.subTest(piece=piece):
                def trickle(handler, start=start, piece=piece):
                    with contextlib.suppress(OSError):
                        handler.wfile.write(start)
                        for _ in range(100):
                            handler.wfile.write(piece)
                            time.sleep(0.05)
                    handler.close_connection = True
                self.service.reply = trickle
                started = time.monotonic()
                answer = self.request()
                self.assertTrue(answer.startswith(b"HTTP/1.1 502 "), answer)
                self.assertIn(b"took too long to answer", answer)
                self.assertLess(time.monotonic() - started, 4)

    def test_an_answer_whose_chunk_line_keeps_trickling_is_cut_off(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "REQUEST_MOST_SECONDS", 0.6))

        def trickle(handler):
            with contextlib.suppress(OSError):
                handler.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1;")
                for _ in range(100):
                    handler.wfile.write(b"x")
                    time.sleep(0.05)
            handler.close_connection = True
        self.service.reply = trickle
        started = time.monotonic()
        self.request()
        self.assertLess(time.monotonic() - started, 4)

    def test_a_body_may_take_longer_than_the_beginning(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "ANSWER_SECONDS", 0.5))

        def steady(handler):
            handler.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\n")
            for _ in range(20):
                handler.wfile.write(b"x")
                time.sleep(0.05)
        self.service.reply = steady
        self.assertTrue(self.request().endswith(b"\r\n\r\n" + b"x" * 20))

    def test_an_answer_that_stops_early_isn_t_passed_off_as_whole(self):
        for headers, sent, ending in ((("Content-Length", "1000"), b"half", b""), (("Transfer-Encoding", "chunked"), b"4\r\nhalf\r\n", b"0\r\n\r\n")):
            with self.subTest(headers=headers):
                self.log_file.write_text("")

                def stop_early(handler, header=headers, body=sent):
                    handler.send_response(200)
                    handler.send_header(*header)
                    handler.end_headers()
                    handler.wfile.write(body)
                    handler.close_connection = True
                self.service.reply = stop_early
                head, _, body = self.request().partition(b"\r\n\r\n")
                self.assertTrue(head.startswith(b"HTTP/1.1 200 "))
                self.assertFalse(ending and body.endswith(ending), body)
                self.assertRegex(self.settled_log(1), 'refused="(the service stopped in the middle|the connection broke)')

    def test_when_every_place_is_taken_the_next_one_is_told(self):
        self.enterContext(unittest.mock.patch.object(key_proxy, "MOST_CONNECTIONS", 1))
        self.enterContext(unittest.mock.patch.object(key_proxy, "QUEUE_SECONDS", 0.1))
        self.start()
        self.connected()
        self.assertTrue(self.request().startswith(b"HTTP/1.1 503 "))


class Settings(World):
    def refusal(self, **changed):
        with self.assertRaises((key_proxy.SettingsError, key_proxy.BadRequest)) as caught:
            key_proxy.made_keys({**self.settings, **changed}, PLACEHOLDERS, None)
        return str(caught.exception)

    def test_plain_http_only_for_addresses_the_owner_named(self):
        said = self.refusal(**{key_proxy.PLAIN_HTTP_SETTING: ""})
        self.assertIn("plain http", said)
        self.assertIn(f"{key_proxy.PLAIN_HTTP_SETTING}=http://{HOST}:{self.service.port}", said)
        self.refusal(**{key_proxy.PLAIN_HTTP_SETTING: f"http://{HOST}:1"})

    def test_a_key_that_can_t_be_used_is_named_and_never_shown(self):
        for key in ("short", "with\x07bell-character"):
            with self.subTest(key=key):
                said = self.refusal(UPTIME_KUMA_API_KEY=key)
                self.assertIn("UPTIME_KUMA_API_KEY", said)
                self.assertNotIn(key, said)

    def test_a_guest_number_that_isn_t_one_is_refused(self):
        proxmox = {"PVE_URL": f"http://{HOST}:{self.service.port}", "PVE_TOKEN": PVE_KEY}
        for name in ("DESKTOP_VMID", "ARTY_VMID"):
            with self.subTest(name=name):
                self.assertIn(name, self.refusal(**proxmox, **{name: "10[0-9]"}))

    def test_a_key_with_no_placeholder_is_refused(self):
        with self.assertRaises(key_proxy.SettingsError):
            key_proxy.made_keys(self.settings, {**PLACEHOLDERS, "UPTIME_KUMA_API_KEY": KUMA_KEY}, None)

    def test_an_address_with_a_user_name_or_a_trick_is_refused(self):
        for address in ("https://user:pw@status.example.org", "https://status.example.org/a/../b", "status.example.org",
                        "ftp://status.example.org", "https://status.example.org?x=1", "https://status.example.org:99999"):
            with self.subTest(address=address):
                self.refusal(UPTIME_KUMA_URL=address)

    def test_a_service_under_a_folder_keeps_that_folder(self):
        self.settings["NEXTCLOUD_URL"] += "/cloud/"
        self.assert_refused(self.cloud(), 403)
        answer = self.request(f"http://{HOST}:{self.service.port}/cloud{CLOUD_FILES}/a", authorization=key_proxy.basic("arty", CLOUD_PLACEHOLDER))
        self.assertIn(b"200 OK", answer)

    def test_settings_are_read_the_way_the_tool_reads_them(self):
        text = "# A=1\nA=\"two words\"\nA=later\n B = 'x=y' \nnothing\n=z\n"
        self.assertEqual(key_proxy.settings_in(text), {"A": "two words", "B": "x=y"})


class OverTls(World):
    def certificate(self, name):
        made = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={name}",
                               "-addext", f"subjectAltName={name}", "-keyout", str(self.folder / "tls.key"),
                               "-out", str(self.folder / "tls.pem")], capture_output=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.folder / "tls.pem", self.folder / "tls.key")
        return context

    def ask_proxmox(self, certificate_name, ca_name):
        proxmox = self.new_service(self.certificate(certificate_name))
        self.settings = {"PVE_URL": f"https://{HOST}:{proxmox.port}", "PVE_TOKEN": PVE_KEY}
        if ca_name:
            self.start(self.folder / ca_name)
        answer = self.request(f"https://{HOST}:{proxmox.port}/api2/json/cluster/resources", authorization=f"PVEAPIToken={PVE_PLACEHOLDER}")
        return answer, proxmox.seen

    def test_the_key_goes_to_the_service_with_the_right_certificate(self):
        answer, seen = self.ask_proxmox(f"IP:{HOST}", "tls.pem")
        self.assertIn(b"200 OK", answer)
        self.assertEqual(seen[0][2]["Authorization"], f"PVEAPIToken={PVE_KEY}")

    def test_the_key_never_goes_to_a_certificate_for_another_name(self):
        answer, seen = self.ask_proxmox("DNS:other.example", "tls.pem")
        self.assertTrue(answer.startswith(b"HTTP/1.1 502 "), answer)
        self.assertEqual(seen, [])

    def test_a_missing_certificate_file_stops_the_start(self):
        self.settings = {"PVE_URL": "https://192.0.2.1:8006", "PVE_TOKEN": PVE_KEY}
        with self.assertRaisesRegex(key_proxy.SettingsError, "certificate file"):
            key_proxy.made_keys(self.settings, PLACEHOLDERS, self.folder / "missing.pem")


class AsItsOwnProgram(World):
    def launch(self):
        (self.folder / "keys.env").write_text("".join(f"{name}={value}\n" for name, value in self.settings.items()))
        (self.folder / "placeholders.env").write_text("".join(f"{name}={value}\n" for name, value in PLACEHOLDERS.items()))
        account = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
        program = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import key_proxy; "
                   "key_proxy.ACCOUNTS = {key_proxy.HOMELAB: sys.argv.pop(1)}; sys.exit(key_proxy.main())")
        running = subprocess.Popen([sys.executable, "-c", program, str(HUB_FOLDER), account, "--keys", str(self.folder / "keys.env"),
                                    "--placeholders", str(self.folder / "placeholders.env"), "--socket", str(self.socket_path),
                                    "--log", str(self.log_file)], stderr=subprocess.PIPE, text=True)
        self.addCleanup(running.stderr.close)
        self.addCleanup(running.wait)
        self.addCleanup(running.kill)
        self.proxy = running
        return running

    def wait_until_up(self):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as probe:
                probe.connect(str(self.socket_path))
                return
            time.sleep(0.05)
        self.fail("the key proxy didn't start")

    def homelab(self, expression, **environment):
        stub = self.folder / "stub" / "mcp" / "server"
        stub.mkdir(parents=True, exist_ok=True)
        for package in (stub.parent, stub):
            (package / "__init__.py").touch()
        (stub / "fastmcp.py").write_text(STUB_MCP)
        placeholders = self.folder / "homelab.env"
        settings = {**self.settings, **PLACEHOLDERS}
        placeholders.write_text("".join(f"{name}={value}\n" for name, value in settings.items()))
        env = {"PATH": os.environ["PATH"], "HOMELAB_ENV": str(placeholders), "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONPATH": f"{self.folder / 'stub'}{os.pathsep}{REPO / 'mcp'}", "KEY_PROXY_SOCKET": str(self.socket_path), **environment}
        done = subprocess.run([sys.executable, "-c", f"import homelab_server as homelab; print({expression})"], env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_homelab_tools_work_through_it_without_a_real_key(self):
        self.launch()
        self.wait_until_up()
        self.assertIn("web: up", self.homelab("homelab.service_status()"))
        self.assertEqual(basic_credentials(self.service.seen[0][2]["Authorization"]), f":{KUMA_KEY}")
        self.homelab("homelab._dav('PUT', homelab._dav_path('Arty/a b.txt'), b'hello')")
        method, path, headers, body = self.service.seen[1]
        self.assertEqual((method, path, body), ("PUT", f"{CLOUD_FILES}/Arty/a%20b.txt", b"hello"))
        self.assertEqual(basic_credentials(headers["Authorization"]), f"arty:{CLOUD_KEY}")

    def test_every_call_of_every_homelab_tool_passes(self):
        address = f"http://{HOST}:{self.service.port}"
        self.settings |= {"PVE_URL": address, "PVE_TOKEN": PVE_KEY, "MEDIA_SERVER_URL": address, "MEDIA_SERVER_KEY": MEDIA_KEY,
                          "MEDIA_REQUEST_URL": address, "MEDIA_REQUEST_KEY": REQUEST_KEY}
        self.service.reply = HomelabServices()
        self.launch()
        self.wait_until_up()
        (self.folder / "stub").mkdir()
        (self.folder / "stub" / "walk.py").write_text(WALK)
        told = json.loads(self.homelab("__import__('walk').every_tool(homelab)"))
        self.assertEqual(told["never_reached"], [])
        self.assertNotIn("the key proxy", "\n".join(told["said"]))
        sent = {path.partition("?")[0]: headers for _, path, headers, _ in self.service.seen}
        self.assertEqual(sent["/Items"]["Authorization"], f'MediaBrowser Token="{MEDIA_KEY}"')
        self.assertEqual((sent["/api/v1/search"]["X-Api-Key"], sent["/api/v1/search"].get("Authorization")), (REQUEST_KEY, None))
        self.assertNotIn("X-Api-Key", sent["/Items"])
        self.assertEqual({(method, path.partition("?")[0]) for method, path, _, _ in self.service.seen}, CALLS_OF_THE_TOOLS)

    def with_proxmox(self, **settings):
        self.settings |= {"PVE_URL": f"http://{HOST}:{self.service.port}", "PVE_TOKEN": PVE_KEY, "ARTY_VMID": "104", **settings}
        self.service.reply = HomelabServices()
        self.launch()
        self.wait_until_up()

    def posted(self):
        return [path for method, path, _, _ in self.service.seen if method == "POST"]

    def test_a_guest_is_shut_down_cleanly_once_homelab_plans_are_on(self):
        self.with_proxmox(HOMELAB_PLANS="on")
        self.assertIn("Asked Proxmox to stop files (108)", self.homelab("homelab.stop_guest(108)"))
        self.assertEqual(self.posted(), [f"{NODE}/qemu/108/status/shutdown"])

    def test_without_homelab_plans_the_proxy_refuses_to_shut_a_guest_down(self):
        self.with_proxmox()
        self.assertIn("Proxmox refused to stop 108", self.homelab("homelab.stop_guest(108)"))
        self.assertEqual(self.posted(), [])

    def test_artys_own_container_is_never_shut_down(self):
        self.with_proxmox(HOMELAB_PLANS="on")
        self.assertNotIn("Asked Proxmox", self.homelab("homelab.stop_guest(104)"))
        self.assertEqual(self.posted(), [])

    def test_what_a_plan_checks_is_told_as_json(self):
        self.with_proxmox(HOMELAB_PLANS="on")
        guests = json.loads(self.homelab("homelab.plan_state('guests')"))["items"]
        self.assertEqual([(guest["vmid"], guest["kind"], guest["name"], guest["status"]) for guest in guests],
                         [(105, "VM", "desktop", "running"), (107, "CT", "web", "stopped"), (108, "VM", "files", "running")])
        self.assertEqual(json.loads(self.homelab("homelab.plan_state('desktop_snapshots')"))["items"],
                         [{"name": "arty_1"}, {"name": "arty_2"}, {"name": "arty_3"}])
        self.assertIn("kind must be one of", json.loads(self.homelab("homelab.plan_state('shell')"))["error"])

    def test_a_plan_sees_each_game_server_with_its_state(self):
        stand_ins = "homelab._puffer_servers = lambda: [{'id': 'ab12', 'name': 'blocks', 'port': 1}]; homelab._puffer_state = lambda server: 'running'"
        said = self.homelab(f"[exec({stand_ins!r}), homelab.plan_state('game_servers')][1]")
        self.assertEqual(json.loads(said)["items"], [{"id": "ab12", "name": "blocks", "status": "running"}])

    def with_stand_in_guests(self, expression):
        stand_ins = ("asked = []; guests = [{'vmid': 104, 'type': 'lxc', 'name': 'arty', 'status': 'running', 'node': 'pve1'}, "
                     "{'vmid': 108, 'type': 'qemu', 'name': 'files', 'status': 'running', 'node': 'pve1'}]\n"
                     "def pve(method, path, params=None):\n"
                     "    asked.append((method, path))\n"
                     "    return guests if path == '/cluster/resources' else {}\n"
                     "homelab._pve = pve")
        self.settings["ARTY_VMID"] = "104"
        return json.loads(self.homelab(f"[exec({stand_ins!r}, globals()), __import__('json').dumps({expression})][1]"))

    def test_the_tool_server_itself_never_touches_artys_own_container(self):
        said, asked = self.with_stand_in_guests("[[tool(104) for tool in (homelab.start_guest, homelab.restart_guest, homelab.stop_guest)], asked]")
        self.assertEqual((set(said), asked), ({"That's my own container; I won't restart myself."}, []))
        said, asked = self.with_stand_in_guests("[homelab.stop_guest(108), asked]")
        self.assertIn(["POST", "/nodes/pve1/qemu/108/status/shutdown"], asked)

    def test_a_plan_is_told_which_container_is_artys_own(self):
        guests = json.loads(self.with_stand_in_guests("homelab.plan_state('guests')"))["items"]
        self.assertEqual([(guest["vmid"], guest["own"]) for guest in guests], [(104, True), (108, False)])

    def test_a_list_that_could_not_be_read_is_an_error_and_not_an_empty_list(self):
        self.settings.pop("PVE_URL", None)
        for kind, service in (("guests", "Proxmox"), ("desktop_snapshots", "Proxmox"), ("game_servers", "PufferPanel")):
            with self.subTest(kind=kind):
                told = json.loads(self.homelab(f"homelab.plan_state({kind!r})"))
                self.assertEqual(set(told), {"error"})
                self.assertIn(f"{service} access isn't set up", told["error"])

    def test_the_tools_of_a_plan_are_only_offered_with_homelab_plans_on(self):
        for setting, offered in ((None, False), ("off", False), ("on", True)):
            self.settings.pop("HOMELAB_PLANS", None)
            self.settings |= {"HOMELAB_PLANS": setting} if setting else {}
            with self.subTest(setting=setting):
                self.assertEqual(self.homelab("homelab.plan_tools is homelab.mcp").strip(), str(offered))

    def test_a_tool_following_a_redirect_to_another_host_is_stopped(self):
        other = self.new_service()
        self.service.reply = lambda handler: handler.send_back(302, b"", [("Location", f"http://{HOST}:{other.port}/metrics")])
        self.launch()
        self.wait_until_up()
        self.assertIn("isn't meant for that address", self.homelab("homelab.service_status()"))
        self.assertEqual(other.seen, [])

    def test_a_missing_proxy_is_said_plainly_and_nothing_is_sent(self):
        said = self.homelab("homelab.service_status()")
        self.assertIn("the key proxy isn't running", said)
        self.assertIn("arty-key-proxy status", said)
        self.assertEqual(self.service.seen, [])

    def test_without_the_proxy_setting_the_tools_go_straight_to_the_service(self):
        self.assertIn("web: up", self.homelab("homelab.service_status()", KEY_PROXY_SOCKET=""))
        self.assertEqual(basic_credentials(self.service.seen[0][2]["Authorization"]), f":{KUMA_PLACEHOLDER}")

    def test_a_restart_in_the_middle(self):
        is_waiting, go_on = threading.Event(), threading.Event()
        self.addCleanup(go_on.set)

        def hang(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "1000")
            handler.end_headers()
            handler.wfile.write(b"monitor_status")
            is_waiting.set()
            go_on.wait(WAIT_SECONDS)
        self.service.reply = hang
        first = self.launch()
        self.wait_until_up()
        with ThreadPoolExecutor(1) as pool:
            cut = pool.submit(self.homelab, "homelab.service_status()")
            self.assertTrue(is_waiting.wait(WAIT_SECONDS))
            first.send_signal(signal.SIGTERM)
            self.assertEqual(first.wait(WAIT_SECONDS), 0)
            self.assertIn("the key proxy stopped in the middle", cut.result(WAIT_SECONDS))
        self.service.reply = None
        self.launch()
        self.wait_until_up()
        self.assertIn("web: up", self.homelab("homelab.service_status()"))

    def test_it_says_why_it_doesn_t_start_without_showing_a_key(self):
        self.settings["UPTIME_KUMA_URL"] = "http://192.0.2.7:3001"
        running = self.launch()
        self.assertEqual(running.wait(WAIT_SECONDS), 1)
        said = running.stderr.read()
        self.assertIn("UPTIME_KUMA_URL is plain http", said)
        self.assertNotIn(KUMA_KEY, said)


if __name__ == "__main__":
    unittest.main()
