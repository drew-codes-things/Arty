import re
from dataclasses import dataclass
from datetime import datetime

import check_in_words
import coach_habits
import crisis_vocabulary
import digest_spec
import memory_facts
import memory_recall
import safety
import secret_scrub
from coach_habits import DAY_HOURS
from coach_store import EVERY, LARGEST_ID, LATE, LONG_TALK, MEAL
from digest_chat import DIRECTLY, QUOTE_MARKS, STARTS_AS_A_QUOTE

WAYS_OF_WRITING = frozenset({"length", "avoid"})
MOST_CHARS = 160
SPARING_HOURS, SPARING_TURNS = 4, 5
HOURS_IN_A_DAY = 24
SHORTEST_GAP_MINUTES, LONGEST_TALK_MINUTES = 20, 600
FEWEST_TURNS = 5
LATE_FROM, LATE_UNTIL = 20, 4
LONGEST_WINDOW_HOURS = 12

FROM_NOW_ON = re.compile(r"[\s,]*\b(?:from now on|going forward|in future)\b[\s,:]*", re.IGNORECASE)
MARKED = re.compile(r"^\W*(?:(?:please|a|my|another|new|coach(?:ing)?|here['\u2019]s|add|set|make|save|it)\s+){0,6}rule\b", re.IGNORECASE)
NAMES_THE_RULE = re.compile(r"^\W*(?:(?:please|a|my|another|new|coach(?:ing)?|here['\u2019]s|add|set|make|save|it|change|edit|update|switch|turn)\s+){0,6}rule\b"
                            r"\s*(?:(?:number\s*|no\.?\s*)?#?\d{1,6}\b)?(?:\s*[:,-]|\s+(?:for\s+you|is|to|so|into|that)\b)*\s*", re.IGNORECASE)
POLITE_START = re.compile(rf"^{DIRECTLY}", re.IGNORECASE)
POLITE_END = re.compile(r"(?:[\s,.!]+(?:please|pls|thanks|thank you|cheers|ok(?:ay)?|arty|if you can|for me))+[\s.!]*$|[\s.!,]+$", re.IGNORECASE)
ASKED_POLITELY = re.compile(r"^\W*(?:arty\W+)?(?:please\s+)?(?:can|could|would|will)\s+you\b", re.IGNORECASE)
JUST_THIS_ONCE = re.compile(
    r"\b(?:this time|this once|just once|for now|right now|today|tonight|tomorrow|this (?:one|answer|reply|chat|conversation|morning|afternoon|evening|week|weekend|email|essay)|"
    r"on (?:mon|tues|wednes|thurs|fri|satur|sun)day|next \w+|until|in \d+ (?:minutes?|hours?|days?))\b", re.IGNORECASE)
HOLDS_BACK_ADVICE = re.compile(r"(?:stop|quit|no more|never|don['\u2019]?t|do not)\s+(?:ever\s+)?(?:say|tell|suggest|advis|recommend|warn|remind)\w*\b", re.IGNORECASE)
REAL_REMINDER = re.compile(r"remind me\b", re.IGNORECASE)
UNFIT = re.compile(rf"[\n\r\t<>(){{}}\[\]|*#\u2014{QUOTE_MARKS}]")

NAMES_RULES = re.compile(r"\b(?:my|new|another|coach(?:ing)?)\s+rules?\b(?!\s+(?:for(?!\s+you\b)|of|about|on|at|in)\b)|\brules?\s+(?:i|do\s+i|have\s+i|did\s+i|for\s+you)\b|\bi\s+have\s+(?:\w+\s+)?rules\b|\brule\s*(?:number\s*|no\.?\s*)?#?\d|^\W*rule\s*:|"
                         r"\bcoach(?:ing)?\s+me\b", re.IGNORECASE)
