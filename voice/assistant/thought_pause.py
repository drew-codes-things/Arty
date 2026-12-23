import re
from dataclasses import dataclass
from typing import Mapping

import numpy

SAMPLE_RATE = 16000
PCM_SCALE = 32768.0
DEFAULT_WORD_WAIT_SECONDS = 1.6
DEFAULT_RISE_WAIT_SECONDS = 0.8
UNFINISHED_ENDINGS = frozenset({
    "and", "or", "but", "so", "because", "cos", "then", "um", "umm", "uh", "uhh", "er", "erm", "hmm", "with", "to", "of",
    "the", "a", "an", "if", "when", "for", "my", "your", "plus", "also", "maybe"})
STRANDED_PREPOSITIONS = frozenset({"to", "of", "with", "for", "about", "from", "at", "in", "on", "into"})
TRAILING_OFF = re.compile(r"(?:\.\.\.|…|,|-)\s*$")
QUESTION_MARK_AT_THE_END = re.compile(r"\?\s*$")
ENDS_IN_A_QUESTION_WORD = re.compile(
    r"\b(?:what|why|how|when|where|who|which|right|okay|ok|yeah|eh|huh|isn't it|aren't you|don't you|didn't you)\W*$",
    re.IGNORECASE)
LAST_WORD = re.compile(r"([a-z']+)\W*$", re.IGNORECASE)
ASKS_A_QUESTION = re.compile(
    r"^\W*(?:what|when|where|who|whom|whose|why|how|which|is|are|am|was|were|do|does|did|can|could|will|would|should|"
    r"shall|may|might|have|has|had|isn't|aren't|don't|doesn't|didn't|won't|wouldn't|can't|couldn't)\b|\?\s*$",
    re.IGNORECASE)
NUMBER_WORD = (r"(?:\d+|zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
               r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
               r"double|triple)")
NUMBER_RUN = re.compile(rf"\b{NUMBER_WORD}(?:[\s,-]+{NUMBER_WORD}){{2,}}\W*$", re.IGNORECASE)
NUMBER_BEING_GIVEN = re.compile(
    rf"\b(?:number|code|pin|postcode|reference)(?:\s+is)?[\s:,]+{NUMBER_WORD}(?:[\s,-]+{NUMBER_WORD})*\W*$",
    re.IGNORECASE)
CLOCK_TIME = re.compile(
    r"\b(?:at|for|by|until|till|before|after|from|to|it's|it is)\s+"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[\s-]+"
    r"(?:oh|twenty|thirty|forty|fifty)[\s-]+(?:one|two|three|four|five|six|seven|eight|nine)\W*$", re.IGNORECASE)
LIST_LEAD = re.compile(r"\b(?:need|needs|buy|get|add|list|shopping|order|pack)\b", re.IGNORECASE)
LIST_IS_CLOSED = re.compile(r"\b(?:and|or|please|thanks|list)\b", re.IGNORECASE)
DANGLING_WORDS = frozenset({
    "i", "i'm", "i've", "i'll", "i'd", "we", "we're", "they", "he", "she", "is", "gonna", "wanna", "going"})
CLOSED_SHORT_SENTENCE = re.compile(
    r"\b(?:is|going|(?:so|neither|nor)\s+(?:am|do|did|have|had|can|could|will|would|was|were)\s+(?:i|we|they|he|she))"
    r"\.\s*$", re.IGNORECASE)
QUESTION_OPENING = re.compile(
    r"^\W*(?:what|when|where|who|whose|why|how|which|is|are|am|was|were|do|does|did|can|could|will|would|should|shall|"
    r"may|might|have|has|had|isn't|aren't|don't|doesn't|didn't|won't|wouldn't|can't|couldn't)\b", re.IGNORECASE)
