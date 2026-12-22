import re
from dataclasses import dataclass, field, replace

import digest_spec
import digests
import store
from archive import message_text
from chat_switch import OPENING
from digest_spec import CALENDAR, LONG, MAIL, NOTES, SHORT, TASKS, SpecProblem

TOOL = "digests"
SHOWN_ISSUE = digest_spec.SHOWN_DIGEST
MOST_CHARS = 1500
MOST_ANSWER_CHARS = 300
DEFAULT_CLOCK = "09:00"

ONE = r"(?:digest|newsletter)"
MANY = r"(?:digests|newsletters)"
ANY = r"(?:digests?|newsletters?)"
MENTIONED = re.compile(rf"\b{ANY}\b", re.IGNORECASE)
NUMBERED = re.compile(rf"\b{ONE}\s*(?:number\s*|no\.?\s*)?#?\s?(?P<named>\d{{1,9}})\b|#(?P<bare>\d{{1,9}})\b", re.IGNORECASE)
NAME_WORD = r"(?!(?:about|of|from|in|for|to|on|with|by|my|the|this|that|into|at)\b)[\w'\u2019&-]+"
NOT_A_THING_ABOUT_IT = (r"(?!\s+(?:e-?mails?|mails?|messages?|files?|documents?|drafts?|notes?|folders?|links?|reminders?|tasks?|pages?|"
                        r"functions?|class|methods?|modules?|scripts?|code|columns?|tables?|fields?|variables?|imports?|tests?|meetings?)\b)")
KNOWN_ONE = (rf"(?:(?:my|the|this|that)\s+(?:{NAME_WORD}\s+){{0,6}}?{ONE}\b{NOT_A_THING_ABOUT_IT}|"
             rf"{ONE}\s*(?:number\s*|no\.?\s*)?#?\s?\d+)")

DAY_NAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
AND_OR_COMMA = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)"
PART = r"(?:morning|afternoon|evening|night)"
KNOWN_ONE_FOUND = re.compile(KNOWN_ONE, re.IGNORECASE)
NAMED_DAYS = re.compile(
    rf"\b(?:(?:every|each|weekly,?(?:\s+on)?|on)\s+{DAY_NAME}s?|{DAY_NAME}s)(?:{AND_OR_COMMA}(?:(?:every|each|on)\s+)?{DAY_NAME}s?)*"
    rf"(?:\s+(?P<part>{PART})s?)?\b", re.IGNORECASE)
SOME_DAYS = re.compile(
    rf"\b(?:(?:every|each)\s+(?:single\s+)?(?P<unit>day|weekday|weekend|{PART})|(?:on\s+)?(?P<plural>weekdays|weekends)|"
    rf"(?P<daily>daily)(?=\s*(?:$|[,.;!?]|at\b|about\b|on\b|with\b|short\b|long\b|(?:\w+\s+){{0,3}}?{ONE}\b)))(?:\s+(?P<part>{PART})s?)?\b",
    re.IGNORECASE)
VAGUE_DAYS = re.compile(r"\b(?:(?:every|each|once a|once every|twice a)\s+(?:other\s+)?(?:week|month|fortnight|year)|weekly|monthly|fortnightly|"
                        r"yearly|regularly|every\s+(?:now and then|so often))\b", re.IGNORECASE)
DAY_WORD = re.compile(DAY_NAME, re.IGNORECASE)
CLOCK = re.compile(
    r"(?:\b(?:at|around|by)\s+|@\s*)(?P<at>\d{1,2}(?:[:.]\d{2})?(?:\s*(?:am|pm))?|noon|midday|midnight)(?![\d%])(?:\s*o['\u2019]?clock)?"
    rf"(?:\s+(?:in the|at)\s+(?P<part>{PART}))?|\b(?P<bare>\d{{1,2}}:\d{{2}}\s*(?:am|pm)?|\d{{1,2}}\s*(?:am|pm))\b", re.IGNORECASE)

SHORT_WORDS, LONG_WORDS = r"(?:short(?:er)?|brief|quick|compact)", r"(?:long(?:er)?|detailed|in[- ]depth|full(?:er)?)"
LENGTH = re.compile(
    rf",?\s*\b(?:and\s+)?(?:(?:keep|make)\s+(?:it|them)|please keep it)\s+(?:nice and\s+)?(?:(?P<short>{SHORT_WORDS})|(?P<long>{LONG_WORDS}))\b|"
    rf"\b(?:(?P<short_one>{SHORT_WORDS})|(?P<long_one>{LONG_WORDS}))\b(?=(?:\s+[\w-]+){{0,4}}\s+{ONE}\b)|"
    rf"(?:^|(?<=[,.;]))\s*(?:(?P<short_item>{SHORT_WORDS})|(?P<long_item>{LONG_WORDS}))(?:\s+(?:ones?|please|version))?\s*(?=$|[,.;!?])",
    re.IGNORECASE)

QUOTE_MARKS = "\"\u201c\u201d\u201e\u00ab\u00bb`"
QUOTED_SPAN = re.compile(rf"[{QUOTE_MARKS}][^{QUOTE_MARKS}\n]*[{QUOTE_MARKS}]|(?<!\w)['\u2018][^'\u2018\u2019\n]+(?:['\u2019]\w[^'\u2018\u2019\n]*)*['\u2019](?!\w)")
STARTS_AS_A_QUOTE = re.compile(rf"\s*[>{QUOTE_MARKS}'\u2018\u2019]")
QUOTE_LEFT = "quoted"
GREETING = r"(?:hey|hi|hello|ok|okay|yes|yeah|right|great|thanks|thank you|so|also|and|now|good (?:morning|afternoon|evening))"
POLITELY = (r"(?:please|pls|kindly|just|also|then|now|go ahead and|from now on|(?:can|could|would|will) you|i(?:['\u2019]d| would) like you to|"
            r"i (?:want|need) you to|i was (?:wondering if|hoping) you could)")
