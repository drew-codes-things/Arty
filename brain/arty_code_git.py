import errno
import hashlib
import os
import re
import shlex
import stat
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO

import arty_code_ask_git
import arty_code_checks

GIT = ".git"
DATA_FOLDERS = frozenset({"objects", "logs", "refs", "lfs", "rr-cache"})
DATA_FILES = frozenset({"HEAD", "index", "index.lock", "packed-refs", "shallow", "description", "gc.log", "gc.pid", "ORIG_HEAD", "FETCH_HEAD", "MERGE_HEAD",
                        "MERGE_MODE", "MERGE_MSG", "MERGE_RR", "AUTO_MERGE", "SQUASH_MSG", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD",
                        "COMMIT_EDITMSG", "TAG_EDITMSG"})
CONFIG_FILES = frozenset({"config", "config.worktree"})
WORDS_FOR_GIT_DATA = frozenset({"config", "index", "FETCH_HEAD"})
HUSKY_INNER_FOLDER = "_"
LIST_FOR_PLAIN_SERVERS = os.path.join("info", "refs")
WORKTREES = "worktrees"
LINK_TO_COMMON_FOLDER = b"../..\n"
LINK_TO_GIT_FOLDER = b"gitdir: "
END_OF_LINK_TO_WORKTREE = b"/.git\n"
BRANCHES = b"refs/heads/"
ONLY_A_REF = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64}|ref: refs/[\w./-]+)\n?")
BETWEEN_WORDS = re.compile(r"[\s\"'`;|&()<>=$!{},]+")
DRIVER = re.compile(rb"(?:^|\s)((?:filter|diff|merge)=\S+)")
LFS_DRIVERS = frozenset({b"filter=lfs", b"diff=lfs", b"merge=lfs"})
STARTS_OF_USED_SETTINGS = ("alias.", "pager.")
ENDS_OF_USED_SETTINGS = ("args", "askpass", "browser", "cainfo", "cert", "clean", "cmd", "command", "difffilter", "driver", "editor", "external", "file", "fsmonitor",
                         "gitproxy", "helper", "hook", "httpd", "key", "pack", "pager", "path", "process", "prog", "program", "skiplist", "smtpserver", "smudge",
                         "template", "templatedir", "textconv", "tunnel", "update", "vcs")
ADDRESS_THAT_RUNS = "ext::"
UNREADABLE = ("unreadable",)
CLOSED_DATA = ("closed",)
NOTHING_THERE = frozenset({errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG, errno.ELOOP})
NOT_ALL = "\0"
MOST_FOLDERS = 100_000
MOST_FOUND = 50_000
MOST_BYTES = 500_000_000
MOST_ATTRIBUTES_BYTES = 1_000_000
MOST_LINK_BYTES = 5_000
MOST_VALUE_CHARS = 100_000
WEIGHT_OF_A_NAME = 10
MOST_SECONDS = 30
MOST_NAMES = 100
MOST_REASONS = 5
REASON_CHARS = 300
CHUNK_BYTES = 1 << 16

LISTED = ("--list", "--show-origin", "--show-scope", "-z", "--includes")
LISTED_ALONE = (*LISTED[:-1], "--no-includes")

HOOK = "the hook {name}"
SET_IN = "{setting} in {name}"
GIT_CHANGED = ("Careful: git's own settings or scripts changed in {folder}, or I couldn't read them: {names}. Git can run commands from these by itself, so read them before "
               "you or a program uses git there.")
GIT_NOT_COMPARED = ("I could not check everything git may run by itself in this folder. Read git's settings and scripts there before you or a program "
                    "uses git.")
WHY_NOT = "The reason: {reasons}."
TOO_MUCH = "there is too much of it"
TOO_BIG = "too big for me to judge"


class TooMuch(Exception):
    pass


def is_upstream(scope: bytes, entry: bytes, settings: set[bytes]) -> bool:
    setting, _, value = entry.partition(b"\n")
    if scope != b"local" or not setting.startswith(b"branch."):
        return False
    if setting.endswith(b".merge"):
        return value.startswith(BRANCHES)
    return setting.endswith(b".remote") and (value == b"." or b"remote." + value + b".url" in settings)


def is_like_a_repository(folders: list[str], names: list[str]) -> bool:
    return "HEAD" in names and ("commondir" in names or {"objects", "refs"} <= set(folders))


def entries_in(answer: bytes) -> list[tuple[bytes, str, bytes]]:
    parts = answer.split(b"\0")
    return [(scope, os.fsdecode(origin.removeprefix(b"file:")), entry) for scope, origin, entry in zip(parts[::3], parts[1::3], parts[2::3])]


