import contextlib
import contextvars
import dataclasses
from dataclasses import dataclass

import pc_turn
import policy
import secret_scrub
import turn_records

FIX_FIELD = "fix"
REPORT_KEY = "fix"
MAX_HEARD_CHARS = 2000
MAX_TURN_IDS = 20
MAX_TOOL_NAMES = 50
MAX_TOOL_NAME_CHARS = 100
MAX_RECEIPTS = 30
MAX_SHOWN_ARGUMENTS = 10
RECEIPT_TEXT_CHARS = 200
RAN, FAILED, STARTED, CANCELLED = "ran", "failed", "started", "cancelled"
STEP_STATES = {turn_records.STEP_CONFIRMED: RAN, turn_records.STEP_FAILED: FAILED, turn_records.STEP_STARTED: STARTED}
CLIENT_READS = frozenset({"read_file", "list_files", "glob", "grep", "search", "command_output"})
BAD_FIX = ("fix must be {\"heard\": the words first heard or sent, \"voice\": true or false, \"turn_ids\": up to "
           f"{MAX_TURN_IDS} turn ids from the original branch, \"tools\": up to {MAX_TOOL_NAMES} tool names}}")
FIX_NOTE = ("(corrected message) The user corrected their last message: it was first {how} \"{heard}\". Answer the corrected "
            "message. Anything that writes, saves, sends, deletes or changes something needs the user's fresh OK in this "
            "branch, even if they said yes to it before the correction.")
RECEIPTS_NOTE = ("On the original branch these were already done and are kept as receipts, with how each went in brackets. "
                 "Don't run them again and don't say they still need doing. One marked cancelled was a send or delete still "
                 "in its undo window that this correction stopped: it did not happen:\n{receipts}")
STOPPED_NOTE = "Stopped from the original branch, so it didn't happen:\n{items}"
FRESH_OK_NOTE = "This message was corrected, so an OK given before the correction doesn't carry over."
HEARD, SENT = "heard as", "sent as"

_current: contextvars.ContextVar = contextvars.ContextVar("turn_fix", default=None)


class FixError(ValueError):
    pass


@dataclass(frozen=True)
class Receipt:
    tool: str
    arguments: dict
    state: str
    summary: str
    turn_id: str = ""
    held_ids: tuple = ()

    @property
    def is_action(self) -> bool:
        return needs_approval_after_a_fix(self.tool)

    def public(self) -> dict:
        return secret_scrub.scrubbed_value({"tool": self.tool, "arguments": self.arguments, "state": self.state,
                                            "summary": self.summary, "action": self.is_action})

    def line(self) -> str:
        shown = ", ".join(f"{key} {value}" for key, value in self.arguments.items())
        details = f" ({shown})" if shown else ""
        result = f": {self.summary}" if self.summary else ""
        return f"- {self.tool}{details} [{self.state}]{result}"


@dataclass(frozen=True)
class Fix:
    heard: str
    voice: bool
    receipts: tuple
    turn_ids: tuple = ()
    cancelled: tuple = ()
    stopped_now: tuple = ()

    def public(self) -> dict:
        return {"heard": self.heard, "voice": self.voice, "receipts": [receipt.public() for receipt in self.receipts],
                "cancelled": list(self.cancelled), "fresh_approval": True, "note": FRESH_OK_NOTE}


def needs_approval_after_a_fix(name: str) -> bool:
    return pc_turn.is_an_action(name) and name not in CLIENT_READS


def short_text(value) -> str:
    lines = str(value if value is not None else "").strip().splitlines()
    return lines[0][:RECEIPT_TEXT_CHARS] if lines else ""


def shown_arguments(arguments) -> dict:
    if not isinstance(arguments, dict):
        return {}
    kept = list(arguments.items())[:MAX_SHOWN_ARGUMENTS]
    return {str(key)[:MAX_TOOL_NAME_CHARS]: short_text(value) for key, value in kept}


def receipt_from_step(step: turn_records.Step, turn_id: str) -> Receipt:
    return Receipt(step.name, shown_arguments(step.arguments), STEP_STATES.get(step.state, STARTED), short_text(step.result), turn_id,
                   tuple(step.held_ids))


def is_text(value, most: int) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= most


