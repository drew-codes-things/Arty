import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import bad_time
import check_in_run
import connections
import engine_guard
import follow_ups
import job_gate
import memory_versions
import mood_notes
import notify
import opener_signals
import opener_state
import opener_words
import reply_wait
import store
import told_words
import tryout_places
import unread_time
from digest_spec import SpecProblem
from job_types import Services
from opener_state import CHAT, DEFAULTS, HUSHED, MOST_A_DAY, RESTING, SAID, SETTINGS, TAKEN_BACK, WAITING

log = logging.getLogger("brain.openers")

FILE_SETTING = "OPENERS_FILE"
LIVE_FILE = "/srv/ai/brain/state/openers.json"
GAP = timedelta(hours=3)
SAME_TOPIC_GAP = timedelta(hours=24)
DISMISSED_REST = timedelta(days=7)
NOT_NOW = timedelta(hours=12)
WAITS = timedelta(hours=2)
LOOK_EVERY = timedelta(minutes=5)
LOOK_AGAIN = timedelta(hours=1)
CLOCK_SLIP = timedelta(minutes=5)
WRITING_SECONDS = 60
MOST_WRITTEN = 3
CHAT_ID = "opener-{id}-{token}"
TOKEN_BYTES = 8
CRISIS_FILE_END, CRISIS_AT = "-rest.json", "crisis_at"
CRISIS_REST = timedelta(days=follow_ups.QUIET_DAYS)

TITLE = "Arty has a question for you"
MESSAGE = "Only if you fancy a chat. Say \"what did you want to ask?\" to hear it, or \"not now\" to leave it."
OVER_TITLE, OVER_MESSAGE = "Arty had a question", "Nothing is waiting for you here any more."
START, DISMISS, HUSH = "start", "dismiss", "not-now"

BAD_SETTINGS = f"send enabled (true or false), a_day (1 to {MOST_A_DAY}), or both"
BAD_START = "send alone: true or false. True only while the screen is unlocked, not shared and nobody else hears it"
NOT_ALONE = "an opener is only given to a screen that is unlocked and not shared; it still waits"
NOT_WAITING = "no opener is waiting under that number: it was opened, dismissed or taken back, or it has expired"

_lock = threading.RLock()
_marking = threading.Lock()
_looking = threading.Lock()
_next_look = {"at": 0.0}
_card = {"may_be_open": True}


class NoLongerWaiting(Exception):
    pass


def state_file() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def load() -> dict:
    try:
        saved = json.loads(state_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, RecursionError) as error:
        log.warning("the openers file is damaged, so openers are off: %s", type(error).__name__)
        return {}
    state, is_whole = opener_state.repaired(saved)
    if not is_whole:
        log.warning("the openers file has values of the wrong shape, so openers are off")
    return state


def save(state: dict) -> None:
    memory_versions.write_privately(state_file(), json.dumps(state))


def crisis_file() -> Path:
    path = state_file()
    return path.with_name(path.stem + CRISIS_FILE_END)


def rest_after_a_crisis(now: datetime | None = None) -> None:
    at = (now or datetime.now()).timestamp()
    with _marking:
        memory_versions.write_privately(crisis_file(), json.dumps({CRISIS_AT: max(at, crisis_time() or at)}))


def crisis_time() -> float | None:
    try:
        at = json.loads(crisis_file().read_text(encoding="utf-8"))[CRISIS_AT]
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        at = None
    if opener_state.is_a_moment(at):
        return at
    log.warning("the time of the last crisis is damaged, so the time of its file counts")
    return crisis_file().stat().st_mtime


def is_soon_after_a_crisis(now: datetime) -> bool:
    crisis_at = crisis_time()
    return crisis_at is not None and now.timestamp() < crisis_at + CRISIS_REST.total_seconds()


def settings_of(state: dict) -> dict:
    return {**DEFAULTS, **state.get(SETTINGS, {})}


def is_on() -> bool:
    return settings_of(load())["enabled"]


def checked_settings(given) -> dict:
    if not given or not opener_state.are_settings(given):
        raise SpecProblem(BAD_SETTINGS)
    return given


