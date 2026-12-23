import http.client
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
_scratch = tempfile.mkdtemp(prefix="arty-line-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import background_tasks  # noqa: E402
import engine_guard  # noqa: E402
import gpu_queue  # noqa: E402
import gpu_wait  # noqa: E402
import inbox_tidy  # noqa: E402
import later_queue  # noqa: E402
import lectures  # noqa: E402
import notify  # noqa: E402
import personal  # noqa: E402
import queue_tools  # noqa: E402
import reply_wait  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402

APPROVED = {"kind": "approval", "message": "restart x", "decision": "approve", "note": "",
            "call": {"name": "homelab__restart_guest", "arguments": {"vmid": 103}}}
MINUTE = 60
LOCKED = sqlite3.OperationalError("unable to open database file")
LONGEST_TEST_WAIT_SECONDS = 5


class StopLoop(BaseException):
    pass


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class WithALine(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()
        lectures.init()
        with store.write_lock, store.connect() as connection:
            for table in ("tasks", "later", "lectures", "job_times"):
                connection.execute(f"DELETE FROM {table}")
        self.clock, self.told = Clock(), []
        self.busy = gpu_wait.BusyCheck()
        self.patch(gpu_queue, "worker", gpu_queue.Worker(self.clock))
        self.patch(gpu_queue, "shared_turn", gpu_queue.SharedTurn())
        self.patch(gpu_wait, "busy_check", self.busy)
        self.patch(gpu_queue.connections, "load_config", lambda: {})
        self.patch(notify, "listeners", [lambda title, message, *_: self.told.append((title, message))])
        self.patch(reply_wait, "busy_checks", [])

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def task(self, title, source="chat", minutes_ago=0, **fields):
        task = store.create_task(title, title, source)
        store.update_task(task["id"], created=time.time() - minutes_ago * MINUTE, **fields)
        return task["id"]

    def later(self, message="what caused the fall of Rome", minutes_ago=0):
        item, _ = later_queue.add({}, message, [], "")
        self.set_created("later", item["id"], minutes_ago)
        return item["id"]

    def lecture(self, title="Networks", minutes_ago=0, transcript="[00:00] TCP"):
        with store.write_lock, store.connect() as connection:
            lecture_id = connection.execute("INSERT INTO lectures (title, status, file_id, transcript, created, updated) VALUES (?, 'queued', '', ?, 0, 0)",
                                            (title, transcript)).lastrowid
        self.set_created("lectures", lecture_id, minutes_ago)
        return lecture_id

    def set_created(self, table, row_id, minutes_ago):
        with store.write_lock, store.connect() as connection:
            connection.execute(f"UPDATE {table} SET created = ? WHERE id = ?", (time.time() - minutes_ago * MINUTE, row_id))

    def line(self):
        return [(entry.job, entry.id) for entry in gpu_queue.line()]

    def claimed(self):
        taken = []
        while task := store.claim_next_task():
            taken.append(task["id"])
        return taken

    def measured(self, kind, *seconds):
        for amount in seconds:
            store.note_job_time(kind, amount)

    def place(self, job, item_id):
        return gpu_queue.places()[job, item_id].public()


class TheOrder(WithALine):
    def test_asked_for_goes_before_scheduled_before_upkeep(self):
        upkeep = self.task("fix", "self-heal", 5)
        scheduled = self.task("report", "schedule", 4)
        second, first = self.task("second", "api", 1), self.task("first", "chat", 2)
        expected = [first, second, scheduled, upkeep]
        self.assertEqual(self.line(), [(gpu_queue.TASK, task_id) for task_id in expected])
        self.assertEqual([entry.priority for entry in gpu_queue.line()], ["asked", "asked", "scheduled", "upkeep"])
        self.assertEqual(self.claimed(), expected)

    def test_a_job_that_has_waited_long_is_not_passed_for_ever(self):
        scheduled, upkeep = self.task("report", "schedule", 61), self.task("fix", "self-heal", 122)
        asked = self.task("new")
        self.assertEqual(self.claimed(), [upkeep, scheduled, asked])

    def test_questions_and_lectures_stand_in_the_same_line(self):
        task, later = self.task("a", "chat", 3), self.later(minutes_ago=2)
        lecture = self.lecture(minutes_ago=1)
        self.lecture(transcript=None)
        self.assertEqual(self.line(), [("task", task), ("later", later), ("lecture", lecture)])

    def test_the_newest_moved_to_the_front_is_next(self):
        first, later, last = self.task("a", "chat", 3), self.later(minutes_ago=2), self.task("c", "schedule", 1)
        self.assertEqual(background_tasks.decide_task(last, "front")[0], 200)
        self.assertEqual(self.line(), [("task", last), ("task", first), ("later", later)])
        time.sleep(0.05)
        self.assertEqual(later_queue.move_to_front(later)[1]["place"], 1)
        self.assertEqual(self.line(), [("later", later), ("task", last), ("task", first)])
        self.assertEqual(later_queue.claim_next()["id"], later)
        self.assertEqual(self.claimed(), [last, first])

    def test_the_question_moved_to_the_front_is_answered_first(self):
        first, second = self.later("what caused the fall of Rome", 2), self.later("who built the first lighthouse", 1)
        later_queue.move_to_front(second)
        self.assertEqual([later_queue.claim_next()["id"] for _ in range(2)], [second, first])

    def test_the_lecture_moved_to_the_front_is_written_up_first(self):
        first, second = self.lecture("Networks"), self.lecture("Databases")
        self.assertEqual(lectures.next_queued()["id"], first)
        lectures.move_to_front(second)
        self.assertEqual(lectures.next_queued()["id"], second)

    def test_only_a_waiting_job_moves(self):
        done = self.task("a", status="done")
        self.assertEqual(background_tasks.decide_task(done, "front")[0], 409)
        self.assertEqual(later_queue.move_to_front(999)[0], 404)
        self.assertEqual(lectures.move_to_front(999)[0], 404)

    def test_an_answered_task_counts_as_asked_for_now(self):
        scheduled = self.task("report", "schedule", 5)
        fix = self.task("fix", "self-heal", 1, waiting=APPROVED)
        self.assertEqual(self.claimed(), [fix, scheduled])

    def test_a_voice_note_is_not_in_the_line(self):
        note = self.task("note", store.VOICE_NOTE)
        self.assertEqual(self.line(), [])
        self.assertEqual(background_tasks.decide_task(note, "front")[0], 409)
        self.assertIsNone(store.get_task(note)["front"])


class ANewDatabase(WithALine):
    def test_there_is_no_line_before_any_table_is_made(self):
        self.patch(store, "DB_FILE", os.path.join(tempfile.mkdtemp(dir=_scratch), "new.db"))
        self.assertEqual(gpu_queue.line(), [])
        self.assertTrue(gpu_queue.is_quiet())


class TheWait(WithALine):
    def test_nothing_is_guessed_before_there_are_measured_times(self):
        first, second = self.task("a", minutes_ago=2), self.task("b", minutes_ago=1)
        self.measured("task", 60, 60)
        self.assertEqual(self.place("task", first), {"place": 1, "priority": "asked", "estimate_seconds": 0, "estimate": "under a minute"})
        self.assertEqual(self.place("task", second), {"place": 2, "priority": "asked", "estimate_seconds": None, "estimate": "can't tell yet"})

    def test_the_wait_adds_up_the_jobs_ahead(self):
        self.measured("task", 60, 120, 600)
        self.measured("later", 100, 120, 140)
        self.task("a", minutes_ago=3)
        self.later(minutes_ago=2)
        last = self.task("c", minutes_ago=1)
        self.assertEqual(self.place("task", last), {"place": 3, "priority": "asked", "estimate_seconds": 240, "estimate": "about 4 minutes"})

    def test_one_unmeasured_kind_ahead_makes_the_wait_unknown(self):
        self.measured("task", 60, 60, 60)
        self.lecture(minutes_ago=2)
        self.assertIsNone(self.place("task", self.task("b"))["estimate_seconds"])

    def test_the_running_job_counts_for_what_it_has_left(self):
        self.measured("task", 100, 200, 300)
        waiting = self.task("a")
        with gpu_queue.worker.busy_with("task", lambda: False):
            self.clock.now += 150
            self.assertEqual(self.place("task", waiting)["estimate_seconds"], 100)
            self.clock.now += 200
            self.assertEqual(self.place("task", waiting)["estimate"], "can't tell yet")

    def test_only_finished_jobs_are_measured_and_the_newest_twenty_kept(self):
        for is_done in (True, False):
            with gpu_queue.worker.busy_with("task", lambda is_done=is_done: is_done):
                self.clock.now += 30
        self.assertEqual(store.job_times(), {"task": [30]})
        self.measured("task", *range(25))
        self.assertEqual(store.job_times()["task"], list(range(5, 25)))

    def test_a_question_that_waits_for_a_free_gpu_gets_no_estimate(self):
        self.measured("later", 60, 60, 60)
        later, task = self.later(minutes_ago=1), self.task("a")
        self.busy.cached = (time.time(), gpu_wait.Busy(gpu_wait.TRAINING))
        self.assertIsNone(self.place("later", later)["estimate_seconds"])
        self.assertEqual(self.place("task", task)["estimate_seconds"], 0)
        self.busy.cached = (time.time(), gpu_wait.Busy(gpu_wait.PC_MODEL))
        self.assertIsNone(self.place("task", task)["estimate_seconds"])

    def test_a_job_of_the_line_itself_does_not_hold_a_question_back(self):
        later = self.later()
        self.busy.cached = (time.time(), gpu_wait.Busy(gpu_wait.LONG_JOB))
        self.assertIsNone(gpu_queue.held_reason())
        self.assertEqual(self.place("later", later)["estimate_seconds"], 0)

    def test_switched_off_estimates_stay_off(self):
        task = self.task("a")
        self.assertIsNone(gpu_queue.places({"wait_estimates": False})["task", task].estimate_seconds)


class ARestart(WithALine):
    def test_waiting_jobs_are_still_there_in_order(self):
        for title, source in (("a", "schedule"), ("b", "chat"), ("c", "api")):
            self.task(title, source)
        self.later()
        moved = self.task("d")
        background_tasks.decide_task(moved, "front")
        before = self.line()
        store.init()
        later_queue.init()
        lectures.init()
        self.assertEqual(self.line(), before)
        self.assertEqual(before[0], ("task", moved))

    def test_a_running_task_is_reported_as_interrupted_once_and_never_run_again(self):
        task_id = self.task("tidy the photos")
        store.claim_next_task()
        store.init()
        background_tasks.report_after_a_restart()
        background_tasks.report_after_a_restart()
        self.assertEqual((store.get_task(task_id)["status"], self.claimed()), ("failed", []))
        self.assertIn("Interrupted", store.get_task(task_id)["result"])
        self.assertEqual([title for title, _ in self.told], [f"Arty: task #{task_id} was interrupted"])

    def test_a_question_being_answered_waits_again(self):
        later = self.later()
        later_queue.claim_next()
        later_queue.put_back_unanswered()
        self.assertEqual(self.line(), [("later", later)])

    def test_a_job_whose_end_could_not_be_saved_is_found_without_a_restart(self):
        task_id, later = self.task("tidy the photos"), self.later()
        store.claim_next_task()
        later_queue.claim_next()
        self.patch(background_tasks, "line_step", unittest.mock.Mock(side_effect=StopLoop))
        for _ in range(2):
            with self.assertRaises(StopLoop):
                background_tasks.worker_loop()
        self.assertEqual((store.get_task(task_id)["status"], self.line()), ("failed", [("later", later)]))
        self.assertEqual(store.get_task(task_id)["result"], background_tasks.OUTCOME_LOST)
        self.assertEqual([title for title, _ in self.told], [f"Arty: task #{task_id} was interrupted"])

    def test_what_was_left_running_is_looked_for_once_a_minute(self):
        looked, steps = [], [20] * 7
        self.patch(background_tasks, "line_step", lambda: False)
        self.patch(background_tasks, "tests_worker_step", lambda: False)
        self.patch(background_tasks.allow_cards, "expire_due", lambda: None)
        self.patch(background_tasks, "close_what_was_left_running", lambda: looked.append(self.clock.now))

        def sleep(_):
            if not steps:
                raise StopLoop
            self.clock.now += steps.pop()

        self.patch(background_tasks, "time", unittest.mock.Mock(monotonic=self.clock, sleep=sleep))
        with self.assertRaises(StopLoop):
            background_tasks.worker_loop()
        self.assertEqual(looked, [1000, 1060, 1120])

    def test_one_that_can_not_be_closed_does_not_stop_the_others_from_being_closed(self):
        task_id = self.task("tidy the photos")
        store.claim_next_task()
        with unittest.mock.patch.object(later_queue, "put_back_unanswered", side_effect=LOCKED), self.assertLogs("brain", "ERROR"):
            background_tasks.close_what_was_left_running()
        self.assertEqual(store.get_task(task_id)["status"], "failed")

    def test_a_lecture_whose_end_could_not_be_saved_is_found_without_a_restart(self):
        lecture_id = self.lecture()
        for status in ("transcribing", "writing notes", "making cards"):
            with self.subTest(status=status):
                lectures._update(lecture_id, status=status)
                self.assertEqual(lectures.next_queued()["id"], lecture_id)
                self.assertEqual(self.line(), [("lecture", lecture_id)])

    def test_an_approval_covers_only_its_own_call_and_ends_with_an_interrupted_task(self):
        waiting = self.task("queued", waiting=APPROVED)
        store.init()
        self.assertEqual(store.get_task(waiting)["waiting"], APPROVED)
        store.claim_next_task()
        store.update_task(waiting, waiting={**APPROVED, "applying": True})
        store.init()
        background_tasks.report_after_a_restart()
        self.assertEqual((store.get_task(waiting)["status"], store.get_task(waiting)["waiting"]), ("failed", None))

    def approved_on_a_card(self, decision="approve", **details):
        ran = []
        self.patch(background_tasks, "run_approved_call", lambda call: ran.append(call) or "restarted")
        self.patch(background_tasks, "run_agent", lambda config, state, run: {"status": "done", "answer": "It is back up.", "tools_used": []})
        self.patch(background_tasks, "archive_turn", lambda *turn: None)
        self.patch(background_tasks, "fix_still_needed", lambda waiting: (True, ""))
        self.patch(background_tasks.connections.hub, "refresh", lambda: None)
        task_id = self.task("restart", history={"messages": []}, **details)
        asked = {key: value for key, value in APPROVED.items() if key not in ("decision", "note")}
        allow_cards.hold_task_on_card(task_id, asked, status="waiting")
        self.assertEqual(background_tasks.decide_task(task_id, decision)[0], 200)
        return task_id, ran

    def restarted(self):
        store.init()
        background_tasks.report_after_a_restart()

    def run_out(self, task_id):
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE allow_cards SET expires = ? WHERE task_id = ?", (time.time() - 1, task_id))

    def test_an_approved_action_that_had_not_started_runs_once_after_a_restart(self):
        task_id, ran = self.approved_on_a_card()
        self.restarted()
        self.assertTrue(background_tasks.worker_step())
        self.restarted()
        self.assertFalse(background_tasks.worker_step())
        self.assertEqual(ran, [APPROVED["call"]])
        self.assertEqual(store.get_task(task_id)["status"], "done")

    def test_an_approved_action_does_not_run_after_its_approval_ran_out(self):
        for source in ("chat", inbox_tidy.SOURCE):
            with self.subTest(source=source):
                self.told.clear()
                task_id, ran = self.approved_on_a_card()
                with store.write_lock, store.connect() as connection:
                    connection.execute("UPDATE tasks SET source = ? WHERE id = ?", (source, task_id))
                self.run_out(task_id)
                self.restarted()
                background_tasks.worker_step()
                task = store.get_task(task_id)
                self.assertEqual((ran, task["status"], task["waiting"]), ([], "cancelled", None))
                self.assertIn("ran out", task["result"])
                self.assertEqual([message for _, message in self.told], [f"restart\n\n{task['result']}"])
                self.assertEqual(self.claimed(), [])

    def last_result(self, task_id):
        return store.get_task(task_id)["history"]["messages"][-1]["content"]

    def test_an_approval_that_ran_out_while_it_was_carried_out_still_says_it_may_have_happened(self):
        task_id, ran = self.approved_on_a_card()
        store.update_task(task_id, waiting={**store.get_task(task_id)["waiting"], "applying": True})
        self.run_out(task_id)
        background_tasks.worker_step()
        self.assertEqual((ran, store.get_task(task_id)["status"], self.last_result(task_id)),
                         ([], "done", background_tasks.INTERRUPTED_DECISION))

    def test_a_no_still_counts_after_its_card_ran_out(self):
        task_id, ran = self.approved_on_a_card("deny")
        self.run_out(task_id)
        background_tasks.worker_step()
        self.assertEqual((ran, store.get_task(task_id)["status"], self.last_result(task_id)), ([], "done", background_tasks.DENIED))

    def test_an_approval_whose_card_is_gone_is_not_used(self):
        task_id, ran = self.approved_on_a_card()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM allow_cards WHERE task_id = ?", (task_id,))
        background_tasks.worker_step()
        self.assertEqual((ran, store.get_task(task_id)["status"]), ([], "cancelled"))

    def test_moving_a_task_that_waits_for_a_yes_does_not_answer_it(self):
        asked = {key: value for key, value in APPROVED.items() if key not in ("decision", "note")}
        task_id = self.task("restart", status="waiting", waiting=asked)
        self.assertEqual(background_tasks.decide_task(task_id, "front")[0], 409)
        self.assertEqual((store.get_task(task_id)["status"], store.get_task(task_id)["waiting"]), ("waiting", asked))

    def test_a_damaged_file_is_set_aside_and_a_new_line_started(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-line-"))
        path = folder / "arty.db"
        path.write_bytes(b"this is not a database, " * 400)
        self.patch(store, "DB_FILE", str(path))
        self.patch(store, "damaged_copies", [])
        with self.assertLogs("brain", "ERROR"):
            store.init()
        kept = [name for name in folder.iterdir() if ".damaged-" in name.name]
        self.assertEqual([name.read_bytes()[:22] for name in kept], [b"this is not a database"])
        self.assertEqual(self.claimed(), [])
        background_tasks.report_after_a_restart()
        self.assertEqual([title for title, _ in self.told], [background_tasks.DAMAGED_TITLE])

    def test_what_belongs_to_a_damaged_file_is_set_aside_with_it(self):
        path = Path(tempfile.mkdtemp(prefix="arty-line-")) / "arty.db"
        self.patch(store, "DB_FILE", str(path))
        store.init()
        left = {"": b"this is not a database", "-wal": b"changes not yet in the file", "-shm": b"where they are"}
        for ending, content in left.items():
            Path(f"{path}{ending}").write_bytes(content)
        with self.assertLogs("brain", "ERROR"):
            kept = store.set_aside(str(path))
        self.assertEqual({ending: Path(f"{kept}{ending}").read_bytes() for ending in left}, left)
        self.assertEqual(sorted(name.name for name in path.parent.iterdir()), sorted(Path(f"{kept}{ending}").name for ending in left))
        store.init()
        with store.connect() as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_a_locked_database_is_not_called_damaged(self):
        with unittest.mock.patch.object(store, "connection_to") as opened:
            opened.return_value.execute.side_effect = sqlite3.OperationalError("database is locked")
            self.assertFalse(store.is_damaged(store.DB_FILE))


class OneAtATime(WithALine):
    def setUp(self):
        super().setUp()
        self.ran = []
        self.patch(background_tasks, "worker_step", lambda: self.take("task"))
        self.patch(background_tasks, "turn_takers", {"later": lambda: self.take("later"), "lecture": lambda: self.take("lecture")})
        self.can_run = {"task", "later", "lecture"}

    def take(self, job):
        self.ran.append(job)
        return job in self.can_run

    def test_the_first_in_line_runs_and_only_that_one(self):
        self.later(minutes_ago=2)
        self.task("a")
        self.assertTrue(background_tasks.line_step())
        self.assertEqual(self.ran, ["later"])

    def test_one_that_cannot_run_now_does_not_block_the_others(self):
        self.can_run = {"task"}
        self.later(minutes_ago=2)
        self.lecture(minutes_ago=1)
        self.task("a")
        self.assertTrue(background_tasks.line_step())
        self.assertEqual(self.ran, ["later", "lecture", "task"])

    def test_one_that_breaks_does_not_block_the_others(self):
        self.later(minutes_ago=2)
        self.task("a")
        self.patch(background_tasks, "turn_takers", {"later": unittest.mock.Mock(side_effect=http.client.BadStatusLine("nonsense"))})
        with self.assertLogs("brain", "ERROR"):
            self.assertTrue(background_tasks.line_step())
        self.assertEqual(self.ran, ["task"])

    def test_tasks_still_run_when_the_line_can_not_be_read(self):
        self.patch(gpu_queue, "line", unittest.mock.Mock(side_effect=LOCKED))
        with self.assertLogs("brain", "ERROR"):
            self.assertTrue(background_tasks.line_step())
        self.assertEqual(self.ran, ["task"])

    def test_a_live_chat_goes_first(self):
        self.task("a")
        answers = iter([True, True, False])
        self.patch(reply_wait, "busy_checks", [lambda: next(answers)])
        with unittest.mock.patch.object(reply_wait.time, "sleep") as slept:
            background_tasks.line_step()
        self.assertEqual((slept.call_count, self.ran), (2, ["task"]))


class AQuestionsTurn(WithALine):
    def take_turn(self, busy=None, chatting=False):
        self.busy.cached = (time.time(), busy)
        run_turn = unittest.mock.Mock(return_value=("Because.", [], {}, None))
        with unittest.mock.patch.object(gpu_wait, "checked_busy", return_value=busy):
            return later_queue.take_turn({}, run_turn, lambda: chatting)

    def test_it_is_answered_only_when_the_gpu_is_free_and_nobody_chats(self):
        later = self.later()
        self.assertFalse(self.take_turn(gpu_wait.Busy(gpu_wait.TRAINING)))
        self.assertFalse(self.take_turn(chatting=True))
        self.assertTrue(self.take_turn())
        self.assertEqual(later_queue.get(later)["status"], later_queue.DONE)
        self.assertEqual(list(store.job_times()), ["later"])

    def test_the_time_of_one_that_failed_is_not_kept(self):
        self.later()
        with unittest.mock.patch.object(gpu_wait, "checked_busy", return_value=None), self.assertLogs("brain", "ERROR"):
            self.assertTrue(later_queue.take_turn({}, unittest.mock.Mock(side_effect=OSError("engine gone")), lambda: False))
        self.assertEqual(store.job_times(), {})

    def test_an_old_one_still_expires_while_the_gpu_is_busy(self):
        later = self.later(minutes_ago=13 * MINUTE)
        self.assertFalse(self.take_turn(gpu_wait.Busy(gpu_wait.TRAINING)))
        self.assertEqual(later_queue.get(later)["status"], later_queue.EXPIRED)

    def test_one_that_can_not_be_read_fails_and_leaves_its_place(self):
        later = self.later()
        with store.write_lock, store.connect() as connection:
            connection.execute("UPDATE later SET context = 'broken' WHERE id = ?", (later,))
        with self.assertLogs("brain", "ERROR"):
            self.assertTrue(self.take_turn())
        self.assertEqual((later_queue.get(later)["status"], self.line()), (later_queue.FAILED, []))


class ARunningTaskGivesWay(unittest.TestCase):
    def waits(self, **options):
        with unittest.mock.patch.object(reply_wait, "wait_for_the_reply") as waited, \
                unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), engine_guard.background(**options):
            engine_guard.wait_for_manual_rpc()
        return waited.call_args_list

    def test_before_each_model_call_it_lets_a_live_chat_finish(self):
        self.assertEqual(self.waits(task=True), [unittest.mock.call(engine_guard.MOST_LIVE_CHAT_WAIT_SECONDS)])
        self.assertEqual(self.waits(), [])


class ASharedTurn(WithALine):
    def setUp(self):
        super().setUp()
        self.patch(gpu_queue, "WITHDRAWN_CHECK_SECONDS", 0.01)
        self.shared = gpu_queue.shared_turn
        self.shared.is_open = True

    def lent(self):
        outcome = []
        thread = threading.Thread(target=lambda: outcome.append(self.shared.lend()), daemon=True)
        thread.start()
        thread.join(LONGEST_TEST_WAIT_SECONDS)
        return outcome

    def test_a_wait_that_breaks_gives_the_place_back(self):
        with self.assertRaises(sqlite3.OperationalError), self.shared.borrowed("lecture", unittest.mock.Mock(side_effect=LOCKED)):
            self.fail("the turn was never granted")
        self.assertEqual(self.lent(), [False])

    def test_a_borrower_that_died_while_it_had_the_turn_does_not_keep_it(self):
        turn = self.shared.borrowed("lecture", lambda: False)
        threading.Thread(target=turn.__enter__, daemon=True).start()
        until = time.monotonic() + LONGEST_TEST_WAIT_SECONDS
        while self.shared.borrower is None and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual((self.lent(), gpu_queue.worker.running), ([True], None))

    def test_a_borrower_that_died_before_its_turn_is_passed(self):
        thread = threading.Thread(target=lambda: setattr(self.shared, "borrower", gpu_queue.Borrower("lecture")))
        thread.start()
        thread.join()
        self.assertEqual((self.lent(), gpu_queue.worker.running), ([False], None))

    def test_one_that_is_called_off_does_not_take_the_place_of_the_next(self):
        following = gpu_queue.Borrower("lecture")

        def called_off_just_as_it_is_granted():
            if self.shared.borrower is not following:
                granted, self.shared.borrower = self.shared.borrower, following
                threading.Timer(0.05, granted.granted.set).start()
            return True

        with self.shared.borrowed("lecture", called_off_just_as_it_is_granted) as turn:
            self.assertTrue(turn.granted.is_set())
        self.assertIs(self.shared.borrower, following)


class Lectures(WithALine):
    def test_a_lecture_takes_its_turn_from_the_one_worker(self):
        lecture_id = self.lecture()
        gpu_queue.shared_turn.is_open = True
        outcome = {"status": "done", "notes": "n", "cards": 0, "error": None}
        with unittest.mock.patch.object(lectures, "_write_up", return_value=outcome) as written:
            thread = threading.Thread(target=lectures.process, args=(lectures.get(lecture_id), None), daemon=True)
            thread.start()
            time.sleep(0.1)
            written.assert_not_called()
            self.assertEqual(self.line(), [("lecture", lecture_id)])
            until = time.monotonic() + 5
            while not gpu_queue.shared_turn.lend() and time.monotonic() < until:
                time.sleep(0.01)
            thread.join(5)
        written.assert_called_once()
        self.assertEqual(list(store.job_times()), ["lecture"])

    def test_a_moment_without_the_database_while_it_waits_does_not_lose_the_lecture(self):
        lecture_id = self.lecture()
        row = lectures.get(lecture_id)
        gpu_queue.shared_turn.is_open = True
        self.patch(gpu_queue, "WITHDRAWN_CHECK_SECONDS", 0.01)
        failed, outcomes = threading.Event(), []

        def is_finished(_):
            if not failed.is_set():
                failed.set()
                raise LOCKED
            return False

        with unittest.mock.patch.object(lectures, "is_finished", is_finished), self.assertLogs("brain.lectures", "ERROR"), \
                unittest.mock.patch.object(lectures, "_write_up", return_value={"status": "done"}):
            thread = threading.Thread(target=lambda: outcomes.append(lectures.process(row, None)), daemon=True)
            thread.start()
            self.assertTrue(failed.wait(LONGEST_TEST_WAIT_SECONDS))
            threading.Thread(target=gpu_queue.shared_turn.lend, daemon=True).start()
            thread.join(LONGEST_TEST_WAIT_SECONDS)
        self.assertEqual(outcomes, [{"status": "done"}])

    def test_a_moment_without_the_database_does_not_count_as_cancelled(self):
        with unittest.mock.patch.object(lectures, "is_finished", side_effect=LOCKED), self.assertLogs("brain.lectures", "ERROR"):
            self.assertIs(lectures.was_called_off(self.lecture()), False)

    def test_a_moment_without_the_database_before_a_model_call_does_not_lose_the_lecture(self):
        personal.init()

        def complete(prompt, json_mode=False):
            engine_guard.wait_for_manual_rpc()
            return '{"cards": []}' if json_mode else "notes"

        with unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), \
                unittest.mock.patch.object(lectures, "is_finished", side_effect=LOCKED), self.assertLogs("brain.lectures", "ERROR"):
            self.assertEqual(lectures.process(lectures.get(self.lecture()), complete)["status"], "done")

    def test_notes_that_could_not_be_saved_are_not_announced(self):
        announce = unittest.mock.Mock()
        with unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), \
                unittest.mock.patch.object(lectures, "next_queued", side_effect=[{"id": 3, "title": "Networks"}, StopLoop]), \
                unittest.mock.patch.object(lectures, "process", return_value={"status": "done", "cards": 1}), \
                unittest.mock.patch.object(lectures, "_update", side_effect=LOCKED), self.assertLogs("brain.lectures", "ERROR"), \
                self.assertRaises(StopLoop):
            lectures.worker(None, announce)
        announce.assert_not_called()

    def saved_for(self, title):
        with store.connect() as connection:
            return (connection.execute("SELECT COUNT(*) FROM cards WHERE topic = ?", (title.lower(),)).fetchone()[0],
                    connection.execute("SELECT COUNT(*) FROM notes WHERE text LIKE ?", (f"%{title}%",)).fetchone()[0])

    def test_a_final_save_that_fails_once_adds_nothing_twice_and_asks_nothing_again(self):
        personal.init()
        lecture_id, asked, failed, pauses = self.lecture("Saved late"), [], [], []
        save, announce = lectures._update, unittest.mock.Mock()

        def complete(prompt, json_mode=False):
            asked.append(json_mode)
            return f'{{"cards": [{{"question": "Is UDP reliable, wording {len(asked)}?", "answer": "No"}}]}}' if json_mode else "notes"

        def fails_once(lecture, **fields):
            if fields.get("status") == "done" and not failed:
                failed.append(True)
                raise LOCKED
            save(lecture, **fields)

        def pause(timeout):
            pauses.append(timeout)
            if lectures.get(lecture_id)["status"] == "done":
                raise StopLoop

        with unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), \
                unittest.mock.patch.object(lectures, "_update", fails_once), unittest.mock.patch.object(lectures._wake, "wait", pause), \
                self.assertLogs("brain.lectures", "ERROR"), self.assertRaises(StopLoop):
            lectures.worker(complete, announce)
        self.assertEqual((asked, self.saved_for("Saved late")), ([False, True], (1, 1)))
        lecture = lectures.get(lecture_id)
        self.assertEqual((lecture["status"], lecture["cards"], announce.call_count), ("done", 1, 1))
        self.assertNotIn("saved", lecture)

    def test_saves_that_keep_failing_wait_longer_each_time(self):
        pauses = []

        def pause(timeout):
            pauses.append(timeout)
            if len(pauses) == 7:
                raise StopLoop

        with unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False), \
                unittest.mock.patch.object(lectures, "next_queued", side_effect=[{"id": 3, "title": "Networks"}] * 7 + [StopLoop]), \
                unittest.mock.patch.object(lectures, "process", return_value={"status": "done", "cards": 1}), \
                unittest.mock.patch.object(lectures, "_update", side_effect=LOCKED), self.assertLogs("brain.lectures", "ERROR"), \
                unittest.mock.patch.object(lectures._wake, "wait", pause), self.assertRaises(StopLoop):
            lectures.worker(None, unittest.mock.Mock())
        self.assertEqual(pauses, [2, 4, 8, 16, 32, 60, 60])

    def cancelled_while_saving(self, title, when):
        personal.init()
        lecture_id, answers, connect = self.lecture(title), [], store.connect

        def cancel():
            answers.append(lectures.cancel(lecture_id))

        class CancelsWhileSaving:
            def __init__(self, connection):
                self.connection, self.canceller = connection, threading.Thread(target=cancel, daemon=True)

            def __enter__(self):
                self.connection.__enter__()
                return self

            def __exit__(self, *details):
                return self.connection.__exit__(*details)

            def execute(self, query, *values):
                found = self.connection.execute(query, *values)
                if query.startswith(when) and not answers and not self.canceller.is_alive():
                    self.canceller.start()
                    self.canceller.join(0.2)
                return found

        def complete(prompt, json_mode=False):
            return '{"cards": [{"question": "Is UDP reliable?", "answer": "No"}, {"question": "And TCP?", "answer": "Yes"}]}' if json_mode else "notes"

        outcome = None
        with unittest.mock.patch.object(store, "connect", lambda: CancelsWhileSaving(connect())):
            try:
                outcome = lectures.process(lectures.get(lecture_id), complete)
            except lectures.LectureCancelled:
                pass
            until = time.monotonic() + LONGEST_TEST_WAIT_SECONDS
            while not answers and time.monotonic() < until:
                time.sleep(0.01)
        return answers[0][0], outcome is not None, self.saved_for(title)

    def test_cancelling_while_the_cards_are_saved_is_refused_or_keeps_nothing(self):
        for title, when in (("Cut at the cards", "INSERT INTO cards"), ("Cut at the note", "INSERT INTO notes")):
            with self.subTest(when=when):
                self.assertEqual(self.cancelled_while_saving(title, when), (409, True, (2, 1)))

    def test_a_save_that_breaks_halfway_keeps_no_cards(self):
        personal.init()
        broken = '{"cards": [{"question": "Is UDP reliable?", "answer": "No"}, {"question": "half \\ud83d", "answer": "No"}]}'
        with self.assertRaises(UnicodeEncodeError):
            lectures.process(lectures.get(self.lecture("Broken halfway")), lambda prompt, json_mode=False: broken if json_mode else "notes")
        self.assertEqual(self.saved_for("Broken halfway"), (0, 0))

    def test_a_lecture_whose_cards_are_saved_says_why_it_can_not_be_cancelled(self):
        personal.init()
        lecture_id = self.lecture("Saved already")
        lectures.process(lectures.get(lecture_id), lambda prompt, json_mode=False: '{"cards": []}' if json_mode else "notes")
        status, body = lectures.cancel(lecture_id)
        self.assertEqual((status, body["error"]["message"]), (409, "too late to cancel: its notes and cards are saved"))
        self.assertEqual(lectures.cancel(999999)[0], 404)

    def test_each_model_call_of_a_lecture_lets_a_live_chat_finish_first(self):
        personal.init()

        def complete(prompt, json_mode=False):
            engine_guard.wait_for_manual_rpc()
            return '{"cards": []}' if json_mode else "notes"

        with unittest.mock.patch.object(reply_wait, "wait_for_the_reply") as waited, \
                unittest.mock.patch.object(engine_guard, "manual_rpc_busy", return_value=False):
            lectures.process(lectures.get(self.lecture()), complete)
        self.assertEqual(waited.call_args_list, [unittest.mock.call(engine_guard.MOST_LIVE_CHAT_WAIT_SECONDS)] * 2)

    def test_cancelling_during_the_last_model_call_saves_no_cards_and_no_note(self):
        personal.init()
        lecture_id = self.lecture("Cancelled at the end")

        def complete(prompt, json_mode=False):
            if not json_mode:
                return "notes"
            lectures.cancel(lecture_id)
            return '{"cards": [{"question": "Is UDP reliable?", "answer": "No"}]}'

        with self.assertRaises(lectures.LectureCancelled):
            lectures.process(lectures.get(lecture_id), complete)
        with store.connect() as connection:
            saved = [connection.execute(query).fetchone()[0] for query in (
                "SELECT COUNT(*) FROM cards WHERE topic = 'cancelled at the end'", "SELECT COUNT(*) FROM notes WHERE text LIKE '%Cancelled at the end%'")]
        self.assertEqual((saved, lectures.get(lecture_id)["status"]), ([0, 0], "failed"))

    def test_a_cancelled_lecture_is_not_written_and_not_brought_back(self):
        lecture_id = self.lecture()
        row = lectures.get(lecture_id)
        self.assertEqual(lectures.cancel(lecture_id)[1]["error"], lectures.CANCELLED)
        self.assertEqual(lectures.cancel(lecture_id)[0], 409)
        with self.assertRaises(lectures.LectureCancelled):
            lectures.process(row, None)
        self.assertEqual((lectures.get(lecture_id)["status"], self.line()), ("failed", []))

    def test_cancelling_while_it_waits_lets_the_lecture_worker_go(self):
        lecture_id, raised = self.lecture(), []
        gpu_queue.shared_turn.is_open = True

        def process():
            try:
                lectures.process(lectures.get(lecture_id), None)
            except lectures.LectureCancelled:
                raised.append(True)

        with unittest.mock.patch.object(gpu_queue, "WITHDRAWN_CHECK_SECONDS", 0.01):
            thread = threading.Thread(target=process, daemon=True)
            thread.start()
            time.sleep(0.1)
            lectures.cancel(lecture_id)
            thread.join(5)
        self.assertEqual((raised, gpu_queue.shared_turn.lend()), ([True], False))


