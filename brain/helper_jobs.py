import contextlib
import contextvars
import logging
import re
import sqlite3
import textwrap
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import guest_pairing
import inbox_tidy
import person_memory
import plain_requests
import private_saves
import secret_scrub
import store
import turn_limits

log = logging.getLogger("brain.helper_jobs")

PATH = "/v1/artybox/jobs"
RUNNING, QUESTION, APPROVAL, DONE, FAILED = "running", "question", "approval", "done", "failed"
WAITS_FOR_THE_PERSON = frozenset({QUESTION, APPROVAL})
APPROVAL_KIND = "approval"
MOST_JOBS = 50
KEEP_FINISHED_SECONDS = 45
CHAT_SHOWN_AFTER_SECONDS = 10
BACKGROUND_TITLE = "Background task"
CHAT_TITLE = "Answering a chat"
SCHEDULED_TITLE = "Scheduled job"
SOURCE_TITLES = {inbox_tidy.SOURCE: "Tidy the inbox", "self-heal": "Fix a server problem", "schedule": SCHEDULED_TITLE,
                 store.VOICE_NOTE: "Record a voice note", store.PC_JOB: "Working on your PC", "plugins": "Install a plugin",
                 store.ARTY_CODE: "Coding with ArtyCode", guest_pairing.SOURCE: "Pair a guest"}
SHOWN_TITLE_CHARS = 40
CUT_MARK = "\u2026"
MOST_WORDING_CHARS = 120
MOST_REQUEST_CHARS = 300
MOST_WORD_CHARS = 30
CONTEXT_CHARS = 2000
PLAIN_PUNCTUATION = frozenset(" ,.'\u2019?!&()-")
COMBINING_MARK = "M"
SECRET_WORDS = r"\b(?:pass(?:word|code|phrase|wd)s?|pwd|pins?|tokens?|secrets?|keys?|credentials?|log-?ins?)\b"
FILE_OR_HOST_NAME = r"\w\.\w"
CODE_WITH_ITS_VALUE = r"\bcodes?\b.{0,12}\d"
STREET_ADDRESS = r"\b\d+\w? (?:[^\W\d_]+ ){1,3}(?:street|st|road|rd|avenue|ave|lane|close|drive|way|court|place|terrace|crescent)\b"
UNSEEN_LETTERS = "[\u115f\u1160\u3164\uffa0]"
LONG_NUMBER = r"\d(?:[ .,()-]{0,2}\d){4,}"
LETTERS_AND_DIGITS = r"\b(?=\w*\d)(?=\w*[^\W\d_])\w{6,}\b"
NOT_FOR_A_SCREEN = re.compile("|".join((SECRET_WORDS, CODE_WITH_ITS_VALUE, STREET_ADDRESS, UNSEEN_LETTERS, FILE_OR_HOST_NAME, LONG_NUMBER,
                                        LETTERS_AND_DIGITS)), re.IGNORECASE)
WORD = re.compile(r"\w+")
SMALL_WORDS = frozenset(("a", "an", "the", "of", "on", "in", "for", "to", "and", "my", "your", "with", "about", "at", "by", "from"))
_request: contextvars.ContextVar = contextvars.ContextVar("helper_jobs_request", default="")


def is_plain_text(text: str) -> bool:
    return all(character.isalnum() or character in PLAIN_PUNCTUATION or unicodedata.category(character).startswith(COMBINING_MARK)
               for character in text)


def holds_a_secret(text: str) -> bool:
    return secret_scrub.scrubbed_for_sharing(text) != text


def own_wording(text: str, context: str = "") -> str:
    wording = text.strip()
    if not wording or len(wording) > MOST_WORDING_CHARS or not is_plain_text(wording):
        return ""
    if holds_a_secret(wording) or holds_a_secret(context[:CONTEXT_CHARS]) or NOT_FOR_A_SCREEN.search(wording):
        return ""
    if plain_requests.own_words(wording) != wording or any(len(word) > MOST_WORD_CHARS for word in wording.split()):
        return ""
    return wording


def own_title(title, instructions: str) -> str:
    return own_wording(str(title or "").strip() or instructions, instructions)


def own_request(typed: str) -> str:
    said = plain_requests.tidied(typed).strip()
    return "" if "\n" in said or len(said) > MOST_REQUEST_CHARS else plain_requests.own_words(said)


