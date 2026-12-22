import re
import textwrap
import unicodedata
from dataclasses import dataclass

from speaking_voice import MAX_SENTENCE_CHARS

SENTENCE_GAP_SECONDS = 0.35
PARAGRAPH_GAP_SECONDS = 0.8
PLAIN_PAUSE_SECONDS = 2.0
SHORTEST_PAUSE_SECONDS = 0.2
LONGEST_PAUSE_SECONDS = 60.0
SHORTEST_PHASE_SECONDS = 1
LONGEST_PHASE_SECONDS = 15
DEFAULT_PATTERN = (4, 2, 6, 0)
BOX_PATTERN = (4, 4, 4, 4)
DEFAULT_BREATHING_MINUTES = 2.0
LONGEST_BREATHING_MINUTES = 29.0
OPENING = "Let's breathe together. Get comfortable, and let your shoulders drop."
CLOSING = "Well done. Take a moment before you carry on."
BREATHE_IN, HOLD, BREATHE_OUT = "Breathe in.", "Hold.", "Breathe out."
AFTER_OPENING_SECONDS = 2.0
BEFORE_CLOSING_SECONDS = 1.5

MARK = re.compile(r"\[([^\[\]]*)\](\([^()\s]*\))?")
PAUSE = re.compile(r"\s*(?:pause|break|silence|wait)\b\s*(?:for\b|of\b|[:=])?\s*(?P<amount>-?\d+(?:\.\d+)?)?\s*"
                   r"(?P<unit>ms|milliseconds?|s|secs?|seconds?|m|mins?|minutes?)?\s*", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?\u2026])\s+|(?<=[\u3002\uff01\uff1f])")
LINE_LEAD = re.compile(r"^\s*(?:#+|>|[-+*\u2022](?=\s))\s*")
MARKUP = str.maketrans("", "", "*`#~[]<>|")
UNSPOKEN_CATEGORIES = frozenset({"So", "Sk", "Cs", "Co", "Cn"})


@dataclass(frozen=True)
class Speech:
    text: str
    lasts_seconds: float = 0.0


@dataclass(frozen=True)
class Silence:
    seconds: float


def clamped(value: float, lowest: float, highest: float) -> float:
    return max(lowest, min(value, highest))


def pause_seconds(mark: str) -> float | None:
    found = PAUSE.fullmatch(" ".join(mark.split()))
    if found is None:
        return None
    if found["amount"] is None:
        return PLAIN_PAUSE_SECONDS
    unit = (found["unit"] or "s").lower()
    scale = 0.001 if unit == "ms" or unit.startswith("milli") else 60.0 if unit.startswith("m") else 1.0
    return clamped(float(found["amount"]) * scale, SHORTEST_PAUSE_SECONDS, LONGEST_PAUSE_SECONDS)


def speakable(text: str) -> str:
    plain = "".join(character for character in LINE_LEAD.sub("", text).translate(MARKUP)
                    if unicodedata.category(character) not in UNSPOKEN_CATEGORIES)
    return " ".join(plain.split())


def sentences_of(text: str) -> list[str]:
    pieces = []
    for sentence in SENTENCE_BREAK.split(speakable(text)):
        if any(character.isalnum() for character in sentence):
            pieces += textwrap.wrap(sentence, MAX_SENTENCE_CHARS)
    return pieces


def line_segments(line: str) -> list:
    segments, words, position = [], "", 0
    for mark in MARK.finditer(line):
        words += line[position:mark.start()]
        position = mark.end()
        if mark[2]:
            words += mark[1]
        elif (seconds := pause_seconds(mark[1])) is not None:
            segments += [*map(Speech, sentences_of(words)), Silence(seconds)]
            words = ""
    return segments + [*map(Speech, sentences_of(words + line[position:]))]


def with_natural_gaps(lines: list[list]) -> list:
    segments: list = []
    gap = SENTENCE_GAP_SECONDS
    for line in lines:
        if not line:
            gap = PARAGRAPH_GAP_SECONDS
            continue
        for segment in line:
            if isinstance(segment, Speech) and segments and isinstance(segments[-1], Speech):
                segments.append(Silence(gap))
            segments.append(segment)
            gap = SENTENCE_GAP_SECONDS
    return segments


def parsed(script: str) -> list:
    return with_natural_gaps([line_segments(line) for line in script.splitlines()])


def breathing_pattern(written: str) -> tuple[int, int, int, int]:
    if "box" in written.lower():
        return BOX_PATTERN
    numbers = [int(found) for found in re.findall(r"\d{1,4}", written)]
    if len(numbers) == 2:
        numbers = [numbers[0], 0, numbers[1], 0]
    elif len(numbers) == 3:
        numbers = [*numbers, 0]
    if len(numbers) != 4:
        return DEFAULT_PATTERN
    breathe_in, hold_full, breathe_out, hold_empty = numbers
    return (int(clamped(breathe_in, SHORTEST_PHASE_SECONDS, LONGEST_PHASE_SECONDS)),
            int(clamped(hold_full, 0, LONGEST_PHASE_SECONDS)),
            int(clamped(breathe_out, SHORTEST_PHASE_SECONDS, LONGEST_PHASE_SECONDS)),
            int(clamped(hold_empty, 0, LONGEST_PHASE_SECONDS)))


def breathing_rounds(pattern: tuple, minutes: float | None, rounds: int | None) -> int:
    cycle = sum(pattern)
    most = int(LONGEST_BREATHING_MINUTES * 60 // cycle)
    if rounds is None or rounds <= 0:
        wanted = minutes if minutes is not None and minutes > 0 else DEFAULT_BREATHING_MINUTES
        rounds = round(min(wanted, LONGEST_BREATHING_MINUTES) * 60 / cycle)
    return int(clamped(rounds, 1, most))


def breathing(pattern: tuple, rounds: int) -> list:
    cues = (BREATHE_IN, HOLD, BREATHE_OUT, HOLD)
    one_round = [Speech(cue, seconds) for cue, seconds in zip(cues, pattern) if seconds]
    return [Speech(OPENING), Silence(AFTER_OPENING_SECONDS), *one_round * rounds,
            Silence(BEFORE_CLOSING_SECONDS), Speech(CLOSING)]