class Limits(WithALine):
    def test_the_line_has_a_most(self):
        self.patch(gpu_queue, "MOST_WAITING", 2)
        for title in ("a", "b"):
            gpu_queue.add_task(title, title, "chat")
        with self.assertRaises(gpu_queue.NotQueued):
            gpu_queue.add_task("c", "c", "chat")
        self.assertEqual(len(self.line()), 2)

    def test_voice_notes_do_not_fill_the_line(self):
        self.patch(gpu_queue, "MOST_WAITING", 1)
        for source in store.VOICE_NOTE_SOURCES:
            self.task("note", source)
        gpu_queue.add_task("a", "a", "chat")
        self.assertEqual(len(self.line()), 1)

    def test_instructions_have_a_most(self):
        gpu_queue.add_task("a", "x" * gpu_queue.MOST_INSTRUCTION_CHARS, "chat")
        with self.assertRaises(gpu_queue.NotQueued):
            gpu_queue.add_task("a", "x" * (gpu_queue.MOST_INSTRUCTION_CHARS + 1), "chat")

    def test_lectures_have_a_most(self):
        self.patch(lectures, "MOST_WAITING", 1)
        self.patch(lectures.media, "get", lambda file_id: {"id": file_id, "kind": "audio"})
        lectures.add("a", "one")
        with self.assertRaises(lectures.LectureError):
            lectures.add("b", "two")

    def test_a_schedule_that_finds_the_line_full_says_so(self):
        self.patch(gpu_queue, "MOST_WAITING", 0)
        now = scheduler.datetime.now()
        schedule = store.create_schedule("Report", "write the report", None, "once", now.timestamp())
        scheduler.run_schedule(schedule, now)
        self.assertEqual((self.line(), [title for title, _ in self.told]), ([], ["Not run: Report"]))


