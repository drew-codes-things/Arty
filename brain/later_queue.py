import contextlib
import contextvars
import json
import logging
import re
import sqlite3
import threading
import time

import chat_switch
import confidence_check
import date_gap
import desktop_look
import check_in_chat
import coach_chat
import digest_chat
import engine_guard
import gpu_queue
import gpu_wait
import follow_ups
import held_actions
import made_things
import leak_guard
import memory_tidy
import mood_notes
import notify
import only_talks
import opener_chat
import passed_on
import person_memory
import quick
import schedules
import secret_scrub
import server_alerts
import store
import style
import turn_limits
import turns_taken
import weekly_recap
from api_support import ApiError, list_limit
import archive
from archive import message_text
from reply_rules import REMIND_REQUEST, VOICE_MODE, user_words

log = logging.getLogger("brain")

SCHEMA = """
CREATE TABLE IF NOT EXISTS later (
  id INTEGER PRIMARY KEY, message TEXT NOT NULL, context TEXT NOT NULL DEFAULT '[]', client TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', tools TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL,
  finished REAL
);
"""
SWITCH = "later_queue"
ASKED_COLUMN = "asked"
CHAT_COLUMN = "chat"
CONFIDENCE_COLUMN = "confidence"
SHARED_COLUMN = "shared"
FRONT_COLUMN = "front"
ADDED_COLUMNS = {ASKED_COLUMN: "REAL", CONFIDENCE_COLUMN: "INTEGER", CHAT_COLUMN: "TEXT NOT NULL DEFAULT ''",
                 SHARED_COLUMN: "INTEGER NOT NULL DEFAULT 0", FRONT_COLUMN: "REAL"}
DEFAULT_MOST = 10
LARGEST_MOST = 50
DEFAULT_EXPIRE_HOURS = 12
LONGEST_EXPIRE_HOURS = 72
HOUR = 3600
LATER_CLIENT = "later"
CONTEXT_MESSAGES = 6
CONTEXT_CHARS = 4000
MAX_MESSAGE_CHARS = 4000
FEWEST_WORDS = 4
DEFAULT_LISTED = 30
NOTICE_CHARS = 1500
NOTICE_QUESTION_CHARS = 200
WAITING, ANSWERING, DONE, FAILED, CANCELLED, EXPIRED = "waiting", "answering", "done", "failed", "cancelled", "expired"
STATES = (WAITING, ANSWERING, DONE, FAILED, CANCELLED, EXPIRED)
OFFER_TOOL, QUEUED_TOOL = "later_offer", "later_queued"
ANSWER_NOW, QUEUED_REPLY = "now", "reply"
OFFER_QUESTION = "Want me to get back to you when it's free?"
OFFER = ("{why}, so a reply would be slow{wait}. " + OFFER_QUESTION +
         " Say yes and I'll send you the answer when it's ready, or say now and I'll answer anyway.")
QUEUED = "OK, I'll get back to you on that when the GPU is free. The answer will come to your phone and show up in your chats."
QUEUED_BUSY = "{why}, so I'll get back to you on that when it's free. The answer will come to your phone and show up in your chats."
ALREADY_ANSWERED = "I got back to you on that already. The answer is under Answer later and in your chats."
FULL = "Answering later already has {most} questions waiting."
ANSWERED_TITLE = "Arty got back to you"
EXPIRED_TITLE = "Couldn't get back to you"
EXPIRED_MESSAGE = "The GPU stayed busy, so these weren't answered. Ask again if you still want them:\n{items}"
FAILED_TITLE = "Couldn't get back to you"
YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|please|go on|do that|later|that'?s fine|sounds good|get back to me)"
                 r"(?:[\s,]+(?:please|thanks|thank you|later|do that|get back to me|that'?s fine|sounds good))*\W*$", re.IGNORECASE)
NOW = re.compile(r"^\W*(?:no|nope|nah|now|answer (?:it |me )?now|just answer(?: it)?|right now|i'?ll wait|answer anyway)"
                 r"(?:[\s,]+(?:thanks|thank you|please|now|answer (?:it )?now|i'?ll wait))*\W*$", re.IGNORECASE)
