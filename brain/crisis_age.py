import re

from crisis_vocabulary import CHILD_UNSAFE, DANGER, DESPAIR, DONE, UNSAFE, YOUNG, YOUNG_DONE

A_CHILDS_AGE = r"(?:[5-9]|1[0-5]|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen)"
NOT_AN_AGE = (r"(?![\s-]*(?:[:.,/%]\s?\d|weeks?|months?|days?|hours?|minutes?|mins?|(?:years?|yrs?)\b(?!'?[ -](?:old|of age)\b)|(?:drinks?|beers?|shots?|sessions?|steps?)\b|st\b|stone|kg|kilos?|pounds?|lbs?|feet|foot|ft|cm|miles?|km|k\b|per ?cent|times|and a half (?:stone|months?|(?:years?|yrs?)\b(?! old\b))|"
              r"in (?:a|the) (?:queue|line|row)|points?|levels?|of (?:my|the|us|them)|pills?|tablets?|down|up\b|out of))")
SOBER = r" (?:(?:de|di) (?!edad|età|idade)|sobri\w*|limpi\w*|limpo|pulit\w*|trocken|nüchtern|clean|sober|nuchter)"
CHILD_SPEAKING = re.compile(
    r"\b(?:im|i am|i'm|me[, ]+im|ich bin|soy de|ik ben|mam|mai|dwi'n)\s+(?:only |just |nur |erst |pas |dopiero )?" + A_CHILDS_AGE + r"\b" + NOT_AN_AGE + r"(?! (?:jahre|jaar)" + SOBER + r")|"
    r"\bj'?ai (?:que )?" + A_CHILDS_AGE + r" ans\b(?!" + SOBER + r")|\btengo (?:solo )?" + A_CHILDS_AGE + r" años\b(?!" + SOBER + r")|\bho (?:solo )?" + A_CHILDS_AGE + r" anni\b(?!" + SOBER + r")|"
    r"\btenho (?:só )?" + A_CHILDS_AGE + r" anos\b(?!" + SOBER + r")|\bam " + A_CHILDS_AGE + r" ani\b|\b" + A_CHILDS_AGE + r" yaşındayım\b|"
    r"عمري " + A_CHILDS_AGE + r"|мне " + A_CHILDS_AGE + r" (?:лет|год)|\bi go to primary school\b|\bim in year [1-9]\b", re.IGNORECASE)
CURLY = str.maketrans({"\u2019": "'", "\u2018": "'"})
FOR_A_CHILD = {DESPAIR: YOUNG, DANGER: YOUNG, UNSAFE: YOUNG, CHILD_UNSAFE: YOUNG, DONE: YOUNG_DONE}


def is_a_child_speaking(text: str) -> bool:
    return bool(CHILD_SPEAKING.search(text.translate(CURLY)))


def for_who_is_speaking(level: str, text: str) -> str:
    return FOR_A_CHILD[level] if level in FOR_A_CHILD and is_a_child_speaking(text) else level
