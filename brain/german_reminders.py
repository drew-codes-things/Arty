import re

import spoken_time
from reminder_words import ReminderAsk

NUMBERS = {
    "eins": 1, "ein": 1, "zwei": 2, "drei": 3, "vier": 4, "f\u00fcnf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11,
    "zw\u00f6lf": 12, "f\u00fcnfzehn": 15, "zwanzig": 20, "f\u00fcnfundzwanzig": 25, "drei\u00dfig": 30, "dreissig": 30, "vierzig": 40,
    "f\u00fcnfundvierzig": 45, "f\u00fcnfzig": 50, "sechzig": 60, "neunzig": 90}
MONTHS = "januar|februar|m\u00e4rz|april|mai|juni|juli|august|september|oktober|november|dezember"
ENGLISH_MONTHS = spoken_time.MONTHS.split("|")[:len(MONTHS.split("|"))]
WEEKDAY = "(?:mon|diens|donners|frei|sams|sonn)tag|mittwoch|sonnabend"
PART = "morgens|fr\u00fch|vormittags?|mittags?|nachmittags?|abends?|nachts?"
NUMBER = rf"(?:\d{{1,3}}|{'|'.join(NUMBERS)})"
HOUR = rf"(?:{NUMBER}|mitternacht)"
SIZE_OF_A_GAP = (rf"(?:einer halben stunde|(?:einer )?(?:drei)?viertelstunde|(?:andert|einein|zweiein)halb stunden|"
                 rf"(?:einer|einem|{NUMBER}) (?:sekunden?|minuten?|min|stunden?|tag|tagen|wochen?)(?: und {NUMBER} (?:minuten?|min))?)")
CLOCK = (rf"(?:halb {HOUR}|(?:viertel|{NUMBER}(?: minuten)?) (?:vor|nach) {HOUR}|\d{{1,2}}[:.]\d\d(?: uhr)?|{HOUR} uhr(?: {NUMBER})?|"
         rf"(?<=um ){HOUR}|(?<=gegen ){HOUR}|(?<=auf ){HOUR})")
DAY = (rf"(?:\u00fcbermorgen|heute|morgen|t\u00e4glich|werktags|jeden (?:tag|morgen|nachmittag|abend|{WEEKDAY})|"
       rf"(?:(?:am|n\u00e4chsten|kommenden|diesen) )?(?:{WEEKDAY})(?:s|abend|nachmittag|vormittag|morgen)?|"
       rf"am \d{{1,2}}\.(?: ?(?:{MONTHS})| ?\d{{1,2}}\.)?)")
PIECE = rf"(?:in {SIZE_OF_A_GAP}|{DAY}|(?:um |gegen |auf )?{CLOCK}|(?:am )?(?:{PART}))(?![\w%])"
TIME = rf"(?<![\w.]){PIECE}(?:,? {PIECE}){{0,4}}"
FILLER = "(?:bitte|doch|mal|nochmal|noch|einfach|kurz|dann|auch)"
GREETING = r"(?:hey|hi|hallo|arty|bitte|danke)"
START = rf"\A\s*(?:{GREETING}\b[\s,.!]*){{0,6}}"
ENDS = rf"(?:[\s,.!]*\b(?:vielen dank|{GREETING})\b)*[\s,.!]*\Z"
IMPERATIVE = r"erinn(?:ere?|re) (?:mich|uns)\b"
SET = r"(?:stelle?|setze?|mache?|erstelle?|starte|start(?= (?:(?:mir|uns|bitte|mal) )*(?:einen?|den|'?nen?)\b))"
NEEDS = r"(?:ich brauche|wir brauchen)"
ASKS_FOR = rf"(?:{SET}(?: (?:mir|uns))?|{NEEDS})"
A_REMINDER = r"(?:eine|'?ne) erinnerung\b"
WORD_OF_A_TIME = (rf"(?:\d{{1,3}}(?:[:.]\d\d|\.(?: ?\d{{1,2}}\.)?)?|(?:{'|'.join(NUMBERS)}|{MONTHS}|{PART})|(?:{WEEKDAY})(?:s|abend|nachmittag|vormittag|morgen)?|"
                  r"um|gegen|auf|in|am|vor|nach|heute|morgen|\u00fcbermorgen|t\u00e4glich|werktags|jeden|n\u00e4chsten|kommenden|diesen|"
                  r"uhr|mitternacht|halb|(?:drei)?viertel(?:stunde)?|eine[rm]|halben|(?:andert|einein|zweiein)halb|sekunden?|minuten?|min|stunden?(?: und(?= \w+ min))?|tag|tagen|wochen?)(?![\w%])")
