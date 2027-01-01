import contextlib
import contextvars
import time

import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS speaking_voices (
  person TEXT PRIMARY KEY,
  voice TEXT NOT NULL,
  updated REAL NOT NULL
);
"""
BRITISH, AMERICAN = "british", "american"
VOICES = (BRITISH, AMERICAN)
DEFAULT = BRITISH
OWNER = "owner"
_person: contextvars.ContextVar = contextvars.ContextVar("speaking_voice_person", default=OWNER)


@contextlib.contextmanager
def asked_by(person: str):
    token = _person.set(person)
    try:
        yield
    finally:
        _person.reset(token)


def init() -> None:
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)


def known(voice) -> str:
    return voice if isinstance(voice, str) and voice in VOICES else DEFAULT


def of(person: str) -> str:
    with store.connect() as connection:
        row = connection.execute("SELECT voice FROM speaking_voices WHERE person = ?", (person,)).fetchone()
    return known(row["voice"]) if row else DEFAULT


def of_this_turn() -> str:
    return of(_person.get())


def choose(person: str, voice) -> None:
    with store.write_lock, store.connect() as connection:
        connection.execute("INSERT OR REPLACE INTO speaking_voices (person, voice, updated) VALUES (?, ?, ?)", (person, known(voice), time.time()))


def state(person: str, offered) -> dict:
    return {"voice": of(person), "default": DEFAULT, "choices": [voice for voice in VOICES if voice in offered]}
