import re
import unicodedata
from datetime import datetime, timezone

import app_api
import content_screen
import device_presence
import memory_edits
import memory_evidence
import memory_fact_ids
import memory_facts
import memory_undo
import memory_versions
from api_support import ApiError

ROUTE = ["v1", "artybox", "memory"]
EDIT, FORGET = "edit", "forget"
OWNERS_SESSION = {"session": "owner", "can": [EDIT, FORGET]}
OTHER_SESSION = {"session": "other", "can": []}
VIA_HEADER = "X-Arty-Via"
OWNER_ONLY = "Only Arty's owner can see or change what Arty remembers."
NO_SUCH_FACT = "there's no such fact"
CHANGED = "That fact changed since the list was read, so nothing was done. Read the list again."
WHICH_VERSION = "send the version of the fact in If-Match, in double quotes"
ALREADY_SAVED = "that fact is already saved under the same name"
FACT_ID = re.compile(rf"[0-9a-f]{{{memory_fact_ids.ID_BYTES * 2}}}")
QUOTED_VERSION = re.compile(r'"([A-Za-z0-9._-]{1,128})"')
MAX_TEXT_CHARS = 2000
MAX_BODY_BYTES = 64 * 1024
WRITTEN_SPACES = "\n\t"
JOINERS = "\u200c\u200d"
WITHOUT_JOINERS = str.maketrans("", "", JOINERS)
REFUSED_CATEGORIES = memory_edits.HIDDEN_CATEGORIES | {"Zl", "Zp"}
UNSEEN_MARKS = re.compile("[\u034f\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
LEARNED_FROM = {memory_facts.CHAT_SOURCE: "picked out of a chat", memory_facts.TOOL_SOURCE: "saved by Arty with its memory tools",
                memory_facts.APP_SOURCE: "added from an app"}


def asks_whose_session(method: str, segments: list[str]) -> bool:
    return method == "GET" and segments == ROUTE


def is_the_owners(has_main_key: bool, named: list) -> bool:
    return not has_main_key or (bool(named) and all(via in device_presence.OWN_KEY_DEVICES for via in named))


def session_of(has_main_key: bool, caller: str, named: list) -> str:
    return " ".join([caller, *sorted(set(named))]) if has_main_key else caller


def answer_to_others(method: str, segments: list[str]) -> tuple[int, dict]:
    if asks_whose_session(method, segments):
        return 200, OTHER_SESSION
    return 403, {"error": {"message": OWNER_ONLY}}


def is_refused(character: str) -> bool:
    return character not in WRITTEN_SPACES + JOINERS and unicodedata.category(character) in REFUSED_CATEGORIES


def is_unseen(character: str) -> bool:
    return (unicodedata.category(character)[0] in "ZC" or character in content_screen.BLANK_LETTERS
            or UNSEEN_MARKS.match(character) is not None)


def holds_a_secret(text: str) -> bool:
    return memory_facts.SECRET_PATTERN.search(text.translate(WITHOUT_JOINERS)) is not None


def written_text(value) -> str:
    if not isinstance(value, str) or all(is_unseen(character) for character in value):
        raise ApiError(400, "text is required")
    if len(value) > MAX_TEXT_CHARS:
        raise ApiError(400, f"text can be at most {MAX_TEXT_CHARS} characters")
    if any(is_refused(character) for character in value):
        raise ApiError(400, "text has characters that can't be saved")
    if holds_a_secret(value):
        raise ApiError(400, memory_edits.NO_SECRETS)
    return memory_edits.folded(value)


def saved_facts(call) -> list[tuple[memory_fact_ids.Known, dict]]:
    with memory_facts.edits_lock:
        memory_edits.finish_half_made(call)
        listed = memory_edits.listed_facts(memory_edits.entities_of(call), memory_facts.learned_details(), memory_evidence.loaded())
        items = {(item["entity"], item["fact"]): item for item in listed if item["fact"]}
        known = memory_fact_ids.of_saved(list(items))
    return [(known[pair], item) for pair, item in items.items()]


def moment(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def public(known: memory_fact_ids.Known, item: dict) -> dict:
    shown = {"id": known.id, "version": known.version, "text": item["fact"], "entity": item["entity"]}
    if item["learned"]:
        shown["learned_at"] = moment(item["learned"])
    if (source := LEARNED_FROM.get(item["source"])) is not None:
        shown["source"] = source
    return shown


def wanted_version(if_match: str) -> str:
    found = QUOTED_VERSION.fullmatch(if_match)
    if found is None:
        raise ApiError(428, WHICH_VERSION)
    return found.group(1)


def unchanged_fact(call, fact_id: str, version: str) -> dict:
    found = next(((known, item) for known, item in saved_facts(call) if known.id == fact_id), None)
    if found is None:
        raise ApiError(404, NO_SUCH_FACT)
    known, item = found
    if known.version != version:
        raise ApiError(412, CHANGED)
    return item


def entity_saved_as(call, name: str) -> dict:
    return next(entity for entity in memory_edits.entities_of(call) if entity.get("name") == name)


def can_come_back(entity: dict, fact: str) -> bool:
    return not (holds_a_secret(entity["name"]) or holds_a_secret(fact) or memory_edits.is_saved_under(entity, fact, besides=fact))


def undo_for(before: memory_undo.Before | None, session: str, **after) -> dict:
    if before is None:
        memory_undo.last.note_without_undo()
        return {}
    return {"undo": memory_undo.last.note(before, session, **after)}


def answer_with(outcome, undo: dict) -> dict:
    memory_facts.send_update(memory_facts.outcome_notes(outcome))
    return memory_facts.with_outcome(undo, [outcome])


def edited(call, fact_id: str, version: str, text: str, session: str) -> dict:
    with memory_facts.edits_lock:
        item = unchanged_fact(call, fact_id, version)
        name, fact = item["entity"], item["fact"]
        if text == fact:
            return {}
        entity = entity_saved_as(call, name)
        if memory_edits.is_saved_under(entity, text, besides=fact):
            raise ApiError(409, ALREADY_SAVED)
        before = memory_undo.before_change(name, fact, fact_id) if can_come_back(entity, fact) else None
        outcome = memory_edits.replace_fact(call, name, fact, text)
        memory_facts.keep_version(memory_versions.APP_SOURCE, call)
        now = memory_fact_ids.stored().get(memory_fact_ids.mark(name, text))
        undo = undo_for(before, session, now=text, version_now=now.version if now else None)
    return answer_with(outcome, undo)


def forgotten(call, fact_id: str, version: str, session: str) -> dict:
    with memory_facts.edits_lock:
        item = unchanged_fact(call, fact_id, version)
        name, fact = item["entity"], item["fact"]
        before = memory_undo.before_change(name, fact, fact_id) if can_come_back(entity_saved_as(call, name), fact) else None
        outcome = memory_edits.forget_fact(call, name, fact)
        memory_facts.keep_version(memory_versions.APP_SOURCE, call)
        undo = undo_for(before, session, signature_ids=outcome.signature_ids)
    return answer_with(outcome, undo)


def answer(method: str, rest: list[str], request: dict, if_match: str, session: str, call) -> tuple[int, dict]:
    match method, rest:
        case "GET", []:
            return 200, OWNERS_SESSION
        case "GET", ["facts"]:
            return 200, {"facts": [public(known, item) for known, item in saved_facts(call)]}
        case "PATCH" | "DELETE", ["facts", fact_id]:
            if not FACT_ID.fullmatch(fact_id):
                raise ApiError(404, NO_SUCH_FACT)
            version = wanted_version(if_match)
            if method == "DELETE":
                return 200, forgotten(call, fact_id, version, session)
            return 200, edited(call, fact_id, version, written_text(request.get("text")), session)
        case "POST", ["undo"]:
            memory_undo.undo(call, request.get("undo"), session)
            return 200, {}
    return app_api.NOT_FOUND
