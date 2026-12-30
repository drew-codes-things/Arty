import logging
import secrets
import threading
import time
from dataclasses import dataclass, field, replace

import memory_edits
import memory_evidence
import memory_fact_ids
import memory_facts
import memory_versions
import recall_left_out
import turn_limits
from api_support import ApiError

log = logging.getLogger("brain")

KEPT_SECONDS = 10 * 60
TOKEN_BYTES = 18
NOTHING_TO_UNDO = "There's nothing to undo here: it ran out, was undone already, or was changed somewhere else."
CHANGED_SINCE = "That fact changed since, so nothing was undone. Read the list again."
FORGOTTEN_SINCE = "That fact was taken out of Arty's memory somewhere else since, so it was not put back."
NAME_GONE_SINCE = "The name that fact was saved under was taken out of Arty's memory since, so the fact was not put back."


@dataclass(frozen=True)
class Before:
    name: str = field(repr=False)
    fact: str = field(repr=False)
    fact_id: str
    learned: dict | None = field(repr=False)
    evidence: dict | None = field(repr=False)


@dataclass(frozen=True)
class Change:
    before: Before | None
    session: str
    until: float
    last_version: int = 0
    refused: str = ""
    now: str | None = field(default=None, repr=False)
    version_now: str | None = None
    signature_ids: tuple[str, ...] = ()
    token: str = field(default_factory=lambda: secrets.token_urlsafe(TOKEN_BYTES), repr=False)


def start_timer(seconds: float, work) -> threading.Timer:
    timer = threading.Timer(seconds, work)
    timer.daemon = True
    timer.start()
    return timer


class LastChange:
    def __init__(self, clock=time.monotonic, start=start_timer):
        self.clock, self.start = clock, start
        self.lock = threading.Lock()
        self.change: Change | None = None
        self.timer = None

    def note(self, before: Before, session: str, **after) -> str:
        change = Change(before, session, self.clock() + KEPT_SECONDS, memory_versions.latest_id(), **after)
        with self.lock:
            self.end_the_last()
            self.change = change
            self.timer = self.start(KEPT_SECONDS, lambda: self.drop(change))
        return change.token

    def end_the_last(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
        self.change = self.timer = None

    def note_without_undo(self) -> None:
        with self.lock:
            self.end_the_last()

    def drop(self, change: Change) -> None:
        with self.lock:
            if self.change is not None and self.change.token == change.token:
                self.change = None

    def refuse_when_gone(self, pairs: list[tuple[str, str]]) -> None:
        gone = {memory_versions.identity(name, fact) for name, fact in pairs}
        with self.lock:
            before = self.change.before if self.change is not None else None
            if before is not None and memory_versions.identity(before.name, before.fact) in gone:
                self.change = replace(self.change, before=None, now=None, refused=FORGOTTEN_SINCE)

    def find(self, token, session: str) -> Change:
        with self.lock:
            change = self.change
        if (change is None or not isinstance(token, str) or not secrets.compare_digest(token.encode("utf-8", "replace"), change.token.encode())
                or change.session != session or self.clock() >= change.until):
            raise ApiError(404, NOTHING_TO_UNDO)
        return change


last = LastChange()


def hear_what_is_gone(pairs: list[tuple[str, str]]) -> None:
    if not turn_limits.test_mark():
        last.refuse_when_gone(pairs)


memory_facts.gone_listeners.append(hear_what_is_gone)


def before_change(name: str, fact: str, fact_id: str) -> Before:
    learned = memory_facts.learned_details().get(memory_facts.learned_key(name, fact))
    return Before(name, fact, fact_id, learned, memory_evidence.of(memory_evidence.loaded(), name, fact))


def is_as_the_change_left_it(call, change: Change) -> bool:
    before = change.before
    entity = next((entity for entity in memory_edits.entities_of(call) if entity.get("name") == before.name), None)
    if entity is None or memory_edits.is_saved_under(entity, before.fact, besides=change.now):
        return False
    known = memory_fact_ids.stored()
    if change.now is None:
        return all(kept.id != before.fact_id for kept in known.values())
    is_there = change.now in (entity.get("observations") or [])
    return is_there and known.get(memory_fact_ids.mark(before.name, change.now)) == (before.fact_id, change.version_now)


def reason_to_refuse(call, change: Change) -> str:
    if change.refused:
        return change.refused
    before = change.before
    if before.learned is not None and memory_facts.was_forgotten(before.learned["time"]):
        return FORGOTTEN_SINCE
    if memory_versions.was_name_gone_since(before.name, change.last_version):
        return NAME_GONE_SINCE
    return "" if is_as_the_change_left_it(call, change) else CHANGED_SINCE


def restore_what_was_known(before: Before) -> None:
    if before.learned is not None:
        memory_facts.note_learned(before.learned["about"], before.learned["fact"], before.learned["time"],
                                  before.learned.get("source") or memory_facts.CHAT_SOURCE, bool(before.learned.get("made_entity")),
                                  memory_facts.said_mark_in(before.learned))
    if before.evidence is not None:
        memory_evidence.keep(before.name, before.fact, before.evidence)


def put_back(call, change: Change) -> None:
    before = change.before
    memory_edits.change_whole(call, before.name, [] if change.now is None else [change.now], [before.fact])
    if change.now is not None:
        memory_fact_ids.moved(before.name, change.now, before.fact)
        memory_facts.drop_forgotten([(before.name, change.now)], corrected=True)
    else:
        memory_fact_ids.given_back(before.name, before.fact, before.fact_id)
        memory_versions.remember_again(before.name, before.fact)
    if change.signature_ids:
        recall_left_out.correct_instead(list(change.signature_ids), cut_recent=False)
    restore_what_was_known(before)
    memory_facts.keep_version(memory_versions.APP_SOURCE, call)
    log.info("memory: undid the last change from the memory panel")


def undo(call, token, session: str) -> None:
    with memory_facts.edits_lock:
        change = last.find(token, session)
        memory_edits.finish_half_made(call)
        if reason := reason_to_refuse(call, change):
            last.drop(change)
            raise ApiError(409, reason)
        put_back(call, change)
        last.drop(change)
