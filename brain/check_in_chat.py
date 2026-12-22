import re
from dataclasses import dataclass, field, replace
from datetime import datetime

import archive
import check_in_apps
import check_in_run
import check_in_spec
import check_ins
import content_rules
import digest_chat
import digests
import greetings
from chat_switch import OPENING
from digest_chat import CALLED_OFF, DAY_NAME, DIRECTLY, NAMED_DAYS, PART, QUOTE_MARKS, REPORTED, STARTS_AS_A_QUOTE, TAKEN_BACK, NoTarget, Reply
from digest_spec import CALENDAR, TASKS, SpecProblem

TOOL = "check_ins"
MOST_CHARS = 600
MOST_ANSWER_CHARS = 200
USUAL_CLOCK = "18:00"

ONE = r"check(?:-|\s)?in"
MENTIONED = re.compile(rf"\b{ONE}s?\b|\bcheck(?:ing|s)?\s+in\b", re.IGNORECASE)
UNIT = rf"(?:(?:{DAY_NAME})(?:\s+{PART})?|{PART}|weekday|weekend|daily|nightly)"
BEFORE_THE_NOUN = re.compile(rf"\b(?P<article>an?|my|the|some|new|regular)\s+(?P<unit>{UNIT})s?\s+(?P<way>(?:(?:phone|voice|call)\s+)?){ONE}\b"
                             r"(?P<who>(?:\s+(?:with|for)\s+me\b)?)", re.IGNORECASE)
NOT_THEIR_OWN = r"(?<!\bmy )(?<!\bour )(?<!\bhis )(?<!\bher )(?<!\bthe )(?<!\ba )(?<!day )"
SAYS_WHEN = r"(?=\s*(?:$|[,.;!?]|(?:at|about|and|ask|please|by|to|with|for|on|around|how|what|if|whether)\b))"
PLURAL_PART = re.compile(rf"{NOT_THEIR_OWN}\b(?:in\s+the\s+|on\s+)?(?P<part>{PART})s\b{SAYS_WHEN}", re.IGNORECASE)
EVERY_FORMS = ((re.compile(rf"{NOT_THEIR_OWN}\b(?:daily|once\s+a\s+day)\b{SAYS_WHEN}", re.IGNORECASE), "every day"),
               (re.compile(rf"{NOT_THEIR_OWN}\bnightly\b{SAYS_WHEN}", re.IGNORECASE), "every night"))
HALF_PAST = re.compile(r"\b(?P<share>half|quarter)\s+(?P<side>past|to)\s+(?P<hour>\d{1,2})\b", re.IGNORECASE)
ONCE_ONLY = re.compile(rf"^on\s+(?:{DAY_NAME})(?!s)", re.IGNORECASE)
NOT_SET_DAYS = re.compile(r"\b(?:sometimes|(?:every\s+)?now\s+and\s+(?:then|again)|from\s+time\s+to\s+time|occasionally|often|"
                          r"once\s+in\s+a\s+while|every\s+so\s+often|"
                          rf"every\s+(?:other|second|third|few|couple\s+of)\s+(?:days?|weeks?|{DAY_NAME}))\b", re.IGNORECASE)

ASKED_POLITELY = re.compile(r"\b(?:(?:can|could|would|will)\s+(?:you|we|i))\b", re.IGNORECASE)
START_TO = r"(?:(?:start|begin|mind)\s+)"
WITH_ME = r"(?:with|on)\s+me"
CHECK_HEAD = rf"(?:check\s+in\s+{WITH_ME}|{START_TO}checking\s+in\s+{WITH_ME})"
BY_VOICE = r"(?:(?:voice|phone)[\s-]+)?"
CALL_HEAD = (rf"(?:{BY_VOICE}(?:call|ring|phone)\s+me(?:\s+up)?|{START_TO}{BY_VOICE}(?:calling|ringing|phoning)\s+me|"
             r"(?:give\s+me|i(?:['\u2019]d|\s+would)\s+(?:like|love)|i\s+want)\s+a\s+(?:phone\s+|voice\s+)?(?:call|ring))")
MESSAGE_HEAD = r"(?:(?:message|text|ping|write\s+to)\s+me|send\s+me\s+a\s+message)"
SET_UP_HEAD = (r"(?:(?:set\s+(?:me\s+)?up|start|begin|schedule|arrange|make|create|add|give\s+me|i(?:['\u2019]d|\s+would)\s+(?:really\s+)?(?:like|love|want)|"
               r"i\s+(?:want|need)|(?:can|could)\s+(?:we|i)\s+(?:do|have|start|set\s+up)|let['\u2019]?s\s+(?:do|have|start|set\s+up))\s+"
               rf"(?:(?:an?|another|new|regular|short|quick|little|(?P<by_call>phone|voice|call))\s+)*{ONE}s?(?:\s+(?:with|for)\s+me)?)")
