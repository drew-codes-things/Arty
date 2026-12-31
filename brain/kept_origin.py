import contextlib
import contextvars
import re
import time

import kept_changes

OWN_LISTS, OWN_CALENDAR = "own_lists", "own_calendar"
SHOWS_WHAT_IS_KEPT = {"list_add": OWN_LISTS, "list_done": OWN_LISTS, "list_show": OWN_LISTS, "calendar_events": OWN_CALENDAR}
COLUMN = "from_outside INTEGER NOT NULL DEFAULT 1"
NAMED_IN = {"list_items": "item", "events": "title"}
STILL_OPEN = {"list_items": "done = 0", "events": "1"}
SAYS_LITTLE = frozenset("the and for with from into that this then your our his her its der die das den dem ein eine und mit von les des una los las del".split())
SHORTEST_TELLING_WORD = 3

_saves_outside_text: contextvars.ContextVar[bool] = contextvars.ContextVar("kept_text_from_outside", default=False)
_shown: contextvars.ContextVar[list | None] = contextvars.ContextVar("kept_rows_shown", default=None)


@contextlib.contextmanager
def saving_outside_text(is_from_outside: bool):
    token = _saves_outside_text.set(is_from_outside)
    try:
        yield
    finally:
        _saves_outside_text.reset(token)


def saves_outside_text() -> bool:
    return _saves_outside_text.get()


def telling_words(text) -> set[str]:
    return {word for word in re.findall(r"\w+", str(text).casefold()) if len(word) >= SHORTEST_TELLING_WORD} - SAYS_LITTLE


def comes_from(words: set[str], kept: set[str]) -> bool:
    shared = words & kept
    return bool(shared) and (words <= kept or 2 * len(shared) >= len(kept))


def texts_from_outside(connection) -> list[str]:
    tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    kept = [row["text"] for table, field in NAMED_IN.items() if table in tables
            for row in connection.execute(f"SELECT {field} AS text FROM {table} WHERE from_outside = 1 AND {STILL_OPEN[table]}")]
    gone = [change.before for change in kept_changes.lately(connection, time.time() - kept_changes.KEPT_SECONDS)]
    return kept + [str(row.get("item") or row.get("title")) for row in gone if row.get("from_outside")]


def is_from_outside(connection, *texts) -> bool:
    if saves_outside_text():
        return True
    given = [words for text in texts if (words := telling_words(text))]
    return bool(given) and any(comes_from(words, telling_words(kept)) for kept in texts_from_outside(connection) for words in given)


@contextlib.contextmanager
def noting_what_is_shown():
    shown = []
    token = _shown.set(shown)
    try:
        yield shown
    finally:
        _shown.reset(token)


def note_shown(holds_outside_text: bool) -> None:
    if (shown := _shown.get()) is not None:
        shown.append(holds_outside_text)


def shown_here() -> list[bool]:
    return _shown.get() or []


def is_only_the_owners(name: str, shown: list[bool]) -> bool:
    return name in SHOWS_WHAT_IS_KEPT and bool(shown) and not any(shown)


def named_as_shown(names: list[str], shown: list[bool]) -> list[str]:
    return [SHOWS_WHAT_IS_KEPT[name] if is_only_the_owners(name, shown) else name for name in names]
