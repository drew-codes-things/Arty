import functools
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
from collections import Counter
from pathlib import Path

import models
import notify
import tryout_places
import turn_limits

log = logging.getLogger("brain")

STATE_FILE = Path(os.environ.get("MODEL_LEVELS_STATE", "/srv/ai/brain/state/model-levels.json"))
STRICT, ASSISTED, TRUSTED = "strict", "assisted", "trusted"
LEVELS = (STRICT, ASSISTED, TRUSTED)
TOOL_REPAIR, ANSWER_READING = "tool_repair", "answer_reading"
FACT_CHECKS, DATES_AND_NUMBERS = "fact_checks", "dates_and_numbers"
ADJUSTABLE = {TOOL_REPAIR: "tool calls", ANSWER_READING: "reading your answers", FACT_CHECKS: "fact checks",
              DATES_AND_NUMBERS: "dates and numbers"}
NEVER_ADJUSTED = ("injection_guards", "owner_approval", "secrets", "owner_facts", "crisis_and_content_safety")
HIGHEST = {TOOL_REPAIR: ASSISTED, FACT_CHECKS: STRICT}
TRUSTED_SCORE, ASSISTED_SCORE = 1.0, 0.8
UNCHECKED, CHAT_ONLY, UNPROVEN, PROVEN = "unchecked", "chat_only", "unproven", "proven"
CHAT_ONLY_BELOW, MOST_LOST_SHARE, MOST_BROKEN_CALLS = 0.4, 1 / 3, 3
SMALL_BILLIONS = 2
LOST_SHARE, BROKE_TOO_MANY_CALLS = "lost_share", "broke_too_many_calls"
IN_DOUBT, LOW_RESULT, TIME_RAN_OUT, TOLD_TIME_RAN_OUT = "in_doubt", "low_result", "time_ran_out", "told_time_ran_out"
LAST_BELIEVABLE_TIME = 253402300799
MOST_DAYS_IN_DOUBT = 2
MOST_SECONDS_IN_DOUBT = MOST_DAYS_IN_DOUBT * 24 * 3600
TOLD_IN_UPDATES, TOLD_IN_THE_CHAT, TOLD_WAITING = "told_in_updates", "told_in_the_chat", "told_waiting"
CHAT_ONLY_LABEL = "Chat only: too small for tools"
PROBABLY_CHAT_ONLY = f"Will probably be chat only: under {SMALL_BILLIONS} billion parameters"
CAREFUL = "Arty asks you before every step that changes something and gives it fewer tools"
TIER_WORDS = {
    UNCHECKED: f"not checked yet. Until it passes the check-up, {CAREFUL}. Say \"run the model check-up\" to check it.",
    CHAT_ONLY: "chat only: too small for tools. It talks, and what Arty's own code does goes on (reminders, lists, sums, the time, the weather). "
               "Background jobs and check-ins wait. Pick another model, or say \"run the model check-up\" to check it again.",
    UNPROVEN: f"checked, but it didn't do well enough or has slipped since. Until it passes, {CAREFUL}. "
              "Say \"run the model check-up\" to check it again.",
    PROVEN: "passed its check-up. Arty asks you before the steps that always need your yes, and can still be wrong."}
REMOTE_WORDS = f"runs on another server, where Arty can't check it, so {CAREFUL}."
DROPPED_TITLE = "Arty: checking {model} more closely"
DROPPED = ("{feature}: {before} to {after}, because {reason}. It only goes back up when {model} passes the check-up again. "
           "Say \"run the model check-up\" to start it.")
CHAT_ONLY_TITLE = "Arty: {model} is chat only now"
CHAT_ONLY_TOLD = "{model} is " + TIER_WORDS[CHAT_ONLY]
REPAIRED_A_CALL = "a tool call had to be repaired"
EMPTY_REPLY = "a reply came back empty"
CORRECTED_BY_THE_OWNER = "you corrected a reply"
STARTED_BY_ITSELF = "started_by_itself_for"
_lock = threading.Lock()
_slips: Counter = Counter()
_broken_calls: Counter = Counter()
_told_but_not_saved: set[tuple[str, str, str, str]] = set()


def state_file() -> Path:
    return tryout_places.place(STATE_FILE)


def read_record() -> dict[str, dict]:
    try:
        saved = json.loads(state_file().read_text(encoding="utf-8"))
        return {name: after_the_wait(entry, time.time()) for name, entry in saved["models"].items() if isinstance(entry, dict)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        log.warning("couldn't read the model levels in %s, so every check stays strict: %r", STATE_FILE, error)
        return {}


@functools.cache
def release() -> str:
    code = hashlib.sha256()
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        code.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return code.hexdigest()[:16]


def started_by_itself_for() -> str:
    try:
        return str(json.loads(state_file().read_text(encoding="utf-8")).get(STARTED_BY_ITSELF) or "")
    except (OSError, ValueError, AttributeError, RecursionError):
        return ""


def note_started_by_itself(for_release: str) -> None:
    with _lock:
        write_record(read_record(), for_release)


def write_record(record: dict[str, dict], started_for: str | None = None) -> None:
    started_for = started_by_itself_for() if started_for is None else started_for
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"models": record, STARTED_BY_ITSELF: started_for}, indent=1), encoding="utf-8")
    temporary.replace(path)


