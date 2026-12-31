import contextlib
import contextvars
import logging
import sqlite3
import threading
import time
from collections.abc import Iterator
from typing import NamedTuple

import made_things
import store
import tryout_places
import turn_limits
import turns_taken
from archive import current_chat, message_text

log = logging.getLogger("brain")

MOST_KEPT = 1000
ASKED_LAST = "asked last"
SAVED_LAST = "saved last"


class Told(NamedTuple):
    reminders: tuple[tuple[int, float], ...] = ()
    if_dropped: str = ""
    has_cancelled: bool = False

    def is_about(self, row: dict) -> bool:
        return (row["id"], row["created"]) in self.reminders


NOTHING = Told()


class Asked(NamedTuple):
    question: str = ""
    turn: str = ""
    at: float = 0.0
    may_be_another_chats: bool = False
    is_from_the_disk: bool = False


UNKNOWN = Asked()
_kept: dict[tuple[str, str], Told | Asked] = {}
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
    if len(said) < 2 or said[-1]["role"] != "user":
        return NOTHING
    was_answered = said[-2]["role"] == "assistant"
    key = key_of(conversation, message_text(said[-2]), asked_last(said[:-2])) if was_answered else key_of(conversation, "", asked_last(said[:-1]))
    with _lock:
        told = _kept_in_tests.here(_kept).get(key)
    return saved(key) if told is None else told


def forget(conversation: str) -> None:
    with _lock:
        kept = _kept_in_tests.here(_kept)
        for key in [key for key in kept if key[0] == conversation]:
            del kept[key]
    turns_taken.forget_asked(conversation)
    try:
        store.forget_reminder_replies(conversation)
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't forget which reminders a deleted chat's replies made: %s", error)


def question_key(asked: str) -> str:
    return key_of("", "", asked)[1]


def is_only_in_memory() -> bool:
    return turn_limits.is_private() or bool(turn_limits.test_mark())


class Turn:
    def __init__(self, conversation: str, messages: list[dict]):
        self.conversation = conversation
        self.messages = messages
        self.asked = asked_last(messages)
        self.reminders: list[tuple[int, float]] = []
        self.if_dropped = ""
        self.has_cancelled = False
        self.turn = made_things.turn()
        earlier = [message for message in messages if message.get("role") == "user"][:-1]
        self.question_before = question_key(message_text(earlier[-1])) if earlier else ""
        self.asked_before = self.note_asked()

    def note_asked(self) -> Asked:
        now = Asked(question_key(self.asked), self.turn, time.time())
        with _lock:
            kept, key = _kept_in_tests.here(_kept), (self.conversation, ASKED_LAST)
            before = kept.pop(key, UNKNOWN)
            goes_on = before == UNKNOWN or bool(current_chat.get()) or before.question == self.question_before and not before.may_be_another_chats
            kept[key] = now._replace(may_be_another_chats=not goes_on)
            while len(kept) > MOST_KEPT:
                del kept[next(iter(kept))]
        if is_only_in_memory():
            return before if goes_on else UNKNOWN
        return self.save_asked(now)

    def save_asked(self, now: Asked) -> Asked:
        with _lock:
            kept, key = _kept_in_tests.here(_kept), (self.conversation, SAVED_LAST)
            before = kept.pop(key, None)
            kept[key] = now
            while len(kept) > MOST_KEPT:
                del kept[next(iter(kept))]
        before = before or self.asked_before_a_restart()
        turns_taken.note_asked(self.conversation, now.question, now.turn, now.at)
        return before

    def asked_before_a_restart(self) -> Asked:
        try:
            found = turns_taken.asked_last(self.conversation)
        except (OSError, sqlite3.Error) as error:
            log.warning("couldn't read which turn began last in a chat, so undo may not find it: %s", error)
            return UNKNOWN
        return Asked(*found, is_from_the_disk=True) if found else UNKNOWN

    def speaks_of(self, made_in: str) -> None:
        self.turn = made_in
        with _lock:
            kept, key = _kept_in_tests.here(_kept), (self.conversation, ASKED_LAST)
            kept[key] = kept.get(key, UNKNOWN)._replace(turn=made_in)
        if not is_only_in_memory():
            self.save_asked(Asked(question_key(self.asked), made_in, time.time()))

    def last_asked(self) -> Asked:
        is_the_same_chat = self.asked_before.question == self.question_before if self.question_before else bool(current_chat.get())
        return self.asked_before if is_the_same_chat else UNKNOWN

    def keep(self, reply: str) -> None:
        key = key_of(self.conversation, reply, self.asked)
        with _lock:
            kept = _kept_in_tests.here(_kept)
            kept.pop(key, None)
            told = Told(tuple(dict.fromkeys(self.reminders)), self.if_dropped, self.has_cancelled)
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


def last_asked() -> Asked:
    turn = _turn.get()
    return turn.last_asked() if turn else UNKNOWN


def was_asked_before() -> bool:
    turn = _turn.get()
    return turn is not None and bool(turn.question_before or turn.last_asked().turn)


def is_newer_than(made_in: str) -> bool:
    turn = _turn.get()
    try:
        newest = (newest_in_memory(turn.conversation) or store.newest_asked_turn(turn.conversation)) if turn else ""
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't read which turn began last, so undo leaves everything as it is: %s", error)
        return True
    return bool(newest) and newest != made_in


def newest_in_memory(besides_chat: str) -> str:
    with _lock:
        kept = _kept_in_tests.here(_kept)
        return next((asked.turn for (chat, kind), asked in reversed(kept.items()) if kind == SAVED_LAST and chat != besides_chat), "")


def last_reply() -> str:
    turn = _turn.get()
    return next((message_text(message) for message in reversed(turn.messages) if message.get("role") == "assistant"), "") if turn else ""


def speaks_of(made_in: str) -> None:
    if (turn := _turn.get()) is not None:
        turn.speaks_of(made_in)


def note_reminder(row: dict) -> None:
    if (turn := _turn.get()) is not None:
        turn.reminders.append((row["id"], row["created"]))


def note_cancelled() -> None:
    if (turn := _turn.get()) is not None:
        turn.has_cancelled = True


def note_question(if_dropped: str) -> None:
    if (turn := _turn.get()) is not None:
        turn.if_dropped = if_dropped
