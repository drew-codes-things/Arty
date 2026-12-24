import itertools
import re
import string
import unicodedata

from datetime import date, timedelta

import auto_ask
import message_source
import passed_on
import plugin_permissions
import plugin_store
import plugin_tools
import turn_sources

from auto_ask import Situation

CARD_START = "giving the plugin "
CARD = CARD_START + "{plugin} these inputs for {tool}, which hold something that isn't in your message: {inputs}{mark}"
REFUSED_IN_THE_BACKGROUND = (
    "Refused: these inputs hold something the user's message doesn't say, the plugin {plugin} may not read what you remember about the "
    "user, and nobody can be asked in a background job. Nothing was sent to it.")
CONNECTING_WORDS = frozenset("a an and any at by for from in is it of on or the to with".split())
AS_PLAIN_AS_YES_OR_NO = frozenset({"0", "1"})
ONE_UNIT = (("km", "kilometre", "kilometer"), ("mi", "mile"), ("m", "metre", "meter"), ("cm", "centimetre", "centimeter"), ("ft", "foot", "feet"),
            ("inch", "inches"), ("kg", "kilogram", "kilo"), ("g", "gram"), ("lb", "pound"), ("oz", "ounce"), ("l", "litre", "liter"),
            ("c", "celsius"), ("f", "fahrenheit"), ("gbp", "\u00a3", "pound"), ("eur", "\u20ac", "euro"), ("usd", "$", "dollar"),
            ("%", "percent"))
IMPLIED_NUMBERS = {"dice": "6", "die": "6", "coin": "2", "twice": "2", "pair": "2", "couple": "2", "dozen": "12", "week": "7", "hour": "60",
                   "minute": "60", "%": "100", "percent": "100"}
DAYS_FROM_TODAY = {"today": 0, "tonight": 0, "now": 0, "tomorrow": 1, "yesterday": -1}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MARKS = frozenset(string.punctuation)
PLURAL_ENDINGS = ("s", "es")
SHORTEST_SINGULAR = 3
COMMA_IN_A_NUMBER = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
WRITTEN_DATE = re.compile(r"(?<!\d)\d{4}-\d\d-\d\d(?!\d)")
A_NAMED_DAY = "1"
CLOCK_HOUR = re.compile(r"(?<![\d.:])(1[0-2]|0?[1-9])(?:[:.](\d\d))?\s*([ap])\.?m\b")
NOON = 12
SPOKEN_SUM = re.compile(r"(?<=\d)\s+(times|plus)\s+(?=\d)")
SIGNS = {"times": "*", "plus": "+"}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
UNITS = {word: int(digits) for word, digits in message_source.NUMBER_WORDS.items() if 0 < int(digits) < 10}
TENS_AND_UNITS = re.compile(rf"\b({'|'.join(TENS)})(?:[\s-]+({'|'.join(UNITS)}))?\b")
NUMBER_WORD = re.compile(rf"\b(?:{'|'.join(message_source.NUMBER_WORDS)})\b")
HOURS = re.compile(r"(?<![\d.,])(\d{1,3})[\s-]*(?:hours?|hrs?)\b")
MINUTES_IN_AN_HOUR = 60
ZEROS_AFTER_THE_POINT = re.compile(r"(?<![\d.])(\d+\.\d*?)0+(?!\.?\d)")
ODD_SPACE = re.compile(r"\s{2,}|[^\S ]|\A\s|\s\Z")


def kind_of(character: str) -> str:
    if unicodedata.category(character)[0] in "LM":
        return "letters"
    return "digits" if character.isdecimal() else character


def as_number(digits: str, before: str) -> str:
    plain = "".join(str(unicodedata.decimal(digit)) for digit in digits)
    return plain if before == "." else plain.removeprefix("0") or "0"


def pieces_in_order(text) -> list[str]:
    plain = COMMA_IN_A_NUMBER.sub("", auto_ask.folded(text).casefold())
    runs = ["".join(run) for _, run in itertools.groupby(plain, kind_of)]
    return [as_number(run, before) if run.isdecimal() else message_source.NUMBER_WORDS.get(run, run)
            for before, run in zip(["", *runs], runs) if not run.isspace()]


def pieces_of(text) -> set[str]:
    return set(pieces_in_order(text))


def is_a_word(piece: str) -> bool:
    return kind_of(piece[0]) == "letters"


def singular_and_plural(word: str) -> set[str]:
    if not word.isalpha():
        return {word}
    singular = {word.removesuffix(ending) for ending in PLURAL_ENDINGS if len(word) - len(ending) >= SHORTEST_SINGULAR}
    return {word, *singular, *(word + ending for ending in PLURAL_ENDINGS)}


def tens_and_units(found: re.Match) -> str:
    return str(TENS[found.group(1)] + UNITS.get(found.group(2), 0))


def on_a_day_clock(found: re.Match) -> str:
    hour, minutes, half = found.groups()
    return f"{int(hour) % NOON + (NOON if half == 'p' else 0)}:{minutes or '00'}"


