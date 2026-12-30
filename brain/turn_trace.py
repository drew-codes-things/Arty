import contextlib
import contextvars
import os
import re
import socket
import threading
import time
import uuid

REQUEST_ID_HEADER = "X-Arty-Request-Id"
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
UNAVAILABLE = "unavailable"
NANOSECONDS_PER_MS = 1_000_000
MS_PER_SECOND = 1000
STARTED, FIRST_TOKEN, LAST_TOKEN, FIRST_AUDIO = "started", "first_token", "last_token", "first_audio"
CANCEL, SLOT_RELEASED, FINISHED = "cancel", "slot_released", "finished"
MARKS = (STARTED, FIRST_TOKEN, LAST_TOKEN, FIRST_AUDIO, CANCEL, SLOT_RELEASED, FINISHED)
CLIENT_MARKS = frozenset({FIRST_AUDIO})
QUEUE, GPU_WAIT, MODEL_LOAD, PROMPT_EVAL, WRITING, SPEAKING, STOPPING = (
    "queue", "gpu_wait", "model_load", "prompt_eval", "writing", "to_first_audio", "stopping")
LOAD_DURATION, PROMPT_EVAL_DURATION, EVAL_DURATION = "load_duration", "prompt_eval_duration", "eval_duration"
LOOK_STAGES = (GPU_WAIT, MODEL_LOAD, PROMPT_EVAL, WRITING)
TOTAL = "total"
ENGINE_DURATIONS = (LOAD_DURATION, PROMPT_EVAL_DURATION, EVAL_DURATION)
LATE_MARK_SECONDS = 120
UNKNOWN_MARK = "mark must be one of: " + ", ".join(sorted(CLIENT_MARKS))
SOUND_BEFORE_WORDS = "first_audio comes after the reply's first token, and this turn has none yet"
ALREADY_MARKED = "this turn's first_audio is already marked"
TOO_LATE = f"this turn finished more than {LATE_MARK_SECONDS} seconds ago, so its first_audio is no longer taken"


class StoppedByTheUser(Exception):
    def __init__(self, *told):
        super().__init__(*told)
        self.report = {}


def new_request_id() -> str:
    return uuid.uuid4().hex


def accepted_request_id(sent) -> str:
    if isinstance(sent, str) and REQUEST_ID.fullmatch(sent):
        return sent
    return new_request_id()


def whole_ms(seconds: float) -> int:
    return max(0, round(seconds * MS_PER_SECOND))


def engine_ms(nanoseconds) -> int | None:
    if isinstance(nanoseconds, bool) or not isinstance(nanoseconds, (int, float)) or nanoseconds < 0:
        return None
    return round(nanoseconds / NANOSECONDS_PER_MS)


def shown(value):
    return UNAVAILABLE if value is None else value


def between(start, end):
    if start is None or end is None:
        return None
    return max(0, end - start)


class TurnTrace:
    def __init__(self, request_id: str = "", clock=time.monotonic):
        self.request_id = request_id or new_request_id()
        self.clock = clock
        self.received = clock()
        self.lock = threading.Lock()
        self.marks: dict[str, int] = {}
        self.engine: dict[str, int] = {}
        self.engine_calls = 0
        self.card_wait_ms = 0
        self.waited_for_a_card = False
        self.stopped = False
        self.help_text = ""
        self.has_spoken_first = False
        self.hang_ups: list = []

    def now_ms(self) -> int:
        return whole_ms(self.clock() - self.received)

    def mark(self, name: str) -> None:
        with self.lock:
            self.marks.setdefault(name, self.now_ms())

    def token_heard(self) -> None:
        with self.lock:
            moment = self.now_ms()
            self.marks.setdefault(FIRST_TOKEN, moment)
            self.marks[LAST_TOKEN] = moment

    def spoke_first(self) -> None:
        with self.lock:
            self.has_spoken_first = True

    def cancel(self) -> None:
        with self.lock:
            self.stopped = True
            self.marks.setdefault(CANCEL, self.now_ms())
            hang_ups, self.hang_ups = self.hang_ups, []
        for hang_up in hang_ups:
            hang_up()

    def hang_up_on_cancel(self, hang_up) -> None:
        with self.lock:
            if not self.stopped:
                self.hang_ups.append(hang_up)
                return
        hang_up()

    def forget_hang_up(self, hang_up) -> None:
        with self.lock:
            if hang_up in self.hang_ups:
                self.hang_ups.remove(hang_up)

    def client_mark(self, name) -> str | None:
        if not isinstance(name, str) or name not in CLIENT_MARKS:
            return UNKNOWN_MARK
        with self.lock:
            now = self.now_ms()
            if name in self.marks:
                return ALREADY_MARKED
            if FIRST_TOKEN not in self.marks and not self.has_spoken_first:
                return SOUND_BEFORE_WORDS
            if FINISHED in self.marks and now - self.marks[FINISHED] > LATE_MARK_SECONDS * MS_PER_SECOND:
                return TOO_LATE
            self.marks[name] = now
        return None

    def is_cancelled(self) -> bool:
        with self.lock:
            return self.stopped

    def waited_for_the_card(self, seconds: float) -> None:
        with self.lock:
            self.waited_for_a_card = True
            self.card_wait_ms += whole_ms(seconds)

    def engine_answered(self, raw) -> None:
        reported = raw if isinstance(raw, dict) else {}
        with self.lock:
            self.engine_calls += 1
            for name in ENGINE_DURATIONS:
                if (taken := engine_ms(reported.get(name))) is not None:
                    self.engine[name] = self.engine.get(name, 0) + taken

    def writing_ms(self, marks: dict) -> int | None:
        streamed = between(marks.get(FIRST_TOKEN), marks.get(LAST_TOKEN))
        return streamed if streamed is not None else self.engine.get(EVAL_DURATION)

    def durations(self) -> dict:
        marks = dict(self.marks)
        return {QUEUE: marks.get(STARTED), GPU_WAIT: self.card_wait_ms if self.engine_calls or self.waited_for_a_card else None,
                MODEL_LOAD: self.engine.get(LOAD_DURATION), PROMPT_EVAL: self.engine.get(PROMPT_EVAL_DURATION),
                WRITING: self.writing_ms(marks), SPEAKING: between(marks.get(FIRST_TOKEN), marks.get(FIRST_AUDIO)),
                STOPPING: between(marks.get(CANCEL), marks.get(SLOT_RELEASED))}

    def look_ms(self) -> dict:
        with self.lock:
            durations = self.durations()
            return {TOTAL: self.now_ms(), **{name: shown(durations[name]) for name in LOOK_STAGES}}

    def view(self) -> dict:
        with self.lock:
            durations = self.durations()
            marks = {name: shown(self.marks.get(name)) for name in MARKS}
            calls = self.engine_calls
        measured = {name: taken for name, taken in durations.items() if taken is not None}
        slowest = max(measured, key=measured.get) if any(measured.values()) else UNAVAILABLE
        return {"request_id": self.request_id, "marks_ms": marks,
                "stages_ms": {name: shown(taken) for name, taken in durations.items()},
                "slowest": slowest, "engine_calls": calls}


