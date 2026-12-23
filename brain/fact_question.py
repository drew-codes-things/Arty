import re
from typing import NamedTuple

import coding
import greetings
import person_memory
import public_question
import question_kinds
import quick
import research
import security_questions
import steering
import timetable_task
import unknowable
import weather

from archive import message_text
from reply_rules import DO_REQUEST, without_app_notes
from steering import GIVEN_LINK, LOOKUP_MAX_MESSAGE_CHARS, matches_lookup, rule_applies, with_plain_quotes

SETTING = "fact_check"
QUERY_CHARS = 200
EARLIER_TURNS = 3

OFF = "switched off"
NOTHING_TO_CHECK = "no checkable fact asked for"
OWN_THINGS = "about the owner's own things"
PASSED_ON = "someone else's words"
SENT_THINGS = "about something sent in the chat"
OWN_TOOL = "another tool answers it"
FACT_ASKED = "asks for a checkable fact"
FOLLOWS_A_FACT = "follows a checkable question"

CREATIVE = re.compile(
    r"\b(?:write|compose|draft|create|make up|invent|come up with|give me|tell me|sing|make)\s+(?:me\s+|us\s+)?(?:an?\s+|the\s+|some\s+|my\s+)?"
    r"(?:[\w'-]+\s+){0,4}?(?:poems?|story|stories|haiku|limerick|song|lyrics|jokes?|riddles?|essay|e-?mail|letter|speech|script|"
    r"caption|toast|slogan|names? for|ideas?|pun|sonnet|dialogue|cover letter|blog post)\b|"
    r"\b(?:pretend|imagine|role-?play|let's play|act as|once upon a time)\b", re.I)
OPINION = re.compile(
    r"\bwhat do you (?:think|reckon|make of|prefer|like)\b|\bdo you (?:think|like|prefer|reckon|believe|enjoy|love|hate|agree)\b|"
    r"\byour (?:opinion|view|take|thoughts|favou?rites?|advice)\b|\bshould (?:i|we)\b|\bwould you rather\b|\bhow do you feel\b|"
    r"\bwhich (?:do|would) you\b|\bis it (?:ok|okay|rude|weird|normal) (?:to|if|for)\b", re.I)
ALREADY_SETTLED = re.compile(r"\bwhen(?:'s| is| are| does| do)\b|\b(?:last (?:night|week|month|year|season|\w+day)|yesterday)\b", re.I)
ASKED_TO_BE_TOLD = re.compile(r"\b(?:tell|show|give|remind|let|teach) (?:me|us)\b|\bdo you know\b|\bany idea\b|\bi wonder(?:ed)?\b|"
                              r"\bi(?:'d| would) (?:like|love) to know\b|\bi (?:want|need) to know\b", re.I)
ASKED_FOR_ME = re.compile(r"\b(?:near(?:by| to)?|recommend|for) (?:me|us)\b", re.I)
OWN = re.compile(
    r"\b(?:my|mine|our|ours|me|(?-i:us)|i'?m|i am|i'?ve|i have|i was|i'?ll)\b|"
    r"\b(?:did|have|had|am|was|will) (?:i|we)\b|\bdo (?:i|we) (?:have|owe|need|own|earn|weigh|spend|pay|know|still|get)\b", re.I)
HOME_THINGS = re.compile(
    r"(?<!queen )\b(?:mum|mam|dad|nan|nana|gran|granny|grandma|grandad|grandpa)\b|\bdisk space\b|"
    r"\bthe (?:remote|wi-?fi|boiler|(?:last |latest )?back-?ups?)\b|"
    r"\bis [\w'-]+ (?:coming|visiting|home|free (?:on|at|tonight|today|tomorrow|this|for))\b|"
    r"\w's (?:last |latest )?(?:e-?mails?|messages?|texts?|voicemails?|appointments?)\b|"
    r"\b(?:the|an?|any|that|last|latest) (?:e-?mails?|messages?|voicemails?|texts?) (?:from|to|about)\b", re.I)
MEASURED_AMOUNT = re.compile(r"\bhow (?:many|much) (?:[\w-]+ ){1,2}(?:is|are|in|make)(?: there)?(?: in)? [£$€]?(?![12]\d{3}\b)\d", re.I)
NAME = re.compile(r"[A-Z][\w'-]*(?:\s+(?:(?:of|the|de|von|van|da)\s+)?[A-Z0-9][\w'-]*)*")
NOT_A_NAME = frozenset(
    "i i'm i've i'll i'd ok okay arty yes no and but so then also hey hi who what when where which how why is are was were did does do "
    "has have had can could would will tell the a an it he she they this that there in on at of for by to if as his her its their "
    "please name list about after before since during sorry sure well actually according however although while both".split())

