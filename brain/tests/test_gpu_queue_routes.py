import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import Server  # noqa: E402

import connections  # noqa: E402
import later_queue  # noqa: E402
import lectures  # noqa: E402
import store  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
FIELDS = {"place", "priority", "estimate_seconds", "estimate"}
LONG = "x" * 20_001


class TheLineOverTheApi(Server):
    def setUp(self):
        super().setUp()
        later_queue.init()
        lectures.init()
        with store.write_lock, store.connect() as connection:
            for table in ("tasks", "later", "lectures"):
                connection.execute(f"DELETE FROM {table}")
        patcher = unittest.mock.patch.object(connections, "load_config", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, method, path, body=None, **options):
        status, raw = self.request(method, path, body, **options)
        return status, json.loads(raw)

    def task(self, title):
        return self.call("POST", "/v1/tasks", {"instructions": title, "title": title})[1]

    def lecture(self):
        with store.write_lock, store.connect() as connection:
            return connection.execute("INSERT INTO lectures (title, status, transcript, created, updated) "
                                      "VALUES ('Networks', 'queued', '[00:00] TCP', 1, 1)").lastrowid

    def test_every_waiting_job_shows_its_place_and_wait(self):
        lecture = self.lecture()
        made = self.task("tides")
        later = self.call("POST", "/v1/later", {"message": "what caused the fall of Rome"})[1]
        self.assertEqual({field: made.get(field) for field in FIELDS},
                         {"place": 2, "priority": "asked", "estimate_seconds": None, "estimate": "can't tell yet"})
        self.assertEqual(later["place"], 3)
        [first] = self.call("GET", "/v1/lectures")[1]["lectures"]
        self.assertEqual((first["id"], first["place"], first["estimate"]), (lecture, 1, "under a minute"))
        self.assertEqual(self.call("GET", "/v1/tasks?status=queued")[1]["tasks"][0]["place"], 2)
        self.assertEqual(self.call("GET", f"/v1/tasks/{made['id']}")[1]["place"], 2)
        self.assertEqual(self.call("GET", "/v1/later")[1]["items"][0]["place"], 3)

    def test_a_finished_task_has_no_place_and_no_inner_columns_are_shown(self):
        made = self.task("tides")
        store.update_task(made["id"], status="done", result="ok")
        shown = self.call("GET", f"/v1/tasks/{made['id']}")[1]
        self.assertEqual(FIELDS & set(shown), set())
        self.assertEqual({"front", "chat", "token"} & set(shown), set())

    def test_any_job_can_be_moved_to_the_front_and_cancelled(self):
        first, second = self.task("a"), self.task("b")
        later = self.call("POST", "/v1/later", {"message": "what caused the fall of Rome"})[1]
        lecture = self.lecture()
        for path in (f"/v1/tasks/{second['id']}", f"/v1/later/{later['id']}", f"/v1/lectures/{lecture}"):
            self.assertEqual(self.call("POST", f"{path}/front", {})[0], 200, path)
        self.assertEqual(self.call("GET", f"/v1/lectures/{lecture}")[1]["place"], 1)
        self.assertEqual(self.call("GET", f"/v1/tasks/{first['id']}")[1]["place"], 4)
        self.assertEqual(self.call("DELETE", f"/v1/lectures/{lecture}")[1]["status"], "failed")
        self.assertEqual(self.call("DELETE", f"/v1/later/{later['id']}")[0], 200)
        self.assertEqual(self.call("POST", f"/v1/tasks/{second['id']}/cancel", {"via": "android"})[0], 200)
        self.assertEqual(self.call("GET", f"/v1/tasks/{first['id']}")[1]["place"], 1)
        self.assertEqual(self.call("POST", f"/v1/tasks/{second['id']}/front", {})[0], 409)
        self.assertEqual(self.call("DELETE", f"/v1/lectures/{lecture}")[0], 409)
        self.assertEqual(self.call("DELETE", "/v1/lectures/999")[0], 404)

    def test_the_routes_keep_the_same_keys_and_the_notification_link_cannot_move(self):
        made = self.task("a")
        for path in (f"/v1/tasks/{made['id']}/front", "/v1/later/1/front", "/v1/lectures/1/front"):
            self.assertEqual(self.request("POST", path, {}, authorised=False)[0], 401, path)
        token = store.get_task(made["id"])["token"]
        self.assertEqual(self.request("POST", f"/hooks/tasks/{made['id']}/front?token={token}", authorised=False)[0], 404)

    def test_a_task_that_is_too_long_is_refused(self):
        status, body = self.call("POST", "/v1/tasks", {"instructions": LONG})
        self.assertEqual(status, 409)
        self.assertIn("too long", body["error"]["message"])

    def test_the_fields_and_routes_are_in_the_api_page(self):
        page = API_DOCS.read_text(encoding="utf-8")
        for words in (*(f"`{field}`" for field in FIELDS), "/v1/tasks/{id}/front", "/v1/later/{id}/front", "/v1/lectures/{id}/front",
                      "DELETE /v1/lectures/{id}"):
            self.assertIn(words, page)


if __name__ == "__main__":
    unittest.main()
