import json
import logging
import os
import time
from pathlib import Path

import memory_versions
import tryout_places

log = logging.getLogger("brain")

FILE_SETTING = "SETTINGS_VERSIONS_FILE"
LIVE_FILE = "/srv/ai/brain/state/settings-versions.json"
KEPT_VERSIONS = 50
APP, UNDO, OUTSIDE = "app", "undo", "outside"
OUTSIDE_LABEL = "outside the apps"
UNREADABLE = "Arty's list of earlier settings can't be read, so nothing was changed"
SAVED_IN_THE_APPS = "saved_in_the_apps"
EMPTY = {"versions": [], "last": {}}


class UnreadableVersions(OSError):
    pass


def versions_file() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def book() -> dict:
    try:
        saved = json.loads(versions_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return EMPTY
    except (OSError, ValueError, RecursionError) as error:
        raise UnreadableVersions(f"{UNREADABLE} ({type(error).__name__})") from None
    if not is_book(saved):
        raise UnreadableVersions(UNREADABLE)
    return saved


def is_book(saved) -> bool:
    return (isinstance(saved, dict) and isinstance(saved.get("versions"), list) and isinstance(saved.get("last"), dict)
            and isinstance(saved.get(SAVED_IN_THE_APPS, []), list)
            and all(isinstance(version, dict) and isinstance(version.get("id"), int) and isinstance(version.get("changes"), list)
                    for version in saved["versions"]))


def was_saved_in_the_apps(setting: str) -> bool:
    saved = book()
    return setting in saved.get(SAVED_IN_THE_APPS, []) or any(
        version.get("source") != OUTSIDE and any(isinstance(change, dict) and change.get("setting") == setting for change in version["changes"])
        for version in saved["versions"])


def marked_as_saved(saved: dict, settings) -> dict:
    return {**saved, SAVED_IN_THE_APPS: sorted({*saved.get(SAVED_IN_THE_APPS, []), *settings})}


def write(saved: dict) -> None:
    memory_versions.write_privately(versions_file(), json.dumps(saved, ensure_ascii=False))


def noted(saved: dict, group: str, values: dict, changes: list[dict], who: str, source: str, undone: int | None = None) -> dict:
    last = {**saved["last"], group: values}
    if not changes:
        return {**saved, "last": last}
    latest = max((version["id"] for version in saved["versions"]), default=0)
    version = {"id": latest + 1, "time": time.time(), "who": who, "source": source, "group": group, "changes": changes}
    if undone is not None:
        version["undone"] = undone
    kept = {**saved, "versions": [*saved["versions"], version][-KEPT_VERSIONS:], "last": last}
    if source == OUTSIDE:
        return kept
    return marked_as_saved(kept, (change["setting"] for change in changes))


def one(saved: dict, version_id: int) -> dict | None:
    return next((version for version in saved["versions"] if version["id"] == version_id), None)
