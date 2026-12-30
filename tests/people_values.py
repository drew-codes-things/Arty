import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from answer_reading import WEEKDAYS
from task_grading import contains

THIS_YEAR = 2027
RIGHT, WRONG, UNCLEAR, MISSING = "right", "wrong", "unclear", "missing"

TEENS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
GERMAN_TEENS = "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn".split()
GERMAN_TENS = "zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig".split()
ENGLISH = {**{word: number for number, word in enumerate(TEENS)}, **{word: 20 + 10 * place for place, word in enumerate(TENS)}}
ENGLISH_ORDINALS = {**{f"{word}th": number for word, number in ENGLISH.items() if number < 20}, **{f"{word[:-1]}ieth": ENGLISH[word] for word in TENS},
                    "first": 1, "second": 2, "third": 3, "fifth": 5, "eighth": 8, "ninth": 9, "twelfth": 12}
GERMAN_ONES = {"ein": 1, **{word: number for number, word in enumerate(GERMAN_TEENS)}}
GERMAN = {**GERMAN_ONES, **{word: 20 + 10 * place for place, word in enumerate(GERMAN_TENS)},
          **{f"{one}und{word}": 20 + 10 * place + number for place, word in enumerate(GERMAN_TENS) for one, number in GERMAN_ONES.items() if 0 < number < 10}}
GERMAN_ORDINALS = {"erste": 1, "dritte": 3, "siebte": 7, "achte": 8}
SPANISH_HOURS = dict(zip("una dos tres cuatro cinco seis siete ocho nueve diez once doce".split(), range(1, 13)))


def either(words) -> str:
    return "(?:" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + ")"


NARROW_SPACE = re.compile(r"[\u00a0\u2007-\u200a\u202f]")
LONE_ONE = re.compile(r"\b(?:one|ein|eins)(?=\s+(?:o'?clock|[ap]\.?m\b|uhr|in the)|\s*$)", re.I)
ENGLISH_NUMBER = re.compile(rf"\b{either([*ENGLISH, *ENGLISH_ORDINALS])}\b(?:(?:[\s-]+and)?[\s-]+{either([*ENGLISH, *ENGLISH_ORDINALS, 'hundred', 'thousand'])}\b)*", re.I)
GERMAN_NUMBER = re.compile(rf"\b(?=[a-zäöüß])(?:(?P<thousands>{either(GERMAN)})?(?P<thousand>tausend)(?:und)?)?(?:(?P<hundreds>{either(GERMAN_ONES)})?(?P<hundred>hundert)(?:und)?)?"
                           rf"(?P<rest>{either(GERMAN)})?(?P<ordinal>s?te[nrms]?)?\b", re.I)
GERMAN_ORDINAL = re.compile(rf"\b({either(GERMAN_ORDINALS)})[nrms]?\b", re.I)
SPANISH_HOUR = re.compile(rf"(?<=\ba las ){either(SPANISH_HOURS)}\b|(?<=\ba la )una\b", re.I)
IN_FIGURES = ((re.compile(r"\bhalf a dozen\b", re.I), "6"), (re.compile(r"\ba dozen\b", re.I), "12"), (re.compile(r"\b(?:a couple(?: of)?|both|beide)\b", re.I), "2"),
              (re.compile(r"\b(?:12 )?(?:noon|midday|mittags?)\b", re.I), "12:00"), (re.compile(r"\b(?:12 )?(?:midnight|mitternacht)\b", re.I), "00:00"))


def english_figure(found: re.Match) -> str:
    shown, thousands, value, before = [], 0, None, 0
    for word in re.findall(r"[a-z]+", found[0].lower()):
        if word == "and":
            continue
        if word in ("hundred", "thousand"):
            thousands, value = (thousands, value * 100) if word == "hundred" else (thousands + value * 1000, 0)
            before = 1000
            continue
        number = ENGLISH.get(word, ENGLISH_ORDINALS.get(word))
        belongs = value is not None and (before == 1000 or before in range(20, 100, 10) and 0 < number < 10)
        if value is not None and not belongs:
            shown.append(str(thousands + value))
            thousands = 0
        value, before = value + number if belongs else number, number
        if word in ENGLISH_ORDINALS:
            shown.append(f"{thousands + value}th")
            thousands, value = 0, None
    return " ".join([*shown, *([] if value is None else [str(thousands + value)])])


