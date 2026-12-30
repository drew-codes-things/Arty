import re
from dataclasses import dataclass

from wake_word_rules import PART_EDGES, name_without_greeting, usable_words

DEFAULT_WAKE_WORDS = ("Arty", "Artie", "Arti", "Ardy", "Hearty", "Harty")
GREETING = r"(?:hey|hay|hi|hiya|ok|okay)"
SWITCH_GREETING = r"(?:hey|hay|hi|ok|okay)"
NAME_GAP = r"[\s,.!?-]+"
NAME_END = r"(?!\w)"
SOUNDS_LIKE = {"arty": (r"r\.?\s?t",)}
TOO_COMMON_ALONE = frozenset({"hearty"})
WORD = re.compile(r"[a-z0-9]", re.IGNORECASE)
SPOKEN_WORD = re.compile(r"[a-z0-9']+", re.IGNORECASE)
FILLER_WORDS = {"oh", "ah", "aw", "eh", "um", "umm", "uh", "er", "erm", "hmm", "mm", "huh", "wait", "wow", "lol", "ooh",
                "my", "god", "gosh", "up", "what", "ow", "ouch", "yay", "whoa", "oops", "shh", "the", "a", "and"}
STOP_SOUNDS = frozenset({"stop", "stops", "stopped", "off", "of", "top", "tops"})
LAUGH = re.compile(r"^(?:ha|he|ah)+h?$", re.IGNORECASE)


@dataclass(frozen=True)
class WakeRules:
    words: tuple[str, ...]
    wake: re.Pattern
    bare: re.Pattern | None
    switch: re.Pattern
    primer: str


def names_in(words) -> list[str]:
    seen, names = set(), []
    for word in usable_words(words):
        name = name_without_greeting(word)
        if name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    return names


def name_pattern(name: str) -> str:
    parts = [part.strip(PART_EDGES) for part in name.lower().split()]
    return NAME_GAP.join(re.escape(part) for part in parts if part)


def alternatives(names: list[str]) -> str:
    spelled = [name_pattern(name) for name in names]
    heard_as = [sound for name in names for sound in SOUNDS_LIKE.get(name.casefold(), ())]
    return "(?:" + "|".join(spelled + heard_as) + ")"


def bare_pattern(names: list[str]) -> re.Pattern | None:
    alone = [name for name in names if name.casefold() not in TOO_COMMON_ALONE]
    if not alone:
        return None
    return re.compile(rf"^\W*{alternatives(alone)}{NAME_END}[\s,.!?-]*", re.IGNORECASE)


def rules_for(words: tuple[str, ...], names: list[str]) -> WakeRules:
    every = alternatives(names)
    first = names[0]
    return WakeRules(
        words=words,
        wake=re.compile(rf"\b{GREETING}[\s,.!?-]*{every}{NAME_END}[\s,.!?-]*", re.IGNORECASE),
        bare=bare_pattern(names),
        switch=re.compile(rf"^\W*(?:{SWITCH_GREETING}[\s,.!?-]*)?{every}[\s,.!?-]+(?:(?P<verb>(?:turn|switch)[\s-]+)?(?P<state>on|off|of)|(?P<end>stop\s+listening))\W*$",
                          re.IGNORECASE),
        primer=f"Hey {first}. {first} on. {first} off.")


DEFAULT_RULES = rules_for(DEFAULT_WAKE_WORDS, names_in(DEFAULT_WAKE_WORDS))


def wake_rules(words) -> WakeRules:
    names = names_in(words)
    if not names:
        return DEFAULT_RULES
    return rules_for(tuple(usable_words(words)), names)


def find_wake(text: str, bare_name: bool = False, rules: WakeRules = DEFAULT_RULES) -> tuple[bool, str]:
    match = rules.wake.search(text) or (rules.bare.match(text) if bare_name and rules.bare else None)
    if not match:
        return False, ""
    return True, text[match.end():].strip()


def has_words(text: str) -> bool:
    return len(WORD.findall(text)) >= 2


def find_switch(text: str, rules: WakeRules = DEFAULT_RULES) -> bool | None:
    match = rules.switch.match(text)
    if not match:
        return None
    return (match.group("state") or "").lower() == "on"


def is_clearly_off(text: str, rules: WakeRules = DEFAULT_RULES) -> bool:
    match = rules.switch.match(text)
    return bool(match) and find_switch(text, rules) is False and bool(match.group("verb") or match.group("end"))


def is_a_stop_sound(text: str) -> bool:
    words = [word.lower() for word in SPOKEN_WORD.findall(text)]
    return bool(words) and STOP_SOUNDS.issuperset(words)


def sounds_like_stop(text: str, rules: WakeRules = DEFAULT_RULES) -> bool:
    if find_switch(text, rules) is not None:
        return find_switch(text, rules) is False and not is_clearly_off(text, rules)
    woke, rest = find_wake(text, bare_name=True, rules=rules)
    return woke and is_a_stop_sound(rest)


def is_filler(text: str) -> bool:
    words = [word.lower().strip("'") for word in SPOKEN_WORD.findall(text)]
    return all(word in FILLER_WORDS or LAUGH.match(word) for word in words)
