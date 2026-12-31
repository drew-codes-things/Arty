import http.client
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-web-app-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import brain  # noqa: E402
import web_app  # noqa: E402


def make_app_folder() -> Path:
    root = Path(tempfile.mkdtemp(prefix="arty-page-"))
    (root / "index.html").write_text("<!doctype html><title>Arty</title>")
    (root / "app.js").write_text("export const ready = true;")
    (root / "fonts").mkdir()
    (root / "fonts" / "plex.ttf").write_bytes(b"\x00\x01")
    (root / "tests").mkdir()
    (root / "tests" / "api.test.js").write_text("secret test")
    (root / ".env").write_text("KEY=1")
    (root / "notes.txt").write_text("not served")
    (root.parent / "outside.html").write_text("outside")
    return root


class FindingFiles(unittest.TestCase):
    def setUp(self):
        self.root = make_app_folder()

    def test_the_bare_prefix_is_the_index_page(self):
        self.assertEqual(web_app.find(["page"], self.root), (self.root / "index.html").resolve())

    def test_files_and_subfolders_are_found(self):
        self.assertEqual(web_app.find(["page", "app.js"], self.root), (self.root / "app.js").resolve())
        self.assertEqual(web_app.find(["page", "fonts", "plex.ttf"], self.root), (self.root / "fonts" / "plex.ttf").resolve())

    def test_nothing_outside_the_folder_or_hidden_is_served(self):
        for segments in (["page", "..", "outside.html"], ["page", ".env"], ["page", "tests", "api.test.js"],
                         ["page", "notes.txt"], ["page", "missing.js"], ["page", "fonts"]):
            with self.subTest(segments=segments):
                self.assertIsNone(web_app.find(segments, self.root))

    def test_every_served_type_has_a_content_type(self):
        self.assertEqual(web_app.content_type(self.root / "app.js"), "text/javascript; charset=utf-8")
        self.assertEqual(web_app.content_type(self.root / "index.html"), "text/html; charset=utf-8")


class ServingOverHttp(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, headers=None, method="GET"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, headers=headers or {})
        response = connection.getresponse()
        return response, response.read()

    def test_the_setup_address_is_a_readable_page_once_setup_is_done(self):
        for path in ("/setup", "/setup/engine"):
            response, body = self.get(path)
            self.assertEqual((response.status, response.getheader("Content-Type")), (401, "text/html; charset=utf-8"))
            self.assertIn(b"<a href='/start'>Open Arty's start page</a>", body)

    def test_the_setup_address_is_a_page_for_reading_only(self):
        for method in ("POST", "PUT", "DELETE"):
            with self.subTest(method=method):
                response, body = self.get("/setup", method=method)
                self.assertEqual((response.status, response.getheader("Content-Type")), (401, "application/json"))
                self.assertNotIn(b"start page", body)

    def test_escaping_the_folder_is_refused(self):
        response, body = self.get("/ios/../outside.html")
        self.assertEqual(response.status, 400)
        self.assertNotIn(b"outside", body)

    def test_the_api_still_needs_the_key(self):
        response, _ = self.get("/v1/models")
        self.assertEqual(response.status, 401)


if __name__ == "__main__":
    unittest.main()
