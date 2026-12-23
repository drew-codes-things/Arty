import json
import logging
import os
import re
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import calendar_feed
import chat_switch
import everyday_talk
import own_words
import tryout_places
import turn_manner

log = logging.getLogger("brain")

STATE_FILE = Path(os.environ.get("FOLLOW_UPS_STATE", "/srv/ai/brain/state/follow-ups.json"))
EVENT_KINDS = (r"driving tests?|exams?|tests?|mocks?|finals|interviews?|appointments?|operations?|surgery|scans?|"
               r"check-?ups?|matche?s|gigs?|concerts?|presentations?|vivas?|auditions?|hearings?|races?|marathons?|"
               r"recitals?|first day")
NOT_DESCRIBING = (r"(?:has|have|had|having|got|gets|is|are|was|were|be|been|his|her|hers|their|its|it|said|says|to|for|a|an|"
                  r"the|my|your|our|and|or|of|in|on|at|with|take|taking|about|after|before|from|that|this|than|so|but|"
                  r"me|him|them|us|i|we|you|he|she|they|do|did|does|revise|revising|study|studying|write|writing|"
                  r"results?|day)")
DESCRIBING = rf"(?:(?!{NOT_DESCRIBING}\b)[a-z][\w-]*\s+){{0,2}}?"
NOT_THE_EVENT = (r"(?!(?:\s+|-)(?:conditions?|suites?|scheduler|failing|fails|failed|running|runs|cases?|results?|scripts?|"
                 r"runners?|data|files?|framework|coverage|passing|passes|questions?|papers?|prep|preparation|tips|notes|"
                 r"tracks?|car|bikes?|shoes|centre|center|room|slots?|bot|app|code|environment|server|plan)\b)"
                 r"(?!\s+to\s+(?:write|do|finish|submit|mark|fix|run|grade|code|debug)\b)")
RELATIONS = (r"girlfriend|boyfriend|wife|husband|partner|son|daughter|kids?|child|mum|mom|dad|mother|father|brother|"
             r"sister|flatmate|roommate|housemate|friend|boss|colleague|cousin|nan|gran\w*|uncle|aunt(?:ie)?|niece|"
             r"nephew|neighbou?r")
