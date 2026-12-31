import http.client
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
_scratch = tempfile.mkdtemp(prefix="arty-request-target-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import artybox_app  # noqa: E402
import brain  # noqa: E402
import request_target  # noqa: E402

AUTH = {"Authorization": f"Bearer {brain.BRAIN_KEY}"}
CHARACTER_BYTES = b"glTF" + bytes(range(64))
SPLIT_TARGETS = (
    "/v1/artybox/character#/../../../artybox/x",
    "/artybox/x#/../../v1/artybox/character",
    "/v1/artybox/./character",
    "/v1/artybox/x/../character",
    "/v1/remote/%2e%2e/%2e%2e/artybox/x",
    "/v1/remote/%2E%2E/artybox/x",
    "/v1/remote/.%2e/artybox/x",
    "/v1/remote/%2e/x",
    "/v1//artybox/character",
    "/v1/artybox/character\\..\\..\\artybox",
    "/artybox/../v1/artybox/character",
    "v1/artybox/character",
    "http://arty.example/v1/artybox/character",
    "*",
)
PLAIN_TARGETS = (
    "/", "/health", "/artybox/", "/artybox/assets/index-abc.js", "/ios/", "/start", "/authorise?code=ABCD-EFGH", "/v1/models", "/v1/models?remote=1",
    "/v1/artybox/character", "/v1/memory/facts?limit=1&q=a/../b", "/v1/files/name%20with%20space.txt", "/v1/models/",
    "/v1/files/..name", "/v1/files/a..b", "/v1/files/%252e%252e",
)


class ReadingTheTarget(unittest.TestCase):
    def test_targets_that_a_proxy_could_read_differently_are_refused(self):
        for target in SPLIT_TARGETS:
            with self.subTest(target=target):
                self.assertFalse(request_target.is_plain(target))

    def test_ordinary_targets_are_plain(self):
        for target in PLAIN_TARGETS:
            with self.subTest(target=target):
                self.assertTrue(request_target.is_plain(target))


class RefusingOverHttp(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-request-target-vrm-"))
        character = folder / "owner.vrm"
        character.write_bytes(CHARACTER_BYTES)
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_ENV: str(character)})
        patch.start()
        self.addCleanup(patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def send(self, method, target, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest(method, target, skip_host=False, skip_accept_encoding=True)
        for name, value in (headers or {}).items():
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()
        return response, response.read()

    def test_a_fragment_in_the_request_line_never_reaches_the_character(self):
        response, body = self.send("GET", "/v1/artybox/character#/../../../artybox/x", AUTH)
        self.assertEqual(response.status, 400)
        self.assertNotIn(b"glTF", body)

    def test_every_split_target_is_refused_before_any_route(self):
        for target in SPLIT_TARGETS:
            if not target.startswith("/"):
                continue
            for method in ("GET", "POST", "DELETE"):
                with self.subTest(target=target, method=method):
                    response, body = self.send(method, target, {**AUTH, "Content-Length": "0"})
                    self.assertEqual(response.status, 400)
                    self.assertNotIn(b"glTF", body)

    def test_plain_targets_still_route(self):
        response, body = self.send("GET", "/v1/artybox/character", AUTH)
        self.assertEqual((response.status, body), (200, CHARACTER_BYTES))
        response, _ = self.send("GET", "/health")
        self.assertEqual(response.status, 200)
        response, _ = self.send("GET", "/v1/artybox/character")
        self.assertEqual(response.status, 401)


if __name__ == "__main__":
    unittest.main()
