import contextlib
import contextvars
import http.client
import json
import logging
import socket
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

import engine_key
import reply_wait
import turn_trace

from settings import ARTY_ENGINE_URL

GENERATION_PATHS = ("/api/chat", "/api/generate")
WATCH_SECONDS = 0.25
MOST_MANUAL_RPC_WAIT_SECONDS = 2 * 60 * 60
MOST_LIVE_CHAT_WAIT_SECONDS = 10 * 60
NOT_STREAMED = "_debug_render_only"
STREAM_CUT = "model error: the engine stream ended before the reply was finished"


log = logging.getLogger("brain")


class TurnStopped(Exception):
    pass


class WaitedTooLong(TurnStopped):
    pass


class Preempted(TurnStopped):
    pass


class OutOfTime(TurnStopped):
    pass


@dataclass
class Guard:
    deadline: float
    is_interrupted: object = None
    clock: object = time.monotonic
    interrupted: bool = field(default=False)
    watch: object = None
    outside: bool = False

    def seconds_left(self) -> float:
        return self.deadline - self.clock()

    def check(self) -> None:
        if self.is_interrupted and self.is_interrupted():
            self.interrupted = True
            raise Preempted("outside work needs the model")
        if self.seconds_left() <= 0:
            raise OutOfTime("the room turn ran out of time")


class OutsideWork:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.running = 0
        self.last_seen: float | None = None

    @contextlib.contextmanager
    def working(self):
        with self.lock:
            self.running += 1
            self.last_seen = self.clock()
        try:
            yield
        finally:
            with self.lock:
                self.running -= 1
                self.last_seen = self.clock()

    def is_busy(self) -> bool:
        with self.lock:
            running = self.running > 0
        return running or manual_rpc_busy()

    def quiet_for(self) -> float:
        if manual_rpc_busy():
            return 0.0
        with self.lock:
            if self.running:
                return 0.0
            return float("inf") if self.last_seen is None else self.clock() - self.last_seen


class ModelCalls:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = 0

    @contextlib.contextmanager
    def calling(self):
        with self.lock:
            self.running += 1
        try:
            yield
        finally:
            with self.lock:
                self.running -= 1

    def in_flight(self) -> bool:
        with self.lock:
            return self.running > 0


outside_work = OutsideWork()
task_model_calls = ModelCalls()
_guard: contextvars.ContextVar = contextvars.ContextVar("engine_guard", default=None)
_housekeeping: contextvars.ContextVar = contextvars.ContextVar("engine_housekeeping", default=False)


@contextlib.contextmanager
def guarded(guard: Guard):
    token = _guard.set(guard)
    try:
        yield guard
    finally:
        _guard.reset(token)


@contextlib.contextmanager
def housekeeping():
    token = _housekeeping.set(True)
    try:
        yield
    finally:
        _housekeeping.reset(token)


@dataclass(frozen=True)
class BackgroundWork:
    is_cancelled: object = None
    task: bool = False
    is_a_question: bool = False


@contextlib.contextmanager
def background(is_cancelled=None, task: bool = False, is_a_question: bool = False):
    token = _housekeeping.set(BackgroundWork(is_cancelled, task, is_a_question))
    try:
        yield
    finally:
        _housekeeping.reset(token)


def run_background(function, *args, is_a_question: bool = False, **kwargs):
    with background(is_a_question=is_a_question):
        return function(*args, **kwargs)


def manual_rpc_busy() -> bool:
    import models
    return models.manual_rpc_in_use()


def is_the_running_manual_rpc_model(model: str) -> bool:
    import models
    return bool(model) and model in models.manual_rpc_models_running()


def gives_way_to_chats(work) -> bool:
    return isinstance(work, BackgroundWork) and (work.task or work.is_a_question)


def is_giving_way_to_chats() -> bool:
    return gives_way_to_chats(_housekeeping.get())


def is_cancelled(work) -> bool:
    return isinstance(work, BackgroundWork) and bool(work.is_cancelled) and bool(work.is_cancelled())


def is_this_work_cancelled() -> bool:
    return is_cancelled(_housekeeping.get())


def wait_for_manual_rpc(model: str = "") -> None:
    work = _housekeeping.get()
    if not work:
        return
    if gives_way_to_chats(work):
        reply_wait.wait_for_the_reply(MOST_LIVE_CHAT_WAIT_SECONDS)
    started = time.monotonic()
    waiting = False
    while True:
        if is_cancelled(work):
            raise TurnStopped("background task cancelled while waiting for the manual RPC model")
        if is_the_running_manual_rpc_model(model) or not manual_rpc_busy():
            if waiting:
                log.info("the PC-only model is done after %.0f s; background work carries on", time.monotonic() - started)
            return
        if not waiting:
            log.info("background work for %s waits while a PC-only model runs", model or "the engine")
            waiting = True
        if time.monotonic() - started >= MOST_MANUAL_RPC_WAIT_SECONDS:
            log.warning("gave up waiting for the PC-only model after %.0f s", time.monotonic() - started)
            raise WaitedTooLong(f"the PC-only model was still running after {MOST_MANUAL_RPC_WAIT_SECONDS // 60} minutes")
        time.sleep(WATCH_SECONDS)


