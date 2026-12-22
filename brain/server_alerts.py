import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import chat_switch
import connections
import notify
import tryout_places

log = logging.getLogger("brain")

STATE_FILE = Path(os.environ.get("SERVER_ALERTS_STATE", "/srv/ai/brain/state/server-alerts.json"))
ON = "on"
HELD = "held"
DEFAULT_MODE = HELD
SETTING = "server_alerts"
SETTING_VALUES = {"on": ON, "true": ON, "live": ON, "held": HELD, "ask": HELD, "off": HELD, "false": HELD}
MOST_HELD = 100
MOST_SHOWN = 10
ALERTS = r"(?:server|homelab|lab|uptime|service)(?: and (?:server|homelab|lab))? (?:alerts?|notifications?|warnings?)"
TURN_ON = chat_switch.command_pattern(
    rf"(?:turn|switch|put)\s+(?:the\s+|my\s+)?{ALERTS}\s+(?:back\s+)?on|(?:turn|switch)\s+on\s+(?:the\s+|my\s+)?{ALERTS}|"
    rf"(?:send|give)\s+me\s+(?:the\s+)?{ALERTS}(?:\s+(?:live|as they happen))?")
TURN_OFF = chat_switch.command_pattern(
    rf"(?:turn|switch)\s+(?:the\s+|my\s+)?{ALERTS}\s+off|(?:turn|switch)\s+off\s+(?:the\s+|my\s+)?{ALERTS}|"
    rf"(?:stop|mute|no more)\s+(?:the\s+|sending\s+(?:me\s+)?)?{ALERTS}")
ASKED_FOR_HELD = re.compile(
    rf"{chat_switch.OPENING}(?:any|are there any|were there any|show(?: me)?|list|what(?: are| were)?|check)?\s*"
    r"(?:the\s+|my\s+)?(?:new\s+|more\s+|the rest of the\s+|other\s+)?(?:server|homelab|lab)\s+(?:alerts?|problems?|issues?|warnings?|news)"
    r"(?:\s+(?:today|lately|recently|overnight|this week|(?:from\s+)?last night))?\s*[.!?]*\s*$", re.IGNORECASE)
TURNED_ON = "Server alerts are on: I'll tell you as they happen when a service goes down or comes back, and about homelab warnings."
HELD_WHILE_OFF = " {count} came in while they were off; ask \"any server problems?\" to see them."
TURNED_OFF = ("Server alerts are off: I'll keep them without telling you. Ask \"any server problems?\" to see them, or "
              "say \"turn server alerts on\" to get them as they happen.")
SET_IN_CONFIG = ("Server alerts are set to \"{mode}\" in brain.json (\"server_alerts\"), and that setting wins over chat, so "
                 "nothing changed. Change it there to switch.")
NOT_SAVED = "I couldn't save that setting ({error}), so server alerts are unchanged."
NOTHING_HELD = "No server alerts have come in."
NOTHING_NEW = "No new server alerts since you last asked. The last one: {last}"
HELD_LIST = "Server alerts ({count} new, urgent first, then newest first):\n{lines}"
MORE_HELD = "\n\n{count} more are held; say \"show more server alerts\" to see them."
STILL_ON = "\n\nServer alerts are on, so new ones also come to Updates as they happen."
UNREADABLE = ("\n\nThe server alerts file can't be read ({error}), so alerts are kept in memory until it is fixed "
              "or the brain restarts.")
_lock = threading.Lock()
_kept_in_memory: list[dict] = []
_kept_in_tests = tryout_places.KeptInMemory(list)


class UnreadableState(Exception):
    pass


def state_file() -> Path:
    return tryout_places.place(STATE_FILE)