DIRECTLY = rf"[\s,]*(?:{GREETING}(?:\s+there)?[\s,.!]+)*(?:arty[\s,:.!]+)?(?:(?:{GREETING}|{POLITELY})[\s,.!]+)*"
ASKS = (r"(?:(?:send|give|get|write|email|make|prepare|do|build|create|compile|start|put\s+together)\s+me|set\s+(?:me\s+)?up|put\s+together|create|start|"
        r"build|make|prepare|compile|(?:start|begin)\s+(?:sending|giving|emailing)\s+me|(?:would\s+you\s+)?mind\s+(?:sending|giving|making|emailing)\s+me|"
        r"i(?:['\u2019]d|\s+would)\s+(?:really\s+)?(?:like|love|want)(?:\s+to\s+(?:get|have|receive|set\s+up))?|"
        r"i\s+(?:really\s+)?(?:want|need)(?:\s+to\s+(?:get|have|receive|set\s+up))?|(?:can|could|may)\s+i\s+(?:please\s+)?(?:have|get|receive)|"
        r"let\s+me\s+have|subscribe\s+me\s+to|sign\s+me\s+up\s+(?:to|for))(?:\s+for\s+me)?(?:[\s,]+(?:please|also|just))*")
NOT_IN_ITS_NAME = (r"(?:an?|the|that|which|who|to|for|from|with|by|in|of|about|on|me|him|her|them|is|no|not|never|less|fewer|asking|function|script|class|method|hash|"
                   r"checksum|message|md5|sha[\w-]*)\b")
NEW_ONE = rf"(?:(?:an?|another|one|some|my(?:\s+own)?)[\s,]+|(?!and\b|or\b|plus\b))(?:(?!{NOT_IN_ITS_NAME})[\w'\u2019&+#.-]+[\s,]+){{0,7}}?{ANY}\b"
GOES_ON = (r"(?=\s*(?:$|[,.;:!?(\n-]|(?:about|on|of|for|from|with|covering|regarding|including|containing|focused|focusing|called|named|starting|and|"
           r"please|thanks|too|now|at|around|each|every|(?:that|which)\s+(?:comes|arrives|covers|includes|has|is\s+about))\b))")
DIRECT_REQUEST = re.compile(rf"{DIRECTLY}{ASKS}[\s,]+{NEW_ONE}{GOES_ON}", re.IGNORECASE)
NAMED_WITH_PLEASE = re.compile(rf"{DIRECTLY}(?:an?|another|new|regular)[\s,]+(?:(?!{NOT_IN_ITS_NAME})[\w'\u2019&-]+[\s,]+){{0,6}}?{ONE}\b{GOES_ON}"
                               r"(?=.*\bplease\b)", re.IGNORECASE | re.DOTALL)
TAKEN_BACK = re.compile(r"\b(?:\w+n['\u2019]t|dont|do not|never|no longer|not (?:yet|now|really|any ?more)|would be|no,? thanks?|no thank you|kidding|joking|"
                        r"forget (?:it|that)|never ?mind|cancel (?:it|that))\b", re.IGNORECASE)
NOT_THAT = re.compile(r"\bnot\b", re.IGNORECASE)
REPORTED = re.compile(r"\b(?:said|says|saying|wrote|writes|asked|asks|told)\b", re.IGNORECASE)
ONLY_IF = re.compile(r"\b(?:if|unless)\b(?!\s+(?:you can|you could|possible|that['\u2019]?s ok(?:ay)?|not too much trouble))", re.IGNORECASE)
PASSED_TO_OTHERS = re.compile(
    r"\b(?:send|forward|e-?mail|mail|post|share|publish|give|show|copy|upload|read)\s+(?:it|this|that|them|one|copies|a copy)\s+(?:to|with|on|in|for)\s+(?!me\b)|"
    r"\b(?:to|on|in|via|into)\s+(?:slack|discord|teams|telegram|whatsapp|signal|github|everyone|everybody|someone)\b|"
    r"\bcc\b|\bfor\s+(?:customers|clients|subscribers|members|staff|colleagues|readers|everyone|everybody|someone|him|her|them|us)\b|"
    rf"\b{ONE}\s+for\s+(?!me\b)[\w'\u2019-]+\s+(?:about|on|with|covering)\b", re.IGNORECASE)
RELATIVE = (r"(?:dad|mum|mom|father|mother|parents?|wife|husband|partner|son|daughter|kids?|children|brother|sister|gran|family|friends?|boss|manager|"
            r"team|colleagues?|class|club|clients?|customers?)")
FOR_A_PERSON = re.compile(rf"\bfor\s+(?i:my|our|the)\s+(?i:{RELATIVE})\b|\bfor\s+(?!Formula\b)[A-Z][a-z]+(?=\s*(?:$|[,.;!?]))")
SENT_TO_ONE = re.compile(rf"\b{ONE}\b.*?(?<!\bhow)\s+to\s+(?!me\b)\w+", re.IGNORECASE | re.DOTALL)
FOR_ME = re.compile(rf"\bme\b.*\b{ONE}\b|\bi\b.*\b{ONE}\b", re.IGNORECASE | re.DOTALL)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
ABOUT_THE_DIGEST = re.compile(
    r"\W*(?:$|(?:[-*\u2022]|\d{1,2}[.)])\s|(?:and\s+|also\s+)?(?:topics?|include|cover|keep it|make it|send it|please|thanks|thank you|cheers|about|with|"
    r"it should|it can|i(?:['\u2019]d| would) like it|i want it|short|long|on|at|every|each|daily|add|quoted)\b)", re.IGNORECASE)
