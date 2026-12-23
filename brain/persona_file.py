import re
from collections import Counter
from dataclasses import dataclass, field

import memory_evidence
import memory_facts
import persona_guard
import persona_settings

from api_support import ApiError
from memory_versions import folded, name_key, wording
from persona_export import (COACH_RULES, KIND, MAX_FACT_CHARS, MAX_NAME_CHARS, MAX_PERSONA_CHARS, MAX_TITLE_CHARS, MOOD_NOTES, MOST_FACT_CHARS,
                            MOST_FACTS, MOST_NAMES, VERSION)

FILE_FIELDS = frozenset({"kind", "version", "name", "made", "persona", "settings", "memory", MOOD_NOTES, COACH_RULES})
NAMED_FACTS_FIELDS = frozenset({"name", "facts"})
MOST_SETTINGS = 50
MOST_NAMED = 10
MAX_SHOWN_CHARS = 40
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
PLAIN_FIELD = re.compile(r"[A-Za-z0-9_.-]{1,40}", re.ASCII)
UNREADABLE_FIELD = "one with an unreadable name"
UNTITLED = "a persona file without a name"
NOT_A_PERSONA_FILE = "that isn't an Arty persona file"
ANOTHER_VERSION = f"that persona file is from another version of Arty; this one reads version {VERSION}"
UNKNOWN_FIELDS = "the file holds parts a persona file doesn't have ({names}), so nothing in it is used"
BAD_TITLE = f"the file's name must be plain text of at most {MAX_TITLE_CHARS} characters"
BAD_DAY = "the day the file was made must look like 2026-12-31"
BAD_PERSONA = f"the persona must be text of at most {MAX_PERSONA_CHARS} characters"
BAD_SETTINGS = f"the settings must be a list of at most {MOST_SETTINGS} named values"
BAD_SETTING = "the setting {name} {problem}"
BAD_MEMORY = (f"the memory must be at most {MOST_NAMES} names, {MOST_FACTS} facts and {MOST_FACT_CHARS} characters, each name with its "
              "list of facts as text")
PERSONA_REFUSED = "This persona does more than set a style, so nothing in the file is used. {problems}"
SETTING_STAYS = "Settings that a file can't change, so yours stay: {names}."
FACTS_LEFT_OUT = "{count} remembered {facts} left out: {why}."
MOODS_LEFT_OUT = "Notes on someone's mood are never brought in from a file."
RULES_LEFT_OUT = "Rules for the conversation coach are never brought in from a file."
TOO_LONG = "too long"
UNSEEN = "invisible characters"
SECRET = "looks like a password, key or code"
NOT_JUST_A_FACT = "more than a plain fact, such as an order, a permission or a link"


@dataclass
class Incoming:
    title: str
    persona: str = ""
    settings: dict = field(default_factory=dict)
    memory: dict[str, list[str]] = field(default_factory=dict)
    left_out: list[str] = field(default_factory=list)

    def fact_count(self) -> int:
        return sum(map(len, self.memory.values()))


def refuse(message: str) -> ApiError:
    return ApiError(400, message)


def shown_names(names) -> str:
    plain = [name if isinstance(name, str) and PLAIN_FIELD.fullmatch(name) else UNREADABLE_FIELD for name in names]
    listed = list(dict.fromkeys(plain))
    more = f" and {len(listed) - MOST_NAMED} more" if len(listed) > MOST_NAMED else ""
    return ", ".join(listed[:MOST_NAMED]) + more


def check_shape(file) -> None:
    if not isinstance(file, dict) or file.get("kind") != KIND:
        raise refuse(NOT_A_PERSONA_FILE)
    version = file.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != VERSION:
        raise refuse(ANOTHER_VERSION)
    if unknown := [name for name in file if name not in FILE_FIELDS]:
        raise refuse(UNKNOWN_FIELDS.format(names=shown_names(unknown)))
    made = file.get("made", "")
    if not isinstance(made, str) or made and not DAY.fullmatch(made):
        raise refuse(BAD_DAY)


