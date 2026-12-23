import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from typing import NamedTuple

from own_writing import OwnWords

CHUNK_WORDS = 80
SHORTEST_LAST_CHUNK = 40
FEWEST_WORDS_TO_LEARN = 600
FEWEST_WORDS_TO_COMPARE = 40
MOST_CHARS_READ = 1_000_000
LONG_WORD_LETTERS = 7
WRAPPED_LINE_CHARS = 60
PER = 100
PRIOR_CHUNKS = 4
DRIFT = 0.5
MOST_STEPS = 4.0
OVERDISPERSION = 1.5
SMALL_COUNT = 0.7
FAR_OFF = 1.7
ENGLISH_SHARE = 0.2
SMALL_WORDS_SHARE = 0.5

SENTENCE_LENGTH, LENGTH_SPREAD, LONG_WORDS, CONTRACTIONS = "sentence_length", "length_spread", "long_words", "contractions"
EXCLAMATION_MARKS, QUESTION_MARKS, COMMAS, DASHES = "exclamation_marks", "question_marks", "commas", "dashes"
COLONS, TRAILING_DOTS, BRACKETS, EMOJI = "colons", "trailing_dots", "brackets", "emoji"
SMALL_STARTS, OPEN_ENDS = "small_starts", "open_ends"
USUAL_SPREAD = {SENTENCE_LENGTH: 0.25, LENGTH_SPREAD: 0.4, LONG_WORDS: 4.5, CONTRACTIONS: 0.25, EXCLAMATION_MARKS: 0.8,
                QUESTION_MARKS: 1.0, COMMAS: 1.8, DASHES: 0.7, COLONS: 0.7, TRAILING_DOTS: 0.6, BRACKETS: 0.7, EMOJI: 0.6,
                SMALL_STARTS: 0.15, OPEN_ENDS: 0.2}
HABITS = tuple(USUAL_SPREAD)
TYPING_HABITS = frozenset({SMALL_STARTS, OPEN_ENDS})
SMALL_WORDS = tuple("""a about after again all also always am an and any are as at be because been before but by can could did do
    down every few for from get go going good got had has have he her here him his how i if in into is it just like little lot
    many me might more much must my need no not now of on one only or other our out over quite rather really right she should so
    some still that the their them then there these they think this those though to too up upon us very want was we well were
    what when where which while who will with would you your""".split())
WATCHED_WORDS = tuple("""additionally albeit amongst certainly commence crucial delve endeavour ensure essential facilitate
    fantastic furthermore hence hopefully however indeed kindly landscape leverage moreover nevertheless perhaps pivotal
    regarding robust seamless showcase thrilled thus truly undoubtedly utilise utilize vital whilst""".split())
