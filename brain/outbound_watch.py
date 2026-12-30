import contextlib
import contextvars
import http.client
import ipaddress
import logging
import logging.handlers
import os
import threading
import time
import urllib.parse
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import reply_steps
import secret_scrub
import turn_limits
import web_host

from sandbox_rules import confined_tools

LOG_FILE = Path(os.environ.get("OUTBOUND_LOG", "/srv/ai/brain/state/outbound.log"))
LOG_FILE_BYTES = 5 * 1024 * 1024
LOG_FILES_KEPT = 3
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"
PRIVATE_FILE_MODE = 0o600
BIG_UPLOAD_BYTES = 1024 * 1024
SCANNED_BODY_BYTES = 256 * 1024
SHORT_TOKEN_CHARS = 12
LONG_ONE_KIND_TOKEN_CHARS = 24
QUERY_NAME_CHARS = 64
SHOWN_PATH_CHARS = 512
SHOWN_FIELD_CHARS = 253
KNOWN_HOSTS_REFRESH_SECONDS = 300
RECENT_FLAGS_KEPT = 50
BRAIN_ITSELF = "brain"
UNKNOWN_SIZE = "unknown"
SECRET_FLAG = "secret"
BIG_UPLOAD_FLAG = "big_upload"
UNKNOWN_SIZE_FLAG = "unknown_size_upload"
LOOPBACK_NAMES = frozenset({"localhost"})
SENT_ATTRIBUTE = "_outbound_sent"

log = logging.getLogger("brain.outbound")
brain_log = logging.getLogger("brain")
current_tool: contextvars.ContextVar[str] = contextvars.ContextVar("outbound_tool", default=BRAIN_ITSELF)
original_request = http.client.HTTPConnection.request
original_getresponse = http.client.HTTPConnection.getresponse


@dataclass
class Sent:
    tool: str
    method: str
    host: str
    path: str
    size: int | None
    flags: tuple[str, ...]
    started: float


def no_addresses() -> list[str]:
    return []


class KnownHosts:
    def __init__(self, addresses=no_addresses, clock=time.monotonic):
        self.addresses = addresses
        self.clock = clock
        self.hosts: frozenset[str] = frozenset()
        self.loaded_at: float | None = None
        self.loading = False
        self.lock = threading.Lock()

    def use(self, addresses) -> None:
        with self.lock:
            self.addresses, self.hosts, self.loaded_at, self.loading = addresses, frozenset(), None, False

    def is_due(self) -> bool:
        return self.loaded_at is None or self.clock() - self.loaded_at >= KNOWN_HOSTS_REFRESH_SECONDS

    def current(self) -> frozenset[str]:
        with self.lock:
            refreshing = self.is_due() and not self.loading
            self.loading = self.loading or refreshing
            hosts = self.hosts
        if not refreshing:
            return hosts
        fresh = hosts
        try:
            fresh = self.loaded()
        finally:
            with self.lock:
                self.hosts, self.loaded_at, self.loading = fresh, self.clock(), False
        return fresh

    def loaded(self) -> frozenset[str]:
        try:
            listed = self.addresses()
            return frozenset(host for host in (host_of_address(address) for address in listed) if host)
        except Exception as error:  # noqa: BLE001
            brain_log.warning("outbound watch: couldn't read the configured services, keeping the last list: %s: %s",
                              type(error).__name__, secret_scrub.error_text(error))
            return self.hosts

    def includes(self, host: str) -> bool:
        return is_loopback(host) or web_host.is_at_or_under(host, self.current())


class Tally:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = 0
        self.flagged = {SECRET_FLAG: 0, BIG_UPLOAD_FLAG: 0, UNKNOWN_SIZE_FLAG: 0}
        self.recent: deque = deque(maxlen=RECENT_FLAGS_KEPT)

    def count(self, sent: Sent, status: str) -> None:
        with self.lock:
            self.requests += 1
            for flag in sent.flags:
                self.flagged[flag] += 1
            if sent.flags:
                self.recent.append({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "tool": sent.tool, "method": sent.method,
                                    "host": sent.host, "path": sent.path, "sent_bytes": sent.size,
                                    "status": status, "flags": list(sent.flags)})

    def summary(self) -> dict:
        with self.lock:
            return {"requests": self.requests, "flagged": dict(self.flagged), "recent_flags": list(reversed(self.recent))}


known_hosts = KnownHosts()
tally = Tally()


def host_of_address(address) -> str:
    text = str(address or "").strip()
    if not text:
        return ""
    try:
        return web_host.host_of(text) if "://" in text else web_host.canonical_host(text)
    except web_host.UnclearAddress as error:
        brain_log.warning("outbound watch: a configured service address isn't used: %s", error)
        return ""