def in_figures(text: str) -> str:
    plain = TENS_AND_UNITS.sub(tens_and_units, auto_ask.folded(text).casefold())
    plain = NUMBER_WORD.sub(lambda found: message_source.NUMBER_WORDS[found.group(0)], plain)
    plain = CLOCK_HOUR.sub(on_a_day_clock, plain)
    plain = SPOKEN_SUM.sub(lambda found: SIGNS[found.group(1)], plain)
    plain = HOURS.sub(lambda found: f"{int(found.group(1)) * MINUTES_IN_AN_HOUR} minutes", plain)
    return ZEROS_AFTER_THE_POINT.sub(lambda found: found.group(1).rstrip("."), plain)


def said_or_implied(text: str) -> set[str]:
    said = set().union(*map(singular_and_plural, pieces_of(text) | pieces_of(in_figures(text))))
    units = {form for unit in ONE_UNIT if said & set(unit) for name in unit for form in singular_and_plural(name)}
    numbers = {IMPLIED_NUMBERS[word] for word in said & set(IMPLIED_NUMBERS)}
    return said | units | numbers


def days_named(text: str) -> set[str]:
    today, said = date.today(), pieces_of(text)
    ahead = [DAYS_FROM_TODAY[word] for word in said & set(DAYS_FROM_TODAY)]
    ahead += [(WEEKDAYS.index(word) - today.weekday()) % len(WEEKDAYS) for word in said & set(WEEKDAYS)]
    return {(today + timedelta(days=days)).isoformat() for days in ahead}


def newest_message(now: Situation) -> str:
    if passed_on.is_quoted(turn_sources.asked_last(list(now.messages))):
        return ""
    return next(reversed(now.own_words), "")


def answers_of(plugin: str, now: Situation) -> list[str]:
    asked_at = max((index for index, message in enumerate(now.messages) if message.get("role") == "user"), default=0)
    start = plugin_tools.ANSWERED.format(plugin=plugin, result="")
    texts = [turn_sources.text_of(message) for message in now.messages[asked_at:]
             if message.get("role") == "tool" and str(message.get("tool_name") or "").startswith(plugin_store.tool_name(plugin, ""))]
    return [text.removeprefix(start) for text in texts if text.startswith(start)]


def written(value) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def codes_in(value: str) -> list[list[str]]:
    pieces = pieces_in_order(value)
    if not any(map(is_a_word, pieces)):
        return [pieces]
    return [without_a_mark_at_each_end(list(run)) for is_word, run in itertools.groupby(pieces, is_a_word) if not is_word]


def without_a_mark_at_each_end(run: list[str]) -> list[str]:
    if MARKS.issuperset(run):
        return run if len(run) > 1 else []
    start, end = run[0] in MARKS, run[-1] in MARKS
    return run[start:len(run) - end]


def spaced_out(pieces: list[str]) -> str:
    return f" {' '.join(pieces)} "


def is_one_number(run: list[str]) -> bool:
    return len(run) == 1 and run[0].isdecimal()


def holds_something_unsaid(value, message: str, answers: list[str]) -> bool:
    text = written(value)
    if isinstance(value, bool) or not text:
        return False
    if not text.strip() or ODD_SPACE.search(text) and not any(text in said for said in (message, *answers)):
        return True
    days = days_named(message)
    left = WRITTEN_DATE.sub(lambda found: A_NAMED_DAY if found.group(0) in days else found.group(0), text)
    said = [spaced_out(pieces_in_order(given)) for given in (message, in_figures(message), *answers)]
    if any(run and not is_one_number(run) and not any(spaced_out(run) in given for given in said) for run in codes_in(left)):
        return True
    known = said_or_implied(message).union(*map(pieces_of, answers))
    return bool(pieces_of(left) - known - CONNECTING_WORDS - AS_PLAIN_AS_YES_OR_NO - MARKS)


def plugin_given_something_unsaid(name: str, arguments: dict, now: Situation) -> str | None:
    found = plugin_store.tool_named(name)
    if found is None or found[0]["permissions"][plugin_permissions.MEMORY_READ]:
        return None
    plugin = found[0]["name"]
    message, answers = newest_message(now), answers_of(plugin, now)
    is_unsaid = any(holds_something_unsaid(given.value, message, answers) for given in message_source.arguments_fields(arguments))
    return plugin if is_unsaid else None


def card(name: str, arguments: dict, now: Situation) -> str | None:
    plugin = plugin_given_something_unsaid(name, arguments, now)
    if plugin is None:
        return None
    return auto_ask.inert(CARD.format(plugin=plugin, tool=message_source.short_tool_name(name), inputs=message_source.exactly(arguments),
                                      mark=plugin_store.call_mark(name, arguments)))


def is_card(reason: str) -> bool:
    return reason.startswith(CARD_START)


def refusal_in_the_background(name: str, arguments: dict, now: Situation) -> str | None:
    plugin = plugin_given_something_unsaid(name, arguments, now)
    return REFUSED_IN_THE_BACKGROUND.format(plugin=plugin) if plugin else None
