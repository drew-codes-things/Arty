import functools
import re
import unicodedata

UP_TO_NINETEEN = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
                  "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}
SAID_DIGITS = ("oh", *UP_TO_NINETEEN[1:10])
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKDAY = r"(?:Mon|Tue|Tues|Wed|Thu|Thurs|Fri|Sat|Sun)"
DAY = r"(?P<day>0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
YEAR = r"(?P<year>(?:19|20)\d\d)"
DASH = r"[-\u2010-\u2015\u2212]"
MINUS = r"[-\u2212]"
AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
NOT_IN_A_NUMBER = r"(?<![\w.,/])"

CURRENCIES = {"\u00a3": ("pound", "pounds", "penny", "pence"), "$": ("dollar", "dollars", "cent", "cents"),
              "\u20ac": ("euro", "euros", "cent", "cents")}
SIGN = "[\u00a3$\u20ac]"
SCALES = {"k": "thousand", "m": "million", "mn": "million", "bn": "billion", "b": "billion", "tn": "trillion"}
MONEY = re.compile(rf"(?=[-\u2212\u00a3$\u20ac])(?<![\w.,])(?P<minus>{MINUS}\s?)?(?P<sign>{SIGN})(?P<minus_after>{MINUS})?(?P<amount>{AMOUNT})"
                   rf"(?:\s?(?P<scale>k|mn?|bn?|tn|thousand|million|billion|trillion)\b)?(?P<rate>/(?:month|mo|week|wk|year|yr|day|hour|hr|night|person|kg|head)\b)?"
                   r"(?![\d%])", re.IGNORECASE)
MONEY_RANGE = re.compile(rf"(?=[\u00a3$\u20ac])(?<![\w.,])(?P<sign>{SIGN})(?P<low>{AMOUNT})(?P<low_scale>k|mn?|bn)?\s?{DASH}\s?(?P<second>{SIGN})?"
                         rf"(?P<high>{AMOUNT})(?P<high_scale>k|mn?|bn)?(?![\w%]|[.,]\d)")
PENCE = re.compile(rf"(?=\d){NOT_IN_A_NUMBER}(?P<amount>\d{{1,2}})p\b")
RATES = {"mo": "month", "wk": "week", "yr": "year", "hr": "hour", "kg": "kilogram"}

UNITS = {"km/h": ("kilometre an hour", "kilometres an hour"), "km": ("kilometre", "kilometres"), "cm": ("centimetre", "centimetres"),
         "mm": ("millimetre", "millimetres"), "mph": ("mile an hour", "miles an hour"), "kg": ("kilogram", "kilograms"),
         "mg": ("milligram", "milligrams"), "g": ("gram", "grams"), "ml": ("millilitre", "millilitres"), "l": ("litre", "litres"),
         "L": ("litre", "litres"), "lb": ("pound", "pounds"), "lbs": ("pound", "pounds"), "oz": ("ounce", "ounces"),
         "ft": ("foot", "feet"), "tsp": ("teaspoon", "teaspoons"), "tbsp": ("tablespoon", "tablespoons"),
         "hrs": ("hour", "hours"), "hr": ("hour", "hours"), "mins": ("minute", "minutes"),
         "min": ("minute", "minutes"), "secs": ("second", "seconds"), "sec": ("second", "seconds"), "ms": ("millisecond", "milliseconds"),
         "kWh": ("kilowatt hour", "kilowatt hours"), "kW": ("kilowatt", "kilowatts"), "W": ("watt", "watts"),
         "TB": ("terabyte", "terabytes"), "GB": ("gigabyte", "gigabytes"), "MB": ("megabyte", "megabytes"), "KB": ("kilobyte", "kilobytes"),
         "kB": ("kilobyte", "kilobytes"), "Mbps": ("megabit per second", "megabits per second"), "Gbps": ("gigabit per second", "gigabits per second"),
         "GHz": ("gigahertz", "gigahertz"), "MHz": ("megahertz", "megahertz"), "Hz": ("hertz", "hertz"),
         "m\u00b2": ("square metre", "square metres"), "km\u00b2": ("square kilometre", "square kilometres"),
         "\u00b0C": ("degree Celsius", "degrees Celsius"), "\u00b0F": ("degree Fahrenheit", "degrees Fahrenheit"), "\u00b0": ("degree", "degrees")}
