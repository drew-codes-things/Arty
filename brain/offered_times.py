import re
from datetime import datetime
from typing import NamedTuple

import reply_rules
import short_yes
import spoken_time
import timing

GERMAN_NUMBERS = {word: str(number) for number, word in enumerate(
    "zwei drei vier f\u00fcnf sechs sieben acht neun zehn elf zw\u00f6lf".split(), 2)}
GERMAN_WORDS = {
    **GERMAN_NUMBERS, "\u00fcbermorgen": "day after tomorrow", "heute": "today", "morgen": "tomorrow", "t\u00e4glich": "every day", "jeden": "every", "tag": "day", "n\u00e4chsten": "next",
    "montag": "monday", "dienstag": "tuesday", "mittwoch": "wednesday", "donnerstag": "thursday", "freitag": "friday", "samstag": "saturday", "sonnabend": "saturday",
    "sonntag": "sunday", "minute": "minute", "minuten": "minutes", "stunde": "hour", "stunden": "hours", "tagen": "days", "woche": "week", "wochen": "weeks",
    "januar": "january", "februar": "february", "m\u00e4rz": "march", "mai": "may", "juni": "june", "juli": "july", "oktober": "october", "dezember": "december"}
GERMAN_WORD = re.compile(rf"\b(?:{'|'.join(GERMAN_WORDS)})\b", re.IGNORECASE)
SAID_IN_GERMAN = tuple((re.compile(pattern, re.IGNORECASE), english) for pattern, english in (
    (r"\bin einer halben stunde\b", "in 30 minutes"), (r"\bin einer viertelstunde\b", "in 15 minutes"), (r"\bin eine[rm] (?=minute|stunde|tag|woche)", "in 1 "),
    (r"\b(?:morgen fr\u00fch|morgen vormittag)\b", "tomorrow morning"), (r"\b(tomorrow|morgen) nachmittag\b", "tomorrow afternoon"), (r"\bmorgen abend\b", "tomorrow evening"),
    (r"\bheute (?:abend|nacht)\b", "tonight"), (r"\bheute nachmittag\b", "today afternoon"), (r"\bheute (?:morgen|fr\u00fch|vormittag)\b", "today morning"),
    (r"\b(?:am morgen|morgens)\b", "in the morning"), (r"\b(?:am nachmittag|nachmittags)\b", "in the afternoon"), (r"\b(?:am abend|abends)\b", "in the evening"),
    (r"\bam (?=(?:mon|diens|donners|frei|sams|sonn)tag\b|mittwoch\b|sonnabend\b)", "on "), (r"\bam (?=\d{1,2}\. )", "on "), (r"\b(\d{1,2})\. (?=[a-z\u00e4])", r"\1 "),
    (r"\b(ab|an|auf|aus|ein|mit|vor)zu(\w+en)\b", r"\1\2")))
GERMAN_HALF = re.compile(r"\bhalb (?P<hour>\d{1,2})\b", re.IGNORECASE)
GERMAN_QUARTER = re.compile(r"\bviertel (?P<side>vor|nach) (?=\d)", re.IGNORECASE)
GERMAN_CLOCK = re.compile(r"\b(?P<hour>\d{1,2})(?:[:.](?P<minute>\d\d))? ?uhr\b(?: (?P<after>[0-5]\d)\b)?", re.IGNORECASE)
GERMAN_AT = re.compile(r"\b(?:um|gegen) (?=\d|quarter)", re.IGNORECASE)
WAKES = re.compile(r"\b(?:wake|alarm|wecker|\w*wecken?)\b|\bget you up\b", re.IGNORECASE)
SAYS_NO = re.compile(r"\b(?:no|nope|nein|n\u00f6|nee|not|nicht)\b", re.IGNORECASE)
WHY_NOT = re.compile(r"\b(?:why not|warum nicht)\b", re.IGNORECASE)
OPENS_WITH_A_NO = re.compile(r"\A\W*(?:(?:no(?! good\b)|nope|nein|n\u00f6|nee)\b\W*)+", re.IGNORECASE)
MOVES_THE_TIME = re.compile(r"\b(?:not|nicht|later|earlier|sooner|sp\u00e4ter|fr\u00fcher|other|different|another|andere\w*)\b", re.IGNORECASE)
STARTS_AS_AN_ANSWER = re.compile(rf"\W*(?:{short_yes.YES_WORDS}|no|nope|nein|n\u00f6|nee|not|nicht)\b", re.IGNORECASE)
AROUND_A_TIME = re.compile(
    rf"\b(?:{short_yes.YES_WORDS}|{short_yes.WITH_A_YES}|no|nope|nein|n\u00f6|nee|not|nicht|but|aber|make|it|instead|rather|better|lieber|besser|stattdessen|set|to|for|at|um|"
    r"how|what|about|let's|i'd|prefer|would|be|is|wake|weck\w*|remind|erinner\w*|me|mich|though|actually|eher|sondern|es|on|am|fine|good)\b|\W", re.IGNORECASE)

