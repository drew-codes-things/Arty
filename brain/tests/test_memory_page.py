import json
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_memory_edits import FakeMemory  # noqa: E402
from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import memory_edits  # noqa: E402
import memory_evidence  # noqa: E402
import memory_facts  # noqa: E402
from api_support import ApiError  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
OLD = [{"name": "Robin", "entityType": "person", "observations": ["Lives in Leeds", "Supports Leeds United"]},
       {"name": "Atlas", "entityType": "topic", "observations": ["The home server"]}]
MINUTE = 60


def store_answer(name, arguments):
    if name.endswith("create_entities"):
        return json.dumps(arguments.get("entities") or [])
    return json.dumps([{"entityName": item["entityName"], "addedObservations": item["contents"]}
                       for item in arguments.get("observations") or []])


class WithAJournal(unittest.TestCase):
    def setUp(self):
        self.learned = Path(tempfile.mkdtemp(prefix="arty-memory-page-")) / "learned.jsonl"
        patcher = unittest.mock.patch.object(memory_facts, "LEARNED_LOG", self.learned)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.memory = FakeMemory(OLD)

    def tool_write(self, name, arguments, result=None, now=None):
        memory_facts.note_tool_writes(name, arguments, store_answer(name, arguments) if result is None else result, now)
        route = name.split("__", 1)[1]
        self.memory(route, arguments)

    def facts_of(self, name):
        return next((entity["observations"] for entity in self.memory.entities if entity["name"] == name), None)


class LateAndEdgeWrites(WithAJournal):
    def extract(self, asked_at, saved):
        reply = {"message": {"content": json.dumps({"facts": [{"about": "Robin", "fact": "Has a sister called Nova"}]})}}
        with unittest.mock.patch.object(memory_facts.engine_guard, "wait_for_manual_rpc"), \
                unittest.mock.patch.object(memory_facts.connections, "http_json", return_value=reply), \
                unittest.mock.patch.object(memory_facts, "forgotten_windows", self.windows):
            memory_facts.extract_memories({"model": "qwen3:14b"}, "my sister is called Nova", "Noted.", save=saved.extend,
                                          asked_at=asked_at)

    def setUp(self):
        super().setUp()
        self.windows = []

    def test_facts_from_a_forgotten_turn_that_arrive_late_are_dropped(self):
        now = time.time()
        with unittest.mock.patch.object(memory_facts, "forgotten_windows", self.windows):
            memory_facts.forget_recent(self.memory, 5, now=now)
        dropped, kept = [], []
        self.extract(now - 2 * MINUTE, dropped)
        self.extract(now - 10 * MINUTE, kept)
        self.assertEqual((dropped, len(kept)), ([], 1))

    def test_a_name_made_empty_then_filled_is_forgotten_with_its_facts(self):
        self.tool_write("memory__create_entities", {"entities": [{"name": "Nova", "entityType": "pet", "observations": []}]})
        self.tool_write("memory__add_observations", {"observations": [{"entityName": "Nova", "contents": ["Robin's cat"]}]})
        memory_facts.forget_recent(self.memory, 10)
        self.assertIsNone(self.facts_of("Nova"))
        self.assertEqual(self.facts_of("Robin"), OLD[0]["observations"])

    def test_without_the_store_s_answer_an_older_empty_name_is_never_deleted(self):
        self.memory.entities.append({"name": "Atlas-old", "entityType": "topic", "observations": []})
        memory_facts.note_tool_writes("memory__create_entities",
                                      {"entities": [{"name": "Atlas-old", "entityType": "topic", "observations": ["The old server"]}]},
                                      "not json")
        memory_facts.forget_recent(self.memory, 10)
        self.assertEqual(self.facts_of("Atlas-old"), [])


