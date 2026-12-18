import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_fail_cases import ScriptedModels, said, tool_call  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import fail_cases  # noqa: E402
import gpu_wait  # noqa: E402
import models  # noqa: E402
import turn_compare  # noqa: E402
import turn_records  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
OWNER = "Morgan Pryce"
CONFIG = {"user_name": OWNER, "model": "bonsai:8b"}
FIRST, SECOND = "bonsai:8b", "qwen3:4b"
INSTALLED = {FIRST: {"name": FIRST, "quantization": "Q1_0"}, SECOND: {"name": SECOND, "quantization": ""}}
WRITE = "workspace__write_file"
HEARD, CORRECTED = "book a table for two", "book a table for ten"
BRANCH = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."},
          {"role": "user", "content": CORRECTED, "fix": {"heard": HEARD, "voice": True, "tools": ["weather", WRITE]}}]
WAIT_SECONDS = 10
POLL_SECONDS = 0.02


def engine_answers(found):
    def answered(path, body=None, **_):
        if path == "/api/tags":
            return {"models": [{"name": name, "size": 1} for name in found]}
        return {"capabilities": ["completion", "tools"], "details": found[body["model"]]}
    return answered


class GpuEvents:
    def __init__(self):
        self.events = []

    def make_room(self, model):
        self.events.append(("room", model))

    def bring_main_back(self, config):
        self.events.append(("main back", config["model"]))


class Comparisons(unittest.TestCase):
    def setUp(self):
        self.config = dict(CONFIG)
        self.gpu = GpuEvents()
        self.hub_calls = []
        turn_compare.comparisons.clear()
        for target, name, value in ((connections, "load_config", lambda: self.config),
                                    (turn_compare, "make_room", self.gpu.make_room),
                                    (turn_compare, "bring_main_back", self.gpu.bring_main_back),
                                    (turn_compare, "start_thread", lambda work: work()),
                                    (turn_compare, "gpu_busy", lambda config: None),
                                    (turn_compare, "local_chat_names", lambda: [FIRST, SECOND]),
                                    (turn_compare.models, "find", lambda name: INSTALLED.get(name)),
                                    (turn_compare.models, "display_name", lambda name: name.split(":")[0].title()),
                                    (connections.hub, "call", lambda name, arguments: self.hub_calls.append(name))):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def compared(self, engine, messages=BRANCH, names=(FIRST, SECOND)):
        with unittest.mock.patch.object(turn_compare, "ask_engine", engine):
            status, started = turn_compare.answer("POST", [], {"messages": messages, "models": list(names)})
        self.assertEqual(status, 202)
        return turn_compare.answer("GET", [started["id"]], None)[1]


class Quantization(unittest.TestCase):
    def test_the_engine_quantization_is_kept_as_reported_and_never_guessed(self):
        found = {FIRST: {"parameter_size": "8B", "quantization_level": "Q1_0"}, SECOND: {"parameter_size": "4B"}}
        with unittest.mock.patch.object(models, "_engine", engine_answers(found)):
            listed = {model["name"]: model["quantization"] for model in models._refresh_installed()}
        self.assertEqual(listed, {FIRST: "Q1_0", SECOND: ""})


class Listing(Comparisons):
    def test_two_local_models_can_be_compared_with_their_exact_names_and_quantization(self):
        status, listed = turn_compare.answer("GET", [], None)
        self.assertEqual(status, 200)
        self.assertTrue(listed["available"])
        self.assertEqual(listed["models"], [
            {"model": FIRST, "label": "Bonsai", "quantization": "Q1_0", "quantization_note": ""},
            {"model": SECOND, "label": "Qwen3", "quantization": None, "quantization_note": turn_compare.QUANT_NOT_REPORTED}])

    def test_one_model_set_up_says_why_comparing_is_off(self):
        self.config["one_model"] = True
        listed = turn_compare.answer("GET", [], None)[1]
        self.assertFalse(listed["available"])
        self.assertEqual(listed["reason"], turn_compare.ONE_MODEL)
        self.assertEqual([model["model"] for model in listed["models"]], [FIRST])

    def test_a_machine_with_one_small_model_says_why_comparing_is_off(self):
        with unittest.mock.patch.object(turn_compare, "local_chat_names", lambda: [SECOND]):
            listed = turn_compare.answer("GET", [], None)[1]
        self.assertFalse(listed["available"])
        self.assertIn("it has 1", listed["reason"])


