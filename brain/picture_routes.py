import base64
import binascii
import logging
import time
from collections.abc import Callable
from typing import NamedTuple

import archive
import engine_guard
import picture_judge
import picture_making
import picture_store
from api_support import ApiError

log = logging.getLogger("brain.picture_routes")

STATUS, IMAGE, STOP, WISH = "status", "image", "stop", "wish"
MOST_LOOK_BODY_BYTES = 24 * 1024 * 1024
NO_SUCH_PICTURE = "no such picture"
CHAT_NEEDED = "name the chat whose pictures you want"
BAD_CHECK = "send the one thing to check"
NO_CHECK_NOW = "that can't be checked right now"


class Png(NamedTuple):
    data: bytes


def found(picture_id: str) -> dict:
    row = picture_store.get(picture_id)
    if row is None:
        raise ApiError(404, NO_SUCH_PICTURE)
    return row


def image_of(picture_id: str) -> Png:
    found(picture_id)
    png = picture_store.png_of(picture_id)
    if png is None:
        raise ApiError(404, NO_SUCH_PICTURE)
    return Png(png)


def in_the_chat(query: dict) -> dict:
    chat = archive.chat_key((query.get("chat") or [""])[0])
    if not chat:
        raise ApiError(400, CHAT_NEEDED)
    return {"pictures": [picture_making.shown(row) for row in picture_store.in_chat(chat)]}


def answer(method: str, rest: list[str], query: dict, config: dict) -> tuple[int, object]:
    if method == "GET" and not rest:
        return 200, in_the_chat(query)
    if method == "GET" and rest == [STATUS]:
        return 200, picture_making.status(config)
    if method == "GET" and len(rest) == 1:
        return 200, picture_making.shown(found(rest[0]))
    if method == "GET" and len(rest) == 2 and rest[1] == IMAGE:
        return 200, image_of(rest[0])
    if method == "POST" and len(rest) == 2 and rest[1] == STOP:
        found(rest[0])
        return 200, {"stopped": picture_making.stop(rest[0])}
    if method == "DELETE" and len(rest) == 1:
        if not picture_store.delete(rest[0]):
            raise ApiError(404, NO_SUCH_PICTURE)
        return 200, {"ok": True}
    raise ApiError(404, "not found")


def check(kind: str, body: dict, is_chatting: Callable[[], bool]) -> dict:
    name = "wish" if kind == WISH else "picture"
    given = body.get(name)
    if set(body) != {name} or not isinstance(given, str) or not given.strip():
        raise ApiError(400, BAD_CHECK)
    try:
        with engine_guard.background(), engine_guard.guarded(giving_way_to_a_chat(is_chatting)):
            return {"verdict": picture_judge.verdict_on(given)} if kind == WISH else picture_judge.found_in(a_picture(given))
    except picture_judge.NoJudge as error:
        log.info("a picture check was not possible: %s", error)
        raise ApiError(503, NO_CHECK_NOW) from None


def giving_way_to_a_chat(is_chatting: Callable[[], bool]) -> engine_guard.Guard:
    return engine_guard.Guard(time.monotonic() + picture_judge.JUDGE_SECONDS,
                              lambda: is_chatting() or engine_guard.outside_work.is_busy())


def a_picture(given: str) -> str:
    try:
        is_a_png = base64.b64decode(given, validate=True).startswith(b"\x89PNG\r\n\x1a\n")
    except (binascii.Error, ValueError):
        is_a_png = False
    if not is_a_png or len(given) > picture_judge.MOST_PICTURE_CHARS:
        raise ApiError(400, BAD_CHECK)
    return given