BACKGROUND_ASK = re.compile(r"\b(?:no rush|no hurry|not urgent|whenever you(?:'re| are)? (?:free|can|get (?:a )?(?:chance|moment))|"
                            r"when you(?:'re| are| get)? (?:free|a chance|a moment)|get back to me|in your own time|"
                            r"when the gpu(?:'s| is) free)\b", re.IGNORECASE)
NEEDS_YOU_THERE = re.compile(r"\b(?:screen|camera|selfie|take an? (?:photo|picture)|(?:this|my|send (?:a|me|the)) (?:photo|picture)|"
                             r"right now|now|today at|tonight at|in \d+ (?:seconds?|secs?|minutes?|mins?)|timer|alarm|"
                             r"quiz|test me|flashcards?|where am i|my location|volume)\b", re.IGNORECASE)
REQUEST_START = (r"(?:^\W*|[,.;:!?]\s*|\b(?:and|then|but|also|please|just|so)\s+|\b(?:can|could|would|will) you\s+(?:please\s+)?"
                 r"(?:just\s+)?|\bi(?:'d| would)? (?:want|need|like) you to\s+|\bi'?d like you to\s+)(?:(?:hey|hi) arty,?\s*)?"
                 r"(?:please\s+)?")
ALWAYS_ACTIONS = (r"add|delete|remove|cancel|clear|wipe|send|email|e-mail|text|message|ping|save|remember|forget|reply|share|"
                  r"upload|rename|reschedule|unsubscribe|subscribe|archive|mark|tick|undo|wake|remind|schedule|invite|bin|"
                  r"ditch|drop|pop|call|ring|post|buy|pay|transfer|install|download|restore|empty|mute|unmute|stop|"
                  r"get rid of|fire off|decline|accept|reserve|rebook|restart|reboot|shut down|shutdown|power (?:off|down)|kill|"
                  r"forward|unload|load|tidy|sort out|clean up|clear out")
TARGET_ACTIONS = r"make|change|set|order|book|run|turn|start|open|close|play|pause|move|update|put|create|note|edit|switch|write"
TARGETS = (r"list|lists|note|notes|reminders?|calendar|diary|meetings?|appointments?|events?|emails?|messages?|timers?|alarms?|"
           r"schedules?|tasks?|jobs?|memory|table|booking|flights?|hotel|taxi|tickets?|music|songs?|playlist|lights?|heating|"
           r"desktop|pc|computer|alerts?|recaps?|briefing|deadlines?|folders?|files?|documents?|drive|server|spreadsheet|card|"
           r"deck|backup|model")
CHANGE_OR_SEND = re.compile(rf"{REQUEST_START}(?:(?:{ALWAYS_ACTIONS})\b|(?:{TARGET_ACTIONS})\b(?:\W+\w+){{0,5}}?\W+(?:{TARGETS})\b|"
                            r"(?:tell|let|ask) (?!me\b|us\b|you\b)\w+)", re.IGNORECASE)
LATER_READ_TOOLS = frozenset({"calculate", "clock_maths", "convert_currency", "convert_units", "currency_facts", "date_facts",
                              "date_maths", "place_time", "weather", "work_out", "security_reference", "read_web_page", "check_price", "calendar_events",
                              "calendar_app_events", "deadlines_show", "list_show", "list_scheduled", "note_search",
                              "recall_conversations", "research__web_search", "research__read_document", "research__search_library",
                              "fetch__fetch", "memory__read_graph", "memory__search_nodes", "memory__open_nodes"})
LATER_NOTE = ("(answering later) The user asked this earlier and isn't here now. You can only look things up. If answering "
              "needs anything done (sending, adding, changing, deleting, booking, starting something), don't try: say what you "
              "would do and ask the user to say yes in chat.")
NOT_RUN_LATER = ("Not run: answering later can only look things up. Tell the user what you would do and ask them to say yes "
                 "in chat.")
NEEDS_DOING = ("This needs me to do something, and answering later only looks things up, so I haven't done it. Ask me again in "
               "chat when you want it done.")

