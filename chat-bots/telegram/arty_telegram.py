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
import contextlib
import http.client
import json
import logging
import os
import queue
import re
import secrets
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "shared"))

import arty_bot  # noqa: E402
from arty_bot import (BRAIN_TIMEOUT_SECONDS, BUTTON_NO_BRAIN, CARD_BUTTON, CARD_BUTTONS, CARD_BUTTONS_WHEN_CUT, CARD_CUT_MARK,  # noqa: E402
                      CARD_ID, CARD_OPEN_THE_APP, CARD_WAIT_SECONDS, FENCE, FENCE_LINE, GROUPS_PATH, NETWORK_ERRORS, NOT_ANSWERS,
                      NOT_SHOWN_YET, OTHER_PERSON_NOTE, PENDING, TASK_CARD_KIND, YES_TOO_EARLY, as_asked, as_file_part, as_history,
                      load_config, multipart, new_cards, quoted, trimmed, trouble_line, upload_to_brain, with_unseen_shown, without_quotes)

OWNER_FILE = HERE / "owner.txt"
OFFSET_FILE = HERE / ".offset"
CARDS_FILE = HERE / "sent-cards.json"
GROUP_CHECKS_FILE = HERE / "group-checks.json"
UNANSWERED_FILE = HERE / "unanswered.json"
OWED_FILE = HERE / "answers-to-send.json"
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
ANSWER_GIVEN_UP = "Telegram didn't take my answer for an hour, so all or part of it is missing here. Ask me again if you still need it."
ANSWER_LOST = "My answer to this got lost while I was off, so all or part of it is missing here. Ask me again if you still need it."
ANSWER_REFUSED = "Telegram won't take my answer to this, so all or part of it is missing here. Ask me in other words if you still need it."
NOT_ANSWERED_THERE = ("What you asked in a group isn't answered there, or not in full, because the group or its group memory was closed "
                      "before I finished. Ask me here if you still need it.")
NO_GROUP = ""
CANT_READ = "I can't read this kind of message. Send me words, a picture, a voice note, a video or a file."
UNREADABLE_KINDS = ("location", "venue", "contact", "poll", "dice", "game", "story")
STOPPED = "Stopped."
STOPPED_TOO_LATE = "That answer is nearly finished, so I can't stop it any more."
TOO_MANY_WAITING = "20 questions are waiting here already, so I left this one out. Send it again later."
NOTHING_TO_STOP = "I'm not working on an answer here."
STOP_FAILED = "I couldn't reach my brain to stop it. Send stop again in a moment."
GONE_STATUSES = ("left", "kicked")
GONE_ERRORS = ("forbidden", "chat not found", "upgraded to a supergroup", "user not found", "member not found", "participant_id_invalid")
STOP_WORD = re.compile(r"stop[.!]*", re.IGNORECASE)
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
SEND_WAIT_SECONDS = 60
ANSWER_WAIT_SECONDS = 3600
LONGEST_PAUSE_SECONDS = 300
HTTP_SECONDS = 30
BAD_REQUEST, TOO_MANY_REQUESTS, FIRST_SERVER_ERROR = 400, 429, 500
UNKNOWN_TOKEN = (401, 404)
HIDDEN_TOKEN = "[token]"
BETWEEN_TOKEN_PARTS = r"(?::|%(?:25)*3[Aa])"
LEAST_HIDDEN_CHARS = 6
UNUSABLE_ADDRESS = "Telegram can't be asked at this address"
TOKEN_REFUSED = ("Telegram doesn't know this bot token. Copy it again from @BotFather into TELEGRAM_BOT_TOKEN in config.env "
                 "(PufferPanel > Files), then start again.")
CARD_TEXT_CHARS = 3500
CARD_LINES = 20
LONG_GAP = re.compile(r"\n(?:[ \t]*\n){3,}|[ \t]{40,}|\t{8,}")
CARD_GIVEN_UP = "I couldn't show an Allow card (task #{task}) here. Open the Arty app to read and answer it."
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


def token_forms() -> str:
    parts = TOKEN.split(":")
    cut = [form for form in (parts[1:], parts[:-1]) if len("".join(form)) >= LEAST_HIDDEN_CHARS]
    return "|".join(BETWEEN_TOKEN_PARTS.join(map(re.escape, form)) for form in (parts, *cut))


def without_token(text: str) -> str:
    return re.sub(token_forms(), HIDDEN_TOKEN, text) if TOKEN else text