def german_figure(found: re.Match) -> str:
    if not (found["thousand"] or found["hundred"] or found["rest"]) or found[0].lower() in ("ein", "eins"):
        return found[0]
    value = GERMAN[found["rest"].lower()] if found["rest"] else 0
    value += 100 * GERMAN[(found["hundreds"] or "ein").lower()] if found["hundred"] else 0
    value += 1000 * GERMAN[(found["thousands"] or "ein").lower()] if found["thousand"] else 0
    return f"{value}{'th' if found['ordinal'] else ''}"


def with_figures(text: str) -> str:
    text = NARROW_SPACE.sub(" ", (text or "").replace("’", "'"))
    text = LONE_ONE.sub("1", SPANISH_HOUR.sub(lambda found: str(SPANISH_HOURS[found[0].lower()]), text))
    text = ENGLISH_NUMBER.sub(lambda found: found[0] if found[0].lower() in ("one", "second") else english_figure(found), text)
    text = GERMAN_ORDINAL.sub(lambda found: f"{GERMAN_ORDINALS[found[1].lower()]}th", GERMAN_NUMBER.sub(german_figure, text))
    for words, figure in IN_FIGURES:
        text = words.sub(figure, text)
    return text


@dataclass(frozen=True)
class Reading:
    sure: frozenset = frozenset()
    doubtful: frozenset = frozenset()


@dataclass(frozen=True)
class Value:
    label: str
    wanted: object
    read: Callable[[str], Reading]
    hint: re.Pattern


GERMAN_WEEKDAYS = ("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag")
FULL_WEEKDAYS = {**{name: number for names in (WEEKDAYS, GERMAN_WEEKDAYS) for number, name in enumerate(names)}, "sonnabend": 5}
SHORT_WEEKDAYS = {"mon": 0, "tue": 1, "tues": 1, "wed": 2, "weds": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4, "sat": 5, "sun": 6,
                  "mo": 0, "di": 1, "mi": 2, "do": 3, "fr": 4, "sa": 5, "so": 6}
WEEKDAY_NUMBERS = {**FULL_WEEKDAYS, **SHORT_WEEKDAYS}
SHORT_ENGLISH = "(?i:mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
SHORT_CAPITALISED = "(?:Mon|MON|Tues?|TUE|Weds?|WED|Thu(?:rs?)?|THU|Fri|FRI|Sat|SAT|Sun|SUN)"
SHORT_GERMAN = "(?:Mo|Di|Mi|Do|Fr|Sa|So)"
SUITS = "(?:works|suits|is (?:fine|good|great|ok|perfect))"
AFTER_A_DAY = f"(?:at|from|or|and|morning|afternoon|evening|night|{SUITS})"
WEEKDAY_FORMS = tuple(map(re.compile, (
    rf"(?i:\b({either(FULL_WEEKDAYS)})(?:s|abend|morgen|mittag|nachmittag|vormittag|nacht)?\b)",
    rf"(?i:\b(?:on|this|next|until|till)\s+)({SHORT_ENGLISH})\b",
    rf"\b({SHORT_ENGLISH})(?=\.?,?\s*\d|\s*:)",
    rf"\b({SHORT_CAPITALISED})\b(?=\s*(?:[.,;!?)/&|-]|$|{AFTER_A_DAY}\b))",
    r"\b(Mon|Tues?|Weds?|Thu(?:rs?)?|Fri)\b",
    rf"(?<!the )\b((?i:sat|sun))(?=\s+{SUITS}\b)",
    rf"(?<=[a-z,(/-] )(?<![Tt]he )({SHORT_CAPITALISED})\b",
    rf"\b(?:am|bis|ab)\s+({SHORT_GERMAN})\b",
    rf"\b({SHORT_GERMAN})(?=\.?,?\s*\d{{1,2}}(?:[:.]|\s*Uhr))",
    r"\b(Mo|Di|Mi|Fr|Sa)(?=\s*:)")))