def change_settings(given) -> None:
    changes = checked_settings(given)
    with _lock:
        state = load()
        state[SETTINGS] = {**settings_of(state), **changes}
        if not state[SETTINGS]["enabled"]:
            state.pop(WAITING, None)
        save(state)
        if WAITING not in state:
            close_the_entry()


def is_near(moment: float, now: datetime, span: timedelta) -> bool:
    return abs(now.timestamp() - moment) < span.total_seconds()


def is_still_ahead(until: float, now: datetime, longest: timedelta) -> bool:
    return 0 < until - now.timestamp() <= (longest + CLOCK_SLIP).total_seconds()


def close_the_entry() -> None:
    store.close_announcements(store.OPENER_KIND, OVER_TITLE, OVER_MESSAGE)


def times_said(state: dict) -> list[float]:
    return [item["at"] for item in state.get(SAID, [])]


def said_on(state: dict, day) -> int:
    noted_and_announced = times_said(state), store.announcement_times(store.OPENER_KIND)
    return max(sum(datetime.fromtimestamp(at).date() == day for at in times) for times in noted_and_announced)


def is_resting(state: dict, now: datetime) -> bool:
    was_just_said = any(is_near(at, now, GAP) for at in [*times_said(state), *store.announcement_times(store.OPENER_KIND)])
    return was_just_said or is_still_ahead(state.get(HUSHED, 0), now, NOT_NOW)


def has_room(state: dict, now: datetime) -> bool:
    settings = settings_of(state)
    return settings["enabled"] and WAITING not in state and said_on(state, now.date()) < settings["a_day"] and not is_resting(state, now)


def is_a_bad_moment(config: dict, now: datetime) -> bool:
    if job_gate.quiet_now(config.get("jobs") or {}, now) or reply_wait.is_replying() or check_in_run.reason_to_hold(now):
        return True
    return any(job["state"][check_in_run.WAITING]["phase"] == check_in_run.READY for _, job in check_in_run.active())


def may_say(state: dict, topic: str, now: datetime) -> bool:
    if is_still_ahead(state.get(RESTING, {}).get(topic, 0), now, DISMISSED_REST):
        return False
    return not any(item["topic"] == topic and is_near(item["at"], now, SAME_TOPIC_GAP) for item in state.get(SAID, []))


def last_said(state: dict, topic: str) -> float:
    return max((item["at"] for item in state.get(SAID, []) if item["topic"] == topic), default=0.0)


def signals_to_use(state: dict, config: dict, now: datetime) -> list[opener_signals.Signal]:
    fitting = [signal for signal in opener_signals.current(config, now) if may_say(state, signal.topic, now)]
    return sorted(fitting, key=lambda signal: last_said(state, signal.topic))


def sounds_like_a_hard_time(config: dict, now: datetime) -> bool:
    if follow_ups.is_a_quiet_time(now) or is_soon_after_a_crisis(now) or mood_notes.gentle_note(now):
        return True
    lately = bad_time.read_lately(config, now, unread_time.of_this_turn.get())
    return lately is None or bad_time.is_known(lately, [], config, now)


def is_cleared_by_the_home_model(config: dict, services: Services, now: datetime) -> bool:
    if bad_time.read_lately(config, now) == []:
        return True
    return not services.gate.refusal(now, explicit_timed=True) \
        and bad_time.is_ruled_out(config, "", [], [], seconds=bad_time.SECONDS_AFTER_A_REPLY, now=now)


def written_by_the_model(signal: opener_signals.Signal, said: list[list[str]], services: Services, now: datetime) -> str:
    if services.main_is_remote or services.gate.refusal(now, explicit_timed=True):
        return ""
    guard = engine_guard.Guard(time.monotonic() + WRITING_SECONDS, engine_guard.outside_work.is_busy)
    try:
        with engine_guard.guarded(guard):
            written = services.complete(opener_words.prompt_for(signal))
    except (OSError, RuntimeError, ValueError, engine_guard.TurnStopped) as error:
        log.info("no opener was written (%s)", type(error).__name__)
        return ""
    return opener_words.checked_line(written, signal, said)


