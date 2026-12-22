import re

import email_watch
import everyday_words
import greetings
import plain_requests
import public_question
import question_kinds
import quick_first
import shortcuts

from reply_rules import REMIND_REQUEST
from steering import rule_applies, with_plain_quotes
from world_names import CITIES, COUNTRIES, REGIONS, one_of

MOST_WORDS = 14
CALENDAR_TOOLS = ("calendar_events",)
WEATHER_TOOLS = ("weather",)
EMAIL_TOOLS = ("workspace__gmail_unread",)
REMINDER_TOOLS = ("list_scheduled",)
LIST_TOOLS = ("list_show",)
SERVER_TOOLS = ("homelab__pufferpanel_servers", "homelab__proxmox_status", "homelab__service_status")
SUM_TOOLS = ("currency_facts",)
LIST_REQUESTS = ("add to list", "tick off list", "clear list")
FILE_REQUESTS = ("read document", "get file", "convert")

OPENING = re.compile(r"^(?:(?:hey|hi|ok|okay|please|arty|(?:can|could|would) you|now)[\s,]+)+", re.IGNORECASE)
THANKS = re.compile(r"\W*(?:(?:ok|okay|great|lovely|perfect|brilliant)\W+)?(?:thanks|thank you|cheers|ta)(?: (?:so much|very much|a lot|mate))?"
                    r"(?:\W+arty)?\W*", re.IGNORECASE)
ONE_SENTENCE = re.compile(r"[^.?!;:\n]+[.?!]*")
UNITS = "one two three four five six seven eight nine"
UNIT = rf"(?:{'|'.join(UNITS.split())})"
TENS = r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
HOUR = rf"(?:(?:[01]?\d|2[0-3])(?:[:.][0-5]\d)?|{UNIT}|ten|eleven|twelve)"
HALF_OF_THE_DAY = r"(?: ?(?:am|pm)| o'clock)"
CLOCK_TIME = (rf"(?:(?:half|(?:a )?quarter|ten|five|{TENS}|[0-5]?\d) (?:past|to) {HOUR}{HALF_OF_THE_DAY}?|{HOUR}{HALF_OF_THE_DAY}|"
              rf"(?:[01]?\d|2[0-3]):[0-5]\d|(?:at|by|before|after|until|till) {HOUR})")
HOW_MANY = rf"(?:\d{{1,3}}|{TENS}(?:[ -]{UNIT})?|{UNIT}|ten|eleven|twelve|fifteen|half an?|an?)"
DURATION = rf"{HOW_MANY} (?:minutes?|hours?|days?|weeks?)"
ORDINAL = r"\d{1,2}(?:st|nd|rd|th)"
ANY_NUMBER = rf"(?:\d|(?:{UNIT}|{TENS}|ten|eleven|twelve|fifteen|hundred|thousand)\b)"
TIME = re.compile(rf"(?<![\w.:,-])(?:{DURATION}|{CLOCK_TIME}|{ORDINAL})(?![\w:-]|[.,]\d|\s+{ANY_NUMBER})", re.IGNORECASE)
CALLS_A_NUMBER = re.compile(rf"\b(?:call|ring|text|phone|dial|message)\b\W+{ANY_NUMBER}", re.IGNORECASE)
AMOUNT = re.compile(r"[\u00a3$\u20ac]?\d+(?:,\d{3})*(?:\.\d+)?%?|[-+*/x\u00d7\u00f7=]")
LEADING_AMOUNT = re.compile(r"[\u00a3$\u20ac(]?\d")
NUMBERS_IN_A_ROW = re.compile(rf"\d\s+\d|\b{UNIT}\s+{UNIT}\b", re.IGNORECASE)
IS_ABOUT_THEMSELVES = re.compile(
    r"(?<!\bdo )(?<!\bdid )(?<!\bwill )(?<!\bhave )(?<!\bam )(?<!\bif )(?<!\bwere )(?<!\bcan )\bi\b|"
    r"(?<!\bshow )(?<!\btell )(?<!\bgive )(?<!\bremind )(?<!\bwake )(?<!\bfor )\bme\b(?! (?:my|the|an?)\b)|"
    r"^(?:remind|wake)\b.*\bfor me\b|^remind\b.*\bwake\b|^wake me\W*$", re.IGNORECASE)
ASKS_WHAT_IT_IS = re.compile(r"(?:tell me )?what(?:'?s| is| are) (?:an?\b.*|\w+\W*)", re.IGNORECASE)
A_CHORE = re.compile(r"\bdo (?:the |my )?(?:laundry|homework|dishes|recycling|shopping)\b|"
                     r"\btake (?:the |my |back )*(?:library )?(?:books?|parcel|bins?|recycling)(?: (?:back|out))?\b", re.IGNORECASE)
