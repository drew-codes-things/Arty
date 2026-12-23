import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import answer_reading
import deadlines
import model_levels
import one_question
import time_check
import timetables
from archive import message_text
from deadlines import Deadline
from style import fill_in_line
from timetables import Change, Row, Table, clock


TOOL = "timetable_pick"
DESTINATION_THING = "destination"
TIME_THING = "time"
DAY_THING = "day"
MOST_QUESTIONS = 3
SATURDAY_INDEX, SUNDAY_INDEX = 5, 6
TODAY = re.compile(r"\btoday\b|\btonight\b", re.I)
TOMORROW = re.compile(r"\btomorrow\b", re.I)
DEFAULT_VEHICLE = "train"
DEFAULT_DRAFT_KIND = "message"
UNKNOWN_RECIPIENT = "[name]"
VEHICLE = re.compile(r"\b(?P<vehicle>train|bus|coach|tram|ferry)(?:es|s)?\b", re.I)
ASKS_TO_PICK = re.compile(r"\b(?:trains?|bus(?:es)?|coach(?:es)?|trams?|ferr(?:y|ies)|services?|timetables?|connections?|"
                          r"pick|choose|which|get (?:me|us) (?:there|to))\b", re.I)
ABOUT_TABLES = re.compile(r"\b(?:timetables?|trains?|bus(?:es)?|coach(?:es)?|trams?|ferr(?:y|ies)|platforms?|stations?|"
                          r"stops?|routes?|services?|journeys?|connections?|depart\w*|arriv\w*|leaves|leaving|"
                          r"gets? (?:in|there)|get (?:me|us) (?:there|to)|(?:later|earlier|next|first|last) one|what time)\b", re.I)
PENDING_QUESTION = re.compile(rf"^Which (?:{DESTINATION_THING}|{TIME_THING}|{DAY_THING}) do you mean: ")
MORNING_ANSWER = re.compile(r"\b(?:morning|am|a\.m\.?|earlier|early)\b", re.I)
EVENING_ANSWER = re.compile(r"\b(?:evening|afternoon|night|tonight|pm|p\.m\.?|later one)\b", re.I)
DRAFT_ASK = re.compile(r"\b(?:draft|write|compose|prepare|make)\b[^.?!\n]{0,40}?\b(?P<kind>message|text|email|note)\b", re.I)
RECIPIENT = re.compile(r"\b(?:message|text|email|note)\s+(?:to|for)\s+(?P<name>[A-Z][a-z]+)\b")
PICKED = "Take the {departs} {vehicle}{origin} ({table}). It gets to {destination} at {arrives}, {margin}."
IN_TIME = "{gap} before {deadline}"
ON_TIME = "right on {deadline}"
NONE_IN_TIME = "None of the {vehicle}s in the tables gets to {destination} {by} {deadline}."
NEAREST = "The nearest is the {departs}{origin} ({table}), arriving at {arrives}, {gap} after {deadline}."
NO_SUCH_PLACE = "The tables have no {vehicle}s to {destination}. They go to {destinations}."
UPDATED = "Using your updated table ({newer}) over the earlier one."
UNMATCHED = ("{newer} also lists the {departs} {vehicle}, which matches no earlier departure, so I kept the earlier "
             "{vehicle}s too. Tell me which {vehicle} it changes if it replaces one.")
CHANGED = "{newer} changes this {vehicle}'s {what} from {old} to {new} ({older} had {old}), so I used the newer time."
DRAFT_INTRO = "Here's a draft {kind}. It's here in the chat to copy and change:"
NEAREST_DRAFT_INTRO = "If you take that one, here's a draft {kind}. It's here in the chat to copy and change:"
DRAFT_TEXT = "Hi {name}, I'm on the {departs} {vehicle}{origin}, arriving in {destination} at {arrives}."
FROM = " from {origin}"


@dataclass(frozen=True)
class Task:
    request: str
    vehicle: str
    draft_kind: str
    recipient: str


@dataclass(frozen=True)
class Choices:
    destination: str | None = None
    deadline: Deadline | None = None
    day: str | None = None


@dataclass(frozen=True)
class Question:
    thing: str
    options: tuple
    values: tuple

    def text(self) -> str:
        return one_question.ask(self.thing, list(self.options))


@dataclass(frozen=True)
class Choice:
    row: Row
    in_time: bool


