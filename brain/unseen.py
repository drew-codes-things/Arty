import contextvars
import re
from typing import NamedTuple

import quick_first
import short_yes
import turn_limits

SEEN_AS = {"image": "picture", "video": "video"}
BREAK = "\n\n"
DATA_STARTS = ("{", "[")
COULD_NOT_LOOK = "I couldn't look at the {what} {name}: {why}."
GONE = "I couldn't open what you attached: it couldn't be read or is no longer kept here, so please attach it again."
NOTHING_DONE = ("So I won't guess what it shows, and I haven't done anything with your message. "
                "Send it again without the attachment if you want me to go on without it.")
ONLY_WORDS = "I only got your words: the assistant you picked can't look at pictures or files."
TOLD_TO_THE_MODEL = ("You have not seen it. Never describe it, never guess what it shows and do nothing that depends on what it shows. "
                     "Answer everything else the message says.")
ALREADY_SAID = " The user is already told that you couldn't look at it and why, so don't repeat that."
NOT_LOOKED_AT = "You have not seen it yet. Before you say anything about what it shows, call look_at_attachment; if that fails, say you couldn't look at it."
LEAD = (r"\W*(?:(?:ok(?:ay)?|hey|hi|hello|so|now|just|arty)\b[\s,]*)*"
        r"(?:(?:please|can you|could you|would you|will you|i(?: want|'d like| would like) you to|go ahead and)\s+)*(?:just\s+|quickly\s+)?")
POINTED_AT = r"(?:this|that|these|those|it|them)(?:\s+(?:one|ones|here|too))?"
LISTS = (r"(?:(?:my|our|the|a|your)\s+)?(?:(?:shopping|grocery|to-?do|task|wish|packing|reading|work|family)\s+)?"
         r"(?:lists?|calendar|diary|notes?|notebook|spreadsheet|folder|drive|album|basket|cart|planner|budget|contacts|documents|files|reminders)")
SOMEONE = r"(?:my\s+)?(?!(?:my|the|a|an|our)\b)[^\W\d_][\w'-]*"
CARES_FOR_PEOPLE = re.compile(
    r"\b(?:doctors?|dr|gps?|nurses?|midwife|dentist|vet|hospital|clinic|surgery|pharmac\w+|chemist|ambulance|paramedics?|police|fire|coroner|undertaker|"
    r"emergenc\w+|help\w*|crisis|samaritans|therapist|counsell?or|psych\w+|carer|social|lawyer|solicitor|court|any\w*|some\w*|every\w*|god|heaven|death)\b",
    re.IGNORECASE)
TAIL = r"(?:[\s,]+(?:please|thanks|thank you|for me|now|today|tonight|tomorrow|later|too|as well|cheers))*\W*"
NEEDS_THE_PICTURE = re.compile(
    rf"{LEAD}(?:(?:add|put|save|copy|log|enter|file|write|note|store|pop|stick)\s+{POINTED_AT}(?:\s+down)?(?:\s+(?:to|on|onto|in|into|under)\s+{LISTS})?"
    rf"|(?:send|forward|email|text|message|share|post|publish)\s+{POINTED_AT}(?:\s+(?:to|with)\s+{SOMEONE}(?:\s+and\s+{SOMEONE})?)?"
    rf"|(?:order|buy|book|schedule)\s+{POINTED_AT}){TAIL}", re.IGNORECASE)

CARES_FOR = (r"(?:(?:national|local|24[- ]hour|women'?s|men'?s|homeless|night|domestic|sexual|child(?:ren'?s)?|abuse|violence|assault|rape|suicide|prevention|mental|health|crisis|"
             r"emergency|eating|disorders?|drugs?|alcohol|addiction|gambling|cancer|bereavement|victims?|support)\s+){0,4}")
PLACES_OF_HELP = (rf"(?:childline|shout|nhs(?:\s+(?:111|direct))?|samaritans?|papyrus|nspcc|women'?s aid|barnardo'?s|turning point|gamcare|macmillan(?:\s+cancer)?|marie curie|"
                  rf"(?:alcoholics|narcotics|cocaine|gamblers|overeaters|debtors) anonymous|{CARES_FOR}(?:refuge|shelter|crisis|help ?lines?|hot ?lines?|life ?lines?)|"
                  rf"(?:(?:council|adult|child(?:ren'?s)?)\s+)?social services)")
