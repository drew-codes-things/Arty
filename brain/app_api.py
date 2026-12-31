from dataclasses import dataclass

import check_ins
import coach_chat
import connections
import digests
import gpu_wait
import held_actions
import later_queue
import lectures
import meetings
import models
import openers
import pc_lease
import plugins
import ratings
import share_links
import skill_requests
import skill_use
import undo_list
import voice_help
import voice_talk
import waiting_list

JSON_LINES = "application/x-ndjson"


@dataclass(frozen=True)
class Lines:
    text: str
    content_type: str = JSON_LINES
    headers: tuple = ()


NOT_FOUND = 404, {"error": {"message": "not found"}}
TOO_LATE = "Too late to undo: it already ran or is running."


def ratings_answer(method: str, rest: list[str], query: dict, body, viewer: str | None) -> tuple[int, object] | None:
    if method == "POST" and not rest:
        return ratings.rate(connections.load_config(), body or {})
    if method == "GET" and not rest:
        return 200, ratings.listed(query, viewer)
    if method == "GET" and rest == ["export"]:
        text, left_out = ratings.export_lines()
        counted = ", ".join(f"{reason}={count}" for reason, count in left_out.items())
        return 200, Lines(text, headers=(("X-Arty-Left-Out", counted),))
    if method == "DELETE" and len(rest) == 1:
        if not rest[0].isdigit():
            return NOT_FOUND
        found = ratings.delete(int(rest[0]))
        return (200 if found else 404), {"ok": found}
    return None


def undoes_one_held(method: str, segments: list[str]) -> bool:
    return method == "POST" and len(segments) == 4 and segments[:2] == ["v1", "held"] and segments[3] == "undo"


def held_answer(method: str, rest: list[str], viewer: str | None) -> tuple[int, object] | None:
    if method == "GET" and not rest:
        now = held_actions.holding.clock()
        return 200, {"held": [held.public(now) for held in held_actions.holding.seen_by(viewer)]}
    if method != "POST" or rest[-1:] != ["undo"] or len(rest) > 2:
        return None
    if len(rest) == 2:
        return undo_one(rest[0], viewer)
    undone, _ = held_actions.holding.undo(viewer=viewer)
    now = held_actions.holding.clock()
    return 200, {"undone": [held.public(now) for held in undone]}


def undo_one(held_id: str, viewer: str | None) -> tuple[int, object]:
    _, too_late = held_actions.holding.undo(held_id, viewer=viewer)
    if too_late:
        return 409, {"error": {"message": TOO_LATE}}
    found = held_actions.holding.find(held_id, viewer)
    return (200, {"undone": [found.public(held_actions.holding.clock())]}) if found else NOT_FOUND


def wait_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    if method != "GET" or rest:
        return None
    own_reply = 1 if (query.get("answering") or [""])[0] == "1" else 0
    return 200, gpu_wait.estimate(connections.load_config(), ahead=max(0, gpu_wait.ahead_now() - own_reply))


def later_answer(method: str, rest: list[str], query: dict, body, viewer: str | None) -> tuple[int, object] | None:
    if method == "GET" and not rest:
        return 200, waiting_list.listed(query, viewer)
    if method == "POST" and not rest:
        return later_queue.queued_from_app(connections.load_config(), body or {})
    if method == "DELETE" and len(rest) == 1:
        return later_queue.cancel(int(rest[0]), viewer) if rest[0].isdigit() else NOT_FOUND
    if moves_one_to_the_front(method, rest):
        return later_queue.move_to_front(int(rest[0]), viewer)
    return None


def moves_one_to_the_front(method: str, rest: list[str]) -> bool:
    return method == "POST" and len(rest) == 2 and rest[0].isdigit() and rest[1] == "front"


def lecture_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    if method == "DELETE" and len(rest) == 1 and rest[0].isdigit():
        return lectures.cancel(int(rest[0]))
    if moves_one_to_the_front(method, rest):
        return lectures.move_to_front(int(rest[0]))
    return None


