import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_review_brain import Server  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import gpu_wait  # noqa: E402
import models  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
NOON_PAST = datetime(2026, 12, 3, 13, 30)
ENGINE_RAN = {"eval_count": 120}


class FakeTrainer:
    def __init__(self, status):
        self.status = status
        trainer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                data = json.dumps(trainer.status).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Quiet(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-gpu-wait-"))
        self.config = {"jobs": {"gpu_lock": str(self.folder / "gpu-lock")}}
        for target, name, value in ((models, "manual_rpc_in_use", lambda *_: False), (gpu_wait, "busy_check", gpu_wait.BusyCheck()),
                                    (engine_guard, "task_model_calls", engine_guard.ModelCalls()),
                                    (gpu_wait, "reply_times", gpu_wait.ReplyTimes()), (gpu_wait, "queue_counters", [])):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def trainer(self, status):
        fake = FakeTrainer(status)
        self.addCleanup(fake.stop)
        self.config["jobs"]["trainer_url"] = fake.url
        return fake

    def busy(self, now=NOON_PAST):
        return gpu_wait.checked_busy(self.config, now.timestamp())


class WhatMakesTheGpuBusy(Quiet):
    def test_nothing_running_is_not_busy(self):
        self.assertIsNone(self.busy())

    def test_the_gpu_lock(self):
        (self.folder / "gpu-lock").write_text("held")
        self.assertEqual(self.busy(), gpu_wait.Busy(gpu_wait.LOCKED))

    def test_the_controller_training_gives_the_end_of_its_window(self):
        self.trainer({"training": True, "training_hours": ["12:00-17:00", "02:30-08:00"]})
        self.assertEqual(self.busy(), gpu_wait.Busy(gpu_wait.TRAINING, datetime(2026, 12, 3, 17, 0).timestamp()))
        self.assertEqual(self.busy(datetime(2026, 12, 3, 3, 0)).free_at, datetime(2026, 12, 3, 8, 0).timestamp())

    def test_the_controller_not_training_wins_over_the_hours(self):
        self.trainer({"training": False, "training_hours": ["12:00-17:00"]})
        self.config["busy_gpu"] = {"training_hours": ["12:00-17:00"]}
        self.assertIsNone(self.busy())

    def test_a_controller_that_answers_nonsense_leaves_the_hours_in_brain_json(self):
        self.config["jobs"]["trainer_url"] = "http://127.0.0.1:9"
        self.config["busy_gpu"] = {"training_hours": ["12:00-17:00"]}
        with unittest.mock.patch.object(gpu_wait.urllib.request, "urlopen", side_effect=http.client.BadStatusLine("nonsense")):
            self.assertEqual(self.busy().reason, gpu_wait.TRAINING)

    def test_without_a_controller_the_hours_in_brain_json_are_used(self):
        self.config["busy_gpu"] = {"training_hours": ["12:00-17:00", "23:00-02:00", "nonsense"]}
        self.assertEqual(self.busy().reason, gpu_wait.TRAINING)
        self.assertEqual(self.busy(datetime(2026, 12, 3, 23, 30)).free_at, datetime(2026, 12, 4, 2, 0).timestamp())
        self.assertIsNone(self.busy(datetime(2026, 12, 3, 18, 0)))
        self.config["jobs"]["trainer_url"] = "http://127.0.0.1:9"
        self.assertEqual(self.busy().reason, gpu_wait.TRAINING)

    def test_a_lock_that_can_not_be_seen_does_not_count(self):
        self.config["jobs"]["gpu_lock"] = str(self.folder / "gpu-lock")
        with unittest.mock.patch.object(Path, "stat", side_effect=PermissionError("no")), self.assertLogs("brain", level="WARNING"):
            self.assertIsNone(self.busy())

    def test_a_pc_model_and_a_background_task(self):
        with unittest.mock.patch.object(models, "manual_rpc_in_use", return_value=True):
            self.assertEqual(self.busy().reason, gpu_wait.PC_MODEL)
        with engine_guard.task_model_calls.calling():
            self.assertEqual(self.busy().reason, gpu_wait.LONG_JOB)

    def test_a_background_task_counts_only_while_it_is_calling_the_model(self):
        engine_chat = f"{engine_guard.ARTY_ENGINE_URL}/api/chat"
        with engine_guard.background(lambda: False, task=True):
            self.assertIsNone(self.busy())
            with engine_guard.outside_use(engine_chat):
                self.assertEqual(self.busy().reason, gpu_wait.LONG_JOB)
            with engine_guard.outside_use("http://homelab-host:9000/status"):
                self.assertIsNone(self.busy())
        self.assertIsNone(self.busy())
        with engine_guard.background(), engine_guard.outside_use(engine_chat):
            self.assertIsNone(self.busy())

    def test_the_known_answer_comes_from_the_last_refresh_and_goes_stale(self):
        clock = unittest.mock.Mock(return_value=1000.0)
        check = gpu_wait.BusyCheck(clock)
        self.assertIsNone(check.known())
        with unittest.mock.patch.object(gpu_wait, "checked_busy", return_value=gpu_wait.Busy(gpu_wait.LOCKED)) as checked:
            check.refresh(self.config)
            clock.return_value = 1040.0
            self.assertEqual(check.known(), gpu_wait.Busy(gpu_wait.LOCKED))
            clock.return_value = 1046.0
            self.assertIsNone(check.known())
        self.assertEqual(checked.call_count, 1)

    def test_the_refresher_keeps_checking_and_survives_a_failure(self):
        stop = threading.Event()
        loads = iter([OSError("brain.json missing"), self.config])

        def load():
            loaded = next(loads)
            if isinstance(loaded, Exception):
                raise loaded
            stop.set()
            return loaded
        (self.folder / "gpu-lock").write_text("held")
        with unittest.mock.patch.object(gpu_wait, "REFRESH_SECONDS", 0), self.assertLogs("brain", level="ERROR"):
            gpu_wait.refresh_loop(load, stop)
        self.assertEqual(gpu_wait.busy_check.known(), gpu_wait.Busy(gpu_wait.LOCKED))


class TheEstimate(Quiet):
    def test_no_number_without_enough_replies_timed(self):
        gpu_wait.reply_times.record(30, None, ENGINE_RAN)
        gpu_wait.reply_times.record(30, None, ENGINE_RAN)
        found = gpu_wait.estimate(self.config, ahead=2)
        self.assertEqual((found["estimate_seconds"], found["estimate"], found["samples"], found["delayed"]), (None, None, 2, True))

    def test_the_median_reply_time_times_the_replies_ahead(self):
        for seconds in (20, 40, 400):
            gpu_wait.reply_times.record(seconds, None, ENGINE_RAN)
        gpu_wait.queue_counters.append(lambda: 2)
        found = gpu_wait.estimate(self.config)
        self.assertEqual((found["ahead"], found["estimate_seconds"], found["estimate"], found["busy"]), (2, 120, "about 2 minutes", False))

    def test_busy_replies_are_timed_apart_from_ordinary_ones(self):
        (self.folder / "gpu-lock").write_text("held")
        gpu_wait.busy_check.refresh(self.config)
        for seconds in (20, 20, 20):
            gpu_wait.reply_times.record(seconds, None, ENGINE_RAN)
        found = gpu_wait.estimate(self.config)
        self.assertEqual((found["reason"], found["estimate"]), (gpu_wait.LOCKED, None))
        for seconds in (200, 200, 200):
            gpu_wait.reply_times.record(seconds, gpu_wait.Busy(gpu_wait.LOCKED), ENGINE_RAN)
        gpu_wait.busy_check.refresh(self.config)
        self.assertEqual(gpu_wait.estimate(self.config)["estimate"], "about 3 minutes")

    def test_quick_replies_without_the_model_are_not_timed(self):
        for raw in ({}, None, {"eval_count": 0}):
            gpu_wait.reply_times.record(0.2, None, raw)
        self.assertEqual(gpu_wait.reply_times.typical(None), (None, 0))

    def test_switched_off_gives_no_number(self):
        for seconds in (20, 20, 20):
            gpu_wait.reply_times.record(seconds, None, ENGINE_RAN)
        self.assertIsNone(gpu_wait.estimate({**self.config, "wait_estimates": False})["estimate"])

    def test_words(self):
        self.assertEqual([gpu_wait.in_words(seconds) for seconds in (10, 44, 50, 89, 91, 600)],
                         ["under a minute", "under a minute", "about a minute", "about a minute", "about 2 minutes", "about 10 minutes"])


class TurnsAreTimed(Quiet):
    def test_a_turn_that_used_the_model_is_timed_and_one_that_did_not_is_not(self):
        with unittest.mock.patch.object(connections, "load_config", return_value=self.config), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=[("Hi.", [], ENGINE_RAN, None), ("10:30.", ["clock"], {}, None)]):
            brain.run_turn([{"role": "user", "content": "hello"}])
            brain.run_turn([{"role": "user", "content": "what time is it"}])
        self.assertEqual(gpu_wait.reply_times.typical(None)[1], 1)

    def test_agent_remote_and_queued_turns_are_not_timed(self):
        remote = {"eval_count": 9, "model": "remote/nova"}
        with unittest.mock.patch.object(connections, "load_config", return_value=self.config), \
                unittest.mock.patch.object(gpu_wait.content_rules, "is_remote", side_effect=lambda model: model.startswith("remote/")), \
                unittest.mock.patch.object(brain, "turn_answer", side_effect=[("Hi.", [], ENGINE_RAN, None), ("Hi.", [], remote, None),
                                                                              ("Hi.", [], ENGINE_RAN, None)]):
            brain.run_turn([{"role": "user", "content": "hello"}], agent=True)
            brain.run_turn([{"role": "user", "content": "hello"}])
            with brain.owner_activity.chatting():
                brain.run_turn([{"role": "user", "content": "hello"}])
        self.assertEqual(gpu_wait.reply_times.typical(None)[1], 0)

    def test_the_reply_path_never_runs_the_busy_check(self):
        gpu_wait.busy_check.refresh(self.config)
        offline_turns(self)
        with unittest.mock.patch.object(gpu_wait, "checked_busy", side_effect=AssertionError("blocking busy check")) as checked, \
                unittest.mock.patch.object(connections, "http_json", side_effect=TimedEngine(answer("Alliances and empires."))):
            reply = brain.run_turn([{"role": "user", "content": "what were the main causes of the first world war"}])[0]
            gpu_wait.estimate(self.config)
        checked.assert_not_called()
        self.assertEqual(reply, "Alliances and empires.")