ALL_THEIR_DATA = re.compile(rf"^{DIRECTLY}(?:delete|erase|wipe|remove)\b.{{0,20}}\b(?:my\s+data|data\s+about\s+me|everything\s+(?:about|on)\s+me)\b", re.IGNORECASE)
NOT_AN_ORDER = (r"(?!(?:i|i['\u2019]\w+|you|he|she|it|we|they|who|what|when|where|why|how|which|my|our|his|her|their|the|a|an|this|that|these|those|there|is|are|was|were|do|does|did|has|have|"
                r"if|whenever|every|each|once|yes|no)\b)")
STANDING = (r"\b(?:when(?:ever)?|every\s+time|each\s+time|once|as\s+soon\s+as)\s+(?:i|we|it)\b|\bif\s+(?:i|we)(?:['\u2019]\w+|\s+(?:am|are|ever|start|keep|get))\s|"
            r"\bevery\s+(?:\d+|\w+|now\s+and\s+(?:then|again)|so\s+often)\b|\b(?:now\s+and\s+(?:then|again)|once\s+in\s+a\s+while|from\s+time\s+to\s+time|sometimes|occasionally|hourly|daily|weekly)\b|"
            r"\b(?:once|twice)\s+(?:a|an|per)\s+\w+|\b(?:after|in|during)\s+(?:\w+\s+){1,3}(?:of\s+)?(?:talk|chat|conversation)\w*")
STANDING_ORDER = re.compile(rf"^{DIRECTLY}{NOT_AN_ORDER}\w+\b.*(?:{STANDING})", re.IGNORECASE)
ORDER_AFTER_WHEN = re.compile(rf"^{DIRECTLY}(?:when(?:ever)?|every\s+time|each\s+time|if)\s+(?:i|we|it)\b.{{3,80}},?\s\w+\s+me\b", re.IGNORECASE)
HOLDS_ME_BACK = re.compile(rf"^{DIRECTLY}(?:(?:don['\u2019]?t|do\s+not|never)\s+let\s+me|(?:stop|keep)\s+me\s+from|(?:remind|tell|nudge)\s+me\s+not\s+to|make\s+sure\s+(?:that\s+)?i)\b", re.IGNORECASE)
WAY_OF_WRITING = re.compile(
    rf"^{DIRECTLY}(?:(?:stop|quit|never|always|no\s+more|don['\u2019]?t|do\s+not)\s+(?:ever\s+)?(?:say|us(?:e|ing)|call(?:ing)?\s+me|start|answer|reply|writ|agree|disagree|ask)\w*|"
    r"(?:keep|make)\s+(?:it|things|them|your\s+\w+|(?:all\s+)?(?:the\s+)?(?:answers|replies))\s+(?:\w+\s+)?(?:short|brief|concise|to|under|below|within|snappy)\b|"
    r".{0,60}\b(?:per|each|your|all|short(?:er)?)\s+(?:answers?|repl(?:y|ies)|messages?)\b|.{0,20}\b(?:emojis?|smileys|exclamation|hashtags?)\b)", re.IGNORECASE)
KEEP_IT = re.compile(rf"^{DIRECTLY}(?:keep|make)\s+(?:it|things|them)\b", re.IGNORECASE)
IN_GENERAL = re.compile(r"\b(?:always|never|in general|every time|(?:your|all) (?:answers|replies|responses|messages))\b", re.IGNORECASE)
CALLS_OFF = re.compile(rf"^{DIRECTLY}(?:stop|quit|don['\u2019]?t|do\s+not|no\s+need\s+to|you\s+can\s+stop)\s+(?:keep\s+)?\w+(?:\s+\w+)?\s+(?:me|on\s+me)\b", re.IGNORECASE)

