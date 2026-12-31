import re
from collections.abc import Iterator
from dataclasses import dataclass

HOURS = {word: number for number, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}
SMALL_NUMBERS = {**HOURS, **{word: number for number, word in enumerate(
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 13)}}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90}
MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
          "jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec")
WEEKDAY = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
SHORT_WEEKDAYS = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "weds": "wednesday", "thu": "thursday",
                  "thur": "thursday", "thurs": "thursday", "fri": "friday", "sat": "saturday", "sun": "sunday"}
SHORT_WEEKDAY = "tues|tue|weds|wed|thurs|thur|thu|mon|fri|sat|sun"
HOUR_WORD = "|".join(sorted(HOURS, key=len, reverse=True))
SMALL_NUMBER = "|".join(sorted(SMALL_NUMBERS, key=len, reverse=True))
ANY_NUMBER = rf"\d{{1,4}}(?:\.\d{{1,2}})?|(?:{'|'.join(TENS)})(?:[- ](?:{HOUR_WORD}))?|{SMALL_NUMBER}"
UNIT = r"seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|fortnights?|months?"
AMOUNT = (r"half an hour|(?:a |three )?quarters? of an hour|(?:a couple of|a few) (?:" + UNIT + r")|"
          rf"(?:an?|{ANY_NUMBER}) ?(?:and a half )?(?:{UNIT})(?: and a half| and a quarter)?"
          rf"(?:,? (?:and )?(?:{ANY_NUMBER}) (?:minutes?|mins?|seconds?|secs?))?")
AM_PM = r"[ap]\.?m\b\.?"
HOUR = rf"\d{{1,2}}|{HOUR_WORD}"
PART = "morning|afternoon|evening|night"
MINUTE_WORDS = {"oh five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "thirty five": 35,
                "forty": 40, "forty five": 45, "fifty": 50, "fifty five": 55}
MINUTE_WORD = "|".join(word.replace(" ", "[- ]") for word in sorted(MINUTE_WORDS, key=len, reverse=True))
AWAY_MINUTES = r"twenty[- ]five|twenty|ten|five|(?:a )?quarter|half|25|20|10|5|\d{1,2} minutes?"
NOT_A_COUNT = r"(?! (?:of|or two|more|people|times|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)\b)(?![\d%:/])(?!\.\d)"