WHEN = rf"(?:{WORD_OF_A_TIME}(?:,? {WORD_OF_A_TIME}){{0,14}})"
GAP = rf"(?:,? {FILLER})*,? "
NO_THING = rf"(?:(?:nicht|und|oder|{FILLER})\b|{WORD_OF_A_TIME})"
WORD = rf"(?!{NO_THING})[^\W\d_][\w'&/-]*"
THING = rf"(?=(?-i:[A-Z\u00c4\u00d6\u00dc])){WORD}"
DESCRIBED = r"(?-i:[a-z\u00e4\u00f6\u00fc\u00df]+e[nrsm]?|\d+) (?-i:(?=[A-Z\u00c4\u00d6\u00dc]))"
WHOSE = rf"(?:(?:der|die|das|den|dem|(?:ein|mein|dein|sein|ihr|unser|euer|eur)(?:e[nrsm]?)?) (?:{DESCRIBED})?)"
WITH_ITS_ARTICLE = rf"(?:{WHOSE}|(?:frau|herrn?|tante|onkel|oma|opa|dr\.) ){WORD}"
WHERE = rf"(?:(?:mit|bei|f\u00fcr|in|auf|aus|\u00fcber|von) (?:{WITH_ITS_ARTICLE}|{THING})|(?:beim|zum|zur|im|vom) (?:{DESCRIBED})?{WORD})"
AT_SOMEONES = rf"(?: beim {THING})?"
A_THING = rf"(?:{WITH_ITS_ARTICLE}{AT_SOMEONES}(?: und {WITH_ITS_ARTICLE})?|{THING}{AT_SOMEONES}(?: und {THING})?)"
PARTS_OF_A_DEED = rf"(?:(?:{WHERE}|(?:{WHOSE})?{WORD}) ){{0,4}}"
TO_DO = r"(?:zu [^\W\d_]{1,30}n|[^\W\d_]{2,12}zu[^\W\d_]{1,30}n)"
A_DEED = (rf"(?:(?:daran,? )?dass (?:ich|wir) (?:{WHEN} )?{PARTS_OF_A_DEED}[^\W\d_]+n (?:muss|m\u00fcssen|soll|sollen|sollte|sollten)|"
          rf"(?:daran)(?:,|:)? (?:{WHEN} )?{PARTS_OF_A_DEED}{TO_DO})")
A_TASK = rf"(?:(?:ans?|f\u00fcr) {A_THING}|{A_DEED})"
AT_A_TIME = rf"(?:(?:(?:f\u00fcr|auf) )?{WHEN})"
THE_REMINDER = rf"{A_REMINDER}(?:{GAP}{AT_A_TIME})?(?:{GAP}{A_TASK}(?: {AT_A_TIME})?|: ?{A_THING})"
REMINDS = (rf"(?:(?:{WHEN} (?:{FILLER} )*)?{IMPERATIVE}(?:{GAP}{WHEN})?{GAP}{A_TASK}(?:,? {WHEN})?|"
           rf"{ASKS_FOR} (?:{FILLER} )*{THE_REMINDER})")
