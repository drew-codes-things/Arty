import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

import bad_time
import chat_switch
import check_in_words
import coach
import coach_rules
import coach_stops
import coach_store
import coach_words
import connections
import follow_ups
import greetings
import memory_questions
import memory_recall
import online_typed
import person_memory
import style
import turn_limits
import unread_time
from coach_rules import CHANGE, DELETE, EVERY, LATE, LIST, LONG_TALK, MEAL, PAUSE, RESUME, Meant, Refused

log = logging.getLogger("brain.coach")

TOOL = "coach_rules"
READ_SECONDS, READ_TOKENS = 10, 160
PRIVATE_REFUSAL = "This is a private chat, where I keep nothing, so set or change a rule in a normal chat."
NOT_CHANGED = "I couldn't open your rules just now, so nothing was changed. Try again in a minute."
NO_RULES = f"You haven't given me any rules yet. You could say {coach_rules.EXAMPLES}."
FULL = f"You have {coach_store.MOST_RULES} rules, which is the most I keep. Delete one first."
HAVE_IT = "That's already rule #{id}{state}."
SHALL_I = "Shall I keep to that from now on?"
READ_BACK = "{told}. " + SHALL_I
SET = "Done, that's rule #{id}. Say \"change rule {id} to ...\", \"pause rule {id}\" or \"delete rule {id}\" any time."
CHANGED = "Done, I've changed rule #{id}."
NOT_SET = "OK, I've left your rules as they were."
LOST_IT = "I no longer have that rule in mind, so nothing was set. Say it once more and I'll ask you again."
NO_SUCH_RULE = "There is no rule #{id}. {listing}"
LISTED = "Your rules:\n{lines}\nTo change them, say for example \"change rule {id} to ...\", \"pause rule {id}\" or \"delete rule {id}\". What you asked for with \"from now on\" is in my memory instead."
HELD_SERIOUS = "I'm holding my reminders back for now, because something serious came up."
HELD_UNREAD = "I'm holding my reminders back for now, because I can't read back everything you wrote in the last three days, so I can't tell whether this is a good time."
HELD_TOO_MUCH = "I'm holding my reminders back for now, because you wrote more in the last three days than I can read through to tell whether this is a good time."
HELD_UNSURE = "I'm holding my reminders back until {until}, because I wasn't sure it was a good time."
PAUSED, RESUMED, DELETED = "Rule #{id} (\"{words}\") is paused until you say \"resume rule {id}\".", "Rule #{id} (\"{words}\") is on.", "Deleted rule #{id} (\"{words}\")."
DELETE_ALL_ASKED, DELETE_ONE_ASKED = "Delete all your coaching rules? This can't be undone.", "Delete rule #{id}? This can't be undone."
WHICH_ONE_IT_IS = "That is your rule (\"{words}\"). "
NOT_DELETED = "I no longer have that question in mind, so nothing was deleted. Say it once more and I'll ask you again."
WHICH = "More than one rule fits, so I haven't changed anything.\n{listing}"
WORDS_STAY_HOME = "its words stay at home"
PAUSED_TO_BE_SAFE = "{told} Say that too if you meant another coach."
SET_ASIDE = "I've set these older rules aside, because I now only keep simple everyday habits. They do nothing, and I keep them until you say, for example, \"delete rule {id}\":\n{lines}"
PAUSED_ALL, RESUMED_ALL = "The coach is paused, with all your rules, until you say \"resume my rules\".", "All your rules are on."
DELETED_ALL = ("I've deleted all your rules ({count}). That is all I can delete from here: what I remember about you, your chats and your files each have their own page "
               "in the app where you can delete them.")

