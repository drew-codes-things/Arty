import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import calendar_feed
import date_gap
from date_gap import DatedWords, TextScan, TimedMessage

TOOL = "day_meant"
MOST_QUESTION_CHARS = 200
MOST_QUOTE_CHARS = 80
DAYS_IN_WEEK = 7
MEANT, BEFORE, AFTER, AGO, WEEK = "meant", "before", "after", "ago", "week"
WEEK_OFFSETS = {"last": -1, "this": 0, "next": 1}
WHOSE = {"user": "your message", "assistant": "my message"}
LEAD = {True: "Yes. ", False: "No. "}
ANSWER = "{lead}\"{words}\" in {whose} on {sent} meant {day}: {relation}."
WHICH_MESSAGE = "Do you mean {choices}?"
WHICH_MESSAGE_CHOICE = "\"{words}\" in {whose} ({day})"
WHICH_WORDS = "Which do you mean: {choices}?"
WHICH_CHOICE = "\"{words}\" ({day})"
WHICH_NIGHT = "{whose} at {clock} on {sent} said \"{words}\". Did that mean {same} (once that night was over) or {next}?"

OPENING = r"\s*(?:(?:and|so|ok|okay|sorry|wait|hmm|um|but|also)[,\s]+)*"
CLOSING = r"(?:[,\s]+then)?[\s?.!]*"
POINTER = r"(?:that|this|it)"
SPEAKER = r"(?:that|this|it|you|i)"
ASK_DAY = r"(?:which|what)\s+(?:day|date)"
QUOTE_FORM = (rf"\"[^\"]{{1,{MOST_QUOTE_CHARS}}}\"|\u201c[^\u201c\u201d]{{1,{MOST_QUOTE_CHARS}}}\u201d|"
              rf"\u2018[^\u2018\u2019]{{1,{MOST_QUOTE_CHARS}}}\u2019|(?<!\w)'[^']{{1,{MOST_QUOTE_CHARS}}}'(?!\w)")
MESSAGE_NAMED = (r"(?:in|from)\s+(?:my|your|the|that)\s+(?:(?P<which>last|first|earlier|previous|latest)\s+)?"
                 r"(?:message|reply|answer|text)")
MOST_NAMED_CHARS = 40
QUESTION_FORMS = (
    (MEANT, rf"{ASK_DAY}\s+(?:did|does|do|would)\s+{SPEAKER}\s+mean(?:t)?(?:\s+{MESSAGE_NAMED})?"),
    (MEANT, rf"{ASK_DAY}\s+(?:was|is)\s+(?:that|this)(?:\s+meant)?(?:\s+{MESSAGE_NAMED})?"),
    (MEANT, rf"(?:when|{ASK_DAY})\s+(?:was|is|did|does)\s+(?P<quote>{QUOTE_FORM})(?:\s+mean(?:t)?)?(?:\s+{MESSAGE_NAMED})?"),
    (MEANT, rf"{ASK_DAY}\s+(?:was|is|did|does)\s+(?P<named>[^?.!\"\u201c\u201d]{{1,{MOST_NAMED_CHARS}}}?)(?:\s+mean(?:t)?)?"
            rf"\s+{MESSAGE_NAMED}"),
    (BEFORE, rf"(?:was|is)\s+{POINTER}\s+(?:already\s+)?(?P<side>before|after)\s+today"),
    (BEFORE, rf"(?:was|is)\s+{POINTER}\s+(?:already\s+)?in\s+the\s+past"),
    (BEFORE, rf"(?:has|had)\s+{POINTER}\s+(?:already\s+)?passed(?:\s+already)?"),
    (AGO, rf"how\s+(?:long|many\s+days)\s+ago\s+(?:was|is)\s+{POINTER}"),
    (WEEK, rf"(?:was|is)\s+{POINTER}\s+(?P<week>this|last|next)\s+week"),
)
QUESTIONS = tuple((kind, re.compile(rf"{OPENING}(?:{form}){CLOSING}", re.IGNORECASE)) for kind, form in QUESTION_FORMS)
QUOTE_MARKS = "\"'\u201c\u201d\u2018\u2019"
FIRST, EARLIER = "first", "earlier"
OWN_WORDS = re.compile(r"\bmy\s+(?:last\s+|first\s+|latest\s+|earlier\s+|previous\s+|own\s+)?(?:message|text|words)\b|"
                       r"\bi\s+(?:said|say|wrote|write|meant|mean|asked|told)\b", re.IGNORECASE)
