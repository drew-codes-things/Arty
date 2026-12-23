import contextlib
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from pathlib import Path

import store

log = logging.getLogger("brain.picture_store")

WAITING, DRAWING, DONE, REFUSED, STOPPED, FAILED = "waiting", "drawing", "done", "refused", "stopped", "failed"
IN_HAND = (WAITING, DRAWING)
FOLDER_NAME = "pictures"
FOLDER_MODE, FILE_MODE = 0o700, 0o600
ID_SHAPE = re.compile(r"[0-9a-f]{24}")
MOST_PRIVATE = 8
PRIVATE_SECONDS = 60 * 60
MOST_REFUSALS_A_DAY = 5
REFUSALS_COUNT_SECONDS = 24 * 60 * 60
PAUSE_SECONDS = 60 * 60
RESTARTED = "Arty restarted before this picture was finished. Ask again and I'll draw it."

_lock = threading.RLock()
_private: OrderedDict[str, dict] = OrderedDict()
_refusals_not_saved: list[float] = []


def folder() -> Path:
    return Path(store.DB_FILE).parent / FOLDER_NAME


def file_of(picture_id: str) -> Path:
    return folder() / f"{picture_id}.png"


def init() -> None:
    with store.write_lock, store.connect() as connection:
        connection.execute("UPDATE pictures SET state = ?, wish = '', note = ?, finished = ? WHERE state IN (?, ?)",
                           (STOPPED, RESTARTED, time.time(), *IN_HAND))
        finished = {row["id"] for row in connection.execute("SELECT id FROM pictures WHERE state = ?", (DONE,))}
    folder().mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    folder().chmod(FOLDER_MODE)
    for path in folder().iterdir():
        if path.suffix != ".png" or path.stem not in finished:
            path.unlink(missing_ok=True)


def create(chat: str, wish: str, size: str, private: bool = False) -> dict:
    row = {"id": secrets.token_hex(12), "chat": chat, "wish": wish, "size": size, "state": WAITING, "note": "",
           "created": time.time(), "finished": None}
    if private:
        with _lock:
            _private[row["id"]] = {**row, "private": True}
            while len(_private) > MOST_PRIVATE:
                _private.popitem(last=False)
        return {**row, "private": True}
    with store.write_lock, store.connect() as connection:
        connection.execute("INSERT INTO pictures (id, chat, wish, size, state, note, created, finished) "
                           "VALUES (:id, :chat, :wish, :size, :state, :note, :created, :finished)", row)
    return row


def drop_old_private_ones(now: float | None = None) -> None:
    oldest = (time.time() if now is None else now) - PRIVATE_SECONDS
    with _lock:
        for picture_id in [picture_id for picture_id, row in _private.items() if row["created"] < oldest]:
            _private.pop(picture_id)


def without_bytes(row: dict) -> dict:
    return {name: value for name, value in row.items() if name != "png"}


def get(picture_id: str) -> dict | None:
    if not ID_SHAPE.fullmatch(picture_id or ""):
        return None
    drop_old_private_ones()
    with _lock:
        if picture_id in _private:
            return without_bytes(_private[picture_id])
    with store.connect() as connection:
        row = connection.execute("SELECT * FROM pictures WHERE id = ?", (picture_id,)).fetchone()
    return dict(row) if row else None


def in_chat(chat: str) -> list[dict]:
    if not chat:
        return []
    drop_old_private_ones()
    with _lock:
        private = [without_bytes(row) for row in _private.values() if row["chat"] == chat]
    with store.connect() as connection:
        kept = [dict(row) for row in connection.execute("SELECT * FROM pictures WHERE chat = ? ORDER BY created", (chat,))]
    return sorted([*kept, *private], key=lambda row: row["created"])


def in_hand() -> list[dict]:
    with _lock:
        private = [without_bytes(row) for row in _private.values() if row["state"] in IN_HAND]
    with store.connect() as connection:
        kept = [dict(row) for row in connection.execute("SELECT * FROM pictures WHERE state IN (?, ?)", IN_HAND)]
    return sorted([*kept, *private], key=lambda row: row["created"])


