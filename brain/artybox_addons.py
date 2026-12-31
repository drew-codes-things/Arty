import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import artybox_app
import licence_grammar

ADDONS_SEGMENTS = ["v1", "artybox", "addons"]
OWN_PAGE_HEADER = "X-ArtyBox-Own-Page"
OWN_PAGE_MARK = "1"
ITEM_SUFFIX, ANIMATION_SUFFIX = ".glb", ".vrma"
SUFFIXES = (ITEM_SUFFIX, ANIMATION_SUFFIX)
ITEM_KIND, ANIMATION_KIND = "item", "animation"
BINARY_GLTF_2 = b"glTF" + (2).to_bytes(4, "little")
UNKNOWN_LICENCE = "licence unknown"
WORDS_FOR_UNKNOWN = frozenset({"unknown", UNKNOWN_LICENCE, "license unknown", "unknown licence", "unknown license",
                               "no licence", "no license", "none", "tbd", "n/a", "-", "?"})
NOT_TO_BE_PASSED_ON = ("licence doesn't say it may be passed on: \"{part}\" wasn't understood. "
                       "Set the licence by its short name alone, such as CC-BY-4.0")
WRONG_TYPE_REASON = "wrong type"
UNREADABLE_REASON = "unreadable"
GONE = "gone"
LICENCE_FIELDS = ("licence", "license")
AUTHOR_FIELDS = ("author",)
NAME_FIELDS = ("name",)
MAX_STATED_CHARACTERS = 200
log = logging.getLogger("brain")


@dataclass(frozen=True)
class Addon:
    found: artybox_app.Character
    licence: str | None
    author: str | None
    why_held_back: str | None = None


@dataclass(frozen=True)
class LeftOut:
    name: str
    reason: str
    size: int


@dataclass(frozen=True)
class Addons:
    listed: tuple[Addon, ...] = ()
    left_out: tuple[LeftOut, ...] = ()
    manifest: dict | None = None


@dataclass(frozen=True)
class FolderState:
    folder: Path | None = None
    files: dict[str, artybox_app.FileState] = field(default_factory=dict)
    manifest: artybox_app.FileState | None = None


@dataclass(frozen=True)
class Reading:
    state: FolderState = FolderState()
    addons: tuple[Addon, ...] = ()
    left_out: tuple[LeftOut, ...] = ()
    manifest: dict | None = None
    reasons: dict[str, str | None] = field(default_factory=dict)
    is_manifest_unread: bool = False

    @property
    def has_failed_reads(self) -> bool:
        return self.is_manifest_unread or UNREADABLE_REASON in self.reasons.values()


_readers = artybox_app.FolderReaders()


def is_addons_route(segments: list[str]) -> bool:
    return segments == ADDONS_SEGMENTS


def addon_route_id(segments: list[str]) -> str | None:
    if len(segments) == len(ADDONS_SEGMENTS) + 1 and segments[:-1] == ADDONS_SEGMENTS:
        return segments[-1]
    return None


def is_own_page(headers) -> bool:
    return headers.get(OWN_PAGE_HEADER, "").strip() == OWN_PAGE_MARK


def shown_words(text: str) -> str:
    return " ".join("".join(character for character in text if character.isspace() or character.isprintable()).split())


def says_something(words: str) -> bool:
    visible = " ".join(licence_grammar.PRINTABLE_BUT_INVISIBLE.sub("", words).split())
    return bool(visible) and visible.casefold() not in WORDS_FOR_UNKNOWN


def stated(entries: list[dict], fields: tuple[str, ...]) -> list[str]:
    values = (entry.get(field) for entry in entries for field in fields)
    return [words for words in (shown_words(value) for value in values if isinstance(value, str)) if says_something(words)]


def part_not_understood(texts: list[str], names: list[str]) -> str | None:
    return next((part for text in texts if (part := licence_grammar.part_not_understood(text, names)) is not None), None)