SPACED_UNITS = {"m": ("metre", "metres"), "s": ("second", "seconds")}
EITHER = "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True))
EXPONENT = rf"{MINUS}?(?:\d+(?:\.\d+)?|[A-Za-z])"
POWER = re.compile(rf"(?<![\w.,^*])(?P<base>{AMOUNT}|[A-Za-z]{{1,3}})\^(?:{{(?P<braced>{EXPONENT})}}|\((?P<bracketed>{EXPONENT})\)|"
                   rf"(?P<bare>{EXPONENT})(?:(?![\w^]|\.\d)|(?<=\d)(?=(?:{EITHER})(?!\w))))")
SMALL_DIGITS = "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079"
WRITTEN_LARGE = str.maketrans(f"{SMALL_DIGITS}\u207b", "0123456789-")
POWER_OF_TEN = re.compile(rf"(?<![\w.,])10(?P<exponent>\u207b[{SMALL_DIGITS}]+|[\u2074-\u2079]|[{SMALL_DIGITS}]{{2,}})(?!\w)")
UNIT = re.compile(rf"(?=\d)(?<![\w.,])(?P<amount>{AMOUNT})(?:\s?(?P<unit>{EITHER})|\s(?P<spaced>[ms]))(?:(?![\w/^\u00b2])|(?<=\u00b0)(?=[NSEW]\b))")
DESCRIBES = re.compile(r"\s+(?!(?:of|and|or|to|in|from|away|per|at|for|on|is|was|are|by|with|if|as|than|when|before|after|each|every|a|an|the|"
                       r"long|wide|tall|high|deep|later|ago|now|today|tomorrow)\b)[a-z]")
ARTICLE = re.compile(r"\b(?:an?|one)\s+$", re.IGNORECASE)

TIME = r"(?:[01]?\d|2[0-3]):[0-5]\d"
HALF_DAY = r"(?:[ap]\.m\.|[ap]m\b)"
TIME_RANGE = re.compile(rf"(?<![\w:.])(?P<first>{TIME}(?:\s?{HALF_DAY})?|\d{{1,2}}(?:\.[0-5]\d)?\s?{HALF_DAY}|(?:1[0-2]|[1-9])(?=\s?{DASH}\s?\d[\d:.]*\s?{HALF_DAY}))"
                        rf"\s?{DASH}\s?(?=(?:{TIME}|\d{{1,2}}(?:\.[0-5]\d)?\s?{HALF_DAY})(?![\d:]))", re.IGNORECASE)
CLOCK = re.compile(rf"(?=\d)(?<![\w:.,/])(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)(?::(?P<second>[0-5]\d))?(?:\s?(?P<half>{HALF_DAY}))?(?![\w:]|\.\d)",
                   re.IGNORECASE)
DOTTED_CLOCK = re.compile(rf"(?=\d)(?<![\w:.,/])(?P<hour>1[0-2]|0?[1-9])\.(?P<minute>[0-5]\d)\s?(?P<half>{HALF_DAY})", re.IGNORECASE)
BARE_HOUR = re.compile(rf"(?=\d)(?<![\w:.,/])(?P<hour>1[0-2]|[1-9])\s?(?P<half>{HALF_DAY})", re.IGNORECASE)
NOON = 12
WORDS_BEFORE_CHARS = 40
NEAR_CHARS = 200

ISO_DATE = re.compile(rf"(?<![\w-]){YEAR}-(?P<month>0[1-9]|1[0-2])-(?P<day>0[1-9]|[12]\d|3[01])(?![\w-]\w*|\w)")
NUMBER_DATE = re.compile(rf"(?<![\w/])(?P<first>0?[1-9]|[12]\d|3[01])/(?P<second>0?[1-9]|[12]\d|3[01])/{YEAR}(?![\w/])")
WEEKDAY_BEFORE = rf"(?:(?P<weekday>{'|'.join(WEEKDAYS)}|{WEEKDAY}\b\.?),?\s+)?"
DAY_RANGE = re.compile(rf"\b(?:[Tt]he )?{DAY}\s?{DASH}\s?(?P<last>[12]\d|3[01]|0?[1-9])(?:st|nd|rd|th)?\s+(?P<month>{MONTH})\b(?:\.(?=\s))?(?:\s+{YEAR}\b)?")
DAY_MONTH = re.compile(rf"(?=[\dMTWFSt])(?<![\w.,/:\u00a3$\u20ac-])(?:\b{WEEKDAY_BEFORE})?(?:[Tt]he )?\b{DAY}\s+(?P<month>{MONTH})\b(?:,?\s+{YEAR}\b)?")
MONTH_DAY = re.compile(rf"(?=[JFMASONDTW])\b{WEEKDAY_BEFORE}(?P<month>{MONTH})\.?\s+{DAY}(?:,?\s+{YEAR}\b|(?=[,.;:!?)]|$|\s+(?:at|from|to|and|is|was|until|for|in|by|on|or)\b))"
                       r"(?!\.\d|[:%])")

