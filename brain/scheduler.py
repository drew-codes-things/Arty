import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path

import briefing
import chat_only
import check_in_run
import connections
import content_rules
import date_gap
import desktop_look
import email_watch
import engine_guard
import expiry
import group_memory
import gpu_queue
import helper_jobs
import inbox_tidy
import jobs
import lectures
import media
import memory_tidy
import mood_notes
import notify
import openers
import owner_watchers
import quiet_hours
import reply_wait
import secret_scrub
import share_links
import shopping
import store
import style
import timing
import turn_limits
import watchers
import web_pages
import weekly_recap

from archive import archive_turn
from job_gate import GpuGate
from job_types import Services
from reply_rules import APP_NOTES
from schedules import send_reminder, guarded, due_schedules_now, send_calendar_and_deadline_reminders
from connections import complete_text, complete_without_thinking
from memory_facts import drop_learned, memory_hub
from prompting import local_zone

log = logging.getLogger("brain")


SCHEDULER_TICK_SECONDS = 30
MISSED_RETRY_SECONDS = (30, 60, 120, 300, 600, 1800)


def gather_writing() -> tuple[list[str], list[str]]:
    """The user's own writing, for style.py: their messages from the archive (every app) and their LinkedIn
    posts (read in the desktop browser; skipped if it isn't signed in)."""
    config = connections.load_config()
    messages = []
    for path in sorted(Path(config["conversations_dir"]).glob("*.jsonl")):
        for line in path.read_text().splitlines():
            try:
                messages.append(APP_NOTES.sub("", str(json.loads(line).get("user") or "")).strip())
            except ValueError:
                continue
    connections.hub.refresh()
    posts_text = connections.hub.call("workspace__linkedin_posts", {"profile": "me", "max_posts": style.MAX_POSTS})
    posts = [] if posts_text.startswith(("BLOCKED", "browser error", "unknown tool", "tool error")) else style.split_posts(posts_text)
    return messages, posts


STYLE_RETRY_SECONDS = 24 * 3600
STYLE_STARTUP_GRACE_SECONDS = 300  # let the tool servers finish starting (they restart with the brain on a deploy)
_style_attempt = {"time": time.time() - STYLE_RETRY_SECONDS + STYLE_STARTUP_GRACE_SECONDS}


def start_background(work, name: str, *args):
    threading.Thread(target=engine_guard.run_background, args=(turn_limits.carrying(work), *args), name=name, daemon=True).start()


def zone_if_missed(schedule: dict, now: datetime):
    due = schedule.get("next_run")
    if schedule["cron"] or not due or not date_gap.is_long_overdue(float(due), now.timestamp()):
        return None
    zone = local_zone(connections.load_config())
    return zone if date_gap.missed_its_day(float(due), now.timestamp(), zone) else None


def late_reminder(schedule: dict, zone) -> dict:
    return {**schedule, "message": date_gap.late_reminder(schedule["message"], float(schedule["next_run"]), zone)}


def is_waiting_to_tell_again(schedule: dict, now: datetime) -> bool:
    attempts = schedule.get("attempts") or 0
    if schedule["cron"] or schedule.get("message") or not attempts or not schedule.get("last_run"):
        return False
    gap = MISSED_RETRY_SECONDS[min(attempts, len(MISSED_RETRY_SECONDS)) - 1]
    return now.timestamp() - float(schedule["last_run"]) < gap


def keep_until_told(schedule: dict):
    attempts = (schedule.get("attempts") or 0) + 1
    if attempts > len(MISSED_RETRY_SECONDS):
        log.error("schedule %s missed its day and the owner couldn't be told after %d tries; giving up", schedule["id"], attempts)
        return
    log.warning("schedule %s missed its day but the owner couldn't be told (%s); kept to try again", schedule["id"],
                notify.NOT_DELIVERED)
    store.update_schedule(schedule["id"], enabled=1, next_run=schedule["next_run"], attempts=attempts)


def tell_missed(schedule: dict, zone):
    sent = notify.send(date_gap.MISSED_TITLE, date_gap.missed_message(schedule["title"], float(schedule["next_run"]), zone),
                       category=notify.ARTY)
    if sent == notify.NOT_DELIVERED:
        keep_until_told(schedule)
        return
    log.info("schedule %s was due on a day that has passed, so it wasn't run; asked about rescheduling", schedule["id"])


def next_time(schedule: dict, now: datetime) -> float:
    is_on_the_owners_clock = not jobs.job_of(schedule) and not weekly_recap.is_recap(schedule)
    zone = local_zone(connections.load_config()) if is_on_the_owners_clock else None
    due = schedule["next_run"] if schedule.get("next_run") else now.timestamp()
    return timing.following_moment(schedule["cron"], due, now.timestamp(), zone)