ARTYS_WORDS = re.compile(r"\byour\s+(?:last\s+|first\s+|latest\s+|earlier\s+|previous\s+)?(?:message|reply|answer|text|words)\b|"
                         r"\byou\s+(?:said|say|wrote|write|meant|mean|told|replied)\b", re.IGNORECASE)
LAST_WEEKDAY = re.compile(r"(?<![\w-])last\s+(?P<day>monday|tuesday|wednesday|thursday|friday|saturday|sunday)(?![\w-])",
                          re.IGNORECASE)
YESTERDAY = re.compile(r"(?<![\w-])yesterday(?![\w-])", re.IGNORECASE)
WRITTEN_DATES = (calendar_feed.ISO_DATE, calendar_feed.DAY_MONTH, calendar_feed.MONTH_DAY)
SAME_DAY_GAP = re.compile(r"[^.!?\n]*", re.IGNORECASE)
TWO_DAYS_GAP = re.compile(r"\b(?:or|and|to|until|till|then)\b|[-\u2013/]", re.IGNORECASE)
SAYS_A_YEAR = re.compile(r"\b\d{4}\b")
SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Question:
    kind: str
    week: int = 0
    quote: str | None = None
    named: str | None = None
    which: str | None = None


@dataclass(frozen=True)
class Reading:
    words: str
    start: int
    end: int
    day: date
    clock: tuple[int, int] | None = None
    other_day: date | None = None


@dataclass(frozen=True)
class Found:
    message: TimedMessage
    sent: datetime
    readings: list[Reading]


def kind_of(kind: str, match: re.Match) -> str:
    side = match.groupdict().get("side")
    return AFTER if side and side.lower() == "after" else kind


def question_from(kind: str, match: re.Match) -> Question:
    found = match.groupdict()
    week = WEEK_OFFSETS[found["week"].lower()] if found.get("week") else 0
    quote = found["quote"].strip(QUOTE_MARKS) if found.get("quote") else None
    which = found["which"].lower() if found.get("which") else None
    return Question(kind_of(kind, match), week, quote, found.get("named"), which)


def question_in(text: str) -> Question | None:
    if len(text) > MOST_QUESTION_CHARS:
        return None
    for kind, pattern in QUESTIONS:
        if (match := pattern.fullmatch(text)) is not None:
            return question_from(kind, match)
    return None


def role_asked_about(text: str) -> str | None:
    own, artys = OWN_WORDS.search(text) is not None, ARTYS_WORDS.search(text) is not None
    if own == artys:
        return None
    return "user" if own else "assistant"


def from_dated_words(start: int, words: DatedWords) -> Reading:
    other_day = words.sent.date() if date_gap.is_tomorrow_said_before_dawn(words) else None
    clock = words.clock if words.other_clock is None else None
    return Reading(words.words, start, start + len(words.words), date_gap.day_of(words), clock, other_day)


def last_weekday(match: re.Match, sent: datetime) -> Reading:
    wanted = date_gap.WEEKDAYS.index(match.group("day").lower())
    back = (sent.weekday() - wanted) % DAYS_IN_WEEK or DAYS_IN_WEEK
    return Reading(match.group(0), match.start(), match.end(), sent.date() - timedelta(days=back))


def written_dates(text: str, sent: datetime) -> list[Reading]:
    found = []
    for pattern in WRITTEN_DATES:
        for match in pattern.finditer(text):
            try:
                day = calendar_feed.written_date(match.group(0), sent.date())
            except ValueError:
                continue
            if day is not None:
                found.append(Reading(match.group(0), match.start(), match.end(), day))
    return found


def overlaps(reading: Reading, kept: list[Reading]) -> bool:
    return any(reading.start < other.end and other.start < reading.end for other in kept)


def names_the_weekday_of(reading: Reading, written: Reading, text: str) -> bool:
    start, end = (reading.end, written.start) if reading.end <= written.start else (written.end, reading.start)
    if start > end or SAME_DAY_GAP.fullmatch(text, start, end) is None:
        return False
    weekday = reading.words.split()[-1].lower()
    is_its_weekday = weekday in date_gap.WEEKDAYS and date_gap.WEEKDAYS.index(weekday) == written.day.weekday()
    return is_its_weekday and TWO_DAYS_GAP.search(text, start, end) is None


def is_the_weekday_of_a_date(reading: Reading, written: list[Reading], text: str) -> bool:
    return any(names_the_weekday_of(reading, other, text) for other in written)