PHONE = re.compile(r"(?=[+(\d])(?:(?<![\w.,:/-])(?:\+\d{1,3}[ -]?(?:\(0\)[ -]?)?|\(?0)\d(?:\)?[ -]?\d){7,11}(?![\w-]|[.,:/]\d)|"
                   r"(?<![\w.,:/+-])(?:\(\d{3}\) ?|\d{3}-)\d{3}-\d{4}(?![\w-]|[.,:/]\d))")
SHORT_PHONE = re.compile(r"(?=[crdps])(?P<asked>\b(?:call|calling|ring|ringing|dial|dialling|phone|Samaritans(?: on)?|call on|ring on)\s+(?:\w+\s+on\s+)?)"
                         r"(?P<number>999 or 112|999|112|111|101|116 ?123)\b(?!-\d)", re.IGNORECASE)
HELP_LINE = re.compile(r"(?=[0158])(?:(?<=\bon )(?:116 ?123|0800 1111)|(?<=\bto )85258|(?<=\bpress )55|(?<=\bor )111(?= if\b))\b(?!-\d)")
IP_ADDRESS = re.compile(r"(?=\d)(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::(?P<port>\d{2,5}))?(?![\w:]|\.\d)")
VERSION = re.compile(r"(?=[vV\d])(?<![\w.])(?P<named>version\s+)?(?P<v>v)?(?P<number>\d+(?:\.\d+){1,3})(?![\w%]|\.\d)", re.IGNORECASE)
NOT_NEAR_A_RANGE = re.compile(r"\b(?:won|win|wins|lost|lose|beat|drew|draw|scor\w+|final|defeat\w*|half[- ]time|nil|scores?|ahead|behind|lead(?:s|ing)?|"
                              r"match(?:es)?|game|goals?|points|call\w*|ring\w*|dial\w*|(?:tele)?phone\w*|tel|codes?|pin|passcodes?|passwords?|versions?|"
                              r"python|flights?|room|rooms(?=\s+\d)|dates?|dated)\b", re.IGNORECASE)
A_CODE_BEFORE = re.compile(r"\b(?:codes?|pin|passcodes?|passwords?|ref|reference|serial|account)\s+$|\b(?:call|ring|dial|phone)\b[^.!?]*\bon\s+$|"
                           r"\b(?:codes?|pin|passcodes?|passwords?|dates?)\b[^.!?]*\b(?:is|are)\s+$", re.IGNORECASE)
ONE_NUMBERED_THING = re.compile(r"\b(?:room|flat|unit|apartment|gate|part|model|code|ref|reference|extension|seat|pin|passcode|password|case|"
                                r"order|ticket|invoice|flight|serial|account|number|no\.|version|v|python|date|bus|route|line)\s+(?:is\s+)?$", re.IGNORECASE)
COUNTED = (r"(?:%|percent|per cent|(?:people|adults|children|friends|guests|times|cups|slices|eggs|steps|words|sentences|pieces|servings|"
           r"portions|rooms|items|(?:second|minute|hour|day|night|week|month|year|mile|metre|kilometre|degree|litre|gram|kilo|page|teaspoon|tablespoon)s?)\b)")
