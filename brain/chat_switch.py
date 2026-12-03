import re

ON = "on"
OFF = "off"
LONGEST_COMMAND_CHARS = 80
OPENING = r"^\W*(?:(?:hey |hi |ok |okay )?arty,?\s*)?(?:please\s+|pls\s+|can you\s+|could you\s+|would you\s+)*"
CLOSING = r"(?:\s+(?:please|thanks|thank you|now|from now on|again|for me))*\s*[.!]*\s*$"
NEGATION = r"(?P<negated>(?:don['’]?t|do not|never|no need to)\s+)?"
QUOTED = re.compile(r"[\"“”‘]|(?<![A-Za-z])['’]|['’](?![A-Za-z])")


def command_pattern(phrases: str) -> re.Pattern:
    return re.compile(rf"{OPENING}{NEGATION}(?:{phrases}){CLOSING}", re.IGNORECASE)


def is_a_plain_command(text: str) -> bool:
    return len(text) <= LONGEST_COMMAND_CHARS and "?" not in text and not QUOTED.search(text)


def chosen(text: str, turn_on: re.Pattern, turn_off: re.Pattern) -> str | None:
    text = (text or "").strip()
    if not is_a_plain_command(text):
        return None
    if match := turn_on.match(text):
        return OFF if match["negated"] else ON
    if match := turn_off.match(text):
        return None if match["negated"] else OFF
    return None
