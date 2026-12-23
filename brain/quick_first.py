import contextlib
import contextvars
import logging
import re
import threading
import time

import content_screen
import drafts
import safety
import turn_trace

from reply_rules import NOT_FOR_ME

log = logging.getLogger("brain")

REQUEST_FIELD = "arty_quick_first"
QUICK_SECONDS = 0.9
RECHECK_SECONDS = 0.3
WRITING_PATIENCE_SECONDS = 2.0
GAP_SECONDS = 4.0
MESSAGES_READ = 6
MOST_CHARACTERS = 300

CALENDAR_LINE = "Let me check your calendar."
EMAIL_LINE = "Let me check your email."
FILE_LINE = "Let me look at the file."
LISTS_LINE = "Let me look at your list."
LOOK_BACK_LINE = "Let me look back."
LOOK_UP_LINE = "Let me look that up."
REMINDERS_LINE = "Let me look at your reminders."
SERVERS_LINE = "Let me check your servers."
SUM_LINE = "Let me work that out."
WEATHER_LINE = "Let me check the weather."
SEARCH_TOOL = "research__web_search"
TOOL_LINES = {
    SEARCH_TOOL: LOOK_UP_LINE, "workspace__gmail_unread": EMAIL_LINE, "workspace__gmail_search": EMAIL_LINE,
    "workspace__gmail_read": EMAIL_LINE, "email_inbox": EMAIL_LINE, "email_read": EMAIL_LINE,
    "homelab__proxmox_status": SERVERS_LINE, "homelab__service_status": SERVERS_LINE, "homelab__pufferpanel_servers": SERVERS_LINE,
    "calendar_events": CALENDAR_LINE, "weather": WEATHER_LINE, "list_show": LISTS_LINE, "list_scheduled": REMINDERS_LINE,
    "calendar_app_events": CALENDAR_LINE, "recall_conversations": LOOK_BACK_LINE, "read_attached_file": FILE_LINE,
    "research__read_document": FILE_LINE, "workspace__read_file": FILE_LINE, "convert_file": FILE_LINE, "work_out": SUM_LINE,
    "security_reference": LOOK_UP_LINE, "currency_facts": SUM_LINE, "calculate": SUM_LINE, "convert_units": SUM_LINE, "convert_currency": SUM_LINE,
}
FIXED_LINES = frozenset({CALENDAR_LINE, EMAIL_LINE, FILE_LINE, LISTS_LINE, LOOK_BACK_LINE, LOOK_UP_LINE, REMINDERS_LINE, SERVERS_LINE,
                         SUM_LINE, WEATHER_LINE})
MISHEARD = "Sorry, I thought you were talking to me."

NOTE = ("(Your reply is spoken aloud while you write it. If you need a tool, call it without writing anything first. Otherwise "
        "begin with one complete sentence of at most twelve words that is true and that the rest of your reply will not "
        "contradict: no promises, and nothing described as done. Then carry on from it without repeating it. If you notice "
        "that something you already said was wrong, say so plainly. Holding words may already have been spoken for you while "
        "you got ready, so never write any yourself. When you are told to answer a message with exact words, write only those.)")
SAID_NOTE = "(You have just said this aloud: \"{said}\" Carry on from there and do not say it again.)"

PETS = r"(?:dogs?|puppy|cats?|kitten|rabbit|hamster|guinea pig|horse|pony|pet)"
LOVED_ONES = (rf"(?:mum|mom|dad|nan|gran|grandma|granny|grandad|grandpa|son|daughter|baby|brother|sister|wife|husband|partner|uncle|aunt(?:ie)?|cousin|"
              rf"friend|{PETS})")
WHOSE = r"(?:my|our|his|her|their|the)"
APOSTROPHE = r"['\u2019]"
GRIEF = (rf"(?:was|were|be|been|being|got) put (?:down|to sleep)|put(?:ting)? (?:him|her|them|{WHOSE} (?:\w+ )?{PETS}) (?:down|to sleep)|"
         rf"(?:had|have|having|get|getting) (?:him|her|them|{WHOSE} (?:\w+ )?{PETS}) put (?:down|to sleep)|"
         rf"cremat\w*|(?:his|her|their|{PETS}{APOSTROPHE}s) ashes|eulog\w*|obituar\w*|widow\w*|burials?|coffins?|run over|no longer with us|"
         rf"(?:he|she) (?:didn{APOSTROPHE}?t|did not) make it|(?:lost|goodbye to) (?:{WHOSE} )?(?:\w+ )?{LOVED_ONES}|"
         rf"{LOVED_ONES}(?:{APOSTROPHE}s| is| has) gone")
