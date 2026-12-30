import json
import re
import sqlite3
import time

import ratings
import secret_scrub
import skill_shape
import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE, data TEXT NOT NULL, signature TEXT NOT NULL UNIQUE,
  outside INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'ready', reason TEXT NOT NULL DEFAULT '',
  uses INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, last_used REAL
);
CREATE TABLE IF NOT EXISTS skill_offers (
  signature TEXT PRIMARY KEY, question TEXT NOT NULL, chat TEXT NOT NULL, skill TEXT NOT NULL, evidence TEXT NOT NULL,
  outside INTEGER NOT NULL DEFAULT 1, made REAL NOT NULL, answer TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS skill_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
READY, SET_ASIDE = "ready", "set_aside"
MOST_SKILLS = 50
MOST_NAME_CHARS = 40
MOST_SKILL_CHARS = 4000
MOST_OFFERS_KEPT = 500
NAME = re.compile(r"[^\W_](?:[^\W_]|[ '\-])*")
OFFERS = "offers"
ON, OFF = "on", "off"
FULL = f"I already keep {MOST_SKILLS} skills, which is the most I can. Forget one first."
BAD_NAME = f"A skill's name is 1 to {MOST_NAME_CHARS} letters, digits, spaces, hyphens or apostrophes, with no links or keys in it."
NAME_TAKEN = "Another skill already has that name."
KNOWN_ALREADY = "I already have a skill for that."


class SkillError(ValueError):
    pass


def init():
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)


def from_row(row) -> dict | None:
    try:
        data = json.loads(row["data"])
    except ValueError:
        return None
    if not skill_shape.is_valid(data):
        return None
    return {"id": row["id"], "name": row["name"], "topics": data["topics"], "steps": data["steps"],
            "outside": bool(row["outside"]) or skill_shape.reads_outside(data), "state": row["state"], "reason": row["reason"],
            "uses": row["uses"], "created": row["created"], "last_used": row["last_used"]}


def listed() -> list[dict]:
    with store.connect() as connection:
        rows = connection.execute("SELECT * FROM skills ORDER BY id").fetchall()
    return [skill for skill in map(from_row, rows) if skill]


def get(skill_id: int) -> dict | None:
    return next((skill for skill in listed() if skill["id"] == skill_id), None)


def named(name: str) -> dict | None:
    wanted = " ".join(name.split()).casefold()
    return next((skill for skill in listed() if skill["name"].casefold() == wanted), None)


def plain_name(name) -> str:
    if not isinstance(name, str) or len(name) > MOST_NAME_CHARS or not NAME.fullmatch(name.strip()) or ratings.holds_a_secret(name):
        raise SkillError(BAD_NAME)
    return " ".join(name.split())


def count(connection) -> int:
    return connection.execute("SELECT COUNT(*) FROM skills").fetchone()[0]


def is_full() -> bool:
    with store.connect() as connection:
        return count(connection) >= MOST_SKILLS


def free_name(connection, wanted: str) -> str:
    taken = {row["name"].casefold() for row in connection.execute("SELECT name FROM skills")}
    wanted = wanted[:MOST_NAME_CHARS - 3].strip()
    names = (wanted, *(f"{wanted} {number}" for number in range(2, MOST_SKILLS + 2)))
    return next(name for name in names if name.casefold() not in taken)


def add(skill: dict, outside: bool) -> dict:
    data = json.dumps({"topics": skill["topics"], "steps": skill["steps"]})
    if not skill_shape.is_valid(skill) or len(data) > MOST_SKILL_CHARS:
        raise SkillError("That method can't be kept as a skill.")
    with store.write_lock, store.connect() as connection:
        if count(connection) >= MOST_SKILLS:
            raise SkillError(FULL)
        try:
            made = connection.execute("INSERT INTO skills (name, data, signature, outside, created) VALUES (?, ?, ?, ?, ?)",
                                      (free_name(connection, plain_name(skill["name"])), data, skill_shape.signature(skill),
                                       int(outside), time.time()))
        except sqlite3.IntegrityError:
            raise SkillError(KNOWN_ALREADY) from None
    return get(made.lastrowid)


def change(skill_id: int, assignment: str, *values) -> bool:
    with store.write_lock, store.connect() as connection:
        return connection.execute(f"UPDATE skills SET {assignment} WHERE id = ?", (*values, skill_id)).rowcount > 0


def rename(skill_id: int, name) -> dict | None:
    try:
        change(skill_id, "name = ?", plain_name(name))
    except sqlite3.IntegrityError:
        raise SkillError(NAME_TAKEN) from None
    return get(skill_id)


def set_aside(skill_id: int, reason: str) -> None:
    change(skill_id, "state = ?, reason = ?", SET_ASIDE, reason)


def bring_back(skill_id: int) -> None:
    change(skill_id, "state = ?, reason = ''", READY)


def note_use(skill_id: int) -> None:
    change(skill_id, "uses = uses + 1, last_used = ?", time.time())


def forget(skill_id: int) -> bool:
    with store.write_lock, store.connect() as connection:
        return connection.execute("DELETE FROM skills WHERE id = ?", (skill_id,)).rowcount > 0


def offers_are_on() -> bool:
    with store.connect() as connection:
        row = connection.execute("SELECT value FROM skill_settings WHERE name = ?", (OFFERS,)).fetchone()
    return row is None or row["value"] != OFF


def set_offers(wanted: bool) -> None:
    with store.write_lock, store.connect() as connection:
        connection.execute("INSERT OR REPLACE INTO skill_settings (name, value) VALUES (?, ?)", (OFFERS, ON if wanted else OFF))


def note_offer(skill: dict, evidence: list, outside: bool, question: str, chat: str) -> bool:
    with store.write_lock, store.connect() as connection:
        made = connection.execute(
            "INSERT OR IGNORE INTO skill_offers (signature, question, chat, skill, evidence, outside, made) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (skill_shape.signature(skill), secret_scrub.scrubbed_for_saving(question), chat, json.dumps(skill), json.dumps(evidence), int(outside), time.time()))
        connection.execute("DELETE FROM skill_offers WHERE signature NOT IN "
                           "(SELECT signature FROM skill_offers ORDER BY made DESC LIMIT ?)", (MOST_OFFERS_KEPT,))
        return made.rowcount > 0


def open_offer(chat: str, since: float) -> dict | None:
    with store.connect() as connection:
        row = connection.execute("SELECT * FROM skill_offers WHERE chat = ? AND answer = '' AND made >= ? ORDER BY made DESC LIMIT 1",
                                 (chat, since)).fetchone()
    return dict(row) if row else None


def close_offer(signature: str, answer: str) -> bool:
    with store.write_lock, store.connect() as connection:
        return connection.execute("UPDATE skill_offers SET answer = ? WHERE signature = ? AND answer = ''",
                                  (answer, signature)).rowcount > 0