def something_new(signals: list[opener_signals.Signal], said: list[list[str]], services: Services, now: datetime) -> tuple[opener_signals.Signal, str] | None:
    for signal in signals:
        if line := opener_words.own_line(signal, said):
            return signal, line
    for signal in signals[:MOST_WRITTEN]:
        if line := written_by_the_model(signal, said, services, now):
            return signal, line
    return None


def due(now: datetime) -> bool:
    if is_still_ahead(_next_look["at"], now, LOOK_AGAIN) or not has_room(load(), now):
        return False
    look_again_after(LOOK_EVERY, now)
    return True


def look_again_after(wait: timedelta, now: datetime) -> None:
    _next_look["at"] = (now + wait).timestamp()


def look(services: Services, config: dict, now: datetime) -> None:
    if not _looking.acquire(blocking=False):
        return
    try:
        state, began = load(), time.monotonic()
        if not has_room(state, now) or is_a_bad_moment(config, now):
            return
        signals = signals_to_use(state, config, now)
        if not signals:
            return
        found = None if sounds_like_a_hard_time(config, now) else something_new(signals, [item["marks"] for item in state.get(SAID, [])], services, now)
        if found is None or not is_cleared_by_the_home_model(config, services, now):
            return look_again_after(LOOK_AGAIN, now)
        say(*found, services.send, config, now + timedelta(seconds=time.monotonic() - began))
    finally:
        _looking.release()


def say(signal: opener_signals.Signal, line: str, send, config: dict, now: datetime) -> None:
    marks = opener_words.fingerprint(line, signal.subject)
    is_held = is_a_bad_moment(config, now)
    with _lock:
        is_held = is_held or reply_wait.is_replying() or sounds_like_a_hard_time(config, now)
        state = load()
        said = state.get(SAID, [])
        if is_held or not has_room(state, now) or not may_say(state, signal.topic, now) \
                or not opener_words.is_new(marks, [item["marks"] for item in said]):
            return
        opener_id = len(said) + 1
        state[SAID] = [*said, {"at": now.timestamp(), "topic": signal.topic, "marks": marks}]
        state[WAITING] = {"id": opener_id, "topic": signal.topic, "text": line, "until": (now + WAITS).timestamp()}
        save(state)
        _card["may_be_open"] = True
        if send(TITLE, MESSAGE, actions=[button(START), button(DISMISS)], category=notify.ARTY) == notify.NOT_DELIVERED:
            let_go(opener_id)


def button(action: str) -> dict:
    return {"label": action.capitalize(), "url": "", "callback": f"o:{action}"}


def let_go(opener_id: int) -> None:
    with _lock:
        state = load()
        if state.get(WAITING, {}).get("id") == opener_id:
            del state[WAITING]
            save(state)
            close_the_entry()


def take_back() -> None:
    with _lock:
        state = load()
        if waiting := state.pop(WAITING, None):
            close_the_entry()
            save({**state, TAKEN_BACK: waiting["until"]})


def when_free(work) -> None:
    if not _lock.acquire(blocking=False):
        told_words.beside_the_turn(work)
        return
    try:
        work()
    finally:
        _lock.release()


def was_taken_back(now: datetime) -> bool:
    return is_still_ahead(load().get(TAKEN_BACK, 0), now, WAITS)


def close_a_card_left_behind() -> None:
    with _lock:
        if _card["may_be_open"] and WAITING not in load():
            close_the_entry()
            _card["may_be_open"] = False


def expire(now: datetime) -> None:
    close_a_card_left_behind()
    waiting = load().get(WAITING)
    if waiting and not is_still_ahead(waiting["until"], now, WAITS):
        let_go(waiting["id"])
    elif waiting and not reply_wait.is_replying() and sounds_like_a_hard_time(connections.load_config(), now):
        take_back()