HEAD = re.compile(rf"{DIRECTLY}(?:(?P<check>{CHECK_HEAD})|(?P<call>{CALL_HEAD})|(?P<message>{MESSAGE_HEAD})|(?P<set_up>{SET_UP_HEAD})|(?P<ask>ask\s+me)\b)",
                  re.IGNORECASE)
CLOSING = re.compile(r"(?:^|[\s,.]+)(?:please|pls|thanks|thank\s+you|cheers|ok(?:ay)?|if\s+you\s+(?:can|could)|for\s+me|from\s+now\s+on)\s*$", re.IGNORECASE)
WAY_TAIL = re.compile(r"(?:^|[\s,]+)(?:and\s+)?(?:(?P<call>(?:by|with\s+a|as\s+a|over\s+the|on\s+the|through\s+a)\s+(?:phone|voice)?\s*(?:call|phone|voice))|"
                      r"(?P<message>(?:by|with\s+a|as\s+a|in\s+a)\s+(?:text|message|notification)))\s*$", re.IGNORECASE)
OWN_THING = (r"(?:(?:what(?:['\u2019]s|\s+is)\s+(?:in|on)\s+)?(?:my\s+|the\s+)?(?:open\s+)?(?:(?P<{0}calendar>calendar|diary|agenda|appointments)|"
             r"(?P<{0}tasks>to-?\s?do(?:s|\s+list|-list)?|tasks?(?:\s+list)?)))")
TWO_OWN = rf"{OWN_THING.format('a_')}(?:\s*(?:,|\band\b|&)\s*{OWN_THING.format('b_')})?"
OWN_TAIL = re.compile(rf"(?:^|[\s,.]+)(?:and\s+|then\s+)*(?:look(?:ing)?\s+at|includ(?:e|ing)|with|check|read|mention(?:ing)?|go\s+(?:over|through)|"
                      rf"tell\s+me\s+(?:about\s+)?)\s*{TWO_OWN}\s*$", re.IGNORECASE)
ONLY_OWN = re.compile(rf"\s*{TWO_OWN}\s*", re.IGNORECASE)
JUST_TO_TALK = re.compile(r"[\s,.]*(?:(?:and|just|to)\s+)*(?:for\s+a\s+(?:quick\s+|little\s+|short\s+)?(?:chat|talk|catch[- ]?up)|(?:chat|talk|catch\s+up)|"
                          r"to\s+see\s+how\s+i(?:['\u2019]m|\s+am))?[\s,.]*", re.IGNORECASE)
CLAUSE = r"(?:how|what|if|whether|which|when|where|why|who)\b"
ASKED_THING = rf"(?:(?:about|on)\s+(?P<thing>.+)|(?P<clause>{CLAUSE}.+))"
TO_ASK = (r"(?:ask(?:\s+me)?|see|find\s+out|check|talk(?:\s+to\s+me|\s+with\s+me)?|chat(?:\s+with\s+me)?|catch\s+up|"
          r"for\s+a\s+(?:quick\s+)?(?:chat|talk))\s+")
PURPOSE = re.compile(rf"[\s,.]*(?:(?:and|then|to|please|so\s+you\s+can)\s+)*(?:(?:{TO_ASK})?(?:about|on)\s+(?P<thing>.+)|{TO_ASK}(?P<clause>{CLAUSE}.+))",
                     re.IGNORECASE | re.DOTALL)
ASKS_A_QUESTION = re.compile(r"\b(?:ask(?:\s+me)?|see|find\s+out|check)\s+(?:about\b|on\b|" + CLAUSE + ")", re.IGNORECASE)
AFTER_ASK_ME = re.compile(rf"[\s,]*{ASKED_THING}", re.IGNORECASE | re.DOTALL)
NOT_A_THEME = re.compile(
    r"\bwould\s+be\b|\bor\s+(?:i|you|we|else)\b|\b(?:the|an?|my)\s*,|\b(?:he|she|they)\s+(?:said|says|wrote)\b|"
    r"\b(?:no,?\s+thanks?|kidding|joking|not\s+yet|never\s*mind|forget\s+it)\b|[\n;?!:]|\.\s|"
    r"(?:,|\band\b|\bthen\b)\s+(?:then\s+)?(?:send|email|e-mail|tell|text|message|remind|call|ring|forward|post|share|give|show|write|delete|"
    r"open|play|pay|buy|book|order|make|put|add|save|run|let|find|search|read|turn|set|start|stop|only|but|if|unless)\b|"
    r",\s*(?:but|if|unless|just|no|not|he|she|they)\b", re.IGNORECASE)

