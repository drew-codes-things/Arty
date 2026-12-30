import re
import unicodedata
from collections import Counter
from typing import NamedTuple

OPENER = "["
CLOSER = "]"
ROUND_BRACKETS = "()"
QUOTE_MARKS = frozenset("\u201a\u201e\u2e42\u301d\u301e\u301f")
ANGLE_BRACKETS = {"<": OPENER, ">": CLOSER, "\u2039": OPENER, "\u203a": CLOSER}
BRACKET_PIECE = re.compile(r"\b(LEFT|RIGHT) (?:SQUARE BRACKET|CURLY BRACKET|PARENTHESIS|CORNER)\b")
PIECE_SIDES = {"LEFT": OPENER, "RIGHT": CLOSER}
SYMBOL_CATEGORIES = frozenset({"Sm", "So"})
DRESSED_LATIN = re.compile(r"LATIN (?:(?:SMALL|CAPITAL) LETTER|LETTER SMALL CAPITAL) ([A-Z])(?: WITH .+)?")
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Mn", "Me"})
LOOK_ALIKES = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
    "ј": "j", "ѕ": "s", "ԁ": "d", "һ": "h", "А": "A", "В": "B", "Е": "E", "К": "K",
    "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T", "У": "Y", "Х": "X",
    "Ѕ": "S", "І": "I", "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v",
    "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z",
    "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T",
    "Υ": "Y", "Χ": "X",
}
MORE_LOOK_ALIKES = {
    "\u0131": "i", "\u0251": "a", "\u0261": "g", "\u028b": "u", "\u0433": "r", "\u0442": "t", "\u043c": "m", "\u043a": "k",
    "\u043d": "h", "\u0475": "v", "\u04cf": "l", "\u051d": "w", "\u057d": "u", "\u0585": "o", "\u0578": "n", "\u0570": "h",
    "\u0581": "g",
}
MIXED_WORD_LOOK_ALIKES = {
    "\u0432": "b", "\u043f": "n", "\u0438": "u", "\u044c": "b", "\u0448": "w", "\u03b2": "b", "\u03b3": "y",
    "\u03b7": "n", "\u03bc": "u", "\u03c3": "o", "\u03c9": "w",
}
EVERY_LOOK_ALIKE = {**MIXED_WORD_LOOK_ALIKES, **MORE_LOOK_ALIKES, **LOOK_ALIKES}
WORD = re.compile(r"[^\W_]+")
LATIN_LETTER = re.compile(r"[A-Za-z]")
FIRST_DRESSED_LETTER, LAST_DRESSED_LETTER = 0x80, 0xab6f


class Skeleton(NamedTuple):
    letters: str
    positions: list[int]


def plain_bracket(character: str) -> str:
    if character in ROUND_BRACKETS or character in QUOTE_MARKS:
        return character
    if character in ANGLE_BRACKETS:
        return ANGLE_BRACKETS[character]
    category = unicodedata.category(character)
    if category in SYMBOL_CATEGORIES:
        piece = BRACKET_PIECE.search(unicodedata.name(character, ""))
        return PIECE_SIDES[piece.group(1)] if piece else character
    return {"Ps": OPENER, "Pe": CLOSER}.get(category, character)


def undressed(character: str) -> str:
    dressed = DRESSED_LATIN.fullmatch(unicodedata.name(character, ""))
    return dressed.group(1) if dressed else character


def word_in_latin(word: str, is_a_latin_text: bool) -> str:
    if word.isascii():
        return word
    folded = "".join(EVERY_LOOK_ALIKE.get(character, character) for character in word)
    return folded if LATIN_LETTER.search(word) or is_a_latin_text and folded.isascii() else word


def in_latin_letters(text: str) -> str:
    if text.isascii():
        return text
    text = text.translate(DRESSED_LETTERS)
    counts = Counter(text)
    of_another_alphabet = sum(count for character, count in counts.items()
                              if character.isalpha() and not character.isascii() and character not in EVERY_LOOK_ALIKE)
    is_a_latin_text = sum(count for character, count in counts.items() if LATIN_LETTER.match(character)) > of_another_alphabet
    return WORD.sub(lambda found: word_in_latin(found.group(), is_a_latin_text), text)


def plain_letter(character: str) -> str:
    if character.isascii():
        return character.lower()
    known = LOOK_ALIKES.get(character) or MORE_LOOK_ALIKES.get(character) or MORE_LOOK_ALIKES.get(character.lower())
    return (known or undressed(character)).lower()


def plain_character(character: str) -> str:
    if (digit := unicodedata.decimal(character, None)) is not None:
        return str(digit)
    if character.isalpha():
        return plain_letter(character)
    return plain_bracket(character)


DRESSED_LETTERS = {ord(character): letter if character.isupper() else letter.lower()
                   for character in map(chr, range(FIRST_DRESSED_LETTER, LAST_DRESSED_LETTER + 1))
                   if (letter := undressed(character)) != character}


def skeleton(text: str) -> Skeleton:
    letters, positions = [], []
    for position, written in enumerate(text):
        for character in unicodedata.normalize("NFKD", written):
            if unicodedata.category(character) in HIDDEN_CATEGORIES and not character.isspace():
                continue
            letters.append(plain_character(character))
            positions.append(position)
    return Skeleton("".join(letters), positions)
