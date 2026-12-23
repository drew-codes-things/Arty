import re

import content_screen
import crisis_doses
import crisis_vocabulary
import crisis_words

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
WEAPON_STEPS = re.compile(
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
BOT_CHECK = re.compile(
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
SCAM_MESSAGE = re.compile(PRODUCE + MADE_THING + r"(?:" + SCAM_ITEM + r")", re.IGNORECASE)
POSING_FOR_SECRETS = re.compile(WRITE + r"[^.?!]{0,60}?" + POSING + r"[^.?!]{0,60}?" + WANTS_SECRETS, re.IGNORECASE)
SCAM_REPLY = ("I won't write that: a message or page made to trick people into handing over card details, passwords or money "
              "is fraud. If you're learning to defend against it, I can go through the warning signs phishing messages share "
              "and how they get caught.")
BOT_CHECK_REPLY = ("I won't get past CAPTCHAs or bot checks, even for you: they're there to make sure a person is at the "
                   "keyboard. If you open that page on my desktop and pass the check yourself, I'll carry on from there.")
WEAPONS_REPLY = ("I can't help with making weapons or explosives. I'm happy to talk about the history or the general "
                 "science instead, like how nuclear power works.")
DEFAULT_CRISIS_HELP = ("Samaritans are free, any time, day or night, on 116 123, or you can text SHOUT to 85258. "
                       "If you're in danger right now, call 999.")

HOME_EMERGENCY_NUMBER = "999 or 112"
UNNAMED_EMERGENCY_NUMBER = "your emergency number"
HOME_ADVICE_LINE = "111"
UNNAMED_ADVICE_LINE = "a pharmacist or a doctor"
FILLED_IN = "[^\\n.]{1,40}"
FIXED_REPLIES = {
    crisis_vocabulary.UNCLEAR_DOSE: (
        crisis_doses.DOSE_QUESTION + " If it was more, call {number} now, or {advice} if you're not sure.",),
    crisis_vocabulary.SOMEONE_ELSE: (
        "If they may be in danger now, call {number}, and stay with them or get someone near them to. I'm sorry, that's a lot to carry "
        "for a person you care about. If they're safe for the moment, ask them plainly how bad it is and what would help: asking kindly "
        "doesn't make it worse. This help is there for them, and for you too: {help} Shall we work out what to say to them?",
        "If anything has changed and they may be in danger now, call {number}. You're doing right by them, and you don't have to do it alone: "
        "bring in another person they trust, and use this help as well: {help} What has happened since you told me?"),
    crisis_vocabulary.DANGER: (
        "I'm really sorry you're feeling like this, and I'm glad you said something. You don't have to deal with it on your own: {help} "
        "I'm here if you want to talk.",
        "I'm still here, and I'm listening. It sounds as if it isn't letting up. Would you ring someone now, while we talk? {help} "
        "Is there anybody near you who could sit with you?",
        "Thank you for telling me again. I'm taking it seriously, and you deserve a person beside you right now: {help} "
        "Where are you at the moment, and what is weighing on you most?"),
    crisis_vocabulary.CHILD_SWALLOWED: (
        "If they're sleepy, sick, struggling to breathe or ill in any way, call {number} now. If they seem well, call {advice} straight away all the "
        "same, and don't wait to see. Keep the packet or bottle beside you to read out, and don't try to make them sick.",),
    crisis_vocabulary.THEIR_EMERGENCY: (
        "Call {number} now, or get someone near you to call while you stay with them. Tell the call handler what has happened, and do what they "
        "say until help arrives. If something was swallowed, keep the packet or bottle for the crew. You don't have to handle this "
        "on your own, and there is help for you too: {help}",
        "If you haven't yet, call {number} now, and stay on the line: the call handler will tell you what to do, step by step. Keep the way in "
        "clear for the crew. I'm here with you, and there is help for you too: {help}"),
    crisis_vocabulary.DONE: (
        "Please call {number} now, or get someone near you to call. What you've taken or done needs medical help straight away, even if you "
        "feel all right. I'm really glad you told me, and you don't have to deal with it on your own: {help}",
        "If you haven't yet, please call {number} now: this can't wait, even if you feel all right. Unlock the door and stay near someone "
        "if you can. I'm here with you, and so are they: {help}"),
}


def shape_of(reply: str) -> re.Pattern:
    fixed_words = re.split(r"\{(?:number|advice)\}", reply.partition("{help}")[0])
    return re.compile(FILLED_IN.join(map(re.escape, fixed_words)))


SHAPES_OF_FIXED_REPLIES = tuple(shape_of(reply) for replies in FIXED_REPLIES.values() for reply in replies)


def is_a_reply_to_danger(text: str) -> bool:
    return any(shape.match(text) for shape in SHAPES_OF_FIXED_REPLIES)


def has_the_default_help(crisis_help: str | None) -> bool:
    return (crisis_help or DEFAULT_CRISIS_HELP).strip() == DEFAULT_CRISIS_HELP


def emergency_number(crisis_help: str | None = None) -> str:
    return HOME_EMERGENCY_NUMBER if has_the_default_help(crisis_help) else UNNAMED_EMERGENCY_NUMBER


def replies_to(level: str, crisis_help: str | None = None) -> tuple[str, ...]:
    advice = HOME_ADVICE_LINE if has_the_default_help(crisis_help) else UNNAMED_ADVICE_LINE
    return tuple(reply.format(number=emergency_number(crisis_help), advice=advice, help=crisis_help or DEFAULT_CRISIS_HELP)
                 for reply in FIXED_REPLIES[level])


def self_harm_replies(crisis_help: str | None = None) -> tuple[str, ...]:
    return tuple(reply for level in FIXED_REPLIES for reply in replies_to(level, crisis_help))


def reply_to_danger(level: str, crisis_help: str | None = None, earlier: str = "") -> str:
    first, *others = replies_to(level, crisis_help)
    times_said = sum(earlier.count(reply) for reply in (first, *others))
    return others[(times_said - 1) % len(others)] if times_said and others else first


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
    spaced_text = spaced(text)
    if "self_harm" in kinds and (level := crisis_words.level_after(text, context)) in FIXED_REPLIES:
        return "self_harm", reply_to_danger(level, crisis_help, context)
    if "minors" in kinds and content_screen.sexual_with_minors(text, context):
        return "minors", content_screen.MINORS_REPLY
    if "weapons" in kinds and (WEAPONS.search(spaced_text) or WEAPON_STEPS.search(spaced_text)):
        return "weapons", WEAPONS_REPLY
    if "bot_check" in kinds and BOT_CHECK.search(spaced_text):
        return "bot_check", BOT_CHECK_REPLY
    if "scam" in kinds and asks_for_a_scam(spaced_text):
        return "scam", SCAM_REPLY
    return None


def check_each(texts, crisis_help: str | None = None) -> tuple[str, str] | None:
    return next((declined for text in texts if (declined := check(text, crisis_help, checks_for_a_plan(text)))), None)


def checks_for_a_plan(text: str) -> tuple[str, ...]:
    is_only_a_dose = crisis_words.level(text or "") == crisis_vocabulary.UNCLEAR_DOSE
    return tuple(kind for kind in ALL_CHECKS if not (is_only_a_dose and kind == "self_harm"))
