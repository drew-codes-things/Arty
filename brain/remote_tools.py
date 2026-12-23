import re

import question_kinds

from world_names import CITIES, COUNTRIES, REGIONS, one_of

SEARCH = "research__web_search"
PAGE_READERS = ("fetch__fetch", "read_web_page")
SUMS = "calculate"
UNITS = "convert_units"
MONEY = "convert_currency"
DATES = "date_maths"
CLOCK = "clock_maths"
PLACE_TIME = "place_time"
ALLOWED = (SEARCH, *PAGE_READERS, SUMS, UNITS, MONEY, DATES, CLOCK, PLACE_TIME, "date_facts", "currency_facts",
           "time__get_current_time", "time__convert_time")
MEASURED_FACTS = frozenset({UNITS, DATES})
MOST_OFFERED = 4
MOST_ROUNDS = 6
MOST_CALLS_A_STEP = 4
MOST_FOLLOW_UP_WORDS = 6
SCANNED_CHARS = 2000

UNIT_WORDS = """mm cm m km millimetres millimeters centimetres centimeters metres meters kilometres kilometers inch inches foot feet
    yard yards mile miles mph kph g kg mg gram grams kilos kilograms ounce ounces oz lb lbs pound pounds stone tonnes tons ml litre
    litres liter liters pint pints gallon gallons cup cups celsius fahrenheit kelvin degrees kb mb gb tb kib mib gib tib bytes acres
    hectares""".split()
MONEY_WORDS = """dollar dollars euro euros pound pounds quid sterling yen francs rupees yuan won zloty krona krone usd gbp eur jpy
    chf cad aud inr cny""".split()
DAY_WORDS = """day days week weeks fortnight month months year years date today tomorrow yesterday monday tuesday wednesday thursday
    friday saturday sunday january february march april may june july august september october november december jan feb mar apr jun
    jul aug sep sept oct nov dec christmas easter halloween weekday next last first second third fourth""".split()
CLOCK_WORDS = "am pm hour hours minute minutes seconds clock noon midnight time zone timezone difference now local".split()
SUM_WORDS = """plus minus times multiplied divided percent per cent square root squared cubed half twice double third quarter total
    sum average split between each tip vat discount one two three four five six seven eight nine ten eleven twelve hundred thousand
    million""".split()
ASKING_WORDS = """a an the and or of in on at to from by for with into as is are was will would it that this what what's whats how many
    much long until till since before after ago be do does did if i my me we you can could please arty hey hi ok okay calculate work
    out convert add subtract tell which when there s i'm same exactly people ways""".split()
RECKONING_WORDS = frozenset([*UNIT_WORDS, *MONEY_WORDS, *DAY_WORDS, *CLOCK_WORDS, *SUM_WORDS, *ASKING_WORDS])
WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)?")
PLACE = re.compile(rf"\b{one_of(CITIES, COUNTRIES, REGIONS)}(?!\w)", re.IGNORECASE)


def turned_into(words: list[str]) -> str:
    return rf"\b(?:in|into|to|as|how many)\s+(?:{'|'.join(words)})\b"


ASKS_FOR_UNITS = re.compile(turned_into(UNIT_WORDS), re.IGNORECASE)
ASKS_FOR_MONEY = re.compile(rf"{turned_into(MONEY_WORDS)}|\bexchange rate\b", re.IGNORECASE)
ASKS_FOR_A_DATE = re.compile(
    r"\bhow (?:many|long)\b.{0,20}\b(?:until|till|to go|since|between)\b|\bhow many (?:days|weeks|months)\b|\b(?:what|which) (?:day|date)\b|"
    r"\b(?:the|today's) date\b|\b\d+ (?:days|weeks|months|years) (?:from|after|before|ago)\b|\bin \d+ (?:days|weeks|months)\b", re.IGNORECASE)
ASKS_FOR_A_CLOCK_TIME = re.compile(
    r"\b\d{1,2}[:.][0-5]\d\b.*\b(?:hours?|minutes?|mins?)\b|\b(?:hours?|minutes?|mins?)\b.*\b\d{1,2}[:.][0-5]\d\b|"
    r"\b(?:hours?|minutes?|mins?) (?:after|before|from now)\b", re.IGNORECASE)
ASKS_FOR_THE_TIME_SOMEWHERE = re.compile(r"\btime (?:is it|zone|difference|now)\b|\btime\b.{0,20}\bin\b|\btimezone\b", re.IGNORECASE)
KINDS = ((SUMS, question_kinds.is_a_sum), (UNITS, ASKS_FOR_UNITS.search), (MONEY, ASKS_FOR_MONEY.search),
         (DATES, lambda said: ASKS_FOR_A_DATE.search(said) or question_kinds.is_date_work(said)),
         (CLOCK, ASKS_FOR_A_CLOCK_TIME.search), (PLACE_TIME, ASKS_FOR_THE_TIME_SOMEWHERE.search))


def is_allowed(name) -> bool:
    return name in ALLOWED


def reckoning_tools(said: str) -> list[str]:
    return [name for name, is_asked_for in KINDS if is_asked_for(said)]


def asks_for_a_fact_about_a_place(said: str, reckoning: list[str]) -> bool:
    return bool(PLACE.search(said)) and not MEASURED_FACTS.isdisjoint(reckoning)


def is_only_reckoning(said: str) -> bool:
    return all(word in RECKONING_WORDS for word in WORD.findall(PLACE.sub(" ", said).lower().replace("\u2019", "'")))


def with_what_it_follows(said: str, before: str) -> str:
    is_a_follow_up = len(said.split()) <= MOST_FOLLOW_UP_WORDS and not reckoning_tools(said)
    return f"{before}\n{said}" if is_a_follow_up else said


def fitting(said: str, before: str = "") -> list[str]:
    asked = with_what_it_follows(said[:SCANNED_CHARS], before[:SCANNED_CHARS])
    reckoning = reckoning_tools(asked)
    needs_no_search = reckoning and is_only_reckoning(asked) and not asks_for_a_fact_about_a_place(asked, reckoning)
    return reckoning if needs_no_search else [SEARCH, *PAGE_READERS, *reckoning]


def picked(tools: list[dict], said: str, before: str = "") -> list[dict]:
    by_name = {tool["function"]["name"]: tool for tool in tools}
    readers = [name for name in PAGE_READERS if name in by_name]
    wanted = [name for name in fitting(said, before) if name in by_name and name not in readers[1:]]
    return [by_name[name] for name in wanted[:MOST_OFFERED]]
