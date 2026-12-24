import base64
import concurrent.futures
import contextlib
import hashlib
import http.client
import io
import ipaddress
import itertools
import os
import re
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import zlib
from typing import NamedTuple

import public_proxy
import web_host

READING_METHODS = frozenset({"GET", "HEAD"})
MEGABYTE = 1024 * 1024
MOST_BYTES = 200 * MEGABYTE
MOST_REQUESTS = 5000
WAIT_SECONDS = 15
LINGER_SECONDS = 1
PAUSES_AFTER_A_RESET = (0.3, 1)
CUT_SECONDS, TEAR_SECONDS = 0.5, 1
LOOK_SECONDS = 0.1
CHUNK_BYTES = 64 * 1024
OPENSSL_SECONDS = 20
TLS_START = b"\x16"
FIRST_FINAL_STATUS = 200
NO_BODY_STATUSES = frozenset({204, 304})
SET_BY_THE_GATE = public_proxy.HOP_HEADERS | {"host", "accept-encoding", "content-length", "transfer-encoding"}
LEFT_OUT_OF_ANSWERS = public_proxy.HOP_HEADERS | {"content-length", "content-encoding", "transfer-encoding", "alt-svc"}
GZIP_NAMES = frozenset({"gzip", "x-gzip"})
AFTER_THE_HOST = re.compile(r"[^:]+://[^/?#]*(?P<rest>[^#]*)")
MOST_NOTED_CHARS = 1000
REFUSED, UNREADABLE = "403 Forbidden", "502 Bad Gateway"
THE_BROWSER_ITSELF = "chrome.invalid"
SENDS, LIVE, WORKER, ADDRESS, NO_ANSWER, FULL = "sends", "live connection", "worker", "address", "no answer", "full"
CUT_SHORT = "the answer was cut short"
CHECK_IS_OVER = "the check is over"
TOO_MANY_BYTES = "the site sent more than {megabytes} MB, the most I take for one check"
TOO_MANY_REQUESTS = "the page asked for more than {requests} files, the most I fetch for one check"


class Stop(NamedTuple):
    kind: str
    method: str
    url: str
    why: str


def noted(text: str) -> str:
    return text[:MOST_NOTED_CHARS]


class Stopped(Exception):
    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind = kind


class Certificate(NamedTuple):
    context: ssl.SSLContext
    fingerprint: str


def openssl(*arguments: str) -> bytes:
    try:
        return subprocess.run(["openssl", *arguments], stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=OPENSSL_SECONDS).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"website grading needs a working openssl on this computer ({type(error).__name__})") from None


def made_certificate() -> Certificate:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory(prefix="arty-gate-") as folder:
        key, certificate = os.path.join(folder, "gate.key"), os.path.join(folder, "gate.pem")
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", key, "-out", certificate,
                "-days", "2", "-subj", "/CN=arty-website-check")
        public_key = openssl("x509", "-in", certificate, "-noout", "-pubkey").decode().split("-----")[2]
        context.load_cert_chain(certificate, key)
    return Certificate(context, base64.b64encode(hashlib.sha256(base64.b64decode(public_key)).digest()).decode())


def is_on_the_home_network(text: str) -> bool:
    address = ipaddress.ip_address(text.split("%")[0])
    is_special = address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast or address.is_reserved
    return address.is_private and not is_special and getattr(address, "ipv4_mapped", None) is None


def site_of(page: web_host.PageAddress) -> tuple[str, str, int]:
    return page.scheme, page.host, page.port


class Places(public_proxy.Destinations):
    def __init__(self, own_apps, home: tuple[str, str, int] | None = None, resolve=socket.getaddrinfo, is_public=public_proxy.is_public_address):
        super().__init__(own_apps, resolve, is_public)
        self.home = home
        self.at_home = public_proxy.Destinations(own_apps, resolve, lambda address: is_public(address) or is_on_the_home_network(address))

    def addresses_of(self, page: web_host.PageAddress) -> list[str]:
        places = self.at_home if site_of(page) == self.home else self
        return places.addresses_for(page.host, page.port)


def cut(line: socket.socket) -> None:
    with contextlib.suppress(OSError):
        socket.socket.shutdown(line, socket.SHUT_RDWR)


def tear(line: socket.socket) -> None:
    with contextlib.suppress(OSError):
        socket.close(line.detach())


