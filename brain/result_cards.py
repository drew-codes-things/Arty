import contextlib
import contextvars
import difflib
import json
import re
import uuid

import policy
import secret_scrub
import turn_manner
from archive import message_text

SPOKEN_FLAG = "arty_spoken"
DIFF, TESTS, FILES, OUTPUT, PROPOSED = "diff", "tests", "files", "output", "proposed"
TITLES = {DIFF: "Changes", TESTS: "Test results", FILES: "Files", OUTPUT: "Result", PROPOSED: "Waiting for your OK"}
NOT_SHOWN_TOOLS = frozenset({"use_tools", "ask_user"})
CARD_ID_CHARS = 16
CALL_ID_PREFIX = "call_"
CALL_ID_CHARS = 12
MAX_CARD_LINES = 400
MAX_CARD_CHARS = 20000
MAX_ITEMS = 200
CUT_NOTE = "... ({lines} more lines not shown)"
TOOL_ROLE = "tool"
DIFF_LINE = re.compile(r"^(?:diff --git |@@ -\d+(?:,\d+)? \+\d+|\+\+\+ (?:b/|/dev/null)|--- (?:a/|/dev/null))", re.M)
TEST_SUMMARY = re.compile(
    r"^\s*(?:Ran \d+ tests? in .*|=+ .*\b(?:passed|failed|errors?)\b.*=+|Tests?:\s+.*\b(?:passed|failed)\b.*|"
    r"# (?:pass|fail|tests)\s+\d+|test result: (?:ok|FAILED)\..*|\d+ (?:passed|failed|passing|failing)\b.*)\s*$", re.M | re.I)
UNITTEST_VERDICT = re.compile(r"^\s*(?:OK|FAILED)(?: \(.*\))?\s*$", re.M)
FILE_LINE = re.compile(r"^\s*(?:[MADRCU?!]{1,2}\s+)?(?:[\w.@~-]+/)*[\w.@~-]+/?\s*$")
PATH_MARK = re.compile(r"[./]")
SHARE_OF_FILE_LINES = 0.8
FEWEST_FILE_LINES = 2
OLD_AND_NEW = (("old_text", "new_text"), ("old_string", "new_string"), ("old", "new"), ("before", "after"))
FILE_ARGUMENTS = ("path", "file", "file_path", "name")
ON_SCREEN_NOTE = ("\n\n(The user sees this whole result on their screen as a card. In your spoken reply give only a short "
                  "gist in a sentence or two: don't read it out, list it or quote it.)")

_showing: contextvars.ContextVar = contextvars.ContextVar("result_cards_showing", default=None)


def is_spoken_turn(client: str, system_text: str, request: dict) -> bool:
    return request.get(SPOKEN_FLAG) is True or turn_manner.is_spoken(client, system_text)


@contextlib.contextmanager
def collecting(on_card):
    token = _showing.set(on_card)
    try:
        yield
    finally:
        _showing.reset(token)


def is_collecting() -> bool:
    return _showing.get() is not None


def new_call_id() -> str:
    return CALL_ID_PREFIX + uuid.uuid4().hex[:CALL_ID_CHARS]


def call_id_of(call: dict) -> str:
    found = call.get("id") if isinstance(call, dict) else None
    return found if isinstance(found, str) and found else new_call_id()


def plain_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").strip("\n").split("\n")


def is_diff(text: str) -> bool:
    return bool(DIFF_LINE.search(text))


def test_summary(text: str) -> str:
    found = [match.group(0).strip() for match in TEST_SUMMARY.finditer(text)]
    if not found:
        return ""
    verdicts = [match.group(0).strip() for match in UNITTEST_VERDICT.finditer(text)]
    return " ".join([found[-1], *verdicts[-1:]])


def file_items(lines: list[str]) -> list[str]:
    filled = [line for line in lines if line.strip()]
    listed = [line.strip() for line in filled if FILE_LINE.match(line)]
    if len(listed) < FEWEST_FILE_LINES or len(listed) < SHARE_OF_FILE_LINES * len(filled):
        return []
    if not any(PATH_MARK.search(item) for item in listed):
        return []
    return listed[:MAX_ITEMS]


