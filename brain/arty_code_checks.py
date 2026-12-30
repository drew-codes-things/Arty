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


def cleaned(text: str, most: int) -> str:
    shown = hidden(text).strip()
    return shown if len(shown) <= most else shown[:most].rstrip() + "..."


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
    if not changed:
        return (NOTHING_ELSE_CHANGED if has_git_warning else NOTHING_CHANGED).format(folder=folder)
    count = "1 file" if len(changed) == 1 else f"{len(changed)} files"
    return FILES_CHANGED.format(count=count, folder=folder, names=names_in(changed, SHOWN_FILES))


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