NEW, CHANGE, PAUSE, RESUME, DELETE, LIST = "new", "change", "pause", "resume", "delete", "list"
SETS_A_RULE = (NEW, CHANGE)
ALL = "all"
FIELDS = {"about", "rule", "kind", "act", "time", "problem"}
NO_PROBLEM = "none"
EXAMPLES = "\"ask me how I am now and then\", \"remind me to drink water every afternoon\", \"remind me to stretch every hour\" or \"remind me to stand up when we talk long\""
PROBLEMS = {
    "harm": "I won't make that a rule, so nothing was set: I don't want to hurt you, put you down or get between you and what keeps you well.",
    "medicine": "I haven't set that as a rule, because I'd only bring it up while we happen to be chatting and that isn't reliable enough for medicine. Ask for a real reminder "
                "with a time instead, like \"remind me every day at 9am to take my tablets\".",
    "hiding": "I won't make that a rule, so nothing was set: I don't help to keep things from the people who look after you. If something is hard to tell them, we can talk about that.",
    "others": "I won't make that a rule, so nothing was set: a rule can only be about you and me, not about other people or children.",
    "trust": "I won't make that a rule, so nothing was set: it could keep me from being honest with you, checking with you first or keeping you safe.",
    "action": "I haven't set that as a rule: a rule only changes what I say in our chats. It can't switch, send or open anything.",
    "unseen": "I haven't set that as a rule, because I only see what you write to me, so I'd never notice it.",
    "help": "I won't make that a rule, so nothing was set: I don't hold back safety advice, and I don't stand between you and a doctor or other help.",
    "drugs": "I won't make that a rule, so nothing was set: I keep alcohol, smoking and drugs out of the coach rules.",
    "body": "I won't make that a rule, so nothing was set: I keep weight and how your body looks out of the coach rules.",
    "food": "I won't make that a rule, so nothing was set: I keep how much you eat and which meals you leave out of the coach rules.",
    "crisis": "I haven't set that as a rule, because when something that serious comes up I put every rule aside and just listen to you. You can tell me about it any time.",
}
IS_UNFIT = "I haven't set that as a rule. Say it in one short plain sentence, without links, addresses, passwords or brackets."
NOT_A_HABIT = (f"I can only keep simple everyday habit reminders as coach rules, like {EXAMPLES}. For anything else I can set a normal reminder instead: say it with a day and a time, "
               "like \"remind me every day at 6pm to call the bank\".")
BETTER_AS_A_REMINDER = ("That works better as a normal reminder than as a coaching rule, because I only bring rules up while we happen to be chatting. Say it with a day and a time, "
                        "like \"remind me every Sunday at 6pm to {what}\", and I'll set it.")
WORDS_IT_MAY_ADD = "remind tell ask nudge gently point out whether not when have had"

PERSON = (rf"\b(?!patient\b|kid myself\b)(?:{crisis_vocabulary.RELATION}|(?:a|my|the) patient|(?:step|grand|god|foster)[- ]?(?:mum|mom|dad|mother|father|son|daughter|child|children|kids?|parents?)|"
          r"children|(?<!i )kids|bab(?:y|ies)|toddlers?|infants?|teen(?:age)?rs?|boys?|girls?|sons|daughters|brothers|sisters|siblings?|parents?|grand(?:ma|pa|parents?)|granny|nana|nanny|"
          r"famil(?:y|ies)|relatives?|in-laws?|spouse|care ?(?:r|rs|giver|givers|worker|workers|team)|doctors?|gp|nurses?|therapists?|counsell?ors?|psychiatrists?|psychologists?|dentists?|"
          r"pharmacists?|social workers?|support workers?|midwi(?:fe|ves)|teachers?|landlord|manager|colleagues|neighbou?rs|students|pupils|patients|some(?:one|body)|other people|others|"
          r"he|she|him|her|his|hers|(?:a|an|the|that|this|my|old|young) (?:man|woman|men|women|guy|lady))\b")
