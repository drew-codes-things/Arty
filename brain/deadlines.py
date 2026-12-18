import re
from dataclasses import dataclass, replace

from timetables import HOURS_ON_A_CLOCK_FACE, MINUTES_IN_DAY, MINUTES_IN_HOUR, Row, from_hour_and_minute

NOON = HOURS_ON_A_CLOCK_FACE * MINUTES_IN_HOUR
HALF_A_DAY = NOON
LATE_SLACK_MINUTES = 3 * MINUTES_IN_HOUR
SMALL_HOURS_END = 5 * MINUTES_IN_HOUR
LATE_EVENING = 20 * MINUTES_IN_HOUR
HOUR_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
              "eleven": 11, "twelve": 12}
MIDDAY_WORDS = ("noon", "midday")
MIDNIGHT_WORDS = ("midnight",)
PART_MINUTES = {"half": 30, "half past": 30, "quarter past": 15, "quarter to": -15}
DEADLINE = re.compile(
    r"\b(?P<by>by|before|no later than|not later than)\s+(?:about\s+|around\s+|roughly\s+)?"
    r"(?:(?P<part>half\s+past|quarter\s+past|quarter\s+to|half)\s+)?"
    rf"(?P<hour>\d{{1,2}}|{'|'.join(HOUR_WORDS)}|{'|'.join(MIDDAY_WORDS + MIDNIGHT_WORDS)})(?:[:.](?P<minute>\d{{2}}))?"
    r"(?!\d)(?!(?![ap]\.?m\b)[a-z])"
    r"(?:\s*o'?clock)?(?:\s*(?P<half>[ap])\.?m\b\.?)?", re.I)
EVENING = re.compile(r"\b(?:tonight|this evening|in the evening|this afternoon|in the afternoon|midnight|at night)\b", re.I)
NIGHT = re.compile(r"\b(?:tonight|at night|midnight|overnight)\b", re.I)
MORNING = re.compile(r"\b(?:this morning|in the morning|tomorrow morning|for breakfast|before work)\b", re.I)
STRICT = "before"


@dataclass(frozen=True)
class Deadline:
    minutes: int
    inclusive: bool

    def met_by(self, arrives: int) -> bool:
        return arrives <= self.minutes if self.inclusive else arrives < self.minutes


def fits_the_rows(minutes: int, rows: list[Row]) -> bool:
    arrivals = [row.arrives for row in rows]
    return bool(arrivals) and min(arrivals) <= minutes <= max(arrivals) + LATE_SLACK_MINUTES


def distance_from_rows(minutes: int, rows: list[Row]) -> int:
    arrivals = [row.arrives for row in rows]
    if not arrivals:
        return 0
    return max(min(arrivals) - minutes, minutes - max(arrivals), 0)


def runs_late(rows: list[Row]) -> bool:
    return any(row.arrives >= LATE_EVENING for row in rows)


def is_in_the_small_hours(minutes: int) -> bool:
    return 0 <= minutes < SMALL_HOURS_END


def coming_night(minutes: int, text: str, rows: list[Row]) -> int:
    after_the_evening = NIGHT.search(text) or (runs_late(rows) and not MORNING.search(text))
    return minutes + MINUTES_IN_DAY if is_in_the_small_hours(minutes) and after_the_evening else minutes


def on_the_night(rows: list[Row], deadline: Deadline) -> list[Row]:
    if deadline.minutes < MINUTES_IN_DAY:
        return rows
    return [replace(row, departs=row.departs + MINUTES_IN_DAY, arrives=row.arrives + MINUTES_IN_DAY)
            if is_in_the_small_hours(row.departs) else row for row in rows]


def readings_for_hour(hour: int, minute: int, text: str, rows: list[Row]) -> list[int]:
    if hour == HOURS_ON_A_CLOCK_FACE:
        return [(MINUTES_IN_DAY if EVENING.search(text) else NOON) + minute]
    morning = coming_night(hour * MINUTES_IN_HOUR + minute, text, rows)
    evening = hour * MINUTES_IN_HOUR + minute + HALF_A_DAY
    if NIGHT.search(text) and morning >= MINUTES_IN_DAY:
        return [morning]
    if EVENING.search(text):
        return [evening]
    if MORNING.search(text):
        return [morning]
    fitting = [reading for reading in (morning, evening) if fits_the_rows(reading, rows)]
    if fitting:
        return fitting
    return [min((morning, evening), key=lambda reading: distance_from_rows(reading, rows))]


def readings_of(found: re.Match, text: str, rows: list[Row]) -> list[int]:
    word = found.group("hour").lower()
    if word in MIDDAY_WORDS:
        return [NOON]
    if word in MIDNIGHT_WORDS:
        return [MINUTES_IN_DAY]
    hour = HOUR_WORDS.get(word, int(word) if word.isdigit() else -1)
    minute = int(found.group("minute") or 0)
    if found.group("half"):
        exact = from_hour_and_minute(hour, minute, found.group("half"))
        return [coming_night(exact, text, rows)] if exact is not None else []
    written_as_24_hours = word.startswith("0") or not 1 <= hour <= HOURS_ON_A_CLOCK_FACE
    if written_as_24_hours:
        exact = from_hour_and_minute(hour, minute)
        return [coming_night(exact, text, rows)] if exact is not None else []
    return readings_for_hour(hour, minute, text, rows)


def deadline_readings(text: str, rows: list[Row]) -> list[Deadline]:
    found = DEADLINE.search(text or "")
    if not found:
        return []
    part = PART_MINUTES.get(" ".join((found.group("part") or "").lower().split()), 0)
    inclusive = found.group("by").lower() != STRICT
    return [Deadline(reading + part, inclusive) for reading in readings_of(found, text, rows)]


def deadline_in(text: str, rows: list[Row]) -> Deadline | None:
    readings = deadline_readings(text, rows)
    return readings[0] if len(readings) == 1 else None


def said_minutes(text: str, rows: list[Row]) -> set[int]:
    return {deadline.minutes for deadline in deadline_readings(text, rows)}