ATOM = re.compile("|".join((
    rf"(?P<relative>\bin (?:about |around |another )?(?P<amount>{AMOUNT})(?:'s|s')?(?: time)?(?: or so)?\b|"
    rf"\b(?P<amount_first>{AMOUNT}) from now\b)",
    r"(?P<date>\b\d{4}-\d\d-\d\d\b|(?<![\d/])(?!24/7\b)\d{1,2}/\d{1,2}(?:/\d{2,4})?(?![\d/])|"
    rf"\b(?:the )?\d{{1,2}}(?:st|nd|rd|th)?(?: of)? (?:{MONTHS})\b(?: \d{{4}}\b(?! ?(?:hours|hrs)))?|"
    rf"\b(?:{MONTHS}) (?:the )?\d{{1,2}}(?:st|nd|rd|th)?\b(?![:.]\d| ?[ap]m)(?:,? \d{{4}}\b)?|"
    r"\b(?:the )?\d{1,2}(?:st|nd|rd|th)\b)",
    rf"(?P<away>\b(?P<minutes>{AWAY_MINUTES})[- ](?P<side>past|to|till) (?P<away_hour>{HOUR}|noon|midday|midnight)\b{NOT_A_COUNT}"
    rf"(?: o'?clock\b)?(?: ?(?P<away_half>{AM_PM}))?)",
    rf"(?P<half>\bhalf[- ](?P<half_hour>{HOUR})\b{NOT_A_COUNT}(?: ?(?P<half_half>{AM_PM}))?)",
    rf"(?P<digital>(?<![\d.:£$€])\b(?P<d_hour>\d{{1,2}})(?P<d_mark>[:.])(?P<d_minute>\d\d)(?![\d%:])(?!\.\d)(?: ?(?P<d_half>{AM_PM}))?"
    r"(?: (?:hours|hrs)\b)?)",
    rf"(?P<marked>(?<![\d.:£$€])\b(?P<m_hour>{HOUR})(?:[- ](?P<m_minute>{MINUTE_WORD}))? ?(?P<m_half>{AM_PM}))",
    rf"(?P<oclock>\b(?P<o_hour>{HOUR}) ?(?:o'?clock\b|-?ish\b)(?: ?(?P<o_half>{AM_PM}))?)",
    r"(?P<named>\b(?:noon|midday|midnight)\b)",
    rf"(?P<repeat>\b(?:every ?day|each day|daily|(?:on )?(?:weekdays|weekends)|every (?:weekday|weekend)|every hour|hourly|"
    rf"(?:every|each) (?:{PART})|every (?:{ANY_NUMBER}) (?:minutes?|mins?|hours?|hrs?)|"
    rf"(?:(?:every|each) (?:{WEEKDAY}|{SHORT_WEEKDAY})|(?:on )?(?:{WEEKDAY})s)"
    rf"(?:(?:, | and |, and )(?:every |each )?(?:{WEEKDAY}|{SHORT_WEEKDAY})s?)*)\b)",
    rf"(?P<day>\b(?:the )?day after (?:tomorrow|tmrw)\b|\b(?:today|tonight|tomorrow|tmrw)\b(?!['’]s)|\bthis (?:{PART})\b|"
    rf"\b(?:on |this |next )?(?:{WEEKDAY})\b(?!['’]s)|\b(?:on|this|next) (?:{SHORT_WEEKDAY})\b|"
    rf"\b(?:{SHORT_WEEKDAY})\b(?= (?:at |{PART}|\d)))",
    rf"(?P<part>\b(?:in the |at |during the )?(?:{PART})\b(?!['’]s))",
    rf"(?P<military>\b(?:[01]\d|2[0-3])[0-5]\d(?: ?(?:hours|hrs)\b|(?<=at \d{{4}})\b(?![-%])))",
    rf"(?P<spelled>\b(?P<s_hour>{HOUR_WORD})[- ](?P<s_minute>{MINUTE_WORD})\b{NOT_A_COUNT})",
    rf"(?P<bare>(?<![\d.:£$€/-])\b(?:{HOUR})\b{NOT_A_COUNT}(?!-))",
    r"(?P<link>\b(?:at|by|around|about|on|for|roughly|exactly|approximately|approx)\b|\bsharp\b)",
)), re.IGNORECASE)
GAP = re.compile(r",? ?")
CLOCK_KINDS = ("away", "half", "digital", "marked", "oclock", "named", "military", "spelled", "bare")
LEANING_KINDS = ("bare", "spelled", "half", "military")
CLOCK_LINKS = ("at", "by", "around", "about", "roughly", "exactly", "approximately", "approx")
PART_NAMED = re.compile(rf"\b(?:{PART}|tonight|after work)\b", re.IGNORECASE)
MOST_ATOMS = 9
NOON_HOUR = 12
LAST_AFTERNOON_HOUR = 6
MINUTES_IN_HOUR = 60
DAYS_IN_FORTNIGHT = 14
A_COUPLE, A_FEW = 2, 3
PART_HOURS = {"morning": range(0, 12), "afternoon": range(12, 19), "evening": range(16, 24),
              "night": (*range(0, 5), *range(17, 24))}
FIRST_NIGHT_HOUR = 5
CLOCK_FIRST = re.compile(rf"(?:\d|(?:{HOUR_WORD})\b)", re.IGNORECASE)
NOT_CLEAR = re.compile(
    rf"\b(?:at|by|around|before|after|between|from) (?:about |around |half |(?:a )?quarter )?(?:\d|(?:{SMALL_NUMBER}|half|quarter)\b)|"
    r"\b(?:half|quarter) (?:past|to)\b|(?<![£$€\d.:])\b\d{1,2}[:.]\d\d(?![\d.:])|\b\d{1,2} ?[ap]m\b|\bo'?clock\b", re.IGNORECASE)

MORE_NUMBERS = rf"(?:\d|(?:{SMALL_NUMBER}|{'|'.join(TENS)}|hundred|oh|half|quarter)\b)"
GOES_ON = re.compile(rf"[ ,/-]{{0,3}}(?:(?:or|and|maybe|perhaps|after|before|past|to) ){{0,2}}(?:(?:at|about|around) )?{MORE_NUMBERS}| past\b",
                     re.IGNORECASE)
