import json
import re
import time

import archive
import held_actions
import memory_questions
import policy
import skill_checks
import skill_match
import skill_shape
import skill_store
import small_talk

TOOL = "skill_offer"
LASTS_SECONDS = 24 * 3600
QUESTION = 'Shall I keep how I did this as a skill, "{name}", for next time?'
ENDS_WITH_AN_OFFER = re.compile(r'\n\nShall I keep how I did this as a skill, "[^"\n]{1,40}", for next time\?\Z')
SAVED = ('Saved as "{name}". I left out what you typed and everything I read: those parts are blanks. '
         'Every step still asks as it always does. Say "show the {name} skill" to see it.')
NOT_SAVED = "I didn't save that as a skill: {reason}."
NO_LONGER_THERE = "what it made isn't there any more, so I can't check that it works"
DECLINED = "OK, I won't offer that one again."
RUN_OUT = "That offer has run out, so nothing was saved."
NO = re.compile(r"\W*(?:no|nope|nah|not now|never|don'?t|do not|no need|leave it)(?:[\s,]+(?:thanks|thank you|please|need|save (?:it|that)|bother))*"
                r"[\s.!]*", re.IGNORECASE)


def offer_after(said: str, messages: list, answer: str, offered, outside: bool) -> str:
    if small_talk.leaves_something_open(answer) or not skill_store.offers_are_on() or skill_store.is_full():
        return ""
    made = skill_shape.built(said, messages, offered)
    if made is None or skill_match.fitting(said, skill_store.listed()):
        return ""
    skill, evidence = made
    question = QUESTION.format(name=skill["name"])
    return question if skill_store.note_offer(skill, evidence, outside, question, archive.current_chat.get()) else ""


def asked_now(reply: str) -> dict | None:
    offer = skill_store.open_offer(archive.current_chat.get(), time.time() - LASTS_SECONDS)
    return offer if offer and reply.endswith(f"\n\n{offer['question']}") else None


def answer_reply(said: str, messages: list, offered) -> str | None:
    said = (said or "").strip()
    is_yes, is_no = policy.is_plain_approval(said), bool(NO.fullmatch(said))
    reply = held_actions.without_undo_note(memory_questions.last_reply(messages)).rstrip()
    if not (is_yes or is_no) or not ENDS_WITH_AN_OFFER.search(reply):
        return None
    offer = asked_now(reply)
    if offer is None or not skill_store.close_offer(offer["signature"], "yes" if is_yes else "no"):
        return RUN_OUT
    return saved_reply(offer, offered()) if is_yes else DECLINED


def saved_reply(offer: dict, offered: dict) -> str:
    skill, evidence = json.loads(offer["skill"]), json.loads(offer["evidence"])
    if not all(skill_checks.is_still_there(*proof) for proof in evidence):
        return NOT_SAVED.format(reason=NO_LONGER_THERE)
    if not skill_shape.is_valid(skill) or (problem := skill_checks.problem(skill["steps"], offered)):
        return NOT_SAVED.format(reason=problem if skill_shape.is_valid(skill) else "its steps can't be checked")
    try:
        return SAVED.format(name=skill_store.add(skill, bool(offer["outside"]))["name"])
    except skill_store.SkillError as error:
        return NOT_SAVED.format(reason=str(error)[0].lower() + str(error)[1:].rstrip("."))
