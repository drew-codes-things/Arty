import logging
import re
import sqlite3
import threading
import time

import allow_cards
import devices
import group_memory
import notify
import store
from api_support import ApiError, client_name
from steering import task_links

log = logging.getLogger("brain.guests")

SCHEMA = """
CREATE TABLE IF NOT EXISTS guest_people (
  person TEXT PRIMARY KEY,
  state TEXT NOT NULL,
  task_id INTEGER,
  asked REAL NOT NULL,
  expires REAL NOT NULL,
  was_denied INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS guest_codes (
  person TEXT NOT NULL,
  made REAL NOT NULL
);
"""
SOURCE = "guest pairing"
CARD_TOOL = "pair_guest"
PLACES = {"whatsapp": "WhatsApp"}
PERSON_IDS = {client: re.compile(rf"{client}:[0-9]{{6,20}}") for client in PLACES}
WAITING, APPROVED, DENIED, LIMITED, EXPECTED = "waiting", "approved", "denied", "limited", "expected"
RUNNING_OUT = (WAITING, EXPECTED)
CODE_LASTS_SECONDS = 3600
DAY_SECONDS = 24 * 3600
MOST_CODES_PER_PERSON = 3
MOST_CODES_PER_DAY = 10
KEPT_FOR_NEW_PEOPLE = 5
MOST_WAITING = 3
SHOWN_DIGITS = 4
NEEDS_BOT_KEY = "only the chat bots, with Arty's own key, can ask for or remove a guest"
NOT_A_GUEST_CLIENT = f"client must be one of {', '.join(PLACES)}"
BAD_PERSON = "person must be the platform and the person's own id"
NOT_A_GUEST = "this person is not an approved guest"
TITLE = "Let someone on {place} chat with Arty as a guest"
CARD_TEXT = ("Someone writing to Arty on {place} (number ending {ending}) asks to be a guest. Their pairing code is {code}. "
             "Allow this only if a person you know has just given you this code. A guest gets no tools, none of your memory and nothing "
             "about you. Nothing they have written so far was read or kept.")
APPROVED_RESULT = "They are a guest now and can write to Arty."
DENIED_RESULT = "They are not a guest, and Arty stays silent when they write."
GONE_RESULT = "Nothing was changed: that request was no longer open."
_deciding = threading.Lock()


def _connection() -> sqlite3.Connection:
    connection = store.connect()
    connection.executescript(SCHEMA)
    return connection


def init() -> None:
    with store.write_lock, _connection() as connection:
        if "was_denied" not in {row["name"] for row in connection.execute("PRAGMA table_info(guest_people)")}:
            connection.execute("ALTER TABLE guest_people ADD COLUMN was_denied INTEGER NOT NULL DEFAULT 0")


def person_of(body: dict) -> str:
    client, person = client_name(body), body.get("person")
    if client not in PLACES:
        raise ApiError(400, NOT_A_GUEST_CLIENT)
    if not isinstance(person, str) or not PERSON_IDS[client].fullmatch(person):
        raise ApiError(400, BAD_PERSON)
    return person


def is_guest_chat(place: str) -> bool:
    return place.partition(":")[0] in PLACES


def _row(person: str) -> dict | None:
    with _connection() as connection:
        row = connection.execute("SELECT * FROM guest_people WHERE person = ?", (person,)).fetchone()
        return dict(row) if row else None


def _state(row: dict | sqlite3.Row | None, now: float) -> str | None:
    if row is None:
        return None
    has_run_out = row["state"] in RUNNING_OUT and row["expires"] <= now
    return (DENIED if row["was_denied"] else None) if has_run_out else row["state"]


def is_approved(person: str) -> bool:
    return _state(_row(person), time.time()) == APPROVED


def _is_over_a_limit(connection: sqlite3.Connection, person: str, now: float) -> bool:
    connection.execute("DELETE FROM guest_codes WHERE made < ?", (now - DAY_SECONDS,))
    connection.execute("DELETE FROM guest_people WHERE state IN (?, ?) AND expires <= ? AND NOT was_denied", (*RUNNING_OUT, now))
    waiting = connection.execute("SELECT COUNT(*) FROM guest_people WHERE state = ? AND expires > ?", (WAITING, now)).fetchone()[0]
    theirs = connection.execute("SELECT COUNT(*) FROM guest_codes WHERE person = ?", (person,)).fetchone()[0]
    everyones = connection.execute("SELECT COUNT(*) FROM guest_codes").fetchone()[0]
    open_to_them = MOST_CODES_PER_DAY - (KEPT_FOR_NEW_PEOPLE if theirs else 0)
    return waiting >= MOST_WAITING or theirs >= MOST_CODES_PER_PERSON or everyones >= open_to_them


