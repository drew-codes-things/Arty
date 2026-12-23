import contextlib
import contextvars
import logging
import sqlite3
import threading
from collections.abc import Iterator
from typing import NamedTuple

import store
import tryout_places
import turn_limits
from archive import message_text

log = logging.getLogger("brain")

MOST_KEPT = 1000


class Told(NamedTuple):
    reminders: tuple[tuple[int, float], ...] = ()
    if_dropped: str = ""
    has_cancelled: bool = False

    def is_about(self, row: dict) -> bool:
        return (row["id"], row["created"]) in self.reminders


NOTHING = Told()
_kept: dict[tuple[str, str], Told] = {}
_kept_in_tests = tryout_places.KeptInMemory(dict)
_lock = threading.Lock()


def asked_last(messages: list[dict]) -> str:
    return next((message_text(message) for message in reversed(messages) if message.get("role") == "user"), "")


def key_of(conversation: str, reply: str, asked: str) -> tuple[str, str]:
    import turn_sources

    return conversation, turn_sources.reply_key(reply, asked)


def saved(key: tuple[str, str]) -> Told:
    try:
        found = store.reminder_reply(*key)
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't read which reminders the last reply was about: %s", error)
        return NOTHING
    return Told(**{**found, "reminders": tuple(map(tuple, found["reminders"]))}) if found else NOTHING


def save(key: tuple[str, str], told: Told) -> None:
    is_worth_saving = told != NOTHING and not turn_limits.is_private()
    try:
        store.keep_reminder_reply(*key, told._asdict() if is_worth_saving else None, MOST_KEPT)
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't save which reminders a reply was about, so it lasts only until a restart: %s", error)


def told_before(conversation: str, messages: list[dict]) -> Told:
    said = [message for message in messages if message.get("role") in ("user", "assistant") and message_text(message)]
    if [message["role"] for message in said[-2:]] != ["assistant", "user"]:
        return NOTHING
    key = key_of(conversation, message_text(said[-2]), asked_last(said[:-2]))
    with _lock:
        told = _kept_in_tests.here(_kept).get(key)
    return saved(key) if told is None else told


def forget(conversation: str) -> None:
    with _lock:
        kept = _kept_in_tests.here(_kept)
        for key in [key for key in kept if key[0] == conversation]:
            del kept[key]
    try:
        store.forget_reminder_replies(conversation)
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't forget which reminders a deleted chat's replies made: %s", error)


class Turn:
    def __init__(self, conversation: str, messages: list[dict]):
        self.conversation = conversation
        self.messages = messages
        self.asked = asked_last(messages)
        self.reminders: list[tuple[int, float]] = []
        self.if_dropped = ""
        self.has_cancelled = False

    def keep(self, reply: str) -> None:
        key = key_of(self.conversation, reply, self.asked)
        told = Told(tuple(dict.fromkeys(self.reminders)), self.if_dropped, self.has_cancelled)
        with _lock:
            kept = _kept_in_tests.here(_kept)
            kept.pop(key, None)
            if told != NOTHING:
                kept[key] = told
            while len(kept) > MOST_KEPT:
                del kept[next(iter(kept))]
        save(key, told)


_turn: contextvars.ContextVar[Turn | None] = contextvars.ContextVar("reminder_replies_turn", default=None)


@contextlib.contextmanager
def for_turn(conversation: str, messages: list[dict]) -> Iterator[Turn]:
    turn = Turn(conversation, messages)
    token = _turn.set(turn)
    try:
        yield turn
    finally:
        _turn.reset(token)


def previous() -> Told:
    turn = _turn.get()
    return told_before(turn.conversation, turn.messages) if turn else NOTHING


def note_reminder(row: dict) -> None:
    if (turn := _turn.get()) is not None:
        turn.reminders.append((row["id"], row["created"]))


def note_cancelled() -> None:
    if (turn := _turn.get()) is not None:
        turn.has_cancelled = True


def note_question(if_dropped: str) -> None:
    if (turn := _turn.get()) is not None:
        turn.if_dropped = if_dropped
