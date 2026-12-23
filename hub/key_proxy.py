import argparse
import base64
import contextlib
import hmac
import html
import http.client
import io
import json
import logging
import logging.handlers
import os
import pwd
import re
import signal
import socket
import socketserver
import ssl
import stat
import struct
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

LISTEN_SOCKET = "/run/arty-key-proxy/requests.sock"
PLACEHOLDER_START = "arty-placeholder-"
PLAIN_HTTP_SETTING = "KEY_PROXY_PLAIN_HTTP"
HOMELAB = "homelab"
ACCOUNTS = {HOMELAB: "arty-homelab"}
FEWEST_KEY_CHARS = 8
HEAD_LIMIT_BYTES = 32 * 1024
HEAD_SECONDS = 15
IDLE_SECONDS = 30
REQUEST_MOST_SECONDS = 900
CONNECT_SECONDS = 15
ANSWER_SECONDS = 120
QUEUE_SECONDS = 30
DRAIN_SECONDS = 1
DRAIN_BYTES = 1024 * 1024
MOST_CONNECTIONS = 32
WAITING_CONNECTIONS = 512
CHUNK_BYTES = 64 * 1024
LOG_FILE_BYTES = 1024 * 1024
LOG_FILES_KEPT = 3
LOG_FORMAT = "%(asctime)s %(message)s"
PRIVATE_FILE_MODE = 0o600
OPEN_SOCKET_MODE = 0o666
SHOWN_CHARS = 300
UNKNOWN_TOOL = "unknown"
NOTHING_SHOWN = "-"
DEFAULT_PORTS = {"http": 80, "https": 443}
MAX_PORT = 65535
GUEST_NUMBERS = {"DESKTOP_VMID": "105", "ARTY_VMID": "104"}
ARTY_SNAPSHOT = "arty_[A-Za-z0-9_-]+"
UPLOAD_FOLDER = "Arty"
NO_KEYS_HERE = "this program's account has no keys here"
NO_BODY_STATUSES = frozenset({204, 304})
REFUSED_HEADER = "X-Arty-Key-Proxy"
PEER_CREDENTIALS = struct.Struct("3i")
REQUEST_LINE = re.compile(r"([A-Z]{1,20}) ([\x21-\x7e]+) HTTP/1\.1")
HEADER_LINE = re.compile(r"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*([\x20-\x7e\x80-\xff]*?)[ \t]*")
TARGET = re.compile(r"(https?)://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?(/[^?#]*)(?:\?([^#]*))?")
PATH = re.compile(r"(?:[A-Za-z0-9._~!$&'()*+,;=:@/-]|%[0-9A-Fa-f]{2})+")
PATH_TRICK = re.compile(r"//|%(?:25)*(?:2e|2f|5c|0[0-9a-f]|1[0-9a-f]|7f)|/\.{1,2}(?:[/;]|$)", re.IGNORECASE)
OTHER_WAYS = {" ": ("+",), "/": ("\\/",)}
WEB_SAFE_TOO = {b"+": (b"+", b"-"), b"/": (b"/", b"_")}
LONGEST_BASE64_END = 3
LONGEST_BASE32_END = 7
SENT_ON = frozenset({"accept", "content-type", "depth", "user-agent"})
PASSED_BACK = frozenset({"content-type", "etag", "last-modified", "location"})
AUTHORIZATION, API_KEY = "authorization", "x-api-key"
SINGLE_HEADERS = frozenset({AUTHORIZATION, API_KEY, "content-length", "host"})

Beginning = tuple[bytes, bytes]

log = logging.getLogger("key_proxy")
request_log = logging.getLogger("key_proxy.requests")


class SettingsError(Exception):
    pass


class Refused(Exception):
    status = 403


class BadRequest(Refused):
    status = 400


class UpstreamFailed(Refused):
    status = 502


@dataclass(frozen=True)
class Allowed:
    method: str
    shape: str
    base: str = ""
    takes_options: bool = True

    def covers(self, method: str, path: str) -> bool:
        return method == self.method and re.fullmatch(re.escape(self.base) + self.shape, path) is not None


@dataclass(frozen=True)
class Origin:
    scheme: str
    host: str
    port: int

    def __str__(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}"


