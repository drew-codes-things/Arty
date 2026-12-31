import copy
import json
import os
import sys
import tempfile
import time
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_answers_only import calls, hub_tool  # noqa: E402
from test_stream_stop import ScriptedEngine, streamed_content  # noqa: E402

import agent_loop  # noqa: E402
import announcements  # noqa: E402
import app_actions  # noqa: E402
import archive  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import calendar_feed  # noqa: E402
import connections  # noqa: E402
import desktop_look  # noqa: E402
import follow_ups  # noqa: E402
import held_actions  # noqa: E402
import media  # noqa: E402
import memory_facts  # noqa: E402
import notify  # noqa: E402
import personal  # noqa: E402
import revision_plan  # noqa: E402
import scheduler  # noqa: E402
import server_alerts  # noqa: E402
import store  # noqa: E402
import style  # noqa: E402
import tryout_places  # noqa: E402
import tryouts  # noqa: E402
import turn_limits  # noqa: E402

EMAIL, GMAIL, RESTART, SEARCH = "email_send", "workspace__gmail_send", "homelab__restart_guest", "research__web_search"
ADD_FACT, CREATE_FACT = "memory__add_observations", "memory__create_entities"
BRAND_NEW = "garden__water_beds"
NATIVE_OFFERED = ("note_save", "list_add", "deadline_add", "card_add", "calendar_add", "schedule_task", "start_background_task",
                  "notify_user", "make_document", "note_search", "list_scheduled", "recall_conversations", "email_send",
                  "calendar_events", "note_delete")
HUB_OFFERED = (GMAIL, RESTART, SEARCH, ADD_FACT, CREATE_FACT, BRAND_NEW)
LIVE_GRAPH = {"entities": [{"name": "Robin", "entityType": "person", "observations": ["Likes lighthouses"]}], "relations": []}
JOB_WAIT_SECONDS = 10
TEST_ID = "check-one"
STATE_CONSTANTS = ((app_actions, "STATE_FILE"), (calendar_feed, "REMINDED_FILE"), (desktop_look, "STATE_FILE"),
                   (follow_ups, "STATE_FILE"), (held_actions, "STATE_FILE"), (revision_plan, "OFFERS_FILE"),
                   (server_alerts, "STATE_FILE"), (style, "STYLE_FILE"))


def in_test(mark):
    return turn_limits.for_turn(turn_limits.Limits(test=mark))


def files_under(folder: Path) -> dict:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


