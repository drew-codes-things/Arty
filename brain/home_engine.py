import contextlib
import http.client
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import app_settings
import engine_wire
import online_wire
import private_files

FILE_SETTING = "ARTY_HOME_ENGINE_FILE"
LIVE_FILE = "/srv/ai/secrets/brain/home-engine.json"
NAMES_SETTING = "ARTY_HOME_ENGINE_NAMES"
CHAT, NATIVE = "chat", "native"
STYLES = (CHAT, NATIVE)
CHAT_ENDINGS = ("/chat/completions", "/models")
VERSION_FOLDER = "/v1"
USABLE_KEY = re.compile(r"[!-~]{1,1000}")
MOST_ADDRESS_CHARS = 500
LOOK_SECONDS = 10
REPLY_SECONDS = 600
MOST_ANSWER_BYTES = 64 * 1024 * 1024
MOST_LINE_BYTES = 4 * 1024 * 1024
MOST_ERROR_BYTES = 16 * 1024
OK = 200
MAYBE_REFUSED_FOR_ITS_EXTRAS = frozenset({400, 422})
NOT_ANSWERING = "the engine isn't answering"
A_WEB_PAGE = "a web page answered there, not an engine; check the address and the port"
NOT_AN_ADDRESS = "the address must start with http:// or https://, with no user name, question mark or # in it"
NOT_AT_HOME = "that address is not on this machine or the home network"
NOT_A_KEY = "the key may only hold plain characters without spaces"


class NotUsable(ValueError):
    pass


class EngineError(Exception):
    def __init__(self, status: int, text: str, raw: bytes = b""):
        super().__init__(text)
        self.status, self.raw = status, raw


@dataclass(frozen=True)
class Engine:
    address: str
    style: str = CHAT
    key: str = field(default="", repr=False)
    models: dict = field(default_factory=dict)

    def path(self, ending: str) -> str:
        return urlsplit(self.address).path + ending


def home_names() -> frozenset[str]:
    return frozenset(name.strip().lower() for name in os.environ.get(NAMES_SETTING, "").split(",") if name.strip())


def is_at_home(address: str) -> bool:
    host = (urlsplit(address).hostname or "").lower()
    return app_settings.is_local_host(host) or host in home_names()


def cleaned_address(raw) -> str:
    text = raw.strip().rstrip("/") if isinstance(raw, str) else ""
    is_plain = text.isascii() and text.isprintable() and not set(text) & set(" \\?#") and len(text) <= MOST_ADDRESS_CHARS
    try:
        parts = urlsplit(text)
        is_web = parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc and parts.port != 0
    except ValueError:
        is_web = False
    if not is_plain or not is_web:
        raise NotUsable(NOT_AN_ADDRESS)
    return next((text.removesuffix(ending) for ending in CHAT_ENDINGS if text.endswith(ending)), text)


def cleaned_key(raw) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    if text and not USABLE_KEY.fullmatch(text):
        raise NotUsable(NOT_A_KEY)
    return text


def settings_path() -> Path:
    return Path(os.environ.get(FILE_SETTING) or LIVE_FILE)


def saved() -> Engine | None:
    try:
        found = json.loads(settings_path().read_text(encoding="utf-8"))
        engine = Engine(cleaned_address(found["address"]), found["style"], cleaned_key(found.get("key")), dict(found.get("models") or {}))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise NotUsable(f"the saved engine settings can't be read ({type(error).__name__})") from None
    if engine.style not in STYLES or not is_at_home(engine.address):
        raise NotUsable(NOT_AT_HOME)
    return engine


def save(engine: Engine) -> None:
    if not is_at_home(engine.address):
        raise NotUsable(NOT_AT_HOME)
    private_files.write_json(settings_path(), {"address": engine.address, "style": engine.style, "key": engine.key, "models": engine.models})


def forget() -> None:
    settings_path().unlink(missing_ok=True)


def connection_to(engine: Engine, seconds: float) -> http.client.HTTPConnection:
    parts = urlsplit(engine.address)
    make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    return make(parts.hostname, parts.port, timeout=seconds)


def error_text(raw: bytes) -> str:
    text = raw.decode(errors="replace")
    with contextlib.suppress(ValueError):
        found = json.loads(text)
        told = found.get("error") if isinstance(found, dict) else None
        told = told.get("message") if isinstance(told, dict) else told
        if isinstance(told, str) and told:
            return told
    return A_WEB_PAGE if text.lstrip().startswith("<") else text.strip() or "no details given"


