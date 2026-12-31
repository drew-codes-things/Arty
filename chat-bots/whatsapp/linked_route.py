import logging
import mimetypes
import re
import threading
import time
from pathlib import Path

import arty_bot
import whatsapp_helper
from whatsapp_helper import Helper
from whatsapp_routes import (FILE_KINDS, MOST_FILE_BYTES, MOST_ID_CHARS, PERSON, Attachment, Incoming, NoAdapter, RouteError, ShowsTimes, Take,
                             as_dict, as_text)

CHOICES_FILE = "choices.json"
MOST_CHOICES_KEPT = 200
MOST_READ_KEPT = 200
MOST_NAME_CHARS = 120
CALL_SECONDS, FILE_CALL_SECONDS = 120, 480
FIRST_WAIT_SECONDS, MOST_WAIT_SECONDS, STEADY_SECONDS = 2, 300, 600
MIME = re.compile(r"[a-z]+/[a-z0-9.+-]{1,100}")
NOT_IN_A_NAME = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\"<>:|?*]")
ANSWER_BY_REPLY = "To answer, reply to this message (swipe it) with one word: {titles}"
NO_NUMBER = "a message was left out, as WhatsApp doesn't tell the number of its sender"
SETUP_AGAIN = "Run: python arty_whatsapp.py setup"
FINAL_REASONS = {
    "not_linked": f"no number is linked. {SETUP_AGAIN}",
    "unlinked": f"WhatsApp has ended the link, because it was removed on the phone or because the number is banned. {SETUP_AGAIN}",
    "banned": "WhatsApp has banned the number for a time. Look at WhatsApp on that phone",
    "refused": "WhatsApp refused the link. Look at WhatsApp on that phone",
    "replaced": "something else uses the same link",
    "outdated": "WhatsApp no longer takes the version of the library this link is built on, so Arty needs a newer one",
    "in_use": "another bot already runs on this folder",
    "bad_state": f"the folder {whatsapp_helper.STATE_FOLDER} can't be used: it has to belong to the user the bot runs as",
    "other_version": f"the link's helper was built for another version of Arty. {SETUP_AGAIN}",
}

log = logging.getLogger("arty-whatsapp")


def clean_name(name: str) -> str:
    last_part = re.split(r"[/\\]", name)[-1]
    return NOT_IN_A_NAME.sub("", last_part)[-MOST_NAME_CHARS:].strip(". ")


def attachment_of(message: dict) -> Attachment | None:
    kind, file_id = as_text(message.get("file_kind")), as_text(message.get("file"))
    if kind not in FILE_KINDS or not file_id:
        return None
    name, usual_mime = FILE_KINDS[kind]
    mime = as_text(message.get("mime")).partition(";")[0].strip().lower()
    return Attachment(file_id, clean_name(as_text(message.get("file_name"))) or name, mime if MIME.fullmatch(mime) else usual_mime,
                      kind == "audio" and message.get("is_recorded") is True)


class Choices:
    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        self.kept = arty_bot.load_json(path)

    def keep(self, message_id: str, to: str, buttons: list[tuple[str, str]]) -> None:
        with self.lock:
            kept = {**self.kept, message_id: {"to": to, "buttons": {title.lower(): button_id for button_id, title in buttons}}}
            self.kept = dict(list(kept.items())[-MOST_CHOICES_KEPT:])
            arty_bot.save_json(self.path, self.kept)

    def pressed_by(self, sender: str, replies_to: str, text: str) -> str:
        choice = as_dict(self.kept.get(replies_to))
        if choice.get("to") != sender:
            return ""
        return as_text(as_dict(choice.get("buttons")).get(text.strip(" \n.!").lower()))


