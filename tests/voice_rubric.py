import functools
import io
import math
import random
import re
import sys
import wave
from array import array
from dataclasses import dataclass
from itertools import accumulate
from operator import mul
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "brain"), str(REPO / "voice" / "assistant")]

from prosody import is_abbreviation_end  # noqa: E402
from spoken_words import UP_TO_NINETEEN, in_words  # noqa: E402

FRAMES_A_SECOND = 100
FRAME_MS = 1000 // FRAMES_A_SECOND
FULL_SCALE = 32768
NO_SOUND_DB = -100.0
QUIETEST_SPEECH_DB = -60.0
SPEECH_DEPTH_DB = 32.0
CUT_OFF_DEPTH_DB = 12.0
LOUD_SHARE = 0.95
SHORTEST_GAP_MS = 60
CLIPPED_AT = 32766
CLIPPED_RUN = 3
FEWEST_WORDS_FOR_PACE = 5
MARK_DRIFT_SHARE = 0.12
MARK_DRIFT_FRAMES = 35

PITCH_RATE = 7000
LOWEST_PITCH, HIGHEST_PITCH = 60, 400
PITCH_WINDOW_SECONDS = 0.03
PITCH_STEP_SECONDS = 0.05
VOICED_LIKENESS = 0.6
NEARLY_BEST = 0.9
FEWEST_PITCHES = 10
SEMITONES = 12

WHOLE = "all"
FALSE_ALARMS = 0.05
SWAPS = 499
SWAP_SEED = 29
ROUNDING = 1e-9

TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
LARGEST_NUMBER_IN_WORDS = 999_999
NUMBER_WORDS = {*UP_TO_NINETEEN, *TENS[2:]}
THOUSANDS_COMMA = re.compile(r"(?<=\d),(?=\d{3})")
YEAR = re.compile(r"\b(19|20)([1-9]\d)\b(?![.:]\d)")
NUMBER = re.compile(r"(?P<whole>\d+)(?:\.(?P<part>\d+)|(?P<ordinal>st|nd|rd|th)\b)?")
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
AMERICAN_METRES = re.compile(r"meter(?=s?\b)")
MARK = re.compile(r"[.,;:!?](?=\s+\S)")
FULL_STOPS = ".!?"


class NoSpeech(ValueError):
    pass


@dataclass(frozen=True)
class Part:
    name: str
    weight: int
    unit: str
    worse: str


PARTS = (
    Part("words", 30, "% of words", "Fewer words are understood back by the speech recogniser"),
    Part("pace", 10, " words a minute", "The pace moved further from the comfortable 130 to 190 words a minute"),
    Part("pauses", 15, "% of commas and full stops", "Fewer commas and full stops get a pause of a fitting length"),
    Part("clipping", 10, "% of the sound", "More of the sound is clipped"),
    Part("silence", 10, " s of silence", "The silence at the start and end is too long, or the speech is cut off there"),
    Part("loudness", 10, " dB", "The loudness moved further from the wanted -26 to -14 dB"),
    Part("pitch", 5, " semitones", "The voice moved further from a lively 4 to 14 semitones of pitch"),
    Part("first sound", 10, " s", "The first sound comes later"),
)


@dataclass(frozen=True)
class Sound:
    samples: array
    rate: int

    @functools.cached_property
    def levels(self) -> list[float]:
        size = self.rate // FRAMES_A_SECOND
        return [level(self.samples[start:start + size]) for start in range(0, len(self.samples) - size + 1, size)]

    @functools.cached_property
    def loud_level(self) -> float:
        ordered = sorted(self.levels)
        loud = ordered[int(LOUD_SHARE * (len(ordered) - 1))] if ordered else NO_SOUND_DB
        if loud < QUIETEST_SPEECH_DB:
            raise NoSpeech("nothing can be heard")
        return loud

    @functools.cached_property
    def sounding(self) -> list[bool]:
        threshold = max(self.loud_level - SPEECH_DEPTH_DB, QUIETEST_SPEECH_DB)
        return [found >= threshold for found in self.levels]

    @functools.cached_property
    def speech_start(self) -> int:
        return self.sounding.index(True)

    @functools.cached_property
    def speech_end(self) -> int:
        return len(self.sounding) - self.sounding[::-1].index(True)