EXAMPLE = "check in with me every evening at 8 and ask how my day was"
ASK_WHEN = "On which days, and at what time, should I check in with you? For example: every evening at 8."
NOTHING_SET_UP = f"I haven't set anything up, because the days are still missing. Say it in one go, for example: \"{EXAMPLE}\"."
ALL_RIGHT = "All right, I haven't changed anything."
SET_UP = ("Check-in #{id} is set up:\n{settings}{note}\n"
          "To change it, say for example \"move check-in {id} to 9pm\", \"pause check-in {id}\" or \"delete check-in {id}\".")
NO_TIME_GIVEN = "\nYou gave no time, so I picked {clock}."
CHANGED = "Check-in #{id} is now:\n{settings}"
WHICH = "Which check-in do you mean?"
NO_MATCH = "I have no check-in like that. "
DO_YOU_MEAN = "Do you mean check-in #{id} ({when})? I haven't deleted anything. To delete it, say \"delete check-in {id}\"."
WHAT_TO_CHANGE = ("What should I change about check-in #{id}? For example: \"move check-in {id} to Mondays at 8\", \"make check-in {id} a call\" or "
                  "\"make check-in {id} about my garden\".")
NEEDS_DAYS_TOO = "Say which days too, for example \"move check-in {id} to Sundays at 6pm\"."
DELETED = "Deleted check-in #{id} ({when})."
PAUSED = "Check-in #{id} is paused until you say \"resume check-in {id}\"."
STOPPED = "Stopped {which}. {they} paused, not deleted, until you say \"resume check-in {last}\"."
DELETED_ALL = "Deleted {which}."
ALREADY_PAUSED = "Nothing to stop: {which} already paused."
RESUMED = "Check-in #{id} is on again. Next one: {when}."
SKIPPED = "Skipped. The next check-in is {when}."
NOTHING_WAITS = "No check-in is waiting right now. The next one, #{id}, is {when}."
GOING_ON = "Good, I'll go on checking in as before."
KEPT_INSTEAD = "(Started check-in #{id}.)"


@dataclass(frozen=True)
class Wanted:
    about: str = ""
    own: tuple = field(default=())
    way: str = check_in_spec.MESSAGE
    days: str = ""
    clock: str = ""

    def when(self) -> str:
        return f"{self.days} at {self.clock}" if self.clock else f"{self.days} at {USUAL_CLOCK}"


def every(match: re.Match) -> str:
    unit = match["unit"].lower()
    unit = {"daily": "day", "nightly": "night"}.get(unit, unit)
    return f"{match['article']} {match['way']}check-in{match['who']} every {unit}"


def on_the_clock(match: re.Match) -> str:
    minutes = 30 if match["share"].lower() == "half" else 15
    hour = int(match["hour"])
    if match["side"].lower() == "to":
        hour, minutes = (hour - 1) or 12, 60 - minutes
    return f"{hour}:{minutes:02}"


def plain_words(text: str) -> str:
    text = HALF_PAST.sub(on_the_clock, BEFORE_THE_NOUN.sub(every, text))
    for pattern, said in EVERY_FORMS:
        text = pattern.sub(said, text)
    return PLURAL_PART.sub(lambda match: f"every {match['part'].lower()}", text)


def names_one_day_only(text: str) -> bool:
    named = NAMED_DAYS.search(text)
    return named is not None and ONCE_ONLY.match(named[0]) is not None and not re.search(r"\b(?:every|each)\b", named[0], re.IGNORECASE)


def take_time(text: str) -> tuple[str, str, str]:
    days, clock, rest = digest_chat.take_time(NOT_SET_DAYS.sub(" ", text))
    return days, clock, re.sub(r"\s*,(?:\s*,)*\s*", ", ", re.sub(r"\s+([.?!])", r"\1", rest)).strip(" ,")


def own_things(match: re.Match) -> tuple:
    return tuple(part for part, names in ((CALENDAR, ("a_calendar", "b_calendar")), (TASKS, ("a_tasks", "b_tasks"))) if any(match[name] for name in names))


def cut(tail: str, pattern: re.Pattern) -> tuple[str, re.Match | None]:
    found = pattern.search(tail)
    return (tail[:found.start()], found) if found else (tail, None)


def read_tail(tail: str, wanted: Wanted, is_after_ask_me: bool = False) -> Wanted | None:
    before = None
    tail = tail.rstrip(" .!?,")
    while tail != before:
        before = tail
        tail, _ = cut(tail, CLOSING)
        tail, way = cut(tail, WAY_TAIL)
        if way:
            wanted = replace(wanted, way=check_in_spec.CALL if way["call"] else check_in_spec.MESSAGE)
        tail, own = cut(tail, OWN_TAIL)
        if own:
            wanted = replace(wanted, own=own_things(own))
        tail = tail.rstrip(" .!?,")
    if not is_after_ask_me and JUST_TO_TALK.fullmatch(tail):
        return wanted
    purpose = (AFTER_ASK_ME if is_after_ask_me else PURPOSE).fullmatch(tail)
    if purpose is None:
        return None
    if purpose["thing"] and (own := ONLY_OWN.fullmatch(purpose["thing"])):
        return replace(wanted, own=tuple(dict.fromkeys([*wanted.own, *own_things(own)])))
    about = " ".join((purpose["thing"] or purpose["clause"]).split()).strip(" ,.")
    return None if not about or NOT_A_THEME.search(about) or NOT_A_THEME.search(tail[purpose.end():]) else replace(wanted, about=about)