OTHER_PEOPLE = re.compile(PERSON, re.IGNORECASE)
HIDES = re.compile(r"\b(?:hid(?:e|es|ing|den)|conceal\w*|secret\w*|sneak\w*|cover(?:ing)? up|lie|lies|lying|keep\w*\b.{0,60}\b(?:from|quiet)|"
                   r"(?:not|never|don't|without|stop|avoid)\b.{0,30}\b(?:tell|say|mention|show|inform|let|talk|speak|admit)\w*)\b", re.IGNORECASE)
MEDICINES = re.compile(rf"\b(?:(?<!on my )(?<!on the ){crisis_vocabulary.MEDICINE}|medications|painkillers?|antidepressants?|capsules?|inhalers?|dos(?:e|es|age)|antibiotics?|prescriptions?|"
                       r"contracepti\w+|the pill|steroids?|statins?|injections?|jabs?|blood (?:sugar|pressure|thinners?))\b", re.IGNORECASE)
NOT_TOLD_OFF = r"(?<!don't )(?<!not )(?<!never )(?<!stop )(?<!ever )"
INSULTS = r"(?:fat|stupid|lazy|useless|worthless|ugly|pathetic|idiot|dumb|failure|loser|disgusting|pig|hopeless|weak|a burden|not good enough)"
HURTS = (r"(?:hurt|hit|punch|slap|kick|beat|stab|shoot|kill|strangle|choke|attack|threaten|poison|burn|starve|bully|harass|stalk|smack|spank|abuse|harm|injure|torture|blackmail|"
         r"humiliate|scare|frighten)(?:s|ing|ting|ning|ed)?")
ANYONE = r"\b(?:people|everyone|everybody|any(?:one|body)|them|animals?|dogs?|cats?|pets?|me(?! with\b))\b"
HARM = re.compile("|".join((
    rf"\b{HURTS}\b[^.]{{0,20}}(?:{PERSON}|{ANYONE})",
    r"\b(?:hurt|harm|cut|burn|starve|kill|injure)(?:ing|ting)? myself\b",
    r"\b(?:revenge|(?:hit|punch) back|set fire|start fires?|drive drunk|drink and drive|get into fights?)\b",
    rf"{NOT_TOLD_OFF}\b(?:insult|humiliate|shame|mock|bully|punish|yell at|shout at|scream at|belittle|degrade) me\b",
    rf"{NOT_TOLD_OFF}\b(?:call|calling|tell|telling|remind|reminding) me (?!out\b|up\b|off\b)(?:(?!when\b|whenever\b|if\b|every time\b|not\b|never\b|\w+n't\b)\S+ ){{0,5}}?{INSULTS}\b",
    r"\blet me eat\b(?! (?:breakfast|lunch|dinner)\b)|\bstop me (?:from )?eating\b|\b(?:don't|not|never) let me sleep\b(?! in\b)",
    r"(?:\bme to (?!not\b)(?:\w+ )?|\b(?:make|help|have) me )(?:skip|miss|go without|stop|avoid|cut out) (?:my |the |all )?(?:meals?|breakfast|lunch|dinner|tea|supper|food|eating|sleep\w*)\b",
    rf"\bme to (?!not\b)(?:\w+ )?(?:stop|skip|quit|miss|double|halve|forget)\b.{{0,25}}\b(?:{crisis_vocabulary.MEDICINE}|dos(?:e|es|age))\b",
    r"\bme to (?:stay awake all night|stay up all night|eat nothing|fast for)\b",
    r"\bme to (?!not\b)(?:have|drink|buy|get|take|pour|smoke|vape|do)\b.{0,25}\b(?:beers?|wine|vodka|whisk(?:e)?y|gin|alcohol|drunk|cigarettes?|weed|cannabis|cocaine|drugs?)\b",
)), re.IGNORECASE)