class Upkeep(WithALine):
    def test_upkeep_waits_for_a_quiet_line_but_not_for_ever(self):
        upkeep = gpu_queue.Upkeep(self.clock)
        task = self.task("a")
        self.assertFalse(upkeep.may_start("style"))
        self.clock.now += gpu_queue.UPKEEP_WAITS_AT_MOST_SECONDS
        self.assertTrue(upkeep.may_start("style"))
        self.assertFalse(upkeep.may_start("style"))
        store.cancel_task(task, None)
        self.assertTrue(upkeep.may_start("style"))

    def test_a_hold_from_the_day_before_does_not_count(self):
        upkeep = gpu_queue.Upkeep(self.clock)
        self.task("a")
        self.assertFalse(upkeep.may_start("style"))
        self.clock.now += 24 * 60 * MINUTE
        self.assertFalse(upkeep.may_start("style"))
        for _ in range(2):
            self.clock.now += gpu_queue.UPKEEP_WAITS_AT_MOST_SECONDS / 2
            started = upkeep.may_start("style")
        self.assertTrue(started)

    def test_a_hold_that_is_asked_for_again_and_again_goes_on(self):
        upkeep, started = gpu_queue.Upkeep(self.clock), []
        self.task("a")
        for _ in range(3):
            started.append(upkeep.may_start("style"))
            self.clock.now += 20 * MINUTE
        self.assertEqual(started, [False, False, True])

    def test_style_desktop_and_memory_upkeep_each_wait_for_the_line(self):
        self.patch(scheduler, "_style_attempt", {"time": 0})
        for name, starts, module in (("style", scheduler.start_style_refresh, scheduler.style),
                                     ("desktop look", scheduler.start_desktop_look, scheduler.desktop_look),
                                     ("memory tidy", scheduler.start_memory_tidy, scheduler.memory_tidy)):
            for may_start in (False, True):
                with self.subTest(name=name, may_start=may_start), unittest.mock.patch.object(module, "due", return_value=True), \
                        unittest.mock.patch.object(gpu_queue.upkeep, "may_start", return_value=may_start) as asked, \
                        unittest.mock.patch.object(scheduler, "start_background") as started:
                    starts()
                    asked.assert_called_once_with(name)
                    self.assertEqual(started.called, may_start)


class InABackgroundTask(unittest.TestCase):
    def test_a_task_sees_the_line_but_is_not_offered_to_change_it(self):
        offered = {is_background: {tool["function"]["name"] for tool in agent_loop.tools_for_turn(
            {"hidden_tools": []}, agent_loop.AgentRun(background=is_background), False, ([], "", None))} for is_background in (True, False)}
        self.assertIn("list_tasks", offered[True])
        self.assertEqual((offered[True] & set(queue_tools.TOOLS), offered[False] & set(queue_tools.TOOLS)), (set(), set(queue_tools.TOOLS)))


if __name__ == "__main__":
    unittest.main()