class BackgroundAndChatWritesAreNoted(WithAJournal):
    def test_a_tool_that_makes_a_name_is_noted_with_its_facts(self):
        self.tool_write("memory__create_entities", {"entities": [{"name": "Nova", "entityType": "pet", "observations": ["Robin's cat"]}]})
        entry = memory_facts.recent_learned(0)[0]
        self.assertEqual((entry["about"], entry["fact"], entry["source"], entry["made_entity"]), ("Nova", "Robin's cat", "tool", True))

    def test_only_the_facts_the_store_says_it_added_are_noted(self):
        result = json.dumps([{"entityName": "Robin", "addedObservations": ["Has a bike"]}])
        memory_facts.note_tool_writes("memory__add_observations",
                                      {"observations": [{"entityName": "Robin", "contents": ["Lives in Leeds", "Has a bike"]}]}, result)
        self.assertEqual([entry["fact"] for entry in memory_facts.recent_learned(0)], ["Has a bike"])

    def test_a_result_written_as_text_inside_text_is_read(self):
        result = json.dumps(json.dumps([{"name": "Nova", "entityType": "pet", "observations": ["Black and white"]}]))
        memory_facts.note_tool_writes("memory__create_entities", {"entities": []}, result)
        self.assertEqual([entry["fact"] for entry in memory_facts.recent_learned(0)], ["Black and white"])

    def test_failed_calls_and_other_tools_are_not_noted(self):
        arguments = {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]}
        for name, result in (("memory__add_observations", "tool error 500: down"), ("memory__add_observations", "tool unavailable: x"),
                             ("memory__delete_observations", "{}"), ("fetch__fetch", "{}")):
            with self.subTest(name=name, result=result):
                memory_facts.note_tool_writes(name, arguments, result)
        self.assertEqual(memory_facts.recent_learned(0), [])

    def test_the_hub_tells_its_listeners_after_a_call_and_a_failing_listener_breaks_nothing(self):
        heard = []

        def broken(*_):
            raise RuntimeError("listener bug")
        hub = connections.ToolHub()
        hub.routes = {"memory__add_observations": "http://hub.invalid/memory/add_observations"}
        with unittest.mock.patch.object(connections, "call_listeners", [broken, lambda *call: heard.append(call)]), \
                unittest.mock.patch.object(connections, "http_json", return_value=[{"entityName": "Robin", "addedObservations": ["x"]}]), \
                self.assertLogs("brain", level="ERROR"):
            text = hub.call("memory__add_observations", {"observations": []})
        self.assertIn("addedObservations", text)
        self.assertEqual(heard[0][0], "memory__add_observations")

    def test_an_app_add_is_noted(self):
        memory_edits.add(self.memory, {"entity": "Nova", "fact": "Robin's cat"})
        memory_edits.add(self.memory, {"entity": "Robin", "fact": "Has a bike"})
        noted = [(entry["about"], entry["fact"], entry["source"], entry.get("made_entity", False))
                 for entry in memory_facts.recent_learned(0)]
        self.assertEqual(noted, [("Nova", "Robin's cat", "app", True), ("Robin", "Has a bike", "app", False)])


