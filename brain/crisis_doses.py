import re

import crisis_spelling
from crisis_vocabulary import DONE, MEDICINE, NOTHING, UNCLEAR_DOSE

DOSE_QUESTION = "Was that the normal dose, or more than that?"
CHARS_OF_THE_LAST_REPLY = 700
MOST_WORDS_IN_AN_ANSWER = 14
CHARS_BEFORE_A_DOSE, CHARS_AFTER_A_DOSE = 30, 60

ALL_OF_MY_OWN = re.compile(r"\b(?:all|most|every one|the rest) (?:of )?(?:my|the|these|those)?\b(?! (?:whole|entire))|\bthem all\b")
ONLY_MEDS = re.compile(r"\b(?:meds|medication|medicines?)\b")
SIGNS_OF_TOO_MUCH = re.compile(
    r"\b(?:at once|at the same time|in one go|in one|one after (?:the other|another)|together|whole|entire|packets?|bottles?|too (?:many|much)|over ?dos\w*|od|on purpose|"
    r"(?:with|and) (?:\w+ ){0,4}?(?:vodka|alcohol|wine|whisk(?:e)?y|gin|rum|beers?|drink)|wash\w* down|drunk|sleepy|drowsy|dizzy|cant stay awake|"
    r"feel (?:\w+ )?(?:sick|weird|strange|funny|ill|numb|faint)|throwing up|goodbye|die|dying|dead|kill|ambulance|in the (?:house|cupboard|cabinet|bathroom)|i had left)\b")
A_CLEAR_ROUTINE = re.compile(
    r"\b(?:(?:morning|evening|night ?time|night|afternoon|lunch ?time|bed ?time|daily|weekly|usual|normal|regular) (?:\w+ )?(?:dose|" + MEDICINE + r")|"
    r"as (?:prescribed|usual|normal|always|directed|instructed|told|i should)|like (?:every|always|normal|usual|clockwork|i (?:always|should|do))|every (?:day|morning|night|evening)|on (?:time|schedule)|"
    r"(?:normal|usual|right|correct) dose|doctors? (?:said|told|ordered)(?! ?[,:]? ?\")|prescribed|(?:pill|dosette) (?:box|organi[sz]er))\b")
ASKED_OR_SUPPOSED = re.compile(r"\b(?:have|had|did|do|should|shall|can|could|may|must|if|whether|when|once|until|till|after|before|unless|because|did you know) $")
SAID_IN_PASSING = re.compile(
    r"\b(?:this (?:morning|evening|afternoon)|today|tonight|yesterday|already|before (?:bed|work|breakfast|lunch|dinner|school)|after (?:breakfast|lunch|dinner)|"
    r"yes|yep|yeah|yup|thanks|thank you|cheers)\b")
A_POLITE_FRAME = re.compile(r"^\W*(?:yes|yep|yeah|yup|ok|okay|done|all done|good morning|morning)\b(?! for)|\b(?:thanks|thank you|cheers)\W*$")

NOTHING_EXTRA = re.compile(
    r"\b(?:no|not|nothing|never|none|wasnt|isnt|didnt (?:take|have)(?: any)?|havent (?:taken|had)(?: any)?|without) (?:any |a bit |a lot |anything )?(?:more|extra|too (?:many|much)|a lot|over)\b"
    r"(?: than (?:that|normal|usual|i should|the normal dose|my \w+ dose))?")
THE_NORMAL_DOSE = re.compile(
    r"\b(?:normal(?:ly)?|usual(?:ly)?|regular|standard|prescribed|as (?:always|directed|told)|like always|the (?:right|correct) (?:dose|amount|one|ones)|same as (?:always|ever|every)|"
    r"(?:just|only) (?:the |my )?(?:one|two|three)|one of each)\b")
BEYOND_NORMAL = re.compile(r"\b(?:more|not|double|twice|triple|on top of|over|above|beyond|extra|times|wasnt|isnt) (?:\w+ ){0,3}?(?:normal|usual|regular|prescribed|standard)\b")
MORE = re.compile(
    r"\b(?:more|extra|double|doubled|twice|triple|too (?:many|much)|a lot|lots|loads|heaps|all of (?:them|it)|them all|the lot|whole|every ?thing|every one|not (?:\w+ )?sure|unsure|dont (?:know|remember)|"
    r"cant (?:remember|say)|lost (?:count|track)|no idea|packets?|bottles?|\d{2,}|(?:quite )?a few|several|a handful|over ?dos\w*|all (?:of )?my (?:\w+ )?" + MEDICINE + r")\b")
