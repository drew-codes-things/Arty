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
OWNER_FILE = HERE / "owner.txt"
OFFSET_FILE = HERE / ".offset"
CARDS_FILE = HERE / "sent-cards.json"
GROUP_CHECKS_FILE = HERE / "group-checks.json"
HISTORY_MESSAGES = 8  # sent with each message: 8 to 12 (see trimmed)
HISTORY_STEP_MESSAGES = 4
TELEGRAM_LIMIT = 4096
POLL_SECONDS = 25  # home routers drop idle connections; longer waits kept failing with "read timed out"
BRAIN_TIMEOUT_SECONDS = 900
TELEGRAM_NOTE = ("You are replying on Telegram. Keep replies short (under 1500 characters unless asked for more) "
                 "and use plain text: no markdown tables or headings.")
SHARED_PLACE_NOTE = "This chat is shared: other people can read Arty's replies here."
OTHER_PERSON_NOTE = "This message passes on words written by someone other than the owner."
PASSED_ON_FIELD = "passed_on"
PRIVATE_CHAT = "private"
GROUPS_PATH = "/v1/groups"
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
GONE_STATUSES = ("left", "kicked")
GONE_ERRORS = ("forbidden", "chat not found", "upgraded to a supergroup", "user not found", "member not found", "participant_id_invalid")
QUOTE_ENTITIES = {"blockquote", "expandable_blockquote"}
NOT_OWN_WORDS_ENTITIES = QUOTE_ENTITIES | {"code", "pre", "text_mention"}
FORWARD_MARKERS = ("forward_origin", "forward_from", "forward_from_chat", "forward_from_message_id", "forward_sender_name",
                   "forward_signature", "forward_date", "is_automatic_forward")


NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError, RuntimeError)
RETRY_SECONDS = 5
CARD_ID = re.compile(r"[0-9a-f]{16}")
CARD_CALLBACK = re.compile(rf"c:({CARD_ID.pattern}):(allow|deny)")
CARD_TEXT_CHARS = 3500
CARD_WAIT_SECONDS = 50
CARD_BUTTONS = (("Allow", "allow"), ("Deny", "deny"))
CARD_BUTTONS_WHEN_CUT = (("Deny", "deny"),)
CARD_HEADING = "Arty wants your OK (task #{task}):"
CARD_CUT_MARK = "... [cut here]"
CARD_OPEN_THE_APP = "This card is too long to show here, so it can't be allowed here. Open the Arty app to read all of it and answer."
TASK_CARD_KIND = "task"
PENDING = "pending"
VIA = "telegram"


def load_config(path: Path):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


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
DOWNLOAD_LINK = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+?(/arty-files/[^)\s]+))\)")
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
group_histories: dict[tuple[int, int], list] = defaultdict(list)
groups_with_memory: set[str] = set()
groups_lock = threading.Lock()
owner_seen: dict[int, float] = {}
checks_lock = threading.Lock()


def as_history(asked: dict, passes_on: bool) -> dict:
    return {**asked, PASSED_ON_FIELD: True} if passes_on else asked


def trimmed(history: list) -> list:
    """Cuts the conversation back to HISTORY_MESSAGES in one go once it's grown by HISTORY_STEP_MESSAGES.
    Its start then stays put for a few messages, so the brain's cached prompt stays valid; dropping the
    oldest message every time would make the model re-read the whole conversation on every message."""
    return history[-HISTORY_MESSAGES:] if len(history) > HISTORY_MESSAGES + HISTORY_STEP_MESSAGES else history


def telegram(method: str, http_timeout: int = 30, **params):
    request = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as error:
        body = json.loads(error.read() or b"{}")
    if not body.get("ok"):
        raise RuntimeError(f"{method}: {body.get('description')}")
    return body["result"]


