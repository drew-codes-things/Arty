import re

import group_words
import memory_facts
from group_ages import says_under_18

MOST_STATEMENT_CHARS = 160
MOST_READ_CHARS = 1000
MOST_COMMAND_CHARS = 200
LINE_QUOTE = re.compile(r"^[^\S\n]*>", re.MULTILINE)
QUOTE_MARKS = re.compile(r"[\"“”„«»`]|(?<!\w)'|'(?!\w)")
SPEAKS_FOR_SOMEONE = re.compile(r"\b(?:this is|speaking (?:as|for)|sa(?:id|ys)|told|tells|wrote|writes|according to|quot\w+|repeat\w*|on behalf of)\b|:\s*$",
                                re.IGNORECASE | re.MULTILINE)
SENTENCE = re.compile(r"(?P<words>.+?)(?P<end>[.!?]+(?=\s|$)|[\n;]|$)")
JOINER = re.compile(r",? (?:and|but) (?=(?:i|i'm|i've|my)\b)", re.IGNORECASE)
NOT_ALLOWED = re.compile(rf"[\d£$€¥@/\\_]|\w{{21}}|\b(?:{group_words.REFUSED})\b", re.IGNORECASE)

NOT_A_NAME = re.compile(group_words.NOT_A_NAME, re.IGNORECASE)
REPEATED_LETTER = re.compile(r"(\w)\1+", re.IGNORECASE)

ADVERBS = r"(?:(?:also|really|absolutely|quite|mostly|usually|mainly|still|just|often|sometimes|do|enjoy|like|love) )*"
ENDING = r"(?: (?:too|a lot|very much|so much|the most|as well|best|the best|lots))?"
THINGS = rf"{group_words.THING}(?:(?:, (?:and |or )?| and | or | & ){group_words.THING})*"
COLOURS = rf"{group_words.COLOUR}(?:(?:, (?:and )?| and ){group_words.COLOUR})*"
FAN_OF = r"(?:'m|am) (?:a (?:big |huge )?fan of|(?:really )?into)"
LIKES = rf"(?:(?:don't |do not )?(?:like|love|enjoy|prefer|adore)|hate|dislike|can't stand|{FAN_OF})"


def same_kind(kind: str) -> str:
    return rf"{kind}(?:(?:, (?:and )?| and ){kind})*"


SHORT, LONG = r"short|shorter|brief|concise|to the point", r"long|longer|detailed|in[- ]depth"
REPLIES = r"(?:answers|replies|responses|messages)"
LENGTH = rf"(?P<length>{SHORT}|{LONG})"
SPOKEN = rf"(?P<language>{group_words.SPOKEN})"
METRIC, IMPERIAL = r"metric|celsius|kilomet(?:re|er)s|kilos|centigrade", r"imperial|fahrenheit|miles|feet and inches|stones and pounds"
UNITS = rf"(?P<units>{METRIC}|{IMPERIAL})"
FROM_NOW = r"(?:from now on,? |always |please |always please |please always )"
NAME = r"(?P<name>[A-Z][a-z]{1,19})"
PREFERENCES = tuple(re.compile(shape) for shape in (
    rf"(?i:(?:please |you can |just |everyone |they )*call me|my name(?:'s| is)|i go by) {NAME}",
    rf"(?i:i(?:'d)? (?:prefer|like|want|would like) (?:(?:your|my) )?{LENGTH} {REPLIES}{ENDING})",
    rf"(?i:(?:{FROM_NOW})?(?:please )?keep (?:it|your {REPLIES}|the {REPLIES}|{REPLIES}) {LENGTH})",
    rf"(?i:(?:{FROM_NOW})(?:give me|send me|use) {LENGTH} {REPLIES})",
    rf"(?i:i(?:'d)? (?:prefer|like|want|would like) (?:(?:your|my) )?{REPLIES} in {SPOKEN})",
    rf"(?i:{FROM_NOW}(?:reply|answer|write|respond|talk|speak)(?: to me)? in {SPOKEN})",
    rf"(?i:(?:please |always |always please |please always )?use {UNITS}(?: units| measurements)?(?: for me| with me)?)",
    rf"(?i:i(?:'d)? (?:use|prefer|like|want|work in|think in) {UNITS}(?: units| measurements)?)",
))
STATEMENTS = tuple(re.compile(shape, re.IGNORECASE) for shape in (
    rf"i ?{ADVERBS}{LIKES} {THINGS}{ENDING}",
    rf"i {ADVERBS}(?:like|love|prefer) (?:the colou?r )?{COLOURS}{ENDING}",
    rf"i (?:don't )?{ADVERBS}play (?:the )?{same_kind(group_words.PLAYED)}{ENDING}",
    rf"i ?{ADVERBS}(?:support|{FAN_OF}) {group_words.TEAMS}",
    rf"i(?:'m| am) an? {group_words.TEAMS} (?:fan|supporter)",
    rf"i {ADVERBS}speak {same_kind(group_words.SPOKEN)}",
    rf"i(?:'m| am) learning (?:{group_words.SPOKEN}|{group_words.CODED}|(?:the )?{group_words.PLAYED})",
    rf"i {ADVERBS}(?:code|program|write) in {same_kind(group_words.CODED)}",
    rf"my favou?rite (?:food|meal|snack|drink|sport|game|animal|pet|hobby|music|kind of music|instrument)s? (?:is|are) {THINGS}",
    rf"my favou?rite colou?rs? (?:is|are) {COLOURS}",
    rf"my favou?rite (?:team|club|football team|football club) is {group_words.TEAMS}",
    rf"my favou?rite (?:programming )?language is (?:{group_words.SPOKEN}|{group_words.CODED})",
))
ONE_VALUE = re.compile(r"(?:Name to use|Reply length|Reply language|Units): |My favou?rite (?:[\w]+ ){1,3}(?:is|are) |"
                       r"I (?:live in|grew up in) |I(?:'m| am) from ", re.IGNORECASE)