FOR_SOMEONE_ELSE = re.compile(rf"\b{ONE}s?\s+(?:for|to)\s+(?:my|our|the|his|her|their|a|an)\b|\bto\s+(?:my|our|his|her|their)\s+(?!digest|newsletter)\w+",
                              re.IGNORECASE)
OF_A_TEXT = re.compile(rf"\b{ONE}\s+(?:of|from|for)\s+(?:this|these|that|those|what)\b|\b(?:this|these|the following|the attached|attached)\s+"
                       r"(?:text|article|page|email|document|report|file|notes?|chat|conversation|link|pdf)\b|\bbelow\b", re.IGNORECASE)
SUBJECT_START = re.compile(r"^\s*(?:of|for)\b|\b(?:about|on|covering|covers|cover|regarding|with|including|include|topics?(?:\s+(?:are|should be))?)\b:?", re.IGNORECASE)
BEFORE_THE_NOUN = re.compile(rf"\b(?:an?|another|my|the)\s+(?P<words>(?:[\w'\u2019&-]+\s+){{1,6}}){ONE}\b", re.IGNORECASE)
NOT_A_SUBJECT = frozenset("""a an another my the new regular personal weekly daily monthly nightly morning evening afternoon night short long
    brief quick detailed full little small nice good news own custom simple latest last newest recent previous one of and same whole
    sunday monday tuesday wednesday thursday friday saturday weekend weekday fortnightly in-depth compact current first second old older""".split())
QUOTED = re.compile(r"[\"\u201c](?P<words>[^\"\u201c\u201d\n]{1,200})[\"\u201d]")
SEPARATOR = re.compile(r"[,;\n]|[.!?](?=\s|$)|\s&\s|\b(?:and|plus|as well as|also)\b", re.IGNORECASE)
LEAD_IN = re.compile(
    r"^(?:(?:and|also|plus|then|please|just|include|including|add|cover|covering|with|about|on|regarding|topics?(?:\s+(?:are|should be))?:?|"
    r"tell me(?: about)?|send me|give me|show me|i want|i(?:['\u2019]d| would) like|it should (?:have|cover|include)|news|to)\s+|"
    r"(?:the\s+)?(?:very\s+)?(?:latest|newest|recent|news|updates?|stories|anything new|everything new|anything|everything|what(?:['\u2019]s| is) new|"
    r"what(?:['\u2019]s| is) happening|headlines?)\s+(?:news\s+|updates?\s+|stories\s+)?(?:about|on|from|in|with|around)\s+)", re.IGNORECASE)
LEAD_OUT = re.compile(r"(?:\s+|^)(?:please|thanks|thank you|too|as well|in it|for me|if you can|cheers)$", re.IGNORECASE)
VAGUE = re.compile(r"(?:my |some |the |a few |any |other |interesting |useful |cool |random )*(?:things?|stuff|something|anything|everything|topics?|"
                   r"subjects?|news|interests?|it|that|this|them|me|you|digest|newsletter|send|whatever)(?: (?:i|that i) (?:like|love|follow|care about|"
                   r"am interested in|want|read))?(?: interesting)?", re.IGNORECASE)
OWN_LEAD = (r"(?:(?:a )?(?:list|summary|look|overview) (?:of|at) |(?:what(?:['\u2019]s| is| do i have| i have| have i got)?|anything|everything|whatever is) "
            r"(?:in |on )|how many |the number of |a count of |number of |all |any |the )*")
OWN_TAIL = (r"(?: (?:for )?(?:the )?(?:next|this|coming|following) (?:week|few days|days|seven days|7 days)(?: ahead)?| for the week(?: ahead)?| coming up|"
            r" i have(?: got)?| i(?:['\u2019]ve| have) got| that are open| i still have(?: to do)?| today| tomorrow| events| entries| items| due| ahead)*")
OWN_WORDS = {
    CALENDAR: r"(?:my )?(?:calendar|diary|agenda|appointments)|my (?:events|schedule|week)",
    TASKS: r"(?:my )?(?:open )?(?:to-?dos?|to[- ]?do lists?|task lists?|tasks|deadlines)",
    NOTES: r"(?:my )?(?:new |recent |latest |own )?notes",
    MAIL: r"(?:my )?unread (?:e-?mails?|mails?|messages)(?: counts?)?|(?:my )?(?:unread )?(?:e-?mail|mail|inbox) counts?|my (?:e-?mails?|mail|inbox)|"
          r"(?:unread )?e-?mails? (?:are )?unread",
}
OWN = {part: re.compile(rf"{OWN_LEAD}(?:{words}){OWN_TAIL}", re.IGNORECASE) for part, words in OWN_WORDS.items()}
FROM_THEIR_MAIL = re.compile(
    r"(?:(?:the|any|all|every|new|latest|recent|important|unread|unanswered|work)\s+)*(?:[\w-]+['\u2019]s?\s+)?(?:(?:e-?mails?|mails?|inbox|messages|texts|"
    r"voicemails)(?:\s+(?:from|by|to|about|in|with|sent|that|which|i|marked)\b.*)?|(?:meetings|appointments)\s+with\b.*)|"
    r".*\b(?:sent|e-?mailed|messaged|texted|wrote(?:\s+to)?)\s+me\b.*", re.IGNORECASE)
