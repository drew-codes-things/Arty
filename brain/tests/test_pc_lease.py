import copy
import http.server
import json
import os
import select
import socket
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-pc-lease-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

from test_auto_choice import run_offline, user  # noqa: E402
from test_review_tonight import FakeHub  # noqa: E402

import agent_loop  # noqa: E402
import app_api  # noqa: E402
import auto_choice  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import gpu_wait  # noqa: E402
import main_calls  # noqa: E402
import model_choice  # noqa: E402
import models  # noqa: E402
import pc_lease  # noqa: E402
import pc_turn  # noqa: E402
import policy  # noqa: E402
import turn_records  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

PC_MODEL = "pc-only-model:latest"
MAIN = "qwen3:14b"
WAIT = 5
STEP_SECONDS = 0.5
PIECES_IN_FLIGHT = 4
SILENT = "silent"
SAVE = "memory__create_entities"
LOOK = "memory__search_nodes"
SAVED = {"entities": [{"name": "Robin", "observations": ["likes tea"]}]}
RUNNER = "4242:9000"
STILL = (10, 10, 5, 5)
TURN = "turn-1"
CONFIG = {"model": PC_MODEL, "persona": "p", "system_prompt": "s", "assistant_name": "Arty", "lookups": [],
          "options": {"num_ctx": 24576}, "hidden_tools": [], "tool_groups": {}, "approval": {}}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def piece(text: str, done: bool = False) -> dict:
    return {"message": {"role": "assistant", "content": text}, "done": done, "eval_count": 3}


def tool_call(name: str, arguments: dict) -> dict:
    return {"message": {"role": "assistant", "content": "",
                        "tool_calls": [{"function": {"name": name, "arguments": arguments}}]},
            "done": True, "eval_count": 3}


def whole(script: list) -> dict:
    events = [event for event in script if event != SILENT]
    calls = [call for event in events for call in event["message"].get("tool_calls", [])]
    text = "".join(event["message"]["content"] for event in events)
    return {"message": {"role": "assistant", "content": text, "tool_calls": calls}, "done": True, "eval_count": 3}


class FakeWorkerHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        worker = self.server.worker
        worker.bodies.append(body)
        script = worker.scripts.pop(0) if worker.scripts else [piece("ok", True)]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if not body.get("stream"):
            self.wfile.write(json.dumps(whole(script)).encode())
            return
        try:
            for event in script:
                if event == SILENT:
                    worker.went_silent.set()
                    self.stay_silent(worker)
                    return
                self.wfile.write(json.dumps(event).encode() + b"\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            worker.hung_up.set()

    def stay_silent(self, worker):
        while not worker.powered_off.wait(0.05):
            readable, _, _ = select.select([self.connection], [], [], 0)
            if readable and self.connection.recv(1, socket.MSG_PEEK) == b"":
                worker.hung_up.set()
                return


class FakeWorker:
    def __init__(self):
        self.bodies, self.scripts = [], []
        self.went_silent, self.hung_up, self.powered_off = threading.Event(), threading.Event(), threading.Event()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeWorkerHandler)
        self.server.daemon_threads = True
        self.server.worker = self
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.powered_off.set()
        self.server.shutdown()
        self.server.server_close()


