import hashlib
import json
import logging
import secrets
import threading
import time
from datetime import datetime, timedelta

import archive
import check_in_apps
import check_in_spec
import check_in_words
import engine_guard
import jobs
import notify
import quiet_hours
import store
import timing
from archive import message_text
from digest_spec import SpecProblem
from job_types import Services

log = logging.getLogger("brain.check_ins")

READY, PAST_DUE = "ready", "past_due"
OFF, QUIET, BUSY, NOT_SENT, NOT_ANSWERED, DECLINED = "off", "quiet_hours", "busy", "not_sent", "not_answered", "declined"
WAITING, MISSED, SLOW, CALM, QUESTION, CHAT, TOLD_NO_CALL = "waiting", "missed", "slow", "calm", "question", "chat", "told_no_call"
LATEST_START_SECONDS = 3 * 60
MISSES_BEFORE_ASKING = 3
SLOW_GAP = timedelta(days=7)
SETTLE_SECONDS = 20
CLAIM_SECONDS = 2 * 60
LOOK_AGAIN_SECONDS = 5 * 60
WRITING_SECONDS = 60
CHAT_LASTS_SECONDS = 12 * 3600
CHAT_ID = "check-in-{id}-{token}"
TOKEN_BYTES = 8

READY_TITLE, READY_MESSAGE = "Your check-in is ready", "Open it to talk, or say \"start my check-in\" or \"skip my check-in\"."
NO_CALL_MESSAGE = " None of your apps can take a call yet, so check-ins come as a message."
PAST_TITLE, PAST_MESSAGE = "A check-in is past due", "Say \"start my check-in\" or \"skip my check-in\" whenever you like."
SEVERAL_TITLE, SEVERAL_MESSAGE = "{count} check-ins are past due", "Say \"list my check-ins\", then start or skip one by its number."
SEVERAL_ASK = " You missed one of them three times, so it comes once a week until you answer: shall I go on with it?"
ASK_TITLE = "Shall I go on checking in?"
ASK_MESSAGE = ("You missed the last three, so I'll only ask once a week until you answer. Start this one, say \"go on with my check-ins\", or "
               "pause or delete it.")
DONE_TITLE, DONE_MESSAGE = "Check-in", "Nothing is waiting for you here any more."
START, SKIP, OPEN = "start", "skip", "open"
SEVERAL = 0

NO_SUCH_CHECK_IN = "There is no check-in #{id}."
IS_PAUSED = "Check-in #{id} is paused, so resume it first."
HAS_NO_TIME = "Check-in #{id} has no time I can work out. Give it one first, for example \"move check-in {id} to every evening at 8\"."

_lock = threading.RLock()
_telling = threading.Lock()


class NoLongerWaiting(Exception):
    pass


def rows() -> list[tuple[dict, dict]]:
    return [(row, job) for row, job in jobs.job_rows() if job["kind"] == jobs.CHECK_IN]


def find(check_in_id: int) -> tuple[dict, dict] | None:
    return next(((row, job) for row, job in rows() if row["id"] == check_in_id), None)


def found(check_in_id: int) -> tuple[dict, dict]:
    pair = find(check_in_id)
    if pair is None:
        raise LookupError(NO_SUCH_CHECK_IN.format(id=check_in_id))
    return pair


def is_one(schedule: dict) -> bool:
    job = jobs.job_of(schedule)
    return job is not None and job["kind"] == jobs.CHECK_IN


def save(check_in_id: int, job: dict, state: dict) -> None:
    store.save_job(check_in_id, {**job, "state": state})


def time_after(row: dict, moment: datetime) -> datetime | None:
    try:
        return timing.next_run(row["cron"] or "", moment)
    except ValueError:
        return None


def is_on(row: dict) -> bool:
    return bool(row["enabled"] and row["next_run"])


def following(cron: str, moment: datetime, is_slow: bool) -> datetime:
    return timing.next_run(cron, moment + SLOW_GAP - timedelta(minutes=1) if is_slow else moment)


def newest_due(cron: str, due: datetime, now: datetime, is_slow: bool) -> tuple[datetime, datetime]:
    upcoming = following(cron, due, is_slow)
    while upcoming <= now:
        due, upcoming = upcoming, following(cron, upcoming, is_slow)
    return due, upcoming


