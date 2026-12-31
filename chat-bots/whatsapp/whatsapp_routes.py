import abc
import hashlib
import hmac
import http.client
import http.server
import importlib.util
import io
import json
import logging
import mimetypes
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from arty_bot import multipart

GRAPH = "https://graph.facebook.com"
WEBHOOK_PATH = "/whatsapp"
SIGNATURE_HEADER = "X-Hub-Signature-256"
MOST_WEBHOOK_BYTES = 3 * 1024 * 1024
MOST_FILE_BYTES = 20 * 1024 * 1024
CONNECTION_SECONDS = 10
MOST_CALLS_AT_ONCE = 32
SEND_SECONDS = 30
FILE_SECONDS = 300
DAY_SECONDS = 24 * 3600
WINDOW_IS_CLOSED = 131047
NOT_ABOUT_THE_MESSAGE_STATUSES = (401, 403, 408, 429)
ABOUT_THE_MESSAGE_CODES = (100, 131008, 131009, 131026, 131051)
NO_SUCH_SENDER = 33
MOST_BUTTON_TEXT_CHARS = 1024
FILE_HOSTS = (".fbsbx.com", ".whatsapp.net")
PERSON = re.compile(r"[0-9]{6,20}")
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,200}")
MOST_ID_CHARS = 300
FILE_KINDS = {"image": ("photo.jpg", "image/jpeg"), "audio": ("voice-note.ogg", "audio/ogg"), "video": ("video.mp4", "video/mp4"),
              "document": ("file", "application/octet-stream"), "sticker": ("sticker.webp", "image/webp")}
SILENT_KINDS = ("reaction", "system")
SHOWN_STATUSES = ("delivered", "read")
MOST_SHOWN_KEPT = 1000
OWN_KINDS = ("text", "interactive", *FILE_KINDS)
OWN_CONTEXT_FIELDS = {"from", "id", "forwarded", "frequently_forwarded"}
PICTURE_KINDS = ("image/jpeg", "image/png")
LINKED_ADAPTER = "linked_route"

log = logging.getLogger("arty-whatsapp")


class RouteError(OSError):
    pass


class WindowClosed(RouteError):
    pass


class MessageRefused(RouteError):
    pass


class NoAdapter(RuntimeError):
    pass


@dataclass(frozen=True)
class Attachment:
    file_id: str
    name: str
    mime: str
    is_recorded: bool = False


@dataclass(frozen=True)
class Incoming:
    message_id: str
    sender: str
    sent_at: int
    text: str = ""
    pressed: str = ""
    attachment: Attachment | None = None
    is_passed_on: bool = False
    is_readable: bool = True
    is_vouched_for: bool = False
    replies_to: str = ""

    def is_typed_by_the_sender(self) -> bool:
        return self.is_vouched_for and not self.is_passed_on


Take = Callable[[list[Incoming]], None]


class Route(abc.ABC):
    window_seconds: float | None = None

    @abc.abstractmethod
    def run(self, take: Take) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    def send_text(self, to: str, text: str) -> str | None:
        raise NotImplementedError

    @abc.abstractmethod
    def send_buttons(self, to: str, text: str, buttons: list[tuple[str, str]]) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    def send_file(self, to: str, name: str, data: bytes) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    def download(self, attachment: Attachment) -> bytes:
        raise NotImplementedError

    def show_typing(self, message_id: str) -> None:
        return None

    def shown_at(self, message_id: str) -> int | None:
        return None


class ShowsTimes(Route):
    def __init__(self):
        self.shown: dict[str, int] = {}
        self.shown_lock = threading.Lock()

    def note_shown(self, shown: list[tuple[str, int]]) -> None:
        with self.shown_lock:
            for message_id, shown_at in shown:
                self.shown[message_id] = min(shown_at, self.shown.get(message_id, shown_at))
            for message_id in list(self.shown)[:-MOST_SHOWN_KEPT]:
                del self.shown[message_id]

    def shown_at(self, message_id: str) -> int | None:
        return self.shown.get(message_id)


class RefuseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


opener = urllib.request.build_opener(RefuseRedirects)


def is_signed(app_secret: str, body: bytes, signature: str | None) -> bool:
    if not app_secret or not signature:
        return False
    expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode("utf-8", "surrogateescape"))


def as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value) -> list:
    return value if isinstance(value, list) else []


def as_text(value) -> str:
    return value if isinstance(value, str) else ""


def attachment_in(message: dict, kind: str) -> Attachment | None:
    found = as_dict(message.get(kind))
    if kind not in FILE_KINDS or not FILE_ID.fullmatch(as_text(found.get("id"))):
        return None
    name, mime = FILE_KINDS[kind]
    return Attachment(found["id"], as_text(found.get("filename")) or name, as_text(found.get("mime_type")).partition(";")[0] or mime,
                      kind == "audio" and found.get("voice") is True)


