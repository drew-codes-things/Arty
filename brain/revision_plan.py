import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import calendar_feed
import follow_ups
import tryout_places
from reply_rules import REMIND_REQUEST

log = logging.getLogger("brain")

SPACING_DAYS = (14, 7, 3, 1)
STUDY_HOUR = 18
SESSION_MINUTES = 45
STUDY_WORDS = re.compile(r"\b(?:study|studies|studying|revision|revise|revising|exam prep)\b", re.IGNORECASE)
LIST_NUMBER = re.compile(r"^\W*\d+[.)]?\s*")
SESSION_WORDS = r"\b(?:study|revision)\s+(?:sessions?|slots?|time|blocks?|plan)\b"
TURNS_DOWN_SESSIONS = re.compile(r"\b(?:don['\u2019]?t|do not|never|no need to|without)\b[^.?!\n]{0,40}?" + SESSION_WORDS,
                                 re.IGNORECASE)
TALKS_ABOUT_SESSIONS = re.compile(SESSION_WORDS, re.IGNORECASE)
YES_OPENING = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay)\b", re.IGNORECASE)
SOONEST_SESSION = timedelta(hours=1)
EXAM_KINDS = frozenset({"exam", "exams", "mock", "mocks", "finals", "viva", "vivas"})
EXAM_TITLE = re.compile(r"\b(?:exams?|mocks?|finals|vivas?)\b", re.IGNORECASE)
NOT_A_SUBJECT = re.compile(r"\b(?:exams?|mocks?|finals|vivas?|my|the|an?|your)\b", re.IGNORECASE)
NOT_STUDIED_FOR = re.compile(r"\b(?:eye|sight|hearing|medical|dental|driving|results?|after|pick(?:ing)? up|drop(?:ping)? off)\b",
                             re.IGNORECASE)
SOMEONE_ELSES = re.compile(r"\b(?:his|her|their)\b|\b(?!(?:my|your)\b)[A-Za-z]+['’]s\b", re.IGNORECASE)
STUDY_TITLE = re.compile(r"^\W*(?:study|studying|revision|revise|revising)\b", re.IGNORECASE)
FALLBACK_SUBJECT = "revision"
NO_REPLY = re.compile(r"^\W*sorry, the model failed", re.IGNORECASE)
OFFERS_FILE = Path(os.environ.get("REVISION_OFFERS_STATE", "/srv/ai/brain/state/revision-offers.json"))
OFFERS_KEPT = 50
PENDING = "pending"
OFFERED = "offered"
_lock = threading.Lock()
ASK_FIRST = ("Not added: ask first whether they want these study sessions, and add them once they say yes in "
             "their next message.")
PLAN_NOTE = ("(Revision plan to offer: {exam} is on {day}. Ask first whether they'd like study sessions in their calendar "
             "on {sessions}, {minutes} minutes each from {hour}:00. Add nothing until they say yes; then add each with "
             "calendar_add, title \"Study: {subject}\", notes \"Say quiz me on {subject}\", so each session is a "
             "flashcard quiz and the cards come back spaced out.)")
PLAN_MARKER = PLAN_NOTE.split(":", 1)[0]


@dataclass(frozen=True)
class Plan:
    exam: str
    subject: str
    exam_at: datetime
    sessions: tuple[datetime, ...]

    @property
    def key(self) -> str:
        return f"{self.subject}|{self.exam_at.date().isoformat()}"


def study_sessions(exam_at: datetime, now: datetime) -> list[datetime]:
    exam_day = exam_at.replace(hour=STUDY_HOUR, minute=0, second=0, microsecond=0)
    sessions = [exam_day - timedelta(days=days) for days in SPACING_DAYS]
    return [session for session in sessions if session >= now + SOONEST_SESSION and session < exam_at]


def subject_of(title: str) -> str:
    subject = " ".join(NOT_A_SUBJECT.sub(" ", title or "").split()).lower()
    return subject or FALLBACK_SUBJECT


def plan_for(exam: str, exam_at: datetime, now: datetime) -> Plan | None:
    sessions = study_sessions(exam_at, now)
    return Plan(exam, subject_of(exam), exam_at, tuple(sessions)) if sessions else None


def plan_note(plan: Plan) -> str:
    return PLAN_NOTE.format(exam=plan.exam, day=f"{plan.exam_at:%a %d %b}",
                            sessions=", ".join(f"{day:%a %d %b}" for day in plan.sessions), minutes=SESSION_MINUTES,
                            hour=STUDY_HOUR, subject=plan.subject)