def moved(picture_id: str, before: tuple[str, ...], after: str, note: str = "", forgets_the_wish: bool = False) -> bool:
    finished = None if after in IN_HAND else time.time()
    with _lock:
        if (row := _private.get(picture_id)) is not None:
            if row["state"] not in before:
                return False
            row.update(state=after, note=note, finished=finished, **({"wish": ""} if forgets_the_wish else {}))
            return True
    marks = ", ".join("?" * len(before))
    with store.write_lock, store.connect() as connection:
        changed = connection.execute(f"UPDATE pictures SET state = ?, note = ?, finished = ?, wish = CASE WHEN ? THEN '' ELSE wish END "
                                     f"WHERE id = ? AND state IN ({marks})", (after, note, finished, forgets_the_wish, picture_id, *before))
        return changed.rowcount == 1


def finish(picture_id: str, png: bytes) -> bool:
    with _lock:
        if (row := _private.get(picture_id)) is not None:
            if row["state"] != DRAWING:
                return False
            row.update(state=DONE, png=png, finished=time.time())
            return True
    path, is_done = file_of(picture_id), False
    with _lock:
        try:
            write_owner_only(path, png)
            is_done = moved(picture_id, (DRAWING,), DONE)
        finally:
            if not is_done:
                path.unlink(missing_ok=True)
    return is_done


def write_owner_only(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, FILE_MODE), "wb") as handle:
        handle.write(data)


def end_what_nobody_draws(note: str) -> None:
    for row in in_hand():
        if row["state"] == DRAWING:
            moved(row["id"], (DRAWING,), FAILED, note)


def note_refusal() -> None:
    now = time.time()
    with _lock:
        _refusals_not_saved.append(now)
        try:
            with store.write_lock, store.connect() as connection:
                connection.execute("DELETE FROM picture_refusals WHERE refused < ?", (now - REFUSALS_COUNT_SECONDS,))
                connection.executemany("INSERT INTO picture_refusals (refused) VALUES (?)", [(refused,) for refused in _refusals_not_saved])
        except (sqlite3.Error, OSError) as error:
            log.error("a refusal could not be saved and is only counted in memory: %s", type(error).__name__)
        else:
            _refusals_not_saved.clear()


def is_paused() -> bool:
    now = time.time()
    since = now - REFUSALS_COUNT_SECONDS
    with _lock:
        with store.connect() as connection:
            saved = [row["refused"] for row in connection.execute("SELECT refused FROM picture_refusals WHERE refused >= ?", (since,))]
        refusals = saved + [refused for refused in _refusals_not_saved if refused >= since]
    return len(refusals) >= MOST_REFUSALS_A_DAY and now - max(refusals) < PAUSE_SECONDS


def has_png(picture_id: str) -> bool:
    with _lock:
        if picture_id in _private:
            return "png" in _private[picture_id]
    return file_of(picture_id).is_file()


def png_of(picture_id: str) -> bytes | None:
    row = get(picture_id)
    if row is None or row["state"] != DONE:
        return None
    with _lock:
        if picture_id in _private:
            return _private[picture_id].get("png")
    with contextlib.suppress(FileNotFoundError):
        return file_of(picture_id).read_bytes()
    return None


def delete(picture_id: str) -> bool:
    if not ID_SHAPE.fullmatch(picture_id or ""):
        return False
    with _lock:
        if _private.pop(picture_id, None) is not None:
            return True
        with store.write_lock, store.connect() as connection:
            removed = connection.execute("DELETE FROM pictures WHERE id = ?", (picture_id,)).rowcount
        file_of(picture_id).unlink(missing_ok=True)
    return bool(removed)


def delete_in_chat(chat: str) -> int:
    return sum(delete(row["id"]) for row in in_chat(chat))
