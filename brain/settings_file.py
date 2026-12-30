import contextlib
import json
import os
import stat
import tempfile
import threading
from pathlib import Path

UNREADABLE = "Arty's settings file can't be read, so nothing was changed"
ORDINARY_BITS = 0o777
lock = threading.RLock()


class UnreadableSettingsFile(OSError):
    pass


class MissingSettingsFile(UnreadableSettingsFile):
    pass


def read(path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        kind = MissingSettingsFile if isinstance(error, FileNotFoundError) else UnreadableSettingsFile
        raise kind(f"{UNREADABLE} ({type(error).__name__})") from None
    if not isinstance(raw, dict):
        raise UnreadableSettingsFile(UNREADABLE)
    return raw


def write(path, raw: dict) -> None:
    real = Path(os.path.realpath(path))
    mode = stat.S_IMODE(real.stat().st_mode) & ORDINARY_BITS
    handle, temporary = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.", suffix=".new")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(raw, indent=2) + "\n")
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, real)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def change(path, changed) -> dict:
    with lock:
        raw = read(path)
        wanted = changed(raw)
        if wanted != raw:
            write(path, wanted)
        return wanted
