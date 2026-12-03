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
_scratch = tempfile.mkdtemp(prefix="arty-hearing-words-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("SERVER_ALERTS_STATE", "server-alerts.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import api_keys  # noqa: E402
import brain  # noqa: E402
import room  # noqa: E402
import personal  # noqa: E402
import store  # noqa: E402

KEY = os.environ["BRAIN_API_KEY"]
GRAPH = {"entities": [{"name": "Robin", "entityType": "person", "observations": ["Robin's private detail"]},
                      {"name": "Wifi password", "entityType": "topic", "observations": ["hunter2"]},
                      {"name": "22 High Street", "entityType": "place", "observations": []}]}


class HearingWordsRoute(unittest.TestCase):
    def setUp(self):
        store.init()
        personal.init()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, key=KEY):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", "/v1/hearing-words", headers={"Authorization": f"Bearer {key}"})
        response = connection.getresponse()
        return response.status, response.read().decode()

    def test_it_returns_only_names_from_memory_devices_and_apps(self):
        with unittest.mock.patch.object(brain, "memory_graph", return_value=GRAPH), \
                unittest.mock.patch.object(brain.store, "list_devices", return_value=[{"name": "Kitchen tablet"}]):
            status, body = self.get()
        words = json.loads(body)["words"]
        self.assertEqual(status, 200)
        self.assertEqual(words[0], "Robin")
        self.assertIn("Kitchen tablet", words)
        self.assertIn("spotify", words)
        self.assertNotIn("Wifi password", words)
        self.assertNotIn("22 High Street", words)
        self.assertNotIn("private", body)
        self.assertNotIn("hunter2", body)

    def test_it_works_when_memory_is_down(self):
        with unittest.mock.patch.object(brain, "memory_graph", return_value=None), \
                unittest.mock.patch.object(brain.store, "list_devices", return_value=[]):
            status, body = self.get()
        self.assertEqual(status, 200)
        self.assertIn("words", json.loads(body))

    def test_a_room_key_is_refused(self):
        room_secret = "room-test-key"
        with unittest.mock.patch.object(api_keys, "ROOM_KEY", room_secret), \
                unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})), \
                unittest.mock.patch.object(brain, "room_gate", room.Gate()):
            status, body = self.get(room_secret)
        self.assertEqual(status, 403)
        self.assertNotIn("words", body)

    def test_a_wrong_key_is_refused(self):
        status, _ = self.get("not-the-key")
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