def digests_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return digests.answer(method, rest, body, connections.load_config())


def check_ins_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return check_ins.answer(method, rest, body, connections.load_config())


def coach_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return coach_chat.answer(method, rest)


def openers_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return openers.answer(method, rest, body)


BAD_PC_SESSION = (f"send holder (1 to 100 letters, digits, - or _), state ({', '.join(pc_lease.STATES)}) and, "
                  "unless the state is ended, the model the session runs on")
NOT_YOUR_SESSION = "that PC model session was started with another key; only that key or Arty's own key can change it"
NOT_LEASED = {"leased": False, "seconds": 0}


def pc_session_answer(method: str, rest: list[str], body, viewer: str | None) -> tuple[int, object] | None:
    if method != "POST" or rest:
        return None
    if not isinstance(body, dict):
        return 400, {"error": {"message": BAD_PC_SESSION}}
    holder, state, model = body.get("holder"), body.get("state"), body.get("model")
    if not pc_lease.is_holder(holder) or state not in pc_lease.STATES:
        return 400, {"error": {"message": BAD_PC_SESSION}}
    if state == pc_lease.ENDED:
        return session_changed(pc_lease.apply(pc_lease.lease, holder, state, owner=viewer))
    if not isinstance(model, str) or not model:
        return 400, {"error": {"message": BAD_PC_SESSION}}
    if not (alias := models.manual_rpc_alias(model)):
        return 200, NOT_LEASED
    return session_changed(pc_lease.apply(pc_lease.lease, holder, state, alias, owner=viewer))


def session_changed(seconds: float | None) -> tuple[int, object]:
    if seconds is None:
        return 409, {"error": {"message": NOT_YOUR_SESSION}}
    return 200, {"leased": seconds > 0, "seconds": seconds}


def skills_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return skill_requests.answer(method, rest, body, skill_use.offered_now)


def plugins_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return plugins.answer(method, rest, body)


def voice_answer(method: str, rest: list[str], query: dict, body) -> tuple[int, object] | None:
    return voice_help.answer(method, rest, query, body) or voice_talk.answer(method, rest, query, body)


ROUTES = {"wait": wait_answer, "lectures": lecture_answer, "digests": digests_answer,
          "check-ins": check_ins_answer, "coach": coach_answer, "openers": openers_answer,
          "shares": share_links.answer, "skills": skills_answer, "meetings": meetings.answer, "plugins": plugins_answer,
          "voice": voice_answer}


def shares_an_answer_of_another_device(method: str, rest: list[str], body, viewer: str | None) -> bool:
    wanted = body if isinstance(body, dict) else {}
    source = wanted.get("id")
    return (method == "POST" and not rest and wanted.get("kind") == share_links.LATER and type(source) is int
            and later_queue.get(source, viewer) is None)


def answer(method: str, segments: list[str], query: dict, body,
           viewer: str | None = held_actions.ANY_CALLER,
           creator: str = share_links.MAIN_CREATOR) -> tuple[int, object] | None:
    if segments[:2] == ["v1", "held"]:
        return held_answer(method, segments[2:], viewer)
    if segments[:2] == ["v1", "later"]:
        return later_answer(method, segments[2:], query, body, viewer)
    if segments[:2] == ["v1", "ratings"]:
        return ratings_answer(method, segments[2:], query, body, viewer)
    if segments[:2] == ["v1", "undo"]:
        return undo_list.answer(method, segments[2:], viewer)
    if segments[:2] == ["v1", "pc-session"]:
        return pc_session_answer(method, segments[2:], body, viewer)
    if len(segments) < 2 or segments[0] != "v1" or segments[1] not in ROUTES:
        return None
    if segments[1] == "shares":
        if shares_an_answer_of_another_device(method, segments[2:], body, viewer):
            return 404, {"error": {"message": share_links.NO_SUCH_SOURCE[share_links.LATER]}}
        return share_links.answer(method, segments[2:], query, body, creator)
    return ROUTES[segments[1]](method, segments[2:], query, body)
