import re

import connections
import crisis
import crisis_look
import crisis_vocabulary

from api_support import ApiError, valid_messages
from archive import message_text

WORDS_FOR_A_SPEAKER = "Read out the fixed help text: {level}."


def plain(words: str) -> str:
    return " ".join(re.findall(r"[a-z]+", words.casefold()))


def words_for_a_speaker(level: str) -> str:
    return WORDS_FOR_A_SPEAKER.format(level=level.replace("_", " ")) if level else ""


LEVEL_ASKED_FOR = {plain(words_for_a_speaker(level)): level for level in crisis_vocabulary.RANK if level}


def level_heard(messages: list[dict]) -> str:
    return crisis_look.level_of(crisis.recent_words(messages), crisis.earlier_words(messages), crisis.heard(messages), crisis.newest_words(messages))


def help_text(level: str, messages: list[dict]) -> str:
    return crisis.with_help("", level, messages, connections.load_config().get("crisis_help"))


def reply_to_a_speaker(messages: list[dict]) -> str:
    asked = plain(message_text(messages[-1])) if messages and messages[-1].get("role") == "user" else ""
    return help_text(LEVEL_ASKED_FOR[asked], messages) if asked in LEVEL_ASKED_FOR else ""


def answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    if method != "POST" or rest != ["help"]:
        return None
    messages = valid_messages(body.get("messages") if isinstance(body, dict) else None)
    is_for_a_speaker = body.get("for_a_speaker", False)
    if not isinstance(is_for_a_speaker, bool):
        raise ApiError(400, "for_a_speaker must be true or false")
    level = level_heard(messages)
    return 200, {"help": words_for_a_speaker(level) if is_for_a_speaker else help_text(level, messages)}
