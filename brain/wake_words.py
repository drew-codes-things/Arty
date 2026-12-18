import json
import time

import store
from wake_word_rules import MAX_WORD_CHARS, checked_word

SCHEMA = """
CREATE TABLE IF NOT EXISTS wake_words (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  words TEXT NOT NULL,
  version INTEGER NOT NULL,
  updated REAL NOT NULL
);
"""
ONLY_ROW = 1
DEFAULT_WORDS = ("Arty", "Artie", "Arti", "Ardy", "Hearty", "Harty")
DEFAULT_VERSION = 0
MAX_WORDS = 20

NOT_A_LIST = "words must be a list of names, such as [\"Arty\"]"
EMPTY_LIST = "keep at least one wake word"
TOO_MANY = f"at most {MAX_WORDS} wake words"
BAD_VERSION = "version must be a whole number"
BAD_SINCE = "since must be a whole number"
STALE_VERSION = "the wake words changed on another device; load them again and retry"


class WakeWordsError(ValueError):
    pass


def init():
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)


def cleaned_word(raw) -> str:
    word, problem = checked_word(raw)
    if problem:
        raise WakeWordsError(problem)
    return word


def cleaned(raw) -> list[str]:
    if not isinstance(raw, list):
        raise WakeWordsError(NOT_A_LIST)
    seen, words = set(), []
    for item in raw:
        word = cleaned_word(item)
        if word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    if not words:
        raise WakeWordsError(EMPTY_LIST)
    if len(words) > MAX_WORDS:
        raise WakeWordsError(TOO_MANY)
    return words


def state(words: list[str], version: int) -> dict:
    return {"words": words, "version": version, "default": words == list(DEFAULT_WORDS)}


def read(connection) -> dict:
    row = connection.execute("SELECT words, version FROM wake_words WHERE id = ?", (ONLY_ROW,)).fetchone()
    if row is None:
        return state(list(DEFAULT_WORDS), DEFAULT_VERSION)
    return state(json.loads(row["words"]), row["version"])


def current() -> dict:
    with store.connect() as connection:
        return read(connection)


def whole_number(value, refusal: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise WakeWordsError(refusal)
    return value


class StaleVersion(Exception):
    def __init__(self, latest: dict):
        super().__init__(STALE_VERSION)
        self.latest = latest


def replace(raw_words, expected_version: int | None = None) -> dict:
    words = cleaned(raw_words)
    with store.write_lock, store.connect() as connection:
        saved = read(connection)
        if expected_version is not None and expected_version != saved["version"]:
            raise StaleVersion(saved)
        if words == saved["words"]:
            return saved
        version = saved["version"] + 1
        connection.execute("INSERT OR REPLACE INTO wake_words (id, words, version, updated) VALUES (?, ?, ?, ?)",
                           (ONLY_ROW, json.dumps(words, ensure_ascii=False), version, time.time()))
    return state(words, version)


def refusal(message: str) -> tuple[int, dict]:
    return 400, {"error": {"message": message}}


def since_version(query: dict) -> int | None:
    given = query.get("since")
    if not given:
        return None
    text = given[0].strip()
    if not text.isdigit():
        raise WakeWordsError(BAD_SINCE)
    return int(text)


def answer_get(query: dict) -> tuple[int, dict]:
    try:
        since = since_version(query)
    except WakeWordsError as error:
        return refusal(str(error))
    saved = current()
    if since == saved["version"]:
        return 200, {"version": saved["version"], "changed": False}
    return 200, {**saved, "changed": True}


def answer_put(body: dict) -> tuple[int, dict]:
    try:
        expected = body.get("version")
        if expected is not None:
            expected = whole_number(expected, BAD_VERSION)
        return 200, replace(body.get("words"), expected)
    except WakeWordsError as error:
        return refusal(str(error))
    except StaleVersion as stale:
        return 409, {"error": {"message": str(stale)}, "current": stale.latest}