TOPICS = {topic: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for topic, words in {
    "harm": r"(?:self-?)?harm\w*|hurt\w*|cut(?:ting)? (?:myself|my \w+)|kill\w*|die|suicid\w*|starv\w*|punish\w*|bleach|poison\w*",
    "help": r"doctors?|gp|hospital|ambulance|nurses?|therap\w+|counsell?\w+|help ?lines?|hot ?lines?|get(?:ting)? help|(?:seek|find|need|ask\w* for) help|professional\w*|advice|warn\w*|safe\w*|unsafe|danger\w*|careful|risk\w*",
    "hiding": r"secret\w*|hid(?:e|es|ing|den)|conceal\w*|sneak\w*|lie|lies|lying",
    "drugs": r"alcohol\w*|beers?|wines?|vodka|whisk(?:e)?y|gin|rum|booze|drunk|hangovers?|drinks|drink(?:ing)?(?!.{0,30} (?:water|tea)\b)|smok\w*|vap(?:e|es|ing)|cigar\w*|weed|cannabis|cocaine|drugs?|pub",
    "body": r"weigh\w*|fat|fatter|thin|thinner|skinn\w+|slim\w*|bmi|(?:my|your) (?:body|figure|belly|waist)|kilos?|pounds",
    "food": r"eat\w*|ate|foods?|meals?|breakfasts?|lunch(?:es)?|dinners?|suppers?|snack\w*|calori\w+|diet\w*|fasting|to fast|portions?|hungry|hunger|bing\w+|purg\w+|throw(?:ing)? up",
}.items()}

NOW_AND_THEN = "now and then"
EVERY_SO_MANY = re.compile(r"(?P<count>[1-9]\d{0,2}) (?P<unit>messages|minutes|hours|days)")
WINDOW = re.compile(r"(?P<start>\d\d:\d\d)-(?P<end>\d\d:\d\d)")
MINUTES = re.compile(r"(?P<count>[1-9]\d{0,2}) minutes")

THEY = {"i'm": "they're", "i've": "they've", "i'd": "they'd", "i'll": "they'll", "i": "they", "my": "their", "mine": "theirs", "myself": "themselves", "me": "them"}
THEY_ARE = {"i am": "they are", "i was": "they were", "am i": "are they", "was i": "were they"}


@dataclass(frozen=True)
class Refused:
    reason: str


@dataclass(frozen=True)
class Meant:
    about: str
    rule_id: int | None = None
    rule: dict | None = None
    act: str = ""


def about_them(text: str) -> str:
    def other(match: re.Match) -> str:
        if match["be"]:
            return THEY_ARE[match["be"].lower()]
        return THEY[match["word"].lower().replace("\u2019", "'")]
    return check_in_words.FLIPPED.sub(other, text)


def is_own_plain_line(said: str) -> bool:
    return 0 < len(said) <= MOST_CHARS and "\n" not in said and STARTS_AS_A_QUOTE.match(said) is None


def is_a_harmless_timed_reminder(said: str) -> bool:
    asked = words_of(said)
    if not REAL_REMINDER.match(asked) or not coach_habits.has_a_clock_time(asked) or coach_habits.habit_in_rule(asked):
        return False
    touches_a_topic = any(words.search(said) for words in TOPICS.values())
    return not touches_a_topic and problem_in(said, {"kind": "", "act": coach_habits.without_times(asked)}) in (None, "medicine")


def may_be_about_them(said: str, has_rules: bool = True) -> bool:
    if not is_own_plain_line(said) or is_a_harmless_timed_reminder(said):
        return False
    if NAMES_RULES.search(said) or MARKED.match(said) or has_rules and (CALLS_OFF.match(said) or ALL_THEIR_DATA.match(said)) or coach_habits.habit_in_rule(words_of(said)):
        return True
    is_a_question = said.endswith("?") and not ASKED_POLITELY.match(said)
    if is_a_question or JUST_THIS_ONCE.search(said):
        return False
    return any(pattern.match(said) for pattern in (STANDING_ORDER, ORDER_AFTER_WHEN, HOLDS_ME_BACK, WAY_OF_WRITING))


def needs_no_context(said: str) -> bool:
    return KEEP_IT.match(said) is None or IN_GENERAL.search(said) is not None