class Comparing(Comparisons):
    def test_both_models_get_the_same_context_one_after_the_other_and_the_main_model_comes_back(self):
        engine = ScriptedModels({FIRST: [said("Booked for ten.")], SECOND: [said("Ten it is.")]})
        original = engine.__call__

        def noted(model, messages, tools):
            self.gpu.events.append(("ask", model))
            return original(model, messages, tools)

        report = self.compared(noted)
        self.assertEqual(report["state"], "done", report)
        self.assertEqual(self.gpu.events, [("room", FIRST), ("ask", FIRST), ("room", SECOND), ("ask", SECOND),
                                           ("main back", FIRST)])
        self.assertEqual(engine.seen[0][1:], engine.seen[1][1:])
        self.assertEqual(engine.most_active, 1)
        self.assertEqual([(result["model"], result["quantization"], result["answer"]) for result in report["results"]],
                         [(FIRST, "Q1_0", "Booked for ten."), (SECOND, None, "Ten it is.")])
        self.assertEqual({result["context_sha256"] for result in report["results"]}, {report["context"]["sha256"]})
        sent = engine.seen[0][1]
        self.assertEqual([message["role"] for message in sent], ["system", "user", "assistant", "user"])
        self.assertEqual(sent[-1]["content"], CORRECTED)
        self.assertIn(f'first heard as "{HEARD}"', sent[0]["content"])

    def test_a_write_is_held_and_never_run_and_a_read_gets_its_kept_receipt(self):
        steps = [turn_records.Step("weather", {"place": "Cardiff"}, "8C and dry", "confirmed"),
                 turn_records.Step(WRITE, {"path": "booking.txt"}, "Saved booking.txt", "confirmed")]
        engine = ScriptedModels({FIRST: [said("", tool_call("weather", {"place": "Cardiff"})), said("8C, booked for ten.")],
                                 SECOND: [said("", tool_call(WRITE, {"path": "booking.txt"})), said("I'd save it.")]})
        branch = [*BRANCH[:-1], {**BRANCH[-1], "fix": {"heard": HEARD, "turn_ids": ["turn-1"]}}]
        with unittest.mock.patch.object(turn_compare, "ask_engine", engine):
            started = turn_compare.answer("POST", [], {"messages": branch, "models": [FIRST, SECOND]},
                                          lambda turn_id: steps if turn_id == "turn-1" else [])[1]
        report = turn_compare.answer("GET", [started["id"]], None)[1]
        first, second = report["results"]
        self.assertEqual(self.hub_calls, [])
        self.assertEqual((first["looked_up"], first["held"]), ([{"name": "weather", "arguments": {"place": "Cardiff"}}], []))
        self.assertEqual((second["looked_up"], second["held"]), ([], [{"name": WRITE, "arguments": {"path": "booking.txt"}}]))
        self.assertEqual(engine.seen[1][1][-1]["content"], "8C and dry")
        self.assertEqual(engine.seen[3][1][-1]["content"], turn_compare.HELD)
        self.assertEqual(sorted(report["context"]["tools"]), sorted(["weather", WRITE]))
        self.assertEqual([receipt["tool"] for receipt in report["fix"]["receipts"]], ["weather", WRITE])

    def test_the_context_view_is_scrubbed_and_capped(self):
        long_text = f"I'm {OWNER}. " + "word " * 2000
        messages = [{"role": "user" if index % 2 == 0 else "assistant", "content": f"message {index}"} for index in range(30)]
        messages += [{"role": "user", "content": long_text}]
        report = self.compared(ScriptedModels({FIRST: [said("ok")], SECOND: [said("ok")]}), messages)
        view = report["context"]
        self.assertEqual(view["left_out"], 31 - turn_compare.MAX_CONTEXT_MESSAGES)
        self.assertEqual(len(view["messages"]), turn_compare.MAX_CONTEXT_MESSAGES + 1)
        last = view["messages"][-1]
        self.assertNotIn("Morgan", last["content"])
        self.assertTrue(last["cut"])
        self.assertLessEqual(len(last["content"]), turn_compare.SHOWN_MESSAGE_CHARS)

    def test_it_waits_for_a_busy_gpu_then_runs(self):
        busy = [gpu_wait.Busy(gpu_wait.TRAINING), gpu_wait.Busy(gpu_wait.TRAINING), None]
        seen_states, paused = [], []

        def still_busy(config):
            seen_states.append(next(iter(turn_compare.comparisons.values()))["state"])
            return busy.pop(0)

        with unittest.mock.patch.object(turn_compare, "gpu_busy", still_busy), \
                unittest.mock.patch.object(turn_compare, "pause", paused.append):
            report = self.compared(ScriptedModels({FIRST: [said("ok")], SECOND: [said("ok")]}))
        self.assertEqual(paused, [turn_compare.GPU_POLL_SECONDS] * 2)
        self.assertEqual(seen_states, ["running", "waiting", "waiting"])
        self.assertEqual(report["state"], "done")
        self.assertEqual(self.gpu.events[0], ("room", FIRST))

    def test_a_gpu_that_stays_busy_fails_the_comparison_without_loading_a_model(self):
        with unittest.mock.patch.object(turn_compare, "gpu_busy", lambda config: gpu_wait.Busy(gpu_wait.LOCKED)), \
                unittest.mock.patch.object(turn_compare, "pause", lambda seconds: None):
            report = self.compared(ScriptedModels({}))
        self.assertEqual(report["state"], "failed")
        self.assertIn("reserved for other work", report["error"])
        self.assertEqual(self.gpu.events, [])
        self.assertFalse(fail_cases.replay_running.locked())

    def test_a_broken_model_call_is_reported_and_frees_the_runner(self):
        def broken(model, messages, tools):
            raise RuntimeError("engine gone")

        report = self.compared(broken)
        self.assertEqual([result["error"] for result in report["results"]],
                         ["the model call failed: engine gone"] * 2)
        self.assertFalse(fail_cases.replay_running.locked())

    def test_bad_requests_are_refused(self):
        cases = (({"messages": BRANCH, "models": [FIRST]}, 400), ({"messages": BRANCH, "models": [FIRST, FIRST]}, 400),
                 ({"messages": BRANCH, "models": [FIRST, "remote/atlas"]}, 400),
                 ({"messages": BRANCH, "models": [FIRST, "not-here"]}, 400), ({"messages": BRANCH, "models": "both"}, 400),
                 ({"messages": BRANCH[:2], "models": [FIRST, SECOND]}, 400), ({"models": [FIRST, SECOND]}, 400),
                 ({"messages": [{"role": "user", "content": "x", "fix": {"heard": 5}}], "models": [FIRST, SECOND]}, 400))
        for body, status in cases:
            with self.subTest(body=body), self.assertRaises(turn_compare.ApiError) as refused:
                turn_compare.answer("POST", [], body)
            self.assertEqual(refused.exception.status, status)
        self.assertFalse(fail_cases.replay_running.locked())

    def test_one_model_set_up_refuses_a_comparison(self):
        self.config["one_model"] = True
        with self.assertRaises(turn_compare.ApiError) as refused:
            turn_compare.answer("POST", [], {"messages": BRANCH, "models": [FIRST, SECOND]})
        self.assertEqual(refused.exception.status, 409)

    def test_only_one_comparison_or_replay_runs_at_a_time(self):
        with fail_cases.replay_running:
            with self.assertRaises(turn_compare.ApiError) as refused:
                turn_compare.answer("POST", [], {"messages": BRANCH, "models": [FIRST, SECOND]})
        self.assertEqual(refused.exception.status, 409)
        self.assertFalse(fail_cases.replay_running.locked())

    def test_only_the_newest_comparisons_are_kept(self):
        for _ in range(turn_compare.KEPT_COMPARISONS + 3):
            self.compared(ScriptedModels({FIRST: [said("ok")], SECOND: [said("ok")]}))
        self.assertEqual(len(turn_compare.comparisons), turn_compare.KEPT_COMPARISONS)


