import contextlib
import gzip
import html
import itertools
import json
import os
import socket
import ssl
import struct
import sys
import threading
import time
import tracemalloc
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import site_browser  # noqa: E402
from site_check_browser import LocalSites, PUBLIC_ADDRESS, RealBrowser, site_check, site_gate, site_window  # noqa: E402

try:
    import psutil
except ImportError:
    psutil = None

HEAD = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Made up</title></head><body><p id="out">Hello</p>'
ROUTER = HEAD + '<button onclick="fetch(\'/restart\')">Restart router</button></body></html>'
SCRIPT = ("Content-Type", "text/javascript")
SENDS_IN_A_WORKER = """
const tell = () => Promise.allSettled([fetch('/from-WHO', {method: 'POST', body: 'x'}), fetch('/read-by-WHO')]);
globalThis.onconnect = tell;
globalThis.onmessage = tell;
globalThis.oninstall = event => event.waitUntil(tell());
"""
SENDS_IN_A_FRAME = """<script>fetch('/from-frame', {method: 'POST', body: 'x'}); navigator.sendBeacon('/beacon-from-frame', 'x'); fetch('/read-by-frame');
new WebSocket('wss://' + location.host + '/live-from-frame');</script>"""
ALL_KINDS = HEAD + """<iframe src="https://other.test/frame"></iframe><script>
new SharedWorker('/shared.js').port.start();
new Worker('/worker.js').postMessage('go');
navigator.serviceWorker.register('/sw.js').then(() => fetch('/installed'), () => fetch('/not-installed'));</script></body></html>"""
OPENS_AND_SENDS = HEAD + """<button id="b">Show more</button><script>document.getElementById('b').addEventListener('click', () => {
const form = document.createElement('form');
Object.assign(form, {method: 'post', action: '/save', target: '_blank'});
document.body.append(form);
document.getElementById('out').textContent = 'changed';
form.submit(); });</script></body></html>"""
SAVES_A_FILE = HEAD + """<button id="b">Show more</button><script>document.getElementById('b').addEventListener('click', () => {
const link = document.createElement('a');
Object.assign(link, {href: URL.createObjectURL(new Blob(['x'])), download: 'left-behind.txt'});
document.body.append(link);
link.click(); });</script></body></html>"""
OPENS_A_WINDOW = SAVES_A_FILE.replace("{href: URL.createObjectURL(new Blob(['x'])), download: 'left-behind.txt'}", "{href: '/more', target: '_blank'}")
MANY_BUTTONS = HEAD + "".join(f'<button onclick="fetch(\'/pressed\'); out.textContent = {number}">Show {word}</button>'
                              for number, word in enumerate(("one", "two", "three", "four", "five", "six"))) + "</body></html>"
GREEDY = HEAD + """<button id="b">Show more</button><script>document.getElementById('b').addEventListener('click', () => {
globalThis.kept = Array.from({length: 24}, () => new Uint8Array(50 * 1024 * 1024).fill(7)); });</script></body></html>"""
ROUND_THE_GATE = """<script>try { const call = new RTCPeerConnection({iceServers: [{urls: 'stun:127.0.0.1:PORT'}]});
call.createDataChannel('x'); call.createOffer().then(offer => call.setLocalDescription(offer)); } catch (error) { fetch('/no-calls'); }
new WebTransport('https://127.0.0.1:PORT/').ready.catch(() => fetch('/tried-both')); </script>"""
TRIES_A_CALL = """<script>(() => { let can = 'no-calls-in-';
try { new RTCPeerConnection(); can = 'calls-in-'; } catch (error) { can = 'no-calls-in-'; }
fetch('https://garden.test/' + can + 'WHO', {mode: 'no-cors'}); })();</script>"""
FRAMES = HEAD + TRIES_A_CALL.replace("WHO", "page") + """<iframe src="/same"></iframe><iframe src="https://other.test/other"></iframe>
<iframe srcdoc="TEXT"></iframe><iframe src="data:text/html,DATA"></iframe>
<script type="speculationrules">{"prerender": [{"urls": ["/ahead"], "eagerness": "immediate"}]}</script></body></html>"""
WAITS_THEN_SENDS = HEAD + """<button id="b">Show more</button><script>const other = new SharedWorker('/quiet.js');
document.getElementById('b').addEventListener('click', () => { document.getElementById('out').textContent = 'changed'; other.port.postMessage('go'); });
</script></body></html>"""
SENDS_WHEN_TOLD = "onconnect = event => { event.ports[0].onmessage = () => fetch('/from-shared', {method: 'POST', body: 'x'}); };"
WHOLE_PAGE = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi"
PATIENCE_SECONDS = 10
LOOKUP_SECONDS = 6
MOST_ANSWER_BYTES = 8 * site_gate.MEGABYTE
MOST_READ_BYTES = 64 * site_gate.MEGABYTE
MOST_GATE_MEMORY = 3 * site_gate.MEGABYTE
HOME = "192.168.7.20"


