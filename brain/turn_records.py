import contextlib
import hashlib
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field

import pc_turn
import reply_steps
import tool_outcome
import turn_trace
import turns_taken

KEEP_SECONDS = 3600
MAX_RECORDS = 500
RESUME_GRACE_SECONDS = 120
REPLAY_WAIT_SECONDS = 900
RESULT_CHARS = 500
ARGUMENT_CHARS = 500
ARGUMENT_NAMES_KEPT = 20
ARGUMENT_NAME_CHARS = 100
HEARD_CHARS = 8000
ANY_CLIENT = ""
PHONE_BATTERY_NOTE = re.compile(r"\n\n<context>the phone is at \d{1,3}% battery(?: and charging| and plugged in|, not charging)</context>\Z")
MAX_RESULT_CARDS = 24
MORE_KIND = "more"
MORE_TITLE = "More results"
MORE_TEXT = {1: "1 more result not shown"}
MORE_TEXT_MANY = "{count} more results not shown"
RUNNING, DONE, FAILED = "running", "done", "failed"
STEP_STARTED, STEP_CONFIRMED, STEP_FAILED = "started", "confirmed", "failed"


class TurnIdReused(ValueError):
    pass


@dataclass
class Step:
    name: str
    arguments: dict
    result: str | None = None
    state: str = STEP_STARTED
    held_ids: tuple = ()
    worked: bool | None = None


@dataclass
class TurnRecord:
    key: str
    created: float
    created_wall: float = field(default_factory=time.time)
    resumable: bool = False
    state: str = RUNNING
    stopped: bool = False
    last_seen: float = 0.0
    partial: list[str] = field(default_factory=list)
    cues: list[tuple[int, dict]] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    answer: str = ""
    tools_used: list[str] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict = field(default_factory=dict)
    report: dict = field(default_factory=dict)
    completion_id: str = ""
    completed_at: int = 0
    job_id: str = ""
    fingerprint: str = ""
    conversation: str = ""
    replayable: bool = True
    texts_before_stop: int = 0
    past_last_stop: bool = False
    result_cards: list[dict] = field(default_factory=list)
    result_cards_left_out: int = 0
    speech: list[str] = field(default_factory=list)
    heard: str | None = None
    test: str = ""
    pick_up: object | None = None
    followed_at: float | None = None
    timeline: reply_steps.Timeline | None = None
    help_text: str = ""
    trace: turn_trace.TurnTrace = field(default_factory=turn_trace.TurnTrace)
    taken: turns_taken.Turn | None = field(default=None, repr=False)
    changed: threading.Condition = field(default_factory=threading.Condition, repr=False)

    @property
    def is_running(self) -> bool:
        return self.state == RUNNING

    @property
    def is_followed(self) -> bool:
        return self.is_running or self.stopped or (self.state == DONE and self.replayable)

    def shown_texts(self) -> list[str]:
        return self.partial[:self.texts_before_stop] if self.stopped else self.partial

    def needs_help(self) -> bool:
        return bool(self.help_text or self.trace.help_text)

    def stopped_text(self) -> str:
        with self.changed:
            said, help_text = "".join(self.partial[:self.texts_before_stop]), self.help_text or self.trace.help_text
        return said if not help_text or help_text in said else f"{said.rstrip()}\n\n{help_text}" if said.strip() else help_text

    def shown_text(self) -> str:
        with self.changed:
            return "".join(self.shown_texts())

    def keep_steps(self, timeline: reply_steps.Timeline) -> None:
        self.timeline = timeline
        timeline.listen(self.tell_of_news)
        if self.stopped:
            timeline.end()

    def tell_of_news(self) -> None:
        with self.changed:
            self.changed.notify_all()

    def add_text(self, text: str) -> None:
        with self.changed:
            self.partial.append(text)
            self.changed.notify_all()

    def add_cues(self, cues: list[tuple[int, dict]]) -> None:
        with self.changed:
            self.cues.extend(cues)

    def shown_cues(self) -> list[tuple[int, dict]]:
        with self.changed:
            return list(self.cues)

    def add_result_card(self, card: dict) -> None:
        with self.changed:
            self.result_cards.append(card)
            if len(self.result_cards) > MAX_RESULT_CARDS:
                del self.result_cards[0]
                self.result_cards_left_out += 1
            self.changed.notify_all()

    def add_speech(self, text: str) -> bool:
        with self.changed:
            if self.stopped:
                return False
            self.speech.append(text)
            return True

    def settle_speech(self, texts: list[str]) -> None:
        with self.changed:
            if not self.stopped:
                self.speech = list(texts)

    def shown_speech(self) -> str:
        with self.changed:
            return " ".join(self.speech)

    def shown_result_cards(self) -> list[dict]:
        with self.changed:
            more = [more_card(self.key, self.result_cards_left_out)] if self.result_cards_left_out else []
            return [*more, *self.result_cards]

    def wait_for_news(self, texts_seen: int, seconds: float, has_more=lambda: False) -> tuple[list[str], bool]:
        with self.changed:
            self.changed.wait_for(lambda: len(self.shown_texts()) > texts_seen or not self.is_running or self.stopped or has_more(),
                                  seconds)
            return self.shown_texts()[texts_seen:], not self.is_running or self.stopped

    def wait_until_finished(self, seconds: float) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: not self.is_running, seconds)

    def wait_until_finished_or_stopped(self, seconds: float) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: not self.is_running or self.stopped, seconds)