def licence_among(texts: list[str], names: list[str] | None = None) -> str | None:
    return texts[0][:MAX_STATED_CHARACTERS] if texts and part_not_understood(texts, names or []) is None else None


def why_held_back(texts: list[str], names: list[str]) -> str | None:
    if not texts:
        return UNKNOWN_LICENCE
    part = part_not_understood(texts, names)
    return None if part is None else NOT_TO_BE_PASSED_ON.format(part=licence_grammar.named_part(part))


def entries_by_file(manifest: dict | None) -> dict[str, list[dict]]:
    found = {}
    for section in (manifest or {}).values():
        for entry in section if isinstance(section, list) else ():
            if isinstance(entry, dict) and isinstance(entry.get("file"), str):
                found.setdefault(entry["file"], []).append(entry)
    return found


def open_addon(found: artybox_app.Character):
    handle = artybox_app.open_character(found)
    if handle is None:
        return None
    try:
        is_right_type = handle.read(len(BINARY_GLTF_2)) == BINARY_GLTF_2
        handle.seek(0)
    except OSError:
        handle.close()
        raise
    if is_right_type:
        return handle
    handle.close()
    return None


def level_for_failure(is_already_logged: bool) -> int:
    return logging.DEBUG if is_already_logged else logging.WARNING


def why_left_out(found: artybox_app.Character, was_unreadable: bool) -> str | None:
    try:
        handle = open_addon(found)
    except OSError as error:
        log.log(level_for_failure(was_unreadable), "ArtyBox file %r could not be read (%s), so it is not served", found.path.name, error.strerror)
        return UNREADABLE_REASON
    if handle is None and artybox_app.as_it_is_now(found) is None:
        return GONE
    if handle is None:
        log.warning("ArtyBox file %r is not a binary glTF 2 file, so it is not served", found.path.name)
        return WRONG_TYPE_REASON
    handle.close()
    return None


def manifest_state(folder: Path) -> artybox_app.FileState | None:
    try:
        return artybox_app.file_state((folder / artybox_app.MANIFEST_NAME).lstat())
    except FileNotFoundError:
        return None


def folder_state(folder: Path) -> FolderState:
    files = {entry.name: artybox_app.file_state(info) for entry, info in artybox_app.listable_files(folder, SUFFIXES)}
    return FolderState(folder, files, manifest_state(folder))


def manifest_or_failure(folder: Path, was_unread: bool) -> tuple[dict | None, bool]:
    try:
        return artybox_app.manifest_in(folder), False
    except OSError as error:
        artybox_app.manifest_left_out(f"could not be read ({error.strerror})", level_for_failure(was_unread))
        return None, True


def addon_of(found: artybox_app.Character, entries: dict[str, list[dict]]) -> Addon:
    about = entries.get(found.file, [])
    texts = stated(about, LICENCE_FIELDS)
    names = [found.name, *stated(about, NAME_FIELDS)]
    author = next(iter(stated(about, AUTHOR_FIELDS)), None)
    return Addon(found, licence_among(texts, names), author and author[:MAX_STATED_CHARACTERS], why_held_back(texts, names))


