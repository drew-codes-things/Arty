import contextlib
import contextvars
import functools
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import step_words
from step_words import Words

HEADER = "X-Arty-Steps"
FIELD = "arty_steps"
EVENT_KEY = "step"
TIMELINE_KEY = "timeline"
RUNNING, DONE, FAILED, WAITING = "running", "done", "failed", "waiting"
MAX_STEPS = 60
MAX_KEPT = 600
SCREENED_CHARS = 8000
MS_PER_SECOND = 1000
LOAD_NANOSECONDS = 1e9
KIND_AND_TIME = ("id", "kind", "state", "start_ms", "ms")
MODEL_WORDS = (step_words.THINKS, step_words.DECIDES, step_words.ANSWERS, step_words.WRITES)

_timeline: contextvars.ContextVar = contextvars.ContextVar("reply_steps_timeline", default=None)
_is_inside: contextvars.ContextVar = contextvars.ContextVar("reply_steps_inside", default=False)
_outcome: contextvars.ContextVar = contextvars.ContextVar("reply_steps_outcome", default=None)


def are_requested(headers, request: dict) -> bool:
    return headers.get(HEADER, "") == "1" or request.get(FIELD) is True


@dataclass
class Step:
    id: int
    group: int
    words: Words
    start: float
    detail: str = ""
    pages: list[dict] = field(default_factory=list)
    results: int | None = None
    state: str = RUNNING
    end: float | None = None
    label: str = ""
    is_emptied: bool = False


def never_crosses(text: str) -> bool:
    return False