def offers_file() -> Path:
    return tryout_places.place(OFFERS_FILE)


def _offers() -> list[dict]:
    try:
        saved = json.loads(offers_file().read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        log.warning("couldn't read which revision plans were offered: %s", error)
        return []
    return [item for item in saved if isinstance(item, dict)] if isinstance(saved, list) else []


def _save(offers: list[dict]):
    offers_file().parent.mkdir(parents=True, exist_ok=True)
    temporary = offers_file().with_suffix(".tmp")
    temporary.write_text(json.dumps(offers[-OFFERS_KEPT:]))
    temporary.replace(offers_file())


def is_the_same_exam(item: dict, plan: Plan) -> bool:
    if item.get("key") == plan.key:
        return True
    same_day = str(item.get("key") or "").endswith(f"|{plan.exam_at.date().isoformat()}")
    return same_day and plan.subject == FALLBACK_SUBJECT


def was_offered(plan: Plan) -> bool:
    return any(is_the_same_exam(item, plan) for item in _offers())


def offer_record(plan: Plan, status: str, now: datetime) -> dict:
    return {"key": plan.key, "exam": plan.exam, "status": status, "time": now.timestamp()}


def save_offers(offers: list[dict]):
    try:
        _save(offers)
    except OSError as error:
        log.warning("couldn't note the revision plan offer: %s", error)


def note_pending(plan: Plan, now: datetime):
    with _lock:
        offers = _offers()
        if not any(is_the_same_exam(item, plan) for item in offers):
            save_offers([*offers, offer_record(plan, PENDING, now)])


def is_studied_for(exam: str) -> bool:
    return not NOT_STUDIED_FOR.search(exam)


def plan_in_message(text: str, now: datetime) -> Plan | None:
    if REMIND_REQUEST.search(text):
        return None
    for event in follow_ups.events_in(text, now):
        if event.is_mine and event.kind in EXAM_KINDS and is_studied_for(event.about):
            return plan_for(event.about, event.at, now)
    return None


def plan_to_offer(text: str, now: datetime) -> Plan | None:
    plan = plan_in_message(text or "", now)
    return plan if plan and not was_offered(plan) else None


def note_for_message(text: str, now: datetime | None = None) -> str:
    if turns_down_sessions(text):
        return ""
    plan = plan_to_offer(text, now or datetime.now())
    return plan_note(plan) if plan else ""


def declines_an_offer(text: str, reply_before: str = "", now: datetime | None = None) -> bool:
    if not turns_down_sessions(text):
        return False
    return bool(TALKS_ABOUT_SESSIONS.search(reply_before or "")) or plan_to_offer(text, now or datetime.now()) is not None


def after_reply(text: str, now: datetime | None = None, reply: str = ""):
    now = now or datetime.now()
    was_sent = bool((reply or "").strip()) and not NO_REPLY.search(reply)
    with _lock:
        offers = [item for item in _offers() if item.get("status") != PENDING or was_sent]
        for item in offers:
            item["status"] = OFFERED
        plan = plan_in_message(text or "", now) if was_sent else None
        if plan and not any(is_the_same_exam(item, plan) for item in offers):
            offers.append(offer_record(plan, OFFERED, now))
        save_offers(offers)


def is_a_study_session(title) -> bool:
    plain = LIST_NUMBER.sub("", str(title or "").replace("_", " "))
    return bool(STUDY_WORDS.search(plain))


def turns_down_sessions(request: str) -> bool:
    words = request or ""
    return not YES_OPENING.match(words) and bool(TURNS_DOWN_SESSIONS.search(words))


def offered_in(texts: list[str]) -> bool:
    return any(PLAN_MARKER in text for text in texts)


def is_my_exam_title(title: str) -> bool:
    return (bool(EXAM_TITLE.search(title)) and not STUDY_TITLE.search(title)
            and is_studied_for(title) and not SOMEONE_ELSES.search(title))


def note_after_adding(title, when, added: str, now: datetime | None = None, background: bool = False) -> str:
    title = str(title or "")
    if background or not str(added).startswith("Added") or not is_my_exam_title(title):
        return ""
    now = now or datetime.now()
    try:
        exam_at, _, repeats = calendar_feed.parse_when(str(when or ""), now)
    except ValueError:
        return ""
    plan = None if repeats else plan_for(title, exam_at, now)
    if not plan or was_offered(plan):
        return ""
    note_pending(plan, now)
    return plan_note(plan)