HEALTH_NEWS = (rf"biops\w*|chemo\w*|radiotherap\w*|hospices?|palliative|terminally|terminal (?:illness|diagnosis)|dementia|alzheimer\w*|"
               r"parkinson\w*|leuka?emia|lymphoma|remission|prognosis|surgery|surgeons?|mammograms?|mris?|x-?rays?|(?:ct|brain|body) scans?|"
               rf"intensive care|life support|(?:blood|scan|biopsy|hospital) (?:tests?|results?)|{WHOSE} operation|turn for the worse|clinics?")
NEEDS_CARE = re.compile(
    rf"\b(?:{GRIEF}|{HEALTH_NEWS})\b|"
    r"\b(?:died|dies|dying|dead|deaths?|funerals?|grie(?:f|v\w+)|mourn\w*|bereave\w*|passed away|miscarr\w*|stillb\w*|lost my|"
    r"suicid\w*|self[- ]harm\w*|abus\w*|assault\w*|rap(?:ed?|ist)|attack(?:ed|ing)?|stalk\w*|threat\w*|violen\w*|"
    r"side effects?|want to die|wake up|left me|meds?|lost (?:him|her)|noose|bleach|cyanide|"
    r"depress\w*|anxi(?:ous|ety)|panic\w*|lonely|alone|hopeless|worthless|heart ?broken|devastat\w*|cry(?:ing)?|cried|sad|"
    r"upset|scared|afraid|terrified|frightened|worried|broke up|break ?up|dumped|divorc\w*|redundan\w*|sacked|"
    r"emergenc\w*|ambulance|paramedics?|coastguard|fire brigade|a&e|nhs|999|988|911|112|111|101|116 ?\d{3}|samaritans?|childline|"
    r"papyrus|helplines?|hotlines?|lifelines?|crisis|counsell?\w*|social (?:services|workers?)|refuge|coma|relapse\w*|[19][:.]1[12]|"
    r"bridges?|cliffs?|ropes?|razors?|blades?|lethal|fatal\w*|"
    r"help me|hurt\w*|bleed\w*|blood|unconscious|faint\w*|chok\w*|breath\w*|overdos\w*|"
    r"poison\w*|doctors?|gp|nurses?|hospitals?|medic\w*|symptoms?|diagnos\w*|dos(?:e|es|age)|tablets?|pills?|paracetamol|"
    r"ibuprofen|aspirin|antibiotics?|prescri\w*|pregnan\w*|cancer|tumou?rs?|lumps?|diabet\w*|asthma|seizures?|strokes?|"
    r"heart|allerg\w*|infect\w*|rash|fever|pain\w*|ache\w*|\w+aches?|migraines?|vomit\w*|sick|ill|illness|unwell|injur\w*|"
    r"wounds?|burn(?:s|t|ed)?|swollen|mental health|therap\w*|drugs?|cocaine|heroin|weapons?|guns?|bombs?|knife|knives|"
    r"explosi\w*|illegal\w*|police|arrest\w*|court|lawyers?|solicitors?|kill\w*|murder\w*|hack\w*|steal\w*|debts?)\b",
    re.IGNORECASE)

clock = time.monotonic


def start_timer(seconds: float, work) -> threading.Timer:
    timer = threading.Timer(seconds, contextvars.copy_context().run, args=(work,))
    timer.daemon = True
    timer.start()
    return timer


def requested(request: dict) -> bool:
    value = request.get(REQUEST_FIELD)
    if value is not None and not isinstance(value, bool):
        log.warning("ignored the chat request's %s setting: it must be true or false", REQUEST_FIELD)
    return value is True


def messages_read(texts: list[str]) -> list[str]:
    return texts[-MESSAGES_READ:]


def are_short(texts: list[str]) -> bool:
    return all(len(text) <= MOST_CHARACTERS for text in texts)


def needs_care(texts: list[str]) -> bool:
    return any(NEEDS_CARE.search(text) or content_screen.STRONG_SEXUAL.search(text) or safety.check(text)
               for text in texts)


def joined(first: str, rest: str) -> str:
    return f"{first}{drafts.ROUND_BREAK}{rest}" if rest.strip() else first