FIRST_WAKING_HOUR = 6


class Moment(NamedTuple):
    phrase: str
    cron: str | None
    first: datetime


class Answer(NamedTuple):
    when: str = ""
    is_unclear: bool = False


def half_before(found: re.Match) -> str:
    hour = int(found["hour"]) - 1
    return f"{hour or 12}:30"


def in_english(text: str) -> str:
    for german, english in SAID_IN_GERMAN:
        text = german.sub(english, text)
    text = GERMAN_WORD.sub(lambda found: GERMAN_WORDS[found.group().lower()], text)
    text = GERMAN_QUARTER.sub(lambda found: "quarter past " if found["side"].lower() == "nach" else "quarter to ", GERMAN_HALF.sub(half_before, text))
    text = GERMAN_CLOCK.sub(lambda found: f"{found['hour']}:{found['minute'] or found['after'] or '00'}", text)
    return GERMAN_AT.sub("at ", text)


def parsed(phrase: str, now: datetime) -> Moment | None:
    try:
        cron, first, _ = timing.parse_when(phrase, now)
    except (ValueError, OverflowError):
        return None
    return Moment(phrase, cron, first)


def moment(when: str, now: datetime, wakes: bool = False, near: datetime | None = None) -> Moment | None:
    phrase = in_english(when).strip()
    spoken = spoken_time.read(phrase)
    is_open = wakes and spoken is not None and spoken.is_open()
    if not is_open or near is None and spoken.clock.hour > timing.LAST_AFTERNOON_HOUR:
        return parsed(phrase, now)
    day, clock = spoken.repeat or spoken.day, f"{spoken.clock.hour:02d}:{spoken.clock.minute:02d}"
    halves = [clock] if day not in ("", "today") else [clock, f"{spoken.clock.hour + timing.NOON_HOUR}:{spoken.clock.minute:02d}"]
    found = [read for half in halves if (read := parsed(f"{day} at {half}".strip(), now))]
    return min(found, key=lambda read: abs(read.first - (near or now)), default=None)


def text_of(run: list[re.Match]) -> str:
    return run[0].string[run[0].start():run[-1].end()]


def times_in(text: str) -> list[str]:
    phrases = [text_of(run) for run in spoken_time.runs(text) if any(atom.lastgroup != "link" for atom in run)]
    return [phrase for phrase in phrases if spoken_time.read(phrase)]


def says_the_same_time(said: spoken_time.Spoken, offered: list[spoken_time.Spoken]) -> bool:
    clocks = [time.at() for time in offered if time.clock]
    halves = {(hour % timing.NOON_HOUR, minute) for hour, minute in clocks} if said.is_open() else set()
    is_that_clock = not said.clock or said.at() in clocks or (said.at()[0] % timing.NOON_HOUR, said.at()[1]) in halves
    return is_that_clock and all(not word or word in {getattr(time, field) for time in offered}
                                 for field in ("day", "repeat", "relative") for word in (getattr(said, field),))