def is_quoted_or_long(said: str) -> bool:
    plain = digest_chat.without_quotes(said)
    return len(said) > MOST_CHARS or STARTS_AS_A_QUOTE.match(said) is not None or plain != said or re.search(f"[{QUOTE_MARKS}]", plain) is not None


def needs_an_ask(head: re.Match, tail: str) -> bool:
    return head["message"] is not None and not ASKS_A_QUESTION.search(tail)


def request_in(said: str) -> Wanted | None:
    if is_quoted_or_long(said) or said.rstrip().endswith("?") and not ASKED_POLITELY.search(said):
        return None
    text = plain_words(said.strip())
    if names_one_day_only(text):
        return None
    days, clock, rest = take_time(text)
    head = HEAD.match(rest)
    if head is None or not (days or head["check"] or head["set_up"]):
        return None
    if needs_an_ask(head, rest[head.end():]) or digest_chat.PASSED_TO_OTHERS.search(rest):
        return None
    by_call = bool(head["call"] or head["by_call"])
    wanted = Wanted(way=check_in_spec.CALL if by_call else check_in_spec.MESSAGE, days=days, clock=clock)
    return read_tail(rest[head.end():], wanted, is_after_ask_me=head["ask"] is not None)



def set_up(wanted: Wanted, config: dict) -> str:
    now = datetime.now()
    check_in_id = check_ins.create({"about": wanted.about, "own": list(wanted.own), "way": wanted.way, "when": wanted.when()}, config, now)
    if wanted.way == check_in_spec.CALL and not check_in_apps.apps.can_ring(now):
        check_in_run.was_told_no_call(check_in_id)
    note = "" if wanted.clock else NO_TIME_GIVEN.format(clock=USUAL_CLOCK)
    return SET_UP.format(id=check_in_id, settings=check_ins.described(check_in_id), note=note)


def create_reply(wanted: Wanted, config: dict) -> str:
    check_ins.refuse_where_nothing_is_kept()
    return set_up(wanted, config) if wanted.days else ASK_WHEN


FILLER = re.compile(r"^(?:(?:yes|yeah|ok(?:ay)?|sure|please|let['\u2019]?s\s+say|say|how\s+about|maybe|make\s+it|and|at|on)\b[\s,.]*)+", re.IGNORECASE)


def answered_when(said: str, asked: str, config: dict) -> str | None:
    if CALLED_OFF.match(said):
        return ALL_RIGHT
    earlier = request_in(asked)
    if earlier is None or earlier.days or len(said) > MOST_ANSWER_CHARS or is_quoted_or_long(said) or "?" in said:
        return None
    if digest_chat.is_not_an_answer(said) or request_in(said) is not None:
        return None
    days, clock, rest = take_time(plain_words(said))
    if not (days or clock):
        return None
    whole = read_tail(FILLER.sub("", rest), replace(earlier, days=days, clock=clock or earlier.clock))
    if whole is None:
        return None
    check_ins.refuse_where_nothing_is_kept()
    return set_up(whole, config) if days else NOTHING_SET_UP


NAME_WORD = r"(?!(?:about|of|from|in|for|to|on|with|by|my|the|this|that|into|at|and|or)\b)[\w'\u2019-]+"
NUMBER = rf"{ONE}\s*(?:number\s*|no\.?\s*)?#?\s?(?P<number>\d{{1,9}})\b"
MY_ONE = rf"(?P<whose>my|the|this|that|your|today['\u2019]s|tonight['\u2019]s)\s+(?P<name>(?:{NAME_WORD}\s+){{0,4}}?){ONE}\b"
NUMBER_OR_NAME = rf"(?:{NUMBER}|{MY_ONE})"
REF = rf"(?:{NUMBER}|{MY_ONE}(?:\s+(?:about|on|called)\s+(?P<about>(?:(?:my|the)\s+)?[\w'\u2019-]+(?:\s+[\w'\u2019-]+){{0,3}}?))?)"
THE_END = r"(?:[\s,]+(?:please|thanks|thank\s+you|now|right\s+now|for\s+me|for\s+good|completely|today|tonight|this\s+time|again))*\s*[.!?]*\s*$"
FOR_A_WHILE = (r"(?:[\s,]+(?:for\s+(?:now|a\s+(?:while|bit|few\s+days|week|month)|the\s+(?:week|weekend|holidays))|"
               r"until\s+[\w\s]{1,30}|while\s+i['\u2019\w\s]{1,30}))?")
