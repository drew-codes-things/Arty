import re
import unicodedata

ONE_NUMBER = r"\d+(?:[.,'’ ]\d{3}(?!\d))*(?:[.,]\d{1,2}(?!\d))?"
SCALE = r"(?:\s?(?:k|thousand|million|m)(?![a-z]))"
WRITTEN_NUMBER = rf"{ONE_NUMBER}{SCALE}?"
NUMBER = re.compile(rf"(?<!\w)(?:[a-z]{{3}}(?=\d))?(?P<digits>{ONE_NUMBER})(?P<scale>{SCALE})?", re.IGNORECASE)
SCALES = {"k": 3, "thousand": 3, "million": 6, "m": 6}
CENTS = re.compile(r"[.,](\d{1,2})$")
MONEY = r"(?:[€£$¥₹]|(?<![a-z])(?:euros?|eur|pounds?|gbp|quid|dollars?|usd|bucks|francs?|chf|yen|crowns?|kr)(?![a-z]))"
MONEY_BESIDE = re.compile(rf"{MONEY}\s?(?P<after>{WRITTEN_NUMBER})|(?<!\w)(?P<before>{WRITTEN_NUMBER})\s?{MONEY}", re.IGNORECASE)
AFTER_PAYING = re.compile(r"\b(?:pay|transfer|donate|wire|give|send|amount|sum|total|price|for)\b(?:\s(?:is|of|the|about|exactly|only|just|them|him|her))*[\s:]+"
                          rf"(?P<amount>{WRITTEN_NUMBER})(?!\w)", re.IGNORECASE)


def value_of(digits: str, scale: str = "") -> str:
    cents = CENTS.search(digits)
    whole = re.sub(r"\D", "", digits[:cents.start()] if cents else digits)
    rest = cents.group(1) if cents else ""
    places = SCALES.get(scale.strip().lower(), 0)
    whole, rest = (whole + rest[:places].ljust(places, "0")).lstrip("0"), rest[places:].rstrip("0")
    return f"{whole or '0'}.{rest}" if rest else whole or "0"


def numbers_in(text) -> dict[str, str]:
    plain = unicodedata.normalize("NFKC", str(text))
    return {value_of(found["digits"], found["scale"] or ""): found.group(0).strip() for found in reversed(list(NUMBER.finditer(plain)))}


def amounts_in(text: str) -> frozenset:
    plain = unicodedata.normalize("NFKC", text)
    beside_money = [found["after"] or found["before"] for found in MONEY_BESIDE.finditer(plain)]
    said = beside_money or [found["amount"] for found in AFTER_PAYING.finditer(plain)]
    return frozenset(value for amount in said for value in numbers_in(amount))