def is_a_date_sum(text: str) -> bool:
    return date_gap.COUNTED_FROM_ANOTHER_DAY.search(calendar_feed.TWO_DAYS_AHEAD.sub(" ", text)) is not None


def extra_readings(text: str, sent: datetime) -> list[Reading]:
    found = [Reading(match.group(0), match.start(), match.end(), sent.date() + timedelta(days=2))
             for match in calendar_feed.TWO_DAYS_AHEAD.finditer(text)]
    found += [Reading(match.group(0), match.start(), match.end(), sent.date() - timedelta(days=1)) for match in YESTERDAY.finditer(text)]
    return found + [last_weekday(match, sent) for match in LAST_WEEKDAY.finditer(text)]


def readings_in(text: str, sent: datetime) -> list[Reading]:
    if is_a_date_sum(text):
        return []
    scan = TextScan(text)
    kept = extra_readings(text, sent)
    written = [reading for reading in written_dates(text, sent) if not overlaps(reading, kept)]
    kept += written
    named = [from_dated_words(start, words) for start, words in date_gap.day_words_from(scan, sent, date_gap.clocks_in(scan), set())]
    named += [from_dated_words(match.start(), date_gap.amount_from(match, sent)) for match in date_gap.IN_AMOUNT.finditer(text)]
    kept += [reading for reading in named if not overlaps(reading, kept) and not is_the_weekday_of_a_date(reading, written, text)]
    return sorted(kept, key=lambda reading: reading.start)


def dated(message: TimedMessage, zone) -> Found | None:
    sent = date_gap.sent_in(message, zone)
    if sent is None:
        return None
    readings = readings_in(message.text[:date_gap.MOST_WHOLE_CHARS], sent)
    return Found(message, sent, readings) if readings else None


def plain(text: str) -> str:
    return SPACES.sub(" ", text).strip().lower()


def quoted_place(message: TimedMessage, quote: str) -> tuple[int, int] | None:
    wanted = plain(quote)
    if not wanted:
        return None
    match = re.search(r"\s+".join(re.escape(part) for part in wanted.split(" ")), message.text, re.IGNORECASE)
    return None if match is None else (match.start(), match.end())


def within(found: Found, place: tuple[int, int]) -> Found | None:
    inside = [reading for reading in found.readings if reading.start < place[1] and place[0] < reading.end]
    return Found(found.message, found.sent, inside) if inside else None


def by_role(messages: list[TimedMessage], role: str | None) -> list[TimedMessage]:
    return [message for message in messages if role is None or message.role == role]


def quoted_message(earlier: list[TimedMessage], quote: str, role: str | None, zone) -> Found | None:
    for message in reversed(by_role(earlier, role)):
        place = quoted_place(message, quote)
        if place is not None:
            found = dated(message, zone)
            return None if found is None else within(found, place)
    return None


def nearest_dated(earlier: list[TimedMessage], role: str | None, zone) -> Found | None:
    return next((found for message in reversed(by_role(earlier, role)) if (found := dated(message, zone)) is not None), None)


def first_message(earlier: list[TimedMessage], role: str | None, words: str | None, zone) -> Found | None:
    messages = by_role(earlier, role)
    if not messages:
        return None
    return dated(messages[0], zone) if words is None else quoted_message(messages[:1], words, None, zone)


def last_of(earlier: list[TimedMessage], role: str) -> TimedMessage | None:
    messages = by_role(earlier, role)
    return messages[-1] if messages else None


def latest_exchange(earlier: list[TimedMessage], role: str | None, zone) -> tuple[Found | None, Found | None]:
    if role is not None:
        last = last_of(earlier, role)
        return (None if last is None else dated(last, zone)), None
    lasts = sorted((message for message in (last_of(earlier, "user"), last_of(earlier, "assistant")) if message is not None),
                   key=earlier.index)
    found = [dated_message for message in lasts if (dated_message := dated(message, zone)) is not None]
    if not found:
        return None, None
    return found[-1], found[0] if len(found) > 1 else None


def days_of(found: Found) -> set[date]:
    return {reading.day for reading in found.readings}


def day_words(day: date, today: date, clock: tuple[int, int] | None = None, said: str = "") -> str:
    year = f" {day.year}" if day.year != today.year or SAYS_A_YEAR.search(said) else ""
    at = f", {date_gap.clock_words(clock)}" if clock else ""
    return f"{date_gap.day_and_date(day)}{year}{at}"


