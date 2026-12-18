import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-watchers-route-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("SERVER_ALERTS_STATE", "server-alerts.json"), ("WATCHERS_STATE", "watchers.json"),
                  ("QUIET_HOURS_STATE", "quiet-hours.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import brain  # noqa: E402
import owner_watchers  # noqa: E402
import personal  # noqa: E402
import quiet_hours  # noqa: E402
import store  # noqa: E402

KEY = os.environ["BRAIN_API_KEY"]
NEW_WATCHER = {"name": "Model server", "kind": "model_server", "target": "http://models.example:8090/"}
OVERNIGHT = {"enabled": True, "timezone": "Europe/London",
             "windows": [{"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "start": "22:00", "end": "07:00"}]}


class Routes(unittest.TestCase):
    def setUp(self):
        store.init()
        personal.init()
        folder = tempfile.mkdtemp(prefix="arty-watchers-state-")
        for module, name in ((owner_watchers, "watchers.json"), (quiet_hours, "quiet.json")):
            patcher = unittest.mock.patch.object(module, "STATE_FILE", Path(folder) / name)
            patcher.start()
            self.addCleanup(patcher.stop)
        loader = unittest.mock.patch.object(brain.connections, "load_config", return_value={})
        loader.start()
        self.addCleanup(loader.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, key=KEY):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        data = json.dumps(body) if body is not None else None
        if data:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        text = response.read().decode()
        return response.status, json.loads(text) if text else {}

    def test_every_route_needs_a_key(self):
        for method, path in (("GET", "/v1/watchers"), ("POST", "/v1/watchers"), ("PUT", "/v1/watchers/1"),
                             ("DELETE", "/v1/watchers/1"), ("GET", "/v1/quiet-hours"), ("PUT", "/v1/quiet-hours")):
            self.assertEqual(self.call(method, path, {} if method in ("POST", "PUT") else None, key="")[0], 401, (method, path))
            self.assertEqual(self.call(method, path, {} if method in ("POST", "PUT") else None, key="wrong")[0], 401, (method, path))

    def test_a_watcher_is_made_listed_changed_and_deleted(self):
        status, made = self.call("POST", "/v1/watchers", NEW_WATCHER)
        self.assertEqual(status, 201)
        self.assertEqual((made["id"], made["state"]), (1, "unknown"))
        status, listed = self.call("GET", "/v1/watchers")
        self.assertEqual((status, [item["name"] for item in listed["watchers"]]), (200, ["Model server"]))
        self.assertIn("kinds", listed)
        self.assertIn("limits", listed)
        status, changed = self.call("PUT", "/v1/watchers/1", {"enabled": False})
        self.assertEqual((status, changed["enabled"]), (200, False))
        self.assertEqual(self.call("DELETE", "/v1/watchers/1")[0], 200)
        self.assertEqual(self.call("DELETE", "/v1/watchers/1")[0], 404)
        self.assertEqual(self.call("PUT", "/v1/watchers/1", {"enabled": True})[0], 404)

    def test_a_bad_watcher_is_refused_with_the_reason(self):
        status, answer = self.call("POST", "/v1/watchers", {**NEW_WATCHER, "interval_minutes": 1})
        self.assertEqual(status, 400)
        self.assertIn("at least 5", answer["error"]["message"])
        status, answer = self.call("POST", "/v1/watchers", {**NEW_WATCHER, "target": "http://u:p@models.example/"})
        self.assertEqual(status, 400)
        self.assertEqual(self.call("GET", "/v1/watchers")[1]["watchers"], [])

    def test_the_watcher_cap_answers_400(self):
        for number in range(owner_watchers.DEFAULT_MAX_WATCHERS):
            self.assertEqual(self.call("POST", "/v1/watchers", {**NEW_WATCHER, "name": f"w{number}", "interval_minutes": 60})[0], 201)
        self.assertEqual(self.call("POST", "/v1/watchers", {**NEW_WATCHER, "interval_minutes": 60})[0], 400)

    def test_quiet_hours_are_saved_and_read_back_with_the_urgent_list(self):
        status, answer = self.call("PUT", "/v1/quiet-hours", OVERNIGHT)
        self.assertEqual(status, 200)
        self.assertEqual(answer["timezone"], "Europe/London")
        status, shown = self.call("GET", "/v1/quiet-hours")
        self.assertEqual(status, 200)
        self.assertEqual(shown["windows"], OVERNIGHT["windows"])
        self.assertEqual([item["id"] for item in shown["urgent"]], ["needs_you", "service_down", "backup_failed", "disk_full", "urgent_watcher"])
        self.assertEqual(shown["held"], 0)

    def test_bad_quiet_hours_are_refused_and_nothing_changes(self):
        self.call("PUT", "/v1/quiet-hours", OVERNIGHT)
        status, answer = self.call("PUT", "/v1/quiet-hours", {**OVERNIGHT, "timezone": "Nowhere/Land"})
        self.assertEqual(status, 400)
        self.assertIn("time zone", answer["error"]["message"])
        self.assertEqual(self.call("GET", "/v1/quiet-hours")[1]["timezone"], "Europe/London")

    def test_quiet_hours_are_off_until_set(self):
        status, shown = self.call("GET", "/v1/quiet-hours")
        self.assertEqual((status, shown["enabled"], shown["quiet_now"]), (200, False, False))


if __name__ == "__main__":
    unittest.main()