STARTS_WITH_MY = re.compile(r"(?:my|our)\b", re.IGNORECASE)
OLD_TIME = re.compile(r"\bfrom\b[^.?!\n]*?(?=\bto\b)", re.IGNORECASE)
CALLED_OFF = re.compile(r"^\W*(?:no|nope|never ?mind|cancel(?: (?:it|that))?|forget (?:it|that)|stop|leave it|don['\u2019]?t bother|nothing)"
                        r"(?: thanks| thank you)?\W*$", re.IGNORECASE)

EXAMPLE = "every Sunday at 9 send me a digest about electric cars and Welsh rugby"
ASK_BOTH = "What should the digest cover, and when should it come? For example: electric cars and Welsh rugby, every Sunday at 9."
ASK_TOPICS = "What should the digest cover? Name up to 8 topics, or your calendar, tasks, notes or unread mail count."
ASK_WHEN = "On which days, and at what time, should the digest come? For example: every Sunday at 9."
WHICH = "Which digest do you mean?"
QUESTIONS = (ASK_BOTH, ASK_TOPICS, ASK_WHEN)
NOTHING_SET_UP = f"I haven't set anything up, because something is still missing. Say it in one go, for example: \"{EXAMPLE}\"."
ALL_RIGHT = "All right, I haven't changed anything."
NOT_YOUR_DATA = ("I left it alone: \"{item}\" sounds like your own things, and from those I can only include your calendar, tasks, notes and "
                 "unread mail count. For a web topic, name it without \"my\".")
NOT_FROM_YOUR_MAIL = ("I left it alone: a digest can't look through your messages or meetings yet, so it can't have \"{item}\". It can include your calendar, "
                      "and how many unread emails you have.")
SET_UP = "Digest #{id} is set up:\n{settings}{note}\nTo change it, say for example \"add chess to digest {id}\" or \"pause digest {id}\"."
NO_TIME_GIVEN = "\nYou gave no time, so I picked 09:00."
CHANGED = "Digest #{id} is now:\n{settings}"
WHAT_TO_CHANGE = ("What should I change about digest #{id}? For example: \"add chess to digest {id}\", \"move digest {id} to Mondays at 8\" or "
                  "\"make digest {id} long\".")
NOT_IN_IT = "\"{item}\" isn't in digest #{id}, so I changed nothing. It has:\n{settings}"
NO_MATCH = "I have no digest about {words}. "
NO_ISSUES = "Digest #{id} has no issue yet. The next one comes {when}."
NO_SUCH_ISSUE = "Digest #{id} has {count} saved, so there is no issue {number}."
ISSUES_LIST = "Issues of digest #{id}, newest first:\n{lines}\nSay \"show issue 2 of digest {id}\" to read one."
READ_IT = "\nSay \"show the latest issue of digest {id}\" to read it."
KEPT_INSTEAD = "(Showed an issue of digest #{id}.)"
DO_YOU_MEAN = "Do you mean digest #{id} ({title})? I haven't deleted anything. To delete it and its saved issues, say \"delete digest {id}\"."
NEEDS_DAYS_TOO = "Say which days too, for example \"move digest {id} to Sundays at 10\"."


@dataclass(frozen=True)
class Reply:
    text: str
    tool: str = TOOL
    kept: str = ""


@dataclass
class Wanted:
    topics: list[str] = field(default_factory=list)
    own: list[str] = field(default_factory=list)
    length: str = ""
    days: str = ""
    clock: str = ""
    not_theirs: str = ""

    def has_a_subject(self) -> bool:
        return bool(self.topics or self.own)

    def when(self) -> str:
        return f"{self.days} at {self.clock}" if self.clock else self.days


class NoTarget(Exception):
    pass


def taken_out(text: str, match: re.Match) -> str:
    return f"{text[:match.start()]} , {text[match.end():]}"


def take_days(text: str) -> tuple[str, str, str]:
    if named := NAMED_DAYS.search(text):
        days = dict.fromkeys(day.lower() for day in DAY_WORD.findall(named[0]))
        return "every " + ", ".join(days), (named["part"] or "").lower(), VAGUE_DAYS.sub(" ", taken_out(text, named))
    if some := SOME_DAYS.search(text):
        unit = (some["unit"] or "").lower()
        part = (some["part"] or "").lower() or (unit if re.fullmatch(PART, unit) else "")
        plural = (some["plural"] or "").lower() or (f"{unit}s" if unit in ("weekday", "weekend") else "")
        return plural or "every day", part, VAGUE_DAYS.sub(" ", taken_out(text, some))
    return "", "", VAGUE_DAYS.sub(" ", text)


def take_clock(text: str) -> tuple[str, str, str]:
    found = CLOCK.search(text)
    if found is None:
        return "", "", text
    clock = " ".join((found["at"] or found["bare"]).lower().replace(".", ":").split())
    return clock, (found["part"] or "").lower(), taken_out(text, found)


def take_time(text: str) -> tuple[str, str, str]:
    clock, clock_part, text = take_clock(text)
    days, days_part, text = take_days(text)
    part = days_part or clock_part
    return days, " ".join(word for word in (clock, part) if word) if clock else part, text


def take_length(text: str) -> tuple[str, str]:
    found = LENGTH.search(text)
    if found is None:
        return "", text
    is_short = any(found[name] for name in ("short", "short_one", "short_item"))
    return SHORT if is_short else LONG, taken_out(text, found) if found["short"] or found["long"] else f"{text[:found.start()]} {text[found.end():]}"


def without_edges(item: str) -> str:
    item, before = item.strip(" :-"), None
    while item != before:
        before = item
        item = LEAD_OUT.sub("", LEAD_IN.sub("", item)).strip(" :-")
    return item


