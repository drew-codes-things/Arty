import http.client
import json
import re
import sys
import threading
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_state  # noqa: E402

isolated_state.isolate()

import authorise_page  # noqa: E402
import brain  # noqa: E402
import devices  # noqa: E402

tearDownModule = isolated_state.clear
PAGE_FILES = {"/authorise": "text/html; charset=utf-8", "/authorise/authorise.js": "text/javascript; charset=utf-8",
              "/authorise/authorise.css": "text/css; charset=utf-8"}
LOADED_BY_THE_PAGE = re.compile(r"(?:src|href)=\"([^\"]+)\"")


class AuthorisePage(unittest.TestCase):
    def setUp(self):
        patcher = unittest.mock.patch.object(brain, "device_requests", devices.Requests())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body=None if body is None else json.dumps(body))
        response = connection.getresponse()
        return response, response.read().decode()

    def started(self):
        return json.loads(self.ask("POST", "/v1/device/start", {"name": "Arty CLI on test"})[1])

    def test_a_new_sign_in_names_the_page_and_the_page_is_there(self):
        started = self.started()
        self.assertEqual(started["verify_path"], f"/authorise?code={started['user_code']}")
        response, page = self.ask("GET", started["verify_path"])
        self.assertEqual(response.status, 200)
        self.assertIn("<h1", page)

    def test_the_answer_keeps_every_field_older_programs_read(self):
        started = self.started()
        self.assertEqual(set(started), {"device_code", "user_code", "verify_path", "interval", "expires_in"})
        self.assertTrue(started["verify_path"].startswith("/"))

    def test_the_old_address_opens_the_page_that_links_here(self):
        response, page = self.ask("GET", f"/ios/?authorise={self.started()['user_code']}")
        self.assertEqual(response.status, 200)
        self.assertIn("/ios/moved.js", page)
        self.assertIn("/authorise?code=", self.ask("GET", "/ios/moved.js")[1])

    def test_every_file_of_the_page_is_locked_down_and_never_kept(self):
        for path, content_type in PAGE_FILES.items():
            with self.subTest(path=path):
                response, _ = self.ask("GET", path)
                self.assertEqual((response.status, response.getheader("Content-Type")), (200, content_type))
                policy = response.getheader("Content-Security-Policy").split("; ")
                for rule in ("default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'", "base-uri 'none'",
                             "form-action 'none'", "frame-ancestors 'none'", "require-trusted-types-for 'script'"):
                    self.assertIn(rule, policy)
                self.assertNotIn("unsafe", " ".join(policy))
                for name, value in (("Cache-Control", "no-store"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
                                    ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Opener-Policy", "same-origin"),
                                    ("Cross-Origin-Resource-Policy", "same-origin")):
                    self.assertEqual(response.getheader(name), value)
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))

    def test_the_page_loads_only_its_own_two_files(self):
        page = self.ask("GET", "/authorise")[1]
        self.assertEqual(set(LOADED_BY_THE_PAGE.findall(page)), set(PAGE_FILES) - {"/authorise"})
        for path in PAGE_FILES:
            self.assertNotRegex(self.ask("GET", path)[1], r"https?://|url\(|@import|innerHTML|<style|\sstyle=")

    def test_opening_the_link_answers_nothing(self):
        started = self.started()
        for path in (started["verify_path"], f"{started['verify_path']}&approve=true"):
            self.ask("GET", path)
        self.assertIsNotNone(brain.device_requests.pending(started["user_code"]))
        response, _ = self.ask("POST", "/authorise", {"user_code": started["user_code"], "approve": True})
        self.assertEqual(response.status, 401)
        self.assertIsNotNone(brain.device_requests.pending(started["user_code"]))

    def test_nothing_else_in_its_folder_is_served(self):
        for path in ("/authorise/package.json", "/authorise/tests/authorise.test.js", "/authorise/missing.js"):
            with self.subTest(path=path):
                self.assertEqual(self.ask("GET", path)[0].status, 404)


if __name__ == "__main__":
    unittest.main()
