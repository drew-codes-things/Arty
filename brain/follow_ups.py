import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import calendar_feed
import tryout_places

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
EVENT = re.compile("|".join((RELATIVE_HAS, RELATIVES, NAMED, NAMED_HAS, MINE, HAVE_ONE, STARTS_WITH_ONE)))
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
ONLY_A_DATE = re.compile(rf"(?i)^\W*(?:on|this|next|it['\u2019]s|it is)?\s*(?:{DATE_TEXT})"
                         r"(?:\s+(?:at|from)\s+[\w:.]+(?:\s*[ap]m)?)?\W*$")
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
MOST_DAYS_OVERDUE = 3
HEALTH_MOST_DAYS_OVERDUE = 1
MINE_OWNER = "me"
HEALTH_KINDS = frozenset({"appointment", "appointments", "operation", "operations", "surgery", "scan", "scans",
                          "check-up", "check-ups", "checkup", "checkups", "hearing", "hearings"})
HEALTH_QUESTION_TODAY = "How did today go?"
HEALTH_QUESTION_YESTERDAY = "How did yesterday go?"
FOLLOW_UP_TITLE = "\U0001F4AC How did it go?"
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
    for words, kind in (("mine", "mine_kind"), ("had", "had_kind"), ("bare", "bare_kind")):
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


def _load() -> list[dict]:
    try:
        saved = json.loads(state_file().read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        log.warning("couldn't read the follow-ups file, starting it afresh: %s", error)
        return []
    return [item for item in saved if isinstance(item, dict)] if isinstance(saved, list) else []


def _save(items: list[dict]):
    state_file().parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file().with_suffix(".tmp")
    temporary.write_text(json.dumps(items[-MAX_KEPT:], indent=1))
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


def add_event(items: list[dict], event: Event, now: datetime):
    day = event.at.date().isoformat()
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


def remember_events(text: str, now: datetime | None = None) -> list[Event]:
    now = now or datetime.now()
    events, changes = changes_in(text, now)
    if not (events or changes):
        return []
    with _lock:
        items = _load()
        for change in changes:
            items = apply_change(items, change, now)
        for event in events:
            add_event(items, event, now)
        _save(items)
    return events


def question_for(item: dict, now: datetime | None = None) -> str:
    if str(item.get("kind") or "") not in HEALTH_KINDS:
        return f"How did {item['about']} go?"
    today = (now or datetime.now()).date().isoformat()
    return HEALTH_QUESTION_TODAY if item.get("day") == today else HEALTH_QUESTION_YESTERDAY


def is_quiet_hour(moment: datetime) -> bool:
    return moment.hour >= QUIET_FROM_HOUR or moment.hour < QUIET_UNTIL_HOUR


def is_too_late(item: dict, now: datetime) -> bool:
    days = HEALTH_MOST_DAYS_OVERDUE if str(item.get("kind") or "") in HEALTH_KINDS else MOST_DAYS_OVERDUE
    return float(item.get("ask_at") or 0) < (now - timedelta(days=days)).timestamp()


def due_follow_ups(now: datetime | None = None, send: bool = True) -> list[str]:
    now = now or datetime.now()
    if send and is_quiet_hour(now):
        return []
    moment = now.timestamp()
    with _lock:
        items = _load()
        due = [item for item in items
               if not item.get("asked") and item.get("ask_at") is not None and float(item["ask_at"]) <= moment]
        if not due:
            return []
        for item in due:
            item["asked"] = True
        _save(items)
    if not send:
        return []
    return list(dict.fromkeys(question_for(item, now) for item in due if not is_too_late(item, now)))