ASKS_FOR_A_FAVOUR = re.compile(r"^\W*(?:can|could|will|would)\s+(?:you|u)\b", re.IGNORECASE)
NEVER_CLEARLY_LAST = UNFINISHED_ENDINGS | STRANDED_PREPOSITIONS | DANGLING_WORDS
PITCH_WINDOW_SECONDS = 0.04
PITCH_HOP_SECONDS = 0.02
TAIL_SECONDS = 0.5
LOWEST_PITCH_HZ = 70.0
HIGHEST_PITCH_HZ = 400.0
VOICED_CORRELATION = 0.5
LOUD_BELOW_PEAK_DB = 30.0
MIN_VOICED_FRAMES = 6
RISE_SEMITONES = 4.0
END_FRAMES = 4
END_SEMITONES_PER_FRAME = 0.15
EARLIER_SECONDS = 2.0
MIN_EARLIER_VOICED_FRAMES = 20
EARLIER_RANGE_PERCENTILE = 95
ABOVE_EARLIER_RANGE_SEMITONES = 1.0
SEMITONES_PER_OCTAVE = 12.0


def trails_off(text: str) -> bool:
    if TRAILING_OFF.search(text):
        return True
    last = LAST_WORD.search(text)
    if not last:
        return False
    word = last.group(1).lower()
    return word in UNFINISHED_ENDINGS and not is_a_finished_question(text, word)


def is_a_finished_question(text: str, last_word: str) -> bool:
    if QUESTION_MARK_AT_THE_END.search(text):
        return True
    return asks_a_question(text) and last_word in STRANDED_PREPOSITIONS


def asks_a_question(text: str) -> bool:
    return bool(ASKS_A_QUESTION.search(text) or ENDS_IN_A_QUESTION_WORD.search(text))


def finished_question(text: str) -> bool:
    if not QUESTION_MARK_AT_THE_END.search(text) or not QUESTION_OPENING.search(text) or ASKS_FOR_A_FAVOUR.search(text):
        return False
    last = LAST_WORD.search(text)
    return last is None or last.group(1).lower() not in NEVER_CLEARLY_LAST


def lists_without_an_end(text: str) -> bool:
    lead = LIST_LEAD.search(text)
    if not lead:
        return False
    items = text[lead.end():].split(",")
    return len(items) > 1 and not LIST_IS_CLOSED.search(items[-1])


def stops_mid_way(text: str) -> bool:
    if QUESTION_MARK_AT_THE_END.search(text):
        return False
    if NUMBER_BEING_GIVEN.search(text) or (NUMBER_RUN.search(text) and not CLOCK_TIME.search(text)):
        return True
    if asks_a_question(text) or CLOSED_SHORT_SENTENCE.search(text):
        return False
    last = LAST_WORD.search(text)
    return bool(last and last.group(1).lower() in DANGLING_WORDS) or lists_without_an_end(text)


def samples_of(audio: bytes) -> numpy.ndarray:
    whole = len(audio) - len(audio) % 2
    return numpy.frombuffer(audio[:whole], dtype="<i2").astype(numpy.float64) / PCM_SCALE


def frame_levels(samples: numpy.ndarray, window: int, hop: int) -> numpy.ndarray:
    starts = range(0, len(samples) - window + 1, hop)
    return numpy.array([numpy.sqrt(numpy.mean(samples[start:start + window] ** 2)) + 1e-12 for start in starts])


def voiced_end(samples: numpy.ndarray) -> int:
    window = int(PITCH_WINDOW_SECONDS * SAMPLE_RATE)
    hop = int(PITCH_HOP_SECONDS * SAMPLE_RATE)
    if len(samples) < window:
        return 0
    levels_db = 20 * numpy.log10(frame_levels(samples, window, hop))
    loud = numpy.nonzero(levels_db > levels_db.max() - LOUD_BELOW_PEAK_DB)[0]
    return int(loud[-1]) * hop + window


