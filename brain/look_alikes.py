import re
import unicodedata
from typing import NamedTuple

from content_screen import LOOK_ALIKES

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
MORE_LOOK_ALIKES = {
    "\u0131": "i", "\u0251": "a", "\u0261": "g", "\u028b": "u", "\u0433": "r", "\u0442": "t", "\u043c": "m", "\u043a": "k",
    "\u043d": "h", "\u0475": "v", "\u04cf": "l", "\u051d": "w", "\u057d": "u", "\u0585": "o", "\u0578": "n", "\u0570": "h",
    "\u0581": "g",
}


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


def skeleton(text: str) -> Skeleton:
    letters, positions = [], []
    for position, written in enumerate(text):
        for character in unicodedata.normalize("NFKD", written):
            if unicodedata.category(character) in HIDDEN_CATEGORIES and not character.isspace():
                continue
            letters.append(plain_character(character))
            positions.append(position)
    return Skeleton("".join(letters), positions)