SOFT_APOSTROPHE = str.maketrans({"\u2019": "'", "\u2018": "'"})
WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")
BULLET = re.compile(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+")
SENTENCE_GAP = re.compile(r"(?<=[.!?\u2026])[\"')\]]*\s+")
SHORT_FORM_AT_THE_END = re.compile(r"\b(?:mr|mrs|ms|dr|st|prof|e\.g|i\.e|etc|approx|no|vs)\.$", re.IGNORECASE)
END_MARKS = ".!?\u2026:"
SMILEY = re.compile("[\u2600-\u27bf\U0001f300-\U0001faff]|(?<!\\w)[:;]-?[)(DPp](?!\\w)")
CONTRACTED = re.compile(r"\b(?:[a-z]+n't|(?:i|you|we|they|he|she|it|that|there|what|who|here|how|where|let)'(?:m|re|ve|ll|d|s)|"
                        r"(?:do|ca|wo|did|does|is|was|are|were|have|has|had|could|would|should)nt|im|ive|youre|theyre|thats|"
                        r"theres|shes|hes|youve|weve)\b", re.IGNORECASE)
SPELLED_OUT = re.compile(r"\b(?:(?:do|does|did|is|are|was|were|have|has|had|would|could|should|will|can) ?not|i am|"
                         r"(?:you|we|they) are|(?:he|she|it|that|there|what|who) is|(?:i|you|we|they|he|she|it) will|"
                         r"(?:i|you|we|they) have (?:been|got|[a-z]+ed)|let us)\b", re.IGNORECASE)
MARK_PATTERNS = {EXCLAMATION_MARKS: re.compile(r"!+"), QUESTION_MARKS: re.compile(r"\?+"), COMMAS: re.compile(r","),
                 DASHES: re.compile("\\s-{1,2}\\s|\\s?[\u2013\u2014]\\s?"), COLONS: re.compile(r";|:(?=\s|$)"),
                 TRAILING_DOTS: re.compile(r"\.{2,}|\u2026"), BRACKETS: re.compile(r"\((?!\s*\d+\))"), EMOJI: SMILEY}


@dataclass(frozen=True)
class Sentence:
    text: str
    words: int
    ends_a_line: bool


class Reading(NamedTuple):
    words: int
    habits: dict[str, float]
    units: dict[str, float]
    small_words: Counter
    watched: Counter
    openings: tuple[str, ...]
    closings: tuple[str, ...]
    vocabulary: frozenset


def plain(text: str) -> str:
    return text.translate(SOFT_APOSTROPHE)


def ends_with_a_mark(text: str) -> bool:
    last = next((letter for letter in reversed(text) if letter in END_MARKS or letter.isalnum()), "")
    return last != "" and last in END_MARKS


def paragraphs(body: str) -> list[str]:
    found, wraps = [], False
    for line in body.splitlines():
        if wraps and line.strip() and not BULLET.match(line):
            found[-1].append(line.strip())
        elif line.strip():
            found.append([BULLET.sub("", line).strip()])
        wraps = len(line) >= WRAPPED_LINE_CHARS and not ends_with_a_mark(line)
    return [" ".join(lines) for lines in found]


def sentences_in(body: str) -> list[Sentence]:
    found = []
    for paragraph in paragraphs(plain(body)):
        pieces, waiting = [], []
        for piece in SENTENCE_GAP.split(paragraph):
            waiting.append(piece)
            if not SHORT_FORM_AT_THE_END.search(piece):
                pieces.append(" ".join(waiting).strip())
                waiting = []
        pieces += [" ".join(waiting).strip()] if waiting else []
        found += [Sentence(piece, count, piece is pieces[-1]) for piece in pieces if (count := len(WORD.findall(piece)))]
    return found


def chunks_of(sentences: list[Sentence]) -> list[list[Sentence]]:
    chunks, waiting, size = [], [], 0
    for sentence in sentences:
        waiting.append(sentence)
        size += sentence.words
        if size >= CHUNK_WORDS:
            chunks.append(waiting)
            waiting, size = [], 0
    if waiting and chunks and size < SHORTEST_LAST_CHUNK:
        chunks[-1] += waiting
    elif waiting:
        chunks.append(waiting)
    return chunks


def share_shortened(text: str) -> float | None:
    short, spelled = len(CONTRACTED.findall(text)), len(SPELLED_OUT.findall(text))
    return short / (short + spelled) if short + spelled else None


def starts_small(sentence: Sentence) -> bool:
    return next((letter.islower() for letter in sentence.text if letter.isalpha()), False)


def habits_of(chunk: list[Sentence]) -> dict[str, float]:
    text, lengths = "\n".join(sentence.text for sentence in chunk), [sentence.words for sentence in chunk]
    words, total = WORD.findall(text), sum(lengths)
    line_ends = [sentence for sentence in chunk if sentence.ends_a_line]
    found = {SENTENCE_LENGTH: math.log(total / len(chunk)), LONG_WORDS: PER * sum(len(word) >= LONG_WORD_LETTERS for word in words) / total,
             CONTRACTIONS: share_shortened(text), SMALL_STARTS: sum(map(starts_small, chunk)) / len(chunk),
             LENGTH_SPREAD: math.log1p(statistics.pstdev(lengths)) if len(lengths) > 1 else None,
             OPEN_ENDS: sum(not ends_with_a_mark(sentence.text) for sentence in line_ends) / len(line_ends) if line_ends else None}
    found |= {habit: PER * len(pattern.findall(text)) / total for habit, pattern in MARK_PATTERNS.items()}
    return {habit: value for habit, value in found.items() if value is not None}


def summed(chunks: list[list[Sentence]]) -> dict[str, list[float]]:
    totals: dict[str, list[float]] = {}
    for chunk in chunks:
        for habit, value in habits_of(chunk).items():
            count, total, squares = totals.get(habit, (0, 0.0, 0.0))
            totals[habit] = [count + 1, total + value, squares + value * value]
    return totals


def counted(words: list[str], wanted: tuple[str, ...]) -> Counter:
    counts = Counter(words)
    return Counter({word: counts[word] for word in wanted if counts[word]})


def all_sentences(given: OwnWords) -> list[Sentence]:
    return [sentence for letter in given.letters for sentence in sentences_in(letter.body)]


def lowered_words(sentences: list[Sentence]) -> list[str]:
    return [word.lower() for sentence in sentences for word in WORD.findall(sentence.text)]


def is_english_reading(reading: Reading) -> bool:
    return reading.words > 0 and sum(reading.small_words.values()) >= ENGLISH_SHARE * reading.words


def read(given: OwnWords) -> Reading:
    sentences = all_sentences(given)
    words = lowered_words(sentences)
    chunks = chunks_of(sentences)
    size = sum(sentence.words for sentence in sentences) / CHUNK_WORDS
    totals = summed(chunks)
    return Reading(len(words), {habit: total / count for habit, (count, total, _) in totals.items()},
                   {habit: size * count / len(chunks) for habit, (count, _, _) in totals.items()}, counted(words, SMALL_WORDS),
                   counted(words, WATCHED_WORDS), tuple(letter.greeting for letter in given.letters if letter.greeting),
                   tuple(letter.sign_off for letter in given.letters if letter.sign_off), frozenset(words))


def new_profile() -> dict:
    return {"words": 0, "habits": {}, "small_words": {}, "watched": {}, "openings": {}, "closings": {}, "never": [], "set": {}}


def added(profile: dict | None, given: OwnWords) -> dict:
    earlier = profile or new_profile()
    sentences = all_sentences(given)
    words = lowered_words(sentences)
    habits = {habit: list(values) for habit, values in earlier["habits"].items()}
    for habit, values in summed(chunks_of(sentences)).items():
        habits[habit] = [old + new for old, new in zip(habits.get(habit, (0, 0.0, 0.0)), values)]
    more = {"small_words": counted(words, SMALL_WORDS), "watched": counted(words, WATCHED_WORDS),
            "openings": Counter(letter.greeting for letter in given.letters if letter.greeting),
            "closings": Counter(letter.sign_off for letter in given.letters if letter.sign_off)}
    return {**earlier, "words": earlier["words"] + len(words), "habits": habits,
            **{name: dict(Counter(earlier[name]) + counts) for name, counts in more.items()}}


def usual(profile: dict, habit: str) -> float | None:
    if habit in profile["set"]:
        return profile["set"][habit]
    count, total, _ = profile["habits"].get(habit, (0, 0.0, 0.0))
    return total / count if count else None


def spread(profile: dict, habit: str) -> float:
    count, total, squares = profile["habits"].get(habit, (0, 0.0, 0.0))
    around = max(0.0, squares - total * total / count) if count else 0.0
    return (PRIOR_CHUNKS * USUAL_SPREAD[habit] ** 2 + around) / (PRIOR_CHUNKS + max(0, count - 1))


def steps_away(profile: dict, reading: Reading, habit: str) -> float | None:
    own, here = usual(profile, habit), reading.habits.get(habit)
    if own is None or here is None:
        return None
    seen = max(1, profile["habits"].get(habit, (1,))[0])
    variance = spread(profile, habit) * (1 / max(reading.units[habit], 0.1) + 1 / seen) + (DRIFT * USUAL_SPREAD[habit]) ** 2
    return (here - own) / math.sqrt(variance)


def small_word_steps(profile: dict, reading: Reading) -> float:
    steps = []
    for word in SMALL_WORDS:
        share = (profile["small_words"].get(word, 0) + 0.5) / (profile["words"] + 0.5 * len(SMALL_WORDS))
        expected = share * reading.words
        steps.append(abs(reading.small_words[word] - expected) / math.sqrt(OVERDISPERSION * expected + SMALL_COUNT))
    return statistics.fmean(steps)


def distance(profile: dict, reading: Reading, left_out: frozenset = frozenset()) -> float:
    steps = [min(abs(found), MOST_STEPS) for habit in HABITS
             if habit not in left_out and (found := steps_away(profile, reading, habit)) is not None]
    habits = math.sqrt(statistics.fmean(step * step for step in steps)) if steps else 0.0
    return habits + SMALL_WORDS_SHARE * small_word_steps(profile, reading)