class TryoutTurns(ScriptedEngine):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.folder / "state"
        self.state.mkdir()
        self.enterContext(unittest.mock.patch.object(store, "DB_FILE", str(self.state / "arty.db")))
        self.enterContext(unittest.mock.patch.object(media, "FILES_DIR", self.folder / "files"))
        self.enterContext(unittest.mock.patch.object(memory_facts, "LEARNED_LOG", self.state / "learned.jsonl"))
        for module, constant in STATE_CONSTANTS:
            path = self.state / f"{module.__name__}.json"
            self.enterContext(unittest.mock.patch.object(module, constant, path))
        self.enterContext(unittest.mock.patch.dict(os.environ, {
            "MEMORY_VERSIONS_FILE": str(self.state / "versions.jsonl"), "MEMORY_EVIDENCE_FILE": str(self.state / "evidence.json"),
            "MEMORY_DOUBTS_FILE": str(self.state / "doubts.json"), "MEMORY_FACT_IDS_FILE": str(self.state / "fact-ids.json"), "PERSON_MEMORY_FILE": str(self.state / "person.json"),
            "RECALL_LEFT_OUT_FILE": str(self.state / "left-out.json"), "TURN_SOURCES_FILE": str(self.state / "turn-sources.json")}))
        (self.state / "turn-sources.json").write_text("{}")
        super().setUp()
        self.graph, self.sent = copy.deepcopy(LIVE_GRAPH), []
        self.model.reply, self.model.piece_size = "All right.", 64
        self.conversations = self.folder / "conversations"
        self.conversations.mkdir()
        config = connections.load_config()
        self.config = {**config, "conversations_dir": str(self.conversations), "tool_groups": {}, "auto_memory": False,
                       "always_tools": [*config.get("always_tools", []), *NATIVE_OFFERED, *HUB_OFFERED], "undo_window": False, "hidden_tools": []}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(self.config)))
        self.enterContext(unittest.mock.patch.object(connections.hub, "tools", [hub_tool(name) for name in HUB_OFFERED]))
        self.enterContext(unittest.mock.patch.object(connections.hub, "routes", {
            name: f"{connections.HUB_URL}/{name.replace('__', '/', 1)}" for name in HUB_OFFERED}))
        self.enterContext(unittest.mock.patch.object(brain, "archive_turn", archive.archive_turn))
        self.enterContext(unittest.mock.patch.object(brain, "extract_memories", memory_facts.extract_memories))
        real_json = connections.plain_json

        def answered(url, body=None, headers=None, timeout=600):
            if not url.startswith(connections.HUB_URL):
                return real_json(url, body, headers, timeout)
            route = url.removeprefix(connections.HUB_URL)
            if route.startswith("/memory/"):
                return self.live_memory(route.removeprefix("/memory/"), body or {})
            self.sent.append((route, body))
            return "Done."
        self.enterContext(unittest.mock.patch.object(connections, "plain_json", side_effect=answered))
        self.pinged = []
        self.enterContext(unittest.mock.patch.object(notify, "listeners", [self.pinged_with, announcements.record_announcement]))
        self.enterContext(unittest.mock.patch.object(agent_loop.app_actions, "is_offered", return_value=True))
        self.bodies = []
        real_reply = agent_loop.model_reply

        def recorded_reply(body, *rest, **named):
            self.bodies.append(body)
            return real_reply(body, *rest, **named)
        self.enterContext(unittest.mock.patch.object(agent_loop, "model_reply", side_effect=recorded_reply))
        self.addCleanup(isolated_state.wait_for_the_late_saving)

    def pinged_with(self, title, message, *_):
        self.pinged.append((title, message))

    def live_memory(self, route, body):
        if route == "read_graph":
            return copy.deepcopy(self.graph)
        self.sent.append((f"/memory/{route}", body))
        if route == "create_entities":
            self.graph["entities"] += copy.deepcopy(body["entities"])
        if route == "add_observations":
            for added in body["observations"]:
                next(entity for entity in self.graph["entities"] if entity["name"] == added["entityName"])["observations"] += added["contents"]
        return "Done."

    def live_snapshot(self) -> dict:
        with store.connect() as connection:
            tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
            rows = {table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table}")] for table in tables}
        kept = {name: data for name, data in files_under(self.folder).items()
                if not name.startswith(("state/arty.db", f"state/{tryout_places.FOLDER}/"))}
        return {"rows": rows, "files": kept, "memory": copy.deepcopy(self.graph)}

    def post(self, path, body, headers=None):
        status, answer = self.request("POST", path, body=body, headers=headers)
        return status, json.loads(answer)

    def chat(self, text, script=(), stream=False, headers=None, status=200, messages=None, **fields):
        self.model.script = list(script)
        self.bodies.clear()
        body = {"messages": messages or [{"role": "user", "content": text}], "stream": stream, **fields}
        got, answer = self.request("POST", "/v1/chat/completions", body=body, headers=headers)
        self.assertEqual(got, status, answer)
        if status != 200:
            return json.loads(answer)["error"]["message"]
        return streamed_content(answer) if stream else json.loads(answer)["choices"][0]["message"]["content"]

    def job(self, text, script=(), **fields):
        self.model.script = list(script)
        status, body = self.post("/v1/chat/jobs", {"messages": [{"role": "user", "content": text}], **fields})
        self.assertEqual(status, 202, body)
        until = time.monotonic() + JOB_WAIT_SECONDS
        while time.monotonic() < until:
            job = json.loads(self.request("GET", f"/v1/chat/jobs/{body['id']}")[1])
            if job["status"] != "running":
                return job
            time.sleep(0.02)
        raise AssertionError("the chat job never finished")

    def tool_results(self):
        found = [[message["content"] for message in body["messages"] if message["role"] == "tool"] for body in self.bodies]
        return next((results for results in reversed(found) if results), [])

    def seen(self, test_id=TEST_ID):
        status, body = self.request("GET", f"/v1/tests/{test_id}")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def titles(self, kind, test_id=TEST_ID):
        return [item["title"] for item in self.seen(test_id)["items"] if item["kind"] == kind]

    def mark(self, test_id=TEST_ID):
        return tryouts.mark_of(test_id)

    def clear(self, test_id=TEST_ID, status=200, headers=None):
        got, body = self.request("DELETE", f"/v1/tests/{test_id}", headers=headers)
        self.assertEqual(got, status, body)
        return json.loads(body)

    def tick(self, at=None):
        with unittest.mock.patch.object(scheduler, "start_background", side_effect=lambda work, name, *args: work(*args)):
            tryouts.tick(at or datetime.now())

    def work(self):
        while tryouts.worker_step():
            pass


__all__ = ["ADD_FACT", "BRAND_NEW", "CREATE_FACT", "EMAIL", "GMAIL", "RESTART", "SEARCH", "TEST_ID", "TryoutTurns", "background_tasks", "calls",
           "in_test", "personal"]
