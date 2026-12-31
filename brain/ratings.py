import hashlib
import json
import re
import time

import held_actions
import made_things
import only_talks
import secret_scrub
import store
from api_support import ApiError, list_limit
from archive import archive_records, is_from_a_remote_model
from memory_facts import SECRET_PATTERN

SCHEMA = """
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY, turn_key TEXT NOT NULL UNIQUE, turn_time TEXT NOT NULL, user TEXT NOT NULL, assistant TEXT NOT NULL,
  tools TEXT NOT NULL DEFAULT '[]', model TEXT NOT NULL DEFAULT '', rating TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  client TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
);
"""
UP = "up"
DOWN = "down"
RATINGS = (UP, DOWN)
SWITCH = "ratings"
MAX_NOTE_CHARS = 500
MAX_TEXT_CHARS = 200_000
MAX_CLIENT_CHARS = 32
ARCHIVE_SEARCHED = 5000
DEFAULT_LISTED = 30
EXPORT_SOURCE = "arty-rated"
PRIVATE_REFUSAL = "Ratings from private or incognito chats aren't kept."
EXPORT_NEEDS_MAIN_KEY = "Exporting rated replies needs the main key, not a device key."
SWITCHED_OFF = "Rating replies is switched off in brain.json (\"ratings\": false)."
NOT_IN_HISTORY = "That reply isn't in Arty's history, so it can't be rated."
SECRET_LOOKING = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk|pk|rk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{16,}|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b|\b(?:\d[ -]?){13,19}\b")
private_model_lists: list = []


def init():
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)


def is_switched_on(config: dict) -> bool:
    return config.get(SWITCH, True) is not False


def folded(text) -> str:
    return " ".join(str(text or "").split())


def private_models() -> set[str]:
    return {name for listed in private_model_lists for name in listed()}


def is_private_record(record: dict) -> bool:
    return str(record.get("model") or "") in private_models()


def holds_a_secret(*texts) -> bool:
    return any(SECRET_PATTERN.search(text or "") or SECRET_LOOKING.search(text or "") for text in texts)


def text_of(body: dict, field: str, required: bool, limit: int) -> str:
    value = body.get(field)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise ApiError(400, f"{field} must be text" if required else f"{field} must be text when given")
    if len(value) > limit:
        raise ApiError(400, f"{field} can be at most {limit} characters")
    return value


def saved_words(text: str) -> str:
    return folded(secret_scrub.scrubbed_for_saving(text))


def rated_turn(config: dict, reply: str, message: str) -> dict | None:
    wanted_reply, wanted_message = saved_words(held_actions.without_undo_note(only_talks.without_the_line(reply))), saved_words(message)
    first = None
    for _, record in zip(range(ARCHIVE_SEARCHED), archive_records(config)):
        if saved_words(record["assistant"]) != wanted_reply:
            continue
        if not wanted_message or saved_words(record["user"]) == wanted_message:
            return record
        first = first or record
    return first


def turn_key(record: dict) -> str:
    return hashlib.sha256(json.dumps([record["time"], record["user"], record["assistant"]]).encode()).hexdigest()


def rate(config: dict, body: dict) -> tuple[int, dict]:
    if body.get("private") is True or body.get("incognito") is True:
        raise ApiError(403, PRIVATE_REFUSAL)
    if not is_switched_on(config):
        raise ApiError(403, SWITCHED_OFF)
    rating = body.get("rating")
    if rating not in RATINGS:
        raise ApiError(400, "rating must be \"up\" or \"down\"")
    reply = text_of(body, "reply", True, MAX_TEXT_CHARS)
    message = text_of(body, "message", False, MAX_TEXT_CHARS)
    note = folded(text_of(body, "note", False, MAX_NOTE_CHARS))
    client = folded(text_of(body, "client", False, MAX_CLIENT_CHARS))
    record = rated_turn(config, reply, message)
    if record is None:
        raise ApiError(404, NOT_IN_HISTORY)
    if is_private_record(record):
        raise ApiError(403, PRIVATE_REFUSAL)
    return saved(record, rating, note, client)