def level(samples) -> float:
    power = sum(map(mul, samples, samples)) / len(samples) / FULL_SCALE ** 2
    return max(NO_SOUND_DB, 10 * math.log10(power)) if power else NO_SOUND_DB


def read_sound(wav: bytes) -> Sound:
    try:
        with wave.open(io.BytesIO(wav)) as reader:
            if (reader.getnchannels(), reader.getsampwidth()) != (1, 2):
                raise ValueError("the voice must make 16-bit mono sound")
            return Sound(array("h", reader.readframes(reader.getnframes())), reader.getframerate())
    except (wave.Error, EOFError) as error:
        raise ValueError(f"the voice did not make a readable WAV file ({error})") from None


def cardinal(number: int) -> str:
    if number > LARGEST_NUMBER_IN_WORDS:
        return " ".join(UP_TO_NINETEEN[int(digit)] for digit in str(number))
    for size, name in ((1000, "thousand"), (100, "hundred")):
        if number >= size:
            count, rest = divmod(number, size)
            return f"{cardinal(count)} {name}{' ' + cardinal(rest) if rest else ''}"
    if number < len(UP_TO_NINETEEN):
        return UP_TO_NINETEEN[number]
    tens, ones = divmod(number, 10)
    return f"{TENS[tens]} {UP_TO_NINETEEN[ones]}" if ones else TENS[tens]


def ordinal(number: int) -> str:
    *before, last = cardinal(number).split()
    ending = ORDINALS.get(last) or (f"{last[:-1]}ieth" if last.endswith("y") else f"{last}th")
    return " ".join((*before, ending))


def said_number(found: re.Match) -> str:
    whole = int(found["whole"])
    if found["ordinal"]:
        return f" {ordinal(whole)} "
    part = f" point {' '.join(UP_TO_NINETEEN[int(digit)] for digit in found['part'])}" if found["part"] else ""
    return f" {cardinal(whole)}{part} "


def is_filler_and(words: list[str], place: int) -> bool:
    return (words[place] == "and" and 0 < place < len(words) - 1
            and words[place - 1] in ("hundred", "thousand") and words[place + 1] in NUMBER_WORDS)


def words_of(text: str) -> list[str]:
    plain = THOUSANDS_COMMA.sub("", in_words(text)).lower().replace("\u2019", "'")
    plain = NUMBER.sub(said_number, YEAR.sub(r"\1 \2", plain))
    words = WORD.findall(AMERICAN_METRES.sub("metre", plain))
    return [word for place, word in enumerate(words) if not is_filler_and(words, place)]


def word_errors(expected: list[str], heard: list[str]) -> int:
    row = list(range(len(heard) + 1))
    for count, word in enumerate(expected, start=1):
        before, row = row, [count]
        for place, other in enumerate(heard, start=1):
            row.append(min(before[place] + 1, row[-1] + 1, before[place - 1] + (word != other)))
    return row[-1]


def understood_share(said: str, heard: str) -> float:
    expected = words_of(said)
    return max(0.0, 1 - word_errors(expected, words_of(heard)) / len(expected))


def ramp(value: float, none: float, full: float) -> float:
    return min(1.0, max(0.0, (value - none) / (full - none)))


def within(value: float, none_below: float, full_from: float, full_to: float, none_above: float) -> float:
    return min(ramp(value, none_below, full_from), ramp(value, none_above, full_to))


def pause_credit(mark: str, milliseconds: int) -> float:
    if mark in FULL_STOPS:
        return within(milliseconds, 100, 250, 1000, 2000)
    return within(milliseconds, 50, 120, 700, 1500)