def plain_name(model: str) -> str:
    return str(model or "").removesuffix(models.LATEST_TAG)


def lower(first: str, second: str) -> str:
    return min(first, second, key=LEVELS.index)


def is_score(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_share(value) -> bool:
    return is_score(value) and 0 <= value <= 1


def checked_time(entry: dict) -> float | None:
    checked_at = entry.get("checked_at")
    return checked_at if is_score(checked_at) and 0 <= checked_at <= LAST_BELIEVABLE_TIME else None


def has_readable_scores(entry: dict) -> bool:
    scores = entry.get("scores")
    return (isinstance(scores, dict) and is_share(entry.get(LOST_SHARE, 0.0))
            and all(is_share(scores.get(feature)) for feature in ADJUSTABLE if HIGHEST.get(feature) != STRICT))


def level_for(feature: str, score) -> str:
    if not is_score(score) or not score >= ASSISTED_SCORE:
        return STRICT
    return lower(TRUSTED if score >= TRUSTED_SCORE else ASSISTED, HIGHEST.get(feature, TRUSTED))


def verdict_on(feature: str, score: float) -> tuple[bool, bool]:
    return level_for(feature, score) == STRICT, feature == TOOL_REPAIR and score < CHAT_ONLY_BELOW


def is_close(feature: str, passed: int, asked: int) -> bool:
    near = range(max(passed - 1, 0), min(passed + 1, asked) + 1)
    return HIGHEST.get(feature) != STRICT and len({verdict_on(feature, count / asked) for count in near}) > 1


def too_low(scores: dict[str, float], lost_share: float) -> str:
    found = [f"{words}: {int(scores[feature] * 100)} in 100 right, {int(ASSISTED_SCORE * 100)} needed" for feature, words in ADJUSTABLE.items()
             if HIGHEST.get(feature) != STRICT and level_for(feature, scores[feature]) == STRICT]
    lost = [f"{int(lost_share * 100)} in 100 answers were empty, broken off or unreadable"] if lost_share > MOST_LOST_SHARE else []
    return "; ".join([*found, *lost])


def is_too_weak_for_tools(entry: dict) -> bool:
    scores, lost = entry.get("scores"), entry.get(LOST_SHARE)
    score = scores.get(TOOL_REPAIR) if isinstance(scores, dict) else None
    return entry.get(BROKE_TOO_MANY_CALLS) is True or is_score(score) and score < CHAT_ONLY_BELOW or is_score(lost) and lost > MOST_LOST_SHARE


def has_passed_on_tool_calls(entry: dict) -> bool:
    scores = entry.get("scores")
    score = scores.get(TOOL_REPAIR) if isinstance(scores, dict) else None
    return is_score(score) and score >= ASSISTED_SCORE and not is_too_weak_for_tools(entry)


def saved_level(entry: dict, feature: str) -> str:
    levels, scores = entry.get("levels"), entry.get("scores")
    if is_too_weak_for_tools(entry):
        return STRICT
    if feature not in ADJUSTABLE or not isinstance(levels, dict) or not isinstance(scores, dict):
        return STRICT
    saved = levels.get(feature)
    return lower(saved, level_for(feature, scores.get(feature))) if saved in LEVELS else STRICT


def home_model(model: str) -> dict | None:
    found = models.find(model)
    return found if found and not models.is_remote(found["name"]) else None


def digest_of(model: str) -> str | None:
    found = home_model(model)
    return str(found.get("digest") or "") if found else None


def is_still_the_checked_model(model: str, entry: dict) -> bool:
    try:
        digest = digest_of(model)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't tell whether %s is the model that was checked, so its checks stay strict: %s", model, error)
        return is_too_weak_for_tools(entry)
    return bool(digest) and digest == entry.get("digest")


def entry_of(model: str) -> dict | None:
    entry = read_record().get(plain_name(model))
    return entry if entry is not None and is_still_the_checked_model(model, entry) else None


def was_checked_in_this_release(model: str) -> bool:
    return (entry_of(model) or {}).get("release") == release()


def levels_in(entry: dict | None) -> dict[str, str]:
    return {feature: saved_level(entry or {}, feature) for feature in ADJUSTABLE}


def tier_in(entry: dict | None) -> str:
    if entry is None:
        return UNCHECKED
    if is_too_weak_for_tools(entry):
        return CHAT_ONLY
    is_proven = all(level != STRICT for feature, level in levels_in(entry).items() if HIGHEST.get(feature) != STRICT)
    return PROVEN if is_proven else UNPROVEN


def holds_a_doubt(entry: dict) -> bool:
    return entry.get(IN_DOUBT) is True and tier_in(entry) == PROVEN


def after_the_wait(entry: dict, now: float) -> dict:
    if entry.get(IN_DOUBT) is not True:
        return entry
    is_waiting, can_be_read = holds_a_doubt(entry), has_readable_scores(entry)
    low = entry.get(LOW_RESULT) if can_be_read else None
    low = low if isinstance(low, dict) and has_readable_scores(low) else {}
    since = checked_time(low)
    if is_waiting and since is not None and abs(now - since) < MOST_SECONDS_IN_DOUBT:
        return entry
    kept, measured = levels_in(entry), levels_in(low)
    levels = {feature: lower(kept[feature], measured[feature]) for feature in ADJUSTABLE}
    return {**low, "digest": entry.get("digest"), "levels": levels, TIME_RAN_OUT: is_waiting or not can_be_read}


def models_in_doubt() -> set[str]:
    return {name for name, entry in read_record().items() if holds_a_doubt(entry)}


def is_in_doubt(model: str, digest: str | None = None) -> bool:
    entry = read_record().get(plain_name(model), {})
    return holds_a_doubt(entry) and (entry.get("digest") == digest if digest else is_still_the_checked_model(model, entry))


def models_whose_time_ran_out() -> list[str]:
    return [name for name, entry in read_record().items() if entry.get(TIME_RAN_OUT) is True and entry.get(TOLD_TIME_RAN_OUT) is not True]


def is_proven(model: str) -> bool:
    return tier_in(entry_of(model)) == PROVEN


def is_chat_only(model: str) -> bool:
    return tier_in(entry_of(model)) == CHAT_ONLY


def is_known_to_be_small(model: str) -> bool:
    try:
        billions = (home_model(model) or {}).get("billions")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't tell how big %s is: %s", model, error)
        return False
    return is_score(billions) and 0 < billions < SMALL_BILLIONS


def label_for(model: str, tier: str) -> str:
    if tier == CHAT_ONLY:
        return CHAT_ONLY_LABEL
    return PROBABLY_CHAT_ONLY if tier == UNCHECKED and is_known_to_be_small(model) else ""


def tier_label(model: str) -> str:
    return label_for(model, tier_in(entry_of(model)))


def level(model: str, feature: str) -> str:
    return levels_in(entry_of(model)).get(feature, STRICT)


def shown(model: str) -> dict:
    entry = entry_of(model)
    checked_at = checked_time(entry or {})
    tier = tier_in(entry)
    return {"levels": levels_in(entry), "levels_checked_at": checked_at,
            "tier": tier, "tier_label": label_for(model, tier), "tier_words": REMOTE_WORDS if models.is_remote(model) else TIER_WORDS[tier]}


def saved_levels(model: str) -> dict[str, str]:
    return levels_in(read_record().get(plain_name(model)))


def slip_key(model: str, feature: str) -> tuple[str, str, str]:
    return str(turn_limits.test_mark()), plain_name(model), feature


def slips_of(model: str) -> dict[str, int]:
    with _lock:
        return {feature: _slips[slip_key(model, feature)] for feature in ADJUSTABLE}


def save_check_up(model: str, digest: str, scores: dict[str, float], now: float,
                  levels_before: dict[str, str] | None = None, slips_before: dict[str, int] | None = None,
                  lost_share: float = 0.0, counts_at_once: bool = True, raises_nothing: bool = False) -> dict[str, str]:
    with _lock:
        levels = {feature: level_for(feature, scores.get(feature)) for feature in ADJUSTABLE}
        levels_now = saved_levels(model)
        earlier = read_record().get(plain_name(model), {})
        slipped = {feature for feature, count in (slips_before or {}).items() if _slips[slip_key(model, feature)] > count}
        for feature, before in (levels_before or {}).items():
            has_dropped = LEVELS.index(levels_now[feature]) < LEVELS.index(before)
            the_low_result_counted = TIME_RAN_OUT in earlier
            dropped_by_itself = the_low_result_counted and earlier.get(BROKE_TOO_MANY_CALLS) is not True and feature not in slipped
            if has_dropped and not dropped_by_itself:
                levels[feature] = lower(levels[feature], levels_now[feature])
            if raises_nothing:
                levels[feature] = lower(levels[feature], before)
        for feature in slipped:
            if levels_now[feature] == STRICT:
                levels[feature] = STRICT
        entry = {"checked_at": now, "digest": digest, "scores": scores, "levels": levels, "release": release(), LOST_SHARE: lost_share}
        entry["levels"] = levels = levels_in(entry)
        takes_a_pass_away = earlier.get("digest") == digest and tier_in(earlier) == PROVEN and tier_in(entry) != PROVEN
        if takes_a_pass_away and not counts_at_once and not holds_a_doubt(earlier):
            write_record({**read_record(), plain_name(model): {**earlier, IN_DOUBT: True, LOW_RESULT: entry}})
            log.warning("the check-up of %s came out too low for what it had passed, so a second one decides: %s", model, scores)
            return levels_in(earlier)
        _broken_calls.pop(calls_key(model), None)
        if is_too_weak_for_tools(entry) and is_too_weak_for_tools(earlier) and earlier.get("digest") == digest:
            entry |= {mark: earlier[mark] for mark in (TOLD_IN_THE_CHAT, TOLD_WAITING) if mark in earlier}
        write_record({**read_record(), plain_name(model): entry})
        _told_but_not_saved.difference_update({told for told in _told_but_not_saved if told[:2] == calls_key(model)})
    log.info("the check-up of %s set its levels: %s", model, levels)
    return levels


def drop(model: str, feature: str, reason: str) -> None:
    with _lock:
        if feature in ADJUSTABLE:
            _slips[slip_key(model, feature)] += 1
        record = read_record()
        entry = record.get(plain_name(model), {})
        before = saved_level(entry, feature)
        if before == STRICT:
            return
        after = LEVELS[LEVELS.index(before) - 1]
        entry["levels"] = {**entry["levels"], feature: after}
        try:
            write_record(record)
        except OSError as error:
            log.error("couldn't save that %s went from %s to %s for %s: %s", feature, before, after, model, error)
            return
    log.info("%s went from %s to %s for %s: %s", feature, before, after, model, reason)
    name = models.display_name(model)
    words = DROPPED.format(feature=ADJUSTABLE[feature].capitalize(), before=before, after=after, reason=reason, model=name)
    notify.send(DROPPED_TITLE.format(model=name), words, category=notify.ARTY)


def calls_key(model: str) -> tuple[str, str]:
    return str(turn_limits.test_mark()), plain_name(model)


def note_call(model: str, is_broken: bool) -> None:
    with _lock:
        if not is_broken:
            _broken_calls.pop(calls_key(model), None)
            return
        _broken_calls[calls_key(model)] += 1
        if _broken_calls[calls_key(model)] < MOST_BROKEN_CALLS:
            return
        _broken_calls.pop(calls_key(model))
    if has_passed_on_tool_calls(entry_of(model) or {}):
        log.warning("%s wrote %d broken tool calls in a row; only a check-up can take back what a check-up proved", model, MOST_BROKEN_CALLS)
        return
    make_chat_only(model)


def make_chat_only(model: str) -> None:
    try:
        digest = digest_of(model)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("%s wrote %d broken tool calls in a row, but its build couldn't be read: %s", model, MOST_BROKEN_CALLS, error)
        return
    if not digest or is_chat_only(model):
        return
    change_entry(model, digest, {BROKE_TOO_MANY_CALLS: True})
    log.warning("%s wrote %d broken tool calls in a row, so it is chat only until a check-up passes", model, MOST_BROKEN_CALLS)
    tell_about_chat_only(model)


def change_entry(model: str, digest: str, changes: dict) -> bool:
    with _lock:
        record = read_record()
        earlier = record.get(plain_name(model), {})
        entry = earlier if earlier.get("digest") == digest else {"digest": digest}
        try:
            write_record({**record, plain_name(model): {**entry, **changes}})
        except OSError as error:
            log.error("couldn't save what changed for %s: %s", model, error)
            return False
    return True


def note_told(model: str, digest: str, what: str, changes: dict) -> bool:
    told = (*calls_key(model), digest, what)
    if told in _told_but_not_saved:
        return False
    if not change_entry(model, digest, changes):
        _told_but_not_saved.add(told)
    return True


def is_first_time(model: str, mark: str) -> bool:
    entry = entry_of(model)
    if entry is None or entry.get(mark) is True:
        return False
    return note_told(model, entry["digest"], mark, {mark: True})


def tell_about_chat_only(model: str) -> None:
    if is_chat_only(model) and is_first_time(model, TOLD_IN_UPDATES):
        name = models.display_name(model)
        notify.send(CHAT_ONLY_TITLE.format(model=name), CHAT_ONLY_TOLD.format(model=name), category=notify.ARTY)


def is_first_wait(model: str, job: str) -> bool:
    entry = entry_of(model)
    told = (entry or {}).get(TOLD_WAITING)
    told = told if isinstance(told, list) else []
    if entry is None or job in told:
        return False
    return note_told(model, entry["digest"], job, {TOLD_WAITING: [*told, job]})
