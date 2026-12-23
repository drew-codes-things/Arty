import logging
import re
import urllib.error

import memory_doubts
import memory_evidence
import memory_facts
import memory_versions
import recall_left_out
from archive import message_text
from connections import USER_NAME
from memory_versions import folded

log = logging.getLogger("brain")

TOOL = "memory_question"
QUESTION = ('One quick check so I remember it right about {entity}: I have "{old}", but {heard} "{new}". '
            "Which is right: {old_value} or {new_value}?")
KEPT_NEW = 'Thanks, I\'ve changed it to "{new}".'
KEPT_OLD = 'Thanks, I\'ll keep "{old}".'
KEPT_BOTH = 'Thanks, I\'ll keep both: "{old}" and "{new}".'
KEPT_AS_IT_WAS = ('OK, I\'ve left it as "{old}" and dropped "{new}". If that\'s wrong too, change or remove it on the '
                  "memory page.")
POSTPONED = "OK, I'll ask about it another time. Until then I'm keeping what I had."
MEMORY_DOWN = "My memory store isn't answering just now, so I haven't changed anything. Ask me again in a minute."
OLD = "old"
NEW = "new"
BOTH = "both"
NEITHER = "neither"
BOTH_ANSWER = re.compile(r"^\W*(?:(?:they(?:'re| are)|it's|its) )?both(?: of them)?(?: (?:are )?(?:right|true|correct))?\W*$",
                         re.IGNORECASE)
NEITHER_ANSWER = re.compile(r"^\W*(?:neither(?: of them)?(?: (?:is )?(?:right|true|correct))?|none of them|both (?:are )?wrong)\W*$",
                            re.IGNORECASE)
OLD_WORDS = frozenset({"old", "older", "original", "earlier", "previous", "former", "first", "1st", "1"})
NEW_WORDS = frozenset({"new", "newer", "latest", "updated", "latter", "second", "2nd", "2", "last"})
POSTPONE_ANSWER = re.compile(r"^\W*(?:(?:ask|tell)(?: me)? )?(?:later|another time|not now|not right now|some other time)"
                             r"(?: please)?\W*$", re.IGNORECASE)
POSITIVE_ANSWER = re.compile(r"^\W*(?:(?:yes|yeah|yep|ok|okay)\W+)?(?:(?:it's|its|it is|that's|that is)\s+)?"
                             r"(?P<pick>[\w' .-]+?)(?:\s+(?:is|are)\s+(?:right|correct|true))?(?:\s+now)?(?:\s+please)?\W*$",
                             re.IGNORECASE)
SETTLED_REPLY = re.compile("|".join(re.escape(reply.split("{")[0]) for reply in (KEPT_NEW, KEPT_OLD, KEPT_BOTH, KEPT_AS_IT_WAS)))
MOST_ANSWER_CHARS = 400
QUESTION_MARKS = frozenset("?\uff1f\ufe56\u061f\u037e\u055e\u2e2e\u203d\u2047\u2048\u2049")
WORD = re.compile(r"[\w']+")
ORDINAL = re.compile(r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)")
PLACE_WORD = "one"
PICK_FILLER = frozenset({"the", "one"})


def question_for(doubt: dict) -> str:
    heard = memory_evidence.HEARD_WORDS.get(doubt["evidence"]["source"], "I heard")
    return QUESTION.format(entity=doubt["entity"], old=doubt["old"], heard=heard, new=doubt["new"],
                           old_value=doubt["old_value"], new_value=doubt["new_value"])


def ends_with_a_question(answer: str) -> bool:
    return answer.rstrip().endswith("?")


def with_question(answer: str, may_ask: bool, now: float | None = None) -> str:
    if not may_ask or not isinstance(answer, str) or not answer.strip() or ends_with_a_question(answer):
        return answer
    taken = memory_doubts.take_next_to_ask(question_for, now)
    if taken is None:
        return answer
    doubt, question = taken
    log.info("asked the owner which of two disagreeing facts about %s is right", doubt["entity"])
    return f"{answer.rstrip()}\n\n{question}"


def last_reply(messages: list) -> str:
    users = [position for position, message in enumerate(messages) if message.get("role") == "user"]
    if not users:
        return ""
    return next((message_text(message) for message in reversed(messages[:users[-1]]) if message.get("role") == "assistant"), "")


def pick_words(text: str) -> list[str]:
    return [word for word in WORD.findall(text.casefold()) if word not in PICK_FILLER]


def side_by_value(words: list[str], doubt: dict) -> str | None:
    return next((side for side, value in ((OLD, doubt["old_value"]), (NEW, doubt["new_value"])) if words == pick_words(value)), None)


def side_by_place(words: list[str]) -> str | None:
    if len(words) != 1:
        return None
    return OLD if words[0] in OLD_WORDS else NEW if words[0] in NEW_WORDS else None


def names_a_place(pick: str) -> bool:
    return WORD.findall(pick.casefold())[-1] == PLACE_WORD


