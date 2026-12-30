import re
import unicodedata
from collections import Counter
from typing import NamedTuple

import phone_screen_words as words

SECRET = "This screen asks for a password, PIN, code, card or identity number, and the owner has to do that step."
SIGN_IN = "This screen asks whether it was the owner who signed in, and the owner has to do that step."
PAYMENT = "This screen is about paying, ordering or sending money, and the owner has to do that step."
UNREADABLE_LETTERS = "This screen has buttons or prices in letters I can't check, and the owner has to do that step."
AMOUNT_SHOWN = "This screen shows an amount of money, and the owner has to do every step on it."
BUTTON, TEXT_BOX, TEXT = "button", "text box", "text"
FEWEST_PAD_DIGITS = 3
ALL_DIGITS = 10
MOST_HEADING_WORDS = 6
FEWEST_BOXES_IN_A_ROW = 3
FEWEST_WORDS_IN_A_PHRASE = 12
MOST_PRICE_BUTTON_WORDS = 3
CODES = words.MONEY_CODES
LAST_SIGN = 0x1FFFF
LETTERS_THAT_STAY_WHOLE = str.maketrans({"ł": "l", "ø": "o", "ß": "ss", "đ": "d", "æ": "ae", "œ": "oe", "ı": "i"})
CURRENCY = rf"\d[ .,']?(?:{CODES})\b|\b(?:{CODES}) ?\d"
PRICE = re.compile(CURRENCY)
AMOUNT = re.compile(
    rf"{CURRENCY}|(?<![\d.,])\d{{1,3}}(?:[.,' ]?\d{{3}})*[.,]\d{{2}}"
    r"(?![\d.,]| ?(?:km|mi|kg|g|m|mm|cm|mb|gb|h|am|pm|%))")
SIGNS = "".join(char for char in map(chr, range(LAST_SIGN + 1)) if unicodedata.category(char) == "Sc")
DASHES = r"\-\u2013\u2014\u2212"
MONEY = re.compile(
    rf"(?:[{SIGNS}]|\b(?:{CODES})(?![a-z]))[\s.:(+{DASHES}]{{0,3}}\d|"
    rf"\d[\s.,:'){DASHES}]{{0,3}}(?:(?:k|m|mio|mrd|mln|bn|tys)\b[\s.]{{0,2}})?(?:[{SIGNS}]|(?:{CODES})\b)|"
    rf"\d[.,:][{DASHES}]{{1,2}}(?!\w)|\b\d{{1,2}} ?p\b|\bfr\.? ?\d+[.,]\d{{2}}\b|\d[.,]\d{{2}} ?fr\b")
NUMBERED_WORD = re.compile(r"(?:^|[\s,;])(\d{1,2})[.):]?\s?[^\W\d_]{1,12}(?=\s*$|[\s,;]+\d)", re.MULTILINE)
DIGITS = re.compile(r"\d")
POLISH_I_PAY = re.compile(r"\bpłac")
DIGIT_KEY = re.compile(r"(\d)(?:[ ,]*(?:abc|def|ghi|jkl|mno|pqrs|tuv|wxyz|\+))?")
EQUALS_KEY = re.compile(r"=|equals?|(?:ist )?gleich|egale?|igual|uguale|is gelijk aan|rowna sie|lika med|er lig med")
PINS_A_THING = re.compile(r"(?:un)?pin(?: (?:note|chat|message|conversation|post|tab|list|to \w+))?")
SPACES = re.compile(r"\s+")


def of_words(listed: str) -> re.Pattern:
    return re.compile(rf"\b(?:{listed})\b")


PAYING, CONFIRMING, SENDING = of_words(words.PAYING), of_words(words.CONFIRMING), of_words(words.SENDING)
TOTALS, MONEY_BOXES, CARDS = of_words(words.TOTALS), of_words(words.MONEY_BOXES), of_words(words.CARDS)
SECRETS, BOX_NAMES = of_words(words.SECRETS), of_words(words.BOX_NAMES)
PHRASES, ENTRY_WORDS = of_words(words.PHRASES), of_words(words.ENTRY_WORDS)
YES, MONEY_NAMES, IDENTITY_NUMBERS = of_words(words.YES), of_words(words.MONEY_NAMES), of_words(words.IDENTITY_NUMBERS)
SAYS_IT_IS_ME = re.compile(rf"(?:yes|ja|oui|si|sim|tak)\b.*\b(?:{words.IT_IS_ME})\b.*|(?:{words.IT_IS_ME})[.!]?")
CODE_IN_CAPITALS = re.compile(rf"\b(?:{words.CODES_IN_CAPITALS})[\s.:]{{0,3}}\d|\d[\s.,]{{0,3}}(?:{words.CODES_IN_CAPITALS})\b")


class Seen(NamedTuple):
    role: str
    label: str

    def is_heading(self) -> bool:
        return self.role == TEXT and len(self.label.split(" ")) <= MOST_HEADING_WORDS

    def is_unnamed_box(self) -> bool:
        return self.role == TEXT_BOX and not any(map(str.isalpha, self.label))

    def pins_a_thing(self) -> bool:
        return self.role == BUTTON and bool(PINS_A_THING.fullmatch(self.label))

    def digit(self) -> str:
        found = DIGIT_KEY.fullmatch(self.label)
        return found[1] if found else ""