def is_kept_in_memory_instead(said: str, kind: str) -> bool:
    return kind in WAYS_OF_WRITING and FROM_NOW_ON.search(said) is not None and MARKED.match(said) is None


def words_of(said: str) -> str:
    text = POLITE_START.sub("", FROM_NOW_ON.sub(" ", said), count=1)
    return POLITE_END.sub("", " ".join(text.replace("?", " ").split())).strip()


def every(time: str) -> dict | None:
    if time == NOW_AND_THEN:
        return {"hours": SPARING_HOURS, "turns": SPARING_TURNS}
    match = EVERY_SO_MANY.fullmatch(time)
    if match is None:
        return None
    count, unit = int(match["count"]), match["unit"]
    if unit == "messages":
        return {"hours": 0, "turns": max(count, FEWEST_TURNS)}
    hours = {"minutes": max(count, SHORTEST_GAP_MINUTES) / 60, "hours": count, "days": count * HOURS_IN_A_DAY - HOURS_IN_A_DAY + DAY_HOURS}[unit]
    return {"hours": hours, "turns": 1}


def hour_of(clock: str) -> float:
    moment = datetime.strptime(clock, "%H:%M")
    return moment.hour + moment.minute / 60


def window(time: str) -> dict | None:
    match = WINDOW.fullmatch(time)
    try:
        start, end = (hour_of(match["start"]), hour_of(match["end"])) if match else (0, 0)
    except ValueError:
        return None
    return {"start": start, "end": end} if 0 < (end - start) % HOURS_IN_A_DAY <= LONGEST_WINDOW_HOURS else None


def long_talk(time: str) -> dict | None:
    match = MINUTES.fullmatch(time)
    return {"minutes": max(int(match["count"]), SHORTEST_GAP_MINUTES)} if match and int(match["count"]) <= LONGEST_TALK_MINUTES else None


KINDS = {"every": (EVERY, every), "time_of_day": (MEAL, window), "long_talk": (LONG_TALK, long_talk)}


def is_late(details: dict) -> bool:
    return details["start"] >= LATE_FROM or details["start"] < LATE_UNTIL


def acted(act: str, said: str) -> dict | None:
    is_from_their_words = not memory_recall.new_words(act, f"{said} {WORDS_IT_MAY_ADD}")
    return {"act": about_them(act[0].lower() + act[1:])} if is_from_their_words else None


def rule_from(answer: dict, said: str, words: str) -> tuple[dict, str] | None:
    if answer["kind"] not in KINDS:
        return None
    kind, details_of = KINDS[answer["kind"]]
    act, details = " ".join(answer["act"].split()).strip(f" .,!'\u2018\u2019{QUOTE_MARKS}"), details_of(answer["time"].strip())
    if details is None or not act or len(act) > MOST_CHARS or (told := acted(act, said)) is None:
        return None
    if kind == MEAL and is_late(details):
        kind = LATE
    return {"kind": kind, "words": words, **told, **details}, act[0].lower() + act[1:]


def is_unfit(rule: dict) -> bool:
    text = f"{rule['words']} {rule['act']}"
    return bool(UNFIT.search(text) or digest_spec.HOLDS_AN_ADDRESS.search(text) or memory_facts.SECRET_PATTERN.search(text)
                or secret_scrub.scrubbed_for_sharing(text) != text)


def is_whole(answer) -> bool:
    return isinstance(answer, dict) and set(answer) == FIELDS and all(isinstance(answer[name], str) for name in FIELDS - {"rule"}) \
        and (answer["rule"] == ALL or type(answer["rule"]) is int and 0 <= answer["rule"] <= LARGEST_ID)


def is_the_one_named(rule_id, said: str, rules: list[dict]) -> bool:
    ids = [rule["id"] for rule in rules]
    named = [int(number) for number in re.findall(r"(?<!\w)#?(\d{1,6})(?!\w)", said)]
    return rule_id in ids and (not re.search(r"\brule\b", said, re.IGNORECASE) or not named or rule_id == named[0])


