import logging
import re
import time
from datetime import datetime

import chat_switch
import crisis
import crisis_turn
import memory_facts
import notify
import recall_left_out
import store
import timing

from archive import archive_records
from reply_rules import APP_NOTES

log = logging.getLogger("brain")

WEEK_SECONDS = 7 * 86400
ASKED_SHOWN = 60
FAILED_SHOWN = 15
LEARNED_SHOWN = 20
NOT_ASKED = ("[background task", "[daily briefing")
FAILED_ANSWER = re.compile(r"^\W*(?:sorry, the model failed|i ran out of time|i stopped after too many tool steps|i used all my steps|"
                           r"i couldn['’]?t|i could not|i didn['’]?t manage|that message is too long)", re.IGNORECASE)
SUM_UP = ("Sum this up talking to the user as \"you\" (\"You asked me about...\", \"We sorted out...\"), including what "
          "didn't work and what you learned. Don't write it as their own post or in their voice unless they ask for a post.")
RECAP_INSTRUCTIONS = "[weekly recap]"
RECAP_TITLE = "Weekly recap"
RECAP_WHEN = "every sunday 18:00"
SENT_TITLE = "\U0001F5D3 Your week"
RECAP = r"(?:the\s+|my\s+|a\s+)?(?:weekly recaps?|recap (?:every|each) week)"
EVERY_WEEK = r"(?:every|each)\s+(?:week|sunday)|weekly(?:\s+on\s+sundays?)?|on\s+sundays"
ANY_RECAP = r"(?:the\s+|my\s+|a\s+)?(?:weekly\s+)?recaps?"
TURN_ON = chat_switch.command_pattern(
    rf"(?:send|give)\s+me\s+{ANY_RECAP}\s+(?:{EVERY_WEEK})|(?:turn|switch)\s+on\s+{RECAP}|"
    rf"(?:turn|switch)\s+{RECAP}\s+on|(?:set\s+up|start)\s+{RECAP}")
DONT_SEND = chat_switch.command_pattern(
    rf"(?:don['’]?t|do not|never|no need to)\s+send\s+me\s+{ANY_RECAP}(?:\s+(?:{EVERY_WEEK}))?")
TURN_OFF = chat_switch.command_pattern(
    rf"(?:stop|cancel|turn off|switch off|no more)\s+(?:sending\s+(?:me\s+)?)?{RECAP}|(?:turn|switch)\s+{RECAP}\s+off")
READY_MESSAGE = "Your weekly recap is ready. Ask me \"how was my week?\" to see it."
TURNED_ON = ("Done: every Sunday at 18:00 I'll let you know in Updates that your weekly recap is ready (just that, so nothing "
             "personal is read out). Say \"stop the weekly recap\" to end it.")
ALREADY_ON = "The weekly recap is already on: it comes every Sunday at 18:00. Say \"stop the weekly recap\" to end it."
TURNED_OFF = "The weekly recap is off. Ask me \"how was my week?\" any time for one."
NOT_ON = "The weekly recap isn't on, so there's nothing to stop."


def needed_help(record: dict) -> bool:
    return crisis_turn.HELP_TOOL in (record.get("tools") or []) or crisis.is_heavy(record["user"])


def asked_this_week(config: dict, cutoff: float) -> tuple[list[str], list[str]]:
    asked, failed, left = [], [], recall_left_out.left_out()
    for record in archive_records(config):
        try:
            if datetime.fromisoformat(record["time"]).timestamp() < cutoff:
                break
        except ValueError:
            continue
        if record["user"].startswith(NOT_ASKED) or recall_left_out.is_forgotten(record, left) or needed_help(record):
            continue
        said = APP_NOTES.sub("", record["user"])[:150]
        asked.append(f"- {record['time'][:10]}: {said}")
        if FAILED_ANSWER.search(record["assistant"]):
            failed.append(f"- {said} (my answer: {record['assistant'][:100]})")
    return asked, failed


def failed_tasks(cutoff: float) -> list[str]:
    return [f"- task: {task['title']}" for task in store.list_tasks("failed", 30) if task["updated"] >= cutoff]


def recap_text(config: dict, now: float | None = None) -> str:
    cutoff = (now or time.time()) - WEEK_SECONDS
    asked, failed_answers = asked_this_week(config, cutoff)
    jobs = [f"- {task['title']}" for task in store.list_tasks("done", 30) if task["updated"] >= cutoff]
    failed = failed_tasks(cutoff) + failed_answers
    learned = [f"- {fact}" for fact in memory_facts.learned_since(cutoff)]
    return ("What the user asked this week (newest first):\n" + "\n".join(asked[:ASKED_SHOWN] or ["- nothing"])
            + "\n\nBackground jobs finished:\n" + "\n".join(jobs or ["- none"])
            + "\n\nWhat didn't work this week:\n" + "\n".join(failed[:FAILED_SHOWN] or ["- nothing failed"])
            + "\n\nWhat you learned about the user this week:\n" + "\n".join(learned[-LEARNED_SHOWN:] or ["- nothing new"])
            + "\n\n" + SUM_UP)


def is_recap(schedule: dict) -> bool:
    return str(schedule.get("instructions") or "").strip() == RECAP_INSTRUCTIONS


def active_recaps() -> list[dict]:
    return [row for row in store.list_schedules() if is_recap(row)]


def switch_reply(said: str) -> str | None:
    chosen = chat_switch.chosen(said, TURN_ON, TURN_OFF)
    if chosen is None and chat_switch.is_a_plain_command((said or "").strip()) and DONT_SEND.match((said or "").strip()):
        chosen = chat_switch.OFF
    if chosen == chat_switch.OFF:
        recaps = active_recaps()
        for row in recaps:
            store.update_schedule(row["id"], enabled=0, next_run=None)
        return TURNED_OFF if recaps else NOT_ON
    if chosen != chat_switch.ON:
        return None
    if active_recaps():
        return ALREADY_ON
    cron, first, description = timing.parse_when(RECAP_WHEN)
    store.create_schedule(RECAP_TITLE, RECAP_INSTRUCTIONS, cron, description, first.timestamp())
    log.info("weekly recap switched on")
    return TURNED_ON


def send_weekly_recap(send=None):
    (send or notify.send)(SENT_TITLE, READY_MESSAGE, category=notify.ARTY)
