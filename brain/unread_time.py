import contextlib
import contextvars
import fcntl
import json
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

import memory_versions
import turn_limits

log = logging.getLogger("brain")

FILE_SETTING = "UNREAD_TIME_FILE"
LIVE_FILE = "/srv/ai/brain/state/unread-time.json"
HOURS_QUIET = 72
of_this_turn = contextvars.ContextVar("unread_time_of_this_turn", default="")
_lock = threading.Lock()
_times: list[str] = []
_left_by_chat: dict[str, str] = {}


def state_file() -> Path:
    return Path(os.environ.get(FILE_SETTING) or LIVE_FILE)


def oldest_that_counts(now: datetime) -> str:
    return (now - timedelta(hours=HOURS_QUIET)).isoformat()


def _in_the_file(now: datetime) -> str:
    try:
        at = json.loads(state_file().read_text(encoding="utf-8"))["at"]
        datetime.fromisoformat(at)
        return at
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        log.warning("couldn't read the time of the last unread message, so it counts as now: %s", type(error).__name__)
        return now.isoformat()


def _all_known(now: datetime) -> list[str]:
    in_the_file = _in_the_file(now)
    return _times if in_the_file in _times else [*_times, in_the_file]


def _keep(times: list[str], now: datetime) -> None:
    _times[:] = [at for at in times if at >= oldest_that_counts(now)]
    try:
        if _times:
            memory_versions.write_privately(state_file(), json.dumps({"at": max(_times)}))
        else:
            state_file().unlink(missing_ok=True)
    except OSError as error:
        log.warning("couldn't write the time of the last unread message: %s", type(error).__name__)


@contextlib.contextmanager
def _alone():
    with _lock:
        try:
            folder = os.open(state_file().parent, os.O_RDONLY)
        except OSError:
            yield
            return
        try:
            fcntl.flock(folder, fcntl.LOCK_EX)
            yield
        finally:
            os.close(folder)


def note(at: str = "") -> str:
    if turn_limits.test_mark():
        return ""
    with _alone():
        now = datetime.now()
        noted = at or (now + timedelta.resolution).isoformat()
        _keep([*(min(known, now.isoformat()) for known in _all_known(now)), noted], now)
    return noted


def settle(noted: str, is_readable: bool, chat: str = "") -> None:
    now = datetime.now()
    with _alone():
        if noted not in _times:
            return
        times = list(_all_known(now))
        if is_readable:
            times.remove(noted)
        elif chat:
            _left_by_chat[chat] = noted
        _keep(times, now)


def left_by_an_earlier_step(chat: str) -> str:
    with _lock:
        for ended in [key for key, noted in _left_by_chat.items() if noted not in _times]:
            del _left_by_chat[ended]
        return _left_by_chat.get(chat, "")


def is_recent(now: datetime, but_for: str = "") -> bool:
    with _lock:
        others = [at for at in _all_known(now) if at != but_for]
    return max(others, default="") >= oldest_that_counts(now)