def saved(record: dict, rating: str, note: str, client: str) -> tuple[int, dict]:
    key, now = turn_key(record), time.time()
    tools = json.dumps([tool for tool in record.get("tools") or [] if isinstance(tool, str)])
    with store.write_lock, store.connect() as connection:
        existing = connection.execute("SELECT id FROM ratings WHERE turn_key = ?", (key,)).fetchone()
        if existing:
            connection.execute("UPDATE ratings SET rating = ?, note = ?, client = ?, updated = ? WHERE id = ?",
                               (rating, secret_scrub.scrubbed_for_saving(note), client, now, existing["id"]))
        else:
            connection.execute("INSERT INTO ratings (turn_key, turn_time, user, assistant, tools, model, rating, note, client, created, updated) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (key, record["time"], *map(secret_scrub.scrubbed_for_saving, (record["user"], record["assistant"])), tools,
                                str(record.get("model") or ""), rating, secret_scrub.scrubbed_for_saving(note), client, now, now))
        row = connection.execute("SELECT * FROM ratings WHERE turn_key = ?", (key,)).fetchone()
        made_things.note_row(connection, "ratings", row["id"])
    return (200 if existing else 201), public(row)


def public(row) -> dict:
    return {"id": row["id"], "rating": row["rating"], "note": row["note"], "client": row["client"], "created": row["created"],
            "updated": row["updated"], "turn": {"time": row["turn_time"], "message": row["user"], "reply": row["assistant"],
                                                "model": row["model"]}}


def listed(query: dict, viewer: str | None = made_things.EVERYONE) -> dict:
    limit = list_limit(query, DEFAULT_LISTED)
    offset_text = (query.get("offset") or ["0"])[0]
    if not offset_text.isdigit():
        raise ApiError(400, "offset must be a whole number")
    wanted = (query.get("rating") or [""])[0]
    if wanted and wanted not in RATINGS:
        raise ApiError(400, "rating must be up or down")
    where, values = ("WHERE rating = ?", (wanted,)) if wanted else ("", ())
    seen, viewers = made_things.seen_by("ratings", viewer)
    with store.connect() as connection:
        total = connection.execute(f"SELECT COUNT(*) FROM ratings {where}", values).fetchone()[0]
        rows = connection.execute(f"SELECT *, {seen} AS shows_note FROM ratings {where} ORDER BY updated DESC, id DESC LIMIT ? OFFSET ?",
                                  (*viewers, *values, limit, int(offset_text))).fetchall()
    return {"ratings": [public(row) if row["shows_note"] else {**public(row), "note": ""} for row in rows], "total": total}


def stored(rating_id: int) -> dict | None:
    with store.connect() as connection:
        row = connection.execute("SELECT * FROM ratings WHERE id = ?", (rating_id,)).fetchone()
    return dict(row) if row else None


def delete(rating_id: int) -> bool:
    with store.write_lock, store.connect() as connection:
        return connection.execute("DELETE FROM ratings WHERE id = ?", (rating_id,)).rowcount > 0


def delete_turns(records: list[dict]) -> int:
    keys = [turn_key(record) for record in records]
    with store.write_lock, store.connect() as connection:
        return sum(connection.execute("DELETE FROM ratings WHERE turn_key = ?", (key,)).rowcount for key in keys)


def training_record(row) -> dict:
    record = {"time": row["turn_time"], "user": row["user"], "assistant": row["assistant"], "tools": json.loads(row["tools"] or "[]"),
              "model": row["model"], "source": EXPORT_SOURCE, "rating": UP}
    return {**record, "note": row["note"]} if row["note"] else record


def exported() -> tuple[list[dict], dict]:
    with store.connect() as connection:
        rows = connection.execute("SELECT * FROM ratings WHERE rating = ? ORDER BY turn_time, id", (UP,)).fetchall()
    kept, left_out = [], {"private": 0, "remote": 0, "secrets": 0}
    private = private_models()
    for row in rows:
        if row["model"] in private:
            left_out["private"] += 1
        elif is_from_a_remote_model(dict(row)):
            left_out["remote"] += 1
        elif holds_a_secret(row["user"], row["assistant"], row["note"]):
            left_out["secrets"] += 1
        else:
            kept.append(training_record(row))
    return kept, left_out


def export_lines() -> tuple[str, dict]:
    kept, left_out = exported()
    return "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in kept), left_out