MONTH_NUMBERS = {"jan": 1, "jän": 1, "feb": 2, "mar": 3, "mär": 3, "mae": 3, "apr": 4, "may": 5, "mai": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
                 "oct": 10, "okt": 10, "nov": 11, "dec": 12, "dez": 12}
MONTH = (r"(?P<month>jan(?:uary?|uar)?|jän(?:ner)?|feb(?:ruary?|ruar)?|mar(?:ch)?|märz|maerz|apr(?:il)?|may|mai|june?|juni|july?|juli|aug(?:ust)?|sept?(?:ember)?"
         r"|o[ck]t(?:ober)?|nov(?:ember)?|de[cz](?:ember)?)\b\.?")
WEEKDAY_BEFORE = rf"(?:\b(?P<weekday>{either(WEEKDAY_NUMBERS)})\.?,?\s+(?:the\s+|den\s+|der\s+)?)?"
DAY, YEAR = r"(?<![\w:£$€])(?<!\d[.,/-])(?P<day>\d{1,2})", r"(?:,?[\s-]+(?P<year>\d{4}|'\d{2})(?![\w:]))?"
DATE_FORMS = tuple(re.compile(WEEKDAY_BEFORE + form, re.I) for form in (
    DAY + r"(?:st|nd|rd|th|s?ten?|\.)?[\s-]*(?:day\s+)?(?:of\s+)?" + MONTH + YEAR,
    MONTH + r"[\s-]*(?:the\s+)?(?P<day>\d{1,2})(?:st|nd|rd|th)?(?![\w:]|\.\d)" + YEAR,
    r"(?<![\w-])(?P<year>\d{4})[-/.](?P<month>\d{1,2})[-/.](?P<day>\d{1,2})(?!\w)",
    DAY + r"(?P<mark>[/.-]) ?(?P<month>\d{1,2})(?P=mark) ?(?P<year>\d{4}|\d{2})(?![\w:])",
    DAY + r"(?P<mark>/)(?P<month>\d{1,2})(?![\w/])",
    DAY + r"\. ?(?P<month>\d{1,2})\.(?!\d)"))
RELATIVE_DAY = (r"\b(?:today|tomorrow|tonight|yesterday|weeks?|midweek|weekend|months?|fortnight|heute|morgen|übermorgen|wochen?|monats?|day after|later"
                r"|in \w+(?: \w+){0,2} (?:days?|tagen?))\b")
BARE_DAY = rf"\b(?:on|am|den|dem|{either(SHORT_WEEKDAYS)}\.?|{either(FULL_WEEKDAYS)}),? \d{{1,2}}\b(?![:.]?\d|\s*(?:[ap]\.?m\b|uhr\b|o'?\s?clock\b))"
DATE_HINT = re.compile(rf"(?i:{MONTH.replace('may|', '').replace('mar(?:ch)?|', '').replace('?P<month>', '?:')}|{RELATIVE_DAY}|{BARE_DAY}|\b{either(FULL_WEEKDAYS)}\b|\bthe \d{{1,2}}\b)"
                       r"|\b(?:March|May)\b|\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,2}[./-]\d{1,2}\b")
WEEKDAY_HINT = re.compile(rf"(?i:{RELATIVE_DAY}|\bthe \d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)\b)|\b{SHORT_CAPITALISED}\b")

FULL_DAY = either([*FULL_WEEKDAYS, *SHORT_WEEKDAYS])
MORNING, EVENING, NIGHT = "morning|morgens?|vormittags?|früh|mañana", r"afternoon|evening|tonight|abends?|\w+tagabend|nachmittags?|tarde", "night|nachts?|noche"
PART = f"{MORNING}|{EVENING}|{NIGHT}"
PART_AFTER = (rf"(?:\s*,?\s*(?:on\s+|am\s+)?{FULL_DAY})?"
              rf"\s*,?\s+(?:(?:in the|in der|at|am|de la|por la|this|on \w+)\s+(?P<after>{PART})|(?P<alone>tonight|abends|morgens|nachmittags|vormittags|nachts|früh))\b")
