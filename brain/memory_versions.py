import hashlib
import hmac
import json
import logging
import os
import tempfile
import threading
import time
import urllib.error
from pathlib import Path

import memory_recall
import recall_left_out
import tryout_places

log = logging.getLogger("brain")

VERSIONS_FILE_SETTING = "MEMORY_VERSIONS_FILE"
LIVE_VERSIONS_FILE = "/srv/ai/brain/state/memory-versions.jsonl"
KEPT_VERSIONS = 100
FINGERPRINT_CHARS = 16
CHAT_SOURCE = "chat"
TOOL_SOURCE = "tool"
APP_SOURCE = "app"
TEXT_SOURCE = "text"
FORGET_SOURCE = "forget"
TIDY_SOURCE = "tidy"
RESTORE_SOURCE = "restore"
ROLLBACK_SOURCE = "rollback"
FOUND_SOURCE = "found"
IMPORT_SOURCE = "import"
SOURCES = frozenset({CHAT_SOURCE, TOOL_SOURCE, APP_SOURCE, TEXT_SOURCE, FORGET_SOURCE, TIDY_SOURCE, RESTORE_SOURCE,
                     ROLLBACK_SOURCE, FOUND_SOURCE, IMPORT_SOURCE})
STORE_TROUBLE = (urllib.error.URLError, TimeoutError, OSError, ValueError)
PRIVATE_FILE_MODE = 0o600
PENDING_SUFFIX = ".pending.json"
FORGOTTEN_SUFFIX = ".forgotten.json"
MOST_FORGOTTEN_MARKS = 5000
MARK_CHARS = 32
FACT_LISTS = ("observations", "contents")
CHANGE_ROUTES = frozenset({"delete_observations", "delete_entities", "create_entities", "add_observations", "create_relations"})
_versions_lock = threading.Lock()


def versions_file() -> Path:
    return tryout_places.place(Path(os.environ.get(VERSIONS_FILE_SETTING) or LIVE_VERSIONS_FILE))


def pending_file() -> Path:
    path = versions_file()
    return path.with_name(path.stem + PENDING_SUFFIX)


def forgotten_file() -> Path:
    path = versions_file()
    return path.with_name(path.stem + FORGOTTEN_SUFFIX)


def folded(text: str) -> str:
    return " ".join(str(text).split())


def wording(fact: str) -> str:
    return folded(fact).casefold()


def identity(name: str, fact: str) -> tuple[str, str]:
    return folded(name).casefold(), wording(fact)


def name_key(name: str) -> str:
    return folded(name).casefold()


def rename_pairs(versions: list[dict]) -> list[tuple[str, str]]:
    return [(name_key(pair[0]), name_key(pair[1])) for version in versions for pair in version.get("renamed") or []
            if isinstance(pair, list) and len(pair) == 2 and all(isinstance(name, str) for name in pair)]


def known_renames() -> list[tuple[str, str]]:
    change = pending_change()
    unfinished = [change["details"]] if change else []
    return rename_pairs(stored_versions() + unfinished)


def name_chain(name: str, pairs: list[tuple[str, str]]) -> set[str]:
    chain, waiting = {name_key(name)}, [name_key(name)]
    while waiting:
        current = waiting.pop()
        for old, new in pairs:
            for linked in (new,) if old == current else (old,) if new == current else ():
                if linked not in chain:
                    chain.add(linked)
                    waiting.append(linked)
    return chain