class Timeline:
    def __init__(self, hides_own: bool = False, hides_words: bool = False, test: str = "", began: float | None = None,
                 clock=time.monotonic, crosses_the_line: Callable[[str], bool] = never_crosses):
        self.crosses_the_line, self.is_emptied = crosses_the_line, False
        self.hides_own, self.hides_words, self.test, self.clock = hides_own, hides_own or hides_words, test, clock
        self.began = clock() if began is None else began
        self.ended: float | None = None
        self.steps: list[Step] = []
        self.lock = threading.Lock()
        self.listeners: list[Callable[[], None]] = []

    def listen(self, listener: Callable[[], None]) -> None:
        self.listeners.append(listener)

    def tell_listeners(self) -> None:
        for listener in list(self.listeners):
            listener()

    def begin(self, words: Words, detail: str = "", pages: list[dict] = (), start: float | None = None) -> Step | None:
        with self.lock:
            if self.ended is not None or len(self.steps) >= MAX_KEPT or (words.is_own and self.hides_own):
                return None
            number = len(self.steps) + 1
            made = Step(number, number, words, self.clock() if start is None else start)
            if not self.hides_words:
                made.detail, made.pages = detail, list(pages)
            made.group = self.group_to_join(made)
            self.steps.append(made)
            self.screen(made)
        self.tell_listeners()
        return made

    def group_to_join(self, made: Step) -> int:
        last = self.steps[-1] if self.steps else None
        if last is None or last.words != made.words or last.state not in (RUNNING, DONE) or last.label or last.is_emptied:
            return made.id
        return last.group if made.words.joins or last.detail == made.detail else made.id

    def screen(self, step: Step) -> None:
        if not (self.is_emptied or step.is_emptied or step.detail or step.pages):
            return
        earlier = [words_shown_by(other) for other in self.steps if other is not step and (other.detail or other.pages)]
        if self.is_emptied or step.is_emptied \
                or self.crosses_the_line("\n".join([*earlier, words_shown_by(step)])[-SCREENED_CHARS:]):
            self.leave_the_group(step)
            empty(step)

    def empty_all(self) -> None:
        with self.lock:
            self.is_emptied = True
            for step in self.steps:
                empty(step)
        self.tell_listeners()

    def leave_the_group(self, step: Step) -> None:
        others = [other for other in self.steps if other.group == step.group and other is not step]
        if step.group != step.id:
            step.group = step.id
        elif others:
            for other in others:
                other.group = others[0].id

    def finish(self, step: Step | None, state: str = DONE, end: float | None = None, result=None, label: str = "") -> None:
        if step is None:
            return
        with self.lock:
            if self.ended is not None or step.state != RUNNING:
                return
            step.state, step.end, step.label = state, self.clock() if end is None else end, label
            if state != DONE or label:
                self.leave_the_group(step)
            if step.words is step_words.SEARCHES and state == DONE:
                found = step_words.pages_found(result)
                step.results = len(found)
                step.pages = [] if self.hides_words else found[:step_words.MAX_PAGES]
            self.screen(step)
        self.tell_listeners()

    def rename(self, step: Step | None, words: Words) -> None:
        if step is None or step.words == words:
            return
        with self.lock:
            if self.ended is not None:
                return
            self.leave_the_group(step)
            step.words = words
        self.tell_listeners()

    def add(self, words: Words, state: str = DONE, label: str = "", start: float | None = None) -> None:
        self.finish(self.begin(words, start=start), state, label=label)

    def close(self) -> None:
        self.end()
        self.tell_listeners()

    def end(self) -> None:
        with self.lock:
            if self.ended is not None:
                return
            self.ended = self.clock()
            for step in self.steps:
                if step.state == RUNNING:
                    step.state, step.end = DONE if step.words in MODEL_WORDS else FAILED, self.ended
                    if step.state == FAILED:
                        self.leave_the_group(step)

    def has(self, *words: Words) -> bool:
        with self.lock:
            return any(step.words in words for step in self.steps)

    def is_empty(self) -> bool:
        with self.lock:
            return not self.steps

    def ms_after_the_start(self, moment: float) -> int:
        return max(0, round((moment - self.began) * MS_PER_SECOND))

    def shown_group(self, steps: list[Step]) -> dict:
        first, count = steps[0], len(steps)
        is_running = any(step.state == RUNNING for step in steps)
        shown = {"id": first.group, "kind": first.words.kind, "label": label_of(first, count, is_running),
                 "state": RUNNING if is_running else first.state, "start_ms": self.ms_after_the_start(first.start),
                 "ms": None if is_running else whole_ms(max(step.end for step in steps) - first.start)}
        if count > 1:
            shown["count"] = count
        if detail := joined_details(steps):
            shown["detail"] = detail
        if first.results is not None and not is_running:
            shown["results"] = steps[-1].results
        if pages := distinct([page for step in steps for page in step.pages])[:step_words.MAX_PAGES]:
            shown["pages"] = pages
        return only_kind_and_time(shown) if first.is_emptied else shown

    def shown_steps(self) -> list[dict]:
        with self.lock:
            groups: dict[int, list[Step]] = {}
            for step in self.steps:
                groups.setdefault(step.group, []).append(step)
            shown = [self.shown_group(steps) for steps in groups.values()]
            is_emptied = self.is_emptied
        if len(shown) > MAX_STEPS:
            shown = [*shown[:MAX_STEPS - 1], rest_in_one(shown[MAX_STEPS - 1:])]
        return [only_kind_and_time(step) for step in shown] if is_emptied else shown

    def view(self) -> dict:
        shown = self.shown_steps()
        ms = self.ms_after_the_start(self.clock() if self.ended is None else self.ended)
        return {"steps": shown, "ms": ms, **({"test": self.test} if self.test else {})}


def empty(step: Step) -> None:
    step.detail, step.pages, step.results, step.label, step.is_emptied = "", [], None, "", True


def words_shown_by(step: Step) -> str:
    label = step.label or label_of(step, 1, step.state == RUNNING)
    return "\n".join([label, step.detail, *(step_words.words_of_page(page) for page in step.pages)])


def only_kind_and_time(shown: dict) -> dict:
    return {name: shown[name] for name in KIND_AND_TIME}


def whole_ms(seconds: float) -> int:
    return max(0, round(seconds * MS_PER_SECOND))