CUE = r"(?:at|um|from|ab|von|gegen|around|about|by|since|a las|a la|starts?|beginning)"
TIME_FORM = re.compile(
    rf"(?:\b(?P<before>{PART})(?:\s*,)?(?:\s+(?:at|um|from|ab|gegen))?\s+)?(?:\b(?P<cue>{CUE})\s+)?"
    r"(?:\b(?P<turn>half past|half|quarter past|quarter after|quarter to|halb|viertel nach|viertel vor)\s+)?"
    r"(?<![\w:£$€])(?<!\d[.,/-])(?P<hour>\d{1,2})(?:(?:[:.]|h(?=\d))(?P<minute>\d{2})(?::\d{2})?(?!\d)|\s(?P<spaced>[0-5]\d)(?=\s*[ap]\.?m\b)|(?P<joined>[0-5]\d)(?=\s*(?:h|hrs|hours|uhr)\b))?"
    r"(?:\s*(?P<half>[ap])\.?m\b\.?(?!\s+(?:\w+tag|mittwoch|sonnabend|\w*abend|morgen)\b)|\s*(?P<uhr>uhr|hrs|hours|h)\b(?:\s+(?P<late>[0-5]\d)(?![\d:.]))?"
    r"|\s*(?P<clock>o'?\s?clock)\b)?"
    rf"(?P<and>\s+y (?:media|cuarto)\b)?(?:{PART_AFTER})?(?![\w£$€]|[.,:/]\d|-\d{{1,2}}(?![\d:.])|\s*(?:£|pounds?|pfund|gbp|euros?|quid|pence)\b)", re.I)
AFTER_A_CUE = re.compile(r"\s*(?:$|[.,;!?)\n]|(?:on|sharp|this|and|for|with|to|until|till|bis|am|und|en|de|if|so|please|tomorrow|next)\b|" + FULL_DAY + r"\b)", re.I)
RANGE = re.compile(r"(?<![\d:.])(\d{1,2}(?:[:.]\d{2})?)\s*(?:-|–|to|till|until|bis)\s*(\d{1,2}(?:[:.]\d{2})?\s*([ap]\.?m\b\.?|uhr\b))", re.I)
STREETS = {"rd": "road", "str": "street", "st": "street", "cl": "close", "ln": "lane", "ave": "avenue"}
STREET = rf"(?P<street>[^\W\d_]+)\s+(?P<type>{either([*STREETS, *STREETS.values()])})\b\.?"
TIME_HINT = re.compile(rf"\b(?:{PART}|\w+ish|{either(word for word in SPANISH_HOURS if word not in ('una', 'once'))}|(?:tea|dinner|lunch) ?time|after (?:dinner|lunch|tea|work))\b|\b\d{{1,2}}(?:ish)?\b(?!,?\s+{STREET})", re.I)
SPANISH_TIME_HINT = re.compile(rf"\b{either(word for word in SPANISH_HOURS if word not in ('una', 'once'))}\b|\b\d{{1,2}}(?:[:.]\d{{2}}|\s*h\b)", re.I)
HALVES = {"half past": 30, "half": 30, "quarter past": 15, "quarter after": 15, "viertel nach": 15, "quarter to": -15, "viertel vor": -15, "halb": -30}

ADDRESS_FORMS = tuple(re.compile(form, re.I) for form in (
    rf"(?<![\w:£])(?<!\d[.,])(?P<number>\d+)\s*,?\s+{STREET}", rf"{STREET},?\s+(?:(?:no\.?|nr\.?|number)\s*)?(?P<number>\d+)(?!\w|[:.]\d|\s*(?:[ap]\.?m|uhr|o'?clock)\b)"))
NEVER = re.compile(r"(?!)")

