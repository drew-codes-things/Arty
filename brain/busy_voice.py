import contextlib
import contextvars
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import NamedTuple

import drafts
import engine_guard
import honesty
import quick_first
import tool_success
import turn_trace

log = logging.getLogger("brain")

REQUEST_FIELD = "arty_busy_voice"
EVENT_KEY = "busy_line"
QUIET_SECONDS = (8.0, 15.0, 25.0, 40.0)
CAREFUL_QUIET_SECONDS = (15.0,)
STILL_HERE_SECONDS = 15.0
RECHECK_SECONDS = 2.0
SHOWN_SECONDS = 5.0
RUNNING, DONE, EMPTY, FAILED, STOPPED, WAITING, HELD = "running", "done", "empty", "failed", "stopped", "waiting", "held"
UNSURE, PART = "unsure", "part"

STILL_HERE = "I'm still here, give me a moment."
TAKES_LONGER = "That's taking longer than usual, I'm still waiting for it."
STILL_RUNNING = "That step is still running, and I'm waiting for it."
NEEDS_YOUR_OK = "That needs your OK before I do it."
ON_HOLD = "That isn't done yet, it's on hold for a moment."
UNDONE = {WAITING: "one step still needs your OK", HELD: "one step is on hold for a moment"}
READING_RESULTS = "The search is done, I'm reading the results now."
WORKING_ON_IT = "I'm working on that now"
STILL_WORKING = "I'm still working on the answer"
ON_ANOTHER_PAGE = "I'm reading another page"
HELD_START = "Held, not done yet"
NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")
COULD_NOT = re.compile(r"^\W*(?:search is unavailable|that tool isn't available|(?:the [\w ]{0,40}?)?(?:isn't running|is paused|"
                       r"(?:is )?not reachable|timed out)|browser error|no such file|refused:|the browser (?:on|isn't))", re.IGNORECASE)
READ_STATES = (DONE, PART)
STOPPED_ON_PURPOSE = (turn_trace.StoppedByTheUser, engine_guard.TurnStopped)


class Kind(NamedTuple):
    doing: str
    done: str
    usual_seconds: float | None = None
    is_own: bool = True
    done_in_part: str = ""


SEARCH = Kind("searching the web", "searched the web", 10.0, is_own=False)
PAGE = Kind("reading a page", "read a page", 25.0, is_own=False)
OPEN_PAGE = Kind("reading the page that's open", "read a page", 25.0, is_own=False)
STEP = Kind("working on one step", "finished one step", is_own=False, done_in_part="done part of one step")
KIND_OF_LINE = {
    quick_first.LOOK_UP_LINE: SEARCH,
    quick_first.WEATHER_LINE: Kind("checking the weather", "checked the weather", 10.0, is_own=False),
    quick_first.SUM_LINE: Kind("working out the numbers", "worked out the numbers", 5.0, is_own=False),
    quick_first.CALENDAR_LINE: Kind("looking at your calendar", "looked at your calendar", 10.0),
    quick_first.EMAIL_LINE: Kind("looking through your email", "looked through your email", 30.0,
                                 done_in_part="looked through part of your email"),
    quick_first.FILE_LINE: Kind("reading the file", "read the file", done_in_part="read part of the file"),
    quick_first.LISTS_LINE: Kind("looking at your list", "looked at your list", 5.0),
    quick_first.LOOK_BACK_LINE: Kind("looking through our earlier chats", "looked through our earlier chats", 30.0),
    quick_first.REMINDERS_LINE: Kind("looking at your reminders", "looked at your reminders", 5.0),
    quick_first.SERVERS_LINE: Kind("checking your servers", "checked your servers", 15.0),
}
PAGE_TOOLS = frozenset({"fetch__fetch", "read_web_page", "workspace__browser_open"})
READS_THE_OPEN_PAGE = "workspace__browser_read"

clock = time.monotonic
start_timer = quick_first.start_timer


def kind_of(tool: str) -> Kind:
    if tool == READS_THE_OPEN_PAGE:
        return OPEN_PAGE
    return PAGE if tool in PAGE_TOOLS else KIND_OF_LINE.get(quick_first.TOOL_LINES.get(tool, ""), STEP)


def state_of(result, tool: str = "") -> str:
    text = result if isinstance(result, str) else ""
    if text.startswith(HELD_START):
        return HELD
    if text.startswith("No results"):
        return EMPTY
    if tool_success.says_it_worked(tool, text):
        return DONE
    if tool_success.says_a_part_was_read(tool, text):
        return PART
    return FAILED if says_it_failed(text) or tool_success.is_an_unread_page(tool, text) else UNSURE


def says_it_failed(text: str) -> bool:
    return honesty.did_not_work(text) or bool(COULD_NOT.search(text))


def page_state(text: str, is_cut: bool = False) -> str:
    if not text.strip() or says_it_failed(text):
        return FAILED
    return PART if is_cut or tool_success.leaves_something_out(text) else DONE


