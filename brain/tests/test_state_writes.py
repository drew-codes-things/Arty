import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import calendar_feed  # noqa: E402
import expiry  # noqa: E402

KEPT_STATE = ["older-event@2026-12-01T09:00:00+00:00"]
DAY = 86400


def soon_event() -> dict:
    start = (datetime.now().astimezone() + timedelta(minutes=5)).isoformat()
    return {"uid": "standup", "start": start, "all_day": False, "title": "Stand-up", "location": ""}


def dies_halfway(path: Path, text: str, *arguments, **keywords):
    with open(path, "w") as handle:
        handle.write(text[:len(text) // 2])
    raise OSError(28, "No space left on device")


class StateWrites(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_a_reminder_write_that_dies_halfway_keeps_the_old_state(self):
        state = self.folder / "calendar-reminded.json"
        state.write_text(json.dumps(KEPT_STATE))
        with unittest.mock.patch.object(calendar_feed, "REMINDED_FILE", state), \
                unittest.mock.patch.object(calendar_feed, "own_events", return_value=[soon_event()]), \
                unittest.mock.patch.object(calendar_feed, "_google_urls", return_value=""), \
                unittest.mock.patch.object(Path, "write_text", dies_halfway), \
                self.assertRaises(OSError):
            calendar_feed.due_reminders()
        self.assertEqual(KEPT_STATE, json.loads(state.read_text()))

    def test_a_reminder_write_that_finishes_replaces_the_state(self):
        state = self.folder / "calendar-reminded.json"
        state.write_text(json.dumps(KEPT_STATE))
        with unittest.mock.patch.object(calendar_feed, "REMINDED_FILE", state), \
                unittest.mock.patch.object(calendar_feed, "own_events", return_value=[soon_event()]), \
                unittest.mock.patch.object(calendar_feed, "_google_urls", return_value=""):
            self.assertEqual(1, len(calendar_feed.due_reminders()))
        self.assertEqual(KEPT_STATE[0], json.loads(state.read_text())[0])
        self.assertTrue(json.loads(state.read_text())[1].startswith("standup@"))
        self.assertEqual(["calendar-reminded.json"], sorted(path.name for path in self.folder.iterdir()))

    def test_an_expiry_write_that_dies_halfway_keeps_the_old_state(self):
        state = self.folder / "expiry-warned.json"
        kept = {"The domain example.com@1797676092": [30]}
        state.write_text(json.dumps(kept))
        with unittest.mock.patch.object(expiry, "STATE_FILE", state), \
                unittest.mock.patch.dict(expiry._last_check, {"time": 0.0}), \
                unittest.mock.patch.object(expiry, "domain_expiry", return_value=expiry.time.time() + 3 * DAY), \
                unittest.mock.patch.object(Path, "write_text", dies_halfway), \
                self.assertRaises(OSError):
            expiry.due_warnings({"domains": ["example.com"]})
        self.assertEqual(kept, json.loads(state.read_text()))

    def test_an_expiry_write_that_finishes_replaces_the_state(self):
        state = self.folder / "expiry-warned.json"
        with unittest.mock.patch.object(expiry, "STATE_FILE", state), \
                unittest.mock.patch.dict(expiry._last_check, {"time": 0.0}), \
                unittest.mock.patch.object(expiry, "domain_expiry", return_value=expiry.time.time() + 3 * DAY):
            self.assertEqual(1, len(expiry.due_warnings({"domains": ["example.com"]})))
        self.assertTrue(all(key.startswith("The domain example.com@") for key in json.loads(state.read_text())))
        self.assertEqual(["expiry-warned.json"], sorted(path.name for path in self.folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