class TurnRecords:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.items: dict[str, TurnRecord] = {}

    def clear(self) -> None:
        with self.lock:
            for key in list(self.items):
                self.let_go(key)

    def let_go(self, key: str) -> None:
        record = self.items.pop(key)
        if record.timeline is not None:
            record.timeline.forget_details()

    def forget_old(self) -> None:
        now = self.clock()
        for key in [key for key, record in self.items.items() if now - record.created > KEEP_SECONDS and not record.is_running]:
            self.let_go(key)
        finished = [key for key, record in self.items.items() if not record.is_running]
        for key in finished[:max(0, len(self.items) - MAX_RECORDS)]:
            self.let_go(key)

    def claim(self, key: str, resumable: bool = False, fingerprint: str = "", request_id: str = "",
              asked: turns_taken.Asked | None = None) -> tuple[TurnRecord, bool]:
        fresh = TurnRecord(key, self.clock(), resumable=resumable, last_seen=self.clock(), fingerprint=fingerprint,
                           trace=turn_trace.TurnTrace(request_id))
        if not key:
            return fresh, False
        fresh.taken = turns_taken.Turn(asked) if asked is not None else None
        with self.lock:
            self.forget_old()
            existing = self.items.get(key)
            if existing is not None and existing.fingerprint != fingerprint:
                raise TurnIdReused(key)
            if existing is not None and existing.is_followed:
                return existing, True
            if existing is not None:
                fresh.steps = list(existing.steps)
                self.let_go(key)
            self.items[key] = fresh
        return fresh, fresh.taken is not None and self.is_settled_before(fresh, existing)

    def is_settled_before(self, record: TurnRecord, earlier: TurnRecord | None) -> bool:
        if earlier is not None and earlier.taken is not None:
            record.taken.carry_on_from(earlier.taken)
            return False
        try:
            settled = record.taken.begin()
        except turns_taken.AskedDifferently:
            record.taken = None
            self.forget(record)
            raise TurnIdReused(record.key) from None
        except BaseException:
            record.taken = None
            self.forget(record)
            raise
        if settled is None:
            return False
        with record.changed:
            record.stopped, record.partial, record.texts_before_stop = settled.is_stopped, [settled.answer], 1
            record.help_text = record.taken.asked.help_text()
            record.answer, record.tools_used, record.state = settled.answer, list(settled.tools_used), DONE
            record.completion_id, record.completed_at = f"chatcmpl-{uuid.uuid4().hex}", int(settled.at)
            record.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            record.changed.notify_all()
        return True

    def forget(self, record: TurnRecord) -> None:
        with self.lock:
            if self.items.get(record.key) is record:
                self.let_go(record.key)
        self.fail(record)

    def drop_conversation(self, conversation: str) -> int:
        with self.lock:
            keys = [key for key, record in self.items.items() if record.conversation == conversation and not record.is_running]
            for key in keys:
                self.let_go(key)
            return len(keys)

    def get(self, key: str) -> TurnRecord | None:
        with self.lock:
            self.forget_old()
            return self.items.get(key) if key else None

    def with_a_pick_up(self) -> list[TurnRecord]:
        with self.lock:
            self.forget_old()
            return [record for record in self.items.values() if record.pick_up is not None]

    def step_started(self, key: str, name: str, arguments: dict) -> int | None:
        record = self.get(key)
        if record is None:
            return None
        with record.changed:
            record.steps.append(Step(name, shortened_arguments(arguments)))
            record.changed.notify_all()
            return len(record.steps) - 1

    def step_finished(self, key: str, index: int | None, result, confirmed: bool, held_ids=()) -> None:
        record = self.get(key)
        if record is None or index is None:
            return
        with record.changed:
            step = record.steps[index]
            step.result = str(result)[:RESULT_CHARS]
            step.state = STEP_CONFIRMED if confirmed else STEP_FAILED
            step.held_ids = tuple(held_ids)
            step.worked = None if held_ids else confirmed and not tool_outcome.did_not_work(step.name, result)
            record.changed.notify_all()

    def finish(self, record: TurnRecord, answer: str, tools_used: list, calls: list, finish_reason: str, usage: dict,
               report: dict, completion_id: str, completed_at: int, replayable: bool = True) -> None:
        with record.changed:
            record.replayable = replayable
            record.answer, record.tools_used, record.calls = answer, list(tools_used or []), list(calls)
            record.finish_reason, record.usage, record.report = finish_reason, usage, report
            record.completion_id, record.completed_at = completion_id, completed_at
            record.state = DONE
            record.trace.mark(turn_trace.FINISHED)
            record.changed.notify_all()
        if record.taken is not None:
            for_the_app = [name for name in tools_used or [] if turns_taken.rests_with_the_app([name])]
            record.taken.end(turns_taken.ENDED if replayable else turns_taken.FAILED, [*for_the_app, *(call["function"]["name"] for call in calls)])
        if replayable:
            pc_turn.steps.forget(record.key)

    def fail(self, record: TurnRecord) -> None:
        with record.changed:
            was_running = record.is_running
            if was_running:
                record.state = FAILED
                record.trace.mark(turn_trace.FINISHED)
                record.changed.notify_all()
        if was_running and record.taken is not None:
            record.taken.end(turns_taken.FAILED)

    @contextlib.contextmanager
    def running(self, record: TurnRecord):
        try:
            with turns_taken.for_turn(record.taken):
                yield record
        finally:
            self.fail(record)

    def stop(self, key: str) -> TurnRecord | None:
        record = self.get(key)
        if record is None:
            return None
        with record.changed:
            is_stopping = record.is_running and not record.stopped and not record.past_last_stop
            if is_stopping:
                record.stopped = True
                record.texts_before_stop = len(record.partial)
                if record.timeline is not None:
                    record.timeline.end()
                record.trace.cancel()
                record.changed.notify_all()
        if is_stopping and record.taken is not None:
            record.taken.end(turns_taken.STOPPED)
        return record

    def note_heard(self, key: str, heard: str) -> TurnRecord | None:
        record = self.get(key)
        if record is None:
            return None
        with record.changed:
            record.heard = heard[:HEARD_CHARS]
        return record

    def pass_the_last_stop(self, key: str) -> bool:
        record = self.get(key)
        if record is None:
            return True
        with record.changed:
            if record.stopped:
                return False
            record.past_last_stop = True
            return True

    def was_stopped(self, key: str) -> bool:
        record = self.get(key)
        return record is not None and record.stopped

    def is_kept(self, key: str) -> bool:
        return self.get(key) is not None

    def keeps_going(self, record: TurnRecord, stream_is_open: bool) -> bool:
        if record.stopped:
            return False
        if stream_is_open:
            record.last_seen = self.clock()
            return True
        return self.is_followed_elsewhere(record) or (record.resumable and self.clock() - record.last_seen < RESUME_GRACE_SECONDS)

    def is_followed_elsewhere(self, record: TurnRecord) -> bool:
        return record.followed_at is not None and self.clock() - record.followed_at < RESUME_GRACE_SECONDS

    def follow(self, record: TurnRecord) -> None:
        record.last_seen = record.followed_at = self.clock()

    def attach(self, record: TurnRecord) -> None:
        record.last_seen = self.clock()


