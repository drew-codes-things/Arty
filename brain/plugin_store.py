import contextlib
import hashlib
import json
import os
import time

import plugin_calls
import plugin_permissions
import store

from plugin_names import is_plugin_tool, tool_name
from sandbox_rules import ToolPolicy

SCHEMA = """
CREATE TABLE IF NOT EXISTS plugins (
  name TEXT PRIMARY KEY, manifest TEXT NOT NULL, files TEXT NOT NULL, skills TEXT NOT NULL DEFAULT '[]', installed REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS plugin_requests (
  task_id INTEGER PRIMARY KEY, name TEXT NOT NULL, manifest TEXT NOT NULL, files TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plugin_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plugins_off (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS plugin_origins (task_id INTEGER PRIMARY KEY, name TEXT NOT NULL, origin TEXT NOT NULL);
"""
INSTALLED = """
SELECT plugins.*, name NOT IN (SELECT name FROM plugins_off) AS is_on,
  (SELECT origin FROM plugin_origins WHERE plugin_origins.name = plugins.name
     AND task_id NOT IN (SELECT task_id FROM plugin_requests)) AS origin
FROM plugins ORDER BY name
"""
SWITCH, ON, OFF = "plugins", "on", "off"
CALL_MARK = " (fingerprint {mark})"
CALL_MARK_CHARS = 16
READ_FILE_TOOL, SEARCH_MEMORY_TOOL = "workspace__read_file", "memory__search_nodes"
READS_LIKE = {plugin_permissions.FILES: READ_FILE_TOOL, plugin_permissions.MEMORY_READ: SEARCH_MEMORY_TOOL}


def has_a_database() -> bool:
    return os.path.exists(store.database())


@contextlib.contextmanager
def connected():
    with store.connect() as connection:
        connection.executescript(SCHEMA)
        yield connection


@contextlib.contextmanager
def writing():
    with store.write_lock, connected() as connection:
        yield connection


def is_on() -> bool:
    if not has_a_database():
        return False
    with connected() as connection:
        row = connection.execute("SELECT value FROM plugin_settings WHERE name = ?", (SWITCH,)).fetchone()
    return row is not None and row["value"] == ON


def switch(wanted: bool) -> None:
    with writing() as connection:
        connection.execute("INSERT OR REPLACE INTO plugin_settings (name, value) VALUES (?, ?)", (SWITCH, ON if wanted else OFF))
    if not wanted:
        plugin_calls.end()


def from_row(row) -> dict:
    manifest = json.loads(row["manifest"])
    return {"name": row["name"], "version": manifest["version"], "manifest": manifest, "files": json.loads(row["files"]),
            "permissions": plugin_permissions.checked(manifest["permissions"])}


def installed_from(row) -> dict:
    return {**from_row(row), "skills": json.loads(row["skills"]), "installed": row["installed"], "on": bool(row["is_on"]),
            "origin": row["origin"] or ""}


def listed() -> list[dict]:
    if not has_a_database():
        return []
    with connected() as connection:
        return [installed_from(row) for row in connection.execute(INSTALLED).fetchall()]


def in_use() -> list[dict]:
    return [plugin for plugin in listed() if plugin["on"]] if is_on() else []


def switch_one(name: str, wanted: bool) -> None:
    with writing() as connection:
        connection.execute("DELETE FROM plugins_off WHERE name = ?" if wanted else "INSERT OR IGNORE INTO plugins_off (name) VALUES (?)", (name,))
    if not wanted:
        plugin_calls.end(name)


def get(name: str) -> dict | None:
    return next((plugin for plugin in listed() if plugin["name"] == name), None)


def tool_named(name: str) -> tuple[dict, dict] | None:
    if not is_plugin_tool(name):
        return None
    return next(((plugin, tool) for plugin in in_use() for tool in plugin["manifest"]["tools"]
                 if tool_name(plugin["name"], tool["name"]) == name), None)


def content_of(name: str) -> str:
    found = tool_named(name)
    return found[0]["manifest"]["content_hash"] if found else ""


def call_mark(name: str, arguments) -> str:
    given = json.dumps([content_of(name), name, arguments], sort_keys=True)
    return CALL_MARK.format(mark=hashlib.sha256(given.encode()).hexdigest()[:CALL_MARK_CHARS])


def policy_of(name: str) -> ToolPolicy:
    found = tool_named(name)
    return plugin_permissions.policy_for(found[0]["permissions"]) if found else ToolPolicy()


def private_reads(name: str) -> list[str]:
    found = tool_named(name)
    return [tool for kind, tool in READS_LIKE.items() if found[0]["permissions"][kind]] if found else []


def keep_request(task_id: int, name: str, manifest: dict, files: dict, origin: str) -> None:
    with writing() as connection:
        connection.execute("INSERT INTO plugin_requests (task_id, name, manifest, files) VALUES (?, ?, ?, ?)",
                           (task_id, name, json.dumps(manifest), json.dumps(files)))
        connection.execute("INSERT INTO plugin_origins (task_id, name, origin) VALUES (?, ?, ?)", (task_id, name, origin))


def requests() -> list[dict]:
    with connected() as connection:
        rows = connection.execute("SELECT * FROM plugin_requests ORDER BY task_id").fetchall()
    return [{**from_row(row), "task_id": row["task_id"]} for row in rows]


def request(task_id: int) -> dict | None:
    return next((asked for asked in requests() if asked["task_id"] == task_id), None)


def drop_request(task_id: int) -> None:
    with writing() as connection:
        connection.execute("DELETE FROM plugin_requests WHERE task_id = ?", (task_id,))
        connection.execute("DELETE FROM plugin_origins WHERE task_id = ?", (task_id,))


def install(asked: dict, earlier_skills: list[int]) -> None:
    with writing() as connection:
        connection.execute("INSERT OR REPLACE INTO plugins (name, manifest, files, skills, installed) VALUES (?, ?, ?, ?, ?)",
                           (asked["name"], json.dumps(asked["manifest"]), json.dumps(asked["files"]), json.dumps(earlier_skills),
                            time.time()))
        connection.execute("DELETE FROM plugin_requests WHERE task_id = ?", (asked["task_id"],))
        connection.execute("DELETE FROM plugin_origins WHERE name = ? AND task_id != ?", (asked["name"], asked["task_id"]))


def note_skills(name: str, skills: list[int]) -> None:
    with writing() as connection:
        connection.execute("UPDATE plugins SET skills = ? WHERE name = ?", (json.dumps(skills), name))


def remove(name: str) -> None:
    with writing() as connection:
        for table in ("plugins", "plugins_off", "plugin_origins"):
            connection.execute(f"DELETE FROM {table} WHERE name = ?", (name,))
    plugin_calls.end(name)


def resting_skills() -> frozenset[int]:
    used = {plugin["name"] for plugin in in_use()}
    return frozenset(skill for plugin in listed() if plugin["name"] not in used for skill in plugin["skills"])