def incoming_from(message: dict) -> Incoming | None:
    message_id, sender, sent_at = (as_text(message.get(field)) for field in ("id", "from", "timestamp"))
    kind = as_text(message.get("type"))
    if (not 0 < len(message_id) <= MOST_ID_CHARS or not PERSON.fullmatch(sender) or not re.fullmatch(r"[0-9]{1,12}", sent_at)
            or kind in SILENT_KINDS or message.get("group_id")):
        return None
    text = as_text(as_dict(message.get("text")).get("body")) or as_text(as_dict(message.get(kind)).get("caption"))
    pressed = as_text(as_dict(as_dict(message.get("interactive")).get("button_reply")).get("id"))
    attachment = attachment_in(message, kind)
    context = as_dict(message.get("context"))
    is_classified = kind in OWN_KINDS and context.keys() <= OWN_CONTEXT_FIELDS
    return Incoming(message_id, sender, int(sent_at), text.strip(), pressed, attachment,
                    bool(context.get("forwarded") or context.get("frequently_forwarded")), bool(text.strip() or pressed or attachment),
                    is_classified, as_text(context.get("id")))


def values_in(payload, phone_id: str) -> list[dict]:
    changes = [as_dict(change) for entry in as_list(as_dict(payload).get("entry")) for change in as_list(as_dict(entry).get("changes"))]
    values = [as_dict(change.get("value")) for change in changes if change.get("field") == "messages"]
    return [value for value in values if as_dict(value.get("metadata")).get("phone_number_id") == phone_id]


def messages_in(payload, phone_id: str) -> list[Incoming]:
    found = [incoming_from(as_dict(message)) for value in values_in(payload, phone_id) for message in as_list(value.get("messages"))]
    return [message for message in found if message is not None]


def shown_in(payload, phone_id: str) -> list[tuple[str, int]]:
    statuses = [as_dict(status) for value in values_in(payload, phone_id) for status in as_list(value.get("statuses"))]
    return [(status["id"], int(status["timestamp"])) for status in statuses
            if status.get("status") in SHOWN_STATUSES and 0 < len(as_text(status.get("id"))) <= MOST_ID_CHARS
            and re.fullmatch(r"[0-9]{1,12}", as_text(status.get("timestamp")))]


def is_file_address(address: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(address)
        return parts.scheme == "https" and parts.port in (None, 443) and (parts.hostname or "").endswith(FILE_HOSTS)
    except ValueError:
        return False


class OfficialRoute(ShowsTimes):
    window_seconds = DAY_SECONDS

    def __init__(self, token: str, phone_id: str, app_secret: str, verify_token: str, version: str, host: str, port: int):
        super().__init__()
        self.token, self.phone_id, self.app_secret, self.verify_token = token, phone_id, app_secret, verify_token
        self.base, self.address = f"{GRAPH}/{version}", (host, port)

    def run(self, take: Take) -> None:
        with self.server(take) as server:
            log.info("listening for WhatsApp on %s port %d", *server.server_address[:2])
            server.serve_forever()

    def server(self, take: Take) -> http.server.ThreadingHTTPServer:
        return WebhookServer(self.address, webhook_handler(self, take))

    def call(self, address: str, body: bytes | None = None, content_type: str = "application/json", seconds: int = SEND_SECONDS,
             most_bytes: int = MOST_WEBHOOK_BYTES) -> bytes:
        headers = {"Authorization": f"Bearer {self.token}", **({"Content-Type": content_type} if body is not None else {})}
        try:
            with opener.open(urllib.request.Request(address, data=body, headers=headers), timeout=seconds) as response:
                data = response.read(most_bytes + 1)
        except urllib.error.HTTPError as error:
            raise refusal(error) from None
        except http.client.HTTPException as error:
            raise RouteError(f"WhatsApp's reply broke off ({type(error).__name__})") from None
        if len(data) > most_bytes:
            raise RouteError("that file is too big")
        return data

    def message(self, **fields) -> bytes:
        return self.call(f"{self.base}/{self.phone_id}/messages", json.dumps({"messaging_product": "whatsapp", **fields}).encode())

    def send_text(self, to: str, text: str) -> str:
        sent = self.message(to=to, type="text", text={"body": text, "preview_url": False})
        return sent_id_in(sent)

    def send_buttons(self, to: str, text: str, buttons: list[tuple[str, str]]) -> None:
        action = {"buttons": [{"type": "reply", "reply": {"id": button_id, "title": title}} for button_id, title in buttons]}
        self.message(to=to, type="interactive", interactive={"type": "button", "body": {"text": text}, "action": action})

    def send_file(self, to: str, name: str, data: bytes) -> None:
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        body, content_type = multipart({"messaging_product": "whatsapp", "type": mime}, "file", name, data, mime)
        file_id = json_object(self.call(f"{self.base}/{self.phone_id}/media", body, content_type, FILE_SECONDS)).get("id")
        kind, named = ("image", {}) if mime in PICTURE_KINDS else ("document", {"filename": name})
        self.message(to=to, type=kind, **{kind: {"id": file_id, **named}})

    def download(self, attachment: Attachment) -> bytes:
        query = urllib.parse.urlencode({"phone_number_id": self.phone_id})
        address = json_object(self.call(f"{self.base}/{attachment.file_id}?{query}")).get("url")
        if not is_file_address(as_text(address)):
            raise RouteError("WhatsApp gave an address for the file that isn't its own")
        return self.call(address, seconds=FILE_SECONDS, most_bytes=MOST_FILE_BYTES)

    def show_typing(self, message_id: str) -> None:
        self.message(status="read", message_id=message_id, typing_indicator={"type": "text"})


def json_object(data: bytes) -> dict:
    try:
        return as_dict(json.loads(data))
    except ValueError:
        raise RouteError("WhatsApp sent a reply I didn't understand") from None


def sent_id_in(answer: bytes) -> str:
    try:
        sent = as_list(as_dict(json.loads(answer)).get("messages"))
    except ValueError:
        return ""
    return as_text(as_dict(sent[0]).get("id")) if sent else ""


def refusal(error: urllib.error.HTTPError) -> RouteError:
    try:
        told = as_dict(as_dict(json.loads(error.read(MOST_WEBHOOK_BYTES))).get("error"))
    except (OSError, ValueError):
        told = {}
    code = told.get("code")
    is_about_the_message = 400 <= error.code < 500 and error.code not in NOT_ABOUT_THE_MESSAGE_STATUSES \
        and code in ABOUT_THE_MESSAGE_CODES and told.get("error_subcode") != NO_SUCH_SENDER
    refused = WindowClosed if code == WINDOW_IS_CLOSED else MessageRefused if is_about_the_message else RouteError
    return refused(f"WhatsApp refused with status {error.code}, code {code}")


class ReaderWithDeadline(io.RawIOBase):
    def __init__(self, connection: socket.socket, seconds: float):
        self.connection, self.ends = connection, time.monotonic() + seconds

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        left = self.ends - time.monotonic()
        if left <= 0:
            raise TimeoutError("the whole call took too long")
        self.connection.settimeout(left)
        return self.connection.recv_into(buffer)


class WebhookServer(http.server.ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], handler: type):
        super().__init__(address, handler)
        self.free_places = threading.BoundedSemaphore(MOST_CALLS_AT_ONCE)

    def process_request(self, request, client_address) -> None:
        if not self.free_places.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except RuntimeError:
            self.free_places.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.free_places.release()