def pieces(text: str) -> list[str]:
    quoted: list[str] = []

    def held(match: re.Match) -> str:
        quoted.append(match["words"].strip())
        return f"\x00{len(quoted) - 1}\x00"

    parts = SEPARATOR.split(QUOTED.sub(held, text))
    return [re.sub(r"\x00(\d+)\x00", lambda mark: quoted[int(mark[1])], without_edges(part)) for part in parts]


def own_part(item: str) -> str | None:
    return next((part for part, pattern in OWN.items() if pattern.fullmatch(item)), None)


def add_items(wanted: Wanted, text: str) -> None:
    for item in pieces(text):
        if part := own_part(item):
            wanted.own.append(part)
        elif (STARTS_WITH_MY.match(item) or FROM_THEIR_MAIL.fullmatch(item)) and not VAGUE.fullmatch(item):
            wanted.not_theirs = wanted.not_theirs or item
        elif item and not VAGUE.fullmatch(item) and re.search(r"[^\W_]", item):
            wanted.topics.append(item)


def subject_of(text: str) -> str:
    noun = MENTIONED.search(text)
    if noun is None:
        return text
    before = BEFORE_THE_NOUN.search(text)
    words = [word for word in (before["words"].split() if before else []) if word.lower() not in NOT_A_SUBJECT]
    rest = text[noun.end():]
    start = SUBJECT_START.search(rest)
    after = rest[start.end():] if start else ""
    return ", ".join(part for part in (" ".join(words), after) if part.strip())


def understood(text: str, is_an_answer: bool = False) -> Wanted:
    days, clock, rest = take_time(text)
    length, rest = take_length(rest)
    wanted = Wanted(length=length, days=days, clock=clock)
    add_items(wanted, rest if is_an_answer else subject_of(rest))
    return wanted


def without_quotes(text: str) -> str:
    return QUOTED_SPAN.sub(QUOTE_LEFT, text)


def is_their_own_request(plain: str, without_time: str) -> bool:
    if not (DIRECT_REQUEST.match(without_time) or NAMED_WITH_PLEASE.match(without_time)):
        return False
    is_taken_back = any(pattern.search(plain) for pattern in (TAKEN_BACK, REPORTED, ONLY_IF))
    goes_to_others = PASSED_TO_OTHERS.search(plain) or FOR_A_PERSON.search(without_time) or \
        SENT_TO_ONE.search(without_time) and not FOR_ME.search(without_time)
    return not is_taken_back and not goes_to_others and all(map(ABOUT_THE_DIGEST.match, SENTENCE_END.split(without_time.strip(" ,"))[1:]))


def is_set_up_request(text: str) -> bool:
    if len(text) > MOST_CHARS:
        return False
    plain = without_quotes(text)
    if not MENTIONED.search(plain) or re.search(f"[{QUOTE_MARKS}]", plain) or OF_A_TEXT.search(plain) or FOR_SOMEONE_ELSE.search(plain):
        return False
    if not is_their_own_request(plain, take_time(plain)[2]):
        return False
    comes_again = bool(NAMED_DAYS.search(plain) or SOME_DAYS.search(plain) or VAGUE_DAYS.search(plain))
    is_a_digest = re.search(r"\bdigests?\b", plain, re.IGNORECASE) is not None
    is_of_something = re.search(rf"\b{ONE}\s+(?:of|from)\b", plain, re.IGNORECASE) is not None
    names_one = re.search(r"\b(?:my|the|this|that)\s+(?:\w+\s+){0,4}digest", plain, re.IGNORECASE) is not None
    return comes_again or is_a_digest and not is_of_something and not names_one


def missing_question(wanted: Wanted) -> str:
    if not wanted.days:
        return ASK_WHEN if wanted.has_a_subject() else ASK_BOTH
    return "" if wanted.has_a_subject() else ASK_TOPICS


def left_alone(item: str) -> str:
    reply = NOT_FROM_YOUR_MAIL if FROM_THEIR_MAIL.fullmatch(item) else NOT_YOUR_DATA
    return reply.format(item=digest_spec.shortened(item, digest_spec.MOST_TOPIC_CHARS))


def set_up(wanted: Wanted, config: dict) -> str:
    if wanted.not_theirs:
        return left_alone(wanted.not_theirs)
    has_no_time = not wanted.clock
    when = replace(wanted, clock=wanted.clock or DEFAULT_CLOCK).when()
    digest_id = digests.create(wanted.topics, wanted.own, wanted.length or digests.DEFAULT_LENGTH, when, config)
    return SET_UP.format(id=digest_id, settings=digests.described(digest_id), note=NO_TIME_GIVEN if has_no_time else "")


def create_reply(text: str, config: dict) -> str:
    digests.refuse_in_private()
    wanted = understood(text)
    return missing_question(wanted) if missing_question(wanted) and not wanted.not_theirs else set_up(wanted, config)


def last_question(messages: list) -> tuple[str, str]:
    turns = [message for message in messages if message.get("role") in ("user", "assistant")]
    if len(turns) < 3 or turns[-2].get("role") != "assistant" or turns[-3].get("role") != "user":
        return "", ""
    return message_text(turns[-2]), message_text(turns[-3])


def is_not_an_answer(said: str) -> bool:
    plain = without_quotes(said)
    return any(pattern.search(plain) for pattern in (NOT_THAT, TAKEN_BACK, REPORTED))