def read_folder(now: FolderState, before: Reading, publish: Callable[[Reading], None]) -> Reading:
    is_same_folder = now.folder == before.state.folder
    unchanged = {name for name, state in now.files.items() if is_same_folder and before.state.files.get(name) == state}
    files, too_big = artybox_app.plain_files(now.folder, SUFFIXES, already_logged=unchanged)
    is_same_manifest = is_same_folder and now.manifest == before.state.manifest
    if is_same_manifest and not before.is_manifest_unread:
        manifest, is_manifest_unread = before.manifest, False
    else:
        manifest, is_manifest_unread = manifest_or_failure(now.folder, was_unread=is_same_manifest)
    entries = entries_by_file(manifest)
    known = {name: reason for name, reason in before.reasons.items() if name in unchanged}

    def reading_of(reasons: dict[str, str | None], state: FolderState) -> Reading:
        looked_at = [(found, reasons[found.path.name]) for found in files if found.path.name in reasons]
        addons = tuple(addon_of(found, entries) for found, reason in looked_at if reason is None)
        left_out = [LeftOut(entry.name, artybox_app.TOO_BIG_REASON, entry.size) for entry in too_big]
        left_out += [LeftOut(found.name, reason, found.size) for found, reason in looked_at if reason is not None]
        return Reading(state, addons, tuple(left_out), manifest, reasons, is_manifest_unread)

    if is_same_folder:
        publish(reading_of(known, replace(now, files={name: now.files[name] for name in unchanged})))
    reasons = {}
    for found in files:
        name = found.path.name
        was_unreadable = known.get(name) == UNREADABLE_REASON
        reason = known[name] if name in known and not was_unreadable else why_left_out(found, was_unreadable)
        if reason != GONE:
            reasons[name] = reason
    return reading_of(reasons, now)


def as_it_is_now(reading: Reading) -> Reading:
    now = folder_state(reading.state.folder)
    if now == reading.state:
        return reading
    same_files = {name for name, state in now.files.items() if reading.state.files.get(name) == state}
    shown_names = set(map(artybox_app.display_name, same_files))
    is_same_manifest = now.manifest == reading.state.manifest
    addons = tuple(addon for addon in reading.addons if is_same_manifest and addon.found.path.name in same_files)
    left_out = tuple(entry for entry in reading.left_out if entry.name in shown_names)
    return replace(reading, addons=addons, left_out=left_out, manifest=reading.manifest if is_same_manifest else None)


def current_reading(folder: Path) -> Reading:
    now = folder_state(folder)

    def is_current(known: Reading) -> bool:
        return now == known.state and not known.has_failed_reads

    reader = _readers.of(folder)
    return as_it_is_now(reader.newest(is_current, lambda before: read_folder(now, before or Reading(), reader.publish)))


def current_addons(for_own_page: bool) -> Addons:
    folder = artybox_app.characters_folder()
    if folder is None or not folder.is_dir():
        return Addons()
    reading = current_reading(folder)
    listed = [addon for addon in reading.addons if for_own_page or addon.why_held_back is None]
    held_back = [] if for_own_page else [addon for addon in reading.addons if addon.why_held_back is not None]
    left_out = [*reading.left_out, *(LeftOut(addon.found.name, addon.why_held_back, addon.found.size) for addon in held_back)]
    left_out.sort(key=lambda entry: entry.name.casefold())
    most = artybox_app.MAX_LISTED_CHARACTERS
    return Addons(tuple(listed[:most]), tuple(left_out[:most]), reading.manifest)


def kind_of(found: artybox_app.Character) -> str:
    return ANIMATION_KIND if found.path.name.lower().endswith(ANIMATION_SUFFIX) else ITEM_KIND


def public_listing(addons: Addons) -> dict:
    return {
        "addons": [{"id": addon.found.id, "name": addon.found.name, "kind": kind_of(addon.found), "size": addon.found.size,
                    "file": addon.found.file, "licence": addon.licence or UNKNOWN_LICENCE, "author": addon.author}
                   for addon in addons.listed],
        "skipped": [{"name": entry.name, "reason": entry.reason, "size": entry.size} for entry in addons.left_out],
        "manifest": addons.manifest,
    }


def addon_by_id(wanted: str, for_own_page: bool) -> Addon | None:
    if not artybox_app.CHARACTER_ID.fullmatch(wanted):
        return None
    return next((addon for addon in current_addons(for_own_page).listed if addon.found.id == wanted), None)


def open_listed_addon(wanted: str, for_own_page: bool):
    def find() -> artybox_app.Character | None:
        addon = addon_by_id(wanted, for_own_page)
        return addon.found if addon else None
    return artybox_app.open_the_checked_file(find, open_addon)