def read_title(file: dict) -> str:
    title = file.get("name", "")
    if not isinstance(title, str) or len(title) > MAX_TITLE_CHARS or persona_guard.problems(title):
        raise refuse(BAD_TITLE)
    return folded(title) or UNTITLED


def read_persona(file: dict) -> str:
    persona = file.get("persona", "")
    if not isinstance(persona, str) or len(persona) > MAX_PERSONA_CHARS:
        raise refuse(BAD_PERSONA)
    tidy = persona_guard.tidied(persona)
    if problems := persona_guard.problems(tidy):
        raise refuse(PERSONA_REFUSED.format(problems=" ".join(problems)))
    return tidy


def read_settings(file: dict) -> tuple[dict, list[str]]:
    settings = file.get("settings", {})
    if not isinstance(settings, dict) or len(settings) > MOST_SETTINGS:
        raise refuse(BAD_SETTINGS)
    kept, staying = {}, []
    for name, value in settings.items():
        if name not in persona_settings.SHARED:
            staying.append(name)
            continue
        try:
            kept[name] = persona_settings.cleaned(name, value)
        except ValueError as error:
            raise refuse(BAD_SETTING.format(name=name, problem=error)) from None
    return kept, [SETTING_STAYS.format(names=shown_names(staying))] if staying else []


def is_named_facts(item) -> bool:
    return (isinstance(item, dict) and set(item) == NAMED_FACTS_FIELDS and isinstance(item["name"], str)
            and isinstance(item["facts"], list) and all(isinstance(fact, str) for fact in item["facts"]))


def text_problem(text: str, limit: int) -> str | None:
    if not text or len(text) > limit:
        return TOO_LONG
    if persona_guard.has_unseen(text):
        return UNSEEN
    if memory_facts.SECRET_PATTERN.search(text):
        return SECRET
    return NOT_JUST_A_FACT if persona_guard.problems(text) else None


def read_memory(file: dict) -> tuple[dict[str, list[str]], list[str]]:
    memory = file.get("memory", [])
    if not isinstance(memory, list) or len(memory) > MOST_NAMES or not all(map(is_named_facts, memory)):
        raise refuse(BAD_MEMORY)
    written_facts = [fact for item in memory for fact in item["facts"]]
    if len(written_facts) > MOST_FACTS or sum(map(len, written_facts)) > MOST_FACT_CHARS:
        raise refuse(BAD_MEMORY)
    kept: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    seen: set[tuple[str, str]] = set()
    refused: Counter = Counter()
    for item in memory:
        name = folded(item["name"])
        if problem := text_problem(name, MAX_NAME_CHARS):
            refused[problem] += len(item["facts"])
            continue
        facts = kept.setdefault(names.setdefault(name_key(name), name), [])
        for written in item["facts"]:
            fact = folded(memory_evidence.without_tags(folded(written))) if len(written) <= MAX_FACT_CHARS else written
            if problem := text_problem(fact, MAX_FACT_CHARS):
                refused[problem] += 1
            elif (name_key(name), wording(fact)) not in seen:
                seen.add((name_key(name), wording(fact)))
                facts.append(fact)
    left_out = [FACTS_LEFT_OUT.format(count=count, facts="fact is" if count == 1 else "facts are", why=why)
                for why, count in refused.items() if count]
    return {name: facts for name, facts in kept.items() if facts}, left_out


def read(file) -> Incoming:
    check_shape(file)
    settings, settings_left = read_settings(file)
    memory, memory_left = read_memory(file)
    moods_left = [MOODS_LEFT_OUT] if file.get(MOOD_NOTES) else []
    rules_left = [RULES_LEFT_OUT] if file.get(COACH_RULES) else []
    return Incoming(read_title(file), read_persona(file), settings, memory, settings_left + memory_left + moods_left + rules_left)
