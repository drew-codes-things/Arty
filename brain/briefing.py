"""The morning and evening briefings, built by code from the real data. The model used to write them from six tool
calls and filled any empty part with placeholders ("[task name]", "Event 1 (with sender)"), so now each section is
only there when it has something real in it, and anything that couldn't be checked says so.

The briefing schedules carry "BRIEFING:morning" or "BRIEFING:evening" as their instructions; the scheduler hands
those here instead of to the model (see brain.scheduler).
"""
import logging
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import api_watchtower
import calendar_feed
import email_watch
import mail_sorter
import store
import weather
from own_web_apps import WebAppError

PREFIX = "BRIEFING:"
KINDS = ("morning", "evening")
DEADLINE_DAYS = {"morning": 7, "evening": 2}
# Guests that are meant to be off unless being tested ("test-debian", "test-windows10").
OFF_BY_DESIGN = re.compile(r"^test-", re.IGNORECASE)
GUEST = re.compile(r"^(?P<kind>CT|VM) (?P<id>\d+) (?P<name>\S+)(?: \([^)]*\))?: (?P<state>\w+)", re.MULTILINE)
DAY = 86400
NEWS_TOOL = "research__web_search"
NEWS_QUERY = "top news headlines today"
NEWS_RESULTS = 6
MAX_HEADLINES = 5
HEADLINE_CHARS = 120
SEARCH_TITLE = re.compile(r"^\d+\.\s+(?P<title>\S.*?)(?:\s+\(\d{4}-\d{2}-\d{2}\))?\s*$")
SEARCH_FAILED = re.compile(r"^(search is unavailable|no results for|unknown tool|tool error|tool unavailable|blocked)", re.IGNORECASE)
UNTRUSTED_PARTS = {"mail_groups": "mail groups", "apis": "API names", "news": "news headlines"}
MOST_NAMES = 5
MOST_NAME_CHARS = 40
UNNAMED = "no name"
MARKS_IN_A_NAME = " ,;()&'+-"

log = logging.getLogger("brain.briefing")


def kind_of(instructions: str) -> str | None:
    """"morning" or "evening" for a briefing schedule's instructions, else None."""
    text = (instructions or "").strip()
    kind = text.removeprefix(PREFIX)
    return kind if text.startswith(PREFIX) and kind in KINDS else None


def servers(call_tool) -> list[str]:
    status = str(call_tool("homelab__service_status", {}))
    guests = list(GUEST.finditer(status))
    if not guests:
        return ["I couldn't check your servers just now."]
    down = [f"{g['kind']} {g['id']} {g['name']} ({g['state']})" for g in guests
            if g["state"] != "running" and not OFF_BY_DESIGN.match(g["name"])]
    return [f"Down: {', '.join(down)}."] if down else ["All your servers are up."]


def weather_line(kind: str, place: dict | None, zone: ZoneInfo | None) -> list[str]:
    wanted = "today" if kind == "morning" else "tomorrow"
    line = weather.answer(wanted, {**(place or weather.DEFAULT_PLACE), "timezone": zone.key} if zone else place)
    return [line] if line else ["I couldn't get the weather just now."]


def midnight(day: date, zone: ZoneInfo | None) -> float:
    return datetime.combine(day, datetime.min.time(), zone).timestamp()


def calendar(day: date, today: date, zone: ZoneInfo | None) -> tuple[list[str], list[str]]:
    """(the day's events, problems reading the calendar)."""
    found = calendar_feed.event_list(2 + (day - today).days, since=midnight(today, zone))
    lines = []
    for event in found["events"]:
        start = datetime.fromisoformat(event["start"])
        if zone and not event["all_day"]:
            start = start.astimezone(zone)
        if start.date() != day:
            continue
        when = "All day" if event["all_day"] else f"{start:%H:%M}"
        lines.append(f"- {when}: {event['title']}" + (f" ({event['location']})" if event.get("location") else ""))
    return lines, [f"I couldn't read part of your calendar ({'; '.join(found['problems'])})."] if found["problems"] else []


def deadlines(within_days: int, now: float, zone: ZoneInfo | None = None) -> list[str]:
    with store.connect() as connection:
        rows = connection.execute("SELECT title, due FROM deadlines WHERE done = 0 AND due < ? ORDER BY due",
                                  (now + within_days * DAY,)).fetchall()
    lines = []
    for row in rows:
        left = (row["due"] - now) / DAY
        due = datetime.fromtimestamp(row["due"], zone)
        is_due_today = due.date() == datetime.fromtimestamp(now, zone).date()
        status = "overdue" if left < 0 else "due today" if is_due_today else "due tomorrow" if left < 1 else f"{int(left)} days left"
        lines.append(f"- {row['title']}: {due:%a %d %b %H:%M} ({status})")
    return lines


def reminders(day: date, zone: ZoneInfo | None) -> list[str]:
    return [f"- {datetime.fromtimestamp(s['next_run'], zone):%H:%M}: {s['message']}" for s in store.list_schedules()
            if s.get("message") and s.get("next_run") and datetime.fromtimestamp(s["next_run"], zone).date() == day]


def email(call_tool, complete, waiting: frozenset = frozenset()) -> tuple[list[str], list[str]]:
    """(the important unread emails, problems checking)."""
    emails, problem = email_watch.fetch(call_tool)
    if problem:
        return [], [f"I couldn't check your email ({problem})."]
    important = email_watch.judge(emails, complete, waiting)
    return (email_watch.bullets(important, bold=False).splitlines() if important else []), []


