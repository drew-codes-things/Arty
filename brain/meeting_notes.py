import re
from datetime import date, datetime, timedelta

import calendar_feed

MOMENT = "%a %d %b %Y, %H:%M"
HEADER = "Meeting note: {title} ({started})"
HEADER_LINE = re.compile(r"Meeting note: .* \(\w{3} (?P<day>\d{2}) (?P<month>\w{3}) (?P<year>\d{4}), (?P<hour>\d{2}):(?P<minute>\d{2})\)")
ACTION_ITEMS = "\n\n## Promises and action items\n"
SUMMARY = "\n\n## Summary\n"
TRANSCRIPT = "\n\n## Transcript\n"
NO_ACTION_ITEMS = "None were heard."
SOME_MISSED = "(This list may be missing some: check the transcript.)"
NO_SUMMARY = "Arty couldn't write a summary of this one. The transcript below is complete."
WHO_IS_WHO = ("(From recorded meetings. The speaker names are the transcriber's, and it isn't known which speaker is the user. "
              "Say who promised what, and say so when it isn't clear whether that was the user.)")
MEETING = re.compile(r"\bmeetings?\b", re.IGNORECASE)
DAY = re.compile(r"\b(?:(?P<last>last)\s+)?(?P<day>today|yesterday|" + "|".join(calendar_feed.WEEKDAYS) + r")\b", re.IGNORECASE)
WORD = re.compile(r"\w+")
SHORTEST_WORD_CHARS = 3
DAYS_IN_WEEK = 7
DAYS_IN_YEAR = 365
DAYS_IN_MONTH = 30
SAYS_NOTHING = frozenset(
    "the and for from with about that this what when where which who how did does was were are have has had you your our "
    "they them their she her his him everyone anyone someone say said tell told talk talked discuss discussed decide decided "
    "promise promised promises agree agreed offer offered commit committed action actions item items note notes meeting "
    "meetings last today yesterday next any all can could would will not but the most recent latest".split()) | frozenset(calendar_feed.WEEKDAYS)
MOST_MEETINGS = 3
MOST_HEAD_CHARS = 2000
MOST_LINES = 8
MOST_LINE_CHARS = 300


def written(title: str, started: float, items: list[str], is_whole: bool, summary: str, transcript: str) -> str:
    lines = [f"- {item}" for item in items] + ([] if is_whole else [SOME_MISSED])
    listed = "\n".join(lines) or NO_ACTION_ITEMS
    header = HEADER.format(title=title, started=datetime.fromtimestamp(started).strftime(MOMENT))
    return f"{header}{ACTION_ITEMS}{listed}{SUMMARY}{summary or NO_SUMMARY}{TRANSCRIPT}{transcript}"


def without_transcript(text: str) -> str:
    return text.partition(TRANSCRIPT)[0]


def started_of(text: str) -> datetime | None:
    header = HEADER_LINE.fullmatch(text.partition("\n")[0])
    if header is None or (month := calendar_feed.MONTHS.get(header["month"].lower())) is None:
        return None
    try:
        return datetime(int(header["year"]), month, *(int(header[part]) for part in ("day", "hour", "minute")))
    except ValueError:
        return None


def is_meeting(text: str) -> bool:
    return started_of(text) is not None


def words_asked(query: str) -> list[str]:
    words = [word for word in WORD.findall(query.lower()) if len(word) >= SHORTEST_WORD_CHARS]
    return [word for word in words if word not in SAYS_NOTHING]


def _written_day(query: str, today: date) -> date | None:
    try:
        found = calendar_feed.written_date(query, today, DAYS_IN_YEAR - 1)
        if found is not None and found > today:
            found = calendar_feed.written_date(query, today - timedelta(days=DAYS_IN_MONTH))
    except ValueError:
        return None
    return found


def days_asked(query: str, today: date) -> list[date]:
    if (named := _written_day(query, today)) is not None:
        return [named]
    said, meeting = list(DAY.finditer(query)), MEETING.search(query)
    if not said:
        return []
    nearest = min(said, key=lambda day: abs(day.start() - meeting.start())) if meeting else said[0]
    name = nearest["day"].lower()
    if name in ("today", "yesterday"):
        return [today - timedelta(days=int(name == "yesterday"))]
    back = (today.weekday() - calendar_feed.WEEKDAYS.index(name)) % DAYS_IN_WEEK
    latest = today - timedelta(days=back)
    week_before = latest - timedelta(days=DAYS_IN_WEEK)
    if nearest["last"]:
        return [latest, week_before] if back else [week_before]
    return [latest] if back else [latest, week_before]


def asked_about(texts: dict[int, str], query: str, now: datetime) -> list[int] | None:
    if not MEETING.search(query):
        return None
    started = {note: moment for note, text in texts.items() if (moment := started_of(text)) is not None}
    newest_first = sorted(started, key=started.get, reverse=True)
    if days := days_asked(query, now.date()):
        return next((held for day in days if (held := [note for note in newest_first if started[note].date() == day])), [])
    words = words_asked(query)
    matches = {note: sum(word in texts[note].lower() for word in words) for note in newest_first}
    return sorted(newest_first, key=matches.get, reverse=True)[:MOST_MEETINGS]


def shown(text: str, query: str) -> str:
    head = without_transcript(text)
    if len(head) > MOST_HEAD_CHARS:
        head = head[:MOST_HEAD_CHARS] + "..."
    words = words_asked(query)
    lines = [line for line in text.partition(TRANSCRIPT)[2].splitlines() if any(word in line.lower() for word in words)]
    said = "\n".join(line[:MOST_LINE_CHARS] for line in lines[:MOST_LINES])
    return head + (f"\n\nSaid in it:\n{said}" if said else "") + f"\n(the full note is {len(text)} characters)"
