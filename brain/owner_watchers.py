import json
import logging
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import notify
import secret_scrub
import watch_address
import watcher_checks
from watchers import plain

log = logging.getLogger("brain.owner_watchers")

STATE_FILE = Path(os.environ.get("WATCHERS_STATE", "/srv/ai/brain/state/watchers.json"))
DEFAULT_MAX_WATCHERS = 10
HARD_MAX_WATCHERS = 20
DEFAULT_MAX_CHECKS_PER_HOUR = 60
HARD_MAX_CHECKS_PER_HOUR = 120
DEFAULT_COOLDOWN_MINUTES = 30
MIN_COOLDOWN_MINUTES = 5
MAX_COOLDOWN_MINUTES = 24 * 60
MAX_INTERVAL_MINUTES = 24 * 60
MAX_NAME_CHARS = 60
MINUTES_PER_HOUR = 60
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
UNKNOWN, OK, FAILING = "unknown", "ok", "failing"
URGENT_WATCHER_ALERT = "urgent_watcher"
DISK_FULL_ALERT = "disk_full"
REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
WORKFLOW_FILE = re.compile(r"[A-Za-z0-9_.-]{1,100}\.ya?ml")
RUNTIME_FIELDS = ("state", "detail", "last_checked", "last_notified", "notified_state")
HIDDEN_FIELDS = ("notified_state",)
RESET_BY = ("target", "workflow", "threshold")


@dataclass(frozen=True)
class Kind:
    label: str
    target: str | None
    min_minutes: int
    default_minutes: int
    category: str
    threshold: tuple[float, float, float] | None = None
    unit: str = ""
    always_urgent: bool = False

    @property
    def default_threshold(self) -> float | None:
        return self.threshold[2] if self.threshold else None

    def public(self) -> dict:
        shown = {"label": self.label, "takes": self.target, "min_minutes": self.min_minutes,
                 "default_minutes": self.default_minutes, "unit": self.unit}
        if self.threshold:
            shown["threshold"] = {"min": self.threshold[0], "max": self.threshold[1], "default": self.threshold[2]}
        return shown


KINDS = {
    "model_server": Kind("Model server answers", "url", 5, 5, notify.SERVER),
    "ci_run": Kind("CI run passes", "repo", 10, 15, notify.TASKS),
    "scheduled_jobs": Kind("Scheduled jobs are running", None, 10, 30, notify.TASKS),
    "slow_speed": Kind("Replies are not too slow", None, 5, 10, notify.SERVER, (0.5, 1000, 8), "tokens a second"),
    "gpu_memory": Kind("Graphics memory has room", None, 5, 10, notify.SERVER, (50, 100, 95), "percent"),
    "queue_backlog": Kind("Answer-later queue is short", None, 5, 10, notify.SERVER, (1, 1000, 5), "waiting"),
    "disk_space": Kind("Disk has room", None, 10, 30, notify.SERVER, (50, 100, 90), "percent", always_urgent=True),
}

check_times: deque = deque()
_lock = threading.Lock()
_run_lock = threading.Lock()


class WatcherError(ValueError):
    pass


class NoSuchWatcher(LookupError):
    pass


def whole_setting(config: dict, name: str, default: int, low: int, high: int) -> int:
    value = (config.get("watchers") or {}).get(name) if isinstance(config.get("watchers"), dict) else None
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return min(max(value, low), high)


def limits(config: dict) -> dict:
    return {"max_watchers": whole_setting(config, "max_watchers", DEFAULT_MAX_WATCHERS, 1, HARD_MAX_WATCHERS),
            "max_checks_per_hour": whole_setting(config, "max_checks_per_hour", DEFAULT_MAX_CHECKS_PER_HOUR, 1,
                                                 HARD_MAX_CHECKS_PER_HOUR),
            "cooldown_minutes": whole_setting(config, "cooldown_minutes", DEFAULT_COOLDOWN_MINUTES, MIN_COOLDOWN_MINUTES,
                                              MAX_COOLDOWN_MINUTES)}


def read_state() -> dict:
    empty = {"next_id": 1, "watchers": []}
    try:
        saved = json.loads(STATE_FILE.read_text())
    except FileNotFoundError:
        return empty
    except (OSError, ValueError) as error:
        log.warning("couldn't read %s, so there are no watchers until it is fixed: %s", STATE_FILE, error)
        return empty
    if not isinstance(saved, dict) or not isinstance(saved.get("watchers"), list):
        return empty
    return {"next_id": int(saved.get("next_id") or 1), "watchers": [item for item in saved["watchers"] if isinstance(item, dict)]}


def write_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(STATE_FILE)


