"""Arty on Telegram (@ArtyAssistor_bot), for its owner only.

Uses only the Python standard library: the Bot API is plain HTTPS, read with long polling.
- Private chat: every message goes to Arty.
- Groups: /arty <text>, an @mention, or a reply to one of Arty's messages.
- /new forgets the current conversation in that chat.
- Photos, voice notes, audio, videos, video notes and files go to Arty as attachments (it sees
  pictures, hears speech, watches videos); stickers arrive as their emoji. Files Arty makes come
  back as Telegram files, since its download links only work on the home network.
- Notification buttons (Approve / Deny / Done / Cancel on paused tasks) arrive as callbacks
  "t:<task id>:<action>" and are passed to the brain's task API.
Pairing: until an owner is set, the bot ignores everyone except a user who sends
/pair <code> with the code from config.env; that user's id is saved to owner.txt.

Runs as a PufferPanel server on the home server; settings come from config.env in its folder.
"""
import http.client
import json
import logging
import os
import queue
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "shared"))

import arty_bot  # noqa: E402
from arty_bot import (BRAIN_TIMEOUT_SECONDS, BUTTON_NO_BRAIN, CARD_BUTTON, CARD_BUTTONS, CARD_BUTTONS_WHEN_CUT, CARD_CUT_MARK, CARD_ID,  # noqa: E402
                      CARD_OPEN_THE_APP, CARD_WAIT_SECONDS, FENCE, FENCE_LINE, GROUPS_PATH, NETWORK_ERRORS, NOT_ANSWERS, OTHER_PERSON_NOTE,
                      PENDING, SHARED_PLACE_NOTE, TASK_CARD_KIND, as_asked, as_file_part, as_history, load_config, multipart, new_cards,
                      quoted, save_json, trimmed, trouble_line, upload_to_brain, with_unseen_shown, without_quotes)

OWNER_FILE = HERE / "owner.txt"
OFFSET_FILE = HERE / ".offset"
CARDS_FILE = HERE / "sent-cards.json"
GROUP_CHECKS_FILE = HERE / "group-checks.json"
UNANSWERED_FILE = HERE / "unanswered.json"
TELEGRAM_LIMIT = 4096
MARKUP = re.compile(r"^[ \t]*```(?P<language>[^\n`]{0,60})\n(?P<block>.+?)\n[ \t]*```[ \t]*$|^(?P<table>\|[^\n]*\|[ \t]*(?:\n\|[^\n]*\|[ \t]*)+)$"
                    r"|`(?P<code>[^`\n]+)`|(?<!\w)\*\*(?=\S)(?P<bold>[^*\n]+)(?<=\S)\*\*(?!\w)"
                    r"|\[(?P<words>[^\]\n]+)\]\((?P<address>https?://[^\s)]+)\)|^#{1,6} +(?P<heading>[^\n]+)$", re.DOTALL | re.MULTILINE)
SHOWN_AS = {"block": "pre", "table": "pre", "code": "code", "bold": "bold", "heading": "bold"}
POLL_SECONDS = 25  # home routers drop idle connections; longer waits kept failing with "read timed out"
TELEGRAM_NOTE = ("You are replying on Telegram. Keep replies short (under 1500 characters unless asked for more) "
                 "and use plain text: no markdown tables or headings.")
PRIVATE_CHAT = "private"
GROUP_MEMORY_ON = ("Group memory is on: from now on I remember simple things each person here tells me about themselves, only for them and only in "
                   "this group, and anyone can say \"what do you know about me here\", \"forget what I said\" or \"don't remember me\".")
GROUP_MEMORY_OFF = "Group memory is off, and I've deleted everything I kept about people in this group."
GROUP_MEMORY_SAME = "Group memory was already {state} here."
GROUP_MEMORY_NOT_YOURS = "Only this group's owner or the person who runs me can switch group memory."
GROUP_MEMORY_FAILED = "I couldn't switch group memory just now. Try again in a moment."
GROUP_ANSWER_FAILED = "I couldn't answer just now. Try again in a moment."
OWNER_CHECK_SECONDS = 300
OWNER_UNKNOWN_SECONDS = 7 * 24 * 3600
NO_GROUPS_ON = "Group memory is off everywhere."
GROUPS_ON_HEADING = "Group memory is on in:"
GROUP_COMMAND = re.compile(r"/groupmemory(?:@(?P<bot>\w+))?(?:\s+(?P<state>on|off))?(?:\s+(?P<group>-\d{1,20}))?", re.IGNORECASE)
GROUP_COMMAND_HELP = "Send /groupmemory on or /groupmemory off."
GROUP_COMMAND_IN_PRIVATE = ("Send /groupmemory on in the group itself. Here, /groupmemory lists the groups where it is on, and "
                            "/groupmemory off with a group's number switches it off there.")
FILE_FAILED = "I couldn't get that file from Telegram to my brain, so this isn't answered. Send it again in a moment."
RESTARTED = ("I was restarted before I finished with this message. I may have done part of what you asked for, so check before you "
             "send it again.")
CANT_READ = "I can't read this kind of message. Send me words, a picture, a voice note, a video or a file."
UNREADABLE_KINDS = ("location", "venue", "contact", "poll", "dice", "game", "story")
STOPPED_TOO_LATE = "That answer is nearly finished, so I can't stop it any more."
NOTHING_TO_STOP = "I'm not working on an answer here."
STOP_FAILED = "I couldn't reach my brain to stop it. Send stop again in a moment."
GONE_STATUSES = ("left", "kicked")
GONE_ERRORS = ("forbidden", "chat not found", "upgraded to a supergroup", "user not found", "member not found", "participant_id_invalid")
STOP_WORD = re.compile(r"stop[.!]*", re.IGNORECASE)
QUOTE_ENTITIES = {"blockquote", "expandable_blockquote"}
OWN_ENTITIES = {"mention", "hashtag", "cashtag", "bot_command", "url", "email", "phone_number", "bold", "italic", "underline",
                "strikethrough", "spoiler", "code", "text_link", "text_mention", "custom_emoji"}