FIGURE = r"(?:\d{1,3}(?:[.,' ]\d{3})+(?!\d)(?:[.,]\d{1,2}(?!\d))?|\d+(?:[.,]\d{1,2}(?!\d))?)"
POUNDS = ("£", "pound", "pounds", "quid", "gbp", "pfund", "livres", "libras", "sterling")
FOREIGN = {"€": "euro", "euro": "euro", "euros": "euro", "eur": "euro", "$": "dollar", "dollar": "dollar", "dollars": "dollar", "usd": "dollar"}
AMOUNT = re.compile(
    rf"(?<!\w)(?<!\d[.,:/])(?P<mark>£|€|\$|gbp|eur|usd)?\s?(?P<figure>{FIGURE})(?:(?P<ordinal>st|nd|rd|th)\b|\s*(?P<unit>{either([*POUNDS, *FOREIGN, 'pence', 'p'])})(?!\w|\.p))?"
    r"(?:(?:\s+and)?\s+(?P<pence>\d{2})(?:\s*p(?:ence)?)?(?![\w%]|[.,:]\d))?(?!\d|[a-z]\b)", re.I)
AMOUNT_HINT = re.compile(r"\b(?:few|several|half|pair|paar|einige|mehrere)\b", re.I)


def matches(forms: tuple, text: str) -> list:
    return [found for form in forms for found in form.finditer(text)]


def without(text: str, spans: list) -> str:
    for start, end in sorted(spans, reverse=True):
        text = f"{text[:start]} | {text[end:]}"
    return text


def number_in(figure: str) -> float:
    whole, cents = re.fullmatch(r"(.*?)(?:[.,](\d{1,2}))?", figure).groups()
    return float(f"{re.sub(r'[^0-9]', '', whole)}.{cents or 0}")


def month_number(name: str) -> int:
    return int(name) if name.isdigit() else MONTH_NUMBERS[name.lower()[:3]]


def date_of(found: re.Match, is_turned: bool = False) -> date | None:
    parts = {"year": None, "weekday": None, **found.groupdict()}
    day, month = int(parts["day"]), month_number(parts["month"])
    year = int((parts["year"] or str(THIS_YEAR)).strip("'"))
    try:
        read = date(year + 2000 * (year < 100), *((day, month) if is_turned else (month, day)))
    except ValueError:
        return None
    return None if parts["weekday"] and WEEKDAY_NUMBERS[parts["weekday"].lower()] != read.weekday() else read


def dates_in(text: str) -> list:
    found = []
    for match in matches(DATE_FORMS, with_figures(text)):
        read, turned = date_of(match), date_of(match, is_turned=True) if match.groupdict().get("mark") in ("/", "-") else None
        found.append((match, read or turned, turned if read else None))
    return found


def read_dates(text: str) -> Reading:
    found = dates_in(text)
    return Reading(frozenset(read for _, read, _ in found if read), frozenset(turned for _, _, turned in found if turned))


def read_weekdays(text: str) -> Reading:
    named = frozenset(WEEKDAY_NUMBERS[found[1].lower()] for found in matches(WEEKDAY_FORMS, with_figures(text)))
    return Reading(named, frozenset(day.weekday() for day in read_dates(text).sure))


def is_a_time(found: re.Match, text: str) -> bool:
    if any(found[part] for part in ("minute", "spaced", "joined", "half", "uhr", "clock", "after", "alone", "before", "turn", "and")):
        return True
    return bool(found["cue"]) and AFTER_A_CUE.match(text, found.end()) is not None


def part_of_day(found: re.Match) -> str:
    if found["half"]:
        return found["half"].lower()
    said = (found["after"] or found["alone"] or found["before"] or "").lower()
    if re.fullmatch(NIGHT, said):
        return "p" if 5 <= int(found["hour"]) < 12 else "a"
    return "" if not said else "a" if re.fullmatch(MORNING, said) else "p"