class LinkedRoute(ShowsTimes):
    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.choices = Choices(folder / whatsapp_helper.STATE_FOLDER / CHOICES_FILE)
        self.helper: Helper | None = None
        self.read: dict[str, bool] = {}

    def run(self, take: Take) -> None:
        wait = FIRST_WAIT_SECONDS
        while True:
            began = time.monotonic()
            why = self.run_helper(take)
            if why in FINAL_REASONS:
                log.error("The linked route has stopped: %s.", FINAL_REASONS[why])
                return
            if time.monotonic() - began >= STEADY_SECONDS:
                wait = FIRST_WAIT_SECONDS
            log.warning("the link's helper stopped (%s), so it is started again in %d seconds", why or "no reason given", wait)
            time.sleep(wait)
            wait = min(wait * 2, MOST_WAIT_SECONDS)

    def run_helper(self, take: Take) -> str:
        try:
            self.helper = helper = Helper(self.folder, "run", self.note)
        except OSError as error:
            return type(error).__name__
        try:
            while (header := helper.next_message()) is not None:
                self.hand_over(take, helper, header)
        finally:
            helper.stop()
        return helper.why

    def hand_over(self, take: Take, helper: Helper, header: dict) -> None:
        message, wait = self.incoming_of(as_dict(header.get("message"))), FIRST_WAIT_SECONDS
        while message is not None:
            try:
                take([message])
                break
            except OSError as error:
                log.error("couldn't keep a message, so it is tried again in %d seconds: %s", wait, error)
                time.sleep(wait)
                wait = min(wait * 2, MOST_WAIT_SECONDS)
        try:
            helper.write({"do": "taken", "number": header.get("number")})
        except RouteError as error:
            log.warning("a message will come again: %s", error)

    def note(self, header: dict) -> None:
        said, message_id, shown_at = header.get("say"), header.get("id"), header.get("at")
        if said == "connected":
            log.info("the linked number is connected to WhatsApp")
        elif said == "no_number":
            log.warning(NO_NUMBER)
        elif said == "waiting":
            log.warning("no connection to WhatsApp, tried again in %s seconds", header.get("wait_seconds"))
        elif said == "shown" and isinstance(message_id, str) and isinstance(shown_at, int):
            self.note_shown([(message_id, shown_at)])

    def incoming_of(self, message: dict) -> Incoming | None:
        raw_id, chat, sender = (as_text(message.get(field)) for field in ("id", "chat", "sender"))
        message_id, sent_at = f"{chat}:{raw_id}", message.get("sent_at")
        if not raw_id or not chat or len(message_id) > MOST_ID_CHARS or not PERSON.fullmatch(sender) or not isinstance(sent_at, int):
            return None
        text, replies_to, attachment = as_text(message.get("text")).strip(), as_text(message.get("replies_to")), attachment_of(message)
        is_passed_on, is_vouched_for = message.get("is_passed_on") is not False, message.get("is_vouched_for") is True
        can_press = is_vouched_for and not is_passed_on and attachment is None
        pressed = self.choices.pressed_by(sender, replies_to, text) if can_press else ""
        return Incoming(message_id, sender, sent_at, "" if pressed else text, pressed, attachment, is_passed_on,
                        message.get("is_readable") is True, is_vouched_for, replies_to)

    def call(self, do: str, seconds: float = CALL_SECONDS, data: bytes = b"", **asked) -> tuple[dict, bytes]:
        if self.helper is None:
            raise RouteError(whatsapp_helper.STOPPED)
        return self.helper.call(seconds, data, do=do, **asked)

    def send_text(self, to: str, text: str) -> str:
        return as_text(self.call("text", to=to, text=text)[0].get("id"))

    def send_buttons(self, to: str, text: str, buttons: list[tuple[str, str]]) -> None:
        asks = ANSWER_BY_REPLY.format(titles=" or ".join(title for _, title in buttons))
        message_id = self.send_text(to, f"{text}\n\n{asks}")
        self.choices.keep(message_id, to, buttons)

    def send_file(self, to: str, name: str, data: bytes) -> None:
        if len(data) > MOST_FILE_BYTES:
            raise RouteError("that file is too big")
        shown_name = clean_name(name) or "file"
        mime = mimetypes.guess_type(shown_name)[0] or "application/octet-stream"
        self.call("file", FILE_CALL_SECONDS, data, to=to, name=shown_name, mime=mime)

    def download(self, attachment: Attachment) -> bytes:
        return self.call("fetch", FILE_CALL_SECONDS, file=attachment.file_id)[1]

    def show_typing(self, message_id: str) -> None:
        if message_id in self.read:
            return
        chat, _, raw_id = message_id.partition(":")
        self.call("read", chat=chat, message=raw_id)
        self.read = dict([*self.read.items(), (message_id, True)][-MOST_READ_KEPT:])


def make_route(folder: Path) -> LinkedRoute:
    state = folder / whatsapp_helper.STATE_FOLDER
    if not (state / whatsapp_helper.PROGRAM).is_file() or not (state / whatsapp_helper.STATE_FILE).is_file():
        raise NoAdapter(FINAL_REASONS["not_linked"])
    return LinkedRoute(folder)