def answered_set_up(said: str, question: str, asked: str, config: dict) -> str | None:
    if CALLED_OFF.match(said):
        return ALL_RIGHT
    if len(said) > MOST_ANSWER_CHARS or is_set_up_request(said) or not is_set_up_request(asked) or is_not_an_answer(said):
        return None
    earlier, answer = understood(asked), understood(said, is_an_answer=True)
    gives_a_time, gives_a_subject = bool(answer.days or answer.clock), answer.has_a_subject() or bool(answer.not_theirs)
    if question == ASK_WHEN and not gives_a_time or question != ASK_WHEN and (not (gives_a_time or gives_a_subject) or "?" in said):
        return None
    digests.refuse_in_private()
    needs_a_subject = not earlier.has_a_subject()
    whole = Wanted(topics=answer.topics if needs_a_subject else earlier.topics, own=[*earlier.own, *answer.own],
                   length=answer.length or earlier.length, days=answer.days or earlier.days, clock=answer.clock or earlier.clock,
                   not_theirs=earlier.not_theirs or answer.not_theirs)
    return NOTHING_SET_UP if missing_question(whole) and not whole.not_theirs else set_up(whole, config)


def words_of(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall(r"[^\W_]+", text.casefold())}


def name_given(text: str) -> str:
    before = re.search(rf"\b(?:my|the|this|that)\s+(?P<words>(?:{NAME_WORD}\s+){{1,6}}?){ONE}\b", text, re.IGNORECASE)
    after = re.search(rf"\b{ONE}\s+(?:about|on|called|named|from|of|for)\s+(?P<words>[^,.?!\n]{{1,80}})", text, re.IGNORECASE)
    found = before["words"].split() if before else []
    named = [word for word in found if word.lower() not in NOT_A_SUBJECT and not re.fullmatch(r"issues?|settings|\d+", word, re.IGNORECASE)]
    return " ".join(named) or (re.sub(r"\s+(?:now|please|again|right now|straight away|immediately|for me|for now)$", "", after["words"].strip())
                               if after else "")


def numbered(text: str) -> int | None:
    found = NUMBERED.search(text)
    return int(found["named"] or found["bare"]) if found else None


def target(text: str) -> int:
    known = digests.rows()
    if (number := numbered(text)) is not None:
        if digests.find(number) is None:
            raise NoTarget(f"{digests.NO_SUCH_DIGEST.format(id=number)} {digests.listing()}")
        return number
    if not known:
        raise NoTarget(digests.NO_DIGESTS)
    if name := name_given(text):
        wanted = words_of(name)
        matching = [row["id"] for row, job in known if wanted <= words_of(" ".join([row["title"].removeprefix(digest_spec.TITLE_START),
                                                                                   *job["spec"]["topics"], *job["spec"]["own"]]))]
        if not matching:
            raise NoTarget(NO_MATCH.format(words=name) + digests.listing())
    else:
        matching = [row["id"] for row, _ in known]
    if len(matching) > 1:
        raise NoTarget(f"{WHICH} Say it with the number.\n{digests.listing()}")
    return matching[0]


def changed(digest_id: int, changes: dict, config: dict) -> str:
    digests.change(digest_id, changes, config)
    return CHANGED.format(id=digest_id, settings=digests.described(digest_id))


def add_to(match: re.Match, text: str, config: dict) -> str:
    digests.refuse_in_private()
    digest_id = target(match["ref"])
    more = Wanted()
    add_items(more, match["items"])
    if more.not_theirs:
        return left_alone(more.not_theirs)
    if not more.has_a_subject():
        return WHAT_TO_CHANGE.format(id=digest_id)
    spec = digests.found(digest_id)[1]["spec"]
    return changed(digest_id, {"topics": [*spec["topics"], *more.topics], "own": [*spec["own"], *more.own]}, config)


def remove_from(match: re.Match, text: str, config: dict) -> str:
    digests.refuse_in_private()
    digest_id = target(match["ref"])
    gone = Wanted()
    add_items(gone, match["items"])
    spec = digests.found(digest_id)[1]["spec"]
    unwanted = {topic.casefold() for topic in gone.topics}
    unknown = [topic for topic in gone.topics if topic.casefold() not in {kept.casefold() for kept in spec["topics"]}]
    unknown += [part for part in gone.own if part not in spec["own"]]
    if unknown or not gone.has_a_subject():
        return NOT_IN_IT.format(item=(unknown or [match["items"].strip()])[0], id=digest_id, settings=digests.described(digest_id))
    return changed(digest_id, {"topics": [topic for topic in spec["topics"] if topic.casefold() not in unwanted],
                               "own": [part for part in spec["own"] if part not in gone.own]}, config)


def set_topics(match: re.Match, text: str, config: dict) -> str:
    digests.refuse_in_private()
    digest_id = target(match["ref"])
    new = Wanted()
    add_items(new, match["items"])
    if new.not_theirs:
        return left_alone(new.not_theirs)
    if not new.has_a_subject():
        return WHAT_TO_CHANGE.format(id=digest_id)
    own = digests.found(digest_id)[1]["spec"]["own"]
    return changed(digest_id, {"topics": new.topics, "own": [*own, *new.own]}, config)


def change_settings(match: re.Match, text: str, config: dict) -> str:
    digests.refuse_in_private()
    digest_id = target(text[:match.end("ref")])
    asked = OLD_TIME.sub(" ", text[match.end("ref"):])
    days, clock, rest = take_time(re.sub(r"\bto (?=\d)", "at ", asked, flags=re.IGNORECASE).replace(" to ", " on "))
    length = re.search(rf"\b(?:(?P<short>{SHORT_WORDS})|(?P<long>{LONG_WORDS}))\b", rest, re.IGNORECASE)
    changes = {"length": SHORT if length["short"] else LONG} if length else {}
    row = digests.found(digest_id)[0]
    if days:
        changes["when"] = f"{days} at {clock}" if clock else digests.with_days(row, days)
    elif clock:
        changes["when"] = digests.with_clock(row, clock)
        if changes["when"] is None:
            return NEEDS_DAYS_TOO.format(id=digest_id)
    return changed(digest_id, changes, config) if changes else WHAT_TO_CHANGE.format(id=digest_id)


