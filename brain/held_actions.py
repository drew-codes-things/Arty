import contextlib
import contextvars
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import made_things
import message_source
import notify
import outbound_watch
import policy
import reply_steps
import secret_scrub
import turn_limits
import turns_taken
from reply_rules import TOOL_FAILED

log = logging.getLogger("brain")

SWITCH = "undo_window"
DEFAULT_SECONDS = 10
MOST_SECONDS = 120
RECENT_SECONDS = 300
TOO_LATE_SECONDS = 15
SUMMARY_CHARS = 200
STATE_FILE = Path(os.environ.get("HELD_ACTIONS_STATE", "/srv/ai/brain/state/held-actions.json"))
SEND, DELETE = "send", "delete"
SEND_TOOLS = frozenset({*message_source.BRAIN_EMAIL_TOOLS, "workspace__gmail_send"})
DELETE_TOOLS = frozenset({"calendar_remove", "calendar_app_cancel", "note_delete", "list_clear", "delete_job",
                          "memory__delete_entities", "memory__delete_observations"})
WAITING, COUNTING, RUNNING, DONE, FAILED, CANCELLED = "waiting", "counting", "running", "done", "failed", "cancelled"
CANCELLABLE = (WAITING, COUNTING)
UNDO_REQUEST = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:no,?\s*)?(?:please\s+)?(?:undo(?: that| it)?|stop(?: it| that)?|"
                          r"cancel(?: it| that)?|don'?t send(?: it| that)?|do not send(?: it| that)?|don'?t delete(?: it| that)?|"
                          r"wait|hold on|take that back|scrap that)(?: please)?\W*$", re.IGNORECASE)
HELD_RESULT = ("Held, not done yet: {summary}. It goes ahead in {seconds} s unless the user says undo. Tell the user it "
               "{verb} in {seconds} s and that they can say undo to stop it.")
UNDO_NOTE = "{verb} in {seconds} s, say undo to stop."
VERBS = {SEND: "Sending", DELETE: "Deleting"}
RESTART_TITLE = "Not done: Arty restarted"
RESTART_MESSAGE = ("Arty restarted while these were waiting out their undo window, so they were not done. Ask again if you "
                   "still want them:\n{items}")
MAYBE_DONE_TITLE = "Check these: Arty restarted"
MAYBE_DONE_MESSAGE = ("Arty restarted while these were being carried out, so they may have gone through. Check before asking "
                      "again:\n{items}")
FAILED_TITLE = "Didn't go through"
FAILED_TURN_TITLE = "Going ahead unless you say undo"
FAILED_TURN_MESSAGE = ("Your last message hit a problem, but these were already approved and go ahead in {seconds} s. Say undo "
                       "in that chat, or use Undo in the app, to stop them:\n{items}")
UNDO_NOTE_AT_END = re.compile(r"\s*(?:Sending|Deleting) in \d+(?:\.\d+)? s, say undo to stop\.\s*$")
NOT_DONE = re.compile(r"^\W*not (?:done|sent)\b", re.IGNORECASE)

_turn_holds: contextvars.ContextVar = contextvars.ContextVar("held_actions_turn", default=None)
_step_holds: contextvars.ContextVar = contextvars.ContextVar("held_actions_step", default=None)
ANY_CALLER = None


def key_caller(authorization: str) -> str:
    return hashlib.sha256(authorization.encode()).hexdigest()[:16]


@dataclass
class Held:
    id: str
    tool: str
    kind: str
    summary: str
    created: float
    seconds: float
    run: object = field(repr=False)
    state: str = WAITING
    runs_at: float | None = None
    finished: float | None = None
    result: str = ""
    owner: str = ""
    caller: str = ""
    started: float | None = None
    turn: str = ""
    limits: turn_limits.Limits = turn_limits.UNLIMITED
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    taken: turns_taken.Turn | None = field(default=None, repr=False)

    def note(self, state: str) -> None:
        if self.taken is not None:
            self.taken.held_moved(self.id, state)

    def is_seen_by(self, viewer: str | None) -> bool:
        return viewer is ANY_CALLER or self.caller in ("", viewer)

    def public(self, now: float) -> dict:
        left = max(0.0, self.runs_at - now) if self.runs_at is not None and self.state in CANCELLABLE else None
        return {"id": self.id, "tool": self.tool, "kind": self.kind, "summary": self.summary, "state": self.state,
                "created": self.created, "runs_at": self.runs_at, "seconds_left": None if left is None else round(left, 1)}


