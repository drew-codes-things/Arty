import os
import re
from pathlib import Path

import code_sandbox
import helper_jobs
import secret_scrub

SKIPPED_FOLDERS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv"})
MOST_FILES = 20_000
SHOWN_FILES = 10
FILE_NAME_CHARS = 100
MOST_TEST_CHARS = 100_000
TEST_FILE = re.compile(r"(?:^|/)(?:test_[^/]+|[^/]+[_.]test|[^/]+[_.]spec)\.\w+$", re.IGNORECASE)
TESTS_RAN = "tests"
STREET_ADDRESS = re.compile(helper_jobs.STREET_ADDRESS, re.IGNORECASE)
HOME_HOST = re.compile(r"(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:lan|local|internal|home\.arpa)(?![\w-]|\.\w)", re.IGNORECASE)

OWN_LOGS = frozenset({".arty/history.md", ".arty/scratchpad.md"})
MOST_CHECKS = 5
CHECK_CHARS = 120
MOST_CLEANED_CHARS = 10_000
WORD_SPLITTERS = r"\s'\"`;|&<>()=:,@{}\[\]!+#"
URL = re.compile(r"(?!(?i:file|\w*sqlite\w*):)\w+://(?!/)[^\s'\"]+")
LONG_PATH_START = r"\\{2,4}[?.]\\{1,2}(?i:[a-z]:|UNC\\|Volume\{)"
ONLY_SINGLE_LETTERS = r"\w(?:\\\w)+(?![\w\\])"
WINDOWS_START = re.compile(rf"(?P<option>[-/]\w*)?(?:[A-Za-z]:\\|{LONG_PATH_START}|\\\\(?:(?!{ONLY_SINGLE_LETTERS})[\w.$-]+\\\w|\\\\\w))")
WINDOWS_PATH = rf"(?<!\w){WINDOWS_START.pattern}[^\s'\"`;|&<>()]*"
WORD_IN_A_COMMAND = re.compile(rf"{WINDOWS_PATH}|{URL.pattern}|'[^']*'|\"[^\"]*\"|(?:\\.|[^{WORD_SPLITTERS}\\])+")
STARTS_ELSEWHERE = ("/", "~", "$")

OWN_CHECKS = "ArtyCode's own record of its last checks: {checks}."
NO_OWN_CHECKS = "ArtyCode's own record shows no test, build or lint."
CHECK_STATES = {"passed": "passed", "failed": "failed", "unrun": "not run again after the last change", "could_not_run": "could not run"}
STATE_UNKNOWN = "no result"
LOG_WRITTEN = "ArtyCode also keeps a log of its own there, in .arty."
TOO_MANY_FILES = "The folder is too big for me to compare, so I can't say which files changed."
NOTHING_CHANGED = "No files changed in {folder}."
NOTHING_ELSE_CHANGED = "No other files changed in {folder}."
FILES_CHANGED = "{count} changed in {folder} while it worked: {names}."
AND_MORE = " and {count} more"
TESTS_PASS = "I ran {name} on its own in my sandbox and its tests pass."
TESTS_FAIL = "{name} did not pass on its own in my sandbox, where the project's other files are missing."
NO_TESTS_RUN = "I ran no tests myself, so anything it says about tests is only its word."


def whole_words(text: str, most: int) -> str:
    return text if len(text) <= most else secret_scrub.WHOLE_WORDS.match(text, 0, most)[0]


def visible(text: str) -> str:
    return "".join(character if character.isprintable() or character == "\n" else " " if character.isspace() else "" for character in text)


def hidden(text: str) -> str:
    text = secret_scrub.scrubbed_for_sharing(visible(text))
    return HOME_HOST.sub(secret_scrub.MASK, STREET_ADDRESS.sub(secret_scrub.MASK, text))


def cut_short(text: str) -> str:
    return whole_words(text, MOST_CLEANED_CHARS) or text[:MOST_CLEANED_CHARS]


def last_whole_words(text: str) -> str:
    if len(text) <= MOST_CLEANED_CHARS:
        return text
    pieces = text[-MOST_CLEANED_CHARS:].split(maxsplit=1)
    return pieces[1] if len(pieces) > 1 else ""


def cleaned(text: str, most: int) -> str:
    shown = hidden(cut_short(text)).strip()
    return shown if len(shown) <= most and len(text) <= MOST_CLEANED_CHARS else shown[:most].rstrip() + "..."


def one_line(text: str, most: int) -> str:
    return cleaned(" ".join(text.split()), most)


def state_of(path: str) -> tuple:
    state = os.lstat(path)
    return state.st_mtime_ns, state.st_ctime_ns, state.st_size, state.st_ino