def needs_a_model(schedule: dict) -> bool:
    job = jobs.job_of(schedule)
    is_done_by_code = schedule.get("message") or weekly_recap.is_recap(schedule) or job and job["kind"] in (*jobs.WATCHER_KINDS, jobs.INBOX_TIDY)
    return not is_done_by_code


def waits_for_a_model(schedule: dict) -> bool:
    why = chat_only.why_jobs_wait() if needs_a_model(schedule) else None
    if why:
        chat_only.tell_a_job_waits(f"schedule {schedule['id']}", schedule["title"], why)
    return bool(why)


def unless_chat_only(start):
    if chat_only.why_jobs_wait() is None:
        start()


def run_schedule(schedule: dict, now: datetime):
    if is_waiting_to_tell_again(schedule, now) or waits_for_a_model(schedule):
        return
    if check_in_run.is_one(schedule):
        start_background(run_check_in, "check-in", schedule, now)
        return
    # Move it on before acting, so a failure below can't make it fire again every tick.
    if schedule["cron"]:
        try:
            following = next_time(schedule, now)
        except ValueError as error:
            log.warning("schedule %s can't run again (%s); switched off", schedule["id"], error)
            store.update_schedule(schedule["id"], enabled=0, next_run=None, last_run=now.timestamp())
            following = None
        if following is not None:
            store.update_schedule(schedule["id"], next_run=following, last_run=now.timestamp())
    else:
        store.update_schedule(schedule["id"], enabled=0, next_run=None, last_run=now.timestamp())
    missed_zone = zone_if_missed(schedule, now)
    if schedule.get("message"):
        # A plain reminder: send the exact text, no model needed (and nothing to get wrong).
        reminder = late_reminder(schedule, missed_zone) if missed_zone else schedule
        reply_wait.deliver_after_the_reply(send_reminder, reminder, now, name="reminder")
        return
    if missed_zone:
        tell_missed(schedule, missed_zone)
        return
    if weekly_recap.is_recap(schedule):
        start_background(send_weekly_recap, "weekly-recap")
        return
    if jobs.job_of(schedule):
        start_background(run_job, "job", schedule, now)
        return
    if kind := briefing.kind_of(schedule["instructions"]):
        # Built by code from the real data (the model made up placeholder events); in the background.
        start_background(run_briefing, "briefing", schedule, kind)
        return
    try:
        created = gpu_queue.add_task(schedule["title"], schedule["instructions"], store.SCHEDULED_SOURCE, schedule_id=schedule["id"],
                                     shown_title=schedule.get("shown_title") or "")
    except gpu_queue.NotQueued as refused:
        log.warning("schedule %s didn't run: %s", schedule["id"], refused)
        notify.send(f"Not run: {schedule['title']}", str(refused), category=notify.TASKS)
        return
    store.update_schedule(schedule["id"], last_task_id=created["id"])
    log.info("schedule %s queued task %s", schedule["id"], created["id"])


JOB_RESULT_CHARS = 60000


def job_tool_call(name: str, arguments: dict) -> str:
    if name == watchers.PAGE_TOOL:
        return shopping.fetch_tool_text(arguments, budget=web_pages.ReplyBudget(1))
    return connections.hub.call(name, arguments, limit=JOB_RESULT_CHARS)


def job_services(send=notify.send) -> Services:
    config = connections.load_config()
    settings = config.get("jobs") or {}
    if not connections.hub.routes:
        connections.hub.refresh()
    return Services(call_tool=job_tool_call,
                    complete=complete_without_thinking, send=send,
                    record_chat=lambda user_text, answer: archive_turn(config, user_text, answer, []),
                    settings=settings, gate=GpuGate.from_settings(settings), mailbox=inbox_tidy.connected(),
                    place=config.get("weather"), zone=local_zone(config), read_price=shopping.read_price,
                    main_is_remote=content_rules.is_remote(config.get("model", "")))


def run_job(schedule: dict, now: datetime):
    guarded(f"job {schedule['id']}",
            lambda: jobs.run(schedule, job_services(notify.send), now))


def run_check_in(schedule: dict, now: datetime):
    guarded(f"check-in {schedule['id']}", lambda: check_in_run.fire(schedule, job_services(notify.send), now))


def run_opener(now: datetime):
    guarded("opener", lambda: openers.look(job_services(notify.send), connections.load_config(), now))


def start_opener(now: datetime):
    openers.expire(now)
    if openers.due(now):
        start_background(run_opener, "opener", now)