class Holding:
    def __init__(self, state_file: Path | None = None, start=None, clock=time.time):
        self.state_file = state_file
        self.items: dict[str, Held] = {}
        self.lock = threading.Lock()
        self.start = start or start_thread
        self.clock = clock

    def file(self) -> Path:
        return self.state_file or STATE_FILE

    def hold(self, tool: str, kind: str, summary: str, run, seconds: float) -> Held:
        holds = _turn_holds.get()
        held = Held(uuid.uuid4().hex[:12], tool, kind, shortened(summary), self.clock(), seconds, made_things.carrying(outbound_watch.keeping_the_tool(run)),
                    owner=holds.owner if holds is not None else "", caller=holds.caller if holds is not None else "",
                    turn=holds.turn if holds is not None else "", limits=turn_limits.current(), taken=turns_taken.current())
        with self.lock:
            self.items[held.id] = held
            self.write_waiting()
        if (noted := _step_holds.get()) is not None:
            noted.append(held.id)
        if holds is None:
            self.arm(held)
        else:
            holds.append(held)
        log.info("holding %s for %s s before it runs (%s)", tool, seconds, held.id)
        return held

    def arm(self, held: Held):
        with self.lock:
            if held.state != WAITING:
                return
            held.state, held.runs_at = COUNTING, self.clock() + held.seconds
        self.start(lambda: self.count_down(held), f"held-{held.id}")

    def count_down(self, held: Held):
        if held.cancel.wait(max(0.0, held.runs_at - self.clock())):
            return
        with turn_limits.for_turn(held.limits):
            self.run_now(held)

    def run_now(self, held: Held):
        with self.lock:
            if held.state != COUNTING:
                return
            held.state, held.started = RUNNING, self.clock()
            self.write_waiting()
        held.note(turns_taken.STARTED)
        try:
            result = scrubbed_result(str(held.run()))
        except Exception as error:  # noqa: BLE001
            log.exception("held %s failed when it ran", held.tool)
            result = f"tool error: {held.tool} didn't work ({type(error).__name__}: {secret_scrub.error_text(error)})"
        failed = did_not_work(result)
        with self.lock:
            held.state, held.result, held.finished = (FAILED if failed else DONE), result, self.clock()
            self.write_waiting()
        held.note(turns_taken.how_it_went(held.tool, result))
        log.info("held %s ran after its undo window: %s", held.tool, "failed" if failed else "done")
        if failed:
            notify.send(FAILED_TITLE, f"{held.summary}: {result[:SUMMARY_CHARS]}", category=notify.ARTY)

    def undo(self, held_id: str | None = None, owner: str | None = None,
             viewer: str | None = ANY_CALLER, turns: frozenset | None = None) -> tuple[list[Held], list[Held]]:
        with self.lock:
            chosen = list(self.items.values()) if held_id is None else [self.items[held_id]] if held_id in self.items else []
            chosen = [held for held in chosen if (owner is None or held.owner == owner) and held.is_seen_by(viewer)
                      and (turns is None or held.turn in turns)]
            undone = [held for held in chosen if held.state in CANCELLABLE]
            for held in undone:
                held.state, held.finished = CANCELLED, self.clock()
                held.cancel.set()
            too_late = [held for held in chosen if held.state in (RUNNING, DONE, FAILED)]
            if undone:
                self.write_waiting()
        for held in undone:
            held.note(turns_taken.NOTHING_CHANGED)
            log.info("undid held %s (%s) before it ran", held.tool, held.id)
        return undone, too_late

    def drop_test(self, mark: str) -> list[Held]:
        with self.lock:
            dropped = [held for held in self.items.values() if held.limits.test == mark and held.state in CANCELLABLE]
            for held in dropped:
                held.state, held.finished = CANCELLED, self.clock()
                held.cancel.set()
        return dropped

    def listed(self) -> list[Held]:
        now = self.clock()
        with self.lock:
            for gone in [key for key, held in self.items.items() if held.finished and now - held.finished > RECENT_SECONDS]:
                del self.items[gone]
            return sorted(self.items.values(), key=lambda held: held.created)

    def seen_by(self, viewer: str | None) -> list[Held]:
        return [held for held in self.listed() if held.is_seen_by(viewer)]

    def find(self, held_id: str, viewer: str | None = ANY_CALLER) -> Held | None:
        with self.lock:
            found = self.items.get(held_id)
        return found if found is not None and found.is_seen_by(viewer) else None

    def cancellable(self, owner: str | None = None) -> list[Held]:
        return [held for held in self.listed() if held.state in CANCELLABLE and (owner is None or held.owner == owner)]

    def write_waiting(self):
        waiting = [{"id": held.id, "tool": held.tool, "kind": held.kind, "summary": held.summary, "created": held.created,
                    "state": held.state} for held in self.items.values()
                   if held.state in (*CANCELLABLE, RUNNING) and not held.limits.test]
        path = self.file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"held": waiting}, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        except OSError as error:
            log.warning("couldn't note held sends and deletes in %s; a restart now would drop them without a word: %s", path, error)

    def report_dropped_after_restart(self) -> int:
        path = self.file()
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0
        except (OSError, ValueError) as error:
            log.error("couldn't read %s, so any sends or deletes held before the restart can't be listed (none were done): %s",
                      path, error)
            return 0
        left = [item for item in (stored.get("held") if isinstance(stored, dict) else None) or [] if isinstance(item, dict)]
        dropped = [item for item in left if item.get("state") != RUNNING]
        interrupted = [item for item in left if item.get("state") == RUNNING]
        for items, title, message in ((dropped, RESTART_TITLE, RESTART_MESSAGE), (interrupted, MAYBE_DONE_TITLE, MAYBE_DONE_MESSAGE)):
            if items:
                notify.send(title, message.format(items=listed_summaries(items)), category=notify.ARTY)
        if left:
            log.warning("after the restart: %d held send(s) or delete(s) dropped, %d may have run; told the user",
                        len(dropped), len(interrupted))
        with self.lock:
            self.write_waiting()
        return len(left)