MINUTES_IN_BOTH_LANGUAGES = rf"(?:in )?{NUMBER} min(?:ute)?\b"
FOR_A_LENGTH = rf"(?!(?:in )?{NUMBER} min\b(?! f\u00fcr ))(?:(?:auf|f\u00fcr|von|\u00fcber|in) )?"
A_LENGTH = rf"(?:{SIZE_OF_A_GAP}|eine (?:halbe |(?:drei)?viertel)?stunde|eine minute)"
SET_A_BELL = rf"{ASKS_FOR} (?:{FILLER} )*(?:einen|den|'?nen|'?n)"
WAKES = (rf"(?:(?:{SET_A_BELL} (?:wecker|alarm){GAP}|wecker |weck(?:e|t)? (?:mich|uns){GAP})(?P<at>{AT_A_TIME})|"
         rf"(?:{SET_A_BELL} timer{GAP}|timer ){FOR_A_LENGTH}(?P<length>{A_LENGTH})(?: f\u00fcr (?P<name>{WITH_ITS_ARTICLE}))?)")
STARTS = r"(?:(?<!\w )|(?<=bitte )|(?<=arty ))"
SURELY_GERMAN = r"(?:\b(?:nicht|kein\w*|nein|nur|und|oder|doch|zum|zur|f\u00fcr|namens|stopp|schreibt)\b|(?-i:\bim [A-Z\u00c4\u00d6\u00dc]))"
A_BARE_BELL = (rf"(?:{STARTS}(?:(?:k?ein(?:en)?|den) )?(?:(?:wecker|weckruf)[:,]? {AT_A_TIME}|timer (?!{MINUTES_IN_BOTH_LANGUAGES}){FOR_A_LENGTH}{A_LENGTH}(?![\w%]))|"
               rf"\btimer (?:(?:auf|f\u00fcr|von|\u00fcber|in) )?{A_LENGTH}(?![\w%])(?=[\s\S]{{0,100}}?{SURELY_GERMAN})|"
               rf"\b(?:sage?|gib) (?:mir|uns) (?:{FILLER} )*{TIME} bescheid\b)")
A_GERMAN_TIME = rf"(?:f\u00fcr |auf )?(?!{MINUTES_IN_BOTH_LANGUAGES}|\d{{1,2}}[:.]\d\d(?! uhr))(?:{PIECE}|{A_LENGTH}(?![\w%]))"
ANY_TIME = rf"(?:{PIECE}|\bf\u00fcr {NUMBER}\b|\b{A_LENGTH}(?![\w%]))"
WANTS = r"(?:brauchen?|br\u00e4uchten?|ben\u00f6tigen?|m\u00f6chten?|will|wollen|muss|m\u00fcssen|h\u00e4tten?)"