WITH_ME_ANY = rf"(?:checking\s+in\s+{WITH_ME}|check\s+in\s+{WITH_ME})"
NO_MORE = r"(?:\s+(?:any\s?more|any\s+longer|again|at\s+all))?"
KNOWN_TO_THE_USUAL = frozenset("my the daily weekly regular usual next check in own".split())


def names_of(row: dict, job: dict) -> set[str]:
    upcoming = check_in_run.time_after(row, datetime.now())
    part = greetings.time_of_day(upcoming.hour) if upcoming else ""
    parts = {"evening", "night", "nightly"} if part in ("evening", "late") else {part}
    way = {"phone", "voice", "call"} if job["spec"]["way"] == check_in_spec.CALL else {"message", "text"}
    return digest_chat.words_of(f"{job['spec']['about']} {row['description']}") | parts | way


def with_state(name: str) -> list[int]:
    return [row["id"] for row, job in check_in_run.rows() if job.get("state", {}).get(name)]


def is_a_known_kind(name: str) -> bool:
    return re.fullmatch(rf"(?:{UNIT}|{PART}|phone|voice|call)s?", name, re.IGNORECASE) is not None


def target(match: re.Match, prefers: str = "") -> int | None:
    known = check_in_run.rows()
    if match["number"]:
        if check_in_run.find(int(match["number"])) is None:
            raise NoTarget(f"{check_in_run.NO_SUCH_CHECK_IN.format(id=match['number'])} {check_ins.listing()}")
        return int(match["number"])
    given = (match["name"] or "").strip()
    subject = match.groupdict().get("about") or ""
    asked_for = digest_chat.words_of(f"{given} {subject}") - KNOWN_TO_THE_USUAL
    matching = [row["id"] for row, job in known if asked_for <= names_of(row, job)]
    if not known and not asked_for:
        raise NoTarget(check_ins.NO_CHECK_INS)
    if not matching:
        if subject or is_a_known_kind(given):
            raise NoTarget(NO_MATCH + check_ins.listing())
        return None
    preferred = [number for number in matching if number in with_state(prefers)] if prefers else []
    matching = preferred if len(preferred) == 1 else matching
    if len(matching) > 1:
        raise NoTarget(f"{WHICH} Say it with the number.\n{check_ins.listing()}")
    return matching[0]


def is_only_wondered(said: str) -> bool:
    return said.rstrip().endswith("?") and not ASKED_POLITELY.search(said)


def next_moment(check_in_id: int) -> str:
    upcoming = check_ins.next_time(check_in_run.found(check_in_id)[0])
    return digests.shown_moment(upcoming) if upcoming else "after you resume it"


def when_of(check_in_id: int) -> str:
    return check_in_run.found(check_in_id)[0]["description"]


def delete_it(match: re.Match, said: str, config: dict) -> str | None:
    if (check_in_id := target(match)) is None:
        return None
    when = when_of(check_in_id)
    if is_only_wondered(said) or not (match["number"] or match["whose"].lower() == "my"):
        return DO_YOU_MEAN.format(id=check_in_id, when=when)
    check_ins.delete(check_in_id)
    return DELETED.format(id=check_in_id, when=when)


def pause_it(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said) or (check_in_id := target(match)) is None:
        return None
    check_ins.pause(check_in_id)
    return PAUSED.format(id=check_in_id)


def counted(numbers: list[int]) -> str:
    names = [f"#{number}" for number in numbers]
    return f"1 check-in: {names[0]}" if len(names) == 1 else f"{len(names)} check-ins: {', '.join(names[:-1])} and {names[-1]}"


def pause_those(numbers: list[int]) -> str:
    for number in numbers:
        check_ins.pause(number)
    return STOPPED.format(which=counted(numbers), they="It is" if len(numbers) == 1 else "They are", last=numbers[-1])


def stop_all(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said):
        return None
    known = [row["id"] for row, _ in check_in_run.rows()]
    active = [row["id"] for row, _ in check_in_run.rows() if check_in_run.is_on(row)]
    if not known:
        return check_ins.NO_CHECK_INS
    return pause_those(active) if active else ALREADY_PAUSED.format(which=f"{counted(known)} {'is' if len(known) == 1 else 'are'}")


def delete_all(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said):
        return None
    known = [row["id"] for row, _ in check_in_run.rows()]
    for number in known:
        check_ins.delete(number)
    return DELETED_ALL.format(which=counted(known)) if known else check_ins.NO_CHECK_INS