@contextlib.contextmanager
def answer_from(engine: Engine, method: str, ending: str, body: dict | None = None, seconds: float = REPLY_SECONDS):
    connection = connection_to(engine, seconds)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {engine.key}"} if engine.key else {})}
    try:
        try:
            connection.request(method, engine.path(ending), json.dumps(body).encode() if body is not None else None, headers)
            response = connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            raise EngineError(503, f"{NOT_ANSWERING} ({type(error).__name__})") from None
        if response.status != OK:
            raw = response.read(MOST_ERROR_BYTES)
            raise EngineError(response.status if response.status >= 400 else 502, error_text(raw), raw)
        yield response
    finally:
        connection.close()


def read_json(response: http.client.HTTPResponse):
    data = response.read(MOST_ANSWER_BYTES + 1)
    if len(data) > MOST_ANSWER_BYTES:
        raise online_wire.BadReply("the engine's answer is far too long")
    return json.loads(data)


def asked(engine: Engine, method: str, ending: str, body: dict | None = None, seconds: float = REPLY_SECONDS):
    try:
        with answer_from(engine, method, ending, body, seconds) as response:
            return read_json(response)
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise EngineError(502, f"the engine's answer can't be read ({type(error).__name__})") from None


def speaks_native(engine: Engine) -> bool:
    try:
        version = asked(engine, "GET", "/api/version", seconds=LOOK_SECONDS)
        tags = asked(engine, "GET", "/api/tags", seconds=LOOK_SECONDS)
    except EngineError:
        return False
    return isinstance(version, dict) and "version" in version and isinstance(tags, dict) and isinstance(tags.get("models"), list)


def with_its_style(address: str, key: str) -> Engine:
    root = address.removesuffix(VERSION_FOLDER)
    if is_at_home(address) and speaks_native(native := Engine(root, NATIVE, key)):
        return native
    last_folder = urlsplit(address).path.rsplit("/", 1)[-1]
    has_version = bool(re.fullmatch(r"v\d+\w*", last_folder))
    return Engine(address if has_version else address + VERSION_FOLDER, CHAT, key)


def listed_natively(engine: Engine) -> list[dict]:
    found = []
    for entry in asked(engine, "GET", "/api/tags", seconds=LOOK_SECONDS)["models"]:
        name = entry.get("name") if isinstance(entry, dict) else None
        if isinstance(name, str) and name:
            found.append({"name": name, "context_tokens": 0, "bytes": entry.get("size") or 0})
    return found


def listed(engine: Engine) -> list[dict]:
    if engine.style == NATIVE:
        return listed_natively(engine)
    raw = asked(engine, "GET", "/models", seconds=LOOK_SECONDS)
    try:
        return engine_wire.models_in(raw)
    except online_wire.BadReply as error:
        raise EngineError(502, str(error)) from None


def events_in(response):
    while line := response.readline(MOST_LINE_BYTES + 1):
        if len(line) > MOST_LINE_BYTES:
            raise online_wire.BadReply("the engine's answer is far too long")
        text = line.decode(errors="replace").strip()
        if text.startswith(engine_wire.DATA_START):
            yield text.removeprefix(engine_wire.DATA_START).strip()


_refuse_extras: set[str] = set()


@contextlib.contextmanager
def chat_answer(engine: Engine, body: dict, streams: bool, seconds: float = REPLY_SECONDS):
    has_extras = engine.address not in _refuse_extras and bool(engine_wire.extras_for(body))
    with contextlib.ExitStack() as cleanup:
        try:
            response = cleanup.enter_context(answer_from(engine, "POST", "/chat/completions", engine_wire.chat_request(body, streams, has_extras), seconds))
        except EngineError as error:
            if not has_extras or error.status not in MAYBE_REFUSED_FOR_ITS_EXTRAS:
                raise
            response = cleanup.enter_context(answer_from(engine, "POST", "/chat/completions", engine_wire.chat_request(body, streams, False), seconds))
            _refuse_extras.add(engine.address)
        yield response


def whole_chat(engine: Engine, body: dict, seconds: float = REPLY_SECONDS) -> dict:
    model = str(body.get("model") or "")
    if engine.style == NATIVE:
        return asked(engine, "POST", "/api/chat", {**body, "stream": False}, seconds)
    try:
        with chat_answer(engine, body, False, seconds) as response:
            return engine_wire.whole_answer(read_json(response), model)
    except online_wire.ReportedError as error:
        raise EngineError(502, str(error)) from None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        raise EngineError(502, f"the engine's answer can't be read ({type(error).__name__})") from None
