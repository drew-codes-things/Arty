import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime

import archive
import chat_switch
import coach_store
import content_rules
import crisis
import follow_ups
import memory_control
import memory_recall
import online_typed
import person_memory
import turn_limits
from archive import message_text
from coach_words import ASK_TO_KEEP, REMINDER_NOTE
from coach_rules import EVERY, HOURS_IN_A_DAY, LATE, LONG_TALK, MEAL, SHORTEST_GAP_MINUTES
from reply_rules import VOICE_MODE

log = logging.getLogger("brain.coach")

MINUTE, HOUR = 60, 3600
REMINDER_GAP = SHORTEST_GAP_MINUTES * MINUTE
TURNS_BEFORE_ANOTHER_TRY = 3
ANSWER_LASTS = HOUR
TALK_BREAK = 15 * MINUTE
QUIET_AFTER_SERIOUS = 2 * HOUR
CHECK_AGAIN_AFTER = 20 * MINUTE
SKIPS_BEFORE_ASKING = 2

NOT_NOW = re.compile(r"\b(?:not now|leave me alone|no (?:small talk|questions?|chit-?chat)|just (?:answer|do it|tell me|the answer)|don['\u2019]?t ask(?: me)?|stop asking|quick question|"
                     r"in a (?:hurry|rush)|no time|be quiet|shut up|busy|urgent(?:ly)?|asap|quickly)\b", re.IGNORECASE)
WANTS_MORE = re.compile(r"\b(?:in (?:more |full |great )?detail|detailed|explain|step by step|steps|in depth|at length|longer|long|more about|tell me more|everything|full|complete|list|all (?:the|of)|"
                        r"story|essay|recipe|compare|table|code|script|plan|write|draft|translate|summar\w+)\b", re.IGNORECASE)
TAKES_IT_UP = re.compile(r"^\W*(?:yes|yeah|yep|yup|no|nope|nah|not (?:yet|bad|really|great|too|so)|done|did|already|soon|later|will do|ok(?:ay)?|sure|thanks?|thank you|cheers|good|fine|great|well|"
                         r"alright|all right|tired|i(?:['\u2019](?:m|ve|ll|d))?|just|fair|true|right|you(?:['\u2019]re| are) right|haha|lol|oh|good (?:point|idea))\b", re.IGNORECASE)
HOW_THEY_ARE = re.compile(r"\bhow\b.*\b(?:am|i'm|doing|feel\w*|day)\b|\bcheck (?:on|up on) them\b|\bhow they\b", re.IGNORECASE)
ASKS_HOW_THEY_ARE = re.compile(r"\bhow\b[^.!?\n]{0,40}\b(?:you|your|things|life|day)\b[^.!?\n]{0,40}\?|\b(?:you|everything) (?:ok|okay|alright|all right)\b[^.!?\n]{0,20}\?", re.IGNORECASE)
SOFT_WORDS = frozenset({"them", "they", "their", "tell", "ask", "remind", "whether", "have", "had", "yet", "done", "planned", "something", "give", "say", "nudge", "make", "sure"})
MOST_STOP_CHARS = 100
MARK_CHARS = 16
STOPS_THE_HINT = re.compile(
    rf"^\W*(?:(?:ok(?:ay)?|no|oh|just|hey|yes|yeah)[\s,.!]+){{0,3}}{chat_switch.OPENING.removeprefix('^')}"
    r"(?:(?:stop|quit)(?:[\s,.!]+(?:stop|it|that|this|asking|reminding|nagging|\w+\s+me(?P<what>\s.*)?))?|not\s+(?:right\s+)?now|(?:that['\u2019]?s\s+)?enough|no\s+more|"
    r"leave\s+(?:it|me\s+alone)|drop\s+it|be\s+quiet|shut\s+up|pause(?:\s+(?:it|that|this))?|(?:don['\u2019]?t|do\s+not)\s+\w+\s+me(?P<that>\s.*)?),?(?:\s+for\s+(?:now|today))?(?:[\s,]+arty)?"
    rf"{chat_switch.CLOSING}", re.IGNORECASE)


@dataclass
class Turn:
    messages: list
    said: str = ""
    client_system: str = ""
    due: dict | None = None
    rule: dict | None = None
    is_open: bool = False
    is_fine: bool | None = None


NOBODY = Turn([])


def may_coach(config: dict, client_system: str) -> bool:
    is_kept_apart = turn_limits.learns_nothing() or turn_limits.test_mark()
    others_may_hear = person_memory.is_shared(config) or person_memory.passes_on_words(config) or VOICE_MODE in (client_system or "")
    return not is_kept_apart and not others_may_hear and not content_rules.is_remote(config.get("model", ""))