def frame_pitch(frame: numpy.ndarray) -> float | None:
    centred = frame - frame.mean()
    energy = float(numpy.dot(centred, centred))
    if energy <= 1e-9:
        return None
    correlation = numpy.correlate(centred, centred, mode="full")[len(centred) - 1:] / energy
    shortest = int(SAMPLE_RATE / HIGHEST_PITCH_HZ)
    longest = min(len(correlation) - 1, int(SAMPLE_RATE / LOWEST_PITCH_HZ))
    if longest <= shortest:
        return None
    lag = shortest + int(numpy.argmax(correlation[shortest:longest + 1]))
    if correlation[lag] < VOICED_CORRELATION:
        return None
    return SAMPLE_RATE / lag


def pitch_track(samples: numpy.ndarray) -> list[float]:
    window = int(PITCH_WINDOW_SECONDS * SAMPLE_RATE)
    hop = int(PITCH_HOP_SECONDS * SAMPLE_RATE)
    pitches = (frame_pitch(samples[start:start + window]) for start in range(0, len(samples) - window + 1, hop))
    return [pitch for pitch in pitches if pitch is not None]


def semitones_of(samples: numpy.ndarray) -> numpy.ndarray:
    return SEMITONES_PER_OCTAVE * numpy.log2(numpy.array(pitch_track(samples), dtype=numpy.float64))


def pitch_rises(audio: bytes) -> bool:
    samples = samples_of(audio)
    if not samples.any():
        return False
    end = voiced_end(samples)
    tail_start = max(0, end - int(TAIL_SECONDS * SAMPLE_RATE))
    earlier_start = max(0, tail_start - int(EARLIER_SECONDS * SAMPLE_RATE))
    tail = semitones_of(samples[tail_start:end])
    earlier = semitones_of(samples[earlier_start:tail_start])
    if len(tail) < MIN_VOICED_FRAMES or len(earlier) < MIN_EARLIER_VOICED_FRAMES:
        return False
    last = float(numpy.median(tail[-3:]))
    climbs_at_the_end = last - float(tail.min()) >= RISE_SEMITONES and end_slope(tail) >= END_SEMITONES_PER_FRAME
    above_earlier_range = last >= float(numpy.percentile(earlier, EARLIER_RANGE_PERCENTILE)) + ABOVE_EARLIER_RANGE_SEMITONES
    return climbs_at_the_end and above_earlier_range


def end_slope(semitones: numpy.ndarray) -> float:
    end = semitones[-END_FRAMES:]
    return float(numpy.polyfit(numpy.arange(len(end)), end, 1)[0])


@dataclass(frozen=True)
class ThoughtPause:
    word_seconds: float = DEFAULT_WORD_WAIT_SECONDS
    rise_seconds: float = DEFAULT_RISE_WAIT_SECONDS
    words: bool = False

    def wait_for(self, text: str, audio: bytes) -> float:
        if self.word_seconds > 0 and (trails_off(text) or (self.words and stops_mid_way(text))):
            return self.word_seconds
        if self.rise_seconds > 0 and not asks_a_question(text) and pitch_rises(audio):
            return self.rise_seconds
        return 0.0


def seconds_setting(settings: Mapping[str, str], name: str, default: float) -> float:
    raw = settings.get(name)
    if raw is None:
        return default
    try:
        milliseconds = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number of milliseconds, not {raw!r}") from None
    if milliseconds < 0:
        raise ValueError(f"{name} cannot be negative, not {raw!r}")
    return milliseconds / 1000


def switched_on(settings: Mapping[str, str], name: str) -> bool:
    value = settings.get(name, "off").strip().lower()
    if value not in ("on", "off"):
        raise ValueError(f"{name} must be on or off, not {value!r}")
    return value == "on"


def thought_pause_from_settings(settings: Mapping[str, str]) -> ThoughtPause:
    return ThoughtPause(seconds_setting(settings, "VOICE_THOUGHT_WAIT_MS", DEFAULT_WORD_WAIT_SECONDS),
                        seconds_setting(settings, "VOICE_RISE_WAIT_MS", DEFAULT_RISE_WAIT_SECONDS),
                        switched_on(settings, "VOICE_TURN_WORDS"))