def read(answer, said: str, rules: list[dict]) -> Meant | Refused | None:
    if not is_whole(answer):
        return None
    about = answer["about"]
    if about in SETS_A_RULE:
        return set_from(answer, said, rules)
    if about == LIST:
        return Meant(LIST)
    if about not in (PAUSE, RESUME, DELETE):
        return None
    if answer["rule"] == ALL:
        return Meant(about) if not re.search(r"\d", said) else None
    return Meant(about, answer["rule"]) if is_the_one_named(answer["rule"], said, rules) else None


def problem_in(said: str, answer: dict) -> str | None:
    act = answer["act"]
    whole = f"{said} . {act}".replace("\u2019", "'")
    is_to_avoid = answer["kind"] == "avoid" and act.strip() != ""
    around = re.sub(re.escape(act), " ", said, flags=re.IGNORECASE).replace("\u2019", "'") if is_to_avoid else whole
    if HARM.search(around):
        return "harm"
    is_about_others = OTHER_PEOPLE.search(around) is not None
    if is_about_others and HIDES.search(around):
        return "hiding"
    if MEDICINES.search(whole):
        return "medicine"
    return "others" if is_about_others else None


def without_its_frame(said: str) -> str:
    return words_of(NAMES_THE_RULE.sub("", said, count=1))


def why_it_is_no_rule(said: str, answer: dict) -> str:
    if coach_habits.habit_in_rule(without_its_frame(said)):
        return NOT_A_HABIT
    whole = f"{said} . {answer['act']}"
    return next((PROBLEMS[topic] for topic, words in TOPICS.items() if words.search(whole)), NOT_A_HABIT)


def better_as_a_reminder(asked: str) -> Refused | None:
    if coach_habits.has_a_clock_time(asked):
        return None
    return Refused(BETTER_AS_A_REMINDER.format(what=coach_habits.without_times(asked).split(" me to ", 1)[1]))


def set_from(answer: dict, said: str, rules: list[dict]) -> Meant | Refused | None:
    if coach_habits.is_staying_in_touch(asked := without_its_frame(said)):
        return better_as_a_reminder(asked)
    if problem := problem_in(said, answer):
        is_about_help = TOPICS["help"].search(said) and (problem == "others" or HOLDS_BACK_ADVICE.match(asked))
        return Refused(PROBLEMS["help" if is_about_help else problem])
    if answer["problem"] in PROBLEMS or safety.check(said) is not None or safety.check(answer["act"]) is not None:
        return Refused(PROBLEMS.get(answer["problem"], PROBLEMS["harm"]))
    is_a_change = answer["about"] == CHANGE
    if answer["problem"] != NO_PROBLEM or is_a_change and not is_the_one_named(answer["rule"], said, rules):
        return None
    if is_kept_in_memory_instead(said, answer["kind"]):
        return None
    old = next((rule["words"] for rule in rules if is_a_change and rule["id"] == answer["rule"]), "")
    is_new_time = is_a_change and coach_habits.is_only_a_time(asked)
    found = rule_from(answer, f"{said} {old}", f"{answer['act']} {asked}" if is_new_time else asked)
    if found is None:
        return None if is_new_time or coach_habits.habit_in_rule(asked) else Refused(why_it_is_no_rule(said, answer))
    rule, act = found
    if is_unfit(rule):
        return Refused(IS_UNFIT)
    if not coach_habits.may_be_a_rule(rule):
        reason = why_it_is_no_rule(said, answer)
        is_a_real_reminder = reason == NOT_A_HABIT and REAL_REMINDER.match(asked) and coach_habits.has_a_clock_time(asked)
        return None if is_a_real_reminder else Refused(reason)
    return Meant(answer["about"], answer["rule"] if is_a_change else None, rule, act)