def cleaned_name(raw) -> str:
    name = plain(raw, MAX_NAME_CHARS) if isinstance(raw, str) else ""
    if not name or len(str(raw).strip()) > MAX_NAME_CHARS:
        raise WatcherError(f"give the watcher a name of 1 to {MAX_NAME_CHARS} characters")
    return name


def cleaned_flag(raw, field: str) -> bool:
    if not isinstance(raw, bool):
        raise WatcherError(f"{field} must be true or false")
    return raw


def cleaned_url(raw) -> str:
    if problem := watch_address.url_problem(raw):
        raise WatcherError(problem)
    return raw.strip()


def cleaned_repo(raw) -> str:
    named = raw.strip() if isinstance(raw, str) else ""
    if not REPO.fullmatch(named) or not all(part.strip(".") for part in named.split("/")):
        raise WatcherError("give the repository as owner/name")
    return raw.strip()


def cleaned_workflow(kind: Kind, raw) -> str:
    if kind.target != "repo" or raw in (None, ""):
        return ""
    if not isinstance(raw, str) or not WORKFLOW_FILE.fullmatch(raw.strip()):
        raise WatcherError("the workflow must be a file name such as tests.yml")
    return raw.strip()


def cleaned_target(kind: Kind, raw) -> str:
    if kind.target == "url":
        return cleaned_url(raw)
    if kind.target == "repo":
        return cleaned_repo(raw)
    return ""


def cleaned_threshold(kind: Kind, raw) -> float | None:
    if kind.threshold is None:
        return None
    low, high, default = kind.threshold
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not low <= raw <= high:
        raise WatcherError(f"the threshold must be a number from {low:g} to {high:g} ({kind.unit})")
    return raw


def cleaned_interval(kind: Kind, raw) -> int:
    if raw is None:
        return kind.default_minutes
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise WatcherError("the interval must be a whole number of minutes")
    if raw < kind.min_minutes:
        raise WatcherError(f"I check this at most every {kind.min_minutes} minutes: the interval must be at least {kind.min_minutes}")
    if raw > MAX_INTERVAL_MINUTES:
        raise WatcherError(f"the interval can be at most {MAX_INTERVAL_MINUTES} minutes")
    return raw


def fresh_runtime() -> dict:
    return {"state": UNKNOWN, "detail": "", "last_checked": 0, "last_notified": 0, "notified_state": UNKNOWN}


def built(raw, base: dict | None) -> dict:
    if not isinstance(raw, dict):
        raise WatcherError("a watcher must be an object")
    merged = {**(base or {}), **raw}
    if base and raw.get("kind", base["kind"]) != base["kind"]:
        raise WatcherError("the kind of a watcher can't be changed: make a new one")
    kind = KINDS.get(merged.get("kind"))
    if kind is None:
        raise WatcherError(f"kind must be one of: {', '.join(KINDS)}")
    return {"name": cleaned_name(merged.get("name")), "kind": merged["kind"], "target": cleaned_target(kind, merged.get("target")),
            "workflow": cleaned_workflow(kind, merged.get("workflow")),
            "threshold": cleaned_threshold(kind, merged.get("threshold")),
            "interval_minutes": cleaned_interval(kind, merged.get("interval_minutes")),
            "urgent": cleaned_flag(merged.get("urgent", False), "urgent"),
            "enabled": cleaned_flag(merged.get("enabled", True), "enabled")}


def checks_an_hour(entries: list[dict]) -> float:
    return sum(MINUTES_PER_HOUR / item["interval_minutes"] for item in entries if item.get("enabled"))


def refuse_over_limits(others: list[dict], entry: dict, config: dict) -> None:
    allowed = limits(config)
    if checks_an_hour([*others, entry]) > allowed["max_checks_per_hour"]:
        raise WatcherError(f"that would make more than {allowed['max_checks_per_hour']} checks an hour: "
                           "use a longer interval, pause another watcher or delete one")


def public(entry: dict) -> dict:
    return {key: value for key, value in entry.items() if key not in HIDDEN_FIELDS}


def listing(config: dict) -> dict:
    return {"watchers": [public(item) for item in read_state()["watchers"]],
            "kinds": {name: kind.public() for name, kind in KINDS.items()}, "limits": limits(config)}


def create(raw, config: dict) -> dict:
    entry = {**built(raw, None), **fresh_runtime()}
    with _lock:
        state = read_state()
        allowed = limits(config)
        if len(state["watchers"]) >= allowed["max_watchers"]:
            raise WatcherError(f"I keep at most {allowed['max_watchers']} watchers: delete one first")
        refuse_over_limits(state["watchers"], entry, config)
        entry["id"] = state["next_id"]
        write_state({"next_id": entry["id"] + 1, "watchers": [*state["watchers"], entry]})
    return public(entry)