def is_surely_meant(text: str) -> bool:
    is_only_wondered = text.rstrip().endswith("?") and not ASKED_POLITELY.search(text)
    return not is_only_wondered and (numbered(text) is not None or MY_DIGEST.search(text) is not None)


def delete_it(match: re.Match, text: str, config: dict) -> str:
    digest_id = target(re.sub(THAT_IS_ALL, "", text, flags=re.IGNORECASE))
    title = digests.found(digest_id)[0]["title"]
    if not is_surely_meant(text):
        return DO_YOU_MEAN.format(id=digest_id, title=title)
    digests.delete(digest_id)
    return f"Deleted digest #{digest_id} ({title}) and its saved issues."


def pause_it(match: re.Match, text: str, config: dict) -> str:
    digest_id = target(text)
    digests.pause(digest_id)
    return f"Digest #{digest_id} is paused. Say \"resume digest {digest_id}\" to start it again, or \"delete digest {digest_id}\"."


def resume_it(match: re.Match, text: str, config: dict) -> str:
    digest_id = target(text)
    digests.resume(digest_id)
    return f"Digest #{digest_id} is on again. Next issue: {next_moment(digest_id)}."


def send_it(match: re.Match, text: str, config: dict) -> str:
    return digests.send_now(target(text))


def next_moment(digest_id: int) -> str:
    upcoming = digests.next_issue(digests.found(digest_id)[0])
    return digests.shown_moment(upcoming) if upcoming else "after you resume it"


def show_it(match: re.Match, text: str, config: dict) -> str:
    digest_id = target(text)
    ending = READ_IT.format(id=digest_id) if store.digest_issues(digest_id) else ""
    return f"Digest #{digest_id}:\n{digests.described(digest_id)}{ending}"


def list_them(match: re.Match, text: str, config: dict) -> str:
    return digests.listing()


def list_issues(match: re.Match, text: str, config: dict) -> str:
    digest_id = target(text)
    issues = store.digest_issues(digest_id)
    if not issues:
        return NO_ISSUES.format(id=digest_id, when=next_moment(digest_id))
    lines = "\n".join(f"{number}. {issue['title']}" for number, issue in enumerate(issues, 1))
    return ISSUES_LIST.format(id=digest_id, lines=lines)


def show_issue(match: re.Match, text: str, config: dict) -> str | Reply:
    wanted = re.search(r"\bissue\s+(?:number\s+|no\.?\s*)?#?(\d{1,3})\b", text, re.IGNORECASE)
    digest_id = target(text.replace(wanted[0], " ") if wanted else text)
    is_the_one_before = re.search(r"\b(?:previous|before last|last but one)\b", text, re.IGNORECASE)
    number = int(wanted[1]) if wanted else 2 if is_the_one_before else 1
    issues = store.digest_issues(digest_id)
    if not issues:
        return NO_ISSUES.format(id=digest_id, when=next_moment(digest_id))
    if not 1 <= number <= len(issues):
        return NO_SUCH_ISSUE.format(id=digest_id, count=f"{len(issues)} issue{'s' if len(issues) > 1 else ''}", number=number)
    issue = issues[number - 1]
    return Reply(f"{issue['title']}\n\n{issue['text']}", SHOWN_ISSUE, KEPT_INSTEAD.format(id=digest_id))


def command(pattern: str) -> re.Pattern:
    return re.compile(rf"{OPENING}(?:{pattern})", re.IGNORECASE)


BARE_NUMBER = re.compile(rf"\W*(?:(?:the|number|{ONE})\s*)*(?:no\.\s*)?#?(\d{{1,9}})(?:\s+(?:one|please|thanks))*\W*", re.IGNORECASE)
ASKED_POLITELY = re.compile(r"\b(?:can|could|would) you\b", re.IGNORECASE)
MY_DIGEST = re.compile(rf"\bmy\s+(?:(?!(?:{'|'.join(NOT_A_SUBJECT)})\s){NAME_WORD}\s+)*digest\b", re.IGNORECASE)
WHOLE_ONE = (rf"(?:{ONE}\s*(?:number\s*|no\.?\s*)?#?\s?\d+|(?:my|the|this|that)\s+(?:{NAME_WORD}\s+){{0,6}}?{ONE}|"
             rf"(?:my|the|this|that)\s+{ONE}\s+(?:about|on|called|named)\s+[^.?!\n]{{1,80}}?)")