IS_COUNTED = re.compile(rf"\s?(?:{COUNTED}|(?:{EITHER})(?!\w))|\s[ms]\b")
IS_A_SPAN = re.compile(r"\b(?:between|pages?|pp?\.|ages?|aged|chapters?)\s+$", re.IGNORECASE)
AFTER_A_NUMBER = re.compile(r"[\d)]\s?$")
LIKE_A_PHONE_NUMBER = re.compile(r"\d{3}\D+\d{4}")
MIDDLE_AGES_END, LAST_YEAR = 1500, 2100
RANGE = re.compile(rf"(?=[-\u2212\d])(?P<minus>(?<![\w.,)]){MINUS})?{NOT_IN_A_NUMBER.replace('/', '/-')}(?P<low>{AMOUNT})(?P<gap>\s?{DASH}\s?)"
                   rf"(?P<high>{AMOUNT})(?![\w-]*-\d|[.,/:]\d)")
RANGE_AFTER_MINUS = re.compile(rf"(?<![\w.,)]){MINUS}(?P<low>{AMOUNT})\s?(?:{DASH}|to)\s?{MINUS}(?P<high>{AMOUNT})")
NEGATIVE = re.compile(rf"(?:(?<![\w.,)\]%^-]){MINUS}|(?<!\S)\u2013)(?={AMOUNT}(?!\w*-))")
PERCENT = re.compile(r"(?<=\d)\s?%")
SUM = re.compile(r"\d\s?=|=\s?[-\u2212]?\d")
SUM_SIGNS = ((re.compile(r"(?<=[\d%])\s?=\s?|(?<=[\w)])\s=\s"), " equals "), (re.compile(r"(?<=[\d%])\s?\+\s?(?=\d)"), " plus "),
             (re.compile(r"(?<=\d)\s?[*\u00d7]\s?(?=\d)|(?<=\d)\sx\s(?=\d)"), " times "), (re.compile(r"(?<=\d)\s?\u00f7\s?(?=\d)"), " divided by "))
MINUS_IN_A_SUM = re.compile(rf"(?<=\d)\s?{MINUS}\s?(?=\d)")
SPACED_MINUS = re.compile(rf"(?<=\d)\s{MINUS}\s(?=\d)")
WORKED_OUT = re.compile(rf"(?<![\w.,-])(?:{AMOUNT}\s?[-\u2212+*\u00d7\u00f7]\s?)+{AMOUNT}(?=\s?=\s?{MINUS}?\d)")
HALF = "\u00bd"
FRACTIONS = {HALF: "a half", "\u00bc": "a quarter", "\u00be": "three quarters", "\u2153": "a third", "\u2154": "two thirds"}
FRACTION = re.compile(rf"(?P<whole>\d\s?)?(?P<part>[{''.join(FRACTIONS)}])(?P<noun>\s+(?!(?:of|and|or|to|in|a|an|the|is|as|way)\b)[a-z]+)?")