def update(watcher_id: int, raw, config: dict) -> dict:
    with _lock:
        state = read_state()
        found = next((item for item in state["watchers"] if item["id"] == watcher_id), None)
        if found is None:
            raise NoSuchWatcher(watcher_id)
        changed = {**built(raw, found), "id": watcher_id}
        others = [item for item in state["watchers"] if item["id"] != watcher_id]
        refuse_over_limits(others, changed, config)
        runtime = fresh_runtime() if any(changed[key] != found.get(key) for key in RESET_BY) else {
            key: found.get(key, fresh_runtime()[key]) for key in RUNTIME_FIELDS}
        replaced = {**changed, **runtime}
        write_state({**state, "watchers": [replaced if item["id"] == watcher_id else item for item in state["watchers"]]})
    return public(replaced)


def delete(watcher_id: int) -> bool:
    with _lock:
        state = read_state()
        remaining = [item for item in state["watchers"] if item["id"] != watcher_id]
        if len(remaining) == len(state["watchers"]):
            return False
        write_state({**state, "watchers": remaining})
    return True


def is_due(entry: dict, now: float) -> bool:
    return bool(entry.get("enabled")) and now - entry.get("last_checked", 0) >= entry["interval_minutes"] * SECONDS_PER_MINUTE


def due(config: dict, now: float | None = None) -> bool:
    moment = time.time() if now is None else now
    return any(is_due(item, moment) for item in read_state()["watchers"])


def take_slot(now: float, cap: int) -> bool:
    while check_times and now - check_times[0] >= SECONDS_PER_HOUR:
        check_times.popleft()
    if len(check_times) >= cap:
        return False
    check_times.append(now)
    return True


def read_entry(entry: dict, readers: dict, config: dict) -> watcher_checks.Reading:
    try:
        return readers[entry["kind"]](entry, config)
    except Exception as error:
        log.warning("watcher %s (%s) couldn't be checked: %s", entry["id"], entry["kind"], type(error).__name__)
        return watcher_checks.Reading(False, f"the check itself failed ({secret_scrub.error_text(error)})")


def settle(entry: dict, reading: watcher_checks.Reading, now: float, cooldown_seconds: float) -> tuple[dict, str | None]:
    detail = plain(reading.detail, 400)
    if reading.ok is None:
        return {"detail": detail, "last_checked": now}, None
    seen = OK if reading.ok else FAILING
    result = {"state": seen, "detail": detail, "last_checked": now}
    told = entry.get("notified_state", UNKNOWN)
    if seen == told:
        return result, None
    if told == UNKNOWN and seen == OK:
        return {**result, "notified_state": OK}, None
    if now - entry.get("last_notified", 0) < cooldown_seconds:
        return result, None
    return {**result, "notified_state": seen, "last_notified": now}, seen


def announce(entry: dict, seen: str, detail: str, send) -> None:
    failing = seen == FAILING
    kind = KINDS[entry["kind"]]
    title = f"{entry['name']} is failing" if failing else f"{entry['name']} is back to normal"
    urgent = failing and (entry["urgent"] or kind.always_urgent)
    alert_kind = DISK_FULL_ALERT if urgent and kind.always_urgent else URGENT_WATCHER_ALERT if urgent else None
    send(title, detail, urgent=urgent, category=kind.category, alert_kind=alert_kind)


def save_result(watcher_id: int, result: dict) -> None:
    with _lock:
        state = read_state()
        if not any(item["id"] == watcher_id for item in state["watchers"]):
            return
        write_state({**state, "watchers": [{**item, **result} if item["id"] == watcher_id else item
                                           for item in state["watchers"]]})


def check_one(entry: dict, config: dict, now: float, cooldown_seconds: float, send, readers: dict) -> None:
    reading = read_entry(entry, readers, config)
    result, seen = settle(entry, reading, now, cooldown_seconds)
    save_result(entry["id"], result)
    if seen:
        announce(entry, seen, result["detail"], send)


def run_due(config: dict, now: float | None = None, send=notify.send, readers: dict | None = None) -> int:
    if not _run_lock.acquire(blocking=False):
        return 0
    try:
        moment = time.time() if now is None else now
        allowed, readers = limits(config), readers or watcher_checks.READERS
        made = 0
        for entry in [item for item in read_state()["watchers"] if is_due(item, moment)]:
            if not take_slot(moment, allowed["max_checks_per_hour"]):
                log.info("watchers: the checks-per-hour cap is reached, the rest wait")
                break
            check_one(entry, config, moment, allowed["cooldown_minutes"] * SECONDS_PER_MINUTE, send, readers)
            made += 1
        return made
    finally:
        _run_lock.release()