def an_order_to(verb: str, asked: str, infinitive: str, done: str, bell: str) -> str:
    line, us = r"[^!?\n]{0,100}?", r"\b(?:mich|uns)\b"
    sets = rf"(?:{SET}|(?:stell|setz|mach|erstell|starte)s?t du)"
    a_new_bell = rf"\b(?:eine?n?|'?ne|'?nen|'?n|{NUMBER}) (?:\w+ )?{bell}\b"
    a_german_bell = rf"\b(?:k?eine?n?|'?nen?) (?:\w+ )?{bell}\b"
    is_no_statement = rf"(?!{line}\b(?:haben?|hat|war|ist)\b)"
    is_wished = (rf"\b(?:ich|wir) {WANTS} (?={line}{ANY_TIME}){line}(?:{a_german_bell}|\b{done} werden\b)|"
                 rf"{STARTS}\b\w+ (?:sie )?(?={line}{ANY_TIME})(?:(?:mir|uns) )?(?:{FILLER} )*(?:(?:f\u00fcr )?{TIME} )?(?!ein ){a_german_bell}|"
                 rf"\bkann ich {line}{a_german_bell}{line}\bhaben\b|\b{bell} soll {line}{PIECE}|\bsoll {line}{PIECE} {a_german_bell}|\bstarte? (?:{FILLER} )*den {bell}\b")
    is_named_first = (rf"{STARTS}\b(?:(?:noch|k?eine?n?|neue[nr]?|kurze[nr]?) )*{bell}(?: (?:bitte|\w+en))?[:,]? (?:ans?\b{line} )?{A_GERMAN_TIME}{is_no_statement}|"
                      rf"{STARTS}{A_GERMAN_TIME}(?:,? {PIECE})*(?: {FILLER})*(?: eine?n?)? {bell}\b{is_no_statement}|{STARTS}\b{NUMBER}-minuten-{bell}\b")
    is_left_to_do = (rf"{us} {line}\bzu {infinitive}\b|\blass {us}{line}\b(?:{infinitive}|nicht vergessen)\b|\bbitte (?:{us} )?{infinitive}\b|"
                     rf"{STARTS}\b(?:(?:mich|uns|bitte) )*{TIME} (?:(?:mich|uns|{FILLER}) )*(?:(?:ans?|daran)\b{line}\b)?{infinitive}\b")
    return (rf"(?:(?<!\bich )\b(?:{verb}|{asked} du|{infinitive} sie) (?:{FILLER} )?{us}|"
            rf"(?<!\bich )\b{sets} (?!ich\b)(?:{line}{a_new_bell}|(?={line}{ANY_TIME}){line}\b{bell}\b)|{STARTS}\b{bell} (?:bitte )?(?:(?:um|auf|f\u00fcr) |(?:in )?{NUMBER} (?:minuten|stunden?)\b)|"
            rf"\b(?:(?:kannst|k\u00f6nntest|w\u00fcrdest|magst|willst) du|(?:k\u00f6nnen|k\u00f6nnten|w\u00fcrden) sie|du (?:sollst|musst|kannst|darfst)|sie sollen) {line}"
            rf"(?:{us}{line}\b{infinitive}\b|\b{bell}\b{line}\b(?:stellen|setzen|machen|erstellen|starten|einrichten)\b)|"
            rf"\bdass du {us}{line}\b(?:{asked}|{infinitive})\b|{is_wished}|{is_named_first}|{is_left_to_do})")


REMINDER = an_order_to(r"(?:erinn(?:ere?|re)|e[erin]{4,8}[er])", "erinnerst", "erinnern", "erinnert", "erinnerung")
ORDER = rf"(?:{REMINDER}|{an_order_to('weck(?:e|t)?', 'weckst', '(?:auf)?wecken', '(?:auf)?geweckt', '(?:wecker|weckruf|alarm|timer)')}|{A_BARE_BELL})"
SHORT_TIMER = rf"\A\s*(?:(?:{GREETING}|ok|okay|also|super)\b[\s,.!:]*){{0,6}}timer {WHEN}(?:,? (?:bitte|danke|arty)\b)*[\s.!?;]*\Z"

RUNNING_BELL = re.compile(rf"\b{SET} den (?:alarm|timer)\b", re.IGNORECASE)
NAMES_A_REMINDER = re.compile(REMINDER, re.IGNORECASE)
NAMES_AN_ORDER = re.compile(ORDER, re.IGNORECASE)
PLAIN_REMINDER = re.compile(rf"{START}(?P<asked>{REMINDS}){ENDS}", re.IGNORECASE)
PLAIN_ALARM = re.compile(rf"{START}{WAKES}{ENDS}", re.IGNORECASE)
TIMES = re.compile(TIME, re.IGNORECASE)
LEADING_TIME = re.compile(rf"(?:(?:f\u00fcr|auf) )?(?P<time>{TIME})", re.IGNORECASE)
WHO_IS_ASKED = re.compile(rf"\b(?:{IMPERATIVE}|{ASKS_FOR}\b|{A_REMINDER})", re.IGNORECASE)
FILLERS = re.compile(rf"[\s,]*(?:{FILLER}\b[\s,]*)*", re.IGNORECASE)
OPENS_THE_TASK = re.compile(r"(?P<to_do>daran\b[\s,:]*(?:dass (?:ich|wir) )?|dass (?:ich|wir) )|ans? |f\u00fcr |: ?", re.IGNORECASE)
ARTICLE = re.compile(r"\A(?:den|die|das) (?=\w+(?:\Z| (?:beim|und)\b))", re.IGNORECASE)
HAS_TO = re.compile(r" (?:muss|m\u00fcssen|soll|sollen|sollte|sollten)\Z", re.IGNORECASE)
TO_BEFORE_THE_VERB = re.compile(r"\bzu (?=\w+en\Z)|(?<=\b(?:ab|an))zu(?=\w+en\Z)|(?<=\b(?:auf|aus|ein|mit|vor|weg|her))zu(?=\w+en\Z)|(?<=\b(?:raus|rein))zu(?=\w+en\Z)|(?<=\b(?:runter|zur\u00fcck))zu(?=\w+en\Z)", re.IGNORECASE)
ANOTHER_TIME = re.compile(rf"{TIME}|\b(?:vor|nach|um|gegen) {HOUR}\b|[ ,]{WHEN}\Z", re.IGNORECASE)
NOT_THE_REMINDERS_TIME = re.compile(r"\b(?:vor|nach)\Z", re.IGNORECASE)
HALVES = {"anderthalb": 90, "eineinhalb": 90, "zweieinhalb": 150}
A_DAY_AND_ITS_PART = rf"\b({WEEKDAY}|\u00fcbermorgen) ?"