OWN_PLACES_AND_PEOPLE = (
    r"(?:dentist|doctor|gp|vet|optician|hairdresser|plumber|electrician|builder|cleaner|landlord|neighbours?|teacher|manager|"
    r"appointment|bins?|recycling|rubbish|collection|delivery|parcel|package|post|party|wedding|meeting|rehearsal|lesson|class|quiz|"
    r"homework|dinner|tea|lunch|breakfast|shift|rota|rent|bills?|boiler|heating|thermostat|lights?|oven|fridge|washing|telly|tv|"
    r"remote|router|wi-?fi|printer|servers?|backups?|containers?|nas|cluster|dashboard|cameras?|doorbell|alarm|garage|garden|shed|"
    r"kitchen|lounge|bedroom|bathroom|attic|loft|car|van|dog|cat|kids?|children|family|guests?|visitors?|gym|hall|shop|office)")
HOUSEHOLD = re.compile(rf"\b(?:the|this|that|next|last)(?: [\w-]+){{0,3}} {OWN_PLACES_AND_PEOPLE}\b(?!\s+(?:licen[cs]e|who\b))|"
                       rf"\bbin (?:day|collection)\b|\b(?:appointment|party|birthday|backup)\b|\bwhich bins?\b", re.I)


class Decision(NamedTuple):
    needed: bool
    reason: str
    query: str = ""
    researches: bool = False
    mixed: bool = False
    unclear: bool = False
    about: str = ""


def is_on(config: dict) -> bool:
    return config.get(SETTING, True) is not False


def names_in(text: str) -> list[str]:
    found = []
    for match in NAME.finditer(text):
        words = match.group(0).split()
        while words and words[0].lower().removesuffix("'s") in NOT_A_NAME:
            words.pop(0)
        if words and words[0][0].isupper():
            found.append(" ".join(words))
    return list(dict.fromkeys(found))


def has_a_name(clause: str) -> bool:
    return bool(names_in(clause))


def is_about_own_things(clause: str) -> bool:
    asked = ASKED_FOR_ME.sub(" ", ASKED_TO_BE_TOLD.sub(" ", clause))
    return bool(OWN.search(asked) or HOME_THINGS.search(asked))


def is_a_job_for_the_calculator(said: str) -> bool:
    if question_kinds.is_word_puzzle(said) or question_kinds.is_date_work(said) or question_kinds.WRITTEN_SUM.search(said) \
            or MEASURED_AMOUNT.search(said):
        return True
    return question_kinds.needs_exact_work(said) and not has_a_name(said)


def another_tool_answers(config: dict, said: str) -> bool:
    return any(rule_applies(rule, said) for rule in config.get("lookups", [])
               if rule.get("tool") in steering.LOOKUP_TOOLS - {security_questions.TOOL} and rule.get("when") != "needs_exact_work"
               and not (rule.get("tool") == "weather" and weather.not_a_home_forecast(said, config.get("weather"))))


def reason_to_skip(config: dict, said: str) -> str:
    if not said or greetings.is_bare_greeting(said):
        return NOTHING_TO_CHECK
    if DO_REQUEST.search(said) or CREATIVE.search(said) or question_kinds.WRITING_JOB.search(said) or OPINION.search(said):
        return NOTHING_TO_CHECK
    if coding.is_request(said) or steering.asks_for_code(said) or is_a_job_for_the_calculator(said):
        return NOTHING_TO_CHECK
    if unknowable.might_be_unknowable(said) and not ALREADY_SETTLED.search(said):
        return NOTHING_TO_CHECK
    return ""


def came_with_something(message: dict) -> bool:
    content = message.get("content")
    has_a_file = isinstance(content, list) and any(isinstance(part, dict) and part.get("type") != "text" for part in content)
    return has_a_file or bool(GIVEN_LINK.search(message_text(message)))


def is_about_what_was_sent(said: str, messages: list[dict]) -> bool:
    sent = [message for message in messages if message.get("role") == "user"]
    if GIVEN_LINK.search(said) or (sent and came_with_something(sent[-1])) or timetable_task.chat_tables(said, messages):
        return True
    return not has_a_name(with_plain_quotes(said)) and any(came_with_something(message) for message in sent[-EARLIER_TURNS:])