def button(check_in_id: int, action: str) -> dict:
    return {"label": action.capitalize(), "url": "", "callback": f"c:{check_in_id}:{action}"}


def is_quiet(now: datetime) -> bool:
    return bool(quiet_hours.public(now.astimezone())["quiet_now"])


def reason_to_hold(now: datetime) -> str:
    if is_quiet(now):
        return QUIET
    return BUSY if check_in_apps.is_busy(now) else ""


def claim_mark(now: datetime) -> dict:
    return {"claimed": now.timestamp(), "after": store.latest_announcement_id()}


def made_past_due(row: dict, state: dict, why: str, now: datetime, told: bool) -> tuple[dict, dict]:
    waiting = {**state[WAITING], "phase": PAST_DUE, "why": why, "since": now.timestamp(), "told": told, "claimed": None}
    state = {**state, WAITING: waiting}
    if why in (OFF, DECLINED):
        return state if why == OFF or state.get(SLOW) else {**state, MISSED: 0}, {}
    state[MISSED] = state.get(MISSED, 0) + 1
    if state[MISSED] >= MISSES_BEFORE_ASKING and not state.get(SLOW):
        state[SLOW] = True
        waiting["asks"] = True
        return state, {"next_run": following(row["cron"], datetime.fromtimestamp(waiting["due"]), True).timestamp()}
    return state, {}


def entry_words(waiting: dict) -> tuple[str, str]:
    return (ASK_TITLE, ASK_MESSAGE) if waiting.get("asks") else (PAST_TITLE, PAST_MESSAGE)


def is_still_due(row: dict, schedule: dict) -> bool:
    return is_on(row) and (row["created"], row["next_run"]) == (schedule["created"], schedule["next_run"])


def switch_off(check_in_id: int) -> None:
    log.warning("check-in %s has no next time that can be worked out; switched off", check_in_id)
    store.update_schedule(check_in_id, enabled=0, next_run=None)


def fire(schedule: dict, services: Services, now: datetime) -> None:
    held = reason_to_hold(now)
    with _lock:
        pair = find(schedule["id"])
        if pair is None or not is_still_due(pair[0], schedule):
            return
        row, job = pair
        state = dict(job.get("state", {}))
        if time_after(row, now) is None:
            return switch_off(row["id"])
        due, upcoming = newest_due(row["cron"], datetime.fromtimestamp(row["next_run"]), now, bool(state.get(SLOW)))
        timed = {"next_run": upcoming.timestamp(), "last_run": now.timestamp()}
        why = OFF if (now - due).total_seconds() > LATEST_START_SECONDS else held
        wants_a_call = job["spec"]["way"] == check_in_spec.CALL
        is_a_call = wants_a_call and check_in_apps.apps.can_ring(now)
        says_no_call = wants_a_call and not is_a_call and not state.get(TOLD_NO_CALL) and not why
        state.pop(QUESTION, None)
        state[WAITING] = {"due": due.timestamp(), "phase": READY, "way": check_in_spec.CALL if is_a_call else check_in_spec.MESSAGE,
                          "until": now.timestamp() + job["spec"]["wait_minutes"] * 60, "told": True, **claim_mark(now)}
        if says_no_call:
            state[TOLD_NO_CALL] = True
        if why:
            state, slowed = made_past_due(row, state, why, now, told=False)
            timed |= slowed
        if not store.swap_jobs([(row, {**job, "state": state}, timed)]):
            return
    if not why:
        send_ready(row["id"], due, services.send, now, says_no_call)
        write_the_question(row["id"], due, services, now)


def send_ready(check_in_id: int, due: datetime, send, now: datetime, says_no_call: bool) -> None:
    sent = send(READY_TITLE, READY_MESSAGE + (NO_CALL_MESSAGE if says_no_call else ""),
                actions=[button(check_in_id, START), button(check_in_id, SKIP)], category=notify.ARTY)
    if sent == notify.HELD_FOR_QUIET_HOURS:
        no_answer(check_in_id, due.timestamp(), QUIET, now)
    elif sent == notify.NOT_DELIVERED:
        no_answer(check_in_id, due.timestamp(), NOT_SENT, now, told=False)
    else:
        note_on([({"id": check_in_id}, {"due": due.timestamp()})], claimed=None)


