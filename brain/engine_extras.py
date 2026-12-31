import hashlib
import http.client
import json
import logging
import re
import socket
import threading
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import home_engine
import secret_scrub

log = logging.getLogger("brain")

ENGINE_PATH = "/api/extra-runtimes"
LIST_SECONDS, SETUP_SECONDS = 10, 3
MOST_ANSWER_BYTES = 1024 * 1024
MOST_RUNTIMES, MOST_REQUIREMENTS = 50, 50
MOST_WORDS = 600
CUT_SHORT = "..."
USABLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
VERSION_WORD = "(?:alpha|beta|cuda|cu|dev|nightly|poly|post|preview|pre|rc|rocm|[a-z])"
PLAIN_VERSION = re.compile(rf"[a-z]?[0-9]+(?:(?:[._+-]{VERSION_WORD}?|{VERSION_WORD})\.?[0-9]+)*(?:[._+-]?{VERSION_WORD})?", re.IGNORECASE | re.ASCII)
MOST_VERSION_CHARS = 40
MOST_LISTED, MOST_NAME_CHARS = 200, 300
MOST_DOWNLOAD_MB = 10 ** 9
LATEST_MOMENT = 253_402_300_799
TEXTS = ("name", "summary", "licence", "licence_notice", "why_not", "install_note", "start_note")
TERMS = "terms"
AGREED_TO = ("name", "version", "licence", "licence_notice", "start_note", "official_project", "download_mb", "sha256")
MARKS = ("can_run", "greyed_out", "can_be_installed", "installed")
MET, NOT_MET, NOT_SURE = "met", "not met", "not sure"
STATUSES = frozenset({MET, NOT_MET, NOT_SURE})
OK, UNAUTHORISED, FORBIDDEN, NOT_FOUND = 200, 401, 403, 404
HAS_NO_LIST = frozenset({NOT_FOUND, 405, 501})

NOT_ANSWERING = "The engine isn't answering, so its extra runtimes can't be shown or changed. Check that it is running."
TOO_SLOW = "The engine took too long to answer. Try again in a moment."
ANOTHER_PROGRAM = ("What answered at the engine's address isn't an engine whose list of extra runtimes Arty can read. It may be another "
                   "program or another version of the engine.")
NO_LIST = "This engine doesn't know extra runtimes. Your models run as before."
KEY_NOT_ACCEPTED = "The engine didn't accept Arty's key for it."
NOT_ALLOWED = "The engine doesn't let Arty do this."
SWITCHED_OFF = ("Installing and using extra runtimes is switched off. To turn it on, put \"extra_runtimes\": true in the engine's own "
                "engine.json and restart the engine.")
A_LINE_IS_NOT_MET = "Not every requirement is met for certain."