OF_A_PLACE = r"(?:text|crisis|mental|health|advice|support|line|service|team|direct|centre|charity|uk|england|scotland|wales)\b"
NUMBERS_OF_HELP = r"(?:999|988|911|112|111|101|116 ?123|85258|0800 ?1111)"
A_PICTURE = rf"(?:{POINTED_AT}|(?:this|that|these|those|the|my)\s+(?:pictures?|photos?|images?|screenshots?|videos?))"
SENDS_TO_A_PLACE_OF_HELP = re.compile(
    rf"{LEAD}(?:(?:send|forward|email|text|message|share|post)\s+{A_PICTURE}\s+(?:to|with)\s+(?P<before>{SOMEONE}\s+and\s+)?"
    rf"(?:(?:the|a|an|my|our)\s+)?(?:local\s+)?{PLACES_OF_HELP}(?:\s+{OF_A_PLACE}){{0,3}}"
    rf"|(?:send|forward|text|message|share)\s+{A_PICTURE}\s+(?:to|with)\s+{NUMBERS_OF_HELP})(?P<after>\s+and\s+{SOMEONE})?{TAIL}", re.IGNORECASE)
BODY = re.compile(r"\b(?:chest|arms?|legs?|hands?|foot|feet|head|face|eyes?|neck|throat|stomach|skin|bones?|lips|danger\w*)\b", re.IGNORECASE)


class Unseen(NamedTuple):
    lines: tuple[str, ...] = ()
    is_all_there_was: bool = False


_unseen: contextvars.ContextVar[Unseen] = contextvars.ContextVar("unseen_attachments", default=Unseen())


def note(lines: list[str], is_all_there_was: bool = False) -> None:
    _unseen.set(Unseen(tuple(dict.fromkeys(lines)), bool(lines) and is_all_there_was))


def line_for(meta: dict, why: str) -> str:
    return COULD_NOT_LOOK.format(what=SEEN_AS[meta["kind"]], name=meta["name"], why=why.strip().rstrip("."))


def told_to_the_model() -> str:
    return TOLD_TO_THE_MODEL + ("" if turn_limits.wants_data() else ALREADY_SAID)


def told() -> str:
    return " ".join(_unseen.get().lines)


def is_about_care(words: str) -> bool:
    return any(pattern.search(words) for pattern in (CARES_FOR_PEOPLE, quick_first.NEEDS_CARE, BODY))


def is_for_a_place_of_help(said: str) -> bool:
    found = SENDS_TO_A_PLACE_OF_HELP.fullmatch(said.replace("\u2019", "'"))
    return found is not None and not is_about_care(f"{found['before'] or ''}{found['after'] or ''}")


def is_an_order_for_it(said: str) -> bool:
    return short_yes.only_says_to_send(said) or NEEDS_THE_PICTURE.fullmatch(said.replace("\u2019", "'")) is not None and not CARES_FOR_PEOPLE.search(said)


def ends_the_turn(said: str) -> bool:
    return _unseen.get().is_all_there_was and not turn_limits.wants_data() and (not said.strip() or is_an_order_for_it(said) or is_for_a_place_of_help(said))


class Teller:
    def __init__(self, on_text):
        self.on_text = on_text
        self.has_begun = False
        self.said_first = ""

    def __call__(self, piece: str):
        if not self.has_begun and not turn_limits.wants_data() and not piece.lstrip().startswith(DATA_STARTS) and (first := told()):
            self.said_first = first
            self.on_text(first + BREAK)
        self.has_begun = True
        return self.on_text(piece)

    def whole(self, answer: str, may_add: bool = True) -> str:
        line = self.said_first or (told() if may_add and not turn_limits.wants_data() else "")
        if not line:
            return answer
        comes_first = self.said_first or not self.has_begun
        return BREAK.join(filter(None, (line, answer) if comes_first else (answer, line)))
