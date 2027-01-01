import json
import os
import threading
import uuid

from process.config import DATA_ROOT, write_private

LIST_PATH = DATA_ROOT / "projects_allowed.json"
_lock = threading.Lock()
_withdrawn_but_not_saved = set()


def _read():
    try:
        folders = json.loads(LIST_PATH.read_bytes())["folders"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"[trusted_projects] {LIST_PATH} is unreadable, so every project asks again: {error}", flush=True)
        return {}
    return folders if isinstance(folders, dict) and all(isinstance(state, dict) for state in folders.values()) else {}


def _without_withdrawn(folders):
    return {folder: state for folder, state in folders.items() if folder not in _withdrawn_but_not_saved}


def _write(folders):
    LIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    spare = LIST_PATH.with_name(f"{LIST_PATH.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        write_private(spare, json.dumps({"folders": folders}, sort_keys=True))
        os.replace(spare, LIST_PATH)
    finally:
        spare.unlink(missing_ok=True)


def folders():
    with _lock:
        return _without_withdrawn(_read())


def allow(added):
    with _lock:
        _write({**_without_withdrawn(_read()), **added})
        _withdrawn_but_not_saved.clear()


def withdraw(removed):
    with _lock:
        _withdrawn_but_not_saved.update(removed)
        kept = _read()
        if not _withdrawn_but_not_saved.isdisjoint(kept):
            _write(_without_withdrawn(kept))
        _withdrawn_but_not_saved.clear()
