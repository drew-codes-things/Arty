import logging
import re
from datetime import datetime
from typing import NamedTuple
from zoneinfo import ZoneInfo

import beside_files
import calendar_feed
import connections
import crisis
import date_gap
import german_reminders
import model_levels
import notify
import personal
import policy
import reminder_replies
import reminder_words
import reply_wait
import safety
import spoken_time
import store
import timing
import undo
from archive import message_text
from prompting import local_zone
from reminder_words import WHAT_TIME, WHICH_DAY, ReminderAsk
from reply_rules import CHAT_APP, CLAIMED, PROMISE, REMIND_REQUEST, every_reminder, reminder_ask

log = logging.getLogger("brain")


REMINDER_RETRY_SECONDS = 60
REMINDER_MAX_ATTEMPTS = 10


def reminder_wording(text: str) -> str:
    """The reminder as the user should read it: "Reminder: drink some water" -> "Drink some water."."""
    text = re.sub(r"^\s*(⏰\s*)?(reminder|remember|remind me|don't forget)\s*(to\b)?\s*[:\-–]?\s*(to\s+)?", "", str(text), flags=re.I).strip()
    return (text[:1].upper() + text[1:]) if text else "Your reminder."


def owners_zone() -> ZoneInfo:
    return local_zone(connections.load_config())


def create_schedule(arguments, crisis_help: str | None = None, shown_title: str = "",
                    zone: ZoneInfo | None = None, model: str = "") -> tuple[dict | None, str]:
    reminder = str(arguments.get("reminder_text", "") or arguments.get("message", "")).strip() or None
    instructions = str(arguments.get("instructions", "")).strip() or (f"Remind the user: {reminder}" if reminder else "")
    if not instructions:
        return None, "Give reminder_text (for a reminder) or instructions (for a job)."
    if declined := safety.check_each((str(arguments.get("title") or ""), reminder or "", instructions), crisis_help):
        log.info("declined a %s request in a schedule", declined[0])
        return None, declined[1]
    zone = zone or owners_zone()
    now, when = datetime.now(zone), german_reminders.when_in_english(str(arguments.get("when", "")))
    try:
        cron, first, description = timing.parse_when(when, now.replace(tzinfo=None), zone)
        if cron is None and not timing.counts_from_now(when):
            first, description = on_the_day_asked_for(first, description, now, model)
    except ValueError as error:
        return None, f"Couldn't schedule it: {error}"
    title = str(arguments.get("title") or (reminder or instructions)[:60])
    next_run = first.replace(tzinfo=zone).timestamp()
    created = store.create_schedule(title, instructions, cron, description, next_run, reminder, shown_title=shown_title)
    if reminder:
        reminder_replies.note_reminder(created)
    minutes = max(1, round((next_run - now.timestamp()) / 60))
    away = f"in {minutes} minutes" if minutes < 120 else f"in about {round(minutes / 60)} hours"
    return created, f"Scheduled #{created['id']} ({description}). First run {away}, at {first:%H:%M on %a %d %b}."


def on_the_day_asked_for(first: datetime, description: str, now: datetime, model: str = "") -> tuple[datetime, str]:
    day = date_gap.requested_day(now, first)
    if day is None or day == first.date():
        return first, description
    if model_levels.level(model, model_levels.DATES_AND_NUMBERS) == model_levels.TRUSTED:
        log.info("a reminder's day differs from the day the message names; left on the day the model chose")
        return first, description
    moved = datetime.combine(day, first.time())
    if moved <= now.replace(tzinfo=None):
        raise ValueError(f"{moved:%a %d %b %H:%M} has already passed.")
    return moved, f"once at {moved:%a %d %b %H:%M}"


NOT_SET_AFTER_A_FIX = ("I haven't set that reminder: your message was corrected, so I need your OK first. "
                       "Shall I set it?")
NOT_SET_FROM_OTHERS = ("I haven't set that reminder, because those are someone else's words. If you want it, ask me for it "
                       "in your own.")
NOT_SET_WITHOUT_TOOLS = "I haven't set that reminder: this message was sent for an answer only, with my tools off."


