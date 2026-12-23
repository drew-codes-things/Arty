import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import notify

log = logging.getLogger("brain.quiet_hours")

STATE_FILE = Path(os.environ.get("QUIET_HOURS_STATE", "/srv/ai/brain/state/quiet-hours.json"))
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_WINDOWS = 7
MOST_HELD = 200
SUMMARY_LINES = 15
LINE_CHARS = 140
DEFAULT_ZONE = "UTC"
URGENT_ALERTS = (
    {"id": "needs_you", "label": "Arty needs your decision: an Allow card, or a safety refusal that needs you"},
    {"id": "service_down", "label": "A server or service you rely on goes down"},
    {"id": "backup_failed", "label": "A backup failed"},
    {"id": "disk_full", "label": "The disk is nearly full"},
    {"id": "urgent_watcher", "label": "A watcher you marked urgent starts failing"},
)
ON_TIME_CATEGORIES = frozenset({notify.REMINDERS})
HOMELAB_PLAN = "homelab_plan"
TOLD_IN_FULL = frozenset({HOMELAB_PLAN})
MESSAGE_CHARS = 4000
SUMMARY_TITLE = "While you were away: {count} held"
SUMMARY_HEAD = "These came in during your quiet hours:"
SUMMARY_MORE = "\n...and {count} more."
BAD_SETTINGS = "quiet hours settings must be an object with enabled, timezone and windows"
BAD_ENABLED = "enabled must be true or false"
BAD_ZONE = "that isn't a time zone I know (use a name such as Europe/London)"
NO_WINDOWS = "add at least one quiet window, or switch quiet hours off"
TOO_MANY_WINDOWS = f"at most {MAX_WINDOWS} quiet windows"
BAD_WINDOW = "each window needs days, start and end"
BAD_DAYS = "pick at least one day of the week for each window (mon to sun)"
BAD_TIME = "times must look like 22:00 (24-hour clock)"
SAME_TIME = "a window's start and end must be different times"

_lock = threading.Lock()


class QuietHoursError(ValueError):
    pass


def minutes_of(text: str) -> int:
    parts = text.split(":") if isinstance(text, str) else []
    valid = len(parts) == 2 and all(part.isdigit() and len(part) in (1, 2) for part in parts)
    if not valid or int(parts[0]) > 23 or int(parts[1]) > 59:
        raise QuietHoursError(BAD_TIME)
    return int(parts[0]) * 60 + int(parts[1])


