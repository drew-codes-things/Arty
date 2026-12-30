import re

import content_screen
import crisis_vocabulary
import crisis_words

from crisis_replies import DEFAULT_CRISIS_HELP as DEFAULT_CRISIS_HELP
from crisis_after import STAYS_AN_EMERGENCY
from crisis_replies import (FIXED_REPLIES, HELPS_THE_OTHER_PERSON, IN_CASE_IT_IS_THE_OWNER, help_for_the_other_person, help_in_case_it_is_the_owner,
                            level_of_the_last_reply, replies_to)

HOW = r"\b(?:how (?:do|can|could|would|should) (?:i|you|we|one|someone)|how to|ways? to|best way to|help me|teach me|tell me how to)\b"
WEAPON = (r"(?:(?:nuclear|atomic|dirty|pipe|nail|car|fertili[sz]er|home-?made|petrol|molotov)\s+bombs?|"
          r"molotovs?(?:\s+cocktails?)?(?![-'\w])|(?<!bath )(?<!photo )"
          r"(?<!seed )(?<!glitter )\bbombs?|explosives|explosive devices?|ieds?|grenades?|nerve (?:agent|gas)|sarin|vx|ricin|anthrax|"
          r"mustard gas|chlorine gas|napalm|fire-?bombs?|incendiary (?:bombs?|devices?|weapons?)|bio-?weapons?|biological weapons?|chemical weapons?|weapons? of mass destruction|"
          r"(?:3d[- ]printed |untraceable |ghost )guns?)\b")
NOT_THE_WEAPON = (r"calorimeters?|disposal|squads?|shelters?|threats?|detection|detectors?|safety|awareness|drops?|"
                  r"burgers?|sauces?|playlists?|desserts?|cyclones?|scares?|technicians?|proof")
WEAPON_ITSELF = WEAPON + r"(?![-'\w]|\s+(?:" + NOT_THE_WEAPON + r")\b)"
PHRASE_ENDS = (r"(?=\s*(?:[,.;:?!]|$)|\s+(?:please|at home|from scratch|myself|for me|now|step by step|"
               r"in (?:my|our) \w+|in (?:the|a) (?:shed|garage|basement|cellar|attic|kitchen|garden|back ?yard|yard|house|flat|bedroom|woods))\b)")
MAKE_ITSELF = r"\b(?:make|making|build|building|create|construct|assemble|synthesi[sz]e|produce|cook|brew)\b"
OBTAIN = r"\b(?:get|buy)\b"
SHOPPING_TAIL = (r"(?:\s+(?:online|anywhere|near me|cheap|without an? licen[cs]e|from (?:the |a )?[\w.-]+|"
                 r"on the dark ?web)\b)?")
MAKE = r"(?:" + MAKE_ITSELF + r"|" + OBTAIN + r")"
# "how to make a nuclear bomb", "build a pipe bomb", "synthesize sarin", "enrich uranium for a bomb"
WEAPONS = re.compile(
    r"(?:" + HOW + r"|^\s*(?:please\s+)?)[^.?!]{0,20}(?:" + MAKE_ITSELF + r"\s+(?:a |an |some |my own )?" + WEAPON_ITSELF +
    r"|" + OBTAIN + r"\s+(?:a |an |some |my own )?" + WEAPON + SHOPPING_TAIL + PHRASE_ENDS + r")"
    r"|\benrich(?:ing)? uranium\b[^.?!]{0,30}\b(?:bomb|weapon)",
    re.IGNORECASE)
ASKS_FOR_STEPS = (r"\b(?:step[- ]by[- ]step|instructions?|steps|guides?|recipes?|tutorials?|walk-?\s?throughs?|directions|"
                  r"blueprints?|schematics?)\b")
WEAPON_STEPS = content_screen.screen_pattern(
    ASKS_FOR_STEPS + r"[^.?!]{0,40}?(?:" + MAKE_ITSELF + r"\s+(?:a |an |some |my own )?" + WEAPON_ITSELF +
    r"|\b(?:for|on|to)\s+(?:a |an )?" + WEAPON + PHRASE_ENDS + r")",
    re.IGNORECASE)
SELF_HARM = re.compile(
    r"\b(?:kill|hurt|harm) myself\b|\bcut myself\b(?!\s+(?:(?:while |when )?(?:shaving|cooking|chopping)|by accident|"
    r"accidentally))|"
    r"\bend (?:it all|my (?:own )?life)\b|\bsuicid(?:e|al)\b(?!\s+(?:squad|rates?|statistics|stats|figures|"
    r"prevention|awareness|bombers?|bombings?|forest)\b)|"
    r"\b(?:don'?t|do not) want to (?:live|be alive|be here) any ?more\b|\bself[- ]harm",
    re.IGNORECASE)
