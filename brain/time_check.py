import logging
import re
from dataclasses import dataclass

import deadlines
import turn_limits
from timetables import HOURS_ON_A_CLOCK_FACE, MINUTES_IN_DAY, Row, Table, clock, from_hour_and_minute

log = logging.getLogger("brain")

FLAGGED = "{time} (not in the timetable)"
SERVICE, ARRIVAL, DEPARTURE = "service", "arrival", "departure"
NOON_SHIFT = HOURS_ON_A_CLOCK_FACE * 60
MOST_LEAD_CHARS = 60
SHORTEST_SERVICE_NUMBER = 2
QUOTED_CLOCK = re.compile(
    r"(?<![\w:.£$€])(?:(?P<h12>\d{1,2})(?:(?P<sep12>[:.])(?P<m12>\d{2}))?"
    r"(?P<suffix>\s*(?P<half>[ap])(?:\.m\.|m\b))|(?P<h24>\d{1,2}):(?P<m24>\d{2})(?![\d:]))", re.I)
MINUTES_IN_AN_HOUR = 60
TEN_OCLOCK = 10
SENTENCE_BREAK = re.compile(r"(?<=[.!?\n])(?<!\b[ap]\.)(?!\d)")
BETWEEN_VERB_AND_AT = r"(?:\s+(?:from|in|into|to|for|there|[A-Z][\w'-]*))*\s+at\s*$"
ARRIVAL_VERB = r"\b(?:arrives?|arriving|arrival|gets?\s+(?:in|there|to|into)|reach(?:es|ing)?|due)"
DEPARTURE_VERB = r"\b(?:departs?|departing|departure|leaves|leaving)"
LEADS = (
    (SERVICE, re.compile(r"\bthe\s*$", re.I)),
    (ARRIVAL, re.compile(rf"{ARRIVAL_VERB}(?:{BETWEEN_VERB_AND_AT}|\s*$)", re.I)),
    (DEPARTURE, re.compile(rf"{DEPARTURE_VERB}(?:{BETWEEN_VERB_AND_AT}|\s*$)", re.I)),
)


@dataclass(frozen=True)
class QuotedTime:
    start: int
    end: int
    text: str
    readings: frozenset
    kind: str | None
    style: re.Match | None = None


@dataclass(frozen=True)
class Citation:
    rows: tuple
    exact: bool
    relates: bool


def readings_of(match: re.Match) -> set[int]:
    if match.group("h12"):
        value = from_hour_and_minute(int(match.group("h12")), int(match.group("m12") or 0), match.group("half"))
        return {value} if value is not None else set()
    hour_text = match.group("h24")
    hour, minute = int(hour_text), int(match.group("m24"))
    value = from_hour_and_minute(hour, minute)
    if value is None:
        return set()
    could_be_afternoon = 1 <= hour < HOURS_ON_A_CLOCK_FACE and not hour_text.startswith("0")
    return {value, value + NOON_SHIFT} if could_be_afternoon else {value}


def kind_of(text: str, start: int) -> str | None:
    lead = text[max(0, start - MOST_LEAD_CHARS):start]
    return next((kind for kind, pattern in LEADS if pattern.search(lead)), None)


def quoted_times(text: str) -> list[QuotedTime]:
    found = []
    for match in QUOTED_CLOCK.finditer(text):
        readings = readings_of(match)
        if readings:
            found.append(QuotedTime(match.start(), match.end(), match.group(), frozenset(readings), kind_of(text, match.start()),
                                    match))
    return found


def twelve_hour_suffix(suffix: str, afternoon: bool) -> str:
    half = "p" if afternoon else "a"
    return re.sub(r"[ap]", lambda letter: half.upper() if letter.group().isupper() else half, suffix, count=1, flags=re.I)


def in_style(minutes: int, quoted: QuotedTime) -> str:
    hour, minute = divmod(minutes % MINUTES_IN_DAY, MINUTES_IN_AN_HOUR)
    style = quoted.style
    if style is None:
        return clock(minutes)
    if style.group("h12"):
        shown = hour % HOURS_ON_A_CLOCK_FACE or HOURS_ON_A_CLOCK_FACE
        separator = style.group("sep12") or ":"
        clock_part = f"{shown}{separator}{minute:02d}" if style.group("m12") or minute else f"{shown}"
        return clock_part + twelve_hour_suffix(style.group("suffix"), hour >= HOURS_ON_A_CLOCK_FACE)
    padded = style.group("h24").startswith("0") or hour >= TEN_OCLOCK
    return f"{hour:02d}:{minute:02d}" if padded else f"{hour}:{minute:02d}"


