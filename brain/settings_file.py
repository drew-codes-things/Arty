import contextlib
import errno
import json
import os
import re
import stat
import tempfile
import threading
import time
from pathlib import Path

import file_lock

UNREADABLE = "Arty's settings file can't be read, so nothing was changed"
BUSY_WITH = "Another program{who} is changing Arty's settings file right now, so nothing was changed. Try again in a moment."
BUSY = BUSY_WITH.format(who="")
NO_LOCK = "Arty's settings file can't be locked, so nothing was changed"
LOCK_ENDING = ".lock"
MOST_SECONDS_WAITED = 10
SECONDS_BETWEEN_TRIES = 0.005
HELD_ELSEWHERE = frozenset({errno.EAGAIN, errno.EACCES, errno.EDEADLK})
ORDINARY_BITS = 0o777
PROGRAMS = Path("/proc")
RUNS_A_FILE = re.compile(r"(?:python[\d.]*|sh|bash|dash)")
PLAIN_NAME = re.compile(r"[\w.+-]{1,60}", re.ASCII)
lock = threading.RLock()
_folders_held: set[Path] = set()


class UnreadableSettingsFile(OSError):
    pass


class BusySettingsFile(UnreadableSettingsFile):
    pass


def folder_of(path) -> Path:
    return Path(os.path.realpath(path)).parent


def opened_for_the_lock(path, folder: Path):
    try:
        if file_lock.fcntl is None:
            return open(folder / f"{Path(path).name}{LOCK_ENDING}", "ab")
        return os.open(folder, os.O_RDONLY)
    except OSError as error:
        raise UnreadableSettingsFile(f"{NO_LOCK} ({type(error).__name__})") from None


def close_the_lock(handle) -> None:
    if file_lock.fcntl is None:
        handle.close()
    else:
        os.close(handle)


def name_of_the_program(number: str) -> str:
    name = (PROGRAMS / number / "comm").read_text(encoding="utf-8", errors="replace").strip()
    words = (PROGRAMS / number / "cmdline").read_text(encoding="utf-8", errors="replace").split("\0")
    if RUNS_A_FILE.fullmatch(name) and "-c" not in words:
        name = next((os.path.basename(word) for word in words[1:] if word and not word.startswith("-")), name)
    return name if PLAIN_NAME.fullmatch(name) else ""


def who_holds(handle) -> str:
    try:
        found = os.fstat(handle if isinstance(handle, int) else handle.fileno())
        place = f"{os.major(found.st_dev):02x}:{os.minor(found.st_dev):02x}:{found.st_ino}"
        locks = map(str.split, (PROGRAMS / "locks").read_text(encoding="utf-8").splitlines())
        number = next(words[4] for words in locks if words[1] == "FLOCK" and words[5] == place)
        name = name_of_the_program(number)
    except (OSError, AttributeError, IndexError, StopIteration):
        return ""
    return f" ({name}, process {number})" if name else ""


def wait_for_the_lock(handle, ends: float) -> None:
    while True:
        try:
            return file_lock.hold(handle, waits=False)
        except OSError as error:
            if error.errno not in HELD_ELSEWHERE:
                raise UnreadableSettingsFile(f"{NO_LOCK} ({type(error).__name__})") from None
        if time.monotonic() >= ends:
            raise BusySettingsFile(BUSY_WITH.format(who=who_holds(handle)))
        time.sleep(SECONDS_BETWEEN_TRIES)


def is_still_there(handle, path, folder: Path) -> bool:
    place = folder if file_lock.fcntl is not None else folder / f"{Path(path).name}{LOCK_ENDING}"
    try:
        return folder == folder_of(path) and os.path.samestat(os.fstat(handle if isinstance(handle, int) else handle.fileno()), os.stat(place))
    except OSError:
        return False


def folder_locked_for(path, ends: float):
    while True:
        folder = folder_of(path)
        handle = opened_for_the_lock(path, folder)
        try:
            wait_for_the_lock(handle, ends)
        except BaseException:
            close_the_lock(handle)
            raise
        if is_still_there(handle, path, folder):
            return folder, handle
        close_the_lock(handle)


@contextlib.contextmanager
def held(path):
    ends = time.monotonic() + MOST_SECONDS_WAITED
    if not lock.acquire(timeout=MOST_SECONDS_WAITED):
        raise BusySettingsFile(BUSY)
    try:
        if folder_of(path) in _folders_held:
            yield
            return
        folder, handle = folder_locked_for(path, ends)
        _folders_held.add(folder)
        try:
            yield
        finally:
            _folders_held.discard(folder)
            close_the_lock(handle)
    finally:
        lock.release()


def read(path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise UnreadableSettingsFile(f"{UNREADABLE} ({type(error).__name__})") from None
    if not isinstance(raw, dict):
        raise UnreadableSettingsFile(UNREADABLE)
    return raw


def write(path, raw: dict) -> None:
    real = Path(os.path.realpath(path))
    earlier = real.stat()
    mode = stat.S_IMODE(earlier.st_mode) & ORDINARY_BITS
    handle, temporary = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(raw, indent=2) + "\n")
            file.flush()
            os.fsync(file.fileno())
        if hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(temporary, earlier.st_uid, earlier.st_gid)
        os.chmod(temporary, mode)
        os.replace(temporary, real)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def change(path, changed) -> dict:
    with held(path):
        raw = read(path)
        wanted = changed(raw)
        if wanted != raw:
            write(path, wanted)
        return wanted
