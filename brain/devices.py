import collections
import hashlib
import ipaddress
import re
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_HALF = 4
LIFETIME_SECONDS = 600
POLL_SECONDS = 3
MAX_PER_ADDRESS = 3
IPV6_NETWORK_BITS = 64
MAX_PENDING = 50
MAX_STARTS_PER_MINUTE = 20
START_WINDOW_SECONDS = 60
DEVICE_KEY_PREFIX = "arty_dev_"
HOME_KEY_PREFIX = "arty_home_"
HOME_VOICE_KIND = "home_voice"
MAX_NAME_CHARS = 80
UNNAMED = "A device"
MAX_ACTIVE_DEVICES = 100
APPROVE_PAGE_PATH = "/arty-devices.html"
WEB_SCHEMES = ("http", "https")
PENDING, APPROVED, DENIED = "pending", "approved", "denied"
EXPIRED, USED, REFUSED, UNKNOWN = "expired", "used", "refused", "unknown"
ENDINGS = {PENDING: EXPIRED, APPROVED: USED, DENIED: REFUSED}
ENDED_KEPT_SECONDS = 3600
NOT_PRINTABLE = re.compile(r"[\x00-\x1f\x7f]+")


class DeviceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Request:
    device_code: str
    user_code: str
    name: str
    address: str
    created: float
    state: str = PENDING


def normalised_code(code: str) -> str:
    letters = re.sub(r"[\s-]", "", str(code or "")).upper()
    return f"{letters[:CODE_HALF]}-{letters[CODE_HALF:]}" if len(letters) == 2 * CODE_HALF else ""


def cleaned_name(name: str) -> str:
    return " ".join(NOT_PRINTABLE.sub(" ", str(name or "")).split())[:MAX_NAME_CHARS] or UNNAMED


def approve_page(starfire_url: str) -> str:
    parts = urlsplit(str(starfire_url or "").strip())
    if parts.scheme not in WEB_SCHEMES or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}{APPROVE_PAGE_PATH}"


def address_group(address: str) -> str:
    text = str(address or "").strip()
    try:
        parsed = ipaddress.ip_address(text.strip("[]").split("%")[0])
    except ValueError:
        return text
    if parsed.version == 6 and parsed.ipv4_mapped:
        return str(parsed.ipv4_mapped)
    if parsed.version == 6:
        return str(ipaddress.ip_network(f"{parsed}/{IPV6_NETWORK_BITS}", strict=False))
    return str(parsed)


def new_device_key(kind: str = "") -> str:
    return (HOME_KEY_PREFIX if kind == HOME_VOICE_KIND else DEVICE_KEY_PREFIX) + secrets.token_urlsafe(32)


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest()


def new_user_code() -> str:
    letters = "".join(secrets.choice(CODE_ALPHABET) for _ in range(2 * CODE_HALF))
    return f"{letters[:CODE_HALF]}-{letters[CODE_HALF:]}"


class Requests:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.by_device = {}
        self.recent_starts = collections.deque()
        self.ended = {}

    def expired(self, request: Request) -> bool:
        return self.clock() - request.created > LIFETIME_SECONDS

    def prune(self) -> None:
        for device_code in [code for code, request in self.by_device.items() if self.expired(request)]:
            self.end(device_code)
        for user_code in [code for code, (_, ended) in self.ended.items() if self.clock() - ended > ENDED_KEPT_SECONDS]:
            del self.ended[user_code]

    def end(self, device_code: str) -> None:
        request = self.by_device.pop(device_code)
        self.ended[request.user_code] = ENDINGS[request.state], self.clock()

    def by_user_code(self, user_code: str) -> Request | None:
        wanted = normalised_code(user_code)
        return next((request for request in self.by_device.values() if request.user_code == wanted), None)

    def too_many_recent_starts(self) -> bool:
        while self.recent_starts and self.clock() - self.recent_starts[0] > START_WINDOW_SECONDS:
            self.recent_starts.popleft()
        return len(self.recent_starts) >= MAX_STARTS_PER_MINUTE

    def start(self, name: str, address: str) -> Request:
        with self.lock:
            self.prune()
            if self.too_many_recent_starts():
                raise DeviceError(429, "too many devices asked to be approved just now; try again in a minute")
            if len(self.by_device) >= MAX_PENDING:
                raise DeviceError(429, "too many devices are waiting to be approved; try again in a few minutes")
            group = address_group(address)
            if sum(address_group(request.address) == group for request in self.by_device.values()) >= MAX_PER_ADDRESS:
                raise DeviceError(429, "this device already has requests waiting; approve or let them run out first")
            user_code = new_user_code()
            while self.by_user_code(user_code) or user_code in self.ended:
                user_code = new_user_code()
            request = Request(secrets.token_urlsafe(32), user_code, cleaned_name(name), address, self.clock())
            self.by_device[request.device_code] = request
            self.recent_starts.append(self.clock())
            return request

    def pending(self, user_code: str) -> Request | None:
        with self.lock:
            self.prune()
            request = self.by_user_code(user_code)
            return request if request and request.state == PENDING else None

    def how_it_ended(self, user_code: str) -> str:
        with self.lock:
            self.prune()
            request = self.by_user_code(user_code)
            if request is not None:
                return ENDINGS[request.state]
            ending, _ = self.ended.get(normalised_code(user_code), (UNKNOWN, None))
            return ending

    def answer(self, user_code: str, approve: bool) -> bool:
        with self.lock:
            self.prune()
            request = self.by_user_code(user_code)
            if request is None or request.state != PENDING:
                return False
            request.state = APPROVED if approve else DENIED
            return True

    def collect(self, device_code: str, key) -> tuple[int, dict]:
        with self.lock:
            self.prune()
            request = self.by_device.get(device_code)
            if request is None:
                return 410, {"error": "expired"}
            if request.state == PENDING:
                return 202, {"status": "pending"}
            self.end(device_code)
            if request.state == DENIED:
                return 403, {"error": "denied"}
            return 200, {"api_key": key(request) if callable(key) else key}

    def seconds_left(self, request: Request) -> int:
        return max(0, int(LIFETIME_SECONDS - (self.clock() - request.created)))

    def seconds_waited(self, request: Request) -> int:
        return int(self.clock() - request.created)