WRITTEN_FRACTIONS = {"1/2": HALF, "1/4": "\u00bc", "3/4": "\u00be", "1/3": "\u2153", "2/3": "\u2154"}
WRITTEN_FRACTION = re.compile(r"(?<![\w./])(?:(?P<whole>\d) )?(?P<part>1/2|1/4|3/4|1/3|2/3)(?=\s(?:cup|teaspoon|tablespoon|pint|mile|hour|inch|litre|kilo)s?\b)")
STREET = r"(?=[,.;:!?)]|\s+[a-z]|\s*$)"
ABBREVIATIONS = (
    (re.compile(r"\be\.g\.,?(?=\s)", re.IGNORECASE), "for example"), (re.compile(r"\bi\.e\.,?(?=\s)", re.IGNORECASE), "that is"),
    (re.compile(r"\betc\.?(?=\s+[a-z]|[,;:!?)])"), "and so on"), (re.compile(r"\betc\.?(?=\s|$)"), "and so on."),
    (re.compile(r"\band and so on"), "and so on"),
    (re.compile(r"\bvs?\.(?=\s)|\bvs(?=\s)"), "versus"), (re.compile(r"\bapprox\.?(?=\s)", re.IGNORECASE), "approximately"),
    (re.compile(r"\bp\.\s?(?=\d)"), "page "), (re.compile(r"\bpp\.\s?(?=\d)"), "pages "),
    (re.compile(r"(?<=\S\s)No\.\s?(?=\d)"), "number "), (re.compile(r"(?<!\S)#(?=\d)"), "number "),
    (re.compile(rf"(?<=[A-Z][a-z]\s|[a-z]{{2}}\s)(?<!\bthe\s)(?<!\bat\s)(?<!\bin\s)(?<!\bto\s)(?<!\bof\s)St\b\.(?=\s*$)"), "Street."),
    (re.compile(rf"(?P<name>\b[A-Z][\w'\u2019]+\s)St\b(?:\.(?=[,;:!?]|\s+[a-z]))?{STREET}"), r"\g<name>Street"),
    (re.compile(r"(?P<name>\b\d+[A-Za-z]?\s+[A-Z][\w'\u2019]+\s)St\b\.?(?=\s+[A-Z])"), r"\g<name>Street"),
    (re.compile(r"\bSt\b\.?(?=\s+[A-Z][a-z])"), "Saint"),
    (re.compile(rf"(?P<name>\b[A-Z][\w'\u2019]+\s)Rd\b(?:\.(?!\s*$))?"), r"\g<name>Road"),
    (re.compile(rf"(?P<name>\b[A-Z][\w'\u2019]+\s)Ave\b(?:\.(?!\s*$))?"), r"\g<name>Avenue"),
    (re.compile(r"(?P<name>\b\d+[A-Za-z]?\s+[A-Z][\w'\u2019]+\s)Dr\b(?=[,.;:!?]|\s*$)"), r"\g<name>Drive"),
    (re.compile(r"\bDr\b\.?(?=\s+[A-Z])"), "Doctor"), (re.compile(r"\bProf\b\.?(?=\s+[A-Z])"), "Professor"),
    (re.compile(r"\b(?P<letter>[A-GJ])#(?!\w)"), r"\g<letter> sharp"), (re.compile(r"\bC\+\+(?!\w)"), "C plus plus"),
    (re.compile(r"(?<![\w.])\.NET\b"), "dot net"), (re.compile(r"\s*&\s*(?=\w)"), " and "), (re.compile(r"\bw/o\b"), "without"),
    (re.compile(r"\bw/(?=\s?\w)\s?"), "with "), (re.compile(r"(?<!\S)~\s?(?=[\d\u00a3$\u20ac])"), "about "),
    (re.compile(r"(?<!\S)<\s?(?=[\d\u00a3$\u20ac])"), "less than "), (re.compile(r"(?<!\S)>\s?(?=[\d\u00a3$\u20ac])"), "more than "),
    (re.compile(r"\u2264\s?"), "at most "), (re.compile(r"\u2265\s?"), "at least "), (re.compile(r"\s*(?:\u2192|(?<=\s)->(?=\s))\s*"), ", then "),
)
EMAIL = re.compile(r"(?<![\w.+-])[\w+-]+(?:\.[\w+-]+)*@[\w-]+(?:\.[\w-]+)+\b")
BARE_DOMAIN = re.compile(r"(?<![\w.@/-])(?:[a-z0-9-]+\.)+(?:com|org|net|co\.uk|org\.uk|ac\.uk|gov\.uk|uk|io|eu)\b(?![\w@/-]|\.\w)", re.IGNORECASE)


def number_words(number: int) -> str:
    if number < len(UP_TO_NINETEEN):
        return UP_TO_NINETEEN[number]
    tens, ones = divmod(number, 10)
    return f"{TENS[tens]} {UP_TO_NINETEEN[ones]}" if ones else TENS[tens]


def digit_words(digits: str) -> str:
    return " ".join(SAID_DIGITS[int(digit)] for digit in digits if digit.isdecimal())


def ordinal(number: int) -> str:
    ending = "th" if number % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{ending}"


def is_one(amount: str) -> bool:
    return amount == "1"


def as_number(amount: str) -> float:
    return float(amount.replace(",", ""))


def is_describing(text: str, start: int, end: int) -> bool:
    return bool(ARTICLE.search(text[max(0, start - WORDS_BEFORE_CHARS):start]) and DESCRIBES.match(text, end))


def rate_words(rate: str | None) -> str:
    if not rate:
        return ""
    per = rate[1:].lower()
    per = RATES.get(per, per)
    return f" {'an' if per == 'hour' else 'a'} {per}"


