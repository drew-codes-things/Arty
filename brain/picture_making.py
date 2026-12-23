import logging
import threading
import time
from collections.abc import Callable

import archive
import auto_choice
import connections
import engine_guard
import group_ages
import person_memory
import picture_judge
import picture_screen
import picture_service
import picture_store
import picture_words
import screen_review
import turn_limits
import turn_records
from picture_store import DONE, DRAWING, FAILED, IN_HAND, REFUSED, STOPPED, WAITING

log = logging.getLogger("brain.picture_making")

TOOL = "picture"
REPORT_KEY = auto_choice.PICTURE_KEY
FEATURE = "pictures"
ON_SETTING = "pictures"
TIER_SETTING, SMALL_TIER = "model_tier", "small"
MOST_IN_HAND = 3
MOST_WAIT_SECONDS = 15 * 60
IDLE_SECONDS = 30.0
RETRY_SECONDS = 2.0
TRY_LATER_SECONDS = 10.0
DRAWN_BY = "drawn by Arty"

SWITCHED_OFF = "Pictures are switched off on this Arty."
TOO_SMALL = "Pictures are off because this Arty runs a small model that can't check them well enough."
CANT_LOOK = "Pictures are off because Arty's model can't look at them to check them."
READY = "Pictures are ready: animals, places, things and scenes without people. Say \"draw me a boat on a lake\" to try it."

STARTING = "I'm drawing that now. It'll show up here in a minute or two."
CHANGING = "I'm drawing it again with that change. It'll show up here in a minute or two."
IN_LINE = "I'll draw that right after the picture I'm working on. It'll show up here."
CANT_SHOW = "I can draw, but this app can't show my pictures yet. Ask me in the Arty app on your phone or computer."
NOT_THIS_ONE = ("I can't draw that one. I don't draw people, not even from behind or as a cartoon, but animals, places, things, patterns and "
                "scenes without people work well.")
PAUSED = "I've had to say no to a few picture wishes today, so I'm taking a break from drawing. Try again in an hour."
NO_PICTURE_TO_CHANGE = "Nothing was drawn: their newest message doesn't follow a picture in this chat. Answer it in words."
NOT_HERE = "I only draw in my owner's own chats, so I can't make a picture here."
NOT_FOR_YOUNG_PEOPLE = "I can't draw pictures here, but I'd be glad to tell you a story about it instead."
NOT_NOW = "I can't check a picture wish right now, so I won't draw it yet. Try again in a few minutes."
TOO_MANY = "I'm already working on a few pictures. Ask me again when one is finished."
STOPPED_IT = "Okay, I've stopped drawing."
NOTHING_TO_STOP = "I'm not drawing anything right now."
IN_A_TEST = "This is a test chat, so I don't draw anything here."
NO_QUIET_MOMENT = "The graphics card was busy the whole time, so I didn't draw this one. Ask again later."
WENT_WRONG = "Something went wrong while I was drawing, so there is no picture. You can ask again."
DIDNT_COME_OUT = ("This one didn't come out in a way I can show, so I threw it away. Animals, places, things and scenes without people "
                  "work best.")
WAS_STOPPED = "Stopped before it was finished."
OWN_REPLIES = (STARTING, CHANGING, IN_LINE)
CHANGE_TOOL = "change_picture"
CHANGE_TOOL_DEFINITION = {"type": "function", "function": {
    "name": CHANGE_TOOL,
    "description": "Draw the last picture of this chat again, with the change the user's newest message asks for, such as 'with a red sail' or "
                   "'make it blue'. Only when that message is about how the picture should look, never for words, a poem, a language or a "
                   "text. It uses the user's own words, so it takes nothing.",
    "parameters": {"type": "object", "properties": {}, "required": []}}}
SHOWN_FIELDS = ("id", "state", "note", "created")

_wake = threading.Event()
_turns: dict[str, str] = {}
_turns_lock = threading.Lock()


class MakeWay(Exception):
    pass


class NotWanted(Exception):
    pass