def minutes_words(minutes: int) -> str:
    hours, left = divmod(abs(minutes), timetables.MINUTES_IN_HOUR)
    parts = ([f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []) + \
        ([f"{left} minute{'s' if left != 1 else ''}"] if left or not hours else [])
    return " ".join(parts)


def chat_of(messages: list[dict]) -> list[dict]:
    return [message for message in messages if isinstance(message, dict) and message.get("role") in ("user", "assistant")]


def has_a_pending_question(messages: list[dict]) -> bool:
    chat = chat_of(messages)
    return len(chat) >= 2 and chat[-2].get("role") == "assistant" and bool(PENDING_QUESTION.match(message_text(chat[-2])))


def is_about_tables(said: str, messages: list[dict]) -> bool:
    return bool(ABOUT_TABLES.search(said or "") or deadlines.DEADLINE.search(said or "")) or has_a_pending_question(messages)


def task_in(said: str, rows: list[Row]) -> Task | None:
    request = timetables.without_tables(said)
    if not rows or not deadlines.DEADLINE.search(request) or not ASKS_TO_PICK.search(request):
        return None
    vehicle = VEHICLE.search(request)
    draft = DRAFT_ASK.search(request)
    recipient = RECIPIENT.search(request)
    return Task(request=request, vehicle=vehicle.group("vehicle").lower() if vehicle else DEFAULT_VEHICLE,
                draft_kind=draft.group("kind").lower() if draft else "", recipient=recipient.group("name") if recipient else "")


def destinations_of(rows: list[Row]) -> list[str]:
    seen: dict[str, str] = {}
    for row in rows:
        if row.destination:
            seen.setdefault(row.destination.casefold(), row.destination)
    return list(seen.values())


def named_in(text: str, places: list[str]) -> list[str]:
    named, left = [], text
    for place in sorted(places, key=len, reverse=True):
        if one_question.names(place, left):
            named.append(place)
            left = re.sub(rf"(?<!\w){re.escape(place)}(?!\w)", " ", left, flags=re.I)
    return [place for place in places if place in named]


def going_to(rows: list[Row], destination: str) -> list[Row]:
    return [row for row in rows if timetables.same_place(row.destination, destination)]


def day_on(when: datetime) -> str:
    return {SATURDAY_INDEX: timetables.SATURDAY, SUNDAY_INDEX: timetables.SUNDAY}.get(when.weekday(), timetables.WEEKDAYS)


def day_asked(request: str) -> str:
    if named := timetables.day_of(request):
        return named
    if TOMORROW.search(request):
        return day_on(datetime.now() + timedelta(days=1))
    return day_on(datetime.now()) if TODAY.search(request) else ""


def days_of(rows: list[Row]) -> list[str]:
    return list(dict.fromkeys(row.day for row in rows if row.day))


def on_day(rows: list[Row], day: str | None) -> list[Row]:
    return [row for row in rows if not day or not row.day or row.day == day]


def resolved(task: Task, rows: list[Row], choices: Choices) -> Choices | Question | None:
    destination = choices.destination
    if destination is None:
        options = named_in(task.request, destinations_of(rows)) or destinations_of(rows)
        if not options:
            return None
        if len(options) > 1:
            return Question(DESTINATION_THING, tuple(options), tuple(options))
        destination = options[0]
    day = choices.day
    days = days_of(going_to(rows, destination))
    if day is None and len(days) > 1:
        asked = day_asked(task.request)
        if asked not in days:
            return Question(DAY_THING, tuple(days), tuple(days))
        day = asked
    deadline = choices.deadline
    if deadline is None:
        going = going_to(on_day(rows, day), destination)
        readings = deadlines.deadline_readings(task.request, going or rows)
        if not readings:
            return None
        if len(readings) > 1:
            return Question(TIME_THING, tuple(clock(reading.minutes) for reading in readings), tuple(readings))
        deadline = readings[0]
    return Choices(destination, deadline, day)


def chosen_time(answer: str, question: Question) -> Deadline | None:
    if not one_question.is_a_clear_pick(answer):
        return None
    said = {value % timetables.MINUTES_IN_DAY for quoted in time_check.quoted_times(answer) for value in quoted.readings}
    matching = [reading for reading in question.values if reading.minutes % timetables.MINUTES_IN_DAY in said]
    if len(matching) == 1:
        return matching[0]
    by_clock = sorted(question.values, key=lambda reading: reading.minutes)
    if MORNING_ANSWER.search(answer) and not EVENING_ANSWER.search(answer):
        return by_clock[0]
    if EVENING_ANSWER.search(answer) and not MORNING_ANSWER.search(answer):
        return by_clock[-1]
    picked = one_question.chosen(answer, list(question.options))
    return question.values[question.options.index(picked)] if picked else None


def chosen_day(answer: str, question: Question) -> str | None:
    if not one_question.is_a_clear_pick(answer):
        return None
    named = timetables.day_of(answer)
    return named if named in question.options else one_question.chosen(answer, list(question.options))


def read_option(question: Question, answer: str, model: str):
    if not answer or one_question.DECLINES.search(answer):
        return None
    options = list(question.options)
    picked = answer_reading.read(question.text(), {option: option for option in options}, answer, model)
    return question.values[options.index(picked)] if picked else None


def answered(question: Question, answer: str, choices: Choices, model: str = "") -> Choices | None:
    if question.thing == DAY_THING:
        day = chosen_day(answer, question) or read_option(question, answer, model)
        return replace(choices, day=day) if day else None
    if question.thing == DESTINATION_THING:
        picked = one_question.chosen(answer, list(question.options)) or read_option(question, answer, model)
        return replace(choices, destination=picked) if picked else None
    deadline = chosen_time(answer, question) or read_option(question, answer, model)
    return replace(choices, deadline=deadline) if deadline else None


def best_choice(rows: list[Row], deadline: Deadline) -> Choice | None:
    in_time = [row for row in rows if deadline.met_by(row.arrives)]
    if in_time:
        return Choice(max(in_time, key=lambda row: (row.arrives, row.departs)), True)
    if not rows:
        return None
    return Choice(min(rows, key=lambda row: (row.arrives, -row.departs)), False)


def origin_words(row: Row) -> str:
    return FROM.format(origin=row.origin) if row.origin else ""


def choice_text(task: Task, choice: Choice, destination: str, deadline: Deadline) -> str:
    row = choice.row
    if choice.in_time:
        gap = deadline.minutes - row.arrives
        margin = IN_TIME.format(gap=minutes_words(gap), deadline=clock(deadline.minutes)) if gap else \
            ON_TIME.format(deadline=clock(deadline.minutes))
        return PICKED.format(departs=clock(row.departs), vehicle=task.vehicle, origin=origin_words(row), table=row.table,
                             destination=destination, arrives=clock(row.arrives), margin=margin)
    none = NONE_IN_TIME.format(vehicle=task.vehicle, destination=destination, deadline=clock(deadline.minutes),
                               by="by" if deadline.inclusive else "before")
    nearest = NEAREST.format(departs=clock(row.departs), origin=origin_words(row), table=row.table, arrives=clock(row.arrives),
                             gap=minutes_words(row.arrives - deadline.minutes), deadline=clock(deadline.minutes))
    return f"{none} {nearest}"


def unmatched_texts(task: Task, row: Row, unmatched: list[Row]) -> list[str]:
    return [UNMATCHED.format(newer=new.table, departs=clock(new.departs), vehicle=task.vehicle)
            for new in unmatched if timetables.same_route(new, row) and not timetables.same_row(new, row)]


def update_texts(row: Row, changes: list[Change]) -> list[str]:
    updated = any(change.newer.index == row.table_index and change.old.table_index != row.table_index
                  and timetables.same_route(change.old, row) for change in changes)
    return [UPDATED.format(newer=row.table)] if updated else []


def change_texts(task: Task, row: Row, changes: list[Change]) -> list[str]:
    texts = []
    for change in changes:
        if change.new is None or not timetables.same_row(change.new, row):
            continue
        for what, old, new in (("departure", change.old.departs, row.departs), ("arrival", change.old.arrives, row.arrives)):
            if old % timetables.MINUTES_IN_DAY != new % timetables.MINUTES_IN_DAY:
                texts.append(CHANGED.format(newer=row.table, older=change.old.table, vehicle=task.vehicle, what=what,
                                            old=clock(old), new=clock(new)))
    return texts


def draft_text(task: Task, choice: Choice, destination: str) -> str:
    row = choice.row
    written = DRAFT_TEXT.format(name=task.recipient or UNKNOWN_RECIPIENT, departs=clock(row.departs), vehicle=task.vehicle,
                                origin=origin_words(row), destination=destination, arrives=clock(row.arrives))
    kind = task.draft_kind or DEFAULT_DRAFT_KIND
    intro = (DRAFT_INTRO if choice.in_time else NEAREST_DRAFT_INTRO).format(kind=kind)
    fill = fill_in_line(written, kind)
    return f"{intro}\n\n> {written}" + (f"\n\n{fill}" if fill else "")


def finished(task: Task, rows: list[Row], changes: list[Change], destination: str, deadline: Deadline,
             day: str | None = None, unmatched: tuple = ()) -> str:
    choice = best_choice(deadlines.on_the_night(going_to(on_day(rows, day), destination), deadline), deadline)
    if choice is None:
        return NO_SUCH_PLACE.format(vehicle=task.vehicle, destination=destination,
                                    destinations=one_question.listed(destinations_of(rows)))
    parts = [" ".join([choice_text(task, choice, destination, deadline), *update_texts(choice.row, changes),
                       *change_texts(task, choice.row, changes), *unmatched_texts(task, choice.row, list(unmatched))])]
    if task.draft_kind:
        parts.append(draft_text(task, choice, destination))
    return "\n\n".join(parts)


def said_by_the_user(messages: list[dict]) -> list[str]:
    return [message_text(message) for message in chat_of(messages) if message.get("role") == "user"]


def checked_finish(task: Task, rows: list[Row], changes: list[Change], choices: Choices, tables: list[Table],
                   said: list[str]) -> str:
    unmatched = tuple(timetables.unmatched_updates(tables, changes))
    reply = finished(task, rows, changes, choices.destination, choices.deadline, choices.day, unmatched)
    return time_check.checked_reply(reply, tables, time_check.times_said(said, rows))


def step_reply(task: Task, rows: list[Row], changes: list[Change], step, tables: list[Table], said: list[str]) -> str | None:
    if isinstance(step, Question):
        return step.text()
    if isinstance(step, Choices):
        return checked_finish(task, rows, changes, step, tables, said)
    return None


def alternates(chat: list[dict]) -> bool:
    return all(message.get("role") == ("user" if index % 2 == 0 else "assistant") for index, message in enumerate(chat))


def replayed(task: Task, rows: list[Row], answers: list[tuple[str, str]], model: str = ""):
    choices = Choices()
    for asked, answer in answers:
        step = resolved(task, rows, choices)
        if not isinstance(step, Question) or not one_question.was_asked(asked, step.thing, list(step.options)):
            return None
        choices = answered(step, answer, choices, model)
        if choices is None:
            return None
    return resolved(task, rows, choices)


def continued(chat: list[dict], rows: list[Row], said: str, model: str = ""):
    texts = [message_text(message) for message in chat[:-1]] + [said]
    for asked in range(1, MOST_QUESTIONS + 1):
        start = len(chat) - 1 - 2 * asked
        if start < 0 or not alternates(chat[start:]):
            return None, None
        task = task_in(texts[start], rows)
        if task is not None:
            answers = [(texts[start + 2 * step + 1], texts[start + 2 * step + 2]) for step in range(asked)]
            return task, replayed(task, rows, answers, model)
    return None, None


def turn_reply(messages: list[dict], said: str, model: str = "") -> str | None:
    if not is_about_tables(said, messages):
        return None
    tables = timetables.tables_in_messages(messages)
    if not tables:
        return None
    rows, changes = timetables.current_rows(tables)
    user_texts = said_by_the_user(messages)
    if task := task_in(said, rows):
        return step_reply(task, rows, changes, resolved(task, rows, Choices()), tables, user_texts)
    task, step = continued(chat_of(messages), rows, said, model)
    return step_reply(task, rows, changes, step, tables, user_texts) if task else None


def chat_tables(said: str, messages: list[dict]) -> list[Table]:
    return timetables.tables_in_messages(messages) if is_about_tables(said, messages) else []


def checked_model_reply(reply: str, messages: list[dict], tables: list[Table], model: str = "") -> str:
    if not tables:
        return reply
    rows = [row for table in tables for row in table.rows]
    level = model_levels.level(model, model_levels.DATES_AND_NUMBERS)
    return time_check.checked_reply(reply, tables, time_check.times_said(said_by_the_user(messages), rows),
                                    may_rewrite=level == model_levels.STRICT)
