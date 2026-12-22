import sqlite3
import time
from collections.abc import Callable

import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_groups (
  place TEXT PRIMARY KEY,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS group_people (
  place TEXT NOT NULL,
  person TEXT NOT NULL,
  remembering TEXT NOT NULL,
  PRIMARY KEY (place, person)
);
CREATE TABLE IF NOT EXISTS group_facts (
  id INTEGER PRIMARY KEY,
  place TEXT NOT NULL,
  person TEXT NOT NULL,
  fact TEXT NOT NULL COLLATE NOCASE,
  created REAL NOT NULL,
  last_used REAL NOT NULL,
  UNIQUE (place, person, fact)
);
"""
MOST_FACTS_PER_PERSON = 20
MOST_FACTS_PER_GROUP = 300
KEPT_UNUSED_SECONDS = 90 * 24 * 3600
REMEMBERED = "yes"
ASKED_NOT_TO = "no"
NEVER = "never"


def _connection() -> sqlite3.Connection:
    connection = store.connect()
    connection.executescript(SCHEMA)
    return connection


def init() -> None:
    with store.write_lock, _connection():
        pass


def _is_on(connection: sqlite3.Connection, place: str) -> bool:
    return connection.execute("SELECT 1 FROM memory_groups WHERE place = ?", (place,)).fetchone() is not None


def is_on(place: str) -> bool:
    with _connection() as connection:
        return _is_on(connection, place)


def groups_on() -> list[str]:
    with _connection() as connection:
        return [row["place"] for row in connection.execute("SELECT place FROM memory_groups ORDER BY place")]


def switch(place: str, on: bool) -> bool:
    with store.write_lock, _connection() as connection:
        if on:
            return connection.execute("INSERT OR IGNORE INTO memory_groups (place, created) VALUES (?, ?)",
                                      (place, time.time())).rowcount > 0
        connection.execute("DELETE FROM group_facts WHERE place = ?", (place,))
        return connection.execute("DELETE FROM memory_groups WHERE place = ?", (place,)).rowcount > 0


def _choice(connection: sqlite3.Connection, place: str, person: str) -> str:
    row = connection.execute("SELECT remembering FROM group_people WHERE place = ? AND person = ?", (place, person)).fetchone()
    return row["remembering"] if row else REMEMBERED


def choice_of(place: str, person: str) -> str:
    with _connection() as connection:
        return _choice(connection, place, person)


def is_remembered(place: str, person: str) -> bool:
    with _connection() as connection:
        return _is_on(connection, place) and _choice(connection, place, person) == REMEMBERED


def choose(place: str, person: str, remembering: str) -> bool:
    with store.write_lock, _connection() as connection:
        if remembering != REMEMBERED:
            _forget(connection, place, person)
        elif _choice(connection, place, person) == NEVER:
            return False
        connection.execute("INSERT INTO group_people (place, person, remembering) VALUES (?, ?, ?) "
                           "ON CONFLICT (place, person) DO UPDATE SET remembering = excluded.remembering WHERE remembering != ?",
                           (place, person, remembering, NEVER))
        return True


def lift_never(place: str, person: str) -> bool:
    with store.write_lock, _connection() as connection:
        return connection.execute("DELETE FROM group_people WHERE place = ? AND person = ? AND remembering = ?",
                                  (place, person, NEVER)).rowcount > 0


def never_remembered() -> list[dict]:
    with _connection() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT place AS 'group', person FROM group_people WHERE remembering = ? ORDER BY place, person", (NEVER,))]


def _forget(connection: sqlite3.Connection, place: str, person: str) -> int:
    return connection.execute("DELETE FROM group_facts WHERE place = ? AND person = ?", (place, person)).rowcount


def forget(place: str, person: str) -> int:
    with store.write_lock, _connection() as connection:
        return _forget(connection, place, person)


def forget_recent(minutes: int, now: float | None = None) -> int:
    cutoff = (time.time() if now is None else now) - minutes * 60
    with store.write_lock, _connection() as connection:
        return connection.execute("DELETE FROM group_facts WHERE created >= ?", (cutoff,)).rowcount


def _drop_unused(connection: sqlite3.Connection, now: float) -> None:
    connection.execute("DELETE FROM group_facts WHERE last_used < ?", (now - KEPT_UNUSED_SECONDS,))


def sweep(now: float | None = None) -> None:
    with store.write_lock, _connection() as connection:
        _drop_unused(connection, time.time() if now is None else now)


def _facts_of(connection: sqlite3.Connection, place: str, person: str) -> list[sqlite3.Row]:
    return connection.execute("SELECT id, fact FROM group_facts WHERE place = ? AND person = ? ORDER BY id", (place, person)).fetchall()


def _keep_newest(connection: sqlite3.Connection, condition: str, values: tuple, most: int) -> None:
    connection.execute(f"DELETE FROM group_facts WHERE id IN (SELECT id FROM group_facts WHERE {condition} "
                       "ORDER BY last_used DESC, id DESC LIMIT -1 OFFSET ?)", (*values, most))


def remember(place: str, person: str, facts: list[str], replaced_start: Callable[[str], str] = lambda fact: "",
             now: float | None = None) -> bool:
    moment = time.time() if now is None else now
    with store.write_lock, _connection() as connection:
        if not facts or not _is_on(connection, place) or _choice(connection, place, person) != REMEMBERED:
            return False
        for fact in facts:
            start = replaced_start(fact).casefold()
            for row in _facts_of(connection, place, person) if start else []:
                if row["fact"].casefold().startswith(start) and row["fact"].casefold() != fact.casefold():
                    connection.execute("DELETE FROM group_facts WHERE id = ?", (row["id"],))
            connection.execute("INSERT INTO group_facts (place, person, fact, created, last_used) VALUES (?, ?, ?, ?, ?) "
                               "ON CONFLICT (place, person, fact) DO UPDATE SET last_used = excluded.last_used",
                               (place, person, fact, moment, moment))
        _keep_newest(connection, "place = ? AND person = ?", (place, person), MOST_FACTS_PER_PERSON)
        _keep_newest(connection, "place = ?", (place,), MOST_FACTS_PER_GROUP)
        return True


def facts_for(place: str, person: str, now: float | None = None) -> list[str]:
    moment = time.time() if now is None else now
    with store.write_lock, _connection() as connection:
        _drop_unused(connection, moment)
        if not _is_on(connection, place):
            return []
        connection.execute("UPDATE group_facts SET last_used = ? WHERE place = ? AND person = ?", (moment, place, person))
        return [row["fact"] for row in _facts_of(connection, place, person)]


def exported() -> list[dict]:
    with _connection() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT place AS 'group', person, fact, created, last_used FROM group_facts ORDER BY place, person, id")]