ASKED = re.compile(r"\W*(?:(?:hey |hi )?arty\b[,:]?\s*)?(?:(?:please|can you|could you|will you) )*(?:remember|don't forget|keep in mind|note)"
                   r"(?: that)?[:,]? (?P<what>(?:i|i'm|i've|i'd|my)\b.*)", re.IGNORECASE | re.DOTALL)
PLACE = r"(?:the )?(?!Care\b|Home\b|Sheltered\b)[A-Z][\w-]*(?:(?: (?:upon|on|in|of|the|y|le))? [A-Z][\w-]*){0,3}"
A_JOB = rf"(?i:(?:an? )?(?:{group_words.JOB_KINDS} )*{group_words.JOBS})"
AT_WORK = rf"(?:(?i:{group_words.WORKPLACES})|{PLACE})"
MY_THINGS = rf"(?:(?:an?|the|one|two|three|four|five|six|some|my|own|old|new|red|blue|green|black|white|small|big|electric) )*{group_words.OWNED}"
PET_NAMES = r"(?:,? (?i:called|named) [A-Z][a-z]+(?:(?:, | and |, and )[A-Z][a-z]+)*)?"
COLLECTED = (rf"(?:[A-Z][a-z]+ [A-Z][a-z]+ |(?i:(?:(?:{group_words.KINDS_OF_THINGS}|{group_words.HEARD}|"
             rf"{group_words.SPOKEN}) ){{0,2}}))(?i:{group_words.COLLECTED})")
WHEN = (r"(?i: (?:on|in|at) (?:mondays|tuesdays|wednesdays|thursdays|fridays|saturdays|sundays|weekends|the weekends?|the mornings?|the evenings?|"
        r"summer|winter|the summer|the winter))?")
ASKED_STATEMENTS = tuple(re.compile(shape + WHEN) for shape in (
    rf"(?i:i(?:'m| am| work as)) (?i:{ADVERBS}){A_JOB}(?i: (?:in|at)) {AT_WORK}",
    rf"(?i:i(?:'m| am| work as)|my (?:main )?job is|i(?:'m| am) training (?:to be|as)|i want to be|i(?:'ve| have) been) (?i:{ADVERBS}){A_JOB}",
    rf"(?i:i {ADVERBS}(?:work|volunteer) (?:in|at)|i(?:'m| am) (?:working|volunteering) (?:in|at)) {AT_WORK}",
    rf"(?i:i (?:{ADVERBS}live in|grew up in|come from|moved to|(?:am|used to) (?:from|live in))|i'm (?:from|based in|moving to)|"
    rf"my home ?town is) {PLACE}",
    rf"(?i:i(?:'m| am) (?:studying|doing a (?:degree|course|phd|masters) in|learning)|i {ADVERBS}(?:study|studied|"
    rf"teach)) (?i:{group_words.SUBJECTS})(?:(?i: in| at) {PLACE})?",
    rf"(?i:i(?:'m| am) learning (?:to|how to) {group_words.LEARNT})",
    rf"(?i:i(?:'m| am) (?:training for|running|doing) (?:an? |the )?(?:half )?(?:marathon|triathlon|10k|5k|parkrun|couch to 5k))",
    rf"(?i:i(?:'ve got| have(?: got)?| own| keep|'m building| am building|'m restoring| am restoring| ride|"
    rf" drive)) (?i:{MY_THINGS}(?:(?:, | and ){MY_THINGS})*){PET_NAMES}",
    rf"(?i:i {ADVERBS}(?:use|run|play on)) {group_words.KNOWN_NAMES}",
    rf"(?i:i {ADVERBS}(?:play|sing) in an? (?:(?:{group_words.HEARD}|{group_words.PLAYED}|brass|concert|string|local|community|town|village) )?"
    r"(?:band|orchestra|choir|team|league))",
    rf"(?i:i ?{LIKES}|i {ADVERBS}(?:collect|read|make|write|watch|listen to|build|paint|draw)) {COLLECTED}",
    rf"(?i:i(?:'m| am) (?:left|right)[- ]handed|i(?:'m| am) an? (?:morning person|night owl|early riser))",
))
HARMLESS_WORDS = re.compile(r"(?i:left|right)[- ]handed|(?i:morning person)|" + A_JOB)