HOW = {
    EVERY: "I'll do that {often}, only while we're chatting and never when something serious is going on.",
    MEAL: "I'll bring it up once a day, if we're chatting between {start} and {end}.",
    LATE: "I'll bring it up once a night, if we're chatting after {start}.",
    LONG_TALK: "I'll bring it up after {minutes} minutes of chatting without a break.",
}
TOLD = {
    EVERY: "I'd {act} {often}, only while we're chatting",
    MEAL: "I'd {act} once a day, if we're chatting between {start} and {end}",
    LATE: "I'd {act} once a night, if we're chatting after {start}",
    LONG_TALK: "I'd {act} after {minutes} minutes of chatting without a break",
}
KEEPS = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|keep(?:\s+(?:it|the\s+rule))?|please\s+do|do)(?:[\s,]+(?:please|thanks|thank\s+you|keep\s+it|do))*\W*$", re.IGNORECASE)
DROPS = re.compile(r"^\W*(?:no|nope|nah|(?:delete|drop|remove|scrap)(?:\s+(?:it|the\s+rule))?|forget\s+it|don['\u2019]?t)(?:[\s,]+(?:please|thanks|thank\s+you|delete\s+it|drop\s+it))*\W*$", re.IGNORECASE)
YES_DELETE = re.compile(r"^\W*(?:(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please|do|go\s+ahead|(?:delete|remove)\s+(?:it|them)(?:\s+all)?)\b[\s,.!]*)+$", re.IGNORECASE)
MOST_ANSWER_CHARS = 60
ASKED_TO_KEEP = re.compile(re.escape(coach_words.ASK_TO_KEEP).replace(re.escape("{id}"), r"(?P<id>\d{1,6})").replace(re.escape("{words}"), r"[^\n]{1,200}") + r"\s*\Z")
LONGEST_QUESTION_CHARS = 500

ALL_DATA = r"(?:all\s+(?:of\s+)?(?:my|the)\s+data|all\s+data\s+about\s+me|everything\s+(?:about|on)\s+me|my\s+data)"


def command(words: str) -> re.Pattern:
    return re.compile(rf"{chat_switch.OPENING}(?:{words}){chat_switch.CLOSING}", re.IGNORECASE)


DELETE_DATA = command(rf"(?:delete|erase|wipe|remove)\s+{ALL_DATA}")
NO_LONGER = re.compile(rf"{chat_switch.OPENING}(?:stop|quit|don['\u2019]?t|do\s+not|no\s+need\s+to|you\s+can\s+stop)\s+(?P<what>(?:keep\s+)?(?:ask|remind|tell|nag|nudg|check|call|push|point|encourag|say|giv)\w*\b.+?)"
                       rf"(?:\s+(?:any\s?more|all\s+the\s+time|every\s+time|so\s+often|now\s+and\s+then))?{chat_switch.CLOSING}", re.IGNORECASE)
HOW_I_AM = re.compile(r"\bhow\s+(?:i(?:['\u2019]m|\s+am|\s+feel)|my\s+day)\b|\bcheck(?:ing)?\s+(?:up\s+|in\s+)?on\s+me\b", re.IGNORECASE)


@dataclass(frozen=True)
class Proposal:
    rule: dict
    replaces: int | None
    asked: str
    at: float


@dataclass(frozen=True)
class Deletion:
    rule_id: int | None
    asked: str
    at: float


@dataclass
class Waiting:
    lock: threading.Lock = field(default_factory=threading.Lock)
    proposal: Proposal | Deletion | None = None

    def keep(self, proposal: Proposal | Deletion) -> None:
        with self.lock:
            self.proposal = proposal

    def take(self, reply_before: str) -> Proposal | Deletion | None:
        with self.lock:
            proposal, is_asked = self.proposal, self.proposal is not None and reply_before.rstrip().endswith(self.proposal.asked)
            if is_asked:
                self.proposal = None
        return proposal if is_asked and time.time() - proposal.at <= coach.ANSWER_LASTS else None


waiting, deleting = Waiting(), Waiting()


def clock(hour: float) -> str:
    return f"{int(hour):02}:{round(hour % 1 * 60):02}"


def often(rule: dict) -> str:
    if not rule["hours"]:
        return f"about every {rule['turns']} messages, at most once in {coach_rules.SHORTEST_GAP_MINUTES} minutes"
    if rule["hours"] < 1:
        return f"at most every {round(rule['hours'] * 60)} minutes"
    days = (rule["hours"] - coach_rules.DAY_HOURS) / coach_rules.HOURS_IN_A_DAY + 1
    if days >= 1 and days == int(days):
        return "about once a day" if days == 1 else f"about every {int(days)} days"
    return "at most every hour" if rule["hours"] == 1 else f"at most every {rule['hours']:g} hours"


