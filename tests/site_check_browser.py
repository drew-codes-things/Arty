import http.server
import ipaddress
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "arty-pc"), str(ROOT / "hub"), str(ROOT / "apps" / "desktop" / "server"), str(ROOT / "tests")]

import site_browser  # noqa: E402
import site_check  # noqa: E402
import site_gate  # noqa: E402
import site_window  # noqa: E402
from process import cdp  # noqa: E402

SITE, OWN_APP, ELSEWHERE = "garden.test", "drive.test", "elsewhere.test"
START_SECONDS, LOOK_SECONDS = 30, 0.5
PUBLIC_ADDRESS, OUTSIDE_THE_TEST, SECURE_PORT = "9.9.9.9", "9.9.9.10", 443


def is_a_number(host: str) -> bool:
    try:
        return bool(ipaddress.ip_address(host))
    except ValueError:
        return False


class LocalSites(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Answers)
        self.pages: dict = {}
        self.asked: list = []
        self.secure = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        self.secure.pages, self.secure.asked, self.secure.daemon_threads = self.pages, self.asked, True
        self.secure.socket = site_gate.made_certificate().context.wrap_socket(self.secure.socket, server_side=True)
        self.secure_port = self.secure.server_port
        for server in (self, self.secure):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def close(self) -> None:
        for server in (self, self.secure):
            server.shutdown()
            server.server_close()

    def address(self, path: str = "", host: str = SITE) -> str:
        return f"http://{host}:{self.server_port}/{path}"


class Answers(http.server.BaseHTTPRequestHandler):
    def log_message(self, *arguments):
        pass

    def answer(self):
        host, path = self.headers["Host"].split(":")[0], self.path.lstrip("/")
        self.server.asked.append((self.command, host, path))
        status, body, *headers = self.server.pages.get(path.partition("?")[0], (404, "nothing here"))
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        if status in site_check.REDIRECTS:
            self.send_header("Location", body)
        if not any(name == "Content-Type" for name, _ in headers):
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        try:
            for part in [body.encode()] if isinstance(body, str) else body:
                self.wfile.write(part)
        except OSError:
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = answer


class Session:
    def __init__(self, connection, session_id: str):
        self.connection, self.session_id = connection, session_id
        self.handling = threading.local()
        self.is_gone = False
        connection.subscribe("Target.detachedFromTarget", self.left)

    def left(self, params, session_id) -> None:
        self.is_gone = self.is_gone or params.get("sessionId") == self.session_id

    def send(self, method: str, params: dict) -> dict:
        call_id = self.connection.send(method, params, self.session_id)
        if getattr(self.handling, "now", False):
            return {}
        ends = time.monotonic() + START_SECONDS
        while True:
            try:
                return self.connection.answer(call_id, method, LOOK_SECONDS)
            except cdp.CdpError as error:
                if self.is_gone or "in time" not in str(error) or time.monotonic() >= ends:
                    raise

    def on(self, event: str, handler) -> None:
        def handle(params, session_id):
            self.handling.now = True
            handler(params)
        self.connection.subscribe(event, handle)


class RealBrowser:
    def __init__(self, sites: LocalSites, more_arguments: tuple = ("--headless=new", "--disable-gpu")):
        self.sites, self.more_arguments = sites, more_arguments
        self.certificate = site_gate.made_certificate()
        self.dialled: list = []
        self.names: dict = {}
        self.bytes_saved = 0

    def resolve(self, host: str, port: int, *rest, **named) -> list:
        answers = self.names.get(host) or [host if is_a_number(host) else PUBLIC_ADDRESS if host.endswith(".test") else OUTSIDE_THE_TEST]
        address = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    def connect(self, address: tuple, timeout: float) -> socket.socket:
        if address[0] == OUTSIDE_THE_TEST:
            raise ConnectionRefusedError("only made-up sites answer in a test")
        self.dialled.append(address)
        port = self.sites.secure_port if address[1] == SECURE_PORT else self.sites.server_port
        return socket.create_connection(("127.0.0.1", port), timeout)

    def check(self, url: str, home: tuple | None = None, trusted=None, memory=None, **limits) -> dict:
        self.dialled.clear()
        places = site_gate.Places(None, home, self.resolve)
        with site_gate.Gate(places, self.certificate, trusted, self.connect) as self.gate, \
                site_window.GradingWindow(site_browser.find_browser(), self.gate, self.more_arguments, site_browser.stop_tree,
                                          memory or site_window.tree_memory) as self.window:
            return self.checked_in(self.window, url, limits)

    def saving(self, params: dict, session_id: str) -> None:
        self.bytes_saved = max(self.bytes_saved, params["receivedBytes"])

    def checked_in(self, window: site_window.GradingWindow, url: str, limits: dict) -> dict:
        connection = cdp.Connection(cdp.WebSocketTransport.connect(window.port, window.path))
        try:
            context = connection.call("Target.createBrowserContext")["browserContextId"]
            target = connection.call("Target.createTarget", {"url": "about:blank", "browserContextId": context})["targetId"]
            self.bytes_saved = 0
            connection.subscribe("Page.downloadProgress", self.saving)
            session = connection.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            tab = site_check.Tab(Session(connection, session), lambda milliseconds: time.sleep(milliseconds / 1000), window.close,
                                 (cdp.CdpError, OSError), self.gate, lambda asked: OWN_APP in asked, window.trouble)
            return site_check.SiteCheck(tab, url, **limits).grade()
        finally:
            connection.close()