def is_loopback(host: str) -> bool:
    plain = (host or "").strip("[]").lower()
    if plain in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(plain).is_loopback
    except ValueError:
        return False


def printable(text, most: int = SHOWN_FIELD_CHARS) -> str:
    return "".join(character for character in str(text) if character.isprintable() and not character.isspace())[:most]


def is_token_like(part: str) -> bool:
    if any(c.isalpha() for c in part) and any(c.isdigit() for c in part):
        return len(part) >= SHORT_TOKEN_CHARS
    return len(part) >= LONG_ONE_KIND_TOKEN_CHARS and (part.isalpha() or part.isdigit())


def looks_secret(text: str) -> bool:
    return bool(text) and (secret_scrub.holds_a_known_value(text) or secret_scrub.scrubbed(text) != text)


def is_secret_part(part: str) -> bool:
    return is_token_like(part) or looks_secret(part)


def shown_part(raw: str, most: int = SHOWN_PATH_CHARS) -> str:
    return secret_scrub.MASK if is_secret_part(urllib.parse.unquote(raw)) else printable(raw, most)


def query_names(query: str) -> list[str]:
    return [shown_part(pair.partition("=")[0], QUERY_NAME_CHARS) for pair in query.split("&") if pair]


def shown_path(target: str) -> str:
    parts = urllib.parse.urlsplit(target or "/")
    path = "/".join(shown_part(part) for part in (parts.path or "/").split("/"))
    names = query_names(parts.query)
    return printable(secret_scrub.scrubbed(path + (f"?{'&'.join(names)}" if names else "")), SHOWN_PATH_CHARS)


def is_an_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def shown_host(host: str) -> str:
    if is_an_ip_address(host):
        return printable(host)
    labels = (secret_scrub.MASK if looks_secret(label) else label for label in host.split("."))
    return printable(secret_scrub.scrubbed(".".join(labels)))


def target_host(connection: http.client.HTTPConnection, target: str) -> str:
    named = urllib.parse.urlsplit(target or "").hostname if "://" in (target or "") else None
    host = named or getattr(connection, "_tunnel_host", None) or connection.host
    try:
        return web_host.canonical_host(host)
    except web_host.UnclearAddress:
        return str(host).lower()


def original_hosts(connection: http.client.HTTPConnection, target: str) -> list[str]:
    named = urllib.parse.urlsplit(target).netloc.rpartition("@")[2] if "://" in (target or "") else ""
    return [str(host) for host in (named, getattr(connection, "_tunnel_host", None), connection.host) if host]


def header_value(headers, name: str) -> str:
    for key, value in dict(headers or {}).items():
        if str(key).lower() == name:
            return str(value)
    return ""


def body_size(body, headers) -> int | None:
    if body is None:
        return 0
    if isinstance(body, str):
        return len(body)
    if isinstance(body, memoryview):
        return body.nbytes
    if isinstance(body, (bytes, bytearray)):
        return len(body)
    stated = header_value(headers, "content-length")
    return int(stated) if stated.isdigit() else None


def scanned_text(body) -> str:
    if isinstance(body, str):
        return body[:SCANNED_BODY_BYTES]
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body[:SCANNED_BODY_BYTES]).decode("utf-8", errors="replace")
    return ""


def header_lines(headers) -> list[str]:
    return [f"{key}: {value}" for key, value in dict(headers or {}).items()]


def carries_a_secret(hosts: list[str], target: str, headers, body) -> bool:
    texts = (*hosts, target or "", urllib.parse.unquote(target or ""), *header_lines(headers), scanned_text(body))
    return any(looks_secret(text) for text in texts)


def flags_for(host: str, hosts: list[str], target: str, headers, body, size: int | None) -> tuple[str, ...]:
    if known_hosts.includes(host):
        return ()
    flags = []
    if carries_a_secret([host, *hosts], target, headers, body):
        flags.append(SECRET_FLAG)
    if size is None:
        flags.append(UNKNOWN_SIZE_FLAG)
    elif size > BIG_UPLOAD_BYTES:
        flags.append(BIG_UPLOAD_FLAG)
    return tuple(flags)


def watch_failed(error: Exception) -> None:
    brain_log.warning("outbound watch: %s: %s while recording a request, which goes on unwatched", type(error).__name__,
                      secret_scrub.error_text(error))