def label_of(step: Step, count: int, is_running: bool) -> str:
    if step.label:
        return step.label
    if step.state == FAILED:
        return step_words.FAILED_LABEL.format(doing=step.words.doing)
    if is_running:
        return step.words.doing
    return step.words.many.format(count=count) if count > 1 and step.words.many else step.words.done


def distinct(items: list) -> list:
    kept = []
    for item in items:
        if item not in kept:
            kept.append(item)
    return kept


def joined_details(steps: list[Step]) -> str:
    joined = ""
    for detail in distinct([step.detail for step in steps if step.detail]):
        longer = f"{joined}, {detail}" if joined else detail
        if len(longer) > step_words.DETAIL_CHARS:
            break
        joined = longer
    return joined


def rest_in_one(steps: list[dict]) -> dict:
    is_running = any(step["state"] == RUNNING for step in steps)
    start = steps[0]["start_ms"]
    return {"id": steps[0]["id"], "kind": step_words.OTHER, "label": step_words.MORE_LABEL.format(count=len(steps)),
            "state": RUNNING if is_running else DONE, "start_ms": start,
            "ms": None if is_running else max(step["start_ms"] + step["ms"] for step in steps) - start, "count": len(steps)}


class News:
    def __init__(self, find_timeline: Callable[[], Timeline | None]):
        self.find_timeline = find_timeline
        self.seen: dict[int, dict] = {}

    def changed(self) -> list[dict]:
        timeline = self.find_timeline()
        if timeline is None:
            return []
        return [step for step in timeline.shown_steps() if self.seen.get(step["id"]) != step]

    def are_there(self) -> bool:
        return bool(self.changed())

    def take(self) -> list[dict]:
        fresh = self.changed()
        self.seen.update({step["id"]: step for step in fresh})
        return fresh


class Live:
    def __init__(self, timeline: Timeline, send: Callable[[dict], None]):
        self.news, self.send, self.is_open, self.lock = News(lambda: timeline), send, True, threading.Lock()
        timeline.listen(self.send_news)

    def send_news(self) -> None:
        with self.lock:
            for step in self.news.take() if self.is_open else []:
                self.send(step)

    def stop(self) -> None:
        with self.lock:
            self.is_open = False


@contextlib.contextmanager
def recording(timeline: Timeline | None, send: Callable[[dict], None] | None = None):
    live = Live(timeline, send) if timeline is not None and send is not None else None
    token = _timeline.set(timeline)
    try:
        yield timeline
    finally:
        _timeline.reset(token)
        if timeline is not None:
            timeline.close()
        if live is not None:
            live.stop()


def current() -> Timeline | None:
    return None if _is_inside.get() else _timeline.get()


def reply_was_replaced() -> None:
    if (timeline := _timeline.get()) is not None:
        timeline.empty_all()


def carrying(work):
    timeline, inside = _timeline.get(), _is_inside.get()
    if timeline is None:
        return work

    @functools.wraps(work)
    def carried(*arguments, **named):
        tokens = _timeline.set(timeline), _is_inside.set(inside)
        try:
            return work(*arguments, **named)
        finally:
            _timeline.reset(tokens[0])
            _is_inside.reset(tokens[1])
    return carried


class Outcome:
    def __init__(self, words: Words):
        self.words, self.result, self.failed = words, None, False

    def came_back(self, result):
        self.result = result
        self.failed = self.failed or step_words.says_it_did_not_work(self.words, result)
        return result


def failed(told: str) -> str:
    if (outcome := _outcome.get()) is not None:
        outcome.failed = True
    return told


@contextlib.contextmanager
def step(words: Words, detail: str = "", pages: list[dict] = ()):
    timeline, outcome = current(), Outcome(words)
    started = timeline.begin(words, detail, pages) if timeline is not None else None
    tokens = _is_inside.set(_is_inside.get() or timeline is not None), _outcome.set(outcome)
    try:
        yield outcome
    except BaseException:
        outcome.failed = True
        raise
    finally:
        _is_inside.reset(tokens[0])
        _outcome.reset(tokens[1])
        if timeline is not None:
            timeline.finish(started, FAILED if outcome.failed else DONE, result=outcome.result)