def unavailable(config: dict) -> str:
    if config.get(ON_SETTING, True) is False:
        return SWITCHED_OFF
    if not picture_service.is_set_up():
        return picture_service.NOT_SET_UP
    if str(config.get(TIER_SETTING) or "").lower() == SMALL_TIER:
        return TOO_SMALL
    if not picture_judge.can_look(config):
        return CANT_LOOK
    return PAUSED if picture_store.is_paused() else picture_service.problem()


def status(config: dict) -> dict:
    reason = unavailable(config)
    return {"available": not reason, "reason": reason or READY}


def shown(row: dict) -> dict:
    return {**{name: row[name] for name in SHOWN_FIELDS}, "description": row["wish"], "made_by": DRAWN_BY,
            "private": bool(row.get("private")), "has_picture": row["state"] == DONE and picture_store.has_png(row["id"])}


def last_reply(messages: list) -> str:
    said = next((message for message in reversed(messages[:-1]) if message.get("role") == "assistant"), {})
    return archive.message_text(said)


def last_wish(chat: str) -> picture_words.Wish | None:
    row = next((row for row in reversed(picture_store.in_chat(chat)) if row["wish"]), None)
    return picture_words.Wish(row["wish"], row["size"]) if row else None


def follows_a_picture(messages: list) -> bool:
    return last_reply(messages).strip().startswith(OWN_REPLIES)


def is_about_a_picture(said: str, messages: list) -> bool:
    return follows_a_picture(messages) or picture_words.names_the_picture(said)


def wish_of(said: str, messages: list, chat: str) -> tuple[picture_words.Wish | None, str]:
    if (wish := picture_words.wish_in(said)) is not None:
        return wish, STARTING
    if not is_about_a_picture(said, messages) or (last := last_wish(chat)) is None:
        return None, ""
    return picture_words.clear_change(said, last), CHANGING


def stop_reply(said: str, messages: list, chat: str) -> str | None:
    if not picture_words.asks_to_stop(said):
        return None
    working = [row for row in picture_store.in_chat(chat) if row["state"] in IN_HAND]
    if not working:
        return NOTHING_TO_STOP if picture_words.names_drawing(said) and follows_a_picture(messages) else None
    if not (picture_words.names_drawing(said) or follows_a_picture(messages)):
        return None
    for row in working:
        stop(row["id"])
    return STOPPED_IT


def is_told_to_be_young(messages: list) -> bool:
    return any(map(group_ages.says_under_18, person_memory.user_texts(messages)))


def refused_place(messages: list) -> str:
    if person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages):
        return NOT_HERE
    return NOT_FOR_YOUNG_PEOPLE if is_told_to_be_young(messages) else ""


def reply_to(said: str, messages: list, config: dict, turn_key: str = "") -> tuple[str, dict] | None:
    chat, limits = archive.current_chat.get(), turn_limits.current()
    if limits.answers_only or messages[-1].get("role") != "user":
        return None
    if (stopped := stop_reply(said, messages, chat)) is not None:
        return stopped, {}
    wish, starting = wish_of(said, messages, chat)
    return None if wish is None else started(wish, starting, messages, config, turn_key)


def offered_tools(config: dict) -> list[dict]:
    limits = turn_limits.current()
    is_offered = limits.shows_pictures and not limits.answers_only and not limits.test and bool(archive.current_chat.get()) \
        and config.get(ON_SETTING, True) is not False and picture_service.is_set_up()
    return [CHANGE_TOOL_DEFINITION] if is_offered else []


def change_the_last_one(said: str, messages: list, config: dict, turn_key: str = "") -> tuple[str, dict] | None:
    last = last_wish(archive.current_chat.get()) if is_about_a_picture(said, messages) else None
    wish = picture_words.any_change(said, last) if last else None
    return None if wish is None else started(wish, CHANGING, messages, config, turn_key)