def more_card(key: str, count: int) -> dict:
    return {"id": f"more-{hashlib.sha256(key.encode()).hexdigest()[:10]}", "call_id": "", "tool": "", "kind": MORE_KIND,
            "title": MORE_TITLE, "text": MORE_TEXT.get(count, MORE_TEXT_MANY.format(count=count)), "cut": False,
            "count": count}


def without_notes(message):
    if not isinstance(message, dict) or message.get("role") != "user":
        return message
    content = message.get("content")
    if isinstance(content, str):
        return {**message, "content": PHONE_BATTERY_NOTE.sub("", content)}
    if isinstance(content, list):
        return {**message, "content": [{**part, "text": PHONE_BATTERY_NOTE.sub("", part["text"])} if isinstance(part, dict) and isinstance(part.get("text"), str) else part
                                       for part in content]}
    return message


def fingerprint(messages) -> str:
    stable = [without_notes(message) for message in messages] if isinstance(messages, list) else messages
    return hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def shortened_value(value):
    if isinstance(value, str):
        return value[:ARGUMENT_CHARS]
    written = json.dumps(value, ensure_ascii=False, default=str)
    return value if len(written) <= ARGUMENT_CHARS else written[:ARGUMENT_CHARS]


def shortened_arguments(arguments) -> dict:
    if not isinstance(arguments, dict):
        return {}
    kept = list(arguments.items())[:ARGUMENT_NAMES_KEPT]
    return {str(name)[:ARGUMENT_NAME_CHARS]: shortened_value(value) for name, value in kept}


