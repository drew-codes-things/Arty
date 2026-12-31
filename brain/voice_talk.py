import re

import archive
import connections
import crisis
import hard_times
import ordinary_talk
import plain_talk
import quick_first
import voice_claims

from api_support import ApiError, valid_messages

HEARD_MARK = "(heard in a live voice talk: only talk, nothing was done)"
MOST_CHARACTERS = 8000
SENTENCE_END = re.compile(r"[.!?;:,\n]+")
MARKS = re.compile(r"[^\w\s'\u2019&-]+")
NAME = "arty|artie|arti|ardy"
ALARM = re.compile(
    rf"^(?:(?:please|somebody|someone|anybody|i need|we need|get|hey|{NAME}) )*help(?: (?:me|us|please|now|quickly|help|hey|{NAME}))*$|"
    r"\b(?:fire|flames?|smoke|gas|carbon monoxide|explosions?|exploded|burning|burglars?|intruders?|thie(?:f|ves)|robbed|guns?|knife|stabbed|shot|"
    r"attack(?:ed|ing)?|drown(?:ed|ing)?|flood(?:ed|ing)?|water everywhere|collapsed|crash(?:ed)?|earthquake|electrocuted|electric shock|"
    r"(?:breaking|broke|broken) in(?:to)?|can(?:'t|not) get (?:up|out)|can not get (?:up|out))\b", re.I)
PIECES_READ = 8
PIECES_JOINED = 4


def shows_danger(text: str) -> bool:
    return quick_first.needs_care([text]) or hard_times.sounds_like_danger(text) or crisis.is_heavy(text) or ordinary_talk.tells_of_distress(text)


def without_marks(text: str) -> str:
    return " ".join(MARKS.sub(" ", text).split())


def sounds_like_an_alarm(text: str) -> bool:
    return any(ALARM.search(without_marks(piece.replace("\u2019", "'"))) for piece in SENTENCE_END.split(text))


def owner_is_in_danger(text: str) -> bool:
    return shows_danger(text) or sounds_like_an_alarm(text)


def owners_pieces(heard: str, earlier: list[dict]) -> list[str]:
    said = [archive.message_text(message) for message in earlier if message.get("role") == "user"]
    return [piece for piece in map(without_marks, (*said[-PIECES_READ:], heard)) if piece]


def shows_danger_in_pieces(pieces: list[str]) -> bool:
    return any(owner_is_in_danger(" ".join(pieces[first:last])) for last in range(1, len(pieces) + 1) for first in range(max(0, last - PIECES_JOINED), last))


def tells_of_danger(message: dict) -> bool:
    if message.get("role") == "user":
        return owner_is_in_danger(archive.message_text(message))
    return crisis.is_a_heavy_message(message)


def looked_at(heard: str, said: str, earlier: list[dict] = ()) -> dict:
    is_in_danger = owner_is_in_danger(heard) or any(map(tells_of_danger, earlier)) or shows_danger_in_pieces(owners_pieces(heard, earlier))
    return {"hand_over": is_in_danger or not plain_talk.is_plain(heard), "quietly": is_in_danger, "claimed": voice_claims.claims_a_deed(said),
            "unfit": shows_danger(said)}


def words_in(body, name: str) -> str:
    words = body.get(name) if isinstance(body, dict) else None
    if not isinstance(words, str) or len(words) > MOST_CHARACTERS:
        raise ApiError(400, f"{name} must be text of at most {MOST_CHARACTERS} characters")
    return words.strip()


def earlier_in(body: dict) -> list[dict]:
    earlier = body.get("earlier", [])
    return earlier if earlier == [] else valid_messages(earlier)


def keep(chat_id: str, heard: str, said: str) -> None:
    with archive.in_chat(archive.chat_key(chat_id)):
        archive.archive_turn(connections.load_config(), heard, f"{HEARD_MARK} {said}".strip(), [], is_heard=True)


def answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    if method != "POST" or rest not in (["look"], ["keep"]):
        return None
    heard, said = words_in(body, "heard"), words_in(body, "said")
    if rest == ["look"]:
        return 200, looked_at(heard, said, earlier_in(body))
    chat_id = body.get("chat_id")
    if not isinstance(chat_id, str) or not 0 < len(chat_id) <= archive.CHAT_ID_CHARS:
        raise ApiError(400, f"chat_id must be text of 1 to {archive.CHAT_ID_CHARS} characters")
    if not (heard or said):
        raise ApiError(400, "there is nothing to keep")
    keep(chat_id, heard, said)
    return 200, {"ok": True}
