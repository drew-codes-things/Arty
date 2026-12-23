import contextlib
import json
import logging
import os
import threading
import time
from pathlib import Path

import coach_habits
import memory_versions
import tryout_places
from coach_habits import EVERY, LATE, LONG_TALK, MEAL

log = logging.getLogger("brain.coach")

FILE_SETTING = "COACH_RULES_FILE"
LIVE_FILE = "/srv/ai/brain/state/coach-rules.json"
MOST_RULES = 12
LENGTH, AVOID, JUDGED = "length", "avoid", "judged"
NUMBERS_OF = {LENGTH: ("most",), AVOID: (), EVERY: ("hours", "turns"), MEAL: ("start", "end"), LATE: ("start", "end"), LONG_TALK: ("minutes",), JUDGED: ()}
UNITS = ("words", "sentences", "lines", "paragraphs")
SIGNS = ("emoji", "smiley", "exclamation", "hashtag")
NUMBERS = ("last", "last_turn", "skipped")
FLAGS = ("on", "asks")
TALK = {"turns": 0, "began": 0.0, "seen": 0.0, "quiet_until": 0.0, "last_reminder": 0.0, "not_before": 0.0}
EMPTY = {"rules": [], "set_aside": [], "next_id": 1, "pending": [], **TALK}
LARGEST_NUMBER = 10 ** 11
LARGEST_ID = 999_999
HOURS_IN_A_DAY = 24
_lock = threading.RLock()


class UnreadableRules(OSError):
    pass


def rules_file() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= LARGEST_NUMBER


def is_id(value) -> bool:
    return isinstance(value, int) and is_number(value) and 1 <= value <= LARGEST_ID


def is_whole(item: dict) -> bool:
    if item["kind"] == LENGTH:
        return item.get("unit") in UNITS
    if item["kind"] in (MEAL, LATE):
        return item["start"] < HOURS_IN_A_DAY and item["end"] < HOURS_IN_A_DAY
    return item["kind"] != AVOID or item.get("sign") in SIGNS or isinstance(item.get("phrase"), str) and bool(item["phrase"].strip())


def is_rule(item) -> bool:
    return isinstance(item, dict) and is_id(item.get("id")) and item.get("kind") in NUMBERS_OF \
        and all(isinstance(item.get(name), str) for name in ("words", "act")) and all(isinstance(item.get(name), bool) for name in FLAGS) \
        and all(is_number(item.get(name)) for name in (*NUMBERS, "created", *NUMBERS_OF[item["kind"]])) and is_whole(item)


def is_hinted(item) -> bool:
    return isinstance(item, dict) and is_id(item.get("rule")) and is_number(item.get("at")) and isinstance(item.get("mark"), str)