def pause_the_calls(match: re.Match, said: str, config: dict) -> str | None:
    calls = [row["id"] for row, job in check_in_run.rows() if check_in_run.is_on(row) and job["spec"]["way"] == check_in_spec.CALL]
    return pause_those(calls) if calls and not is_only_wondered(said) else None


def resume_it(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said):
        return None
    paused = [row["id"] for row, _ in check_in_run.rows() if not check_in_run.is_on(row)]
    check_in_id = target(match) if "number" in match.groupdict() else paused[0] if len(paused) == 1 else None
    if check_in_id is None:
        return None
    check_ins.resume(check_in_id)
    return RESUMED.format(id=check_in_id, when=next_moment(check_in_id))


def start_it(match: re.Match, said: str, config: dict) -> Reply | None:
    if is_only_wondered(said):
        return None
    known = [row["id"] for row, _ in check_in_run.rows() if check_in_run.is_on(row)]
    waiting = [number for number in with_state(check_in_run.WAITING) if number in known]
    if "number" in match.groupdict():
        check_in_id = target(match, check_in_run.WAITING)
    else:
        check_in_id = waiting[0] if len(waiting) == 1 else known[0] if len(known) == 1 else None
    if check_in_id is None:
        return None
    check_ins.refuse_where_nothing_is_kept()
    begun = check_in_run.begin(check_in_id, datetime.now(), chat_key=archive.current_chat.get(),
                               main_is_remote=content_rules.is_remote(config.get("model", "")))
    return Reply(begun["opening"], TOOL, KEPT_INSTEAD.format(id=check_in_id))


def skip_it(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said) or (check_in_id := target(match, check_in_run.WAITING)) is None:
        return None
    return (SKIPPED if check_in_run.skip(check_in_id) else NOTHING_WAITS).format(id=check_in_id, when=next_moment(check_in_id))


def go_on(match: re.Match, said: str, config: dict) -> str | None:
    known = [row["id"] for row, _ in check_in_run.rows() if check_in_run.is_on(row)]
    if is_only_wondered(said) or not known:
        return None
    for number in known:
        check_in_run.go_on(number, datetime.now())
    return GOING_ON


def list_them(match: re.Match, said: str, config: dict) -> str:
    return check_ins.listing()


def show_it(match: re.Match, said: str, config: dict) -> str | None:
    check_in_id = target(match)
    return f"Check-in #{check_in_id}:\n{check_ins.described(check_in_id)}" if check_in_id is not None else None


MAKE_IT_A = re.compile(r"[\s,]*(?:(?:to|into|as|be|come\s+as)\s+)?(?:an?\s+)?(?:(?P<call>(?:phone\s+|voice\s+)?call)|(?:text\s+)?message|text|notification)",
                       re.IGNORECASE)
WAIT_FOR = re.compile(r"[\s,]*(?:to\s+)?wait\s+(?:for\s+)?(?:(?P<minutes>\d{1,3})\s*min(?:ute)?s?|(?P<hours>an|one|two|\d)\s+hours?|"
                      r"(?P<half>half\s+an\s+hour))(?:\s+for\s+me)?",
                      re.IGNORECASE)
NEW_THEME = re.compile(rf"[\s,]*(?:to\s+)?(?:be\s+)?(?:(?:ask(?:\s+me)?\s+)?(?:about|on)\s+(?P<thing>.+)|"
                       rf"(?:to\s+)?ask(?:\s+me)?\s+(?P<clause>{CLAUSE}.+))", re.IGNORECASE)
HOURS = {"an": 1, "one": 1, "two": 2}


def minutes_in(match: re.Match) -> int:
    if match["half"]:
        return 30
    return int(match["minutes"]) if match["minutes"] else 60 * (HOURS.get(match["hours"].lower()) or int(match["hours"]))


def changes_in(rest: str) -> dict:
    rest = rest.strip(" .!,")
    if way := MAKE_IT_A.fullmatch(rest):
        return {"way": check_in_spec.CALL if way["call"] else check_in_spec.MESSAGE}
    if wait := WAIT_FOR.fullmatch(rest):
        return {"wait_minutes": minutes_in(wait)}
    theme = NEW_THEME.fullmatch(rest)
    if theme and not NOT_A_THEME.search(rest):
        return {"about": theme["thing"] or theme["clause"]}
    return {}


def new_time_in(rest: str, row: dict) -> str | None:
    asked = re.sub(r"\bto (?=\d|half\b|quarter\b)", "at ", digest_chat.OLD_TIME.sub(" ", rest), flags=re.IGNORECASE)
    days, clock, left = take_time(plain_words(re.sub(r"\bto\b", " on ", asked, flags=re.IGNORECASE).replace("on  every", "every")))
    if re.sub(r"\b(?:on|please|instead|now|and|come|the)\b|[\s,.!?]", "", left, flags=re.IGNORECASE) or not (days or clock):
        return None
    if days:
        return f"{days} at {clock}" if clock else digests.with_days(row, days)
    return digests.with_clock(row, clock) or ""


