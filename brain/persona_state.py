import json
import logging
import os
import threading
from pathlib import Path

import memory_evidence
import memory_versions
import persona_settings

log = logging.getLogger("brain")

STATE_FILE_SETTING = "PERSONA_IMPORT_FILE"
IMPORTED_WORDS = "imported_words"
LIVE_STATE_FILE = "/srv/ai/brain/state/persona-import.json"
STYLE = "persona_style"
IMPORT_FIELDS = {"id": str, "from": str, "time": (int, float), "persona": str, "settings": dict, "facts": list}
UNFINISHED_FIELDS = {"ids": list, "facts": list}
lock = threading.RLock()


class UnreadableState(Exception):
    pass


def state_file() -> Path:
    return Path(os.environ.get(STATE_FILE_SETTING) or LIVE_STATE_FILE)


def has_fields(value, fields: dict) -> bool:
    return isinstance(value, dict) and all(isinstance(value.get(name), kind) for name, kind in fields.items())


def are_facts(facts: list) -> bool:
    return all(isinstance(pair, list) and len(pair) == 2 and all(isinstance(text, str) for text in pair) for pair in facts)


def is_state(state) -> bool:
    if not has_fields(state, {"imports": list, "unfinished": list}):
        return False
    return (all(has_fields(item, IMPORT_FIELDS) and are_facts(item["facts"]) for item in state["imports"])
            and all(has_fields(item, UNFINISHED_FIELDS) and are_facts(item["facts"]) for item in state["unfinished"]))


def stored() -> dict:
    path = state_file()
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"imports": [], "unfinished": []}
    except (OSError, ValueError) as error:
        raise UnreadableState(f"the persona import file {path} can't be read: {error}") from error
    if not is_state(state):
        raise UnreadableState(f"the persona import file {path} is not one Arty wrote")
    return state


def write(imports: list[dict], unfinished: list[dict] = ()) -> None:
    memory_versions.write_privately(state_file(), json.dumps({"imports": imports, "unfinished": list(unfinished)}, ensure_ascii=False))


def memory_may_hold_imports() -> bool:
    try:
        state, (records, _) = stored(), memory_evidence.readable_books()
    except (UnreadableState, memory_evidence.UnreadableEvidence) as error:
        log.error("%s, so what Arty remembers counts as someone else's words", error)
        return True
    has_import = any(item["facts"] for item in state["imports"]) or bool(state["unfinished"])
    return has_import or any(record["source"] == memory_evidence.IMPORTED for record in records.values())


def style_of(imports: list[dict]) -> str:
    return next((item["persona"] for item in reversed(imports) if item["persona"]), "")


def with_imports(config: dict, imports: list[dict]) -> dict:
    for item in imports:
        config = persona_settings.with_values(config, item["settings"])
    return {**config, STYLE: style_of(imports)}


def applied_to(config: dict) -> dict:
    try:
        return with_imports(config, stored()["imports"])
    except UnreadableState as error:
        log.error("%s, so Arty runs without any imported persona", error)
        return config