_offers_off: contextvars.ContextVar = contextvars.ContextVar("later_offers_off", default=False)
claim_lock = threading.Lock()


class QueueFull(Exception):
    pass


class AnsweredAlready(Exception):
    pass


def init():
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)
        present = {row["name"] for row in connection.execute("PRAGMA table_info(later)")}
        for column, kind in ADDED_COLUMNS.items():
            if column not in present:
                connection.execute(f"ALTER TABLE later ADD COLUMN {column} {kind}")


def setting(config: dict) -> dict:
    value = config.get(SWITCH, {})
    return value if isinstance(value, dict) else {}


def is_switched_on(config: dict) -> bool:
    return config.get(SWITCH, True) is not False and setting(config).get("enabled", True) is not False


def bounded_number(value, default: int, largest: int) -> int:
    valid = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= largest
    return value if valid else default


def most_waiting(config: dict) -> int:
    return bounded_number(setting(config).get("most"), DEFAULT_MOST, LARGEST_MOST)


def expiry_seconds(config: dict) -> int:
    return bounded_number(setting(config).get("expire_hours"), DEFAULT_EXPIRE_HOURS, LONGEST_EXPIRE_HOURS) * HOUR


def has_attachment(message: dict) -> bool:
    content = message.get("content")
    return bool(message.get("images")) or (isinstance(content, list) and any(
        isinstance(part, dict) and part.get("type") not in (None, "text") for part in content))


def why_not_queued(said: str, last_user: dict | None, client_system: str) -> str | None:
    if VOICE_MODE in client_system:
        return "a spoken request is answered while you're there"
    if last_user is not None and has_attachment(last_user):
        return "a request with a file or picture is answered while you're there"
    if len(said.split()) < FEWEST_WORDS or len(said) > MAX_MESSAGE_CHARS:
        return f"the message must be {FEWEST_WORDS} words to {MAX_MESSAGE_CHARS} characters"
    if needs_doing(said):
        return "it needs doing now or needs you there"
    return None


def needs_doing(said: str) -> bool:
    return any(pattern.search(said) for pattern in (REMIND_REQUEST, NEEDS_YOU_THERE, CHANGE_OR_SEND)) or \
        held_actions.is_undo_request(said) or starts_a_quick_change(said)


def starts_a_quick_change(said: str) -> bool:
    plain = said.strip()
    return any((
        chat_switch.chosen(plain, weekly_recap.TURN_ON, weekly_recap.TURN_OFF) is not None,
        chat_switch.chosen(plain, server_alerts.TURN_ON, server_alerts.TURN_OFF) is not None,
        bool(server_alerts.ASKED_FOR_HELD.match(plain)),
        bool(weekly_recap.DONT_SEND.match(plain)),
        mood_notes.is_a_request(plain), bool(follow_ups.STOP_ASKING.match(plain)),
        desktop_look.is_request(plain), bool(desktop_look.GRANT.search(plain) or desktop_look.REVOKE.search(plain)),
        digest_chat.is_request(plain), check_in_chat.is_request(plain), coach_chat.is_request(plain), opener_chat.is_request(plain), style.is_learn_request(plain), memory_tidy.is_restore_request(plain),
        quick.list_add(plain) is not None, quick.calendar_add(plain) is not None, bool(schedules.CANCEL_REMINDER.match(plain)),
    ))


def is_read_tool(name: str) -> bool:
    return name in LATER_READ_TOOLS


def conversation_context(messages: list) -> list[dict]:
    earlier = [{"role": message["role"], "content": message_text(message)} for message in messages
               if message.get("role") in ("user", "assistant") and message_text(message).strip()]
    kept, size = [], 0
    for message in reversed(earlier[-CONTEXT_MESSAGES:]):
        size += len(message["content"])
        if size > CONTEXT_CHARS:
            break
        kept.insert(0, message)
    return kept


def public(row) -> dict:
    return {"id": row["id"], "message": passed_on.worded_for_the_owner(row["message"]), "status": row["status"],
            "answer": row["answer"] or None, "tools_used": json.loads(row["tools"] or "[]"), "client": row["client"], "created": row["created"],
            "finished": row["finished"]}