NOT_A_FACT_ABOUT_THEM_ENTITIES = {"code", "text_mention"}
OWN_MESSAGE_FIELDS = {
    "message_id", "message_thread_id", "direct_messages_topic", "is_topic_message", "from", "sender_boost_count", "sender_tag", "chat",
    "date", "edit_date", "is_from_offline", "has_protected_content", "is_paid_post", "paid_star_count", "reply_to_message",
    "external_reply", "quote", "reply_to_story", "text", "entities", "link_preview_options", "effect_id", "media_group_id",
    "photo", "voice", "audio", "video", "video_note", "animation", "document", "sticker", "has_media_spoiler",
    "caption", "caption_entities", "show_caption_above_media"}
RECORDED_BY_THE_SENDER = ("voice", "video_note")
FORWARD_MARKERS = ("forward_origin", "forward_from", "forward_from_chat", "forward_from_message_id", "forward_sender_name",
                   "forward_signature", "forward_date", "is_automatic_forward")


RETRY_SECONDS = 5
TRIES_TO_SEND = 5
TOO_MANY_REQUESTS, FIRST_SERVER_ERROR = 429, 500
UNKNOWN_TOKEN = (401, 404)
TOKEN_REFUSED = ("Telegram doesn't know this bot token. Copy it again from @BotFather into TELEGRAM_BOT_TOKEN in config.env "
                 "(PufferPanel > Files), then start again.")
CARD_TEXT_CHARS = 3500
VIA = "telegram"


load_config(HERE / "config.env")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API_KEY = os.environ.get("ARTY_API_KEY", "")
PAIR_CODE = os.environ.get("TELEGRAM_PAIR_CODE", "")
PAIR_ATTEMPTS_PER_HOUR = 5
PAIR_WINDOW_SECONDS = 3600
pair_failures: list[float] = []
announced_locks: set[float] = set()
PAIRING_LOCKED_REPLY = "Too many wrong pairing codes. Try again later."
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8081/v1/chat/completions")
BRAIN_BASE = BRAIN_URL.split("/v1/", 1)[0]
CLIENT_NAME = "telegram"
TELEGRAM_FILE_LIMIT = 20 * 1024 * 1024  # bots may only download files up to 20 MB
UPLOAD_KINDS = {"jpg": ("sendPhoto", "photo"), "jpeg": ("sendPhoto", "photo"), "png": ("sendPhoto", "photo"),
                "webp": ("sendPhoto", "photo"), "gif": ("sendAnimation", "animation"), "mp4": ("sendVideo", "video"),
                "mov": ("sendVideo", "video"), "webm": ("sendVideo", "video")}
DOCUMENT_UPLOAD = ("sendDocument", "document")
# Telegram message field -> default file name and type, for attachments that don't carry their own.
ATTACHMENT_KINDS = [("voice", "voice-note.ogg", "audio/ogg"), ("audio", "audio.mp3", "audio/mpeg"),
                    ("video", "video.mp4", "video/mp4"), ("video_note", "video-note.mp4", "video/mp4"),
                    ("animation", "animation.mp4", "video/mp4"), ("document", "file", "application/octet-stream")]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
log = logging.getLogger("arty-telegram")
histories: dict[int, list] = defaultdict(list)
running_turns: dict[int, str] = {}
unheard: dict[int, str] = {}
group_histories: dict[tuple[int, int], list] = defaultdict(list)
groups_with_memory: set[str] = set()
groups_lock = threading.Lock()
owner_seen: dict[int, float] = {}
checks_lock = threading.Lock()


class TelegramError(RuntimeError):
    def __init__(self, method: str, status: int, answer: dict):
        super().__init__(f"{method}: {answer.get('description') or f'error {status}'}")
        self.status = status
        self.wait_seconds = (answer.get("parameters") or {}).get("retry_after") or 0

    def may_pass(self) -> bool:
        return self.status == TOO_MANY_REQUESTS or self.status >= FIRST_SERVER_ERROR