HEDGE = r"maybe|perhaps|possibly|probably"
OFFERS_ANOTHER = re.compile(rf"[ ,(]*(?:\b(?:or|{HEDGE})\b[ ,]*){{1,3}}|/", re.IGNORECASE)
MINUTES_ONLY = re.compile(rf"(?:at )?(?P<minutes>{AWAY_MINUTES}) (?P<side>past|to|till)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Clock:
    hour: int
    minute: int
    is_marked: bool = False
    is_digital: bool = False

    def in_part(self, part: str) -> tuple[int, int]:
        hour = self.hour
        if self.is_marked or not 1 <= hour <= NOON_HOUR:
            return hour, self.minute
        if part == "night" and (hour < FIRST_NIGHT_HOUR or hour == NOON_HOUR):
            return hour % NOON_HOUR, self.minute
        is_after_noon = part in ("afternoon", "evening", "night") or \
            (not part and not self.is_digital and hour <= LAST_AFTERNOON_HOUR)
        return (hour + NOON_HOUR if is_after_noon and hour < NOON_HOUR else hour), self.minute


@dataclass(frozen=True)
class Spoken:
    day: str = ""
    repeat: str = ""
    part: str = ""
    clock: Clock | None = None
    relative: str = ""

    def at(self) -> tuple[int, int] | None:
        return self.clock.in_part(self.part) if self.clock else None

    def names_only_a_clock(self) -> bool:
        return self.clock is not None and not (self.day or self.repeat or self.relative)

    def is_open(self) -> bool:
        return self.clock is not None and not self.clock.is_marked and not self.part and 1 <= self.clock.hour < NOON_HOUR

    def written(self) -> str:
        clock = "at {:02d}:{:02d}".format(*self.at()) if self.clock else ""
        day = self.repeat or self.day or self.relative
        names_the_part = self.part and not re.search(rf"\b(?:{self.part}|tonight)\b", day)
        part = self.part if names_the_part else ""
        return " ".join(word for word in ((day, part, clock) if day else (clock, part)) if word)


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    spoken: Spoken | None


def number(said: str) -> float:
    said = said.lower().replace("-", " ")
    if said in ("a", "an"):
        return 1
    if said[0].isdigit():
        return float(said)
    return sum(TENS.get(word, 0) or SMALL_NUMBERS.get(word, 0) for word in said.split())


def _hour_of(said: str) -> int:
    said = said.lower()
    if said in ("noon", "midday"):
        return NOON_HOUR
    return 0 if said == "midnight" else HOURS.get(said) or int(said)


def _with_half(hour: int, minute: int, half: str | None, is_digital: bool = False, is_marked: bool = False) -> Clock | None:
    if hour > 23 or minute > 59:
        return None
    if half:
        if hour > NOON_HOUR and half[0].lower() == "a" or hour == 0 and half[0].lower() == "p":
            return None
        if hour <= NOON_HOUR:
            hour = hour % NOON_HOUR + (NOON_HOUR if half[0].lower() == "p" else 0)
        return Clock(hour, minute, True)
    return Clock(hour, minute, is_marked or hour > NOON_HOUR or hour == 0, is_digital)


def minutes_of(said: str) -> int:
    said = said.lower().replace("-", " ")
    return 30 if said == "half" else 15 if said.endswith("quarter") else int(number(said.removesuffix("s").removesuffix(" minute")))


def _away_clock(match: re.Match) -> Clock | None:
    said, named = match["minutes"].lower(), match["away_hour"].lower()
    minutes = minutes_of(said)
    is_past = match["side"].lower() == "past"
    if minutes >= MINUTES_IN_HOUR or (said == "half" and not is_past):
        return None
    hour, is_named = _hour_of(named), named in ("noon", "midday", "midnight")
    if not is_past:
        minutes = (MINUTES_IN_HOUR - minutes) % MINUTES_IN_HOUR
        hour = hour if not minutes else (hour - 1) % 24 if is_named or hour > NOON_HOUR or hour == 0 else (hour - 2) % NOON_HOUR + 1
        if match["away_half"] and _hour_of(named) == NOON_HOUR:
            return None
    return _with_half(hour, minutes, match["away_half"], is_marked=is_named)


def _clock_of(match: re.Match) -> Clock | None:
    kind = match.lastgroup
    if kind == "away":
        return _away_clock(match)
    if kind == "half":
        return _with_half(_hour_of(match["half_hour"]), 30, match["half_half"])
    if kind == "digital":
        starts_with_nought = match["d_hour"].startswith("0")
        return _with_half(int(match["d_hour"]), int(match["d_minute"]), match["d_half"], True, starts_with_nought)
    if kind == "marked":
        minute = MINUTE_WORDS[match["m_minute"].lower().replace("-", " ")] if match["m_minute"] else 0
        return _with_half(_hour_of(match["m_hour"]), minute, match["m_half"])
    if kind == "oclock":
        return _with_half(_hour_of(match["o_hour"]), 0, match["o_half"])
    if kind == "named":
        return Clock(_hour_of(match[0]), 0, True)
    if kind == "military":
        return Clock(int(match[0][:2]), int(match[0][2:4]), True)
    if kind == "spelled":
        return _with_half(_hour_of(match["s_hour"]), MINUTE_WORDS[match["s_minute"].lower().replace("-", " ")], None)
    return _with_half(_hour_of(match[0]), 0, None)


UNIT_MINUTES = {"s": 1 / 60, "mi": 1, "h": 60}
UNIT_IN = re.compile(rf"(?P<count>half an|(?:a |three )?quarters? of an|a couple of|a few|an?\b|{ANY_NUMBER}) ?(?P<half>and a half )?"
                     rf"(?P<unit>{UNIT})\b(?P<rest> and a half| and a quarter)?", re.IGNORECASE)


def _count_of(said: str) -> float:
    said = said.lower()
    fixed = {"half an": 0.5, "quarter of an": 0.25, "a quarter of an": 0.25, "three quarters of an": 0.75,
             "a couple of": A_COUPLE, "a few": A_FEW}
    return fixed[said] if said in fixed else number(said)


def _amount(said: str) -> str | None:
    minutes, in_days = 0.0, ""
    for match in UNIT_IN.finditer(said):
        extra = (0.5 if match["half"] else 0) + {"": 0, " and a half": 0.5, " and a quarter": 0.25}[(match["rest"] or "").lower()]
        count, unit = _count_of(match["count"]) + extra, match["unit"].lower()
        if unit.startswith(("d", "w", "f", "mo")):
            if in_days or minutes or count != int(count):
                return None
            in_days = f"in {int(count) * 2} weeks" if unit.startswith("f") else f"in {int(count)} {unit}"
        else:
            minutes += count * UNIT_MINUTES["s" if unit.startswith("s") else "mi" if unit.startswith("mi") else "h"]
    if in_days:
        return None if minutes else in_days
    seconds = round(minutes * 60)
    return f"in {seconds // 60} minutes" if seconds % 60 == 0 else f"in {seconds} seconds"


def _repeat_of(said: str) -> str:
    said = re.sub(r"^on ", "", said.lower())
    if counted := re.fullmatch(rf"every ({ANY_NUMBER}) (minute|min|hour|hr)s?", said):
        return f"every {int(number(counted[1]))} {'hours' if counted[2].startswith('h') else 'minutes'}"
    if part := re.fullmatch(rf"(?:every|each) ({PART})", said):
        return f"every day {part[1]}"
    if re.search(rf"\b(?:{WEEKDAY}|{SHORT_WEEKDAY})s?\b", said):
        names = re.findall(rf"\b({WEEKDAY}|{SHORT_WEEKDAY})s?\b", said)
        return "every " + " ".join(SHORT_WEEKDAYS.get(name, name) for name in names)
    return "every day" if said in ("everyday", "each day") else said


def _day_of(said: str) -> str:
    said = re.sub(r"^(?:on|this) (?!(?:" + PART + r")\b)", "", said.lower().replace("tmrw", "tomorrow"))
    words = said.split()
    return " ".join((*words[:-1], SHORT_WEEKDAYS.get(words[-1], words[-1])))


def _date_of(said: str) -> str:
    return f"the {said}" if re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)", said, re.IGNORECASE) else said.lower()