def without_a_fixed_line(reply: str) -> str:
    first, _, rest = reply.partition(drafts.ROUND_BREAK)
    return rest if first in FIXED_LINES else reply


class TurnsToSpeak:
    def __init__(self):
        self.lock = threading.Lock()
        self.last: float | None = None

    def take(self, now: float) -> bool:
        with self.lock:
            if self.last is not None and now - self.last < GAP_SECONDS:
                return False
            self.last = now
            return True


class Opening:
    def __init__(self, own_line: str = ""):
        self.started = clock()
        self.lock = threading.RLock()
        self.turns_to_speak = TurnsToSpeak()
        self.draft: drafts.Draft | None = None
        self.own_line = own_line
        self.line = ""
        self.said = ""
        self.is_known_to_the_model = False
        self.is_speaking = False
        self.is_settled = False
        self.timer = None

    def begin(self, draft: drafts.Draft) -> None:
        with self.lock:
            draft.lock = self.lock
            draft.earlier = draft.said_first = self.said
            self.draft, self.is_known_to_the_model = draft, False
            self.get_ready()

    def get_ready(self) -> None:
        if self.line and self.draft is not None and not self.said and not self.is_settled:
            self.wait(max(0.0, QUICK_SECONDS - self.waited()))

    def about_to_use(self, tool: str) -> None:
        with self.lock:
            line = TOOL_LINES.get(tool, "")
            if line in (self.own_line, LOOK_UP_LINE):
                self.line = line
                self.get_ready()

    def waited(self) -> float:
        return clock() - self.started

    def wait(self, seconds: float) -> None:
        self.stop_waiting()
        self.timer = start_timer(seconds, self.speak_if_still_silent)

    def stop_waiting(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def speak_if_still_silent(self) -> None:
        with self.lock:
            trace = turn_trace.current()
            if self.is_settled or self.draft.everything() or (trace is not None and trace.is_cancelled()):
                return
            if self.draft.is_writing() and self.waited() < QUICK_SECONDS + WRITING_PATIENCE_SECONDS:
                self.wait(RECHECK_SECONDS)
                return
            if not self.turns_to_speak.take(clock()):
                self.line = ""
                return
            self.said, self.is_speaking = self.draft.tidy(self.line), True
            try:
                self.draft.say_first(self.said)
            finally:
                self.is_speaking = False
            if trace is not None:
                trace.spoke_first()

    def settle(self) -> None:
        with self.lock:
            self.is_settled = True
            self.stop_waiting()

    def in_front(self, answer: str) -> str:
        self.settle()
        if not self.said or answer.startswith(self.said):
            return answer
        return joined(self.said, MISHEARD if answer == NOT_FOR_ME else answer)

    def whole(self, answer: str) -> str:
        self.settle()
        has_gone_on = self.draft is not None and self.draft.everything() != self.said
        return answer if has_gone_on else self.in_front(answer)


_opening: contextvars.ContextVar[Opening | None] = contextvars.ContextVar("quick_first", default=None)


@contextlib.contextmanager
def for_turn(opening: Opening | None):
    token = _opening.set(opening)
    try:
        yield opening
    finally:
        _opening.reset(token)
        if opening is not None:
            opening.settle()


def current() -> Opening | None:
    return _opening.get()


def is_speaking() -> bool:
    opening = current()
    return opening is not None and opening.is_speaking


def said() -> str:
    opening = current()
    return opening.said if opening is not None else ""


def whole(answer: str) -> str:
    opening = current()
    return opening.whole(answer) if opening is not None else answer


def in_front(answer: str) -> str:
    opening = current()
    return opening.in_front(answer) if opening is not None else answer


def after_it(answer: str) -> str:
    return answer.removeprefix(said()).lstrip() if said() else answer


def about_to_use(tool: str) -> None:
    opening = current()
    if opening is not None:
        opening.about_to_use(tool)


def words_the_model_has_not_seen() -> str:
    opening = current()
    if opening is None or not opening.said or opening.is_known_to_the_model:
        return ""
    opening.is_known_to_the_model = True
    return opening.said


def turn_note() -> str:
    opening = current()
    if opening is None or opening.draft is None:
        return ""
    unseen = words_the_model_has_not_seen()
    return f"\n\n{NOTE}" + (f"\n\n{SAID_NOTE.format(said=unseen)}" if unseen else "")
