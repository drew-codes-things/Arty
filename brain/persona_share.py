import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field

import connections
import memory_doubts
import memory_evidence
import memory_facts
import memory_recall
import memory_text
import memory_versions
import persona_export
import persona_file
import persona_settings
import persona_state

from api_support import ApiError
from memory_versions import STORE_TROUBLE, identity, name_key

log = logging.getLogger("brain")

ROUTE = ["v1", "persona"]
MAX_BODY_BYTES = 1024 * 1024
NEEDS_MAIN_KEY = "only Arty's own key can share, load or undo a persona"
MOST_IMPORTS = 10
ID_BYTES = 8
FROM_A_FILE = {"source": memory_evidence.IMPORTED}
TOKEN_CHARS = 32
RETRY_SECONDS = 60
IMPORTED_NAME = "{name} (imported)"
IMPORTED_NAME_AGAIN = "{name} (imported {number})"
NOT_FOUND = 404, {"error": {"message": "not found"}}
BAD_REQUEST = "send only {fields}"
MEMORY_DOWN = "Arty's memory store isn't answering, so nothing was changed. Try again in a minute."
UNREADABLE = "Arty can't read what it kept about earlier imports, so nothing was changed. See the brain's log."
CANT_WRITE = "Arty couldn't write to its disk, so nothing was changed."
CHANGED_SINCE = "Something changed since you looked at this file. Look at it again, then use it."
NOTHING_TO_CHANGE = "This file would change nothing."
TOO_MANY = f"Arty keeps at most {MOST_IMPORTS} imports; undo one first"
NOTHING_TO_UNDO = "there is no import to undo"
NOT_THE_NEWEST = "that isn't the newest import; undo the newest one first"
STYLE_CHANGE = ("Arty will talk in the style shown here. It is added under your own persona and under Arty's safety rules, "
                "which both stay as they are.")
STYLE_REPLACED = ("Arty will talk in the style shown here instead of the one from \"{title}\". Your own persona and Arty's safety "
                  "rules stay as they are.")
SETTING_CHANGE = "{label}: {now} now, {after} after."
MEMORY_CHANGE = ("Arty will remember {count} {facts} from this file, kept apart under names ending in \"(imported)\" and marked "
                 "as from a file. They never replace what you told Arty and never count as something you said.")
WHILE_IN_USE = ("While an imported style is in use, every message counts as if Arty had read a stranger's web page: it answers without "
                "thinking first, learns only facts you typed word for word, and leaves out web addresses it made up. It asks you before it "
                "sends or runs anything, sets a reminder, opens an address you didn't give it, or saves something in words you didn't "
                "type. Undo ends that for new chats.")
MEMORY_IN_USE = "A reply that uses one of these facts is just as careful. They are only looked at when your message is about them."
THINKING_WAITS = "{after}, but off while an imported style is in use"
THINKING_SETTINGS = ("think", "think_for")
MEMORY_NOT_ASKED = "The file also holds {count} remembered {facts}, which stay out unless you ask for them."
MEMORY_KNOWN = "{count} remembered {facts} you already have, so nothing is added for them."
CAN_UNDO = "Undo puts everything back as it is now, also after a restart."
MEMORY_WAITS = ("The style and settings are back as they were. The memory store stopped answering, so Arty takes the imported "
                "facts out as soon as it is back.")
SOURCES_UNREADABLE = ("The style and settings are back as they were. Arty can't read where its facts came from, so the imported facts "
                      "stay until that file can be read again. See the brain's log.")
KEPT_AS_YOURS = ("{count} {facts} stayed in Arty's memory, because you said, changed, renamed or confirmed them since, or Arty can't be "
                 "sure you didn't.")


@dataclass
class Plan:
    title: str
    persona: str
    settings: dict
    additions: dict[str, list[str]] = field(default_factory=dict)
    known: int = 0

    def changes_nothing(self) -> bool:
        return not (self.persona or self.settings or self.additions)

    def facts(self) -> list[list[str]]:
        return [[name, fact] for name, facts in self.additions.items() for fact in facts]


