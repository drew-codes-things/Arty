import contextlib
import hashlib
import re
import shutil
import sqlite3
import threading
from pathlib import Path

import turn_limits

FOLDER = "tests"
DATABASE, RECORD, MEMORY = "arty.db", "test.json", "memory.json"
STATE, SEEDS, CONVERSATIONS, FILES, CHATS = "state", "seeds", "conversations", "files", "chats"
MARK = re.compile(r"[a-z0-9][a-z0-9-]{0,39}~[0-9a-f]{8}")
OWNER_ONLY_FOLDER = 0o700
FIRST_TEST_ROW = 1_000_001
PLACE_KEY_CHARS = 12
GONE = "this test was cleared, so nothing more is kept for it"
HELD = "test mode: not sent. {what} would leave Arty, so it isn't done in a test"
_seeding = threading.RLock()
kept_in_memory: list["KeptInMemory"] = []


class TestIsGone(sqlite3.OperationalError, OSError):
    pass


class HeldInTestMode(OSError):
    pass


def root() -> Path:
    import store

    return Path(store.DB_FILE).parent / FOLDER


def folder_of(mark: str) -> Path:
    return root() / mark


def is_open(mark: str) -> bool:
    return bool(MARK.fullmatch(mark)) and (folder_of(mark) / RECORD).is_file()


def open_marks() -> list[str]:
    try:
        names = sorted(path.name for path in root().iterdir())
    except OSError:
        return []
    return [name for name in names if is_open(name)]


def current_folder() -> Path | None:
    mark = turn_limits.test_mark()
    if not mark:
        return None
    if not is_open(mark):
        raise TestIsGone(GONE)
    return folder_of(mark)


class KeptInMemory:
    def __init__(self, make):
        self.make, self.of_tests = make, {}
        kept_in_memory.append(self)

    def here(self, live):
        mark = turn_limits.test_mark()
        if not mark:
            return live
        return self.of_tests.setdefault(mark, self.make()) if is_open(mark) else self.make()


def forget_in_memory(mark: str) -> None:
    for kept in kept_in_memory:
        kept.of_tests.pop(mark, None)


def is_for_here(row_id: int) -> bool:
    return not turn_limits.test_mark() or row_id >= FIRST_TEST_ROW


def outside_the_test():
    return turn_limits.for_turn(turn_limits.current()._replace(test=""))


def stay_inside(what: str) -> None:
    if turn_limits.test_mark():
        raise HeldInTestMode(HELD.format(what=what))


def database() -> str:
    folder = current_folder()
    return str(folder / DATABASE) if folder is not None else ""


def is_inside(path: Path, folder: Path) -> bool:
    return Path(path).is_relative_to(folder)


def place_name(path: Path) -> str:
    return f"{hashlib.sha256(str(path.parent).encode()).hexdigest()[:PLACE_KEY_CHARS]}-{path.name}"


def copied(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target)
    elif source.exists():
        shutil.copyfile(source, target)


def place(path: Path) -> Path:
    folder = current_folder()
    if folder is None or is_inside(path, folder):
        return path
    own, seed = folder / STATE / place_name(path), folder / SEEDS / place_name(path)
    with _seeding:
        if not seed.exists():
            copied(path, own)
            copied(own, seed) if own.exists() else seed.touch()
    return own


def chat_folders(folder: Path) -> list[Path]:
    test = current_folder()
    if test is None or is_inside(folder, test):
        return [folder]
    return [test / CONVERSATIONS, folder]


def files_folder(folder: Path) -> Path:
    test = current_folder()
    return folder if test is None else test / FILES


def is_changed(own: Path, seed: Path) -> bool:
    return not seed.is_file() or seed.read_bytes() != own.read_bytes()


def changed_state(folder: Path) -> list[str]:
    changed = {}
    for own in sorted((folder / STATE).rglob("*")):
        inside = own.relative_to(folder / STATE)
        if own.is_file() and own.suffix != ".tmp" and is_changed(own, folder / SEEDS / inside):
            changed[inside.parts[0].split("-", 1)[-1]] = True
    return list(changed)


def private_folder(path: Path) -> Path:
    path.mkdir(mode=OWNER_ONLY_FOLDER, parents=True, exist_ok=True)
    path.chmod(OWNER_ONLY_FOLDER)
    return path


@contextlib.contextmanager
def in_test(mark: str):
    with turn_limits.for_turn(turn_limits.current()._replace(test=mark)) as limits:
        yield limits