def listed_summaries(items: list[dict]) -> str:
    return "\n".join(f"- {item.get('summary') or item.get('tool')}" for item in items)


def without_undo_note(text: str) -> str:
    return UNDO_NOTE_AT_END.sub("", text or "")


def did_not_work(result: str) -> bool:
    return bool(TOOL_FAILED.search(result) or NOT_DONE.search(result))


def scrubbed_result(result: str | None) -> str | None:
    if not isinstance(result, str):
        return result
    if did_not_work(result):
        return secret_scrub.scrubbed(result)
    return secret_scrub.without_known_values(result)


def start_thread(work, name: str):
    threading.Thread(target=work, name=name, daemon=True).start()


def shortened(text: str) -> str:
    plain = " ".join(str(text).split())
    return plain if len(plain) <= SUMMARY_CHARS else plain[:SUMMARY_CHARS].rstrip() + "..."


def window_seconds(config: dict) -> float:
    setting = config.get(SWITCH, {})
    if setting is False or (isinstance(setting, dict) and setting.get("enabled") is False):
        return 0
    seconds = setting.get("seconds", DEFAULT_SECONDS) if isinstance(setting, dict) else DEFAULT_SECONDS
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
        log.warning("%s.seconds in brain.json must be a number of seconds; using %d", SWITCH, DEFAULT_SECONDS)
        return DEFAULT_SECONDS
    return min(seconds, MOST_SECONDS)