def is_waiting_for(state: dict, due: float | None) -> bool:
    waiting = state.get(WAITING)
    return waiting is not None and (due is None or waiting["due"] == due)


def no_answer(check_in_id: int, due: float | None, why: str, now: datetime, told: bool = True) -> None:
    with _lock:
        pair = find(check_in_id)
        if pair is None:
            return
        row, job = pair
        state = dict(job.get("state", {}))
        if not is_waiting_for(state, due) or state[WAITING]["phase"] != READY:
            return
        state, slowed = made_past_due(row, state, why, now, told)
        state[WAITING]["told"] = told and not state[WAITING].get("asks")
        store.update_schedule(check_in_id, job=json.dumps({**job, "state": state}), **slowed)
        if told:
            store.reword_check_in(check_in_id, *entry_words(state[WAITING]))


def write_the_question(check_in_id: int, due: datetime, services: Services, now: datetime) -> None:
    pair = find(check_in_id)
    if pair is None:
        return
    about, state = pair[1]["spec"]["about"], pair[1].get("state", {})
    if check_in_words.needs_no_model(about) or state.get(CALM) or services.main_is_remote or services.gate.refusal(now, explicit_timed=True):
        return
    guard = engine_guard.Guard(time.monotonic() + WRITING_SECONDS, engine_guard.outside_work.is_busy)
    try:
        with engine_guard.guarded(guard):
            written = services.complete(check_in_words.question_prompt(about))
    except (OSError, RuntimeError, ValueError, engine_guard.TurnStopped) as error:
        log.info("a check-in goes on without a written question (%s)", type(error).__name__)
        return
    question = check_in_words.checked_question(written, about)
    with _lock:
        latest = find(check_in_id)
        if question and latest is not None and is_waiting_for(latest[1].get("state", {}), due.timestamp()) \
                and latest[1]["spec"]["about"] == about:
            save(check_in_id, latest[1], {**latest[1]["state"], QUESTION: question})


def active() -> list[tuple[dict, dict]]:
    return [(row, job) for row, job in rows() if is_on(row) and job.get("state", {}).get(WAITING)]


def untold(now: datetime) -> list[tuple[dict, dict]]:
    settled = now.timestamp() - SETTLE_SECONDS
    return [(row, job["state"][WAITING]) for row, job in active()
            if job["state"][WAITING]["phase"] == PAST_DUE and not job["state"][WAITING]["told"] and job["state"][WAITING]["since"] <= settled
            and not job["state"][WAITING].get("claimed")
            and job["state"][WAITING].get("look_at", 0) <= now.timestamp()]


def take_over_what_was_left(now: datetime) -> None:
    for row, job in active():
        waiting = job["state"][WAITING]
        if not waiting.get("claimed") or now.timestamp() - waiting["claimed"] < CLAIM_SECONDS:
            continue
        is_ready = waiting["phase"] == READY
        if store.is_announced_after(waiting["after"], (row["id"],) if is_ready else (row["id"], SEVERAL)):
            note_on([(row, waiting)], claimed=None, told=True)
        elif is_ready:
            no_answer(row["id"], waiting["due"], OFF, now, told=False)
        else:
            note_on([(row, waiting)], claimed=None)


def claim_all(entries: list[tuple[dict, dict]], now: datetime) -> bool:
    mark = claim_mark(now)
    jobs_read = [(row, jobs.job_of(row), waiting) for row, waiting in entries]
    return store.swap_jobs([(row, {**job, "state": {**job["state"], WAITING: {**waiting, **mark}}}, {}) for row, job, waiting in jobs_read])


def time_out(now: datetime) -> None:
    for row, job in active():
        waiting = job["state"][WAITING]
        if waiting["phase"] == READY and waiting["until"] <= now.timestamp():
            no_answer(row["id"], waiting["due"], NOT_ANSWERED, now)


def note_on(entries: list[tuple[dict, dict]], **changes) -> None:
    with _lock:
        for row, waiting in entries:
            pair = find(row["id"])
            if pair is not None and is_waiting_for(pair[1].get("state", {}), waiting["due"]):
                state = pair[1]["state"]
                save(row["id"], pair[1], {**state, WAITING: {**state[WAITING], **changes}})


