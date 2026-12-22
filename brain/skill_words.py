import re
from dataclasses import dataclass

import plain_requests
import private_saves

LONGEST_REQUEST_CHARS = 300
TOPICS = {
    "train": "trains? railway rail", "bus": "bus(?:es)? coach(?:es)?", "flight": "flights? planes?", "ferry": "ferr(?:y|ies)",
    "route": "routes? directions journeys?", "traffic": "traffic roadworks", "time": "times? timetables? hours", "date": "dates? days?",
    "ticket": "tickets?", "hotel": "hotels? hostels?", "holiday": "holidays? trips? getaways?", "restaurant": "restaurants? cafes? pubs?",
    "recipe": "recipes?", "ingredient": "ingredients?", "meal": "meals? dinners? lunch(?:es)? breakfasts?", "price": "prices? costs? cheapest",
    "deal": "deals? offers? discounts?", "weather": "weather forecasts?", "news": "news headlines?", "article": "articles? blogs?",
    "film": "films? movies? cinema", "book": "books? novels?", "music": "songs? albums? music", "game": "games?",
    "match": "match(?:es)? fixtures?", "score": "scores? results?", "gig": "gigs? concerts?", "museum": "museums? galler(?:y|ies)",
    "event": "events? festivals?", "exam": "exams?", "course": "courses? modules?", "homework": "homework coursework assignments?",
    "revision": "revision", "meeting": "meetings?", "agenda": "agendas?", "project": "projects?", "server": "servers? homelab",
    "backup": "backups?", "status": "status", "website": "websites? sites? pages?", "picture": "pictures? photos? images?",
    "video": "videos?", "invoice": "invoices? bills?", "budget": "budgets? spending", "rate": "rates? currency", "plant": "plants? flowers?",
    "garden": "gardens? gardening", "exercise": "exercises? workouts?", "walk": "walks? hikes?", "pet": "pets? dogs? cats?",
    "car": "cars?", "bike": "bikes?", "paint": "paint", "furniture": "furniture", "part": "parts?", "present": "presents? gifts?",
    "party": "part(?:y|ies)", "bin": "bins? recycling", "delivery": "deliver(?:y|ies)", "shop": "shops? stores?", "fact": "facts?",
    "definition": "definitions? meanings?", "history": "history", "science": "science", "review": "reviews? ratings?", "idea": "ideas?",
    "guide": "guides? tutorials? instructions", "quantity": "how much how many amounts? quantit(?:y|ies)", "measurement": "measurements? sizes?",
    "document": "documents? pdfs? files?", "spreadsheet": "spreadsheets?", "calendar": "calendar diary", "deadline": "deadlines?",
    "email": "e-?mails? inbox", "shopping list": r"shopping\ list groceries", "to-do list": r"to-?do\ list",
    "reading list": r"reading\ list",
}
MANY_WORDS = {"quantity": r"how (?:much|many)|amounts?|quantit(?:y|ies)"}
TOPIC_SHAPES = {topic: re.compile(rf"\b(?:{MANY_WORDS.get(topic) or '|'.join(re.split(r'(?<!\\) ', words))})\b", re.IGNORECASE)
                for topic, words in TOPICS.items()}
NEEDS_ITS_OWN_STEP = frozenset({"weather", "email", "calendar", "spreadsheet", "shopping list", "to-do list", "reading list", "server", "deadline"})
GENERAL_TOPICS = frozenset({
    "time", "date", "price", "deal", "rate", "quantity", "measurement", "status", "fact", "idea", "guide", "review", "definition", "history",
    "score", "part", "article", "event", "shop", "project", "website", "picture", "video", "document"})
FEWEST_GENERAL_TOPICS = 2
MOST_EXTRA_TOPICS = 2
TOPICS_THAT_MAY_LACK_ONE = 3
SHOWN_KINDS = {"keep": "note", "add to list": "list", "add task": "task", "add reading": "reading list", "add deadline": "deadline",
               "add card": "revision card", "add event": "calendar", "make file": "document", "convert": "file", "remind": "reminder"}
KINDS_OF_LIST = {"add to list": frozenset({"shopping list", "to-do list"})}
ONLY_WITH_ITS_OWN_WORDS = {"add event": re.compile(r"\b(?:calendar|diary|appointments?|meetings?|events?)\b", re.IGNORECASE),
                           "remind": re.compile(r"\b(?:remind\w*|alarms?|timers?|schedule\w*|every|each|daily|weekly|hourly|later)\b", re.IGNORECASE)}
PART_OF_MAKING_A_FILE = {"convert": re.compile(r"\b(?:convert|turn|change|export|compress|resize)\b", re.IGNORECASE),
                         "send file": re.compile(r"\b(?:send|share|attach|forward|post)\b", re.IGNORECASE),
                         "keep": re.compile(r"\b(?:notes?|jot|remember|memory|record)\b", re.IGNORECASE)}
OTHER_JOBS = ("forget", "remove note", "tick off list", "clear list", "end task", "end deadline", "mark card", "move event",
              "cancel event", "cancel", "in background", "watch", "briefing", "tidy inbox", "pause job", "resume job", "drop job",
              "notify", "email", "to the drive", "share", "send file", "send picture", "screenshot", "recording", "snapshot",
              "server power", "switch model", "ask model", "undo", "wake pc", "voice note", "play")
