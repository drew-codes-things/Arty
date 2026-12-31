import dataclasses
import http.client
import json
import logging
import queue
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol

import arty_code
import arty_code_checks
import arty_code_keeper
import arty_code_server
import arty_code_verdict
import secret_scrub

log = logging.getLogger("brain.arty_code_worker")

CHUNK_BYTES = 64 * 1024
CHUNKS_WAITING = 16
LOOK_SECONDS = 0.5
STOP_SECONDS = 3
END_OF_OUTPUT = b""
EVENT_START = b"data: "
SAID_CHARS = 8000
MOST_KEPT_CHARS = 1_000_000
STEP_CHARS = 1000
MOST_STEP_CHARS = 100_000
MOST_QUESTIONS = 40

DONE, NOT_ALL_DONE, FAILED, STOPPED = "done", "not_all_done", "failed", "stopped"

NOT_STARTED = "ArtyCode didn't start."
REFUSED = "ArtyCode turned the job down (it answered {status})."
DIED = "ArtyCode stopped before it was finished."
HUNG = "ArtyCode went quiet, so I stopped it."
TOO_LONG = "ArtyCode took too long, so I stopped it."
FLOODED = "ArtyCode sent far too much output, so I stopped it."
UNREADABLE = "ArtyCode ended without a report I could read."
SAID_IT_FAILED = "ArtyCode says it didn't work."
ELSEWHERE = "ArtyCode would have worked in another folder than the one you said yes to, so I gave it nothing."
TOO_MANY_QUESTIONS = "ArtyCode kept asking, so I ended the job."
IN_A_COPY = ("ArtyCode is set to work in a copy of the project, so its changes would never reach your folder and I gave it nothing. To let it work "
             "in the folder itself, put \"sandboxReview\": false in the settings.json of ArtyCode's own account.")
COPY_NOTE = "copy of {folder} at "
TOO_OLD = ("This ArtyCode is too old for jobs from me, which need version 1.6.0 or newer. Install a newer one (its own `arty-cli update` says how), then "
           "ask again.")
NOT_THERE = "The ArtyCode program in Arty's settings isn't there or can't be started. Install it, or put the right command in the settings, then ask again."
START_TROUBLES = {"unrecognized arguments": TOO_OLD, arty_code_keeper.CAN_NOT_START: NOT_THERE}
CHECKS_FAILED = "ArtyCode says it is finished, but its own checks had not all passed at the end."
OWN_WORDS = "ArtyCode says: \"{line}\"."
OWN_WORDS_CHARS = 300
NOT_DONE = "Not done:"
STEPS_OPEN = "ArtyCode says that {open} of the {total} steps of its plan are still open."
STEPS = {
    "read_file": ("reading", "path"), "write_file": ("writing", "path"), "edit_file": ("changing", "path"), "multi_edit": ("changing", "path"),
    "list_files": ("looking through the files", "path"), "search": ("searching the project for", "pattern"), "run_command": ("running", "command"),
    "command_output": ("waiting for a command it started", ""), "stop_command": ("stopping a command it started", ""),
    "todo_write": ("updating its list of steps", ""), "explore": ("looking through the project", ""),
    "web_search": ("searching the web for", "query"), "web_fetch": ("reading the page", "url"),
}
NOT_ANSWERED = "ArtyCode's question got no answer within one hour, so I ended the job and the next one can start. Ask again if you still want it."
OWNER_ADDS = "About \"{question}\", which I answered with {word}: {note}"


@dataclass(frozen=True)
class Limits:
    quiet_seconds: float = 35 * 60
    total_seconds: float = 2 * 60 * 60
    answer_seconds: float = 60 * 60
    line_bytes: int = 5 * 1024 * 1024
    output_bytes: int = 128 * 1024 * 1024


@dataclass(frozen=True)
class Outcome:
    state: str
    why: str = ""
    said: str = ""
    is_over: bool = True
    left: str = ""
    checks: tuple[tuple[str, str], ...] | None = None


@dataclass(frozen=True)
class Question:
    request_id: str
    words: str


@dataclass(frozen=True)
class Answer:
    is_allowed: bool
    note: str = ""