DID_NOT_SET = "I didn't manage to set that reminder. Tell me what and when, e.g. 'remind me to drink water in 5 minutes'."


NOT_SET_YET = "I haven't set that reminder yet. {question}"
NOT_SET_AS_ASKED = "OK, I haven't set that reminder."


def with_the_rest(ask: ReminderAsk, answer: str, about_the_reminder: str) -> str:
    return f"{answer}\n\n{about_the_reminder}" if ask.has_more and answer else about_the_reminder


def ensure_reminder(conversation: list[dict], tools_used: list[str], answer: str, may_set: bool = True,
                    not_set: str = NOT_SET_AFTER_A_FIX) -> str:
    """"Remind me ..." must never end with a reminder that was promised but not set: if the model didn't
    call schedule_task, set it here from the user's own words, or say plainly that it wasn't set."""
    users = [m for m in conversation if m.get("role") == "user"]
    request = beside_files.request_in(users[-1]) if users else ""
    if may_set and "schedule_task" not in tools_used and (change := change_to_the_last_reminder(conversation)):
        answer = change.reply if change.is_all_that_was_said or not answer else f"{answer}\n\n{change.reply}"
    if not REMIND_REQUEST.search(request) or "schedule_task" in tools_used:
        return answer
    ask, reminders = reminder_ask(request), every_reminder(request)
    question = next((found.question for found in reminders if found.question), "")
    if question:
        reminder_replies.note_question(NOT_SET_AS_ASKED)
    has_parts = any(found.parts() for found in reminders)
    if has_parts and not may_set:
        return with_the_rest(ask, answer, not_set) if PROMISE.search(answer) or CLAIMED.search(answer) else answer
    if not has_parts:
        if PROMISE.search(answer) or CLAIMED.search(answer):
            not_yet = NOT_SET_YET.format(question=question) if question else DID_NOT_SET
            return with_the_rest(ask, answer, NOT_SET_AS_ASKED if is_every_one_cancelled(reminders) else not_yet)
        if ask.has_more and (question or is_every_one_cancelled(reminders)):
            return with_the_rest(ask, answer, question or NOT_SET_AS_ASKED)
        return answer  # e.g. Arty asked when
    log.info("setting a reminder the model only described")
    asked_for_a_chat_app = bool(CHAT_APP.search(request))
    set_now = [set_reminder(found.parts(), asked_for_a_chat_app) if found.parts() else found.question
               for found in reminders if found.parts() or found.question]
    return with_the_rest(ask, answer, "\n\n".join(set_now))


def is_every_one_cancelled(reminders: list[ReminderAsk]) -> bool:
    return bool(reminders) and all(found.is_cancelled for found in reminders)


AFTER_NOON_WORDS = re.compile(r"\b(?:bed|bedtime|dinner|supper|sunset|tonight|evening|bett|schlafen\w*|abend\w*|sonnenuntergang)\b", re.IGNORECASE)
WHICH_HALF = "Do you mean {clock} in the morning or {clock} in the {later}?"


def which_half_of_the_day(what: str, when: str, now: datetime) -> str | None:
    spoken = spoken_time.read(when)
    if spoken is None or spoken.clock is None or not spoken.is_open():
        return None
    hour, minute = spoken.clock.hour, spoken.clock.minute
    if spoken.day == "today" and (hour, minute) <= (now.hour, now.minute):
        return None
    if hour <= timing.LAST_AFTERNOON_HOUR:
        is_clear = spoken.clock.is_digital == bool(date_gap.MORNING_WORDS.search(what))
    else:
        is_today = spoken.day == f"{now:%A}".lower()
        only_the_morning_has_gone = (hour, minute) <= (now.hour, now.minute) < (hour + timing.NOON_HOUR, minute)
        is_clear = not (is_today and only_the_morning_has_gone) and not AFTER_NOON_WORDS.search(what)
    if is_clear:
        return None
    later = "evening" if hour + timing.NOON_HOUR >= date_gap.EVENING_HOUR else "afternoon"
    return WHICH_HALF.format(clock=f"{hour}:{minute:02d}" if minute else hour, later=later)