def current() -> Guard | None:
    return _guard.get()


def is_generation(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    engine = urllib.parse.urlsplit(ARTY_ENGINE_URL)
    return parts.netloc == engine.netloc and parts.path in GENERATION_PATHS


def outside_use(url: str):
    work = _housekeeping.get()
    if isinstance(work, BackgroundWork) and work.task and is_generation(url):
        return task_model_calls.calling()
    if current() is not None or work or not is_generation(url):
        return contextlib.nullcontext()
    return outside_work.working()


def streamed_body(body: dict) -> dict:
    return body if body.get(NOT_STREAMED) else {**body, "stream": True}


def joined_reply(path: str, events: list[dict], on_text=None, on_thinking=None) -> dict:
    last, content, thinking, calls = {}, [], [], []
    for event in events:
        if event.get("error"):
            raise RuntimeError(f"model error: {event['error']}")
        last = event
        piece = event.get("message") or {}
        calls += piece.get("tool_calls") or []
        text = piece.get("content") or event.get("response") or ""
        thought = piece.get("thinking") or event.get("thinking") or ""
        content.append(text)
        thinking.append(thought)
        if on_text and text:
            on_text(text)
        if on_thinking and thought:
            on_thinking(thought)
    if not last.get("done"):
        raise RuntimeError(STREAM_CUT)
    if path == "/api/generate":
        return {**last, "response": "".join(content), "thinking": "".join(thinking)}
    message = {"role": "assistant", "content": "".join(content), "tool_calls": calls}
    if any(thinking):
        message["thinking"] = "".join(thinking)
    return {**last, "message": message}


def read_events(response, on_line=None) -> list[dict]:
    events = []
    for line in response:
        if not line.strip():
            continue
        if on_line:
            on_line()
        events.append(json.loads(line))
    return events


class EngineCall:
    def __init__(self, url: str, seconds: float):
        parts = urllib.parse.urlsplit(url)
        self.path = parts.path
        connection_kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.connection = connection_kind(parts.hostname, parts.port, timeout=seconds)
        self.key_headers = engine_key.headers(url)
        self.lock = threading.Lock()
        self.sock = None
        self.stopped = False

    def ask(self, body: dict, on_text, on_thinking, on_line=None, headers: dict | None = None):
        self.connection.connect()
        self.connection.auto_open = 0
        with self.lock:
            self.sock = self.connection.sock
            if self.stopped:
                raise TurnStopped("the room call was stopped before it was sent")
            self.connection.request("POST", self.path, body=json.dumps(body).encode(),
                                    headers={**(headers or {}), **self.key_headers, "Content-Type": "application/json"})
        response = self.connection.getresponse()
        if response.status >= 400:
            raise RuntimeError(f"model error: the engine answered {response.status} {response.read()[:200]!r}")
        if body.get(NOT_STREAMED):
            raw = response.read()
            return json.loads(raw) if raw else None
        return joined_reply(self.path, read_events(response, on_line), on_text, on_thinking)

    def hang_up(self) -> None:
        with self.lock:
            self.stopped = True
            sock = self.sock
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        self.connection.close()


@contextlib.contextmanager
def watched_call(watch, model: str):
    if watch is None:
        yield None
        return
    on_line = watch.call_started(model)
    try:
        yield on_line
    finally:
        watch.call_ended(model)


def counted_as_outside_work(guard: Guard):
    if guard.outside and not _housekeeping.get():
        return outside_work.working()
    return contextlib.nullcontext()


def guarded_call(url: str, body: dict, guard: Guard, timeout: float = 600, on_text=None, on_thinking=None):
    guard.check()
    with counted_as_outside_work(guard), watched_call(guard.watch, str(body.get("model") or "")) as on_line:
        reply = watched_guarded_call(url, body, guard, timeout, on_text, on_thinking, on_line)
    turn_trace.engine_answered(reply)
    return reply


def watched_guarded_call(url: str, body: dict, guard: Guard, timeout: float, on_text, on_thinking, on_line):
    call = EngineCall(url, max(0.1, min(timeout, guard.seconds_left())))
    outcome: dict = {}
    headers = turn_trace.engine_headers()

    def run():
        try:
            outcome["reply"] = call.ask(streamed_body(body), on_text, on_thinking, on_line, headers)
        except Exception as error:  # noqa: BLE001
            outcome["error"] = error

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(WATCH_SECONDS)
            if worker.is_alive():
                guard.check()
    except TurnStopped:
        call.hang_up()
        raise
    if "error" in outcome:
        raise outcome["error"]
    return outcome["reply"]