def kind_of(text: str) -> str:
    if is_diff(text):
        return DIFF
    if test_summary(text):
        return TESTS
    return FILES if file_items(plain_lines(text)) else OUTPUT


def clipped(text: str) -> tuple[str, bool]:
    lines = plain_lines(text)
    shown = "\n".join(lines[:MAX_CARD_LINES])[:MAX_CARD_CHARS]
    if shown == "\n".join(lines):
        return shown, False
    left = max(1, len(lines) - len(shown.split("\n")))
    return f"{shown}\n{CUT_NOTE.format(lines=left)}", True


def card(call_id: str, tool: str, kind: str, text: str, step: int | None = None, **extra) -> dict:
    shown, cut = clipped(secret_scrub.without_keys(text))
    made = {"id": uuid.uuid4().hex[:CARD_ID_CHARS], "call_id": call_id, "tool": tool, "kind": kind, "title": TITLES[kind],
            "text": shown, "cut": cut, **extra}
    if step is not None:
        made["step"] = step
    if kind == TESTS:
        made["summary"] = test_summary(shown)
    if kind == FILES:
        made["items"] = file_items(plain_lines(shown))
    return made


def result_card(call_id: str, tool: str, result: str, step: int | None = None) -> dict:
    return card(call_id, tool, kind_of(result), result, step)


def is_shown(tool: str, result) -> bool:
    return tool not in NOT_SHOWN_TOOLS and isinstance(result, str) and bool(result.strip())


def show_result(call_id: str, tool: str, result, step: int | None = None) -> dict | None:
    on_card = _showing.get()
    if on_card is None or not is_shown(tool, result):
        return None
    made = result_card(call_id, tool, result, step)
    on_card(made)
    return made


def written_value(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, default=str)


def proposed_diff(arguments: dict) -> str:
    for old, new in OLD_AND_NEW:
        if isinstance(arguments.get(old), str) and isinstance(arguments.get(new), str):
            where = next((str(arguments[name]) for name in FILE_ARGUMENTS if arguments.get(name)), "file")
            return "\n".join(difflib.unified_diff(arguments[old].splitlines(), arguments[new].splitlines(),
                                                  f"a/{where}", f"b/{where}", lineterm=""))
    return ""


def proposed_text(reason: str, arguments: dict) -> str:
    details = proposed_diff(arguments) or "\n".join(f"{name}: {written_value(value)}" for name, value in arguments.items())
    return f"{reason}\n\n{details}" if details else reason


def show_proposed(call_id: str, tool: str, arguments, reason: str) -> dict | None:
    on_card = _showing.get()
    if on_card is None:
        return None
    arguments = arguments if isinstance(arguments, dict) else {}
    made = card(call_id, tool, PROPOSED, policy.with_marks(proposed_text(reason, arguments)), reason=reason)
    on_card(made)
    return made


def trailing_results(messages: list) -> list[int]:
    found = []
    for index in range(len(messages) - 1, -1, -1):
        if not isinstance(messages[index], dict) or messages[index].get("role") != TOOL_ROLE:
            break
        found.insert(0, index)
    return found


def called_names(message) -> dict:
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    names = {}
    for call in calls if isinstance(calls, list) else []:
        if isinstance(call, dict) and isinstance(call.get("id"), str):
            names[call["id"]] = str((call.get("function") or {}).get("name") or "")
    return names


def with_client_results_shown(messages: list) -> list:
    if not is_collecting():
        return messages
    indexes = trailing_results(messages)
    if not indexes:
        return messages
    names = called_names(messages[indexes[0] - 1]) if indexes[0] > 0 else {}
    shown = list(messages)
    for index in indexes:
        message = messages[index]
        call_id = message.get("tool_call_id") if isinstance(message.get("tool_call_id"), str) else ""
        tool = str(message.get("name") or message.get("tool_name") or names.get(call_id, ""))
        if show_result(call_id or new_call_id(), tool, message_text(message)) is not None:
            shown[index] = {**message, "content": message_text(message) + ON_SCREEN_NOTE}
    return shown