@dataclass
class Step:
    kind: Kind
    began: float
    state: str = RUNNING
    tool: str = ""
    page: str = ""

    def came_back(self, result):
        self.state = state_of(result, self.tool)
        self.page = tool_success.page_address(result) if self.state in READ_STATES and self.kind in (PAGE, OPEN_PAGE) else ""
        return result


def amount(number: int) -> str:
    return NUMBERS[number] if number < len(NUMBERS) else str(number)


def counted(number: int, thing: str) -> str:
    return f"{amount(number)} {thing}" if number == 1 else f"{amount(number)} {thing}s"


def pages_read(steps: list[Step], states: tuple = READ_STATES) -> int:
    pages = [step.page for step in steps if step.kind in (PAGE, OPEN_PAGE) and step.state in states]
    return len({page for page in pages if page}) + pages.count("")


def are_read_in_part(steps: list[Step]) -> bool:
    return pages_read(steps, (DONE,)) < pages_read(steps)


def pages_not_opened(steps: list[Step]) -> int:
    return sum(step.kind is PAGE and step.state not in READ_STATES for step in steps)


def pages_so_far(read: int, unread: int, is_on_another: bool, is_in_part: bool = False) -> str:
    if not read:
        return f"{counted(unread, 'page')} couldn't be read"
    some_of = ("part of " if read == 1 else "parts of ") if is_in_part else ""
    if unread:
        return f"I've read {some_of}{counted(read, 'page')}, {'another' if unread == 1 else counted(unread, 'other')} couldn't be read"
    if is_in_part:
        return f"I've read {some_of}{counted(read, 'page')}"
    if read > 1 and is_on_another:
        return f"I've read {amount(read)} of the pages"
    return f"I've read {counted(read, 'page')}"


def what_ended(steps: list[Step], running: Step | None = None) -> str:
    last = steps[-1]
    if last.state in UNDONE:
        return UNDONE[last.state]
    if last.kind is PAGE and last.state != STOPPED or last.kind is OPEN_PAGE and last.state in READ_STATES:
        is_on_another = running is not None and running.kind is PAGE
        return pages_so_far(pages_read(steps), pages_not_opened(steps), is_on_another, are_read_in_part(steps))
    name = "the search" if last.kind is SEARCH else "one step" if last.kind is STEP else last.kind.doing
    if last.state == FAILED:
        return f"{name} didn't work"
    if last.state == STOPPED:
        return f"{name} was stopped"
    if last.state == EMPTY:
        return f"{name} found nothing"
    if last.kind is SEARCH:
        return "the search is done"
    return f"I've {last.kind.done_in_part if last.state == PART else last.kind.done}"


def what_runs(step: Step, ended: list[Step]) -> str:
    if step.kind is PAGE:
        if any(earlier.kind in (PAGE, OPEN_PAGE) and earlier.state == UNSURE for earlier in ended):
            return ON_ANOTHER_PAGE
        read = pages_read(ended)
        if pages_not_opened(ended) or read >= len(ORDINALS):
            return "I'm on the next one"
        return f"I'm on the {ORDINALS[read]}" if read else "I'm reading the first page"
    if step.kind is STEP:
        return "I'm on the next step" if any(earlier.state != UNSURE for earlier in ended) else WORKING_ON_IT
    is_another = any(earlier.kind == step.kind for earlier in ended)
    return f"I'm {step.kind.doing} again" if is_another else f"I'm {step.kind.doing}"


def sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:]}."


def without_own_things(step: Step) -> Step:
    return Step(STEP, step.began, step.state) if step.kind.is_own else step


def true_lines(steps: list[Step], now: float) -> Iterator[str]:
    if not steps:
        return
    last, ended = steps[-1], [step for step in steps if step.state != RUNNING]
    known = [step for step in ended if step.state != UNSURE]
    if last.state in (WAITING, HELD):
        yield NEEDS_YOUR_OK if last.state == WAITING else ON_HOLD
        return
    if last.state == UNSURE:
        yield sentence(STILL_WORKING)
        return
    if last.state != RUNNING:
        if last.kind is SEARCH and last.state == DONE:
            yield READING_RESULTS
            return
        joined_by = " and" if last.state in READ_STATES else ", but"
        yield sentence(f"{what_ended(known)}{joined_by} {STILL_WORKING}")
        return
    if last.kind.usual_seconds is not None and now - last.began >= last.kind.usual_seconds:
        yield TAKES_LONGER
    yield sentence(f"{what_ended(known, last)} and {what_runs(last, ended)}" if known else what_runs(last, ended))
    if last.kind.usual_seconds is None:
        yield STILL_RUNNING