class Routes(Server, Quiet):
    def setUp(self):
        Quiet.setUp(self)
        Server.setUp(self)
        patcher = unittest.mock.patch.object(connections, "load_config", return_value=self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_wait_route(self):
        for seconds in (60, 60, 60):
            gpu_wait.reply_times.record(seconds, None, ENGINE_RAN)
        status, body = self.request("GET", "/v1/wait")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"busy": False, "reason": None, "message": None, "free_at": None, "ahead": 0,
                                            "delayed": False, "estimate_seconds": 60, "estimate": "about a minute", "samples": 3})
        self.assertEqual(self.request("GET", "/v1/wait", authorised=False)[0], 401)

    def test_a_running_chat_job_carries_the_wait(self):
        with brain.chat_jobs.lock:
            brain.chat_jobs.jobs["waiting-job"] = {"status": "running", "created": 1e12}
            brain.chat_jobs.jobs["finished-job"] = {"status": "done", "created": 1e12, "answer": "Hi."}
        self.addCleanup(lambda: [brain.chat_jobs.jobs.pop(name, None) for name in ("waiting-job", "finished-job")])
        self.assertIn("wait", json.loads(self.request("GET", "/v1/chat/jobs/waiting-job")[1]))
        self.assertNotIn("wait", json.loads(self.request("GET", "/v1/chat/jobs/finished-job")[1]))

    def test_the_docs_describe_the_wait(self):
        docs = API_DOCS.read_text()
        for needle in ("GET /v1/wait", "estimate_seconds", "wait_estimates", "busy_gpu"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