class ForgettingAWindow(WithAJournal):
    def test_only_facts_learned_in_the_window_go_from_every_source(self):
        now = time.time()
        self.tool_write("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Old background fact"]}]},
                        now=now - 30 * MINUTE)
        self.tool_write("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]}, now=now - 2 * MINUTE)
        self.tool_write("memory__create_entities", {"entities": [{"name": "Nova", "entityType": "pet", "observations": ["Robin's cat"]}]},
                        now=now - MINUTE)
        with unittest.mock.patch.object(memory_facts, "connections") as hub_calls:
            hub_calls.http_json.return_value = {"entities": self.memory.entities}
            memory_facts.save_facts([{"about": "Atlas", "fact": "Runs on a mini PC"}])
        self.memory("add_observations", {"observations": [{"entityName": "Atlas", "contents": ["Runs on a mini PC"]}]})
        removed, emptied = memory_facts.forget_recent(self.memory, 10, now=now)
        self.assertEqual(sorted(removed), [("Atlas", "Runs on a mini PC"), ("Nova", "Robin's cat"), ("Robin", "Has a bike")])
        self.assertEqual(emptied, ["Nova"])
        self.assertIsNone(self.facts_of("Nova"))
        self.assertEqual(self.facts_of("Robin"), ["Lives in Leeds", "Supports Leeds United", "Old background fact"])
        self.assertEqual(self.facts_of("Atlas"), ["The home server"])
        self.assertEqual([entry["fact"] for entry in memory_facts.recent_learned(0)], ["Old background fact"])

    def test_a_fact_restated_in_the_window_but_saved_long_ago_is_kept(self):
        memory_facts.note_tool_writes("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Lives in Leeds"]}]},
                                      json.dumps([{"entityName": "Robin", "addedObservations": []}]))
        self.assertEqual(memory_facts.forget_recent(self.memory, 10), ([], []))
        self.assertEqual(self.facts_of("Robin"), ["Lives in Leeds", "Supports Leeds United"])

    def test_a_name_made_earlier_keeps_its_older_facts(self):
        memory_facts.note_tool_writes("memory__create_entities",
                                      {"entities": [{"name": "Robin", "entityType": "person", "observations": ["Has a bike"]}]}, "{}")
        self.memory("add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]})
        removed, emptied = memory_facts.forget_recent(self.memory, 10)
        self.assertEqual((removed, emptied), ([("Robin", "Has a bike")], []))
        self.assertEqual(self.facts_of("Robin"), ["Lives in Leeds", "Supports Leeds United"])

    def test_the_forget_waits_for_a_running_extraction(self):
        self.assertTrue(memory_facts.memory_lock.acquire())
        try:
            with unittest.mock.patch.object(memory_facts, "EXTRACTION_WAIT_SECONDS", 0.05), self.assertLogs("brain", level="WARNING") as logs:
                memory_facts.forget_recent(self.memory, 10)
        finally:
            memory_facts.memory_lock.release()
        self.assertIn("forgetting without waiting", "\n".join(logs.output))


class TheChatCanForgetAWindow(WithAJournal):
    def test_window_phrases_give_the_minutes(self):
        cases = {"forget the last 10 minutes": 10, "Forget everything from the last 5 minutes.": 5,
                 "forget what I said in the last hour": 60, "arty, forget everything you learned in the past 2 hours": 120,
                 "please forget the last minute": 1, "forget the last minutes": 10, "forget the last 9999 minutes": 24 * 60,
                 "forget everything from the last ten mins": 10}
        for said, minutes in cases.items():
            with self.subTest(said=said):
                window = memory_facts.FORGET_WINDOW.match(said)
                self.assertIsNotNone(window)
                self.assertEqual(memory_facts.asked_minutes(window), minutes)

    def test_other_forget_requests_are_not_a_window(self):
        for said in ("forget about my last minutes of the meeting", "forget that I live in Leeds", "forget it"):
            with self.subTest(said=said):
                self.assertIsNone(memory_facts.FORGET_WINDOW.match(said))

    def test_the_reply_lists_what_went(self):
        self.tool_write("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]})
        with unittest.mock.patch.object(memory_facts, "memory_hub", self.memory):
            reply = memory_facts.forget_reply("forget everything from the last 10 minutes")
            again = memory_facts.forget_reply("forget everything from the last 10 minutes")
        self.assertEqual(reply, "Done, I've forgotten what I learned in the last 10 minutes:\n- Robin: Has a bike\n\n"
                         + memory_facts.HISTORY_NOTE)
        self.assertEqual(again, "I haven't learned anything new in the last 10 minutes, so there was nothing to forget.")

    def test_trouble_is_said_and_nothing_is_claimed(self):
        self.learned.mkdir(parents=True)
        with unittest.mock.patch.object(memory_facts, "memory_hub", self.memory):
            self.assertEqual(memory_facts.forget_reply("forget the last hour"), memory_facts.LEARNED_LOG_UNREADABLE)
        self.learned.rmdir()
        self.memory.fail_on = "read_graph"
        with unittest.mock.patch.object(memory_facts, "memory_hub", self.memory):
            self.assertEqual(memory_facts.forget_reply("forget the last hour"), memory_facts.MEMORY_NOT_ANSWERING)


class ThePage(WithAJournal):
    def test_facts_are_paged_newest_learned_first(self):
        self.tool_write("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]},
                        now=time.time() - MINUTE)
        self.tool_write("memory__create_entities", {"entities": [{"name": "Nova", "entityType": "pet", "observations": ["Robin's cat"]}]})
        first = memory_edits.page(self.memory, {"limit": ["3"]})
        self.assertEqual([(item["entity"], item["fact"]) for item in first["facts"]],
                         [("Nova", "Robin's cat"), ("Robin", "Has a bike"), ("Atlas", "The home server")])
        self.assertEqual((first["total"], first["next_offset"]), (5, 3))
        self.assertEqual(first["facts"][0]["source"], "tool")
        self.assertIsNone(first["facts"][2]["learned"])
        second = memory_edits.page(self.memory, {"limit": ["3"], "offset": ["3"]})
        self.assertEqual([item["fact"] for item in second["facts"]], ["Supports Leeds United", "Lives in Leeds"])
        self.assertIsNone(second["next_offset"])

    def test_each_fact_says_where_it_came_from(self):
        noon = datetime(2026, 12, 18, 12).timestamp()
        memory_evidence.note([("Robin", "Lives in Leeds")], memory_evidence.OWNER_SAID, now=noon)
        self.addCleanup(memory_evidence.forget, [("Robin", "Lives in Leeds")])
        said = {item["fact"]: item["came_from"] for item in memory_edits.page(self.memory, {})["facts"]}
        self.assertEqual((said["Lives in Leeds"], said["The home server"]), ("you said on 18 Dec 2026, sure", None))

    def test_a_search_and_an_empty_name_are_listed(self):
        self.memory("create_entities", {"entities": [{"name": "Empty", "entityType": "topic", "observations": []}]})
        self.assertEqual([item["fact"] for item in memory_edits.page(self.memory, {"q": ["LEEDS"]})["facts"]],
                         ["Supports Leeds United", "Lives in Leeds"])
        self.assertEqual(memory_edits.page(self.memory, {"q": ["empty"]})["facts"][0]["fact"], None)

    def test_bad_paging_is_refused(self):
        for query in ({"offset": ["-1"]}, {"offset": ["x"]}, {"limit": ["0"]}, {"limit": ["201"]}):
            with self.subTest(query=query), self.assertRaises(ApiError) as raised:
                memory_edits.page(self.memory, query)
            self.assertEqual(raised.exception.status, 400)


class Routes(Server):
    def setUp(self):
        super().setUp()
        self.memory = FakeMemory(OLD)
        self.learned = Path(tempfile.mkdtemp(prefix="arty-memory-routes-")) / "learned.jsonl"
        for target, name, value in ((brain, "memory_hub", self.memory), (memory_facts, "LEARNED_LOG", self.learned)):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path, body=None, authorised=True):
        status, reply = self.request(method, path, body=body, authorised=authorised)
        return status, json.loads(reply)

    def test_the_page_lists_and_the_window_forgets_with_a_count(self):
        status, listed = self.call("GET", "/v1/memory/facts?limit=2")
        self.assertEqual((status, listed["total"], len(listed["facts"]), listed["next_offset"]), (200, 3, 2, 2))
        memory_facts.note_tool_writes("memory__add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]}, "{}")
        self.memory("add_observations", {"observations": [{"entityName": "Robin", "contents": ["Has a bike"]}]})
        status, forgot = self.call("POST", "/v1/memory/forget-recent", {})
        self.assertEqual((status, forgot["minutes"], forgot["removed"]), (200, 10, 1))
        self.assertEqual(forgot["facts"], [{"entity": "Robin", "fact": "Has a bike"}])
        self.assertNotIn("Has a bike", self.memory.named("Robin")["observations"])

    def test_bad_minutes_and_no_key_are_refused(self):
        for minutes in (0, 1441, "10", True, 2.5):
            with self.subTest(minutes=minutes):
                self.assertEqual(self.call("POST", "/v1/memory/forget-recent", {"minutes": minutes})[0], 400)
        self.assertEqual(self.call("GET", "/v1/memory/facts", authorised=False)[0], 401)
        self.assertEqual(self.call("POST", "/v1/memory/forget-recent", {}, authorised=False)[0], 401)

    def test_trouble_is_a_503_and_nothing_is_claimed(self):
        self.learned.mkdir(parents=True)
        status, reply = self.call("POST", "/v1/memory/forget-recent", {"minutes": 5})
        self.assertEqual((status, reply["error"]["message"]), (503, memory_edits.LEARNED_LOG_TROUBLE))
        self.learned.rmdir()
        self.memory.fail_on = "read_graph"
        self.assertEqual(self.call("POST", "/v1/memory/forget-recent", {})[0], 503)
        self.assertEqual(self.call("GET", "/v1/memory/facts")[0], 503)

    def test_reading_all_of_it_without_the_store_is_told_in_plain_words(self):
        self.memory.fail_on = "read_graph"
        status, reply = self.call("GET", "/v1/memory")
        self.assertEqual((status, reply["error"]["message"]), (503, brain.MEMORY_DOWN))

    def test_the_docs_describe_the_page(self):
        docs = API_DOCS.read_text()
        for needle in ("GET /v1/memory/facts", "POST /v1/memory/forget-recent", "background"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