def is_heavy(messages: list) -> bool:
    return follow_ups.is_a_quiet_time() or crisis.keep_it_gentle(messages)


def last_reply(messages: list) -> str:
    return next((message_text(message) for message in reversed(messages[:-1]) if message.get("role") == "assistant"), "")


def stems_of(act: str) -> set[str]:
    return memory_recall.stems(act) - memory_recall.stems(" ".join(SOFT_WORDS))


def brings_up(rule: dict, text: str) -> bool:
    if HOW_THEY_ARE.search(rule["act"]):
        return bool(ASKS_HOW_THEY_ARE.search(text))
    wanted = stems_of(rule["act"])
    return bool(wanted & memory_recall.stems(text)) if wanted else bool(text.strip())


def takes_up(rule: dict, said: str) -> bool:
    return bool(TAKES_IT_UP.match(said) or stems_of(rule["act"]) & memory_recall.stems(said))


def note_a_skip(rule: dict) -> None:
    rule["skipped"] += 1
    if rule["skipped"] >= SKIPS_BEFORE_ASKING:
        rule.update(on=False, asks=True)


def mark_of(messages: list) -> str:
    said = next((online_typed.without_context_blocks(message_text(message)) for message in reversed(messages) if message.get("role") == "user"), "")
    return hashlib.sha256(json.dumps([archive.current_chat.get(), " ".join(said.split())]).encode()).hexdigest()[:MARK_CHARS]


def is_answered_by(hinted: dict, messages: list) -> bool:
    return bool(person_memory.user_texts(messages[:-1])) and hinted["mark"] == mark_of(messages[:-1])


def just_hinted(state: dict, messages: list, now: float) -> dict | None:
    hinted = next((hinted for hinted in reversed(state["pending"]) if is_answered_by(hinted, messages)), None)
    rule = coach_store.found(state, hinted["rule"]) if hinted and now - hinted["at"] <= ANSWER_LASTS else None
    return rule if rule and rule["on"] else None


def paused_by(said: str, messages: list, now: float | None = None) -> dict | None:
    match = STOPS_THE_HINT.match(said) if len(said) <= MOST_STOP_CHARS else None
    if match is None:
        return None
    named = stems_of(match["what"] or match["that"] or "")
    with coach_store.changing() as state:
        rule = just_hinted(state, messages, now or time.time())
        if rule is None or named and not named & (stems_of(rule["act"]) | memory_recall.stems(last_reply(messages))):
            return None
        coach_store.turn_to(state, rule, False)
        return dict(rule)


def settle_pending(state: dict, turn: Turn, now: float) -> None:
    rule = just_hinted(state, turn.messages, now)
    state["pending"] = [hinted for hinted in state["pending"] if not is_answered_by(hinted, turn.messages)]
    if rule is None or is_heavy(turn.messages) or not brings_up(rule, last_reply(turn.messages)):
        return
    if takes_up(rule, turn.said):
        rule["skipped"] = 0
    else:
        note_a_skip(rule)


def note_the_talk(state: dict, now: float) -> None:
    if now - state["seen"] > TALK_BREAK or now < state["seen"]:
        state["began"] = now
    state["seen"] = now
    state["turns"] += 1


def hours_into(now: datetime) -> float:
    return now.hour + now.minute / 60


def is_within(rule: dict, now: datetime) -> bool:
    start, end, hour = rule["start"], rule["end"], hours_into(now)
    return start <= hour < end if start <= end else hour >= start or hour < end


def window_seconds(rule: dict) -> float:
    return (rule["end"] - rule["start"]) % HOURS_IN_A_DAY * HOUR


def is_due(rule: dict, state: dict, now: float) -> bool:
    kind, since, turns = rule["kind"], now - rule["last"], state["turns"] - rule["last_turn"]
    if rule["last_turn"] and turns < TURNS_BEFORE_ANOTHER_TRY or now - state["last_reminder"] < REMINDER_GAP:
        return False
    if kind == EVERY:
        return now - max(rule["last"], rule["created"]) >= rule["hours"] * HOUR and turns >= rule["turns"]
    if kind in (MEAL, LATE):
        return is_within(rule, datetime.fromtimestamp(now)) and since >= window_seconds(rule)
    if kind == LONG_TALK:
        return now - max(state["began"], rule["last"]) >= rule["minutes"] * MINUTE
    return False


ORDER = (LATE, MEAL, LONG_TALK, EVERY)


def next_rule(state: dict, turn: Turn, now: float, wants_a_piece: bool) -> dict | None:
    if now < state["not_before"] or wants_a_piece or NOT_NOW.search(turn.said):
        return None
    fitting = [rule for rule in state["rules"] if rule["on"] and is_due(rule, state, now)]
    return min(fitting, key=lambda rule: (ORDER.index(rule["kind"]), rule["last"]), default=None)