class Trouble(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Place:
    address: str
    headers: dict = field(default_factory=dict, repr=False)


class HangUp:
    def __init__(self, connection: http.client.HTTPConnection, seconds: float):
        self.connection, self.sock, self.is_late = connection, None, False
        self.timer = threading.Timer(seconds, self.cut)
        self.timer.daemon = True

    def cut(self) -> None:
        self.is_late = True
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError as error:
                log.debug("the engine had hung up already: %s", type(error).__name__)

    def connect(self) -> None:
        self.timer.start()
        self.connection.connect()
        self.sock = self.connection.sock
        self.connection.auto_open = 0
        if self.is_late:
            raise TimeoutError


def exchange(place: Place, method: str, seconds: float, body: dict | None = None, query: str = "",
             path: str = ENGINE_PATH) -> tuple[int, bytes]:
    parts = urlsplit(place.address)
    make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = make(parts.hostname, parts.port, timeout=seconds)
    line = HangUp(connection, seconds)
    try:
        line.connect()
        connection.request(method, f"{parts.path.rstrip('/')}{path}{query}", json.dumps(body).encode() if body is not None else None,
                           {**place.headers, "Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read(MOST_ANSWER_BYTES + 1)
    except (OSError, http.client.HTTPException) as error:
        if line.is_late or isinstance(error, TimeoutError):
            raise Trouble(503, TOO_SLOW) from None
        is_unreadable = isinstance(error, http.client.HTTPException) and not isinstance(error, http.client.RemoteDisconnected)
        raise Trouble(503, ANOTHER_PROGRAM if is_unreadable else NOT_ANSWERING) from None
    finally:
        line.timer.cancel()
        connection.close()
    if line.is_late:
        raise Trouble(503, TOO_SLOW)
    if len(data) > MOST_ANSWER_BYTES:
        raise Trouble(503, ANOTHER_PROGRAM)
    return response.status, data


def cleaned(raw) -> str:
    if not isinstance(raw, str):
        return ""
    printable = "".join(letter if letter.isprintable() else " " if letter.isspace() else "" for letter in raw[:MOST_WORDS * 4])
    text = secret_scrub.scrubbed(" ".join(printable.split()))
    return text if len(text) <= MOST_WORDS else text[:MOST_WORDS].rstrip() + CUT_SHORT


def in_its_words(text: str) -> str:
    return f'The engine says: "{text}"' if text else "The engine gave no reason."


def parsed(data: bytes) -> dict:
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        raise Trouble(503, ANOTHER_PROGRAM)
    return found


def refusal_of(status: int, data: bytes) -> Trouble:
    if status < 400:
        return Trouble(503, ANOTHER_PROGRAM)
    told = in_its_words(cleaned(home_engine.error_text(data[:home_engine.MOST_ERROR_BYTES])))
    ours = {UNAUTHORISED: f"{KEY_NOT_ACCEPTED} ", FORBIDDEN: f"{NOT_ALLOWED} "}.get(status, "")
    return Trouble(409, ours + told)


def texts_in(raw) -> list[str]:
    return [text for text in map(cleaned, raw[:MOST_LISTED]) if text] if isinstance(raw, list) else []


def model_names_in(raw) -> list[str]:
    return [name for name in texts_in(raw) if len(name) <= MOST_NAME_CHARS]


def reasons_in(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {name: cleaned(raw[name]) for name in model_names_in(list(raw)) if name in raw}


def number_in(raw, highest: int, kinds) -> int | float | None:
    return raw if isinstance(raw, kinds) and not isinstance(raw, bool) and 0 <= raw <= highest else None


def web_address(raw) -> str:
    text = cleaned(raw)
    return text if re.fullmatch(r"https?://\S+", text) else ""


def version_in(raw) -> str:
    text = cleaned(raw)
    return text if len(text) <= MOST_VERSION_CHARS and PLAIN_VERSION.fullmatch(text) else ""


def terms_of(raw: dict) -> str:
    return hashlib.sha256(json.dumps([raw.get(name) for name in AGREED_TO], sort_keys=True).encode()).hexdigest()


def shown_requirement(raw) -> dict:
    if not isinstance(raw, dict):
        raise Trouble(503, ANOTHER_PROGRAM)
    status = raw.get("status")
    return {"needs": cleaned(raw.get("needs")), "has": cleaned(raw.get("has")),
            "status": status if isinstance(status, str) and status in STATUSES else NOT_SURE}


def shown_runtime(raw) -> dict:
    is_one = (isinstance(raw, dict) and isinstance(raw.get("id"), str) and USABLE_ID.fullmatch(raw["id"]) and cleaned(raw.get("name"))
              and isinstance(raw.get("requirements"), list) and all(isinstance(raw.get(mark), bool) for mark in MARKS))
    if not is_one:
        raise Trouble(503, ANOTHER_PROGRAM)
    lines = [shown_requirement(line) for line in raw["requirements"][:MOST_REQUIREMENTS]]
    is_all_met = bool(lines) and all(line["status"] == MET for line in lines) and len(raw["requirements"]) <= MOST_REQUIREMENTS
    can_run = raw["can_run"] and is_all_met
    shown = {"id": raw["id"], **{name: cleaned(raw.get(name)) for name in TEXTS}, "version": version_in(raw.get("version")),
             "official_project": web_address(raw.get("official_project")),
             "download_mb": number_in(raw.get("download_mb"), MOST_DOWNLOAD_MB, int), "requirements": lines,
             "not_stated": texts_in(raw.get("not_stated")), "reads": texts_in(raw.get("reads")), "can_run": can_run,
             "greyed_out": raw["greyed_out"] or not can_run, "can_be_installed": raw["can_be_installed"] and can_run,
             "installed": raw["installed"], "models": model_names_in(raw.get("models")), "went_back": reasons_in(raw.get("went_back")),
             TERMS: terms_of(raw)}
    if raw["can_run"] and not is_all_met:
        shown["why_not"] = ""
    return shown


def shown_best_pick(raw: dict, runtimes: list[dict]) -> dict:
    can_be_picked = any(entry["id"] == raw.get("id") and entry["can_be_installed"] and not entry["greyed_out"] for entry in runtimes)
    is_trusted = can_be_picked or raw.get("id") is None
    return {"id": raw["id"] if can_be_picked else None, "why": cleaned(raw.get("why")) if is_trusted else ""}


def shown_list(status: int, data: bytes) -> dict:
    if status in HAS_NO_LIST:
        raise Trouble(404, NO_LIST)
    if status != OK:
        raise refusal_of(status, data)
    raw = parsed(data)
    is_list = isinstance(raw.get("runtimes"), list) and isinstance(raw.get("switched_on"), bool) and isinstance(raw.get("best_pick"), dict)
    if not is_list:
        raise Trouble(503, ANOTHER_PROGRAM)
    runtimes = [shown_runtime(entry) for entry in raw["runtimes"][:MOST_RUNTIMES]]
    return {"switched_on": raw["switched_on"], "switch_note": cleaned(raw.get("switch_note")),
            "read_at": number_in(raw.get("read_at"), LATEST_MOMENT, (int, float)), "best_pick": shown_best_pick(raw["best_pick"], runtimes),
            "runtimes": runtimes}


def runtimes_at(place: Place, model: str = "", seconds: float | None = None) -> dict:
    query = f"?{urlencode({'model': model})}" if model else ""
    status, data = exchange(place, "GET", LIST_SECONDS if seconds is None else seconds, query=query)
    if model and status == NOT_FOUND:
        raise refusal_of(status, data)
    return shown_list(status, data)


def are_offered(engine: home_engine.Engine) -> bool:
    if engine.style != home_engine.NATIVE:
        return False
    headers = {"Authorization": f"Bearer {engine.key}"} if engine.key else {}
    try:
        return bool(runtimes_at(Place(engine.address, headers), seconds=SETUP_SECONDS)["runtimes"])
    except Trouble as trouble:
        log.info("the setup pages show no extra runtimes: %s", trouble)
        return False