def ask_brain(messages: list[dict], chat_id: int) -> str:
    body = json.dumps({"model": "Arty", "messages": messages, "client": CLIENT_NAME, "chat_id": f"{CLIENT_NAME}-{chat_id}",
                       "from_owner": True}).encode()
    request = urllib.request.Request(BRAIN_URL, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    try:
        with urllib.request.urlopen(request, timeout=BRAIN_TIMEOUT_SECONDS) as response:
            return json.loads(response.read())["choices"][0]["message"]["content"].strip() or "(no reply)"
    except (OSError, KeyError, ValueError) as error:  # OSError covers URLError, timeouts and dropped connections
        log.error("brain request failed: %s", error)
        return f"I couldn't reach my brain just now ({error}). The AI server may be switched off."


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
    except (urllib.error.URLError, TimeoutError) as error:
        return f"Couldn't reach the AI server ({error})."


def brain_call(method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{BRAIN_BASE}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}


def answer_card(card_id: str, answer: str) -> tuple[str, dict | None]:
    try:
        status, body = brain_call("POST", f"/v1/allow-cards/{card_id}/{answer}", {"via": VIA})
    except NETWORK_ERRORS as error:
        return f"Couldn't reach the AI server ({error}).", None
    card = body.get("card") if isinstance(body.get("card"), dict) else None
    message = body.get("message") if isinstance(body.get("message"), str) else ""
    if not message and isinstance(body.get("error"), dict):
        message = str(body["error"].get("message") or "")
    return message or (card or {}).get("line") or f"Error {status}", card


def is_too_long_to_show(card: dict) -> bool:
    return len(str(card.get("text", ""))) > CARD_TEXT_CHARS


def shown_words(card: dict) -> str:
    if not is_too_long_to_show(card):
        return str(card.get("text", ""))
    words, room = str(card.get("short") or card["text"]), CARD_TEXT_CHARS - len(CARD_OPEN_THE_APP) - len("\n\n")
    kept = words if len(words) <= room else words[:room - len(CARD_CUT_MARK)] + CARD_CUT_MARK
    return f"{kept}\n\n{CARD_OPEN_THE_APP}"


def card_text(card: dict) -> str:
    text = f"{CARD_HEADING.format(task=card.get('task_id'))}\n{shown_words(card)}"
    return text if card.get("state") == PENDING else f"{text}\n\n{card.get('line', '')}"


def card_markup(card_id: str, buttons=CARD_BUTTONS) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": f"c:{card_id}:{answer}"} for label, answer in buttons]]}


def load_sent_cards() -> dict:
    try:
        saved = json.loads(CARDS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {"last": 0, "sent": {}}
    if not isinstance(saved, dict) or not isinstance(saved.get("sent"), dict) or not isinstance(saved.get("last"), int):
        return {"last": 0, "sent": {}}
    return saved


def save_sent_cards(state: dict) -> None:
    pending = CARDS_FILE.with_name(CARDS_FILE.name + ".tmp")
    pending.write_text(json.dumps(state))
    os.replace(pending, CARDS_FILE)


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
        message = telegram("sendMessage", chat_id=owner, text=card_text(card), reply_markup=card_markup(card_id, buttons))
        sent[card_id] = [owner, message["message_id"]]
    elif card.get("state") != PENDING and card_id in sent:
        chat_id, message_id = sent.pop(card_id)
        close_card_message(chat_id, message_id, card)


def follow_cards_once(state: dict) -> None:
    owner = owner_id()
    if owner is None:
        time.sleep(CARD_WAIT_SECONDS)
        return
    status, body = brain_call("GET", f"/v1/allow-cards?after={state['last']}&wait={CARD_WAIT_SECONDS}",
                              http_timeout=CARD_WAIT_SECONDS + 30)
    if status != 200:
        raise RuntimeError(f"the brain answered {status} for Allow cards")
    for card in body.get("cards") or []:
        if not isinstance(card, dict):
            continue
        try:
            show_card(card, state["sent"], owner)
        except RuntimeError as error:
            log.warning("couldn't send an Allow card: %s", error)
    state["last"] = max(state["last"], int(body.get("last") or 0))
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
    card = CARD_CALLBACK.fullmatch(data)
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


def chunks(text: str) -> list[str]:
    parts = []
    while len(text) > TELEGRAM_LIMIT:
        cut = text.rfind("\n", 0, TELEGRAM_LIMIT)
        cut = cut if cut > TELEGRAM_LIMIT // 2 else TELEGRAM_LIMIT
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + [text] if text else parts


def owner_id() -> int | None:
    if OWNER_FILE.exists() and OWNER_FILE.read_text().strip().isdigit():
        return int(OWNER_FILE.read_text().strip())
    return None


def reply(chat_id: int, text: str, reply_to: int | None = None):
    for index, part in enumerate(chunks(text)):
        params = {"chat_id": chat_id, "text": part, "link_preview_options": {"is_disabled": True}}
        if reply_to and index == 0:
            params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        telegram("sendMessage", **params)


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


def has_media(message: dict) -> bool:
    return attachment_of(message) is not None or "sticker" in message


def download_from_telegram(file_id: str) -> bytes:
    path = telegram("getFile", file_id=file_id)["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{TOKEN}/{path}", timeout=120) as response:
        return response.read()


def upload_to_brain(data: bytes, name: str, mime: str) -> str:
    request = urllib.request.Request(f"{BRAIN_BASE}/v1/files", data=data, method="POST", headers={
        "Authorization": f"Bearer {API_KEY}", "Content-Type": mime, "X-Filename": urllib.parse.quote(name)})
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.loads(response.read())["id"]


def upload_kind(name: str) -> tuple[str, str]:
    return UPLOAD_KINDS.get(name.rsplit(".", 1)[-1].lower(), DOCUMENT_UPLOAD) if "." in name else DOCUMENT_UPLOAD


def send_upload(chat_id: int, name: str, data: bytes, reply_to: int | None, method: str, field: str):
    boundary = uuid.uuid4().hex
    fields = {"chat_id": str(chat_id)}
    if reply_to:
        fields["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    body = b"".join(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
                    for key, value in fields.items())
    safe_name = name.replace('"', "")
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{safe_name}\"\r\n"
             "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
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
    for link in DOWNLOAD_LINK.finditer(answer):
        name, path = link.group(1) or "file", link.group(3)
        try:
            with urllib.request.urlopen(f"{BRAIN_BASE}{path}", timeout=120) as response:
                send_file(chat_id, urllib.parse.unquote(name), response.read(), reply_to)
            answer = answer.replace(link.group(0), f"{name} (sent below)")
        except OSError as error:
            log.error("couldn't send %s: %s", name, error)
    return answer


def prompt_for(message: dict, me: dict) -> str | None:
    """The text meant for Arty, or None if this message isn't addressed to it. A photo, voice note
    or sticker with no words is addressed to Arty in a private chat, and gives "" here."""
    text = (message.get("text") or message.get("caption") or "").strip()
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


def has_entity(message: dict, kinds: set[str]) -> bool:
    entities = [*(message.get("entities") or []), *(message.get("caption_entities") or [])]
    return any(entity.get("type") in kinds for entity in entities)


def passes_on_words(message: dict) -> bool:
    is_in_a_group = message["chat"].get("type") != PRIVATE_CHAT
    return is_forwarded(message) or (is_in_a_group and has_entity(message, QUOTE_ENTITIES))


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
    return not (is_forwarded(message) or message.get("via_bot") or has_entity(message, NOT_OWN_WORDS_ENTITIES))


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


def handle(message: dict, me: dict):
    sender = (message.get("from") or {}).get("id")
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    owner = owner_id()
    if owner is None:
        pair = re.match(r"^/(pair|start)\s+(\S+)", text)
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
    command = GROUP_COMMAND.fullmatch(text)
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
    if re.match(rf"^/new(@{me['username']})?$", text):
        histories[chat_id].clear()
        group_histories.pop((chat_id, sender), None)
        reply(chat_id, "Fresh start: I've forgotten this chat's recent messages (my long-term memory stays).")
        return
    if re.match(r"^/start\b", text):
        reply(chat_id, "Hi, I'm Arty. Just message me here, or use /arty in groups.")
        return
    prompt = prompt_for(message, me)
    if prompt is None:
        return
    reply_to = message["message_id"] if message["chat"]["type"] != "private" else None
    if "sticker" in message:
        prompt = f"{message['sticker'].get('emoji') or '🙂'} (sent as a sticker){' ' + prompt if prompt else ''}"
    content: str | list = prompt
    found = attachment_of(message)
    if found:
        file_id, name, mime, size = found
        if size > TELEGRAM_FILE_LIMIT:
            reply(chat_id, "Telegram only lets me download files up to 20 MB. Send it through the Arty app instead.", reply_to)
            return
        try:
            brain_file = upload_to_brain(download_from_telegram(file_id), name, mime)
        except (OSError, RuntimeError, KeyError, ValueError) as error:
            log.error("couldn't pass %s on to Arty: %s", name, error)
            reply(chat_id, f"I couldn't open that file ({error}).", reply_to)
            return
        content = [{"type": "text", "text": prompt or "(no message, just this)"},
                   {"type": "file", "file": {"file_id": brain_file, "filename": name}}]
    history = histories[chat_id]
    asked = {"role": "user", "content": content, "time": message.get("date") or int(time.time())}
    thinking = threading.Event()
    threading.Thread(target=keep_typing, args=(chat_id, thinking), daemon=True).start()
    try:
        answer = ask_brain([{"role": "system", "content": system_note(message["chat"].get("type", ""), passes_on_words(message))}, *history, asked], chat_id)
        answer = send_made_files(chat_id, answer, reply_to)
    finally:
        thinking.set()
    answered = {"role": "assistant", "content": answer, "time": int(time.time())}
    histories[chat_id] = trimmed(history + [as_history(asked, passes_on_words(message)), answered])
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


def message_worker():
    """Answers messages one at a time, so polling (and approval buttons) carry on while Arty thinks."""
    while True:
        message, me = incoming.get()
        try:
            handle(message, me)
        except Exception:  # one bad message must never stop the bot
            log.exception("handling a message failed")


incoming: queue.Queue = queue.Queue()
ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member", "chat_member"]


def until_it_works(step):
    while True:
        try:
            return step()
        except NETWORK_ERRORS as error:
            log.warning("not reachable yet: %s", error)
            time.sleep(RETRY_SECONDS)


def start_up() -> dict:
    me = telegram("getMe")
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
    me = until_it_works(start_up)
    log.info("running as @%s; owner %s", me["username"], owner_id() or "not paired yet (send /pair <code> in a private chat)")
    offset = read_offset()
    threading.Thread(target=message_worker, name="messages", daemon=True).start()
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
                    incoming.put((update["message"], me))
                elif "callback_query" in update:
                    handle_callback(update["callback_query"])  # quick, so straight away
                elif "my_chat_member" in update or "chat_member" in update:
                    handle_member_change(update.get("my_chat_member") or update["chat_member"], me)
            except Exception:  # one bad update must never stop the bot
                log.exception("handling an update failed")


if __name__ == "__main__":
    main()
