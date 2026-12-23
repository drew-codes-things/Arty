import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import gpu_wait  # noqa: E402
import job_gate  # noqa: E402
import screen_review  # noqa: E402
from job_gate import GpuGate  # noqa: E402

DEAD_LOCK = "own-ai-synth 1797520202 pid={pid}\n"
NOON = datetime(2026, 12, 17, 12, 0)


def dead_pid() -> int:
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait()
    return finished.pid


class StaleLockCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.lock = self.folder / "gpu-lock"
        self.dead = DEAD_LOCK.format(pid=dead_pid())

    def leftovers(self):
        return sorted(path.name for path in self.folder.iterdir())


class ClearingAStaleLock(StaleLockCase):
    def test_a_dead_own_ai_holder_is_cleared_and_logged_once(self):
        self.lock.write_text(self.dead)
        with self.assertLogs("brain", "INFO") as logged:
            self.assertTrue(job_gate.clear_stale_own_ai_lock(self.lock))
        self.assertEqual(len(logged.records), 1)
        self.assertEqual(self.leftovers(), ["gpu-lock.guard"])

    def test_a_live_own_ai_holder_is_kept(self):
        self.lock.write_text(DEAD_LOCK.format(pid=os.getpid()))
        self.assertFalse(job_gate.clear_stale_own_ai_lock(self.lock))
        self.assertEqual(self.leftovers(), ["gpu-lock"])

    def test_another_owners_lock_is_kept_even_with_a_dead_pid(self):
        text = "arty-search-embed 1797520202 pid=%d\n" % dead_pid()
        self.lock.write_text(text)
        self.assertFalse(job_gate.clear_stale_own_ai_lock(self.lock))
        self.assertEqual(self.lock.read_text(), text)

    def test_an_own_ai_lock_without_a_pid_is_kept(self):
        self.lock.write_text("own-ai-synth 1797520202\n")
        self.assertFalse(job_gate.clear_stale_own_ai_lock(self.lock))
        self.assertTrue(self.lock.exists())

    def test_a_missing_lock_is_not_an_error(self):
        self.assertFalse(job_gate.clear_stale_own_ai_lock(self.lock))

    def test_a_holder_that_takes_over_after_the_unguarded_look_keeps_the_lock(self):
        self.lock.write_text(self.dead)
        newer = "own-ai-synth 1797525000 pid=%d\n" % os.getpid()
        dead_one = int(self.dead.split("pid=")[1])
        looks = []

        def another_cleaner_and_a_taker_got_in_first(pid):
            looks.append(pid)
            if len(looks) == 1:
                self.lock.unlink()
                self.lock.write_text(newer)
            return pid != dead_one

        self.assertFalse(job_gate.clear_stale_own_ai_lock(self.lock, another_cleaner_and_a_taker_got_in_first))
        self.assertEqual(self.lock.read_text(), newer)
        self.assertEqual(self.leftovers(), ["gpu-lock", "gpu-lock.guard"])

    def test_a_cleaner_waits_for_whoever_holds_the_guard(self):
        self.lock.write_text(self.dead)
        order = []
        holding = threading.Event()
        release = threading.Event()

        def hold_the_guard():
            with job_gate.lock_guard(self.lock):
                holding.set()
                release.wait(5)
                order.append("guard released")

        holder = threading.Thread(target=hold_the_guard)
        holder.start()
        holding.wait(5)
        cleaner = threading.Thread(target=lambda: order.append(job_gate.clear_stale_own_ai_lock(self.lock)))
        cleaner.start()
        time.sleep(0.2)
        self.assertEqual(order, [])
        release.set()
        holder.join()
        cleaner.join()
        self.assertEqual(order, ["guard released", True])

    def test_many_cleaners_in_threads_never_remove_a_new_holder(self):
        self.lock.write_text(self.dead)
        newer = "own-ai-synth 1797525000 pid=%d\n" % os.getpid()
        stop = threading.Event()

        def clean():
            while not stop.is_set():
                job_gate.clear_stale_own_ai_lock(self.lock)

        threads = [threading.Thread(target=clean) for _ in range(8)]
        for thread in threads:
            thread.start()
        try:
            while True:
                with job_gate.lock_guard(self.lock):
                    if not self.lock.exists():
                        self.lock.write_text(newer)
                        break
            for _ in range(300):
                self.assertEqual(self.lock.read_text(), newer)
                time.sleep(0.001)
        finally:
            stop.set()
            for thread in threads:
                thread.join()

    def test_cleaners_in_separate_processes_keep_the_new_holder(self):
        self.lock.write_text(self.dead)
        newer = "own-ai-synth 1797525000 pid=%d\n" % os.getpid()
        script = ("import sys\nsys.path.insert(0, %r)\nimport job_gate\nfrom pathlib import Path\n"
                  "for _ in range(200):\n    job_gate.clear_stale_own_ai_lock(Path(%r))\n"
                  % (str(Path(__file__).resolve().parents[1]), str(self.lock)))
        cleaners = [subprocess.Popen([sys.executable, "-c", script]) for _ in range(4)]
        while True:
            with job_gate.lock_guard(self.lock):
                if not self.lock.exists():
                    self.lock.write_text(newer)
                    break
        self.assertTrue(all(process.wait(timeout=60) == 0 for process in cleaners))
        self.assertEqual(self.lock.read_text(), newer)


class EveryReaderTreatsAStaleLockAsFree(StaleLockCase):
    def test_the_job_gate_lets_work_through(self):
        self.lock.write_text(self.dead)
        self.assertIsNone(GpuGate(self.lock, (9, 17)).refusal(NOON, True))
        self.assertFalse(self.lock.exists())

    def test_the_job_gate_still_refuses_for_a_live_holder(self):
        self.lock.write_text(DEAD_LOCK.format(pid=os.getpid()))
        self.assertIn("reserved", GpuGate(self.lock, (9, 17)).refusal(NOON, True))

    def test_the_wait_estimate_does_not_count_a_stale_lock(self):
        self.lock.write_text(self.dead)
        self.assertFalse(gpu_wait.lock_is_known_held(self.lock))
        self.assertFalse(self.lock.exists())

    def test_the_wait_estimate_counts_a_live_lock(self):
        self.lock.write_text(DEAD_LOCK.format(pid=os.getpid()))
        self.assertTrue(gpu_wait.lock_is_known_held(self.lock))

    def test_the_screen_review_does_not_see_a_stale_lock_as_reserved(self):
        self.lock.write_text(self.dead)
        self.assertFalse(screen_review.gpu_is_reserved({"jobs": {"gpu_lock": str(self.lock)}}))

    def test_the_screen_review_sees_another_owners_lock_as_reserved(self):
        self.lock.write_text("arty-search-embed 1797520202 pid=%d\n" % dead_pid())
        self.assertTrue(screen_review.gpu_is_reserved({"jobs": {"gpu_lock": str(self.lock)}}))


if __name__ == "__main__":
    unittest.main()