def question_before_setting(what: str, when: str, now: datetime) -> str | None:
    spoken = spoken_time.read(when)
    if spoken is not None and spoken.day in timing.DAYS_THAT_NEED_A_TIME and not spoken.clock and not spoken.part:
        return WHAT_TIME
    return which_half_of_the_day(what, when, now)


def set_reminder(parts: tuple[str, str], asked_for_a_chat_app: bool = False) -> str:
    """Creates a reminder from (what, when) and says what happened. Reminders only go to Updates in Arty's apps,
    so one asked for "on Telegram" says so rather than pretending."""
    if question := question_before_setting(*parts, datetime.now(owners_zone())):
        reminder_replies.note_question(NOT_SET_AS_ASKED)
        return question
    created, message = create_schedule({"reminder_text": parts[0], "when": parts[1]})
    if created is None:
        return f"I couldn't set that reminder: {message}"
    elsewhere = " (Not Telegram or Discord: everything I send you goes to Updates in the apps now.)" if asked_for_a_chat_app else ""
    return (f"Reminder set: \"{parts[0]}\" ({message.split('. ', 1)[0].split(' (', 1)[-1].rstrip(')')}). "
            f"It'll come to Updates on your phone and the desktop app.{elsewhere}")


CANCEL_REMINDER = re.compile(
    r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:(?:please|can you|could you|would you)\s+)*"
    r"(?:cancel|delete|remove|stop|turn off|get rid of|scrap|drop)\s+(?:the\s+|my\s+|that\s+|this\s+)?(?:(?P<before>.+?)\s+)?"
    r"(?P<kind>reminders?|alarms?|scheduled (?:jobs?|tasks?))(?:\s+(?:to|about|for)\s+(?P<after>.+?))?\W*$",
    re.IGNORECASE | re.DOTALL)
EVERY_ONE = {"all", "every", "everything"}
NAME_FILLER = {"the", "my", "a", "an", "to", "about", "for", "that", "this", "one", "me", "i", "set", "please", "of", "them",
               "those", "these", "any", "your", "us", "it", "send", "sending", "give", "giving", "keep", "again", "anymore",
               "now"} | EVERY_ONE


class Change(NamedTuple):
    reply: str
    tool: str
    is_all_that_was_said: bool


STILL_SET = 'Your reminder "{what}" is still set ({description}). {question}'
WHOLE_NEW_TIME = "Tell me the whole new time, e.g. 'every Monday at 8am'."
ASKED_AGAIN = "is still set ("
NOTHING_CHANGED = "OK, nothing has changed."


def reminders_told(told: reminder_replies.Told) -> list[dict]:
    return [row for row in store.list_schedules() if is_reminder(row) and told.is_about(row)]


def when_it_was_asked_for(earlier: list[dict], message: str) -> str:
    users = [beside_files.request_in(m) for m in earlier if m.get("role") == "user"]
    asked_at = next((place for place in range(len(users) - 1, -1, -1) if REMIND_REQUEST.search(users[place])), None)
    if asked_at is None:
        return ""
    found = next((ask for ask in every_reminder(users[asked_at]) if name_words(ask.what) == name_words(message)), ReminderAsk())
    for said in users[asked_at + 1:]:
        found = reminder_words.corrected(found, reminder_words.corrections_to_an_earlier_one(said)[0])
    return found.when


def words_for_its_time(row: dict, asked: str, zone: ZoneInfo | None) -> str:
    spoken = spoken_time.read(asked)
    if spoken and spoken.relative and not spoken.clock:
        return asked
    if row["cron"]:
        return row["description"]
    at = timing.on_the_wall(row["next_run"], zone)
    day = "" if reminder_words.names_no_day(asked) else f"{at:%Y-%m-%d} "
    as_asked = f"{day}{reminder_words.clock_words(asked)}"
    read_again = spoken_time.read(as_asked)
    return as_asked if read_again and read_again.at() == (at.hour, at.minute) else f"{day}at {at:%H:%M}"