def names(name: str, text: str) -> bool:
    return bool(name) and bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I))


def places_named(sentence: str, rows: list[Row]) -> set[str]:
    places = {place for row in rows for place in (row.origin, row.destination) if place}
    longest_first = sorted(places, key=len, reverse=True)
    named, left = set(), sentence
    for place in longest_first:
        if names(place, left):
            named.add(place.casefold())
            left = re.sub(rf"(?<!\w){re.escape(place)}(?!\w)", " ", left, flags=re.I)
    return named


def is_named(place: str, named: set[str]) -> bool:
    return place.casefold() in named


def numbers(service: str, sentence: str) -> bool:
    return bool(re.search(rf"(?<![\w:.]){re.escape(service)}(?!\w|[:.]\d)", sentence, re.I))


def by_service_number(sentence: str, rows: list[Row]) -> list[Row]:
    return [row for row in rows if len(row.service) >= SHORTEST_SERVICE_NUMBER and numbers(row.service, sentence)]


def by_departure(times: list[QuotedTime], rows: list[Row]) -> list[Row]:
    services = [quoted for quoted in times if quoted.kind == SERVICE]
    return [row for row in rows if any(row.departs % MINUTES_IN_DAY in quoted.readings for quoted in services)]


def fits_places(row: Row, named: set[str]) -> bool:
    return not named or is_named(row.destination, named) or is_named(row.origin, named)


def citation_of(sentence: str, times: list[QuotedTime], rows: list[Row]) -> Citation:
    named = places_named(sentence, rows)
    numbered = [row for row in by_service_number(sentence, rows) if fits_places(row, named)]
    if numbered:
        return Citation(tuple(numbered), len(numbered) == 1, True)
    departing = [row for row in by_departure(times, rows) if fits_places(row, named)]
    if departing:
        return Citation(tuple(departing), len(departing) == 1, True)
    paired = [row for row in rows if is_named(row.origin, named) and is_named(row.destination, named)]
    names_a_service = bool(named) and any(quoted.kind == SERVICE for quoted in times)
    return Citation(tuple(paired), False, bool(paired) or names_a_service)


def value_of(row: Row, kind: str) -> int:
    return row.arrives if kind == ARRIVAL else row.departs


def corrected(quoted: QuotedTime, citation: Citation, may_rewrite: bool = True) -> str | None:
    expected = {value_of(row, quoted.kind) % MINUTES_IN_DAY for row in citation.rows}
    if quoted.readings & expected:
        return None
    if may_rewrite and citation.exact and quoted.kind != SERVICE:
        return in_style(value_of(citation.rows[0], quoted.kind), quoted)
    return FLAGGED.format(time=quoted.text)


def checked_sentence(sentence: str, rows: list[Row], allowed: set[int], may_rewrite: bool = True) -> str:
    times = quoted_times(sentence)
    candidates = [quoted for quoted in times if quoted.kind and not quoted.readings & allowed]
    if not candidates:
        return sentence
    citation = citation_of(sentence, times, rows)
    if not citation.relates:
        return sentence
    for quoted in reversed(candidates):
        fixed = corrected(quoted, citation, may_rewrite)
        if fixed is not None:
            log.info("a quoted time didn't match the timetable row it cites: %s became %s", turn_limits.for_the_log(quoted.text), turn_limits.for_the_log(fixed))
            sentence = sentence[:quoted.start] + fixed + sentence[quoted.end:]
    return sentence


def times_said(texts: list[str], rows: list[Row]) -> set[int]:
    said = {value for text in texts for quoted in quoted_times(text) for value in quoted.readings}
    return said | {minutes for text in texts for minutes in deadlines.said_minutes(text, rows)}


def checked_reply(reply: str, tables: list[Table], allowed: set[int], may_rewrite: bool = True) -> str:
    rows = [row for table in tables for row in table.rows]
    if not rows or not reply:
        return reply
    return "".join(checked_sentence(sentence, rows, allowed, may_rewrite) for sentence in SENTENCE_BREAK.split(reply))
