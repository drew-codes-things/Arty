import contextlib
import contextvars
import dataclasses
import re
import time
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time, timedelta, timezone
from functools import cached_property
from zoneinfo import ZoneInfo

import spoken_time
import timing
from archive import message_text
from policy import is_a_go_ahead
from reply_rules import without_app_notes

TIME_FIELD = "time"
EARLIEST_SENT = datetime(2000, 1, 1, tzinfo=timezone.utc).timestamp()
LATEST_SENT = datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp()
CLOCK_SKEW_SECONDS = 24 * 3600
CHAT_ROLES = ("user", "assistant")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
TODAY_WORDS = ("today", "tonight")
TOMORROW_WORDS = ("tomorrow", "tmrw")
NOT_ONE_DAY = ("last", "every", "each")
PART_ENDS = {"morning": (12, 0), "lunchtime": (14, 0), "afternoon": (18, 0)}
LATE_PARTS = ("evening", "night", "tonight")
NOON_HOUR = 12
SAYS_MORNING_OR_AFTERNOON = re.compile(r"(?:am|pm)\b", re.IGNORECASE)
MIDNIGHT = (0, 0)
SMALL_HOURS_END = (5, 0)
UNIT_SECONDS = {"min": 60, "hou": 3600, "hr": 3600, "hrs": 3600}
SPOKEN_AMOUNTS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}
MOST_NOTE_LINES = 6
MOST_SCANNED_MESSAGES = 12
MOST_LINK_CHARS = 24
MISSED_GRACE_SECONDS = 3600
STALE_GRACE_SECONDS = 3600
LOOK_BACK_CHARS = 2000
MOST_WHOLE_CHARS = 100_000
SCANNED_PART_CHARS = 30_000
MOST_TASK_PAUSE_SECONDS = 3600
EVENING_HOUR = 17
ACT, SAID, HAPPENED, KEPT = "act", "said", "happened", "kept"
BOOKS = ("Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|Samuel|Kings|Chronicles|Ezra|Nehemiah|Esther|Job|"
         "Psalms?|Proverbs|Ecclesiastes|Song of Songs|Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|"
         "Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|Matthew|Mark|Luke|John|Acts|Romans|Corinthians|"
         "Galatians|Ephesians|Philippians|Colossians|Thessalonians|Timothy|Titus|Philemon|Hebrews|James|Peter|Jude|"
         "Revelation|Surah|Sura|Gen|Ex|Lev|Deut|Ps|Prov|Isa|Jer|Ezek|Matt|Mk|Lk|Jn|Rom|Cor|Gal|Eph|Phil|Col|Heb|Rev")