def loaded() -> dict:
    try:
        saved = json.loads(rules_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dict(EMPTY, rules=[], set_aside=[], pending=[])
    except (ValueError, RecursionError) as error:
        raise UnreadableRules("the coaching rules can't be read") from error
    if not isinstance(saved, dict) or not isinstance(saved.get("rules"), list):
        raise UnreadableRules("the coaching rules can't be read")
    whole = [item for item in saved["rules"] if is_rule(item)]
    if len(whole) < len(saved["rules"]):
        log.warning("left out %d damaged coaching rules", len(saved["rules"]) - len(whole))
    rules = [rule for rule in whole if coach_habits.may_be_a_rule(rule)]
    earlier = saved["set_aside"] if isinstance(saved.get("set_aside"), list) else []
    aside = [rule for rule in earlier if is_rule(rule)] + [rule for rule in whole if rule not in rules]
    numbers = {name: saved[name] if is_number(saved.get(name)) else usual for name, usual in TALK.items()}
    pending = [hinted for hinted in saved["pending"] if is_hinted(hinted)] if isinstance(saved.get("pending"), list) else []
    next_id = max([rule["id"] + 1 for rule in rules + aside] + [saved["next_id"] if is_id(saved.get("next_id")) else 1])
    return {"rules": rules, "set_aside": aside, "next_id": next_id, "pending": pending, **numbers}


def write(state: dict) -> None:
    if not state["rules"] and not state["set_aside"]:
        rules_file().unlink(missing_ok=True)
        return
    memory_versions.write_privately(rules_file(), json.dumps(state, ensure_ascii=False))


@contextlib.contextmanager
def changing():
    with _lock:
        state = loaded()
        before = json.dumps(state)
        yield state
        if json.dumps(state) != before:
            write(state)


def rules() -> list[dict]:
    with _lock:
        return loaded()["rules"]


def set_aside() -> list[dict]:
    with _lock:
        return loaded()["set_aside"]


def can_be_read() -> bool:
    try:
        rules()
        return True
    except UnreadableRules:
        return False


def found(state: dict, rule_id: int) -> dict | None:
    return next((rule for rule in state["rules"] if rule["id"] == rule_id), None)


def fresh(rule: dict) -> dict:
    return {**rule, "on": True, "asks": False, "skipped": 0, "last": 0, "last_turn": 0}


def add(rule: dict, now: float | None = None) -> dict:
    now = now or time.time()
    with changing() as state:
        made = {"id": state["next_id"], "created": now, **fresh(rule), "last_turn": state["turns"]}
        state["rules"].append(made)
        state["next_id"] += 1
    log.info("a coaching rule was set (%s)", made["kind"])
    return made


def replace(rule_id: int, rule: dict, now: float | None = None) -> dict | None:
    now = now or time.time()
    with changing() as state:
        old = found(state, rule_id)
        if old is None:
            return None
        made = {"id": rule_id, "created": now, **fresh(rule), "last_turn": state["turns"]}
        state["rules"][state["rules"].index(old)] = made
        forget_pending(state, rule_id)
    return made


def forget_pending(state: dict, rule_id: int) -> None:
    state["pending"] = [hinted for hinted in state["pending"] if hinted["rule"] != rule_id]


def turn_to(state: dict, rule: dict, is_on: bool) -> None:
    rule.update(on=is_on, asks=False, skipped=0, last_turn=state["turns"])
    forget_pending(state, rule["id"])


def switch(rule_id: int, is_on: bool) -> dict | None:
    with changing() as state:
        rule = found(state, rule_id)
        if rule is not None:
            turn_to(state, rule, is_on)
    return rule


def delete(rule_id: int) -> dict | None:
    with changing() as state:
        rule = found(state, rule_id)
        aside = next((old for old in state["set_aside"] if old["id"] == rule_id), None)
        if rule is not None:
            state["rules"].remove(rule)
            forget_pending(state, rule_id)
        elif aside is not None:
            state["set_aside"].remove(aside)
    return rule or aside


def made_lately(minutes: int, now: float | None = None) -> list[dict]:
    since = (now or time.time()) - minutes * 60
    return [rule for rule in rules() + set_aside() if rule["created"] >= since]


def delete_all() -> int:
    with _lock:
        try:
            state = loaded()
            count = len(state["rules"]) + len(state["set_aside"])
        except UnreadableRules:
            count = 0
        rules_file().unlink(missing_ok=True)
    return count


def forget_recent(minutes: int, now: float | None = None) -> list[str] | None:
    since = (now or time.time()) - minutes * 60
    try:
        with changing() as state:
            recent = [rule for rule in state["rules"] + state["set_aside"] if rule["created"] >= since]
            for kept in ("rules", "set_aside"):
                state[kept] = [rule for rule in state[kept] if rule["created"] < since]
            for rule in recent:
                forget_pending(state, rule["id"])
    except OSError as error:
        log.warning("couldn't forget the latest coaching rules: %s", type(error).__name__)
        return None
    return [rule["words"] for rule in recent]


def exported() -> list[dict]:
    state = loaded()
    return [{"rule": rule["words"], "on": rule["on"]} for rule in state["rules"]] + [{"rule": rule["words"], "on": False} for rule in state["set_aside"]]