def row_seen_by(connection, item_id: int, viewer: str | None):
    seen, values = made_things.seen_by("later", viewer)
    return connection.execute(f"SELECT * FROM later WHERE id = ? AND {seen}", (item_id, *values)).fetchone()


def get(item_id: int, viewer: str | None = made_things.EVERYONE) -> dict | None:
    with store.connect() as connection:
        row = row_seen_by(connection, item_id, viewer)
    return public(row) if row is not None else None


def waiting_count(viewer: str | None = made_things.EVERYONE) -> int:
    seen, values = made_things.seen_by("later", viewer)
    with store.connect() as connection:
        return connection.execute(f"SELECT COUNT(*) FROM later WHERE status IN (?, ?) AND {seen}", (WAITING, ANSWERING, *values)).fetchone()[0]


def is_full(config: dict) -> bool:
    try:
        return waiting_count() >= most_waiting(config)
    except sqlite3.Error as error:
        log.warning("couldn't read the answer-later queue, so this message is answered straight away: %s", error)
        return True


def stricter_confidence(kept: int | None, asked: int | None) -> int | None:
    return max((value for value in (kept, asked) if value is not None), default=None)


def with_stricter_rules(connection, row, asked: int | None, shared: bool):
    wanted = stricter_confidence(row[CONFIDENCE_COLUMN], asked), int(shared or row[SHARED_COLUMN])
    if wanted == (row[CONFIDENCE_COLUMN], row[SHARED_COLUMN]):
        return row
    connection.execute(f"UPDATE later SET {CONFIDENCE_COLUMN} = ?, {SHARED_COLUMN} = ? WHERE id = ?", (*wanted, row["id"]))
    return connection.execute("SELECT * FROM later WHERE id = ?", (row["id"],)).fetchone()


def add(config: dict, message: str, context: list[dict], client: str, asked: float | None = None,
        confidence: int | None = None, shared: bool = False, only_once: bool = False) -> tuple[dict, bool]:
    own, values = made_things.seen_by("later", made_things.current())
    with store.write_lock, store.connect() as connection:
        if only_once and is_answered_already(connection, message, asked):
            raise AnsweredAlready(ALREADY_ANSWERED)
        same = connection.execute(f"SELECT * FROM later WHERE message = ? AND status IN (?, ?) AND {own} ORDER BY id LIMIT 1",
                                  (message, WAITING, ANSWERING, *values)).fetchone()
        if same is not None:
            log.info("that message is already waiting to be answered later (%s)", same["id"])
            return public(with_stricter_rules(connection, same, confidence, shared)), False
        waiting = connection.execute("SELECT COUNT(*) FROM later WHERE status IN (?, ?)", (WAITING, ANSWERING)).fetchone()[0]
        if waiting >= most_waiting(config):
            raise QueueFull(FULL.format(most=most_waiting(config)))
        cursor = connection.execute(
            f"INSERT INTO later (message, context, client, status, created, {ASKED_COLUMN}, {CONFIDENCE_COLUMN}, {CHAT_COLUMN}, {SHARED_COLUMN}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message, json.dumps(context, ensure_ascii=False), client[:32], WAITING, time.time(), asked, confidence,
             archive.current_chat.get(), int(shared)))
        made_things.note(connection, "later")
        row = connection.execute("SELECT * FROM later WHERE id = ?", (cursor.lastrowid,)).fetchone()
    log.info("queued a message to answer when the GPU is free (%s)", row["id"])
    return public(row), True


def is_answered_already(connection: sqlite3.Connection, message: str, asked: float | None) -> bool:
    own, values = made_things.seen_by("later", made_things.current())
    return asked is not None and connection.execute(
        f"SELECT 1 FROM later WHERE message = ? AND {ASKED_COLUMN} = ? AND {CHAT_COLUMN} = ? AND status = ? AND {own} LIMIT 1",
        (message, asked, archive.current_chat.get(), DONE, *values)).fetchone() is not None