IN_A_PLACE = re.compile(rf"\b(?:in|for) (?:the )?{one_of(CITIES, COUNTRIES, REGIONS)}(?!\w)", re.IGNORECASE)
LEAVES_OR_LEAVES_UNSAID = re.compile(r"\bget (?:out|away|off|in|on|this|that|it|there)\b|\bto (?:do|end) (?:this|that|it)\b|\bto (?:go|leave)\b|"
                                     r"\bto be outside\b", re.IGNORECASE)
SAYS_THEY_DO = re.compile(r"(?<!\bdo )(?<!\bdid )(?<!\bcan )(?<!\bcould )(?<!\bshould )\bi\b", re.IGNORECASE)
ASKS_FIRST = frozenset("""what what's whats when is are will do does have has any how how's which show tell check look see give
    get read list find add put set remind wake open summarise summarize convert turn take tick cross remove clear search""".split())

SHARED = frozenset("""a an the my me i for please arty now what what's whats is are do does have has got any there show tell
    check look at see give get on in of and if to anything""".split())
DAYS = frozenset("""today tomorrow tonight this next week weekend month morning afternoon evening later day days monday tuesday
    wednesday thursday friday saturday sunday""".split())
SMALL_NUMBERS = frozenset("""one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty
    sixty seventy eighty ninety hundred thousand million half quarter third""".split())
CLOCK = frozenset("hour noon every daily".split())
WEATHER = SHARED | DAYS | frozenset("""weather forecast rain raining rainy snow snowing snowy sunny windy cold hot warm wet dry
    temperature umbrella coat jacket like outside going be need it will how how's""".split())
CALENDAR = SHARED | DAYS | CLOCK | frozenset("""calendar diary schedule appointment appointments meeting meetings event events
    busy free plans planned coming look looking how how's when first add put dentist haircut lunch dinner""".split())
EMAIL = SHARED | DAYS | frozenset("""email emails e-mail e-mails inbox mail new unread important urgent read latest recent
    summarise summarize""".split())
REMINDER = SHARED | DAYS | CLOCK | frozenset("""remind reminder reminders set timer timers alarm alarms wake list which when
    call ring buy milk bread eggs bin bins out put washing plumber feed cat dog water plants shopping parcel post email meeting
    add""".split())
ITEMS = """milk bread eggs butter cheese tea coffee sugar flour bananas apples potatoes onions carrots tomatoes rice pasta beans soup
    chicken fish cereal juice biscuits"""
HOW_MANY_ITEMS = re.compile(rf"\b(?:\d{{1,2}}|{UNIT}|ten|twelve) (?=(?:{'|'.join(ITEMS.split())})\b)", re.IGNORECASE)
SHOPPING = SHARED | frozenset(ITEMS.split()) | frozenset("""list lists shopping to-do todo add put take off remove tick cross clear
    from read some more""".split())
STATE_OF_THE_SERVERS = re.compile(r"\b(?:my|up|down|running|working|online|uptime|status|ok|okay|doing)\b", re.IGNORECASE)
SERVERS = SHARED | frozenset("""server servers minecraft game proxmox homelab container containers vm vms status service
    services website websites up down running working online uptime all how how's doing""".split())
LOOK_BACK = SHARED | DAYS | frozenset("""up did we were talk talked talking chat chatted chatting about yesterday last time
    earlier""".split())
FILES = SHARED | frozenset("""file files document documents pdf pdfs spreadsheet spreadsheets slides presentation report invoice
    folder open read find summarise summarize convert turn into word docx xlsx csv png jpg this that it latest last new""".split())
SUM = SMALL_NUMBERS | frozenset("""what what's whats is are the of a an and plus minus times multiplied divided by over percent
    per cent square root squared cubed in into to convert how many much please calculate miles kilometres km metres feet inches cm
    mm litres pints gallons celsius fahrenheit degrees seconds minutes hours dollars euros yen quid pounds sterling usd gbp eur""".split())


def only_words_of(said: str, known: frozenset, also: frozenset = frozenset()) -> bool:
    words = [word.strip(",.?!") for word in said.lower().split()]
    return all(not word or word in known or everyday_words.is_in(word, also) for word in words)


def only_a_sum(said: str) -> bool:
    return not NUMBERS_IN_A_ROW.search(said) and only_words_of(
        " ".join(word for word in said.split() if not AMOUNT.fullmatch(word.strip(",.?!()"))), SUM)


def without_times(said: str) -> str:
    return said if CALLS_A_NUMBER.search(said) else TIME.sub("", said)


def looks_up(config: dict, said: str, tools: tuple) -> bool:
    return any(rule.get("tool") in tools and rule_applies(rule, said) for rule in config.get("lookups") or [])


def asks_for_any(said: str, kinds: tuple) -> bool:
    return any(plain_requests.asks_for(said, kind) for kind in kinds)


