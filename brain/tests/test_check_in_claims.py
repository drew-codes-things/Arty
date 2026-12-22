import os
import subprocess
import sys
import unittest
import unittest.mock
from collections import Counter
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_in_fakes import DAY, MINUTE, MONDAY, WAIT, CheckInCase  # noqa: E402
from job_fakes import SCRATCH, services  # noqa: E402
from isolated_state import clear as tearDownModule  # noqa: E402, F401

import check_in_run  # noqa: E402
import check_ins  # noqa: E402
import notify  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402

READY, PAST = check_in_run.READY_TITLE, check_in_run.PAST_TITLE
ROUNDS = 40
BRAIN_SECONDS = 60
SECOND_BRAIN = """
import sys, time
from datetime import datetime
from pathlib import Path
from job_fakes import services
import check_in_run, store
folder, name, act, moment = Path(sys.argv[1]), sys.argv[2], sys.argv[3], datetime.fromisoformat(sys.argv[4])
due = store.due_schedules(moment.timestamp())
def send(title, message, actions=None, urgent=False, category="other"):
    with open(folder / name, "a") as sent:
        sent.write((actions or [{}])[0].get("callback", "") + "\\n")
    return "sent"
(folder / (name + ".ready")).touch()
while len(list(folder.glob("*.ready"))) < 2:
    time.sleep(0.001)
if act == "fire":
    for schedule in due:
        check_in_run.fire(schedule, services(sent=send), moment)
else:
    check_in_run.tell_past_due(moment, send)
"""


class Killed(BaseException):
    pass


def killed(*args, **kwargs):
    raise Killed


class TwoBrains(CheckInCase):
    def sent_by_two(self, act, now):
        folder = SCRATCH / f"two-brains-{act}"
        folder.mkdir()
        tests = Path(__file__).resolve().parent
        environment = {**os.environ, "BRAIN_DB": store.DB_FILE, "PYTHONPATH": os.pathsep.join([str(tests), str(tests.parent)])}
        brains = [subprocess.Popen([sys.executable, "-c", SECOND_BRAIN, str(folder), name, act, now.isoformat()], env=environment,
                                   cwd=tests.parent) for name in ("one", "two")]
        self.assertEqual([brain.wait(BRAIN_SECONDS) for brain in brains], [0, 0])
        return [line for name in ("one", "two") if (folder / name).exists() for line in (folder / name).read_text().splitlines()]

    def test_two_that_tick_together_send_each_check_in_once(self):
        made = [store.create_schedule("Check-in", "JOB:check_in", "0 20 * * *", "every day at 20:00", MONDAY.timestamp(), None,
                                      {"kind": "check_in", "spec": {"about": "", "own": [], "way": "message", "wait_minutes": 30}, "state": {}})["id"]
                for _ in range(ROUNDS)]
        sent = Counter(self.sent_by_two("fire", MONDAY))
        self.assertEqual(sent, {f"c:{check_in_id}:start": 1 for check_in_id in made})
        self.assertEqual({self.next_run(check_in_id) for check_in_id in made}, {MONDAY + DAY})

    def test_two_that_tell_what_was_missed_say_it_once(self):
        for _ in range(3):
            self.make()
        for schedule in store.due_schedules(MONDAY.timestamp()):
            check_in_run.fire(schedule, services(), MONDAY + timedelta(hours=1))
        self.assertEqual(self.sent_by_two("tell", MONDAY + timedelta(hours=2)), ["c:0:open"])

    def test_a_second_one_that_read_the_row_earlier_sends_nothing(self):
        self.make()
        schedule = store.due_schedules(MONDAY.timestamp())[0]
        send = unittest.mock.Mock(return_value="sent")
        for _ in range(2):
            check_in_run.fire(schedule, services(sent=send), MONDAY)
        send.assert_called_once()

    def test_changed_between_the_look_and_the_claim_nothing_is_sent(self):
        check_in_id = self.make()
        schedule = store.due_schedules(MONDAY.timestamp())[0]
        send, really = unittest.mock.Mock(return_value="sent"), store.swap_jobs

        def paused_by_another_brain(changes):
            store.update_schedule(check_in_id, enabled=0)
            return really(changes)
        with unittest.mock.patch.object(store, "swap_jobs", side_effect=paused_by_another_brain):
            check_in_run.fire(schedule, services(sent=send), MONDAY)
        send.assert_not_called()
        self.assertIsNone(self.waiting(check_in_id))

    def test_one_that_lost_an_entry_leaves_all_of_them_to_the_other(self):
        made = [self.make() for _ in range(2)]
        rows = [store.get_schedule(check_in_id) for check_in_id in made]
        store.save_job(made[1], {**check_in_run.find(made[1])[1], "state": {"calm": True}})
        self.assertFalse(store.swap_jobs([(row, {"kind": "check_in", "spec": {}, "state": {"taken": True}}, {}) for row in rows]))
        self.assertEqual(self.state(made[0]), {})


