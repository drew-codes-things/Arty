import http.client
import json
import re
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_state  # noqa: E402

isolated_state.isolate()

import brain  # noqa: E402
import moved_page  # noqa: E402
import start_page  # noqa: E402

tearDownModule = isolated_state.clear
START_FILES = {"/start": "text/html; charset=utf-8", "/start/start.js": "text/javascript; charset=utf-8",
               "/start/start.css": "text/css; charset=utf-8", "/start/qrcode-generator.js": "text/javascript; charset=utf-8"}
OLD_ADDRESSES = ("/ios", "/ios/", "/ios/index.html", "/ios/js/app.js", "/ios/manifest.webmanifest", "/ios/icons/icon-180.png",
                 "/ios/?authorise=ABCD-EFGH", "/ios/tests/fake_brain.py", "/ios/anything/else")
MOVED_FILES = {"/ios/sw.js": "text/javascript; charset=utf-8", "/ios/moved.js": "text/javascript; charset=utf-8",
               "/ios/oldchats.js": "text/javascript; charset=utf-8", "/ios/page.css": "text/css; charset=utf-8"}
LOADED = re.compile(r"<(?:link|script|img|iframe)\b[^>]*\b(?:href|src)=\"([^\"]+)\"")
SECONDS_FOR_A_JOB = 30


