import re
import time

import case_scrub
import coach_store
import connections
import memory_evidence
import memory_facts
import memory_recall
import memory_text
import mood_notes
import persona_guard
import persona_settings
import secret_scrub

from api_support import ApiError
from settings import HOMELAB_NAMES, PUBLIC_URL

KIND = "arty-persona"
VERSION = 1
FILE_NAME = "arty-persona-{day}.json"
TITLE = "Arty persona, {day}"
DAY = "%Y-%m-%d"
MOOD_NOTES = "mood_notes"
COACH_RULES = "coach_rules"
RULES_UNREADABLE = "Your rules for the conversation can't be read right now, so nothing was exported."
MAX_PERSONA_CHARS = 8000
MAX_TITLE_CHARS = 60
MAX_NAME_CHARS = 60
MAX_FACT_CHARS = 300
MOST_NAMES = 500
MOST_FACTS = 2000
MOST_FACT_CHARS = 150_000
PERSONA_TOO_LONG = f"your persona text is longer than {MAX_PERSONA_CHARS} characters, the most a persona file can hold"
READ_FIRST = "Read the file before you give it to anyone: it holds your persona text as you wrote it."
WITH_MEMORY = ("This file holds what Arty remembers about you and the people around you, in plain words. Anyone who gets it can "
               "read all of it, and you can't take it back. Only keep it for yourself or give it to someone you'd tell all this.")
HANDLE = re.compile(r"(?<![\w@.])@\w{2,}")
HOME_PATH = re.compile(r"(?:/home/|/Users/|/srv/|/root/|[A-Za-z]:\\Users\\)[^\s\"',;]*")
MASK = secret_scrub.MASK
IMPORTED_ENDING = re.compile(r" \(imported(?: \d+)?\)$")


CODE_WORDS = (r"\b(?:codes?|combinations?|combo|lockers?|key ?safe|keypad|safe|alarm|account|membership|passport|licen[cs]e|serial|"
              r"registration|number ?plate|national insurance|insurance|policy|reference|student|nhs|login|sign-?in|entry ?phone)\b")
CODE_LIKE = r"(?<!\w)(?=\w*\d(?:[\w -]?\d|\w*\d))[\w-]*(?:[ -]\d+)*"
CODE = re.compile(rf"({CODE_WORDS}[^.!?\n\d]{{0,30}}?)({CODE_LIKE})", re.IGNORECASE)
NAMED_CODE = re.compile(r"\b(?:alarm|door|gate|entry|safe|lock|locker|unlock|access|security|bike|garage|key ?safe|building|sim|puk|recovery|"
                        r"backup|verification|burglar)(?: \w+)? (?:codes?|combinations?|combo|number)\b", re.IGNORECASE)
LONG_NUMBER = re.compile(r"(?<![\w.,])\d(?:[ -]?\d){3,}(?![\w])")
YEAR = re.compile(r"(?:19|20)\d\d")


def holds_a_code(text: str) -> bool:
    has_long_number = any(not YEAR.fullmatch(number) for number in LONG_NUMBER.findall(text))
    return has_long_number or bool(CODE.search(text) or NAMED_CODE.search(text))


def masked_if_changed(replacer):
    return lambda match: match.group(0) if replacer(match) == match.group(0) else MASK


PRIVATE_SHAPES = (
    (persona_guard.LINK, MASK), (CODE, rf"\g<1>{MASK}"), (HANDLE, MASK), (HOME_PATH, MASK), (case_scrub.LONG_TOKEN, MASK),
    (case_scrub.CARD_CANDIDATE, masked_if_changed(case_scrub.card_replaced)), (case_scrub.STREET, MASK),
    (case_scrub.LOWER_STREET, MASK), (case_scrub.POSTCODE, MASK),
    (case_scrub.PHONE_CANDIDATE, masked_if_changed(case_scrub.phone_replaced)),
)


def home_names() -> re.Pattern | None:
    hosts = [*HOMELAB_NAMES, *connections.own_app_hosts(), connections.host_of(PUBLIC_URL)]
    return case_scrub.whole_words([host for host in hosts if host])