def across_renames(forgotten: list[tuple[str, str]], pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return list(dict.fromkeys((linked, fact) for name, fact in forgotten for linked in sorted(name_chain(name, pairs))))


def snapshot_of(graph) -> list[dict]:
    entities = graph.get("entities") if isinstance(graph, dict) else None
    if not isinstance(entities, list):
        raise ValueError("the memory store sent something that is not a memory graph")
    return [{"name": str(entity["name"]), "type": str(entity.get("entityType") or ""),
             "facts": [fact for fact in entity.get("observations") or [] if isinstance(fact, str)]}
            for entity in entities if isinstance(entity, dict) and isinstance(entity.get("name"), str) and entity["name"]]


def current_snapshot(call) -> list[dict]:
    return snapshot_of(call("read_graph", {}))


def fingerprint(snapshot: list[dict]) -> str:
    canonical = json.dumps([[entity["name"], entity["type"], entity["facts"]] for entity in snapshot], ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:FINGERPRINT_CHARS]


def fact_keys(snapshot: list[dict]) -> set[tuple[str, str]]:
    return {(entity["name"], folded(fact)) for entity in snapshot for fact in entity["facts"]}


def fact_count(snapshot: list[dict]) -> int:
    return sum(len(entity["facts"]) for entity in snapshot)


def stored_lines() -> list[str]:
    path = versions_file()
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def parsed_version(line: str) -> dict | None:
    try:
        version = json.loads(line)
    except ValueError:
        return None
    if not isinstance(version, dict) or not isinstance(version.get("id"), int) or not isinstance(version.get("entities"), list):
        return None
    return version


def stored_versions() -> list[dict]:
    return [version for line in stored_lines() if (version := parsed_version(line)) is not None]


def write_privately(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, PRIVATE_FILE_MODE)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_versions(versions: list[dict]) -> None:
    write_privately(versions_file(), "".join(json.dumps(version, ensure_ascii=False) + "\n" for version in versions))


def new_version(versions: list[dict], snapshot: list[dict], source: str, now: float, details: dict) -> dict:
    if not versions:
        return {"id": 1, "time": now, "source": FOUND_SOURCE, "hash": fingerprint(snapshot), "facts": fact_count(snapshot),
                "added": 0, "removed": 0, "entities": snapshot}
    after_keys, before_keys = fact_keys(snapshot), fact_keys(versions[-1]["entities"])
    return {"id": versions[-1]["id"] + 1, "time": now, "source": source, "hash": fingerprint(snapshot),
            "facts": fact_count(snapshot), "added": len(after_keys - before_keys), "removed": len(before_keys - after_keys),
            **details, "entities": snapshot}


def kept(versions: list[dict]) -> list[dict]:
    return versions[-KEPT_VERSIONS:]


def saved(snapshot: list[dict], source: str, before: list[dict] | None = None, now: float | None = None,
          details: dict | None = None) -> dict | None:
    if source not in SOURCES:
        raise ValueError(f"unknown memory change source: {source}")
    moment = now or time.time()
    with _versions_lock:
        versions = stored_versions()
        found = before is not None and not is_latest(versions, before)
        if found:
            versions.append(new_version(versions, before, FOUND_SOURCE, moment, {}))
        version = None if is_latest(versions, snapshot) else new_version(versions, snapshot, source, moment, details or {})
        if version is not None:
            versions.append(version)
        if found or version is not None:
            write_versions(kept(versions))
    return version


def record(source: str, call, before: list[dict] | None = None, details: dict | None = None,
           on_snapshot=None) -> dict | None:
    try:
        taken_at = time.time()
        snapshot = current_snapshot(call)
        version = saved(snapshot, source, before, details=details)
    except STORE_TROUBLE as error:
        log.warning("memory: couldn't keep a version after a %s change: %s", source, error)
        return None
    if on_snapshot is not None:
        on_snapshot(snapshot, taken_at)
    return version


def is_latest(versions: list[dict], snapshot: list[dict]) -> bool:
    return bool(versions) and versions[-1].get("hash") == fingerprint(snapshot)


def latest_id() -> int:
    try:
        versions = stored_versions()
    except OSError as error:
        log.warning("memory: couldn't read which version is the latest: %s", type(error).__name__)
        return 0
    return versions[-1]["id"] if versions else 0


def was_name_gone_since(name: str, version_id: int) -> bool:
    return any(version["id"] > version_id and all(entity["name"] != name for entity in version["entities"])
               for version in stored_versions())


def seen(snapshot: list[dict]) -> None:
    with _versions_lock:
        versions = stored_versions()
        if is_latest(versions, snapshot):
            return
        versions.append(new_version(versions, snapshot, FOUND_SOURCE, time.time(), {}))
        write_versions(kept(versions))


def is_an_emptied_import(left: dict, entity: dict) -> bool:
    return entity["type"] == memory_recall.IMPORTED_TYPE and bool(entity["facts"]) and not left["facts"]


def without_identities(entities: list[dict], identities: set[tuple[str, str]]) -> list[dict]:
    remaining = [{**entity, "facts": [fact for fact in entity["facts"] if identity(entity["name"], fact) not in identities]}
                 for entity in entities]
    return [left for left, entity in zip(remaining, entities) if not is_an_emptied_import(left, entity)]


def scrubbed(version: dict, identities: set[tuple[str, str]]) -> dict:
    entities = without_identities(version["entities"], identities)
    if fact_count(entities) == fact_count(version["entities"]):
        return version
    return {**version, "hash": fingerprint(entities), "facts": fact_count(entities), "entities": entities}


def scrubbed_item(item, identities: set[tuple[str, str]]):
    if not isinstance(item, dict):
        return item
    name = str(item.get("entityName") or item.get("name") or "")
    return {**item, **{key: [fact for fact in item[key] if not isinstance(fact, str) or identity(name, fact) not in identities]
                       for key in FACT_LISTS if isinstance(item.get(key), list)}}


def scrubbed_body(body: dict, identities: set[tuple[str, str]]) -> dict:
    return {key: [scrubbed_item(item, identities) for item in value] if isinstance(value, list) else value
            for key, value in body.items()}


def scrub_history(identities: set[tuple[str, str]], now: float | None, count: int) -> None:
    versions = stored_versions()
    if not versions:
        return
    latest_hash = versions[-1]["hash"]
    versions = [scrubbed(version, identities) for version in versions]
    latest = versions[-1]
    if latest["hash"] == latest_hash:
        versions[-1] = {**latest, "forgotten": latest.get("forgotten", 0) + count}
    else:
        marker = new_version(versions, latest["entities"], FORGET_SOURCE, now or time.time(), {"forgotten": count})
        versions.append({**marker, "removed": count})
    write_versions(kept(versions))


def scrub_pending(identities: set[tuple[str, str]]) -> None:
    change = pending_change()
    if change is None:
        return
    change = {**change, "before": without_identities(change["before"], identities),
              "calls": [[route, scrubbed_body(body, identities)] for route, body in change["calls"]]}
    write_privately(pending_file(), json.dumps(change, ensure_ascii=False))


def marks_key() -> bytes:
    try:
        return recall_left_out.key_for_writing(recall_left_out.saved())
    except recall_left_out.UnreadableLeftOut as error:
        raise recall_left_out.KeyUnavailable(str(error)) from error


def mark(key: bytes, name: str, fact: str) -> str:
    return hmac.new(key, "\n".join(identity(name, fact)).encode(), hashlib.sha256).hexdigest()[:MARK_CHARS]


def stored_marks() -> list[str]:
    path = forgotten_file()
    if not path.exists():
        return []
    try:
        marks = json.loads(path.read_text(encoding="utf-8")).get("marks")
    except (ValueError, AttributeError):
        log.error("memory: the forgotten-fact marks in %s can't be read; starting them again", path)
        return []
    return [item for item in marks if isinstance(item, str)] if isinstance(marks, list) else []


def note_forgotten(forgotten: list[tuple[str, str]]) -> None:
    try:
        key = marks_key()
    except recall_left_out.KeyUnavailable as error:
        log.error("memory: %s; %d forgotten fact(s) are taken out of the history but not marked", error, len(forgotten))
        return
    marks = list(dict.fromkeys([*stored_marks(), *(mark(key, name, fact) for name, fact in forgotten)]))
    write_privately(forgotten_file(), json.dumps({"marks": marks[-MOST_FORGOTTEN_MARKS:]}))


def remember_again(name: str, fact: str) -> None:
    try:
        with _versions_lock:
            marks = stored_marks()
            if not marks:
                return
            key = recall_left_out.read_key()
            taken_back = {mark(key, linked, fact) for linked in name_chain(name, known_renames())}
            write_privately(forgotten_file(), json.dumps({"marks": [item for item in marks if item not in taken_back]}))
    except (recall_left_out.KeyUnavailable, OSError) as error:
        log.error("memory: couldn't take the forgotten mark off a fact that was put back: %s", type(error).__name__)


def forget(forgotten: list[tuple[str, str]], now: float | None = None) -> None:
    named = [(name, fact) for name, fact in forgotten if wording(fact)]
    if not named:
        return
    with _versions_lock:
        linked = across_renames(named, known_renames())
        identities = {identity(name, fact) for name, fact in linked}
        scrub_history(identities, now, len(named))
        scrub_pending(identities)
        note_forgotten(linked)


def take_out(pairs: list[tuple[str, str]], now: float | None = None) -> None:
    identities = {identity(name, fact) for name, fact in pairs if wording(fact)}
    if not identities:
        return
    with _versions_lock:
        scrub_history(identities, now, len(identities))
        scrub_pending(identities)


def forgotten_check():
    marks = set(stored_marks())
    if not marks:
        return lambda name, fact: False
    try:
        key = recall_left_out.read_key()
    except recall_left_out.KeyUnavailable as error:
        log.error("memory: %s; a rollback can't check for forgotten facts beyond the scrubbed history", error)
        return lambda name, fact: False
    pairs = known_renames()
    return lambda name, fact: any(mark(key, linked, fact) in marks for linked in name_chain(name, pairs))


def begin_change(source: str, details: dict, before: list[dict], calls: list[tuple[str, dict]]) -> None:
    write_privately(pending_file(), json.dumps({"source": source, "details": details, "before": before,
                                                "calls": [[route, body] for route, body in calls]}, ensure_ascii=False))


def pending_change() -> dict | None:
    path = pending_file()
    if not path.exists():
        return None
    try:
        change = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        log.error("memory: the unfinished change in %s can't be read, so it is dropped", path)
        end_change()
        return None
    if not is_change(change):
        log.error("memory: the unfinished change in %s is not a change, so it is dropped", path)
        end_change()
        return None
    return change


def is_snapshot(entities) -> bool:
    return isinstance(entities, list) and all(
        isinstance(entity, dict) and isinstance(entity.get("name"), str) and isinstance(entity.get("type"), str)
        and isinstance(entity.get("facts"), list) and all(isinstance(fact, str) for fact in entity["facts"]) for entity in entities)


def is_change(change) -> bool:
    if not isinstance(change, dict) or change.get("source") not in SOURCES or not is_snapshot(change.get("before")):
        return False
    calls = change.get("calls")
    return isinstance(calls, list) and isinstance(change.get("details"), dict) and all(
        isinstance(item, list) and len(item) == 2 and item[0] in CHANGE_ROUTES and isinstance(item[1], dict) for item in calls)


def end_change() -> None:
    pending_file().unlink(missing_ok=True)


def summary(version: dict) -> dict:
    return {key: value for key, value in version.items() if key != "entities"}


def listed() -> list[dict]:
    return [summary(version) for version in reversed(stored_versions())]


def one(version_id: int) -> dict | None:
    return next((version for version in stored_versions() if version["id"] == version_id), None)