def without_the_only_time(text: str, offer: str) -> str:
    text, offered = in_english(text), [spoken_time.read(phrase) for phrase in times_in(in_english(offer))]
    if sum(bool(time.clock) for time in offered) > 1 or sum(bool(time.day or time.repeat or time.relative) for time in offered) > 1:
        return text
    for phrase in times_in(text):
        text = text.replace(phrase, " ", 1) if says_the_same_time(spoken_time.read(phrase), offered) else text
    return text


def says_a_time(text: str) -> bool:
    return any(spoken_time.longest_from_the_start(run) for run in spoken_time.runs(text))


def time_offered(offer: str) -> str:
    asked = reply_rules.reminder_from(offer)
    found = times_in(offer)
    return asked[1] if asked else found[0] if len(found) == 1 else ""


def clock_as_said(clock: spoken_time.Clock) -> str:
    return f"{clock.hour:02d}:{clock.minute:02d}" if clock.is_marked or clock.minute or clock.is_digital else str(clock.hour)


def names_a_day(when: str) -> bool:
    spoken = spoken_time.read(in_english(when))
    return spoken is not None and bool(spoken.day or spoken.repeat)


def clock_kept(first: spoken_time.Spoken, part: str, wakes: bool) -> str:
    if first.clock is None or first.is_open() and not part:
        return clock_as_said(first.clock) if first.clock else ""
    hours = spoken_time.PART_HOURS.get(part, range(24))
    offered, read_anew = first.at(), first.clock.in_part(part)
    if offered[0] in hours:
        return "{:02d}:{:02d}".format(*offered)
    may_be_at_night = first.is_open() and wakes or first.clock.hour == timing.NOON_HOUR and not first.part
    return "{:02d}:{:02d}".format(*read_anew) if read_anew[0] in hours and (may_be_at_night or read_anew[0] >= FIRST_WAKING_HOUR) else ""


def day_with(day: str, part: str) -> str:
    is_another_part = part and (day == "tonight" and part not in ("evening", "night") or day.startswith("this ") and part not in day)
    return ("tomorrow" if part == "morning" else "today") if is_another_part else day


def merged(before: str, after: str, wakes: bool = False) -> str:
    first, then = spoken_time.read(before), spoken_time.read(after)
    if first is None or then is None or first.relative or then.relative:
        return after or before
    names_a_day = bool(then.day or then.repeat)
    is_that_clock = then.is_open() and first.clock is not None and says_the_same_time(spoken_time.Spoken(clock=then.clock), [first])
    clock = clock_as_said(then.clock) if then.clock and not is_that_clock else clock_kept(first, then.part, wakes)
    part, day = then.part or ("" if names_a_day else first.part), then.day or then.repeat or day_with(first.day or first.repeat, then.part)
    holds_the_part = day == "tonight" or part in day.split()
    return " ".join(filter(None, (day, "" if holds_the_part else part, f"at {clock}" if clock else "")))


def turns_down_the_offered(wanted: str, offered: str, now: datetime) -> bool:
    said, first = parsed(wanted, now), parsed(offered, now)
    return said is None or first is not None and (said.cron, said.first) == (first.cron, first.first)


def answered_with_a_time(said: str, offered: str, now: datetime | None = None, wakes: bool = False) -> Answer | None:
    text, offered = WHY_NOT.sub("yes", in_english(said)), in_english(offered)
    if short_yes.is_a_yes(said) or not offered or len(said) > short_yes.MOST_YES_CHARS or reply_rules.REMIND_REQUEST.search(text):
        return None
    wanted, rest = "", text
    for phrase in times_in(text):
        wanted, rest = merged(wanted or offered, phrase, wakes), rest.replace(phrase, " ", 1)
    is_only_the_time = not AROUND_A_TIME.sub("", rest)
    opening = OPENS_WITH_A_NO.match(text)
    holds_a_refusal = SAYS_NO.search(text, opening.end() if opening else 0) or opening and turns_down_the_offered(wanted, offered, now or datetime.now())
    if is_only_the_time and wanted and not holds_a_refusal:
        return Answer(wanted)
    is_an_answer = is_only_the_time or STARTS_AS_AN_ANSWER.match(text)
    return Answer(is_unclear=True) if is_an_answer and (says_a_time(text) or MOVES_THE_TIME.search(text)) else None