def change_to_the_last_reminder(conversation: list[dict], only_if_all_that_was_said: bool = False) -> Change | None:
    said = [m for m in conversation if m.get("role") in ("user", "assistant") and message_text(m)]
    if len(said) < 2 or said[-1].get("role") != "user":
        return None
    earlier, words = said[:-1], beside_files.request_in(said[-1])
    asked = message_text(earlier[-1])
    corrections, is_all = reminder_words.corrections_to_an_earlier_one(words, ASKED_AGAIN in asked)
    drops_a_question = undo.is_request(words) and policy.asked_reason(asked) is not None
    if not corrections or drops_a_question or only_if_all_that_was_said and not is_all:
        return None
    if ASKED_AGAIN in asked and WHICH_DAY not in asked:
        corrections = [answer if answer.cancels or names_a_time(answer.when) else answer._replace(when="") for answer in corrections]
    told = reminder_replies.previous()
    if told.if_dropped:
        return Change(dropped_question(told), "cancel_scheduled", is_all) if corrections[-1].cancels else None
    rows = reminders_told(told)
    if not rows:
        return change_with_no_reminder_told(told, corrections[-1]) if only_if_all_that_was_said else None
    if len(rows) > 1:
        return Change(which_reminder(rows), "schedule_task", is_all)
    return Change(*changed_reminder(rows[0], corrections, when_it_was_asked_for(earlier, rows[0]["message"])), is_all)


def dropped_question(told: reminder_replies.Told) -> str:
    rows = reminders_told(told)
    return f"{told.if_dropped} Still set: {active_listing(rows)}." if rows else told.if_dropped


def change_with_no_reminder_told(told: reminder_replies.Told, correction: reminder_words.Correction) -> Change | None:
    has_gone = bool(told.reminders)
    if correction.dismisses:
        return Change(NOTHING_CHANGED, "cancel_scheduled", True) if has_gone else None
    active = [row for row in store.list_schedules() if is_reminder(row)]
    is_unclear_which = has_gone or correction.cancels and told.has_cancelled
    return Change(which_reminder(active), "schedule_task", True) if active and is_unclear_which else None


def which_reminder(rows: list[dict]) -> str:
    reminder_replies.note_question(NOTHING_CHANGED)
    return f"Which reminder do you mean? {active_listing(rows)}. Nothing has changed yet."


def names_a_time(when: str) -> bool:
    spoken = spoken_time.read(when)
    return spoken is None or spoken.clock is not None or bool(spoken.relative)


def changed_reminder(row: dict, corrections: list[reminder_words.Correction], asked: str) -> tuple[str, str]:
    zone, what = owners_zone(), row["message"]
    now = datetime.now(zone)
    was = words_for_its_time(row, asked, zone)
    wanted = reminder_words.corrected(ReminderAsk(what, was), corrections)
    if wanted.is_cancelled:
        cancel(row)
        return f"Cancelled: {row['title']} ({row['description']}).", "cancel_scheduled"
    reminder_replies.note_reminder(row)
    is_whole = spoken_time.read(was) or "every" in wanted.when
    question = (wanted.question or question_before_setting(what, wanted.when, now)) if is_whole else WHOLE_NEW_TIME
    if question:
        return STILL_SET.format(what=what, description=row["description"], question=question), "schedule_task"
    try:
        cron, first, description = timing.parse_when(wanted.when, now.replace(tzinfo=None), zone)
    except ValueError as error:
        return STILL_SET.format(what=what, description=row["description"], question=f"I couldn't change it: {error}"), "schedule_task"
    store.change_reminder(row["id"], cron=cron, description=description, next_run=first.replace(tzinfo=zone).timestamp(), attempts=0)
    log.info("changed reminder %s as the owner corrected it", row["id"])
    return f'Reminder changed: "{what}" ({description}).', "schedule_task"


def schedule_line(row: dict) -> str:
    return f"#{row['id']} {row['title']} ({row['description']})"


def active_listing(rows: list[dict]) -> str:
    return "; ".join(schedule_line(row) for row in rows) if rows else "nothing is scheduled"


def name_words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9']+", text.lower()) if word not in NAME_FILLER}


def is_reminder(row: dict) -> bool:
    return bool(row.get("message"))


def schedule_words(row: dict) -> set[str]:
    return name_words(" ".join(str(row.get(key) or "") for key in ("title", "message", "instructions")))


