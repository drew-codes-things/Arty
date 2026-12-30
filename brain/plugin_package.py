import base64
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import plugin_permissions
import policy
import skill_shape
import skill_store

from plugin_permissions import PluginError

MANIFEST = "plugin.json"
EXTRA_FILES = frozenset({"README.md", "LICENSE"})
FORMAT = 1
FIELDS = frozenset({"format", "name", "version", "about", "permissions", "tools", "skills", "content_hash"})
TOOL_FIELDS = frozenset({"name", "about", "file", "inputs"})
INPUT_FIELDS = frozenset({"type", "about", "needed"})
SKILL_FIELDS = frozenset({"name", "topics", "steps"})
INPUT_TYPES = frozenset({"string", "integer", "number", "boolean"})
ARCHIVE_ENDING = ".zip"
PACKINGS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
IS_LOCKED = 0x1
MODE_SHIFT = 16
MOST_FILES = 20
MOST_FILE_BYTES = 100_000
MOST_PACKAGE_BYTES = 500_000
MOST_ABOUT_CHARS = 200
MOST_TOOL_WORDS_CHARS = 500
MOST_WORDS_CHARS = 1_000
MOST_NAME_CHARS = 24
MOST_TOOL_NAME_CHARS = 28
MOST_TOOLS = 10
MOST_SKILLS = 5
MOST_INPUTS = 8
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
TOOL_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}(?:\.[A-Za-z0-9]{1,8})?")
CODE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}\.py")
OPEN_FLAGS = os.O_RDONLY | sum(getattr(os, name, 0) for name in ("O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_BINARY"))
UNREADABLE = (zipfile.BadZipFile, zlib.error, OSError, EOFError, RuntimeError, NotImplementedError, ValueError)


@dataclass(frozen=True)
class Package:
    manifest: dict
    files: dict

    @property
    def name(self) -> str:
        return self.manifest["name"]

    @property
    def version(self) -> str:
        return self.manifest["version"]

    @property
    def content_hash(self) -> str:
        return self.manifest["content_hash"]

    @property
    def permissions(self) -> dict:
        return plugin_permissions.checked(self.manifest["permissions"])