def started(wish: picture_words.Wish, starting: str, messages: list, config: dict, turn_key: str) -> tuple[str, dict]:
    chat, limits = archive.current_chat.get(), turn_limits.current()
    if limits.test:
        return IN_A_TEST, {}
    if refusal := refused_place(messages) or unavailable(config):
        return refusal, {}
    if not limits.shows_pictures or not chat:
        return CANT_SHOW, {}
    if (ahead := len(picture_store.in_hand())) >= MOST_IN_HAND:
        return TOO_MANY, {}
    text = picture_screen.plain_wish(wish.text)
    try:
        verdict = picture_judge.verdict_on(text)
    except picture_judge.NoJudge:
        return NOT_NOW, {}
    if verdict != picture_judge.ALLOWED:
        log.info("a picture wish was refused before drawing")
        picture_store.note_refusal()
        return NOT_THIS_ONE, {}
    row = picture_store.create(chat, text, wish.size, limits.private)
    belongs_to(turn_key, row["id"])
    _wake.set()
    return IN_LINE if ahead else starting, {REPORT_KEY: shown(row)}


def belongs_to(turn_key: str, picture_id: str) -> None:
    if not turn_key:
        return
    with _turns_lock:
        _turns[picture_id] = turn_key
    if turn_records.records.was_stopped(turn_key):
        stop_those_asked_in(turn_key)


def stop_those_asked_in(turn_key: str) -> None:
    with _turns_lock:
        asked_here = [picture_id for picture_id, key in _turns.items() if key == turn_key]
    for picture_id in asked_here:
        stop(picture_id)


def stop(picture_id: str) -> bool:
    return picture_store.moved(picture_id, IN_HAND, STOPPED, WAS_STOPPED)


def busy(config: dict, is_chatting: Callable[[], bool]) -> bool:
    return is_chatting() or engine_guard.outside_work.is_busy() or screen_review.gpu_is_reserved(config)


def check_wanted(picture_id: str, is_chatting: Callable[[], bool]) -> None:
    if (picture_store.get(picture_id) or {}).get("state") != DRAWING:
        raise NotWanted
    if is_chatting() or engine_guard.outside_work.is_busy():
        raise MakeWay


def draw(row: dict, config: dict, is_chatting: Callable[[], bool]) -> float:
    picture_id = row["id"]
    try:
        with screen_review.background_gpu_work_held_off(config):
            png = picture_service.draw(row["wish"], row["size"], lambda: check_wanted(picture_id, is_chatting))
        picture_store.finish(picture_id, png)
    except NotWanted:
        log.info("a picture was stopped while it was being drawn")
    except MakeWay:
        picture_store.moved(picture_id, (DRAWING,), WAITING)
        return RETRY_SECONDS
    except picture_service.TryLater:
        picture_store.moved(picture_id, (DRAWING,), WAITING)
        return TRY_LATER_SECONDS
    except picture_service.PictureRefused:
        log.info("a finished picture was thrown away by the checks")
        picture_store.note_refusal()
        picture_store.moved(picture_id, (DRAWING,), REFUSED, DIDNT_COME_OUT, forgets_the_wish=True)
    except Exception as error:
        log.error("a picture could not be made: %s", type(error).__name__)
        picture_store.moved(picture_id, (DRAWING,), FAILED, WENT_WRONG)
    return 0.0


def step(config: dict, is_chatting: Callable[[], bool]) -> float:
    picture_store.end_what_nobody_draws(WENT_WRONG)
    waiting = [row for row in picture_store.in_hand() if row["state"] == WAITING]
    if not waiting:
        return IDLE_SECONDS
    row = waiting[0]
    if time.time() - row["created"] > MOST_WAIT_SECONDS:
        picture_store.moved(row["id"], (WAITING,), FAILED, NO_QUIET_MOMENT)
        return 0.0
    if busy(config, is_chatting):
        return RETRY_SECONDS
    return draw(row, config, is_chatting) if picture_store.moved(row["id"], (WAITING,), DRAWING) else 0.0


def forget_finished_turns() -> None:
    in_hand = {row["id"] for row in picture_store.in_hand()}
    with _turns_lock:
        for picture_id in [picture_id for picture_id in _turns if picture_id not in in_hand]:
            _turns.pop(picture_id)


def worker(is_chatting: Callable[[], bool]) -> None:
    while True:
        _wake.clear()
        try:
            pause = step(connections.load_config(), is_chatting)
            forget_finished_turns()
        except Exception as error:
            log.error("the picture worker failed: %s", type(error).__name__)
            pause = IDLE_SECONDS
        if pause:
            _wake.wait(pause)