class LeaseFixture(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.lease = pc_lease.PcLease(self.clock, runners=lambda: dict.fromkeys(self.running, self.runner))
        self.running = {PC_MODEL}
        self.runner = RUNNER
        self.counters = STILL
        self.connected = False
        self.ledger = pc_turn.StepLedger(self.clock)
        patches = [unittest.mock.patch.object(pc_lease, "lease", self.lease),
                   unittest.mock.patch.object(pc_turn, "steps", self.ledger),
                   unittest.mock.patch.object(models, "manual_rpc_names", return_value={PC_MODEL}),
                   unittest.mock.patch.object(models, "manual_rpc_runners",
                                              side_effect=lambda proc_root=None: dict.fromkeys(self.running, self.runner)),
                   unittest.mock.patch.object(models, "manual_rpc_activity",
                                              side_effect=lambda alias, proc_root=None: models.RunnerActivity(
                                                  self.counters, self.connected))]
        for patch in patches:
            patch.start()
        self.addCleanup(unittest.mock.patch.stopall)

    def in_use(self) -> bool:
        return models.manual_rpc_in_use()


class LeaseLapses(LeaseFixture):
    def test_a_renewed_lease_holds_until_its_renewals_stop(self):
        self.lease.renew("tab", PC_MODEL, pc_lease.LEASE_SECONDS)
        self.clock.advance(pc_lease.LEASE_SECONDS - 1)
        self.assertTrue(self.in_use())
        self.lease.renew("tab", PC_MODEL, pc_lease.LEASE_SECONDS)
        self.clock.advance(pc_lease.LEASE_SECONDS - 1)
        self.assertTrue(self.in_use())
        with self.assertLogs("brain", "INFO") as logged:
            self.clock.advance(2)
            self.assertFalse(self.in_use())
        self.assertTrue(any("stopped renewing" in line for line in logged.output))

    def test_ending_one_session_leaves_another_holding(self):
        self.lease.renew("tab-one", PC_MODEL)
        self.lease.renew("tab-two", PC_MODEL)
        self.lease.end("tab-one")
        self.assertTrue(self.in_use())
        self.lease.end("tab-two")
        self.assertFalse(self.in_use())

    def test_a_runner_no_session_ever_leased_keeps_the_old_protection(self):
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS * 10)
        self.assertTrue(self.in_use())
        self.running = set()
        self.assertFalse(self.in_use())

    def test_a_new_runner_after_a_lapsed_lease_is_protected_again(self):
        self.lease.renew("tab", PC_MODEL)
        self.clock.advance(pc_lease.LEASE_SECONDS + 1)
        self.assertFalse(self.in_use())
        self.assertFalse(self.in_use())
        self.runner = "5151:9100"
        self.assertTrue(self.in_use())
        self.assertTrue(self.in_use())

    def test_a_lease_that_lapses_after_its_runner_left_releases_no_later_runner(self):
        self.lease.renew("brain-chat", PC_MODEL, pc_lease.BETWEEN_REPLIES_SECONDS)
        self.assertTrue(self.in_use())
        self.running = set()
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS + 1)
        self.assertFalse(self.in_use())
        self.clock.advance(3600)
        self.running, self.runner = {PC_MODEL}, "5151:9100"
        self.assertTrue(self.in_use())
        self.assertTrue(self.in_use())

    def test_a_lease_that_lapses_unchecked_releases_no_runner_it_never_saw(self):
        self.running = set()
        self.lease.renew("brain-chat", PC_MODEL, pc_lease.BETWEEN_REPLIES_SECONDS)
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS + 1)
        self.running, self.runner = {PC_MODEL}, "5151:9100"
        self.assertTrue(self.in_use())

    def test_ending_a_session_releases_only_the_runner_there_at_the_time(self):
        self.lease.renew("tab", PC_MODEL)
        self.running = set()
        self.lease.end("tab")
        self.running, self.runner = {PC_MODEL}, "5151:9100"
        self.assertTrue(self.in_use())

    def test_a_runner_a_lease_less_client_starts_after_the_last_renewal_is_not_released(self):
        self.lease.renew("brain-chat", PC_MODEL, pc_lease.BETWEEN_REPLIES_SECONDS)
        self.running = set()
        self.clock.advance(180)
        self.assertFalse(self.in_use())
        self.running, self.runner = {PC_MODEL}, "5151:9100"
        self.clock.advance(20)
        self.assertTrue(self.in_use())
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS)
        self.assertTrue(self.in_use())
        self.clock.advance(3600)
        self.assertTrue(self.in_use())

    def test_a_release_ends_with_its_runner_so_a_reused_identity_is_protected(self):
        self.lease.renew("tab", PC_MODEL)
        self.clock.advance(pc_lease.LEASE_SECONDS + 1)
        self.assertFalse(self.in_use())
        self.running = set()
        self.assertFalse(self.in_use())
        self.running = {PC_MODEL}
        self.assertTrue(self.in_use())

    def test_a_lease_on_another_pc_model_does_not_release_this_one(self):
        self.lease.renew("tab", "other-pc-model:latest")
        self.lease.end("tab")
        self.assertTrue(self.in_use())


class BackgroundResumes(LeaseFixture):
    def setUp(self):
        super().setUp()
        self.lease.renew("tab", PC_MODEL)

    def lapse(self):
        self.clock.advance(pc_lease.LEASE_SECONDS + 1)

    def test_queued_tasks_are_claimed_again_once_the_lease_lapses(self):
        with unittest.mock.patch.object(background_tasks.store, "claim_next_task", return_value=None) as claim:
            background_tasks.worker_step()
            claim.assert_not_called()
            self.lapse()
            background_tasks.worker_step()
        claim.assert_called_once()

    def test_a_waiting_background_call_carries_on_when_renewals_stop(self):
        sleeps = []

        def time_passes(seconds):
            sleeps.append(seconds)
            if len(sleeps) > 10:
                raise AssertionError("still waiting for a PC session that stopped renewing")
            self.clock.advance(pc_lease.LEASE_SECONDS / 2)

        with unittest.mock.patch.object(engine_guard.time, "sleep", side_effect=time_passes), engine_guard.background():
            engine_guard.wait_for_manual_rpc(MAIN)
        self.assertLessEqual(len(sleeps), 3)

    def test_the_wait_estimate_and_the_room_stop_seeing_the_pc_model(self):
        config = {"jobs": {"gpu_lock": os.path.join(_scratch, "no-such-lock")}}
        self.assertEqual(gpu_wait.checked_busy(config, 0).reason, gpu_wait.PC_MODEL)
        self.assertTrue(engine_guard.OutsideWork().is_busy())
        self.lapse()
        self.assertIsNone(gpu_wait.checked_busy(config, 0))
        self.assertFalse(engine_guard.OutsideWork().is_busy())

    def test_the_main_model_comes_back_when_renewals_stop(self):
        loaded = []
        with unittest.mock.patch.object(engine_guard.time, "sleep", side_effect=lambda seconds: self.lapse()), \
                unittest.mock.patch.object(models, "make_room", side_effect=lambda name, budget: loaded.append(("room", name))), \
                unittest.mock.patch.object(models, "for_runner", side_effect=lambda config, body: body), \
                unittest.mock.patch.object(model_choice, "is_main_wanted_elsewhere", return_value=False), \
                unittest.mock.patch.object(connections, "load_config", side_effect=OSError("not read")), \
                unittest.mock.patch.object(connections, "http_json",
                                           side_effect=lambda url, body=None, **_: loaded.append(("load", body["model"]))), \
                unittest.mock.patch.object(model_choice, "main_reload", model_choice.OneReload()), \
                self.assertLogs("brain", "INFO"):
            model_choice.reload_main_model({"model": MAIN, "keep_alive": -1}).join(WAIT)
        self.assertEqual(loaded, [("room", MAIN), ("load", MAIN)])


LINK = "4711"