def step_view(step: Step) -> dict:
    return {"name": step.name, "arguments": step.arguments, "result": step.result, "state": step.state, "worked": step.worked}


def confirmed_step(record: TurnRecord) -> dict | None:
    confirmed = [step for step in record.steps if step.state == STEP_CONFIRMED]
    if not confirmed:
        return None
    last = confirmed[-1]
    return {"name": last.name, "arguments": last.arguments, "result": last.result}


def pending_tool_calls(record: TurnRecord) -> list[dict]:
    if record.state != DONE or record.stopped:
        return []
    return [{"kind": "tool_call", "id": call["id"], "name": call["function"]["name"],
             "arguments": json.loads(call["function"]["arguments"])} for call in record.calls]


def shown_answer(record: TurnRecord) -> str:
    if record.stopped:
        return record.stopped_text()
    return record.answer if record.state == DONE else ""


def view(record: TurnRecord, held: list[dict]) -> dict:
    return {"turn_id": record.key, "state": record.state, "stopped": record.stopped, "partial": record.shown_text(),
            "answer": shown_answer(record), "steps": [step_view(step) for step in record.steps],
            "last_confirmed_step": confirmed_step(record), "pending": [*pending_tool_calls(record), *held],
            "finish_reason": record.finish_reason if record.state == DONE else "", "heard": record.heard,
            "result_cards": record.shown_result_cards(), **timeline_field(record)}


def timeline_field(record: TurnRecord) -> dict:
    return {reply_steps.TIMELINE_KEY: record.timeline.view()} if record.timeline is not None else {}


records = TurnRecords()