_current: contextvars.ContextVar = contextvars.ContextVar("turn_trace", default=None)


@contextlib.contextmanager
def tracing(trace: TurnTrace | None):
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def current() -> TurnTrace | None:
    return _current.get()


def engine_headers() -> dict:
    trace = current()
    return {REQUEST_ID_HEADER: trace.request_id} if trace is not None else {}


def end_if_stopped(trace: TurnTrace | None) -> None:
    if trace is not None and trace.is_cancelled():
        raise StoppedByTheUser("the user stopped this turn while the model was writing")


class OpenLines:
    def __init__(self):
        self.lock = threading.Lock()
        self.kept: list[socket.socket] = []
        self.is_cut = self.is_over = False

    def opened(self, line: socket.socket) -> None:
        with self.lock:
            if self.is_cut:
                raise StoppedByTheUser("the user stopped this turn before the connection was made")
            if not self.is_over:
                self.kept.append(socket.socket(fileno=os.dup(line.fileno())))

    def taken(self) -> list[socket.socket]:
        with self.lock:
            kept, self.kept = self.kept, []
            return kept

    def cut(self) -> None:
        with self.lock:
            self.is_cut = True
        for line in self.taken():
            with line, contextlib.suppress(OSError):
                line.shutdown(socket.SHUT_RDWR)

    def forget(self) -> None:
        with self.lock:
            self.is_over = True
        for line in self.taken():
            line.close()


_lines: contextvars.ContextVar[OpenLines | None] = contextvars.ContextVar("turn_open_lines", default=None)


def line_opened(line: socket.socket) -> None:
    if (lines := _lines.get()) is not None:
        lines.opened(line)


def ended_by_a_stop(work):
    trace = current()
    if trace is None:
        return work()
    end_if_stopped(trace)
    finished, outcome, lines = threading.Event(), {}, OpenLines()

    def run():
        _lines.set(lines)
        try:
            outcome["result"] = work()
        except BaseException as error:
            outcome["error"] = error
        finally:
            lines.forget()
            finished.set()

    def let_go():
        finished.set()
        lines.cut()
    trace.hang_up_on_cancel(let_go)
    threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True, name="look-up").start()
    finished.wait()
    trace.forget_hang_up(let_go)
    end_if_stopped(trace)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def carried(work):
    trace, lines = current(), _lines.get()

    def in_the_turn(*arguments, **named):
        token = _lines.set(lines)
        try:
            with tracing(trace):
                return work(*arguments, **named)
        finally:
            _lines.reset(token)
    return in_the_turn


def look_report() -> dict:
    trace = current()
    return {"arty": {"look_ms": trace.look_ms()}} if trace is not None else {}


def waited_for_the_card(seconds: float) -> None:
    if (trace := current()) is not None:
        trace.waited_for_the_card(seconds)


def engine_answered(raw) -> None:
    if (trace := current()) is not None:
        trace.engine_answered(raw)


def timing_tokens(feed):
    trace = current()
    if feed is None or trace is None:
        return feed

    def fed(piece):
        trace.token_heard()
        feed(piece)
    return fed
