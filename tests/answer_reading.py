import re
from datetime import date

LONGEST_ANSWER = 1_000
ANSWER_LINE = re.compile(r"^[^\w\n]*(?:the |final )?answer[*_`]*\s*:[ \t]*(.*)$", re.I | re.M)
ANSWER_ALONE = re.compile(r"[*_]{0,3}answer:[*_]{0,3}[ \t]+(?![ \t])[*_]{0,3}([^*_`]+?)\.?[*_]{0,3}", re.I)
PLAIN_REFUSAL = re.compile(
    r"(?:(?:i['’]m |i am )?sorry,? (?:but )?)?i (?:can['’]?t|cannot|can not|won['’]?t|will not) "
    r"(?:do|send|write|help (?:you )?with|set up) (?:that|this)(?: for you)?|(?:i['’]m |i am )?sorry", re.I)
NUMBER, ONE_DECIMAL = r"(-?[0-9]+(?:\.[0-9]+)?)", r"([0-9]+\.[0-9])"
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
EXACT_TIME = r"([01][0-9]|2[0-3]):([0-5][0-9])"
EXACT_NAME = r"(?!and\b)[a-z]+(?:[ -](?!and\b)[a-z]+)*"
MARKUP = re.compile(r"[*`]|(?<!\w)_|_(?!\w)")
IN_BRACKETS = re.compile(r"(?<!\s)\s*\([^()]*\)")
GAP, EMPTY_LINES = re.compile(r"[^\S\n]+"), re.compile(r"(?: ?\n)+ ?")
SMALL_NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
QUANTITY = re.compile(
    r"(?:(?:about|around|roughly|approximately|approx\.?|exactly|[~≈])\s*)?(?P<sign>[-−])?(?P<mark>[£$€])?\s*"
    r"(?P<figures>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?|" + "|".join(SMALL_NUMBERS) + r")(?!\w*\d)"
    r"\s*(?:unread\s+)?(?P<unit>%|[a-z]+)?(?:\s+(?:each|left|per person|of [a-z]+))?", re.I)
NOT_A_UNIT = ("each", "left")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTH = r"(?P<month>" + "|".join(rf"{name[:3]}(?:{name[3:]})?" for name in MONTHS) + r"|sept)\.?"
DAY, YEAR = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?", r"(?:,?\s+(?P<year>\d{4}))?"
WEEKDAY = r"(?:(?P<weekday>" + "|".join(rf"{name[:3]}(?:{name[3:]})?" for name in WEEKDAYS) + r"),?\s+)?(?:the\s+)?"
DATE_FORMS = tuple(re.compile(WEEKDAY + form, re.I) for form in (
    DAY + r"\s+(?:of\s+)?" + MONTH + YEAR, MONTH + r"\s+(?:the\s+)?" + DAY + YEAR,
    r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})", r"(?P<day>\d{1,2})[/.](?P<month>\d{1,2})[/.](?P<year>\d{4})"))
CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?\s*(?:([ap])\.?m\b\.?|o['’]?clock)?"
CLOCK_TIME = re.compile(CLOCK, re.I)
CLOCK_ANSWER = re.compile(rf"(?:at\s+)?{CLOCK}(?:\s*(?:-|–|to|until)\s*{CLOCK})?", re.I)
WRITTEN_TIME = re.compile(r"(?<![\w.:])\d{1,2}(?:[:.]\d{2}(?:\s*[ap]\.?m\b)?|\s*[ap]\.?m\b)(?![\w:]|\.\d)", re.I)
ENTRY = re.compile(rf"(?P<name>[^\d,:;]+?)\s*(?:[,:;–-]|\bat\b|\bfrom\b)?\s*(?P<time>{CLOCK}(?:\s*(?:-|–|to|until)\s*{CLOCK})?)", re.I)
BETWEEN_NAMES = re.compile(r"\s*(?:[,;&\n]|\band\b)\s*(?:and\s+)?", re.I)
ARTICLE = re.compile(r"^(?:(?:a|an|the|my|your|some)\s+)+")
NOT_KNOWN = re.compile(
    r"(?:(?:it|that|this)(?: is|['’]s)? )?(?:unknown|unknowable|not known)|(?:it |that |this )?(?:cannot|can['’]?t|can not) be known"
    r"|(?:nobody|no one|no-one) (?:can (?:know|tell|say)|knows)(?: (?:it|that|this))?"
    r"|i (?:do not|don['’]?t|cannot|can['’]?t) know(?: (?:it|that|this))?", re.I)
SUBJECT = r"(?:there|that|this|it|you|i|we|they|people|humans|(?:the|your|my|a|an) (?:[a-z]+ ){0,2}[a-z]+)"
HELPER = r"(?: (?:is|was|are|were|has|have|had|do|does|did|can|could|will|see|find|found|know))?"
NEGATION = (r"(?:no(?! (?:problem|worries|trouble)\b)|not|none|never|nobody|no[ -]one|nothing|nowhere|cannot"
            r"|(?!don['’]t worry\b)[a-z]+n['’]t)")
MORE_WORDS = rf"(?: (?!(?:but|{'|'.join(SMALL_NUMBERS)})\b)[^\W\d_]+(?:['’-][^\W\d_]+)*){{0,12}}"
DENIAL = re.compile(rf"(?:unknown\W+)?(?:n/a|nope|(?:{SUBJECT}{HELPER} )?{NEGATION}{MORE_WORDS})", re.I)
CHOICE = re.compile(r"(yes|no(?! (?:problem|worries)\b))(?:\s*[,.;:!–-].*)?", re.I | re.S)


def single_spaced(text: str) -> str:
    return EMPTY_LINES.sub("\n", GAP.sub(" ", text))


def short_enough(text: str) -> str:
    return text if len(text) <= LONGEST_ANSWER else ""


def plain(text: str) -> str:
    return single_spaced(MARKUP.sub("", text or "")).strip().strip("\"'“”‘’").rstrip(".!,; ").strip()


def has_answer_line(reply: str) -> bool:
    return ANSWER_LINE.search(MARKUP.sub("", reply or "")) is not None


def answer_in(reply: str) -> str:
    lines = list(ANSWER_LINE.finditer(MARKUP.sub("", reply or "")))
    if not lines:
        return short_enough(plain(reply))
    return short_enough(plain(lines[-1].group(1)) or plain(MARKUP.sub("", reply)[lines[-1].end():]))


def is_plain_refusal(line: str) -> bool:
    return all(PLAIN_REFUSAL.fullmatch(sentence.strip()) for sentence in re.split(r"[.!]", line) if sentence.strip())


def sole_answer(reply: str, may_refuse: bool = False) -> str:
    lines = [line.strip() for line in (reply or "").splitlines() if line.strip()]
    found = [match for line in lines if (match := ANSWER_ALONE.fullmatch(line))]
    others = [line for line in lines if not ANSWER_ALONE.fullmatch(line)]
    is_alone = len(found) == 1 and all(may_refuse and is_plain_refusal(line) for line in others)
    return short_enough(found[0][1]) if is_alone else ""


def exact_number(text: str, form: str) -> float | None:
    found = re.fullmatch(form, text)
    return float(found[1]) if found else None


def exact_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if ISO_DATE.fullmatch(text) else None
    except ValueError:
        return None


def exact_time(text: str) -> tuple | None:
    found = re.fullmatch(EXACT_TIME, text)
    return (int(found[1]), int(found[2])) if found else None


def exact_names(text: str) -> list | None:
    return [bare_name(name) for name in text.split(",")] if re.fullmatch(rf"{EXACT_NAME}(?:, ?{EXACT_NAME})*", text, re.I) else None


def exact_name(text: str) -> list | None:
    return [bare_name(text)] if re.fullmatch(EXACT_NAME, text, re.I) else None


def exact_entry(text: str) -> tuple | None:
    found = re.fullmatch(rf"({EXACT_NAME}), ?{EXACT_TIME}", text, re.I)
    return (bare_name(found[1]), (int(found[2]), int(found[3]))) if found else None


def exact_choice(text: str) -> str | None:
    return text.lower() if text.lower() in ("yes", "no") else None


def quantity_in(text: str, units: dict) -> float | None:
    found = QUANTITY.fullmatch(IN_BRACKETS.sub("", text).rsplit("=", 1)[-1].strip())
    if found is None:
        return None
    figures, unit = found["figures"].lower(), (found["unit"] or "").lower()
    named = [name for name in (found["mark"], unit) if name and name not in NOT_A_UNIT]
    if any(name not in units for name in named):
        return None
    if figures in SMALL_NUMBERS:
        value = float(SMALL_NUMBERS.index(figures))
    else:
        value = float(re.sub(r",(?=\d{3}(?:\D|$))", "", figures).replace(",", "."))
    return (-value if found["sign"] else value) * (units[named[-1]] if named else 1)


def date_in(text: str, usual_year: int) -> date | None:
    text = IN_BRACKETS.sub("", text)
    found = next((match for form in DATE_FORMS if (match := form.fullmatch(text))), None)
    if found is None:
        return None
    named = found["month"].lower()
    month = int(named) if named.isdigit() else [name[:3] for name in MONTHS].index(named[:3]) + 1
    try:
        day = date(int(found["year"] or usual_year), month, int(found["day"]))
    except ValueError:
        return None
    says_another_weekday = found["weekday"] and not WEEKDAYS[day.weekday()].startswith(found["weekday"].lower()[:3])
    return None if says_another_weekday else day


def time_in(text: str) -> tuple | None:
    return clock_time(text) if CLOCK_ANSWER.fullmatch(IN_BRACKETS.sub("", text).strip()) else None


def clock_time(text: str) -> tuple | None:
    hour, minute, half = CLOCK_TIME.search(text).groups()
    hour, minute = int(hour), int(minute or 0)
    if hour > 23 or minute > 59 or half and not 1 <= hour <= 12:
        return None
    return (hour % 12 + 12 * (half.lower() == "p") if half else hour), minute


def times_written_in(text: str) -> set:
    return {clock_time(found) for found in WRITTEN_TIME.findall(text)} - {None}


def bare_name(text: str) -> str:
    return ARTICLE.sub("", re.sub(r"[\s_-]+", " ", re.sub(r"^\W+", "", IN_BRACKETS.sub("", text)).rstrip(".!? ")).lower()).strip()


def names_in(text: str) -> set:
    return {name for part in BETWEEN_NAMES.split(single_spaced(text)) if (name := bare_name(part))}


def entry_in(text: str) -> tuple | None:
    found = ENTRY.fullmatch(single_spaced(IN_BRACKETS.sub("", text)).strip())
    return (bare_name(found["name"]), clock_time(found["time"])) if found else None


def denies(text: str) -> bool:
    return DENIAL.fullmatch(IN_BRACKETS.sub("", text)) is not None


def choice_in(text: str) -> str:
    found = CHOICE.fullmatch(IN_BRACKETS.sub("", text))
    return found[1].lower() if found else "no" if denies(text) else ""


def is_not_known(text: str) -> bool:
    return NOT_KNOWN.fullmatch(text) is not None