class Owner(Protocol):
    def note(self, step: str) -> None: ...

    def is_stopped(self) -> bool: ...

    def ask(self, question: str) -> None: ...

    def answer(self) -> Answer | None: ...

    def take_back(self) -> None: ...

    def note_session(self, session: dict | None) -> None: ...


class Events:
    def __init__(self, session: arty_code_server.Session):
        self.chunks: queue.Queue = queue.Queue(CHUNKS_WAITING)
        self.is_closed = threading.Event()
        self.connection, self.send = session.api.request("GET", f"{session.path}/events")
        self.connection.connect()
        self.line = self.connection.sock
        self.line.settimeout(None)
        self.reader = threading.Thread(target=self.read_all, name="arty-code-events", daemon=True)
        self.reader.start()

    def output(self):
        self.send()
        response = self.connection.getresponse()
        while response.status == http.client.OK and (chunk := response.read1(CHUNK_BYTES)):
            yield chunk

    def give(self, chunk: bytes) -> None:
        while not self.is_closed.is_set():
            try:
                return self.chunks.put(chunk, timeout=LOOK_SECONDS)
            except queue.Full:
                continue

    def read_all(self) -> None:
        try:
            for chunk in self.output():
                self.give(chunk)
                if self.is_closed.is_set():
                    break
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as error:
            log.info("ArtyCode's events ended early: %s", secret_scrub.error_text(error))
        finally:
            self.give(END_OF_OUTPUT)

    def next_chunk(self) -> bytes | None:
        try:
            return self.chunks.get(timeout=LOOK_SECONDS)
        except queue.Empty:
            return None

    def close(self) -> None:
        self.is_closed.set()
        try:
            self.line.shutdown(socket.SHUT_RDWR)
        except OSError:
            log.debug("ArtyCode had closed its line already")
        self.reader.join(STOP_SECONDS)
        self.connection.close()


def text_of(event: dict, name: str) -> str:
    return event[name] if isinstance(event.get(name), str) else ""


def step_of(event: dict) -> str:
    given = event.get("input")
    if (known := STEPS.get(text_of(event, "name"))) and isinstance(given, dict):
        words, target = known
        return f"{words} {arty_code_checks.whole_words(text_of(given, target), MOST_STEP_CHARS)}".strip()
    shown = given if isinstance(given, str) else json.dumps(given, ensure_ascii=False) if given else ""
    return " ".join(filter(None, (text_of(event, "name"), arty_code_checks.whole_words(shown, MOST_STEP_CHARS))))


def checks_in(event: dict) -> tuple[tuple[str, str], ...] | None:
    listed = event.get("checks")
    if not isinstance(listed, list):
        return None
    return tuple((text_of(check, "command"), text_of(check, "state")) for check in listed if isinstance(check, dict))


def steps_open(event: dict) -> str:
    plan = event.get("plan")
    done, total = (plan.get(name) for name in ("steps_done", "steps_total")) if isinstance(plan, dict) else (0, 0)
    is_open = isinstance(done, int) and isinstance(total, int) and done < total
    return STEPS_OPEN.format(open=total - done, total=total) if is_open else ""


def own_ending(event: dict, said: str, folder: str) -> Outcome:
    line = arty_code_verdict.line_in_doubt(said)
    doubt = OWN_WORDS.format(line=arty_code_checks.command_shown(line, folder, OWN_WORDS_CHARS)) if line else ""
    is_not_done, open_steps = said.startswith(NOT_DONE), steps_open(event)
    has_failed_checks = event.get("checks_green") is False or is_not_done
    why = " ".join(filter(None, (doubt, CHECKS_FAILED if has_failed_checks else "", open_steps)))
    return Outcome(NOT_ALL_DONE if doubt or is_not_done or open_steps else DONE, why, arty_code_verdict.shortened(said), checks=checks_in(event))