def tell_past_due(now: datetime, send=None) -> None:
    if not _telling.acquire(blocking=False):
        return
    try:
        entries = untold(now)
        if not entries:
            return
        if reason_to_hold(now):
            return note_on(entries, look_at=now.timestamp() + LOOK_AGAIN_SECONDS)
        if not claim_all(entries, now):
            return
        sent = (send or notify.send)(*words_for(entries), actions=buttons_for(entries), category=notify.ARTY)
        note_on(entries, claimed=None, told=sent != notify.NOT_DELIVERED)
    finally:
        _telling.release()


def words_for(entries: list[tuple[dict, dict]]) -> tuple[str, str]:
    if len(entries) == 1:
        return entry_words(entries[0][1])
    asks = any(waiting.get("asks") for _, waiting in entries)
    return SEVERAL_TITLE.format(count=len(entries)), SEVERAL_MESSAGE + (SEVERAL_ASK if asks else "")


def buttons_for(entries: list[tuple[dict, dict]]) -> list[dict]:
    if len(entries) > 1:
        return [button(SEVERAL, OPEN)]
    return [button(entries[0][0]["id"], START), button(entries[0][0]["id"], SKIP)]


def sweep(now: datetime, start=None) -> None:
    take_over_what_was_left(now)
    time_out(now)
    if untold(now):
        (start or run_here)(tell_past_due, "check-ins", now)


def run_here(work, name: str, *rest) -> None:
    work(*rest)


def back_to_normal(row: dict, state: dict, now: datetime) -> dict:
    if state.get(SLOW) and (upcoming := time_after(row, now)):
        store.update_schedule(row["id"], next_run=upcoming.timestamp())
    return {key: value for key, value in state.items() if key not in (SLOW, MISSED)}


def leave_out_the_one_about_to_come(row: dict, job: dict, now: datetime) -> None:
    upcoming = time_after(row, now)
    if upcoming and upcoming - now <= timedelta(minutes=job["spec"]["wait_minutes"]) and (one_after := time_after(row, upcoming)):
        store.update_schedule(row["id"], next_run=one_after.timestamp())


def opening_mark(opening: str) -> str:
    return hashlib.sha256(" ".join(opening.split()).encode()).hexdigest()


def close_the_entry(check_in_id: int) -> None:
    store.reword_check_in(check_in_id, DONE_TITLE, DONE_MESSAGE, is_over=True)
    left = sum(1 for _, job in active() if job["state"][WAITING]["phase"] == PAST_DUE)
    if left:
        store.reword_check_in(SEVERAL, SEVERAL_TITLE.format(count=left) if left > 1 else PAST_TITLE, SEVERAL_MESSAGE)
    else:
        store.reword_check_in(SEVERAL, DONE_TITLE, DONE_MESSAGE, is_over=True)


def begin(check_in_id: int, now: datetime, is_rung: bool = False, due: float | None = None, chat_key: str = "", main_is_remote: bool = False) -> dict:
    row, job = found(check_in_id)
    if not is_on(row):
        raise SpecProblem(IS_PAUSED.format(id=check_in_id))
    state = job.get("state", {})
    spec = {**job["spec"], "own": []} if main_is_remote else job["spec"]
    opening = check_in_words.opening(spec, now, bool(state.get(CALM)), is_rung, state.get(QUESTION, ""))
    chat_id = CHAT_ID.format(id=check_in_id, token=secrets.token_hex(TOKEN_BYTES))
    with _lock:
        row, job = found(check_in_id)
        state = dict(job.get("state", {}))
        if due is not None and not is_waiting_for(state, due):
            raise NoLongerWaiting
        state.pop(WAITING, None)
        state.pop(QUESTION, None)
        state = back_to_normal(row, state, now)
        state[CHAT] = {"key": chat_key or archive.chat_key(chat_id), "opening": opening_mark(opening), "at": now.timestamp(), "is_rung": is_rung, "is_hard": False,
                       "before_the_answer": int(is_rung and not check_in_words.is_usual(job["spec"]["about"]))}
        save(check_in_id, job, state)
        leave_out_the_one_about_to_come(row, job, now)
        close_the_entry(check_in_id)
    return {"id": check_in_id, "chat_id": chat_id, "opening": opening}


