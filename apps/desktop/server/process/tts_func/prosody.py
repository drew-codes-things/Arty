import re
from dataclasses import dataclass

MAX_SPEED_CHANGE = 0.08
MAX_PITCH_SEMITONES = 0.8
LONG_SENTENCE_WORDS = 24
LIST_COMMAS = 2
QUESTION_PITCH = 0.6
EXCLAMATION_PITCH = 0.5
EXCLAMATION_SPEED = 1.05
LONG_SENTENCE_SPEED = 0.95
LIST_SPEED = 0.96
SOFT_NEWS_PITCH = -0.4
SOFT_NEWS_SPEED = 0.97
GLAD_NEWS_PITCH = 0.3

ABBREVIATIONS = frozenset({"e.g.", "i.e.", "mr.", "mrs.", "ms.", "dr.", "st.", "vs.", "etc.", "prof.", "no.", "approx."})
DOTTED_INITIALS = re.compile(r"^(?:[A-Za-z]\.){2,}$")
SENTENCE_GAP = re.compile(r"([.!?…]+[\"')\]]*)\s+")
HAS_WORD_CHARACTER = re.compile(r"\w")
CLOSING_MARKS = "\"')]"
SOFT_NEWS = re.compile(r"\b(sorry|unfortunately|sadly|afraid|apologi[sz]e)\b", re.IGNORECASE)
GLAD_NEWS = re.compile(r"\b(great|congratulations|congrats|wonderful|fantastic|brilliant|welcome)\b", re.IGNORECASE)
LIST_INTRO = re.compile(r"^\W*(?:(?:first|firstly)\s*[:,]|1[.:)]\s)", re.IGNORECASE)


@dataclass(frozen=True)
class Prosody:
    speed: float = 1.0
    pitch: float = 0.0


NEUTRAL = Prosody()


def is_abbreviation_end(text_before_gap: str) -> bool:
    last_word = text_before_gap.split()[-1] if text_before_gap.split() else ""
    return last_word.lower() in ABBREVIATIONS or bool(DOTTED_INITIALS.match(last_word))


def raw_pieces(text: str) -> list[str]:
    pieces, start = [], 0
    for gap in SENTENCE_GAP.finditer(text):
        before = text[start:gap.end(1)]
        if gap.group(1) == "." and is_abbreviation_end(before):
            continue
        pieces.append(before)
        start = gap.end()
    pieces.append(text[start:])
    return [piece for piece in pieces if piece.strip()]


def join_wordless_pieces(pieces: list[str]) -> list[str]:
    merged, carried = [], ""
    for piece in pieces:
        if not HAS_WORD_CHARACTER.search(piece):
            carried = f"{carried} {piece}".strip()
            continue
        merged.append(f"{carried} {piece}".strip())
        carried = ""
    if carried:
        if merged:
            merged[-1] = f"{merged[-1]} {carried}"
        else:
            merged.append(carried)
    return merged


def split_sentences(text: str) -> list[str]:
    return join_wordless_pieces(raw_pieces(text.strip()))


def ending_mark(sentence: str) -> str:
    stripped = sentence.rstrip().rstrip(CLOSING_MARKS)
    return stripped[-1:]


def is_list_like(sentence: str) -> bool:
    return sentence.count(",") >= LIST_COMMAS or bool(LIST_INTRO.search(sentence))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sentence_prosody(sentence: str) -> Prosody:
    speed, pitch = 1.0, 0.0
    mark = ending_mark(sentence)
    if mark == "?":
        pitch += QUESTION_PITCH
    if mark == "!":
        pitch += EXCLAMATION_PITCH
        speed *= EXCLAMATION_SPEED
    if len(sentence.split()) >= LONG_SENTENCE_WORDS:
        speed *= LONG_SENTENCE_SPEED
    elif is_list_like(sentence):
        speed *= LIST_SPEED
    if SOFT_NEWS.search(sentence):
        pitch += SOFT_NEWS_PITCH
        speed *= SOFT_NEWS_SPEED
    elif GLAD_NEWS.search(sentence) and mark != "?":
        pitch += GLAD_NEWS_PITCH
    return Prosody(
        speed=clamp(speed, 1.0 - MAX_SPEED_CHANGE, 1.0 + MAX_SPEED_CHANGE),
        pitch=clamp(pitch, -MAX_PITCH_SEMITONES, MAX_PITCH_SEMITONES),
    )