class Runner:
    def __init__(self):
        self.counters = STILL
        self.readable = True
        self.connected = False
        self.identity = "4242:9000"
        self.link = models.LinkCounters(100, 100, 0, 0)
        self.link_readable = True

    def busy(self):
        self.counters = tuple(count + 1 for count in self.counters)

    def moves_bytes(self):
        self.link = self.link._replace(acked=self.link.acked + 1000, received=self.link.received + 10)

    def retransmits(self):
        self.link = self.link._replace(queued=4096, retransmits=self.link.retransmits + 1)

    def __call__(self):
        links = {LINK: self.link} if self.connected and self.link_readable else None
        return models.RunnerActivity(self.counters if self.readable else None, self.connected, self.identity, links)


class PcSessionTurn(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.lease = pc_lease.PcLease(self.clock)
        self.runner = Runner()

    def session(self, **extra) -> pc_turn.PcTurn:
        session = pc_turn.PcTurn(PC_MODEL, lease=self.lease, activity=self.runner, **extra)
        session.start()
        return session

    def wait(self, session, seconds, busy=False, moving=False):
        for _ in range(int(seconds // pc_turn.RENEW_EVERY_SECONDS)):
            self.clock.advance(pc_turn.RENEW_EVERY_SECONDS)
            if busy:
                self.runner.busy()
            if moving:
                self.runner.moves_bytes()
            session.tick()
        self.clock.advance(seconds % pc_turn.RENEW_EVERY_SECONDS)

    def test_a_tool_step_keeps_the_lease_while_the_app_is_open(self):
        session = self.session()
        session.call_started(PC_MODEL)
        session.call_ended(PC_MODEL)
        self.wait(session, pc_turn.PATIENCE_SECONDS * 2)
        self.assertTrue(self.lease.holds_for(session.holder))
        self.assertEqual(session.stop_reason(), "")

    def test_a_cold_model_loading_for_minutes_is_not_cut_while_the_runner_works(self):
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_lease.READING_SECONDS * 3, busy=True)
        self.assertEqual(session.stop_reason(), "")
        self.assertTrue(self.lease.holds_for(session.holder))

    def test_a_runner_that_stops_working_before_the_first_line_means_the_pc_is_gone(self):
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_lease.READING_SECONDS, busy=True)
        self.wait(session, pc_turn.PC_QUIET_SECONDS - pc_turn.RENEW_EVERY_SECONDS)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2)
        self.assertIn("stopped answering", session.stop_reason())

    def test_when_the_pc_connection_cannot_be_watched_only_the_patience_ceiling_cuts(self):
        self.runner.connected = None
        session = self.session()
        session.call_started(PC_MODEL)
        session.heard()
        self.wait(session, pc_turn.PATIENCE_SECONDS - pc_turn.RENEW_EVERY_SECONDS)
        self.assertEqual(session.stop_reason(), "")
        self.assertTrue(self.lease.holds_for(session.holder))
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2)
        self.assertIn("stopped answering", session.stop_reason())

    def test_the_patience_ceiling_comes_from_brain_json(self):
        self.assertEqual(pc_turn.patience({pc_turn.PATIENCE_SETTING: 3600}), 3600)
        for wrong in (0, -5, "long", True, None):
            with self.subTest(setting=wrong):
                self.assertEqual(pc_turn.patience({pc_turn.PATIENCE_SETTING: wrong}), pc_turn.PATIENCE_SECONDS)
        self.runner.readable, self.runner.connected = False, None
        session = self.session(patience_seconds=60)
        session.call_started(PC_MODEL)
        self.wait(session, 65)
        self.assertIn("stopped answering", session.stop_reason())

    def test_a_connected_pc_that_moves_no_bytes_is_gone_after_the_quiet_window(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_turn.PC_QUIET_SECONDS - pc_turn.RENEW_EVERY_SECONDS)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2)
        self.assertIn("stopped answering", session.stop_reason())
        session.settle()
        self.assertFalse(self.lease.holds_for(session.holder))

    def test_bytes_moving_to_and_from_the_pc_keep_a_reply_with_no_lines_going(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_lease.READING_SECONDS * 3, moving=True)
        self.assertEqual(session.stop_reason(), "")
        self.assertTrue(self.lease.holds_for(session.holder))

    def test_connected_with_unreadable_counters_waits_the_connected_silence_limit(self):
        self.runner.connected, self.runner.link_readable = True, False
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_turn.CONNECTED_SILENCE_SECONDS - pc_turn.RENEW_EVERY_SECONDS)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2)
        self.assertIn("stopped answering", session.stop_reason())

    def test_the_connected_silence_limit_comes_from_brain_json_and_stays_under_the_patience(self):
        self.assertEqual(pc_turn.connected_silence({pc_turn.CONNECTED_SILENCE_SETTING: 900}), 900)
        self.assertEqual(pc_turn.connected_silence({pc_turn.CONNECTED_SILENCE_SETTING: "x"}),
                         pc_turn.CONNECTED_SILENCE_SECONDS)
        self.runner.connected, self.runner.link_readable = True, False
        session = self.session(patience_seconds=300, connected_silence_seconds=900)
        session.call_started(PC_MODEL)
        self.wait(session, 310)
        self.assertIn("stopped answering", session.stop_reason())

    def test_retransmits_rising_with_data_queued_mean_the_pc_is_gone(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2, moving=True)
        self.runner.retransmits()
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS)
        self.assertEqual(session.stop_reason(), "")
        self.runner.retransmits()
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS)
        self.assertIn("stopped answering", session.stop_reason())

    def test_a_lossy_upload_that_retransmits_while_the_pc_acknowledges_bytes_is_not_cut(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        for _ in range(int(pc_turn.PC_QUIET_SECONDS * 2 // pc_turn.RENEW_EVERY_SECONDS)):
            self.clock.advance(pc_turn.RENEW_EVERY_SECONDS)
            self.runner.moves_bytes()
            self.runner.retransmits()
            session.tick()
        self.assertEqual(session.stop_reason(), "")
        self.assertTrue(self.lease.holds_for(session.holder))

    def test_bytes_are_compared_with_the_last_readable_look_when_ss_fails_in_between(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        for look in range(int(pc_turn.PC_QUIET_SECONDS * 2 // pc_turn.RENEW_EVERY_SECONDS)):
            self.clock.advance(pc_turn.RENEW_EVERY_SECONDS)
            self.runner.link_readable = look % 2 == 0
            self.runner.moves_bytes()
            session.tick()
        self.assertEqual(session.stop_reason(), "")

    def test_bytes_seen_only_after_a_long_unreadable_stretch_do_not_reset_the_quiet_window(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, 100, moving=True)
        self.runner.link_readable = False
        self.runner.moves_bytes()
        self.wait(session, 300)
        self.assertEqual(session.stop_reason(), "")
        self.runner.link_readable = True
        self.wait(session, 70)
        self.assertIn("stopped answering", session.stop_reason())

    def test_a_link_still_moving_after_a_long_unreadable_stretch_is_not_cut(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, 100, moving=True)
        self.runner.link_readable = False
        self.wait(session, 400, moving=True)
        self.runner.link_readable = True
        self.wait(session, 100, moving=True)
        self.assertEqual(session.stop_reason(), "")
        self.assertTrue(self.lease.holds_for(session.holder))

    def test_the_quiet_window_comes_from_brain_json(self):
        self.assertEqual(pc_turn.quiet_window({pc_turn.PC_QUIET_SETTING: 300}), 300)
        for wrong in (0, -5, "long", True, None):
            with self.subTest(setting=wrong):
                self.assertEqual(pc_turn.quiet_window({pc_turn.PC_QUIET_SETTING: wrong}), pc_turn.PC_QUIET_SECONDS)
        self.runner.connected = True
        session = self.session(quiet_seconds=300)
        session.call_started(PC_MODEL)
        self.wait(session, 295)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2)
        self.assertIn("stopped answering", session.stop_reason())

    def test_the_quiet_window_stays_under_the_patience(self):
        self.runner.connected = True
        session = self.session(quiet_seconds=900, patience_seconds=300)
        session.call_started(PC_MODEL)
        self.wait(session, 310)
        self.assertIn("stopped answering", session.stop_reason())

    def test_a_new_runner_that_has_not_connected_yet_is_not_cut_as_lost(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2, moving=True)
        self.runner.identity, self.runner.connected = "5151:9100", False
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 4, busy=True)
        self.assertEqual(session.stop_reason(), "")

    def test_losing_the_connection_to_the_pc_cuts_the_reply_early(self):
        self.runner.connected = True
        session = self.session()
        session.call_started(PC_MODEL)
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2, busy=True, moving=True)
        self.runner.connected = False
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS, busy=True)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS, busy=True)
        self.assertIn("stopped answering", session.stop_reason())

    def test_even_an_open_connection_is_cut_after_the_patience_ceiling_with_no_line(self):
        self.runner.connected = True
        session = self.session(patience_seconds=600)
        session.call_started(PC_MODEL)
        self.wait(session, 600 - pc_turn.RENEW_EVERY_SECONDS, busy=True)
        self.assertEqual(session.stop_reason(), "")
        self.wait(session, pc_turn.RENEW_EVERY_SECONDS * 2, busy=True)
        self.assertIn("stopped answering", session.stop_reason())

    def test_a_call_to_another_model_during_the_turn_is_not_a_sign_of_life(self):
        session = self.session()
        self.assertIsNone(session.call_started(MAIN))
        session.call_ended(MAIN)
        self.assertFalse(session.calling)


class PcReplies(LeaseFixture):
    def setUp(self):
        super().setUp()
        self.worker = FakeWorker()
        self.addCleanup(self.worker.stop)
        self.hub = FakeHub((SAVE, LOOK))
        self.claim = unittest.mock.Mock(return_value=None)
        patches = [unittest.mock.patch.object(engine_guard, "ARTY_ENGINE_URL", self.worker.url),
                   unittest.mock.patch.object(connections, "ARTY_ENGINE_URL", self.worker.url),
                   unittest.mock.patch.object(agent_loop, "ARTY_ENGINE_URL", self.worker.url),
                   unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(CONFIG)),
                   unittest.mock.patch.object(connections, "hub", self.hub),
                   unittest.mock.patch.object(models, "budget_for", return_value=0),
                   unittest.mock.patch.object(models, "find", return_value=None),
                   unittest.mock.patch.object(main_calls, "read_main", return_value=None),
                   unittest.mock.patch.object(agent_loop, "current_context", return_value=""),
                   unittest.mock.patch.object(agent_loop, "system_prompt", return_value=""),
                   unittest.mock.patch.object(policy, "tools_of_groups", side_effect=lambda tools, *args, **kwargs: tools),
                   unittest.mock.patch.object(pc_turn, "RENEW_EVERY_SECONDS", 0.05),
                   unittest.mock.patch.object(background_tasks.store, "claim_next_task", self.claim)]
        for patch in patches:
            patch.start()

    def reply(self, messages, model=PC_MODEL, client_is_here=None, turn=TURN) -> dict:
        state = {"messages": messages, "context": {}}
        with main_calls.answering_while(client_is_here or (lambda: True)), \
                pc_turn.turn(pc_turn.turn_key("app-key", "", "android", turn)):
            outcome = agent_loop.run_agent({**CONFIG, "model": model}, state, run=agent_loop.AgentRun())
        return {**outcome, "state": state}

    def reply_in_the_background(self, messages, client_is_here=None, turn=TURN):
        result = {}
        thread = threading.Thread(
            target=lambda: result.update(self.reply(messages, client_is_here=client_is_here, turn=turn)), daemon=True)
        thread.start()
        return thread, result

    def silence_outlasts_the_lease(self, thread):
        for _ in range(PIECES_IN_FLIGHT):
            thread.join(STEP_SECONDS)
            self.clock.advance(pc_turn.PC_QUIET_SECONDS + 1)
            thread.join(STEP_SECONDS)
            if not thread.is_alive():
                return

    def runner_works(self):
        self.counters = tuple(count + 1 for count in self.counters)

    def assert_cut_off(self, thread, result, reason):
        thread.join(WAIT)
        self.assertFalse(thread.is_alive(), "the reply was left hanging")
        self.assertTrue(result["incomplete"])
        self.assertIn("(This reply is incomplete: ", result["answer"])
        self.assertIn(reason, result["answer"])
        self.assertEqual(result["tools_used"][-1], pc_lease.INCOMPLETE_TOOL)
        self.assertTrue(self.worker.hung_up.wait(WAIT), "the engine call was not hung up")

    def test_the_pc_powering_off_mid_reply_cuts_it_short_and_frees_the_gpu(self):
        self.worker.scripts.append([piece("The first "), piece("half "), SILENT])
        thread, result = self.reply_in_the_background(user("tell me a long story"))
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        self.assertTrue(self.in_use())
        background_tasks.worker_step()
        self.claim.assert_not_called()
        self.silence_outlasts_the_lease(thread)
        self.assert_cut_off(thread, result, f"the PC running {PC_MODEL} stopped answering")
        self.assertFalse(self.in_use())
        background_tasks.worker_step()
        self.claim.assert_called_once()

    def test_closing_the_tab_mid_reply_cuts_it_short_and_releases_at_once(self):
        here = threading.Event()
        here.set()
        self.worker.scripts.append([piece("The first "), SILENT])
        thread, result = self.reply_in_the_background(user("tell me a long story"), here.is_set)
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        self.assertTrue(self.in_use())
        here.clear()
        self.assert_cut_off(thread, result, pc_turn.CLIENT_LEFT)
        self.assertFalse(self.in_use())

    def test_a_slow_cold_prompt_read_is_never_cut_while_the_runner_works(self):
        self.worker.scripts.append([SILENT])
        thread, result = self.reply_in_the_background(user("read all of this first"))
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        for _ in range(PIECES_IN_FLIGHT + 2):
            self.runner_works()
            thread.join(STEP_SECONDS)
            self.clock.advance(pc_turn.PC_QUIET_SECONDS - 1)
            thread.join(STEP_SECONDS)
            self.assertTrue(thread.is_alive(), "a working PC was cut off")
            self.assertTrue(self.in_use())
        self.assertGreater(self.clock.now - 1000.0, pc_lease.READING_SECONDS * 3)
        self.silence_outlasts_the_lease(thread)
        self.assert_cut_off(thread, result, "stopped answering")

    def test_a_pc_reply_counts_as_outside_work_before_its_runner_appears(self):
        self.running = set()
        self.worker.scripts.append([SILENT])
        thread, result = self.reply_in_the_background(user("read all of this first"))
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        self.assertTrue(engine_guard.outside_work.is_busy())
        self.assertEqual(engine_guard.outside_work.quiet_for(), 0.0)
        self.silence_outlasts_the_lease(thread)
        thread.join(WAIT)
        self.assertFalse(engine_guard.outside_work.is_busy())

    def test_a_finished_reply_keeps_the_reservation_between_replies_then_lets_go(self):
        self.worker.scripts.append([piece("All "), piece("done.", True)])
        outcome = self.reply(user("say hi"))
        self.assertEqual(outcome["answer"], "All done.")
        self.assertNotIn(pc_lease.INCOMPLETE_TOOL, outcome["tools_used"])
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS - 1)
        self.assertTrue(self.in_use())
        self.clock.advance(2)
        self.assertFalse(self.in_use())

    def cut_off_after_saving(self, asked, turn=TURN):
        self.worker.scripts += [[tool_call(SAVE, SAVED)], [piece("Saved "), SILENT]]
        thread, result = self.reply_in_the_background(copy.deepcopy(asked), turn=turn)
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        self.silence_outlasts_the_lease(thread)
        self.assert_cut_off(thread, result, "stopped answering")
        self.assertEqual(self.hub.calls, [(SAVE, SAVED)])
        return result

    def test_the_cut_off_reply_lists_the_action_that_already_ran(self):
        result = self.cut_off_after_saving(user("remember that Robin likes tea"))
        self.assertIn(f"- {SAVE}: ok", result["answer"])
        self.assertIn("I won't repeat them if you send the same message again", result["answer"])

    def resend(self, asked, model=MAIN, turn=TURN) -> list[str]:
        self.worker.scripts += [[tool_call(SAVE, SAVED)], [piece("Already saved.", True)]]
        outcome = self.reply(copy.deepcopy(asked), model=model, turn=turn)
        return [message["content"] for message in outcome["state"]["messages"] if message.get("role") == "tool"]

    def test_a_reconnect_resending_the_same_turn_does_not_repeat_the_action(self):
        asked = user("remember that Robin likes tea")
        self.cut_off_after_saving(asked)
        for model in (MAIN, PC_MODEL):
            with self.subTest(model=model):
                results = self.resend(asked, model)
                self.assertEqual(self.hub.calls, [(SAVE, SAVED)])
                self.assertTrue(results[0].startswith(f"Not run again: {SAVE} already ran"), results)
                self.assertIn("likes tea", results[0])

    def test_a_main_model_turn_that_broke_after_an_action_does_not_repeat_it_when_sent_again(self):
        asked = user("remember that Robin likes tea")
        self.worker.scripts += [[tool_call(SAVE, SAVED)]]
        with unittest.mock.patch.object(agent_loop, "note_a_desktop_sign_in", side_effect=RuntimeError("engine fell over")):
            with self.assertRaises(RuntimeError):
                self.reply(copy.deepcopy(asked), model=MAIN)
        results = self.resend(asked)
        self.assertEqual(self.hub.calls, [(SAVE, SAVED)])
        self.assertTrue(results[0].startswith(f"Not run again: {SAVE} already ran"), results)

    def test_a_main_model_turn_writes_its_steps_into_the_turn_record(self):
        key = pc_turn.turn_key("app-key", "", "android", TURN)
        record, _ = turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)
        self.worker.scripts += [[tool_call(SAVE, SAVED)], [piece("Saved.", True)]]
        self.reply(user("remember that Robin likes tea"), model=MAIN)
        self.assertEqual([(step.name, step.state) for step in record.steps], [(SAVE, "confirmed")])
        self.assertEqual(turn_records.confirmed_step(record)["name"], SAVE)

    def test_a_new_turn_with_the_same_words_may_run_the_action(self):
        asked = user("remember that Robin likes tea")
        self.cut_off_after_saving(asked)
        self.resend(asked, turn="turn-2")
        self.assertEqual(self.hub.calls, [(SAVE, SAVED), (SAVE, SAVED)])

    def test_a_resend_whose_app_note_changed_is_still_not_repeated(self):
        said = "remember that Robin likes tea\n<context>the phone is at 57% battery, not charging</context>"
        self.cut_off_after_saving(user(said))
        results = self.resend(user(said.replace("57%", "56%")))
        self.assertEqual(self.hub.calls, [(SAVE, SAVED)])
        self.assertTrue(results[0].startswith("Not run again"), results)

    def test_a_resend_that_finishes_keeps_the_cut_off_steps_for_the_next_resend(self):
        asked = user("remember that Robin likes tea")
        self.cut_off_after_saving(asked)
        self.resend(asked)
        results = self.resend(asked)
        self.assertEqual(self.hub.calls, [(SAVE, SAVED)])
        self.assertTrue(results[0].startswith("Not run again"), results)

    def test_a_chat_that_sends_no_turn_id_keeps_no_record_of_its_steps(self):
        asked = user("remember that Robin likes tea")
        self.cut_off_after_saving(asked, turn=None)
        self.resend(asked, turn=None)
        self.assertEqual(self.hub.calls, [(SAVE, SAVED), (SAVE, SAVED)])

    def test_a_look_up_may_run_again_on_a_reconnect(self):
        asked = user("what do you know about Robin?")
        self.worker.scripts += [[tool_call(LOOK, {"query": "Robin"})], [piece("Robin ", False), SILENT]]
        thread, result = self.reply_in_the_background(copy.deepcopy(asked))
        self.assertTrue(self.worker.went_silent.wait(WAIT))
        self.silence_outlasts_the_lease(thread)
        self.assert_cut_off(thread, result, "stopped answering")
        self.worker.scripts += [[tool_call(LOOK, {"query": "Robin"})], [piece("Robin likes tea.", True)]]
        self.reply(copy.deepcopy(asked), model=MAIN)
        self.assertEqual(len(self.hub.calls), 2)