class KilledPartWay(CheckInCase):
    def test_before_the_claim_it_still_comes(self):
        check_in_id = self.make()
        with unittest.mock.patch.object(scheduler, "start_background"):
            scheduler.run_schedule(store.due_schedules(MONDAY.timestamp())[0], MONDAY)
        self.assertEqual(self.next_run(check_in_id), MONDAY)
        self.tick(MONDAY + MINUTE)
        self.assertEqual(self.titles(), [READY])

    def test_between_the_claim_and_the_message_it_is_told_as_missed_once(self):
        check_in_id = self.make()
        with unittest.mock.patch.object(notify, "send", side_effect=killed), self.assertRaises(Killed):
            self.tick()
        self.assertEqual((self.feed(), self.waiting(check_in_id)["phase"]), ([], "ready"))
        self.run_until(MONDAY + 10 * MINUTE, start=MONDAY + MINUTE)
        self.assertEqual((self.titles(), self.waiting(check_in_id)["why"]), ([PAST], "off"))
        latest = store.latest_announcement_id()
        self.run_until(MONDAY + 2 * WAIT, start=MONDAY + 11 * MINUTE)
        self.assertEqual((store.latest_announcement_id(), self.state(check_in_id).get("missed", 0)), (latest, 0))

    def test_right_after_the_message_it_is_not_told_again(self):
        check_in_id = self.make()
        with unittest.mock.patch.object(check_in_run, "note_on", side_effect=killed), self.assertRaises(Killed):
            self.tick()
        latest = store.latest_announcement_id()
        self.run_until(MONDAY + WAIT - MINUTE, start=MONDAY + MINUTE)
        self.assertEqual((self.titles(), store.latest_announcement_id(), self.waiting(check_in_id)["phase"]), ([READY], latest, "ready"))

    def test_while_telling_what_was_missed(self):
        for step, comes_again in (("send", True), ("note_on", False)):
            with self.subTest(step):
                check_in_id = self.make()
                late = MONDAY + timedelta(hours=1)
                self.tick(late)
                owner = notify if step == "send" else check_in_run
                with unittest.mock.patch.object(owner, step, side_effect=killed), self.assertRaises(Killed):
                    self.tick(late + MINUTE)
                told = store.latest_announcement_id()
                self.run_until(late + 10 * MINUTE, start=late + 2 * MINUTE)
                self.assertEqual((self.titles()[-1:], store.latest_announcement_id() > told), ([PAST], comes_again))
                check_ins.delete(check_in_id)

    def test_a_claim_just_made_is_left_alone(self):
        check_in_id = self.make()
        with unittest.mock.patch.object(notify, "send", side_effect=killed), self.assertRaises(Killed):
            self.tick()
        check_in_run.sweep(MONDAY + MINUTE / 2)
        self.assertEqual(self.waiting(check_in_id)["phase"], "ready")


OLDER_BRAIN_DUE = "SELECT id FROM schedules WHERE enabled = 1 AND next_run <= ?"


class AnOlderBrain(CheckInCase):
    def due_there(self):
        with store.connect() as connection:
            return [row["id"] for row in connection.execute(OLDER_BRAIN_DUE, ((MONDAY + 30 * DAY).timestamp(),))]

    def test_it_never_sees_one_as_due(self):
        check_in_id = self.make()
        self.assertEqual(self.due_there(), [])
        check_ins.pause(check_in_id)
        check_ins.resume(check_in_id, MONDAY)
        check_ins.change(check_in_id, {"when": "daily 21:00"}, {}, MONDAY)
        self.tick(MONDAY + DAY + timedelta(hours=1))
        check_in_run.begin(check_in_id, MONDAY + DAY + timedelta(hours=1))
        self.assertEqual((self.due_there(), len(self.feed())), ([], 1))

    def test_everything_else_is_still_due_there(self):
        created = store.create_schedule("Water", "say it", None, "once", MONDAY.timestamp(), "drink water")
        self.assertEqual(self.due_there(), [created["id"]])

    def test_the_apps_still_read_it_as_on(self):
        check_in_id = self.make()
        rows = [store.get_schedule(check_in_id), *store.list_schedules(), *store.list_job_schedules(), *store.due_schedules(MONDAY.timestamp())]
        self.assertEqual([(row["id"], row["enabled"]) for row in rows], [(check_in_id, 1)] * 4)


if __name__ == "__main__":
    unittest.main()