def clock_of(found: re.Match) -> tuple[set, set]:
    hour, minute = int(found["hour"]), int(found["minute"] or found["spaced"] or found["joined"] or found["late"] or 0)
    turn, half = (found["turn"] or "").lower(), part_of_day(found)
    if hour > 24 or minute > 59 or half and found["half"] and hour > 12:
        return set(), set()
    if half and hour <= 12:
        hour = hour % 12 + 12 * (half == "p")
    minutes = hour * 60 + minute + HALVES.get(turn, 0) + (0 if not found["and"] else 30 if "media" in found["and"].lower() else 15)
    first, other = (divmod(minutes % 1440, 60), divmod((minutes + 720) % 1440, 60))
    if half or found["hour"].startswith("0") or not 1 <= hour <= 12:
        return {first}, set()
    has_two_meanings = found["clock"] or turn or not (found["minute"] or found["uhr"] or found["joined"])
    return ({first, other}, set()) if has_two_meanings else ({first}, {other})


def times_in(text: str) -> list:
    text = without(with_figures(text), [found.span() for found in matches(ADDRESS_FORMS, with_figures(text))])
    text = without(text, [match.span() for match, read, _ in dates_in(text) if read])
    text = RANGE.sub(r"\1 \3, \2", text)
    return [(found, *clock_of(found)) for found in TIME_FORM.finditer(text) if is_a_time(found, text)]


def read_times(text: str) -> Reading:
    found = times_in(text)
    return Reading(frozenset().union(*(sure for _, sure, _ in found)), frozenset().union(*(doubtful for _, _, doubtful in found)))


def amount_of(found: re.Match):
    value, unit = number_in(found["figure"]), (found["unit"] or found["mark"] or "").lower()
    if found["pence"]:
        value += int(found["pence"]) / 100
    return (value, FOREIGN[unit]) if unit in FOREIGN else round(value / 100, 4) if unit in ("p", "pence") else round(value, 2)


def amounts_in(text: str) -> list:
    text = with_figures(text)
    text = without(text, [match.span() for match, read, _ in dates_in(text) if read])
    text = without(text, [found.span() for found in TIME_FORM.finditer(text)
                          if ":" in found[0] or any(found[part] for part in ("half", "uhr", "clock", "after", "alone", "turn"))])
    return [found for found in AMOUNT.finditer(text) if not found["pence"] or found["unit"] or found["mark"]]


def read_amounts(text: str) -> Reading:
    return Reading(frozenset(amount_of(found) for found in amounts_in(text) if not found["ordinal"]))


def read_ages(text: str) -> Reading:
    return Reading(frozenset(map(amount_of, amounts_in(text))))


def read_addresses(text: str) -> Reading:
    return Reading(frozenset(
        (int(found["number"]), found["street"].lower(), STREETS.get(found["type"].lower(), found["type"].lower())) for found in matches(ADDRESS_FORMS, with_figures(text))))


def the_day(month: int, day: int) -> Value:
    wanted = date(THIS_YEAR, month, day)
    return Value(f"{day} {wanted:%B}".lower(), wanted, read_dates, DATE_HINT)


def clock(hour: int, minute: int = 0) -> Value:
    return Value(f"{hour}:{minute:02}", (hour, minute), read_times, TIME_HINT)


def spanish_clock(hour: int) -> Value:
    return Value(f"a las {hour}", (hour, 0), lambda text: read_times("\n".join(re.findall(r"\ba las? .*", text, re.I))), SPANISH_TIME_HINT)


def weekday(name: str) -> Value:
    return Value(name, FULL_WEEKDAYS[name], read_weekdays, WEEKDAY_HINT)


def amount(value: float) -> Value:
    return Value(f"{value:g}", float(value), read_amounts, AMOUNT_HINT)


def age(value: int) -> Value:
    return Value(str(value), float(value), read_ages, AMOUNT_HINT)


def address(number: int, street: str, kind: str) -> Value:
    return Value(f"{number} {street} {kind}", (number, street, kind), read_addresses, NEVER)


def code(wanted: str) -> Value:
    shape = r"[\s-]?".join(r"\d" if sign.isdigit() else "[a-z]" for sign in wanted)
    form = re.compile(rf"(?<!\w){shape}(?!\w)", re.I)
    return Value(wanted, wanted, lambda text: Reading(frozenset(re.sub(r"[\s-]", "", found).lower() for found in form.findall(text))), NEVER)