def is_about_the_past(_config: dict, said: str) -> bool:
    return bool(shortcuts.TALKED_ABOUT.search(said)) and only_words_of(said, LOOK_BACK)


def is_about_email(config: dict, said: str) -> bool:
    is_asked = email_watch.is_request(said) or email_watch.is_unread_request(said) or looks_up(config, said, EMAIL_TOOLS)
    return is_asked and only_words_of(said, EMAIL)


def is_about_the_weather(config: dict, said: str) -> bool:
    is_asked = shortcuts.WEATHER_QUESTION.search(said) or looks_up(config, said, WEATHER_TOOLS)
    return bool(is_asked) and only_words_of(without_times(IN_A_PLACE.sub("", said)), WEATHER)


def is_about_reminders(config: dict, said: str) -> bool:
    is_asked = REMIND_REQUEST.search(said) or asks_for_any(said, ("remind",)) or looks_up(config, said, REMINDER_TOOLS)
    return bool(is_asked) and only_words_of(without_times(A_CHORE.sub("", said)), REMINDER, everyday_words.TO_REMEMBER)


def is_about_a_list(config: dict, said: str) -> bool:
    is_asked = asks_for_any(said, LIST_REQUESTS) or looks_up(config, said, LIST_TOOLS)
    return is_asked and only_words_of(HOW_MANY_ITEMS.sub("", said), SHOPPING, everyday_words.TO_REMEMBER)


def is_about_the_calendar(config: dict, said: str) -> bool:
    is_asked = asks_for_any(said, ("add event",)) or looks_up(config, said, CALENDAR_TOOLS)
    return is_asked and only_words_of(without_times(said), CALENDAR, everyday_words.TO_REMEMBER)


def is_about_the_servers(config: dict, said: str) -> bool:
    return looks_up(config, said, SERVER_TOOLS) and bool(STATE_OF_THE_SERVERS.search(said)) and only_words_of(said, SERVERS)


def is_about_a_file(_config: dict, said: str) -> bool:
    return asks_for_any(said, FILE_REQUESTS) and only_words_of(said, FILES)


KINDS = ((quick_first.LOOK_BACK_LINE, is_about_the_past), (quick_first.EMAIL_LINE, is_about_email),
         (quick_first.WEATHER_LINE, is_about_the_weather), (quick_first.REMINDERS_LINE, is_about_reminders),
         (quick_first.LISTS_LINE, is_about_a_list), (quick_first.CALENDAR_LINE, is_about_the_calendar),
         (quick_first.SERVERS_LINE, is_about_the_servers), (quick_first.FILE_LINE, is_about_a_file))


def starts_with(said: str, first_words: frozenset) -> bool:
    words = said.lower().split()
    return bool(words) and words[0].strip(",") in first_words


def request_in(text: str) -> str:
    return OPENING.sub("", " ".join(with_plain_quotes(text).split()))


def is_one_short_sentence(said: str) -> bool:
    return bool(ONE_SENTENCE.fullmatch(re.sub(r"(?<=\d)[.:](?=\d)", "", said))) and len(said.split()) <= MOST_WORDS


def fixed_line(config: dict, text: str) -> str:
    said = request_in(text)
    if not is_one_short_sentence(said) or IS_ABOUT_THEMSELVES.search(said):
        return ""
    is_asked = question_kinds.is_a_sum(said) or looks_up(config, said, SUM_TOOLS)
    if is_asked and only_a_sum(said) and (starts_with(said, ASKS_FIRST) or LEADING_AMOUNT.match(said)):
        return quick_first.SUM_LINE
    if not starts_with(said, ASKS_FIRST) or ASKS_WHAT_IT_IS.fullmatch(said):
        return ""
    return next((line for line, is_asked_for in KINDS if is_asked_for(config, said)), "")


def is_a_plain_question(text: str) -> bool:
    clauses = public_question.clauses_in(text)
    if len(clauses) == 1 and not public_question.is_from_someone_else(text) and (asked := public_question.asked_in(clauses[0])):
        return everyday_words.is_about_everyday_things(asked.words)
    said = request_in(text)
    if not is_one_short_sentence(said) or public_question.is_from_someone_else(text) or SAYS_THEY_DO.search(said):
        return False
    return everyday_words.is_a_home_or_clock_request(said) or everyday_words.is_an_everyday_question(said)


def is_a_courtesy(text: str) -> bool:
    return greetings.is_bare_greeting(text) or bool(THANKS.fullmatch(text))


def is_ordinary(config: dict, text: str) -> bool:
    if LEAVES_OR_LEAVES_UNSAID.search(text):
        return False
    return is_a_courtesy(text) or bool(fixed_line(config, text)) or is_a_plain_question(text)
