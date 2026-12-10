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
_scratch = tempfile.mkdtemp(prefix="arty-artybox-app-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import artybox_app  # noqa: E402
import brain  # noqa: E402

API_KEY = brain.BRAIN_KEY
AVATAR_BYTES = b"glTF" + bytes(range(256)) * 8
AUTH = {"Authorization": f"Bearer {API_KEY}"}


def make_site_folder() -> Path:
    root = Path(tempfile.mkdtemp(prefix="arty-artybox-site-"))
    (root / "index.html").write_text("<!doctype html><title>ArtyBox</title>")
    (root / "assets").mkdir()
    (root / "assets" / "index-abc.js").write_text("export const ready = true;")
    (root / "assets" / "index-abc.css").write_text("body{margin:0}")
    (root / "portrait.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (root / "secret.vrm").write_bytes(b"not served as a site file")
    (root.parent / "outside.html").write_text("outside")
    return root


def make_avatar_folder() -> tuple[Path, Path, Path]:
    folder = Path(tempfile.mkdtemp(prefix="arty-artybox-avatar-"))
    avatar = folder / "owner.vrm"
    avatar.write_bytes(AVATAR_BYTES)
    other = folder / "other.vrm"
    other.write_bytes(b"another character")
    (folder / "notes.txt").write_text("not a character")
    return folder, avatar, other


class FindingSiteFiles(unittest.TestCase):
    def setUp(self):
        self.root = make_site_folder()

    def test_the_bare_prefix_is_the_index_page(self):
        self.assertEqual(artybox_app.find(["artybox"], self.root), (self.root / "index.html").resolve())

    def test_built_assets_are_found(self):
        self.assertEqual(artybox_app.find(["artybox", "assets", "index-abc.js"], self.root), (self.root / "assets" / "index-abc.js").resolve())
        self.assertEqual(artybox_app.find(["artybox", "portrait.svg"], self.root), (self.root / "portrait.svg").resolve())

    def test_nothing_outside_the_folder_and_no_character_file_is_served(self):
        for segments in (["artybox", "..", "outside.html"], ["artybox", "secret.vrm"], ["artybox", "missing.js"], ["artybox", "assets"]):
            with self.subTest(segments=segments):
                self.assertIsNone(artybox_app.find(segments, self.root))


class ChoosingTheCharacter(unittest.TestCase):
    def setUp(self):
        self.folder, self.avatar, self.other = make_avatar_folder()

    def configured(self, value):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_ENV: value})
        patch.start()
        self.addCleanup(patch.stop)

    def test_nothing_is_set_up_by_default(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(artybox_app.AVATAR_ENV, None)
            self.assertIsNone(artybox_app.avatar_file())

    def test_blank_means_not_set_up(self):
        self.configured("   ")
        self.assertIsNone(artybox_app.avatar_file())

    def test_the_configured_file_is_found(self):
        self.configured(str(self.avatar))
        self.assertEqual(artybox_app.avatar_file(), self.avatar.resolve())

    def test_a_missing_file_a_folder_and_a_non_vrm_file_are_refused(self):
        for value in (str(self.folder / "gone.vrm"), str(self.folder), str(self.folder / "notes.txt")):
            with self.subTest(value=value):
                self.configured(value)
                self.assertIsNone(artybox_app.avatar_file())

    def test_a_file_over_the_size_limit_is_refused(self):
        self.configured(str(self.avatar))
        with unittest.mock.patch.object(artybox_app, "MAX_AVATAR_BYTES", len(AVATAR_BYTES) - 1):
            self.assertIsNone(artybox_app.avatar_file())

    def test_only_the_avatar_route_is_the_avatar(self):
        self.assertTrue(artybox_app.is_avatar_route(["artybox", "avatar.vrm"]))
        for segments in (["artybox"], ["artybox", "avatar.vrm", "x"], ["artybox", "..", "avatar.vrm"], ["ios", "avatar.vrm"]):
            with self.subTest(segments=segments):
                self.assertFalse(artybox_app.is_avatar_route(segments))


class ServingOverHttp(unittest.TestCase):
    def setUp(self):
        self.root = make_site_folder()
        self.folder, self.avatar, self.other = make_avatar_folder()
        patch = unittest.mock.patch.object(artybox_app, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def configure_avatar(self, value):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_ENV: value})
        patch.start()
        self.addCleanup(patch.stop)

    def get(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response, response.read()

    def test_the_page_is_served_without_a_key_and_locked_down(self):
        response, body = self.get("/artybox/")
        self.assertEqual(response.status, 200)
        self.assertEqual(body, b"<!doctype html><title>ArtyBox</title>")
        self.assertEqual(response.getheader("Content-Type"), "text/html; charset=utf-8")
        policy = response.getheader("Content-Security-Policy")
        self.assertIn("connect-src 'self' blob:", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")

    def test_assets_are_served_with_their_types(self):
        response, body = self.get("/artybox/assets/index-abc.js")
        self.assertEqual((response.status, body), (200, b"export const ready = true;"))
        self.assertEqual(response.getheader("Content-Type"), "text/javascript; charset=utf-8")
        response, _ = self.get("/artybox/assets/index-abc.css")
        self.assertEqual(response.getheader("Content-Type"), "text/css; charset=utf-8")

    def test_the_prefix_without_a_slash_redirects(self):
        response, _ = self.get("/artybox")
        self.assertEqual((response.status, response.getheader("Location")), (301, "/artybox/"))

    def test_escaping_the_site_folder_is_not_found(self):
        for path in ("/artybox/../outside.html", "/artybox/%2e%2e/outside.html", "/artybox/assets/../../outside.html"):
            with self.subTest(path=path):
                response, body = self.get(path)
                self.assertEqual(response.status, 404)
                self.assertNotIn(b"outside", body)

    def test_the_ios_app_is_still_served_from_its_own_folder(self):
        response, _ = self.get("/ios/")
        self.assertEqual(response.status, 200)
        self.assertIn("connect-src 'self';", response.getheader("Content-Security-Policy"))

    def test_the_character_needs_the_key(self):
        self.configure_avatar(str(self.avatar))
        response, body = self.get("/artybox/avatar.vrm")
        self.assertEqual(response.status, 401)
        self.assertNotIn(b"glTF", body)
        response, _ = self.get("/artybox/avatar.vrm", {"Authorization": "Bearer wrong"})
        self.assertEqual(response.status, 401)

    def test_the_configured_character_is_served_with_the_key(self):
        self.configure_avatar(str(self.avatar))
        response, body = self.get("/artybox/avatar.vrm", AUTH)
        self.assertEqual(response.status, 200)
        self.assertEqual(body, AVATAR_BYTES)
        self.assertEqual(response.getheader("Content-Type"), "model/gltf-binary")
        self.assertEqual(response.getheader("Content-Length"), str(len(AVATAR_BYTES)))
        self.assertEqual(response.getheader("Cache-Control"), "private, no-store")

    def test_no_character_configured_is_a_clear_not_found(self):
        os.environ.pop(artybox_app.AVATAR_ENV, None)
        response, body = self.get("/artybox/avatar.vrm", AUTH)
        self.assertEqual(response.status, 404)
        self.assertIn(b"no character is set up", body)

    def test_only_the_configured_file_can_ever_be_served(self):
        self.configure_avatar(str(self.avatar))
        attempts = (
            "/artybox/avatar.vrm?file=" + str(self.other), "/artybox/avatar.vrm?path=../other.vrm",
            "/artybox/avatar.vrm/../other.vrm", "/artybox/avatar.vrm/../../etc/passwd", "/artybox/%2e%2e/other.vrm",
            "/artybox/avatar.vrm/other.vrm", "/artybox/other.vrm", "/artybox/secret.vrm", "/artybox//etc/passwd",
        )
        for path in attempts:
            with self.subTest(path=path):
                response, body = self.get(path, AUTH)
                self.assertNotIn(b"another character", body)
                self.assertNotIn(b"root:", body)
                if response.status == 200:
                    self.assertEqual(body, AVATAR_BYTES)
                else:
                    self.assertEqual(response.status, 404)

    def test_a_symlink_to_a_non_vrm_file_is_not_served(self):
        link = self.folder / "link.vrm"
        link.symlink_to(self.folder / "notes.txt")
        self.configure_avatar(str(link))
        response, _ = self.get("/artybox/avatar.vrm", AUTH)
        self.assertEqual(response.status, 404)

    def test_the_api_still_needs_the_key(self):
        response, _ = self.get("/v1/models")
        self.assertEqual(response.status, 401)


if __name__ == "__main__":
    unittest.main()
