import contextlib
import contextvars
import functools
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import private_text
import step_details
import step_words
import tool_outcome
from step_words import Words

HEADER = "X-Arty-Steps"
FIELD = "arty_steps"
EVENT_KEY = "step"
TIMELINE_KEY = "timeline"
OPENS = "opens"
NOT_NUMBERED = 0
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
    screened: str = ""
    told: step_details.Told | None = None
    checking: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)


def never_crosses(text: str) -> bool:
    return False


class Timeline:
    def __init__(self, hides_own: bool = False, hides_words: bool = False, test: str = "", began: float | None = None,
                 clock=time.monotonic, crosses_the_line: Callable[[str], bool] = never_crosses,
                 texts_that_matter: Callable[[list[str]], tuple[str, ...]] = tuple,
                 details: step_details.Rules | None = None):
        self.crosses_the_line, self.texts_that_matter, self.is_emptied = crosses_the_line, texts_that_matter, False
        self.details = details
        self.hides_own, self.hides_words, self.test, self.clock = hides_own, hides_own or hides_words, test, clock
        self.began = clock() if began is None else began
        self.ended: float | None = None
        self.steps: list[Step] = []
        self.lock, self.checks_in_turn = threading.Lock(), threading.Lock()
        self.listeners: list[Callable[[], None]] = []

    def listen(self, listener: Callable[[], None]) -> None:
        self.listeners.append(listener)

    def tell_listeners(self) -> None:
        for listener in list(self.listeners):
            listener()

    def begin(self, words: Words, detail: str = "", pages: list[dict] = (), start: float | None = None,
              told: step_details.Told | None = None) -> Step | None:
        made = Step(NOT_NUMBERED, NOT_NUMBERED, words, self.clock() if start is None else start, told=told)
        if not self.hides_words:
            made.detail, made.pages = detail, list(pages)
        with self.turn_to_check(made):
            crosses = self.takes(words) and self.crosses_with_the_earlier_ones(made)
            with self.lock:
                if not self.takes(words):
                    return None
                made.id = len(self.steps) + 1
                made.group = self.group_to_join(made)
                if self.details is None:
                    made.told = None
                self.steps.append(made)
                self.keep_or_empty(made, crosses)
        self.tell_listeners()
        return made

    def takes(self, words: Words) -> bool:
        return self.ended is None and len(self.steps) < MAX_KEPT and not (words.is_own and self.hides_own)

    def turn_to_check(self, step: Step):
        return self.checks_in_turn if step.detail or step.pages else contextlib.nullcontext()

    def group_to_join(self, made: Step) -> int:
        last = self.steps[-1] if self.steps else None
        if last is None or last.words != made.words or last.state not in (RUNNING, DONE) or last.label or last.is_emptied:
            return made.id
        return last.group if made.words.joins or last.detail == made.detail else made.id

    def keep_or_empty(self, step: Step, crosses: bool) -> None:
        if self.is_emptied or step.is_emptied or crosses:
            self.leave_the_group(step)
            empty(step)
        elif step.detail or step.pages:
            step.screened = words_shown_by(step)

    def crosses_with_the_earlier_ones(self, step: Step) -> bool:
        with self.lock:
            if self.is_emptied or step.is_emptied or not (step.detail or step.pages):
                return False
            earlier = [other.screened for other in self.steps if other.id != step.id and (other.detail or other.pages)]
        texts = [*earlier, words_shown_by(step)]
        shown = last_texts(texts, SCREENED_CHARS)
        whole = texts[-len(shown):]
        return bool(self.texts_that_matter(whole)) and self.crosses_the_line("\n".join(shown))

    def empty_all(self) -> None:
        with self.lock:
            self.is_emptied = True
            for step in self.steps:
                empty(step)
        self.tell_listeners()

    def forget_details(self) -> None:
        with self.lock:
            self.details = None
            for step in self.steps:
                step.told = None

    def told_of(self, name: str, arguments) -> step_details.Told | None:
        rules = self.details
        return rules.asked(name, arguments) if rules is not None and name else None

    def told_with(self, name: str, answer) -> step_details.Told | None:
        rules, told = self.details, self.told_of(name, {})
        return replace(told, output=rules.came_back(told, answer)) if told is not None else None

    def output_of(self, step: Step | None, result) -> step_details.Shown | None:
        rules, told = self.details, step.told if step is not None else None
        return rules.came_back(told, result) if rules is not None and told is not None else None

    def leave_the_group(self, step: Step) -> None:
        others = [other for other in self.steps if other.group == step.group and other is not step]
        if step.group != step.id:
            step.group = step.id
        elif others:
            for other in others:
                other.group = others[0].id

    def finish(self, step: Step | None, state: str = DONE, end: float | None = None, result=None, label: str = "",
               output: step_details.Shown | None = None) -> None:
        if step is None:
            return
        finished = replace(step, state=state, end=self.clock() if end is None else end, label=label)
        if step.words is step_words.SEARCHES and state == DONE:
            found = step_words.pages_found(result)
            finished.results = len(found)
            finished.pages = [] if self.hides_words else found[:step_words.MAX_PAGES]
        with self.turn_to_check(finished):
            crosses = self.is_still_running(step) and self.crosses_with_the_earlier_ones(finished)
            with self.lock:
                if not self.is_still_running(step):
                    return
                step.state, step.end, step.label = finished.state, finished.end, finished.label
                step.results, step.pages = finished.results, finished.pages
                if step.told is not None:
                    step.told = replace(step.told, output=output, is_checked=False)
                if state != DONE or label:
                    self.leave_the_group(step)
                self.keep_or_empty(step, crosses)
        self.tell_listeners()

    def is_still_running(self, step: Step) -> bool:
        return self.ended is None and step.state == RUNNING

    def rename(self, step: Step | None, words: Words) -> None:
        if step is None or step.words == words:
            return
        with self.lock:
            if self.ended is not None:
                return
            self.leave_the_group(step)
            step.words = words
        self.tell_listeners()

    def add(self, words: Words, state: str = DONE, label: str = "", start: float | None = None,
            told: step_details.Told | None = None) -> None:
        self.finish(self.begin(words, start=start, told=told), state, label=label, output=told.output if told is not None else None)

    def close(self) -> None:
        self.end()
        self.tell_listeners()

    def end(self) -> None:
        with self.checks_in_turn, self.lock:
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
        if any(step.told is not None for step in steps):
            shown[OPENS] = True
        return only_kind_and_time(shown) if first.is_emptied else shown

    def shown_steps(self) -> list[dict]:
        return self.shown_and_folded_steps()[0]

    def shown_and_folded_steps(self) -> tuple[list[dict], list[dict]]:
        with self.lock:
            groups: dict[int, list[Step]] = {}
            for step in self.steps:
                groups.setdefault(step.group, []).append(step)
            shown = [self.shown_group(steps) for steps in groups.values()]
            is_emptied = self.is_emptied
        folded = [only_kind_and_time(step) for step in shown[MAX_STEPS:]]
        if len(shown) > MAX_STEPS:
            shown = [*shown[:MAX_STEPS - 1], rest_in_one(shown[MAX_STEPS - 1:])]
        return [only_kind_and_time(step) for step in shown] if is_emptied else shown, folded

    def groups_that_open(self) -> list[tuple[dict, list[Step]]]:
        listed = [shown for shown in self.shown_steps() if shown.get(OPENS)]
        with self.lock:
            groups = [(shown, [step for step in self.steps if step.group == shown["id"] and step.told is not None]) for shown in listed]
        return [(shown, steps) for shown, steps in groups if steps]

    def sentences(self) -> list[dict]:
        rules = self.details
        with self.lock:
            told = {step.id: step.told for step in self.steps if step.told is not None}
        found = [{"id": shown["id"], "sentence": sentence_of(shown, [call_view(step, told[step.id]) for step in steps if step.id in told])}
                 for shown, steps in self.groups_that_open()]
        if found and rules.crosses_the_line("\n".join(step["sentence"] for step in found)):
            return []
        return found if self.details is not None else []

    def opened(self, step_id: str) -> dict | None:
        rules = self.details
        shown, steps = next((group for group in self.groups_that_open() if str(group[0]["id"]) == step_id), (None, []))
        calls = [call for step in steps if (call := self.checked_call(rules, step)) is not None]
        if not calls or self.details is None:
            return None
        return {"id": shown["id"], "kind": shown["kind"], "state": shown["state"], "sentence": sentence_of(shown, calls), "calls": calls}

    def checked_call(self, rules: step_details.Rules | None, step: Step) -> dict | None:
        with step.checking:
            while rules is not None and (told := step.told) is not None:
                checked = rules.checked(told)
                with self.lock:
                    if step.told is told:
                        step.told = checked
                        return call_view(step, checked)
        return None

    def view(self) -> dict:
        shown = self.shown_steps()
        ms = self.ms_after_the_start(self.clock() if self.ended is None else self.ended)
        return {"steps": shown, "ms": ms, **({"test": self.test} if self.test else {})}


