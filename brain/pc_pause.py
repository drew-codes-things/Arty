import json
import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass

import app_actions
import archive
import home_assistant
import pc_takeover
import repeated_calls
import sharing
import store
import turn_limits
import web_yes
from reply_rules import NOT_RUN

log = logging.getLogger("brain.pc_pause")

KIND = "takeover"
HANDED_BACK = "handed_back"
SEEN_KEY, APPROVED_KEY = "pc_seen", "pc_epoch"
NOT_SINCE, NOT_KNOWN = -1, -2
LOOKS = ("workspace__look_at_desktop", "workspace__read_screen_text", "workspace__browser_read")
TAKEN, CHANGED = "taken", "changed"
MOST_CHATS = 500
PAUSED_MESSAGE = "Paused: you have my PC. Hand it back in the app under More, Arty's PC, and I'll look at the screen and carry on."
PAUSED_ANSWER = ("You have my PC at the moment, so I stopped before the next step there. Hand it back in the app under More, Arty's PC, "
                 "then ask me to carry on and I'll look at the screen first.")
HAND_IT_BACK = "This task is paused while you have Arty's PC. Hand the PC back and it carries on by itself."
WHILE_THEY_HAD_IT = ("Not run: the user took over this PC before this step and used it themselves. What they typed and clicked is not known. "
                     "They have handed it back. Nothing you knew about the screen counts any more, and neither does any earlier approval. "
                     "Look at the screen as it is now, then carry on from there, or ask the user if it isn't clear what they want.")
SEEN_LONG_AGO = ("Not run: this chat used no screen since you were started, so what it says about the screen may be out of date. "
                 "Look at the screen as it is now, then carry on from there.")
STILL_THEIRS = "Not run: the user has taken over this PC. Nothing was done there."

_lock = threading.Lock()
_chats: OrderedDict[str, int | None] = OrderedDict()


@dataclass
class Place:
    seen: int | None = None
    approved_at: int | None = None
    chat: str = ""
    must_look: bool = False


def place_for(state: dict, is_background: bool) -> Place:
    epoch = pc_takeover.desk.now()[2]
    if is_background:
        seen, chat = state.setdefault(SEEN_KEY, epoch), ""
    else:
        chat = archive.current_chat.get() or ""
        seen = seen_in(chat, state, epoch) if chat else epoch
    return Place(seen, epoch, chat, must_look=seen == NOT_SINCE)


def has_a_past(state: dict) -> bool:
    return any(message.get("role") == "assistant" for message in state["messages"])


def seen_in(chat: str, state: dict, epoch: int) -> int:
    with _lock:
        if chat not in _chats:
            is_older = has_a_past(state)
            if is_older and epoch:
                return NOT_KNOWN
            keep_for(chat, epoch if is_older else None)
        seen = _chats[chat]
    return epoch if seen is None else seen


def keep_for(chat: str, seen: int | None) -> None:
    _chats[chat] = seen
    _chats.move_to_end(chat)
    while len(_chats) > MOST_CHATS:
        _chats.popitem(last=False)


def note_seen(turn, seen: int) -> None:
    turn.pc.seen = seen
    if turn.run.background:
        turn.state[SEEN_KEY] = seen
    elif turn.pc.chat:
        with _lock:
            keep_for(turn.pc.chat, seen)


def forget_approvals(turn) -> None:
    turn.chat_approved, turn.reading_yes, turn.allowed_sends = None, web_yes.NO_YES, []


def drop_old_approvals(turn) -> None:
    epoch = pc_takeover.desk.now()[2]
    if turn.pc.approved_at not in (None, epoch):
        turn.pc.approved_at = epoch
        forget_approvals(turn)


def is_about_the_pc(name: str) -> bool:
    return pc_takeover.is_on_the_pc(name) or name in sharing.DESKTOP_TOOLS or name in app_actions.ASKS_FIRST - home_assistant.ASKS_FIRST


def standing_now(seen: int | None) -> str:
    state, _, epoch = pc_takeover.desk.now()
    if state != pc_takeover.FREE:
        return TAKEN
    return CHANGED if seen not in (None, epoch) else ""


def why_not_run(turn) -> str:
    return SEEN_LONG_AGO if turn.pc.seen == NOT_KNOWN else WHILE_THEY_HAD_IT


def standing(turn, names: list[str]) -> str:
    if turn_limits.test_mark() or not any(map(is_about_the_pc, names)):
        return ""
    return standing_now(turn.pc.seen)


def starts_afresh(turn) -> bool:
    state, _, epoch = pc_takeover.desk.now()
    if not turn.pc.must_look or turn.run.answers_only or state != pc_takeover.FREE:
        return False
    turn.pc.must_look = False
    turn.calls_made = repeated_calls.CallsMade()
    note_seen(turn, epoch)
    return True


def waiting_for_the_pc(calls: list[dict]) -> dict:
    return {"kind": KIND, "message": PAUSED_MESSAGE, "call": calls[0], "not_run": [call["name"] for call in calls[1:]]}


def is_paused_for_the_pc(waiting: dict) -> bool:
    return waiting.get("kind") == KIND


def note_not_run(state: dict, waiting: dict) -> None:
    names = [call.get("name", "ask_user") for call in (waiting.get("call") or {}, *waiting.get("also", []))]
    state["messages"].extend({"role": "tool", "content": WHILE_THEY_HAD_IT, "tool_name": name, NOT_RUN: True}
                             for name in (*names, *waiting.get("not_run", [])))
    state[SEEN_KEY] = NOT_SINCE


def with_its_time(decided: dict) -> dict:
    return {**decided, APPROVED_KEY: pc_takeover.desk.now()[2]}


def is_outdated(waiting: dict, state: dict) -> bool:
    if waiting.get("kind") != "approval" or waiting.get("decision") != "approve" or waiting.get("applying"):
        return False
    epoch = pc_takeover.desk.now()[2]
    calls = (waiting.get("call") or {}, *waiting.get("also", []))
    is_for_the_pc = any(is_about_the_pc(call.get("name", "")) for call in calls)
    return waiting.get(APPROVED_KEY, epoch) != epoch or (is_for_the_pc and bool(standing_now(state.get(SEEN_KEY))))


def without_the_answer(waiting: dict) -> dict:
    return {key: value for key, value in waiting.items() if key not in ("decision", "note", "card", APPROVED_KEY)}


def paused_rows() -> list[dict]:
    with store.connect() as connection:
        rows = connection.execute("SELECT id, title, waiting FROM tasks WHERE status = 'waiting' AND json_extract(waiting, '$.kind') = ? "
                                  "ORDER BY id", (KIND,)).fetchall()
    return [dict(row) for row in rows]


def paused_tasks() -> int:
    return len(paused_rows())


def carry_on_tasks() -> None:
    if not pc_takeover.desk.is_free():
        return
    for row in paused_rows():
        if store.answer_waiting_task(row["id"], {**json.loads(row["waiting"]), "decision": HANDED_BACK}):
            log.info("task %s carries on: Arty has its PC back", row["id"])