def without_marks(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text) if unicodedata.category(char)[0] != "M" and unicodedata.category(char) != "Cf")


def plain(text: str) -> str:
    whole = without_marks(text)
    apart = "".join(f" {char}" if index and char.isupper() and whole[index - 1].islower() else char for index, char in enumerate(whole))
    counted = "".join(str(unicodedata.digit(char)) if char.isdecimal() else char for char in apart.lower())
    return SPACES.sub(" ", POLISH_I_PAY.sub("zaplac", counted).translate(LETTERS_THAT_STAY_WHOLE)).strip()


def has_boxes_for_a_code(seen: list[Seen]) -> bool:
    names = Counter(DIGITS.sub("", field.label) for field in seen if field.role == TEXT_BOX)
    speaks_of_one = any(ENTRY_WORDS.search(field.label) and not field.pins_a_thing() or IDENTITY_NUMBERS.search(field.label) for field in seen)
    return any(count >= FEWEST_BOXES_IN_A_ROW for count in names.values()) or speaks_of_one and any(field.is_unnamed_box() for field in seen)


def shows_a_phrase(seen: list[Seen]) -> bool:
    numbers = {int(number) for number in NUMBERED_WORD.findall("\n".join(field.label for field in seen))}
    return numbers.issuperset(range(1, FEWEST_WORDS_IN_A_PHRASE + 1))


def asks_for_a_secret(seen: list[Seen]) -> bool:
    has_a_box = any(field.role == TEXT_BOX for field in seen)
    if any(CARDS.search(field.label) or PHRASES.search(field.label) for field in seen) or has_boxes_for_a_code(seen) or shows_a_phrase(seen):
        return True
    if any(field.role == TEXT_BOX and any(asked.search(field.label) for asked in (SECRETS, BOX_NAMES, IDENTITY_NUMBERS)) for field in seen):
        return True
    digits = len({field.digit() for field in seen} - {""})
    if digits == ALL_DIGITS and not any(EQUALS_KEY.fullmatch(field.label) for field in seen):
        return True
    sayings = [field for field in seen if SECRETS.search(field.label) and not field.pins_a_thing()]
    return any(field.is_heading() for field in sayings) or bool(sayings) and (digits >= FEWEST_PAD_DIGITS or has_a_box)


def shows_an_amount(text: str, amount: re.Pattern = AMOUNT) -> bool:
    return bool(amount.search(text)) or any(unicodedata.category(char) == "Sc" for char in text)


def is_a_price_button(field: Seen) -> bool:
    return field.role == BUTTON and len(field.label.split(" ")) <= MOST_PRICE_BUTTON_WORDS and shows_an_amount(field.label, PRICE)


def is_about_money(seen: list[Seen]) -> bool:
    paying = [field for field in seen if PAYING.search(field.label)]
    confirms = any(field.role == BUTTON and CONFIRMING.search(field.label) for field in seen)
    if any(field.role == BUTTON for field in paying) or any(field.role == TEXT_BOX and MONEY_BOXES.search(field.label) for field in seen):
        return True
    if confirms and any(field.is_heading() for field in paying) or any(map(is_a_price_button, seen)):
        return True
    if not shows_an_amount(" ".join(field.label for field in seen)):
        return False
    sends_an_amount = any(field.role == BUTTON and SENDING.search(field.label) and shows_an_amount(field.label) for field in seen)
    return bool(paying) or confirms or sends_an_amount or any(TOTALS.search(field.label) for field in seen)


def has_other_letters(text: str) -> bool:
    def is_other(char: str) -> bool:
        return char.isalpha() and not unicodedata.name(char, "").startswith("LATIN")
    return any(any(map(is_other, word)) and not (len(word) == 1 and unicodedata.name(word, "").startswith("GREEK")) for word in text.split(" "))


def has_letters_i_cannot_check(seen: list[Seen]) -> bool:
    has_an_amount = shows_an_amount(" ".join(field.label for field in seen))
    return any(has_other_letters(field.label) for field in seen if field.role == BUTTON or has_an_amount)


def refusal(fields: list[tuple[str, str]]) -> str | None:
    seen = [Seen(role, plain(label)) for role, label in fields]
    if asks_for_a_secret(seen):
        return SECRET
    if any(field.role == BUTTON and SAYS_IT_IS_ME.fullmatch(field.label) for field in seen):
        return SIGN_IN
    if is_about_money(seen):
        return PAYMENT
    return UNREADABLE_LETTERS if has_letters_i_cannot_check(seen) else None


def asks_for_a_yes_to_money(fields: list[tuple[str, str]]) -> bool:
    has_a_yes = any(said.search(plain(label)) for role, label in fields if role == BUTTON for said in (YES, CONFIRMING, SENDING, PAYING))
    names_money = any(MONEY_NAMES.search(plain(label)) for _, label in fields)
    return has_a_yes and (names_money or bool(CODE_IN_CAPITALS.search(" ".join(without_marks(label) for _, label in fields))))


def refusal_to_press(fields: list[tuple[str, str]]) -> str | None:
    labels = [plain(label) for _, label in fields]
    return AMOUNT_SHOWN if MONEY.search(" ".join(labels)) or asks_for_a_yes_to_money(fields) else None
