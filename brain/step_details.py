import fnmatch
import functools
import json
import logging
import re
import shlex
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace

import case_scrub
import private_text
import secret_scrub
import step_sentences
import step_words

INPUT_CHARS, INPUT_LINES = 2000, 40
OUTPUT_CHARS, OUTPUT_LINES = 4000, 120
CHARS_IN_AN_ANSWER = 24_000
READ_BEFORE_THE_CUT = 4
MOST_ARGUMENTS = 12
COUNTED = re.compile(r"(?:tokens|keys)\Z", re.IGNORECASE)
NAMES_OF_ANY_KEY = ("key", "keys")
MOST_LAYERS = 20
PLAIN_TEXT = "text/plain"
NOT_SHOWN = "(not shown)"
BINARY_DATA = "(binary data, {count:,} characters)"
MOST_UNREADABLE_SHARE = 0.1
RUNS_A_COMMAND = step_sentences.RUNS_A_COMMAND
RUNS_GIT = "research__git"
CLONES = "clone"
MODELS_OWN_THINKING = (step_words.THINKS,)
TYPED_WORDS = {"workspace__type_text": "text", "workspace__browser_type": "text", "workspace__set_clipboard": "content"}
READS_TYPED_WORDS = frozenset({"workspace__get_clipboard"})
PATH_ARGUMENTS = frozenset({"path", "path_or_url", "file", "folder", "repo", "cwd", "local_path", "name"})
COMMAND_ARGUMENTS = frozenset({"command", "args"})
NAMES_A_PLACE = re.compile(r"file|path|folder|dir(?:ectory)?s?\b", re.IGNORECASE)
LOOKS_LIKE_A_PLACE = re.compile(r"(?!\w+://)\S*[./\\]\S*|id_\w+")
MOST_CHARS_OF_A_PLACE = 1000
WORDS_LOOKED_FOR = re.compile(r"(?<![\w-])((?:[ef]?grep|rg|ag)\s+)((?:(?!-\w*f|--file)-\S+\s+)*)"
                              r"(?:\"[^\"./*?\[\]$`]*\"|'[^'./*?\[\]]*'|[^\s\"'./*?\[\]$`;|&<>-][^\s\"'./*?\[\]$`;|&<>]*)(?=\s)")
WILDCARD = re.compile(r"[*?\[]")
CHOICES = re.compile(r"\{[^\s{}]{0,200}\}")
END_OF_A_WORD = re.compile(r".*[^\w+/=.~%:-]", re.DOTALL)
QUOTES_IN_A_COMMAND = re.compile(r"[\"'\\]")
BETWEEN_WORDS_OF_A_COMMAND = re.compile(r"[\s;|&<>()=:,{}]+")
TERMINAL_CODE = re.compile(r"(?:\x1b\]|\x9d)[^\x07\x1b\x9c\n]*(?:\x07|\x1b\\|\x9c)?|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[PX^_][^\x1b\n]*(?:\x1b\\)?"
                           r"|\x1b[ -/]*[0-~]")
LINE_END = re.compile(r"\r\n?|[\u2028\u2029\x85]")
JOINER_IN_PLAIN_TEXT = re.compile(r"(?<![^\x00-\x7f])[\u200c\u200d]+|[\u200c\u200d]+(?![^\x00-\x7f])")
JOINERS = "\u200c\u200d"
KEPT_CONTROLS = "\n\t"
UNREADABLE = frozenset({"Cc", "Cs", "Co", "Cn"})
log = logging.getLogger("brain")


@dataclass(frozen=True)
class Shown:
    text: str
    lines_left_out: int = 0
    is_cut: bool = False
    is_cleaned: bool = False

    def view(self) -> dict:
        return {"type": PLAIN_TEXT, "text": self.text, "cut": self.is_cut, "lines_left_out": self.lines_left_out, "cleaned": self.is_cleaned}


@dataclass(frozen=True)
class Told:
    tool: str
    sentence: str
    keeps_output: bool = True
    input: Shown | None = None
    output: Shown | None = None
    is_checked: bool = False


def none_when_it_breaks(work):
    @functools.wraps(work)
    def tried(*arguments):
        try:
            return work(*arguments)
        except Exception as error:
            log.warning("the details of a step were left out: %s", type(error).__name__)
            return None
    return tried