def tool(name: str, arguments):
    if current() is None:
        return step(step_words.USES_TOOL)
    words = step_words.words_for(name)
    return step(words, step_words.detail_of(words, arguments), step_words.pages_of(words, arguments))


def waits_for_an_ok(name: str) -> None:
    if (timeline := current()) is not None:
        timeline.add(step_words.words_for(name), WAITING, step_words.WAITING_LABEL)


def held_back(name: str) -> None:
    if (timeline := current()) is not None:
        timeline.add(step_words.words_for(name), DONE, step_words.HELD_LABEL)


def happened(words: Words, start: float) -> None:
    if (timeline := current()) is not None:
        timeline.add(words, start=start)


def shortcut_ran(name: str, answer, start: float) -> None:
    timeline, words = current(), step_words.WORDS_OF_TOOL.get(name)
    if timeline is not None and words is not None and not timeline.has(words):
        timeline.add(words, FAILED if step_words.says_it_did_not_work(words, answer) else DONE, start=start)


def checking():
    timeline = current()
    if timeline is None or not timeline.has(*MODEL_WORDS):
        return step(step_words.CHECKS_REQUEST)
    wrote = timeline.has(step_words.WRITES, step_words.ANSWERS)
    return step(step_words.CHECKS_ANSWER if wrote else step_words.CHECKS_NEXT_STEP)


class ModelCall:
    def __init__(self, timeline: Timeline, thinks: bool, has_to_load: bool):
        self.timeline, self.thinks, self.has_to_load = timeline, thinks, has_to_load
        self.has_thought = self.has_written = False
        self.started = timeline.clock()
        self.step = timeline.begin(step_words.LOADS_MODEL if has_to_load else self.first_words())

    def first_words(self) -> Words:
        return step_words.THINKS if self.thinks else step_words.ANSWERS

    def loaded(self, at: float | None = None) -> None:
        if self.has_to_load:
            self.has_to_load = False
            self.timeline.finish(self.step, end=at)
            self.step = self.timeline.begin(self.first_words(), start=at)

    def heard_thinking(self, feed):
        def fed(piece):
            self.loaded()
            self.has_thought = True
            if feed is not None:
                feed(piece)
        return fed

    def heard_writing(self, feed):
        def fed(piece):
            if not self.has_written:
                self.starts_writing()
            feed(piece)
        return fed

    def starts_writing(self) -> None:
        self.loaded()
        self.has_written = True
        if self.has_thought:
            self.timeline.finish(self.step)
            self.step = self.timeline.begin(step_words.WRITES)
        else:
            self.timeline.rename(self.step, step_words.WRITES)

    def answered(self, raw) -> None:
        reply = raw if isinstance(raw, dict) else {}
        message = reply.get("message") if isinstance(reply.get("message"), dict) else {}
        self.loaded(self.started + (reply.get("load_duration") or 0) / LOAD_NANOSECONDS)
        if self.has_thought or message.get("thinking"):
            return
        if message.get("tool_calls"):
            self.timeline.rename(self.step, step_words.DECIDES)
        elif message.get("content"):
            self.timeline.rename(self.step, step_words.WRITES)
        else:
            self.timeline.rename(self.step, step_words.ANSWERS)

    def ended(self, state: str) -> None:
        self.timeline.finish(self.step, state)


class UnseenCall:
    def heard_thinking(self, feed):
        return feed

    def heard_writing(self, feed):
        return feed

    def answered(self, raw) -> None:
        return None


@contextlib.contextmanager
def model_call(body: dict, is_unloaded: Callable[[str], bool], quiet_endings: tuple = ()):
    timeline = current()
    if timeline is None:
        yield UnseenCall()
        return
    call = ModelCall(timeline, bool(body.get("think")), is_unloaded(str(body.get("model") or "")))
    try:
        yield call
    except quiet_endings:
        call.ended(DONE)
        raise
    except BaseException:
        call.ended(FAILED)
        raise
    call.ended(DONE)