def used_memory(root: int) -> int:
    if psutil is None:
        return site_window.tree_memory(root)
    total = 0
    for process in [psutil.Process(root), *psutil.Process(root).children(recursive=True)]:
        try:
            total += process.memory_info().vms if sys.platform == "win32" else 0
        except psutil.NoSuchProcess:
            continue
    return total or site_window.tree_memory(root)


def forever(start: bytes, part: bytes):
    yield start
    yield from itertools.repeat(part * max(1, 65536 // len(part)))


def whole_answer(connection: socket.socket) -> bytes:
    answer = bytearray()
    while part := connection.recv(65536):
        answer += part
        if len(answer) > MOST_ANSWER_BYTES:
            raise AssertionError(f"the gate passed on more than {MOST_ANSWER_BYTES} bytes")
    return bytes(answer)


class RawSite:
    def __init__(self, talk):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.sent, self.has_ended = 0, threading.Event()
        threading.Thread(target=self.answer, args=(talk,), daemon=True).start()

    def answer(self, talk) -> None:
        with contextlib.suppress(OSError), self.listener.accept()[0] as line:
            line.settimeout(PATIENCE_SECONDS)
            line.recv(65536)
            for part in talk:
                line.sendall(part)
                self.sent += len(part)
            while line.recv(65536):
                continue
        self.has_ended.set()

    def connect(self, place: tuple, seconds: float) -> socket.socket:
        return socket.create_connection(self.listener.getsockname(), seconds)


class Sites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sites = LocalSites()
        cls.addClassCleanup(cls.sites.close)
        cls.browser = RealBrowser(cls.sites)
        cls.anyone = ssl._create_unverified_context()

    def setUp(self):
        self.sites.pages.clear()
        self.sites.asked.clear()
        self.browser.names.clear()

    def paths(self, method: str) -> set:
        return {path for asked, _, path in self.sites.asked if asked == method}

    def reached(self) -> set:
        return {address for address, _ in self.browser.dialled}


@unittest.skipUnless(site_browser.find_browser(), "no Chrome, Chromium or Edge here")
class InARealBrowser(Sites):
    def check(self, page: str, url: str = "http://garden.test/", **named) -> dict:
        self.sites.pages[""] = (200, page)
        return self.browser.check(url, **named)

    def test_a_page_that_goes_on_to_the_home_network_is_not_graded_or_pressed(self):
        for name, answer in (("redirect", (302, "http://192.168.7.1/")), ("script", (200, "<script>location = 'http://192.168.7.1/'</script>")),
                             ("name", (302, "http://sneaky.test/"))):
            with self.subTest(name):
                self.browser.names["sneaky.test"] = ["127.0.0.1"]
                self.sites.pages.update({"": (200, ROUTER), "start": answer})
                report = self.browser.check("http://garden.test/start")
                self.assertEqual(self.reached(), {PUBLIC_ADDRESS})
                self.assertEqual((report["tried"], report["works"], report["looks"]), ([], None, None))
                self.assertIn("home network", report["problem"])

    def test_frames_and_pictures_reach_no_private_address(self):
        self.browser.names.update({"inside.test": ["127.0.0.1"], "swaps.test": [PUBLIC_ADDRESS, "192.168.7.1"]})
        parts = "".join(f'<iframe src="http://{host}/{number}"></iframe><img src="http://{host}/p{number}">' for number, host in enumerate(
            ("192.168.7.1", "10.0.0.5", "169.254.169.254", "127.0.0.1", "localhost", "[::1]", "inside.test", "swaps.test", "swaps.test")))
        self.sites.pages["more"] = (200, "more")
        self.check(HEAD + parts + '<img src="/seen"></body></html>')
        self.assertEqual(self.reached(), {PUBLIC_ADDRESS})
        self.assertIn("seen", self.paths("GET"))
        self.assertGreaterEqual(len({stop.url for stop in self.browser.gate.stopped if stop.kind == site_gate.ADDRESS}), 14)

    def test_every_kind_of_page_code_can_only_read(self):
        self.sites.pages.update({"frame": (200, SENDS_IN_A_FRAME), **{
            f"{script}.js": (200, SENDS_IN_A_WORKER.replace("WHO", script), SCRIPT) for script in ("shared", "worker", "sw")}})
        self.check(ALL_KINDS, "https://garden.test/", trusted=self.anyone)
        self.assertLessEqual({"read-by-shared", "read-by-worker", "read-by-frame"}, self.paths("GET"))
        self.assertEqual({method for method, _, _ in self.sites.asked}, {"GET"})
        stopped = {stop.url.rpartition("/")[2] for stop in self.browser.gate.stopped if stop.kind in (site_gate.SENDS, site_gate.LIVE)}
        self.assertLessEqual({"from-shared", "from-frame", "beacon-from-frame", "live-from-frame"}, stopped)

    def test_a_service_worker_is_never_installed(self):
        self.sites.pages["sw.js"] = (200, SENDS_IN_A_WORKER.replace("WHO", "sw"), SCRIPT)
        self.check(ALL_KINDS, "https://garden.test/", trusted=self.anyone)
        self.assertIn("not-installed", self.paths("GET"))
        self.assertTrue({"sw.js", "installed", "read-by-sw"}.isdisjoint(self.paths("GET")))

    def test_a_form_sent_to_a_new_window_is_stopped_and_does_not_count_as_working(self):
        report = self.check(OPENS_AND_SENDS)
        self.assertEqual({method for method, _, _ in self.sites.asked}, {"GET"})
        self.assertNotIn("works", [one.result for one in report["tried"]])
        self.assertEqual(len(report["tried"]), 1)

    def test_a_new_window_does_not_count_as_working(self):
        report = self.check(OPENS_A_WINDOW)
        self.assertEqual([(one.result, one.why) for one in report["tried"]], [("unclear", "it opens a new window, which I did not follow")])

    def test_what_only_the_gate_saw_a_press_send_is_heard(self):
        self.sites.pages["quiet.js"] = (200, SENDS_WHEN_TOLD, SCRIPT)
        report = self.check(WAITS_THEN_SENDS)
        self.assertIn("from-shared", {stop.url.rpartition("/")[2] for stop in self.browser.gate.stopped})
        self.assertEqual([(one.result, "wanted to send" in one.why) for one in report["tried"]], [("not tried", True)])

    def test_a_site_cannot_pass_its_own_answer_off_as_the_gates(self):
        self.sites.pages["more"] = (200, "more", *(("Arty-Gate", kind) for kind in (site_gate.ADDRESS, site_gate.NO_ANSWER)))
        self.assertEqual([one.result for one in self.check(HEAD + '<a href="/more">Hours</a></body></html>')["tried"]], ["works"])

    def test_a_link_the_gate_refuses_does_not_count(self):
        self.sites.pages["more"] = (302, "http://192.168.7.1/")
        self.assertEqual([one.result for one in self.check(HEAD + '<a href="/more">Hours</a></body></html>')["tried"]], ["not tried"])

    def test_chrome_is_stopped_after_the_check(self):
        self.check(HEAD)
        self.assertIsNotNone(self.browser.window.process.poll())

    def test_a_file_the_page_saves_is_not_kept(self):
        self.assertEqual(self.check(SAVES_A_FILE)["tried"][0].result, "works")
        self.assertEqual(self.browser.bytes_saved, 0)

    def test_no_more_controls_are_pressed_than_the_cap(self):
        self.assertLessEqual(site_check.MOST_CONTROLS, 40)
        with unittest.mock.patch.object(site_check, "MOST_CONTROLS", 2):
            report = self.check(MANY_BUTTONS)
        self.assertEqual([one.result for one in report["tried"]], ["works"] * 2 + ["not tried"] * 4)
        self.assertEqual([path for _, _, path in self.sites.asked].count("pressed"), 2)

    def test_nothing_goes_round_the_gate(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.setblocking(False)
            self.sites.pages["frame"] = (200, ROUND_THE_GATE.replace("PORT", str(listener.getsockname()[1])))
            self.check(ALL_KINDS, "https://garden.test/", trusted=self.anyone)
            self.assertLessEqual({"tried-both", "no-calls"}, self.paths("GET"))
            with self.assertRaises(BlockingIOError):
                listener.recvfrom(1)

    def test_no_page_or_frame_can_make_a_call(self):
        inside = {name: TRIES_A_CALL.replace("WHO", name) for name in ("same", "other", "nested", "ahead", "text", "data")}
        self.sites.pages.update({name: (200, HEAD + inside[name]) for name in ("same", "nested", "ahead")})
        self.sites.pages["other"] = (200, inside["other"] + '<iframe src="https://third.test/nested"></iframe><script>alert("wait")</script>')
        page = FRAMES.replace("TEXT", html.escape(inside["text"])).replace("DATA", urllib.parse.quote(inside["data"]))
        report = self.check(page, "https://garden.test/", trusted=self.anyone)
        self.assertEqual(report["problem"], "")
        self.assertLessEqual({f"no-calls-in-{name}" for name in ("page", "same", "other", "nested", "text", "data")}, self.paths("GET"))
        self.assertEqual({path for path in self.paths("GET") if path.startswith("calls-in-")}, set())

    def test_too_many_bytes_end_the_check_with_a_clear_answer(self):
        with unittest.mock.patch.object(site_gate, "MOST_BYTES", 5 * site_gate.MEGABYTE):
            for name, answer in (("plain", (200, (b"x" * 65536 for _ in range(20_000)))),
                                 ("packed", (200, [gzip.compress(bytes(300 * site_gate.MEGABYTE))], ("Content-Encoding", "gzip")))):
                with self.subTest(name):
                    self.sites.pages["big"] = answer
                    report = self.browser.check("http://garden.test/big")
                    self.assertIn("the site sent more than", report["problem"])
                    self.assertLess(self.browser.gate.bytes, 6 * site_gate.MEGABYTE)

    def test_too_many_pages_end_the_check_with_a_clear_answer(self):
        with unittest.mock.patch.object(site_check, "MOST_PAGES", 5):
            report = self.check(MANY_BUTTONS)
        self.assertEqual(report["problem"], site_check.TOO_MANY_PAGES)

    @unittest.skipUnless(psutil or site_window.tree_memory(os.getpid()), "memory can't be read here")
    def test_too_much_memory_closes_the_page_with_a_clear_answer(self):
        with unittest.mock.patch.object(site_window, "MOST_MEMORY_MB", self.usual_memory() + 600):
            report = self.check(GREEDY, memory=used_memory)
        self.assertEqual(report["problem"], site_window.TOO_MUCH_MEMORY)

    def usual_memory(self) -> int:
        seen = []
        self.check(HEAD, memory=lambda root: seen.append(used_memory(root)) or 0)
        return max(seen) // site_window.MEGABYTE

    def test_a_home_address_the_owner_typed_opens_that_host_and_port_only(self):
        self.sites.pages["other"] = (200, "x")
        page = HEAD + f'<img src="http://{HOME}/other"><img src="http://192.168.7.1/other"><img src="/seen"></body></html>'
        report = self.check(page, f"http://{HOME}:8080/", home=("http", HOME, 8080))
        self.assertEqual((report["problem"], set(self.browser.dialled)), ("", {(HOME, 8080)}))
        self.assertIn("seen", self.paths("GET"))
        self.browser.check(f"http://{HOME}:8080/")
        self.assertEqual(self.browser.dialled, [])


class AtTheGate(Sites):
    def ask(self, request: str, places=None, trusted=None) -> bytes:
        self.browser.dialled.clear()
        places = places or site_gate.Places(None, None, self.browser.resolve)
        with site_gate.Gate(places, self.browser.certificate, trusted, self.browser.connect) as self.gate:
            with socket.create_connection(self.gate.server_address, 10) as connection:
                if request.startswith("CONNECT"):
                    tunnel, _, request = request.partition("\n")
                    connection.sendall(f"{tunnel}\r\n\r\n".encode())
                    self.assertIn(b"200", connection.recv(1024))
                    if tunnel.split()[1].endswith(":443"):
                        connection = ssl._create_unverified_context().wrap_socket(connection)
                connection.sendall(request.replace("\n", "\r\n").encode() + b"\r\n\r\n")
                answer = whole_answer(connection)
        return answer

    def gate_to(self, talk, trusted=None, **named) -> site_gate.Gate:
        self.site = RawSite(talk)
        self.addCleanup(self.site.listener.close)
        return site_gate.Gate(site_gate.Places(None, None, self.browser.resolve, **named), self.browser.certificate, trusted, self.site.connect)

    def answer_through(self, gate: site_gate.Gate, request: bytes) -> bytes:
        with socket.create_connection(gate.server_address, PATIENCE_SECONDS) as connection, contextlib.suppress(ConnectionError):
            connection.sendall(request)
            return whole_answer(connection)
        return b""

    def assert_it_was_cut_off(self, gate: site_gate.Gate, words: str, is_body: bool) -> None:
        python_stopped_it = not is_body and [stop.kind for stop in gate.stopped] == [site_gate.NO_ANSWER]
        self.assertTrue(words in gate.limit or python_stopped_it, (gate.limit, gate.stopped))

    def test_every_byte_a_site_sends_counts(self):
        for name, talk in (("continue", forever(b"", b"HTTP/1.1 100 Continue\r\n\r\n")),
                           ("trailers", forever(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n", b"X-More: y\r\n")),
                           ("body", forever(b"HTTP/1.1 200 OK\r\n\r\n", b"x"))):
            with self.subTest(name), unittest.mock.patch.object(site_gate, "MOST_BYTES", 2 * site_gate.MEGABYTE), self.gate_to(talk) as gate:
                self.answer_through(gate, b"GET http://garden.test/ HTTP/1.1\r\n\r\n")
                self.assert_it_was_cut_off(gate, "the site sent more than 2 MB", is_body=name == "body")
                self.assertLess(gate.bytes, 3 * site_gate.MEGABYTE)
                self.assertTrue(self.site.has_ended.wait(PATIENCE_SECONDS))
                self.assertLess(self.site.sent, 20 * site_gate.MEGABYTE)

    def test_the_gate_keeps_little_in_memory_while_a_page_sends_without_end(self):
        page = b"HTTP/1.1 200 OK\r\n"
        for name, talk in (("body", forever(page + b"\r\n", b"x")), ("packed", forever(page + b"Content-Encoding: gzip\r\n\r\n", gzip.compress(bytes(site_gate.MEGABYTE)))),
                           ("trailers", forever(page + b"Transfer-Encoding: chunked\r\n\r\n0\r\n", b"X-More: " + b"y" * 60_000 + b"\r\n"))):
            with self.subTest(name), unittest.mock.patch.object(site_gate, "MOST_BYTES", 32 * site_gate.MEGABYTE), self.gate_to(talk) as gate:
                tracemalloc.start()
                self.addCleanup(tracemalloc.stop)
                with socket.create_connection(gate.server_address, PATIENCE_SECONDS) as connection, contextlib.suppress(ConnectionError):
                    connection.sendall(b"GET http://garden.test/ HTTP/1.1\r\n\r\n")
                    received = 0
                    while received < MOST_READ_BYTES and (part := connection.recv(65536)):
                        received += len(part)
                self.assert_it_was_cut_off(gate, "the site sent more than 32 MB", is_body=name != "trailers")
                self.assertLess(tracemalloc.get_traced_memory()[1], MOST_GATE_MEMORY)
                tracemalloc.stop()

    def answer_after_resets(self, resets: int, talk=WHOLE_PAGE) -> tuple[bytes, int, list]:
        listener, dialled = socket.create_server(("127.0.0.1", 0)), []
        self.addCleanup(listener.close)

        def serve():
            with contextlib.suppress(OSError):
                while True:
                    line = listener.accept()[0]
                    dialled.append(line)
                    line.recv(65536)
                    if len(dialled) <= resets:
                        line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    else:
                        line.sendall(talk)
                    line.close()

        threading.Thread(target=serve, daemon=True).start()
        places = site_gate.Places(None, None, self.browser.resolve)
        with site_gate.Gate(places, self.browser.certificate, None, lambda place, seconds: socket.create_connection(listener.getsockname(), seconds)) as gate:
            answer = self.answer_through(gate, b"GET http://garden.test/ HTTP/1.1\r\n\r\n")
        return answer, len(dialled), [stop.kind for stop in gate.stopped]

    def test_a_site_that_drops_a_connection_is_asked_again(self):
        with unittest.mock.patch.object(site_gate, "PAUSES_AFTER_A_RESET", (0, 0)):
            for resets in (0, 1, 2):
                with self.subTest(resets=resets):
                    answer, dialled, stopped = self.answer_after_resets(resets)
                    self.assertTrue(answer.endswith(b"hi\r\n0\r\n\r\n"), answer)
                    self.assertEqual((dialled, stopped), (resets + 1, []))
            answer, dialled, stopped = self.answer_after_resets(9)
            self.assertIn(b"502", answer)
            self.assertEqual((dialled, stopped), (3, [site_gate.NO_ANSWER]))

    def test_asking_again_counts_as_a_request(self):
        with unittest.mock.patch.multiple(site_gate, PAUSES_AFTER_A_RESET=(0, 0), MOST_REQUESTS=2):
            self.assertEqual(self.answer_after_resets(9)[1], 2)

    def test_the_next_address_is_used_and_waited_for_when_the_first_is_closed(self):
        site, asked = RawSite([WHOLE_PAGE]), []
        self.addCleanup(site.listener.close)

        def connect(place, seconds):
            asked.append(place[0])
            if place[0] == "2606:4700::1":
                raise PermissionError("closed by the firewall")
            self.line = site.connect(place, seconds)
            return self.line

        def resolve(host, port, **named):
            return [(None, None, None, None, (address, port)) for address in ("2606:4700::1", "93.184.216.34")]

        with site_gate.Gate(site_gate.Places(None, None, resolve), self.browser.certificate, None, connect) as gate:
            answer = self.answer_through(gate, b"GET http://garden.test/ HTTP/1.1\r\n\r\n")
            self.assertEqual(self.line.gettimeout(), site_gate.WAIT_SECONDS)
        self.assertIn(b"200 OK", answer)
        self.assertEqual(asked, ["2606:4700::1", "93.184.216.34"])

    def test_an_answer_that_has_begun_is_never_asked_for_twice(self):
        with unittest.mock.patch.object(site_gate, "PAUSES_AFTER_A_RESET", (0, 0)):
            _, dialled, stopped = self.answer_after_resets(0, b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nhalf")
        self.assertEqual((dialled, stopped), (1, [site_gate.NO_ANSWER]))

    def test_what_a_secure_site_sends_counts_as_it_arrives(self):
        self.sites.pages["x"] = (200, "a page")
        self.ask("CONNECT garden.test:443 HTTP/1.1\nGET /x HTTP/1.1", trusted=self.anyone)
        self.assertGreater(self.gate.bytes, 500)

    def test_a_secure_site_must_have_the_name_that_was_asked_for(self):
        trusted = ssl.create_default_context(cadata=ssl.get_server_certificate(("127.0.0.1", self.sites.secure_port)))
        self.assertIn(b"502", self.ask("CONNECT garden.test:443 HTTP/1.1\nGET /x HTTP/1.1", trusted=trusted))
        self.assertIn("SSLCertVerificationError", self.gate.stopped[0].why)
        self.assertEqual(self.sites.asked, [])

    def test_closing_the_gate_ends_every_line_and_thread(self):
        with self.gate_to([b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nhalf"]) as gate, contextlib.ExitStack() as clients:
            for request in (b"GET http://garden.test/ HTTP/1.1\r\n\r\n", b"", b"GET http://gar", b"CONNECT garden.test:443 HTTP/1.1\r\n\r\n",
                            b"CONNECT garden.test:443 HTTP/1.1\r\n\r\n"):
                client = clients.enter_context(socket.create_connection(gate.server_address, PATIENCE_SECONDS))
                client.sendall(request)
                if b"CONNECT" in request:
                    self.assertIn(b"200", client.recv(1024))
            client.sendall(site_gate.TLS_START)
            ends = time.monotonic() + PATIENCE_SECONDS
            while (len(gate.lines) < 5 or self.site.sent == 0) and time.monotonic() < ends:
                time.sleep(0.01)
            threads, began = list(gate.lines), time.monotonic()
            gate.__exit__()
            self.assertLess(time.monotonic() - began, 2)
            self.assertEqual((len(threads), [thread for thread in threads if thread.is_alive()]), (5, []))
            self.assertTrue(self.site.has_ended.wait(2))
            with self.assertRaises(OSError):
                socket.create_connection(gate.server_address, 1).close()

    def test_closing_the_gate_does_not_wait_for_a_name_lookup_that_can_open_nothing_later(self):
        has_begun, may_end, has_ended = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(may_end.set)

        def slow(*asked, **named):
            has_begun.set()
            may_end.wait(LOOKUP_SECONDS)
            has_ended.set()
            return self.browser.resolve(*asked, **named)
        connect = unittest.mock.Mock(side_effect=ConnectionRefusedError)
        with site_gate.Gate(site_gate.Places(None, None, slow), self.browser.certificate, None, connect) as gate, \
                socket.create_connection(gate.server_address, PATIENCE_SECONDS) as client:
            client.sendall(b"GET http://garden.test/ HTTP/1.1\r\n\r\n")
            self.assertTrue(has_begun.wait(PATIENCE_SECONDS))
            threads, began = list(gate.lines), time.monotonic()
            gate.__exit__()
            self.assertLess(time.monotonic() - began, 1)
            self.assertEqual((len(threads), [thread for thread in threads if thread.is_alive()], has_ended.is_set()), (1, [], False))
            may_end.set()
            self.assertTrue(has_ended.wait(PATIENCE_SECONDS))
            with self.assertRaises(site_gate.Stopped):
                gate.addresses_of(site_gate.web_host.page_address("http://garden.test/"))
        connect.assert_not_called()

    def test_a_request_that_starts_after_the_gate_has_closed_is_cut(self):
        with self.gate_to([]) as gate:
            pass
        ours, theirs = socket.socketpair()
        self.addCleanup(theirs.close)
        gate.free_slots.acquire()
        late = threading.Thread(target=gate.process_request_thread, args=(ours, ("127.0.0.1", 0)), daemon=True)
        late.start()
        late.join(2)
        self.assertFalse(late.is_alive())

    def test_a_line_can_be_cut_while_it_is_still_connecting(self):
        gate, here, was_kept = self.gate_to([]), threading.current_thread(), []
        self.addCleanup(gate.server_close)
        gate.lines[here] = []
        with unittest.mock.patch.object(socket.socket, "connect", lambda line, place: was_kept.append(line in gate.lines[here])):
            gate.reach((PUBLIC_ADDRESS, 80), 1).close()
            gate.is_over = True
            with self.assertRaises(site_gate.Stopped):
                gate.reach((PUBLIC_ADDRESS, 80), 1)
        self.assertEqual(was_kept, [True])

    def test_a_closed_gate_opens_no_new_line(self):
        with self.gate_to([]) as gate:
            pass
        line = socket.socket()
        with self.assertRaises(site_gate.Stopped):
            gate.keep(line)
        self.assertEqual(line.fileno(), -1)

    def test_every_request_counts_before_it_is_judged(self):
        refused = (b"POST http://garden.test/ HTTP/1.1\r\n\r\n", b"GET http://chrome.invalid/ HTTP/1.1\r\n\r\n", b"GET http:// HTTP/1.1\r\n\r\n",
                   b"nothing\r\n\r\n", b"CONNECT garden.test:443 HTTP/1.1\r\n\r\nearly", b"GET http://192.168.7.1/" + b"a" * 60_000 + b" HTTP/1.1\r\n\r\n")
        with unittest.mock.patch.object(site_gate, "MOST_REQUESTS", len(refused)), self.gate_to([]) as gate:
            for number, request in enumerate(refused, 1):
                self.answer_through(gate, request)
                self.assertEqual((gate.requests, gate.limit), (number, ""), request[:40])
            kept = len(gate.stopped), len(gate.refusals)
            self.assertLess(max(len(part) for stop in gate.stopped for part in stop), 2000)
            for request in refused:
                self.answer_through(gate, request)
            self.assertIn("more than 6 files", gate.limit)
            self.assertEqual((len(gate.stopped), len(gate.refusals)), kept)

    def test_a_request_the_gate_has_no_room_for_counts_too(self):
        with self.gate_to([]) as gate:
            gate.free_slots = threading.BoundedSemaphore(1)
            gate.free_slots.acquire()
            self.assertIn(b"503", self.answer_through(gate, b""))
            self.assertEqual(gate.requests, 1)
            gate.free_slots.release()

    def test_bytes_sent_before_the_tunnel_is_open_end_it(self):
        with self.gate_to([]) as gate:
            self.assertEqual(self.answer_through(gate, b"CONNECT garden.test:80 HTTP/1.1\r\n\r\nGET /x HTTP/1.1\r\n\r\n"), b"")

    def test_an_answer_that_is_not_final_is_not_passed_on(self):
        for status in (b"101 Switching Protocols", b"103 Early Hints"):
            with self.subTest(status), self.gate_to([b"HTTP/1.1 " + status + b"\r\n\r\n" + WHOLE_PAGE]) as gate:
                self.assertIn(b"502", self.answer_through(gate, b"GET http://garden.test/ HTTP/1.1\r\n\r\n"))
                self.assertEqual([stop.kind for stop in gate.stopped], [site_gate.NO_ANSWER])

    def test_a_site_cannot_send_the_browser_to_another_place_for_its_answers(self):
        self.sites.pages["x"] = (200, "a page", ("Alt-Svc", 'h3=":443"'), ("X-Kept", "yes"))
        answer = self.ask("GET http://garden.test/x HTTP/1.1").lower()
        self.assertIn(b"x-kept: yes", answer)
        self.assertNotIn(b"alt-svc", answer)

    def test_the_page_is_not_told_that_the_gate_refused_it(self):
        self.assertEqual(self.ask("POST http://garden.test/x HTTP/1.1"), b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        self.assertEqual(self.gate.kind_of_refusal("POST", "http://garden.test/x"), site_gate.SENDS)
        self.assertEqual(self.gate.kind_of_refusal("GET", "http://garden.test/x"), "")

    def test_a_typed_home_address_opens_one_scheme_host_and_port(self):
        home = ("http", HOME, 8080)
        for asked, is_open in ((f"GET http://{HOME}:8080/x", True), (f"GET http://{HOME}/x", False), ("GET http://192.168.7.21:8080/x", False),
                               (f"CONNECT {HOME}:8080 HTTP/1.1\nGET /x", False)):
            with self.subTest(asked):
                places = site_gate.Places(None, home if "CONNECT" not in asked else ("https", HOME, 8080), self.browser.resolve)
                self.ask(f"{asked} HTTP/1.1", places)
                self.assertEqual(self.browser.dialled, [(HOME, 8080)] if is_open else [])

    def test_a_typed_ipv6_home_address_opens_like_an_ipv4_one(self):
        places = site_gate.Places(None, ("http", "fd00::1", 8080), self.browser.resolve)
        for asked, dialled in (("[fd00::1]:8080", [("fd00::1", 8080)]), ("[fd00::2]:8080", []), ("[fd00::1]", [])):
            with self.subTest(asked):
                self.ask(f"GET http://{asked}/x HTTP/1.1", places)
                self.assertEqual(self.browser.dialled, dialled)

    def test_reading_goes_through_and_sending_does_not(self):
        self.sites.pages["x"] = (200, "a page")
        self.assertIn(b"a page", self.ask("GET http://garden.test/x HTTP/1.1\nHost: other.test"))
        self.assertEqual(self.sites.asked, [("GET", "garden.test", "x")])
        self.sites.asked.clear()
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "get"):
            self.assertIn(b"403", self.ask(f"{method} http://garden.test/x HTTP/1.1"), method)
            self.assertEqual(self.gate.stopped[0].kind, site_gate.SENDS)
        for more, kind in (("Content-Length: 1", site_gate.SENDS), ("Transfer-Encoding: chunked", site_gate.SENDS),
                           ("Upgrade: websocket", site_gate.LIVE), ("Service-Worker: script", site_gate.WORKER)):
            self.assertIn(b"403", self.ask(f"GET http://garden.test/x HTTP/1.1\n{more}"), more)
            self.assertEqual(self.gate.stopped[0].kind, kind)
        self.assertEqual((self.sites.asked, self.browser.dialled), ([], []))

    def test_a_tunnel_is_looked_into(self):
        self.sites.pages["x"] = (200, "a page")
        self.assertIn(b"a page", self.ask("CONNECT garden.test:443 HTTP/1.1\nGET /x HTTP/1.1", trusted=self.anyone))
        self.sites.asked.clear()
        for port in (443, 80):
            self.assertIn(b"403", self.ask(f"CONNECT garden.test:{port} HTTP/1.1\nPOST /x HTTP/1.1", trusted=self.anyone))
            self.assertEqual(self.gate.stopped[0].kind, site_gate.SENDS)
        self.assertEqual(self.sites.asked, [])

    def test_a_site_whose_certificate_is_not_trusted_is_not_read(self):
        self.assertIn(b"502", self.ask("CONNECT garden.test:443 HTTP/1.1\nGET /x HTTP/1.1"))
        self.assertEqual((self.gate.stopped[0].kind, self.sites.asked), (site_gate.NO_ANSWER, []))

    def test_private_addresses_are_refused_however_they_are_written(self):
        self.browser.names.update({"inside.test": ["127.0.0.1"], "mapped.test": ["::ffff:192.168.7.1"]})
        for host in ("192.168.7.1", "10.0.0.5", "172.16.0.1", "169.254.169.254", "127.0.0.1", "127.1", "0.0.0.0", "2130706433", "0x7f.1",
                     "100.64.0.1", "[::1]", "[fd00::1]", "[fe80::1]", "[::ffff:10.0.0.5]", "[64:ff9b::a00:5]", "inside.test", "mapped.test"):
            self.assertIn(b"403", self.ask(f"GET http://{host}/ HTTP/1.1"), host)
            self.assertEqual((self.gate.stopped[0].kind, self.browser.dialled), (site_gate.ADDRESS, []), host)

    def test_a_typed_home_address_never_opens_this_computer(self):
        for host in ("127.0.0.1", "169.254.169.254", "0.0.0.0"):
            self.assertIn(b"403", self.ask(f"GET http://{host}/ HTTP/1.1", site_gate.Places(None, ("http", host, 80), self.browser.resolve)))
            self.assertEqual(self.browser.dialled, [], host)

    def test_only_ordinary_private_addresses_count_as_the_home_network(self):
        for address in ("192.168.7.20", "10.0.0.5", "172.16.0.1", "fd00::1"):
            self.assertTrue(site_gate.is_on_the_home_network(address), address)
        for address in ("127.0.0.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "::1", "fe80::1", "::ffff:127.0.0.1", "::ffff:192.168.7.20", "::7f00:1", "::", "ff02::1",
                        "224.0.0.1", PUBLIC_ADDRESS):
            self.assertFalse(site_gate.is_on_the_home_network(address), address)

    def test_an_answer_that_is_cut_short_is_not_passed_on_as_whole(self):
        self.sites.pages["x"] = (200, "half", ("Content-Length", "100"))
        self.assertNotIn(b"\r\n0\r\n\r\n", self.ask("GET http://garden.test/x HTTP/1.1"))
        self.sites.pages["x"] = (200, [gzip.compress(b"whole" * 50)[:-9]], ("Content-Encoding", "gzip"))
        self.assertNotIn(b"\r\n0\r\n\r\n", self.ask("GET http://garden.test/x HTTP/1.1"))

    def test_too_many_requests_close_the_gate(self):
        self.sites.pages["x"] = (200, "a page")
        with unittest.mock.patch.object(site_gate, "MOST_REQUESTS", 0):
            self.assertIn(b"403", self.ask("GET http://garden.test/x HTTP/1.1"))
        self.assertIn("more than 0 files", self.gate.limit)


class TheWindow(unittest.TestCase):
    def test_chrome_can_only_use_the_gate_and_keeps_its_files_in_its_own_folder(self):
        settings = {}

        def started(command, **named):
            folder = Path(named["env"]["TMPDIR"])
            settings.update(json.loads((folder / "Default" / "Preferences").read_text())["download"], command=command, folder=folder)
            (folder / "DevToolsActivePort").write_text("1234\n/devtools/browser/made-up")
            return unittest.mock.Mock(poll=lambda: None)
        gate, stop = unittest.mock.Mock(url="http://127.0.0.1:9"), unittest.mock.Mock()
        with unittest.mock.patch.object(site_window.subprocess, "Popen", started), site_window.GradingWindow("chrome", gate, stop=stop) as window:
            stop.assert_not_called()
        stop.assert_called_once_with(window.process)
        self.assertFalse(settings["folder"].exists())
        self.assertLessEqual({"--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>", "--disable-quic",
                              "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"}, set(settings["command"]))
        self.assertEqual((settings["default_directory"], settings["prompt_for_download"]), (str(settings["folder"] / "downloads"), False))
        self.assertIn(f"--user-data-dir={settings['folder']}", settings["command"])


if __name__ == "__main__":
    unittest.main()