def written_month(found: re.Match) -> str:
    month = int(found[2])
    return f"on {found[1]} {ENGLISH_MONTHS[month - 1]}" if 1 <= month <= len(ENGLISH_MONTHS) else found[0]


SAID_PLAINLY = tuple((re.compile(pattern, re.IGNORECASE), plain) for pattern, plain in (
    (rf"\b(?:{'|'.join(HALVES)}) stunden\b", lambda found: f"{HALVES[found[0].split()[0].lower()]} minuten"),
    (rf"\b(?:{'|'.join(NUMBERS)})\b", lambda found: str(NUMBERS[found[0].lower()])),
    (r"\bin (?:einer )?dreiviertelstunde\b", "in 45 minutes"), (r"\bin viertelstunde\b", "in 15 minutes"),
    (r"(?<=stunde) und |(?<=stunden) und ", " and "), (r"\bmin\b", "minuten"), (r"\bsekunden?\b", "seconds"),
    (r"\b(\d{1,2})(?: minuten)? vor (?=\d|mitternacht)", r"\1 minutes to "), (r"\b(\d{1,2})(?: minuten)? nach (?=\d|mitternacht)", r"\1 minutes past "),
    (r"\bam (\d{1,2})\. ?(\d{1,2})\.", written_month), (r"\bam (\d{1,2})\.(?= (?:um|gegen) |\Z)", r"on the \1th"),
    (r"\bauf (?=\d|halb |viertel )", "um "), (r"\bmitternacht\b", "midnight"), (r"\bum (?=midnight)", "at "), (r"\b(?:um )?12(?: uhr)? mittags\b|\b(?:am )?mittags?\b", "at noon"),
    (r"\bjeden morgen\b", "every morning"), (r"\bjeden nachmittag\b", "every afternoon"), (r"\bjeden abend\b", "every evening"),
    (r"\bwerktags\b", "every weekday"), (rf"\b({WEEKDAY})s\b", r"jeden \1"), (rf"\b(?:kommenden|diesen) (?={WEEKDAY})", ""),
    (rf"{A_DAY_AND_ITS_PART}(?:morgen|vormittag|fr\u00fch)\b", r"\1 in the morning"), (rf"{A_DAY_AND_ITS_PART}nachmittag\b", r"\1 in the afternoon"),
    (rf"{A_DAY_AND_ITS_PART}abend\b", r"\1 in the evening"), (r"\b(?:am vormittag|vormittags)\b", "in the morning"), (r"\bnachts\b", "at night")))


def tidied(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.replace("\u2019", "'").strip().splitlines())


def time_in_english(when: str) -> str:
    import offered_times
    text = " ".join(when.split())
    for german, plain in SAID_PLAINLY:
        text = german.sub(plain, text)
    return offered_times.in_english(text).strip()


