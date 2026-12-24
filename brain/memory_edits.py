import logging
import unicodedata

import coach_store
import group_memory
import memory_evidence
import memory_facts
import memory_versions
import mood_notes
from api_support import ApiError, list_limit
from memory_facts import SECRET_PATTERN, APP_SOURCE, DEFAULT_FORGET_MINUTES, MOST_FORGET_MINUTES, edits_lock, note_learned

log = logging.getLogger("brain")

MAX_NAME_CHARS = 60
MAX_FACT_CHARS = 300
MAX_TYPE_CHARS = 40
DEFAULT_TYPE = "topic"
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})
NO_SECRETS = "Arty doesn't keep passwords, keys, codes or card details in its memory."
DEFAULT_PAGE_SIZE = 50
MOST_FORGOTTEN_AT_ONCE = 100
LEARNED_LOG_TROUBLE = "Arty couldn't read its list of recently learned facts, so nothing was forgotten; try again in a minute."


def folded(text: str) -> str:
    return " ".join(text.split())


def has_hidden_characters(text: str) -> bool:
    return any(unicodedata.category(character) in HIDDEN_CATEGORIES for character in text)


def looked_up(value, field: str, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ApiError(400, f"{field} must be text")
    text = folded(value)
    if required and not text:
        raise ApiError(400, f"{field} is required")
    return text


def written(value, field: str, limit: int, required: bool = True) -> str:
    text = looked_up(value, field, required)
    if len(text) > limit:
        raise ApiError(400, f"{field} can be at most {limit} characters")
    if has_hidden_characters(text):
        raise ApiError(400, f"{field} has characters that can't be saved")
    if SECRET_PATTERN.search(text):
        raise ApiError(400, NO_SECRETS)
    return text


def entities_of(call) -> list[dict]:
    return list((call("read_graph", {}) or {}).get("entities") or [])


def entity_named(call, name: str) -> dict | None:
    wanted = name.casefold()
    return next((entity for entity in entities_of(call) if folded(str(entity.get("name", ""))).casefold() == wanted), None)


def existing_entity(call, name: str) -> dict:
    found = entity_named(call, name)
    if found is None:
        raise ApiError(404, f"nothing is saved about {name[:MAX_NAME_CHARS]}")
    return found


def existing_fact(entity: dict, fact: str) -> str:
    for saved in entity.get("observations") or []:
        if isinstance(saved, str) and folded(saved) == fact:
            return saved
    raise ApiError(404, f"that fact isn't saved under {entity['name']}")


def add_fact(call, name: str, fact: str) -> None:
    call("add_observations", {"observations": [{"entityName": name, "contents": [fact]}]})


def add(call, request: dict) -> dict:
    name = written(request.get("entity"), "entity", MAX_NAME_CHARS)
    fact = written(request.get("fact"), "fact", MAX_FACT_CHARS)
    kind = written(request.get("type"), "type", MAX_TYPE_CHARS, required=False) or DEFAULT_TYPE
    with edits_lock:
        entity = entity_named(call, name)
        if entity is None:
            call("create_entities", {"entities": [{"name": name, "entityType": kind, "observations": []}]})
            add_fact(call, name, fact)
            note_learned(name, fact, source=APP_SOURCE, made_entity=True)
            memory_evidence.note([(name, fact)], memory_evidence.OWNER_WROTE)
            log.info("memory: added %s with one fact from an app", name)
            return {"entity": name, "fact": fact}
        if any(isinstance(saved, str) and folded(saved).casefold() == fact.casefold() for saved in entity.get("observations") or []):
            raise ApiError(409, f"that fact is already saved under {entity['name']}")
        add_fact(call, entity["name"], fact)
        note_learned(entity["name"], fact, source=APP_SOURCE)
        memory_evidence.note([(entity["name"], fact)], memory_evidence.OWNER_WROTE)
    log.info("memory: added a fact to %s from an app", entity["name"])
    return {"entity": entity["name"], "fact": fact}


def edit(call, request: dict) -> dict:
    name = looked_up(request.get("entity"), "entity")
    old = looked_up(request.get("old"), "old")
    new = written(request.get("new"), "new", MAX_FACT_CHARS)
    with edits_lock:
        entity = existing_entity(call, name)
        saved = existing_fact(entity, old)
        if new == saved:
            return {"entity": entity["name"], "fact": new}
        add_fact(call, entity["name"], new)
        call("delete_observations", {"deletions": [{"entityName": entity["name"], "observations": [saved]}]})
        outcome = memory_facts.drop_forgotten([(entity["name"], saved)], corrected=True)
        note_learned(entity["name"], new, source=APP_SOURCE)
        memory_evidence.note([(entity["name"], new)], memory_evidence.OWNER_WROTE)
    log.info("memory: changed a fact on %s from an app", entity["name"])
    return memory_facts.with_outcome({"entity": entity["name"], "fact": new}, [outcome])


def delete(call, request: dict) -> dict:
    name = looked_up(request.get("entity"), "entity")
    fact = looked_up(request.get("fact"), "fact", required=False)
    with edits_lock:
        entity = existing_entity(call, name)
        if not fact:
            call("delete_entities", {"entityNames": [entity["name"]]})
            forgotten = [(entity["name"], saved) for saved in entity.get("observations") or [] if isinstance(saved, str)]
            outcome = memory_facts.drop_forgotten(forgotten)
            memory_facts.forget_in_history(forgotten)
            log.info("memory: removed %s and its facts from an app", entity["name"])
            return memory_facts.with_outcome({"entity": entity["name"], "removed": "entity"}, [outcome])
        saved = existing_fact(entity, fact)
        call("delete_observations", {"deletions": [{"entityName": entity["name"], "observations": [saved]}]})
        outcome = memory_facts.drop_forgotten([(entity["name"], saved)])
        memory_facts.forget_in_history([(entity["name"], saved)])
    log.info("memory: removed a fact from %s from an app", entity["name"])
    return memory_facts.with_outcome({"entity": entity["name"], "removed": "fact"}, [outcome])


def whole_number(value, field: str, default: int, lowest: int, highest: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not lowest <= value <= highest:
        raise ApiError(400, f"{field} must be a whole number from {lowest} to {highest}")
    return value


def forget_recent(call, request: dict) -> dict:
    minutes = whole_number(request.get("minutes"), "minutes", DEFAULT_FORGET_MINUTES, 1, MOST_FORGET_MINUTES)
    outcomes: list = []
    try:
        removed, emptied = memory_facts.forget_recent(call, minutes, outcomes=outcomes)
    except memory_facts.UnreadableLearnedLog as error:
        log.warning("memory: %s, so nothing was forgotten", error)
        raise ApiError(503, LEARNED_LOG_TROUBLE) from error
    rules = coach_store.forget_recent(minutes)
    return memory_facts.with_outcome({"minutes": minutes, "removed": len(removed), "entities_removed": emptied,
                                      "group_facts_removed": group_memory.forget_recent(minutes),
                                      "mood_notes_removed": mood_notes.forget_recent(minutes),
                                      "coach_rules_removed": None if rules is None else len(rules),
                                      "facts": [{"entity": name, "fact": fact} for name, fact in removed]}, outcomes)


def fact_pairs(value) -> list[tuple[str, str]]:
    if not isinstance(value, list) or not value or len(value) > MOST_FORGOTTEN_AT_ONCE:
        raise ApiError(400, f"facts must be a list of 1 to {MOST_FORGOTTEN_AT_ONCE} {{entity, fact}} items")
    pairs = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(400, "each fact must be an {entity, fact} object")
        pairs.append((looked_up(item.get("entity"), "entity"), looked_up(item.get("fact"), "fact")))
    return pairs


def forget_learned(call, request: dict) -> dict:
    pairs = fact_pairs(request.get("facts"))
    outcomes: list = []
    try:
        with edits_lock, memory_facts.extraction_paused():
            entries = memory_facts.learned_among(pairs)
            removed, emptied = memory_facts.forget_learned(call, entries, outcomes)
    except memory_facts.UnreadableLearnedLog as error:
        log.warning("memory: %s, so nothing was forgotten", error)
        raise ApiError(503, LEARNED_LOG_TROUBLE) from error
    return memory_facts.with_outcome({"asked": len(pairs), "removed": len(removed), "entities_removed": emptied,
                                      "facts": [{"entity": name, "fact": fact} for name, fact in removed]}, outcomes)


def query_number(query: dict, name: str, default: int) -> int:
    text = (query.get(name) or [str(default)])[0]
    if not text.isdigit():
        raise ApiError(400, f"{name} must be a whole number")
    return int(text)


def came_from(records: dict, name: str, fact: str | None) -> str | None:
    record = memory_evidence.of(records, name, fact) if fact is not None else None
    return memory_evidence.described(record) or None


def listed_facts(entities: list[dict], learned: dict, records: dict) -> list[dict]:
    known, unknown = [], []
    for entity in reversed(entities):
        name, kind = str(entity.get("name", "")), str(entity.get("entityType", ""))
        facts = [fact for fact in entity.get("observations") or [] if isinstance(fact, str)]
        for fact in reversed(facts) if facts else [None]:
            noted = learned.get(memory_facts.learned_key(name, fact)) if fact is not None else None
            item = {"entity": name, "type": kind, "fact": fact, "learned": noted["time"] if noted else None,
                    "source": noted.get("source") if noted else None,
                    "came_from": came_from(records, name, fact)}
            (known if noted else unknown).append(item)
    return sorted(known, key=lambda item: item["learned"], reverse=True) + unknown


def page(call, query: dict) -> dict:
    offset = query_number(query, "offset", 0)
    limit = list_limit(query, DEFAULT_PAGE_SIZE)
    wanted = folded((query.get("q") or [""])[0]).casefold()
    listed = listed_facts(entities_of(call), memory_facts.learned_details(), memory_evidence.loaded())
    if wanted:
        listed = [item for item in listed if wanted in f"{item['entity']} {item['fact'] or ''}".casefold()]
    end = offset + limit
    return {"facts": listed[offset:end], "total": len(listed), "offset": offset, "limit": limit,
            "next_offset": end if end < len(listed) else None}


def versioned(change):
    def changed(call, request: dict) -> dict:
        done = change(call, request)
        memory_versions.record(memory_versions.APP_SOURCE, call, on_snapshot=memory_evidence.synced)
        return done
    return changed


EDITS = {"add": versioned(add), "edit": versioned(edit), "delete": versioned(delete), "forget-recent": forget_recent,
         "forget-learned": forget_learned}
READS = {"facts": page}