def change_it(match: re.Match, said: str, config: dict) -> str | None:
    if is_only_wondered(said) or TAKEN_BACK.search(said) or REPORTED.search(said) or (check_in_id := target(match)) is None:
        return None
    rest = said[match.end():]
    changes = changes_in(rest)
    if not changes:
        when = new_time_in(rest, check_in_run.found(check_in_id)[0])
        if when is None:
            return WHAT_TO_CHANGE.format(id=check_in_id) if not rest.strip(" .!?,") else None
        if not when:
            return NEEDS_DAYS_TOO.format(id=check_in_id)
        changes = {"when": when}
    check_ins.change(check_in_id, changes, config)
    return CHANGED.format(id=check_in_id, settings=check_ins.described(check_in_id))


STOP_IT_NOW = r"(?:[\s,]+(?:please|thanks|thank\s+you|now|right\s+now|for\s+me|for\s+good|completely|altogether|from\s+now\s+on))*\s*[.!?]*\s*$"
EVERY_ONE = (rf"(?:(?:(?:all|both|any)\s+(?:of\s+)?)?(?:(?:my|the|your|our|these|those)\s+)?(?:(?:regular|scheduled|automatic)\s+)?"
             rf"{ONE}(?:s|\s+(?:messages|notifications|reminders|alerts|calls|chats))|every\s+(?:single\s+)?{ONE})")
WISHES_TO = (r"(?:(?:actually|ok(?:ay)?|so|just|now|right|hi|hello|sorry)[\s,]+|i(?:['\u2019]d|\s+would)\s+like\s+(?:you\s+)?to\s+|i\s+(?:want|need)\s+(?:you\s+)?to\s+|"
             r"let['\u2019]?s\s+|you\s+(?:can|may|should)\s+|(?:can|could)\s+we\s+|please\s+)*")
SENDING = r"(?:(?:sending|giving|doing|making)\s+(?:me\s+)?(?:any\s+more\s+)?|(?:bothering|annoying)\s+me\s+with\s+|with\s+)?"
DO_NOT = r"(?:don['\u2019]?t|do\s+not|never)"
DO_NOT_WANT = rf"i\s+(?:(?:really\s+)?{DO_NOT}\s+(?:really\s+)?|no\s+longer\s+)(?:want|need)"
STOP_ALL = (rf"(?:(?:cancel|stop|pause|suspend|end|quit|disable|drop|kill|(?:turn|switch|shut)\s+off)\s+{SENDING}{EVERY_ONE}|"
            rf"(?:turn|switch|shut)\s+{EVERY_ONE}\s+off|put\s+{EVERY_ONE}\s+on\s+hold|"
            rf"(?:stop|quit)\s+checking\s+in(?:\s+{WITH_ME})?|{DO_NOT}\s+{WITH_ME_ANY}|{DO_NOT}\s+(?:send\s+me|give\s+me|do)\s+(?:any\s+more\s+)?{EVERY_ONE}|"
            rf"(?:i\s+want\s+)?no\s+(?:more\s+)?{EVERY_ONE}|no\s+more\s+{WITH_ME_ANY}|i\s+want\s+{EVERY_ONE}\s+(?:stopped|off|gone)|"
            rf"{DO_NOT_WANT}\s+(?:any\s+more\s+)?{EVERY_ONE}(?:\s+from\s+you)?|{DO_NOT_WANT}\s+you\s+(?:to\s+)?{WITH_ME_ANY}|"
            rf"i(?:['\u2019]m|\s+am)\s+(?:done|finished)\s+with\s+{EVERY_ONE}|(?:i(?:['\u2019]ve|\s+have)\s+had\s+)?enough\s+(?:of\s+|with\s+)?{EVERY_ONE}|"
            rf"(?:unsubscribe\s+me\s+from|(?:sign|opt)\s+me\s+out\s+of)\s+{EVERY_ONE})")


def command(pattern: str) -> re.Pattern:
    return re.compile(rf"{OPENING}(?:{pattern})", re.IGNORECASE)