class Voice:
    def __init__(self, tells_progress: bool, others_may_hear: bool = False, say: Callable[[str], None] = lambda line: None):
        self.tells_progress, self.others_may_hear, self.say = tells_progress, others_may_hear, say
        self.trace: turn_trace.TurnTrace | None = None
        self.turns_to_speak = quick_first.TurnsToSpeak()
        self.lock = threading.RLock()
        self.last_sound = clock()
        self.steps: list[Step] = []
        self.said: list[str] = []
        self.said_at = 0.0
        self.draft: drafts.Draft | None = None
        self.is_answering = self.is_over = False
        self.timer = None

    def quiet_seconds(self) -> float | None:
        waits = QUIET_SECONDS if self.tells_progress else CAREFUL_QUIET_SECONDS
        return waits[len(self.said)] if len(self.said) < len(waits) else None

    def begin(self) -> None:
        with self.lock:
            self.trace = turn_trace.current()
            if (opening := quick_first.current()) is not None:
                self.turns_to_speak = opening.turns_to_speak
            self.wait_until_due()

    def wait_until_due(self) -> None:
        quiet = self.quiet_seconds()
        if quiet is not None:
            self.wait(max(0.0, self.last_sound + quiet - clock()))

    def wait(self, seconds: float) -> None:
        self.stop_waiting()
        self.timer = start_timer(seconds, self.speak_if_still_silent)

    def stop_waiting(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def is_stopped(self) -> bool:
        return self.trace is not None and self.trace.is_cancelled()

    def is_writing(self) -> bool:
        is_in_a_step = bool(self.steps) and self.steps[-1].state == RUNNING
        return self.draft is not None and self.draft.is_writing() and not is_in_a_step

    def speak_if_still_silent(self) -> None:
        with self.lock:
            quiet = self.quiet_seconds()
            if self.is_over or self.is_answering or self.is_stopped() or quiet is None:
                return
            if clock() - self.last_sound < quiet:
                self.wait_until_due()
                return
            line = "" if self.is_writing() else self.next_line()
            if not line or not self.turns_to_speak.take(clock()):
                self.wait(RECHECK_SECONDS)
                return
            self.said.append(line)
            self.last_sound = self.said_at = clock()
            if self.draft is not None:
                self.draft.heard_while_waiting.add(line)
            self.say_line(line)
            self.wait_until_due()

    def say_line(self, line: str) -> None:
        self.say(line)

    def next_line(self) -> str:
        steps = [without_own_things(step) for step in self.steps] if self.others_may_hear else self.steps
        lines = list(true_lines(steps, clock())) if self.tells_progress else []
        if clock() - self.last_sound >= STILL_HERE_SECONDS:
            lines.append(STILL_HERE)
        return next((line for line in lines if line not in self.said), "")

    def heard(self, send: Callable[[str], None], text: str) -> None:
        with self.lock:
            self.last_sound = clock()
            self.is_answering = not quick_first.is_speaking()
            send(text)

    def started(self, kind: Kind) -> Step:
        with self.lock:
            step = Step(kind, clock())
            self.steps.append(step)
            if self.is_answering and not self.is_over:
                self.is_answering = False
                self.wait_until_due()
            return step

    def ended(self, step: Step, state: str, page: str = "") -> None:
        with self.lock:
            step.state, step.page = state, page

    def finish(self) -> None:
        with self.lock:
            self.is_over = True
            self.stop_waiting()

    def shown(self) -> dict:
        with self.lock:
            is_dropped = self.is_over or self.is_answering or self.is_stopped()
            if is_dropped or not self.said or clock() - self.said_at > SHOWN_SECONDS:
                return {}
            return {EVENT_KEY: {"id": len(self.said), "text": self.said[-1]}}


_voice: contextvars.ContextVar[Voice | None] = contextvars.ContextVar("busy_voice", default=None)


def requested(request: dict) -> bool:
    value = request.get(REQUEST_FIELD)
    if value is not None and not isinstance(value, bool):
        log.warning("ignored the chat request's %s setting: it must be true or false", REQUEST_FIELD)
    return value is True


@contextlib.contextmanager
def for_turn(voice: Voice | None):
    token = _voice.set(voice)
    try:
        if voice is not None:
            voice.begin()
        yield voice
    finally:
        _voice.reset(token)
        if voice is not None:
            voice.finish()


def current() -> Voice | None:
    return _voice.get()


def hearing(send: Callable[[str], None]) -> Callable[[str], None]:
    voice = current()
    return send if voice is None else lambda text: voice.heard(send, text)


def writes_with(draft: drafts.Draft | None) -> None:
    if (voice := current()) is not None and draft is not None:
        with voice.lock:
            voice.draft = draft
            draft.heard_while_waiting.update(voice.said)


@contextlib.contextmanager
def step(kind: Kind, tool_name: str = ""):
    voice, noted = current(), Step(kind, 0.0, tool=tool_name)
    if voice is None:
        yield noted
        return
    shown, state = voice.started(kind), FAILED
    token = _voice.set(None)
    try:
        yield noted
        state = UNSURE if noted.state == RUNNING else noted.state
    except STOPPED_ON_PURPOSE:
        state = STOPPED
        raise
    finally:
        _voice.reset(token)
        voice.ended(shown, state, noted.page)


def tool(name: str):
    return step(kind_of(name), name)


def waits_for_an_ok(name: str) -> None:
    if (voice := current()) is not None:
        voice.ended(voice.started(kind_of(name)), WAITING)