class SiteStream(io.RawIOBase):
    def __init__(self, line: socket.socket, count_bytes):
        super().__init__()
        self.line, self.count_bytes = line, count_bytes

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        count = self.line.recv_into(buffer)
        self.count_bytes(count)
        return count

    def sendall(self, data: bytes) -> None:
        self.line.sendall(data)

    def makefile(self, mode: str) -> io.BufferedReader:
        return io.BufferedReader(self, CHUNK_BYTES)


class SecureSiteStream(SiteStream):
    def __init__(self, line: socket.socket, count_bytes, trusted: ssl.SSLContext, host: str):
        super().__init__(line, count_bytes)
        self.arrived, self.leaving = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = trusted.wrap_bio(self.arrived, self.leaving, server_hostname=host)
        self.carried_out(self.tls.do_handshake)

    def carried_out(self, step, *arguments):
        while True:
            try:
                result, needs_more = step(*arguments), False
            except ssl.SSLWantReadError:
                result, needs_more = None, True
            self.line.sendall(self.leaving.read())
            if not needs_more:
                return result
            self.take_in()

    def take_in(self) -> None:
        data = self.line.recv(CHUNK_BYTES)
        self.count_bytes(len(data))
        if data:
            self.arrived.write(data)
        else:
            self.arrived.write_eof()

    def readinto(self, buffer) -> int:
        try:
            return self.carried_out(self.tls.read, len(buffer), buffer)
        except ssl.SSLEOFError:
            return 0

    def sendall(self, data: bytes) -> None:
        while data:
            data = data[self.carried_out(self.tls.write, data):]


def place_of(page: web_host.PageAddress) -> str:
    return page.url.split("/")[2]


def refuse_what_is_not_reading(method: str, headers: dict) -> None:
    if method not in READING_METHODS or headers.get("content-length", "0") != "0" or "transfer-encoding" in headers:
        raise Stopped(SENDS, "it sends something")
    if "upgrade" in headers:
        raise Stopped(LIVE, "it opens a live connection")
    if "service-worker" in headers:
        raise Stopped(WORKER, "it installs a worker that stays behind the page")


def whole(answer: http.client.HTTPResponse):
    yield from iter(lambda: answer.read1(CHUNK_BYTES), b"")
    if answer.length:
        raise Stopped(NO_ANSWER, CUT_SHORT)


def unpacked(chunks, count_bytes):
    unpacker, has_begun = zlib.decompressobj(zlib.MAX_WBITS | 32), False
    for packed in chunks:
        has_begun = True
        while packed:
            chunk = unpacker.decompress(packed, CHUNK_BYTES)
            count_bytes(len(chunk))
            yield chunk
            packed = unpacker.unconsumed_tail
            if unpacker.eof and (packed := unpacker.unused_data):
                unpacker = zlib.decompressobj(zlib.MAX_WBITS | 32)
    if has_begun and not unpacker.eof:
        raise Stopped(NO_ANSWER, CUT_SHORT)


def body_of(answer: http.client.HTTPResponse, count_bytes):
    packing = (answer.getheader("Content-Encoding") or "identity").strip().lower()
    if packing != "identity" and packing not in GZIP_NAMES:
        raise Stopped(NO_ANSWER, "the answer is packed in a way I can't read")
    return whole(answer) if packing == "identity" else unpacked(whole(answer), count_bytes)


def head_of(answer: http.client.HTTPResponse, has_a_body: bool) -> bytes:
    kept = [f"{name}: {' '.join(value.split())}" for name, value in answer.getheaders() if name.lower() not in LEFT_OUT_OF_ANSWERS]
    framing = ["Transfer-Encoding: chunked"] if has_a_body else []
    return "\r\n".join([f"HTTP/1.1 {answer.status} {answer.reason}", *kept, *framing, "Connection: close", "", ""]).encode("latin-1", "replace")