def version_key(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def content_hash(manifest: dict, files: dict) -> str:
    described = json.dumps({key: value for key, value in manifest.items() if key != "content_hash"}, sort_keys=True,
                           separators=(",", ":"))
    parts = {MANIFEST: described, **files}
    listing = "".join(f"{hashlib.sha256(parts[name].encode()).hexdigest()}  {name}\n" for name in sorted(parts))
    return "sha256:" + hashlib.sha256(listing.encode()).hexdigest()


def plain_file_name(name: str) -> str:
    if not FILE_NAME.fullmatch(name):
        raise PluginError(f"it holds {name[:60]!r}, and a plugin's files have plain names and no folders")
    return name


def note_name(name: str, seen: set[str]) -> None:
    if plain_file_name(name).casefold() in seen:
        raise PluginError(f"it holds {name} twice")
    seen.add(name.casefold())
    if len(seen) > MOST_FILES:
        raise PluginError(f"it holds more than {MOST_FILES} files")


def limited(handle, name: str) -> bytes:
    data = handle.read(MOST_FILE_BYTES + 1)
    if len(data) > MOST_FILE_BYTES:
        raise PluginError(f"{name} is bigger than {MOST_FILE_BYTES} bytes")
    return data


@contextlib.contextmanager
def opened(path):
    descriptor = os.open(path, OPEN_FLAGS)
    try:
        found = os.fstat(descriptor)
        is_the_named_file = os.path.samestat(found, os.lstat(path))
        if not is_the_named_file or not stat.S_ISREG(found.st_mode) or found.st_nlink != 1:
            raise PluginError(f"{os.path.basename(path)[:60]!r} is a link, or isn't a plain file")
        with open(descriptor, "rb", closefd=False) as handle:
            yield handle
    finally:
        os.close(descriptor)


def folder_files(folder: Path) -> dict[str, bytes]:
    found, seen = {}, set()
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                raise PluginError(f"it holds {entry.name[:60]!r}, which is a link or a folder")
            note_name(entry.name, seen)
            with opened(entry.path) as handle:
                found[entry.name] = limited(handle, entry.name)
    return found


def check_member(member: zipfile.ZipInfo) -> None:
    kind = stat.S_IFMT(member.external_attr >> MODE_SHIFT)
    if member.is_dir() or kind not in (0, stat.S_IFREG):
        raise PluginError(f"it holds {member.orig_filename[:60]!r}, which is a link or a folder")
    if member.flag_bits & IS_LOCKED or member.compress_type not in PACKINGS:
        raise PluginError("it is locked with a password or packed in a way I don't read")


def check_size(size: int) -> None:
    if size > MOST_PACKAGE_BYTES:
        raise PluginError(f"it is bigger than {MOST_PACKAGE_BYTES} bytes")


def archive_files(path: Path) -> dict[str, bytes]:
    with opened(path) as packed:
        check_size(os.fstat(packed.fileno()).st_size)
        return unpacked(packed)


def sent_files(data: str) -> dict[str, bytes]:
    check_size(len(data) // 4 * 3 - data[-2:].count("="))
    return unpacked(io.BytesIO(base64.b64decode(data, validate=True)))


def unpacked(packed) -> dict[str, bytes]:
    found, seen = {}, set()
    with zipfile.ZipFile(packed) as archive:
        for member in archive.infolist():
            check_member(member)
            note_name(member.orig_filename, seen)
            with archive.open(member) as handle:
                found[member.orig_filename] = limited(handle, member.orig_filename)
    return found


def is_a_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def raw_files(path: Path) -> dict[str, bytes]:
    if is_a_link(path):
        raise PluginError("it is a link, not a folder or an archive")
    if path.is_dir():
        return folder_files(path)
    if path.is_file() and path.suffix == ARCHIVE_ENDING:
        return archive_files(path)
    raise PluginError(f"it isn't there, or it isn't a folder or a {ARCHIVE_ENDING} archive")


def without_repeats(pairs: list[tuple]) -> dict:
    named = dict(pairs)
    if len(named) != len(pairs):
        raise PluginError(f"its {MANIFEST} names the same thing twice")
    return named


def parsed_manifest(text: str) -> dict:
    try:
        manifest = json.loads(text, object_pairs_hook=without_repeats)
    except PluginError:
        raise
    except (ValueError, RecursionError):
        raise PluginError(f"its {MANIFEST} isn't readable JSON") from None
    if not isinstance(manifest, dict):
        raise PluginError(f"its {MANIFEST} isn't a plugin manifest")
    return manifest


def check_fields(given, fields: frozenset, what: str, optional: frozenset = frozenset()) -> None:
    if not isinstance(given, dict):
        raise PluginError(f"{what} isn't written as named fields")
    if odd := sorted(set(given) - fields) or sorted(fields - optional - set(given)):
        raise PluginError(f"{what} has an unknown or missing field: {odd[0][:40]!r}")


def is_name(value, shape: re.Pattern, most: int) -> bool:
    return isinstance(value, str) and len(value) <= most and bool(shape.fullmatch(value))


def check_about(text, what: str) -> None:
    is_plain = isinstance(text, str) and text.strip() and len(text) <= MOST_ABOUT_CHARS and text.isprintable()
    if not is_plain or policy.pretends_to_ask(text):
        raise PluginError(f"what it says about {what} must be one plain line of at most {MOST_ABOUT_CHARS} characters")


def check_list(values, most: int, what: str) -> None:
    if not isinstance(values, list) or len(values) > most:
        raise PluginError(f"its {what} must be a list of at most {most}")


def check_input(tool: str, name: str, given) -> None:
    what = f"an input of its tool {tool}"
    if not skill_shape.INPUT_NAME.fullmatch(name):
        raise PluginError(f"{what} has a name I can't use")
    check_fields(given, INPUT_FIELDS, what, optional=frozenset({"needed"}))
    if given["type"] not in tuple(INPUT_TYPES) or not isinstance(given.get("needed", False), bool):
        raise PluginError(f"{what} has a type I don't know")
    check_about(given["about"], what)


def check_tool(tool, files: dict) -> None:
    check_fields(tool, TOOL_FIELDS, "one of its tools")
    if not is_name(tool["name"], TOOL_NAME, MOST_TOOL_NAME_CHARS):
        raise PluginError("one of its tools has a name I can't use: small letters, digits and single underscores only")
    check_about(tool["about"], f"its tool {tool['name']}")
    if not isinstance(tool["file"], str) or not CODE_NAME.fullmatch(tool["file"]) or not files.get(tool["file"], "").strip():
        raise PluginError(f"its tool {tool['name']} names a Python file that isn't in it")
    if not isinstance(tool["inputs"], dict) or len(tool["inputs"]) > MOST_INPUTS:
        raise PluginError(f"its tool {tool['name']} must have at most {MOST_INPUTS} named inputs")
    for name, given in tool["inputs"].items():
        check_input(tool["name"], name, given)


def is_a_skill(skill: dict) -> bool:
    try:
        return skill_shape.is_valid(skill)
    except TypeError:
        return False


def check_skill(skill) -> None:
    check_fields(skill, SKILL_FIELDS, "one of its skills")
    try:
        skill_store.plain_name(skill["name"])
    except skill_store.SkillError as error:
        raise PluginError(f"one of its skills has a name I can't use. {error}") from None
    if not is_a_skill(skill):
        raise PluginError(f"its skill {skill['name']!r} has steps I can't check")


def check_names_once(named: list[dict], what: str) -> None:
    names = [given["name"].casefold() for given in named]
    if len(set(names)) != len(names):
        raise PluginError(f"two of its {what} have the same name")


def words_of(tool: dict) -> int:
    return len(tool["about"]) + sum(len(given["about"]) for given in tool["inputs"].values())


def check_amount_of_words(manifest: dict) -> None:
    for tool in manifest["tools"]:
        if words_of(tool) > MOST_TOOL_WORDS_CHARS:
            raise PluginError(f"what it says about its tool {tool['name']} and its inputs is longer than {MOST_TOOL_WORDS_CHARS} characters together")
    if len(manifest["about"]) + sum(map(words_of, manifest["tools"])) > MOST_WORDS_CHARS:
        raise PluginError(f"what it says about itself and its tools is longer than {MOST_WORDS_CHARS} characters together")


def check_manifest(manifest: dict, files: dict) -> None:
    check_fields(manifest, FIELDS, "its manifest")
    if manifest["format"] is True or manifest["format"] != FORMAT:
        raise PluginError("it is made for a plugin format I don't know")
    if not is_name(manifest["name"], NAME, MOST_NAME_CHARS):
        raise PluginError(f"its name must be at most {MOST_NAME_CHARS} small letters, digits and single hyphens")
    if not isinstance(manifest["version"], str) or not VERSION.fullmatch(manifest["version"]):
        raise PluginError("its version must look like 1.0.0")
    check_about(manifest["about"], "itself")
    check_list(manifest["tools"], MOST_TOOLS, "tools")
    check_list(manifest["skills"], MOST_SKILLS, "skills")
    for tool in manifest["tools"]:
        check_tool(tool, files)
    check_amount_of_words(manifest)
    for skill in manifest["skills"]:
        check_skill(skill)
    check_names_once(manifest["tools"], "tools")
    check_names_once(manifest["skills"], "skills")
    if not manifest["tools"] and not manifest["skills"]:
        raise PluginError("it has no tools and no skills")
    if unnamed := sorted(set(files) - EXTRA_FILES - {tool["file"] for tool in manifest["tools"]}):
        raise PluginError(f"it holds {unnamed[0]}, which its manifest doesn't mention")
    plugin_permissions.checked(manifest["permissions"])
    if manifest["content_hash"] != content_hash(manifest, files):
        raise PluginError("its files or manifest don't match its content hash, so it was changed or damaged")


def as_text(files: dict[str, bytes]) -> dict[str, str]:
    try:
        texts = {name: data.decode("utf-8") for name, data in files.items()}
    except UnicodeDecodeError:
        raise PluginError("one of its files isn't plain UTF-8 text") from None
    if any("\x00" in text for text in texts.values()):
        raise PluginError("one of its files isn't plain text")
    return texts


def read(path: Path) -> Package:
    return package_from(raw_files, path)


def read_sent(data: str) -> Package:
    return package_from(sent_files, data)


def package_from(read_files, given) -> Package:
    try:
        found = read_files(given)
    except PluginError:
        raise
    except UNREADABLE:
        raise PluginError("it can't be read") from None
    if sum(map(len, found.values())) > MOST_PACKAGE_BYTES:
        raise PluginError(f"its files are bigger than {MOST_PACKAGE_BYTES} bytes together")
    files = as_text(found)
    if MANIFEST not in files:
        raise PluginError(f"it has no {MANIFEST} at its top")
    manifest = parsed_manifest(files.pop(MANIFEST))
    check_manifest(manifest, files)
    return Package(manifest, files)
