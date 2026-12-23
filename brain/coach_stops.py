import re
from dataclasses import dataclass

from coach_rules import is_own_plain_line
from digest_chat import STARTS_AS_A_QUOTE

PAUSE, DELETE = "pause", "delete"
NUMBERS = {name: number for number, name in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
PLACES = {name: place for place, names in enumerate(("first 1st", "second 2nd", "third 3rd", "fourth 4th", "fifth 5th", "sixth 6th")) for name in names.split()} | {"last": -1}

PAUSES = r"(?:paus(?:e|ing)|cancel|suspend|stop(?:ping)?|quit|disable|deactivat(?:e|ing)|drop(?:ping)?|no\s+more|enough\s+(?:of|with)|(?:switch|turn|shut)(?:ing)?\s+off|shut(?:ting)?\s+down)"
DELETES = r"(?:delet(?:e|ing)|remov(?:e|ing)|forget|clear(?:ing)?|erase|wipe|scrap|get\s+rid\s+of)"
STOPS = rf"(?:(?P<pauses>{PAUSES})|(?P<deletes>{DELETES}))"
NUMBER = rf"#?\s*(?:\d{{1,6}}|{'|'.join(NUMBERS)})\b"
OWN = r"(?:(?:all|any|of|my|the|your|our|these|those|this|that|coach(?:ing)?|chat)\s+)*"
ONE = rf"{OWN}rules?\s*(?:number\s*|no\.?\s*)?(?P<number>{NUMBER})(?P<more>(?:\s*(?:,|and|&|to|or|-)\s*(?:rule\s*)?{NUMBER})*)"
PLACED = rf"{OWN}(?P<place>{'|'.join(PLACES)})\s+(?:coach(?:ing)?\s+)?rule\b"
EVERY_ONE = rf"{OWN}(?:(?:\d+|{'|'.join(NUMBERS)})\s+(?:of\s+)?{OWN})?rules\b|(?:every|each)(?:\s+(?:one\s+of|single))?(?:\s+(?:my|the))?(?:\s+coach(?:ing)?)?\s+rules?\b"
THE_COACH = rf"{OWN}coach(?:ing)?\b(?:\s+(?:mode|feature|hints?|reminders?|nudges?|stuff|thing))?"
BY_ITS_WORDS = r"(?:my|the|this|that|your)\s+(?P<before>(?:[\w'\u2019-]+\s+){0,3}?)rule\b(?!\s*#?\d)(?:\s+(?:about|for|on|to|that|where|with)\s+(?P<after>[^,.;!?]+))?"
NAMED = rf"(?:{ONE}|{PLACED}|(?P<all>{EVERY_ONE}|{THE_COACH})|{BY_ITS_WORDS})"

ASKING = (r"(?:(?:i|we|you|me|us|it|let|time|is|think|guess|to|a|bit|(?:i|we|you|it|let)['\u2019](?:m|d|ll|s|re)|want|wanna|need|wish|like|love|prefer|rather|would|could|can|will|should|must|may|might|have|"
          r"going|gonna|do|go|ahead|better|please|pls|kindly|arty|hey|hi|hello|ok|okay|yes|yeah|yep|no|oh|so|and|then|now|right|well|just|also|maybe|sorry|thanks|thank|mind|"
          r"\w+ly)\b[\s,:.!\u2013-]*)*")
A_HABIT_OF_THEIRS = re.compile(r"(?<!can )(?<!could )(?<!may )(?<!should )\b(?:i|we)(?:\s+(?:\w+ly|just|also|then))*\W*$", re.IGNORECASE)
IN_BETWEEN = r"\s+(?:(?:with|using|following|doing|applying|enforcing|(?:giving|sending)\s+me|coaching\s+me\s+with)\s+)?"
SPAN = r"(?:while|bit|moment|being|minutes?|hours?|days?|nights?|weeks?|weekend|months?|mornings?|afternoon|evening)"
GOES_ON = (rf"(?=\W*$|\s*[,.;:!?)]|\s+(?:please|pls|thanks|thank|now|again|any\s?more|for\s+(?:now|today|tonight|good|ever|me|you)\b|for\s+(?:\w+\s+){{0,4}}?{SPAN}\b|today|tonight|until|till|while|because|"
           r"as|since|altogether|\w+ly|off|and|at\s+(?:once|the\s+moment)|right|you|i|we|me(?!\s+about)|that\s+(?:i|we|you)|arty|then|so|or|but|except|apart|other|away|from\s+(?:now|your|the\s+list|my\s+list))\b)")
ORDER = re.compile(rf"^\W*(?P<asking>{ASKING}){STOPS}{IN_BETWEEN}{NAMED}{GOES_ON}", re.IGNORECASE)
NAMED_FIRST = re.compile(rf"^\W*{ASKING}{NAMED}(?:(?:\s+|\s*:\s*)(?:off|gone|paused|stopped|deleted|removed|cleared)|\s*[,:-]+\s*{ASKING}{STOPS}(?:\s+(?:it|them|that|those)(?:\s+all)?)?){GOES_ON}", re.IGNORECASE)
IS_DELETED = re.compile(r"\b(?:gone|deleted|removed|cleared)\W*", re.IGNORECASE)
DOWN_AT_THE_END = re.compile(r"\bshut\s+((?:[^\s,.;!?]+\s+){1,8}?)(?:down|up)\b", re.IGNORECASE)
OFF_AT_THE_END = re.compile(r"\b(switch|turn|shut|take)\s+((?:[^\s,.;!?]+\s+){1,8}?)off\b", re.IGNORECASE)
ON_HOLD = re.compile(r"\bput\s+((?:[^\s,.;!?]+\s+){1,8}?)on\s+(?:hold|pause)\b", re.IGNORECASE)
NO_COACHING = re.compile(rf"^\W*{ASKING}(?:(?:don['\u2019]?t|do\s+not)\s+(?:want|need|like)|no)\s+(?:any\s+)?(?:more\s+)?(?:{EVERY_ONE}|{THE_COACH}){GOES_ON}"
                         rf"|^\W*{ASKING}(?:don['\u2019]?t|do\s+not|never)\s+coach\s+me\b{GOES_ON}", re.IGNORECASE)
MENTIONED = re.compile(r"\b(?:my|the|your)\s+(?:coaching(?:\s+rules)?|rules)\b", re.IGNORECASE)
STOP_IT = re.compile(rf"^\W*{ASKING}{STOPS}\s+(?:it|them)\b{GOES_ON}", re.IGNORECASE)
LEAVES_SOME_OUT = re.compile(r"\b(?:except|apart\s+from|other\s+than|but\s+(?:not|keep|leave|the|my|rule))\b", re.IGNORECASE)
NEXT_CLAUSE = re.compile(r"(?<!\bno)[,.;!?]+\s+", re.IGNORECASE)
THE_COACH_OR_ITS_RULES = re.compile(r"\b(?:coach(?:ing|ed)?|my\s+rules?)\b", re.IGNORECASE)
STOP_WORD = (r"(?:stop(?:ping)?|mut(?:e|ing)|end(?:ing)?|enough|halt(?:ing)?|quit(?:ting)?|paus(?:e|ing)|cancel(?:l?ing)?|disabl(?:e|ing)|deactivat(?:e|ing)|hush(?:ing)?|silenc(?:e|ing)|suspend(?:ing)?|quiet|no\s+more|leave\s+me\s+alone|"
             r"(?:turn|switch|shut)(?:ing)?\s+(?:\S+\s+){0,8}?off|shut(?:ting)?\s+(?:\S+\s+){0,8}?(?:up|down))")
STOPPED = r"(?:stopped|muted|ended|halted|paused|cancell?ed|disabled|deactivated|hushed|silenced|suspended|off)"
STOP_LIKE = re.compile(rf"\b{STOP_WORD}\b|\bcoach(?:ing)?\b.*\b{STOPPED}\b", re.IGNORECASE)
NOT_TO_STOP = re.compile(rf"\b(?:don['\u2019]?t|do\s+not|never)\s+(?:ever\s+)?{STOP_WORD}\b", re.IGNORECASE)
JUST_STOP = (r"(?:stop(?:\s+being)?|mute|end|halt|quit|pause|cancel|disable|deactivate|silence|suspend|hush|drop|no\s+more|(?:that['\u2019]?s\s+)?enough(?:\s+(?:of|with))?|(?:turn|switch|shut)\s+off|"
             r"shut\s+(?:down|up))")
STOPS_ITSELF = rf"(?:off|{STOPPED}|{JUST_STOP}(?:\s+(?:it|them|that|those)(?:\s+all)?)?|(?:be\s+)?quiet|leave\s+me\s+alone)"
ONLY_STOPS = tuple(re.compile(words, re.IGNORECASE) for words in (rf"{JUST_STOP}{IN_BETWEEN}{NAMED}(?:\s+me)?", rf"{NAMED}\s+{STOPS_ITSELF}"))
WANTS = r"(?:(?:i|we)\s*(?:want|wanna|need|would\s+like|['\u2019]?d\s+like)\s+(?:to\s+)?)?"
LEFT_OUT = rf"(?:\s+(?:except|but\s+not|apart\s+from)\s+(?:rules?\s*)?{NUMBER}(?:\s*(?:,|and|&)\s*(?:rule\s*)?{NUMBER})*)?"
ONLY_DELETES = tuple(re.compile(words, re.IGNORECASE) for words in (
    rf"{WANTS}{DELETES}\s+{NAMED}{LEFT_OUT}", rf"{NAMED}\s+{DELETES}(?:\s+(?:it|them|that|those))?(?:\s+all)?",
    rf"{WANTS}{NAMED}\s+(?:deleted|removed|cleared|gone|wiped|erased)"))
NEVER_COACH = re.compile(r"(?:don['\u2019]?t|do\s+not|never)\s+coach\s+me", re.IGNORECASE)
POLITE_WORDS = re.compile(r"\b(?:please|pls|kindly|now|just|ok(?:ay)?|hey|hi|arty|thanks|thank\s+you|cheers|again|today|tonight|any\s?more|(?:can|could|would|will)\s+you|at\s+once|"
                          r"for\s+(?:now|today|tonight|good|me|a\s+(?:while|bit)))\b", re.IGNORECASE)
PUNCTUATION = re.compile(r"[^\w\s'\u2019#]")
MORE_AFTER_A_RULE = re.compile(r"[,.;:!?]\s*\w|\b(?:and|but|then|so|because)\b", re.IGNORECASE)
SAYS_MORE = re.compile(r"[,.;:!?]\s+\S|\b(?:and|but|then|so|because)\b", re.IGNORECASE)
MOST_CHARS = 400
ASKED_OF_ARTY = re.compile(r"\b(?:can|could|would|will|may)\s+(?:you|we|i)\b|,\s*(?:please|ok(?:ay)?|arty|will\s+you)\s*\?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Stop:
    does: str
    number: int | None = None
    place: int | None = None
    words: str | None = None
    is_unclear: bool = False
    is_all: bool = False
    is_surely_ours: bool = True
    is_a_guess: bool = False


def number_of(said: str) -> int:
    plain = said.strip(" #").lower()
    return NUMBERS.get(plain) or int(plain)


def stop_in(match: re.Match, does: str, said: str) -> Stop:
    if match["more"] or LEAVES_SOME_OUT.search(said):
        return Stop(does, is_unclear=True)
    if match["number"]:
        return Stop(does, number=number_of(match["number"]))
    if match["place"]:
        return Stop(does, place=PLACES[match["place"].lower()])
    if match["all"]:
        return Stop(does, is_all=True, is_surely_ours=re.search(r"\b(?:my|coach\w*)\b", match["all"], re.IGNORECASE) is not None)
    return Stop(does, words=f"{match['before']} {match['after'] or ''}".strip())


def clauses_of(said: str) -> list[str]:
    return [said[start:] for start in (0, *(match.end() for match in NEXT_CLAUSE.finditer(said)))]


def names_the_coach_and_a_stop(said: str) -> bool:
    return THE_COACH_OR_ITS_RULES.search(said) is not None and STOP_LIKE.search(NOT_TO_STOP.sub(" ", said)) is not None


def wanted_in(said: str) -> Stop | None:
    line = " ".join(said.split()) if len(said) <= MOST_CHARS else ""
    if not line or STARTS_AS_A_QUOTE.match(said):
        return None
    stop = order_in(line) if is_own_plain_line(said) else None
    if (stop is None or stop.does == DELETE) and names_the_coach_and_a_stop(line):
        return Stop(PAUSE, is_all=True, is_surely_ours=False, is_a_guess=True)
    return stop


def verb_first(said: str) -> str:
    return ON_HOLD.sub(r"pause \1", DOWN_AT_THE_END.sub(r"shut down \1", OFF_AT_THE_END.sub(r"turn off \2", said)))


def is_only_a_delete(said: str) -> bool:
    plain = " ".join(PUNCTUATION.sub(" ", POLITE_WORDS.sub(" ", " ".join(said.split()))).split())
    found = next(filter(None, (pattern.fullmatch(plain) for pattern in ONLY_DELETES)), None)
    names_a_rule_by_words = bool(found) and found.groupdict().get("after") is not None
    return bool(found) and not (names_a_rule_by_words and MORE_AFTER_A_RULE.search(POLITE_WORDS.sub(" ", said).strip(" .!?")))


def is_only_a_stop(said: str) -> bool:
    plain = " ".join(PUNCTUATION.sub(" ", POLITE_WORDS.sub(" ", verb_first(" ".join(said.split())))).split())
    if NEVER_COACH.fullmatch(plain):
        return True
    matches = [match for pattern in ONLY_STOPS if (match := pattern.fullmatch(plain))]
    return any(match["before"] is None for match in matches) or bool(matches) and SAYS_MORE.search(said.strip()) is None


def order_in(said: str) -> Stop | None:
    if said.rstrip().endswith("?") and not ASKED_OF_ARTY.search(said):
        return None
    plain = verb_first(said)
    if match := NAMED_FIRST.match(plain):
        is_deleted = match["deletes"] or IS_DELETED.search(match[0])
        return stop_in(match, DELETE if is_deleted else PAUSE, plain)
    for clause in clauses_of(plain):
        if (match := ORDER.match(clause)) and not A_HABIT_OF_THEIRS.search(match["asking"]):
            return stop_in(match, DELETE if match["deletes"] else PAUSE, plain)
        if (match := STOP_IT.match(clause)) and MENTIONED.search(plain.removesuffix(clause)):
            return Stop(DELETE if match["deletes"] else PAUSE, is_all=True)
        if NO_COACHING.match(clause):
            return Stop(PAUSE, is_all=True)
    return None