def kind_of(tool: str) -> str | None:
    if tool in DELETE_TOOLS:
        return DELETE
    return SEND if tool in SEND_TOOLS else None


def describe(tool: str, arguments: dict) -> str:
    if kind_of(tool) == SEND:
        return message_source.confirm_card(tool, arguments)
    return policy.describe_action(tool, arguments if isinstance(arguments, dict) else {}, {})


def hold_or_run(tool: str, arguments: dict, run, config: dict, summary: str | None = None) -> str:
    kind, seconds = kind_of(tool), window_seconds(config)
    if kind is None or not seconds or (kind == SEND and turn_limits.test_mark()):
        return run()
    held = holding.hold(tool, kind, summary or describe(tool, arguments), run, seconds)
    reply_steps.held_back(tool)
    return HELD_RESULT.format(summary=held.summary, seconds=f"{seconds:g}", verb="goes" if kind == SEND else "is deleted")


def undo_note(holds: list[Held], answer: str) -> str:
    waiting = [held for held in holds if held.state in CANCELLABLE]
    if not waiting or "undo" in answer.lower():
        return answer
    kind = SEND if any(held.kind == SEND for held in waiting) else DELETE
    note = UNDO_NOTE.format(verb=VERBS[kind], seconds=f"{waiting[0].seconds:g}")
    return f"{answer.rstrip()}\n\n{note}" if answer.strip() else note


class TurnHolds(list):
    def __init__(self, owner: str = "", caller: str = "", turn_key: str = ""):
        super().__init__()
        self.owner, self.caller, self.turn = owner, caller, turn_key

    def with_undo_note(self, answer: str) -> str:
        return undo_note(self, answer)


def conversation() -> str:
    holds = _turn_holds.get()
    return holds.owner if holds is not None else ""


@contextlib.contextmanager
def noting_holds():
    made: list[str] = []
    token = _step_holds.set(made)
    try:
        yield made
    finally:
        _step_holds.reset(token)


@contextlib.contextmanager
def turn(owner: str = "", caller: str = "", turn_key: str = ""):
    holds = TurnHolds(owner, caller, turn_key)
    token = _turn_holds.set(holds)
    failed = False
    try:
        yield holds
    except BaseException:
        failed = True
        raise
    finally:
        _turn_holds.reset(token)
        for held in holds:
            holding.arm(held)
        if failed:
            tell_held_after_a_failed_turn(holds)


def tell_held_after_a_failed_turn(holds: list[Held]):
    waiting = [held for held in holds if held.state in CANCELLABLE]
    if not waiting:
        return
    notify.send(FAILED_TURN_TITLE, FAILED_TURN_MESSAGE.format(seconds=f"{waiting[0].seconds:g}", items=listed_summaries(
        [{"summary": held.summary} for held in waiting])), category=notify.ARTY)
    log.warning("a turn failed after holding %d send(s) or delete(s); told the user they still go ahead", len(waiting))


def is_undo_request(said: str) -> bool:
    return bool(UNDO_REQUEST.search(said or ""))


def undo_reply(said: str, owner: str) -> str | None:
    if not owner or not is_undo_request(said):
        return None
    undone, _ = holding.undo(owner=owner)
    if not undone:
        return too_late_reply(owner)
    return "Stopped, so none of this happened:\n" + "\n".join(f"- {held.summary}" for held in undone)


def too_late_reply(owner: str) -> str | None:
    now = holding.clock()
    recent = [held for held in holding.listed() if held.owner == owner and held.state in (RUNNING, DONE, FAILED)
              and held.started is not None and now - held.started <= TOO_LATE_SECONDS]
    if not recent:
        return None
    return "Too late to stop it: " + "; ".join(f"{held.summary} ({'failed' if held.state == FAILED else 'already done'})"
                                              for held in recent[-3:]) + "."


holding = Holding()