def give(state: dict, rule: dict, messages: list, now: float) -> None:
    rule.update(last=now, last_turn=state["turns"])
    state["last_reminder"] = now
    still_answerable = [hinted for hinted in state["pending"] if now - hinted["at"] <= ANSWER_LASTS]
    state["pending"] = [*still_answerable, {"rule": rule["id"], "at": now, "mark": mark_of(messages)}]


def note_for(rule: dict) -> str:
    return REMINDER_NOTE.format(act=rule["act"])


def heard(config: dict, said: str, messages: list, client_system: str = "", wants_a_piece: bool = False, now: float | None = None) -> Turn:
    now = now or time.time()
    turn = Turn(messages, said, client_system)
    try:
        if not may_coach(config, client_system) or not coach_store.rules():
            return turn
        with coach_store.changing() as state:
            note_the_talk(state, now)
            settle_pending(state, turn, now)
            if now < state["quiet_until"]:
                return turn
            turn.is_open = not config.get(memory_control.CHAT_ONLY_NOTES)
            if turn.is_open and (rule := next_rule(state, turn, now, wants_a_piece)):
                turn.due = dict(rule)
    except OSError as error:
        log.warning("couldn't use the coaching rules: %s", type(error).__name__)
        return Turn(messages, said, client_system)
    return turn


def is_a_fine_time(turn: Turn, rules_out_a_bad_time) -> bool:
    if turn.is_fine is None:
        turn.is_fine = rules_out_a_bad_time()
    return turn.is_fine


def was_given_meanwhile(state: dict, rule: dict, due: dict, now: float) -> bool:
    return rule["last"] != due["last"] or now - state["last_reminder"] < REMINDER_GAP


def hint(turn: Turn, rules_out_a_bad_time, now: float | None = None) -> str:
    if turn.due is None:
        return ""
    now = now or time.time()
    try:
        is_fine = is_a_fine_time(turn, rules_out_a_bad_time)
        with coach_store.changing() as state:
            rule = coach_store.found(state, turn.due["id"])
            if not is_fine:
                state["not_before"] = now + CHECK_AGAIN_AFTER
            if not is_fine or now < state["quiet_until"] or rule is None or not rule["on"] or was_given_meanwhile(state, rule, turn.due, now):
                return ""
            give(state, rule, turn.messages, now)
    except OSError as error:
        log.warning("couldn't give a coaching hint: %s", type(error).__name__)
        return ""
    turn.rule = turn.due
    log.info("a coaching hint goes with this turn (%s)", rule["kind"])
    return note_for(rule)


def is_json(answer: str) -> bool:
    try:
        json.loads(answer)
        return True
    except (ValueError, RecursionError):
        return answer.lstrip().startswith(crisis.JSON_STARTS)


def is_json_data(answer: str) -> bool:
    try:
        return isinstance(json.loads(answer), (dict, list))
    except (ValueError, RecursionError):
        return False


def may_ask_after(answer: str) -> bool:
    return bool(answer.strip()) and not answer.rstrip().endswith("?") and not is_json(answer)


def question_to_ask(turn: Turn, answer: str, rules_out_a_bad_time, now: float) -> str:
    rule = next((rule for rule in coach_store.rules() if rule["asks"]), None)
    if rule is None or not may_ask_after(answer):
        return ""
    with coach_store.changing() as state:
        if now < state["not_before"]:
            return ""
    is_fine = is_a_fine_time(turn, rules_out_a_bad_time)
    with coach_store.changing() as state:
        rule = coach_store.found(state, rule["id"])
        if not is_fine:
            state["not_before"] = now + CHECK_AGAIN_AFTER
        if not is_fine or rule is None or not rule["asks"]:
            return ""
        rule["asks"] = False
    return ASK_TO_KEEP.format(id=rule["id"], words=rule["words"])


def answered(turn: Turn, answer: str, rules_out_a_bad_time=lambda: False, now: float | None = None) -> str:
    if not turn.is_open:
        return ""
    try:
        return question_to_ask(turn, answer, rules_out_a_bad_time, now or time.time())
    except OSError as error:
        log.warning("couldn't look back at the coaching rules: %s", type(error).__name__)
        return ""


def keep_quiet(config: dict, client_system: str = "", now: float | None = None) -> None:
    try:
        if may_coach(config, client_system) and coach_store.rules():
            with coach_store.changing() as state:
                state.update(quiet_until=(now or time.time()) + QUIET_AFTER_SERIOUS, pending=[])
    except OSError as error:
        log.warning("couldn't put the coaching rules on hold: %s", type(error).__name__)


def forget_all() -> int:
    return coach_store.delete_all()
