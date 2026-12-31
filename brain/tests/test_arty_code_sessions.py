import contextlib
import dataclasses
import signal
import socket
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import arty_code_stand_in  # noqa: E402
import test_arty_code  # noqa: E402

import arty_code_jobs  # noqa: E402
import arty_code_server  # noqa: E402
import arty_code_worker  # noqa: E402
import background_tasks  # noqa: E402
import notify  # noqa: E402
import store  # noqa: E402

DRIP_SECONDS = 6
ENDING_SECONDS = 1


class PowerCut(BaseException):
    pass


class SessionsLeftBehind(test_arty_code.Served):
    def states(self):
        return [session.state for session in self.worker.sessions.values()]

    def cut_the_power(self):
        self.works("succeed")
        self.say()
        self.answer("approve")
        with unittest.mock.patch.object(arty_code_worker.Run, "outcome", side_effect=PowerCut), \
                unittest.mock.patch.object(arty_code_server.Session, "end", return_value=False), self.assertRaises(PowerCut):
            arty_code_jobs.step()
        self.assertEqual((self.job()["status"], self.states()), ("running", ["idle"]))

    def test_a_restart_ends_the_session_and_the_next_job_runs(self):
        self.cut_the_power()
        arty_code_jobs.init()
        self.assertEqual((self.job()["status"], self.job()["result"]), ("failed", background_tasks.INTERRUPTED))
        self.assertEqual(self.states(), ["ended"])
        store.remove_arty_code_tasks(self.job()["chat"])
        self.assertEqual(self.allowed("succeed")["status"], "done")

    def test_a_restart_ends_the_session_of_a_job_that_was_just_cancelled(self):
        self.cut_the_power()
        background_tasks.cancel_task(self.job())
        arty_code_jobs.init()
        self.assertEqual((self.job()["status"], self.states()), ("cancelled", ["ended"]))
        self.assertEqual(store.unfinished_arty_code_tasks(), [])

    def test_a_session_that_can_not_be_ended_is_told_once(self):
        def never_ends():
            self.worker.never_ends = True

        def moved_away():
            self.set_up(address=self.address.replace("/v1", "/v2"), key_file=str(self.key_file))

        def is_gone():
            self.key_file.unlink()
        for hinder in (never_ends, moved_away, is_gone):
            with self.subTest(hinder.__name__), unittest.mock.patch.object(notify, "send") as sent:
                self.worker.sessions.clear()
                self.cut_the_power()
                hinder()
                arty_code_jobs.init()
                self.assertIn(arty_code_jobs.MAY_STILL_WORK_THERE, self.job()["result"])
                self.assertIn(arty_code_jobs.MAY_STILL_WORK_THERE, sent.call_args.args[1])
                sent.reset_mock()
                arty_code_jobs.init()
                sent.assert_not_called()
                store.remove_arty_code_tasks(self.job()["chat"])
                self.worker.never_ends = False
                self.set_up(address=self.address, key_file=str(self.key_file))
                self.key_file.write_text(test_arty_code.KEY)

    def test_a_server_that_was_restarted_too_has_nothing_left(self):
        self.cut_the_power()
        self.worker.sessions.clear()
        arty_code_jobs.init()
        self.assertEqual(self.job()["result"], background_tasks.INTERRUPTED)

    def test_a_job_that_ended_well_leaves_nothing_to_end(self):
        self.allowed("succeed")
        self.assertEqual(store.unfinished_arty_code_tasks(), [])

    def test_the_start_does_not_wait_and_ends_what_was_left_before_the_next_job(self):
        self.cut_the_power()
        with unittest.mock.patch.object(arty_code_jobs.signal, "signal") as handled, \
                unittest.mock.patch.object(arty_code_jobs.threading, "Thread") as thread:
            arty_code_jobs.start()
        handled.assert_called_once_with(signal.SIGTERM, arty_code_jobs.stop)
        self.assertEqual(self.states(), ["idle"])
        stopping = self.enterContext(unittest.mock.patch.object(arty_code_jobs, "is_stopping", threading.Event()))

        def look():
            self.assertEqual(self.states(), ["ended"])
            stopping.set()
            return True
        with unittest.mock.patch.object(arty_code_jobs, "step", side_effect=look) as step:
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        step.assert_called_once_with()

    def test_a_stop_of_the_brain_ends_the_session_and_begins_no_other_job(self):
        stopping = self.enterContext(unittest.mock.patch.object(arty_code_jobs, "is_stopping", threading.Event()))
        self.enterContext(unittest.mock.patch.object(arty_code_stand_in.subprocess, "Popen"))
        self.enterContext(unittest.mock.patch.object(arty_code_jobs, "LIMITS", arty_code_worker.Limits()))
        doing = self.started("hang")
        self.until(lambda: self.job()["result"])
        with unittest.mock.patch.object(arty_code_jobs.signal, "signal") as handled, \
                unittest.mock.patch.object(arty_code_jobs.signal, "raise_signal") as raised:
            arty_code_jobs.stop(signal.SIGTERM, None)
        handled.assert_called_once_with(signal.SIGTERM, signal.SIG_DFL)
        raised.assert_called_once_with(signal.SIGTERM)
        self.assertEqual((self.states(), stopping.is_set()), (["ended"], True))
        self.assertEqual(self.finished(doing)["status"], "failed")
        with unittest.mock.patch.object(arty_code_jobs, "step") as step:
            arty_code_jobs.worker([])
        step.assert_not_called()

    def test_a_step_of_the_stop_that_fails_keeps_none_of_the_others_from_happening(self):
        self.enterContext(unittest.mock.patch.object(arty_code_jobs, "is_stopping", threading.Event()))
        broken, other = unittest.mock.Mock(side_effect=RuntimeError("can't start new thread")), unittest.mock.Mock()
        with unittest.mock.patch.object(arty_code_jobs, "stop_listeners", [broken, other]), unittest.mock.patch.object(arty_code_jobs, "init") as ended, \
                unittest.mock.patch.object(arty_code_jobs.archive, "finish_the_saves") as saved, unittest.mock.patch.object(arty_code_jobs.signal, "signal"), \
                unittest.mock.patch.object(arty_code_jobs.signal, "raise_signal") as raised, self.assertLogs(level="ERROR"):
            arty_code_jobs.stop(signal.SIGTERM, None)
        for step in (other, ended, saved):
            step.assert_called_once_with()
        raised.assert_called_once_with(signal.SIGTERM)

    def test_a_session_whose_start_got_no_answer_in_time_is_told(self):
        with unittest.mock.patch.object(arty_code_server.Session, "begun", side_effect=TimeoutError):
            self.assertIn(arty_code_jobs.CHECK_THERE, self.allowed("succeed")["result"])

    def test_a_line_that_never_ends_is_a_flood(self):
        limits = dataclasses.replace(test_arty_code.SHORT, line_bytes=100_000, output_bytes=100_000_000)
        with unittest.mock.patch.object(arty_code_jobs, "LIMITS", limits):
            self.assertIn(arty_code_worker.FLOODED, self.allowed("report_at_length")["result"])