@contextlib.contextmanager
def asked_with(request: str):
    token = _request.set(request)
    try:
        yield
    finally:
        _request.reset(token)


def words_in(text: str) -> set[str]:
    return set(WORD.findall(text.casefold()))


def title_from_the_request(title, instructions: str) -> str:
    asked, wording = words_in(_request.get()), own_title(title, instructions)
    return wording if asked and words_in(wording) - SMALL_WORDS <= asked else ""


def shown_title(wording: str, fallback: str) -> str:
    return textwrap.shorten(own_wording(wording), SHOWN_TITLE_CHARS, placeholder=CUT_MARK) or fallback


@dataclass(frozen=True)
class ListedJob:
    id: str
    title: str
    state: str
    started: float

    @property
    def order(self) -> tuple[bool, float]:
        return self.state not in WAITS_FOR_THE_PERSON, -self.started

    def public(self) -> dict:
        return {"id": self.id, "title": self.title, "state": self.state}


def never_called_off() -> bool:
    return False


@dataclass(eq=False)
class LiveJob:
    title: str
    started: float
    shown_after: float = 0.0
    is_called_off: Callable[[], bool] = never_called_off
    outcome: str = FAILED
    finished: float | None = None
    id: str = field(default_factory=lambda: f"live-{uuid.uuid4().hex}")
    started_wall: float = field(default_factory=time.time)

    def listed(self) -> ListedJob:
        return ListedJob(self.id, self.title, RUNNING if self.finished is None else self.outcome, self.started_wall)


class LiveJobs:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.jobs: list[LiveJob] = []

    @contextlib.contextmanager
    def listed(self, title: str, is_called_off=never_called_off, shown_after: float = 0.0, is_shown: bool = True):
        job = LiveJob(title, self.clock(), shown_after, is_called_off)
        if is_shown and not turn_limits.test_mark():
            with self.lock:
                self.jobs.append(job)
        try:
            yield job
        finally:
            self.finish(job)

    def finish(self, job: LiveJob) -> None:
        now = self.clock()
        is_kept = now - job.started >= job.shown_after and not job.is_called_off()
        with self.lock:
            job.finished = now
            if not is_kept and job in self.jobs:
                self.jobs.remove(job)

    def entries(self) -> list[ListedJob]:
        now = self.clock()
        with self.lock:
            self.jobs = [job for job in self.jobs if job.finished is None or now - job.finished <= KEEP_FINISHED_SECONDS]
            seen = [(job, job.listed()) for job in self.jobs if now - job.started >= job.shown_after]
        return [listed for job, listed in seen if listed.state != RUNNING or not job.is_called_off()]


live = LiveJobs()


def is_schedule_called_off(schedule: dict) -> bool:
    try:
        current = store.get_schedule(schedule["id"])
    except sqlite3.Error:
        log.exception("couldn't read whether schedule %s was called off", schedule["id"])
        return False
    return current is None or bool(schedule.get("cron") and not current["enabled"])


def running_schedule(title: str, schedule: dict):
    return live.listed(title, lambda: is_schedule_called_off(schedule))


def running_chat(messages: list, is_private: bool, was_stopped):
    is_shown = not is_private and not person_memory.is_shared_place(messages)
    return live.listed(CHAT_TITLE, was_stopped, CHAT_SHOWN_AFTER_SECONDS, is_shown)


def task_state(row: dict) -> str:
    if row["status"] != "waiting":
        return row["status"]
    return APPROVAL if row["waits_for"] == APPROVAL_KIND else QUESTION


def listed_task(row: dict) -> ListedJob:
    title = shown_title(row["shown_title"], SOURCE_TITLES.get(row["source"], BACKGROUND_TITLE))
    made_ms = round(row["created"] * 1000)
    return ListedJob(f"task-{row['id']}-{made_ms}", title, task_state(row), row["created"])


def feed() -> dict:
    tasks = store.helper_tasks(private_saves.TASK_SOURCE, time.time() - KEEP_FINISHED_SECONDS, MOST_JOBS)
    found = sorted([*map(listed_task, tasks), *live.entries()], key=lambda job: job.order)
    return {"jobs": [job.public() for job in found[:MOST_JOBS]]}