def counted(count: int) -> str:
    return "fact" if count == 1 else "facts"


def held_names(snapshot: list[dict]) -> dict[str, dict]:
    return {name_key(entity["name"]): entity for entity in snapshot}


def imported_name(name: str, held: dict[str, dict]) -> str:
    wanted, number = IMPORTED_NAME.format(name=name), 1
    while (entity := held.get(name_key(wanted))) is not None and entity["type"] != memory_recall.IMPORTED_TYPE:
        number += 1
        wanted = IMPORTED_NAME_AGAIN.format(name=name, number=number)
    return entity["name"] if entity is not None else wanted


def planned_additions(memory: dict[str, list[str]], snapshot: list[dict]) -> tuple[dict[str, list[str]], int]:
    held = held_names(snapshot)
    having = {identity(entity["name"], fact) for entity in snapshot for fact in entity["facts"]}
    additions, known = {}, 0
    for name, facts in memory.items():
        kept_under = imported_name(name, held)
        new = [fact for fact in facts if identity(name, fact) not in having and identity(kept_under, fact) not in having]
        known += len(facts) - len(new)
        if new:
            additions[kept_under] = new
    return additions, known


def plan_for(incoming: persona_file.Incoming, imports: list[dict], snapshot: list[dict]) -> Plan:
    config = persona_state.with_imports(connections.own_config(), imports)
    settings = {name: value for name, value in incoming.settings.items() if value != persona_settings.value_in(config, name)}
    persona = "" if incoming.persona == persona_state.style_of(imports) else incoming.persona
    additions, known = planned_additions(incoming.memory, snapshot)
    return Plan(incoming.title, persona, settings, additions, known)