def skip(check_in_id: int, due: float | None = None) -> bool:
    with _lock:
        row, job = found(check_in_id)
        state = dict(job.get("state", {}))
        if not is_waiting_for(state, due):
            return False
        del state[WAITING]
        state.pop(QUESTION, None)
        if not state.get(SLOW):
            state.pop(MISSED, None)
        save(check_in_id, job, state)
        close_the_entry(check_in_id)
    return True


def go_on(check_in_id: int, now: datetime) -> None:
    with _lock:
        row, job = found(check_in_id)
        state = back_to_normal(row, dict(job.get("state", {})), now)
        if state.get(WAITING, {}).get("asks"):
            state[WAITING] = {key: value for key, value in state[WAITING].items() if key != "asks"}
            store.reword_check_in(check_in_id, *entry_words(state[WAITING]))
        save(check_in_id, job, state)


def started_in(key: str, messages: list, now: datetime) -> tuple[dict, dict] | None:
    openings = {opening_mark(message_text(message)) for message in messages if message.get("role") == "assistant"}
    talks = [(row, job, job["state"][CHAT]) for row, job in rows() if job.get("state", {}).get(CHAT)]
    recent = [talk for talk in talks if 0 <= now.timestamp() - talk[2]["at"] < CHAT_LASTS_SECONDS]
    same_chat = [talk for talk in recent if key and talk[2]["key"] == key]
    same_words = [talk for talk in recent if talk[2]["opening"] in openings]
    found_talks = same_chat or same_words
    return max(found_talks, key=lambda talk: talk[2]["at"])[:2] if found_talks else None


def heard(said: str, messages: list, now: datetime, keeps_the_mood: bool = True) -> str:
    key = archive.current_chat.get()
    with _lock:
        pair = started_in(key, messages, now)
        if pair is None:
            return ""
        row, job = pair
        chat = job["state"][CHAT]
        before, is_a_reply = chat.get("before_the_answer", -1), not said.rstrip().endswith("?")
        is_the_answer = is_a_reply and before == 0
        is_hard = chat["is_hard"] or check_in_words.says_it_is_hard(said, is_the_answer)
        is_unsure = chat.get("is_unsure", False) or check_in_words.is_unsure(said, is_the_answer)
        if keeps_the_mood:
            chat = {**chat, "key": key or chat["key"], "is_hard": is_hard, "is_unsure": is_unsure, "before_the_answer": before - is_a_reply}
            save(row["id"], job, {**job["state"], CALM: is_hard or is_unsure, CHAT: chat})
        return check_in_words.note(job["spec"], is_hard, chat["is_rung"])


def was_told_no_call(check_in_id: int) -> None:
    with _lock:
        _, job = found(check_in_id)
        save(check_in_id, job, {**job.get("state", {}), TOLD_NO_CALL: True})


def settle(check_in_id: int, spec: dict, timed: dict) -> None:
    with _lock:
        row, job = found(check_in_id)
        state = {key: value for key, value in job.get("state", {}).items() if key != QUESTION and not (timed and key in (SLOW, MISSED))}
        if timed:
            store.update_schedule(check_in_id, **timed)
        save(check_in_id, {**job, "spec": spec}, state)


def without_an_entry(check_in_id: int) -> None:
    row, job = found(check_in_id)
    save(check_in_id, job, {key: value for key, value in job.get("state", {}).items() if key not in (WAITING, QUESTION, SLOW, MISSED)})
    close_the_entry(check_in_id)


def pause(check_in_id: int) -> None:
    with _lock:
        without_an_entry(check_in_id)
        store.update_schedule(check_in_id, enabled=0)


def resume(check_in_id: int, now: datetime) -> None:
    with _lock:
        row, _ = found(check_in_id)
        if is_on(row):
            return
        upcoming = time_after(row, now)
        if upcoming is None:
            raise SpecProblem(HAS_NO_TIME.format(id=check_in_id))
        without_an_entry(check_in_id)
        store.update_schedule(check_in_id, enabled=store.ON_UNSEEN_BY_OLDER_BRAINS, next_run=upcoming.timestamp())


def remove(check_in_id: int) -> None:
    with _lock:
        without_an_entry(check_in_id)
        jobs.delete(check_in_id)