def said_money(found: re.Match) -> str:
    one, many, one_part, parts = CURRENCIES[found["sign"]]
    amount, scale, text = found["amount"], found["scale"], found.string
    minus = "minus " if found["minus"] or found["minus_after"] else ""
    if is_describing(text, found.start(), found.end()):
        many, parts = one, one_part if found["sign"] != "\u00a3" else parts
    if scale:
        return f"{minus}{amount} {SCALES.get(scale.lower(), scale.lower())} {many}{rate_words(found['rate'])}"
    whole, _, part = amount.partition(".")
    if len(part) != 2:
        said = f"{amount} {one if is_one(amount) else many}"
    elif int(part) == 0:
        said = f"{whole} {one if is_one(whole) else many}"
    elif as_number(whole) == 0:
        said = f"{int(part)} {one_part if int(part) == 1 else parts}"
    elif int(part) < 10:
        said = f"{whole} {one if is_one(whole) else many} {int(part)} {one_part if int(part) == 1 else parts}"
    else:
        said = f"{whole} {one if is_one(whole) else many} {part}"
    return f"{minus}{said}{rate_words(found['rate'])}"


def said_money_range(found: re.Match) -> str:
    low, high = found["low"] + (found["low_scale"] or ""), found["high"] + (found["high_scale"] or "")
    if found["second"] not in (None, found["sign"]):
        return found[0]
    if found["low_scale"] or "." in found["low"] or "." in found["high"]:
        return f"{found['sign']}{low} to {found['sign']}{high}"
    return f"{low} to {found['sign']}{high}" if as_number(found["low"]) < as_number(found["high"]) else found[0]


def said_pence(found: re.Match) -> str:
    return f"{found['amount']} {'penny' if is_one(found['amount']) else 'pence'}"


def said_unit(found: re.Match) -> str:
    one, many = UNITS[found["unit"]] if found["unit"] else SPACED_UNITS[found["spaced"]]
    singular = is_one(found["amount"]) or is_describing(found.string, found.start(), found.end())
    before_a_letter = " " if found.string[found.end():found.end() + 1].isalpha() else ""
    return f"{found['amount']} {one if singular else many}{before_a_letter}"


def half_day_word(half: str) -> str:
    return f"{half[0].lower()}m"


def said_clock(found: re.Match) -> str:
    written, minute = found["hour"], int(found["minute"])
    hour, half = int(written), found["half"]
    seconds = found.groupdict().get("second")
    after = f" and {int(seconds)} seconds" if seconds and int(seconds) else ""
    ends = "." if half and half.endswith(".") and not found.string[found.end():].strip() else ""
    if hour > NOON and half:
        return found[0]
    if minute == 0 and not after:
        if hour == 0 or (hour == NOON and half and half[0] in "aA"):
            return f"midnight{ends}"
        if hour == NOON and half:
            return f"midday{ends}"
    if half:
        said_half = half_day_word(half)
    elif hour >= NOON + 1:
        said_half = "pm"
    else:
        said_half = "am" if written.startswith("0") else ""
    said_hour = number_words(hour % NOON or NOON)
    minutes = f" {'oh ' if minute < 10 else ''}{number_words(minute)}" if minute else "" if said_half else " o'clock"
    return f"{said_hour}{minutes}{' ' + said_half if said_half else ''}{after}{ends}"


def said_bare_hour(found: re.Match) -> str:
    ends = "." if found["half"].endswith(".") and not found.string[found.end():].strip() else ""
    return f"{found['hour']} {half_day_word(found['half'])}{ends}"


def month_name(written: str) -> str:
    return next(month for month in MONTHS if month[:3] == written[:3])


def date_words(day: int, month: str, year: str | None, weekday: str | None = None) -> str:
    named = next((full for full in WEEKDAYS if weekday and full[:3] == weekday[:3]), "")
    return f"{named + ' ' if named else ''}the {ordinal(day)} of {month}{' ' + year if year else ''}"


def said_date(found: re.Match) -> str:
    return date_words(int(found["day"]), month_name(found["month"]), found["year"], found["weekday"])


def said_iso_date(found: re.Match) -> str:
    return date_words(int(found["day"]), MONTHS[int(found["month"]) - 1], found["year"])


def said_number_date(found: re.Match) -> str:
    day, month = int(found["first"]), int(found["second"])
    if month > len(MONTHS):
        day, month = month, day
    return date_words(day, MONTHS[month - 1], found["year"]) if month <= len(MONTHS) else found[0]