def details_of(rule: dict) -> dict:
    kind = rule["kind"]
    return {"often": often(rule)} if kind == EVERY else {"start": clock(rule["start"]), "end": clock(rule["end"])} if kind in (MEAL, LATE) else \
        {"minutes": f"{rule['minutes']:g}"}


def how(rule: dict) -> str:
    return HOW[rule["kind"]].format(**details_of(rule))


def read_back(rule: dict, act: str) -> str:
    return READ_BACK.format(told=TOLD[rule["kind"]].format(act=check_in_words.flipped(act), **details_of(rule)))


def line_for(rule: dict) -> str:
    return f"- #{rule['id']} \"{rule['words']}\"{'' if rule['on'] else ' (paused)'}"


def read_lately(now: datetime) -> list[str] | None:
    try:
        return bad_time.read_lately(connections.load_config(), now, unread_time.of_this_turn.get())
    except (OSError, ValueError) as error:
        log.warning("couldn't see whether the coaching hints are held back: %s", type(error).__name__)
        return None


def held_because(now: datetime | None = None) -> str | None:
    now = now or datetime.now()
    state = coach_store.loaded()
    if not any(rule["on"] for rule in state["rules"]):
        return None
    if now.timestamp() < state["quiet_until"] or follow_ups.is_a_quiet_time():
        return HELD_SERIOUS
    lately = read_lately(now)
    if lately is None:
        return HELD_UNREAD
    if not bad_time.fits(lately, bad_time.CHARS_READ_BEFORE_A_HINT):
        return HELD_TOO_MUCH
    return HELD_UNSURE.format(until=f"{datetime.fromtimestamp(state['not_before']):%H:%M}") if now.timestamp() < state["not_before"] else None


def listing() -> str:
    aside = coach_store.set_aside()
    told_aside = SET_ASIDE.format(id=aside[0]["id"], lines="\n".join(f"- #{rule['id']} \"{rule['words']}\"" for rule in aside)) if aside else ""
    return f"{active_listing()}\n{told_aside}".strip()


def active_listing() -> str:
    if not (rules := coach_store.rules()):
        return NO_RULES
    told = LISTED.format(lines="\n".join(map(line_for, rules)), id=rules[0]["id"])
    held = held_because()
    return f"{told}\n{held}" if held else told


def same_rule(rules: list[dict], rule: dict) -> dict | None:
    return next((old for old in rules if (old["kind"], old["act"].casefold()) == (rule["kind"], rule["act"].casefold())), None)


def why_not(rule: dict) -> str | None:
    rules = coach_store.rules()
    if old := same_rule(rules, rule):
        return HAVE_IT.format(id=old["id"], state="" if old["on"] else f", but it is paused. Say \"resume rule {old['id']}\" to switch it on")
    return FULL if len(rules) >= coach_store.MOST_RULES else None


def ask_first(meant: Meant) -> str:
    if meant.about != CHANGE and (reason := why_not(meant.rule)):
        return reason
    asked = read_back(meant.rule, meant.act)
    waiting.keep(Proposal(meant.rule, meant.rule_id, asked, time.time()))
    return asked


def set_up(proposal: Proposal) -> str:
    if proposal.replaces is not None:
        made = coach_store.replace(proposal.replaces, proposal.rule)
        return CHANGED.format(id=made["id"]) if made else NO_SUCH_RULE.format(id=proposal.replaces, listing=listing())
    if reason := why_not(proposal.rule):
        return reason
    return SET.format(id=coach_store.add(proposal.rule)["id"])


def on_one(rule_id: int, step, told: str) -> str:
    rule = step(rule_id)
    return told.format(**rule) if rule else NO_SUCH_RULE.format(id=rule_id, listing=listing())


def switch_all(is_on: bool) -> str:
    rules = coach_store.rules()
    for rule in rules:
        coach_store.switch(rule["id"], is_on)
    return (RESUMED_ALL if is_on else PAUSED_ALL) if rules else NO_RULES


def delete_all() -> str:
    return DELETED_ALL.format(count=count) if (count := coach.forget_all()) else NO_RULES