def masks_in(text: str) -> int:
    return text.count(MASK)


class Cleaner:
    def __init__(self):
        self.home = home_names()
        self.hidden = 0

    def text(self, written: str) -> str:
        kept = secret_scrub.scrubbed_for_sharing(persona_guard.without_invisible(written.replace("\t", " ")))
        for shape, replacement in PRIVATE_SHAPES:
            kept = shape.sub(replacement, kept)
        if self.home is not None:
            kept = self.home.sub(MASK, kept)
        self.hidden += max(0, masks_in(kept) - masks_in(written))
        return kept


def leaves_home(records: dict, entity: dict, fact: str) -> bool:
    record = memory_evidence.of(records, entity["name"], fact)
    is_another_persons = record is not None and record["source"] == memory_evidence.OTHER_PERSON
    return not is_another_persons and not memory_evidence.is_imported(records, entity["name"], fact, entity["type"])


def own_name(entity: dict) -> str:
    return IMPORTED_ENDING.sub("", entity["name"]) if entity["type"] == memory_recall.IMPORTED_TYPE else entity["name"]


def own_facts(snapshot: list[dict]) -> list[tuple[str, str]]:
    records = memory_evidence.loaded()
    return [(own_name(entity), fact) for entity in snapshot for fact in entity["facts"]
            if fact.strip() and leaves_home(records, entity, fact)]


def shared_memory(snapshot: list[dict], cleaner: Cleaner) -> tuple[list[dict], int]:
    grouped: dict[str, list[str]] = {}
    left_out, facts, characters = 0, 0, 0
    for name, fact in own_facts(snapshot):
        if memory_facts.SECRET_PATTERN.search(f"{name} {fact}") or holds_a_code(f"{name} {fact}"):
            cleaner.hidden += 1
            continue
        kept_name, kept_fact = (" ".join(cleaner.text(text).split()) for text in (name, fact))
        fits = 0 < len(kept_name) <= MAX_NAME_CHARS and 0 < len(kept_fact) <= MAX_FACT_CHARS
        full = (facts >= MOST_FACTS or characters + len(kept_fact) > MOST_FACT_CHARS
                or kept_name not in grouped and len(grouped) >= MOST_NAMES)
        if not fits or full:
            left_out += 1
            continue
        grouped.setdefault(kept_name, []).append(kept_fact)
        facts, characters = facts + 1, characters + len(kept_fact)
    return [{"name": name, "facts": list(dict.fromkeys(facts))} for name, facts in grouped.items()], left_out


def shared_rules(cleaner: Cleaner) -> list[dict]:
    try:
        return [{**rule, "rule": cleaner.text(rule["rule"])} for rule in coach_store.exported()]
    except coach_store.UnreadableRules as error:
        raise ApiError(503, RULES_UNREADABLE) from error


def exported(call, with_memory: bool, now: float | None = None) -> dict:
    config = connections.own_config()
    cleaner = Cleaner()
    persona = persona_guard.tidied(cleaner.text(config.get("persona") or ""))
    if len(persona) > MAX_PERSONA_CHARS:
        raise ApiError(409, PERSONA_TOO_LONG)
    day = time.strftime(DAY, time.localtime(now or time.time()))
    file = {"kind": KIND, "version": VERSION, "name": TITLE.format(day=day), "made": day, "persona": persona,
            "settings": persona_settings.shared_values(config)}
    left_out = 0
    if with_memory:
        file["memory"], left_out = shared_memory(memory_text.current_graph(call)[0], cleaner)
        if moods := mood_notes.exported():
            file[MOOD_NOTES] = moods
        if rules := shared_rules(cleaner):
            file[COACH_RULES] = rules
    return {"file": file, "filename": FILE_NAME.format(day=day), "hidden": cleaner.hidden, "left_out": left_out,
            "warning": WITH_MEMORY if with_memory else READ_FIRST, "would_be_refused": persona_guard.problems(persona)}