LOOKING = re.compile(
    r"\b(?:look (?:up|for|into|at|through)|find|search|check|get|see|fetch|research|compare|read|summari[sz]e|sum up|work out|calculate|"
    r"count|convert|show|tell me|give me|pick|choose|gather|collect|browse|dig up|go through|pull up|grab|what(?:'s| is| are|ever)?|"
    r"which|when|where|how (?:much|many|long|far))\b", re.IGNORECASE)
TURNED_AROUND = re.compile(r"\b(?:\w+n't|dont|not|never|without|instead of|rather than|no need|stop|undo|except|if|unless|whenever)\b", re.IGNORECASE)
ONLY_A_QUESTION = re.compile(
    r"^\W*(?:arty\W+)?(?:why|who|whose|how (?!much|many|long|far)|should|shall|is|are|was|were|am|did|does|do|has|have|had|what if|what happens|"
    r"when (?:did|do|does|should)|where (?:did|do|does|should)|which \w+ (?:did|do|does)|what (?:did|do|does))\b"
    r"|\bhow (?:do|does|did|can|could|would|should|to|you|i)\b|\b(?:what|which|when|where|why) (?:did|do) (?:you|i|we)\b", re.IGNORECASE)
ALREADY_HAPPENED = re.compile(
    r"\b(?:i|you|we|he|she|they|arty)(?:'ve|'d| have| had| has)?(?: (?:just|already|once|never))? "
    r"(?:looked|found|saved|searched|checked|added|put|made|wrote|noted|sent|compared|read)\b(?! (?:up )?(?:to|a|the)\b.{0,40}\bfor me\b)",
    re.IGNORECASE)
NO_SKILL_DOES_THIS = re.compile(
    r"\b(?:order|buy|pay|purchase|book (?:a|an|the|me|us|it|my)|text (?:it|them|him|her|this|that|me|us|my)|message|call|ring|post|tweet|publish|"
    r"turn|switch|run|launch|install|open|close|lock|unlock|start|delete|remove|cancel|send|e-?mail|forward|reply|upload|restart|reboot|"
    r"play|stream|print|click|type|log in|sign (?:in|up)|move|rename|share)\b(?! (?:hours|times)\b)", re.IGNORECASE)
MADE_UP_WRITING = re.compile(
    r"\b(?:poems?|stor(?:y|ies)|lyrics|jokes?|essays?|limericks?|haikus?|riddles?|scenes?|dialogues?|pretend|imagine|role-?play|translate|"
    r"code|scripts?|programs?|functions?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Asked:
    kinds: frozenset
    topics: tuple


def topics_in(text: str) -> tuple[str, ...]:
    found = {topic: shape.search(text) for topic, shape in TOPIC_SHAPES.items()}
    return tuple(sorted((topic for topic, place in found.items() if place), key=lambda topic: (found[topic].start(), topic)))


def is_a_job_to_do(said: str) -> bool:
    text = plain_requests.tidied(said)
    if not text or len(text) > LONGEST_REQUEST_CHARS:
        return False
    own = plain_requests.own_words(text)
    turned_away = (TURNED_AROUND, ONLY_A_QUESTION, ALREADY_HAPPENED, NO_SKILL_DOES_THIS, MADE_UP_WRITING)
    return bool(LOOKING.search(own)) and not any(shape.search(own) for shape in turned_away)


def asks_for_kind(said: str, kind: str) -> bool:
    own_words = ONLY_WITH_ITS_OWN_WORDS.get(kind)
    if own_words and not own_words.search(plain_requests.own_words(plain_requests.tidied(said))):
        return False
    return bool(plain_requests.request_words(said, (kind,)))


def asked_in(said: str) -> Asked | None:
    if not is_a_job_to_do(said):
        return None
    kinds = frozenset(kind for kind in (*SHOWN_KINDS, *OTHER_JOBS) if asks_for_kind(said, kind))
    own = plain_requests.own_words(plain_requests.tidied(said))
    if "make file" in kinds:
        kinds -= {kind for kind, wording in PART_OF_MAKING_A_FILE.items() if not wording.search(own)}
    return Asked(kinds, topics_in(own))


def kinds_of(tools) -> frozenset:
    return frozenset(kind for tool in tools for kind in private_saves.RUNS_WHEN_ASKED.get(tool, ()))


def where_it_goes(kinds: frozenset) -> frozenset:
    return frozenset(SHOWN_KINDS[kind] for kind in kinds if kind in SHOWN_KINDS).union(*(KINDS_OF_LIST.get(kind, ()) for kind in kinds))


def has_the_same_subject(saved: frozenset, topics: frozenset, destinations: frozenset) -> bool:
    if not saved:
        return not topics
    missing, extra = saved - topics, topics - saved
    about = (saved & topics) - destinations
    is_only_general = about <= GENERAL_TOPICS
    if is_only_general and len(about) < FEWEST_GENERAL_TOPICS:
        return False
    may_lack = 1 if len(saved) >= TOPICS_THAT_MAY_LACK_ONE and not is_only_general else 0
    return len(missing) <= may_lack and len(extra) <= MOST_EXTRA_TOPICS and not (missing | extra) & NEEDS_ITS_OWN_STEP


def fits(asked: Asked, tools, topics) -> bool:
    own_kinds = kinds_of(tools)
    asks_for_every_change = all(asked.kinds & set(private_saves.RUNS_WHEN_ASKED[tool]) for tool in tools
                                if tool in private_saves.RUNS_WHEN_ASKED)
    has_the_subject = has_the_same_subject(frozenset(topics), frozenset(asked.topics), where_it_goes(own_kinds))
    return asks_for_every_change and not asked.kinds - own_kinds and has_the_subject
