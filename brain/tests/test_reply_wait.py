import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-reply-wait-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("FOLLOW_UPS_STATE", "follow-ups.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import notify  # noqa: E402
import reply_wait  # noqa: E402
import scheduler  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402

NOW = datetime(2026, 12, 2, 18, 0)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class AReplyInProgress:
    def __init__(self, sleeps_until_done):
        self.left = sleeps_until_done

    def __call__(self):
        return self.left > 0

    def tick(self, clock, seconds):
        self.left -= 1
        clock.sleep(seconds)


class WithBusyChecks(unittest.TestCase):
    def use_busy_check(self, check):
        patcher = unittest.mock.patch.object(reply_wait, "busy_checks", [check])
        patcher.start()
        self.addCleanup(patcher.stop)


class DeliveryWaitsForTheReplyToFinish(WithBusyChecks):
    def test_nothing_waits_when_no_reply_is_being_written(self):
        self.use_busy_check(lambda: False)
        sent = []
        reply_wait.deliver_after_the_reply(sent.append, "ding", start=lambda work, name: self.fail("started a wait"))
        self.assertEqual(sent, ["ding"])

    def test_it_waits_while_the_reply_is_written(self):
        clock, replying = FakeClock(), AReplyInProgress(sleeps_until_done=4)
        self.use_busy_check(replying)
        self.assertTrue(reply_wait.wait_for_the_reply(sleep=lambda s: replying.tick(clock, s), clock=clock))
        self.assertEqual(clock.now, 4 * reply_wait.CHECK_EVERY_SECONDS)

    def test_it_gives_up_waiting_at_the_limit(self):
        clock = FakeClock()
        self.use_busy_check(lambda: True)
        self.assertFalse(reply_wait.wait_for_the_reply(longest=10, sleep=clock.sleep, clock=clock))
        self.assertGreaterEqual(clock.now, 10)

    def test_a_delivery_during_a_reply_is_held_then_sent(self):
        replying = AReplyInProgress(sleeps_until_done=1)
        self.use_busy_check(replying)
        sent, started = [], []
        reply_wait.deliver_after_the_reply(sent.append, "ding", start=lambda work, name: started.append(work))
        self.assertEqual((sent, len(started)), ([], 1))
        with unittest.mock.patch.object(reply_wait.time, "sleep", side_effect=lambda s: replying.tick(FakeClock(), s)):
            started[0]()
        self.assertEqual(sent, ["ding"])


    def test_a_failing_delivery_in_the_real_thread_is_logged(self):
        replying = AReplyInProgress(sleeps_until_done=1)
        self.use_busy_check(replying)
        finished = threading.Event()

        def fail(text):
            finished.set()
            raise RuntimeError(f"no network for {text}")
        with unittest.mock.patch.object(reply_wait.time, "sleep", side_effect=lambda s: replying.tick(FakeClock(), s)), \
                self.assertLogs("brain", "ERROR") as logged:
            reply_wait.deliver_after_the_reply(fail, "ding", name="reminder")
            self.assertTrue(finished.wait(5))
            for thread in threading.enumerate():
                if thread.name == "reminder":
                    thread.join(5)
        self.assertIn("reminder failed after waiting for the reply", logged.output[0])

    def test_two_held_deliveries_both_arrive(self):
        replying = AReplyInProgress(sleeps_until_done=2)
        self.use_busy_check(replying)
        sent, lock = [], threading.Lock()

        def deliver(text):
            with lock:
                sent.append(text)
        with unittest.mock.patch.object(reply_wait.time, "sleep", side_effect=lambda s: replying.tick(FakeClock(), s)):
            reply_wait.deliver_after_the_reply(deliver, "one", name="first-wait")
            reply_wait.deliver_after_the_reply(deliver, "two", name="second-wait")
            for thread in threading.enumerate():
                if thread.name in ("first-wait", "second-wait"):
                    thread.join(5)
        self.assertEqual(sorted(sent), ["one", "two"])


class RemindersWaitForTheReply(WithBusyChecks):
    def setUp(self):
        self.use_busy_check(lambda: True)
        self.started = []
        patcher = unittest.mock.patch.object(reply_wait, "start_thread",
                                             side_effect=lambda work, name: self.started.append(name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_reminder_due_mid_answer_is_held(self):
        store.init()
        created = store.create_schedule("Pizza", "Remind the user: take the pizza out", None, "once", NOW.timestamp(),
                                        "take the pizza out")
        with unittest.mock.patch.object(notify, "send") as send:
            scheduler.run_schedule(store.get_schedule(created["id"]), NOW)
        send.assert_not_called()
        self.assertEqual(self.started, ["reminder"])

    def test_calendar_and_deadline_reminders_are_held(self):
        with unittest.mock.patch.object(schedules.calendar_feed, "due_reminders", return_value=[{"title": "Dentist"}]), \
                unittest.mock.patch.object(schedules.calendar_feed, "reminder_text", return_value="Dentist at 3"), \
                unittest.mock.patch.object(schedules.personal, "due_deadline_reminders", return_value=["Essay is due"]), \
                unittest.mock.patch.object(notify, "send") as send:
            schedules.send_calendar_and_deadline_reminders()
        send.assert_not_called()
        self.assertEqual(self.started, ["calendar-reminder", "deadline-reminder"])


if __name__ == "__main__":
    unittest.main()