def when_in_english(when: str) -> str:
    said = TIMES.fullmatch(when.strip())
    english = time_in_english(when) if said else ""
    return english if spoken_time.read(english) and not spoken_time.read(when) else when


def names_a_reminder(text: str) -> bool:
    return NAMES_A_REMINDER.search(tidied(text)) is not None


def names_an_order(text: str) -> bool:
    said = tidied(text)
    return NAMES_AN_ORDER.search(said) is not None or PLAIN_ALARM.match(said) is not None


def named(task: str, is_to_do: bool) -> str:
    said = task.strip(" ,")
    said = TO_BEFORE_THE_VERB.sub("", HAS_TO.sub("", said)) if is_to_do else ARTICLE.sub("", said)
    return f"{said[:1].upper()}{said[1:]}."


def time_at_the_end(task: str) -> re.Match | None:
    last = next((time for time in TIMES.finditer(task) if time.end() == len(task)), None)
    return None if last is None or NOT_THE_REMINDERS_TIME.search(task[:last.start()].rstrip()) else last


def tells_the_hour(when: str) -> bool:
    spoken = spoken_time.read(when)
    return spoken is not None and bool(spoken.clock or spoken.relative)


def settled(leading: str, trailing: str) -> str:
    if not leading or not trailing:
        return leading or trailing
    first, last, joined = spoken_time.read(leading), spoken_time.read(trailing), f"{leading} {trailing}"
    may_join = first and last and last.clock and not (first.relative or first.repeat or last.repeat)
    return joined if may_join and spoken_time.read(joined) else ""


def one_reminder(body: str) -> ReminderAsk | None:
    early = LEADING_TIME.match(body)
    rest = body[early.end():] if early else body
    opened = OPENS_THE_TASK.match(rest := rest[FILLERS.match(rest).end():])
    if opened is None:
        return None
    task = rest[opened.end():]
    if early is None and opened["to_do"] and (inside := LEADING_TIME.match(task)):
        early, task = inside, task[inside.end():]
    late = time_at_the_end(task)
    leading, trailing = (time_in_english(found) if found else "" for found in (early and early["time"], late and late[0]))
    when = settled(leading, trailing)
    task = task[:late.start()] if late else task
    is_read_whole = tells_the_hour(when) and not ANOTHER_TIME.search(task.rstrip(" ,"))
    return ReminderAsk(named(task, bool(opened["to_do"])), when) if is_read_whole else None


def read(text: str) -> ReminderAsk:
    asked = PLAIN_REMINDER.match(tidied(text))
    body = " ".join(WHO_IS_ASKED.sub(" ", asked["asked"]).split()) if asked else ""
    return one_reminder(body[FILLERS.match(body).end():]) or ReminderAsk(has_more=True)


def alarm_time(text: str) -> spoken_time.Spoken | None:
    asked = PLAIN_ALARM.match(tidied(text))
    if asked is None:
        return None
    length = (asked["length"] or "").replace("eine ", "einer ").replace(" halbe ", " halben ")
    time = LEADING_TIME.fullmatch(asked["at"] or "")
    when = time_in_english(f"in {length}" if length else time["time"] if time else "")
    return spoken_time.read(when) if tells_the_hour(when) else None


def needs_a_card(text: str) -> bool:
    return names_an_order(text) and read(text).parts() is None and alarm_time(text) is None


def alarm_in_english(text: str) -> str:
    spoken, is_a_timer = alarm_time(text), re.search(r"\btimer\b", text, re.IGNORECASE) is not None
    if spoken is None or is_a_timer is not bool(spoken.relative) or spoken.repeat or spoken.day not in ("", "tomorrow"):
        return text
    if is_a_timer:
        named_as = PLAIN_ALARM.match(tidied(text))["name"]
        return f"set a timer for {spoken.relative.removeprefix('in ')}{f' called {named_as}' if named_as else ''}"
    hour, minute = spoken.at() if spoken.part else (spoken.clock.hour, spoken.clock.minute)
    return f"set an alarm for {hour}:{minute:02d}{' tomorrow' if spoken.day else ''}"