def ask_to_delete(rule_id: int | None = None) -> str:
    rule = None if rule_id is None else next((rule for rule in coach_store.rules() + coach_store.set_aside() if rule["id"] == rule_id), None)
    if rule_id is not None and rule is None:
        return NO_SUCH_RULE.format(id=rule_id, listing=listing())
    asked = DELETE_ONE_ASKED.format(id=rule_id) if rule else DELETE_ALL_ASKED
    deleting.keep(Deletion(rule_id, asked, time.time()))
    return (WHICH_ONE_IT_IS.format(words=rule["words"]) if rule else "") + asked


def is_asked_to_delete(messages: list) -> bool:
    is_the_next_message = len(messages) > 1 and messages[-2].get("role") == "assistant"
    ending = re.sub(r"#\d{1,6}", "#{id}", memory_questions.last_reply(messages).rstrip()[-LONGEST_QUESTION_CHARS:])
    return is_the_next_message and ending.endswith((DELETE_ALL_ASKED, DELETE_ONE_ASKED))


def answered_deletion(said: str, messages: list) -> str | None:
    is_yes, is_no = bool(YES_DELETE.match(said)), bool(DROPS.match(said) or KEEPS.match(said))
    if len(said) > MOST_ANSWER_CHARS or not (is_yes or is_no) or not is_asked_to_delete(messages):
        return None
    deletion = deleting.take(memory_questions.last_reply(messages))
    if not is_yes:
        return NOT_SET
    if deletion is None:
        return NOT_DELETED
    return delete_all() if deletion.rule_id is None else on_one(deletion.rule_id, coach_store.delete, DELETED)


def is_an_answer(said: str) -> bool:
    return len(said) <= MOST_ANSWER_CHARS and bool(KEEPS.match(said) or DROPS.match(said))


def asked_to_keep_in(reply: str) -> re.Match | None:
    return ASKED_TO_KEEP.search(reply[-LONGEST_QUESTION_CHARS:])


def answers_its_question(said: str, messages: list) -> bool:
    reply_before = memory_questions.last_reply(messages)
    return is_an_answer(said.strip()) and (asked_to_keep_in(reply_before) is not None or reply_before.rstrip().endswith(SHALL_I))


def answered_question(said: str, reply_before: str) -> str | None:
    is_yes, is_no = bool(KEEPS.match(said)), bool(DROPS.match(said))
    if not is_an_answer(said):
        return None
    if asked := asked_to_keep_in(reply_before):
        rule_id = int(asked["id"])
        return on_one(rule_id, lambda number: coach_store.switch(number, True), RESUMED) if is_yes else on_one(rule_id, coach_store.delete, DELETED)
    if not reply_before.rstrip().endswith(SHALL_I):
        return None
    proposal = waiting.take(reply_before)
    if is_no:
        return NOT_SET
    if turn_limits.is_private():
        return PRIVATE_REFUSAL
    return set_up(proposal) if proposal else LOST_IT


def done(meant: Meant) -> str:
    if meant.about == LIST:
        return listing()
    if turn_limits.is_private() and meant.about not in (PAUSE, DELETE):
        return PRIVATE_REFUSAL
    if meant.rule is not None:
        return ask_first(meant)
    if meant.rule_id is None:
        return ask_to_delete() if meant.about == DELETE else switch_all(meant.about == RESUME)
    if meant.about == DELETE:
        return ask_to_delete(meant.rule_id)
    is_on = meant.about == RESUME
    return on_one(meant.rule_id, lambda number: coach_store.switch(number, is_on), RESUMED if is_on else PAUSED)


def is_about_something_else(said: str, messages: list) -> bool:
    if coach_rules.needs_no_context(said):
        return False
    earlier = person_memory.user_texts(messages[:-1])[-1:]
    return greetings.answers_a_question(messages) or any(style.is_writing_request(text) or coach.WANTS_MORE.search(text) for text in earlier)


def known_rules() -> list[dict]:
    try:
        return coach_store.rules()
    except OSError as error:
        log.warning("couldn't open the coaching rules: %s", type(error).__name__)
        return []


def known_aside() -> list[dict]:
    try:
        return coach_store.set_aside()
    except OSError:
        return []