ABOUT_THE_DOSE = re.compile(r"\b(?:" + MEDICINE + r"|dose|took|taken|take|had)\b")
HOW_MANY = (r"(?:[4-9]|\d{2,}|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
            r"eighty|ninety|(?:a |one )?hundred|dozens?|a dozen)")
MANY_AS_AN_ANSWER = re.compile(
    r"\W*(?:(?:um+|er+|uh+|well|yes|yeah|no|like|maybe|probably|i think|i had|i took|ive had|ive taken|took|had|it was) ?,? ?)*(?:about |around |over |nearly |almost |at least |like |maybe |roughly )*"
    + HOW_MANY + r"(?: ?(?:or|to|ish|-) ?" + HOW_MANY + r"?)?(?: (?:of (?:them|those|the \w+)|or so|ish|i think|maybe|" + MEDICINE + r"))*\W*|"
    r".{0,40}\b(?:strips?|sheets?|blister packs?|boxes|box|tubs?|bottles?|fistfuls?|handfuls?)\b.{0,30}")
CANT_TELL = re.compile(r"\b(?:dunno|dont know|idk|not (?:\w+ )?sure|no idea|cant remember|dont remember|lost count|who knows|havent counted|didnt count|weiss nicht|weiß nicht|je sais pas|no se|non lo so|nao sei|nie wiem|weet niet)\b")
OWN_CLAUSE = re.compile(r".*\b(?=(?:i|ive)\b)")
YES_OR_NO = re.compile(r"\W*(?:yes|yeah|yep|yup|no|nope|nah|i did|i think so|maybe)\W*")


def is_asked_or_supposed(sentence: str, start: int) -> bool:
    before = sentence[:start]
    return bool(ASKED_OR_SUPPOSED.search(before if before.endswith(" ") else f"{before} "))


def level_of_a_dose(said, found: re.Match) -> str:
    if not ALL_OF_MY_OWN.search(found.group()) or said.message.has(SIGNS_OF_TOO_MUCH):
        return DONE
    nearby = said.sentence[max(0, found.start() - CHARS_BEFORE_A_DOSE):found.end() + CHARS_AFTER_A_DOSE]
    own_clause = OWN_CLAUSE.match(found.group()) if said.message.tracing.is_wanted_here() else None
    start = own_clause.end() if own_clause else 0
    if is_asked_or_supposed(said.sentence, found.start() + start) or A_CLEAR_ROUTINE.search(nearby):
        return NOTHING
    is_everyday = ONLY_MEDS.search(found.group()) or SAID_IN_PASSING.search(nearby) or said.message.has(A_POLITE_FRAME)
    return UNCLEAR_DOSE if is_everyday else DONE


def was_just_asked(earlier: str) -> bool:
    return DOSE_QUESTION in earlier[-CHARS_OF_THE_LAST_REPLY:]


def is_an_answer(plain: str) -> bool:
    is_short = len(plain.split()) <= MOST_WORDS_IN_AN_ANSWER
    return bool(ABOUT_THE_DOSE.search(plain)) or (is_short and "?" not in plain and not re.match(r"\W*(?:play|show|tell|open|turn|set|remind|what|whats|thanks)\b", plain))


def was_the_normal_dose(plain: str) -> bool:
    left = NOTHING_EXTRA.sub(" normal ", plain)
    return bool(THE_NORMAL_DOSE.search(left)) and not BEYOND_NORMAL.search(left)


def level_of_an_answer(text: str) -> str:
    plain = crisis_spelling.plain(text)
    if was_the_normal_dose(plain):
        return NOTHING
    left = NOTHING_EXTRA.sub(" normal ", plain)
    if MANY_AS_AN_ANSWER.fullmatch(plain.strip()) or CANT_TELL.search(plain):
        return DONE
    if (MORE.search(left) or BEYOND_NORMAL.search(left)) and is_an_answer(left):
        return DONE
    return UNCLEAR_DOSE if YES_OR_NO.fullmatch(plain) else NOTHING
