import errno
import hashlib
import json
import logging
import os
import re
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Container, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import web_app

PREFIX = "artybox"
CHARACTER_SEGMENTS = ["v1", "artybox", "character"]
AVATAR_SUFFIX = ".vrm"
BYTES_PER_MIB = 1024 * 1024
MAX_AVATAR_BYTES = 64 * BYTES_PER_MIB
MAX_FOLDER_AVATAR_BYTES = 256 * BYTES_PER_MIB
AVATAR_CONTENT_TYPE = "model/gltf-binary"
ROOT = Path(os.environ.get("ARTY_ARTYBOX_DIR", Path(__file__).resolve().parents[1] / "apps" / "artybox" / "site"))
AVATAR_ENV = "ARTYBOX_VRM_FILE"
AVATAR_DIR_ENV = "ARTYBOX_VRM_DIR"
BUNDLED_DEFAULT_PARTS = ("avatars", "default.vrm")
STARTER_CLIPS_FOLDER = "animations"
STARTER_CLIP_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.vrma")
CHARACTERS_SEGMENTS = ["v1", "artybox", "characters"]
CHARACTER_ID_LENGTH = 16
CHARACTER_ID = re.compile(rf"[0-9a-f]{{{CHARACTER_ID_LENGTH}}}")
MAX_LISTED_CHARACTERS = 200
MAX_NAME_CHARACTERS = 80
UNNAMED_CHARACTER = "Character"
TOO_BIG_REASON = "too big"
MANIFEST_NAME = "artybox-addons.json"
MAX_MANIFEST_BYTES = BYTES_PER_MIB
MANIFEST_RETRY_SECONDS = 2
MOST_SECONDS_WITHOUT_A_LIST = 2
NOT_READY = "the folder is still being read, try again in a moment"
FileState = tuple[int, int, int, int]
log = logging.getLogger("brain")
REFUSED_NAME_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Cn", "Zl", "Zp"})
OPEN_FLAGS = sum(getattr(os, name, 0) for name in ("O_RDONLY", "O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_BINARY"))
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'", "script-src 'self'", "style-src 'self'", "font-src 'self'", "connect-src 'self' blob:",
    "img-src 'self' blob: data:", "media-src 'self' blob:", "worker-src 'self' blob:", "manifest-src 'self'",
    "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
))
SECURITY_HEADERS = {**web_app.SECURITY_HEADERS, "Content-Security-Policy": CONTENT_SECURITY_POLICY}
AVATAR_HEADERS = {
    "Content-Type": AVATAR_CONTENT_TYPE,
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def starter_clip(segments: list[str], root: Path) -> Path | None:
    match segments:
        case [_, folder, name] if folder == STARTER_CLIPS_FOLDER and STARTER_CLIP_NAME.fullmatch(name):
            candidate = root.resolve() / folder / name
            return candidate if candidate.resolve() == candidate and candidate.is_file() else None
    return None


def find(segments: list[str], root: Path | None = None) -> Path | None:
    folder = root or ROOT
    return starter_clip(segments, folder) or web_app.find(segments, folder)


def content_type(path: Path) -> str:
    return AVATAR_CONTENT_TYPE if STARTER_CLIP_NAME.fullmatch(path.name) else web_app.content_type(path)


def is_character_route(segments: list[str]) -> bool:
    return segments == CHARACTER_SEGMENTS


def bundled_default() -> Path | None:
    candidate = ROOT.joinpath(*BUNDLED_DEFAULT_PARTS)
    try:
        info = candidate.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_AVATAR_BYTES:
        return None
    return candidate


def avatar_file() -> Path | None:
    configured = os.environ.get(AVATAR_ENV, "").strip()
    if not configured:
        return bundled_default()
    candidate = Path(configured).expanduser().resolve()
    if candidate.suffix.lower() != AVATAR_SUFFIX or not candidate.is_file():
        return None
    if candidate.stat().st_size > MAX_AVATAR_BYTES:
        return None
    return candidate


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    size: int
    path: Path
    file: str | None = None
    state: FileState | None = None


@dataclass(frozen=True)
class Skipped:
    name: str
    size: int


@dataclass(frozen=True)
class FailedOpen:
    try_again_at: float
    logged_reasons: frozenset[str]


@dataclass(frozen=True)
class Scan:
    characters: tuple[Character, ...]
    skipped: tuple[Skipped, ...]
    manifest: dict | None = None
    failed_open: FailedOpen | None = None


class StillBeingRead(OSError):
    pass


class FolderReader:
    def __init__(self):
        self.changed = threading.Condition()
        self.last = None
        self.is_reading = False

    def newest(self, is_current: Callable, read: Callable):
        with self.changed:
            if self.is_reading:
                self.changed.wait_for(lambda: self.last is not None or not self.is_reading, MOST_SECONDS_WITHOUT_A_LIST)
                if self.last is not None:
                    return self.last
                if self.is_reading:
                    raise StillBeingRead(NOT_READY)
            before = self.last
            if before is not None and is_current(before):
                return before
            self.is_reading = True
        try:
            found = read(before)
            self.publish(found)
            return found
        finally:
            with self.changed:
                self.is_reading = False
                self.changed.notify_all()

    def publish(self, found) -> None:
        with self.changed:
            self.last = found
            self.changed.notify_all()


class FolderReaders:
    def __init__(self):
        self.lock = threading.Lock()
        self.by_folder: dict[Path, FolderReader] = {}

    def of(self, folder: Path) -> FolderReader:
        with self.lock:
            if folder not in self.by_folder:
                still_reading = {known: reader for known, reader in self.by_folder.items() if reader.is_reading}
                self.by_folder = {**still_reading, folder: FolderReader()}
            return self.by_folder[folder]


NOTHING_FOUND = Scan((), ())
_readers = FolderReaders()


def is_characters_route(segments: list[str]) -> bool:
    return segments == CHARACTERS_SEGMENTS


def character_route_id(segments: list[str]) -> str | None:
    if len(segments) == len(CHARACTERS_SEGMENTS) + 1 and segments[:-1] == CHARACTERS_SEGMENTS:
        return segments[-1]
    return None


def characters_folder() -> Path | None:
    configured = os.environ.get(AVATAR_DIR_ENV, "").strip()
    return Path(configured).expanduser() if configured else None


def character_id(file_name: str) -> str:
    return hashlib.sha256(file_name.encode("utf-8", "surrogateescape")).hexdigest()[:CHARACTER_ID_LENGTH]


def display_name(file_name: str) -> str:
    stem = os.path.splitext(file_name)[0]
    words = " ".join(stem.replace("_", " ").replace("-", " ").split())
    printable = "".join(character for character in words if character.isprintable())
    return printable[:MAX_NAME_CHARACTERS].strip() or UNNAMED_CHARACTER


def plain_file_name(file_name: str) -> str | None:
    try:
        file_name.encode("utf-8")
    except UnicodeEncodeError:
        return None
    if any(unicodedata.category(character) in REFUSED_NAME_CATEGORIES for character in file_name):
        return None
    return file_name


def file_state(info: os.stat_result) -> FileState:
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def is_hard_linked(info: os.stat_result) -> bool:
    return info.st_nlink > 1


def is_listable(entry: os.DirEntry, suffixes: tuple[str, ...]) -> bool:
    if entry.name.startswith(".") or not entry.name.lower().endswith(suffixes):
        return False
    return not entry.is_symlink() and entry.is_file(follow_symlinks=False)


def listable_files(folder: Path, suffixes: tuple[str, ...]) -> Iterator[tuple[os.DirEntry, os.stat_result]]:
    with os.scandir(folder) as entries:
        for entry in entries:
            if not is_listable(entry, suffixes):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            yield entry, info


def plain_files(folder: Path, suffixes: tuple[str, ...], already_logged: Container[str] = ()) -> tuple[list[Character], list[Skipped]]:
    found = []
    skipped = []
    for entry, info in listable_files(folder, suffixes):
        size = info.st_size
        level = logging.DEBUG if entry.name in already_logged else logging.WARNING
        if is_hard_linked(info):
            log.log(level, "ArtyBox file %r has other hard links, so it is not served", entry.name)
        elif size > MAX_FOLDER_AVATAR_BYTES:
            log.log(level, "ArtyBox file %r is %d bytes, over the %d byte limit, so it is not served", entry.name, size, MAX_FOLDER_AVATAR_BYTES)
            skipped.append(Skipped(display_name(entry.name), size))
        elif size > 0:
            found.append(Character(character_id(entry.name), display_name(entry.name), size, Path(entry.path), plain_file_name(entry.name),
                                   file_state(info)))
    found.sort(key=lambda character: (character.name.casefold(), character.id))
    skipped.sort(key=lambda entry: entry.name.casefold())
    return found, skipped


def scan_characters(folder: Path, failed_before: FailedOpen | None = None) -> Scan:
    found, skipped = plain_files(folder, (AVATAR_SUFFIX,))
    return with_manifest(Scan(tuple(found[:MAX_LISTED_CHARACTERS]), tuple(skipped[:MAX_LISTED_CHARACTERS])), folder, failed_before)


class ManifestNotOpened(OSError):
    pass


def manifest_left_out(reason: str, level: int = logging.WARNING) -> None:
    log.log(level, "ArtyBox %s in the characters folder %s, so it is left out", MANIFEST_NAME, reason)


def with_manifest(scan: Scan, folder: Path, failed_before: FailedOpen | None) -> Scan:
    try:
        return replace(scan, manifest=manifest_in(folder), failed_open=None)
    except ManifestNotOpened as error:
        reason = f"could not be opened ({error.strerror})"
        logged = failed_before.logged_reasons if failed_before else frozenset()
        manifest_left_out(reason, logging.DEBUG if reason in logged else logging.WARNING)
        return replace(scan, manifest=None, failed_open=FailedOpen(time.monotonic() + MANIFEST_RETRY_SECONDS, logged | {reason}))


def manifest_in(folder: Path) -> dict | None:
    try:
        descriptor = os.open(folder / MANIFEST_NAME, OPEN_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno != errno.ELOOP:
            raise ManifestNotOpened(error.errno, error.strerror) from error
        manifest_left_out("is a link")
        return None
    try:
        info = os.fstat(descriptor)
    except OSError:
        os.close(descriptor)
        raise
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        manifest_left_out("is not a plain file")
        return None
    if is_hard_linked(info):
        os.close(descriptor)
        manifest_left_out("has other hard links")
        return None
    with os.fdopen(descriptor, "rb") as handle:
        if info.st_size > MAX_MANIFEST_BYTES:
            manifest_left_out(f"is {info.st_size} bytes, over the {MAX_MANIFEST_BYTES} byte limit")
            return None
        raw = handle.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        manifest_left_out(f"grew over the {MAX_MANIFEST_BYTES} byte limit while it was read")
        return None
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except RecursionError:
        manifest_left_out("is nested too deeply")
        return None
    except (UnicodeDecodeError, ValueError):
        manifest_left_out("is not UTF-8 JSON")
        return None
    if not isinstance(manifest, dict):
        manifest_left_out("does not hold a JSON object")
        return None
    try:
        json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    except RecursionError:
        manifest_left_out("is nested too deeply")
        return None
    except UnicodeEncodeError:
        manifest_left_out("holds text that is not valid UTF-8")
        return None
    return manifest


def manifest_stamp(folder: Path) -> tuple[int, int] | None:
    try:
        info = (folder / MANIFEST_NAME).lstat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size


def is_to_be_tried_again(scan: Scan) -> bool:
    return scan.failed_open is not None and time.monotonic() >= scan.failed_open.try_again_at


def current_scan() -> Scan:
    folder = characters_folder()
    if folder is None:
        return NOTHING_FOUND
    try:
        info = folder.stat()
    except FileNotFoundError:
        return NOTHING_FOUND
    if not stat.S_ISDIR(info.st_mode):
        return NOTHING_FOUND
    fingerprint = (info.st_mtime_ns, manifest_stamp(folder))

    def is_current(known: tuple[tuple, Scan]) -> bool:
        return known[0] == fingerprint and not is_to_be_tried_again(known[1])

    def read(before: tuple[tuple, Scan] | None) -> tuple[tuple, Scan]:
        failed_before = before[1].failed_open if before else None
        if before and before[0] == fingerprint:
            return fingerprint, with_manifest(before[1], folder, failed_before)
        return fingerprint, scan_characters(folder, failed_before)

    _, scanned = _readers.of(folder).newest(is_current, read)
    return replace(scanned, characters=tuple(filter(None, map(as_it_is_now, scanned.characters))))


def as_it_is_now(character: Character) -> Character | None:
    try:
        info = character.path.lstat()
    except FileNotFoundError:
        return None
    if is_hard_linked(info):
        log.warning("ArtyBox file %r has other hard links, so it is not served", character.path.name)
        return None
    return replace(character, state=file_state(info)) if stat.S_ISREG(info.st_mode) else None


def list_characters() -> tuple[Character, ...]:
    return current_scan().characters


def public_listing(scan: Scan) -> dict:
    return {
        "characters": [{"id": character.id, "name": character.name, "size": character.size, "file": character.file}
                       for character in scan.characters],
        "skipped": [{"name": entry.name, "reason": TOO_BIG_REASON, "size": entry.size} for entry in scan.skipped],
        "manifest": scan.manifest,
    }


def character_by_id(wanted: str) -> Character | None:
    if not CHARACTER_ID.fullmatch(wanted):
        return None
    return next((character for character in list_characters() if character.id == wanted), None)


def open_character(character: Character):
    try:
        descriptor = os.open(character.path, OPEN_FLAGS)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            return None
        raise
    handle = os.fdopen(descriptor, "rb")
    try:
        info = os.fstat(handle.fileno())
    except OSError:
        handle.close()
        raise
    if is_hard_linked(info):
        handle.close()
        log.warning("ArtyBox file %r has other hard links, so it is not served", character.path.name)
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FOLDER_AVATAR_BYTES:
        handle.close()
        return None
    return handle


def open_the_checked_file(find: Callable[[], Character | None], open_found: Callable = open_character):
    checked = find()
    handle = open_found(checked) if checked else None
    if handle is None:
        return None
    try:
        if file_state(os.fstat(handle.fileno())) == checked.state and find() == checked:
            return handle
    except OSError:
        handle.close()
        raise
    handle.close()
    return None