def is_answering_for_chat(chat_key: str) -> bool:
    with store.connect() as connection:
        return connection.execute("SELECT 1 FROM later WHERE chat = ? AND status = ? LIMIT 1", (chat_key, ANSWERING)).fetchone() is not None


def cancel_for_chat(chat_key: str) -> int:
    if not chat_key:
        return 0
    with store.write_lock, store.connect() as connection:
        return connection.execute("UPDATE later SET status = ?, finished = ? WHERE chat = ? AND status = ?",
                                  (CANCELLED, time.time(), chat_key, WAITING)).rowcount


def listed(query: dict, viewer: str | None = made_things.EVERYONE) -> dict:
    limit = list_limit(query, DEFAULT_LISTED)
    wanted = (query.get("status") or [""])[0]
    if wanted and wanted not in STATES:
        raise ApiError(400, f"status must be one of {', '.join(STATES)}")
    where, values = made_things.seen_by("later", viewer)
    if wanted:
        where, values = f"{where} AND status = ?", (*values, wanted)
    with store.connect() as connection:
        rows = connection.execute(f"SELECT * FROM later WHERE {where} ORDER BY id DESC LIMIT ?", (*values, limit)).fetchall()
    return {"items": gpu_queue.with_places(gpu_queue.LATER, [public(row) for row in rows]), "waiting": waiting_count(viewer)}


def waiting_items(chat_key: str | None = None) -> list[dict]:
    with store.connect() as connection:
        rows = connection.execute("SELECT * FROM later WHERE status = ? ORDER BY id", (WAITING,)).fetchall()
    return [public(row) for row in rows if chat_key is None or (chat_key and row[CHAT_COLUMN] == chat_key)]


def move_to_front(item_id: int, viewer: str | None = made_things.EVERYONE) -> tuple[int, dict]:
    if get(item_id, viewer) is None:
        return 404, {"error": {"message": "not found"}}
    with store.write_lock, store.connect() as connection:
        moved = connection.execute(f"UPDATE later SET {FRONT_COLUMN} = ? WHERE id = ? AND status = ?",
                                   (time.time(), item_id, WAITING)).rowcount
    item = get(item_id)
    if not moved:
        return 409, {"error": {"message": f"only a waiting question can move: it is {item['status']}"}}
    return 200, gpu_queue.with_place(gpu_queue.LATER, item)


def cancel(item_id: int, viewer: str | None = made_things.EVERYONE) -> tuple[int, dict]:
    with store.write_lock, store.connect() as connection:
        row = row_seen_by(connection, item_id, viewer)
        if row is None:
            return 404, {"error": {"message": "not found"}}
        if row["status"] not in (WAITING, CANCELLED):
            return 409, {"error": {"message": f"too late to cancel: it is {row['status']}"}}
        connection.execute("UPDATE later SET status = ?, finished = COALESCE(finished, ?) WHERE id = ?",
                           (CANCELLED, time.time(), item_id))
        row = connection.execute("SELECT * FROM later WHERE id = ?", (item_id,)).fetchone()
    return 200, public(row)


def queued_from_app(config: dict, body: dict) -> tuple[int, dict]:
    if not is_switched_on(config):
        raise ApiError(403, "Answering later is switched off in brain.json (\"later_queue\": false).")
    message = body.get("message")
    if not isinstance(message, str):
        raise ApiError(400, "message must be text")
    context = body.get("context", [])
    valid_context = isinstance(context, list) and all(
        isinstance(item, dict) and item.get("role") in ("user", "assistant") and isinstance(item.get("content"), str) for item in context)
    if not valid_context:
        raise ApiError(400, "context must be a list of {role: user or assistant, content: text}")
    if reason := why_not_queued(message, None, ""):
        raise ApiError(400, f"can't answer this later: {reason}")
    client = body.get("client", "")
    try:
        item, is_new = add(config, message.strip(), conversation_context(context), client if isinstance(client, str) else "",
                           confidence=confidence_check.requested(body))
    except QueueFull as full:
        raise ApiError(409, str(full)) from full
    return (201 if is_new else 200), gpu_queue.with_place(gpu_queue.LATER, item)


