import html
import urllib.parse
import re
import unicodedata
from collections.abc import Iterable

SHARED_RUN_WORDS = 3
MOST_LAYERS_OF_ESCAPES = 5
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf"})
KEPT_HIDDEN = frozenset("\n\t\r\u00ad")
ESCAPED = re.compile(r"\\(?:u(?P<four>[0-9a-fA-F]{4})|U(?P<eight>[0-9a-fA-F]{8})|x(?P<two>[0-9a-fA-F]{2})|(?P<gap>[bfnrt])|(?P<mark>[\"'\\/]))")
LAST_CHARACTER = 0x10ffff
SURROGATE = re.compile("[\ud800-\udfff]")
APOSTROPHES = frozenset("'`\u00b4\u2018\u2019\u201b\u02b9\u02bb\u02bc\u02bd\u2032\uff07")
BLANK_LETTERS = frozenset("\u115f\u1160\u3164\uffa0")
UNSEEN_CATEGORIES = frozenset({"Cf", "Cc", "Mn", "Mc", "Me"})
LATIN_SHAPE = re.compile(r"(?:LATIN|NEGATIVE|REGIONAL) .*LETTER (?:SMALL CAPITAL |DOTLESS |SCRIPT )?(?P<letter>[A-Z])(?: WITH .+)?")
SHAPES = {"a": "аαɑᎪ", "b": "вьβᏴ", "c": "сϲᏟ", "d": "ԁᎠ", "e": "еεєҽᎬ", "g": "Ꮐ", "j": "јϳᎫ", "k": "кκᏦ", "l": "1iіιӏᏞ", "m": "мμᎷ",
          "n": "hvнһηνпѵոհᎻᏙ", "o": "0оοσօ", "p": "рρᏢ", "q": "ԛ", "r": "г", "s": "ѕᏚ", "t": "тτᎢ", "u": "yуүυиս",
          "w": "ԝωшѡᎳ", "x": "хχ", "z": "ζᏃ"}
SAME_SHAPE = {look_alike: letter for letter, look_alikes in SHAPES.items() for look_alike in look_alikes}
WRITTEN_WITHOUT_SPACES = "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3005-\u3007\u3040-\u30ff\u3400-\u9fff\U00020000-\U0003ffff"
PLAIN_WORD = re.compile(rf"[{WRITTEN_WITHOUT_SPACES}]|[^\W_{WRITTEN_WITHOUT_SPACES}]+")
QUOTE_MARK = re.compile("[\"\u201c-\u201f\u00ab\u00bb\u2039\u203a\u201a\u300c-\u300f\u301d-\u301f\uff02\uff62\uff63]"
                        "|(?<!\\w)'[^'\n]+(?:(?<=\\w)'(?=\\w)[^'\n]+)*'(?!\\w)"
                        "|\u2018[^\u2018\u2019\n]+(?:(?<=\\w)\u2019(?=\\w)[^\u2018\u2019\n]+)*\u2019(?!\\w)")
QUOTED_LINE = re.compile(r"^[^\w\n]{0,8}[>\uff1e]", re.MULTILINE)
ANSWER_BEFORE_A_COLON = re.compile(r"\b(?:ask(?:s|ed)|repl(?:ies|ied)|answer(?:s|ed)|add(?:s|ed)|told\s+\w+)\s*[:\uff1a]", re.IGNORECASE)


def character(found: re.Match) -> str:
    if found["gap"]:
        return "\n" if found["gap"] in "nr" else " "
    if found["mark"]:
        return found["mark"]
    code = int(found["four"] or found["eight"] or found["two"], 16)
    return chr(code) if code <= LAST_CHARACTER else " "


def with_hidden_characters_as_spaces(text: str) -> str:
    return "".join(" " if unicodedata.category(letter) in HIDDEN_CATEGORIES and letter not in KEPT_HIDDEN else letter for letter in text)


def without_a_layer(text: str, with_hidden_ones_shown=with_hidden_characters_as_spaces) -> str:
    unescaped = ESCAPED.sub(character, text) if "\\" in text else text
    unescaped = with_hidden_ones_shown(urllib.parse.unquote(unescaped)) if "%" in unescaped else unescaped
    if SURROGATE.search(unescaped):
        unescaped = unescaped.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return html.unescape(unescaped)


def readable(text: str) -> str:
    for _ in range(MOST_LAYERS_OF_ESCAPES):
        unescaped = without_a_layer(text)
        if unescaped == text:
            break
        text = unescaped
    return text


def shape_of(letter: str) -> str:
    if letter in SAME_SHAPE or letter.isascii():
        return SAME_SHAPE.get(letter, letter)
    latin = LATIN_SHAPE.fullmatch(unicodedata.name(letter, ""))
    if latin is None:
        return letter
    plain = latin["letter"].lower()
    return SAME_SHAPE.get(plain, plain)


def plain_letters(char: str) -> str:
    if char.isspace():
        return " "
    if char in APOSTROPHES or char in BLANK_LETTERS or unicodedata.category(char) in UNSEEN_CATEGORIES:
        return ""
    folded = char.casefold()
    if folded in SAME_SHAPE:
        return SAME_SHAPE[folded]
    letters = unicodedata.normalize("NFKD", folded).casefold()
    return "".join(shape_of(letter) for letter in letters if unicodedata.category(letter) not in UNSEEN_CATEGORIES)


def plain_words(text: str) -> list[str]:
    text = readable(text)
    return PLAIN_WORD.findall(text.translate({ord(char): plain_letters(char) for char in set(text)}))


REPORTING_WORDS = frozenset(plain_words("says said writes wrote"))


def runs_of(words: list[str], length: int) -> set[tuple]:
    return set(zip(*(words[start:] for start in range(length))))


def runs_shown_in(texts: Iterable[str]) -> set[tuple]:
    return set().union(*(runs_of(plain_words(text), SHARED_RUN_WORDS) for text in texts))


def shares_a_run(text: str, shown: set[tuple]) -> bool:
    return not shown.isdisjoint(runs_of(plain_words(text), SHARED_RUN_WORDS))


def reports_speech(text: str) -> bool:
    given = readable(text)
    has_a_mark = any(mark.search(given) for mark in (QUOTE_MARK, QUOTED_LINE, ANSWER_BEFORE_A_COLON))
    return has_a_mark or not REPORTING_WORDS.isdisjoint(plain_words(given))
