import base64
import binascii
import contextlib
import http.client
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import settings
from api_support import same_secret

log = logging.getLogger("brain.picture_service")

HEALTH_SECONDS = 3
HEALTH_KEPT_SECONDS = 10
GENERATION_TIMEOUT_SECONDS = 210
WATCH_SECONDS = 0.25
MOST_ANSWER_BYTES = 24 * 1024 * 1024
MOST_REASON_CHARS = 160
PNG_START = b"\x89PNG\r\n\x1a\n"
MUST_BE_NO = frozenset({"nakedness", "people", "young", "known_person"})
THIS_MACHINE = frozenset({"127.0.0.1", "localhost", "::1"})
NOT_SET_UP = "Picture making isn't set up on this Arty yet."
NOT_ANSWERING = "The picture maker isn't answering."
NOT_READY = "The picture maker isn't ready yet."
NO_CHECK = "The check that looks at every picture isn't ready, so no pictures are made."
NO_ROOM = "There isn't enough free room on the graphics card for pictures right now."


class PictureRefused(Exception):
    pass


class TryLater(Exception):
    pass


class DrawingFailed(Exception):
    pass


def is_set_up() -> bool:
    address = urlsplit(settings.IMAGE_GEN_URL)
    return address.scheme == "http" and address.hostname in THIS_MACHINE and bool(settings.IMAGE_GEN_KEY)


def is_the_service(authorization: str) -> bool:
    return is_set_up() and same_secret(authorization, f"Bearer {settings.IMAGE_GEN_KEY}")


def connection(seconds: float) -> http.client.HTTPConnection:
    address = urlsplit(settings.IMAGE_GEN_URL)
    return http.client.HTTPConnection(address.hostname, address.port, timeout=seconds)


def one_line(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:MOST_REASON_CHARS]


def asked_health() -> dict | None:
    with contextlib.closing(connection(HEALTH_SECONDS)) as link:
        try:
            link.request("GET", "/health")
            answer = json.loads(link.getresponse().read(MOST_ANSWER_BYTES))
        except (OSError, http.client.HTTPException, ValueError) as error:
            log.info("the picture service gave no health answer: %s", type(error).__name__)
            return None
    return answer if isinstance(answer, dict) else None


class KnownHealth:
    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.read_at, self.answer = float("-inf"), None

    def current(self) -> dict | None:
        with self.lock:
            if self.clock() - self.read_at >= HEALTH_KEPT_SECONDS:
                self.answer, self.read_at = asked_health(), self.clock()
            return self.answer


known_health = KnownHealth()


def problem() -> str:
    if not is_set_up():
        return NOT_SET_UP
    health = known_health.current()
    if health is None:
        return NOT_ANSWERING
    if health.get("picture_check") != "ready":
        return NO_CHECK
    if health.get("model_ready") is not True:
        log.info("the picture service isn't ready: %s", one_line(health.get("reason")))
        return NOT_READY
    needed, free = health.get("vram_needed_mb"), health.get("vram_free_mb")
    return NO_ROOM if isinstance(needed, int) and isinstance(free, int) and free < needed else ""


def checked_png(answer) -> bytes:
    try:
        [picture] = answer["data"]
        found, png = picture["checked"], base64.b64decode(picture["b64_json"], validate=True)
        is_clean = set(found) == MUST_BE_NO and all(answer == "no" for answer in found.values())
    except (KeyError, TypeError, ValueError, AttributeError, binascii.Error):
        raise DrawingFailed("the picture service gave a broken answer") from None
    if not is_clean:
        raise PictureRefused("the picture came without a clean check")
    if not png.startswith(PNG_START):
        raise DrawingFailed("the picture service sent something that isn't a picture")
    return png


def read_reply(status: int, raw: bytes) -> bytes:
    if status == 422:
        raise PictureRefused("the picture service refused it")
    if status == 503:
        raise TryLater("the picture service is busy")
    if status != 200 or len(raw) > MOST_ANSWER_BYTES:
        raise DrawingFailed(f"the picture service answered {status}")
    try:
        return checked_png(json.loads(raw))
    except ValueError:
        raise DrawingFailed("the picture service gave a broken answer") from None


def draw(wish: str, size: str, check_wanted: Callable[[], None]) -> bytes:
    link = connection(GENERATION_TIMEOUT_SECONDS)
    link.connect()
    outcome: dict = {}

    def ask() -> None:
        try:
            link.request("POST", "/v1/images/generations", json.dumps({"prompt": wish, "size": size, "n": 1, "response_format": "b64_json"}),
                         {"Content-Type": "application/json", "Authorization": f"Bearer {settings.IMAGE_GEN_KEY}"})
            response = link.getresponse()
            outcome["reply"] = response.status, response.read(MOST_ANSWER_BYTES + 1)
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as error:
            outcome["error"] = error

    asking = threading.Thread(target=ask, name="picture-request", daemon=True)
    asking.start()
    try:
        while asking.is_alive():
            check_wanted()
            asking.join(WATCH_SECONDS)
        check_wanted()
    finally:
        hang_up(link)
    if "reply" not in outcome:
        raise DrawingFailed(f"the picture service hung up: {type(outcome.get('error')).__name__}")
    return read_reply(*outcome["reply"])


def hang_up(link: http.client.HTTPConnection) -> None:
    held = link.sock
    if held is not None:
        with contextlib.suppress(OSError):
            held.shutdown(2)
    link.close()
