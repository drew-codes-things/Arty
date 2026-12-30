import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-manual-rpc-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import background_tasks  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import lectures  # noqa: E402
import memory_facts  # noqa: E402
import model_choice  # noqa: E402
import models  # noqa: E402
import pc_lease  # noqa: E402

PC_MODEL = "qwen3-dual-gpu:latest"
MAIN = "main-model:27b"


def runner_line(alias: str, with_workers: bool) -> bytes:
    arguments = ["/srv/ai/arty-engine/runtime/server", "--model", "/models/blob", "-a", alias]
    if with_workers:
        arguments += ["--rpc", "192.0.2.10:50052"]
    return "\0".join(arguments).encode() + b"\0"


class ManualRpcFixture(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_scratch))
        self.config_file = self.folder / "brain.json"
        self.proc = self.folder / "proc"
        self.proc.mkdir()
        self.write_config({"model": MAIN, "manual_rpc_models": [PC_MODEL]})
        self.lease = pc_lease.PcLease(runners=lambda: models.manual_rpc_runners(self.proc))
        self.lease.renew("open-tab", PC_MODEL)
        for patcher in (mock.patch.object(models, "CONFIG_FILE", str(self.config_file)),
                        mock.patch.object(pc_lease, "lease", self.lease)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_config(self, config) -> None:
        self.config_file.write_text(json.dumps(config))

    def add_process(self, pid: int, line: bytes) -> None:
        folder = self.proc / str(pid)
        folder.mkdir()
        (folder / "cmdline").write_bytes(line)

    def in_use(self) -> bool:
        return models.manual_rpc_in_use(self.proc)


SS_RECORD = ("ESTAB      0      {queued}     192.168.0.10:40000   192.0.2.10:50052 uid:0 ino:{inode} sk:1 <->\n"
             "\t ts sack cubic wscale:10,10 rto:204 rtt:0.027/0.015 mss:1448 cwnd:10 bytes_sent:5000 "
             "bytes_acked:{acked} bytes_received:{received} segs_out:4 {retrans}lastsnd:204 rcv_space:65495\n")


class RunnerActivity(ManualRpcFixture):
    def setUp(self):
        super().setUp()
        self.listed = ""
        patcher = mock.patch.object(models.subprocess, "run",
                                    side_effect=lambda *args, **kwargs: mock.Mock(stdout=self.listed))
        self.ran = patcher.start()
        self.addCleanup(patcher.stop)

    def write_counters(self, pid: int, utime: int, stime: int, rchar: int | None = None, wchar: int | None = None,
                       started: int = 9000) -> None:
        folder = self.proc / str(pid)
        if rchar is not None:
            (folder / "io").write_text(f"rchar: {rchar}\nwchar: {wchar}\nsyscr: 1\n")
        fields = ["S", "1", "1", "1", "0", "-1", "0", "0", "0", "0", "0", str(utime), str(stime), "0", "0", "20", "0",
                  "8", "0", str(started), "0"]
        (folder / "stat").write_text(f"{pid} (llama server) " + " ".join(fields) + "\n")

    def write_sockets(self, pid: int, rows: dict[str, list[str]], inodes: list[str]) -> None:
        folder = self.proc / str(pid)
        (folder / "fd").mkdir()
        for number, inode in enumerate(inodes, start=3):
            os.symlink(f"socket:[{inode}]", folder / "fd" / str(number))
        os.symlink("/dev/null", folder / "fd" / "0")
        (folder / "net").mkdir()
        heading = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        for table, lines in rows.items():
            (folder / "net" / table).write_text(heading + "".join(line + "\n" for line in lines))

    def tcp_row(self, remote: str, state: str, inode: str) -> str:
        return f"   0: 0A00A8C0:9C40 {remote} {state} 00000000:00000000 00:00000000 00000000     0        0 {inode} 1"

    def test_the_runner_s_cpu_and_io_counters_are_read(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_counters(4001, 7, 3, 100, 200)
        self.assertEqual(models.manual_rpc_activity(PC_MODEL, self.proc).cpu, (7, 3, 100, 200))
        self.assertEqual(models.manual_rpc_runners(self.proc), {PC_MODEL: "4001:9000"})

    def test_a_runner_is_known_by_its_pid_and_start_time(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_counters(4001, 7, 3, started=9000)
        first = models.manual_rpc_runners(self.proc)[PC_MODEL]
        self.write_counters(4001, 7, 3, started=9500)
        self.assertNotEqual(models.manual_rpc_runners(self.proc)[PC_MODEL], first)
        self.assertEqual(models.manual_rpc_activity(PC_MODEL, self.proc).runner, "4001:9500")

    def test_cpu_time_is_still_read_when_io_is_not(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_counters(4001, 7, 3)
        self.assertEqual(models.manual_rpc_activity(PC_MODEL, self.proc).cpu, (7, 3))

    def test_a_runner_that_cannot_be_read_or_is_not_running_gives_nothing(self):
        self.assertIsNone(models.manual_rpc_activity(PC_MODEL, self.proc))
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.assertEqual(models.manual_rpc_activity(PC_MODEL, self.proc), models.RunnerActivity(None, None, "4001:"))
        (self.proc / "4001" / "stat").write_text("nonsense\n")
        self.assertIsNone(models.manual_rpc_activity(PC_MODEL, self.proc).cpu)

    def test_an_established_connection_to_the_rpc_worker_is_seen(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_sockets(4001, {"tcp": [self.tcp_row("0A0200C0:C384", "01", "777")]}, ["777"])
        self.assertTrue(models.manual_rpc_activity(PC_MODEL, self.proc).connected)

    def test_an_ipv6_mapped_connection_to_the_worker_is_seen(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        mapped = "0000000000000000FFFF00000A0200C0:C384"
        self.write_sockets(4001, {"tcp": [], "tcp6": [self.tcp_row(mapped, "01", "778")]}, ["778"])
        self.assertTrue(models.manual_rpc_activity(PC_MODEL, self.proc).connected)

    def test_a_closed_foreign_or_other_process_connection_is_not_the_worker(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        rows = [self.tcp_row("0A0200C0:C384", "06", "777"), self.tcp_row("0B0200C0:C384", "01", "778"),
                self.tcp_row("0A0200C0:C384", "01", "999")]
        self.write_sockets(4001, {"tcp": rows}, ["777", "778"])
        self.assertIs(models.manual_rpc_activity(PC_MODEL, self.proc).connected, False)

    def test_without_its_sockets_or_tables_the_connection_cannot_be_watched(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.assertIsNone(models.manual_rpc_activity(PC_MODEL, self.proc).connected)
        (self.proc / "4001" / "fd").mkdir()
        self.assertIsNone(models.manual_rpc_activity(PC_MODEL, self.proc).connected)

    def test_the_bytes_the_pc_acknowledged_and_sent_are_read_for_the_worker_socket(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_sockets(4001, {"tcp": [self.tcp_row("0A0200C0:C384", "01", "777")]}, ["777"])
        self.listed = (SS_RECORD.format(queued=0, inode="999", acked=1, received=1, retrans="")
                       + SS_RECORD.format(queued=4096, inode="777", acked=52001, received=300, retrans="retrans:1/7 "))
        activity = models.manual_rpc_activity(PC_MODEL, self.proc)
        self.assertEqual(activity.links, {"777": models.LinkCounters(52001, 300, 7, 4096)})
        self.assertEqual(self.ran.call_args.args[0], models.SS_COMMAND)

    def test_link_counters_that_cannot_be_read_give_nothing(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.write_sockets(4001, {"tcp": [self.tcp_row("0A0200C0:C384", "01", "777")]}, ["777"])
        for listed in ("", "garbage without sockets\n", SS_RECORD.format(queued=0, inode="778", acked=1, received=1,
                                                                            retrans="")):
            with self.subTest(listed=listed[:20]):
                self.listed = listed
                activity = models.manual_rpc_activity(PC_MODEL, self.proc)
                self.assertTrue(activity.connected)
                self.assertIsNone(activity.links)
        self.ran.side_effect = FileNotFoundError("ss")
        self.assertIsNone(models.manual_rpc_activity(PC_MODEL, self.proc).links)

    def test_a_scoped_ipv6_worker_address_matches_its_connection(self):
        self.assertEqual(models.rpc_workers(["x", "--rpc", "[fe80::2%eth0]:50052"]), [("fe80::2", 50052)])
        self.assertTrue(models.is_the_worker(("fe80::2", 50052), models.rpc_workers(["--rpc", "[fe80::2%eth0]:50052"])[0]))

    def test_the_rpc_workers_are_read_from_the_runner_s_command_line(self):
        self.assertEqual(models.rpc_workers(["x", "--rpc", "192.0.2.10:50052,pc.lan:50053,[fd00::2]:50054"]),
                         [("192.0.2.10", 50052), ("pc.lan", 50053), ("fd00::2", 50054)])
        self.assertEqual(models.rpc_workers(["x", "--rpc"]), [])
        self.assertTrue(models.is_the_worker(("192.0.2.77", 50053), ("pc.lan", 50053)))


class RealLinkCounters(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ss"), "needs ss from iproute2")
    def test_the_counters_of_a_real_local_socket_are_read_from_ss(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            with socket.create_connection(server.getsockname()) as client:
                accepted, _ = server.accept()
                with accepted:
                    client.sendall(b"x" * 5000)
                    accepted.recv(10000)
                    accepted.sendall(b"y" * 300)
                    client.recv(1000)
                    inode = str(os.fstat(client.fileno()).st_ino)
                    deadline = time.monotonic() + 5
                    while (links := models.link_counters({inode})) and links[inode].acked < 5000 \
                            and time.monotonic() < deadline:
                        time.sleep(0.05)
        self.assertGreaterEqual(links[inode].acked, 5000)
        self.assertEqual(links[inode].received, 300)
        self.assertEqual(links[inode].queued, 0)


class ManualRpcInUse(ManualRpcFixture):
    def test_a_listed_model_running_with_workers_is_in_use(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.assertTrue(self.in_use())

    def test_a_listed_model_running_with_no_session_renewing_its_lease_is_not_in_use(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.lease.end("open-tab")
        self.assertFalse(self.in_use())

    def test_the_main_model_on_this_server_alone_is_not_in_use(self):
        self.add_process(4001, runner_line(MAIN, with_workers=False))
        self.assertFalse(self.in_use())

    def test_a_listed_model_without_workers_is_not_in_use(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=False))
        self.assertFalse(self.in_use())

    def test_an_unlisted_model_with_workers_is_not_in_use(self):
        self.add_process(4001, runner_line("other-model:latest", with_workers=True))
        self.assertFalse(self.in_use())

    def test_no_listed_models_means_never_in_use(self):
        self.write_config({"model": MAIN})
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.assertFalse(self.in_use())

    def test_a_wrong_list_or_unreadable_config_means_not_in_use(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        for broken in ('{"manual_rpc_models": "' + PC_MODEL + '"}', "[]", "{not json"):
            with self.subTest(config=broken):
                self.config_file.write_text(broken)
                self.assertFalse(self.in_use())
        self.config_file.unlink()
        self.assertFalse(self.in_use())


class BackgroundWaits(unittest.TestCase):
    def test_a_person_s_call_never_waits_for_the_pc_model(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(engine_guard.time, "sleep", side_effect=AssertionError("waited")):
            engine_guard.wait_for_manual_rpc()

    def test_background_work_waits_until_the_pc_model_is_gone(self):
        answers = iter([True, True, False])
        with mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: next(answers)), \
                mock.patch.object(engine_guard.time, "sleep") as slept, engine_guard.background():
            engine_guard.wait_for_manual_rpc()
        self.assertEqual(slept.call_count, 2)

    def test_a_cancelled_background_task_stops_waiting(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(engine_guard.time, "sleep"), engine_guard.background(lambda: True):
            with self.assertRaises(engine_guard.TurnStopped):
                engine_guard.wait_for_manual_rpc()

    def test_the_room_sees_the_engine_busy_while_the_pc_model_runs(self):
        work = engine_guard.OutsideWork()
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True):
            self.assertTrue(work.is_busy())
            self.assertEqual(work.quiet_for(), 0.0)
        with mock.patch.object(models, "manual_rpc_in_use", return_value=False):
            self.assertFalse(work.is_busy())


class MemoryExtractionOnThePcModel(unittest.TestCase):
    def extract(self, model: str, running: set) -> list:
        sent, state = [], {"running": set(running), "waits": 0}

        def engine(url, body=None, headers=None, timeout=600):
            sent.append(body.get("model"))
            return {"message": {"content": '{"facts": []}'}}

        def pc_model_unloads(seconds):
            state["waits"] += 1
            state["running"] = set()

        with mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: bool(state["running"])), \
                mock.patch.object(models, "manual_rpc_models_running", side_effect=lambda: set(state["running"]), create=True), \
                mock.patch.object(engine_guard.time, "sleep", side_effect=pc_model_unloads), \
                mock.patch.object(connections, "plain_json", side_effect=engine):
            memory_facts.extract_memories({"model": model}, "I moved to Leeds last week", "Noted.", save=lambda facts: None)
        self.waits = state["waits"]
        return sent

    def test_extraction_for_the_pc_model_while_it_runs_is_sent_at_once(self):
        self.assertEqual(self.extract(PC_MODEL, {PC_MODEL}), [PC_MODEL])
        self.assertEqual(self.waits, 0)

    def test_extraction_for_another_model_waits_for_the_pc_model_first(self):
        self.assertEqual(self.extract(MAIN, {PC_MODEL}), [MAIN])
        self.assertEqual(self.waits, 1)

    def test_extraction_with_no_pc_model_running_is_sent(self):
        self.assertEqual(self.extract(MAIN, set()), [MAIN])
        self.assertEqual(self.waits, 0)


class OwnModelNeverWaits(ManualRpcFixture):
    def test_the_running_pc_model_is_named_by_its_alias(self):
        self.add_process(4001, runner_line(PC_MODEL, with_workers=True))
        self.add_process(4002, runner_line(MAIN, with_workers=False))
        self.assertEqual(models.manual_rpc_models_running(self.proc), {PC_MODEL})

    def test_a_background_call_for_the_running_pc_model_does_not_wait(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(models, "manual_rpc_models_running", return_value={PC_MODEL}), \
                mock.patch.object(engine_guard.time, "sleep", side_effect=AssertionError("waited")), engine_guard.background():
            engine_guard.wait_for_manual_rpc(PC_MODEL)

    def test_every_engine_path_names_the_call_s_model(self):
        seen = []
        with mock.patch.object(engine_guard, "wait_for_manual_rpc", side_effect=lambda model="": seen.append(model)), \
                mock.patch.object(connections, "plain_json", return_value={}), \
                mock.patch.object(connections, "plain_stream_chat", return_value={}), \
                mock.patch.object(models.urllib.request, "urlopen", side_effect=OSError("no engine")):
            connections.engine_or_plain_json(f"{connections.ARTY_ENGINE_URL}/api/chat", {"model": PC_MODEL})
            connections.engine_stream({"model": PC_MODEL}, on_text=None)
            with self.assertRaises(OSError):
                models._engine("/api/generate", {"model": PC_MODEL})
        self.assertEqual(seen, [PC_MODEL, PC_MODEL, PC_MODEL])


class BoundedWaits(unittest.TestCase):
    def test_a_wait_that_runs_too_long_stops_with_a_log_line(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(models, "manual_rpc_models_running", return_value={PC_MODEL}), \
                mock.patch.object(engine_guard, "MOST_MANUAL_RPC_WAIT_SECONDS", 0), \
                mock.patch.object(engine_guard.time, "sleep"), engine_guard.background(), \
                self.assertLogs("brain", "INFO") as logged:
            with self.assertRaises(engine_guard.WaitedTooLong):
                engine_guard.wait_for_manual_rpc(MAIN)
        self.assertTrue(any("waits while a PC-only model runs" in line for line in logged.output))
        self.assertTrue(any("gave up waiting" in line for line in logged.output))

    def test_the_end_of_a_wait_is_logged(self):
        answers = iter([True, False])
        with mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: next(answers)), \
                mock.patch.object(models, "manual_rpc_models_running", return_value=set()), \
                mock.patch.object(engine_guard.time, "sleep"), engine_guard.background(), \
                self.assertLogs("brain", "INFO") as logged:
            engine_guard.wait_for_manual_rpc(MAIN)
        self.assertTrue(any("background work carries on" in line for line in logged.output))


class StopLoop(Exception):
    pass


class WorkerSurvives(unittest.TestCase):
    def test_a_stopped_task_whose_status_cannot_be_read_still_fails_cleanly(self):
        task = {"id": 7, "title": "t"}
        with mock.patch.object(models, "manual_rpc_in_use", return_value=False), \
                mock.patch.object(background_tasks.store, "claim_next_task", return_value=task), \
                mock.patch.object(background_tasks, "process_task", side_effect=engine_guard.TurnStopped("stopped")), \
                mock.patch.object(background_tasks.store, "get_task", side_effect=OSError("database is locked")), \
                mock.patch.object(background_tasks, "fail_task") as failed, self.assertLogs("brain", "ERROR"):
            self.assertTrue(background_tasks.worker_step())
        failed.assert_called_once()

    def test_a_task_that_waited_too_long_goes_back_in_the_queue(self):
        task = {"id": 7, "title": "t"}
        with mock.patch.object(models, "manual_rpc_in_use", return_value=False), \
                mock.patch.object(background_tasks.store, "claim_next_task", return_value=task), \
                mock.patch.object(background_tasks, "process_task", side_effect=engine_guard.WaitedTooLong("too long")), \
                mock.patch.object(background_tasks.store, "get_task", return_value={"status": "running"}), \
                mock.patch.object(background_tasks.store, "update_task") as updated, \
                mock.patch.object(background_tasks, "fail_task") as failed:
            self.assertTrue(background_tasks.worker_step())
        updated.assert_called_once_with(7, status="queued")
        failed.assert_not_called()

    def test_the_worker_loop_keeps_going_after_a_step_breaks(self):
        steps = mock.Mock(side_effect=[RuntimeError("database is locked"), False])
        with mock.patch.object(background_tasks, "worker_step", steps), \
                mock.patch.object(background_tasks.time, "sleep", side_effect=[None, StopLoop()]), \
                self.assertLogs("brain", "ERROR"):
            with self.assertRaises(StopLoop):
                background_tasks.worker_loop()
        self.assertEqual(steps.call_count, 2)

    def test_a_look_over_the_waiting_jobs_that_breaks_stops_no_other_look_and_no_job(self):
        looks = {(background_tasks.allow_cards, "expire_due"), (background_tasks, "close_what_was_left_running"),
                 (background_tasks.pc_jobs, "sweep_or_log"), (background_tasks.homelab_plans, "expire_due"),
                 (background_tasks.pc_pause, "carry_on_tasks")}
        made = []
        for place, name in looks:
            patch = mock.patch.object(place, name, side_effect=RuntimeError("the table is gone"))
            made.append(patch.start())
            self.addCleanup(patch.stop)
        with mock.patch.object(background_tasks, "worker_step", return_value=False) as step, \
                mock.patch.object(background_tasks.time, "sleep", side_effect=StopLoop()), \
                self.assertLogs("brain", "ERROR") as logged, self.assertRaises(StopLoop):
            background_tasks.worker_loop()
        self.assertEqual([look.call_count for look in made], [1] * len(looks))
        self.assertEqual(len(logged.records), len(looks))
        step.assert_called_once()


class MainModelComesBack(unittest.TestCase):
    def test_the_main_model_is_loaded_once_the_pc_model_is_done(self):
        state = {"running": {PC_MODEL}}
        loaded = []

        def pc_model_unloads(seconds):
            state["running"] = set()

        with mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: bool(state["running"])), \
                mock.patch.object(models, "manual_rpc_models_running", side_effect=lambda: set(state["running"])), \
                mock.patch.object(engine_guard.time, "sleep", side_effect=pc_model_unloads), \
                mock.patch.object(models, "make_room", side_effect=lambda name, budget: loaded.append(("room", name))), \
                mock.patch.object(models, "for_runner", side_effect=lambda config, body: body), \
                mock.patch.object(connections, "http_json", side_effect=lambda url, body=None, **_: loaded.append(("load", body["model"]))):
            model_choice.reload_main_model({"model": MAIN, "keep_alive": -1}).join(5)
        self.assertEqual(loaded, [("room", MAIN), ("load", MAIN)])

    def test_giving_up_on_the_wait_is_logged_not_raised(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(models, "manual_rpc_models_running", return_value={PC_MODEL}), \
                mock.patch.object(engine_guard, "MOST_MANUAL_RPC_WAIT_SECONDS", 0), \
                mock.patch.object(models, "make_room", side_effect=AssertionError("made room while the PC model ran")), \
                self.assertLogs("brain", "WARNING") as logged:
            model_choice.reload_main_model({"model": MAIN}).join(5)
        self.assertTrue(any(MAIN in line for line in logged.output))


class OneReloadAtATime(unittest.TestCase):
    CONFIG = {"model": MAIN, "keep_alive": -1}

    def setUp(self):
        self.state = {"running": {PC_MODEL}}
        self.loaded = []
        self.main_return = model_choice.MainModelReturn()
        patches = [mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: bool(self.state["running"])),
                   mock.patch.object(models, "manual_rpc_models_running", side_effect=lambda: set(self.state["running"])),
                   mock.patch.object(models, "make_room", side_effect=lambda name, budget: self.loaded.append(("room", name))),
                   mock.patch.object(models, "for_runner", side_effect=lambda config, body: body),
                   mock.patch.object(connections, "http_json",
                                     side_effect=lambda url, body=None, **_: self.loaded.append(("load", body["model"]))),
                   mock.patch.object(model_choice, "main_model_return", self.main_return),
                   mock.patch.object(model_choice, "main_reload", model_choice.OneReload())]
        for patch in patches:
            patch.start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(lambda: self.main_return.timer and self.main_return.timer.cancel())

    def reload_after(self, while_the_pc_model_runs):
        def pc_model_ends(seconds):
            while_the_pc_model_runs()
            self.state["running"] = set()
        with mock.patch.object(engine_guard.time, "sleep", side_effect=pc_model_ends):
            model_choice.reload_main_model(self.CONFIG).join(5)

    def test_a_second_reload_while_one_waits_joins_the_first(self):
        gate = threading.Event()
        with mock.patch.object(engine_guard.time, "sleep", side_effect=lambda seconds: gate.wait(5) and None):
            first = model_choice.reload_main_model(self.CONFIG)
            second = model_choice.reload_main_model(self.CONFIG)
            self.state["running"] = set()
            gate.set()
            first.join(5)
        self.assertIs(first, second)
        self.assertEqual(self.loaded, [("room", MAIN), ("load", MAIN)])

    def test_a_session_started_while_it_waited_keeps_its_model(self):
        self.reload_after(lambda: self.main_return.hold("picked-model:8b"))
        self.assertEqual(self.loaded, [])

    def test_a_later_return_scheduled_while_it_waited_takes_over(self):
        self.reload_after(lambda: self.main_return.schedule(self.CONFIG, 60))
        self.assertEqual(self.loaded, [])

    def test_the_main_model_set_while_it_waited_is_the_one_that_comes_back(self):
        changed = {"model": "new-main:35b", "keep_alive": -1}
        with mock.patch.object(connections, "load_config", return_value=changed):
            self.reload_after(lambda: None)
        self.assertEqual(self.loaded, [("room", "new-main:35b"), ("load", "new-main:35b")])

    def test_with_nothing_else_going_on_the_main_model_comes_back(self):
        self.reload_after(lambda: None)
        self.assertEqual(self.loaded, [("room", MAIN), ("load", MAIN)])


class LecturesWaitTheirTurn(unittest.TestCase):
    def test_no_lecture_is_taken_while_the_pc_model_runs(self):
        with mock.patch.object(engine_guard, "manual_rpc_busy", return_value=True), \
                mock.patch.object(lectures, "next_queued", side_effect=StopLoop()) as taken, \
                mock.patch.object(lectures._wake, "wait", side_effect=StopLoop()):
            with self.assertRaises(StopLoop):
                lectures.worker(None, mock.Mock())
        taken.assert_not_called()

    def test_a_lecture_that_waited_too_long_goes_back_in_the_queue_quietly(self):
        announce = mock.Mock()
        with mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), \
                mock.patch.object(lectures, "next_queued", side_effect=[{"id": 3, "title": "Networks"}, StopLoop()]), \
                mock.patch.object(lectures, "process", side_effect=engine_guard.WaitedTooLong("too long")), \
                mock.patch.object(lectures, "_update") as updated:
            with self.assertRaises(StopLoop):
                lectures.worker(None, announce)
        updated.assert_called_once_with(3, status="queued")
        announce.assert_not_called()


class InlineThread:
    def __init__(self, target=None, args=(), kwargs=None, **_):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


class SchedulerWorkWaits(unittest.TestCase):
    def setUp(self):
        import alerts
        import gpu_queue
        import scheduler
        self.alerts, self.scheduler = alerts, scheduler
        self.waited = []
        patches = [mock.patch.object(scheduler.threading, "Thread", InlineThread),
                   mock.patch.object(alerts.threading, "Thread", InlineThread),
                   mock.patch.object(scheduler.connections, "load_config", return_value={}),
                   mock.patch.object(scheduler.store, "update_schedule"),
                   mock.patch.object(gpu_queue, "line", return_value=[]),
                   mock.patch.object(alerts.store, "add_announcement")]
        for patch in patches:
            patch.start()
        self.addCleanup(mock.patch.stopall)

    def model_call(self, *args, **kwargs):
        sleeps = []
        busy = iter([True, False])
        with mock.patch.object(models, "manual_rpc_in_use", side_effect=lambda: next(busy, False)), \
                mock.patch.object(models, "manual_rpc_models_running", return_value=set()), \
                mock.patch.object(engine_guard.time, "sleep", side_effect=sleeps.append):
            engine_guard.wait_for_manual_rpc(MAIN)
        self.waited.append(bool(sleeps))

    def test_every_scheduler_started_job_waits_for_the_pc_model(self):
        scheduler = self.scheduler
        starts = {
            "email watch": ([mock.patch.object(scheduler.email_watch, "due", return_value=True),
                             mock.patch.object(scheduler.email_watch, "check_new", side_effect=self.model_call)],
                            scheduler.start_email_watch),
            "style refresh": ([mock.patch.object(scheduler.style, "due", return_value=True),
                               mock.patch.dict(scheduler._style_attempt, {"time": 0}),
                               mock.patch.object(scheduler.style, "refresh", side_effect=self.model_call)],
                              scheduler.start_style_refresh),
            "desktop look": ([mock.patch.object(scheduler.desktop_look, "due", return_value=True),
                              mock.patch.object(scheduler.desktop_look, "tinker", side_effect=self.model_call)],
                             scheduler.start_desktop_look),
            "memory tidy": ([mock.patch.object(scheduler.memory_tidy, "due", return_value=True),
                             mock.patch.object(scheduler.memory_tidy, "run_in_background", side_effect=self.model_call)],
                            scheduler.start_memory_tidy),
            "schedule job": ([mock.patch.object(scheduler.jobs, "job_of", return_value={"kind": "x"}),
                              mock.patch.object(scheduler, "run_job", side_effect=self.model_call)],
                             lambda: scheduler.run_schedule({"id": 1, "cron": "", "message": ""}, datetime.now())),
            "briefing": ([mock.patch.object(scheduler.jobs, "job_of", return_value=None),
                          mock.patch.object(scheduler.briefing, "kind_of", return_value="morning"),
                          mock.patch.object(scheduler, "send_briefing", side_effect=self.model_call)],
                         lambda: scheduler.run_schedule({"id": 1, "cron": "", "message": "", "title": "Morning",
                                                         "instructions": "x"}, datetime.now())),
            "self-heal": ([mock.patch.object(self.alerts, "self_heal", side_effect=self.model_call),
                           mock.patch.object(self.alerts.server_alerts, "wanted", return_value=True)],
                          lambda: self.alerts.record_alert({"monitor": {"name": "x"}, "heartbeat": {"status": 0}})),
        }
        for name, (patches, start) in starts.items():
            with self.subTest(job=name):
                self.waited.clear()
                for patch in patches:
                    patch.start()
                try:
                    start()
                finally:
                    for patch in reversed(patches):
                        patch.stop()
                self.assertEqual(self.waited, [True])


class QueuedTasksWait(unittest.TestCase):
    def test_no_task_is_claimed_while_the_pc_model_runs(self):
        with mock.patch.object(models, "manual_rpc_in_use", return_value=True), \
                mock.patch.object(background_tasks.store, "claim_next_task") as claim:
            self.assertFalse(background_tasks.worker_step())
        claim.assert_not_called()


if __name__ == "__main__":
    unittest.main()
