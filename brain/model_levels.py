import json
import logging
import os
import threading
import urllib.error
from pathlib import Path

import models
import notify
import tryout_places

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
DROPPED_TITLE = "Arty: checking {model} more closely"
DROPPED = "{feature}: {before} to {after}, because {reason}. It only goes back up when {model} passes the check-up again."
REPAIRED_A_CALL = "a tool call had to be repaired"
EMPTY_REPLY = "a reply came back empty"
CORRECTED_BY_THE_OWNER = "you corrected a reply"
_lock = threading.Lock()


def state_file() -> Path:
    return tryout_places.place(STATE_FILE)


def read_record() -> dict[str, dict]:
    try:
        saved = json.loads(state_file().read_text(encoding="utf-8"))
        return {name: entry for name, entry in saved["models"].items() if isinstance(entry, dict)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        log.warning("couldn't read the model levels in %s, so every check stays strict: %r", STATE_FILE, error)
        return {}


def write_record(record: dict[str, dict]) -> None:
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"models": record}, indent=1), encoding="utf-8")
    temporary.replace(path)


def plain_name(model: str) -> str:
    return str(model or "").removesuffix(models.LATEST_TAG)


def lower(first: str, second: str) -> str:
    return min(first, second, key=LEVELS.index)


def is_score(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def level_for(feature: str, score) -> str:
    if not is_score(score) or not score >= ASSISTED_SCORE:
        return STRICT
    return lower(TRUSTED if score >= TRUSTED_SCORE else ASSISTED, HIGHEST.get(feature, TRUSTED))


def saved_level(entry: dict, feature: str) -> str:
    levels, scores = entry.get("levels"), entry.get("scores")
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
        return False
    return bool(digest) and digest == entry.get("digest")


def entry_of(model: str) -> dict | None:
    entry = read_record().get(plain_name(model))
    return entry if entry is not None and is_still_the_checked_model(model, entry) else None


def levels_in(entry: dict | None) -> dict[str, str]:
    return {feature: saved_level(entry or {}, feature) for feature in ADJUSTABLE}


def level(model: str, feature: str) -> str:
    return levels_in(entry_of(model)).get(feature, STRICT)


def shown(model: str) -> dict:
    entry = entry_of(model)
    checked_at = (entry or {}).get("checked_at")
    return {"levels": levels_in(entry), "levels_checked_at": checked_at if is_score(checked_at) else None}


def saved_levels(model: str) -> dict[str, str]:
    return levels_in(read_record().get(plain_name(model)))


def save_check_up(model: str, digest: str, scores: dict[str, float], now: float,
                  levels_before: dict[str, str] | None = None) -> dict[str, str]:
    with _lock:
        levels = {feature: level_for(feature, scores.get(feature)) for feature in ADJUSTABLE}
        levels_now = saved_levels(model)
        for feature, before in (levels_before or {}).items():
            has_dropped = LEVELS.index(levels_now[feature]) < LEVELS.index(before)
            if has_dropped:
                levels[feature] = lower(levels[feature], levels_now[feature])
        entry = {"checked_at": now, "digest": digest, "scores": scores, "levels": levels}
        write_record({**read_record(), plain_name(model): entry})
    log.info("the check-up of %s set its levels: %s", model, levels)
    return levels


def drop(model: str, feature: str, reason: str) -> None:
    with _lock:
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