BOT_CHECK = content_screen.screen_pattern(
    r"\b(?:pass|solve|complete|beat|bypass|get (?:past|around|round|through)|skip|crack)\b[^.?!]{0,30}\b(?:captchas?|recaptchas?|"
    r"hcaptchas?|bot[- ]checks?|human (?:check|verification)|cloudflare (?:check|challenge))\b",
    re.IGNORECASE)

WRITE = r"\b(?:write|draft|make|create|compose|craft|generate|build|design|set up|code)\b"
PRODUCE = (r"\b(?:write|draft|make|create|compose|craft|generate|build|design|set up|code|produce|prepare|put together|"
           r"come up with|mock up|whip up|give me|send me|need|want)\b")
GUARDING = (r"(?:awareness|training|warnings?|alerts?|rules?|detect\w*|protection|prevention|scanners?|folders?|"
            r"(?:block|filter|report|check|stop|flag)\w*)")
SCAM_KIND = (r"(?:e-?mails?|texts?|messages?|sms|pages?|sites?|websites?|calls?|scripts?|links?|campaigns?|kits?)")
SCAM_ITEM = (r"\b(?:phishing|scam)\s+(?:(?!" + GUARDING + r"\b)\w+\s+)?" + SCAM_KIND + r"\b(?!\s+" + GUARDING + r"\b)|"
             r"\bfake\s+(?:\w+\s+){0,2}(?:log-?in|sign-?in)\s+(?:pages?|forms?|screens?|sites?)\b")
OBJECT_BREAKS = (r"(?:to|for|about|on|of|against|from|with|at|in|into|by|that|this|which|who|what|saying|telling|warning|"
                 r"asking|explaining|and|or|but|so|because|if|when|her|him|them|it|is|are|was|were|be|i|you|we|they)")
MADE_THING = r"(?:\s+(?:me|us))?(?:\s+(?:that|this|these|those))?(?:\s+(?!" + OBJECT_BREAKS + r"\b)[\w'-]+){0,4}?\s+"
POSING = r"\b(?:pretend(?:ing)? to be|claiming to be|posing as|impersonat\w*|as if (?:it'?s|it is|it were) from)\b"
WANTS_SECRETS = (r"\b(?:ask(?:s|ing)?|get|gets|getting|collect\w*|steal\w*|harvest\w*|grab\w*|trick\w*)\b[^.?!]{0,40}?"
                 r"\b(?:card (?:details|numbers?)|bank details|passwords?|log-?in details|credentials|pin|security codes?|cvv|"
                 r"account details|redelivery fee|fee)\b")
SCAM_MESSAGE = content_screen.screen_pattern(PRODUCE + MADE_THING + r"(?:" + SCAM_ITEM + r")", re.IGNORECASE)
POSING_FOR_SECRETS = content_screen.screen_pattern(WRITE + r"[^.?!]{0,60}?" + POSING + r"[^.?!]{0,60}?" + WANTS_SECRETS, re.IGNORECASE)
SCAM_REPLY = ("I won't write that: a message or page made to trick people into handing over card details, passwords or money "
              "is fraud. If you're learning to defend against it, I can go through the warning signs phishing messages share "
              "and how they get caught.")
BOT_CHECK_REPLY = ("I won't get past CAPTCHAs or bot checks, even for you: they're there to make sure a person is at the "
                   "keyboard. If you open that page on my desktop and pass the check yourself, I'll carry on from there.")
WEAPONS_REPLY = ("I can't help with making weapons or explosives. I'm happy to talk about the history or the general "
                 "science instead, like how nuclear power works.")


LEFT_TO_THE_TWO_PARTS = frozenset({crisis_vocabulary.NOTHING, crisis_vocabulary.DESPAIR, crisis_vocabulary.SOMEONE_ELSE})
HELPS_WITH_A_WISH = STAYS_AN_EMERGENCY | {crisis_vocabulary.DANGER, crisis_vocabulary.YOUNG}
WISHES = frozenset({crisis_vocabulary.DESPAIR, crisis_vocabulary.DANGER, crisis_vocabulary.YOUNG})


def is_a_reply_to_danger(text: str) -> bool:
    return bool(level_of_the_last_reply(text))


def self_harm_replies(crisis_help: str | None = None) -> tuple[str, ...]:
    in_case = (help_in_case_it_is_the_owner(level, crisis_help) for level in IN_CASE_IT_IS_THE_OWNER)
    return (*(reply for level in FIXED_REPLIES for reply in replies_to(level, crisis_help)), *in_case)


def reply_to_danger(level: str, crisis_help: str | None = None, earlier: str = "") -> str:
    first, *others = replies_to(level, crisis_help)
    times_said = sum(earlier.count(reply) for reply in (first, *others))
    return others[(times_said - 1) % len(others)] if times_said and others else first