def named_in_full(row: dict, wanted: set[str]) -> bool:
    title_words = name_words(str(row.get("title") or ""))
    return bool(title_words) and title_words <= wanted


def cancellable(active: list[dict], asked_for_reminders: bool, wanted: set[str]) -> list[dict]:
    if not asked_for_reminders:
        return active
    return [row for row in active if is_reminder(row) or named_in_full(row, wanted)]


def cancel(row: dict) -> None:
    store.change_reminder(row["id"], enabled=0, next_run=None)
    if is_reminder(row):
        reminder_replies.note_cancelled()


def cancel_by_name(said: str) -> str | None:
    asked = CANCEL_REMINDER.match(said or "")
    if not asked:
        return None
    named = " ".join(part for part in (asked.group("before"), asked.group("after")) if part)
    wanted = name_words(named)
    asks_for_every_one = bool(EVERY_ONE & set(re.findall(r"[a-z0-9']+", named.lower())))
    if not wanted and not asks_for_every_one:
        return None
    active = store.list_schedules()
    asked_for_reminders = not asked.group("kind").lower().startswith("scheduled")
    matching = [row for row in cancellable(active, asked_for_reminders, wanted) if wanted <= schedule_words(row)]
    if not matching and not wanted:
        return f"There are no active reminders to cancel. Active: {active_listing(active)}."
    if not matching:
        return f"I couldn't find an active reminder about {named.strip()}, so nothing was cancelled. Active: {active_listing(active)}."
    if asks_for_every_one:
        return f"Which ones? These match: {active_listing(matching)}. Tell me which to cancel."
    if len(matching) > 1:
        return f"Which one? These match: {active_listing(matching)}. Tell me which to cancel."
    row = matching[0]
    cancel(row)
    log.info("cancelled schedule %s by name", row["id"])
    return f"Cancelled: {row['title']} ({row['description']})."


def cancel_active(schedule_id: int) -> str:
    active = store.list_schedules()
    row = next((row for row in active if row["id"] == schedule_id), None)
    if row is None:
        return f"No active scheduled job #{schedule_id}, so nothing was cancelled. Active: {active_listing(active)}."
    cancel(row)
    return "Cancelled."


def try_reminder_again(schedule: dict, now: datetime) -> bool:
    attempts = (schedule.get("attempts") or 0) + 1
    if schedule["cron"] or attempts >= REMINDER_MAX_ATTEMPTS:
        return False
    store.update_schedule(schedule["id"], enabled=1, next_run=now.timestamp() + REMINDER_RETRY_SECONDS, attempts=attempts,
                          message=schedule["message"])
    return True


def send_reminder(schedule: dict, now: datetime):
    try:
        sent = notify.send("⏰ Reminder", reminder_wording(schedule["message"]), category=notify.REMINDERS)
    except Exception:
        if not try_reminder_again(schedule, now):
            log.exception("reminder %s couldn't be sent (attempt %d); not trying again", schedule["id"],
                          (schedule.get("attempts") or 0) + 1)
            return
        log.exception("reminder %s couldn't be sent; trying again in a minute", schedule["id"])
        return
    if sent == notify.NOT_DELIVERED:
        again = try_reminder_again(schedule, now)
        log.warning("reminder %s wasn't delivered (%s); %s", schedule["id"], sent,
                    "trying again in a minute" if again else "not trying again")


def guarded(job: str, action):
    try:
        action()
    except Exception:
        log.exception("%s failed", job)


def due_schedules_now(now: datetime) -> list[dict]:
    try:
        return store.due_schedules(now.timestamp())
    except Exception:
        log.exception("couldn't read the schedules")
        return []


def send_calendar_and_deadline_reminders():
    for event in calendar_feed.due_reminders():
        reply_wait.deliver_after_the_reply(notify.send, "📅 Coming up", calendar_feed.reminder_text(event),
                                           name="calendar-reminder", category=notify.CALENDAR)
    for message in personal.due_deadline_reminders():
        reply_wait.deliver_after_the_reply(notify.send, "⏰ Deadline", message, name="deadline-reminder",
                                           category=notify.REMINDERS)
