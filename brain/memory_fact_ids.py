import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
from pathlib import Path
from typing import NamedTuple

import memory_versions
import tryout_places
from environment import BRAIN_KEY

log = logging.getLogger("brain")

IDS_FILE_SETTING = "MEMORY_FACT_IDS_FILE"
LIVE_IDS_FILE = "/srv/ai/brain/state/memory-fact-ids.json"
MARK_PURPOSE = "artybox-memory-fact"
MARK_CHARS = 32
ID_BYTES = 16
VERSION_BYTES = 8
_lock = threading.Lock()


class Known(NamedTuple):
    id: str
    version: str


def ids_file() -> Path:
    return tryout_places.place(Path(os.environ.get(IDS_FILE_SETTING) or LIVE_IDS_FILE))


def mark(name: str, fact: str) -> str:
    worded = json.dumps([MARK_PURPOSE, name, fact])
    return hmac.new(BRAIN_KEY.encode(), worded.encode(), hashlib.sha256).hexdigest()[:MARK_CHARS]


def new_version() -> str:
    return secrets.token_hex(VERSION_BYTES)


def new_known() -> Known:
    return Known(secrets.token_hex(ID_BYTES), new_version())


def is_known(value) -> bool:
    return isinstance(value, list) and len(value) == len(Known._fields) and all(isinstance(item, str) and item for item in value)


def stored() -> dict[str, Known]:
    path = ids_file()
    try:
        facts = json.loads(path.read_text(encoding="utf-8"))["facts"]
        return {marked: Known(*value) for marked, value in facts.items() if is_known(value)}
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, AttributeError):
        log.error("memory: the ids of facts in %s can't be read; starting them again", path)
        return {}


def write(book: dict[str, Known]) -> None:
    memory_versions.write_privately(ids_file(), json.dumps({"facts": book}))


def of_saved(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], Known]:
    with _lock:
        book = stored()
        known = {pair: book.get(mark(*pair)) or new_known() for pair in pairs}
        listed = {mark(*pair): value for pair, value in known.items()}
        if listed != book:
            write(listed)
    return known


def retire(pairs: list[tuple[str, str]]) -> None:
    gone = {mark(name, fact) for name, fact in pairs}
    try:
        with _lock:
            book = stored()
            kept = {marked: known for marked, known in book.items() if marked not in gone}
            if len(kept) != len(book):
                write(kept)
    except OSError as error:
        log.warning("memory: couldn't retire the ids of facts that are gone: %s", type(error).__name__)


def moved(name: str, old: str, new: str) -> None:
    try:
        with _lock:
            book = stored()
            known = book.pop(mark(name, old), None)
            if known is None:
                return
            book.setdefault(mark(name, new), Known(known.id, new_version()))
            write(book)
    except OSError as error:
        log.warning("memory: couldn't keep the id of a changed fact: %s", type(error).__name__)


def given_back(name: str, fact: str, fact_id: str) -> None:
    try:
        with _lock:
            write({**stored(), mark(name, fact): Known(fact_id, new_version())})
    except OSError as error:
        log.warning("memory: couldn't keep the id of a fact that was put back: %s", type(error).__name__)