def waiting_one(state: dict, opener_id: int | None, now: datetime) -> dict:
    waiting = state.get(WAITING)
    if waiting is None or opener_id not in (None, waiting["id"]) or not is_still_ahead(waiting["until"], now, WAITS):
        raise NoLongerWaiting
    return waiting


def is_waiting(now: datetime) -> bool:
    waiting = load().get(WAITING)
    return waiting is not None and is_still_ahead(waiting["until"], now, WAITS)


def start(opener_id: int | None, now: datetime) -> dict:
    with _lock:
        state = load()
        waiting = waiting_one(state, opener_id, now)
        if sounds_like_a_hard_time(connections.load_config(), now):
            take_back()
            raise NoLongerWaiting
        del state[WAITING]
        state[CHAT] = {"topic": waiting["topic"], "opening": check_in_run.opening_mark(waiting["text"])}
        save(state)
        close_the_entry()
    return {"id": waiting["id"], "chat_id": CHAT_ID.format(id=waiting["id"], token=secrets.token_hex(TOKEN_BYTES)), "opening": waiting["text"]}


def rest(state: dict, topic: str, now: datetime) -> None:
    state[RESTING] = {**state.get(RESTING, {}), topic: (now + DISMISSED_REST).timestamp()}


def dismiss(opener_id: int | None, now: datetime) -> None:
    with _lock:
        state = load()
        rest(state, waiting_one(state, opener_id, now)["topic"], now)
        del state[WAITING]
        save(state)
        close_the_entry()


def hush(now: datetime) -> None:
    with _lock:
        state = load()
        state[HUSHED] = (now + NOT_NOW).timestamp()
        if waiting := state.pop(WAITING, None):
            rest(state, waiting["topic"], now)
            close_the_entry()
        save(state)


def opened_by(reply_before: str) -> bool:
    return bool(reply_before) and load().get(CHAT, {}).get("opening") == check_in_run.opening_mark(reply_before)


def dismiss_the_open_one(now: datetime) -> None:
    with _lock:
        state = load()
        rest(state, state[CHAT]["topic"], now)
        save(state)


def shown_waiting(state: dict, now: datetime) -> dict | None:
    waiting = state.get(WAITING)
    if not waiting or not is_still_ahead(waiting["until"], now, WAITS) or sounds_like_a_hard_time(connections.load_config(), now):
        return None
    return {"id": waiting["id"], "title": TITLE, "until": waiting["until"]}


def public(now: datetime) -> dict:
    state = load()
    hushed = state.get(HUSHED, 0)
    return {**settings_of(state), "most_a_day": MOST_A_DAY, "said_today": said_on(state, now.date()),
            "not_now_until": hushed if is_still_ahead(hushed, now, NOT_NOW) else None,
            "waiting": shown_waiting(state, now)}


def is_alone(body) -> bool:
    if not isinstance(body, dict) or set(body) != {"alone"} or not isinstance(body["alone"], bool):
        raise SpecProblem(BAD_START)
    return body["alone"]


def answer_for_one(opener_id: int, step: str, body, now: datetime) -> tuple[int, dict] | None:
    if step == START:
        if not is_alone(body):
            return 409, {"error": {"message": NOT_ALONE}}
        return 200, start(opener_id, now)
    if step == DISMISS:
        dismiss(opener_id, now)
        return 200, public(now)
    return None


def answer(method: str, rest_of_path: list[str], body, now: datetime | None = None) -> tuple[int, dict] | None:
    now = now or datetime.now()
    try:
        if not rest_of_path and method in ("GET", "PUT"):
            if method == "PUT":
                change_settings(body)
            return 200, public(now)
        if method == "POST" and rest_of_path == [HUSH]:
            hush(now)
            return 200, public(now)
        if method == "POST" and len(rest_of_path) == 2 and rest_of_path[0].isdecimal():
            return answer_for_one(int(rest_of_path[0]), rest_of_path[1], body, now)
    except NoLongerWaiting:
        return 409, {"error": {"message": NOT_WAITING}}
    except SpecProblem as problem:
        return 400, {"error": {"message": str(problem)}}
    return None