COMMANDS = (
    (command(rf"(?:(?:show|list)(?:\s+me)?\s+(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+)?{ONE}s|"
             rf"(?:what|which)\s+{ONE}s\s+(?:do\s+i\s+have|have\s+i(?:\s+got)?|are\s+(?:set\s+up|on))|"
             rf"what\s+are\s+my\s+{ONE}s|(?:do\s+i\s+have|have\s+i\s+got)\s+any\s+{ONE}s|my\s+{ONE}s)\W*$"), list_them),
    (command(rf"(?:delete|remove|get\s+rid\s+of|cancel|scrap)\s+{REF}{THE_END}"), delete_it),
    (command(rf"(?:pause|suspend|stop|turn\s+off|switch\s+off)\s+{REF}{FOR_A_WHILE}{THE_END}"), pause_it),
    (command(rf"put\s+{REF}\s+on\s+hold{FOR_A_WHILE}{THE_END}"), pause_it),
    (command(rf"{WISHES_TO}{STOP_ALL}{NO_MORE}{FOR_A_WHILE}{STOP_IT_NOW}"), stop_all),
    (command(rf"{WISHES_TO}(?:delete|remove|erase|scrap|get\s+rid\s+of|clear)\s+{EVERY_ONE}{STOP_IT_NOW}"), delete_all),
    (command(rf"(?:stop\s+{BY_VOICE}(?:calling|ringing|phoning)\s+me|"
             rf"(?:don['\u2019]?t|do\s+not)\s+{BY_VOICE}(?:call|ring|phone)\s+me){NO_MORE}(?:\s+every\s+\w+)?{THE_END}"), pause_the_calls),
    (command(rf"(?:resume|unpause|restart|turn\s+on|switch\s+on|turn\s+back\s+on)\s+{REF}{THE_END}"), resume_it),
    (command(rf"start\s+checking\s+in\s+{WITH_ME}\s+again{THE_END}"), resume_it),
    (command(rf"(?:start|begin|open|(?:let['\u2019]?s\s+)?(?:do|have|start))\s+{REF}{THE_END}"), start_it),
    (command(rf"(?:check\s+in\s+{WITH_ME}|start\s+(?:the|a)\s+{ONE})\s+(?:right\s+)?now{THE_END}"), start_it),
    (command(rf"skip\s+{REF}{THE_END}"), skip_it),
    (command(rf"(?:go\s+on|keep\s+(?:going|on|up)|carry\s+on)\s+(?:with\s+)?(?:my\s+|the\s+|our\s+)?(?:{ONE}s?|checking\s+in(?:\s+{WITH_ME})?){THE_END}|"
             rf"keep\s+(?:checking\s+in\s+{WITH_ME}|(?:my\s+|the\s+)?{ONE}s?){THE_END}"), go_on),
    (command(rf"(?:show(?:\s+me)?|when(?:['\u2019]s|\s+is)|what(?:['\u2019]s|\s+is))\s+{REF}{THE_END}"), show_it),
    (command(rf"(?:change|move|update|reschedule|switch|set|make|shift|turn)\s+"
             rf"(?:the\s+(?:time|day|days|topic|subject)\s+of\s+)?{NUMBER_OR_NAME}(?=\W|$)"), change_it),
)


def command_of(said: str):
    if is_quoted_or_long(said) or not (MENTIONED.search(said) or re.search(r"\b(?:call|ring|phon)(?:e|ing)?\s+me\b", said, re.IGNORECASE)):
        return None
    return next(((match, act) for pattern, act in COMMANDS if (match := pattern.match(said.strip()))), None)


BARE_NUMBER = re.compile(rf"\W*(?:(?:the|number|{ONE})\s*)*(?:no\.\s*)?#?(\d{{1,9}})(?:\s+(?:one|please|thanks))*\W*", re.IGNORECASE)


def answered_which(said: str, asked: str, config: dict) -> str | Reply | None:
    if CALLED_OFF.match(said):
        return ALL_RIGHT
    number = BARE_NUMBER.fullmatch(said)
    if number is None or command_of(asked) is None:
        return None
    return command_reply(re.sub(MY_ONE, f"check-in {number[1]}", asked, count=1, flags=re.IGNORECASE), config)


def command_reply(said: str, config: dict) -> str | Reply | None:
    found = command_of(said)
    if found is None:
        return None
    match, act = found
    try:
        return act(match, said.strip(), config)
    except NoTarget as problem:
        return str(problem)


def words_for(said: str, messages: list, config: dict) -> str | Reply | None:
    question, asked = digest_chat.last_question(messages)
    if question.startswith(WHICH) and (reply := answered_which(said, asked, config)) is not None:
        return reply
    if question.startswith(ASK_WHEN) and (reply := answered_when(said, asked, config)) is not None:
        return reply
    if (reply := command_reply(said, config)) is not None:
        return reply
    wanted = request_in(said) if command_of(said) is None else None
    return create_reply(wanted, config) if wanted is not None else None


def reply_to(said: str, messages: list, config: dict) -> Reply | None:
    try:
        reply = words_for(said.strip(), messages, config)
    except (SpecProblem, LookupError) as problem:
        return Reply(str(problem.args[0]), TOOL)
    return reply if reply is None or isinstance(reply, Reply) else Reply(reply, TOOL)


def is_request(said: str) -> bool:
    return command_of(said) is not None or request_in(said) is not None