@contextlib.contextmanager
def offers_off(off: bool = True):
    token = _offers_off.set(off)
    try:
        yield
    finally:
        _offers_off.reset(token)


def is_offer(message: dict) -> bool:
    return message.get("role") == "assistant" and OFFER_QUESTION in message_text(message)


def offered_before(messages: list) -> bool:
    return any(is_offer(message) for message in messages)


def wait_words(config: dict) -> str:
    found = gpu_wait.estimate(config)
    return f" ({found['estimate']} right now)" if found["estimate"] else ""


def offer_reply(config: dict, said: str, messages: list, client: str, client_system: str) -> str | None:
    if _offers_off.get() or client == LATER_CLIENT or not messages or messages[-1].get("role") != "user":
        return None
    if not is_switched_on(config) or offered_before(messages):
        return None
    last_user = next((message for message in reversed(messages) if message.get("role") == "user"), None)
    if why_not_queued(said, last_user, client_system) is not None:
        return None
    busy = gpu_wait.busy_check.known()
    if busy is None or is_full(config):
        return None
    background_ask = bool(BACKGROUND_ASK.search(said))
    why = busy.words[0].upper() + busy.words[1:]
    if not background_ask:
        return OFFER.format(why=why, wait=wait_words(config))
    turns_taken.code_may_change()
    try:
        add(config, passed_on.kept_words(config, said), conversation_context(messages[:-1]), client,
            confidence=confidence_check.threshold(), shared=person_memory.is_shared_place(messages))
    except QueueFull:
        turns_taken.code_changed()
        log.info("the answer-later queue filled up just now, so this message is answered straight away")
        return None
    return QUEUED_BUSY.format(why=why)


def follows_an_offer(messages: list) -> bool:
    return len(messages) >= 3 and messages[-1].get("role") == "user" and is_offer(messages[-2]) and messages[-3].get("role") == "user"


def after_offer(config: dict, messages: list, client: str, said: str, asked: float | None = None,
                confidence: int | None = None) -> tuple[str, object] | None:
    if not follows_an_offer(messages) or not is_switched_on(config) or person_memory.passes_on_other_words(messages):
        return None
    if NOW.match(said) or ((turn_limits.is_private() or turn_limits.test_mark()) and YES.match(said)):
        return ANSWER_NOW, messages[:-2]
    if not YES.match(said):
        return None
    question = user_words(message_text(messages[-3]), client)
    turns_taken.code_may_change()
    try:
        add(config, question, conversation_context(messages[:-3]), client, asked,
            confidence, person_memory.is_shared_place(messages), only_once=True)
    except AnsweredAlready:
        turns_taken.code_changed()
        return QUEUED_REPLY, ALREADY_ANSWERED
    except QueueFull:
        turns_taken.code_changed()
        log.info("the answer-later queue filled up after the offer, so the question is answered now")
        return ANSWER_NOW, messages[:-2]
    return QUEUED_REPLY, QUEUED


def claim_next() -> dict | None:
    with claim_lock, store.write_lock, store.connect() as connection:
        row = connection.execute(f"SELECT * FROM later WHERE status = ? ORDER BY {FRONT_COLUMN} IS NULL, {FRONT_COLUMN} DESC, created, id LIMIT 1",
                                 (WAITING,)).fetchone()
        if row is None:
            return None
        connection.execute("UPDATE later SET status = ? WHERE id = ?", (ANSWERING, row["id"]))
    return dict(row)


def with_whole_characters(text: str) -> str:
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def finish(item_id: int, status: str, answer: str = "", tools: list | None = None):
    whole = with_whole_characters(answer)
    kept = leak_guard.saying_what_was_left_out(secret_scrub.scrubbed_for_the_owner(whole), whole)
    with store.write_lock, store.connect() as connection:
        connection.execute("UPDATE later SET status = ?, answer = ?, tools = ?, finished = ? WHERE id = ?",
                           (status, kept, json.dumps(tools or []), time.time(), item_id))


def shortened(text: str, most: int) -> str:
    plain = " ".join(text.split())
    return plain if len(plain) <= most else plain[:most].rstrip() + "..."