class Pages(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None, key=""):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=SECONDS_FOR_A_JOB)
        self.addCleanup(connection.close)
        connection.request(method, path, body=None if body is None else json.dumps(body), headers={"Authorization": f"Bearer {key}"} if key else {})
        response = connection.getresponse()
        return response, response.read().decode()

    def check_locked_down(self, path, content_type):
        response, page = self.ask("GET", path)
        self.assertEqual((response.status, response.getheader("Content-Type")), (200, content_type))
        policy = response.getheader("Content-Security-Policy").split("; ")
        for rule in ("default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'", "base-uri 'none'", "form-action 'none'",
                     "frame-ancestors 'none'", "require-trusted-types-for 'script'"):
            self.assertIn(rule, policy)
        for name, value in (("Cache-Control", "no-store"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
                            ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Opener-Policy", "same-origin")):
            self.assertEqual(response.getheader(name), value)
        return page


class TheStartPage(Pages):
    def test_it_opens_without_a_key_with_the_headers_of_the_other_pages(self):
        for path, content_type in START_FILES.items():
            with self.subTest(path=path):
                self.check_locked_down(path, content_type)
        self.assertIn("Arty is running", self.ask("GET", "/start")[1])

    def test_it_loads_only_files_of_this_brain_and_they_are_there(self):
        loaded = LOADED.findall(self.ask("GET", "/start")[1])
        self.assertEqual({path for path in loaded if path.startswith("/start/")}, set(START_FILES) - {"/start"})
        for path in loaded:
            with self.subTest(path=path):
                self.assertTrue(path.startswith("/"))
                self.assertEqual(self.ask("GET", path)[0].status, 200)
        self.assertNotRegex(self.ask("GET", "/start/start.css")[1], r"url\(|@import")

    def test_it_names_each_way_to_connect(self):
        page = self.ask("GET", "/start")[1]
        for name in ("Android app", "iPhone app", "starfire", "Arty Desktop"):
            self.assertIn(f"<h3>{name}</h3>", page)

    def test_it_is_the_same_file_for_everybody_and_names_nobody(self):
        page = self.ask("GET", "/start")[1]
        self.assertEqual(page, (start_page.ROOT / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(page, self.ask("GET", "/start", key=brain.BRAIN_KEY)[1])

    def test_nothing_else_in_its_folder_is_served(self):
        for path in ("/start/package.json", "/start/tests/start.test.js", "/start/LICENSE-qrcode-generator.txt", "/start/missing.js"):
            with self.subTest(path=path):
                self.assertEqual(self.ask("GET", path)[0].status, 404)

    def test_nothing_it_asks_the_brain_for_works_without_the_key(self):
        question = {"client": "web", "messages": [{"role": "user", "content": "hello"}]}
        with unittest.mock.patch.object(brain.chat_jobs, "start") as started:
            for key in ("", "wrong"):
                for method, path, body in (("POST", "/v1/chat/jobs", question), ("GET", "/v1/chat/jobs/1", None), ("GET", "/v1/models", None),
                                           ("GET", "/v1/models?all=1", None), ("POST", "/v1/phone-link/offers", {}),
                                           ("GET", "/v1/phone-link/offers/1", None), ("POST", "/start", question)):
                    with self.subTest(path=path, key=key):
                        self.assertEqual(self.ask(method, path, body, key)[0].status, 401)
        started.assert_not_called()

    def test_with_the_engine_away_the_brain_says_what_the_page_looks_for(self):
        was_seen_running = threading.Event()
        self.addCleanup(was_seen_running.set)

        def gives_up(*given, **named):
            was_seen_running.wait(SECONDS_FOR_A_JOB)
            raise urllib.error.URLError("refused")
        is_away = unittest.mock.patch.object(brain, "run_turn", side_effect=gives_up)
        no_list = unittest.mock.patch.object(brain.models, "downloaded_chat_models", side_effect=urllib.error.URLError("refused"))
        settings = json.loads((Path(brain.__file__).parent / "brain.json").read_text(encoding="utf-8"))
        own_settings = unittest.mock.patch.object(brain.connections, "load_config", return_value=settings)
        with is_away, no_list, own_settings, self.assertLogs("brain", "WARNING"):
            response, started = self.ask("POST", "/v1/chat/jobs", {"client": "web", "messages": [{"role": "user", "content": "hello"}]}, brain.BRAIN_KEY)
            self.assertEqual(response.status, 202)
            until = time.monotonic() + SECONDS_FOR_A_JOB
            while (job := json.loads(self.ask("GET", f"/v1/chat/jobs/{json.loads(started)['id']}", key=brain.BRAIN_KEY)[1]))["status"] == "running":
                was_seen_running.set()
                self.assertLess(time.monotonic(), until)
                time.sleep(0.05)
            self.assertTrue(was_seen_running.is_set())
            self.assertEqual(job["status"], "failed")
            self.assertEqual(self.ask("GET", "/v1/models?all=1", key=brain.BRAIN_KEY)[0].status, 503)


class TheOldAddress(Pages):
    def test_every_address_ends_at_the_page_that_says_what_changed(self):
        told = (moved_page.ROOT / "moved.html").read_text(encoding="utf-8")
        for path in OLD_ADDRESSES:
            with self.subTest(path=path):
                self.assertEqual(self.check_locked_down(path, "text/html; charset=utf-8"), told)
        [words] = re.findall(r"<p id=\"changed\">(.+?)</p>", told)
        self.assertEqual(len(re.findall(r"\.(?: |$)", words)), 2)
        self.assertIn('href="/start"', words)

    def test_it_says_first_that_the_chats_can_not_be_opened_here_and_where_arty_keeps_its_own_copy(self):
        told = self.ask("GET", "/ios/")[1]
        [first] = re.findall(r"</h1>\s*<p[^>]*>(.+?)</p>", told)
        self.assertIn("The chats kept in this browser can no longer be opened here.", first)
        self.assertIn("search our chats for", told)
        self.assertRegex(told, r"<noscript>.*JavaScript.*</noscript>")

    def test_its_own_files_and_the_ending_worker_are_there(self):
        for path, content_type in MOVED_FILES.items():
            with self.subTest(path=path):
                self.check_locked_down(path, content_type)
        self.assertEqual(set(LOADED.findall(self.ask("GET", "/ios/")[1])), set(MOVED_FILES) - {"/ios/sw.js", "/ios/oldchats.js"})
        self.assertIn("registration.unregister()", self.ask("GET", "/ios/sw.js")[1])

    def test_nothing_of_the_app_is_served(self):
        for path in ("/ios/js/api.js", "/ios/app.css", "/ios/js/setup.js"):
            with self.subTest(path=path):
                self.assertNotIn("export", self.ask("GET", path)[1])


if __name__ == "__main__":
    unittest.main()