def marks_in(said: str) -> list[tuple[str, float]]:
    everything = len("".join(words_of(said)))
    return [(found[0], len("".join(words_of(said[:found.start()]))) / everything) for found in MARK.finditer(said)
            if found[0] != "." or not is_abbreviation_end(said[:found.end()])]


def gaps_in(sound: Sound) -> list[tuple[int, int]]:
    gaps, spoken, quiet = [], 0, 0
    for is_sounding in sound.sounding[sound.speech_start:sound.speech_end]:
        if not is_sounding:
            quiet += 1
            continue
        if quiet * FRAME_MS >= SHORTEST_GAP_MS:
            gaps.append((spoken, quiet * FRAME_MS))
        else:
            spoken += quiet
        spoken, quiet = spoken + 1, 0
    return gaps


def pauses_share(sound: Sound, said: str) -> float | None:
    marks, gaps = marks_in(said), gaps_in(sound)
    if not marks:
        return None
    spoken = sound.speech_end - sound.speech_start - sum(milliseconds for _, milliseconds in gaps) // FRAME_MS
    drift = max(MARK_DRIFT_FRAMES, MARK_DRIFT_SHARE * spoken)

    @functools.lru_cache(maxsize=None)
    def best_from(mark: int, gap: int) -> float:
        if mark == len(marks) or gap == len(gaps):
            return 0.0
        (sign, share), (place, milliseconds) = marks[mark], gaps[gap]
        matched = pause_credit(sign, milliseconds) + best_from(mark + 1, gap + 1) if abs(place - share * spoken) <= drift else 0.0
        return max(matched, best_from(mark + 1, gap), best_from(mark, gap + 1))

    return best_from(0, 0) / len(marks)


def clipped_percent(sound: Sound) -> float:
    clipped = run = 0
    for sample in (*sound.samples, 0):
        if abs(sample) >= CLIPPED_AT:
            run += 1
            continue
        clipped += run if run >= CLIPPED_RUN else 0
        run = 0
    return 100 * clipped / len(sound.samples)


def is_cut_off(sound: Sound) -> bool:
    return max(sound.levels[0], sound.levels[-1]) >= sound.loud_level - CUT_OFF_DEPTH_DB


def loudness(sound: Sound) -> float:
    powers = [10 ** (found / 10) for found, is_sounding in zip(sound.levels, sound.sounding) if is_sounding]
    return 10 * math.log10(sum(powers) / len(powers))


def pitch_at(samples: list[int], rate: float) -> float | None:
    size, shortest, longest = int(PITCH_WINDOW_SECONDS * rate), int(rate / HIGHEST_PITCH), int(rate / LOWEST_PITCH)
    window = samples[:size]
    energy = list(accumulate(map(mul, samples, samples), initial=0))
    likeness = []
    for lag in range(shortest, longest + 1):
        both = energy[size] * (energy[lag + size] - energy[lag])
        likeness.append(sum(map(mul, window, samples[lag:lag + size])) / math.sqrt(both) if both else 0.0)
    best = max(likeness)
    if best < VOICED_LIKENESS:
        return None
    place = next(place for place, found in enumerate(likeness) if found >= NEARLY_BEST * best)
    while place + 1 < len(likeness) and likeness[place + 1] > likeness[place]:
        place += 1
    return rate / (shortest + place)