def asked_words(message: str) -> str:
    worded = shortened(passed_on.worded_for_the_owner(message), NOTICE_QUESTION_CHARS)
    return worded if passed_on.is_quoted(message) else f"You asked: {worded}"


def answer_one(item: dict, run_turn) -> str:
    if needs_doing(item["message"]):
        log.info("queued message %s asks for something to be done; not run while the user is away", item["id"])
        return delivered(item, NEEDS_DOING, [])
    notes = "\n\n".join([LATER_NOTE, *([person_memory.SHARED_PLACE_NOTE] if item.get(SHARED_COLUMN) else [])])
    try:
        messages = [{"role": "system", "content": notes}, *json.loads(item["context"] or "[]"),
                    {"role": "user", "content": item["message"], date_gap.TIME_FIELD: item.get(ASKED_COLUMN) or item["created"]}]
        with offers_off(), archive.in_chat(item.get(CHAT_COLUMN) or ""), leak_guard.noting_what_is_read() as read:
            answer, tools_used, _, client_calls = engine_guard.run_background(run_turn, messages, is_a_question=True, client=LATER_CLIENT,
                                                                              confidence=item.get(CONFIDENCE_COLUMN))
    except Exception as error:  # noqa: BLE001
        log.exception("couldn't answer queued message %s", item["id"])
        finish(item["id"], FAILED, f"{type(error).__name__}: {secret_scrub.error_text(error)}")
        notify.send(FAILED_TITLE, f"{asked_words(item['message'])}\n\nIt went wrong while answering, so ask again.",
                    category=notify.ARTY)
        return FAILED
    if client_calls:
        answer = answer or "That needs one of your apps open, so ask again in the app."
    owners_words = [] if item.get(SHARED_COLUMN) else [*leak_guard.words_given_here(messages), *read]
    with secret_scrub.may_show(owners_words):
        return delivered(item, answer, tools_used)


def delivered(item: dict, answer: str, tools_used: list) -> str:
    answer = only_talks.without_the_line(answer)
    finish(item["id"], DONE, answer, tools_used)
    notify.send(ANSWERED_TITLE, f"{asked_words(item['message'])}\n\n{shortened(with_whole_characters(answer), NOTICE_CHARS)}",
                category=notify.ARTY)
    log.info("answered queued message %s", item["id"])
    return DONE


def expire_old(config: dict, now: float | None = None) -> int:
    cutoff = (now or time.time()) - expiry_seconds(config)
    with store.write_lock, store.connect() as connection:
        rows = connection.execute("SELECT * FROM later WHERE status = ? AND created < ? ORDER BY id", (WAITING, cutoff)).fetchall()
        connection.executemany("UPDATE later SET status = ?, finished = ? WHERE id = ?",
                               [(EXPIRED, time.time(), row["id"]) for row in rows])
    if rows:
        items = "\n".join(f"- {shortened(passed_on.worded_for_the_owner(row['message']), 200)}" for row in rows)
        notify.send(EXPIRED_TITLE, EXPIRED_MESSAGE.format(items=items), category=notify.ARTY)
        log.info("%d queued message(s) expired before the GPU was free", len(rows))
    return len(rows)


def put_back_unanswered() -> int:
    with store.write_lock, store.connect() as connection:
        return connection.execute("UPDATE later SET status = ? WHERE status = ?", (WAITING, ANSWERING)).rowcount


def step(config: dict, run_turn, is_chatting) -> str | None:
    expire_old(config)
    if not is_switched_on(config) or is_chatting() or gpu_wait.busy_check.refresh(config) is not None:
        return None
    item = claim_next()
    if item is None:
        return None
    with gpu_queue.worker.busy_with(gpu_queue.LATER, lambda: (get(item["id"]) or {}).get("status") == DONE):
        return answer_one(item, run_turn)


def take_turn(config: dict, run_turn, is_chatting) -> bool:
    if gpu_queue.held_reason() is not None:
        expire_old(config)
        return False
    return step(config, run_turn, is_chatting) is not None