DAY_WORDS = re.compile(
    r"(?<![\w-])(?:(?P<which>next|this|coming|on|last|every|each)\s+)?"
    r"(?P<day>today|tonight|tomorrow|tmrw|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"(?:\s+(?P<part>morning|lunchtime|afternoon|evening|night))?(?![\w-])", re.IGNORECASE)
COUNTED_FROM_ANOTHER_DAY = re.compile(
    r"\b(?:weeks?|fortnights?|months?|years?)\b|"
    r"\b(?:days?|nights?|mornings?|afternoons?|evenings?)\s+(?:after|before|from|following|prior|later|earlier)\b|"
    r"\b(?:after|before|from|following|until|till|since)\s+(?:today|tonight|tomorrow|tmrw)\b", re.IGNORECASE)
RELATIVE_DAY = re.compile(r"\b(?:today|tonight|tomorrow|tmrw)\b", re.IGNORECASE)
SAID_NOT = re.compile(r"\bnot\s+$", re.IGNORECASE)
LISTED_TOGETHER = re.compile(
    r"\s*(?:,\s*)?(?:(?:&|(?:and|or|also|again|then|plus|as\s+well\s+as)\b)\s*)+", re.IGNORECASE)
LISTED_AFTER_A_COMMA = re.compile(r"\s*,\s*")
SAYS_TOMORROW = re.compile(r"\b(?:tomorrow|tmrw)\b", re.IGNORECASE)
SET_FOR_A_DAY = re.compile(r"(?:on|next|this|coming)\s", re.IGNORECASE)
THIS_PART = re.compile(r"(?<![\w-])this\s+(?P<part>morning|afternoon|evening)(?![\w-])", re.IGNORECASE)
CLOCK = re.compile(r"(?<![\w:.])(?:\d{1,2}(?::[0-5]\d)?\s*(?:am|pm)|\d{1,2}:[0-5]\d)(?![\w:])|"
                   rf"{timing.BARE_HOUR.pattern}|\b(?:noon|midday|midnight)\b", re.IGNORECASE)
IN_AMOUNT = re.compile(r"\bin\s+(?P<amount>\d{1,3}|an?|one|two|three)\s+(?P<unit>minutes?|mins?|hours?|hrs?|days?)\b",
                       re.IGNORECASE)
LINK = re.compile(r"[\s,]*(?:(?:at|by|around|about|from|for|before|after|until|till|on)\s+)?", re.IGNORECASE)
BOOKS_THAT_ARE_NAMES = {"john", "mark", "luke", "matthew", "matt", "james", "peter", "daniel", "samuel", "timothy", "ruth",
                        "esther", "joel", "amos", "jonah", "micah", "titus", "jude", "ezra", "joshua"}
BOOK_BEFORE = re.compile(rf"(?<![\w-])(?P<number>[1-3]\s?)?(?P<book>{BOOKS})\.?\s+$")
MORE_VERSES_AFTER = re.compile(r"\s*[-\u2013]\s*\d|:\d")
VERSE_LIST_AFTER = re.compile(r",\s?\d{1,3}(?![\d:.])(?!\s*(?:am|pm|people|of|o'clock|minutes?|mins?|hours?|hrs?)\b)", re.IGNORECASE)
READING_CUE = re.compile(r"\b(?:read|reading|verses?|chapters?|bible|scripture|passage|gospel|psalm|quote)\b", re.IGNORECASE)
PAST_TENSE_BEFORE = re.compile(r"\b(?:sent|said|wrote|was|were|had|got|received|came|did)\s+(?:[\w']+\s+)?$", re.IGNORECASE)
SINCE_BEFORE = re.compile(r"\b(?:from|since)\s+(?:[\w']+\s+)?$", re.IGNORECASE)
PAST_WORD = re.compile(r"\b(?:sent|said|wrote|was|were|had|got|received|came|did)\b", re.IGNORECASE)
POSSESSIVE_BEFORE = re.compile(r"\w['\u2019][sS]\s+$")
HAD_AFTER = re.compile(r"\s+\w+\s+(?:we|i|you|they|he|she)\s+(?:had|did|got|sent|made|received|wrote|said|held)\b",
                       re.IGNORECASE)
REQUEST_OPENING = re.compile(r"\W*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
                             r"(?:book|reserve|order|schedule|set|arrange|hire|rent)\b", re.IGNORECASE)
PRONOUNS = r"(?:i|i'm|i'll|i've|i'd|we|we're|we'll|you|you're|he|he's|she|she's|they|they're|it|it's|there|the)"
PASSED_ON = re.compile(rf"\bthat\s+{PRONOUNS}\b|\b(?i:tell|text|email|e-mail|message|let)\s+[A-Z][\w-]*(?:\s+know)?\s+(?i:{PRONOUNS})\b|"
                       r"\bsaying\b", re.IGNORECASE)
TELLING = re.compile(r"\b(?:tell|text|email|e-mail|message|write|reply|say|send|post|ask)\b", re.IGNORECASE)
COLON_STOP = re.compile(r"[.!?:]")
COLON_THEN_SPACE = re.compile(r":\s")
ADVERBS = r"(?:(?:also|just|then|please|now|quickly)\s+)*"
VERB_SLOT = re.compile(rf"(?:[.!?;,:\n(]|\b(?:to|and|then|please|you)\b)\s*{ADVERBS}$", re.IGNORECASE)
ONLY_ADVERBS = re.compile(rf"\s*{ADVERBS}", re.IGNORECASE)
QUOTE_MARK = re.compile(r"(?P<possessive>(?<=[sS])'(?!\w))|[\"\u201c\u201d]|(?<!\w)'|'(?!\w)")
KEEP_VERB = re.compile(r"\b(?:add|save|put|jot|note|write)\b", re.IGNORECASE)
KEEP_NOUN = re.compile(r"\b(?:notes?|list|diary|journal)\b", re.IGNORECASE)
KEEP_PHRASE = re.compile(r"\bnote down\b|\b(?:save|take|make) a note\b", re.IGNORECASE)
ACT_VERB = re.compile(r"\b(?:book|order|send|email|text|call|set|arrange|reserve|pay)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?\n]")
CLAUSE_END = re.compile(r"[.!?;,\n]|\b(?:and|then|but)\b", re.IGNORECASE)
REQUEST_CLAUSE_END = re.compile(r"[.!?;\n]|\b(?:and|then|but)\b", re.IGNORECASE)
MORNING_WORDS = re.compile(r"\b(?:alarm|wake|waking|woken|morning|early|breakfast|sunrise|before work)\b", re.IGNORECASE)
CLOSING_WORDS = re.compile(r"(?<!\bor )\b(?:anything|something) else\b|\banything more\b|\ball (?:done|set|sorted)\b", re.IGNORECASE)
DROPS_THE_LAST = re.compile(r"^\W*(?:(?:ok|okay|actually|no|wait|oh)\W+)*(?:never\s?mind|forget (?:it|that|about it)|scratch that|"
                            r"cancel that|different question|new question|something else)\b", re.IGNORECASE)
STARTS_A_REQUEST = re.compile(r"^\W*(?:please\s+)?(?:(?:can|could|would|will) you|i need|i want|i'd like|i would like|order|book|buy|"
                              r"send|email|text|call|ring|remind|set|schedule|add|pay|forward|reply|message|find|search|look up|"
                              r"play|turn|make|create|write|tell|get|check|move|put|save|share|open|start|cancel|delete|reserve|"
                              r"arrange)\b", re.IGNORECASE)
CLARIFIES = re.compile(r"\b(?:tell me|let me know|i(?:'ll| will)? need|please confirm|which|how many|what time|what day)\b",
                       re.IGNORECASE)
OFFERS_WITHOUT_A_QUESTION = re.compile(r"\bI can (?!not\b|help\b|explain\b)\w+ (?:it|that|this|them|one) for you\b|"
                                       r"\b(?:want|like) me to\b|"
                                       r"\bI'll \w+ (?:it|that|this|them)\b[^.!?]*\bif you (?:say so|like|want)\b", re.IGNORECASE)
REPORTS_DONE = re.compile(r"^\W*(?:done|booked|sent|ordered|added|saved|reserved|scheduled|all set)\b|"
                          r"\bI've (?:booked|sent|set|added|ordered|saved|reserved|scheduled|done)\b|"
                          r"\bI (?:have )?(?:booked|sent|ordered|added|saved|reserved|scheduled)\b|\bI'll remind you\b|"
                          r"\bit's (?:booked|done|set|sent|ordered)\b", re.IGNORECASE)
REAL_GO_AHEAD = re.compile(r"\W*(?:(?:ok|okay|alright)\W+)?(?:yes|yeah|yep|yup|sure|go ahead|do it|please do|go for it|send it|"
                           r"confirm|go on(?: then)?)(?:\W+(?:please|thanks|thank you))?\W*", re.IGNORECASE)
OFFER_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
OFFERS_TO_ACT = re.compile(r"\b(?:shall|should|can|may) I\b|\b(?:want|like) me to\b|\bneed your OK\b|\bgo ahead\b|"
                           r"\bis that (?:right|ok|okay|correct)\b|\b(?:ok|okay)\?", re.IGNORECASE)

DATES_NOTE = ("(Dates in this chat: some earlier messages were sent on another day, or their time has passed since. "
              "Date words in them count from when each was sent, not from now:\n{lines}\n"
              "If the latest message asks you to go ahead with something that was to be done at a date or time that has "
              "passed, don't do it: say when it was for and ask whether to reschedule it. A date that only says when "
              "something already happened, or that is part of words to pass on the same day, is no reason to stop. "
              "Otherwise answer as usual, without remarking on the time between messages or welcoming the user back.)")
DATES_LINE = "- \"{words}\" in a message sent {sent} meant {meant}: {state}."
PASSED, TODAY, AHEAD = "passed", "today", "still ahead"
OTHER_READING_REPLY = "{clock} (or {other} if you meant the {part})"
STALE_REPLY = ("That was for {meant} (\"{words}\" in your message on {asked}), and that has passed now, so I haven't "
               "done it. Do you still want it? Tell me when you'd like it instead, or say no to leave it.")
STALE_TOOL = "stale_date"
LATE_REMINDER = "{message} (This was due {due}.)"
SAYS_WHEN_DUE = re.compile(r"\(This was due [^()]*\.\)$")
MISSED_TITLE = "Not done: its day passed"
MISSED_MESSAGE = ("\"{title}\" was set for {due}, but it couldn't run then, so I haven't done it. Tell me in chat if "
                  "you'd like it rescheduled.")

_turn_messages: contextvars.ContextVar = contextvars.ContextVar("date_gap_turn_messages", default=())


@dataclass(frozen=True)
class TimedMessage:
    role: str
    text: str
    sent: float | None


@dataclass(frozen=True)
class DatedWords:
    words: str
    sent: datetime
    meant: date
    clock: tuple[int, int] | None
    ends: datetime
    kind: str | None = None
    other_clock: tuple[int, int] | None = None
    earlier_ends: datetime | None = None

    def was_ahead_when_said(self) -> bool:
        if self.meant > self.sent.date():
            return True
        return self.clock is not None and self.ends.timestamp() > self.sent.timestamp()

    def could_have_passed_when_said(self) -> bool:
        return self.earlier_ends is not None and self.earlier_ends.timestamp() <= self.sent.timestamp()

    def has_passed(self, now: datetime) -> bool:
        return now.timestamp() >= self.ends.timestamp()

    def passed_since_sent(self, now: datetime) -> bool:
        return self.has_passed(now) and not self.has_passed(self.sent)

    def is_news(self, now: datetime) -> bool:
        return self.sent.date() != now.date() or self.passed_since_sent(now)


def now_in(zone: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(time.time(), zone)


def sent_time(message: dict, now: float) -> float | None:
    value = message.get(TIME_FIELD)
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not is_number or not EARLIEST_SENT <= value <= min(LATEST_SENT, now + CLOCK_SKEW_SECONDS):
        return None
    return float(min(value, now))


def without_times(messages: list) -> list:
    return [{key: value for key, value in message.items() if key != TIME_FIELD}
            if isinstance(message, dict) and TIME_FIELD in message else message for message in messages]


def filled_in(timed: list[TimedMessage]) -> list[TimedMessage]:
    filled = []
    for index, message in enumerate(timed):
        after = timed[index + 1] if index + 1 < len(timed) else None
        neighbour = after if message.role == "user" else timed[index - 1] if index else None
        if message.sent is None and neighbour is not None and neighbour.role != message.role:
            message = TimedMessage(message.role, message.text, neighbour.sent)
        filled.append(message)
    return filled


def timed_messages(messages: list, now: float | None = None) -> list[TimedMessage]:
    moment = time.time() if now is None else now
    chat = [message for message in messages if isinstance(message, dict) and message.get("role") in CHAT_ROLES]
    return filled_in([TimedMessage(message["role"], without_app_notes(message_text(message)), sent_time(message, moment))
                      for message in chat])


def taken_times(messages: list) -> tuple[list, list[TimedMessage]]:
    timed = timed_messages(messages)
    return without_times(messages), timed if any(message.sent is not None for message in timed) else []


@contextlib.contextmanager
def for_turn(timed: list[TimedMessage]):
    token = _turn_messages.set(tuple(timed))
    try:
        yield
    finally:
        _turn_messages.reset(token)


def turn_messages() -> list[TimedMessage]:
    return list(_turn_messages.get())


def question_sent(timed: list[TimedMessage]) -> float | None:
    return timed[-3].sent if len(timed) >= 3 and timed[-3].role == "user" else None


def at(day: date, clock: tuple[int, int], zone) -> datetime:
    return datetime.combine(day, clock_time(*clock), tzinfo=zone)


def is_later_today(clock: tuple[int, int] | None, sent: datetime) -> bool:
    return clock is not None and clock > (sent.hour, sent.minute)


def meant_day(day_word: str, which: str, sent: datetime, clock: tuple[int, int] | None) -> date:
    today = sent.date()
    if day_word in TODAY_WORDS:
        return today
    if day_word in TOMORROW_WORDS:
        return today + timedelta(days=1)
    ahead = (WEEKDAYS.index(day_word) - today.weekday()) % 7
    if ahead == 0 and which != "next" and (which == "this" or is_later_today(clock, sent)):
        return today
    return today + timedelta(days=ahead or 7)


def ends_at(meant: date, clock: tuple[int, int] | None, part: str, zone) -> datetime:
    if clock == MIDNIGHT:
        return at(meant + timedelta(days=1), MIDNIGHT, zone)
    if clock is not None:
        return at(meant, clock, zone)
    if part in PART_ENDS:
        return at(meant, PART_ENDS[part], zone)
    return at(meant + timedelta(days=1), MIDNIGHT, zone)


def joins(text: str, start: int, end: int) -> bool:
    return 0 <= end - start <= MOST_LINK_CHARS and LINK.fullmatch(text, start, end) is not None


def starts_of(pattern: re.Pattern, text: str) -> list[int]:
    return [found.start() for found in pattern.finditer(text)]


def first_between(places: list[int], start: int, end: int) -> int | None:
    index = bisect_left(places, start)
    return places[index] if index < len(places) and places[index] < end else None


def last_before(places: list[int], end: int) -> int | None:
    index = bisect_left(places, end)
    return places[index - 1] if index else None


def count_between(places: list[int], start: int, end: int) -> int:
    return bisect_left(places, end) - bisect_left(places, start)


class TextScan:
    def __init__(self, text: str):
        self.text = text
        self._starts: dict[re.Pattern, list[int]] = {}

    def starts(self, pattern: re.Pattern) -> list[int]:
        if pattern not in self._starts:
            self._starts[pattern] = starts_of(pattern, self.text)
        return self._starts[pattern]

    @cached_property
    def sentence_ends(self) -> list[int]:
        return [found.end() for found in SENTENCE_END.finditer(self.text)]

    @cached_property
    def quote_marks(self) -> list[int]:
        counted, single_open, sentence = [], False, -1
        for mark in QUOTE_MARK.finditer(self.text):
            in_sentence = bisect_right(self.sentence_ends, mark.start())
            if in_sentence != sentence:
                single_open, sentence = False, in_sentence
            if mark.group("possessive") is not None and not single_open:
                continue
            if mark.group(0) == "'":
                single_open = not single_open
            counted.append(mark.start())
        return counted

    @cached_property
    def clause_breaks(self) -> list[re.Match]:
        return self.outside_quotes(CLAUSE_END)

    @cached_property
    def clause_starts(self) -> list[int]:
        return [found.start() for found in self.clause_breaks]

    @cached_property
    def clause_ends(self) -> list[int]:
        return [found.end() for found in self.clause_breaks]

    @cached_property
    def request_clause_ends(self) -> list[int]:
        return [found.end() for found in self.outside_quotes(REQUEST_CLAUSE_END)]

    @cached_property
    def told(self) -> tuple[list[int], list[int]]:
        found = list(PASSED_ON.finditer(self.text))
        return [told.end() for told in found], [told.start() for told in found]

    @cached_property
    def telling_colons(self) -> tuple[list[int], list[int]]:
        stops, verbs = self.starts(COLON_STOP), [(found.start(), found.end()) for found in TELLING.finditer(self.text)]
        verb_starts, ends, starts = [verb[0] for verb in verbs], [], []
        for colon in COLON_THEN_SPACE.finditer(self.text):
            verb_index = bisect_left(verb_starts, colon.start()) - 1
            if verb_index < 0 or verbs[verb_index][1] > colon.start():
                continue
            last_stop = last_before(stops, colon.start())
            if last_stop is None or verbs[verb_index][0] > last_stop:
                ends.append(colon.end())
                starts.append(verbs[verb_index][0])
        return ends, starts

    def outside_quotes(self, pattern: re.Pattern) -> list[re.Match]:
        return [found for found in pattern.finditer(self.text)
                if not self.is_inside_quotes(self.sentence_start(found.start()), found.start())]

    def sentence_start(self, place: int) -> int:
        index = bisect_right(self.sentence_ends, place)
        before = self.sentence_ends[index - 1] if index else 0
        return max(before, place - LOOK_BACK_CHARS, 0)

    def sentence_end(self, place: int) -> int:
        index = bisect_right(self.sentence_ends, place)
        after = self.sentence_ends[index] - 1 if index < len(self.sentence_ends) else len(self.text)
        return min(after, place + LOOK_BACK_CHARS, len(self.text))

    def is_inside_quotes(self, start: int, end: int) -> bool:
        return count_between(self.quote_marks, start, end) % 2 == 1

    def clause_start(self, place: int, clause_ends: list[int]) -> int:
        index = bisect_right(clause_ends, place)
        return max(clause_ends[index - 1] if index else 0, self.sentence_start(place))

    def clause_end(self, place: int) -> int:
        index = bisect_left(self.clause_starts, place)
        after = self.clause_starts[index] if index < len(self.clause_starts) else len(self.text)
        return min(after, self.sentence_end(place))

    def is_passed_on(self, start: int, end: int) -> bool:
        told_ends, told_starts = self.told
        told = bisect_right(told_ends, end) - 1
        if told >= 0 and told_starts[told] >= start:
            return True
        colon_ends, colon_verbs = self.telling_colons
        colon = bisect_right(colon_ends, end) - 1
        return colon >= 0 and colon_verbs[colon] >= start


def clock_in(clock_match: re.Match | None, part: str) -> tuple[int, int] | None:
    if clock_match is None:
        return None
    said = clock_match.group(0)
    clock = timing._clock(said)
    if clock is None or SAYS_MORNING_OR_AFTERNOON.search(said):
        return clock
    if part in LATE_PARTS and clock[0] < NOON_HOUR and clock != MIDNIGHT:
        return clock[0] + NOON_HOUR, clock[1]
    if part == "morning":
        return (clock[0] - NOON_HOUR, clock[1]) if clock[0] > NOON_HOUR else clock
    if part == "afternoon" and clock[0] < NOON_HOUR:
        return clock[0] + NOON_HOUR, clock[1]
    return clock


def other_reading(scan: TextScan, clock_match: re.Match | None, part: str, clock: tuple[int, int] | None) -> tuple[int, int] | None:
    if clock is None or part in PART_ENDS or part in LATE_PARTS:
        return None
    said = clock_match.group(0)
    is_unmarked_early = ":" in said and not said.startswith("0") and 1 <= clock[0] <= timing.LAST_AFTERNOON_HOUR
    if not is_unmarked_early or SAYS_MORNING_OR_AFTERNOON.search(said):
        return None
    sentence = scan.sentence_start(clock_match.start()), scan.sentence_end(clock_match.end())
    if first_between(scan.starts(MORNING_WORDS), *sentence) is not None:
        return None
    return clock[0] + NOON_HOUR, clock[1]


def is_in_the_small_hours(part: str, clock: tuple[int, int] | None) -> bool:
    return part in LATE_PARTS and clock is not None and MIDNIGHT < clock < SMALL_HOURS_END


def is_a_reference(scan: TextScan, clock: re.Match) -> bool:
    said, text = clock.group(0), scan.text
    if ":" not in said or SAYS_MORNING_OR_AFTERNOON.search(said):
        return False
    if MORE_VERSES_AFTER.match(text, clock.end()):
        return True
    book = BOOK_BEFORE.search(text, max(0, clock.start() - MOST_LINK_CHARS), clock.start())
    if book is None:
        return False
    if book.group("book").lower() not in BOOKS_THAT_ARE_NAMES or book.group("number"):
        return True
    if VERSE_LIST_AFTER.match(text, clock.end()):
        return True
    return first_between(scan.starts(READING_CUE), scan.sentence_start(clock.start()), scan.sentence_end(clock.end())) is not None


def clock_beside(text: str, words: re.Match, clocks: list[re.Match], starts: list[int], used: set[int]) -> re.Match | None:
    after = bisect_left(starts, words.end())
    for index in (after - 1, after):
        if not 0 <= index < len(clocks) or starts[index] in used:
            continue
        clock = clocks[index]
        if joins(text, words.end(), clock.start()) or joins(text, clock.end(), words.start()):
            used.add(clock.start())
            return clock
    return None


def spoken_amount(amount: str) -> int:
    return int(amount) if amount.isdigit() else SPOKEN_AMOUNTS[amount.lower()]


def amount_from(match: re.Match, sent: datetime) -> DatedWords:
    amount, unit = spoken_amount(match.group("amount")), match.group("unit").lower()
    if unit.startswith("day"):
        meant = sent.date() + timedelta(days=amount)
        return DatedWords(match.group(0), sent, meant, None, ends_at(meant, None, "", sent.tzinfo))
    seconds = amount * UNIT_SECONDS[unit[:3]]
    ends = (sent.astimezone(timezone.utc) + timedelta(seconds=seconds)).astimezone(sent.tzinfo)
    return DatedWords(match.group(0), sent, ends.date(), (ends.hour, ends.minute), ends)


def possible_reading(clock: tuple[int, int] | None, other_clock: tuple[int, int] | None, meant: date, part: str,
                     sent: datetime) -> tuple[tuple[int, int] | None, tuple[int, int] | None, datetime]:
    ends = ends_at(meant, clock, part, sent.tzinfo)
    if other_clock is not None and ends.timestamp() <= sent.timestamp():
        return other_clock, None, ends_at(meant, other_clock, part, sent.tzinfo)
    return clock, other_clock, ends


def one_day(scan: TextScan, sent: datetime, match: re.Match, day_word: str, which: str, part: str, clocks: list[re.Match],
            starts: list[int], used: set[int]) -> tuple[int, DatedWords]:
    text = scan.text
    clock_match = clock_beside(text, match, clocks, starts, used)
    clock = clock_in(clock_match, part or day_word)
    other_clock = other_reading(scan, clock_match, part or day_word, clock)
    meant = meant_day(day_word, which, sent, clock)
    if is_in_the_small_hours(part or day_word, clock):
        meant += timedelta(days=1)
    clock, other_clock, ends = possible_reading(clock, other_clock, meant, part, sent)
    start = min(match.start(), clock_match.start()) if clock_match else match.start()
    end = max(match.end(), clock_match.end()) if clock_match else match.end()
    earlier = earlier_this_week(meant, sent) if day_word in WEEKDAYS and which in ("", "on") else None
    earlier_ends = ends_at(earlier, clock, part, sent.tzinfo) if earlier else None
    return start, DatedWords(text[start:end], sent, meant, clock, ends, other_clock=other_clock, earlier_ends=earlier_ends)


def earlier_this_week(meant: date, sent: datetime) -> date | None:
    earlier = meant - timedelta(days=7)
    week_start = sent.date() - timedelta(days=sent.weekday())
    return earlier if earlier >= week_start else None


def day_words_from(scan: TextScan, sent: datetime, clocks: list[re.Match], used: set[int]) -> list[tuple[int, DatedWords]]:
    found, starts = [], [clock.start() for clock in clocks]
    for match in DAY_WORDS.finditer(scan.text):
        which = (match.group("which") or "").lower()
        if which in NOT_ONE_DAY:
            clock_beside(scan.text, match, clocks, starts, used)
        else:
            found.append(one_day(scan, sent, match, match.group("day").lower(), which, (match.group("part") or "").lower(),
                                 clocks, starts, used))
    for match in THIS_PART.finditer(scan.text):
        found.append(one_day(scan, sent, match, "today", "this", match.group("part").lower(), clocks, starts, used))
    return found


def clock_only(scan: TextScan, match: re.Match, sent: datetime) -> DatedWords | None:
    clock = clock_in(match, "")
    if clock is None:
        return None
    other_clock, today, zone = other_reading(scan, match, "", clock), sent.date(), sent.tzinfo
    if is_later_today(clock, sent):
        return DatedWords(match.group(0), sent, today, clock, at(today, clock, zone), other_clock=other_clock)
    if other_clock is not None and is_later_today(other_clock, sent):
        return DatedWords(match.group(0), sent, today, other_clock, at(today, other_clock, zone), earlier_ends=at(today, clock, zone))
    tomorrow = today + timedelta(days=1)
    return DatedWords(match.group(0), sent, tomorrow, clock, at(tomorrow, clock, zone), other_clock=other_clock,
                      earlier_ends=at(today, clock, zone))


def is_used_as_a_verb(scan: TextScan, sentence_start: int, place: int) -> bool:
    if ONLY_ADVERBS.fullmatch(scan.text, sentence_start, place):
        return True
    return VERB_SLOT.search(scan.text, max(0, place - MOST_LINK_CHARS), place) is not None


def is_said_while_doing(scan: TextScan, start: int, end: int) -> bool:
    sentence_start, sentence_end = scan.sentence_start(start), scan.sentence_end(end)
    colon = first_between(scan.starts(COLON_THEN_SPACE), sentence_start, sentence_end)
    next_sentence_end = scan.sentence_end(sentence_end + 1) if sentence_end < len(scan.text) else sentence_end
    limit = next_sentence_end if colon is None else colon
    act_verbs = scan.starts(ACT_VERB)
    index = bisect_left(act_verbs, sentence_start)
    while index < len(act_verbs) and act_verbs[index] < limit:
        place = act_verbs[index]
        if not scan.is_inside_quotes(sentence_start, place) and is_used_as_a_verb(scan, sentence_start, place):
            return True
        index += 1
    return False


def says_to_keep(scan: TextScan, start: int, end: int) -> bool:
    if first_between(scan.starts(KEEP_PHRASE), start, end) is not None:
        return True
    verb, noun = first_between(scan.starts(KEEP_VERB), start, end), last_before(scan.starts(KEEP_NOUN), end)
    return verb is not None and noun is not None and noun > verb


def is_in_a_colon_note(scan: TextScan, start: int) -> bool:
    sentence_start = scan.sentence_start(start)
    colon = last_before(scan.starts(COLON_THEN_SPACE), start)
    return colon is not None and colon >= sentence_start and says_to_keep(scan, sentence_start, colon)


def is_kept(scan: TextScan, start: int, end: int) -> bool:
    clause_start, clause_end = scan.clause_start(start, scan.clause_ends), scan.clause_end(end)
    if not is_in_a_colon_note(scan, start) and not says_to_keep(scan, clause_start, clause_end):
        return False
    return not is_said_while_doing(scan, start, end)


def asks_to_book_from(scan: TextScan, start: int) -> bool:
    opening = REQUEST_OPENING.match(scan.text, scan.clause_start(start, scan.request_clause_ends))
    return opening is not None and opening.end() <= start and first_between(scan.starts(PAST_WORD), opening.end(), start) is None


def has_happened(scan: TextScan, start: int, words: DatedWords, from_arty: bool) -> bool:
    text, reach, end = scan.text, max(0, start - MOST_LINK_CHARS), start + len(words.words)
    if PAST_TENSE_BEFORE.search(text, reach, start):
        return True
    if from_arty and (POSSESSIVE_BEFORE.search(text, reach, start) or HAD_AFTER.match(text, end)):
        return True
    if not SINCE_BEFORE.search(text, reach, start) or asks_to_book_from(scan, start):
        return False
    return not words.was_ahead_when_said() or words.could_have_passed_when_said()


def kind_at(scan: TextScan, start: int, words: DatedWords, from_arty: bool) -> str:
    if is_kept(scan, start, start + len(words.words)):
        return KEPT
    if has_happened(scan, start, words, from_arty):
        return HAPPENED
    sentence_start = scan.sentence_start(start)
    if scan.is_passed_on(sentence_start, start) or scan.is_inside_quotes(sentence_start, start):
        return SAID
    return ACT


def clocks_in(scan: TextScan) -> list[re.Match]:
    return [clock for clock in CLOCK.finditer(scan.text) if not is_a_reference(scan, clock)]


def found_in(scan: TextScan, sent: datetime) -> list[tuple[int, DatedWords]]:
    clocks, used = clocks_in(scan), set()
    found = day_words_from(scan, sent, clocks, used)
    found += [(match.start(), amount_from(match, sent)) for match in IN_AMOUNT.finditer(scan.text)]
    found += [(clock.start(), words) for clock in clocks
              if clock.start() not in used and (words := clock_only(scan, clock, sent)) is not None]
    return sorted(found, key=lambda item: item[0])


def with_kind(scan: TextScan, start: int, words: DatedWords, from_arty: bool) -> DatedWords:
    return dataclasses.replace(words, kind=kind_at(scan, start, words, from_arty))


def scanned_parts(text: str) -> list[str]:
    if len(text) <= MOST_WHOLE_CHARS:
        return [text]
    middle = (len(text) - SCANNED_PART_CHARS) // 2
    return [text[:SCANNED_PART_CHARS], text[middle:middle + SCANNED_PART_CHARS], text[-SCANNED_PART_CHARS:]]


def sent_in(message: TimedMessage, zone) -> datetime | None:
    return None if message.sent is None else datetime.fromtimestamp(message.sent, zone)


def dated_in(message: TimedMessage, zone) -> list[DatedWords]:
    sent = sent_in(message, zone)
    if sent is None:
        return []
    return [words for part in scanned_parts(message.text) for _, words in found_in(TextScan(part), sent)]


def stopping_words(message: TimedMessage, offered: datetime, now: datetime) -> Iterator[DatedWords]:
    sent = sent_in(message, now.tzinfo)
    if sent is None:
        return
    for part in scanned_parts(message.text):
        scan = TextScan(part)
        for start, words in found_in(scan, sent):
            if words.passed_since_sent(now) and stops_a_go_ahead(with_kind(scan, start, words, message.role == "assistant"),
                                                                 offered, now):
                yield words


def day_and_date(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B}"


def clock_words(clock: tuple[int, int]) -> str:
    return f"{clock[0]:02d}:{clock[1]:02d}"


def meant_words(words: DatedWords) -> str:
    clock = f", {clock_words(words.clock)}" if words.clock else ""
    other = f" or {clock_words(words.other_clock)}" if words.other_clock else ""
    return day_and_date(words.meant) + clock + other


def reply_words(words: DatedWords) -> str:
    if not words.clock or not words.other_clock:
        return meant_words(words)
    part = "evening" if words.other_clock[0] >= EVENING_HOUR else "afternoon"
    clocks = OTHER_READING_REPLY.format(clock=clock_words(words.clock), other=clock_words(words.other_clock), part=part)
    return f"{day_and_date(words.meant)}, {clocks}"


def sent_words(sent: datetime) -> str:
    return f"{sent:%a} {sent.day} {sent:%b %H:%M}"


def state_of(words: DatedWords, now: datetime) -> str:
    if words.has_passed(now):
        return PASSED
    return TODAY if words.meant == now.date() else AHEAD


def news_in(timed: list[TimedMessage], now: datetime) -> list[DatedWords]:
    found = [words for message in timed[-MOST_SCANNED_MESSAGES:] for words in dated_in(message, now.tzinfo) if words.is_news(now)]
    return found[-MOST_NOTE_LINES:]


def dates_note(timed: list[TimedMessage], now: datetime) -> str:
    news = news_in(timed, now)
    if not news:
        return ""
    lines = "\n".join(DATES_LINE.format(words=words.words, sent=sent_words(words.sent), meant=meant_words(words),
                                        state=state_of(words, now)) for words in news)
    return DATES_NOTE.format(lines=lines)


def turn_note(zone) -> str:
    timed = turn_messages()
    note = dates_note(timed, now_in(zone)) if timed else ""
    return f"\n\n{note}" if note else ""


def latest_request() -> TimedMessage | None:
    requests = [message for message in turn_messages() if message.role == "user"]
    return requests[-1] if requests else None


def says_a_time(scan: TextScan, clocks: list[re.Match]) -> bool:
    return bool(clocks) or IN_AMOUNT.search(scan.text) is not None


def is_in_the_small_hours_now(sent: datetime) -> bool:
    return (sent.hour, sent.minute) < SMALL_HOURS_END


def says_the_small_hours(words: DatedWords) -> bool:
    return words.clock is not None and words.clock < SMALL_HOURS_END


def is_tonights_midnight(words: DatedWords) -> bool:
    return words.clock == MIDNIGHT and words.meant == words.sent.date()


def is_another_days_midnight(words: DatedWords) -> bool:
    return words.clock == MIDNIGHT and words.meant != words.sent.date()


def day_of(words: DatedWords) -> date:
    return words.meant + timedelta(days=1) if is_tonights_midnight(words) else words.meant


def is_the_reminders_day(scan: TextScan, start: int, words: DatedWords) -> bool:
    is_acted = with_kind(scan, start, words, False).kind == ACT
    return is_acted and SAID_NOT.search(scan.text, 0, start) is None


def are_listed_under_one_clock(text: str, earlier: tuple[int, DatedWords], later: tuple[int, DatedWords]) -> bool:
    (earlier_start, earlier_words), (later_start, later_words) = earlier, later
    if earlier_words.clock is not None and later_words.clock is not None:
        return False
    gap = earlier_start + len(earlier_words.words), later_start
    if LISTED_TOGETHER.fullmatch(text, *gap):
        return True
    return earlier_words.clock is None and LISTED_AFTER_A_COMMA.fullmatch(text, *gap) is not None


def is_a_list_of_days(text: str, days: list[tuple[int, DatedWords]]) -> bool:
    return any(are_listed_under_one_clock(text, earlier, later) for earlier, later in zip(days, days[1:]))


def is_tomorrow_said_before_dawn(words: DatedWords) -> bool:
    return is_in_the_small_hours_now(words.sent) and SAYS_TOMORROW.search(words.words) is not None


def is_the_send_day_or_the_next(words: DatedWords, first: datetime) -> bool:
    return first.date() - words.sent.date() in (timedelta(days=0), timedelta(days=1))


def is_a_reading_of(clock: tuple[int, int], said: tuple[int, int] | None) -> bool:
    if said is None:
        return False
    is_the_evening_hour = 1 <= said[0] < NOON_HOUR and clock == (said[0] + NOON_HOUR, said[1])
    return clock == said or is_the_evening_hour


def is_a_relative_day(words: DatedWords) -> bool:
    return RELATIVE_DAY.search(words.words) is not None and not is_another_days_midnight(words)


def is_set_for_another_day(words: DatedWords) -> bool:
    is_set = words.clock is not None or SET_FOR_A_DAY.match(words.words) is not None
    return is_set and RELATIVE_DAY.search(words.words) is None


def is_late_in_the_night_named(words: DatedWords, first: datetime) -> bool:
    is_a_night = timing.NIGHT_PARTS.search(words.words.lower()) is not None
    return is_a_night and (first.hour, first.minute) < SMALL_HOURS_END and first.date() in (words.meant, words.meant + timedelta(days=1))


def day_asked_for(text: str, sent: datetime, first: datetime) -> date | None:
    clock = first.hour, first.minute
    if COUNTED_FROM_ANOTHER_DAY.search(text):
        return None
    scan = TextScan(spoken_time.in_digits(text))
    clocks = clocks_in(scan)
    named = day_words_from(scan, sent, clocks, set())
    if is_in_the_small_hours_now(sent) and any(says_the_small_hours(words) for _, words in named):
        return None
    days = sorted(((start, words) for start, words in named if is_the_reminders_day(scan, start, words)), key=lambda day: day[0])
    if is_a_list_of_days(scan.text, days):
        return None
    acted = [words for _, words in days]
    if any(is_set_for_another_day(words) for words in acted):
        return None
    if says_a_time(scan, clocks):
        acted = [words for words in acted if is_a_reading_of(clock, words.clock) or is_a_reading_of(clock, words.other_clock)]
    if len(acted) != 1 or not is_a_relative_day(acted[0]):
        return None
    if is_tomorrow_said_before_dawn(acted[0]) and is_the_send_day_or_the_next(acted[0], first):
        return None
    if not says_a_time(scan, clocks) and is_late_in_the_night_named(acted[0], first):
        return None
    return day_of(acted[0])


def requested_day(now: datetime, first: datetime) -> date | None:
    request = latest_request()
    if request is None:
        return None
    sent = now if request.sent is None else datetime.fromtimestamp(request.sent, now.tzinfo)
    return day_asked_for(request.text[:MOST_WHOLE_CHARS], sent, first)


def offered_part(text: str) -> str:
    if not REPORTS_DONE.search(text):
        return text
    return " ".join(sentence for sentence in OFFER_SENTENCE_BREAK.split(text) if is_an_offer(sentence))


def is_a_go_ahead_to_an_offer(chat: list[TimedMessage]) -> bool:
    if len(chat) < 3 or [message.role for message in chat[-3:]] != ["user", "assistant", "user"]:
        return False
    offer, reply = offered_part(chat[-2].text), chat[-1].text.strip()
    if asks_to_act(offer):
        return is_a_go_ahead(reply)
    return OFFERS_WITHOUT_A_QUESTION.search(offer) is not None and REAL_GO_AHEAD.fullmatch(reply) is not None


def asks_to_act(text: str) -> bool:
    return "?" in text and OFFERS_TO_ACT.search(text) is not None


def is_an_offer(text: str) -> bool:
    if REPORTS_DONE.search(text):
        return False
    return asks_to_act(text) or OFFERS_WITHOUT_A_QUESTION.search(text) is not None


def stops_a_go_ahead(words: DatedWords, offered: datetime, now: datetime) -> bool:
    if words.kind in (HAPPENED, KEPT) or not words.passed_since_sent(now):
        return False
    if words.kind == SAID:
        return now.date() > offered.date()
    return now.timestamp() - words.ends.timestamp() >= STALE_GRACE_SECONDS


def is_a_closing_turn(message: TimedMessage) -> bool:
    if message.role != "assistant":
        return False
    if CLOSING_WORDS.search(message.text) or REPORTS_DONE.search(message.text):
        return True
    asks_something = "?" in message.text or CLARIFIES.search(message.text) is not None
    return not asks_something and not is_an_offer(message.text)


def is_a_long_pause(earlier: TimedMessage, later: TimedMessage) -> bool:
    if earlier.sent is None or later.sent is None:
        return False
    return later.sent - earlier.sent > MOST_TASK_PAUSE_SECONDS


def is_a_clarifying_question(message: TimedMessage) -> bool:
    return message.role == "assistant" and not is_a_closing_turn(message) and not is_an_offer(message.text)


def opens_a_new_request(message: TimedMessage) -> bool:
    return message.role == "user" and (DROPS_THE_LAST.search(message.text) or STARTS_A_REQUEST.search(message.text)) is not None


def ends_the_task_after_a_pause(earlier: TimedMessage, later: TimedMessage) -> bool:
    if not is_a_long_pause(earlier, later):
        return False
    return not is_a_clarifying_question(earlier) or opens_a_new_request(later)


def is_a_question_from_arty(message: TimedMessage | None) -> bool:
    return message is not None and message.role == "assistant" and not is_a_closing_turn(message)


def starts_a_new_request(message: TimedMessage, before: TimedMessage | None) -> bool:
    if message.role != "user":
        return False
    if DROPS_THE_LAST.search(message.text):
        return True
    return STARTS_A_REQUEST.search(message.text) is not None and not is_a_question_from_arty(before)


def task_messages(timed: list[TimedMessage]) -> list[TimedMessage]:
    window = timed[-MOST_SCANNED_MESSAGES:-1]
    if not window:
        return []
    task = [window[-1]]
    for index in range(len(window) - 2, -1, -1):
        message = window[index]
        is_the_request = index == len(window) - 2
        if is_a_closing_turn(message) or (not is_the_request and ends_the_task_after_a_pause(message, window[index + 1])):
            break
        task.append(message)
        if starts_a_new_request(message, window[index - 1] if index else None):
            break
    return list(reversed(task))


def messages_to_check(timed: list[TimedMessage]) -> list[TimedMessage]:
    offer = timed[-2]
    if not REPORTS_DONE.search(offer.text):
        return task_messages(timed)
    return [TimedMessage(offer.role, offered_part(offer.text), offer.sent)]


def stale_go_ahead(timed: list[TimedMessage], now: datetime) -> str | None:
    if not is_a_go_ahead_to_an_offer(timed):
        return None
    request, offer = timed[-3], timed[-2]
    offered_at = offer.sent if offer.sent is not None else request.sent
    if offered_at is None:
        return None
    offered = datetime.fromtimestamp(offered_at, now.tzinfo)
    first = next((words for message in messages_to_check(timed) for words in stopping_words(message, offered, now)), None)
    if first is None:
        return None
    return STALE_REPLY.format(meant=reply_words(first), words=first.words, asked=day_and_date(first.sent.date()))


def turn_stale_go_ahead(zone) -> str | None:
    timed = turn_messages()
    return stale_go_ahead(timed, now_in(zone)) if timed else None


def due_words(due: float, zone) -> str:
    moment = datetime.fromtimestamp(due, zone)
    return f"{day_and_date(moment.date())} at {moment:%H:%M}"


def is_long_overdue(due: float, now: float) -> bool:
    return now - due >= MISSED_GRACE_SECONDS


def missed_its_day(due: float, now: float, zone) -> bool:
    if not is_long_overdue(due, now):
        return False
    return datetime.fromtimestamp(now, zone).date() > datetime.fromtimestamp(due, zone).date()


def late_reminder(message: str, due: float, zone) -> str:
    if SAYS_WHEN_DUE.search(message.rstrip()):
        return message
    return LATE_REMINDER.format(message=message.rstrip(), due=due_words(due, zone))


def missed_message(title: str, due: float, zone) -> str:
    return MISSED_MESSAGE.format(title=title, due=due_words(due, zone))