def files_in(folder: str) -> dict[str, tuple] | None:
    found: dict[str, tuple] = {}
    for place, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in SKIPPED_FOLDERS]
        for name in names:
            path = os.path.join(place, name)
            try:
                found[os.path.relpath(path, folder)] = state_of(path)
            except OSError:
                continue
            if len(found) > MOST_FILES:
                return None
    return found


def changed_between(before: dict | None, after: dict | None) -> list[str] | None:
    if before is None or after is None:
        return None
    return sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))


def names_in(changed: list[str], most: int) -> str:
    names = ", ".join(one_line(name, FILE_NAME_CHARS) for name in changed[:most])
    return names + AND_MORE.format(count=len(changed) - most) if len(changed) > most else names


def files_words(changed: list[str] | None, folder: str, has_git_warning: bool = False) -> str:
    if changed is None:
        return TOO_MANY_FILES
    of_the_project = [name for name in changed if name not in OWN_LOGS]
    log = f" {LOG_WRITTEN}" if len(of_the_project) < len(changed) else ""
    if not of_the_project:
        return (NOTHING_ELSE_CHANGED if has_git_warning else NOTHING_CHANGED).format(folder=folder) + log
    count = "1 file" if len(of_the_project) == 1 else f"{len(of_the_project)} files"
    return FILES_CHANGED.format(count=count, folder=folder, names=names_in(of_the_project, SHOWN_FILES)) + log


def path_shown(word: str) -> str:
    if start := WINDOWS_START.match(word):
        return (start["option"] or "") + re.split(r"[\\/]+", word.rstrip("\\/"))[-1]
    option, slash, rest = word.partition("/") if word.startswith("-") else ("", "", word)
    path = slash + rest
    is_outside = path.startswith(STARTS_ELSEWHERE) or os.path.normpath(path).startswith("..")
    return option + (os.path.basename(path.rstrip("/")) if is_outside and "/" in path else path)


def word_shown(found: re.Match) -> str:
    word = found[0]
    if URL.match(word):
        return word
    if word[0] not in "'\"":
        return path_shown(word)
    inner = word[1:-1]
    return word[0] + (path_shown(inner) if inner.startswith(STARTS_ELSEWHERE) or WINDOWS_START.match(inner) else WORD_IN_A_COMMAND.sub(word_shown, inner)) + word[0]


def command_shown(command: str, folder: str, most: int = CHECK_CHARS) -> str:
    command = one_line(command, MOST_CLEANED_CHARS)
    own_path = rf"(?<![\w./~-]){re.escape(folder)}(?:/|(?![\w.-]))"
    in_the_project = re.sub(own_path, lambda found: "" if found[0].endswith("/") else ".", command)
    shown = WORD_IN_A_COMMAND.sub(word_shown, in_the_project)
    return shown if len(shown) <= most else shown[:most].rstrip() + "..."


def own_checks_words(checks: tuple[tuple[str, str], ...] | None, folder: str) -> str:
    if checks is None:
        return ""
    shown = [f"`{command_shown(command, folder)}` {CHECK_STATES.get(state, STATE_UNKNOWN)}" for command, state in checks[:MOST_CHECKS]]
    more = AND_MORE.format(count=len(checks) - MOST_CHECKS) if len(checks) > MOST_CHECKS else ""
    return OWN_CHECKS.format(checks="; ".join(shown) + more) if shown else NO_OWN_CHECKS


def text_of(path: Path) -> str:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as handle:
            text = handle.read(MOST_TEST_CHARS + 1)
    except (OSError, ValueError):
        return ""
    return text if len(text) <= MOST_TEST_CHARS else ""


def test_units(changed: list[str], folder: str) -> list[code_sandbox.Unit]:
    units = []
    for name in filter(TEST_FILE.search, changed):
        language, code = code_sandbox.ALIASES.get(Path(name).suffix[1:].lower(), ""), text_of(Path(folder, name))
        if language and code.strip():
            units.append(code_sandbox.Unit(language, code, label=one_line(name, FILE_NAME_CHARS)))
    return units[:code_sandbox.MAX_UNITS]


def tests_words(changed: list[str] | None, folder: str) -> str:
    units = test_units(changed or [], folder) if code_sandbox.is_on() else []
    said = []
    for unit, verdict in zip(units, code_sandbox.checked_units(units)):
        if verdict and verdict["status"] == "passed" and TESTS_RAN in (verdict.get("checked") or []):
            said.append(TESTS_PASS.format(name=unit.label))
        elif verdict and verdict["status"] == "failed":
            said.append(TESTS_FAIL.format(name=unit.label))
    return " ".join(said) or NO_TESTS_RUN
