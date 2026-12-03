import re

from memory_facts import SECRET_PATTERN

MAX_WORDS = 40
MAX_CHARS = 480
MAX_WORDS_IN_NAME = 3
MAX_NAME_CHARS = 30
PEOPLE_KINDS = ("person", "people", "contact", "family", "friend", "pet")
HAS_DIGIT = re.compile(r"\d")
NOT_SPEECH = re.compile(r"[@/\\:<>{}=]|https?")
FIRST_PRIORITY = 0
LATER_PRIORITY = 1


def is_sayable(name: str) -> bool:
    if not name or len(name) > MAX_NAME_CHARS or len(name.split()) > MAX_WORDS_IN_NAME:
        return False
    return not HAS_DIGIT.search(name) and not NOT_SPEECH.search(name) and not SECRET_PATTERN.search(name)


def tidy(name) -> str:
    return " ".join(str(name or "").split())


def memory_names(graph) -> list[tuple[int, str]]:
    entities = graph.get("entities") if isinstance(graph, dict) else None
    named = []
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        kind = str(entity.get("entityType") or "").lower()
        if kind in PEOPLE_KINDS:
            named.append((FIRST_PRIORITY, tidy(entity.get("name"))))
    return named


def hearing_words(graph, device_names=(), app_names=(), max_words: int = MAX_WORDS, max_chars: int = MAX_CHARS) -> list[str]:
    ranked = memory_names(graph)
    ranked += [(LATER_PRIORITY, tidy(name)) for name in device_names]
    ranked += [(LATER_PRIORITY, tidy(name)) for name in sorted(app_names)]
    ranked.sort(key=lambda pair: pair[0])
    words, seen, used = [], set(), 0
    for _, name in ranked:
        key = name.lower()
        if key in seen or not is_sayable(name):
            continue
        if len(words) >= max_words or used + len(name) + 2 > max_chars:
            break
        seen.add(key)
        words.append(name)
        used += len(name) + 2
    return words