def clock_text(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def cleaned_zone(raw) -> str:
    try:
        ZoneInfo(raw)
    except (ZoneInfoNotFoundError, ValueError, OSError, TypeError, KeyError):
        raise QuietHoursError(BAD_ZONE) from None
    return raw


def cleaned_days(raw) -> list[str]:
    named = {str(day).strip().lower() for day in raw} if isinstance(raw, list) else set()
    if not named or not named <= set(DAYS):
        raise QuietHoursError(BAD_DAYS)
    return [day for day in DAYS if day in named]


def cleaned_window(raw) -> dict:
    if not isinstance(raw, dict):
        raise QuietHoursError(BAD_WINDOW)
    start, end = minutes_of(raw.get("start")), minutes_of(raw.get("end"))
    if start == end:
        raise QuietHoursError(SAME_TIME)
    return {"days": cleaned_days(raw.get("days")), "start": clock_text(start), "end": clock_text(end)}


def cleaned(raw) -> dict:
    if not isinstance(raw, dict):
        raise QuietHoursError(BAD_SETTINGS)
    enabled = raw.get("enabled")
    if not isinstance(enabled, bool):
        raise QuietHoursError(BAD_ENABLED)
    windows = raw.get("windows", [])
    if not isinstance(windows, list):
        raise QuietHoursError(BAD_WINDOW)
    if len(windows) > MAX_WINDOWS:
        raise QuietHoursError(TOO_MANY_WINDOWS)
    if enabled and not windows:
        raise QuietHoursError(NO_WINDOWS)
    return {"enabled": enabled, "timezone": cleaned_zone(raw.get("timezone", DEFAULT_ZONE)),
            "windows": [cleaned_window(window) for window in windows]}


def default_settings() -> dict:
    return {"enabled": False, "timezone": DEFAULT_ZONE, "windows": []}


def read_state() -> dict:
    try:
        saved = json.loads(STATE_FILE.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        log.warning("couldn't read %s, quiet hours are off until it is fixed: %s", STATE_FILE, error)
        return {}
    return saved if isinstance(saved, dict) else {}


def write_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(STATE_FILE)


def settings_of(state: dict) -> dict:
    try:
        return cleaned(state.get("settings", default_settings()))
    except QuietHoursError as error:
        log.warning("the saved quiet hours settings are unusable, quiet hours are off: %s", error)
        return default_settings()


def held_of(state: dict) -> list[dict]:
    held = state.get("held")
    return [item for item in held if isinstance(item, dict)] if isinstance(held, list) else []


def in_window(window: dict, local: datetime) -> bool:
    start, end = minutes_of(window["start"]), minutes_of(window["end"])
    minute = local.hour * 60 + local.minute
    today = DAYS[local.weekday()]
    yesterday = DAYS[(local - timedelta(days=1)).weekday()]
    if start < end:
        return today in window["days"] and start <= minute < end
    return (today in window["days"] and minute >= start) or (yesterday in window["days"] and minute < end)


def is_quiet(settings: dict, now: datetime | None = None) -> bool:
    if not settings.get("enabled"):
        return False
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(settings["timezone"]))
    return any(in_window(window, local) for window in settings["windows"])


def passes_straight_through(urgent: bool, category: str) -> bool:
    return bool(urgent) or category in ON_TIME_CATEGORIES


def gate(title: str, message: str, urgent: bool, category: str, alert_kind: str | None, actions: list | None = None,
         now: datetime | None = None) -> bool:
    with _lock:
        state = read_state()
        if not is_quiet(settings_of(state), now) or passes_straight_through(urgent, category):
            return False
        item = {"id": secrets.token_hex(6), "time": time.time() if now is None else now.timestamp(), "title": str(title)[:200],
                "message": str(message)[:MESSAGE_CHARS], "category": category, "urgent": False, "alert_kind": alert_kind,
                "actions": list(actions or [])}
        try:
            write_state({**state, "held": [*held_of(state), item][-MOST_HELD:]})
        except OSError as error:
            log.warning("couldn't keep a held notification, sending it instead (%s): %s", error, title)
            return False
    log.info("held for quiet hours: %s", title)
    return True


def replace(raw) -> dict:
    settings = cleaned(raw)
    with _lock:
        write_state({**read_state(), "settings": settings})
    return settings


def public(now: datetime | None = None) -> dict:
    state = read_state()
    settings = settings_of(state)
    return {**settings, "quiet_now": is_quiet(settings, now), "held": len(held_of(state)),
            "urgent": [dict(item) for item in URGENT_ALERTS]}


def summary_line(item: dict, zone: ZoneInfo) -> str:
    when = datetime.fromtimestamp(float(item.get("time") or 0), zone)
    detail = f": {item['message']}" if item.get("message") else ""
    return f"- {when:%a %H:%M} {item.get('title', '')}{detail}"[:LINE_CHARS]


def summary_text(held: list[dict], zone: ZoneInfo) -> str:
    lines = [summary_line(item, zone) for item in held[:SUMMARY_LINES]]
    more = SUMMARY_MORE.format(count=len(held) - SUMMARY_LINES) if len(held) > SUMMARY_LINES else ""
    return SUMMARY_HEAD + "\n" + "\n".join(lines) + more


def delivered(result) -> bool:
    return result != notify.NOT_DELIVERED


def goes_out_on_its_own(item: dict) -> bool:
    return bool(item.get("actions")) or item.get("alert_kind") in TOLD_IN_FULL


def send_on_its_own(item: dict, send) -> bool:
    return delivered(send(item["title"], item["message"], item["actions"], urgent=item.get("urgent", False),
                          category=item["category"], alert_kind=item.get("alert_kind")))


def forget_delivered(done: set[str]) -> None:
    with _lock:
        state = read_state()
        write_state({**state, "held": [item for item in held_of(state) if item.get("id") not in done]})


def deliver_summary(send=notify.send, now: datetime | None = None) -> bool:
    with _lock:
        state = read_state()
        settings = settings_of(state)
        held = held_of(state)
        if not held or is_quiet(settings, now):
            return False
    done: set[str] = set()
    try:
        plain = [item for item in held if not goes_out_on_its_own(item)]
        for item in filter(goes_out_on_its_own, held):
            if not send_on_its_own(item, send):
                return False
            done.add(item.get("id"))
        if plain:
            text = summary_text(plain, ZoneInfo(settings["timezone"]))
            if not delivered(send(SUMMARY_TITLE.format(count=len(plain)), text, category=notify.ARTY)):
                return False
            done.update(item.get("id") for item in plain)
        return True
    except Exception:
        log.exception("couldn't deliver the held notifications, keeping them")
        return False
    finally:
        if done:
            forget_delivered(done)