def message_of(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except (TypeError, ValueError, KeyError):
        return str(record.msg)


def record_without_token(*details, **more) -> logging.LogRecord:
    record = logging.LogRecord(*details, **more)
    record.msg, record.args = without_token(message_of(record)), ()
    if record.exc_info:
        record.exc_text = without_token(logging.Formatter().formatException(record.exc_info))
    return record


logging.setLogRecordFactory(record_without_token)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
log = logging.getLogger("arty-telegram")
histories: dict[int, list] = defaultdict(list)
running_turns: dict[int, str] = {}
GETTING_READY, STOPPED_EARLY, SENDING = "getting ready", "stopped early", "sending"
under_way: dict[int, str] = {}
turns_lock = threading.Lock()
unheard: dict[int, str] = {}
last_shown: dict[int, float] = {}
group_histories: dict[tuple[int, int], list] = defaultdict(list)
groups_with_memory: set[str] = set()
groups_lock = threading.Lock()
closings: Counter[int] = Counter()
told_closings: set[tuple[int, int]] = set()
closings_lock = threading.Lock()
owner_seen: dict[int, float] = {}
checks_lock = threading.Lock()
unwritten: dict[Path, str] = {}
outdated: set[Path] = set()
notes_lock = threading.Lock()


def seconds_to_wait(parameters) -> float:
    asked = parameters.get("retry_after") if isinstance(parameters, dict) else None
    return asked if isinstance(asked, (int, float)) and asked > 0 else 0


class TelegramError(RuntimeError):
    def __init__(self, method: str, status: int, answer: dict):
        super().__init__(without_token(f"{method}: {answer.get('description') or f'error {status}'}"))
        self.status = status
        self.wait_seconds = seconds_to_wait(answer.get("parameters"))

    def may_pass(self) -> bool:
        return self.status == TOO_MANY_REQUESTS or self.status >= FIRST_SERVER_ERROR


def text_of(path: Path) -> str:
    text = unwritten.get(path)
    return path.read_text() if text is None else text


def write_whole(path: Path, text: str) -> None:
    descriptor, pending = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with open(descriptor, "w") as file:
            file.write(text)
        os.replace(pending, path)
    except OSError:
        os.unlink(pending)
        raise


def write_note(path: Path, text: str) -> None:
    try:
        write_whole(path, text)
    except OSError as error:
        if path not in unwritten:
            log.warning("couldn't write %s, so it is kept in memory and written later: %s", path.name, error)
        unwritten[path] = text
        remove_outdated(path)
    else:
        unwritten.pop(path, None)
        outdated.discard(path)


def remove_outdated(path: Path) -> None:
    if path not in outdated:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
    outdated.discard(path)


def keep_note(path: Path, text: str, is_shorter: bool = False) -> None:
    with notes_lock:
        if is_shorter:
            outdated.add(path)
        write_note(path, text)


def write_notes_again() -> None:
    with notes_lock:
        for path, text in list(unwritten.items()):
            write_note(path, text)


def forget_note(path: Path) -> None:
    with notes_lock:
        try:
            path.unlink(missing_ok=True)
            unwritten.pop(path, None)
        except OSError:
            write_note(path, "[]")


def remove_unfinished_notes() -> None:
    for path in (CARDS_FILE, GROUP_CHECKS_FILE, UNANSWERED_FILE, OWED_FILE, OFFSET_FILE):
        for pending in path.parent.glob(f"{path.name}*.tmp"):
            try:
                pending.unlink()
            except OSError as error:
                log.warning("couldn't remove %s: %s", pending.name, error)


def write_json(path: Path, content, is_shorter: bool = False) -> None:
    keep_note(path, json.dumps(content), is_shorter)


def saved_json(path: Path):
    try:
        return json.loads(text_of(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        log.warning("%s is damaged, so it is dropped: %s", path.name, error)
        return None


def json_object(raw: bytes) -> dict:
    try:
        found = json.loads(raw or b"{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def open_at_telegram(path: str, timeout: float, **request):
    try:
        return urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/{path}", **request), timeout=timeout)
    except (http.client.InvalidURL, UnicodeError):
        trouble = http.client.InvalidURL(UNUSABLE_ADDRESS)
    except Exception as error:
        if without_token(str(error)) == str(error):
            raise
        trouble = ConnectionError(without_token(str(error)))
    raise trouble


def telegram(method: str, http_timeout: float = HTTP_SECONDS, **params):
    try:
        with open_at_telegram(f"bot{TOKEN}/{method}", http_timeout, data=json.dumps(params).encode(),
                              headers={"Content-Type": "application/json"}) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise TelegramError(method, error.code, json_object(error.read())) from error
    if not body.get("ok"):
        raise TelegramError(method, body.get("error_code") or 0, body)
    return body["result"]


def send_message(is_tried_later: bool = False, **params) -> dict:
    tries_left, seconds_left = TRIES_TO_SEND, SEND_WAIT_SECONDS
    while True:
        tries_left -= 1
        began = time.monotonic()
        try:
            return telegram("sendMessage", http_timeout=max(1, min(HTTP_SECONDS, seconds_left)), **params)
        except (OSError, http.client.HTTPException, TelegramError) as error:
            if isinstance(error, TelegramError) and (not error.may_pass() or (is_tried_later and error.status != TOO_MANY_REQUESTS)):
                raise
            wait = getattr(error, "wait_seconds", 0) or RETRY_SECONDS
            seconds_left -= time.monotonic() - began + wait
            if not tries_left or seconds_left < 0:
                log.warning("gave up on sending a message: %s", error)
                raise
            log.warning("sending again after a failure: %s", error)
            time.sleep(wait)


def ask_brain(messages: list[dict], chat_id: int) -> str:
    turn_id = uuid.uuid4().hex
    with turns_lock:
        if was_stopped_early(chat_id):
            return STOPPED
        running_turns[chat_id] = turn_id
    try:
        return arty_bot.ask_brain(BRAIN_URL, API_KEY, CLIENT_NAME, messages, chat_id, turn_id)
    except (OSError, http.client.HTTPException, LookupError, ValueError) as error:
        log.error("brain request failed: %s", error)
        return trouble_line(error)
    finally:
        with turns_lock:
            running_turns.pop(chat_id, None)
            if chat_id in under_way:
                under_way[chat_id] = SENDING


def was_stopped_early(chat_id: int) -> bool:
    return under_way.get(chat_id) == STOPPED_EARLY


def stop_what_is_under_way(chat_id: int) -> str | None:
    with turns_lock:
        turn_id, stage, stop = running_turns.get(chat_id), under_way.get(chat_id), going_out.get(chat_id)
        if turn_id is None and stop:
            stop.set()
            return STOPPED
        if turn_id is None and stage in (GETTING_READY, STOPPED_EARLY):
            under_way[chat_id] = STOPPED_EARLY
            return STOPPED
    if turn_id is None:
        return STOPPED_TOO_LATE if stage == SENDING else NOTHING_TO_STOP
    return stop_turn(chat_id, turn_id)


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
    words = with_unseen_shown(str(card.get("text", "")))
    return length(words) > CARD_TEXT_CHARS or words.count("\n") >= CARD_LINES or LONG_GAP.search(words) is not None


def shortened(words: str, room: int) -> str:
    lines = LONG_GAP.sub(f"\n{CARD_CUT_MARK}\n", words).split("\n")
    kept = "\n".join(lines[:CARD_LINES])
    if len(lines) <= CARD_LINES and length(kept) <= room:
        return kept
    return fitting(kept, room - len(CARD_CUT_MARK)) + CARD_CUT_MARK


def shown_words(card: dict) -> str:
    if not is_too_long_to_show(card):
        return with_unseen_shown(str(card.get("text", "")))
    words, room = with_unseen_shown(str(card.get("short") or card["text"])), CARD_TEXT_CHARS - len(CARD_OPEN_THE_APP) - len("\n\n")
    return f"{shortened(words, room)}\n\n{CARD_OPEN_THE_APP}"


def card_text(card: dict) -> str:
    return arty_bot.card_text(card, shown_words(card))


def card_markup(card_id: str, buttons=CARD_BUTTONS) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": f"c:{card_id}:{answer}"} for label, answer in buttons]]}


def load_sent_cards() -> dict:
    saved = saved_json(CARDS_FILE)
    if not isinstance(saved, dict) or not isinstance(saved.get("sent"), dict) or not isinstance(saved.get("last"), int):
        return {"last": 0, "sent": {}}
    return {**saved, "sent": {card_id: place for card_id, place in saved["sent"].items() if is_a_sent_card(card_id, place)}}


def is_a_sent_card(card_id: str, place) -> bool:
    is_whole = is_a_place(place)
    if not is_whole:
        log.warning("the entry of card %.40s in %s is damaged, so it is dropped", card_id, CARDS_FILE.name)
    return is_whole


def save_sent_cards(state: dict) -> None:
    write_json(CARDS_FILE, state)


def close_card_message(chat_id: int, message_id: int, card: dict) -> None:
    try:
        telegram("editMessageText", chat_id=chat_id, message_id=message_id, text=card_text(card), reply_markup={"inline_keyboard": []})
    except TelegramError as error:
        if error.may_pass():
            raise
        log.warning("couldn't update the Allow card message: %s", error)


def show_card(card: dict, sent: dict, owner: int) -> None:
    card_id = card.get("id")
    if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
        return
    if card.get("state") == PENDING and card.get("kind") == TASK_CARD_KIND and card_id not in sent:
        buttons = CARD_BUTTONS_WHEN_CUT if is_too_long_to_show(card) else CARD_BUTTONS
        message = send_message(is_tried_later=True, chat_id=owner, text=card_text(card), reply_markup=card_markup(card_id, buttons))
        sent[card_id] = [owner, message["message_id"]]
    elif card.get("state") != PENDING and card_id in sent:
        close_card_message(*sent[card_id], card)
        del sent[card_id]


card_tries: dict[str, int] = defaultdict(int)


def tries_of(card: dict) -> int:
    return card_tries.get(str(card.get("id")), 0)


def is_given_up(card: dict, sent: dict, owner: int, error: Exception) -> bool:
    card_tries[card["id"]] += 1
    if tries_of(card) < TRIES_TO_SEND:
        log.warning("an Allow card goes behind the others: %s", error)
        return False
    log.warning("gave up on an Allow card: %s", error)
    if sent.pop(card["id"], None) is None:
        tell_in_private(owner, CARD_GIVEN_UP.format(task=card.get("task_id")))
    return True


def follow_cards_once(state: dict) -> None:
    owner = owner_id()
    if owner is None:
        time.sleep(CARD_WAIT_SECONDS)
        return
    cards, last = new_cards(brain_call, state["last"])
    is_one_left = False
    for card in sorted(cards, key=tries_of):
        if tries_of(card) >= TRIES_TO_SEND:
            continue
        try:
            show_card(card, state["sent"], owner)
        except TelegramError as error:
            if error.status == TOO_MANY_REQUESTS:
                raise
            if not error.may_pass():
                log.warning("couldn't send an Allow card: %s", error)
            elif not is_given_up(card, state["sent"], owner, error):
                is_one_left = True
        save_sent_cards(state)
    if is_one_left:
        time.sleep(RETRY_SECONDS)
        return
    card_tries.clear()
    state["last"] = last
    save_sent_cards(state)


def follow_cards() -> None:
    state = load_sent_cards()
    while True:
        write_notes_again()
        try:
            follow_cards_once(state)
        except NETWORK_ERRORS as error:
            log.warning("following Allow cards failed: %s", error)
            time.sleep(min(SEND_WAIT_SECONDS, getattr(error, "wait_seconds", 0) or RETRY_SECONDS))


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
    reply_aside(chat_id, PAIRING_LOCKED_REPLY)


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
        if result != BUTTON_NO_BRAIN:
            telegram("editMessageReplyMarkup", chat_id=message["chat"]["id"], message_id=message["message_id"],
                     reply_markup={"inline_keyboard": []})
        if not is_in_a_group(message):
            reply_aside(message["chat"]["id"], result, reply_to=message["message_id"])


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


def has_words(text: str) -> bool:
    return bool(text.replace(FENCE, "").strip())


def next_piece(ahead: str, room: int) -> str:
    head = ahead[:len(fitting(ahead, room))]
    line_end = head.rfind("\n")
    return head[:line_end] if line_end > len(head) // 2 else head


def chunks(text: str) -> list[str]:
    if length(text) <= TELEGRAM_LIMIT:
        return [text] if text.strip() else []
    parts, start, opening = [], 0, ""
    while start < len(text):
        carried = f"{opening}\n" if opening else ""
        ahead = text[start:start + TELEGRAM_LIMIT + 1]
        is_last = length(carried + ahead) <= TELEGRAM_LIMIT
        piece = ahead if is_last else next_piece(ahead, TELEGRAM_LIMIT - length(f"{carried}\n{FENCE}"))
        part = carried + piece
        opening = open_fence(part).strip()
        if has_words(piece):
            parts.append(f"{part}\n{FENCE}" if opening and not is_last else part)
        start += len(piece)
        while text.startswith("\n", start):
            start += 1
    return parts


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
    shown += text[done:]
    return (shown, entities) if shown.strip() else (text, [])


def owner_id() -> int | None:
    if OWNER_FILE.exists() and OWNER_FILE.read_text().strip().isdigit():
        return int(OWNER_FILE.read_text().strip())
    return None


def as_sent(chat_id: int, part: str, reply_to: int | None, is_plain: bool = False) -> dict:
    shown, entities = (part, []) if is_plain else formatted(part)
    params = {"chat_id": chat_id, "text": shown, **({"entities": entities} if entities else {}), "link_preview_options": {"is_disabled": True}}
    if reply_to:
        params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    return params


def reply(chat_id: int, text: str, reply_to: int | None = None):
    for index, part in enumerate(chunks(text)):
        send_message(**as_sent(chat_id, part, None if index else reply_to))


owed: list[dict] = []
cut_off_answers: list[dict] = []
owed_lock = threading.Lock()
sending_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
going_out: dict[int, threading.Event] = {}


def deliver(message: dict, text: str) -> float:
    chat_id, message_id = message["chat"]["id"], message["message_id"]
    reply_to = message_id if is_in_a_group(message) else None
    answer = {"chat": chat_id, "message": message_id, "reply_to": reply_to, "parts": chunks(text), "is_note": False,
              "group": group_asked_in(message), "had_memory": has_group_memory(chat_id), "from_owner": is_from_the_owner(message),
              "closings": closings_before(message), "finished": time.time()}
    owe(answer)
    send_owed(chat_id)
    return answer.get("shown_as", NOT_SHOWN_YET)


def line_to_send(chat_id: int, message_id: int, line: str, group: str = NO_GROUP, had_memory: bool = False) -> dict:
    return {"chat": chat_id, "message": message_id, "reply_to": message_id or None, "parts": [line], "is_note": True, "group": group,
            "had_memory": had_memory, "from_owner": True, "closings": closings[chat_id], "finished": time.time()}


def tell_in_private(owner: int, line: str) -> None:
    owe(line_to_send(owner, 0, line))
    threading.Thread(target=send_owed, args=(owner,), name="private-note", daemon=True).start()


def tell_the_owner_it_is_not_answered(chat_id: int, closing: int) -> None:
    with closings_lock:
        is_told = (chat_id, closing) in told_closings
        told_closings.add((chat_id, closing))
    if not is_told and (owner := owner_id()) is not None:
        tell_in_private(owner, NOT_ANSWERED_THERE)


def owe(answer: dict) -> None:
    if not answer["parts"]:
        return
    with owed_lock:
        owed.append(answer)
        save_owed()


def change_owed(answer: dict, **changes) -> bool:
    with owed_lock:
        if answer not in owed:
            return False
        answer.update(changes)
        if not answer["parts"]:
            forget_question(answer["chat"], answer["message"])
            owed.remove(answer)
        save_owed(is_shorter=True)
    return True


def may_still_go_out(answer: dict) -> bool:
    return answer["closings"] == closings[answer["chat"]]


def save_owed(is_shorter: bool = False) -> None:
    write_json(OWED_FILE, [*cut_off_answers, *owed], is_shorter)


def send_owed(chat_id: int) -> None:
    with sending_locks[chat_id]:
        while answer := next((answer for answer in list(owed) if answer["chat"] == chat_id), None):
            stop = threading.Event()
            if not answer["is_note"]:
                going_out[chat_id] = stop
            try:
                send_the_rest(answer, stop)
            finally:
                going_out.pop(chat_id, None)


def seconds_since(answer: dict) -> float:
    return max(0, time.time() - answer["finished"])


def another_way_to_say(answer: dict) -> dict:
    if not answer.get("is_plain"):
        return {"is_plain": True}
    return {"parts": [ANSWER_REFUSED], "reply_to": answer["message"], "is_note": True}


def send_the_rest(answer: dict, stop: threading.Event) -> None:
    began, pause = time.monotonic() - seconds_since(answer), RETRY_SECONDS
    while answer["parts"] and not stop.is_set():
        if not may_still_go_out(answer):
            if change_owed(answer, parts=[]) and answer["from_owner"]:
                tell_the_owner_it_is_not_answered(answer["chat"], answer["closings"])
            return
        write_notes_again()
        try:
            sent = telegram("sendMessage", **as_sent(answer["chat"], answer["parts"][0], answer["reply_to"], answer.get("is_plain", False)))
        except Exception as error:
            if isinstance(error, TelegramError) and not error.may_pass():
                log.warning("Telegram refused an answer: %s", error)
                if error.status == BAD_REQUEST and not is_gone(error) and not answer["is_note"]:
                    change_owed(answer, **another_way_to_say(answer))
                    continue
                if answer["group"] and is_gone(error):
                    close_group(answer["chat"])
                break
            seconds_left = began + ANSWER_WAIT_SECONDS - time.monotonic()
            if seconds_left <= 0 and not answer["is_note"]:
                log.warning("gave up on sending an answer: %s", error)
                going_out.pop(answer["chat"], None)
                change_owed(answer, parts=[ANSWER_GIVEN_UP], reply_to=answer["message"], is_note=True)
            wait = getattr(error, "wait_seconds", 0) or pause
            log.warning("an answer waits after a failure: %s", error)
            stop.wait(min(wait, ANSWER_WAIT_SECONDS if answer["is_note"] else seconds_left))
            pause = min(pause * 2, LONGEST_PAUSE_SECONDS)
        else:
            change_owed(answer, parts=answer["parts"][1:], reply_to=None, is_plain=False)
            if not answer["parts"] and not answer["is_note"]:
                answer["shown_as"] = sent["message_id"]
            began, pause = time.monotonic(), RETRY_SECONDS
    if answer["parts"]:
        change_owed(answer, parts=[])


def is_owed(answer) -> bool:
    if not isinstance(answer, dict) or not is_a_place([answer.get("chat"), answer.get("message")]) or type(answer.get("is_note")) is not bool:
        return False
    if type(answer.get("finished")) is not float or not is_its_group(answer.get("group"), answer["chat"]):
        return False
    if type(answer.get("had_memory")) is not bool or type(answer.get("from_owner")) is not bool:
        return False
    parts, reply_to = answer.get("parts"), answer.get("reply_to")
    return isinstance(parts, list) and bool(parts) and all(isinstance(part, str) for part in parts) and (reply_to is None or type(reply_to) is int)


def told_if_lost(answer: dict) -> dict:
    if answer["is_note"] or seconds_since(answer) < ANSWER_WAIT_SECONDS:
        return answer
    return {**answer, "reply_to": answer["message"], "parts": [ANSWER_LOST], "is_note": True}


def saved_answers() -> list[dict]:
    saved = saved_json(OWED_FILE)
    if saved is None:
        return []
    answers = list(filter(is_owed, saved)) if isinstance(saved, list) else []
    if answers != saved:
        log.warning("%s is damaged, so what can't be read of it is dropped", OWED_FILE.name)
    return [{**answer, "closings": closings[answer["chat"]]} for answer in answers]


replies_aside: dict[int, list[tuple[str, int | None]]] = {}
replies_aside_lock = threading.Lock()


def reply_aside(chat_id: int, text: str, reply_to: int | None = None) -> None:
    with replies_aside_lock:
        is_first = chat_id not in replies_aside
        replies_aside.setdefault(chat_id, []).append((text, reply_to))
    if is_first:
        threading.Thread(target=send_replies_aside, args=(chat_id,), name=f"replies-{chat_id}", daemon=True).start()


def send_replies_aside(chat_id: int) -> None:
    while True:
        with replies_aside_lock:
            if not replies_aside[chat_id]:
                del replies_aside[chat_id]
                return
            text, reply_to = replies_aside[chat_id].pop(0)
        try:
            reply(chat_id, text, reply_to)
        except Exception as error:
            log.warning("a reply didn't arrive: %s", error)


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
    with open_at_telegram(f"file/bot{TOKEN}/{urllib.parse.quote(path)}", 120) as response:
        return response.read()


def upload_kind(name: str) -> tuple[str, str]:
    return UPLOAD_KINDS.get(name.rsplit(".", 1)[-1].lower(), DOCUMENT_UPLOAD) if "." in name else DOCUMENT_UPLOAD


def send_upload(chat_id: int, name: str, data: bytes, method: str, field: str):
    body, content_type = multipart({"chat_id": str(chat_id)}, field, name, data)
    with open_at_telegram(f"bot{TOKEN}/{method}", 300, data=body, headers={"Content-Type": content_type}) as response:
        response.read()


def send_file(chat_id: int, name: str, data: bytes):
    method, field = upload_kind(name)
    if (method, field) != DOCUMENT_UPLOAD:
        try:
            return send_upload(chat_id, name, data, method, field)
        except urllib.error.HTTPError as error:
            log.warning("%s refused %s (%s), sending it as a file", method, name, error)
    send_upload(chat_id, name, data, *DOCUMENT_UPLOAD)


def send_made_files(chat_id: int, answer: str) -> str:
    """Arty's download links only work at home: send those files here instead, and drop the links."""
    return arty_bot.send_made_files(BRAIN_BASE, answer, lambda name, data: send_file(chat_id, name, data))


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


def parts_of(message: dict) -> list[dict]:
    return [message, *message.get(ALBUM_FIELD, [])]


def is_someone_elses(message: dict) -> bool:
    return any(is_forwarded(part) or bool(part.get("via_bot")) or is_only_a_quote(with_quotes_marked(part)) for part in parts_of(message))


def is_vouched_for(message: dict) -> bool:
    if is_someone_elses(message):
        return False
    if unknown := set().union(*parts_of(message)) - OWN_MESSAGE_FIELDS - {ALBUM_FIELD, CLOSINGS_FIELD}:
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


def system_note(forwarded: bool = False) -> str:
    return "\n\n".join([TELEGRAM_NOTE, *([OTHER_PERSON_NOTE] if forwarded else [])])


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


def has_group_memory(chat_id: int) -> bool:
    return group_of(chat_id) in groups_with_memory


def chat_of(group: str) -> int:
    return int(group.partition(":")[2])


def is_in_a_group(message: dict) -> bool:
    return message["chat"].get("type") != PRIVATE_CHAT


def group_asked_in(message: dict) -> str:
    return group_of(message["chat"]["id"]) if is_in_a_group(message) else NO_GROUP


def is_its_group(group, chat_id: int) -> bool:
    return group == group_of(chat_id) or (group == NO_GROUP and chat_id > 0)


def closings_before(message: dict) -> int:
    return message.get(CLOSINGS_FIELD, closings[message["chat"]["id"]])


def with_its_closings(message: dict) -> dict:
    return {**message, CLOSINGS_FIELD: closings_before(message)}


def is_still_open(message: dict) -> bool:
    return closings_before(message) == closings[message["chat"]["id"]]


def is_gone(error: Exception) -> bool:
    return any(gone in str(error).lower() for gone in GONE_ERRORS)


def is_member(chat_id: int, user_id: int) -> bool:
    try:
        member = telegram("getChatMember", chat_id=chat_id, user_id=user_id)
    except RuntimeError as error:
        if is_gone(error):
            return False
        raise
    return member["status"] not in GONE_STATUSES and member.get("is_member", True)


def set_group(chat_id: int, on: bool) -> bool:
    with groups_lock:
        changed = switch_group(group_of(chat_id), on)
        has_changed_here = has_group_memory(chat_id) != on
        if on:
            groups_with_memory.add(group_of(chat_id))
    seconds_without_an_answer(chat_id, has_answer=True)
    drop_group_histories(chat_id)
    if not on and (changed or has_changed_here):
        shut(chat_id)
    return changed


def groups_without_an_answer() -> dict[str, float]:
    saved = saved_json(GROUP_CHECKS_FILE)
    return {key: since for key, since in saved.items() if isinstance(since, (int, float))} if isinstance(saved, dict) else {}


def save_groups_without_an_answer(waiting: dict[str, float]) -> None:
    write_json(GROUP_CHECKS_FILE, waiting)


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
    shut(chat_id)
    threading.Thread(target=until_it_works, args=(lambda: set_group(chat_id, False),), daemon=True).start()


def shut(chat_id: int) -> None:
    with closings_lock:
        closing = closings[chat_id]
        closings[chat_id] += 1
    groups_with_memory.discard(group_of(chat_id))
    drop_group_histories(chat_id)
    drop_waiting(chat_id, closing)


def drop_waiting(chat_id: int, closing: int) -> None:
    take_out_of_line(chat_id)
    dropped = [answer for answer in list(owed) if answer["chat"] == chat_id and change_owed(answer, parts=[])]
    if stop := going_out.get(chat_id):
        stop.set()
    has_dropped_questions = forget_questions(lambda question: question[0] == chat_id)
    if has_dropped_questions or any(answer["from_owner"] for answer in dropped):
        tell_the_owner_it_is_not_answered(chat_id, closing)


def take_out_of_line(chat_id: int) -> None:
    if (line := lines.get(chat_id)) is None:
        return
    with line.mutex:
        for queued in [queued for queued in line.queue if group_command_in(*queued) is None]:
            line.queue.remove(queued)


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
                reply_aside(chat_id, GROUP_MEMORY_NOT_YOURS, reply_to)
            return
        line = GROUP_COMMAND_HELP if state is None else switched_line(state.lower() == "on", set_group(chat_id, state.lower() == "on"))
    except NETWORK_ERRORS as error:
        log.warning("couldn't switch group memory: %s", error)
        if sender != owner and not is_known_to_be_on:
            return
        line = GROUP_MEMORY_FAILED
    reply_aside(chat_id, line, reply_to)


def group_title(chat_id: int) -> str:
    try:
        return telegram("getChat", chat_id=chat_id).get("title") or "a group"
    except NETWORK_ERRORS:
        return "a group I can't open"


def groups_line() -> str:
    chat_ids = list(map(chat_of, groups_on()))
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


def end_if_closed(message: dict) -> None:
    if not is_still_open(message):
        raise GroupMemoryIsOff(group_asked_in(message))


def answer_in_group(message: dict, prompt: str) -> None:
    chat_id, sender = message["chat"]["id"], message["from"]
    end_if_closed(message)
    key = (chat_id, sender["id"])
    history = group_histories[key]
    asked = {"role": "user", "content": prompt}
    shown = arty_bot.with_a_picture_named(asked, [mime for _, _, mime, _ in attachments_of(message)])
    name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
    done = threading.Event()
    threading.Thread(target=keep_typing, args=(chat_id, done), daemon=True).start()
    text = None
    try:
        answered = ask_in_group(group_of(chat_id), sender["id"], name,
                                [{"role": "system", "content": TELEGRAM_NOTE}, *history, shown], is_own_words(message))
        text = answered["reply"]
    except GroupMemoryIsOff:
        if is_still_open(message):
            shut(chat_id)
        raise
    except (*NETWORK_ERRORS, KeyError) as error:
        log.error("group request failed: %s", error)
    finally:
        done.set()
    end_if_closed(message)
    if not may_be_sent(chat_id):
        return
    if text is None:
        reply(chat_id, GROUP_ANSWER_FAILED, reply_to=message["message_id"])
        return
    if not answered.get("keep_history"):
        group_histories.pop(key, None)
    elif group_histories.get(key) is history:
        group_histories[key] = trimmed([*history, asked, {"role": "assistant", "content": text}])
    deliver(message, text)


def may_be_sent(chat_id: int) -> bool:
    with turns_lock:
        if was_stopped_early(chat_id):
            return False
        under_way[chat_id] = SENDING
        return True


def handled_in_group(message: dict, me: dict, owner: int) -> bool:
    chat_id = message["chat"]["id"]
    if not is_in_a_group(message):
        return False
    is_the_owner = is_a_person(message) and message["from"]["id"] == owner
    if not is_the_owner and not (is_a_person(message) and has_group_memory(chat_id)):
        return True
    if is_the_owner and is_still_open(message):
        note_owner_here(chat_id)
    if not (prompt := prompt_for(message, me)):
        return False
    if not is_the_owner and not owner_is_here(chat_id, owner):
        return True
    try:
        with being_answered(chat_id):
            answer_in_group(message, prompt)
    except GroupMemoryIsOff:
        if is_the_owner:
            tell_the_owner_it_is_not_answered(chat_id, closings_before(message))
    return True


def check_groups(me: dict, owner: int | None) -> None:
    with groups_lock:
        on = groups_on()
        gone = groups_with_memory - set(on)
        groups_with_memory.update(on)
    for chat_id in map(chat_of, gone):
        shut(chat_id)
    for chat_id in map(chat_of, on):
        try:
            if (owner is None or owner_is_here(chat_id, owner)) and not is_member(chat_id, me["id"]):
                close_group(chat_id)
        except NETWORK_ERRORS as error:
            log.warning("couldn't check a group with group memory: %s", error)
    if owner is not None:
        go_on_in_the_groups(on, owner)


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
    if left and left["id"] == owner_id():
        close_group(message["chat"]["id"])


def handle_a_move_to_a_supergroup(message: dict) -> None:
    if message.get("migrate_to_chat_id"):
        close_group(message["chat"]["id"])


def is_from_the_owner(message: dict) -> bool:
    sender = (message.get("from") or {}).get("id")
    return sender is not None and sender == owner_id()


def is_stop_command(message: dict, me: dict) -> bool:
    return re.fullmatch(rf"/stop(@{me['username']})?", own_words_of(message), re.IGNORECASE) is not None


def stopped_an_answer(message: dict, me: dict) -> bool:
    chat_id = message["chat"]["id"]
    is_working = chat_id in running_turns or chat_id in under_way or chat_id in going_out
    if not is_working or not is_from_the_owner(message) or not is_vouched_for(message):
        return False
    if not is_stop_command(message, me) and not STOP_WORD.fullmatch(prompt_for(message, me) or ""):
        return False
    if line := stop_what_is_under_way(chat_id):
        reply_aside(chat_id, line, message["message_id"])
    return True


def group_command_in(message: dict, me: dict) -> re.Match | None:
    command = GROUP_COMMAND.fullmatch(own_words_of(message))
    is_for_this_bot = command and is_a_person(message) and (command["bot"] or me["username"]).lower() == me["username"].lower()
    return command if is_for_this_bot else None


def handle(message: dict, me: dict):
    message = with_its_closings(message)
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
        reply_aside(chat_id, "Paired. I'm Arty, and from now on I only listen to you.")
        return
    if command := group_command_in(message, me):
        if is_in_a_group(message):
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
        if not is_in_a_group(message) and any(kind in message for kind in UNREADABLE_KINDS):
            reply(chat_id, CANT_READ)
        return
    with being_answered(chat_id):
        answer_the_owner(message, prompt, me)


@contextlib.contextmanager
def being_answered(chat_id: int):
    with turns_lock:
        under_way[chat_id] = GETTING_READY
    try:
        yield
    finally:
        with turns_lock:
            under_way.pop(chat_id, None)


def answer_the_owner(message: dict, prompt: str, me: dict) -> None:
    chat_id = message["chat"]["id"]
    if "sticker" in message:
        prompt = f"{message['sticker'].get('emoji') or '🙂'} (sent as a sticker){' ' + prompt if prompt else ''}"
    content: str | list = prompt
    found = attachments_of(message)
    if found:
        if any(size > TELEGRAM_FILE_LIMIT for *_, size in found):
            reply(chat_id, "Telegram only lets me download files up to 20 MB. Send it through the Arty app instead.")
            return
        try:
            files = [(upload_to_brain(BRAIN_BASE, API_KEY, download_from_telegram(file_id), name, mime), name)
                     for file_id, name, mime, _ in found if not was_stopped_early(chat_id)]
        except (*NETWORK_ERRORS, KeyError) as error:
            log.error("couldn't pass %s on to Arty: %s", ", ".join(name for _, name, *_ in found), error)
            unheard.setdefault(chat_id, prompt)
            if not was_stopped_early(chat_id):
                reply(chat_id, FILE_FAILED)
            return
        content = [{"type": "text", "text": prompt or arty_bot.NO_WORDS},
                   *(as_file_part(brain_file, name, is_own_recording(message)) for brain_file, name in files)]
    history = histories[chat_id]
    passes_on = is_someone_elses(message) or is_only_a_quote(prompt)
    is_the_owners = is_vouched_for(message) and not passes_on
    is_early = bool(history) and message["message_id"] < last_shown.get(chat_id, 0)
    if is_early and is_the_owners and not found and arty_bot.is_only_a_yes(prompt):
        reply(chat_id, YES_TOO_EARLY, reply_to=message["message_id"])
        return
    asked = as_asked(content, message.get("date") or int(time.time()), is_the_owners,
                     is_early or answers_another(message, me["id"], history) or unheard.get(chat_id, prompt) != prompt)
    thinking = threading.Event()
    threading.Thread(target=keep_typing, args=(chat_id, thinking), daemon=True).start()
    try:
        answer = ask_brain([{"role": "system", "content": system_note(passes_on)}, *history, asked], chat_id)
        answer = send_made_files(chat_id, answer)
    finally:
        thinking.set()
    if was_stopped_early(chat_id):
        unheard.setdefault(chat_id, prompt)
        return
    if answer in NOT_ANSWERS:
        unheard.setdefault(chat_id, prompt)
        deliver(message, answer)
        return
    unheard.pop(chat_id, None)
    answered = {"role": "assistant", "content": answer, "time": int(time.time())}
    histories[chat_id] = trimmed(history + [as_history(asked, passes_on), answered])
    last_shown[chat_id] = NOT_SHOWN_YET
    last_shown[chat_id] = deliver(message, answer)


TYPING_EVERY_SECONDS = 4  # Telegram shows "typing…" for about 5 seconds per request


def keep_typing(chat_id: int, done: threading.Event):
    """Keeps "typing…" showing for as long as Arty takes to answer."""
    while not done.is_set():
        try:
            telegram("sendChatAction", chat_id=chat_id, action="typing")
        except (OSError, RuntimeError):
            pass
        done.wait(TYPING_EVERY_SECONDS)


def work_through(number: int, line: queue.Queue) -> None:
    send_owed(number)
    message_worker(line)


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
MOST_WAITING = 20
ALBUM_SECONDS = 1.5
ALBUM_FIELD = "album"
CLOSINGS_FIELD = "closings"
lines: dict[int, queue.Queue] = {}
lines_lock = threading.Lock()
told_too_many: set[tuple[int, int | None]] = set()
albums: dict[str, list[dict]] = {}
albums_lock = threading.Lock()
unanswered: list[list] = []
unanswered_lock = threading.Lock()


def line_of(message: dict) -> int:
    chat_id = message["chat"]["id"]
    is_answered_here = is_from_the_owner(message) or has_group_memory(chat_id)
    return chat_id if is_answered_here else EVERYONE_ELSE


def has_caption(message: dict) -> bool:
    return bool(message.get("caption"))


def as_one_message(parts: list[dict]) -> dict:
    first, *others = sorted(parts, key=lambda part: part["message_id"])
    caption, entities = "", []
    for part in filter(has_caption, (first, *others)):
        caption += "\n\n" if caption else ""
        entities += [{**entity, "offset": entity.get("offset", 0) + length(caption)} for entity in part.get("caption_entities") or []]
        caption += part["caption"]
    return {**first, **({"caption": caption, "caption_entities": entities} if caption else {}), ALBUM_FIELD: others}


def take_in(message: dict, me: dict) -> None:
    message = with_its_closings(message)
    album = message.get("media_group_id")
    if album is None or not is_from_the_owner(message):
        return put_in_line(message, me)
    with albums_lock:
        is_first = album not in albums
        albums.setdefault(album, []).append(message)
        if is_a_question_for_arty(message, me) and not any(map(is_noted, albums[album])):
            note_unanswered(message, is_waiting=True)
    if is_first:
        threading.Timer(ALBUM_SECONDS, finish_album, (album, me)).start()


def finish_album(album: str, me: dict) -> None:
    with albums_lock:
        parts = albums.pop(album)
    whole = as_one_message(parts)
    put_in_line(whole, me)
    for part in parts:
        if part["message_id"] != whole["message_id"]:
            note_unanswered(part, is_waiting=False)


def open_line(number: int) -> None:
    with lines_lock:
        if number not in lines:
            lines[number] = queue.Queue()
            threading.Thread(target=work_through, args=(number, lines[number]), name=f"messages-{number}", daemon=True).start()


def is_a_question_for_arty(message: dict, me: dict) -> bool:
    return prompt_for(message, me) is not None and group_command_in(message, me) is None


def senders_waiting(line: queue.Queue) -> list[int]:
    with line.mutex:
        waiting = list(line.queue)
    return [sender_of(message) for message, me in waiting if is_a_question_for_arty(message, me)]


def sender_of(message: dict) -> int | None:
    return (message.get("from") or {}).get("id")


def leave_out(message: dict) -> None:
    chat_id, place = message["chat"]["id"], (message["chat"]["id"], sender_of(message))
    forget_question(chat_id, message["message_id"])
    if place not in told_too_many or is_from_the_owner(message):
        told_too_many.add(place)
        reply_aside(chat_id, TOO_MANY_WAITING, message["message_id"])


def put_in_line(message: dict, me: dict) -> None:
    message = with_its_closings(message)
    number = line_of(message)
    open_line(number)
    is_question = is_a_question_for_arty(message, me)
    if is_question and number != EVERYONE_ELSE:
        waiting = senders_waiting(lines[number])
        if len(waiting) >= MOST_WAITING:
            return leave_out(message)
        if sender_of(message) not in waiting:
            told_too_many.discard((number, sender_of(message)))
    if is_question and is_from_the_owner(message):
        note_unanswered(message, is_waiting=True)
    lines[number].put((message, me))


def note_unanswered(message: dict, is_waiting: bool) -> None:
    chat_id, message_id = message["chat"]["id"], message["message_id"]
    if not is_waiting:
        return forget_question(chat_id, message_id)
    with unanswered_lock:
        if not is_noted(message):
            unanswered.append([chat_id, message_id, group_asked_in(message), has_group_memory(chat_id)])
            write_json(UNANSWERED_FILE, unanswered)


def is_noted(message: dict) -> bool:
    return [message["chat"]["id"], message["message_id"]] in [question[:2] for question in unanswered]


def forget_question(chat_id: int, message_id: int) -> None:
    forget_questions(lambda question: question[:2] == [chat_id, message_id])


def forget_questions(is_meant) -> bool:
    with unanswered_lock:
        left = [question for question in unanswered if not is_meant(question)]
        if left == unanswered:
            return False
        unanswered[:] = left
        write_json(UNANSWERED_FILE, unanswered)
        return True


def is_a_place(place) -> bool:
    return isinstance(place, list) and [type(number) for number in place] == [int, int]


def is_a_question(noted) -> bool:
    if not isinstance(noted, list) or len(noted) != 4 or not is_a_place(noted[:2]):
        return False
    return is_its_group(noted[2], noted[0]) and type(noted[3]) is bool


def saved_questions() -> list[list]:
    questions = saved_json(UNANSWERED_FILE)
    if questions is None:
        return []
    if not isinstance(questions, list) or not all(map(is_a_question, questions)):
        log.warning("%s is damaged, so it is dropped", UNANSWERED_FILE.name)
        return []
    return questions


def tell_about_the_restart() -> None:
    owed_places = [[answer["chat"], answer["message"]] for answer in (*cut_off_answers, *owed)]
    questions = [question for question in saved_questions() if question[:2] not in owed_places]
    in_groups = [line_to_send(chat_id, message_id, RESTARTED, group, had_memory)
                 for chat_id, message_id, group, had_memory in questions if group]
    if in_groups:
        with owed_lock:
            cut_off_answers.extend(in_groups)
            save_owed()
    forget_note(UNANSWERED_FILE)
    for chat_id, message_id, group, _ in questions:
        if not group:
            reply_aside(chat_id, RESTARTED, message_id)


def go_on_after_the_restart() -> None:
    remove_unfinished_notes()
    answers = saved_answers()
    with owed_lock:
        cut_off_answers[:] = [answer for answer in answers if answer["group"]]
        owed[:] = [told_if_lost(answer) for answer in answers if not answer["group"]]
        save_owed()
    chats = {answer["chat"] for answer in owed}
    tell_about_the_restart()
    for chat_id in chats:
        open_line(chat_id)


def is_known_to_be_open_or_closed(answer: dict, on: list[str], owner: int) -> bool:
    if answer["had_memory"] and answer["group"] not in on and may_still_go_out(answer):
        shut(answer["chat"])
    return owner_is_here(answer["chat"], owner) or not may_still_go_out(answer)


def go_on_in_the_groups(on: list[str], owner: int) -> None:
    known = [answer for answer in list(cut_off_answers) if is_known_to_be_open_or_closed(answer, on, owner)]
    if not known:
        return
    with owed_lock:
        cut_off_answers[:] = [answer for answer in cut_off_answers if answer not in known]
        owed.extend(map(told_if_lost, known))
        save_owed()
    for chat_id in {answer["chat"] for answer in known}:
        threading.Thread(target=send_owed, args=(chat_id,), name=f"kept-{chat_id}", daemon=True).start()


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
    keep_note(OFFSET_FILE, str(offset))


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
    go_on_after_the_restart()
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
                    handle_a_move_to_a_supergroup(update["message"])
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