class AReplyThatDrips(unittest.TestCase):
    def dripping(self, start):
        listening = self.enterContext(socket.create_server(("127.0.0.1", 0)))

        def drip():
            line, _address = listening.accept()
            with line, contextlib.suppress(OSError):
                line.sendall(start)
                until = time.monotonic() + DRIP_SECONDS
                while time.monotonic() < until:
                    line.sendall(b"x")
                    time.sleep(0.1)
        threading.Thread(target=drip, daemon=True).start()
        return arty_code_server.Api(f"http://127.0.0.1:{listening.getsockname()[1]}/v1", test_arty_code.KEY)

    def test_the_end_of_a_session_keeps_to_its_time(self):
        for start in (b"", b"HTTP/1.1 200 OK\r\nX: ", b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n"):
            with self.subTest(start), unittest.mock.patch.object(arty_code_server, "END_SECONDS", ENDING_SECONDS):
                session = arty_code_server.Session.__new__(arty_code_server.Session)
                session.api, session.path = self.dripping(start), "/sessions/abc"
                began = time.monotonic()
                self.assertFalse(session.end())
                self.assertLess(time.monotonic() - began, DRIP_SECONDS / 2)

    def test_an_ordinary_question_keeps_to_its_time(self):
        api = self.dripping(b"HTTP/1.1 200 OK\r\nX: ")
        began = time.monotonic()
        with self.assertRaises(TimeoutError):
            api.asked("GET", "/sessions", seconds=ENDING_SECONDS)
        self.assertLess(time.monotonic() - began, DRIP_SECONDS / 2)


if __name__ == "__main__":
    unittest.main()
