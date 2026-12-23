"""Turning "when" phrases into schedules, and working out when a schedule runs next.

Repeating schedules are stored as 5-field cron expressions (minute hour day month
weekday, weekday 0 = Sunday). One-off times ("in 2 hours", "tomorrow 08:00") have
no cron and run once. All times are the server's local time (Europe/London).
"""
import calendar
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import spoken_time

WEEKDAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
CRON_RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 6)]
SEARCH_LIMIT = timedelta(days=366 * 8 + 2)
HELP = (
    "Use e.g. 'daily 08:00', 'weekdays 07:30', 'mondays 09:00', 'every 2 hours', 'hourly', "
    "'in 30 minutes', 'tomorrow 18:00', '2026-12-24 09:00', or a cron expression like '0 8 * * 1-5'."
)


SPOKEN_AMOUNTS = [(r"\bhalf an hour\b", "30 minutes"), (r"\b(a|an|one) (second|minute|hour|day|week|month)\b", r"1 \2"),
                  (r"\ba couple of (seconds|minutes|hours|days|weeks|months)\b", r"2 \1"),
                  (r"\ba few (seconds|minutes|hours|days|weeks|months)\b", r"3 \1")]
RELATIVE = re.compile(r"in (\d+) (seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?)")
DAYS_FROM_NOW = re.compile(r"in (\d+) (days?|weeks?|months?) at (\d\d):(\d\d)")
UNIT_SECONDS = {"sec": 1, "min": 60, "hou": 3600, "hrs": 3600, "hr": 3600, "day": 86400, "wee": 7 * 86400}
CLOCK_UNITS = ("sec", "min", "hou", "hrs", "hr")
MAX_AHEAD = timedelta(days=366 * 10)
TOO_FAR = "That's too far ahead: I can set things up to 10 years away."
INTERVAL = re.compile(r"every (\d+)([mh])")
EVERY_FEW_MINUTES = re.compile(r"\*/([1-9]\d*) \* \* \* \*")
EVERY_FEW_HOURS = re.compile(r"0 \*(?:/([1-9]\d*))? \* \* \*")
MINUTES_IN_HOUR = 60
HOURS_IN_DAY = 24
YEARLY = re.compile(r"\b(every|each|yearly|annually)\b")
WEEKDAY_NAMED = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)")
PARTS_OF_DAY = [("morning", (9, 0)), ("afternoon", (14, 0)), ("evening", (18, 0)), ("tonight", (20, 0)), ("night", (20, 0))]
DAY_AFTER_TOMORROW = "overmorrow"
DAYS_AHEAD = {"today": 0, "tonight": 0, "tomorrow": 1, DAY_AFTER_TOMORROW: 2}
DAY_WORD = re.compile(r"\b(?:today|tonight|tomorrow|overmorrow)(?: (?:morning|afternoon|evening|night))?\b")
LEADING_DAY_WORD = re.compile(r"(today|tonight|tomorrow|overmorrow)\b")
REPEATING = re.compile(r"\b(?:every|each|daily|weekdays|weekends)\b")
AFTER_MIDDAY_PARTS = re.compile(r"\b(?:afternoon|evening|tonight|night|after work)\b")
AFTER_WORK = re.compile(r"\s*\bafter work\b\s*")
NIGHT_PARTS = re.compile(r"\b(?:tonight|night)\b")
MORNING_PART = re.compile(r"\bmorning\b")
SAYS_AM_OR_PM_OR_WORD = re.compile(r"\d\s*(?:am|pm)\b|\b(?:noon|midday|midnight)\b")
SAYS_MINUTES = re.compile(r"\d:\d\d")
NOON_HOUR = 12
MIDNIGHT = (0, 0)
SMALL_HOURS_END = (5, 0)
DAYS_IN_WEEK = 7
WEEKDAY_YESTERDAY_AHEAD = 6
UNREAD_TIME = "I couldn't read the time in '{when}'. What time do you mean, e.g. 'tomorrow 18:00'?"
TIME_PASSED = "That time has already passed."
LAST_NIGHT_GRACE_DAYS = 1
DAYS_THAT_NEED_A_TIME = ("today", "tomorrow", "day after tomorrow", "the day after tomorrow")


# "at 6" with no am/pm: how people usually mean it (1-6 afternoon/evening, 7-11 morning, 12 midday).
BARE_HOUR = re.compile(r"\bat (\d{1,2})\b(?!\s*(?:[:./\d]|am|pm|st|nd|rd|th)\b)", re.IGNORECASE)
LAST_AFTERNOON_HOUR = 6