def has_only_ordinals(doubt: dict) -> bool:
    return all(ORDINAL.fullmatch(" ".join(pick_words(doubt[value]))) for value in ("old_value", "new_value"))


def positive_pick(answer: str, doubt: dict) -> str | None:
    found = POSITIVE_ANSWER.match(answer)
    if found is None:
        return None
    pick = found.group("pick")
    words = pick_words(pick)
    if not words:
        return None
    by_value, by_place = side_by_value(words, doubt), side_by_place(words)
    if by_value is None or by_place is None or by_value == by_place or words[0].isdigit():
        return by_value or by_place
    return by_place if names_a_place(pick) and has_only_ordinals(doubt) else None


def asks_something(answer: str) -> bool:
    return not QUESTION_MARKS.isdisjoint(answer)


def picked(said: str, doubt: dict) -> str | None:
    answer = (said or "").strip()
    if len(answer) > MOST_ANSWER_CHARS or asks_something(answer):
        return None
    if BOTH_ANSWER.match(answer):
        return BOTH
    if NEITHER_ANSWER.match(answer):
        return NEITHER
    return positive_pick(answer, doubt)


def is_a_settled_reply(reply: str) -> bool:
    return SETTLED_REPLY.match(reply) is not None


def stored_entity(call, name: str) -> dict | None:
    wanted = folded(name).casefold()
    entities = (call("read_graph", {}) or {}).get("entities") or []
    return next((entity for entity in entities if isinstance(entity, dict)
                 and folded(str(entity.get("name") or "")).casefold() == wanted), None)


def added(call, doubt: dict) -> str:
    entity = stored_entity(call, doubt["entity"])
    if entity is None:
        kind = "person" if doubt["entity"].casefold() == USER_NAME.casefold() else "topic"
        call("create_entities", {"entities": [{"name": doubt["entity"], "entityType": kind, "observations": [doubt["new"]]}]})
        return doubt["entity"]
    if not any(folded(fact).casefold() == folded(doubt["new"]).casefold() for fact in entity.get("observations") or []):
        call("add_observations", {"observations": [{"entityName": entity["name"], "contents": [doubt["new"]]}]})
    return str(entity["name"])


def replaced(call, doubt: dict, mark: str) -> None:
    name = added(call, doubt)
    call("delete_observations", {"deletions": [{"entityName": name, "observations": [doubt["old"]]}]})
    memory_facts.drop_forgotten([(name, doubt["old"])], corrected=True)
    memory_facts.note_learned(name, doubt["new"], said_mark=mark)
    memory_evidence.note([(name, doubt["new"])], memory_evidence.OWNER_CONFIRMED, ref=mark)


def kept_both(call, doubt: dict, mark: str) -> None:
    name = added(call, doubt)
    memory_facts.note_learned(name, doubt["new"], said_mark=mark)
    memory_evidence.note([(name, doubt["old"]), (name, doubt["new"])], memory_evidence.OWNER_CONFIRMED, ref=mark)


def settle(call, doubt: dict, choice: str, said: str) -> str:
    mark = recall_left_out.message_mark(said)
    with memory_facts.edits_lock:
        if choice == NEW:
            replaced(call, doubt, mark)
        elif choice == BOTH:
            kept_both(call, doubt, mark)
        elif choice == OLD:
            memory_evidence.note([(doubt["entity"], doubt["old"])], memory_evidence.OWNER_CONFIRMED, ref=mark)
        memory_doubts.settled(doubt["id"])
        if choice in (NEW, BOTH):
            memory_facts.keep_version(memory_versions.CHAT_SOURCE, call)
    log.info("the owner settled a memory question about %s: %s", doubt["entity"], choice)
    replies = {NEW: KEPT_NEW, OLD: KEPT_OLD, BOTH: KEPT_BOTH, NEITHER: KEPT_AS_IT_WAS}
    return replies[choice].format(old=doubt["old"], new=doubt["new"])


def not_delivered(reply: str, heard: str | None) -> bool:
    doubt = memory_doubts.asked_in(reply) if reply else None
    if doubt is None or doubt["question"] in (heard or ""):
        return False
    undone = memory_doubts.not_asked(doubt["id"])
    if undone:
        log.info("a memory question about %s was cut off before it was heard, so it will be asked again", doubt["entity"])
    return undone


def answer_reply(said: str, messages: list, call=None, now: float | None = None) -> str | None:
    asked = last_reply(messages)
    doubt = memory_doubts.asked_in(asked) if asked else None
    if doubt is None:
        return None
    if POSTPONE_ANSWER.match(said or ""):
        return POSTPONED
    choice = picked(said, doubt)
    if choice is None:
        return None
    try:
        return settle(call or memory_facts.memory_hub, doubt, choice, said)
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("couldn't settle a memory question: the memory store failed: %s", error)
        return MEMORY_DOWN

