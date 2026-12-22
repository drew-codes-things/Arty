import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import memory_evidence
import memory_versions
import tryout_places
import turn_limits
from memory_versions import identity

log = logging.getLogger("brain")

DOUBTS_FILE_SETTING = "MEMORY_DOUBTS_FILE"
LIVE_DOUBTS_FILE = "/srv/ai/brain/state/memory-doubts.json"
WORD = re.compile(r"[\w']+")
MOST_VALUE_WORDS = 3
FEWEST_FRAME_WORDS = 2
MOST_WAITING = 5
MOST_OUTSIDE_WAITING = 2
OWNERS_OWN_SOURCES = memory_evidence.OWNER_SOURCES | {memory_evidence.INFERRED}
MOST_ASKS = 3
ASK_AGAIN_SECONDS = 6 * 3600
ID_CHARS = 16
NEGATING_WORDS = frozenset({"no", "not", "never", "nor", "none", "anymore", "longer", "stopped", "quit", "former", "ex",
                            "used", "dont", "don't", "doesn't", "doesnt", "isn't", "isnt", "wasn't", "wasnt"})
_lock = threading.Lock()


@dataclass(frozen=True)
class Clash:
    old: str
    new: str
    old_value: str
    new_value: str


def doubts_file() -> Path:
    return tryout_places.place(Path(os.environ.get(DOUBTS_FILE_SETTING) or LIVE_DOUBTS_FILE))


def words_of(fact: str) -> list[str]:
    return WORD.findall(str(fact or ""))


def common_start(first: list[str], second: list[str]) -> int:
    length = 0
    while length < min(len(first), len(second)) and first[length] == second[length]:
        length += 1
    return length


def common_end(first: list[str], second: list[str], start: int) -> int:
    length = 0
    while (length < min(len(first), len(second)) - start
           and first[len(first) - 1 - length] == second[len(second) - 1 - length]):
        length += 1
    return length


def clash_between(old: str, new: str) -> Clash | None:
    old_words, new_words = words_of(old), words_of(new)
    old_folded, new_folded = [word.casefold() for word in old_words], [word.casefold() for word in new_words]
    if not old_folded or not new_folded or old_folded == new_folded:
        return None
    start = common_start(old_folded, new_folded)
    end = common_end(old_folded, new_folded, start)
    old_part, new_part = old_words[start:len(old_words) - end], new_words[start:len(new_words) - end]
    if not old_part or not new_part or max(len(old_part), len(new_part)) > MOST_VALUE_WORDS:
        return None
    if start + end < FEWEST_FRAME_WORDS:
        return None
    if NEGATING_WORDS & {word.casefold() for word in old_part + new_part}:
        return None
    return Clash(old, new, " ".join(old_part), " ".join(new_part))


def first_clash(facts: list[str], new: str) -> Clash | None:
    return next((found for fact in facts if isinstance(fact, str) and (found := clash_between(fact, new)) is not None), None)


def doubt_id(entity: str, old: str, new: str) -> str:
    joined = "\n".join([*identity(entity, old), memory_versions.wording(new)])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:ID_CHARS]


def is_doubt(doubt) -> bool:
    return (isinstance(doubt, dict) and all(isinstance(doubt.get(field), str) and doubt[field]
                                            for field in ("id", "entity", "old", "new", "old_value", "new_value"))
            and memory_evidence.is_record(doubt.get("evidence")))


def stored() -> list[dict]:
    path = doubts_file()
    if not path.exists():
        return []
    try:
        doubts = json.loads(path.read_text(encoding="utf-8")).get("doubts")
    except (ValueError, AttributeError):
        log.error("memory: the waiting memory questions in %s can't be read; starting them again", path)
        return []
    return [doubt for doubt in doubts if is_doubt(doubt)] if isinstance(doubts, list) else []


def write(doubts: list[dict]) -> None:
    memory_versions.write_privately(doubts_file(), json.dumps({"doubts": doubts}, ensure_ascii=False))


def waiting() -> list[dict]:
    try:
        with _lock:
            return stored()
    except OSError as error:
        log.warning("memory: couldn't read the waiting memory questions: %s", error)
        return []


def changed(edit):
    try:
        with _lock:
            doubts = stored()
            outcome = edit(doubts)
            write(doubts)
            return outcome
    except OSError as error:
        log.warning("memory: couldn't keep a memory question: %s", error)
        return None