def _put(connection: sqlite3.Connection, person: str, state: str, now: float, lasts_seconds: int) -> None:
    connection.execute("INSERT INTO guest_people (person, state, asked, expires) VALUES (?, ?, ?, ?) ON CONFLICT (person) DO UPDATE SET "
                       "was_denied = was_denied OR state = ?, state = excluded.state, task_id = NULL, asked = excluded.asked, "
                       "expires = excluded.expires", (person, state, now, now + lasts_seconds, DENIED))


def _start_waiting(person: str, now: float, is_expected: bool) -> bool:
    with store.write_lock, _connection() as connection:
        if not is_expected:
            if _is_over_a_limit(connection, person, now):
                return False
            connection.execute("INSERT INTO guest_codes (person, made) VALUES (?, ?)", (person, now))
        _put(connection, person, WAITING, now, CODE_LASTS_SECONDS)
        return True


def _raise_card(person: str, code: str) -> None:
    place = PLACES[person.partition(":")[0]]
    message = CARD_TEXT.format(place=place, ending=person[-SHOWN_DIGITS:], code=code)
    task = store.create_task(TITLE.format(place=place), message, SOURCE)
    with store.write_lock, _connection() as connection:
        connection.execute("UPDATE guest_people SET task_id = ? WHERE person = ?", (task["id"], person))
    allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": message, "call": {"name": CARD_TOOL}},
                                  lasts_seconds=CODE_LASTS_SECONDS, status="waiting")
    buttons = task_links(store.get_task(task["id"]), [("Allow", "approve"), ("Deny", "deny")])
    notify.send(f"Arty: someone on {place} asks to be a guest", message, buttons, category=notify.APPROVALS)


def ask(person: str) -> dict:
    with _deciding:
        now = time.time()
        state = _state(_row(person), now)
        if state not in (None, EXPECTED):
            return {"state": state}
        if not _start_waiting(person, now, is_expected=state == EXPECTED):
            log.info("no pairing code for a number ending %s: over a limit", person[-SHOWN_DIGITS:])
            return {"state": LIMITED}
        code = devices.new_user_code()
        _raise_card(person, code)
    log.info("made a pairing code for a number ending %s", person[-SHOWN_DIGITS:])
    return {"state": WAITING, "code": code, "lasts_seconds": CODE_LASTS_SECONDS}


def expect(person: str) -> dict:
    with _deciding:
        now = time.time()
        state = _state(_row(person), now)
        if state in (APPROVED, WAITING):
            return {"state": state}
        with store.write_lock, _connection() as connection:
            _put(connection, person, EXPECTED, now, DAY_SECONDS)
    return {"state": EXPECTED, "lasts_seconds": DAY_SECONDS}


def _decide(task_id: int, is_allowed: bool) -> str:
    with _deciding:
        with _connection() as connection:
            row = connection.execute("SELECT * FROM guest_people WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            return GONE_RESULT
        if row["state"] == WAITING:
            if is_allowed:
                group_memory.switch(row["person"], True)
            with store.write_lock, _connection() as connection:
                connection.execute("UPDATE guest_people SET state = ? WHERE task_id = ?", (APPROVED if is_allowed else DENIED, task_id))
        return APPROVED_RESULT if is_allowed else DENIED_RESULT


def settle(task: dict) -> None:
    decision = (task["waiting"] or {}).get("decision")
    if decision is None:
        return
    store.update_task(task["id"], status="done", waiting=None, result=_decide(task["id"], decision == "approve"))


def remove(person: str) -> bool:
    with _deciding:
        with store.write_lock, _connection() as connection:
            is_removed = connection.execute("DELETE FROM guest_people WHERE person = ?", (person,)).rowcount > 0
        group_memory.switch(person, False)
        return is_removed


def listed() -> list[dict]:
    now = time.time()
    with _connection() as connection:
        rows = connection.execute("SELECT * FROM guest_people ORDER BY asked").fetchall()
    return [{"person": row["person"], "state": state, "asked": row["asked"]} for row in rows if (state := _state(row, now)) is not None]


def answer(method: str, rest: list[str], body: dict | None = None) -> tuple[int, object]:
    if method == "GET" and not rest:
        return 200, {"guests": listed()}
    if method == "POST" and rest == ["ask"]:
        return 200, ask(person_of(body or {}))
    if method == "POST" and rest == ["expect"]:
        return 200, expect(person_of(body or {}))
    if method == "POST" and rest == ["remove"]:
        return 200, {"removed": remove(person_of(body or {}))}
    raise ApiError(404, "not found")