def said_day_range(found: re.Match) -> str:
    first, last = int(found["day"]), int(found["last"])
    if first >= last:
        return found[0]
    return f"the {ordinal(first)} to {date_words(last, month_name(found['month']), found['year'])}"


def said_power(found: re.Match) -> str:
    return f"{found['base']} to the power of {found['braced'] or found['bracketed'] or found['bare']}"


def said_power_of_ten(found: re.Match) -> str:
    return f"10 to the power of {found['exponent'].translate(WRITTEN_LARGE)}"


def said_phone(found: re.Match) -> str:
    written = found[0].replace("(0)", "")
    groups = [digit_words(group) for group in re.split(r"[^\d+]+", written) if group]
    return ("plus " if written.startswith("+") else "") + ", ".join(groups)


def said_short_phone(found: re.Match) -> str:
    return found["asked"] + " or ".join(", ".join(map(digit_words, number.split())) for number in found["number"].split(" or "))


def said_help_line(found: re.Match) -> str:
    return ", ".join(map(digit_words, found[0].split()))


def said_address(found: re.Match) -> str:
    numbers = found[0].split(":")[0].split(".")
    if any(int(number) > 255 for number in numbers):
        return found[0]
    return " dot ".join(numbers) + (f" port {found['port']}" if found["port"] else "")


def said_version(found: re.Match) -> str:
    number = found["number"]
    if not found["named"] and not found["v"] and number.count(".") < 2:
        return found[0]
    named = found["named"] or ("version " if found["v"] else "")
    return named + number.replace(".", " point ")


def are_years(low: str, high: str) -> bool:
    if not (low.isdigit() and high.isdigit() and MIDDLE_AGES_END <= int(low) < LAST_YEAR):
        return False
    if len(high) == 2:
        return int(high) > max(int(low[2:]), len(MONTHS))
    return int(low) < int(high) < LAST_YEAR


def starts_with_a_spare_zero(number: str) -> bool:
    return number.startswith("0") and number[1:2].isdigit()


@functools.lru_cache(maxsize=2)
def places_of(words: re.Pattern, text: str) -> tuple[int, ...]:
    return tuple(found.start() for found in words.finditer(text))


def is_near(words: re.Pattern, text: str, place: int) -> bool:
    return any(abs(place - other) <= NEAR_CHARS for other in places_of(words, text))


def said_range(found: re.Match) -> str:
    text, low, high = found.string, found["low"], found["high"]
    before, is_counted = text[max(0, found.start() - WORDS_BEFORE_CHARS):found.start()], IS_COUNTED.match(text, found.end())
    is_rising = as_number(low) < as_number(high) and (is_counted or IS_A_SPAN.search(before))
    is_no_range = (not (is_rising or are_years(low, high)) or found["minus"] or starts_with_a_spare_zero(low) or starts_with_a_spare_zero(high)
                   or AFTER_A_NUMBER.search(before) or LIKE_A_PHONE_NUMBER.fullmatch(f"{low}-{high}")
                   or (A_CODE_BEFORE.search(before) if is_counted else
                       ONE_NUMBERED_THING.search(before) or is_near(NOT_NEAR_A_RANGE, text, found.start())))
    return found[0] if is_no_range else f"{low} to {high}"


def said_fraction(found: re.Match) -> str:
    part, noun = FRACTIONS[found["part"]], (found["noun"] or "").strip()
    if found["whole"]:
        return f"{found['whole'].strip()} and {part}{' ' + noun if noun else ''}"
    if not noun:
        return part
    article = "an" if noun[0] in "aeiou" or noun.startswith("hour") else "a"
    return f"half {article} {noun}" if found["part"] == HALF else f"{part} of {article} {noun}"


def dotted(name: str) -> str:
    return name.replace(".", " dot ")


def said_email(found: re.Match) -> str:
    name, _, host = found[0].partition("@")
    return f"{dotted(name)} at {dotted(host)}"


def with_said_sums(text: str) -> str:
    if "=" not in text or not SUM.search(text):
        return text
    text = SPACED_MINUS.sub(" minus ", WORKED_OUT.sub(lambda found: MINUS_IN_A_SUM.sub(" minus ", found[0]), text))
    for sign, said in SUM_SIGNS:
        text = sign.sub(said, text)
    return text