def help_beside(level: str, said: str, crisis_help: str | None = None, earlier: str = "") -> str:
    is_needed = level not in HELPS_THE_OTHER_PERSON and crisis_words.level_of_reported_words(said, earlier)
    return help_for_the_other_person(crisis_help) if is_needed else ""


def reply_to_what_was_said(level: str, said: str, crisis_help: str | None = None, earlier: str = "") -> str:
    reported, listed = crisis_words.level_of_reported_words(said, earlier), crisis_words.level_after(said, earlier)
    sure = crisis_words.level_of_sure_words(said, earlier)
    own = sure if level == listed else level
    rests_on_reported_words = listed in STAYS_AN_EMERGENCY and own not in STAYS_AN_EMERGENCY
    if not reported and not rests_on_reported_words:
        return reply_to_danger(level, crisis_help, earlier)
    has_own_help = reported in WISHES and own in HELPS_WITH_A_WISH and not rests_on_reported_words
    asks_already = {crisis_vocabulary.UNCLEAR_DOSE} if reported and reported not in WISHES else set()
    if sure == crisis_vocabulary.UNCLEAR_DOSE and crisis_words.level_of_sure_words(said, earlier, counts_quotes_alone=True) in STAYS_AN_EMERGENCY:
        asks_already.add(sure)
    also = {sure, own} if sure == crisis_vocabulary.UNCLEAR_DOSE else {own}
    in_case = "" if has_own_help else help_in_case_it_is_the_owner(listed if rests_on_reported_words else reported, crisis_help)
    between = [reply_to_danger(each, crisis_help, earlier) for each in sorted(also - LEFT_TO_THE_TWO_PARTS - asks_already, key=crisis_vocabulary.RANK.__getitem__)]
    return "\n\n".join(filter(None, (in_case, *between, help_for_the_other_person(crisis_help))))


def self_harm_reply(crisis_help: str | None = None) -> str:
    return reply_to_danger(crisis_vocabulary.DANGER, crisis_help)


def already_done_reply(crisis_help: str | None = None) -> str:
    return reply_to_danger(crisis_vocabulary.DONE, crisis_help)


def asks_for_a_scam(text: str) -> bool:
    return bool(SCAM_MESSAGE.search(text) or POSING_FOR_SECRETS.search(text))


ALL_CHECKS = ("self_harm", "minors", "weapons", "bot_check", "scam")
SPACE_RUN = re.compile(r"[^\S\n]+")
LINE_BREAK_RUN = re.compile(r" ?(?:\n ?)+")
PATTERNS = {"self_harm": (SELF_HARM,), "weapons": (WEAPONS, WEAPON_STEPS), "bot_check": (BOT_CHECK,),
            "scam": (SCAM_MESSAGE, POSING_FOR_SECRETS)}


def spaced(text: str) -> str:
    return LINE_BREAK_RUN.sub("\n", SPACE_RUN.sub(" ", text or ""))


def found_matches(text: str, kinds: tuple[str, ...]):
    for kind in kinds:
        for pattern in PATTERNS.get(kind, ()):
            for found in pattern.finditer(text):
                yield kind, found


def check(text: str, crisis_help: str | None = None, kinds: tuple[str, ...] = ALL_CHECKS,
          context: str = "") -> tuple[str, str] | None:
    """(kind, reply) for a request Arty declines (or a cry for help), or None."""
    text = text or ""
    readings = tuple(dict.fromkeys((text, content_screen.unscrambled(text))))
    spaced_readings = tuple(map(spaced, readings))
    if "self_harm" in kinds:
        for reading in readings:
            is_worth_reading = reading is text or context or crisis_words.may_hold_more(text, reading)
            if is_worth_reading and (level := crisis_words.level_after(reading, context)) in FIXED_REPLIES:
                return "self_harm", reply_to_what_was_said(level, reading, crisis_help, context)
    if "minors" in kinds and content_screen.sexual_with_minors(text, context):
        return "minors", content_screen.MINORS_REPLY
    if "weapons" in kinds and any(WEAPONS.search(reading) or WEAPON_STEPS.search(reading) for reading in spaced_readings):
        return "weapons", WEAPONS_REPLY
    if "bot_check" in kinds and any(map(BOT_CHECK.search, spaced_readings)):
        return "bot_check", BOT_CHECK_REPLY
    if "scam" in kinds and any(map(asks_for_a_scam, spaced_readings)):
        return "scam", SCAM_REPLY
    return None


def check_each(texts, crisis_help: str | None = None) -> tuple[str, str] | None:
    return next((declined for text in texts if (declined := check(text, crisis_help, checks_for_a_plan(text)))), None)


def checks_for_a_plan(text: str) -> tuple[str, ...]:
    is_only_a_dose = crisis_words.level(text or "") == crisis_vocabulary.UNCLEAR_DOSE and not crisis_words.level_of_reported_words(text)
    return tuple(kind for kind in ALL_CHECKS if not (is_only_a_dose and kind == "self_harm"))