def what_is_meant(said: str, rules: list[dict], prefix: dict) -> Meant | Refused | None:
    marker = bad_time.new_marker()
    shown = json.dumps([{"id": rule["id"], "rule": rule["words"]} for rule in rules], ensure_ascii=False)
    prompt = coach_words.READ_PROMPT % (shown, marker, marker, json.dumps(said, ensure_ascii=False), marker)
    with bad_time.within(READ_SECONDS):
        answer = bad_time.home_model_answer(prompt, prefix, READ_SECONDS, READ_TOKENS)
    return coach_rules.read(answer, said, rules)


def words_for(said: str, messages: list, chat_prefix) -> str | None:
    rules = known_rules()
    if not coach_rules.may_be_about_them(said, bool(rules)) or is_about_something_else(said, messages) or not (prefix := chat_prefix()):
        return None
    meant = what_is_meant(said, rules, prefix)
    if meant is None:
        return None
    if isinstance(meant, Refused):
        return meant.reason
    try:
        return done(meant)
    except OSError as error:
        log.warning("couldn't change the coaching rules: %s", type(error).__name__)
        return NOT_CHANGED


def without_a_polite_question_mark(said: str) -> str:
    return said.rstrip(" ?") if coach_rules.ASKED_POLITELY.match(said) else said


def pause_the_named(said: str) -> str | None:
    plain = without_a_polite_question_mark(said)
    match = NO_LONGER.match(plain) if coach_rules.is_own_plain_line(said) and not coach_rules.JUST_THIS_ONCE.search(said) else None
    if match is None:
        return None
    wanted, is_how = coach.stems_of(match["what"]), HOW_I_AM.search(match["what"])
    named = [rule for rule in known_rules() if rule["on"] and (wanted and wanted <= memory_recall.stems(f"{rule['words']} {rule['act']}") or is_how and coach.HOW_THEY_ARE.search(rule["act"]))]
    if len(named) > 1:
        return WHICH.format(listing=listing())
    return on_one(named[0]["id"], pause, PAUSED) if named else None


def pause(rule_id: int) -> dict | None:
    return coach_store.switch(rule_id, False)


def ids_of(stop: coach_stops.Stop, rules: list[dict]) -> list[int]:
    if stop.number is not None:
        return [stop.number]
    if stop.place is not None:
        return [rules[stop.place]["id"]] if stop.place < len(rules) else []
    wanted = coach.stems_of(stop.words)
    return [rule["id"] for rule in rules if wanted <= memory_recall.stems(f"{rule['words']} {rule['act']}")]


def stop_the_rules(said: str) -> str | None:
    stop = coach_stops.wanted_in(said)
    if stop is None:
        return None
    is_to_delete = stop.does == coach_stops.DELETE
    if stop.is_all and is_to_delete and not coach_store.can_be_read():
        return ask_to_delete()
    rules = coach_store.rules()
    if not rules and not (is_to_delete and coach_store.set_aside()):
        is_asked = is_to_delete or coach_stops.is_only_a_stop(said)
        return NO_RULES if is_asked and stop.is_surely_ours and stop.words is None else None
    if stop.is_all:
        if is_to_delete:
            return ask_to_delete()
        told = switch_all(False)
        return PAUSED_TO_BE_SAFE.format(told=told) if stop.is_a_guess else told
    if stop.is_unclear:
        return WHICH.format(listing=listing())
    ids = ids_of(stop, rules)
    if len(ids) == 1:
        return ask_to_delete(ids[0]) if is_to_delete else on_one(ids[0], pause, PAUSED)
    return WHICH.format(listing=listing()) if ids else None


def delete_their_data(said: str) -> str | None:
    is_asked = coach_rules.is_own_plain_line(said) and DELETE_DATA.match(without_a_polite_question_mark(said))
    return ask_to_delete() if is_asked and (known_rules() or known_aside()) else None


def pause_after_a_hint(said: str, messages: list) -> str | None:
    try:
        paused = coach.paused_by(said, messages)
    except coach_store.UnreadableRules:
        return None
    return PAUSED.format(**paused) if paused else None


def is_from_the_owner(messages: list) -> bool:
    return bool(messages) and bool(online_typed.words_of(messages[-1])) and not turn_limits.test_mark()


