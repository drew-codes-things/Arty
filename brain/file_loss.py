import collections
import concurrent.futures
import contextvars
import hashlib
import json
import logging
import re
import threading
import time
from typing import NamedTuple

import connections
import new_asking
import owner_named
import policy
import secret_scrub

log = logging.getLogger("brain")

READS_A_FILE, WRITES_IT_WHOLE, CHANGES_A_PIECE = "workspace__read_file", "workspace__write_file", "workspace__edit_file"
TEXT_FIELDS = frozenset({"content", "old_text", "new_text"})
NOT_THERE, IS_EMPTY = "no such file", "(the file is empty)"
NUMBERED_LINE = re.compile(r"(?P<number>\d+)\t(?P<text>.*)", re.DOTALL)
CANT_BE_TRUSTED = (secret_scrub.MASK, "\ufffd", "\0")
MOST_READ_BYTES = 256 * 1024
MOST_READ_CHARS = 8 * MOST_READ_BYTES
MOST_SECONDS = 3
MOST_CARDS_KEPT = 32
FETCHES_A_COPY, FOLDER_OF_COPIES = "homelab__nextcloud_get", "~/nextcloud"
KEEPS_POSTS = "workspace__linkedin_posts"
MAKES_SOMETHING = frozenset({"mkdir", "touch", "xdg-open"})
A_BULLET = re.compile(r"^\s*[-*] (?:\[ \] )?")
ADDS_TO_THE_END = re.compile(r">>\s*[\w./~-]+")
RUNS_A_CHECK = re.compile(r"(?:make|(?:npm|pnpm|yarn)(?: run)?|cargo) (?:tests?|check|lint|build|start)")
PUTS_SOMETHING_OVER = re.compile(r">|\b(?:mv|cp|tee|truncate|dd|sed)\b")

CHANGED_SINCE = "error: the file isn't what it was when Arty last looked at it, so nothing was written."
HAS_CONTENT = " (the file has content that would be replaced)"
CANT_TELL = " (I can't tell whether the file has content that would be replaced)"


class Added(NamedTuple):
    text: str = ""
    is_beside_the_old: bool = False


def answer_about(path: str, seconds: float) -> concurrent.futures.Future:
    answer = concurrent.futures.Future()

    def ask():
        try:
            with connections.tools_answer_within(seconds):
                answer.set_result(connections.hub.call(READS_A_FILE, {"path": path, "just_a_look": True}, limit=MOST_READ_CHARS))
        except BaseException as error:
            answer.set_exception(error)
    threading.Thread(target=contextvars.copy_context().run, args=(ask,), daemon=True, name="look-at-a-file").start()
    return answer


def text_in(path: str, seconds: float) -> str | None:
    if seconds <= 0:
        return None
    try:
        answer = str(answer_about(path, seconds).result(seconds))
    except Exception as error:  # noqa: BLE001
        log.warning("couldn't look at a file before a change, so it is asked about: %s", type(error).__name__)
        return None
    if answer.strip() in (NOT_THERE, IS_EMPTY):
        return ""
    lines = [NUMBERED_LINE.fullmatch(line) for line in answer.removesuffix("\n").split("\n")]
    is_whole = all(line and int(line["number"]) == at for at, line in enumerate(lines, 1))
    if not is_whole or any(mark in answer for mark in CANT_BE_TRUSTED):
        return None
    text = "".join(f"{line['text']}\n" for line in lines)
    return text if len(text.encode()) <= MOST_READ_BYTES else None


def path_looked_at(name: str, arguments: dict) -> str:
    path = str(arguments.get("path") or "")
    return copy_of(path) if name == FETCHES_A_COPY else path


def key_of(name: str, arguments: dict) -> str:
    return json.dumps([name, arguments], sort_keys=True, default=str)


class Looks:
    def __init__(self, shown: dict[str, str | None] | None = None):
        self.shown = {} if shown is None else shown
        self.texts, self.seconds_used = dict(self.shown), 0

    def look(self, name: str, arguments: dict) -> str | None:
        key, started = key_of(name, arguments), time.monotonic()
        self.texts[key] = text_in(path_looked_at(name, arguments), MOST_SECONDS - self.seconds_used)
        self.seconds_used += time.monotonic() - started
        return self.texts[key]

    def before(self, name: str, arguments: dict) -> str | None:
        key = key_of(name, arguments)
        return self.texts[key] if key in self.texts else self.look(name, arguments)

    def has_changed(self, name: str, arguments: dict) -> bool:
        seen = self.texts.get(key_of(name, arguments))
        return seen is not None and self.look(name, arguments) != seen

    def last_seen(self, name: str, arguments: dict) -> str:
        seen = self.texts.get(key_of(name, arguments))
        return "" if seen is None else hashlib.sha256(seen.encode()).hexdigest()

    def forget(self, name: str, arguments: dict) -> None:
        self.texts.pop(key_of(name, arguments), None)
        self.shown.pop(key_of(name, arguments), None)