def _clock(text: str) -> tuple[int, int] | None:
    """The time of day in the text: the first number with minutes or am/pm (so "25 Oct 14:00" is 14:00),
    else noon / midnight, else a bare hour after "at"."""
    match = next((m for m in re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text, re.IGNORECASE)
                  if m.group(2) is not None or m.group(3) is not None), None)
    if not match:
        if re.search(r"\b(noon|midday)\b", text, re.IGNORECASE):
            return 12, 0
        if re.search(r"\bmidnight\b", text, re.IGNORECASE):
            return 0, 0
        if bare := BARE_HOUR.search(text):
            hour = int(bare.group(1))
            if 1 <= hour <= LAST_AFTERNOON_HOUR:
                return hour + 12, 0
            return (hour, 0) if hour <= 23 else None
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _day_word_first(phrase: str) -> str:
    found = DAY_WORD.search(phrase)
    if found is None or found.start() == 0 or REPEATING.search(phrase):
        return phrase
    rest = " ".join((phrase[:found.start()] + phrase[found.end():]).split())
    return f"{found.group(0)} {rest}"


def _in_part_of_day(clock: tuple[int, int] | None, phrase: str) -> tuple[int, int] | None:
    if clock is None or SAYS_AM_OR_PM_OR_WORD.search(phrase):
        return clock
    hour, minute = clock
    is_a_bare_hour = SAYS_MINUTES.search(phrase) is None
    if MORNING_PART.search(phrase) and hour > NOON_HOUR and is_a_bare_hour:
        return hour - NOON_HOUR, minute
    if NIGHT_PARTS.search(phrase):
        if hour == NOON_HOUR:
            return MIDNIGHT[0], minute
        if (hour - NOON_HOUR, minute) < SMALL_HOURS_END and hour > NOON_HOUR and is_a_bare_hour:
            return hour - NOON_HOUR, minute
        if (hour, minute) < SMALL_HOURS_END:
            return clock
    if AFTER_MIDDAY_PARTS.search(phrase) and 1 <= hour < NOON_HOUR:
        return hour + NOON_HOUR, minute
    return clock


def nights_small_hours_shift(ahead: int, clock: tuple[int, int], phrase: str, now: datetime) -> int:
    is_tonights_midnight = ahead == 0 and clock == MIDNIGHT
    is_in_the_small_hours = NIGHT_PARTS.search(phrase) is not None and clock < SMALL_HOURS_END
    if not is_in_the_small_hours and not is_tonights_midnight:
        return 0
    is_tonight = ahead == 0 and WEEKDAY_NAMED.search(phrase) is None
    said_during_the_night = is_tonight and (now.hour, now.minute) < SMALL_HOURS_END
    return 0 if said_during_the_night and clock > (now.hour, now.minute) else 1


def is_a_night_time(clock: tuple[int, int], phrase: str) -> bool:
    return clock < SMALL_HOURS_END and (NIGHT_PARTS.search(phrase) is not None or clock == MIDNIGHT)


def written_date_grace_days(clock: tuple[int, int] | None, phrase: str, now: datetime) -> int:
    is_still_last_night = (now.hour, now.minute) < SMALL_HOURS_END
    return LAST_NIGHT_GRACE_DAYS if clock and is_still_last_night and is_a_night_time(clock, phrase) else 0


def written_moment(day: date, clock: tuple[int, int], phrase: str, now: datetime) -> datetime:
    at = datetime.combine(day, datetime.min.time()).replace(hour=clock[0], minute=clock[1])
    if at > now:
        return at
    if is_a_night_time(clock, phrase):
        night_start = now - timedelta(hours=SMALL_HOURS_END[0], minutes=SMALL_HOURS_END[1])
        same_night = at + timedelta(days=1)
        if same_night > now and same_night.date() == night_start.date() + timedelta(days=1):
            return same_night
    raise ValueError(TIME_PASSED)


def days_to_weekday_night(ahead: int, clock: tuple[int, int], phrase: str, now: datetime) -> int:
    is_the_night_going_on = (ahead == WEEKDAY_YESTERDAY_AHEAD and WEEKDAY_NAMED.search(phrase) is not None
                             and NIGHT_PARTS.search(phrase) is not None and (now.hour, now.minute) < clock < SMALL_HOURS_END)
    return ahead - DAYS_IN_WEEK if is_the_night_going_on else ahead


def _days_ahead(day_word: str, clock: tuple[int, int], phrase: str, now: datetime) -> int:
    ahead = DAYS_AHEAD[day_word]
    return ahead + nights_small_hours_shift(ahead, clock, phrase, now)


