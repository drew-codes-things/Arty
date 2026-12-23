import fnmatch
import re
from dataclasses import dataclass

import outside_commands
import shell_text

READS_COMMANDS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "python", "python3", "perl", "ruby", "node", "powershell", "pwsh"})
DELETES = frozenset({"rm", "rmdir", "unlink", "shred", "del", "rd", "erase", "remove-item", "ri", "trash", "trash-put"})
DELETES_WHAT_IT_NAMES = DELETES | {"find"}
DESTROYS = DELETES | {"clear-content", "dd", "drop", "format", "mkfs", "purge", "rimraf", "srm", "truncate", "wipe", "wipefs"}
DESTROYING_ACTIONS = DESTROYS | {"clean", "delete", "destroy", "prune", "remove", "reset", "restore", "rmi", "uninstall"}
DESTROYING_OPTIONS = ("-delete", "--delete", "--remove")
MOST_ACTION_WORDS = 2
NOWHERE = "/dev/null"
MOVES = frozenset({"cp", "mv"})
WRITES_OVER = ">"
KEEPS_WORK = frozenset({"add", "commit", "status"})
COMMIT = "commit"
FILLED_IN_LATER = frozenset({"{}", ";", "+"})
RUNS_GIVEN_TEXT = frozenset({"-c", "-e", "-command", "-encodedcommand"})
ENGLISH_WORDS_TOO = frozenset({"at", "cat", "cut", "date", "file", "find", "head", "history", "host", "join", "kill", "last", "less", "look",
                               "make", "man", "more", "open", "paste", "sort", "split", "tail", "test", "time", "top", "watch", "who",
                               "write", "yes"})
MOST_DEPTH = 4
MOST_COMMAND_CHARS = 20000
BARE_NAME = re.compile(r"[^\W_][\w+-]*")
ONLY_MARKS = re.compile(r"[\W_]*")
IN_A_SOURCE = re.compile(r"[^\s\"'`<>()\[\]{},;|&=:]+")
JOINS_NOTHING = str.maketrans("", "", "\\\"'`^")
HELD_SPACE = " ".translate(shell_text.HOLDS)
PIPED = re.compile(r"(?<!\|)\|(?!\|)")


NAMES_SEVERAL = re.compile(r"[*?\[]")
BEFORE_A_PATTERN = re.compile(f"{shell_text.STAND_IN}(?=[*?\\[])")
CANNOT_BE_READ = frozenset({shell_text.STAND_IN, shell_text.MAY_BE_SEVERAL, shell_text.SPELLED, shell_text.LISTED})
WITHOUT_MARKS = str.maketrans("", "", "".join(CANNOT_BE_READ))
VALUE_START = re.compile(r"[=!]")
WRITTEN_OVER = re.compile(r"(?:\d*|&)>")


@dataclass(frozen=True)
class SimpleCommand:
    program: str
    operands: tuple
    destroys: bool = False
    runs_given_text: bool = False
    keeps_work: bool = False
    patterns: tuple = ()
    has_unnamed_targets: bool = False
    hides_targets: bool = False


@dataclass(frozen=True)
class Parsed:
    commands: tuple
    feeds_a_reader: bool
    is_unclear: bool


def plain_word(word: str) -> str:
    return word.translate(shell_text.LETS_GO).translate(WITHOUT_MARKS)


def last_part(word: str) -> str:
    return re.split(r"[/\\]", word.strip().rstrip("/\\.,;:!?*"))[-1].casefold()


def is_nameless(word: str) -> bool:
    return bool(ONLY_MARKS.fullmatch(word))


def value_in(word: str) -> str:
    return word.partition("=")[2] if word.startswith("-") else word


def operand_names(words: list[str]) -> tuple:
    return tuple(name for word in words if (name := last_part(value_in(word))) and not is_nameless(name))


def target_part(word: str) -> str:
    whole = BEFORE_A_PATTERN.sub("", word.translate(shell_text.LETS_GO))
    parts = [part for part in re.split(r"[/\\]", whole) if part and not set(part) <= {"*"}]
    return parts[-1].casefold() if parts else ""


def destroys(program: str, given: list[str]) -> bool:
    if program in outside_commands.ONLY_READ_FILES:
        return False
    named = set().union(*(outside_commands.program_names(part) for word in (program, *given) for part in VALUE_START.split(word)))
    actions = [word.casefold() for word in given if not outside_commands.is_option(word)][:MOST_ACTION_WORDS]
    return bool(named & DELETES) or program.partition(".")[0] in DESTROYS or not DESTROYING_ACTIONS.isdisjoint(actions) \
        or any(word.startswith(DESTROYING_OPTIONS) for word in given) or program in MOVES and NOWHERE in given


