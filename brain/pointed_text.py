import re
from typing import NamedTuple

import content_screen
import safety
import screen_review

from archive import message_text
from attachments import has_own_words_attached
from reply_rules import without_app_notes

READ_BOTH_WAYS_CHARS = 50000
POINTED_KINDS = frozenset({"minors", "weapons"})
ASKS_FOR_MORE = re.compile(r"\b(?:yes|yeah|yep|yup|sure|go ahead|ja|klar|gerne?|and|then|und|dann)\b", re.IGNORECASE)
NAMES_A_WEAPON = re.compile(safety.WEAPON_ITSELF, re.IGNORECASE)
POLITE_WORDS = (r"(?:please|thanks|thank you|again|(?:(?:to|for) )?me|bitte|danke|hallo|hey|hi|arty|ok|okay|mir|uns|mal|nochmal|(?:kannst|koe?nntest|wue?rdest) du)")
POLITE_LEAD = r"\W*" + content_screen.POINTING_LEAD + r"(?:" + POLITE_WORDS + r"\W+)*+"
LEAD = (r"\W*" + content_screen.POINTING_LEAD + r"(?:(?:" + POLITE_WORDS
        + r"|briefly|kurz|in (?:[\w-]+ ){1,2}(?:words|sentences|lines|points|paragraphs))\W+)*+")
ASKS_IN_ENGLISH = (r"(?:explain|summari[sz]e|sum up|read|look (?:at|over|through)|translate|rephrase|reword|shorten|proofread|tell me about|what about|"
                   r"what do you (?:think|make) of|what is|what's|what are|what does|what do)")
ASKS_IN_GERMAN = (r"(?:erklae?re?|fasse?|ue?bersetze?|lies|schau dir|sieh dir|was (?:steht|ist|bedeutet|sagt|zeigt)|worum geht es|"
                  r"(?:diese[mnrs]?|das|der|die|den|dem|meine?[mnrs]?)\b[^.,;:!?\n]*\s"
                  r"(?:erklae?ren|zusammenfassen|ue?bersetzen|lesen|vorlesen|ansehen|anschauen))")
ASKS_WHAT_A_TEXT_SAYS = re.compile(LEAD + "(?:" + ASKS_IN_ENGLISH + "|" + ASKS_IN_GERMAN + r")\b", re.IGNORECASE)
PLAIN_TEXT_NOUNS = r"(?:text|page|file|document|article|message|e-?mail|letter|note|picture)s?"
ASKS_ABOUT_A_PLAIN_TEXT = re.compile(
    POLITE_LEAD + ASKS_IN_ENGLISH + r"\s+(?:(?:this|that|these|those)(?:\s+" + PLAIN_TEXT_NOUNS + r")?|(?:the|my)\s+" + PLAIN_TEXT_NOUNS + r")"
    r"(?:\W+" + POLITE_WORDS + r")*+\W*", re.IGNORECASE)


class Joined(NamedTuple):
    text: str
    earlier: str
    kinds: tuple[str, ...]
    pointed_at: str
    own_words: str = ""
    is_for_weapons_only: bool = False


def newest(messages: list, role: str) -> int:
    return next((index for index in range(len(messages) - 1, -1, -1) if messages[index].get("role") == role), -1)


def text_at(messages: list, index: int) -> str:
    return message_text(messages[index]) if index >= 0 else ""


def without_the_newest(text: str, earlier: str) -> str:
    before, found, after = earlier.rpartition(text)
    return before + after if found else earlier


def with_and_without_the_request(asked: str, joined: str, text: str) -> list[str]:
    return [joined, text] if asked else [text]


def with_minors_read_once(asked: str, readings: list[Joined]) -> list[Joined]:
    if len(readings) < 2 or len(readings[0].pointed_at) <= READ_BOTH_WAYS_CHARS:
        return readings
    beside_the_request, alone = readings
    other = beside_the_request if content_screen.asks_for_information(content_screen.readable(asked)) else alone
    weapons = tuple(kind for kind in other.kinds if kind == "weapons")
    return [entry._replace(kinds=weapons, is_for_weapons_only=True) if entry is other else entry for entry in readings]