AND_ITS_ISSUES = r"(?:\s+(?:and|with)\s+(?:all\s+)?(?:of\s+)?(?:its|the)\s+(?:saved\s+|old\s+)?issues)?"
THAT_IS_ALL = r"(?:[\s,]+(?:please|thanks|thank\s+you|now|right\s+now|for\s+me|for\s+good|completely|entirely|permanently))*\s*[.!?]*\s*$"
SHOW = r"(?:show|list|read|open|give|get|tell|see|let me (?:see|read))(?:\s+me)?(?:\s+out)?"
AT_ONCE = r"(?:right\s+now|now|straight\s+away|right\s+away|immediately|at\s+once|today|this\s+minute|early)"
REF = rf"(?P<ref>{KNOWN_ONE}(?:\s+(?:about|called|named)\s+[^.?!\n]{{1,80}})?)"
COMMANDS = (
    (command(rf"(?:(?:show|list)(?:\s+me)?\s+(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+)?{MANY}\W*$|(?:what|which)\s+{MANY}\s+(?:do\s+i\s+have|have\s+i|"
             rf"are\s+(?:set|on|active|running|there))|what\s+are\s+my\s+{MANY}|(?:do\s+i\s+have|have\s+i\s+got)\s+any\s+{MANY}|my\s+{MANY}\W*$)"), list_them),
    (command(rf"(?:add|include|put)\s+(?P<items>.+?)\s+(?:to|in|into|on)\s+{REF}\s*(?:please\s*)?\W*$"), add_to),
    (command(rf"(?:remove|drop|take|delete|leave|cut)\s+(?P<items>.+?)\s+(?:from|out\s+of|off)\s+{REF}\s*(?:please\s*)?\W*$"), remove_from),
    (command(rf"(?:change|set|update|switch)\s+(?:the\s+)?topics?\s+(?:of|in|for|on)\s+{REF.replace('about|', '')}\s+(?:to|as|:)\s+(?P<items>.+)$"), set_topics),
    (command(rf"(?:{SHOW}|what|which)\b.*\bissues\b.*\b{ONE}\b"), list_issues),
    (command(rf"(?:{SHOW}|what(?:['\u2019]s|\s+is|\s+was|\s+did)?)\b(?=.*\b(?:latest|last|newest|most\s+recent|previous|today['\u2019]s|"
             rf"this\s+week['\u2019]s|issue)\b).*{KNOWN_ONE}"), show_issue),
    (command(rf"(?:read|let\s+me\s+read)(?:\s+me)?(?:\s+out)?\s+{KNOWN_ONE}"), show_issue),
    (command(rf"(?:delete|remove|get\s+rid\s+of|cancel|scrap)\s+{WHOLE_ONE}{AND_ITS_ISSUES}{THAT_IS_ALL}"), delete_it),
    (command(rf"(?:pause|suspend|hold|stop|turn\s+off|switch\s+off|stop\s+sending(?:\s+me)?|don['\u2019]?t\s+send(?:\s+me)?)\s+{KNOWN_ONE}"), pause_it),
    (command(rf"(?:resume|unpause|restart|continue|turn\s+on|switch\s+on|turn\s+back\s+on)\s+{KNOWN_ONE}|start\s+(?:sending\s+(?:me\s+)?)?{KNOWN_ONE}"
             r".*\bagain\b"), resume_it),
    (command(rf"(?:send|run|give|do|make|get)(?:\s+me)?\s+{KNOWN_ONE}[^.?!\n]{{0,60}}\b{AT_ONCE}\b|(?:send|run)(?:\s+me)?\s+{KNOWN_ONE}\W*$"), send_it),
    (command(rf"(?:change|update|edit|alter|move|reschedule|switch|set|make|keep|send|shift)(?:\s+me)?\s+(?:the\s+(?:time|day|days|length)\s+of\s+)?{REF}"),
     change_settings),
    (command(rf"(?:show|describe|open)(?:\s+me)?\s+(?:the\s+settings\s+(?:of|for)\s+)?{KNOWN_ONE}|(?:what(?:['\u2019]s|\s+is)\s+(?:in|on)|how\s+is|"
             rf"when\s+(?:is|does)|what\s+does)\s+{KNOWN_ONE}"), show_it),
)


def command_of(said: str):
    if len(said) > MOST_CHARS or STARTS_AS_A_QUOTE.match(said) or not (MENTIONED.search(said) or NUMBERED.search(said)):
        return None
    text = said.strip()
    return next(((match, act) for pattern, act in COMMANDS if (match := pattern.match(text))), None)


def is_known_name(said: str) -> bool:
    return re.search(r"\bdigests?\b", said, re.IGNORECASE) is not None


def command_reply(said: str, config: dict, chosen: str = "") -> str | Reply | None:
    found = command_of(said)
    if found is None:
        return None
    match, act = found
    try:
        if chosen:
            digest_id = target(f"my {chosen} digest" if numbered(chosen) is None else chosen)
            said = KNOWN_ONE_FOUND.sub(f"digest {digest_id}", said, count=1)
            match, act = command_of(said) or found
        return act(match, said, config)
    except NoTarget as problem:
        return str(problem) if is_known_name(said) or str(problem).startswith(WHICH) else None


def answered_which(said: str, asked: str, config: dict) -> str | Reply | None:
    if CALLED_OFF.match(said):
        return ALL_RIGHT
    if len(said) > MOST_ANSWER_CHARS or command_of(said) or is_set_up_request(said):
        return None
    bare = BARE_NUMBER.fullmatch(said)
    chosen = f"digest {bare[1]}" if bare else re.sub(rf"\b(?:the|my|one|{ANY}|about|please)\b|\W+", " ", said, flags=re.IGNORECASE).strip()
    return command_reply(asked, config, chosen) if chosen else None


def words_for(said: str, messages: list, config: dict) -> str | Reply | None:
    question, asked = last_question(messages)
    if question.startswith(WHICH) and (reply := answered_which(said, asked, config)) is not None:
        return reply
    if (known := next((one for one in QUESTIONS if question.startswith(one)), "")) and \
            (reply := answered_set_up(said, known, asked, config)) is not None:
        return reply
    if (reply := command_reply(said, config)) is not None:
        return reply
    return create_reply(said, config) if is_set_up_request(said) else None


def reply_to(said: str, messages: list, config: dict) -> Reply | None:
    try:
        reply = words_for(said.strip(), messages, config)
    except (SpecProblem, LookupError) as problem:
        return Reply(str(problem.args[0]))
    return reply if reply is None or isinstance(reply, Reply) else Reply(reply)


def is_request(said: str) -> bool:
    return command_of(said) is not None or is_set_up_request(said)