def checked_names(value, most: int, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > most or not all(is_text(item, MAX_TOOL_NAME_CHARS) for item in value):
        raise FixError(f"{field}: {BAD_FIX}")
    return [item.strip() for item in value]


def checked_fix(value) -> dict:
    if not isinstance(value, dict):
        raise FixError(BAD_FIX)
    heard = value.get("heard")
    if not is_text(heard, MAX_HEARD_CHARS):
        raise FixError(f"heard: {BAD_FIX}")
    voice = value.get("voice", False)
    if not isinstance(voice, bool):
        raise FixError(f"voice: {BAD_FIX}")
    return {"heard": heard.strip(), "voice": voice, "turn_ids": checked_names(value.get("turn_ids"), MAX_TURN_IDS, "turn_ids"),
            "tools": checked_names(value.get("tools"), MAX_TOOL_NAMES, "tools")}


def last_user_index(messages: list) -> int | None:
    return next((index for index in range(len(messages) - 1, -1, -1)
                 if isinstance(messages[index], dict) and messages[index].get("role") == "user"), None)


def check_messages(messages: list) -> None:
    index = last_user_index(messages)
    if index is not None and FIX_FIELD in messages[index]:
        checked_fix(messages[index][FIX_FIELD])


def receipts_for(asked: dict, steps_of) -> tuple:
    kept = [receipt_from_step(step, turn_id) for turn_id in asked["turn_ids"] for step in steps_of(turn_id)]
    if not kept:
        kept = [Receipt(name, {}, RAN, "") for name in asked["tools"]]
    return tuple(kept[:MAX_RECEIPTS])


def taken_fix(messages: list, steps_of) -> tuple[list, Fix | None]:
    index = last_user_index(messages)
    if index is None or FIX_FIELD not in messages[index]:
        return messages, None
    asked = checked_fix(messages[index][FIX_FIELD])
    plain = {key: value for key, value in messages[index].items() if key != FIX_FIELD}
    fix = Fix(asked["heard"], asked["voice"], receipts_for(asked, steps_of), tuple(asked["turn_ids"]))
    return [*messages[:index], plain, *messages[index + 1:]], fix


def is_stopped(receipt: Receipt, stopped_ids: set) -> bool:
    return receipt.state == RAN and bool(receipt.held_ids) and set(receipt.held_ids) <= stopped_ids


def with_cancelled(fix: Fix, stopped: list, stopped_now: list) -> Fix:
    stopped_ids = {held_id for held_id, _ in stopped}
    receipts = tuple(dataclasses.replace(receipt, state=CANCELLED) if is_stopped(receipt, stopped_ids) else receipt
                     for receipt in fix.receipts)
    matched = {held_id for receipt in receipts if receipt.state == CANCELLED for held_id in receipt.held_ids}
    return Fix(fix.heard, fix.voice, receipts, fix.turn_ids, tuple(summary for held_id, summary in stopped if held_id in matched),
               tuple(stopped_now))


def with_stopped_note(fix: Fix | None, answer: str) -> str:
    if fix is None or not fix.stopped_now or policy.asked_reason(answer) is not None:
        return answer
    note = STOPPED_NOTE.format(items="\n".join(f"- {summary}" for summary in fix.stopped_now))
    return f"{note}\n\n{answer}" if answer.strip() else note


@contextlib.contextmanager
def for_turn(fix: Fix | None):
    token = _current.set(fix)
    try:
        yield fix
    finally:
        _current.reset(token)


def current() -> Fix | None:
    return _current.get()


def is_fixed_turn() -> bool:
    return current() is not None


def needs_fresh_approval(name: str) -> bool:
    return is_fixed_turn() and needs_approval_after_a_fix(name)


def approval_reason(name: str, arguments: dict) -> str:
    return policy.shown_command(policy.describe_action(name, arguments, {}))


def note_for(fix: Fix) -> str:
    note = FIX_NOTE.format(how=HEARD if fix.voice else SENT, heard=fix.heard)
    if fix.receipts:
        note += "\n" + RECEIPTS_NOTE.format(receipts="\n".join(receipt.line() for receipt in fix.receipts))
    return note


def turn_note() -> str:
    fix = current()
    return f"\n\n{note_for(fix)}" if fix is not None else ""


def reported_in(raw: dict) -> dict:
    fix = current()
    if fix is None:
        return raw
    return {**(raw or {}), REPORT_KEY: fix.public()}