def _read() -> dict:
    try:
        saved = json.loads(state_file().read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise UnreadableState(f"couldn't read {STATE_FILE}: {error}") from error
    if not isinstance(saved, dict):
        raise UnreadableState(f"{STATE_FILE} doesn't hold a settings object")
    return saved


def _load() -> dict:
    try:
        return _read()
    except UnreadableState as error:
        log.warning("%s; using the defaults and leaving the file as it is", error)
        return {}


def _save(state: dict):
    state_file().parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file().with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(state_file())


def known_mode(value) -> str | None:
    named = str(value).strip().lower() if isinstance(value, (str, bool)) else ""
    return SETTING_VALUES.get(named)


def mode(config: dict | None = None) -> str:
    config = connections.load_config() if config is None else config
    from_config, from_chat = known_mode(config.get(SETTING)), known_mode(_load().get("mode"))
    if from_config and from_chat and from_config != from_chat:
        log.warning("server alerts: brain.json says %s and chat said %s; brain.json wins", from_config, from_chat)
    return from_config or from_chat or DEFAULT_MODE


def wanted(config: dict | None = None) -> bool:
    return mode(config) == ON


def held_alerts(state: dict) -> list[dict]:
    held = state.get("held")
    return [item for item in held if isinstance(item, dict)] if isinstance(held, list) else []


def eviction_rank(item: dict) -> int:
    if item.get("shown"):
        return 0
    return 2 if item.get("urgent") else 1


def trimmed(alerts: list[dict]) -> list[dict]:
    alerts = list(alerts)
    while len(alerts) > MOST_HELD:
        lowest = min(eviction_rank(item) for item in alerts)
        alerts.pop(next(index for index, item in enumerate(alerts) if eviction_rank(item) == lowest))
    return alerts


def hold(title: str, message: str = "", urgent: bool = False, now: float | None = None, shown: bool = False):
    item = {"time": now or time.time(), "title": title, "message": message[:500], "urgent": bool(urgent), "shown": shown}
    with _lock:
        kept = _kept_in_tests.here(_kept_in_memory)
        try:
            state = _read()
            _save({**state, "held": trimmed([*held_alerts(state), *kept, item])})
            kept.clear()
        except (OSError, UnreadableState) as error:
            kept[:] = trimmed([*kept, item])
            log.warning("couldn't save a server alert, keeping it in memory (%s): %s", error, title)
            return
    log.info("server alert kept%s: %s", "" if shown else " for when it's asked for", title)


def send_if_wanted(title: str, message: str, urgent: bool = False, send=None, config: dict | None = None) -> str:
    if not wanted(config):
        hold(title, message, urgent)
        return "held: server alerts are kept until asked for"
    hold(title, message, urgent, shown=True)
    return (send or notify.send)(title, message, urgent=urgent, category=notify.SERVER)


def alert_line(item: dict) -> str:
    try:
        when = f"{datetime.fromtimestamp(float(item.get('time') or 0)):%a %H:%M}"
    except (TypeError, ValueError, OverflowError, OSError):
        when = "at an unknown time"
    urgent = " (urgent)" if item.get("urgent") else ""
    detail = f": {item['message']}" if item.get("message") else ""
    return f"- {when} {item.get('title')}{urgent}{detail}"


def listing_order(new: list[dict]) -> list[dict]:
    newest_first = list(reversed(new))
    return [item for item in newest_first if item.get("urgent")] + [item for item in newest_first if not item.get("urgent")]


def held_reply(config: dict | None = None) -> str:
    with _lock:
        try:
            state, problem = _read(), None
        except UnreadableState as error:
            state, problem = {}, error
        kept = _kept_in_tests.here(_kept_in_memory)
        held = [*held_alerts(state), *kept]
        new = [item for item in held if not item.get("shown")]
        listed = listing_order(new)[:MOST_SHOWN]
        for item in listed:
            item["shown"] = True
        if listed and not problem:
            try:
                _save({**state, "held": trimmed(held)})
                kept.clear()
            except OSError as error:
                log.warning("couldn't mark server alerts as shown: %s", error)
    unreadable = UNREADABLE.format(error=problem) if problem else ""
    return listing_reply(held, new, listed) + unreadable + (STILL_ON if wanted(config) else "")


def listing_reply(held: list[dict], new: list[dict], listed: list[dict]) -> str:
    if listed:
        more = len(new) - len(listed)
        reply = HELD_LIST.format(count=len(new), lines="\n".join(alert_line(item) for item in listed))
        reply += MORE_HELD.format(count=more) if more else ""
    elif held:
        reply = NOTHING_NEW.format(last=alert_line(held[-1]).removeprefix("- "))
    else:
        reply = NOTHING_HELD
    return reply


def save_choice(chosen: str, config: dict) -> str:
    from_config = known_mode(config.get(SETTING))
    if from_config and from_config != chosen:
        return SET_IN_CONFIG.format(mode=config.get(SETTING))
    with _lock:
        try:
            state = _read()
            _save({**state, "mode": chosen})
        except (OSError, UnreadableState) as error:
            log.warning("couldn't save the server alerts setting: %s", error)
            return NOT_SAVED.format(error=error)
    log.info("server alerts switched %s from chat", chosen)
    if chosen == HELD:
        return TURNED_OFF
    waiting = sum(1 for item in held_alerts(state) if not item.get("shown"))
    return TURNED_ON + (HELD_WHILE_OFF.format(count=waiting) if waiting else "")


def switch_reply(said: str, config: dict | None = None) -> str | None:
    chosen = chat_switch.chosen(said, TURN_ON, TURN_OFF)
    if chosen is None:
        return held_reply(config) if ASKED_FOR_HELD.match((said or "").strip()) else None
    return save_choice(ON if chosen == chat_switch.ON else HELD, connections.load_config() if config is None else config)
