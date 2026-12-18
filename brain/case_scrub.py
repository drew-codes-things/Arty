import ipaddress
import re

import secret_scrub

NAME, EMAIL, PHONE, ADDRESS, KEY, IP, HOME, CARD = ("<name>", "<email>", "<phone>", "<address>", "<key>", "<ip>", "<home>",
                                                   "<card>")
FEWEST_PHONE_DIGITS, MOST_PHONE_DIGITS = 10, 15
FEWEST_CARD_DIGITS, MOST_CARD_DIGITS = 13, 19
VERSION_LOOKBACK_CHARS = 12
SECRET_FIELDS = frozenset({"pin", "pincode", "pin_code", "passcode", "cvv", "cvc", "security_code", "psk", "pre_shared_key"})
PERSON_FIELDS = frozenset({"to", "name", "contact", "recipient", "recipients", "person", "who", "cc", "bcc", "from", "sender"})
SHORTEST_KNOWN_NAME = 2

EMAIL_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
LONG_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b")
CARD_CANDIDATE = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
SHORT_SECRET = re.compile(r"(?i)\b((?:pin(?: ?code)?|passcode|password|passwd|pwd|pass ?phrase)(?:\s*[:=]\s*|\s+is\s+))"
                          r"([\"']?)([^\s\"',;]+)\2")
VERSION_BEFORE = re.compile(r"(?i)(?:\bversion|\bver\.?|\bv)\s*\Z")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
IPV6 = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])")
PHONE_CANDIDATE = re.compile(r"(?<![\w+./-])\+?\(?\d[\d ().-]{7,22}\d(?![\w./-])")
DATE_START = re.compile(r"\(?(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{2,4})(?!\d)")
NORTH_AMERICAN = re.compile(r"\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}")
PHONE_STARTS = ("+", "0", "(")
STREET_KINDS = ("Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Close|Way|Court|Ct|Place|Pl|Crescent|Terrace|Gardens|"
                "Grove|Boulevard|Blvd|Row|Hill|Square|Mews|Walk|Parade")
LOWER_STREET_KINDS = "street|road|avenue|lane|crescent|terrace|gardens|grove|boulevard|mews|st|rd|ave"
STREET = re.compile(rf"\b\d{{1,5}}[A-Za-z]?,?\s+(?:[A-Z][a-z']+\s+){{1,3}}(?:{STREET_KINDS})\b\.?")
LOWER_STREET = re.compile(rf"(?i:\b\d{{1,5}}[a-z]?,?\s+(?:[a-z']+\s+){{1,3}}(?:{LOWER_STREET_KINDS})\b\.?)")
POSTCODE = re.compile(r"(?i:\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b)")
HOME_FOLDER = re.compile(r"(/home/|/Users/|[A-Za-z]:\\Users\\)([^/\\\s]+)")
LEAD_WORDS = (r"my (?:wife|husband|partner|girlfriend|boyfriend|son|daughter|mum|mom|dad|mother|father|brother|sister|"
              r"friend|boss|manager|colleague|neighbour|neighbor|teacher|landlord|grandma|grandad|nan|aunt|uncle|cousin)|"
              r"call|ring|text|email|e-mail|message|tell|ask|meet|invite|dear|hi|hello|hey|named|called|name is|"
              r"i'm|i am|this is")
CAMEL_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
NAME_SEPARATORS = re.compile(r"[\s.-]+")
SECRET_HEADER = re.compile(secret_scrub.HEADER_NAMES, re.IGNORECASE)
PAIR_LENGTH = 2
FIRST_LAST = re.compile(r"\b([A-Z][a-z'-]+)\s([A-Z][a-z'-]+)\b")
CAPITALISED_RUN = re.compile(r"\b[A-Z][a-z'-]+(?:\s[A-Z][a-z'-]+)*\b")
NAMED = re.compile(rf"(?i:\b(?:{LEAD_WORDS}))\s+([A-Z][a-z'-]+(?:\s[A-Z][a-z'-]+)?)\b")
NOT_NAMES = frozenset({"arty", "me", "him", "her", "them", "us", "it", "the", "a", "an", "i", "monday", "tuesday",
                       "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow", "tonight", "january",
                       "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
                       "december", "please", "everyone", "someone", "back", "again", "good", "morning", "afternoon",
                       "evening", "night", "new", "happy", "merry", "christmas", "year", "hello", "hi", "hey", "dear",
                       "thanks", "thank", "you", "yes", "no", "okay", "ok", "remind", "add", "set", "call", "text", "tell",
                       "ask", "what", "when", "where", "who", "why", "how", "is", "are", "my", "our", "your", "this", "that",
                       "background", "task", "files", "file", "done", "scheduled", "next", "run", "home", "version"})


def is_ip_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def follows_a_version_word(match: re.Match) -> bool:
    before = match.string[max(0, match.start() - VERSION_LOOKBACK_CHARS):match.start()]
    return bool(VERSION_BEFORE.search(before))


def ip_replaced(match: re.Match) -> str:
    if follows_a_version_word(match) or not is_ip_address(match.group(0)):
        return match.group(0)
    return IP