@dataclass(frozen=True)
class Key:
    name: str
    tool: str
    origin: Origin
    allowed: tuple[Allowed, ...]
    placeholder_header: str = field(repr=False)
    real_header: str = field(repr=False)
    secrets: re.Pattern[bytes] = field(repr=False)
    longest_secret: int = field(repr=False)
    ca_file: str | None = None
    header_name: str = AUTHORIZATION


@dataclass
class Asked:
    method: str
    origin: Origin
    path: str
    query: str
    headers: dict[str, str] = field(repr=False)
    body_bytes: int = 0


@dataclass
class Entry:
    tool: str = UNKNOWN_TOOL
    method: str = NOTHING_SHOWN
    host: str = NOTHING_SHOWN
    path: str = NOTHING_SHOWN
    status: str = NOTHING_SHOWN
    sent_bytes: int = 0
    received_bytes: int = 0
    refusal: str = ""


def settings_in(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in text.splitlines():
        name, separator, value = line.strip().partition("=")
        if separator and name and not name.startswith("#"):
            found.setdefault(name.strip(), value.strip().strip('"').strip("'"))
    return found


def basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def proxmox_header(settings: dict[str, str], key: str) -> str:
    return f"PVEAPIToken={key}"


def kuma_header(settings: dict[str, str], key: str) -> str:
    return basic("", key)


def nextcloud_header(settings: dict[str, str], key: str) -> str:
    return basic(settings.get("NEXTCLOUD_USER", ""), key)


def media_server_header(settings: dict[str, str], key: str) -> str:
    return f'MediaBrowser Token="{key}"'


def request_app_header(settings: dict[str, str], key: str) -> str:
    return key


def guest_number(settings: dict[str, str], name: str) -> str:
    text = settings.get(name, GUEST_NUMBERS[name])
    if not re.fullmatch(r"[0-9]{1,9}", text):
        raise SettingsError(f"{name} must be the number of a guest")
    return str(int(text))


def power_calls(settings: dict[str, str]) -> str:
    has_plans = settings.get("HOMELAB_PLANS", "").strip().lower() == "on"
    return "(?:start|reboot|shutdown)" if has_plans else "(?:start|reboot)"


def proxmox_calls(settings: dict[str, str]) -> tuple[Allowed, ...]:
    desktop, own_container = guest_number(settings, "DESKTOP_VMID"), guest_number(settings, "ARTY_VMID")
    node = "/api2/json/nodes/[A-Za-z0-9-]+"
    snapshots = f"{node}/qemu/{desktop}/snapshot"
    return (Allowed("GET", "/api2/json/cluster/resources"), Allowed("GET", f"{node}/(?:network|tasks)"),
            Allowed("GET", f"{node}/(?:lxc|qemu)/[0-9]+/config"),
            Allowed("POST", f"{node}/(?:lxc|qemu)/(?!{own_container}/)[1-9][0-9]*/status/{power_calls(settings)}", takes_options=False),
            Allowed("GET", snapshots), Allowed("POST", snapshots), Allowed("DELETE", f"{snapshots}/{ARTY_SNAPSHOT}"))


def kuma_calls(settings: dict[str, str]) -> tuple[Allowed, ...]:
    return (Allowed("GET", "/metrics"),)


def nextcloud_calls(settings: dict[str, str]) -> tuple[Allowed, ...]:
    files = re.escape(f"/remote.php/dav/files/{urllib.parse.quote(settings.get('NEXTCLOUD_USER', ''))}/")
    return (Allowed("PROPFIND", f"{files}.*"), Allowed("GET", f"{files}.*"), Allowed("SEARCH", "/remote.php/dav/"),
            Allowed("MKCOL", files + UPLOAD_FOLDER), Allowed("PUT", f"{files}{UPLOAD_FOLDER}/[^/]+"))


def media_server_calls(settings: dict[str, str]) -> tuple[Allowed, ...]:
    return (Allowed("GET", "/(?:Items|Sessions|Shows/Upcoming|ScheduledTasks)"), Allowed("POST", "/Library/Refresh"))


def request_app_calls(settings: dict[str, str]) -> tuple[Allowed, ...]:
    return (Allowed("GET", "/api/v1/search"), Allowed("POST", "/api/v1/request"))


@dataclass(frozen=True)
class KeyKind:
    name: str
    tool: str
    address: str
    header: Callable[[dict[str, str], str], str]
    allowed: Callable[[dict[str, str]], tuple[Allowed, ...]]
    other_settings: tuple[str, ...] = ()
    uses_own_ca: bool = False
    header_name: str = AUTHORIZATION


KEY_KINDS = (
    KeyKind("PVE_TOKEN", HOMELAB, "PVE_URL", proxmox_header, proxmox_calls, uses_own_ca=True),
    KeyKind("UPTIME_KUMA_API_KEY", HOMELAB, "UPTIME_KUMA_URL", kuma_header, kuma_calls),
    KeyKind("NEXTCLOUD_APP_PASSWORD", HOMELAB, "NEXTCLOUD_URL", nextcloud_header, nextcloud_calls, ("NEXTCLOUD_USER",)),
    KeyKind("MEDIA_SERVER_KEY", HOMELAB, "MEDIA_SERVER_URL", media_server_header, media_server_calls),
    KeyKind("MEDIA_REQUEST_KEY", HOMELAB, "MEDIA_REQUEST_URL", request_app_header, request_app_calls, header_name=API_KEY),
)


def is_in_use(kind: KeyKind, settings: dict[str, str]) -> bool:
    return all(settings.get(name) for name in (kind.name, kind.address, *kind.other_settings))


def origin_and_base(address: str, name: str) -> tuple[Origin, str]:
    found = TARGET.fullmatch(address.rstrip("/") + "/")
    if found is None or found[5] is not None:
        raise SettingsError(f"{name} must look like https://<host> or https://<host>:<port>, with no user name or question mark")
    base = found[4].rstrip("/")
    if base:
        refuse_path_tricks(base)
    return Origin(found[1], found[2].lower(), port_of(found[3], found[1])), base


def port_of(text: str | None, scheme: str) -> int:
    port = int(text) if text else DEFAULT_PORTS[scheme]
    if not 0 < port <= MAX_PORT:
        raise BadRequest("the port isn't a real one")
    return port


def plain_http_origins(settings: dict[str, str]) -> frozenset[Origin]:
    named = [address.strip() for address in settings.get(PLAIN_HTTP_SETTING, "").split(",") if address.strip()]
    return frozenset(origin_and_base(address, PLAIN_HTTP_SETTING)[0] for address in named)


def ways_to_write(letter: str) -> list[bytes]:
    units = letter.encode("utf-16-be").hex()
    ways = {letter, json.dumps(letter)[1:-1], json.dumps(letter, ensure_ascii=False)[1:-1], html.escape(letter),
            "".join(f"%{byte:02x}" for byte in letter.encode()), "".join(f"\\u{units[at:at + 4]}" for at in range(0, len(units), 4)),
            f"&#{ord(letter)};", f"&#{ord(letter):03d};", f"&#x{ord(letter):x};", *OTHER_WAYS.get(letter, ())}
    return sorted((way.encode() for way in ways), key=len, reverse=True)


def in_any_case(start: bytes, rest: bytes) -> list[Beginning]:
    return [(first, re.escape(start[1:]) + rest) for first in sorted({start[:1].lower(), start[:1].upper()})]


def letter_by_letter(text: str) -> tuple[list[Beginning], int]:
    ways = [ways_to_write(letter) for letter in text]
    rest = b"".join(b"(?:" + b"|".join(map(re.escape, choices)) + b")" for choices in ways[1:])
    return [beginning for way in ways[0] for beginning in in_any_case(way, rest)], sum(len(choices[0]) for choices in ways)


def whole_letters(encode: Callable[[bytes], bytes], bits: int, data: bytes, letters_before: int) -> bytes:
    first_whole = -(-letters_before * 8 // bits)
    after_last_whole = (letters_before + len(data)) * 8 // bits
    return encode(bytes(letters_before) + data)[first_whole:after_last_whole]


def in_base64(data: bytes, letters_before: int) -> tuple[list[Beginning], int]:
    whole = whole_letters(base64.b64encode, 6, data, letters_before)
    rest = re.escape(whole[1:]).replace(rb"\+", b"[+-]").replace(b"/", b"[/_]") + b"[A-Za-z0-9+/_-]?={0,2}"
    starts = WEB_SAFE_TOO.get(whole[:1], (whole[:1],))
    return [beginning for start in starts for beginning in in_any_case(start, rest)], len(whole) + LONGEST_BASE64_END


def in_base32(data: bytes, letters_before: int) -> tuple[list[Beginning], int]:
    whole = whole_letters(base64.b32encode, 5, data, letters_before)
    return in_any_case(whole, b"[A-Z2-7]?={0,6}"), len(whole) + LONGEST_BASE32_END


def in_hex(data: bytes) -> tuple[list[Beginning], int]:
    first, *others = (f"{byte:02x}".encode() for byte in data)
    return in_any_case(first, b"".join(b"[ :]?" + pair for pair in others)), 3 * len(data) - 1


def in_utf16(text: str, encoding: str) -> tuple[list[Beginning], int]:
    data = text.encode(encoding)
    return in_any_case(data, b""), len(data)


def disguises(text: str) -> list[tuple[list[Beginning], int]]:
    data = text.encode()
    return [letter_by_letter(text), letter_by_letter(text[::-1]), in_hex(data), *(in_base64(data, before) for before in range(3)),
            *(in_base32(data, before) for before in range(5)), *(in_utf16(text, encoding) for encoding in ("utf-16-le", "utf-16-be"))]


def secret_pattern(key: str, real_header: str) -> tuple[re.Pattern[bytes], int]:
    token_value = key.rpartition("=")[2]
    credentials = real_header.partition(" ")[2] or real_header
    texts = [credentials, key] + ([token_value] if len(token_value) >= FEWEST_KEY_CHARS else [])
    found = [disguise for text in texts for disguise in disguises(text)]
    by_first: dict[bytes, list[bytes]] = {}
    for beginnings, _ in found:
        for first, rest in beginnings:
            by_first.setdefault(first, []).append(rest)
    patterns = (re.escape(first) + b"(?i:" + b"|".join(rests) + b")" for first, rests in by_first.items())
    return re.compile(b"|".join(patterns)), max(length for _, length in found)


def made_key(kind: KeyKind, settings: dict[str, str], placeholder: str, ca_file: Path | None) -> Key:
    value = settings[kind.name]
    if len(value) < FEWEST_KEY_CHARS or not value.isprintable():
        raise SettingsError(f"{kind.name} must be at least {FEWEST_KEY_CHARS} characters and printable")
    if not placeholder.startswith(PLACEHOLDER_START) or placeholder == value:
        raise SettingsError(f"{kind.name} has no placeholder. Run: arty-key-proxy on")
    origin, base = origin_and_base(settings[kind.address], kind.address)
    if origin.scheme == "http" and origin not in plain_http_origins(settings):
        raise SettingsError(f"{kind.address} is plain http, so its key would cross the network readable. Use https, or accept "
                            f"that by adding this line to homelab.env: {PLAIN_HTTP_SETTING}={origin} "
                            "(separate several with commas)")
    real_header = kind.header(settings, value)
    try:
        real_header.encode("latin-1")
    except UnicodeEncodeError:
        raise SettingsError(f"{kind.name} holds a character that can't be sent in a header") from None
    if kind.uses_own_ca and origin.scheme == "https" and not (ca_file and ca_file.is_file()):
        raise SettingsError(f"the certificate file {ca_file} for {kind.address} is missing")
    allowed = tuple(replace(rule, base=base) for rule in kind.allowed(settings))
    pattern, longest = secret_pattern(value, real_header)
    return Key(kind.name, kind.tool, origin, allowed, kind.header(settings, placeholder), real_header, pattern, longest,
               str(ca_file) if kind.uses_own_ca else None, kind.header_name)


def made_keys(settings: dict[str, str], placeholders: dict[str, str], ca_file: Path | None) -> list[Key]:
    keys = [made_key(kind, settings, placeholders.get(kind.name, ""), ca_file)
            for kind in KEY_KINDS if is_in_use(kind, settings)]
    if not keys:
        raise SettingsError("homelab.env has no Proxmox, Uptime Kuma, Nextcloud, media server or request app key with its address, so there is nothing to hold")
    return keys


def refuse_path_tricks(path: str) -> None:
    if not PATH.fullmatch(path) or PATH_TRICK.search(path):
        raise BadRequest("the path isn't written plainly")


def read_target(target: str) -> tuple[Origin, str, str]:
    found = TARGET.fullmatch(target)
    if found is None:
        raise BadRequest("the address must be a whole http or https address with no user name")
    scheme, host, port, path, query = found.groups()
    refuse_path_tricks(path)
    return Origin(scheme, host.lower(), port_of(port, scheme)), path, query or ""


def read_headers(lines: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in lines:
        found = HEADER_LINE.fullmatch(line)
        if found is None:
            raise BadRequest("a header line can't be read")
        name = found[1].lower()
        if name in headers and (name in SINGLE_HEADERS or name in SENT_ON):
            raise BadRequest(f"the header {name} came twice")
        headers[name] = found[2]
    return headers


def host_header_matches(value: str, origin: Origin) -> bool:
    lowered = value.lower()
    is_default_port = origin.port == DEFAULT_PORTS[origin.scheme]
    return lowered == f"{origin.host}:{origin.port}" or (is_default_port and lowered == origin.host)


def read_request(head: bytes) -> Asked:
    lines = head.decode("latin-1").split("\r\n")
    first = REQUEST_LINE.fullmatch(lines[0])
    if first is None:
        raise BadRequest("the request line can't be read")
    headers = read_headers(lines[1:])
    origin, path, query = read_target(first[2])
    if not host_header_matches(headers.get("host", ""), origin):
        raise BadRequest("the Host header doesn't match the address")
    if "transfer-encoding" in headers:
        raise BadRequest("chunked bodies aren't taken: send a Content-Length")
    length = headers.get("content-length", "0")
    if not re.fullmatch(r"[0-9]{1,15}", length):
        raise BadRequest("the Content-Length isn't a number")
    return Asked(first[1], origin, path, query, headers, int(length))


def seconds_left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def read_head(connection: socket.socket) -> tuple[bytes, bytes]:
    deadline = time.monotonic() + HEAD_SECONDS
    buffer = bytearray()
    while (end := buffer.find(b"\r\n\r\n")) == -1:
        if len(buffer) > HEAD_LIMIT_BYTES:
            raise BadRequest("the request head is too long")
        connection.settimeout(seconds_left(deadline))
        chunk = connection.recv(CHUNK_BYTES)
        if not chunk:
            raise BadRequest("the request ended early")
        buffer += chunk
    if end > HEAD_LIMIT_BYTES:
        raise BadRequest("the request head is too long")
    return bytes(buffer[:end]), bytes(buffer[end + 4:])


def body_parts(connection: socket.socket, early: bytes, length: int, deadline: float):
    if early:
        yield early
    left = length - len(early)
    while left:
        connection.settimeout(min(IDLE_SECONDS, seconds_left(deadline)))
        chunk = connection.recv(min(CHUNK_BYTES, left))
        if not chunk:
            raise BadRequest("the body ended early")
        left -= len(chunk)
        yield chunk


def same_text(first: str, second: str) -> bool:
    return hmac.compare_digest(first.encode(), second.encode())


def key_for(keys: list[Key], tool: str, asked: Asked) -> Key:
    key = next((key for key in keys if same_text(key.placeholder_header, asked.headers.get(key.header_name, ""))), None)
    if key is None:
        raise Refused("the request carries no placeholder this proxy knows")
    if key.tool != tool:
        raise Refused("that placeholder belongs to another tool")
    if key.origin != asked.origin:
        raise Refused(f"{key.name} isn't meant for that address")
    rule = next((rule for rule in key.allowed if rule.covers(asked.method, asked.path)), None)
    if rule is None:
        raise Refused(f"{key.name} isn't meant for that method and path")
    if not rule.takes_options and (asked.query or asked.body_bytes):
        raise Refused(f"{key.name} takes no options for that path")
    return key


def masked(key: Key, data: bytes) -> bytes:
    return key.secrets.sub(lambda found: b"*" * len(found[0]), data)


def masked_text(key: Key, text: str) -> str:
    return masked(key, text.encode("latin-1", "replace")).decode("latin-1")


def masked_beginning(key: Key, held: bytes) -> bytes:
    ready = len(held) - key.longest_secret + 1
    secrets = [found.span() for found in key.secrets.finditer(held)]
    ready = next((start for start, end in secrets if start < ready < end), ready)
    shown_now = bytearray(held[:max(ready, 0)])
    for start, end in secrets:
        if end <= ready:
            shown_now[start:end] = b"*" * (end - start)
    return bytes(shown_now)


def masked_parts(key: Key, parts):
    held = b""
    for part in parts:
        held += part
        if beginning := masked_beginning(key, held):
            yield beginning
            held = held[len(beginning):]
    if held:
        yield masked(key, held)


def upstream_connection(key: Key) -> http.client.HTTPConnection:
    host = key.origin.host.strip("[]")
    if key.origin.scheme == "http":
        return http.client.HTTPConnection(host, key.origin.port, timeout=CONNECT_SECONDS)
    context = ssl.create_default_context(cafile=key.ca_file)
    return http.client.HTTPSConnection(host, key.origin.port, timeout=CONNECT_SECONDS, context=context)


def send_on(upstream: http.client.HTTPConnection, key: Key, asked: Asked, parts) -> None:
    target = asked.path + (f"?{asked.query}" if asked.query else "")
    upstream.putrequest(asked.method, target, skip_accept_encoding=True)
    upstream.putheader(key.header_name.title(), key.real_header)
    upstream.putheader("Accept-Encoding", "identity")
    upstream.putheader("Connection", "close")
    for name in SENT_ON & asked.headers.keys():
        upstream.putheader(name.title(), asked.headers[name])
    if asked.body_bytes or "content-length" in asked.headers:
        upstream.putheader("Content-Length", str(asked.body_bytes))
    upstream.endheaders()
    upstream.sock.settimeout(ANSWER_SECONDS)
    for part in parts:
        upstream.send(part)


class AnswerReads(io.RawIOBase):
    def __init__(self, upstream: socket.socket, deadline: float):
        self.upstream, self.deadline = upstream, deadline
        self.incoming = upstream.makefile("rb", buffering=0)

    def makefile(self, mode: str) -> io.BufferedReader:
        return io.BufferedReader(self)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int | None:
        self.upstream.settimeout(min(ANSWER_SECONDS, seconds_left(self.deadline)))
        return self.incoming.readinto(buffer)

    def close(self) -> None:
        self.incoming.close()
        super().close()


def answer_begun(upstream: http.client.HTTPConnection, deadline: float) -> http.client.HTTPResponse:
    reads = AnswerReads(upstream.sock, min(deadline, time.monotonic() + ANSWER_SECONDS))
    upstream.response_class = lambda connection, **options: http.client.HTTPResponse(reads, **options)
    response = upstream.getresponse()
    reads.deadline = deadline
    return response


def refuse_a_packed_answer(response: http.client.HTTPResponse) -> None:
    content, transfer = response.getheader("Content-Encoding", "identity"), response.getheader("Transfer-Encoding", "chunked")
    if content.lower() != "identity" or transfer.lower() != "chunked":
        raise UpstreamFailed("the service sent a packed answer, which can't be checked for the key")


def answer_parts(response: http.client.HTTPResponse, deadline: float):
    while chunk := response.read1(CHUNK_BYTES):
        yield chunk
        seconds_left(deadline)
    if response.length:
        raise UpstreamFailed("the service stopped in the middle of its answer")


def answer_head(key: Key, response: http.client.HTTPResponse) -> list[str]:
    title = http.client.responses.get(response.status, "Status")
    kept = [f"{name}: {masked_text(key, value)}" for name, value in response.getheaders() if name.lower() in PASSED_BACK]
    return [f"HTTP/1.1 {response.status} {title}", *kept, "Connection: close"]


def written_head(lines: list[str]) -> bytes:
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", "replace")


def shown(text: str) -> str:
    plain = "".join(character for character in text if character.isascii() and character.isprintable() and character != " ")
    return plain[:SHOWN_CHARS] or NOTHING_SHOWN


def note(entry: Entry) -> None:
    ending = f" refused={json.dumps(entry.refusal)}" if entry.refusal else ""
    request_log.info("tool=%s method=%s host=%s path=%s status=%s sent_bytes=%d received_bytes=%d%s", entry.tool, entry.method,
                     shown(entry.host), shown(entry.path), entry.status, entry.sent_bytes, entry.received_bytes, ending)


def peer_account(connection: socket.socket) -> int:
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, PEER_CREDENTIALS.size)
    return PEER_CREDENTIALS.unpack(credentials)[1]


def refusal_answer(status: int, reason: str) -> bytes:
    body = reason.encode()
    return written_head([f"HTTP/1.1 {status} {http.client.responses[status]}", "Content-Type: text/plain; charset=utf-8",
                         f"Content-Length: {len(body)}", f"{REFUSED_HEADER}: refused", "Connection: close"]) + body


def drain(connection: socket.socket) -> None:
    connection.shutdown(socket.SHUT_WR)
    deadline, taken = time.monotonic() + DRAIN_SECONDS, 0
    while taken < DRAIN_BYTES:
        connection.settimeout(seconds_left(deadline))
        chunk = connection.recv(CHUNK_BYTES)
        if not chunk:
            return
        taken += len(chunk)


def turn_away(connection: socket.socket, status: int, reason: str) -> None:
    with contextlib.suppress(OSError):
        connection.settimeout(DRAIN_SECONDS)
        connection.sendall(refusal_answer(status, reason))
        drain(connection)


class ProxyHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.has_answered = False
        entry = Entry(self.server.tool_asking(self.request))
        try:
            self.pass_on(entry)
        except Refused as refused:
            self.refuse(entry, refused.status, str(refused))
        except TimeoutError:
            self.refuse(entry, 408, "the request took too long")
        except (OSError, http.client.HTTPException) as error:
            self.refuse(entry, 502, f"the connection broke ({type(error).__name__})")
        except Exception as error:
            log.error("a request failed inside the key proxy: %s", type(error).__name__)
            self.refuse(entry, 500, "the key proxy had an error of its own")
        finally:
            note(entry)

    def refuse(self, entry: Entry, status: int, reason: str) -> None:
        entry.refusal = reason
        if not self.has_answered:
            entry.status = str(status)
            turn_away(self.request, status, reason)

    def pass_on(self, entry: Entry) -> None:
        deadline = time.monotonic() + REQUEST_MOST_SECONDS
        head, early = read_head(self.request)
        asked = read_request(head)
        entry.method, entry.host, entry.path = asked.method, str(asked.origin), asked.path
        if len(early) > asked.body_bytes:
            raise BadRequest("there is more after the request")
        entry.sent_bytes = asked.body_bytes
        key = key_for(self.server.keys, entry.tool, asked)
        with contextlib.closing(upstream_connection(key)) as upstream:
            response = self.answer_from(upstream, key, asked, body_parts(self.request, early, asked.body_bytes, deadline), deadline)
            entry.status = str(response.status)
            self.give_back(entry, key, response, deadline)

    def answer_from(self, upstream: http.client.HTTPConnection, key: Key, asked: Asked, parts, deadline: float) -> http.client.HTTPResponse:
        try:
            upstream.connect()
        except OSError as error:
            raise UpstreamFailed(f"couldn't reach {key.origin} ({type(error).__name__})") from None
        send_on(upstream, key, asked, parts)
        try:
            response = answer_begun(upstream, deadline)
        except TimeoutError:
            raise UpstreamFailed(f"{key.origin} took too long to answer") from None
        refuse_a_packed_answer(response)
        return response

    def give_back(self, entry: Entry, key: Key, response: http.client.HTTPResponse, deadline: float) -> None:
        head = answer_head(key, response)
        has_body = response.status not in NO_BODY_STATUSES
        is_chunked = has_body and response.length is None
        if is_chunked:
            head.append("Transfer-Encoding: chunked")
        elif has_body:
            head.append(f"Content-Length: {response.length}")
        self.request.settimeout(IDLE_SECONDS)
        self.has_answered = True
        self.request.sendall(written_head(head))
        for part in masked_parts(key, answer_parts(response, deadline)):
            self.request.sendall(b"%x\r\n%b\r\n" % (len(part), part) if is_chunked else part)
            entry.received_bytes += len(part)
        if is_chunked:
            self.request.sendall(b"0\r\n\r\n")


class KeyProxy(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = WAITING_CONNECTIONS

    def __init__(self, path: Path, keys: list[Key], accounts: dict[int, str], account_of=peer_account):
        self.keys, self.accounts, self.peer_account = keys, accounts, account_of
        self.free_slots = threading.BoundedSemaphore(MOST_CONNECTIONS)
        remove_old_socket(path)
        super().__init__(str(path), ProxyHandler)
        os.chmod(path, OPEN_SOCKET_MODE)

    def tool_asking(self, request: socket.socket) -> str:
        return self.accounts.get(self.peer_account(request), UNKNOWN_TOOL)

    def verify_request(self, request, client_address) -> bool:
        if self.tool_asking(request) != UNKNOWN_TOOL:
            return True
        note(Entry(status=str(Refused.status), refusal=NO_KEYS_HERE))
        with contextlib.suppress(OSError):
            request.setblocking(False)
            request.sendall(refusal_answer(Refused.status, NO_KEYS_HERE))
        return False

    def process_request(self, request, client_address):
        if not self.free_slots.acquire(timeout=QUEUE_SECONDS):
            turn_away(request, 503, "the key proxy is busy")
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.free_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.free_slots.release()


def remove_old_socket(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        if stat.S_ISSOCK(path.lstat().st_mode):
            path.unlink()


def private_opener(path: str, flags: int) -> int:
    return os.open(path, flags, PRIVATE_FILE_MODE)


class PrivateRotatingFile(logging.handlers.RotatingFileHandler):
    def _open(self):
        return open(self.baseFilename, self.mode, encoding=self.encoding, opener=private_opener)


def log_requests_to(path: Path) -> logging.Handler:
    handler = PrivateRotatingFile(path, maxBytes=LOG_FILE_BYTES, backupCount=LOG_FILES_KEPT, encoding="utf-8")
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    request_log.setLevel(logging.INFO)
    request_log.propagate = False
    request_log.addHandler(handler)
    return handler


def tools_by_account(names: dict[str, str]) -> dict[int, str]:
    found = {}
    for tool, account in names.items():
        try:
            found[pwd.getpwnam(account).pw_uid] = tool
        except KeyError:
            raise SettingsError(f"the account {account} doesn't exist. Run: arty-key-proxy on") from None
    return found


def keys_from(options: argparse.Namespace) -> list[Key]:
    try:
        settings, placeholders = (settings_in(path.read_text()) for path in (options.keys, options.placeholders))
    except (OSError, UnicodeDecodeError) as error:
        raise SettingsError(f"a settings file can't be read ({type(error).__name__})") from None
    try:
        return made_keys(settings, placeholders, options.proxmox_ca)
    except BadRequest as error:
        raise SettingsError(f"an address in homelab.env can't be used: {error}") from None


def arguments_from(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Puts the real key into a tool's request, for the one service it is meant for")
    parser.add_argument("--keys", required=True, type=Path)
    parser.add_argument("--placeholders", required=True, type=Path)
    parser.add_argument("--proxmox-ca", type=Path, default=None)
    parser.add_argument("--socket", type=Path, default=Path(LISTEN_SOCKET))
    parser.add_argument("--log", required=True, type=Path)
    return parser.parse_args(argv)


def stop_on_terminate(signal_number, frame):
    raise SystemExit(0)


def main(argv: list[str] | None = None) -> int:
    options = arguments_from(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.raiseExceptions = False
    try:
        keys = keys_from(options)
        log_requests_to(options.log)
        server = KeyProxy(options.socket, keys, tools_by_account(ACCOUNTS))
    except (SettingsError, OSError) as error:
        print(f"key_proxy: {error}", file=sys.stderr)
        return 1
    signal.signal(signal.SIGTERM, stop_on_terminate)
    log.info("holding %s", ", ".join(f"{key.name} for {key.origin}" for key in keys))
    with server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
