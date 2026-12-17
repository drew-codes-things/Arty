import json
import os
import threading
import time
import uuid
from dataclasses import dataclass

from process.config import DATA_ROOT, write_private

LIST_PATH = DATA_ROOT / "written_by_arty.json"
SECONDS_PER_DAY = 24 * 3600
KEEP_SECONDS = 7 * SECONDS_PER_DAY
MOST_ENTRIES = 5000
FORMAT_VERSION = 1
EVERYTHING_UNDER = "/"
STARTED_SUFFIX = ".started"
_lock = threading.Lock()


class WrittenListError(OSError):
    pass


@dataclass(frozen=True)
class Written:
    paths: frozenset
    complete: bool


def _empty(forgotten_until=0):
    return {"version": FORMAT_VERSION, "paths": {}, "forgotten_until": forgotten_until}


def _is_valid(data):
    if not isinstance(data, dict) or data.get("version") != FORMAT_VERSION:
        return False
    paths, forgotten_until = data.get("paths"), data.get("forgotten_until")
    return (isinstance(paths, dict) and isinstance(forgotten_until, (int, float))
            and all(isinstance(path, str) and os.path.isabs(path) and isinstance(when, (int, float))
                    for path, when in paths.items()))


def _started_mark():
    return LIST_PATH.with_name(LIST_PATH.name + STARTED_SUFFIX)


def real_path(path):
    real = os.path.realpath(path)
    marks_a_folder = isinstance(path, str) and path.endswith(EVERYTHING_UNDER)
    return real + EVERYTHING_UNDER if marks_a_folder and real != EVERYTHING_UNDER else real


def _read():
    try:
        raw = LIST_PATH.read_bytes()
    except FileNotFoundError:
        if _started_mark().exists():
            raise WrittenListError(f"{LIST_PATH} is gone although Arty started it earlier") from None
        return _empty()
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise WrittenListError(f"{LIST_PATH} is not readable JSON: {error}") from error
    if not _is_valid(data):
        raise WrittenListError(f"{LIST_PATH} does not hold a list of written paths")
    return data


def _without_old(data, now):
    kept = {path: when for path, when in data["paths"].items() if now - when <= KEEP_SECONDS}
    newest_first = sorted(kept.items(), key=lambda item: item[1], reverse=True)
    dropped = newest_first[MOST_ENTRIES:]
    forgotten_until = data["forgotten_until"]
    if dropped:
        forgotten_until = max(forgotten_until, max(when for _path, when in dropped) + KEEP_SECONDS)
    return {"version": FORMAT_VERSION, "paths": dict(newest_first[:MOST_ENTRIES]), "forgotten_until": forgotten_until}


def _write(data):
    LIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    spare = LIST_PATH.with_name(f"{LIST_PATH.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        write_private(spare, json.dumps(data))
        os.replace(spare, LIST_PATH)
    finally:
        if spare.exists():
            spare.unlink()
    if not _started_mark().exists():
        write_private(_started_mark(), json.dumps({"started": time.time()}))


def _set_aside(now):
    if LIST_PATH.exists():
        aside = LIST_PATH.with_name(f"{LIST_PATH.name}.unreadable-{int(now)}")
        os.replace(LIST_PATH, aside)
        print(f"[written_files] {LIST_PATH} was unreadable and is kept as {aside}; runners ask first for "
              f"{KEEP_SECONDS // SECONDS_PER_DAY} days", flush=True)
    else:
        print(f"[written_files] {LIST_PATH} went missing after Arty started it; runners ask first for "
              f"{KEEP_SECONDS // SECONDS_PER_DAY} days", flush=True)
    return _empty(forgotten_until=now + KEEP_SECONDS)


def record(paths):
    real = {real_path(path) for path in paths}
    if not real:
        return
    with _lock:
        now = time.time()
        try:
            data = _read()
        except WrittenListError:
            data = _set_aside(now)
        data["paths"].update(dict.fromkeys(real, now))
        _write(_without_old(data, now))


def load():
    with _lock:
        now = time.time()
        data = _without_old(_read(), now)
    return Written(frozenset(data["paths"]), complete=now >= data["forgotten_until"])