def recorded(sent: Sent, status: str) -> None:
    tally.count(sent, status)
    milliseconds = round((time.monotonic() - sent.started) * 1000)
    size = UNKNOWN_SIZE if sent.size is None else sent.size
    line = (f"tool={sent.tool} method={sent.method} host={sent.host} path={sent.path} sent_bytes={size} "
            f"status={printable(status)} ms={milliseconds}")
    if not sent.flags:
        log.info("%s", line)
        return
    log.warning("%s flagged=%s", line, ",".join(sent.flags))
    brain_log.warning("outbound watch: %s to the unlisted host %s by %s (%s, log only)", " and ".join(sent.flags),
                      sent.host, sent.tool, sent.method)


def noted(sent: Sent | None, status: str) -> None:
    if sent is None:
        return
    try:
        recorded(sent, status)
    except Exception as error:  # noqa: BLE001
        watch_failed(error)


def failed_status(error: BaseException) -> str:
    return f"failed:{type(error).__name__}"


def made_sent(method: str, host: str, hosts: list[str], target: str, headers, body, size: int | None) -> Sent:
    return Sent(printable(current_tool.get()), printable(method).upper(), shown_host(host), shown_path(target),
                size, flags_for(host, hosts, target, headers, body, size), time.monotonic())


def sent_safely(make) -> Sent | None:
    try:
        return make()
    except Exception as error:  # noqa: BLE001
        watch_failed(error)
        return None


def watched_request(self, method, url, body=None, headers={}, *, encode_chunked=False):
    sent = sent_safely(lambda: made_sent(method, target_host(self, url), original_hosts(self, url), url, headers, body,
                                         body_size(body, headers)))
    setattr(self, SENT_ATTRIBUTE, sent)
    try:
        return original_request(self, method, url, body, headers, encode_chunked=encode_chunked)
    except BaseException as error:
        setattr(self, SENT_ATTRIBUTE, None)
        noted(sent, failed_status(error))
        raise


def watched_getresponse(self):
    sent = getattr(self, SENT_ATTRIBUTE, None)
    setattr(self, SENT_ATTRIBUTE, None)
    try:
        response = original_getresponse(self)
    except BaseException as error:
        noted(sent, failed_status(error))
        raise
    noted(sent, str(response.status))
    return response


@contextlib.contextmanager
def for_tool(name: str):
    token = current_tool.set(str(name or BRAIN_ITSELF))
    try:
        yield
    finally:
        current_tool.reset(token)


def keeping_the_tool(work):
    import leak_guard

    work = leak_guard.carrying(reply_steps.carrying(turn_limits.carrying(work)))
    name = current_tool.get()
    confined = confined_tools.get()

    def work_as_that_tool(*arguments, **keywords):
        token = confined_tools.set(confined)
        try:
            with for_tool(name):
                return work(*arguments, **keywords)
        finally:
            confined_tools.reset(token)
    return work_as_that_tool


@contextlib.contextmanager
def watched_session(method: str, host: str, size: int = 0):
    sent = sent_safely(lambda: made_sent(method, host_of_address(host), [str(host or "")], "", {}, None, size))
    try:
        yield
    except BaseException as error:
        noted(sent, failed_status(error))
        raise
    noted(sent, "ok")


class PrivateRotatingFile(logging.handlers.RotatingFileHandler):
    def _open(self):
        descriptor = os.open(self.baseFilename, os.O_WRONLY | os.O_APPEND | os.O_CREAT, PRIVATE_FILE_MODE)
        os.fchmod(descriptor, PRIVATE_FILE_MODE)
        return os.fdopen(descriptor, self.mode, encoding=self.encoding, errors=self.errors)


def has_a_log_file(path: Path) -> bool:
    wanted = os.path.abspath(path)
    return any(isinstance(handler, PrivateRotatingFile) and handler.baseFilename == wanted for handler in log.handlers)


def attach_log_file(path: Path) -> None:
    if has_a_log_file(path):
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = PrivateRotatingFile(path, maxBytes=LOG_FILE_BYTES, backupCount=LOG_FILES_KEPT, encoding="utf-8")
    except OSError as error:
        brain_log.warning("outbound watch: couldn't open %s, so outbound requests are only counted: %s", path, error)
        return
    handler.setFormatter(secret_scrub.ScrubbingFormatter(logging.Formatter(LOG_FORMAT)))
    log.addHandler(handler)


def install(addresses=no_addresses, path: Path = LOG_FILE) -> None:
    known_hosts.use(addresses)
    known_hosts.current()
    log.setLevel(logging.INFO)
    log.propagate = False
    attach_log_file(path)
    http.client.HTTPConnection.request = watched_request
    http.client.HTTPConnection.getresponse = watched_getresponse


def summary() -> dict:
    return {**tally.summary(), "big_upload_bytes": BIG_UPLOAD_BYTES, "blocking": False}