def hold(entity: str, clash: Clash, evidence: dict, now: float | None = None) -> bool:
    doubt = {"id": doubt_id(entity, clash.old, clash.new), "entity": entity, "old": clash.old, "new": clash.new,
             "old_value": clash.old_value, "new_value": clash.new_value, "evidence": evidence, "time": now or time.time(),
             "asks": 0}

    def edit(doubts: list[dict]) -> bool:
        if any(held["id"] == doubt["id"] for held in doubts):
            return True
        if len(doubts) >= MOST_WAITING:
            log.warning("memory: %d questions already wait, so a disagreeing fact about %s is dropped", len(doubts),
                        turn_limits.for_the_log(entity))
            return False
        if is_from_outside(doubt) and sum(is_from_outside(held) for held in doubts) >= MOST_OUTSIDE_WAITING:
            log.warning("memory: questions from outside content already wait, so another about %s is dropped",
                        turn_limits.for_the_log(entity))
            return False
        doubts.append(doubt)
        return True
    held = changed(edit) is True
    if held:
        log.info("memory: a fact about %s disagrees with a saved one; held to ask the owner", turn_limits.for_the_log(entity))
    return held


def is_from_outside(doubt: dict) -> bool:
    return doubt["evidence"]["source"] not in OWNERS_OWN_SOURCES


def is_waiting_for_an_answer(doubt: dict, now: float) -> bool:
    asked_at = doubt.get("asked_at")
    return isinstance(asked_at, (int, float)) and now - asked_at < ASK_AGAIN_SECONDS


def is_used_up(doubt: dict, now: float) -> bool:
    return doubt.get("asks", 0) >= MOST_ASKS and not is_waiting_for_an_answer(doubt, now)


def without_used_up(doubts: list[dict], now: float) -> None:
    used_up = [doubt for doubt in doubts if is_used_up(doubt, now)]
    if used_up:
        doubts[:] = [doubt for doubt in doubts if not is_used_up(doubt, now)]
        log.info("memory: a memory question went unanswered %d times, so the saved fact stays as it was", MOST_ASKS)


def asked(doubt: dict, question: str, now: float) -> dict:
    return {**doubt, "asked_at": now, "asks": doubt.get("asks", 0) + 1, "question": question,
            "asked_before": doubt.get("asked_at"), "asks_before": doubt.get("asks", 0)}


def take_next_to_ask(question_for, now: float | None = None) -> tuple[dict, str] | None:
    moment = now or time.time()

    def edit(doubts: list[dict]) -> tuple[dict, str] | None:
        without_used_up(doubts, moment)
        if not doubts or any(is_waiting_for_an_answer(doubt, moment) for doubt in doubts):
            return None
        question = question_for(doubts[0])
        doubts[0] = asked(doubts[0], question, moment)
        return doubts[0], question
    return changed(edit)


def not_asked(doubt_id_unheard: str) -> bool:
    def edit(doubts: list[dict]) -> bool:
        for position, doubt in enumerate(doubts):
            if doubt["id"] == doubt_id_unheard and "asks_before" in doubt:
                restored = {name: value for name, value in doubt.items() if name not in ("asked_before", "asks_before")}
                restored["asks"] = doubt["asks_before"]
                if doubt.get("asked_before") is None:
                    restored.pop("asked_at", None)
                else:
                    restored["asked_at"] = doubt["asked_before"]
                doubts[position] = restored
                return True
        return False
    return changed(edit) is True


def asked_in(text: str) -> dict | None:
    said = str(text or "")
    return next((doubt for doubt in waiting() if doubt.get("question") and doubt["question"] in said), None)


def settled(doubt_id_settled: str) -> None:
    def edit(doubts: list[dict]) -> None:
        doubts[:] = [doubt for doubt in doubts if doubt["id"] != doubt_id_settled]
    changed(edit)


def forget(pairs: list[tuple[str, str]]) -> None:
    gone = {identity(name, fact) for name, fact in pairs}
    if not gone:
        return

    def edit(doubts: list[dict]) -> None:
        doubts[:] = [doubt for doubt in doubts if identity(doubt["entity"], doubt["old"]) not in gone
                     and identity(doubt["entity"], doubt["new"]) not in gone]
    changed(edit)

