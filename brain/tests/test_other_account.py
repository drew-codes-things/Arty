import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-other-account-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("FOLLOW_UPS_STATE", "follow-ups.json"), ("STYLE_FILE", "style.json"), ("EXPIRY_STATE", "expiry.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

from test_memory_edits import FakeMemory  # noqa: E402
from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import brain  # noqa: E402
import room  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
SAVED = [{"name": "Robin", "entityType": "person", "observations": ["Lives in Leeds"]}]
ROOM_SECRET = "room-test-key-other-account"
ROOM_HOST = "127.0.0.1"
MARKED = {"X-Arty-Other-Account": "1"}


def user(text):
    return {"role": "user", "content": text}


class AnotherAccount(Server):
    def setUp(self):
        super().setUp()
        self.memory = FakeMemory(SAVED)
        for patch in (unittest.mock.patch.object(brain, "memory_hub", self.memory),
                      unittest.mock.patch.object(api_keys, "ROOM_KEY", ROOM_SECRET),
                      unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({ROOM_HOST})),
                      unittest.mock.patch.object(brain, "room_gate", room.Gate())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_every_request_marked_as_another_account_is_refused_before_any_turn(self):
        with unittest.mock.patch.object(brain, "run_turn", return_value=("Hello.", [], {}, None)) as turn, \
                unittest.mock.patch.object(brain.chat_jobs, "start") as job:
            for method, path, body in (("POST", "/v1/chat/completions", {"messages": [user("hi")]}),
                                       ("POST", "/v1/chat/jobs", {"messages": [user("hi")]}),
                                       ("GET", "/v1/memory", None), ("GET", "/v1/tasks", None),
                                       ("GET", "/health", None), ("DELETE", "/v1/tasks/1", None),
                                       ("POST", "/v1/memory/forget-recent", {"minutes": 5})):
                with self.subTest(method=method, path=path):
                    self.assertEqual(self.request(method, path, body=body, headers=MARKED)[0], 403)
            self.assertEqual(self.request("POST", "/v1/chat/completions", body={"messages": [user("hi")]},
                                          headers={**MARKED, "Authorization": f"Bearer {ROOM_SECRET}"}, authorised=False)[0], 403)
        turn.assert_not_called()
        job.assert_not_called()
        self.assertEqual(self.memory.calls, [])

    def test_the_refusal_says_why_in_the_usual_error_shape(self):
        status, body = self.request("GET", "/v1/memory", headers=MARKED)
        self.assertEqual(status, 403)
        self.assertIn(brain.OTHER_ACCOUNT_REFUSED.encode(), body)

    def test_an_unmarked_owner_chat_still_runs(self):
        with unittest.mock.patch.object(brain, "run_turn", return_value=("Hello.", [], {}, None)) as turn:
            status, _ = self.request("POST", "/v1/chat/completions", body={"messages": [user("hi")]})
        self.assertEqual(status, 200)
        turn.assert_called_once()


class TheHeaderIsDocumented(unittest.TestCase):
    def test_the_api_docs_name_the_header(self):
        self.assertIn("X-Arty-Other-Account", (DOCS / "API.md").read_text())


if __name__ == "__main__":
    unittest.main()