class Rules:
    def __init__(self, crosses_the_line: Callable[[str], bool]):
        self.crosses_the_line, self.hidden = crosses_the_line, None
        self.room, self.lock = CHARS_IN_AN_ANSWER, threading.Lock()

    def open_with(self, hidden: private_text.HiddenText) -> None:
        self.hidden = hidden

    @none_when_it_breaks
    def asked(self, name: str, arguments) -> Told | None:
        words = step_words.words_for(name)
        if self.hidden is None or words in MODELS_OWN_THINKING:
            return None
        given = arguments if isinstance(arguments, dict) else {}
        if names_a_private_file(given):
            return Told(name, words.done, keeps_output=False)
        asked = input_of(name, given)
        shown = self.shown(asked, INPUT_CHARS, INPUT_LINES) if asked else None
        return Told(name, step_sentences.sentence_for(name, given), name not in READS_TYPED_WORDS, shown)

    @none_when_it_breaks
    def came_back(self, told: Told, result) -> Shown | None:
        if result is None:
            return None
        return self.shown(as_text(result), OUTPUT_CHARS, OUTPUT_LINES) if told.keeps_output else Shown(NOT_SHOWN)

    def checked(self, told: Told) -> Told:
        if told.is_checked:
            return told
        safe = replace(told, input=self.without_instructions(told.input), output=self.without_instructions(told.output), is_checked=True)
        if self.crosses_the_line("\n".join([safe.sentence, *(part.text for part in (safe.input, safe.output) if part is not None)])):
            return replace(safe, sentence=step_words.words_for(told.tool).done, input=Shown(NOT_SHOWN), output=Shown(NOT_SHOWN))
        return safe

    def without_instructions(self, shown: Shown | None) -> Shown | None:
        return replace(shown, text=private_text.without_hidden_text(shown.text, self.hidden)) if shown is not None else None

    def shown(self, text: str, most_chars: int, most_lines: int) -> Shown:
        read = part_to_read(text, most_chars * READ_BEFORE_THE_CUT)
        safe, rest = without_secrets(read), text[len(read):]
        with self.lock:
            kept = shortened(safe, min(most_chars, self.room), most_lines)
            self.room -= len(kept)
        lines_left_out = lines_in(safe) - lines_in(kept) + LINE_END.sub("\n", rest).rstrip("\n").count("\n")
        return Shown(kept, lines_left_out, bool(rest) or len(kept) < len(safe), holds_unseen_characters(read))


def lines_in(text: str) -> int:
    return text.count("\n") + 1 if text else 0


def part_to_read(text: str, most_chars: int) -> str:
    if len(text) <= most_chars:
        return text
    read = text[:most_chars]
    read = read[:secret_scrub.start_of_an_open_secret(read)]
    whole_words = END_OF_A_WORD.match(read)
    return whole_words.group() if whole_words else ""


def without_secrets(text: str) -> str:
    return secret_scrub.scrubbed_for_an_opened_step(without_unseen_characters(text)).strip("\n")


def shortened(text: str, most_chars: int, most_lines: int) -> str:
    if most_chars <= 0:
        return ""
    return "\n".join(text[:most_chars].split("\n")[:most_lines])


def without_unseen_characters(text: str) -> str:
    text = LINE_END.sub("\n", TERMINAL_CODE.sub("", text))
    unreadable = sum(letter not in KEPT_CONTROLS and (letter == "\ufffd" or unicodedata.category(letter) in UNREADABLE) for letter in text)
    if unreadable > len(text) * MOST_UNREADABLE_SHARE:
        return BINARY_DATA.format(count=len(text))
    return "".join(letter for letter in JOINER_IN_PLAIN_TEXT.sub("", text) if is_kept(letter))


def holds_unseen_characters(text: str) -> bool:
    return without_unseen_characters(text) != LINE_END.sub("\n", text)


def is_kept(letter: str) -> bool:
    if letter in KEPT_CONTROLS or letter in JOINERS:
        return True
    category = unicodedata.category(letter)
    return category not in UNREADABLE and category != "Cf"