def json_object(raw: bytes) -> dict:
    try:
        found = json.loads(raw or b"{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def telegram(method: str, http_timeout: int = 30, **params):
    request = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise TelegramError(method, error.code, json_object(error.read())) from error
    if not body.get("ok"):
        raise TelegramError(method, body.get("error_code") or 0, body)
    return body["result"]


def send_message(**params) -> dict:
    tries_left = TRIES_TO_SEND
    while True:
        tries_left -= 1
        try:
            return telegram("sendMessage", **params)
        except (OSError, http.client.HTTPException, TelegramError) as error:
            may_pass = not isinstance(error, TelegramError) or error.may_pass()
            if not tries_left or not may_pass:
                raise
            log.warning("sending again after a failure: %s", error)
            time.sleep(getattr(error, "wait_seconds", 0) or RETRY_SECONDS)


def ask_brain(messages: list[dict], chat_id: int) -> str:
    turn_id = uuid.uuid4().hex
    running_turns[chat_id] = turn_id
    try:
        return arty_bot.ask_brain(BRAIN_URL, API_KEY, CLIENT_NAME, messages, chat_id, turn_id)
    except (OSError, http.client.HTTPException, LookupError, ValueError) as error:
        log.error("brain request failed: %s", error)
        return trouble_line(error)
    finally:
        running_turns.pop(chat_id, None)


def stop_turn(chat_id: int, turn_id: str) -> str | None:
    try:
        status, body = brain_call("POST", f"/v1/chat/turns/{turn_id}/stop", {"chat_id": f"{CLIENT_NAME}-{chat_id}"})
    except NETWORK_ERRORS as error:
        log.warning("couldn't stop an answer: %s", error)
        return STOP_FAILED
    if status != 200:
        log.warning("the brain answered %s when stopping an answer", status)
        return STOP_FAILED
    return None if body.get("stopped") else STOPPED_TOO_LATE


def task_action(task_id: int, action: str) -> str:
    """Answer a paused background task through the brain's API; returns its message."""
    base = BRAIN_URL.split("/v1/", 1)[0]
    request = urllib.request.Request(f"{base}/v1/tasks/{task_id}/{action}", data=json.dumps({"via": VIA}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json_message(response.read(), "Done.", "The AI server sent a reply I didn't understand.")
    except urllib.error.HTTPError as error:
        fallback = f"Error {error.code}"
        return json_message(error.read(), fallback, fallback)
    except (OSError, http.client.HTTPException) as error:
        log.warning("a task button didn't reach the brain: %s", error)
        return BUTTON_NO_BRAIN


def brain_call(method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
    return arty_bot.brain_call(BRAIN_BASE, API_KEY, method, path, body, http_timeout)


def answer_card(card_id: str, answer: str) -> tuple[str, dict | None]:
    return arty_bot.answer_card(brain_call, VIA, card_id, answer)


def is_too_long_to_show(card: dict) -> bool:
    return length(with_unseen_shown(str(card.get("text", "")))) > CARD_TEXT_CHARS


def shown_words(card: dict) -> str:
    if not is_too_long_to_show(card):
        return with_unseen_shown(str(card.get("text", "")))
    words, room = with_unseen_shown(str(card.get("short") or card["text"])), CARD_TEXT_CHARS - len(CARD_OPEN_THE_APP) - len("\n\n")
    kept = words if length(words) <= room else fitting(words, room - len(CARD_CUT_MARK)) + CARD_CUT_MARK
    return f"{kept}\n\n{CARD_OPEN_THE_APP}"


def card_text(card: dict) -> str:
    return arty_bot.card_text(card, shown_words(card))


def card_markup(card_id: str, buttons=CARD_BUTTONS) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": f"c:{card_id}:{answer}"} for label, answer in buttons]]}


def load_sent_cards() -> dict:
    return arty_bot.load_sent_cards(CARDS_FILE)


def save_sent_cards(state: dict) -> None:
    save_json(CARDS_FILE, state)


def close_card_message(chat_id: int, message_id: int, card: dict) -> None:
    try:
        telegram("editMessageText", chat_id=chat_id, message_id=message_id, text=card_text(card), reply_markup={"inline_keyboard": []})
    except RuntimeError as error:
        log.warning("couldn't update the Allow card message: %s", error)


def show_card(card: dict, sent: dict, owner: int) -> None:
    card_id = card.get("id")
    if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
        return
    if card.get("state") == PENDING and card.get("kind") == TASK_CARD_KIND and card_id not in sent:
        buttons = CARD_BUTTONS_WHEN_CUT if is_too_long_to_show(card) else CARD_BUTTONS
        message = send_message(chat_id=owner, text=card_text(card), reply_markup=card_markup(card_id, buttons))
        sent[card_id] = [owner, message["message_id"]]
    elif card.get("state") != PENDING and card_id in sent:
        chat_id, message_id = sent.pop(card_id)
        close_card_message(chat_id, message_id, card)


def follow_cards_once(state: dict) -> None:
    owner = owner_id()
    if owner is None:
        time.sleep(CARD_WAIT_SECONDS)
        return
    cards, last = new_cards(brain_call, state["last"])
    for card in cards:
        try:
            show_card(card, state["sent"], owner)
        except RuntimeError as error:
            log.warning("couldn't send an Allow card: %s", error)
    state["last"] = last
    save_sent_cards(state)


def follow_cards() -> None:
    state = load_sent_cards()
    while True:
        try:
            follow_cards_once(state)
        except NETWORK_ERRORS as error:
            log.warning("following Allow cards failed: %s", error)
            time.sleep(RETRY_SECONDS)


def json_message(raw: bytes, missing: str, unreadable: str) -> str:
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return unreadable
    if not isinstance(body, dict):
        return unreadable
    return body.get("message", missing)


def pairing_allowed(now: float) -> bool:
    pair_failures[:] = [moment for moment in pair_failures if now - moment < PAIR_WINDOW_SECONDS]
    return len(pair_failures) < PAIR_ATTEMPTS_PER_HOUR


def announce_lock_once(chat_id: int) -> None:
    lock = pair_failures[0]
    if lock in announced_locks:
        return
    announced_locks.intersection_update(pair_failures)
    announced_locks.add(lock)
    log.warning("pairing is locked after %d wrong codes", len(pair_failures))
    reply(chat_id, PAIRING_LOCKED_REPLY)


def code_matches(offered: str) -> bool:
    return bool(PAIR_CODE) and secrets.compare_digest(offered.encode(), PAIR_CODE.encode())


def handle_callback(query: dict):
    data = query.get("data") or ""
    if (query.get("from") or {}).get("id") != owner_id():
        telegram("answerCallbackQuery", callback_query_id=query["id"], text="These buttons are for Arty's owner.")
        return
    card = CARD_BUTTON.fullmatch(data)
    if card:
        return handle_card_callback(query, card.group(1), card.group(2))
    match = re.fullmatch(r"t:(\d+):(approve|deny|done|cancel)", data)
    if not match:
        telegram("answerCallbackQuery", callback_query_id=query["id"], text="That button has expired.")
        return
    result = task_action(int(match.group(1)), match.group(2))
    telegram("answerCallbackQuery", callback_query_id=query["id"], text=result[:190])
    message = query.get("message")
    if message:
        telegram("editMessageReplyMarkup", chat_id=message["chat"]["id"], message_id=message["message_id"],
                 reply_markup={"inline_keyboard": []})
        reply(message["chat"]["id"], result, reply_to=message["message_id"])


def handle_card_callback(query: dict, card_id: str, answer: str) -> None:
    result, card = answer_card(card_id, answer)
    telegram("answerCallbackQuery", callback_query_id=query["id"], text=result[:190])
    message = query.get("message")
    if message and card and card.get("state") != PENDING:
        close_card_message(message["chat"]["id"], message["message_id"], card)


def units(text: str) -> bytes:
    return text.encode("utf-16-le", "replace")


def length(text: str) -> int:
    return len(units(text)) // 2


def fitting(text: str, room: int) -> str:
    return units(text)[:room * 2].decode("utf-16-le", "ignore")


def open_fence(text: str) -> str:
    opening = ""
    for line in text.split("\n"):
        if FENCE_LINE.fullmatch(line):
            opening = "" if opening else line
    return opening


def chunks(text: str) -> list[str]:
    parts = []
    while length(text) > TELEGRAM_LIMIT:
        head = fitting(text, TELEGRAM_LIMIT - len(f"\n{FENCE}"))
        line_end = head.rfind("\n")
        cut = line_end if line_end > len(head) // 2 else len(head)
        part, text = text[:cut], text[cut:].lstrip("\n")
        opening = open_fence(part)
        parts.append(f"{part}\n{FENCE}" if opening else part)
        text = f"{opening}\n{text}" if opening else text
    return parts + [text] if text else parts


def formatted(text: str) -> tuple[str, list[dict]]:
    shown, entities, done = "", [], 0
    for found in MARKUP.finditer(text):
        shown, done = shown + text[done:found.start()], found.end()
        kind = found.lastgroup
        words = f"{found['words']} ({found['address']})" if kind == "address" else found[kind]
        words = words.replace("**", "") if kind == "heading" else words
        if kind in SHOWN_AS and words:
            language = {"language": found["language"].strip()} if kind == "block" and found["language"].strip() else {}
            entities.append({"type": SHOWN_AS[kind], "offset": length(shown), "length": length(words), **language})
        shown += words
    return shown + text[done:], entities


def owner_id() -> int | None:
    if OWNER_FILE.exists() and OWNER_FILE.read_text().strip().isdigit():
        return int(OWNER_FILE.read_text().strip())
    return None


def reply(chat_id: int, text: str, reply_to: int | None = None):
    for index, part in enumerate(chunks(text)):
        shown, entities = formatted(part)
        params = {"chat_id": chat_id, "text": shown, **({"entities": entities} if entities else {}), "link_preview_options": {"is_disabled": True}}
        if reply_to and index == 0:
            params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        send_message(**params)


def attachment_of(message: dict) -> tuple[str, str, str, int] | None:
    """(Telegram file id, name, mime type, size) of a photo, voice note, video or file in the message."""
    if message.get("photo"):
        largest = message["photo"][-1]
        return largest["file_id"], "photo.jpg", "image/jpeg", largest.get("file_size", 0)
    for key, default_name, default_mime in ATTACHMENT_KINDS:
        item = message.get(key)
        if item:
            return item["file_id"], item.get("file_name") or default_name, item.get("mime_type") or default_mime, item.get("file_size", 0)
    return None


def attachments_of(message: dict) -> list[tuple[str, str, str, int]]:
    return list(filter(None, map(attachment_of, parts_of(message))))


def has_media(message: dict) -> bool:
    return attachment_of(message) is not None or "sticker" in message


def download_from_telegram(file_id: str) -> bytes:
    path = telegram("getFile", file_id=file_id)["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{TOKEN}/{path}", timeout=120) as response:
        return response.read()


def upload_kind(name: str) -> tuple[str, str]:
    return UPLOAD_KINDS.get(name.rsplit(".", 1)[-1].lower(), DOCUMENT_UPLOAD) if "." in name else DOCUMENT_UPLOAD


def send_upload(chat_id: int, name: str, data: bytes, reply_to: int | None, method: str, field: str):
    fields = {"chat_id": str(chat_id)}
    if reply_to:
        fields["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    body, content_type = multipart(fields, field, name, data)
    request = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=body,
                                     headers={"Content-Type": content_type})
    with urllib.request.urlopen(request, timeout=300) as response:
        response.read()


def send_file(chat_id: int, name: str, data: bytes, reply_to: int | None = None):
    method, field = upload_kind(name)
    if (method, field) != DOCUMENT_UPLOAD:
        try:
            return send_upload(chat_id, name, data, reply_to, method, field)
        except urllib.error.HTTPError as error:
            log.warning("%s refused %s (%s), sending it as a file", method, name, error)
    send_upload(chat_id, name, data, reply_to, *DOCUMENT_UPLOAD)


def send_made_files(chat_id: int, answer: str, reply_to: int | None) -> str:
    """Arty's download links only work at home: send those files here instead, and drop the links."""
    return arty_bot.send_made_files(BRAIN_BASE, answer, lambda name, data: send_file(chat_id, name, data, reply_to))


def prompt_for(message: dict, me: dict) -> str | None:
    """The text meant for Arty, or None if this message isn't addressed to it. A photo, voice note
    or sticker with no words is addressed to Arty in a private chat, and gives "" here."""
    text = with_quotes_marked(message)
    if not text:
        return "" if message["chat"]["type"] == "private" and has_media(message) else None
    if message["chat"]["type"] == "private":
        return re.sub(r"^/arty(@\w+)?\s*", "", text) or ("" if has_media(message) else None)
    command = re.match(rf"^/arty(@{me['username']})?\b\s*(.*)", text, re.IGNORECASE | re.DOTALL)
    if command:
        return command.group(2).strip() or None
    if f"@{me['username']}".lower() in text.lower():
        return re.sub(rf"@{me['username']}", "", text, flags=re.IGNORECASE).strip() or None
    replied = message.get("reply_to_message") or {}
    if (replied.get("from") or {}).get("id") == me["id"]:
        return text
    return None


def is_forwarded(message: dict) -> bool:
    return any(message.get(marker) for marker in FORWARD_MARKERS)


def entities_of(message: dict) -> list[dict]:
    return [*(message.get("entities") or []), *(message.get("caption_entities") or [])]


def with_quotes_marked(message: dict) -> str:
    units = (message.get("text") or message.get("caption") or "").encode("utf-16-le")
    others = sorted((2 * entity.get("offset", 0), 2 * (entity.get("offset", 0) + entity.get("length", 0)))
                    for entity in entities_of(message) if entity.get("type") not in OWN_ENTITIES)
    pieces, at = [], 0
    for start, end in others:
        if end > at:
            pieces += [units[at:max(start, at)].decode("utf-16-le", "ignore").strip(),
                       quoted(units[max(start, at):end].decode("utf-16-le", "ignore"))]
            at = end
    return "\n".join(filter(None, [*pieces, units[at:].decode("utf-16-le", "ignore").strip()]))


def is_only_a_quote(text: str) -> bool:
    return bool(text) and not without_quotes(text)


def quotes_in_a_group(message: dict) -> bool:
    is_in_a_group = message["chat"].get("type") != PRIVATE_CHAT
    return is_in_a_group and any(entity.get("type") in QUOTE_ENTITIES for entity in entities_of(message))


def parts_of(message: dict) -> list[dict]:
    return [message, *message.get(ALBUM_FIELD, [])]


def is_someone_elses(message: dict) -> bool:
    return any(is_forwarded(part) or bool(part.get("via_bot")) or is_only_a_quote(with_quotes_marked(part)) for part in parts_of(message))


def is_vouched_for(message: dict) -> bool:
    if is_someone_elses(message):
        return False
    if unknown := set().union(*parts_of(message)) - OWN_MESSAGE_FIELDS - {ALBUM_FIELD}:
        log.warning("a message with %s counts as not typed by its sender", ", ".join(sorted(unknown)))
    return not unknown


def answers_another(message: dict, bot_id: int, history: list) -> bool:
    if message.get("external_reply") or message.get("reply_to_story"):
        return True
    replied = message.get("reply_to_message")
    if not replied or "forum_topic_created" in replied:
        return False
    is_from_arty = (replied.get("from") or {}).get("id") == bot_id
    return not is_from_arty or not arty_bot.is_from_the_last_answer(replied.get("text") or replied.get("caption") or "", history)


def own_words_of(message: dict) -> str:
    return without_quotes(with_quotes_marked(message)) if message.get("text") and is_vouched_for(message) else ""


def is_own_recording(message: dict) -> bool:
    return is_vouched_for(message) and any(message.get(kind) for kind in RECORDED_BY_THE_SENDER)


def system_note(chat_type: str, forwarded: bool = False) -> str:
    notes = [TELEGRAM_NOTE, *([] if chat_type == PRIVATE_CHAT else [SHARED_PLACE_NOTE]), *([OTHER_PERSON_NOTE] if forwarded else [])]
    return "\n\n".join(notes)


class GroupMemoryIsOff(RuntimeError):
    pass


def groups_on() -> list[str]:
    status, body = brain_call("GET", GROUPS_PATH)
    if status == 404:
        return []
    if status != 200:
        raise RuntimeError(f"the brain answered {status} for the list of groups")
    return [group for group in body.get("groups") or [] if group.startswith(f"{CLIENT_NAME}:")]


def switch_group(group: str, on: bool) -> bool:
    status, body = brain_call("POST", f"{GROUPS_PATH}/switch", {"client": CLIENT_NAME, "group": group, "on": on})
    if status != 200:
        raise RuntimeError(f"the brain answered {status} when switching group memory")
    return bool(body.get("changed"))


def ask_in_group(group: str, person: int, name: str, messages: list[dict], own_words: bool) -> dict:
    status, body = brain_call("POST", f"{GROUPS_PATH}/chat", {
        "client": CLIENT_NAME, "group": group, "speaker": {"id": f"{CLIENT_NAME}:{person}", "name": name},
        "from_owner": person == owner_id(), "own_words": own_words, "messages": messages}, BRAIN_TIMEOUT_SECONDS)
    if status == 409:
        raise GroupMemoryIsOff(group)
    if status != 200:
        raise RuntimeError(f"the brain answered {status} in a group")
    return body


def switched_line(on: bool, changed: bool) -> str:
    if not changed:
        return GROUP_MEMORY_SAME.format(state="on" if on else "off")
    return GROUP_MEMORY_ON if on else GROUP_MEMORY_OFF


def group_of(chat_id: int) -> str:
    return f"{CLIENT_NAME}:{chat_id}"


def is_member(chat_id: int, user_id: int) -> bool:
    try:
        member = telegram("getChatMember", chat_id=chat_id, user_id=user_id)
    except RuntimeError as error:
        if any(gone in str(error).lower() for gone in GONE_ERRORS):
            return False
        raise
    return member["status"] not in GONE_STATUSES and member.get("is_member", True)


def set_group(chat_id: int, on: bool) -> bool:
    with groups_lock:
        changed = switch_group(group_of(chat_id), on)
        (groups_with_memory.add if on else groups_with_memory.discard)(group_of(chat_id))
    seconds_without_an_answer(chat_id, has_answer=True)
    drop_group_histories(chat_id)
    return changed


def groups_without_an_answer() -> dict[str, float]:
    try:
        saved = json.loads(GROUP_CHECKS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return {key: since for key, since in saved.items() if isinstance(since, (int, float))} if isinstance(saved, dict) else {}


def save_groups_without_an_answer(waiting: dict[str, float]) -> None:
    pending = GROUP_CHECKS_FILE.with_name(GROUP_CHECKS_FILE.name + ".tmp")
    try:
        pending.write_text(json.dumps(waiting))
        os.replace(pending, GROUP_CHECKS_FILE)
    except OSError as error:
        log.warning("couldn't keep how long the owner checks have gone unanswered: %s", error)


def seconds_without_an_answer(place: int, has_answer: bool) -> float:
    now = time.time()
    with checks_lock:
        waiting = groups_without_an_answer()
        since = min(waiting.get(str(place), now), now)
        kept = {key: value for key, value in waiting.items() if key != str(place)} | ({} if has_answer else {str(place): since})
        if kept != waiting:
            save_groups_without_an_answer(kept)
    return 0 if has_answer else now - since


def note_owner_here(chat_id: int) -> None:
    owner_seen[chat_id] = time.monotonic()
    seconds_without_an_answer(chat_id, has_answer=True)


def owner_is_here(chat_id: int, owner: int) -> bool:
    if chat_id in owner_seen and time.monotonic() - owner_seen[chat_id] < OWNER_CHECK_SECONDS:
        return True
    try:
        is_here = is_member(chat_id, owner)
    except NETWORK_ERRORS as error:
        log.warning("couldn't check that the owner is still in a group: %s", error)
        if seconds_without_an_answer(chat_id, has_answer=False) >= OWNER_UNKNOWN_SECONDS:
            close_group(chat_id)
        return False
    if not is_here:
        close_group(chat_id)
        return False
    note_owner_here(chat_id)
    return True


def close_group(chat_id: int) -> None:
    owner_seen.pop(chat_id, None)
    groups_with_memory.discard(group_of(chat_id))
    drop_group_histories(chat_id)
    threading.Thread(target=until_it_works, args=(lambda: set_group(chat_id, False),), daemon=True).start()


def may_switch(chat_id: int, sender: int, owner: int) -> bool:
    if sender == owner:
        return True
    is_group_owner = telegram("getChatMember", chat_id=chat_id, user_id=sender)["status"] == "creator"
    return is_group_owner and is_member(chat_id, owner)


def switch_group_memory(message: dict, state: str | None, owner: int) -> None:
    chat_id, sender, reply_to = message["chat"]["id"], message["from"]["id"], message["message_id"]
    is_known_to_be_on = group_of(chat_id) in groups_with_memory
    try:
        if not may_switch(chat_id, sender, owner):
            if is_known_to_be_on:
                reply(chat_id, GROUP_MEMORY_NOT_YOURS, reply_to)
            return
        line = GROUP_COMMAND_HELP if state is None else switched_line(state.lower() == "on", set_group(chat_id, state.lower() == "on"))
    except NETWORK_ERRORS as error:
        log.warning("couldn't switch group memory: %s", error)
        if sender != owner and not is_known_to_be_on:
            return
        line = GROUP_MEMORY_FAILED
    reply(chat_id, line, reply_to)


def group_title(chat_id: int) -> str:
    try:
        return telegram("getChat", chat_id=chat_id).get("title") or "a group"
    except NETWORK_ERRORS:
        return "a group I can't open"


def groups_line() -> str:
    chat_ids = [int(group.partition(":")[2]) for group in groups_on()]
    if not chat_ids:
        return NO_GROUPS_ON
    return "\n".join([GROUPS_ON_HEADING, *(f"{group_title(chat_id)}: {chat_id}" for chat_id in chat_ids),
                      "Send /groupmemory off and the number to switch one off."])


def manage_groups(chat_id: int, state: str | None, group: str | None) -> None:
    try:
        if state is None:
            line = groups_line()
        elif state.lower() == "off" and group:
            line = switched_line(False, set_group(int(group), False))
        else:
            line = GROUP_COMMAND_IN_PRIVATE
    except NETWORK_ERRORS as error:
        log.warning("couldn't manage group memory: %s", error)
        line = GROUP_MEMORY_FAILED
    reply(chat_id, line)


def drop_group_histories(chat_id: int) -> None:
    for key in [key for key in list(group_histories) if key[0] == chat_id]:
        group_histories.pop(key, None)


def is_a_person(message: dict) -> bool:
    return "from" in message and not message["from"].get("is_bot") and "sender_chat" not in message


def is_own_words(message: dict) -> bool:
    return is_vouched_for(message) and all(entity.get("type") in OWN_ENTITIES - NOT_A_FACT_ABOUT_THEM_ENTITIES for entity in entities_of(message))


def answer_in_group(message: dict, prompt: str) -> None:
    chat_id, sender = message["chat"]["id"], message["from"]
    key = (chat_id, sender["id"])
    history = group_histories[key]
    asked = {"role": "user", "content": prompt}
    name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
    done = threading.Event()
    threading.Thread(target=keep_typing, args=(chat_id, done), daemon=True).start()
    try:
        answered = ask_in_group(group_of(chat_id), sender["id"], name,
                                [{"role": "system", "content": TELEGRAM_NOTE}, *history, asked], is_own_words(message))
        text = answered["reply"]
    except GroupMemoryIsOff:
        raise
    except (*NETWORK_ERRORS, KeyError) as error:
        log.error("group request failed: %s", error)
        reply(chat_id, GROUP_ANSWER_FAILED, reply_to=message["message_id"])
        return
    finally:
        done.set()
    if not answered.get("keep_history"):
        group_histories.pop(key, None)
    elif group_histories.get(key) is history:
        group_histories[key] = trimmed([*history, asked, {"role": "assistant", "content": text}])
    reply(chat_id, text, reply_to=message["message_id"])


def handled_in_group(message: dict, me: dict, owner: int) -> bool:
    chat_id = message["chat"]["id"]
    if group_of(chat_id) not in groups_with_memory or not is_a_person(message):
        return False
    if message["from"]["id"] == owner:
        note_owner_here(chat_id)
    if not (prompt := prompt_for(message, me)):
        return False
    if not owner_is_here(chat_id, owner):
        return True
    try:
        answer_in_group(message, prompt)
    except GroupMemoryIsOff:
        groups_with_memory.discard(group_of(chat_id))
        drop_group_histories(chat_id)
        return False
    return True


def check_groups(me: dict, owner: int | None) -> None:
    with groups_lock:
        on = groups_on()
        groups_with_memory.clear()
        groups_with_memory.update(on)
    for chat_id in [int(group.partition(":")[2]) for group in on]:
        try:
            if (owner is None or owner_is_here(chat_id, owner)) and not is_member(chat_id, me["id"]):
                close_group(chat_id)
        except NETWORK_ERRORS as error:
            log.warning("couldn't check a group with group memory: %s", error)


def follow_groups(me: dict) -> None:
    while True:
        until_it_works(lambda: check_groups(me, owner_id()))
        time.sleep(OWNER_CHECK_SECONDS)


def has_left(change: dict) -> bool:
    member = change["new_chat_member"]
    return member["status"] in GONE_STATUSES or not member.get("is_member", True)


def handle_member_change(change: dict, me: dict) -> None:
    who = change["new_chat_member"]["user"]["id"]
    if has_left(change) and who in (me["id"], owner_id()) and change["chat"]["type"] != PRIVATE_CHAT:
        close_group(change["chat"]["id"])


def handle_someone_leaving(message: dict) -> None:
    left = message.get("left_chat_member")
    if left and left["id"] == owner_id() and group_of(message["chat"]["id"]) in groups_with_memory:
        close_group(message["chat"]["id"])


def is_from_the_owner(message: dict) -> bool:
    sender = (message.get("from") or {}).get("id")
    return sender is not None and sender == owner_id()


def is_stop_command(message: dict, me: dict) -> bool:
    return re.fullmatch(rf"/stop(@{me['username']})?", own_words_of(message), re.IGNORECASE) is not None


def stopped_an_answer(message: dict, me: dict) -> bool:
    chat_id = message["chat"]["id"]
    turn_id = running_turns.get(chat_id)
    if turn_id is None or not is_from_the_owner(message) or not is_vouched_for(message):
        return False
    if not is_stop_command(message, me) and not STOP_WORD.fullmatch(prompt_for(message, me) or ""):
        return False
    if line := stop_turn(chat_id, turn_id):
        reply(chat_id, line, message["message_id"])
    return True


def handle(message: dict, me: dict):
    sender = (message.get("from") or {}).get("id")
    chat_id = message["chat"]["id"]
    own_text = own_words_of(message)
    owner = owner_id()
    if owner is None:
        pair = re.match(r"^/(pair|start)\s+(\S+)", own_text)
        if not pair or message["chat"]["type"] != "private":
            return
        if not pairing_allowed(time.time()):
            announce_lock_once(chat_id)
            return
        if not code_matches(pair.group(2)):
            pair_failures.append(time.time())
            log.warning("wrong pairing code from %s (%d in the last hour)", sender, len(pair_failures))
            return
        OWNER_FILE.write_text(str(sender))
        log.info("paired with owner %s", sender)
        reply(chat_id, "Paired. I'm Arty, and from now on I only listen to you.")
        return
    command = GROUP_COMMAND.fullmatch(own_text)
    if command and is_a_person(message) and (command["bot"] or me["username"]).lower() == me["username"].lower():
        if message["chat"]["type"] != PRIVATE_CHAT:
            switch_group_memory(message, command["state"], owner)
        elif sender == owner:
            manage_groups(chat_id, command["state"], command["group"])
        return
    if handled_in_group(message, me, owner):
        return
    if sender != owner:
        return
    if re.match(rf"^/new(@{me['username']})?$", own_text):
        histories[chat_id].clear()
        group_histories.pop((chat_id, sender), None)
        reply(chat_id, "Fresh start: I've forgotten this chat's recent messages (my long-term memory stays).")
        return
    if is_stop_command(message, me):
        reply(chat_id, NOTHING_TO_STOP)
        return
    if re.match(r"^/start\b", own_text):
        reply(chat_id, "Hi, I'm Arty. Just message me here, or use /arty in groups.")
        return
    prompt = prompt_for(message, me)
    if prompt is None:
        if message["chat"]["type"] == PRIVATE_CHAT and any(kind in message for kind in UNREADABLE_KINDS):
            reply(chat_id, CANT_READ)
        return
    reply_to = message["message_id"] if message["chat"]["type"] != "private" else None
    if "sticker" in message:
        prompt = f"{message['sticker'].get('emoji') or '🙂'} (sent as a sticker){' ' + prompt if prompt else ''}"
    content: str | list = prompt
    found = attachments_of(message)
    if found:
        if any(size > TELEGRAM_FILE_LIMIT for *_, size in found):
            reply(chat_id, "Telegram only lets me download files up to 20 MB. Send it through the Arty app instead.", reply_to)
            return
        try:
            files = [(upload_to_brain(BRAIN_BASE, API_KEY, download_from_telegram(file_id), name, mime), name) for file_id, name, mime, _ in found]
        except (*NETWORK_ERRORS, KeyError) as error:
            log.error("couldn't pass %s on to Arty: %s", ", ".join(name for _, name, *_ in found), error)
            unheard.setdefault(chat_id, prompt)
            reply(chat_id, FILE_FAILED, reply_to)
            return
        content = [{"type": "text", "text": prompt or arty_bot.NO_WORDS},
                   *(as_file_part(brain_file, name, is_own_recording(message)) for brain_file, name in files)]
    history = histories[chat_id]
    passes_on = is_someone_elses(message) or is_only_a_quote(prompt) or quotes_in_a_group(message)
    asked = as_asked(content, message.get("date") or int(time.time()), is_vouched_for(message) and not passes_on,
                     answers_another(message, me["id"], history) or unheard.get(chat_id, prompt) != prompt)
    thinking = threading.Event()
    threading.Thread(target=keep_typing, args=(chat_id, thinking), daemon=True).start()
    try:
        answer = ask_brain([{"role": "system", "content": system_note(message["chat"].get("type", ""), passes_on)}, *history, asked], chat_id)
        answer = send_made_files(chat_id, answer, reply_to)
    finally:
        thinking.set()
    if answer in NOT_ANSWERS:
        unheard.setdefault(chat_id, prompt)
    else:
        unheard.pop(chat_id, None)
        answered = {"role": "assistant", "content": answer, "time": int(time.time())}
        histories[chat_id] = trimmed(history + [as_history(asked, passes_on), answered])
    reply(chat_id, answer, reply_to=reply_to)


TYPING_EVERY_SECONDS = 4  # Telegram shows "typing…" for about 5 seconds per request


def keep_typing(chat_id: int, done: threading.Event):
    """Keeps "typing…" showing for as long as Arty takes to answer."""
    while not done.is_set():
        try:
            telegram("sendChatAction", chat_id=chat_id, action="typing")
        except (OSError, RuntimeError):
            pass
        done.wait(TYPING_EVERY_SECONDS)


def message_worker(line: queue.Queue):
    while True:
        message, me = line.get()
        try:
            handle(message, me)
        except Exception:  # one bad message must never stop the bot
            log.exception("handling a message failed")
        finally:
            note_unanswered(message, is_waiting=False)


EVERYONE_ELSE = 0
ALBUM_SECONDS = 1.5
ALBUM_FIELD = "album"
lines: dict[int, queue.Queue] = {}
lines_lock = threading.Lock()
albums: dict[str, list[dict]] = {}
albums_lock = threading.Lock()
unanswered: list[list[int]] = []
unanswered_lock = threading.Lock()


def line_of(message: dict) -> int:
    chat_id = message["chat"]["id"]
    is_answered_here = is_from_the_owner(message) or group_of(chat_id) in groups_with_memory
    return chat_id if is_answered_here else EVERYONE_ELSE


def as_one_message(parts: list[dict]) -> dict:
    first, *others = sorted(parts, key=lambda part: part["message_id"])
    captioned = next((part for part in (first, *others) if part.get("caption")), first)
    words = {name: captioned[name] for name in ("caption", "caption_entities") if name in captioned}
    return {**first, **words, ALBUM_FIELD: others}


def take_in(message: dict, me: dict) -> None:
    album = message.get("media_group_id")
    if album is None or not is_from_the_owner(message):
        return put_in_line(message, me)
    with albums_lock:
        is_first = album not in albums
        albums.setdefault(album, []).append(message)
    if is_first:
        threading.Timer(ALBUM_SECONDS, finish_album, (album, me)).start()


def finish_album(album: str, me: dict) -> None:
    with albums_lock:
        parts = albums.pop(album)
    put_in_line(as_one_message(parts), me)


def put_in_line(message: dict, me: dict) -> None:
    number = line_of(message)
    with lines_lock:
        if number not in lines:
            lines[number] = queue.Queue()
            threading.Thread(target=message_worker, args=(lines[number],), name=f"messages-{number}", daemon=True).start()
    if is_from_the_owner(message) and prompt_for(message, me) is not None:
        note_unanswered(message, is_waiting=True)
    lines[number].put((message, me))


def note_unanswered(message: dict, is_waiting: bool) -> None:
    place = [message["chat"]["id"], message["message_id"]]
    with unanswered_lock:
        if is_waiting == (place in unanswered):
            return
        (unanswered.append if is_waiting else unanswered.remove)(place)
        try:
            save_json(UNANSWERED_FILE, unanswered)
        except OSError as error:
            log.warning("couldn't keep which messages are waiting for an answer: %s", error)


def tell_about_the_restart() -> None:
    try:
        places = [(int(chat_id), int(message_id)) for chat_id, message_id in json.loads(UNANSWERED_FILE.read_text())]
    except (FileNotFoundError, ValueError, TypeError):
        return
    UNANSWERED_FILE.unlink()
    for chat_id, message_id in places:
        try:
            reply(chat_id, RESTARTED, message_id)
        except NETWORK_ERRORS as error:
            log.warning("couldn't say that a message went unanswered: %s", error)


ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member", "chat_member"]


def until_it_works(step):
    while True:
        try:
            return step()
        except NETWORK_ERRORS as error:
            log.warning("not reachable yet: %s", error)
            time.sleep(RETRY_SECONDS)


class TokenRefused(Exception):
    pass


def who_am_i() -> dict:
    try:
        return telegram("getMe")
    except (http.client.InvalidURL, UnicodeError) as error:
        raise TokenRefused from error
    except TelegramError as error:
        if error.status in UNKNOWN_TOKEN:
            raise TokenRefused from error
        raise


def start_up() -> dict:
    me = who_am_i()
    telegram("setMyCommands", commands=[{"command": "arty", "description": "Ask Arty"},
                                        {"command": "new", "description": "Start a fresh conversation"}])
    telegram("setMyCommands", scope={"type": "all_chat_administrators"},
             commands=[{"command": "arty", "description": "Ask Arty"}, {"command": "new", "description": "Start a fresh conversation"},
                       {"command": "groupmemory", "description": "Group memory on or off (group owner)"}])
    return me


def read_offset() -> int:
    try:
        saved = int(OFFSET_FILE.read_text().strip())
    except FileNotFoundError:
        return 0
    except ValueError:
        saved = -1
    if saved >= 0:
        return saved
    log.warning("the saved update position %s is damaged; asking for every update Telegram still holds, so the last "
                "ones handled before the stop may be handled again", OFFSET_FILE)
    return 0


def save_offset(offset: int):
    pending = OFFSET_FILE.with_name(OFFSET_FILE.name + ".tmp")
    pending.write_text(str(offset))
    os.replace(pending, OFFSET_FILE)


def main():
    if not TOKEN or not API_KEY:
        # Exit cleanly (code 0) so PufferPanel's crash recovery doesn't restart it in a loop.
        print("Set TELEGRAM_BOT_TOKEN and ARTY_API_KEY in config.env (PufferPanel > Files), then start again.")
        return
    try:
        me = until_it_works(start_up)
    except TokenRefused:
        print(TOKEN_REFUSED)
        return
    log.info("running as @%s; owner %s", me["username"], owner_id() or "not paired yet (send /pair <code> in a private chat)")
    offset = read_offset()
    tell_about_the_restart()
    threading.Thread(target=follow_cards, name="allow-cards", daemon=True).start()
    threading.Thread(target=follow_groups, args=(me,), name="groups", daemon=True).start()
    while True:
        try:
            updates = telegram("getUpdates", http_timeout=POLL_SECONDS + 10, offset=offset,
                               timeout=POLL_SECONDS, allowed_updates=ALLOWED_UPDATES)
        except NETWORK_ERRORS as error:
            log.warning("polling failed: %s", error)
            time.sleep(RETRY_SECONDS)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            save_offset(offset)
            try:
                if "message" in update:
                    handle_someone_leaving(update["message"])
                    if not stopped_an_answer(update["message"], me):
                        take_in(update["message"], me)
                elif "callback_query" in update:
                    handle_callback(update["callback_query"])  # quick, so straight away
                elif "my_chat_member" in update or "chat_member" in update:
                    handle_member_change(update.get("my_chat_member") or update["chat_member"], me)
            except Exception:  # one bad update must never stop the bot
                log.exception("handling an update failed")


if __name__ == "__main__":
    main()