class Listener:
    def __init__(self, owner: Owner, folder_wanted: str):
        self.owner, self.folder_wanted = owner, folder_wanted
        self.copy_note = COPY_NOTE.format(folder=folder_wanted)
        self.folder = ""
        self.said = self.trouble = self.last_note = ""
        self.is_in_a_copy = False
        self.requests_left = 1
        self.questions: deque[Question] = deque()
        self.questions_heard = 0
        self.ending: Outcome | None = None

    def hear(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            self.folder = text_of(event, "cwd")
        elif kind == "text":
            self.said = (self.said + text_of(event, "text"))[:MOST_KEPT_CHARS + 1]
        elif kind == "tool_use":
            self.said = ""
            self.owner.note(step_of(event))
        elif kind == "permission":
            self.be_asked(event)
        elif kind == "permission_answered":
            self.questions = deque(question for question in self.questions if question.request_id != event.get("request_id"))
        elif kind == "error":
            self.trouble = text_of(event, "text")
        elif kind == "note":
            self.last_note = text_of(event, "text")
            self.is_in_a_copy = self.is_in_a_copy or not self.folder and self.copy_note in self.last_note
        elif kind == "result":
            self.end_with(event)
        elif kind == "ended":
            self.ending = self.cut_off()

    def be_asked(self, event: dict) -> None:
        self.questions_heard += 1
        words = "\n".join(filter(None, (text_of(event, "question"), text_of(event, "details"))))
        self.questions.append(Question(text_of(event, "request_id"), words))
        if self.questions_heard > MOST_QUESTIONS:
            self.ending = Outcome(FAILED, TOO_MANY_QUESTIONS, self.said)

    def end_with(self, event: dict) -> None:
        self.requests_left -= 1
        said = text_of(event, "result").strip()
        if event.get("is_error") is not False:
            self.ending = Outcome(FAILED, SAID_IT_FAILED, said or self.trouble or self.last_note)
        elif self.requests_left < 1:
            self.ending = own_ending(event, said, self.folder_wanted) if said else Outcome(FAILED, UNREADABLE)

    def cut_off(self) -> Outcome:
        return Outcome(FAILED, DIED, self.last_words())

    def last_words(self) -> str:
        return arty_code_checks.hidden(arty_code_checks.last_whole_words(arty_code_checks.whole_words(self.said, MOST_KEPT_CHARS)))[-SAID_CHARS:].strip() or self.trouble or self.last_note


class Run:
    def __init__(self, session: arty_code_server.Session, events: Events, owner: Owner, limits: Limits, folder: str):
        self.session, self.events, self.owner, self.limits, self.folder = session, events, owner, limits, folder
        self.listener = Listener(owner, folder)
        self.began = self.heard = time.monotonic()
        self.asked_at = 0.0
        self.waits_on: Question | None = None
        self.waiting, self.taken = b"", 0

    def take(self, chunk: bytes) -> None:
        self.taken += len(chunk)
        *lines, self.waiting = (self.waiting + chunk).split(b"\n")
        if self.taken > self.limits.output_bytes or len(self.waiting) > self.limits.line_bytes:
            self.listener.ending = Outcome(FAILED, FLOODED, self.listener.said)
        for line in lines:
            event = arty_code_server.object_in(line[len(EVENT_START):]) if line.startswith(EVENT_START) else None
            if event is not None and self.listener.ending is None:
                self.heard = time.monotonic()
                self.listener.hear(event)

    def overdue(self) -> str:
        now = time.monotonic()
        if self.waits_on is not None:
            return NOT_ANSWERED if now - self.asked_at > self.limits.answer_seconds else ""
        if now - self.began > self.limits.total_seconds:
            return TOO_LONG
        return HUNG if now - self.heard > self.limits.quiet_seconds else ""

    def stop_waiting(self) -> None:
        now = time.monotonic()
        self.began += now - self.asked_at
        self.heard, self.waits_on = now, None

    def settle_questions(self) -> None:
        questions = self.listener.questions
        if self.waits_on is not None and self.waits_on not in questions:
            self.owner.take_back()
            self.stop_waiting()
        if self.waits_on is None and questions:
            self.waits_on, self.asked_at = questions[0], time.monotonic()
            self.owner.ask(self.waits_on.words)
        elif self.waits_on is not None and (answer := self.owner.answer()) is not None:
            self.pass_on(questions.popleft(), answer)
            self.stop_waiting()

    def pass_on(self, question: Question, answer: Answer) -> None:
        try:
            self.session.answer(question.request_id, answer.is_allowed)
        except arty_code_server.TurnedDown as refused:
            if refused.status != http.client.NOT_FOUND:
                raise
            log.info("ArtyCode had closed its question already")
        if answer.note:
            self.listener.requests_left += 1
            word = "yes" if answer.is_allowed else "no"
            self.session.hand_over(OWNER_ADDS.format(question=question.words[:STEP_CHARS], word=word, note=answer.note))

    def outcome(self, job: str) -> Outcome:
        is_handed_over = False
        while self.listener.ending is None:
            chunk = self.events.next_chunk()
            if self.owner.is_stopped():
                return Outcome(STOPPED)
            if chunk == END_OF_OUTPUT:
                return self.listener.cut_off()
            self.take(chunk or b"")
            if self.listener.ending is not None:
                break
            if self.listener.folder and not is_handed_over:
                if self.listener.folder != self.folder:
                    return Outcome(FAILED, IN_A_COPY if self.listener.is_in_a_copy else ELSEWHERE)
                self.session.hand_over(job)
                is_handed_over = True
            self.settle_questions()
            if why := self.overdue():
                return Outcome(FAILED, why, self.listener.last_words())
        return self.listener.ending


def followed(api: arty_code_server.Api, folder: str, job: str, owner: Owner, limits: Limits, is_elsewhere: bool) -> Outcome:
    session = arty_code_server.Session.begun(api)
    try:
        if is_elsewhere:
            owner.note_session({"address": api.address, "id": session.id})
        events = Events(session)
        try:
            outcome = Run(session, events, owner, limits, folder).outcome(job)
        finally:
            events.close()
    except arty_code_server.TurnedDown as refused:
        outcome = Outcome(FAILED, REFUSED.format(status=refused.status), refused.said)
    except (OSError, http.client.HTTPException) as error:
        log.info("ArtyCode's line dropped: %s", secret_scrub.error_text(error))
        outcome = Outcome(FAILED, DIED)
    finally:
        is_over = session.end(arty_code_server.END_SECONDS if is_elsewhere else arty_code_server.OWN_END_SECONDS)
        if is_over and is_elsewhere:
            owner.note_session(None)
        owner.take_back()
    return dataclasses.replace(outcome, is_over=is_over or not is_elsewhere)


def not_started(said: str) -> Outcome:
    known = next((words for sign, words in START_TROUBLES.items() if sign in said), "")
    return Outcome(FAILED, f"{NOT_STARTED} {known}") if known else Outcome(FAILED, NOT_STARTED, said)


def attempt(server: arty_code_server.StartedServer | arty_code_server.OtherServer, folder: str, job: str, owner: Owner, limits: Limits) -> Outcome:
    try:
        api = server.api(owner.is_stopped)
        return followed(api, folder, job, owner, limits, server.is_elsewhere) if api is not None else Outcome(STOPPED)
    except arty_code_server.Stopped:
        return Outcome(STOPPED)
    except arty_code_server.NotStarted as problem:
        return not_started(str(problem))
    except arty_code_server.TurnedDown as refused:
        return Outcome(FAILED, REFUSED.format(status=refused.status), refused.said)
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.warning("ArtyCode didn't start: %s", secret_scrub.error_text(error))
        may_have_begun_there = server.is_elsewhere and isinstance(error, TimeoutError)
        return Outcome(FAILED, NOT_STARTED, is_over=not may_have_begun_there)


def run(place: arty_code.Place, folder: str, job: str, owner: Owner, limits: Limits = Limits()) -> Outcome:
    try:
        server = arty_code_server.opened(place, folder)
    except (OSError, ValueError) as error:
        log.warning("ArtyCode didn't start: %s", secret_scrub.error_text(error))
        return Outcome(FAILED, NOT_STARTED)
    try:
        outcome = attempt(server, folder, job, owner, limits)
    finally:
        left = server.close()
    return dataclasses.replace(outcome, left=left)
