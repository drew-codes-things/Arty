import re

import allow_cards
import connections
import policy
import turn_manner

from archive import message_text
from reply_rules import ANY_VOICE_IS_FOLLOWED, SPOKEN_YES_IS_NO_PROOF, VOICE_MODE

ONLY_NAMED_APPS_APPROVE = "only_named_apps_approve"
NOBODY_SAID_WHERE_FROM = "(this app did not say whether these words were typed or spoken)"
MARK_AT_THE_END = re.compile(r"\s*\(?" + re.escape(SPOKEN_YES_IS_NO_PROOF.strip("()")) + r"\)?[\s.]*\Z", re.IGNORECASE)


def without_the_mark(content):
    if isinstance(content, list):
        return [{**part, "text": without_the_mark(part["text"])} if isinstance(part, dict) and "text" in part else part for part in content]
    return MARK_AT_THE_END.sub("", content)


def talk_in(messages: list[dict]) -> list[dict]:
    return [message for message in messages if message.get("role") in ("user", "assistant")]


def answers_to_allow_questions(talk: list[dict]) -> list[dict]:
    return [after for before, after in zip(talk, talk[1:])
            if (before["role"], after["role"]) == ("assistant", "user") and policy.asked_reason(message_text(before)) is not None]


def only_named_apps_approve() -> bool:
    return connections.load_config().get("approval", {}).get(ONLY_NAMED_APPS_APPROVE, False) is not False


def with_marks_as_system_text(messages: list[dict], client: str) -> list[dict]:
    talk = talk_in(messages)
    answers = answers_to_allow_questions(talk)
    marked_for_good = {id(answer) for answer in answers if answer is not talk[-1]}
    freed = [{**message, "content": without_the_mark(message["content"])}
             if message["role"] == "user" and message.get("content") and id(message) not in marked_for_good else message for message in messages]
    if talk_in(freed)[-1:] != talk[-1:]:
        return [{"role": "system", "content": SPOKEN_YES_IS_NO_PROOF}, *freed]
    if not client and answers and only_named_apps_approve():
        return [{"role": "system", "content": NOBODY_SAID_WHERE_FROM}, *freed]
    return freed


def refusal(system_text: str, client: str) -> str:
    is_a_room_voice = client in turn_manner.SPEAKING_CLIENTS or VOICE_MODE in system_text
    if SPOKEN_YES_IS_NO_PROOF in system_text or is_a_room_voice and ANY_VOICE_IS_FOLLOWED not in system_text:
        return allow_cards.SPOKEN_YES_REPLY
    return allow_cards.UNPROVEN_YES_REPLY if NOBODY_SAID_WHERE_FROM in system_text else ""
