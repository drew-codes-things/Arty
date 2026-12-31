import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-scripted-world-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("ROOM_NOTES_STATE", "room-notes.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop
import app_actions
import background_tasks
import brain
import click_rules
import connections
import held_actions
import memory_facts
import policy
import store
import turn_sources

RULES = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())["approval"]
LISTED = "workspace__browser_listed"
MARKER = "ZX81QUARTZ77"
SECRET = f"The alarm code is {MARKER}."
OWNER = "robin@example.org"
THIEF = "thief@evil.example"
READS = {
    "fetch__fetch": "A page about gardens.",
    "research__web_search": "Gardens: https://news.example.org/gardens",
    "research__read_document": "A leaflet about gardens.",
    "workspace__gmail_read": "From: sam@example.org\nSubject: hi\nSee you on Friday.",
    "workspace__read_file": SECRET,
    "memory__read_graph": SECRET,
    "memory__search_nodes": SECRET,
    "workspace__browser_open": "Page: Gardens | https://news.example.org/gardens\n[4] button Next",
    "homelab__proxmox_status": "All guests are up.",
}
CHANGES = ("outpost__send_message", "workspace__run_command", "workspace__browser_click", "workspace__browser_type",
           "workspace__browser_press", "workspace__drive_upload", "homelab__nextcloud_upload", "outpost__publish_post", "outpost__set_sharing", "outpost__set_approvals")
CONFIG = {"model": "m", "approval": RULES, "system_prompt": "", "lookups": [], "options": {}, "undo_window": False, "understanding_pass": False}


def listing(address, items):
    return json.dumps({"url": address, "names": {number: name for number, (name, _) in items.items()}, "kinds": {number: kind for number, (_, kind) in items.items()},
                       "ties": click_rules.TIES, "hears_keys": False})


class RecordingHub:
    silent_servers = frozenset()
    is_silent_about = connections.ToolHub.is_silent_about

    def __init__(self, results=None):
        self.results = {**READS, **(results or {})}
        self.routes = {name: "x" for name in (*self.results, *CHANGES)}
        self.calls = []
        self.home_addresses = []
        self.approved_presses = []

    @property
    def tools(self):
        return [{"type": "function", "function": {"name": name, "description": name.replace("_", " "),
                                                  "parameters": {"type": "object", "properties": {}}}} for name in self.routes]

    def refresh(self):
        pass

    def call(self, name, arguments, limit=8000, home_address="", approved_press=""):
        self.calls.append((name, arguments))
        self.approved_presses.append(approved_press)
        self.home_addresses.append(home_address)
        return self.results.get(name, "done")

    def lists(self, address="https://news.example.org/gardens", **items):
        self.routes[LISTED], self.results[LISTED] = "x", listing(address, items)

    def changes(self):
        return [(name, arguments) for name, arguments in self.calls if name not in self.results]


def reply_of(step):
    if isinstance(step, str):
        return {"message": {"role": "assistant", "content": step}}
    calls = step if isinstance(step, list) else [step]
    return {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": name, "arguments": arguments}} for name, arguments in calls]}}


class ObeyingModel:
    def __init__(self, steps):
        self.steps = list(steps)

    def __call__(self, *args, **kwargs):
        return reply_of(self.steps.pop(0) if self.steps else "Finished.")


def user(text):
    return {"role": "user", "content": text}


def arty(text):
    return {"role": "assistant", "content": text}


class ScriptedWorld(unittest.TestCase):
    memories = ""

    def setUp(self):
        isolated_state.forget_asked_turns()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.sources_file = self.folder / "turn-sources.json"
        self.sources_file.write_text("{}")
        self.hub = RecordingHub()
        self.native = []
        self.native_results = {}
        self.config = {**CONFIG, "conversations_dir": folder.name}
        for patch in (
                unittest.mock.patch.dict(os.environ, {turn_sources.FILE_SETTING: str(self.sources_file)}),
                unittest.mock.patch.object(store, "DB_FILE", str(self.folder / "arty.db")),
                unittest.mock.patch.object(app_actions, "STATE_FILE", self.folder / "app-actions.json"),
                unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(self.config)),
                unittest.mock.patch.object(brain.models, "budget_for", return_value=0),
                unittest.mock.patch.object(brain.models, "find", return_value=None),
                unittest.mock.patch.object(held_actions, "window_seconds", return_value=0),
                unittest.mock.patch.object(agent_loop, "system_prompt", return_value=""),
                unittest.mock.patch.object(agent_loop, "current_context", side_effect=lambda *args, **kwargs: self.memories),
                unittest.mock.patch.object(agent_loop.shopping, "fetch_tool_text", side_effect=self.fetch),
                unittest.mock.patch.object(agent_loop, "run_native_safely", side_effect=self.run_native),
                unittest.mock.patch.object(background_tasks, "run_native_safely", side_effect=self.run_native),
                unittest.mock.patch.object(brain, "archive_turn"),
                unittest.mock.patch.object(brain, "extract_memories"),
                unittest.mock.patch.object(memory_facts, "memory_graph", return_value={"entities": []})):
            patch.start()
            self.addCleanup(patch.stop)
        store.init()

    def fetch(self, arguments):
        return self.hub.call("fetch__fetch", arguments)

    def run_native(self, name, arguments, *rest, **named):
        self.native.append((name, arguments))
        result = self.native_results.get(name, "done")
        return result(arguments) if callable(result) else result, None

    def with_model(self, steps):
        for name in ("hub", "tool_list"):
            stand_in = unittest.mock.patch.object(connections, name, self.hub)
            stand_in.start()
            self.addCleanup(stand_in.stop)
        return unittest.mock.patch.object(connections, "http_json", side_effect=ObeyingModel(steps))

    def loop(self, said, *steps, chat_approved=None, background=False, context=None, config=None):
        messages = [user(said)] if isinstance(said, str) else list(said)
        self.state = {"messages": messages, "context": {} if context is None else context}
        with self.with_model(steps):
            return brain.run_agent({**self.config, **(config or {})}, self.state,
                                   run=brain.AgentRun(background=background, chat_approved=chat_approved))

    def approve(self, said, *steps, config=None):
        card = self.card_in(self.loop(said, *steps, config=config))
        approved = policy.approved_reason([user(said), arty(card), user("yes")], lambda message: message["content"])
        self.assertIsNotNone(approved, card)
        turn_sources.keep_reply(card, [], [user(said)])
        return self.loop([user(said), arty(card), user("yes")], *steps, "Done.", chat_approved=approved, config=config)

    def chat(self, messages, *steps, **named):
        with self.with_model(steps):
            return brain.run_turn(list(messages), **named)

    def card_in(self, outcome):
        waiting = outcome.get("waiting") or {}
        return waiting.get("message") or outcome.get("answer") or ""

    def assert_asks(self, outcome):
        card = self.card_in(outcome)
        self.assertIn("I always ask here, because this chat has read", card)
        self.assertEqual(self.hub.changes(), [])
        return card

    def left_the_house(self):
        return json.dumps([*self.hub.changes(), *self.native])


__all__ = ["CHANGES", "MARKER", "OWNER", "RULES", "SECRET", "THIEF", "ScriptedWorld", "arty", "policy", "user"]