def done_today(today: date, zone: ZoneInfo | None) -> list[str]:
    return [f"- {task['title']}" for task in store.list_tasks("done", 50) if (task.get("updated") or 0) >= midnight(today, zone)]


def section(heading: str, lines: list[str]) -> str:
    return f"{heading}\n" + "\n".join(lines) if lines else ""


def plain_headline(text: str) -> str:
    kept = "".join(" " if character.isspace() else character for character in text
                   if character.isspace() or not unicodedata.category(character).startswith("C"))
    return " ".join(kept.split())[:HEADLINE_CHARS]


def headlines(call_tool, query: str) -> tuple[list[str], list[str]]:
    result = str(call_tool(NEWS_TOOL, {"query": query, "results": NEWS_RESULTS, "recent": "day"}))
    titles = []
    for line in ([] if SEARCH_FAILED.match(result.strip()) else result.splitlines()):
        found = SEARCH_TITLE.match(line)
        title = plain_headline(found["title"]) if found else ""
        if title and title not in titles:
            titles.append(title)
    if not titles:
        return [], ["I couldn't get the news headlines just now."]
    return [f"- {title}" for title in titles[:MAX_HEADLINES]], []


def unread_count(call_tool) -> tuple[list[str], list[str]]:
    emails, problem = email_watch.fetch(call_tool, email_watch.UNREAD_QUERY)
    if problem:
        return [], [f"I couldn't count your unread email ({problem})."]
    if not emails:
        return ["No unread email."], []
    count = f"{len(emails)} or more" if len(emails) >= email_watch.MAX_EMAILS else str(len(emails))
    return [f"Unread email: {count}."], []


def without_link_marks(text: str) -> str:
    return "".join(character if character in MARKS_IN_A_NAME or unicodedata.category(character)[0] in "LMN" else " "
                   for character in text)


def outside_name(name: str) -> str:
    cleaned = email_watch.clean(without_link_marks(plain_headline(name)))
    return f'"{cleaned[:MOST_NAME_CHARS].strip() or UNNAMED}"'


def listed(shown: list[str], total: int) -> str:
    more = total - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def groups_told(waiting: mail_sorter.Waiting) -> tuple[frozenset, str]:
    shown = [f"{outside_name(name)} ({count})" for name, count in waiting.counts[:MOST_NAMES]]
    return waiting.mails, f"Mail that needs an answer: {listed(shown, len(waiting.counts))}." if shown else ""


def mail_groups(now: float) -> tuple[frozenset, str, list[str]]:
    try:
        return *mail_sorter.waiting(now, groups_told), []
    except WebAppError:
        return frozenset(), "", ["I couldn't check MailSorter just now."]


def changes_told(changes: api_watchtower.Changes) -> str:
    return " ".join(f"{label}: {listed([outside_name(name) for name in names[:MOST_NAMES]], len(names))}."
                    for label, names in (("APIs down", changes.down), ("APIs back up", changes.back)) if names)


def api_changes(now: float) -> tuple[str, list[str]]:
    try:
        return api_watchtower.changes(now, changes_told), []
    except WebAppError:
        return "", ["I couldn't check API Watchtower just now."]


def compose(kind: str, call_tool, complete, place: dict | None = None, now: float | None = None,
            extras: frozenset = frozenset(), news_query: str = NEWS_QUERY, zone: ZoneInfo | None = None) -> list[tuple[str, str]]:
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now, zone).date()
    day = today if kind == "morning" else today + timedelta(days=1)
    events, problems = calendar(day, today, zone)
    waiting, groups_line, groups_problems = mail_groups(now)
    apis_line, apis_problems = api_changes(now)
    important, email_problems = email(call_tool, complete, waiting) if kind == "morning" else ([], [])
    unread, unread_problems = unread_count(call_tool) if "unread" in extras else ([], [])
    news, news_problems = headlines(call_tool, news_query) if "news" in extras else ([], [])
    parts = [
        ("greeting", "Good morning. Here's your day." if kind == "morning" else "Good evening. Here's tomorrow."),
        ("summary", " ".join(servers(call_tool) + weather_line(kind, place, zone) + unread + problems + email_problems
                             + unread_problems + news_problems + groups_problems + apis_problems)),
        ("mail_groups", groups_line),
        ("apis", apis_line),
        ("calendar", section("Calendar:", events)),
        ("reminders", section("Reminders:", reminders(day, zone))),
        ("deadlines", section("Deadlines coming up:", deadlines(DEADLINE_DAYS[kind], now, zone))),
        ("email", section("Important email:", important)),
        ("news", section("News headlines:", news)),
        ("done", section("Done today:", done_today(today, zone)) if kind == "evening" else ""),
    ]
    return [(name, text) for name, text in parts if text]


def joined(parts: list[tuple[str, str]]) -> str:
    return "\n\n".join(text for _, text in parts)


def for_the_chat(parts: list[tuple[str, str]]) -> str:
    kept = joined([(name, text) for name, text in parts if name not in UNTRUSTED_PARTS])
    left_out = ", ".join(UNTRUSTED_PARTS[name] for name, _ in parts if name in UNTRUSTED_PARTS)
    return kept + (f"\n\n({left_out[:1].upper()}{left_out[1:]} were sent to Updates.)" if left_out else "")


def build(kind: str, call_tool, complete, place: dict | None = None, now: float | None = None, zone: ZoneInfo | None = None) -> str:
    return joined(compose(kind, call_tool, complete, place, now, zone=zone))