def token_of(plan: Plan, imports: list[dict]) -> str:
    seen = [plan.title, plan.persona, sorted(plan.settings.items()), plan.facts(), [item["id"] for item in imports],
            sorted(persona_settings.shared_values(persona_state.with_imports(connections.own_config(), imports)).items())]
    return hashlib.sha256(json.dumps(seen, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()[:TOKEN_CHARS]


def in_words(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, list):
        return ", ".join(value) or "none"
    return f"{value:g}" if isinstance(value, float) else str(value)


def after_in_words(name: str, value, has_a_style: bool) -> str:
    waits = has_a_style and name in THINKING_SETTINGS and bool(value)
    return THINKING_WAITS.format(after=in_words(value)) if waits else in_words(value)


def setting_changes(plan: Plan, imports: list[dict]) -> list[dict]:
    config = persona_state.with_imports(connections.own_config(), imports)
    has_a_style = bool(plan.persona or persona_state.style_of(imports))
    return [{"name": name, "label": persona_settings.SHARED[name].label, "now": in_words(persona_settings.value_in(config, name)),
             "after": after_in_words(name, value, has_a_style)} for name, value in plan.settings.items()]


def style_change(plan: Plan, imports: list[dict]) -> list[str]:
    if not plan.persona:
        return []
    replaced = next((item["from"] for item in reversed(imports) if item["persona"]), None)
    return [STYLE_CHANGE if replaced is None else STYLE_REPLACED.format(title=replaced), WHILE_IN_USE]


def changes_in_words(plan: Plan, imports: list[dict]) -> list[str]:
    changes = style_change(plan, imports)
    changes += [SETTING_CHANGE.format(**setting) for setting in setting_changes(plan, imports)]
    if count := len(plan.facts()):
        changes += [MEMORY_CHANGE.format(count=count, facts=counted(count)), MEMORY_IN_USE]
    return changes


def shown(plan: Plan, incoming: persona_file.Incoming, imports: list[dict], left_out: list[str]) -> dict:
    known = [MEMORY_KNOWN.format(count=plan.known, facts=counted(plan.known))] if plan.known else []
    return {"preview": token_of(plan, imports), "from": plan.title, "changes": changes_in_words(plan, imports) or [NOTHING_TO_CHANGE],
            "nothing": plan.changes_nothing(), "persona": incoming.persona, "settings": setting_changes(plan, imports),
            "memory": [{"name": name, "facts": facts} for name, facts in plan.additions.items()],
            "left_out": incoming.left_out + left_out + known, "undo": CAN_UNDO}


def with_memory_choice(incoming: persona_file.Incoming, with_memory: bool) -> list[str]:
    if with_memory or not (count := incoming.fact_count()):
        return []
    incoming.memory = {}
    return [MEMORY_NOT_ASKED.format(count=count, facts=counted(count))]


def snapshot_for(call, incoming: persona_file.Incoming) -> tuple[list[dict], list[dict]]:
    return memory_text.current_graph(call) if incoming.memory else ([], [])


def previewed(call, file, with_memory: bool) -> dict:
    incoming = persona_file.read(file)
    left_out = with_memory_choice(incoming, with_memory)
    imports = persona_state.stored()["imports"]
    plan = plan_for(incoming, imports, snapshot_for(call, incoming)[0])
    return shown(plan, incoming, imports, left_out)


def with_additions(current: list[dict], additions: dict[str, list[str]]) -> list[dict]:
    target = [{**entity, "facts": entity["facts"] + additions.get(entity["name"], [])} for entity in current]
    held = {entity["name"] for entity in current}
    return target + [{"name": name, "type": memory_recall.IMPORTED_TYPE, "facts": list(facts)}
                     for name, facts in additions.items() if name not in held]


def note_import(import_id: str, facts: list[list[str]]):
    def on_saved(after: list[dict]) -> int:
        memory_evidence.note([(name, fact) for name, fact in facts], memory_evidence.IMPORTED, ref=import_id, fresh=True)
        return 0
    return on_saved


def are_marked(made: dict) -> bool:
    records, _ = memory_evidence.readable_books()
    return all((memory_evidence.of(records, name, fact) or {}).get("ref") == made["id"] for name, fact in made["facts"])


def change_memory(call, current: list[dict], target: list[dict], relations: list[dict], details: dict, on_saved=None) -> None:
    status, _ = memory_text.made_change(call, current, target, memory_versions.IMPORT_SOURCE, details, relations=relations,
                                        on_saved=on_saved)
    if status != 200:
        raise ApiError(503, CANT_WRITE)


def add_facts(call, made: dict, plan: Plan, imports: list[dict], current: list[dict], relations: list[dict]) -> None:
    memory_evidence.readable_books()
    persona_state.write(imports, [{"ids": [made["id"]], "facts": made["facts"], "half_loaded": True}])
    change_memory(call, current, with_additions(current, plan.additions), relations, {"import": made["id"]},
                  note_import(made["id"], made["facts"]))
    if not are_marked(made):
        raise ApiError(503, CANT_WRITE)


def made_import(plan: Plan) -> dict:
    return {"id": secrets.token_hex(ID_BYTES), "from": plan.title, "time": time.time(), "persona": plan.persona,
            "settings": plan.settings, "facts": plan.facts()}


def apply_plan(call, incoming: persona_file.Incoming, token: str) -> dict:
    imports = persona_state.stored()["imports"]
    if len(imports) >= MOST_IMPORTS:
        raise ApiError(409, TOO_MANY)
    current, relations = snapshot_for(call, incoming)
    plan = plan_for(incoming, imports, current)
    if token != token_of(plan, imports):
        raise ApiError(409, CHANGED_SINCE)
    if plan.changes_nothing():
        raise ApiError(409, NOTHING_TO_CHANGE)
    made = made_import(plan)
    if plan.additions:
        add_facts(call, made, plan, imports, current, relations)
    persona_state.write([*imports, made])
    log.info("persona: loaded an import with %d setting(s) and %d fact(s)", len(plan.settings), len(made["facts"]))
    return made


def applied_whole(call, incoming: persona_file.Incoming, token: str) -> dict:
    try:
        with memory_facts.edits_lock, memory_facts.extraction_paused():
            if incoming.memory:
                memory_text.finish_pending(call)
            return apply_plan(call, incoming, token)
    except Exception:
        finished_or_waiting(call)
        raise


def applied(call, file, with_memory: bool, token: str) -> dict:
    incoming = persona_file.read(file)
    with_memory_choice(incoming, with_memory)
    with persona_state.lock:
        finish_unfinished(call)
        made = applied_whole(call, incoming, token)
    return {"import": listed_import(made), "undo": CAN_UNDO}


def is_only_the_files(record: dict | None, unfinished: dict) -> bool:
    if unfinished.get("half_loaded"):
        return record is None or record["source"] == memory_evidence.IMPORTED
    return record is not None and record["source"] == memory_evidence.IMPORTED and record.get("ref") in unfinished["ids"]


def without_the_import(current: list[dict], gone: set[tuple[str, str]], names: set[str]) -> list[dict]:
    remaining = [{**entity, "facts": [fact for fact in entity["facts"] if (entity["name"], fact) not in gone]} for entity in current]
    return [entity for entity in remaining
            if entity["facts"] or entity["type"] != memory_recall.IMPORTED_TYPE or entity["name"] not in names]


def left_already(listed: set[tuple[str, str]], current: list[dict], retired: dict) -> set[tuple[str, str]]:
    said = {identity(entity["name"], fact)[1] for entity in current for fact in entity["facts"]}
    return {pair for pair in listed if identity(*pair)[1] not in said
            and (memory_evidence.of(retired, *pair) or FROM_A_FILE)["source"] == memory_evidence.IMPORTED}


def kept_facts(listed: set[tuple[str, str]], after: list[dict]) -> int:
    said = {identity(entity["name"], fact)[1] for entity in after if entity["type"] == memory_recall.IMPORTED_TYPE
            for fact in entity["facts"]}
    return sum(identity(*pair)[1] in said for pair in listed)


def take_out_facts(call, unfinished: dict) -> int:
    with memory_facts.edits_lock, memory_facts.extraction_paused():
        records, retired = memory_evidence.readable_books()
        memory_text.finish_pending(call)
        current, relations = memory_text.current_graph(call)
        listed = {(name, fact) for name, fact in unfinished["facts"]}
        held = {(entity["name"], fact) for entity in current for fact in entity["facts"]}
        found = {pair for pair in listed & held if is_only_the_files(memory_evidence.of(records, *pair), unfinished)}
        gone = sorted(found | left_already(listed, current, retired))
        target = without_the_import(current, found, {name for name, _ in listed})
        change_memory(call, current, target, relations, {"import_undone": unfinished["ids"]})
        memory_versions.take_out(gone)
        memory_evidence.forget(gone)
        memory_doubts.forget(gone)
    log.info("persona: took %d imported fact(s) out of the memory", len(found))
    return kept_facts(listed, target)


def finish_unfinished(call) -> int:
    with persona_state.lock:
        state = persona_state.stored()
        kept, waiting = 0, state["unfinished"]
        while waiting:
            kept += take_out_facts(call, waiting[0])
            waiting = waiting[1:]
            persona_state.write(state["imports"], waiting)
        return kept


def finish_loop(call, stop: threading.Event | None = None) -> None:
    stop = stop or threading.Event()
    while not stop.is_set():
        try:
            finish_unfinished(call)
        except (*STORE_TROUBLE, memory_text.PartlySaved, persona_state.UnreadableState, memory_evidence.UnreadableEvidence,
                ApiError) as error:
            log.warning("persona: an import still has facts to take out of the memory: %s", error)
        except Exception:
            log.exception("persona: taking an import's facts out of the memory failed")
        stop.wait(RETRY_SECONDS)


def finished_or_waiting(call) -> dict:
    try:
        kept = finish_unfinished(call)
    except memory_evidence.UnreadableEvidence as error:
        log.error("persona: the imported facts stay for now: %s", error)
        return {"memory_waiting": True, "warning": SOURCES_UNREADABLE}
    except (*STORE_TROUBLE, memory_text.PartlySaved, ApiError) as error:
        log.warning("persona: the imported facts wait for the memory store: %s", error)
        return {"memory_waiting": True, "warning": MEMORY_WAITS}
    return {"warning": KEPT_AS_YOURS.format(count=kept, facts=counted(kept))} if kept else {}


def undone(call, import_id: str) -> dict:
    with persona_state.lock:
        state = persona_state.stored()
        imports = state["imports"]
        if not imports:
            raise ApiError(409, NOTHING_TO_UNDO)
        newest = imports[-1]
        if import_id != newest["id"]:
            raise ApiError(409, NOT_THE_NEWEST)
        to_take_out = [{"ids": [newest["id"]], "facts": newest["facts"]}] if newest["facts"] else []
        persona_state.write(imports[:-1], [*state["unfinished"], *to_take_out])
        return {"undone": listed_import(newest), **finished_or_waiting(call), **listed()}


def memory_forgotten(call) -> dict:
    with persona_state.lock:
        state = persona_state.stored()
        imports = state["imports"]
        facts = [pair for item in imports for pair in item["facts"]]
        if facts:
            persona_state.write([{**item, "facts": []} for item in imports],
                                [*state["unfinished"], {"ids": [item["id"] for item in imports], "facts": facts}])
        return {"asked": len(facts), **finished_or_waiting(call), **listed()}


def listed_import(item: dict) -> dict:
    return {"id": item["id"], "from": item["from"], "time": item["time"], "persona": item["persona"],
            "settings": sorted(item["settings"]), "facts": len(item["facts"])}


def listed() -> dict:
    state = persona_state.stored()
    return {"imports": [listed_import(item) for item in reversed(state["imports"])], "memory_waiting": bool(state["unfinished"])}


def exact_body(body, fields: dict) -> dict:
    fits = isinstance(body, dict) and set(body) <= set(fields) and all(
        isinstance(body.get(name, default), type(default)) for name, default in fields.items())
    if not fits:
        raise ApiError(400, BAD_REQUEST.format(fields=", ".join(fields)))
    return {**fields, **body}


def export_step(call, body) -> dict:
    return persona_export.exported(call, exact_body(body, {"memory": False})["memory"])


def preview_step(call, body) -> dict:
    asked = exact_body(body, {"file": {}, "memory": False})
    return previewed(call, asked["file"], asked["memory"])


def import_step(call, body) -> dict:
    asked = exact_body(body, {"file": {}, "memory": False, "preview": ""})
    return applied(call, asked["file"], asked["memory"], asked["preview"])


def undo_step(call, body) -> dict:
    return undone(call, exact_body(body, {"id": ""})["id"])


def forget_memory_step(call, body) -> dict:
    exact_body(body, {})
    return memory_forgotten(call)


STEPS = {"export": export_step, "preview": preview_step, "import": import_step, "undo": undo_step,
         "forget-memory": forget_memory_step}


def answer(method: str, rest: list[str], body, call) -> tuple[int, dict]:
    try:
        if method == "GET" and not rest:
            return 200, listed()
        if method == "POST" and len(rest) == 1 and rest[0] in STEPS:
            return 200, STEPS[rest[0]](call, body)
    except (persona_state.UnreadableState, memory_evidence.UnreadableEvidence) as error:
        log.error("persona: %s", error)
        raise ApiError(503, UNREADABLE) from error
    except (*STORE_TROUBLE, memory_text.PartlySaved) as error:
        log.warning("persona: a request failed: %s", error)
        raise ApiError(503, MEMORY_DOWN) from error
    return NOT_FOUND