def is_run_or_read(setting: str, value: str) -> bool:
    return setting.startswith(STARTS_OF_USED_SETTINGS) or setting.endswith(ENDS_OF_USED_SETTINGS) or value.startswith(ADDRESS_THAT_RUNS)


def is_include(setting: str) -> bool:
    return setting == "include.path" or setting.startswith("includeif.") and setting.endswith(".path")


def included_path(origin: str, value: str) -> str:
    return os.path.join(os.path.dirname(origin), os.path.expanduser(value))


def seal_of(parts: list[bytes]) -> tuple[str]:
    return (hashlib.sha256(b"\0".join(parts)).hexdigest(),)


def words_in(value: str) -> set[str]:
    shell = shlex.shlex(value, posix=True, punctuation_chars=True)
    shell.whitespace_split, shell.commenters = True, ""
    words = {value, *BETWEEN_WORDS.split(value)}
    try:
        words.update(shell)
    except ValueError:
        pass
    return words - {""}


def opened(path: str) -> BinaryIO:
    handle = os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb", buffering=0)
    if stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
        return handle
    handle.close()
    raise PermissionError(None, "not a file", path)


def short_text_of(path: str) -> bytes:
    try:
        with opened(path) as handle:
            text = handle.read(MOST_LINK_BYTES + 1)
    except OSError:
        return b""
    return text if len(text) <= MOST_LINK_BYTES else b""


def path_in(path: str, start: bytes = b"") -> str:
    text = short_text_of(path)
    return os.fsdecode(text.removeprefix(start).partition(b"\0")[0].rstrip(b"\r\n")) if text.startswith(start) else ""


def folders_behind(git: str) -> tuple[str, str]:
    link = path_in(git, LINK_TO_GIT_FOLDER)
    folder = os.path.join(os.path.dirname(git), link) if link else git
    return folder, os.path.join(folder, path_in(os.path.join(folder, "commondir")))


def is_nothing_there(folder: str) -> bool:
    try:
        names = os.listdir(folder)
    except OSError as error:
        return error.errno in NOTHING_THERE
    return not is_like_a_repository(names, names)


def leads_to_no_repository(git: str) -> bool:
    if os.path.isfile(git) and not path_in(git, LINK_TO_GIT_FOLDER):
        return False
    return all(map(is_nothing_there, folders_behind(git)))


def nearest_folder(path: str) -> str:
    return next(parent for parent in map(str, Path(os.path.realpath(path)).parents) if os.path.exists(parent))


def is_worktree_data(path: str) -> bool:
    folder, name = os.path.split(path)
    if os.path.basename(os.path.dirname(folder)) != WORKTREES or short_text_of(os.path.join(folder, "commondir")) != LINK_TO_COMMON_FOLDER:
        return False
    return name in ("commondir", "locked") or name == "gitdir" and short_text_of(path).endswith(END_OF_LINK_TO_WORKTREE)