def passes_the_check_digit(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def card_replaced(match: re.Match) -> str:
    digits = "".join(character for character in match.group(0) if character.isdigit())
    if FEWEST_CARD_DIGITS <= len(digits) <= MOST_CARD_DIGITS and passes_the_check_digit(digits):
        return CARD
    return match.group(0)


def pair_replaced(match: re.Match) -> str:
    if {match.group(1).casefold(), match.group(2).casefold()} & NOT_NAMES:
        return match.group(0)
    return NAME


def snake_name(name) -> str:
    return NAME_SEPARATORS.sub("_", CAMEL_BREAK.sub("_", str(name).strip())).casefold()


def is_secret_field(name) -> bool:
    snake = snake_name(name)
    return (secret_scrub.is_secret_name(snake) or snake in SECRET_FIELDS
            or bool(SECRET_HEADER.fullmatch(snake.replace("_", "-"))))


def is_person_field(name) -> bool:
    return snake_name(name) in PERSON_FIELDS


ENTRY_NAME_KEYS = ("name", "key", "header")
ENTRY_VALUE_KEY = "value"


def is_secret_pair(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == PAIR_LENGTH and isinstance(value[0], str)
            and is_secret_field(value[0]))


def entry_name_key(value) -> str | None:
    if not isinstance(value, dict) or set(value) - {*ENTRY_NAME_KEYS, ENTRY_VALUE_KEY} or ENTRY_VALUE_KEY not in value:
        return None
    named = [key for key in ENTRY_NAME_KEYS if isinstance(value.get(key), str)]
    return named[0] if len(named) == 1 and len(value) == PAIR_LENGTH else None


def masked(value):
    if isinstance(value, dict):
        return {key: masked(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [masked(item) for item in value]
    return None if value is None else KEY


def is_phone_number(text: str) -> bool:
    digits = sum(character.isdigit() for character in text)
    if not FEWEST_PHONE_DIGITS <= digits <= MOST_PHONE_DIGITS:
        return False
    return text.startswith(PHONE_STARTS) or bool(NORTH_AMERICAN.fullmatch(text))


def phone_replaced(match: re.Match) -> str:
    text = match.group(0)
    if date := DATE_START.match(text):
        return text[:date.end()] + PHONE_CANDIDATE.sub(phone_replaced, text[date.end():])
    return PHONE if is_phone_number(text) else text


def name_replaced(match: re.Match) -> str:
    words = match.group(1).split()
    if words[0].casefold() in NOT_NAMES:
        return match.group(0)
    start = match.start(1) - match.start(0)
    return match.group(0)[:start] + NAME + match.group(0)[start + len(match.group(1)):]


def whole_words(values) -> re.Pattern | None:
    kept = sorted({value.strip() for value in values if len(value.strip()) >= SHORTEST_KNOWN_NAME}, key=len, reverse=True)
    if not kept:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(value) for value in kept) + r")(?!\w)", re.IGNORECASE)


def name_parts(names) -> list[str]:
    return [*names, *(part for name in names for part in name.split())]


class Scrubber:
    def __init__(self, names=(), homes=()):
        self.names = whole_words(name_parts([str(name) for name in names if isinstance(name, str)]))
        self.homes = whole_words([str(home) for home in homes if isinstance(home, str)])

    def text(self, text) -> str:
        text = secret_scrub.scrubbed(str(text)).replace(secret_scrub.MASK, KEY)
        text = LONG_TOKEN.sub(KEY, text)
        text = EMAIL_ADDRESS.sub(EMAIL, text)
        text = IPV4.sub(ip_replaced, text)
        text = IPV6.sub(ip_replaced, text)
        text = SHORT_SECRET.sub(lambda match: f"{match.group(1)}{match.group(2)}{KEY}{match.group(2)}", text)
        text = CARD_CANDIDATE.sub(card_replaced, text)
        text = STREET.sub(ADDRESS, text)
        text = LOWER_STREET.sub(ADDRESS, text)
        text = POSTCODE.sub(ADDRESS, text)
        text = PHONE_CANDIDATE.sub(phone_replaced, text)
        text = HOME_FOLDER.sub(lambda match: match.group(1) + NAME, text)
        if self.homes is not None:
            text = self.homes.sub(HOME, text)
        if self.names is not None:
            text = self.names.sub(NAME, text)
        text = NAMED.sub(name_replaced, text)
        return FIRST_LAST.sub(pair_replaced, text)

    def person(self, value):
        if not isinstance(value, str):
            return self.value(value)
        return CAPITALISED_RUN.sub(NAME, self.text(value))

    def field(self, name, value):
        if is_secret_field(name):
            return masked(value)
        if is_person_field(name):
            return self.person(value)
        return self.value(value)

    def value(self, value):
        if isinstance(value, str):
            return self.text(value)
        name_key = entry_name_key(value)
        if name_key is not None:
            return {name_key: self.text(value[name_key]), ENTRY_VALUE_KEY: self.field(value[name_key], value[ENTRY_VALUE_KEY])}
        if isinstance(value, dict):
            return {key: self.field(key, item) for key, item in value.items()}
        if is_secret_pair(value):
            return [value[0], masked(value[1])]
        if isinstance(value, (list, tuple)):
            return [self.value(item) for item in value]
        return value