def pitch_range(sound: Sound) -> float | None:
    step = max(1, sound.rate // PITCH_RATE)
    rate = sound.rate / step
    samples = [sum(sound.samples[start:start + step]) // step for start in range(0, len(sound.samples) - step + 1, step)]
    needed = int(PITCH_WINDOW_SECONDS * rate) + int(rate / LOWEST_PITCH)
    pitches = []
    for start in range(0, len(samples) - needed, int(PITCH_STEP_SECONDS * rate)):
        frame = int(start / rate * FRAMES_A_SECOND)
        if sound.sounding[frame] and (pitch := pitch_at(samples[start:start + needed], rate)):
            pitches.append(pitch)
    if len(pitches) < FEWEST_PITCHES:
        return None
    pitches.sort()
    return SEMITONES * math.log2(pitches[int(0.9 * (len(pitches) - 1))] / pitches[int(0.1 * (len(pitches) - 1))])


def rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def part_of(value: float | None, score: float) -> dict:
    return {"value": rounded(value), "score": None if value is None else round(100 * score, 1)}


def score_sound(sound: Sound, said: str, heard: str | None, making_seconds: float) -> dict:
    before, after = sound.speech_start / FRAMES_A_SECOND, (len(sound.levels) - sound.speech_end) / FRAMES_A_SECOND
    count = len(words_of(said))
    pace = 60 * FRAMES_A_SECOND * count / (sound.speech_end - sound.speech_start) if count >= FEWEST_WORDS_FOR_PACE else None
    understood = None if heard is None else understood_share(said, heard)
    pauses, clipped, loud = pauses_share(sound, said), clipped_percent(sound), loudness(sound)
    pitch, first = pitch_range(sound), making_seconds + before
    edges = 0.0 if is_cut_off(sound) else min(ramp(before, 1.0, 0.25), ramp(after, 2.0, 0.6))
    return {
        "words": part_of(None if understood is None else 100 * understood, understood or 0.0),
        "pace": part_of(pace, within(pace or 0.0, 90, 130, 190, 250)),
        "pauses": part_of(None if pauses is None else 100 * pauses, pauses or 0.0),
        "clipping": part_of(clipped, ramp(clipped, 0.1, 0.0)),
        "silence": part_of(before + after, edges),
        "loudness": part_of(loud, within(loud, -40, -26, -14, -6)),
        "pitch": part_of(pitch, within(pitch or 0.0, 1, 4, 14, 24)),
        "first sound": part_of(first, ramp(first, 2.0, 0.5)),
    }


def failed_parts(is_heard: bool) -> dict:
    return {part.name: {"value": None, "score": 0.0 if is_heard or part.name != "words" else None} for part in PARTS}


def average(numbers) -> float | None:
    kept = [number for number in numbers if number is not None]
    return sum(kept) / len(kept) if kept else None


def part_scores(sentences: list[dict]) -> dict[str, float | None]:
    return {part.name: average(sentence["parts"][part.name]["score"] for sentence in sentences) for part in PARTS}


def total(scores: dict[str, float | None]) -> float | None:
    measured = [part for part in PARTS if scores[part.name] is not None]
    weights = sum(part.weight for part in measured)
    return sum(part.weight * scores[part.name] for part in measured) / weights if weights else None


def sentence_changes(before: list[dict], after: list[dict]) -> dict[str, list[float]]:
    changes, whole = {}, [0.0] * len(before)
    for part in PARTS:
        pairs = [(old["parts"][part.name]["score"], new["parts"][part.name]["score"]) for old, new in zip(before, after)]
        count = sum(None not in pair for pair in pairs)
        changes[part.name] = [0.0 if None in pair else pair[1] - pair[0] for pair in pairs]
        whole = [found + part.weight * change / max(1, count) for found, change in zip(whole, changes[part.name])]
    return {**changes, WHOLE: whole}


@functools.lru_cache(maxsize=None)
def chance_swaps(count: int) -> list[list[int]]:
    chance = random.Random(SWAP_SEED)
    return [chance.choices((-1, 1), k=count) for _ in range(SWAPS)]


def clear_changes(before: list[dict], after: list[dict]) -> set[str]:
    steady = {name: [change / math.hypot(*changes) for change in changes]
              for name, changes in sentence_changes(before, after).items() if any(changes)}
    if not steady:
        return set()
    by_chance = [max(abs(sum(map(mul, changes, swaps))) for changes in steady.values()) for swaps in chance_swaps(len(before))]
    return {name for name, changes in steady.items()
            if 1 + sum(found >= abs(sum(changes)) - ROUNDING for found in by_chance) <= FALSE_ALARMS * (1 + SWAPS)}
