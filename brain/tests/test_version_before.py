import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import owner_named  # noqa: E402
import store  # noqa: E402
import waiting_list  # noqa: E402

VERSION_BEFORE = "b7d1b218"
REPOSITORY = Path(__file__).resolve().parents[2]
WAITING = {"kind": "approval", "message": "m", "call": {"name": "t"}, "card": "c", "starts": True}
APPROVED = {**WAITING, "decision": "approve"}
NEXT_IN_THE_LINE_BEFORE = ("SELECT id FROM tasks WHERE status = 'queued' AND source NOT IN ('voice note', 'private voice note') "
                           "AND source != 'on your PC' ORDER BY id LIMIT 1")


def store_before():
    shown = subprocess.run(["git", "show", f"{VERSION_BEFORE}:brain/store.py"], cwd=REPOSITORY, capture_output=True, text=True, check=False)
    if shown.returncode:
        raise unittest.SkipTest(f"this copy of the repository doesn't hold {VERSION_BEFORE}")
    before = types.ModuleType("store_before")
    before.__file__ = store.__file__
    exec(compile(shown.stdout, "store_before.py", "exec"), before.__dict__)
    return before


class AfterGoingBack(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = str(Path(folder.name) / "arty.db")
        self.enterContext(unittest.mock.patch.object(store, "DB_FILE", self.file))
        store.init()

    def coding_job(self, **fields):
        number = store.create_task("fix it", "fix it", store.ARTY_CODE)["id"]
        store.update_task(number, **{"waiting": APPROVED, "status": "queued", **fields})
        return number

    def next_before(self):
        with store.connect() as connection:
            return connection.execute(NEXT_IN_THE_LINE_BEFORE).fetchone()

    def test_the_version_before_takes_no_coding_job_out_of_the_line(self):
        before = store_before()
        before.DB_FILE = self.file
        fresh, approved = store.create_task("a", "a", store.ARTY_CODE)["id"], self.coding_job()
        asked, was_running = self.coding_job(status="waiting", waiting=WAITING), self.coding_job(status="running")
        before.init()
        before.update_task(asked, status="queued", waiting=APPROVED)
        before.update_task(was_running, status="queued")
        ordinary = before.create_task("tidy", "tidy", "chat")["id"]
        self.assertEqual(before.claim_next_task()["id"], ordinary)
        self.assertIsNone(before.claim_next_task())
        store.init()
        self.assertEqual({store.get_task(number)["status"] for number in (fresh, approved, asked, was_running)}, {"queued"})
        self.assertEqual([store.claim_arty_code_task()["id"] for _ in range(3)], [approved, asked, was_running])

    def test_no_coding_job_stands_in_the_line_of_the_version_before(self):
        self.coding_job()
        self.assertIsNone(self.next_before())
        ordinary = store.create_task("tidy", "tidy", "chat")["id"]
        self.assertEqual(self.next_before()["id"], ordinary)

    def test_a_job_queued_before_the_update_leaves_that_line_too(self):
        number = self.coding_job()
        with store.write_lock, store.connect() as connection:
            for name in [row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")]:
                connection.execute(f"DROP TRIGGER {name}")
            connection.execute("UPDATE tasks SET status = 'queued' WHERE id = ?", (number,))
        self.assertEqual(self.next_before()["id"], number)
        store.init()
        self.assertIsNone(self.next_before())
        self.assertEqual(store.claim_arty_code_task()["id"], number)

    def test_a_coding_job_in_line_reads_as_queued_everywhere(self):
        number = self.coding_job()
        self.assertEqual(store.get_task(number)["status"], "queued")
        self.assertEqual([task["id"] for task in store.list_tasks("queued")], [number])
        self.assertEqual([(job["id"], job["status"]) for job in waiting_list.jobs(None)], [(number, "queued")])
        with store.connect() as connection:
            self.assertEqual([row["id"] for row in connection.execute(owner_named.WAITING_TASKS)], [number])
        self.assertTrue(store.move_task_to_front(number))
        self.assertEqual([task["id"] for task in store.unfinished_arty_code_tasks()], [])
        store.take_back_arty_code_task(number)
        self.assertEqual(store.get_task(number)["status"], "running")
        store.update_task(number, status="queued")
        self.assertFalse(store.end_task(number, "failed", "Stopped.", ("running",)))
        self.assertTrue(store.end_task(number, "failed", "Stopped.", ("queued", "running")))


if __name__ == "__main__":
    unittest.main()