def as_text(result) -> str:
    if isinstance(result, bytes):
        return BINARY_DATA.format(count=len(result))
    if not isinstance(result, str):
        return json.dumps(without_secret_fields(result), ensure_ascii=False, indent=2, default=str)
    if result.lstrip()[:1] not in ("{", "[") or len(result) > OUTPUT_CHARS * READ_BEFORE_THE_CUT:
        return result
    try:
        return json.dumps(without_secret_fields(json.loads(result)), ensure_ascii=False, indent=2)
    except (ValueError, RecursionError):
        return result


def without_secret_fields(value, layers: int = MOST_LAYERS):
    if isinstance(value, dict):
        return {str(name): secret_scrub.MASK if holds_a_secret_field(name, item) else without_secret_fields(item, layers - 1)
                for name, item in value.items()} if layers else NOT_SHOWN
    if isinstance(value, (list, tuple)):
        return [without_secret_fields(item, layers - 1) for item in value] if layers else NOT_SHOWN
    return value


def holds_a_secret_field(name, value) -> bool:
    is_a_count = isinstance(value, (int, float)) and COUNTED.search(str(name)) is not None
    is_only_a_key = str(name).casefold() in NAMES_OF_ANY_KEY
    return case_scrub.is_secret_field(str(name)) and value not in (None, "", True, False) and not is_a_count and not is_only_a_key


def input_of(name: str, arguments: dict) -> str:
    if name == RUNS_A_COMMAND and arguments.get("command"):
        folder = f"cd {arguments['cwd']}\n" if arguments.get("cwd") else ""
        return f"{folder}{arguments['command']}"
    if name == RUNS_GIT and arguments.get("repo"):
        return git_command(arguments)
    typed = TYPED_WORDS.get(name)
    given = [(key, NOT_SHOWN if key == typed else value) for key, value in list(arguments.items())[:MOST_ARGUMENTS]]
    return "\n".join(f"{key}: {argument_text(key, value)}" for key, value in given)


def git_command(arguments: dict) -> str:
    repo, action = shlex.quote(str(arguments["repo"])), str(arguments.get("action") or "status")
    parts = ["git", action, repo] if action == CLONES else ["git", "-C", repo, action, str(arguments.get("args") or "")]
    return " ".join(part for part in parts if part)


def argument_text(name: str, value) -> str:
    if holds_a_secret_field(name, value):
        return secret_scrub.MASK
    return value if isinstance(value, str) else json.dumps(without_secret_fields(value), ensure_ascii=False, default=str)


def names_a_private_file(arguments: dict) -> bool:
    return any(map(is_a_private_place, [place for name, value in arguments.items() for place in places_in(name, value)]))


def places_in(name: str, value) -> list[str]:
    if isinstance(value, (dict, list, tuple)):
        items = value.items() if isinstance(value, dict) else [(name, item) for item in value]
        return [place for inner, item in items for place in places_in(str(inner), item)]
    if not isinstance(value, str):
        return []
    if name in COMMAND_ARGUMENTS:
        return words_of_a_command(value)
    is_a_place = name in PATH_ARGUMENTS or NAMES_A_PLACE.search(name) or len(value) <= MOST_CHARS_OF_A_PLACE and LOOKS_LIKE_A_PLACE.fullmatch(value)
    return [value.replace("\\", "/")] if is_a_place else []


def words_of_a_command(command: str) -> list[str]:
    command = WORDS_LOOKED_FOR.sub(r"\1\2", command)
    return [word for text in (command, CHOICES.sub("*", command), command.replace("\\", "/")) for word in BETWEEN_WORDS_OF_A_COMMAND.split(QUOTES_IN_A_COMMAND.sub("", text))]


def is_a_private_place(place: str) -> bool:
    import sharing

    return sharing.is_private(f"/{place}") or WILDCARD.search(place) is not None and may_match_a_private_place(place.lower())


def may_match_a_private_place(pattern: str) -> bool:
    import sharing

    parts = [part for part in pattern.split("/") if any(map(str.isalnum, part)) or part.startswith(".")]
    folders = [folder.split("/") for folder in sharing.PRIVATE_FOLDERS]
    is_in_a_private_folder = any(all(map(fnmatch.fnmatchcase, folder, parts[start:]))
                                 for folder in folders for start in range(len(parts) - len(folder) + 1))
    return is_in_a_private_folder or any(fnmatch.fnmatchcase(name, part) for name in sharing.PRIVATE_NAMES for part in parts[-1:])