COMMAND_START = r"\W*(?:(?:hey |hi )?arty[,:]?\s+)?(?:please |ok(?:ay)?,? |can you |could you )*"
COMMAND_END = r"(?: (?:here|(?:in|from) (?:this|the) (?:group|chat|channel|server)))?(?:,? please)?\W*"
YOU_KEPT = r"(?:(?:that )?you (?:know|remember|(?:have |'ve )?(?:saved|kept)) )?"
ABOUT_ME = re.compile(rf"{COMMAND_START}(?:tell me )?what (?:do you (?:know|remember|have saved)|have you (?:saved|remembered|kept)) "
                      rf"(?:about|of|on) me{COMMAND_END}", re.IGNORECASE)
FORGET_ME = re.compile(rf"{COMMAND_START}(?:forget|delete|erase|remove|wipe|clear) (?:me|everything|it all|"
                       r"(?:all )?(?:of )?my (?:data|info|information|facts|memory|memories)|"
                       rf"(?:everything |all |anything )?(?:{YOU_KEPT}about me|(?:that |what )?i(?:'ve| have)? (?:said|"
                       rf"told you)))(?: about me)?{COMMAND_END}",
                       re.IGNORECASE)
STOP_REMEMBERING = re.compile(rf"{COMMAND_START}(?:don't|do not|dont|stop|never) remember(?:ing)? "
                              rf"(?:me|(?:anything|things) about me|(?:anything |what )i (?:say|said|tell you)){COMMAND_END}", re.IGNORECASE)
REMEMBER_AGAIN = re.compile(rf"{COMMAND_START}(?:(?:you (?:can|may) |start )?remember(?:ing)? me)(?: again)?{COMMAND_END}", re.IGNORECASE)


def plain(text: str) -> str:
    straight = str(text or "").replace("’", "'").replace("‘", "'")
    return re.sub(r"\b([Ii])m\b", r"\1'm", straight)


def tidy(words: str) -> str:
    joined = " ".join(words.split())
    return joined[:1].upper() + joined[1:]


def preference(clause: str) -> str:
    found = next((match for shape in PREFERENCES if (match := shape.fullmatch(clause))), None)
    if found is None:
        return ""
    said = found.groupdict()
    if said.get("name"):
        spellings = (said["name"], REPEATED_LETTER.sub(r"\1", said["name"]))
        return "" if any(NOT_A_NAME.fullmatch(name) for name in spellings) else f"Name to use: {said['name']}"
    if said.get("length"):
        return f"Reply length: {'short' if re.fullmatch(SHORT, said['length'], re.IGNORECASE) else 'long'}"
    if said.get("language"):
        return f"Reply language: {said['language'].title()}"
    return f"Units: {'metric' if re.fullmatch(METRIC, said['units'], re.IGNORECASE) else 'imperial'}"


def harmless(clause: str) -> str:
    if len(clause) > MOST_STATEMENT_CHARS:
        return ""
    return preference(clause) or (tidy(clause) if any(shape.fullmatch(clause) for shape in STATEMENTS) else "")


def is_quoted_or_reported(said: str) -> bool:
    return bool(LINE_QUOTE.search(said) or QUOTE_MARKS.search(said) or SPEAKS_FOR_SOMEONE.search(said))


def is_command(shape: re.Pattern, text: str) -> bool:
    return len(text) <= MOST_COMMAND_CHARS and shape.fullmatch(plain(text).strip()) is not None


def own_facts(text: str) -> list[str]:
    if len(text) > MOST_READ_CHARS:
        return []
    said = plain(text)
    if is_quoted_or_reported(said) or says_under_18(said):
        return []
    facts = []
    for sentence in SENTENCE.finditer(said):
        clauses = [" ".join(clause.split()) for clause in JOINER.split(sentence.group("words").strip(" ,"))]
        kept = [harmless(clause) for clause in clauses]
        if "?" not in sentence.group("end") and all(kept):
            facts += kept
    return list(dict.fromkeys(facts))


def is_allowed_when_asked(clause: str) -> bool:
    is_refused = NOT_ALLOWED.search(HARMLESS_WORDS.sub(" ", clause)) or memory_facts.SECRET_PATTERN.search(clause)
    return not is_refused and any(shape.fullmatch(clause) for shape in ASKED_STATEMENTS)


def asked_to_keep(text: str) -> list[str] | None:
    said = plain(text[:MOST_READ_CHARS])
    asked = ASKED.fullmatch(said)
    if asked is None:
        return None
    what = " ".join(asked["what"].split()).rstrip(" .!")
    if len(what) > MOST_STATEMENT_CHARS or re.search(r"[.!?;:]", what) or is_quoted_or_reported(said) or says_under_18(what):
        return []
    clauses = JOINER.split(what)
    kept = [harmless(clause) or (tidy(clause) if is_allowed_when_asked(clause) else "") for clause in clauses]
    return list(dict.fromkeys(kept)) if all(kept) else []


def replaced_start(fact: str) -> str:
    found = ONE_VALUE.match(fact)
    return found.group(0) if found else ""