def webhook_handler(route: OfficialRoute, take: Take) -> type:
    class Webhook(http.server.BaseHTTPRequestHandler):
        timeout = CONNECTION_SECONDS

        def setup(self) -> None:
            super().setup()
            self.rfile = io.BufferedReader(ReaderWithDeadline(self.connection, self.timeout))

        def version_string(self) -> str:
            return "arty"

        def log_message(self, *arguments) -> None:
            return None

        def answer(self, status: int, text: str = "") -> None:
            data = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def is_our_path(self) -> bool:
            return urllib.parse.urlsplit(self.path).path == WEBHOOK_PATH

        def do_GET(self) -> None:
            asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            offered = asked.get("hub.verify_token", "")
            is_right = bool(route.verify_token) and secrets.compare_digest(offered.encode(), route.verify_token.encode())
            if not self.is_our_path():
                return self.answer(404)
            if asked.get("hub.mode") != "subscribe" or not is_right or not re.fullmatch(r"[0-9]{1,40}", asked.get("hub.challenge", "")):
                return self.answer(403)
            return self.answer(200, asked["hub.challenge"])

        def do_POST(self) -> None:
            if not self.is_our_path():
                return self.answer(404)
            length = self.headers.get("Content-Length") or ""
            if not re.fullmatch(r"[0-9]{1,9}", length) or int(length) > MOST_WEBHOOK_BYTES:
                return self.answer(413)
            body = self.rfile.read(int(length))
            if not is_signed(route.app_secret, body, self.headers.get(SIGNATURE_HEADER)):
                log.warning("turned away a webhook call without a right signature")
                return self.answer(401)
            try:
                payload = json.loads(body)
                found = messages_in(payload, route.phone_id)
                route.note_shown(shown_in(payload, route.phone_id))
            except (ValueError, RecursionError):
                return self.answer(400)
            try:
                take(found)
            except OSError as error:
                log.error("couldn't keep a webhook call, so WhatsApp is asked to send it again: %s", error)
                return self.answer(500)
            return self.answer(200)

    return Webhook


def linked_route(folder: Path) -> Route:
    path = folder / f"{LINKED_ADAPTER}.py"
    if not path.is_file():
        raise NoAdapter(f"there is no {path.name} beside the bot")
    spec = importlib.util.spec_from_file_location(LINKED_ADAPTER, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    route = module.make_route(folder)
    if not isinstance(route, Route):
        raise NoAdapter(f"make_route in {path.name} must return a Route")
    return route
