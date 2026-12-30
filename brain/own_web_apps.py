import contextlib
import contextvars
import http.client
import json
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

import app_settings
import tryout_places

SETTINGS_FILE = app_settings.settings_file("OWN_APPS_ENV", "/srv/ai/secrets/own-apps.env")
TIMEOUT_SECONDS = 30
MOST_ANSWER_BYTES = 2 * 1024 * 1024
MOST_ERROR_CHARS = 200
NO_DETAILS = "no details"
MOST_ERROR_WORD_CHARS = 24
SIGN_OF_A_LINK = re.compile(r"//|\\|\.[^\W\d_]")
NOT_PLAIN_TEXT = re.compile(r"[^\w .,;:'%()#/+-]+")
TASKS = "TASKS"
READ_LATER = "READ_LATER"
KEEP = "KEEP"
MAIL_SORTER = "MAIL_SORTER"
API_WATCHTOWER = "API_WATCHTOWER"
HOME_ASSISTANT = "HOME_ASSISTANT"
APP_NAMES = {TASKS: "Starfire Tasks", READ_LATER: "Starfire Read Later", KEEP: "Starfire Notes",
             MAIL_SORTER: "MailSorter", API_WATCHTOWER: "API Watchtower", HOME_ASSISTANT: "Home Assistant"}


class WebAppError(RuntimeError):
    pass


class NotReached(WebAppError):
    pass


class TooSlow(WebAppError):
    pass


class AnsweredWithAnError(WebAppError):
    def __init__(self, name: str, status: int, details: str):
        super().__init__(f"the {name} app answered {status}: {details}")
        self.status = status


@dataclass(frozen=True)
class WebAppSettings:
    app: str
    url: str
    key: str = field(repr=False)

    @property
    def name(self) -> str:
        return APP_NAMES[self.app]


class Deadline:
    def __init__(self, seconds: float):
        self.is_over = False
        self._link = None
        self._timer = threading.Timer(seconds, contextvars.copy_context().run, args=(self.hang_up,))
        self._timer.daemon = True

    def __enter__(self):
        self._timer.start()
        return self

    def __exit__(self, *_):
        self._timer.cancel()

    def hold(self, link: socket.socket) -> None:
        self._link = link
        if self.is_over:
            self.hang_up()

    def hang_up(self) -> None:
        self.is_over = True
        if self._link is not None:
            with contextlib.suppress(OSError):
                self._link.shutdown(socket.SHUT_RDWR)


class _HeldByTheDeadline:
    def do_open(self, http_class, req, **settings):
        def line(host, **more):
            made = http_class(host, **more)
            connect = made.connect

            def connect_and_hold():
                connect()
                req.deadline.hold(made.sock)
            made.connect = connect_and_hold
            return made
        return super().do_open(line, req, **settings)


class _Http(_HeldByTheDeadline, urllib.request.HTTPHandler):
    pass


class _Https(_HeldByTheDeadline, urllib.request.HTTPSHandler):
    pass


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _Http, _Https, _NoRedirects)


_OPENER = _make_opener()


def load_settings(app: str, values: dict[str, str] | None = None) -> WebAppSettings | None:
    values = app_settings.read_settings(SETTINGS_FILE) if values is None else values
    url, key = values.get(f"OWN_{app}_URL", "").rstrip("/"), values.get(f"OWN_{app}_KEY", "")
    if not url or not key:
        return None
    if not app_settings.is_safe_address(url):
        raise WebAppError(f"OWN_{app}_URL must be https (or http on this machine or the home network)")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise WebAppError(f"OWN_{app}_KEY must be plain ASCII characters without spaces")
    return WebAppSettings(app=app, url=url, key=key)


def _parsed(raw: bytes):
    try:
        return json.loads(raw)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def _error_text(error: urllib.error.HTTPError, key: str) -> str:
    try:
        said = _parsed(error.read(MOST_ANSWER_BYTES))
    except (ValueError, OSError, http.client.HTTPException):
        return NO_DETAILS
    text = said.get("error") if isinstance(said, dict) else None
    if not isinstance(text, str):
        return NO_DETAILS
    words = [word for word in text.replace(key, " ").split() if len(word) <= MOST_ERROR_WORD_CHARS and not SIGN_OF_A_LINK.search(word)]
    return " ".join(NOT_PLAIN_TEXT.sub(" ", " ".join(words)).split())[:MOST_ERROR_CHARS] or NO_DETAILS


def _whole_answer(settings: WebAppSettings, request: urllib.request.Request, seconds: float) -> bytes:
    try:
        with _OPENER.open(request, timeout=seconds) as response:
            return response.read(MOST_ANSWER_BYTES + 1)
    except urllib.error.HTTPError as error:
        with error:
            raise AnsweredWithAnError(settings.name, error.code, _error_text(error, settings.key)) from None


def _ran_out_of_time(error: Exception) -> bool:
    return isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError)


def call(settings: WebAppSettings, method: str, path: str, payload: dict | None = None, query: dict | None = None,
         seconds: float = TIMEOUT_SECONDS):
    if method != "GET":
        tryout_places.stay_inside("a change in one of your apps")
    address = settings.url + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(address, data=body, method=method)
    request.add_header("Authorization", f"Bearer {settings.key}")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with Deadline(seconds) as request.deadline:
            raw = _whole_answer(settings, request, seconds)
    except (OSError, http.client.HTTPException, ValueError) as error:
        kind = TooSlow if request.deadline.is_over or _ran_out_of_time(error) else NotReached
        raise kind(f"couldn't reach the {settings.name} app ({type(error).__name__})") from None
    if request.deadline.is_over:
        raise TooSlow(f"no whole answer from the {settings.name} app within {seconds} seconds")
    if len(raw) > MOST_ANSWER_BYTES:
        raise WebAppError(f"the {settings.name} app sent back far more than expected")
    try:
        return _parsed(raw)
    except ValueError:
        raise WebAppError(f"the {settings.name} app sent back something that isn't JSON") from None