def spoken_before(messages: list[dict], words_of) -> list[tuple[str, str]]:
    spoken = [(str(message.get("role")), message_text(message)) for message in messages
              if message.get("role") in ("user", "assistant") and message_text(message).strip()]
    if spoken and spoken[-1][0] == "user":
        spoken = spoken[:-1]
    return [(role, words_of(text) if role == "user" else text) for role, text in spoken]


def is_someone_only_the_reply_named(earlier: Decision, reply: str) -> bool:
    typed = earlier.query.casefold()
    return any(name.casefold().removesuffix("'s") not in typed for name in names_in(with_plain_quotes(reply)))


def follow_up(config: dict, said: str, before: list[tuple[str, str]], turns: int) -> Decision | None:
    asked_at = next((index for index in range(len(before) - 1, -1, -1) if before[index][0] == "user"), None)
    if asked_at is None or turns <= 0:
        return None
    asks_again, another = public_question.asks_again(said), public_question.another_subject(said)
    asked = public_question.pointing_back(said)
    if not (asks_again or another or asked):
        return None
    earlier = decided(config, before[asked_at][1], before[:asked_at], turns - 1)
    if not earlier.needed:
        return Decision(False, earlier.reason) if earlier.reason == OWN_THINGS else None
    if asks_again:
        return earlier._replace(reason=FOLLOWS_A_FACT, researches=False)
    if another:
        swapped = public_question.asked_in(earlier.query.replace(earlier.about, another)) if earlier.about else None
        return Decision(True, FOLLOWS_A_FACT, swapped.words, about=swapped.about) if swapped else None
    if not asked:
        return None
    reply = before[asked_at + 1][1] if asked_at + 1 < len(before) else ""
    if earlier.unclear or not earlier.about or is_someone_only_the_reply_named(earlier, reply):
        return Decision(True, FOLLOWS_A_FACT, asked, unclear=True)
    return Decision(True, FOLLOWS_A_FACT, f"{earlier.about} {asked}", about=earlier.about)


def public_part(config: dict, clause: str) -> public_question.Asked | None:
    if is_about_own_things(clause) or HOUSEHOLD.search(clause) or another_tool_answers(config, clause):
        return None
    return public_question.asked_in(clause)


def decided(config: dict, said: str, before: list[tuple[str, str]], turns: int) -> Decision:
    if len(said) > LOOKUP_MAX_MESSAGE_CHARS:
        return Decision(False, NOTHING_TO_CHECK)
    if public_question.is_from_someone_else(said):
        return Decision(False, PASSED_ON)
    said = with_plain_quotes(said).strip()
    if skipped := reason_to_skip(config, said):
        return Decision(False, skipped)
    clauses = public_question.clauses_in(said)
    if len(clauses) == 1 and another_tool_answers(config, said):
        return Decision(False, OWN_TOOL)
    asked = [found for clause in clauses if (found := public_part(config, clause))]
    if asked and public_question.is_interrupted(clauses):
        return Decision(False, NOTHING_TO_CHECK)
    if not asked:
        followed = follow_up(config, clauses[0], before, turns) if len(clauses) == 1 else None
        is_own = any(is_about_own_things(clause) or another_tool_answers(config, clause) for clause in clauses)
        return followed or Decision(False, OWN_THINGS if is_own else NOTHING_TO_CHECK)
    is_mixed = len(asked) < len(clauses)
    is_quick = not is_mixed and is_for_quick_research(config, said)
    query = " ".join(found.words for found in asked)[:QUERY_CHARS]
    return Decision(True, FACT_ASKED, query, is_quick, is_mixed, about=asked[-1].about)


def is_for_quick_research(config: dict, said: str) -> bool:
    return research.is_quick_question(said) and not matches_lookup(config, said)


def decide(config: dict, said: str, messages: list[dict] = (), words_of=str) -> Decision:
    if not is_on(config):
        return Decision(False, OFF, researches=is_for_quick_research(config, said))
    if person_memory.passes_on_words(config):
        return Decision(False, PASSED_ON, researches=is_for_quick_research(config, said))
    if quick.unclear_request(said):
        return Decision(False, NOTHING_TO_CHECK)
    if is_about_what_was_sent(said, list(messages)):
        return Decision(False, SENT_THINGS, researches=is_for_quick_research(config, said))
    decision = decided(config, said, spoken_before(list(messages), lambda text: without_app_notes(words_of(text))), EARLIER_TURNS)
    if decision.needed or decision.reason == OWN_THINGS or CREATIVE.search(said):
        return decision
    return decision._replace(researches=is_for_quick_research(config, said))