def _months_later(moment: datetime, months: int) -> datetime:
    month_index = moment.month - 1 + months
    year, month = moment.year + month_index // 12, month_index % 12 + 1
    return moment.replace(year=year, month=month, day=min(moment.day, calendar.monthrange(year, month)[1]))


def on_the_wall(at: float, zone: ZoneInfo | None) -> datetime:
    return datetime.fromtimestamp(at, zone).replace(tzinfo=None)


def _by_the_clock(start: datetime, seconds: int, zone: ZoneInfo | None) -> datetime:
    if seconds > MAX_AHEAD.total_seconds():
        raise ValueError(TOO_FAR)
    return on_the_wall(start.replace(tzinfo=zone).timestamp() + seconds, zone)


def _relative(amount: int, unit: str, exact_now: datetime, zone: ZoneInfo | None) -> datetime:
    try:
        if unit.startswith("month"):
            if amount > MAX_AHEAD.days // 28:
                raise ValueError(TOO_FAR)
            at = _months_later(exact_now, amount)
        elif unit[:3] in CLOCK_UNITS:
            at = _by_the_clock(exact_now, amount * UNIT_SECONDS[unit[:3]], zone)
        else:
            at = exact_now + timedelta(seconds=amount * UNIT_SECONDS[unit[:3]])
    except (OverflowError, OSError):
        raise ValueError(TOO_FAR) from None
    if at - exact_now > MAX_AHEAD:
        raise ValueError(TOO_FAR)
    return at


def _first_of_even_repeats(cron: str, now: datetime, zone: ZoneInfo | None) -> datetime:
    return _by_the_clock(now, int((next_run(cron, now) - now).total_seconds()), zone)


def _repeat_every(amount: int, unit: str) -> str:
    if unit == "minutes":
        if not 5 <= amount <= 59:
            raise ValueError("Repeat every 5 to 59 minutes, or use hours.")
        return f"*/{amount} * * * *" if MINUTES_IN_HOUR % amount == 0 else f"every {amount}m"
    if not 1 <= amount <= 23:
        raise ValueError("Repeat every 1 to 23 hours, or use daily.")
    return f"0 */{amount} * * *" if HOURS_IN_DAY % amount == 0 else f"every {amount}h"


def in_plain_words(when: str) -> str:
    spoken = spoken_time.read(when)
    if spoken:
        return spoken.written()
    if spoken_time.is_unsure(when):
        raise ValueError(UNREAD_TIME.format(when=when.strip()))
    return spoken_time.in_digits(when)


def _spoken_plainly(when: str) -> str:
    phrase = " ".join(in_plain_words(when).lower().replace(",", " ").split())
    for spoken, plain in SPOKEN_AMOUNTS:
        phrase = re.sub(spoken, plain, phrase)
    return phrase


def counts_from_now(when: str) -> bool:
    return RELATIVE.fullmatch(_spoken_plainly(when)) is not None


def _is_open_today(when: str, clock: tuple[int, int]) -> bool:
    spoken = spoken_time.read(when)
    return spoken is not None and spoken.day == "today" and spoken.is_open() and clock[0] < NOON_HOUR