def _leans_on_nothing(atoms: list[re.Match], index: int) -> bool:
    before = atoms[index - 1] if index else None
    if before is not None and before.lastgroup == "link" and before[0].lower() in CLOCK_LINKS:
        return False
    return not any(atom.lastgroup in ("day", "part", "repeat", "date") for atom in atoms)


def _spoken(atoms: list[re.Match], is_all_there_is: bool = False) -> Spoken | None:
    of = {kind: [atom for atom in atoms if atom.lastgroup == kind] for kind in ("relative", "date", "repeat", "day", "part")}
    clocks = [(index, atom) for index, atom in enumerate(atoms) if atom.lastgroup in CLOCK_KINDS]
    if len(clocks) > 1 or any(len(found) > 1 for found in of.values()) or not (clocks or any(of.values())):
        return None
    clock = _clock_of(clocks[0][1]) if clocks else None
    if clocks and clock is None:
        return None
    if clocks and not is_all_there_is and clocks[0][1].lastgroup in LEANING_KINDS and _leans_on_nothing(atoms, clocks[0][0]):
        return None
    day = _day_of(of["day"][0][0]) if of["day"] else ""
    date = _date_of(of["date"][0][0]) if of["date"] else ""
    repeat = _repeat_of(of["repeat"][0][0]) if of["repeat"] else ""
    relative = _amount(of["relative"][0]["amount"] or of["relative"][0]["amount_first"]) if of["relative"] else ""
    if relative is None or (date and day and not re.search(rf"\b(?:{WEEKDAY})$", day)):
        return None
    if sum(map(bool, (day or date, repeat, relative))) > 1:
        return None
    if relative and (of["part"] or clock and not re.search(r"day|week|month", relative)):
        return None
    in_the_day = PART_NAMED.search(day or repeat)
    if in_the_day and of["part"]:
        return None
    named = in_the_day[0].lower() if in_the_day else PART_NAMED.search(of["part"][0][0])[0].lower() if of["part"] else ""
    part = "night" if named == "tonight" else named
    if repeat.startswith(("every hour", "hourly")) or re.match(r"every \d", repeat):
        return None if clock or part else Spoken(repeat=repeat)
    if clock and part and clock.in_part(part)[0] not in PART_HOURS[part]:
        return None
    return Spoken(" ".join(word for word in (day, date) if word), repeat, part, clock, relative)