class CompareRoutes(Server):
    def setUp(self):
        super().setUp()
        turn_compare.comparisons.clear()
        engine = ScriptedModels({FIRST: [said("ok")] * 4, SECOND: [said("ok")] * 4})
        for target, name, value in ((connections, "load_config", lambda: CONFIG),
                                    (turn_compare, "make_room", lambda model: None),
                                    (turn_compare, "bring_main_back", lambda config: None),
                                    (turn_compare, "gpu_busy", lambda config: None),
                                    (turn_compare, "ask_engine", engine),
                                    (turn_compare, "local_chat_names", lambda: [FIRST, SECOND]),
                                    (turn_compare.models, "find", lambda name: INSTALLED.get(name))):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path, body=None, headers=None, authorised=True):
        status, reply = self.request(method, path, body=body, headers=headers, authorised=authorised)
        return status, json.loads(reply)

    def finished(self, comparison_id, headers=None):
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            status, report = self.call("GET", f"/v1/chat/compare/{comparison_id}", headers=headers)
            if report.get("state") not in ("running", "waiting") or time.monotonic() > deadline:
                return status, report
            time.sleep(POLL_SECONDS)

    def test_the_owner_keys_reach_every_route_and_no_key_gets_401(self):
        device = {"Authorization": f"Bearer {brain.make_device_key('Phone', '203.0.113.9')['api_key']}"}
        for headers in (None, device):
            with self.subTest(device=headers is not None):
                self.assertEqual(self.call("GET", "/v1/chat/compare", headers=headers)[1]["available"], True)
                status, started = self.call("POST", "/v1/chat/compare", {"messages": BRANCH, "models": [FIRST, SECOND]}, headers)
                self.assertEqual(status, 202, started)
                status, report = self.finished(started["id"], headers)
                self.assertEqual((status, report["state"]), (200, "done"))
                self.assertEqual(self.call("GET", "/v1/chat/compare/cmp-000000000000", headers=headers)[0], 404)
                self.assertEqual(self.call("GET", "/v1/chat/compare/not-an-id", headers=headers)[0], 404)
        for method, path, body in (("GET", "/v1/chat/compare", None),
                                   ("POST", "/v1/chat/compare", {"messages": BRANCH, "models": [FIRST, SECOND]}),
                                   ("GET", "/v1/chat/compare/cmp-000000000000", None)):
            self.assertEqual(self.request(method, path, body=body, authorised=False)[0], 401)

    def test_a_comparison_is_seen_only_by_the_key_that_started_it(self):
        phone = {"Authorization": f"Bearer {brain.make_device_key('Phone', '203.0.113.9')['api_key']}"}
        laptop = {"Authorization": f"Bearer {brain.make_device_key('Laptop', '203.0.113.10')['api_key']}"}
        status, started = self.call("POST", "/v1/chat/compare", {"messages": BRANCH, "models": [FIRST, SECOND]}, phone)
        self.assertEqual(status, 202, started)
        self.assertEqual(self.finished(started["id"], phone)[1]["state"], "done")
        for other in (laptop, None):
            with self.subTest(main_key=other is None):
                self.assertEqual(self.call("GET", f"/v1/chat/compare/{started['id']}", headers=other)[0], 404)
        self.assertNotIn("viewer", self.finished(started["id"], phone)[1])

    def test_the_chat_id_finds_the_receipts_kept_for_that_chat(self):
        caller = brain.caller_identity(f"Bearer {KEY}", {"chat_id": "chat-1"})
        key = brain.turn_key_for(caller, {"turn_id": "turn-1"})
        record, _ = turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)
        index = turn_records.records.step_started(key, WRITE, {"path": "notes.txt"})
        turn_records.records.step_finished(key, index, "Saved notes.txt", True)
        turn_records.records.finish(record, "Saved.", [WRITE], [], "stop", {}, {}, "id", 0)
        fixed = [{"role": "user", "content": CORRECTED, "fix": {"heard": HEARD, "turn_ids": ["turn-1"]}}]
        receipts = {}
        for chat_id in ("chat-1", "chat-2"):
            status, started = self.call("POST", "/v1/chat/compare", {"messages": fixed, "models": [FIRST, SECOND], "chat_id": chat_id})
            self.assertEqual(status, 202, started)
            receipts[chat_id] = self.finished(started["id"])[1]["fix"]["receipts"]
        self.assertEqual([(receipt["tool"], receipt["summary"]) for receipt in receipts["chat-1"]], [(WRITE, "Saved notes.txt")])
        self.assertEqual(receipts["chat-2"], [])

    def test_the_api_docs_describe_every_route(self):
        docs = API_DOCS.read_text()
        for route in ("GET /v1/chat/compare`", "POST /v1/chat/compare`", "GET /v1/chat/compare/{id}`", '"fix"'):
            self.assertIn(route, docs)


if __name__ == "__main__":
    unittest.main()