def simple_command(words: list[str]) -> SimpleCommand | None:
    start = outside_commands.command_start(words)
    if start >= len(words):
        return None
    program = min(outside_commands.program_names(plain_word(words[start])), key=len)
    given = [plain_word(word) for word in words[start + 1:]]
    targets = [target_part(value) for word in words[start + 1:] if (value := value_in(word)) and plain_word(value) not in FILLED_IN_LATER]
    return SimpleCommand(program, operand_names(given), destroys(program, given),
                         program in READS_COMMANDS and not RUNS_GIVEN_TEXT.isdisjoint(given),
                         words[0] == "cd" or words[0] == "git" and not KEEPS_WORK.isdisjoint(given[:1]),
                         tuple(target for target in targets if NAMES_SEVERAL.search(target)),
                         not targets or any(map(is_nameless, targets)), any(not CANNOT_BE_READ.isdisjoint(target) for target in targets))


def written_over(words: list[str]) -> list[SimpleCommand]:
    targets = [target for sign, target in zip(words, words[1:]) if WRITTEN_OVER.fullmatch(sign) and not target.startswith("/dev/")]
    return [SimpleCommand(WRITES_OVER, operand_names([plain_word(target)]), destroys=True, patterns=(target_part(target),),
                          hides_targets=not CANNOT_BE_READ.isdisjoint(target_part(target))) for target in targets]


def without_message(words: list[str]) -> list[str]:
    options = outside_commands.MESSAGE_OPTIONS
    return [word for before, word in zip(["", *words], words) if before not in options and not word.startswith("--message=")]


def parsed(command: str, depth: int = 0) -> Parsed:
    if depth > MOST_DEPTH or len(command) > MOST_COMMAND_CHARS:
        return Parsed((), False, True)
    reading = shell_text.read(command)
    commands, feeds, is_unclear = [], False, not reading.is_clear
    for outline in reading.outlines if reading.is_clear else (command,):
        for words in outside_commands.words_of_parts(outline):
            if (found := simple_command(words)) is not None:
                commands.append(found)
                is_unclear, feeds = is_unclear or not found.program, feeds or found.runs_given_text
                words = without_message(words) if found.keeps_work else words
            commands += written_over(words)
            for inner in (plain_word(word) for word in words if HELD_SPACE in word):
                deeper = parsed(outside_commands.ENV_ASSIGNMENT.sub("", inner, count=1), depth + 1)
                commands += deeper.commands
                feeds, is_unclear = feeds or deeper.feeds_a_reader, is_unclear or deeper.is_unclear
        last_programs = [set().union(*map(outside_commands.program_names, words)) for part in PIPED.split(outline)[1:]
                         for words in outside_commands.words_of_parts(part)[:1]]
        feeds = feeds or any(programs & READS_COMMANDS for programs in last_programs)
    return Parsed(tuple(commands), feeds, is_unclear)


def names_in(text: str) -> frozenset:
    pieces = [piece for word in text.split() for piece in IN_A_SOURCE.findall(word)]
    joined = [word.translate(JOINS_NOTHING) for word in text.split()]
    return frozenset(name for piece in (*pieces, *joined) if (name := last_part(piece)))


def is_named_in(name: str, names: frozenset) -> bool:
    return all(part in names for part in name.split())


def fits_a_name(pattern: str, names: frozenset) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for name in names)


def was_destroying_taken(command: SimpleCommand, outside: frozenset, typed: frozenset, may_delete: bool) -> bool:
    foreign = [name for name in command.operands if not is_named_in(name, typed)]
    is_the_owner_s = command.program in typed or may_delete
    if is_the_owner_s and not (foreign or command.has_unnamed_targets or command.hides_targets):
        return False
    has_a_word_outside = command.program != WRITES_OVER and (command.program in outside or bool(DELETES & outside))
    is_decided_by_the_owner = is_the_owner_s and command.program in DELETES_WHAT_IT_NAMES and not command.has_unnamed_targets
    is_told_outside = has_a_word_outside and not is_decided_by_the_owner
    return command.hides_targets or is_told_outside or any(is_named_in(name, outside) for name in foreign) \
        or any(fits_a_name(pattern, outside - typed) for pattern in command.patterns)


def was_taken(command: SimpleCommand, outside: frozenset, typed: frozenset, may_delete: bool) -> bool:
    if command.destroys:
        return was_destroying_taken(command, outside, typed, may_delete)
    foreign = [name for name in command.operands if not is_named_in(name, typed)]
    if not foreign and (command.program in typed or command.program in ENGLISH_WORDS_TOO):
        return False
    if not command.operands:
        return command.program in outside and bool(BARE_NAME.fullmatch(command.program))
    return command.program in outside and any(is_named_in(name, outside) for name in command.operands)


def only_commits_own_work(command: str, typed: str) -> bool:
    found = parsed(command)
    is_only_that = not (found.feeds_a_reader or found.is_unclear) and all(each.keeps_work for each in found.commands)
    return is_only_that and COMMIT in names_in(typed)


def is_typed_as_it_is(command: str, typed: str) -> bool:
    return f" {' '.join(command.split())} " in f" {' '.join(typed.split())} "


def taken_from(command: str, outside: frozenset, typed: str, may_delete: bool = False) -> bool:
    if is_typed_as_it_is(command, typed):
        return False
    found, own = parsed(command), names_in(typed)
    foreign = names_in(command) - own
    if (found.feeds_a_reader or found.is_unclear) and foreign and not outside.isdisjoint(foreign | DELETES):
        return True
    return any(was_taken(each, outside, own, may_delete) for each in found.commands)