def start_style_refresh():
    if style.due() and time.time() - _style_attempt["time"] > STYLE_RETRY_SECONDS and gpu_queue.upkeep.may_start("style"):
        # Weekly: relearn how the user writes, from what they've written since (in the background).
        _style_attempt["time"] = time.time()
        start_background(style.refresh, "style", gather_writing, complete_text)


def start_email_watch():
    if email_watch.due(connections.load_config().get("email_watch", {})):
        # In the background: reading Gmail and sorting it can take a minute, and reminders mustn't wait.
        start_background(email_watch.check_new, "email-watch", connections.hub.call, complete_without_thinking, notify.send)


def start_desktop_look():
    settings = connections.load_config().get("desktop_look", {})
    if desktop_look.due(settings) and gpu_queue.upkeep.may_start("desktop look"):
        start_background(desktop_look.tinker, "desktop-look", connections.hub.call, complete_text,
                         desktop_look.persona_of(settings))


_expiry_running = threading.Lock()


def check_expiry():
    if not _expiry_running.acquire(blocking=False):
        return
    try:
        for message in expiry.due_warnings(connections.load_config().get("expiry_watch", {})):
            notify.send("⌛ Expiring soon", message, category=notify.ARTY)
    except Exception:
        log.exception("expiry watch failed")
    finally:
        _expiry_running.release()


def start_expiry_check():
    threading.Thread(target=check_expiry, name="expiry", daemon=True).start()


def start_owner_watchers():
    config = connections.load_config()
    if owner_watchers.due(config):
        start_background(owner_watchers.run_due, "owner-watchers", config)


def tidy_completion(prompt: str) -> str:
    return complete_text(prompt, json_mode=True, think=False)


def start_memory_tidy():
    if memory_tidy.due(connections.load_config().get("memory_tidy", {})) and gpu_queue.upkeep.may_start("memory tidy"):
        start_background(memory_tidy.run_in_background, "memory-tidy", memory_hub, tidy_completion, drop_learned)


def scheduler_tick(now: datetime):
    for schedule in due_schedules_now(now):
        guarded(f"schedule {schedule['id']}", lambda schedule=schedule: run_schedule(schedule, now))
    guarded("check-ins", lambda: check_in_run.sweep(now, start_background))
    guarded("openers", lambda: unless_chat_only(lambda: start_opener(now)))
    guarded("calendar or deadline reminders", send_calendar_and_deadline_reminders)
    guarded("style refresh", lambda: unless_chat_only(start_style_refresh))
    guarded("email watch", lambda: unless_chat_only(start_email_watch))
    guarded("desktop look", lambda: unless_chat_only(start_desktop_look))
    guarded("expiry watch", start_expiry_check)
    guarded("memory tidy", lambda: unless_chat_only(start_memory_tidy))
    guarded("quiet hours summary", quiet_hours.deliver_summary)
    guarded("watchers", start_owner_watchers)
    guarded("share links", share_links.sweep)
    guarded("expired files", sweep_expired_files)
    guarded("old changes", store.forget_old_changes)
    guarded("group memory", group_memory.sweep)
    guarded("mood notes", mood_notes.sweep)
    guarded("tests", lambda: tick_tests(now))


def sweep_expired_files():
    lectures.keep_queued_recordings()
    media.cleanup()


def tick_tests(now: datetime):
    import tryouts

    tryouts.tick(now)


def scheduler_loop():
    while True:
        guarded("scheduler tick", lambda: scheduler_tick(datetime.now()))
        time.sleep(SCHEDULER_TICK_SECONDS)


def send_weekly_recap():
    weekly_recap.send_weekly_recap()


def run_briefing(schedule: dict, kind: str):
    with helper_jobs.running_schedule(jobs.NAMES[jobs.BRIEFING], schedule) as shown:
        if send_briefing(schedule["title"], kind):
            shown.outcome = helper_jobs.DONE


def send_briefing(title: str, kind: str) -> bool:
    return build_and_send_briefing(title, kind, notify.send)


def build_and_send_briefing(title: str, kind: str, send) -> bool:
    is_built = False
    try:
        if not connections.hub.routes:
            connections.hub.refresh()
        config = connections.load_config()
        text = briefing.build(kind, connections.hub.call, complete_without_thinking, config.get("weather"), None, local_zone(config))
        is_built = True
    except Exception as error:  # a broken briefing must still say something, never vanish
        log.exception("%s briefing failed", kind)
        text = f"I couldn't put your {kind} briefing together ({secret_scrub.error_text(error)})."
    send(title, text, category=notify.ARTY)
    return is_built