def parse_when(when: str, now: datetime | None = None, zone: ZoneInfo | None = None) -> tuple[str | None, datetime, str]:
    """Return (cron or None for one-off, first run time, human description). Raises ValueError."""
    exact_now = (now or datetime.now()).replace(microsecond=0)
    now = exact_now.replace(second=0)
    phrase = _spoken_plainly(when)
    if not phrase:
        raise ValueError(HELP)
    phrase = re.sub(r"\btmrw\b", "tomorrow", phrase)
    after_work = AFTER_WORK.search(phrase) is not None
    phrase = " ".join(AFTER_WORK.sub(" ", phrase).split())
    phrase = re.sub(r"\b(?:the )?day after tomorrow\b", DAY_AFTER_TOMORROW, phrase)
    phrase = re.sub(r"\bin the (morning|afternoon|evening)\b", r"\1", phrase)
    phrase = _day_word_first(phrase)
    phrase = re.sub(r"^(on|at) (?=(mon|tue|wed|thu|fri|sat|sun|today|tonight|tomorrow))", "", phrase)
    phrase = re.sub(r"\bthis (morning|afternoon|evening)\b", r"today \1", phrase)
    said_next = bool(re.match(r"next (mon|tue|wed|thu|fri|sat|sun)", phrase))
    phrase = re.sub(r"^next (?=(mon|tue|wed|thu|fri|sat|sun))", "", phrase)
    if re.fullmatch(r"\d{1,2}(:\d{2})?\s*(am|pm)?|noon|midday|midnight|morning|afternoon|evening", phrase):
        phrase = f"at {phrase}"  # just a time: the next time it comes round

    if re.fullmatch(r"[\d*/,\-]+( [\d*/,\-]+){4}", phrase):
        _parse_cron(phrase)
        return phrase, next_run(phrase, now), f"cron {phrase}"

    relative = RELATIVE.fullmatch(phrase)
    if relative:
        at = _relative(int(relative.group(1)), relative.group(2), exact_now, zone)
        return None, at, f"once at {at:%a %d %b %H:%M}"

    later_day = DAYS_FROM_NOW.fullmatch(phrase)
    if later_day:
        amount, unit, hour, minute = later_day.groups()
        at = _relative(int(amount), unit, exact_now, zone).replace(hour=int(hour), minute=int(minute), second=0)
        return None, at, f"once at {at:%a %d %b %H:%M}"

    every = re.fullmatch(r"every (\d+) (minute|hour)s?", phrase)
    if every:
        cron = _repeat_every(int(every.group(1)), every.group(2) + "s")
        return cron, _first_of_even_repeats(cron, now, zone), phrase
    if phrase in ("hourly", "every hour"):
        return "0 * * * *", _first_of_even_repeats("0 * * * *", now, zone), "every hour"

    clock = _in_part_of_day(_clock(phrase), f"{phrase} after work" if after_work else phrase)
    if clock is None and spoken_time.has_an_unread_time(phrase):
        raise ValueError(UNREAD_TIME.format(when=when.strip()))
    if clock is None:  # "tomorrow morning", "tonight": a sensible time for that part of the day
        clock = next((time for part, time in PARTS_OF_DAY if re.search(rf"\b{part}\b", phrase)), None)
    dated = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", phrase)
    if dated:
        at = written_moment(date(int(dated.group(1)), int(dated.group(2)), int(dated.group(3))), clock or (9, 0), phrase, now)
        return None, at, f"once at {at:%a %d %b %Y %H:%M}"
    import calendar_feed  # imported here because calendar_feed imports this module
    if YEARLY.search(phrase) and not WEEKDAY_NAMED.search(phrase) and (day_month := calendar_feed.day_and_month(phrase)):
        hour, minute = clock or (9, 0)
        cron = f"{minute} {hour} {day_month[0]} {day_month[1]} *"
        first = next_run(cron, now)
        return cron, first, f"every year on {first:%d %b} at {hour:02d}:{minute:02d}"
    if not re.search(r"\b(every|each|daily|weekdays|weekends)\b", phrase):
        day = calendar_feed.written_date(phrase, now.date(), written_date_grace_days(clock, phrase, now))
        if day is not None:
            at = written_moment(day, clock or (9, 0), phrase, now)
            return None, at, f"once at {at:%a %d %b %Y %H:%M}"
    day_word = LEADING_DAY_WORD.match(phrase)
    if day_word or (phrase.startswith("at ") and not WEEKDAY_NAMED.search(phrase)):
        if not clock:
            raise ValueError("Say a time too, e.g. 'tomorrow 08:00'.")
        at = now.replace(hour=clock[0], minute=clock[1])
        if day_word:
            at += timedelta(days=_days_ahead(day_word.group(1), clock, phrase, now))
            if at <= now and _is_open_today(when, clock):
                at += timedelta(hours=NOON_HOUR)
            if at <= now:
                raise ValueError("That time has already passed today.")
        elif at <= now:
            at += timedelta(days=1)
        return None, at, f"once at {at:%a %d %b %H:%M}"

    if clock is None and re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)", phrase):
        clock = (9, 0)  # "Monday" with no time: the morning
    if clock is None:
        raise ValueError(HELP)
    hour, minute = clock
    if re.match(r"(every day|daily|each day|everyday)\b", phrase):
        days, label = "*", "every day"
    elif re.match(r"(weekdays|every weekday)\b", phrase):
        days, label = "1-5", "weekdays"
    elif re.match(r"(weekends|every weekend)\b", phrase):
        days, label = "0,6", "weekends"
    else:
        named = [index for index, day in enumerate(WEEKDAYS) if re.search(rf"\b({day}s?|{day[:3]})\b", phrase)]
        if not named:
            raise ValueError(HELP)
        repeats = re.search(r"\b(every|each)\b", phrase) or any(re.search(rf"\b{WEEKDAYS[i]}s\b", phrase) for i in named)
        if not repeats and len(named) == 1:
            # "Friday 3pm" means the coming Friday, once; "every Friday" or "Fridays" repeats.
            ahead = (named[0] - int(now.strftime("%w"))) % 7 or (7 if said_next else 0)
            ahead = ahead if said_next else days_to_weekday_night(ahead, clock, phrase, now)
            ahead += nights_small_hours_shift(ahead, clock, phrase, now)
            at = (now + timedelta(days=ahead)).replace(hour=hour, minute=minute)
            if at <= now:
                at += timedelta(days=7)
            return None, at, f"once at {at:%a %d %b %H:%M}"
        if NIGHT_PARTS.search(phrase) and clock < SMALL_HOURS_END:
            named = sorted((index + 1) % DAYS_IN_WEEK for index in named)
        days, label = ",".join(str(index) for index in named), ", ".join(WEEKDAYS[index].title() + "s" for index in named)
    cron = f"{minute} {hour} * * {days}"
    return cron, next_run(cron, now), f"{label} at {hour:02d}:{minute:02d}"