class Shown(NamedTuple):
    texts: dict
    overtaken: tuple[new_asking.Use, ...] = ()


_shown: collections.OrderedDict[str, Shown] = collections.OrderedDict()
_shown_lock = threading.Lock()


def keep_for_the_yes(place: str, looks: Looks, calls: list[tuple[str, dict]]) -> None:
    keys = [key_of(name, arguments) for name, arguments in calls]
    keep(place, {key: looks.texts[key] for key in keys if key in looks.texts})


def keep(place: str, texts: dict[str, str | None], overtaken: new_asking.Use | None = None) -> None:
    with _shown_lock:
        before = _shown.get(place, Shown({})).overtaken
        _shown[place] = Shown(texts, (*before, overtaken) if overtaken else ())
        _shown.move_to_end(place)
        while len(_shown) > MOST_CARDS_KEPT:
            _shown.popitem(last=False)


def looks_shown_at(place: str, overtaken_yes: str | None = None, asking: new_asking.Asking | None = None) -> Looks:
    with _shown_lock:
        shown, before = _shown.get(place, Shown({})), _shown.get(overtaken_yes, Shown({}))
    is_asked_anew = bool(before.overtaken) and new_asking.is_new_since(asking, list(before.overtaken))
    return Looks((None if is_asked_anew else before.texts) or shown.texts)


def lines_of(text: str) -> list[str]:
    return [line.rstrip() for line in text.split("\n") if line.strip()]


def text_after(name: str, arguments: dict, before: str) -> str | None:
    if name == WRITES_IT_WHOLE:
        return str(arguments["content"]) if "content" in arguments else None
    old, new = str(arguments.get("old_text") or ""), str(arguments.get("new_text") or "")
    return before.replace(old, new) if old and old in before else None


def what_is_new(before: str, after: str) -> str | None:
    kept, added = lines_of(before), []
    for line in lines_of(after):
        if kept and line == kept[0]:
            kept.pop(0)
        else:
            added.append(A_BULLET.sub("", line))
    return None if kept else "\n".join(added)


def added_by(name: str, arguments: dict, looks: Looks | None = None) -> Added | None:
    if name not in (WRITES_IT_WHOLE, CHANGES_A_PIECE):
        return None
    if not TEXT_FIELDS & arguments.keys():
        return Added()
    before = (looks or Looks()).before(name, arguments)
    after = None if before is None else text_after(name, arguments, before)
    added = None if after is None else what_is_new(before, after)
    return None if added is None else Added(added, bool(lines_of(before)))


def only_reads(command: str) -> bool:
    return owner_named.is_harmless_command(command) and command.partition(" ")[0] not in MAKES_SOMETHING


def is_a_command_that_keeps(command: str) -> bool:
    acts = [act for _, act in owner_named.ACTS]
    return all(owner_named.is_harmless_command(part) or owner_named.only_opens(part) or owner_named.RUNS_THE_TESTS.fullmatch(part)
               or RUNS_A_CHECK.fullmatch(part) or any(act.fullmatch(part) for act in acts)
               for part in owner_named.parts_of(ADDS_TO_THE_END.sub("", command)))


def commands_in(name: str, arguments: dict) -> str:
    if name in owner_named.RUNS_A_COMMAND or name == owner_named.OPENS_A_PROGRAM:
        return str(arguments.get("command") or "")
    return policy.checked_text(name, str(arguments.get("text") or "")) if name == owner_named.TYPES_TEXT else ""


def copy_of(path: str) -> str:
    return "/".join([FOLDER_OF_COPIES, *(part for part in path.split("/") if part not in ("", ".."))])


def keeps_everything(name: str, arguments: dict, looks: Looks | None = None) -> bool:
    if name in owner_named.WORKS_ON_A_FILE:
        return added_by(name, arguments, looks) is not None
    if name == FETCHES_A_COPY:
        return (looks or Looks()).before(name, arguments) == ""
    if name == KEEPS_POSTS:
        return not arguments.get("save_to_library")
    return is_a_command_that_keeps(commands_in(name, arguments))


def warning(name: str, arguments: dict, looks: Looks | None = None) -> str:
    looks = looks or Looks()
    if commands := commands_in(name, arguments):
        return CANT_TELL if PUTS_SOMETHING_OVER.search(commands) and not is_a_command_that_keeps(commands) else ""
    if keeps_everything(name, arguments, looks):
        return ""
    can_be_looked_at = name in (WRITES_IT_WHOLE, CHANGES_A_PIECE, FETCHES_A_COPY)
    return HAS_CONTENT if can_be_looked_at and looks.before(name, arguments) else CANT_TELL