HAS_ONE = r"(?:has|have|has got|['\u2019]s got|is having|['\u2019]s having|got)\s+(?:a|an|his|her|their|the)\s+"
HAS_THIRD_PERSON = r"(?:has|has got|['\u2019]s got|is having|['\u2019]s having)\s+(?:a|an|his|her|their|the)\s+"
OPENERS = r"(?:just|finally|still|now|already|actually|also|so|and|oh|yay|ok|okay|well|guess what|anyway)"
RELATIVE_HAS = (rf"(?i:\b(?:my|our)\s+(?P<relative_has>{RELATIONS})\s*{HAS_ONE}(?P<relative_had>{DESCRIBING})"
                rf"(?P<relative_had_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
RELATIVES = (rf"(?i:\b(?:my|our)\s+(?P<relative>[a-z]+)['\u2019]s\s+(?P<relatives>{DESCRIBING})"
             rf"(?P<relatives_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
NAMED = (rf"\b(?P<name>[A-Z][a-z]+)['\u2019]s\s+(?i:(?P<named>{DESCRIBING})(?P<named_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
NAMED_HAS = (rf"\b(?P<name_has>[A-Z][a-z]+)\s+(?i:{HAS_THIRD_PERSON}(?P<name_had>{DESCRIBING})"
             rf"(?P<name_had_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
MINE = rf"(?i:\bmy\s+(?P<mine>{DESCRIBING})(?P<mine_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})"
HAVE_ONE = (rf"(?i:\bI(?:['\u2019]ve| have| am having|['\u2019]m having)?\s+(?:got\s+)?(?:an?|the)\s+"
            rf"(?P<had>{DESCRIBING})(?P<had_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
STARTS_WITH_ONE = (rf"(?i:^\W*(?:{OPENERS}\s+)*(?:got|have|['\u2019]ve got)\s+(?:an?|the)\s+(?P<bare>{DESCRIBING})"
                   rf"(?P<bare_kind>{EVENT_KINDS})\b{NOT_THE_EVENT})")
NOT_A_NAME = frozenset({
    "today", "tomorrow", "tonight", "yesterday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "next", "last", "this", "that", "it", "what", "there", "here", "who", "everyone", "nobody", "somebody",
    "someone", "everybody", "anybody", "let", "he", "she", "they", "how", "where", "when", "why", "i", "we", "you", "my",
    "the", "and", "but", "so", "if", "also", "then", "well", "just", "finally", "still", "now", "already", "actually",
    "only", "maybe", "even", "really", "anyway", "guess", "one", "mine", "yours", "maths", "math", "english", "science",
    "history", "physics", "chemistry", "biology", "geography", "french", "spanish", "german", "art", "music", "drama",
    "economics", "law", "business", "computing", "psychology", "sociology", "politics", "philosophy", "year", "class",
    "school", "uni", "college", "work", "everything", "nothing", "something"})
DAY_NAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
         r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
DAY_NUMBER = r"\d{1,2}(?:st|nd|rd|th)?"
DATE_TEXT = (
    rf"\b(?:{DAY_NAME}\s+(?:the\s+)?)?(?:{DAY_NUMBER}\s+(?:of\s+)?{MONTH}|{MONTH}\s+(?:the\s+)?{DAY_NUMBER})\b|"
    rf"\b(?:{DAY_NAME}\s+(?:the\s+)?)?\d{{1,2}}(?:st|nd|rd|th)\b|\b(?:today|tonight|tomorrow|{DAY_NAME})\b|"
    r"\b\d{1,2}/\d{1,2}\b|\b\d{4}-\d{2}-\d{2}\b")
DATE = re.compile(DATE_TEXT, re.IGNORECASE)
CLOCK_TEXT = r"(?:\s+(?:at|from)\s+[\w:.]+(?:\s*[ap]m)?)?"
OWN_KIND = (r"(?:(?:job|driving|theory|big|final|first|last|second|mock|maths?|english|science|history|physics|chemistry|biology|french|"
            r"spanish|german|music|piano|dentist|doctor['\u2019]?s?|hospital|work|uni|college|school)\s+){0,2}")
NOTHING_ELSE = (rf"(?:exams?|tests?|mocks?|interviews?|appointments?|operation|surgery|scans?|check-?ups?|presentations?|viva|audition|"
                rf"hearing)(?=\s+(?:is\s+)?(?:on\s+|this\s+|next\s+)?(?:{DATE_TEXT}){CLOCK_TEXT}\W*$)")
ONLY_THE_EVENT = rf"(?i:^\W*(?:{OPENERS}\s+)*(?P<alone>{OWN_KIND})(?P<alone_kind>{NOTHING_ELSE}))"
EVENT = re.compile("|".join((RELATIVE_HAS, RELATIVES, NAMED, NAMED_HAS, MINE, HAVE_ONE, STARTS_WITH_ONE, ONLY_THE_EVENT)))
ONLY_A_DATE = re.compile(rf"(?i)^\W*(?:on|this|next|it['\u2019]s|it is)?\s*(?:{DATE_TEXT})"
                         rf"{CLOCK_TEXT}\W*$")
PAST_LAST = rf"last\s+(?:week|night|month|year|time|term|{DAY_NAME})"
NOT_GOING_AHEAD = re.compile(rf"(?i)\b(?:was|went|had|did|yesterday|{PAST_LAST}|cancel\w*|postponed|called off|"
                             r"moved|rescheduled|pushed back|put back|don['\u2019]?t have|haven['\u2019]?t got|no longer|"
                             r"isn['\u2019]?t|not)\b")
CALLED_OFF = re.compile(r"(?i)\b(?:cancel\w*|called off|not happening|off now)\b")
POSTPONING = r"(?:postponed|rescheduled|pushed back|put back|moved)"
POSTPONED = re.compile(
    rf"(?i)\b{POSTPONING}\s+(?:(?:my|the|our|his|her|their|\w+['\u2019]s)\s+)?(?:[\w-]+\s+){{0,2}}?(?:{EVENT_KINDS})\b|"
    rf"\b(?:{EVENT_KINDS})\b(?:\s+(?:on|this|next)\s+\w+)?(?:['\u2019]s\s+been|\s+(?:(?:has|have|had)\s+)?"
    rf"(?:been|was|were|got|gets|is|are|['\u2019]s)(?:\s+been)?)\s+{POSTPONING}\b")
HEDGE_MAY = (r"(?<!\d )(?<!\d)(?<!\dst )(?<!\dnd )(?<!\drd )(?<!\dth )(?<!\bin )(?<!\bon )(?<!\bof )"
             r"may(?=\s+(?:be|get|have|well|not|cancel)\b)")
NOT_REALLY_CALLED_OFF = re.compile(rf"(?i)\b(?:hope\w*|if|unless|in case|might|{HEDGE_MAY}|"
                                   r"could|worried|afraid|scared|"
                                   r"isn['\u2019]?t|aren['\u2019]?t|not|never|won['\u2019]?t|wasn['\u2019]?t|"
                                   r"hasn['\u2019]?t|haven['\u2019]?t|don['\u2019]?t|doesn['\u2019]?t)\b")
LONG_AGO = re.compile(rf"(?i)\blast\s+(?:week|month|year|time|term|{DAY_NAME})\b")
UNKNOWN_DAY = "unknown"
MOVED_TO = re.compile(r"(?i)\b(?:moved|rescheduled|pushed back|put back|changed|postponed)\s+(?:to|till|until|for)\b")
NOT_A_STATEMENT = re.compile(r"(?i)^\W*(?:do|does|did|if|when|whether|should|shall|can|could|will|would|is|are|am|"
                             r"how|what|why|where|unless|in case)\b")
HEDGED = re.compile(r"(?i)\b(?:I think|maybe|might be|not sure|or the|or on)\b")
CLAUSE = re.compile(r"[^,;]+")
CONTRAST = re.compile(r"(?i)\s+(?:but|although|though|because)\s+")
SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
SPACES = re.compile(r"[^\S\n]+")
MOST_CHARS_READ = 4000
READ_FROM_EACH_END = MOST_CHARS_READ // 2
FOLLOW_UP_DELAY = timedelta(hours=3)
HEALTH_DELAY = timedelta(hours=1)
EVENING_HOUR = 18
QUIET_FROM_HOUR = 22
QUIET_UNTIL_HOUR = 9
MAX_DAYS_AHEAD = 366
RECENTLY_PASSED_DAYS = 30
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
MAX_KEPT = 50
MOST_ABOUT_CHARS = 200
LATEST_MOMENT = datetime(9999, 1, 1).timestamp()
MOST_DAYS_OVERDUE = 3
HEALTH_MOST_DAYS_OVERDUE = 1
MINE_OWNER = "me"
HEALTH_KINDS = frozenset({"appointment", "appointments", "operation", "operations", "surgery", "scan", "scans",
                          "check-up", "check-ups", "checkup", "checkups", "hearing", "hearings"})
HEALTH_QUESTION_TODAY = "How did today go?"
HEALTH_QUESTION_YESTERDAY = "How did yesterday go?"
PLAN = "plan"
PLAN_VERBS = (r"(?:ring|call|phone|e-?mail|text|message|book|cancel|order|buy|pay|renew|return|collect|pick up|drop off|hand in|submit|"
              r"send off|send|post|finish|fix|clean|tidy|mow|paint|bake|cook|apply for|speak to|talk to|chat to|visit|sort out|"
              r"register for|sign up for|reply to|write to|chase|chase up)")
I_WILL = r"I(?:['\u2019]ll| will|['\u2019]m going to| am going to|['\u2019]m gonna| have to|['\u2019]ve got to| need to| must|['\u2019]m planning to)"
NOT_IN_A_PLAN = (r"(?:you|your|yours|u|it|that|this|them|him|her|one|those|these|something|someone|everything|and|or|so|then|because|before|"
                 r"after|when|if|at|by|on|in|about|for|with|from|to|this|next|again|first|as|until|till|of|today|tonight|tomorrow|"
                 rf"{DAY_NAME})")
PLAN_STATED = re.compile(
    rf"^\W*(?:(?:{OPENERS}|but|right|yeah|yes|ok|okay|arty|hi|hey|then|(?:on\s+)?(?:{DATE_TEXT})(?:\s+(?:morning|afternoon|evening|night))?)"
    rf"\W+)*(?i:{I_WILL})\s+(?:(?:also|just|finally|definitely|try and|try to)\s+)?"
    rf"(?P<doing>{PLAN_VERBS})\s+(?P<thing>(?:(?!{NOT_IN_A_PLAN}\b)[a-z][a-z'\u2019-]*\s*){{1,5}})", re.IGNORECASE)
NOT_FIRM = re.compile(r"\b(?:if|unless|probably|might|hopefully|whenever|could|would|wish|every|each|always|usually|remind|said|says)\b",
                      re.IGNORECASE)
TOO_PRIVATE = re.compile(r"\b(?:funeral|undertaker|hospice|hospital|clinic|police|solicitor|lawyer|court|therapist|counsell?or|samaritans|"
                         r"ex|bailiffs?|probation|test results|grave|will|weapons?|drugs?|dealer)\b", re.IGNORECASE)
NOT_A_THING = re.compile(r"(?i)^(?:work|up|off|out|early|late)\b")
IN_THE_EVENING = re.compile(r"(?i)\b(?:tonight|evening|night)\b")
LATE_START_HOUR = 20
SAYS_NOT_WHICH = frozenset({"big", "huge", "massive", "important", "major", "scary", "dreaded", "horrible", "awful", "stupid", "upcoming", "next"})
TOLD = re.compile(
    r"(?i)\b(?:went|was|were|passed|failed|aced|smashed|nailed|bombed|flunked|survived|did|done|finished|over|got through|got the (?:job|part)|"
    r"got (?:it|in)|had|missed|bottled)\b")
IT_WENT = re.compile(r"(?i)^\W*(?:(?:it|that|today|all|everything|yesterday|yeah|yes|oh|well|so)\W+)*went\s+(?:\w+\s+){0,2}\w+\W*$|"
                     r"^\W*(?:(?:yeah|yes|oh|well|so|guess what)\W+)*I(?:['\u2019]ve)?\s+(?:just\s+)?(?:passed|failed|aced|nailed|smashed|"
                     r"bombed|got (?:it|in|the job|the part|the offer))\b")
PLAN_IS_OVER = re.compile(
    r"(?i)\b(?:already|done|sorted|finished|cancel\w*|forget|no longer|not|instead|never ?mind|dropped|rang|sent|paid|bought|got|did|spoke|"
    r"went|wrote|I(?:['\u2019]ve)?\s+\w+ed)\b|n['\u2019]?t\b")
NOT_GOING = re.compile(r"(?i)\b(?:not going to|not doing|pulled out of|withdrew from|dropped out of|backed out of|turned down|(?:is|are)\s+off|"
                       r"no longer|not having)\b|['\u2019]s\s+off\b")
PUT_OFF = r"(?:cancel+ed|called off|postponed|rescheduled|moved|pushed back|put back|put off|scrapped|binned off)"
OFF_WITHOUT_A_NAME = re.compile(
    r"^\W*(?:(?:yeah|yes|no|oh|well|so|ugh|sadly|unfortunately|actually|turns out|guess what|and|but|in the end|sorry)\W+)*(?:"
    rf"(?:it|that|this)(?:['\u2019]?s| is| was| got| has| had)(?: just)?(?: been| got)? (?:{PUT_OFF}|off)|"
    r"(?:it|that)(?: is|['\u2019]?s) not (?:happening|going ahead|on)|(?:it|that) isn['\u2019]?t (?:happening|going ahead|on)|"
    r"(?:it|that) (?:didn['\u2019]?t|did not|never) (?:happen|happened|go ahead|went ahead)|"
    rf"they(?:['\u2019]ve| have)?(?: just)? (?:{PUT_OFF}(?: it| on me)?|called it off|put it (?:off|back)|pushed it back)|"
    r"i (?:didn['\u2019]?t|did not|never|couldn['\u2019]?t|can['\u2019]?t|won['\u2019]?t) (?:go|went|make it|turn up|get it|get in|do it)|"
    r"i(?:['\u2019]?m| am) not (?:going|doing it)|i (?:pulled|dropped|backed|bottled) (?:out|it)(?: of it)?|i (?:missed|skipped|quit|cancel+ed) it|"
    r"i quit(?: too)?|i gave up(?: on it)?|i had to (?:skip|miss|cancel) it|they (?:said no|turned me down|rejected me|didn['\u2019]?t want me)|"
    r"i (?:got|was) (?:rejected|turned down)|they(?:['\u2019]ve)? (?:went with|picked|chose) (?:someone|somebody) else"
    r")(?:\s+(?:any ?more|now|today|yesterday|after all|in the end|again|too|either|though|last minute|this morning|last night))*\W*$",
    re.IGNORECASE)
SOMEONE_ELSES = re.compile(r"(?i)\b(?:his|her|their)\b")
STOP_ASKING = re.compile(
    chat_switch.OPENING + r"(?:(?:stop|quit)\s+asking(?:\s+me)?|(?:don['\u2019]?t|do not|never)\s+ask\s+me)(?P<rest>(?:\s+again|\s+any ?more)?"
    r"(?:\s+(?:about|how)\s+(?P<what>[^.?!]{1,60}?))?)" + chat_switch.CLOSING, re.IGNORECASE)
ANY_OF_THEM = re.compile(r"(?i)^(?:it|that|this|them|things|stuff|any of (?:it|that|them)|how things)?(?:\s*(?:went|go|goes|are going|all))*$")
WONT_ASK = "Okay, I won't ask about that."
TOOL = "follow_up"
CHECK_IN = re.compile(r"(?:How did .{1,80} go|Did you manage to .{1,80})\?\s*$")
QUIET_DAYS = 7
MOST_TOLD_CHARS = 1000
QUIET_UNTIL = "quiet_until"
TRIED_ON = "tried_on"
MOST_REPLY_CHARS = 700
NOT_CHAT = re.compile(r"```|^\s*[\[{<]|^\s*\|", re.MULTILINE)
_lock = threading.Lock()


@dataclass(frozen=True)
class Mention:
    about: str
    kind: str
    owner: str
    detail: str

    @property
    def is_mine(self) -> bool:
        return self.owner == MINE_OWNER


@dataclass(frozen=True)
class Event:
    about: str
    kind: str
    at: datetime
    all_day: bool
    is_mine: bool
    owner: str = MINE_OWNER
    detail: str = ""


@dataclass(frozen=True)
class Change:
    mention: Mention
    old_day: str | None = None
    new: Event | None = None
    postponed: bool = False


def described(words: str, kind: str) -> str:
    return " ".join(f"{words} {kind}".split()).lower()


def detail_of(words: str) -> str:
    return " ".join((words or "").split()).lower()


def possessive(owner: str) -> str:
    return f"{owner}'" if owner.endswith("s") else f"{owner}'s"


def mention_from(match: re.Match) -> Mention | None:
    for owner_group, words, kind in (("relative_has", "relative_had", "relative_had_kind"),
                                     ("relative", "relatives", "relatives_kind")):
        if match[owner_group]:
            relative = match[owner_group].lower()
            return Mention(f"your {possessive(relative)} {described(match[words], match[kind])}", match[kind].lower(), relative,
                           detail_of(match[words]))
    for owner_group, words, kind in (("name", "named", "named_kind"), ("name_has", "name_had", "name_had_kind")):
        if match[owner_group]:
            if match[owner_group].lower() in NOT_A_NAME:
                return None
            return Mention(f"{match[owner_group]}'s {described(match[words], match[kind])}", match[kind].lower(),
                           match[owner_group], detail_of(match[words]))
    for words, kind in (("mine", "mine_kind"), ("had", "had_kind"), ("bare", "bare_kind"), ("alone", "alone_kind")):
        if match[kind]:
            return Mention(f"your {described(match[words], match[kind])}", match[kind].lower(), MINE_OWNER,
                           detail_of(match[words]))
    return None


def mentions_in(text: str) -> list[Mention]:
    return [mention for match in EVENT.finditer(text) if (mention := mention_from(match))]


def is_a_plain_statement(sentence: str) -> bool:
    return not (sentence.rstrip().endswith("?") or NOT_A_STATEMENT.search(sentence) or HEDGED.search(sentence))


def dates_in(text: str) -> int:
    return len(DATE.findall(text))


def has_just_passed(at: datetime, text: str, now: datetime) -> bool:
    if YEAR.search(text):
        return False
    try:
        a_year_earlier = at.replace(year=at.year - 1).date()
    except ValueError:
        return False
    return now.date() - timedelta(days=RECENTLY_PASSED_DAYS) <= a_year_earlier < now.date()


def event_time(text: str, now: datetime) -> tuple[datetime, bool] | None:
    try:
        at, all_day, repeats = calendar_feed.parse_when(text, now)
    except ValueError:
        return None
    if all_day and IN_THE_EVENING.search(text):
        at, all_day = at.replace(hour=LATE_START_HOUR), False
    if repeats or at.date() < now.date() or at - now > timedelta(days=MAX_DAYS_AHEAD) or has_just_passed(at, text, now):
        return None
    return at, all_day


def parts_of(sentence: str) -> list[str]:
    return [part for clause in CLAUSE.findall(sentence) for part in CONTRAST.split(clause) if part.strip()]


def with_its_date(parts: list[str], index: int) -> str:
    part = parts[index]
    if dates_in(part):
        return part
    for neighbour in (index - 1, index + 1):
        if 0 <= neighbour < len(parts) and ONLY_A_DATE.match(parts[neighbour]):
            return f"{part} {parts[neighbour]}"
    return part


def timed(mention: Mention, when: tuple[datetime, bool] | None) -> Event | None:
    if not when:
        return None
    return Event(mention.about, mention.kind, when[0], when[1], mention.is_mine, mention.owner, mention.detail)


def day_of(text: str, now: datetime) -> str | None:
    if dates_in(text) != 1:
        return None
    try:
        return calendar_feed.parse_when(text, now)[0].date().isoformat()
    except ValueError:
        return None


def is_really_off(part: str, called_off: re.Match) -> bool:
    hedged = any(hedge.start() < called_off.start() for hedge in NOT_REALLY_CALLED_OFF.finditer(part))
    return not (hedged or LONG_AGO.search(part))


def readable(text: str) -> str:
    spaced = SPACES.sub(" ", text or "")
    if len(spaced) <= MOST_CHARS_READ:
        return spaced
    return f"{spaced[:READ_FROM_EACH_END]}\n{spaced[-READ_FROM_EACH_END:]}"


def changes_in(text: str, now: datetime) -> tuple[list[Event], list[Change]]:
    events, changes = [], []
    for sentence in SENTENCE.findall(readable(text)):
        if not is_a_plain_statement(sentence):
            continue
        parts = parts_of(sentence)
        for index, part in enumerate(parts):
            moved = MOVED_TO.search(part)
            if moved:
                before, after = part[:moved.start()], part[moved.end():]
                new_when, old_day = event_time(after, now) if dates_in(after) == 1 else None, day_of(before, now)
                changes += [Change(mention, old_day, timed(mention, new_when)) for mention in mentions_in(before)]
                continue
            called_off = CALLED_OFF.search(part) or POSTPONED.search(part)
            if called_off:
                if is_really_off(part, called_off):
                    is_postponed, day = not CALLED_OFF.search(part), day_of(part, now)
                    changes += [Change(mention, day, postponed=is_postponed) for mention in mentions_in(part)]
                continue
            dated = with_its_date(parts, index)
            if dates_in(dated) != 1 or NOT_GOING_AHEAD.search(part):
                continue
            mentions = mentions_in(part)
            when = event_time(dated, now) if mentions else None
            events += [event for mention in mentions if (event := timed(mention, when))]
    return events, changes


def events_in(text: str, now: datetime | None = None) -> list[Event]:
    return changes_in(text, now or datetime.now())[0]


def outside_quiet_hours(moment: datetime) -> datetime:
    if moment.hour >= QUIET_FROM_HOUR:
        return (moment + timedelta(days=1)).replace(hour=QUIET_UNTIL_HOUR, minute=0, second=0, microsecond=0)
    if moment.hour < QUIET_UNTIL_HOUR:
        return moment.replace(hour=QUIET_UNTIL_HOUR, minute=0, second=0, microsecond=0)
    return moment


def ask_time(event: Event, now: datetime) -> datetime:
    evening = event.at.replace(hour=EVENING_HOUR, minute=0, second=0, microsecond=0)
    if event.kind in HEALTH_KINDS:
        after = evening if event.all_day else max(evening, event.at + HEALTH_DELAY)
    else:
        after = evening if event.all_day else event.at + FOLLOW_UP_DELAY
    return outside_quiet_hours(max(after, now + FOLLOW_UP_DELAY))


def state_file() -> Path:
    return tryout_places.place(STATE_FILE)


def is_a_moment(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= LATEST_MOMENT


def is_a_day(value) -> bool:
    try:
        return value == UNKNOWN_DAY or bool(datetime.strptime(value, "%Y-%m-%d"))
    except (TypeError, ValueError):
        return False


def is_whole(item) -> bool:
    if not isinstance(item, dict):
        return False
    if QUIET_UNTIL in item:
        return is_a_moment(item[QUIET_UNTIL])
    if TRIED_ON in item:
        return is_a_day(item[TRIED_ON])
    words = [item.get("about"), item.get("kind")]
    has_words = all(isinstance(word, str) and word.strip() and word.isprintable() and len(word) <= MOST_ABOUT_CHARS for word in words)
    is_on_hold = item.get("day") == UNKNOWN_DAY and "ask_at" in item and item["ask_at"] is None
    return has_words and is_a_day(item.get("day")) and (is_on_hold or is_a_moment(item.get("ask_at")))


def _load() -> list[dict]:
    try:
        saved = json.loads(state_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as error:
        log.warning("couldn't read the follow-ups file, starting it afresh: %s", type(error).__name__)
        return []
    if not isinstance(saved, list):
        log.warning("the follow-ups file holds no list, starting it afresh")
        return []
    whole = [item for item in saved if is_whole(item)]
    if len(whole) < len(saved):
        log.warning("dropped %d damaged follow-ups", len(saved) - len(whole))
    return whole


def _save(items: list[dict]):
    state_file().parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file().with_suffix(".tmp")
    marks = [item for item in items if "about" not in item]
    events = [item for item in items if "about" in item]
    temporary.write_text(json.dumps([*marks, *events[-MAX_KEPT:]], indent=1), encoding="utf-8")
    temporary.replace(state_file())


def is_the_same(item: dict, owner: str, kind: str, detail: str) -> bool:
    if item.get("asked"):
        return False
    same_kind = str(item.get("kind") or "").rstrip("s") == kind.rstrip("s")
    same_owner = str(item.get("owner") or MINE_OWNER).lower() == owner.lower()
    known_detail = str(item.get("detail") or "")
    return same_owner and same_kind and (not detail or not known_detail or detail == known_detail)


def matching_items(items: list[dict], mention: Mention, day: str | None, today: str) -> list[dict]:
    alike = [item for item in items if is_the_same(item, mention.owner, mention.kind, mention.detail)]
    if day:
        return [item for item in alike if item.get("day") == day]
    upcoming = sorted((item for item in alike if str(item.get("day")) >= today), key=lambda item: str(item.get("day")))
    return upcoming[:1]


def new_item(event: Event, now: datetime) -> dict:
    return {"about": event.about, "kind": event.kind, "owner": event.owner, "detail": event.detail,
            "day": event.at.date().isoformat(), "ask_at": ask_time(event, now).timestamp(), "asked": False}


def naming_words(item: dict) -> list[str]:
    return [word for word in re.findall(r"[a-z][\w-]+", str(item.get("detail") or "").lower()) if word not in ("the", "your", "an")]


def telling_detail(item: dict) -> str:
    return " ".join(word for word in str(item.get("detail") or "").split() if word not in SAYS_NOT_WHICH)


def is_one_event(item: dict, other: dict) -> bool:
    if item.get("day") != other["day"] or str(item.get("owner") or MINE_OWNER) != str(other.get("owner") or MINE_OWNER):
        return False
    known, new = ({**one, "detail": telling_detail(one)} for one in (item, other))
    is_alike = is_the_same({**known, "asked": False}, str(other.get("owner") or MINE_OWNER), str(other["kind"]), new["detail"])
    return is_alike or not set(naming_words(known)).isdisjoint(naming_words(new))


def add_event(items: list[dict], event: Event, now: datetime):
    day = event.at.date().isoformat()
    if any(item.get("asked") and is_one_event(item, new_item(event, now)) for item in items):
        return
    items[:] = [item for item in items
                if not (item.get("day") == UNKNOWN_DAY and is_the_same(item, event.owner, event.kind, event.detail))]
    for item in items:
        if item.get("day") == day and is_the_same(item, event.owner, event.kind, event.detail):
            if len(event.about) > len(str(item.get("about") or "")):
                item.update(about=event.about, detail=event.detail)
            return
    items.append(new_item(event, now))
    log.info("follow-up noted: %s on %s", event.about, day)


def apply_change(items: list[dict], change: Change, now: datetime) -> list[dict]:
    gone = matching_items(items, change.mention, change.old_day, now.date().isoformat())
    if change.postponed:
        for item in gone:
            item.update(day=UNKNOWN_DAY, ask_at=None)
            log.info("follow-up on hold, postponed with no new date: %s", item.get("about"))
        return items
    for item in gone:
        log.info("follow-up %s: %s on %s", "moved" if change.new else "dropped", item.get("about"), item.get("day"))
    kept = [item for item in items if not any(item is old for old in gone)]
    if change.new:
        add_event(kept, change.new, now)
    return kept


def words_as_yours(words: str) -> str:
    swaps = {"my": "your", "our": "your", "me": "you", "myself": "yourself", "mine": "yours"}
    return " ".join(swaps.get(word.lower(), word) for word in words.split())


def plan_in(part: str, dated: str, now: datetime) -> Event | None:
    stated = PLAN_STATED.search(part)
    if not stated or dates_in(dated) != 1 or NOT_GOING_AHEAD.search(part[stated.end("doing"):]):
        return None
    if TOO_PRIVATE.search(stated["thing"]) or NOT_A_THING.match(stated["thing"]):
        return None
    when = event_time(dated, now)
    if not when:
        return None
    thing = words_as_yours(stated["thing"])
    return Event(f"{stated['doing'].lower()} {thing}", PLAN, when[0], when[1], True, detail=thing.lower())


def plans_in(text: str, now: datetime) -> list[Event]:
    plans = []
    for sentence in SENTENCE.findall(own_words.plainly_said(text)):
        if not is_a_plain_statement(sentence) or NOT_FIRM.search(sentence):
            continue
        parts = parts_of(sentence)
        plans += [plan for index, part in enumerate(parts) if (plan := plan_in(part, with_its_date(parts, index), now))]
    return plans


def add_plan(items: list[dict], plan: Event, now: datetime):
    items[:] = [item for item in items if item.get("asked") or item.get("kind") != PLAN or item.get("about") != plan.about
                or item.get("day") == plan.at.date().isoformat()]
    add_event(items, plan, now)


def names_the_thing(item: dict, part: str) -> bool:
    words = naming_words(item)
    if item.get("kind") == PLAN:
        return bool(words) and bool(re.search(rf"(?i)\b{re.escape(words[-1])}\b", part))
    names = [str(item.get("kind") or "").rstrip("s"), *words]
    return any(re.search(rf"(?i)\b{re.escape(name)}s?\b", part) for name in names if name)


def is_about(item: dict, part: str, mentions: list[Mention]) -> bool:
    if not names_the_thing(item, part):
        return False
    owner = str(item.get("owner") or MINE_OWNER)
    if SOMEONE_ELSES.search(part) and owner == MINE_OWNER and item.get("kind") != PLAN:
        return False
    return not mentions or any(is_the_same(item, mention.owner, mention.kind, mention.detail) for mention in mentions)


def is_settled_by(item: dict, part: str, mentions: list[Mention], today: str) -> bool:
    has_come = str(item.get("day")) <= today
    if has_come and item.get("kind") != PLAN and IT_WENT.search(part):
        return True
    if not is_about(item, part, mentions):
        return False
    if item.get("kind") == PLAN:
        return not PLAN_STATED.search(part) and (has_come or bool(PLAN_IS_OVER.search(part)))
    if has_come and TOLD.search(part):
        return True
    called_off = CALLED_OFF.search(part) or NOT_GOING.search(part)
    return bool(called_off) and not mentions and is_really_off(part, called_off)


def meant_without_a_name(waiting: list[dict], today: str) -> list[dict]:
    has_come = [item for item in waiting if str(item["day"]) <= today]
    coming = sorted((item for item in waiting if item["day"] != UNKNOWN_DAY), key=lambda item: item["day"])
    return has_come or coming[:1]


def settle_what_was_told(items: list[dict], text: str, now: datetime) -> bool:
    waiting = [item for item in items if is_waiting(item, now)]
    if not waiting:
        return False
    today, settled = now.date().isoformat(), False
    for sentence in SENTENCE.findall(text[:MOST_TOLD_CHARS]):
        parts = [] if NOT_A_STATEMENT.search(sentence) else parts_of(sentence)
        for part in parts:
            if part.rstrip().endswith("?"):
                continue
            mentions = mentions_in(part)
            unnamed = meant_without_a_name(waiting, today) if OFF_WITHOUT_A_NAME.match(part) else []
            for item in waiting:
                if any(item is meant for meant in unnamed) or is_settled_by(item, part, mentions, today):
                    item["asked"] = settled = True
    return settled


def says_something_new(text: str, now: datetime | None = None) -> bool:
    now = now or datetime.now()
    events, changes = changes_in(text, now)
    return bool(events or plans_in(text, now) or any(change.new for change in changes)) and everyday_talk.is_plainly_everyday(text)


def remember_events(text: str, now: datetime | None = None, may_add: bool = True) -> list[Event]:
    now = now or datetime.now()
    own = own_words.before_anything_made_up(own_words.without_other_voices(text))
    events, changes = changes_in(own, now)
    plans = plans_in(text, now)
    if (events or plans or changes) and not (may_add and everyday_talk.is_plainly_everyday(text)):
        events, plans, changes = [], [], [replace(change, new=None) for change in changes]
    with _lock:
        items = _load()
        settled = settle_what_was_told(items, own, now)
        if not (events or changes or plans or settled):
            return []
        for plan in plans:
            add_plan(items, plan, now)
        for change in changes:
            items = apply_change(items, change, now)
        for event in events:
            add_event(items, event, now)
        _save(items)
    return events + plans


def keep_quiet_for_days(now: datetime | None = None):
    until = ((now or datetime.now()) + timedelta(days=QUIET_DAYS)).timestamp()
    with _lock:
        items = _load()
        _save([*(item for item in items if QUIET_UNTIL not in item), {QUIET_UNTIL: max(until, quiet_until(items)), "asked": True}])


def is_a_quiet_time(now: datetime | None = None) -> bool:
    return (now or datetime.now()).timestamp() < quiet_until(_load())


def quiet_until(items: list[dict]) -> float:
    return max((float(item[QUIET_UNTIL]) for item in items if QUIET_UNTIL in item), default=0.0)


def stop_asking_reply(said: str, reply_before: str = "") -> str | None:
    asked_to_stop = STOP_ASKING.match(said or "") if own_words.are_their_own(said or "") else None
    if not asked_to_stop:
        return None
    what = asked_to_stop["what"] or ""
    was_just_asked = bool(CHECK_IN.search(reply_before))
    with _lock:
        items = _load()
        waiting = [item for item in items if not item.get("asked")]
        chosen = waiting if ANY_OF_THEM.match(what) else [item for item in waiting if names_the_thing(item, what)]
        for item in chosen:
            item["asked"] = True
        if chosen:
            _save(items)
    return WONT_ASK if chosen or was_just_asked else None


def question_for(item: dict, now: datetime | None = None) -> str:
    if item.get("kind") == PLAN:
        return f"Did you manage to {item['about']}?"
    if str(item.get("kind") or "") not in HEALTH_KINDS:
        return f"How did {item['about']} go?"
    today = (now or datetime.now()).date().isoformat()
    return HEALTH_QUESTION_TODAY if item.get("day") == today else HEALTH_QUESTION_YESTERDAY


def is_quiet_hour(moment: datetime) -> bool:
    return moment.hour >= QUIET_FROM_HOUR or moment.hour < QUIET_UNTIL_HOUR


def is_too_late(item: dict, now: datetime) -> bool:
    days = HEALTH_MOST_DAYS_OVERDUE if str(item.get("kind") or "") in HEALTH_KINDS else MOST_DAYS_OVERDUE
    return float(item["ask_at"]) < (now - timedelta(days=days)).timestamp()


def is_waiting(item: dict, now: datetime) -> bool:
    return not item.get("asked") and (item.get("ask_at") is None or not is_too_late(item, now))


def is_askable(item: dict, now: datetime, quiet: float) -> bool:
    return is_waiting(item, now) and item.get("ask_at") is not None and quiet <= float(item["ask_at"]) <= now.timestamp()


def waiting_now(items: list[dict], now: datetime) -> list[dict]:
    quiet = quiet_until(items)
    return [] if is_quiet_hour(now) else [item for item in items if is_askable(item, now, quiet)]


def begin_todays_try(now: datetime | None = None) -> bool:
    now = now or datetime.now()
    today = now.date().isoformat()
    with _lock:
        items = _load()
        if any(item.get(TRIED_ON) == today for item in items) or not waiting_now(items, now):
            return False
        _save([*(item for item in items if TRIED_ON not in item), {TRIED_ON: today, "asked": True}])
    return True


def take_question(now: datetime | None = None) -> str:
    now = now or datetime.now()
    with _lock:
        items = _load()
        waiting = waiting_now(items, now)
        if not waiting:
            return ""
        question = question_for(waiting[0], now)
        for item in waiting:
            item["asked"] = question_for(item, now) == question
        for item in items:
            item["asked"] = bool(item.get("asked")) or is_one_event(item, waiting[0])
        _save(items)
    return question


def is_a_light_moment(said: str) -> bool:
    is_heavy = turn_manner.latest_mood(said) == turn_manner.LOW or everyday_talk.has_a_heavy_mood(said)
    return everyday_talk.is_plainly_everyday(said) and not is_heavy and not everyday_talk.names_a_health_event(said)


def is_a_fitting_moment(said: str, answer: str) -> bool:
    is_short_chat = 0 < len(answer.strip()) <= MOST_REPLY_CHARS and not NOT_CHAT.search(answer)
    asks_already = answer.rstrip().endswith("?")
    return is_short_chat and not asks_already and is_a_light_moment(said)