def _parse_field(field: str, low: int, high: int) -> set[int]:
    values = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            step = int(step_text)
            if step < 1:
                raise ValueError("cron step must be at least 1")
        if part == "*":
            start, end = low, high
        elif "-" in part:
            start, end = (int(value) for value in part.split("-", 1))
        else:
            start = end = int(part)
        if start < low or end > high or start > end:
            raise ValueError(f"cron value out of range {low}-{high}: {part}")
        values.update(range(start, end + 1, step))
    return values


def _parse_cron(cron: str) -> list[set[int]]:
    fields = cron.split()
    if len(fields) != 5:
        raise ValueError("cron needs 5 fields: minute hour day month weekday")
    try:
        return [_parse_field(field, low, high) for field, (low, high) in zip(fields, CRON_RANGES)]
    except ValueError as error:
        raise ValueError(f"bad cron expression: {error}") from None


def even_gap(cron: str) -> timedelta | None:
    if interval := INTERVAL.fullmatch(cron):
        amount = int(interval[1])
        return timedelta(minutes=amount) if interval[2] == "m" else timedelta(hours=amount)
    if (minutes := EVERY_FEW_MINUTES.fullmatch(cron)) and MINUTES_IN_HOUR % int(minutes[1]) == 0:
        return timedelta(minutes=int(minutes[1]))
    if (hours := EVERY_FEW_HOURS.fullmatch(cron)) and HOURS_IN_DAY % int(hours[1] or 1) == 0:
        return timedelta(hours=int(hours[1] or 1))
    return None


def following_moment(cron: str, due: float, now: float, zone: ZoneInfo | None) -> float:
    if gap := even_gap(cron):
        seconds = gap.total_seconds()
        return due + seconds * max(1, (now - due) // seconds + 1)
    return following_run(cron, on_the_wall(due, zone), on_the_wall(now, zone)).replace(tzinfo=zone).timestamp()


def following_run(cron: str, due: datetime, now: datetime) -> datetime:
    upcoming = next_run(cron, due)
    return upcoming if upcoming > now else next_run(cron, now)


def repeats_within_a_day(cron: str) -> bool:
    if INTERVAL.fullmatch(cron):
        return True
    minute, hour = cron.split()[:2]
    return not (minute.isdigit() and hour.isdigit())


def next_run(cron: str, after: datetime) -> datetime:
    """The first time strictly after `after` that matches the cron expression."""
    if INTERVAL.fullmatch(cron):
        return after.replace(second=0, microsecond=0) + even_gap(cron)
    minutes, hours, days, months, weekdays = _parse_cron(cron)
    any_day, any_weekday = cron.split()[2] == "*", cron.split()[4] == "*"
    candidate = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = after + SEARCH_LIMIT
    while candidate < limit:
        if candidate.month not in months:
            candidate = (candidate.replace(day=1, hour=0, minute=0) + timedelta(days=32)).replace(day=1)
            continue
        day_match = candidate.day in days
        weekday_match = (candidate.isoweekday() % 7) in weekdays
        # Standard cron: when both day and weekday are restricted, either may match.
        matches = day_match and weekday_match if any_day or any_weekday else day_match or weekday_match
        if not matches:
            candidate = candidate.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        if candidate.hour not in hours:
            candidate = candidate.replace(minute=0) + timedelta(hours=1)
            continue
        if candidate.minute not in minutes:
            candidate += timedelta(minutes=1)
            continue
        return candidate
    raise ValueError("that schedule never runs")