class StepsOfACutOffReply(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.ledger = pc_turn.StepLedger(self.clock)

    def test_an_action_started_but_not_finished_is_not_started_again(self):
        self.ledger.begin("key", "first")
        self.ledger.started("key", "first", SAVE, SAVED)
        self.ledger.end("key", "first", cut_off=True)
        earlier = self.ledger.earlier("key", "second", SAVE)
        self.assertEqual(len(earlier), 1)
        self.assertTrue(pc_turn.not_repeated(SAVE, earlier).startswith(f"Not run again: {SAVE} was already started"))

    def test_the_same_attempt_may_repeat_its_own_steps(self):
        self.ledger.begin("key", "first")
        step = self.ledger.started("key", "first", SAVE, SAVED)
        self.ledger.finished(step, "ok", acted=True)
        self.assertEqual(self.ledger.earlier("key", "first", SAVE), [])

    def test_a_step_that_did_not_act_is_forgotten(self):
        self.ledger.begin("key", "first")
        step = self.ledger.started("key", "first", SAVE, SAVED)
        self.ledger.finished(step, "Refused: not allowed", acted=False)
        self.ledger.end("key", "first", cut_off=True)
        self.assertEqual(self.ledger.earlier("key", "second", SAVE), [])

    def test_a_finished_reply_forgets_its_steps(self):
        self.ledger.begin("key", "first")
        step = self.ledger.started("key", "first", SAVE, SAVED)
        self.ledger.finished(step, "ok", acted=True)
        self.ledger.end("key", "first", cut_off=False)
        self.assertEqual(self.ledger.earlier("key", "second", SAVE), [])

    def test_kept_steps_are_forgotten_after_an_hour(self):
        self.ledger.begin("key", "first")
        step = self.ledger.started("key", "first", SAVE, SAVED)
        self.ledger.finished(step, "ok", acted=True)
        self.ledger.end("key", "first", cut_off=True)
        self.clock.advance(pc_turn.KEEP_STEPS_SECONDS - 1)
        self.assertEqual(len(self.ledger.earlier("key", "second", SAVE)), 1)
        self.clock.advance(2)
        self.assertEqual(self.ledger.earlier("key", "second", SAVE), [])

    def test_reads_are_not_recorded(self):
        self.ledger.begin("key", "first")
        self.assertIsNone(self.ledger.started("key", "first", LOOK, {"query": "Robin"}))
        self.assertIsNone(self.ledger.started("key", "first", "use_tools", {}))

    def test_only_tools_that_change_something_count_as_actions(self):
        for name in ("workspace__gmail_search", "email_inbox", "email_read", "week_recap", "list_tasks", "list_models",
                     "weather", "calendar_events", "note_search", LOOK, "research__web_search", "time__get_current_time",
                     "workspace__read_file", "homelab__service_status", "use_tools", "homelab__nextcloud_list",
                     "homelab__nextcloud_get", "homelab__nextcloud_search", "homelab__list_desktop_snapshots",
                     "homelab__proxmox_status", "homelab__pufferpanel_servers", "homelab__diagnose",
                     "homelab__weekly_report", "tasks_today", "keep_search", "read_later_list",
                     "home_devices"):
            with self.subTest(read=name):
                self.assertFalse(pc_turn.is_an_action(name))
        for name in ("email_send", "workspace__gmail_send", SAVE, "memory__delete_entities", "calendar_add",
                     "calendar_app_cancel", "list_add", "note_save", "schedule_task", "send_file",
                     "workspace__run_command", "workspace__browser_click", "homelab__restart_guest",
                     "workspace__window_action", "homelab__snapshot_desktop", "quiz_mark", "quiz_next", "research__git",
                     "workspace__youtube_play", "workspace__browser_play", "workspace__browser_open", "convert_file",
                     "research__reindex_library", "a_tool_added_tomorrow__do_something", "homelab__nextcloud_upload",
                     "homelab__start_guest", "homelab__pufferpanel_power", "tasks_add", "tasks_done", "keep_add",
                     "read_later_add", "home_control"):
            with self.subTest(action=name):
                self.assertTrue(pc_turn.is_an_action(name))

    def test_a_finished_attempt_forgets_only_its_own_steps(self):
        self.ledger.begin("key", "first")
        self.ledger.finished(self.ledger.started("key", "first", SAVE, SAVED), "ok", acted=True)
        self.ledger.end("key", "first", cut_off=True)
        self.ledger.begin("key", "second")
        self.ledger.begin("key", "third")
        self.ledger.finished(self.ledger.started("key", "third", "email_send", {}), "sent", acted=True)
        self.ledger.end("key", "second", cut_off=False)
        self.assertEqual(len(self.ledger.earlier("key", "fourth", SAVE)), 1)
        self.assertEqual(len(self.ledger.earlier("key", "fourth", "email_send")), 1)
        self.ledger.end("key", "third", cut_off=False)
        self.assertEqual(self.ledger.earlier("key", "fourth", "email_send"), [])
        self.clock.advance(pc_turn.KEEP_STEPS_SECONDS + 1)
        self.assertEqual(self.ledger.earlier("key", "fourth", SAVE), [])

    def test_with_no_turn_key_nothing_is_recorded_or_refused(self):
        self.ledger.begin("", "first")
        self.assertIsNone(self.ledger.started("", "first", SAVE, SAVED))
        self.assertEqual(self.ledger.earlier("", "second", SAVE), [])

    def test_the_turn_key_needs_the_client_s_turn_id_and_keeps_callers_apart(self):
        self.assertEqual(pc_turn.turn_key("app-key", "chat", "android", None), "")
        self.assertEqual(pc_turn.turn_key("app-key", "chat", "android", "  "), "")
        self.assertEqual(pc_turn.turn_key("app-key", "chat", "android", "x" * 101), "")
        one = pc_turn.turn_key("app-key", "chat", "android", TURN)
        self.assertEqual(one, pc_turn.turn_key("app-key", "chat", "android", TURN))
        self.assertNotEqual(one, pc_turn.turn_key("other-key", "chat", "android", TURN))
        self.assertNotEqual(one, pc_turn.turn_key("app-key", "other-chat", "android", TURN))
        self.assertNotEqual(one, pc_turn.turn_key("app-key", "chat", "desktop", TURN))

    def test_the_brain_reads_the_turn_id_from_the_request_or_its_header(self):
        caller = brain.Caller("app-key", "chat")
        self.assertEqual(brain.turn_key_for(caller, {"turn_id": TURN}),
                         brain.turn_key_for(caller, {}, TURN))
        self.assertEqual(brain.turn_key_for(caller, {}), "")


class FreshAutoAfterACutOff(unittest.TestCase):
    def setUp(self):
        run_offline(self)
        self.clock = FakeClock()
        self.lease = pc_lease.PcLease(self.clock)
        for patch in (unittest.mock.patch.object(pc_lease, "lease", self.lease),
                      unittest.mock.patch.object(models, "manual_rpc_names", return_value={PC_MODEL}),
                      unittest.mock.patch.object(models, "manual_rpc_runners", return_value={PC_MODEL: RUNNER})):
            patch.start()

    def test_a_server_only_auto_request_answers_while_the_stale_pc_runner_is_still_listed(self):
        self.lease.renew("cut-off-reply", PC_MODEL)
        self.lease.end("cut-off-reply")
        self.assertFalse(models.manual_rpc_in_use())
        picks = []
        answer, tools_used, _, _ = brain.run_turn(user("tell me a story about a fox"), auto_choice.AUTO_ID,
                                                  on_model=picks.append)
        self.assertEqual(answer, "Here you go.")
        self.assertEqual(self.engine.bodies[-1]["model"], MAIN)
        self.assertEqual((picks[0]["model"], picks[0]["auto"]), (MAIN, True))
        self.assertNotIn(pc_lease.INCOMPLETE_TOOL, tools_used)


class Reports(unittest.TestCase):
    def test_a_cut_off_reply_is_reported_as_incomplete(self):
        self.assertTrue(auto_choice.turn_report({}, {}, [SAVE, pc_lease.INCOMPLETE_TOOL])["incomplete"])
        self.assertNotIn("incomplete", auto_choice.turn_report({}, {}, [SAVE]))


class MakingRoom(LeaseFixture):
    def test_making_room_never_unloads_a_pc_runner(self):
        unloaded = []
        running = [{"name": PC_MODEL, "size_vram": 9}, {"name": "helper:4b", "size_vram": 9}]

        def engine(path, body=None, timeout=30):
            if path == "/api/ps":
                return {"models": [] if unloaded else running}
            unloaded.append(body["model"])
            return {}

        with unittest.mock.patch.object(models, "_engine", side_effect=engine), \
                unittest.mock.patch.object(models, "_size_on_card", return_value=10):
            self.assertEqual(models.make_room(MAIN, 20), ["helper:4b"])
        self.assertEqual(unloaded, ["helper:4b"])


class SessionRoute(LeaseFixture):
    def post(self, body, viewer=pc_lease.MAIN_KEY):
        return app_api.answer("POST", ["v1", "pc-session"], {}, body, viewer)

    def test_only_the_key_that_took_a_session_or_the_main_key_can_change_it(self):
        taken = {"holder": "starfire-chat-1", "state": pc_lease.REPLYING, "model": PC_MODEL}
        self.assertEqual(self.post(taken, "device-key")[0], 200)
        ended = {"holder": "starfire-chat-1", "state": pc_lease.ENDED}
        self.assertEqual(self.post(ended, "stranger-key")[0], 409)
        self.assertEqual(self.post(taken, "stranger-key")[0], 409)
        self.assertTrue(self.in_use())
        self.assertEqual(self.post(ended, "device-key"), (200, {"leased": False, "seconds": 0}))
        self.assertFalse(self.in_use())
        self.post(taken, "device-key")
        self.assertEqual(self.post(ended)[0], 200)
        self.assertFalse(self.in_use())

    def test_a_replying_session_holds_the_reservation_until_it_stops_renewing(self):
        status, answer = self.post({"holder": "starfire-chat-1", "state": pc_lease.REPLYING, "model": PC_MODEL})
        self.assertEqual((status, answer), (200, {"leased": True, "seconds": pc_lease.LEASE_SECONDS}))
        self.assertTrue(self.in_use())
        self.clock.advance(pc_lease.LEASE_SECONDS + 1)
        self.assertFalse(self.in_use())

    def test_between_replies_the_session_holds_longer(self):
        status, answer = self.post({"holder": "starfire-chat-1", "state": pc_lease.BETWEEN_REPLIES,
                                    "model": PC_MODEL.removesuffix(":latest")})
        self.assertEqual((status, answer["seconds"]), (200, pc_lease.BETWEEN_REPLIES_SECONDS))
        self.clock.advance(pc_lease.BETWEEN_REPLIES_SECONDS - 1)
        self.assertTrue(self.in_use())

    def test_reading_the_prompt_or_a_tool_step_holds_longer_than_replying(self):
        status, answer = self.post({"holder": "starfire-chat-1", "state": pc_lease.READING, "model": PC_MODEL})
        self.assertEqual((status, answer["seconds"]), (200, pc_lease.READING_SECONDS))
        self.clock.advance(pc_lease.READING_SECONDS - 1)
        self.assertTrue(self.in_use())
        self.clock.advance(2)
        self.assertFalse(self.in_use())

    def test_an_ended_session_releases_at_once(self):
        self.post({"holder": "starfire-chat-1", "state": pc_lease.REPLYING, "model": PC_MODEL})
        self.assertEqual(self.post({"holder": "starfire-chat-1", "state": pc_lease.ENDED}),
                         (200, {"leased": False, "seconds": 0}))
        self.assertFalse(self.in_use())

    def test_a_session_on_a_server_model_takes_no_lease(self):
        self.assertEqual(self.post({"holder": "starfire-chat-1", "state": pc_lease.REPLYING, "model": MAIN}),
                         (200, {"leased": False, "seconds": 0}))
        self.assertEqual(self.lease.holds, {})

    def test_a_malformed_renewal_is_refused(self):
        for body in ({"holder": "bad holder", "state": pc_lease.REPLYING, "model": PC_MODEL},
                     {"holder": "x" * 101, "state": pc_lease.REPLYING, "model": PC_MODEL},
                     {"holder": "ok", "state": "forever", "model": PC_MODEL},
                     {"holder": "ok", "state": pc_lease.REPLYING},
                     {"holder": ["ok"], "state": pc_lease.ENDED}, None, ["ok"], "ok"):
            with self.subTest(body=body):
                self.assertEqual(self.post(body)[0], 400)
        self.assertEqual(self.lease.holds, {})

    def test_other_methods_are_not_this_route(self):
        self.assertIsNone(app_api.answer("GET", ["v1", "pc-session"], {}, None))


if __name__ == "__main__":
    unittest.main()