class GateHandler(public_proxy.ProxyHandler):
    has_answered = False

    def handle(self):
        self.connection.settimeout(WAIT_SECONDS)
        try:
            method, url, headers = self.read_request()
        except (public_proxy.Refused, Stopped, OSError):
            return
        try:
            self.pass_on(method, url, headers)
        except Stopped as stopped:
            self.stop(Stop(stopped.kind, method, url, str(stopped)))
        except (public_proxy.Refused, web_host.UnclearAddress) as refused:
            self.stop(Stop(ADDRESS, method, url, str(refused)))
        except (OSError, ValueError, http.client.HTTPException, zlib.error) as error:
            self.stop(Stop(NO_ANSWER, method, url, f"the site gave no answer I could read ({type(error).__name__})"))

    def stop(self, stop: Stop) -> None:
        self.server.note(stop)
        if not self.has_answered:
            self.say_no(stop)

    def say_no(self, stop: Stop) -> None:
        if stop.kind != FULL:
            self.server.refusals[noted(stop.method), noted(stop.url)] = stop.kind
        with contextlib.suppress(OSError):
            self.connection.sendall(f"HTTP/1.1 {UNREADABLE if stop.kind == NO_ANSWER else REFUSED}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            self.leave_unread_what_was_sent()

    def leave_unread_what_was_sent(self) -> None:
        self.connection.settimeout(LINGER_SECONDS)
        self.connection.shutdown(socket.SHUT_WR)
        ends = time.monotonic() + LINGER_SECONDS
        while time.monotonic() < ends and self.connection.recv(CHUNK_BYTES):
            continue

    def read_request(self) -> tuple[str, str, list[tuple[str, str]]]:
        (method, target, _, headers), early_bytes = public_proxy.read_head(self.connection)
        if method == "CONNECT":
            start = self.enter_the_tunnel(target, early_bytes)
            method, target, _, headers = public_proxy.read_head(self.connection)[0]
            target = start + target
        self.connection.settimeout(WAIT_SECONDS)
        return method, target, headers

    def enter_the_tunnel(self, place: str, early_bytes: bytes) -> str:
        if early_bytes:
            raise public_proxy.BadRequest(public_proxy.NOT_PASSED)
        self.connection.sendall(public_proxy.TUNNEL_OPEN)
        if self.connection.recv(1, socket.MSG_PEEK) != TLS_START:
            return f"http://{place.removesuffix(':80')}"
        self.request = self.connection = self.server.certificate.context.wrap_socket(self.connection, server_side=True, do_handshake_on_connect=False)
        self.server.keep(self.connection)
        self.connection.do_handshake()
        return f"https://{place.removesuffix(':443')}"

    def pass_on(self, method: str, url: str, headers: list[tuple[str, str]]) -> None:
        self.server.refuse_past_a_limit()
        page = web_host.page_address(url)
        if page.host == THE_BROWSER_ITSELF:
            self.say_no(Stop(ADDRESS, method, url, ""))
            return
        refuse_what_is_not_reading(method, {name.lower(): value for name, value in headers})
        addresses = self.server.addresses_of(page)
        packing = "identity" if any(name.lower() == "range" for name, _ in headers) else "gzip"
        answer = self.answer_to(method, page, addresses, packing, headers)
        self.give_back(method, url, answer)

    def answer_to(self, method: str, page: web_host.PageAddress, addresses: list[str], packing: str, headers: list[tuple[str, str]]) -> http.client.HTTPResponse:
        for pause in PAUSES_AFTER_A_RESET:
            try:
                return self.first_answer(method, page, addresses, packing, headers)
            except ConnectionResetError:
                time.sleep(pause)
                self.server.count_request()
                self.server.refuse_past_a_limit()
        return self.first_answer(method, page, addresses, packing, headers)

    def first_answer(self, method: str, page: web_host.PageAddress, addresses: list[str], packing: str, headers: list[tuple[str, str]]) -> http.client.HTTPResponse:
        site = self.connected(page, addresses)
        upstream = http.client.HTTPConnection(page.host, page.port)
        upstream.auto_open, upstream.sock = 0, site
        upstream.putrequest(method, AFTER_THE_HOST.match(page.url)["rest"], skip_host=True, skip_accept_encoding=True)
        for name, value in [("Host", place_of(page)), ("Accept-Encoding", packing), ("Connection", "close"),
                            *(header for header in headers if header[0].lower() not in SET_BY_THE_GATE)]:
            upstream.putheader(name, value)
        upstream.endheaders()
        answer = http.client.HTTPResponse(site, method=method)
        answer.begin()
        return answer

    def connected(self, page: web_host.PageAddress, addresses: list[str]) -> SiteStream:
        line = self.server.keep(public_proxy.first_that_answers(addresses, page.port, WAIT_SECONDS, self.server.connect))
        line.settimeout(WAIT_SECONDS)
        if page.scheme == "http":
            return SiteStream(line, self.server.count_bytes)
        return SecureSiteStream(line, self.server.count_bytes, self.server.trusted, page.host)

    def give_back(self, method: str, url: str, answer: http.client.HTTPResponse) -> None:
        if answer.status < FIRST_FINAL_STATUS:
            raise Stopped(NO_ANSWER, "the site gave no final answer")
        has_a_body = method != "HEAD" and answer.status not in NO_BODY_STATUSES
        body = body_of(answer, self.server.count_bytes) if has_a_body else ()
        self.has_answered = True
        self.server.refusals.pop((noted(method), noted(url)), None)
        self.connection.sendall(head_of(answer, has_a_body))
        for chunk in body:
            if chunk:
                self.connection.sendall(b"%x\r\n%b\r\n" % (len(chunk), chunk))
        if has_a_body:
            self.connection.sendall(b"0\r\n\r\n")


class Gate(public_proxy.PublicProxy):
    def __init__(self, places: Places, certificate: Certificate, trusted: ssl.SSLContext | None = None, connect=None):
        super().__init__(places)
        self.RequestHandlerClass = GateHandler
        self.certificate, self.trusted = certificate, trusted or ssl.create_default_context()
        self.connect = connect or self.reach
        self.stopped: list[Stop] = []
        self.refusals: dict[tuple[str, str], str] = {}
        self.lines: dict[threading.Thread, list[socket.socket]] = {}
        self.lookups: set[concurrent.futures.Future] = set()
        self.limit = ""
        self.is_over = False
        self.bytes = self.requests = 0
        self.counting = threading.Lock()

    def __enter__(self):
        threading.Thread(target=self.serve_forever, args=(LOOK_SECONDS,), name="site-gate", daemon=True).start()
        return self

    def __exit__(self, *exception):
        with self.counting:
            self.limit, self.is_over = self.limit or CHECK_IS_OVER, True
            for lookup in self.lookups:
                lookup.cancel()
        self.shutdown()
        self.server_close()
        self.hang_up()

    def hang_up(self) -> None:
        for end_the_line, seconds in ((cut, CUT_SECONDS), (tear, TEAR_SECONDS)):
            with self.counting:
                lines = {thread: list(kept) for thread, kept in self.lines.items()}
            for line in itertools.chain(*lines.values()):
                end_the_line(line)
            ends = time.monotonic() + seconds
            for thread in lines:
                thread.join(max(0.0, ends - time.monotonic()))

    def process_request(self, request, client_address):
        self.count_request()
        super().process_request(request, client_address)

    def count_request(self) -> None:
        with self.counting:
            self.requests += 1
            if self.requests > MOST_REQUESTS:
                self.limit = self.limit or TOO_MANY_REQUESTS.format(requests=MOST_REQUESTS)

    def process_request_thread(self, request, client_address):
        thread = threading.current_thread()
        with self.counting:
            self.lines[thread] = [request]
            is_too_late = self.is_over
        if is_too_late:
            cut(request)
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.counting:
                kept = self.lines.pop(thread)
            for line in kept:
                line.close()

    def keep(self, line: socket.socket) -> socket.socket:
        with self.counting:
            if not self.is_over:
                self.lines[threading.current_thread()].append(line)
                return line
        line.close()
        raise Stopped(FULL, self.limit)

    def addresses_of(self, page: web_host.PageAddress) -> list[str]:
        lookup = concurrent.futures.Future()
        with self.counting:
            if self.is_over:
                raise Stopped(FULL, self.limit)
            self.lookups.add(lookup)
        threading.Thread(target=self.look_up, args=(page, lookup), name="site-lookup", daemon=True).start()
        try:
            return lookup.result()
        except concurrent.futures.CancelledError:
            raise Stopped(FULL, self.limit) from None
        finally:
            with self.counting:
                self.lookups.discard(lookup)

    def look_up(self, page: web_host.PageAddress, lookup: concurrent.futures.Future) -> None:
        with contextlib.suppress(concurrent.futures.InvalidStateError):
            try:
                lookup.set_result(self.destinations.addresses_of(page))
            except Exception as error:
                lookup.set_exception(error)

    def reach(self, place: tuple[str, int], seconds: float) -> socket.socket:
        line = self.keep(socket.socket(socket.AF_INET6 if ":" in place[0] else socket.AF_INET))
        line.settimeout(seconds)
        try:
            line.connect(place)
        except OSError:
            line.close()
            raise
        return line

    def note(self, stop: Stop) -> None:
        if stop.kind != FULL:
            self.stopped.append(Stop(*map(noted, stop)))

    def kind_of_refusal(self, method: str, url: str) -> str:
        return self.refusals.get((noted(method), noted(url)), "")

    def refuse_past_a_limit(self) -> None:
        if self.limit:
            raise Stopped(FULL, self.limit)

    def count_bytes(self, count: int) -> None:
        with self.counting:
            self.bytes += count
            if self.bytes > MOST_BYTES:
                self.limit = self.limit or TOO_MANY_BYTES.format(megabytes=MOST_BYTES // MEGABYTE)
            self.refuse_past_a_limit()