def empty(step: Step) -> None:
    step.detail, step.pages, step.results, step.label, step.is_emptied, step.screened = "", [], None, "", True, ""
    step.told = None


def sentence_of(shown: dict, calls: list[dict]) -> str:
    return calls[0]["sentence"] if len(calls) == 1 else shown["label"]


def call_view(step: Step, told: step_details.Told) -> dict:
    sentence = told.sentence if step.state == DONE and not step.label else label_of(step, 1, step.state == RUNNING)
    return {"sentence": sentence, "state": step.state, "input": told.input.view() if told.input is not None else None,
            "output": told.output.view() if told.output is not None else None}


def last_texts(texts: list[str], most: int) -> list[str]:
    kept, room = [], most
    for text in reversed(texts):
        if room <= 0:
            break
        kept.insert(0, text[-room:])
        room -= len(text) + 1
    return kept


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
        shown, folded = timeline.shown_and_folded_steps()
        already_sent = [step for step in folded if step["id"] in self.seen]
        return [step for step in [*already_sent, *shown] if self.seen.get(step["id"]) != step]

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


def may_open(find_hidden: Callable[[], private_text.HiddenText]) -> None:
    timeline = _timeline.get()
    if timeline is not None and (rules := timeline.details) is not None:
        rules.open_with(find_hidden())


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
    def __init__(self, tool_name: str):
        self.tool_name, self.result, self.failed = tool_name, None, False
        self.whole_result = None

    def came_back(self, result):
        self.result = result
        self.failed = self.failed or tool_outcome.did_not_work(self.tool_name, result)
        return result


def came_back_whole(result: str) -> None:
    if (outcome := _outcome.get()) is not None:
        outcome.whole_result = result


def failed(told: str) -> str:
    if (outcome := _outcome.get()) is not None:
        outcome.failed = True
    return told


@contextlib.contextmanager
def step(words: Words, detail: str = "", pages: list[dict] = (), tool_name: str = "", arguments=None):
    timeline, outcome = current(), Outcome(tool_name)
    told = timeline.told_of(tool_name, arguments) if timeline is not None else None
    started = timeline.begin(words, detail, pages, told=told) if timeline is not None else None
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
            came_back = outcome.result if outcome.whole_result is None else outcome.whole_result
            timeline.finish(started, FAILED if outcome.failed else DONE, result=outcome.result, output=timeline.output_of(started, came_back))


def tool(name: str, arguments):
    if current() is None:
        return step(step_words.USES_TOOL)
    words = step_words.words_for(name)
    return step(words, step_words.detail_of(words, arguments), step_words.pages_of(words, arguments), name, arguments)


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
        timeline.add(words, FAILED if tool_outcome.did_not_work(name, answer) else DONE, start=start, told=timeline.told_with(name, answer))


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