def runs(text: str) -> list[list[re.Match]]:
    found: list[list[re.Match]] = []
    end = None
    for atom in ATOM.finditer(text):
        if end is not None and GAP.fullmatch(text, end, atom.start()):
            found[-1].append(atom)
        else:
            found.append([atom])
        end = atom.end()
    return found


def _without_links_after(atoms: list[re.Match]) -> list[re.Match]:
    while atoms and atoms[-1].lastgroup == "link" and atoms[-1][0].lower() != "sharp":
        atoms = atoms[:-1]
    return atoms


def longest_from_the_start(run: list[re.Match]) -> Found | None:
    for size in range(min(len(run), MOST_ATOMS), 0, -1):
        atoms = _without_links_after(run[:size])
        if len(atoms) == size and (spoken := _spoken(atoms)) is not None:
            return Found(atoms[0].start(), atoms[-1].end(), spoken)
    return None


def longest_to_the_end(run: list[re.Match]) -> Found | None:
    atoms = _without_links_after(run[-MOST_ATOMS:])
    for first in range(len(atoms)):
        if (spoken := _spoken(atoms[first:])) is not None:
            return Found(atoms[first].start(), atoms[-1].end(), spoken)
    return None


def tidied(text: str) -> str:
    return " ".join(text.split())


def read(phrase: str) -> Spoken | None:
    phrase = tidied(phrase).strip(" ,.!?")
    found = runs(phrase)
    if len(found) != 1 or len(found[0]) > MOST_ATOMS:
        return None
    if found[0][0].start() != 0 or found[0][-1].end() != len(phrase):
        return None
    return _spoken(_without_links_after(found[0]), is_all_there_is=True)


def _clocks_in_words(text: str) -> Iterator[tuple[re.Match, bool, Clock]]:
    before = None
    for atom in ATOM.finditer(text):
        is_said_at = before is not None and before.lastgroup == "link" and before[0].lower() in CLOCK_LINKS and \
            GAP.fullmatch(text, before.end(), atom.start()) is not None
        is_in_words = atom.lastgroup in ("away", "oclock", "marked") or (atom.lastgroup in ("bare", "spelled", "half") and is_said_at)
        clock = _clock_of(atom) if is_in_words and not (atom.lastgroup in ("bare", "marked") and atom[0][0].isdigit()) else None
        before = atom
        if clock is not None:
            yield atom, is_said_at, clock


def in_digits(text: str) -> str:
    part = PART_NAMED.search(text)
    pieces, end = [], 0
    for atom, is_said_at, clock in _clocks_in_words(text):
        hour, minute = (clock.hour, clock.minute) if part else clock.in_part("")
        pieces += [text[end:atom.start()], "" if is_said_at else "at ", f"{hour}:{minute:02d}" if minute or clock.is_marked or
                   hour > NOON_HOUR else str(hour)]
        end = atom.end()
    return "".join((*pieces, text[end:]))


def _reads_only_part_of_a_time(text: str) -> bool:
    atoms = {atom.start(): atom.lastgroup for atom in ATOM.finditer(text)}
    for clock, _, _ in _clocks_in_words(text):
        more = GOES_ON.match(text, clock.end())
        if more and not any(atoms.get(place, "bare") not in CLOCK_KINDS + ("link",) for place in range(clock.end(), more.end())):
            return True
    return False


def _offers_two_times(text: str) -> bool:
    end, between = None, []
    for atom in ATOM.finditer(text):
        if end is not None:
            between.append(text[end:atom.start()])
        if atom.lastgroup in CLOCK_KINDS:
            if OFFERS_ANOTHER.fullmatch("".join(between)):
                return True
            between = []
        end = atom.end()
    return False


def is_unsure(text: str) -> bool:
    return _reads_only_part_of_a_time(text) or _offers_two_times(text)


def has_an_unread_time(text: str) -> bool:
    return NOT_CLEAR.search(text) is not None