def sent_words(sent: datetime) -> str:
    return f"{sent:%a} {sent.day} {sent:%b}"


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def weeks_from(day: date, today: date) -> int:
    return (week_start(day) - week_start(today)).days // DAYS_IN_WEEK


def week_words(day: date, today: date) -> str:
    weeks = weeks_from(day, today)
    if weeks == 0:
        return ", earlier this week" if day < today else ", later this week"
    return {-1: ", last week", 1: ", next week"}.get(weeks, "")


def relation(day: date, today: date) -> str:
    gap = (day - today).days
    if gap == 0:
        return "that's today"
    if gap == -1:
        said = "that was yesterday"
    elif gap == 1:
        said = "that's tomorrow"
    else:
        said = f"that was {-gap} days ago" if gap < 0 else f"that's in {gap} days"
    return said + week_words(day, today)


def lead(question: Question, day: date, today: date) -> str:
    if question.kind == BEFORE:
        return LEAD[day < today]
    if question.kind == AFTER:
        return LEAD[day > today]
    if question.kind == WEEK:
        return LEAD[weeks_from(day, today) == question.week]
    return ""


def one_answer(question: Question, found: Found, reading: Reading, today: date) -> str:
    return ANSWER.format(lead=lead(question, reading.day, today), words=reading.words, whose=WHOSE[found.message.role],
                         sent=sent_words(found.sent), day=day_words(reading.day, today, reading.clock, reading.words),
                         relation=relation(reading.day, today))


def which_night(found: Found, reading: Reading, today: date) -> str:
    return WHICH_NIGHT.format(whose=WHOSE[found.message.role].capitalize(), clock=f"{found.sent:%H:%M}", sent=sent_words(found.sent),
                              words=reading.words, same=day_words(reading.other_day, today), next=day_words(reading.day, today))


def which_words(found: Found, today: date) -> str:
    firsts = {}
    for reading in found.readings:
        firsts.setdefault(reading.day, reading)
    choices = [WHICH_CHOICE.format(words=reading.words, day=day_words(reading.day, today, said=reading.words)) for reading in firsts.values()]
    return WHICH_WORDS.format(choices=", ".join(choices[:-1]) + " or " + choices[-1])


def options_in(founds: tuple[Found, ...]) -> list[tuple[Found, Reading]]:
    firsts = {}
    for found in founds:
        for reading in found.readings:
            firsts.setdefault(reading.day, (found, reading))
    return list(firsts.values())


def which_message(question: Question, first: Found, second: Found, today: date) -> str:
    options = options_in((first, second))
    if len(options) == 1:
        found, reading = options[0]
        return reply_for(question, Found(found.message, found.sent, [reading]), today)
    choices = [WHICH_MESSAGE_CHOICE.format(words=reading.words, whose=WHOSE[found.message.role],
                                           day=day_words(reading.day, today, said=reading.words)) for found, reading in options]
    return WHICH_MESSAGE.format(choices=", ".join(choices[:-1]) + " or " + choices[-1])


def reply_for(question: Question, found: Found, today: date) -> str:
    if len(days_of(found)) > 1:
        return which_words(found, today)
    reading = found.readings[0]
    if reading.other_day is not None:
        return which_night(found, reading, today)
    return one_answer(question, found, reading, today)


def message_asked_about(timed: list[TimedMessage], question: Question, now: datetime) -> tuple[Found | None, Found | None]:
    zone, role = now.tzinfo, role_asked_about(timed[-1].text)
    earlier = timed[-date_gap.MOST_SCANNED_MESSAGES - 1:-1]
    if question.quote is not None:
        return quoted_message(earlier, question.quote, role, zone), None
    if question.which == FIRST:
        return first_message(timed[:-1], role, question.named, zone), None
    if question.named is not None and (found := quoted_message(earlier, question.named, role, zone)) is not None:
        return found, None
    if question.which == EARLIER:
        return nearest_dated(earlier, role, zone), None
    return latest_exchange(earlier, role, zone)


def answer(timed: list[TimedMessage], now: datetime) -> str | None:
    if len(timed) < 2 or timed[-1].role != "user":
        return None
    question = question_in(timed[-1].text)
    if question is None:
        return None
    found, older = message_asked_about(timed, question, now)
    if found is None:
        return None
    if older is not None and days_of(older) != days_of(found):
        return which_message(question, older, found, now.date())
    return reply_for(question, found, now.date())


def turn_answer(zone) -> str | None:
    timed = date_gap.turn_messages()
    return answer(timed, date_gap.now_in(zone)) if timed else None