def says_more_than_a_stop(said: str) -> bool:
    if (stop := coach_stops.wanted_in(said)) is not None:
        if stop.does == coach_stops.DELETE:
            return not coach_stops.is_only_a_delete(said)
        return not coach_stops.is_only_a_stop(said)
    if not coach_rules.is_own_plain_line(said):
        return False
    after_a_hint, named = coach.STOPS_THE_HINT.match(said), NO_LONGER.match(without_a_polite_question_mark(said))
    told = (after_a_hint["what"] or after_a_hint["that"] if after_a_hint else None, named["what"] if named else None)
    return any(coach_stops.SAYS_MORE.search(what) for what in told if what)


def stop_reply(said: str, messages: list) -> str | None:
    return None if says_more_than_a_stop(said.strip()) else stopped(said, messages)


def stop_beside_the_answer(said: str, messages: list) -> str | None:
    if not says_more_than_a_stop(said.strip()):
        return None
    stop = coach_stops.wanted_in(said.strip())
    return None if stop is not None and stop.does == coach_stops.DELETE else stopped(said, messages)


def stopped(said: str, messages: list) -> str | None:
    if not is_from_the_owner(messages):
        return None
    said = said.strip()
    try:
        for reply_of in (lambda: answered_deletion(said, messages), lambda: stop_the_rules(said), lambda: delete_their_data(said), lambda: pause_after_a_hint(said, messages),
                         lambda: pause_the_named(said)):
            if (reply := reply_of()) is not None:
                return reply
        return None
    except OSError as error:
        log.warning("couldn't pause or delete the coaching rules: %s", type(error).__name__)
        return NOT_CHANGED


def stop_reply_away_from_home(said: str, messages: list, reply_of=stop_reply) -> str | None:
    rules = known_rules() + known_aside()
    reply = reply_of(said, messages)
    for rule in rules if reply is not None else ():
        reply = reply.replace(f"\"{rule['words']}\"", WORDS_STAY_HOME)
    return reply


def reply_to(said: str, messages: list, chat_prefix=lambda: None) -> str | None:
    if not is_from_the_owner(messages):
        return None
    said = said.strip()
    try:
        reply = answered_question(said, memory_questions.last_reply(messages))
    except OSError as error:
        log.warning("couldn't change the coaching rules: %s", type(error).__name__)
        return NOT_CHANGED
    if reply is None:
        reply = stop_reply(said, messages)
    return reply if reply is not None else words_for(said, messages, chat_prefix)


def is_request(said: str) -> bool:
    plain = said.strip()
    is_a_command = coach_stops.wanted_in(plain) is not None
    return is_a_command or coach_rules.may_be_about_them(plain)


def public(rule: dict) -> dict:
    return {"id": rule["id"], "rule": rule["words"], "kind": rule["kind"], "how": how(rule), "on": rule["on"], "created": rule["created"]}


NOT_FOUND = (404, {"error": {"message": "there is no such rule"}})
UNREADABLE = (503, {"error": {"message": "the rules can't be read or changed right now"}})


def answer(method: str, rest: list[str]) -> tuple[int, object] | None:
    try:
        return route_answer(method, rest)
    except OSError as error:
        log.warning("couldn't open the coaching rules: %s", type(error).__name__)
        return UNREADABLE


def route_answer(method: str, rest: list[str]) -> tuple[int, object] | None:
    if not rest:
        if method == "GET":
            return 200, {"rules": [public(rule) for rule in coach_store.rules()], "most": coach_store.MOST_RULES,
                         "set_aside": [{"id": rule["id"], "rule": rule["words"]} for rule in coach_store.set_aside()], "held": held_because()}
        return (200, {"ok": True, "deleted": coach.forget_all()}) if method == "DELETE" else None
    if not rest[0].isdecimal() or len(rest) > 2:
        return None
    rule_id = int(rest[0])
    if method == "DELETE" and len(rest) == 1:
        return (200, {"ok": True}) if coach_store.delete(rule_id) else NOT_FOUND
    if method == "POST" and rest[1:] in (["pause"], ["resume"]):
        rule = coach_store.switch(rule_id, rest[1] == "resume")
        return (200, public(rule)) if rule else NOT_FOUND
    return None