class Survey:
    def __init__(self, folder: str):
        self.folder = os.path.realpath(folder)
        self.found: dict[str, tuple] = {}
        self.seen: set[tuple] = set()
        self.compared_configs: set[str] = set()
        self.places_of_git = {self.folder}
        self.kept_elsewhere: dict[str, list[str]] = {}
        self.bytes_left, self.folders_left = MOST_BYTES, MOST_FOLDERS
        self.ends_at = time.monotonic() + MOST_SECONDS

    def spend(self, folders: int = 0, read: int = 0) -> None:
        self.folders_left -= folders
        self.bytes_left -= read
        if min(self.folders_left, self.bytes_left) < 0 or len(self.found) > MOST_FOUND or time.monotonic() >= self.ends_at:
            raise TooMuch

    def is_new(self, *what) -> bool:
        is_new = what not in self.seen
        self.seen.add(what)
        return is_new

    def name_of(self, path: str) -> str:
        plain = os.path.normpath(path)
        if ".." in path and os.path.realpath(plain) != os.path.realpath(path):
            plain = path
        return plain.removeprefix(self.folder + os.sep)

    def keep(self, name: str, state: tuple) -> None:
        self.spend(read=len(name) * WEIGHT_OF_A_NAME)
        known = self.found.get(name, state)
        self.found[name] = UNREADABLE if UNREADABLE in (known, state) else tuple(sorted({*known, *state}))

    def doubt(self, path: str, why: object) -> None:
        self.keep(f"{NOT_ALL}{self.name_of(path)}: {why}", UNREADABLE)

    def note(self, path: str, words: str = "{name}") -> None:
        self.spend()
        if self.is_new(words, path) and (state := self.state_of(path)) is not None:
            self.keep(words.format(name=self.name_of(path)), state)

    def note_unreadable(self, error: OSError) -> None:
        if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
            self.keep(self.name_of(error.filename), UNREADABLE)

    def is_file(self, path: str) -> bool:
        try:
            return stat.S_ISREG(os.stat(path).st_mode)
        except OSError as error:
            if error.errno not in NOTHING_THERE:
                self.keep(self.name_of(nearest_folder(path)), UNREADABLE)
            return False

    def state_of(self, path: str) -> tuple | None:
        link = ()
        try:
            if os.path.islink(path):
                link = ("link to " + os.readlink(path),)
            state = os.stat(path)
            if not stat.S_ISREG(state.st_mode):
                return (*link, f"{state.st_mode} {state.st_rdev}")
            return (*link, f"{state.st_mode} {self.digest_of(path)}")
        except (FileNotFoundError, NotADirectoryError):
            return link or None
        except OSError:
            return UNREADABLE

    def digest_of(self, path: str) -> str:
        digest = hashlib.sha256()
        with opened(path) as handle:
            while chunk := handle.read(CHUNK_BYTES):
                self.spend(read=len(chunk))
                digest.update(chunk)
        return digest.hexdigest()

    def ask(self, *words: str, **where: str | bool) -> bytes:
        self.spend()
        return arty_code_ask_git.ask(*words, **where)

    def path_from(self, git: str, place: str, *words: str) -> str:
        return os.fsdecode(self.ask("rev-parse", *words, git=git, place=place).removesuffix(b"\n"))

    def walk(self, top: str, onerror: Callable[[OSError], None] | None = None) -> Iterator[tuple[str, list[str], list[str]]]:
        for here, folders, names in os.walk(top, onerror=onerror or self.note_unreadable):
            self.spend(folders=1)
            yield here, folders, names

    def walk_with_links(self, top: str, purpose: str) -> Iterator[tuple[str, list[str], list[str]]]:
        if os.path.islink(top):
            self.note(top)
        if self.is_new(purpose, os.path.realpath(top)):
            for here, folders, names in self.walk(top):
                yield here, folders, names
                for link in filter(os.path.islink, [os.path.join(here, name) for name in folders]):
                    yield from self.walk_with_links(link, purpose)

    def scripts(self, top: str) -> None:
        if not os.path.isdir(top):
            return self.note(top, HOOK)
        for here, _, names in self.walk_with_links(top, "hooks"):
            for name in names:
                self.note(os.path.join(here, name), HOOK)
        return None

    def hooks(self, path: str, places: list[str]) -> None:
        for folder in [os.path.join(place, path).rstrip(os.sep) for place in places]:
            self.scripts(folder)
            if os.path.basename(folder) == HUSKY_INNER_FOLDER:
                self.scripts(os.path.dirname(folder))

    def attributes(self, path: str) -> None:
        try:
            with opened(path) as handle:
                text = handle.read(MOST_ATTRIBUTES_BYTES + 1)
        except OSError as error:
            error.filename = path
            return self.note_unreadable(error)
        self.spend(read=len(text))
        if len(text) > MOST_ATTRIBUTES_BYTES:
            return self.doubt(path, TOO_BIG)
        lines = b"\n".join(line for line in text.split(b"\n") if set(DRIVER.findall(line)) - LFS_DRIVERS)
        seal, name = seal_of([lines]), self.name_of(path)
        for driver in set(DRIVER.findall(lines)):
            self.keep(SET_IN.format(setting=os.fsdecode(driver), name=name), seal)
        return None

    def settings(self, entries: list[tuple[bytes, str, bytes]], tops: tuple[str, ...], places: list[str]) -> None:
        names = {entry.partition(b"\n")[0] for _, _, entry in entries}
        entries = [(origin, *entry.partition(b"\n")) for scope, origin, entry in entries if not is_upstream(scope, entry, names)]
        origins = {origin for origin, *_ in entries}
        own = {origin for origin in origins if os.path.basename(origin) in CONFIG_FILES and os.path.realpath(os.path.dirname(origin)) in tops}
        self.compared_configs.update(map(os.path.realpath, own))
        for origin in origins - own:
            self.note(origin)
        inside = {origin for origin in origins if os.path.realpath(origin).startswith(self.folder + os.sep)}
        parts: dict[str, list[bytes]] = {}
        for origin, *entry in entries:
            if origin in own:
                parts.setdefault(self.name_of(origin), []).append(b"".join(entry))
            if origin in inside:
                parts.setdefault(SET_IN.format(setting=os.fsdecode(entry[0]), name=self.name_of(origin)), []).append(b"".join(entry[1:]))
        for name, values in parts.items():
            self.keep(name, seal_of(values))
        for origin, setting, _, value in entries:
            if value:
                self.follow(os.fsdecode(setting), os.fsdecode(value), origin, tops, places)

    def follow(self, setting: str, value: str, origin: str, tops: tuple[str, ...], places: list[str]) -> None:
        if is_include(setting):
            path = included_path(origin, value)
            self.note(path)
            if os.path.isfile(path) and self.is_new("include", os.path.realpath(path), *places):
                self.file_of_settings(path, places)
        elif setting == "core.attributesfile":
            for place in places:
                self.note(os.path.join(place, os.path.expanduser(value)))
        elif setting == "core.hookspath":
            self.hooks(os.path.expanduser(value), places)
        elif len(value) > MOST_VALUE_CHARS:
            self.doubt(origin, TOO_BIG)
        else:
            self.files_named_in(value, tops, places, is_run_or_read(setting, value))

    def files_named_in(self, value: str, tops: tuple[str, ...], places: list[str], is_used: bool) -> None:
        for word in words_in(value):
            for place in places:
                self.spend()
                path = os.path.join(place, os.path.expanduser(word))
                if word in WORDS_FOR_GIT_DATA and os.path.realpath(place) in tops:
                    continue
                if not is_used and not os.access(path, os.R_OK):
                    continue
                if self.is_file(path) and not ONLY_A_REF.fullmatch(short_text_of(path)):
                    self.note(path)

    def file_of_settings(self, path: str, places: list[str]) -> None:
        self.note(path)
        try:
            entries = entries_in(self.ask("config", *LISTED, "--file", path))
        except arty_code_ask_git.GitFailed as why:
            self.doubt(path, why)
            return self.unreadable_settings(path)
        return self.settings(entries, (), places)

    def unreadable_settings(self, path: str) -> None:
        if path == os.devnull or not self.is_new("unreadable settings", os.path.realpath(path)):
            return
        try:
            opened(path).close()
            entries = entries_in(self.ask("config", *LISTED_ALONE, "--file", path, is_one_file_only=True))
        except OSError as error:
            error.filename = path
            return self.note_unreadable(error)
        except arty_code_ask_git.GitFailed as why:
            return self.doubt(path, why)
        for _, origin, entry in entries:
            setting, _, value = map(os.fsdecode, entry.partition(b"\n"))
            if value and is_include(setting):
                self.unreadable_settings(included_path(origin, value))
        return None

    def git_files(self, top: str) -> None:
        for here, folders, names in self.walk_with_links(top, "git files"):
            if here != top and is_like_a_repository(folders, names):
                folders.clear()
                self.repository(here, here)
                continue
            if here == top:
                folders[:] = [name for name in folders if name not in DATA_FOLDERS]
                names = [name for name in names if name not in DATA_FILES]
            words = HOOK if "hooks" in os.path.relpath(here, top).split(os.sep) else "{name}"
            for path in (os.path.join(here, name) for name in names):
                is_compared = os.path.realpath(path) in self.compared_configs
                if not is_compared and os.path.relpath(path, top) != LIST_FOR_PLAIN_SERVERS and not is_worktree_data(path):
                    self.note(path, words)

    def repository(self, git: str, place: str) -> None:
        if not self.is_new("repository", os.path.realpath(git), place):
            return
        if os.path.islink(git):
            self.note(git)
        try:
            tops = tuple(os.path.realpath(self.path_from(git, place, "--path-format=absolute", which)) for which in ("--git-dir", "--git-common-dir"))
            hooks = self.path_from(git, place, "--git-path", "hooks")
            trees = [os.fsdecode(line[9:]) for line in self.ask("worktree", "list", "--porcelain", "-z", git=git, place=place).split(b"\0")
                     if line.startswith(b"worktree ")]
            entries = entries_in(self.ask("config", *LISTED, git=git, place=place))
        except arty_code_ask_git.GitFailed as why:
            return self.unanswered(git, why)
        if os.path.isfile(git) and place not in map(os.path.realpath, trees[1:]):
            self.note(git)
        moved = [os.path.join(tops[0], os.fsdecode(entry.partition(b"\n")[2])) for _, _, entry in entries if entry.startswith(b"core.worktree\n")]
        places = list(dict.fromkeys([place, *moved[-1:], *trees, *tops]))
        self.places_of_git.update(map(os.path.realpath, places))
        for tree in moved[-1:]:
            self.kept_elsewhere.setdefault(os.path.realpath(tree), []).append(tops[0])
        self.settings(entries, tops, places)
        self.hooks(hooks, places)
        for top in tops:
            self.git_files(top)
        return None

    def is_no_repository(self, git: str, why: arty_code_ask_git.GitFailed) -> bool:
        if not isinstance(why, arty_code_ask_git.Refused) or not leads_to_no_repository(git):
            return False
        try:
            self.ask("config", *LISTED)
        except arty_code_ask_git.GitFailed:
            return False
        return True

    def unanswered(self, git: str, why: arty_code_ask_git.GitFailed) -> None:
        behind = [next(self.walk(folder), (folder, [], [])) for folder in folders_behind(git)]
        if not self.is_no_repository(git, why):
            self.doubt(git, why)
            inside = [os.path.join(here, name) for here, *_ in behind if os.access(here, os.X_OK) for name in sorted(CONFIG_FILES)]
            for path in (*inside, *arty_code_ask_git.settings_outside()):
                self.unreadable_settings(path)
        if os.path.isdir(git):
            self.git_files(git)
        else:
            self.note(git)

    def repository_around(self) -> None:
        for place in map(str, Path(self.folder).parents):
            if os.path.lexists(os.path.join(place, GIT)):
                return self.repository(os.path.join(place, GIT), place)
        return None

    def repositories_over(self, path: str) -> Iterator[tuple[str, str]]:
        for place in map(str, Path(path).parents):
            if os.path.lexists(os.path.join(place, GIT)):
                yield os.path.join(place, GIT), place
            for git in self.kept_elsewhere.get(place, []):
                yield git, place

    def has_files_git_knows(self, path: str) -> bool:
        for git, place in self.repositories_over(path):
            inside = f":(literal){os.path.relpath(path, place)}"
            try:
                if self.ask("-c", "core.fsmonitor=false", "ls-files", "-z", "--", inside, git=git, place=place):
                    return True
            except arty_code_ask_git.GitFailed as why:
                if not self.is_no_repository(git, why):
                    return True
        return False

    def closed_folder(self, error: OSError) -> None:
        path = error.filename
        is_repository = path in self.places_of_git or any(os.path.lexists(os.path.join(path, name)) for name in (GIT, "HEAD"))
        if isinstance(error, PermissionError) and not is_repository and not self.has_files_git_knows(path):
            return self.keep(self.name_of(path), CLOSED_DATA)
        return self.note_unreadable(error)

    def everything(self) -> None:
        self.repository_around()
        closed: list[OSError] = []
        for here, folders, names in self.walk(self.folder, closed.append):
            if GIT in folders or GIT in names:
                self.repository(os.path.join(here, GIT), here)
            if is_like_a_repository(folders, names):
                self.repository(here, here)
            if ".gitattributes" in names:
                self.attributes(os.path.join(here, ".gitattributes"))
            if ".gitmodules" in names:
                self.file_of_settings(os.path.join(here, ".gitmodules"), [here])
            folders[:] = [name for name in folders if name != GIT]
        for error in closed:
            self.closed_folder(error)


def files_that_run(folder: str) -> dict[str, tuple]:
    survey = Survey(folder)
    try:
        survey.everything()
    except (TooMuch, RecursionError):
        survey.found[NOT_ALL + TOO_MUCH] = UNREADABLE
    return survey.found


def warning(before: dict[str, tuple], after: dict[str, tuple], folder: str) -> str:
    changed = {*arty_code_checks.changed_between(before, after), *(name for name, state in after.items() if state == UNREADABLE)}
    names = sorted(name for name in changed if not name.startswith(NOT_ALL))
    said = [GIT_CHANGED.format(folder=folder, names=arty_code_checks.names_in(names, MOST_NAMES))] if names else []
    doubts = sorted(name.removeprefix(NOT_ALL) for name in before | after if name.startswith(NOT_ALL))
    if doubts or UNREADABLE in (*before.values(), *after.values()):
        said.append(GIT_NOT_COMPARED)
    if reasons := [arty_code_checks.one_line(doubt, REASON_CHARS) for doubt in doubts if doubt][:MOST_REASONS]:
        said.append(WHY_NOT.format(reasons="; ".join(reasons)))
    return " ".join(said)