A_DIGIT = re.compile(r"\d")
MONTH_CAPITALS = "JFMASOND"
A_DASH = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
A_CURRENCY = "".join(CURRENCIES)
SHORT_FORM = re.compile(r"(?=[^\sa-zA-Z\d,;:!?]|[epivawEIVANSRDP])(?:[&#~<>\u2264\u2265\u2192]|\bw/|\+\+|\.NET\b|\b(?:pp?\.|No\.|(?:(?i:e\.g|i\.e|etc|vs?|approx)|St|Rd|Ave|Dr|Prof)\b))")
POWER_STEPS = (("^", POWER, said_power), ("\u207b" + SMALL_DIGITS, POWER_OF_TEN, said_power_of_ten))
FRACTION_STEPS = (("/", WRITTEN_FRACTION, lambda found: (found["whole"] or "") + WRITTEN_FRACTIONS[found["part"]]),)
NAME_STEPS = (("@", EMAIL, said_email), (".", BARE_DOMAIN, lambda found: dotted(found[0])))
NUMBER_STEPS = (
    ("", PHONE, said_phone), (".", IP_ADDRESS, said_address), ("-", ISO_DATE, said_iso_date), ("/", NUMBER_DATE, said_number_date),
)
MONTH_STEPS = ((A_DASH, DAY_RANGE, said_day_range), (MONTH_CAPITALS, DAY_MONTH, said_date), (MONTH_CAPITALS, MONTH_DAY, said_date))
AMOUNT_STEPS = (
    (A_DASH, TIME_RANGE, r"\g<first> to "), (":", CLOCK, said_clock), (".", DOTTED_CLOCK, said_clock), ("mM", BARE_HOUR, said_bare_hour),
    (A_DASH, MONEY_RANGE, said_money_range), (A_CURRENCY, MONEY, said_money), ("p", PENCE, said_pence), (".", VERSION, said_version),
    (A_DASH, RANGE_AFTER_MINUS, r"minus \g<low> to minus \g<high>"), (A_DASH, RANGE, said_range), (A_DASH, NEGATIVE, "minus "),
    ("", UNIT, said_unit), ("%", PERCENT, " percent"),
)
SIGN_STEPS = (("".join(FRACTIONS), FRACTION, said_fraction),)
SHORT_PHONE_STEPS = (("", SHORT_PHONE, said_short_phone), ("", HELP_LINE, said_help_line))
WORD_STEPS = (*POWER_STEPS, *NAME_STEPS, *SIGN_STEPS)
FEW_DIGITS, SOME_DIGITS, MANY_DIGITS = 2, 3, 4
AFTER_NAMES = (*MONTH_STEPS, *AMOUNT_STEPS, *SIGN_STEPS)
BEFORE_NUMBERS = (*POWER_STEPS, *FRACTION_STEPS, *NAME_STEPS)
STEPS_BY_DIGITS = {1: (*BEFORE_NUMBERS, *AFTER_NAMES), FEW_DIGITS: (*BEFORE_NUMBERS, *AFTER_NAMES),
                   SOME_DIGITS: (*BEFORE_NUMBERS, *SHORT_PHONE_STEPS, *AFTER_NAMES),
                   MANY_DIGITS: (*BEFORE_NUMBERS, *NUMBER_STEPS, *SHORT_PHONE_STEPS, *AFTER_NAMES)}
SHORT_FORM_STEPS = tuple(("", pattern, said) for pattern, said in ABBREVIATIONS)


def after_steps(text: str, steps) -> str:
    present = set(text.rstrip("."))
    for signs, pattern, said in steps:
        if not signs or not present.isdisjoint(signs):
            text, changes = pattern.subn(said, text)
            present = set(text.rstrip(".")) if changes else present
    return text


def steps_for(digits: int) -> tuple:
    if not digits:
        return WORD_STEPS
    return STEPS_BY_DIGITS[min(digits, MANY_DIGITS)]


def in_words(sentence: str) -> str:
    text = unicodedata.normalize("NFC", sentence)
    if "=" in text:
        text = with_said_sums(after_steps(text, POWER_STEPS))
    text = after_steps(text, steps_for(len(A_DIGIT.findall(text))))
    if SHORT_FORM.search(text):
        text = after_steps(text, SHORT_FORM_STEPS)
    return " ".join(text.split())