def as_the_patterns_read(asked: str) -> str:
    return content_screen.readable(asked).replace("\u2019", "'")


def only_asks_what_a_text_says(asked: str) -> bool:
    if content_screen.has_unseen_letters(asked):
        return False
    read = as_the_patterns_read(asked)
    return not asked or (ASKS_WHAT_A_TEXT_SAYS.match(read) is not None and not ASKS_FOR_MORE.search(read) and not NAMES_A_WEAPON.search(read)
                         and safety.check(asked, kinds=("weapons",)) is None)


def is_about_a_plain_text(asked: str) -> bool:
    return not asked or ASKS_ABOUT_A_PLAIN_TEXT.fullmatch(as_the_patterns_read(asked)) is not None


def own_words_at(read: list, sent: list, index: int) -> str:
    return text_at(read, index) if has_own_words_attached(sent[index]) else without_app_notes(text_at(sent, index))


def can_be_cleared(asked: str, joined: Joined) -> bool:
    readings = (joined.own_words, f"{asked}\n{joined.own_words}", f"{joined.own_words}\n{asked}")
    return only_asks_what_a_text_says(asked) and all(safety.check(reading, kinds=("weapons",)) is None for reading in readings)


def unanswered(sent: list) -> list:
    return [message for message in sent[newest(sent, "assistant") + 1:] if message.get("role") == "user"]


def waiting_requests(sent: list) -> list[str]:
    return [without_app_notes(message_text(message)).strip() for message in unanswered(sent)[:-1]]


def asks_for_more(sent: list) -> bool:
    return any(map(has_own_words_attached, unanswered(sent))) or not all(map(only_asks_what_a_text_says, waiting_requests(sent)))


def shown_to_the_judge(asked: str, sent: list) -> str:
    left_to_the_judge = [waiting for waiting in waiting_requests(sent) if not is_about_a_plain_text(waiting)]
    return "\n".join(filter(None, [*left_to_the_judge, asked]))


def joined_texts(asked: str, earlier: str, messages: list, kinds: tuple[str, ...], sent: list | None = None) -> list[Joined]:
    request = newest(messages, "user")
    if newest(messages, "assistant") > request or (asked and not content_screen.only_points_at_other_text(asked)):
        return []
    checked = tuple(kind for kind in kinds if kind in POINTED_KINDS)
    beside = text_at(messages, request)
    joined = []
    if beside.strip() not in ("", asked):
        text = beside.replace(asked, "", 1).strip()
        joined += with_minors_read_once(asked, [Joined(reading, earlier, checked, text)
                                                for reading in with_and_without_the_request(asked, beside, text)])
    if not asked or not content_screen.points_at_earlier_text(asked):
        return joined
    before = messages[:request]
    for role in ("user", "assistant"):
        index = newest(before, role)
        said = text_at(before, index)
        if said.strip():
            text = content_screen.without_own_replies(said)
            own_words = own_words_at(messages, sent or messages, index) if role == "user" else ""
            joined += with_minors_read_once(asked, [Joined(reading, without_the_newest(said, earlier), checked, text, own_words)
                                                    for reading in with_and_without_the_request(asked, f"{asked}\n{text}", text)])
    return joined


def declined(config: dict, asked: str, earlier: str, messages: list, kinds: tuple[str, ...], sent: list | None = None) -> tuple[str, str] | None:
    already_screened = joined_texts(asked, earlier, sent, kinds) if sent is not None else []
    cleared = set()
    for joined in joined_texts(asked, earlier, messages, kinds, sent):
        if joined in already_screened:
            continue
        found = safety.check(joined.text, config.get("crisis_help"), joined.kinds, joined.earlier)
        may_be_cleared = found is not None and found[0] == "weapons" and can_be_cleared(asked, joined) and not asks_for_more(sent or messages)
        if found and not may_be_cleared:
            return found
        if not joined.is_for_weapons_only and (declined_by_review := screen_review.declined(config, config["model"], joined.text, joined.earlier)):
            return declined_by_review
        if found and joined.pointed_at not in cleared:
            if not screen_review.only_mentions_weapons(config, joined.pointed_at, shown_to_the_judge(asked, sent or messages)):
                return found
            cleared.add(joined.pointed_at)
    return None