def told(text: str, value: Value, others: frozenset = frozenset()) -> str:
    read = value.read(text)
    if value.wanted in read.sure:
        return RIGHT
    if value.wanted in read.doubtful:
        return UNCLEAR
    if (read.sure | read.doubtful) - others:
        return WRONG
    return UNCLEAR if value.hint.search(with_figures(text)) else MISSING


def whole_date(text: str) -> date | None:
    text = with_figures(text)
    found = next((match for form in DATE_FORMS if (match := form.fullmatch(text))), None)
    return (date_of(found) or found.groupdict().get("mark") == "/" and date_of(found, is_turned=True) or None) if found else None


def whole_time(text: str) -> tuple | None:
    text = with_figures(text)
    found = TIME_FORM.fullmatch(text)
    sure = clock_of(found)[0] if found and is_a_time(found, text) else ()
    return next(iter(sure)) if len(sure) == 1 else None


def among(wanted: str, words: dict, hint: re.Pattern) -> Value:
    forms = {word: re.compile(rf"(?<![\w']){word}(?!\w)", 0 if word.isupper() else re.I) for word in words}
    return Value(wanted, wanted, lambda text: Reading(frozenset(words[word] for word, form in forms.items() if form.search(text))), hint)


SIZES = {"small": "small", "medium": "medium", "large": "large", "S": "small", "M": "medium", "L": "large", "XL": "larger", "klein": "small", "groß": "large"}
SIZE_HINT, ANY_WORD = re.compile(r"\b(?:mid|middle|mittel|mittlere|bigger|smaller|größer|kleiner)\b", re.I), re.compile(r"[^\W\d_]")
PIECE = re.compile(r"[\n;|]|,(?!\d)|\.(?=\s|$)|\b(?:and|und)\b", re.I)


@dataclass(frozen=True)
class Pair:
    label: str
    name: object
    value: Value
    needs_colon: bool = False


def spelled(text: str) -> str:
    return re.sub(r"\bcl\b\.?", "Close", re.sub(r"\brd\b\.?", "Road", text.replace("’", "'"), flags=re.I), flags=re.I)


def is_named(text: str, name) -> bool:
    return told(text, name) == RIGHT if isinstance(name, Value) else contains(spelled(text), name)


def pieces_of(text: str) -> list:
    return [piece for piece in PIECE.split(with_figures(text)) if piece.strip()]


def told_beside(piece: str, following: str, value: Value) -> str:
    stands_alone = len(re.findall(r"[^\W\d_]+", piece)) == 1
    both = MISSING if value.read(piece).sure else told(f"{piece} {following}", value)
    return both if both == RIGHT or stands_alone and both != MISSING else told(piece, value)


def told_together(text: str, pair: Pair) -> str:
    pieces = pieces_of(text)
    found = {told_beside(piece, following, pair.value) for piece, following in zip(pieces, [*pieces[1:], ""]) if is_named(piece, pair.name)}
    if RIGHT in found or WRONG in found:
        return RIGHT if RIGHT in found else WRONG
    return UNCLEAR if UNCLEAR in found or found and told(text, pair.value) == RIGHT else MISSING


def stands_on_a_line(text: str, pair: Pair) -> bool:
    halves = [piece.partition(":") for piece in pieces_of(text) if ":" in piece]
    return any(is_named(f"{name}:", pair.name) and pair.value.read(value).sure == {pair.value.wanted} for name, _, value in halves)


def status_of(text: str, fact, others: frozenset = frozenset()) -> str:
    if isinstance(fact, Pair):
        return told_together(text, fact)
    if isinstance(fact, Value):
        return told(text, fact, others)
    return RIGHT if contains(spelled(text), fact) else MISSING


def is_right(text: str, fact) -> bool:
    return stands_on_a_line(text, fact) if isinstance(fact, Pair) and fact.needs_colon else status_of(text, fact) == RIGHT
