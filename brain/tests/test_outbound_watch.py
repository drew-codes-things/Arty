import http.client
import io
import json
import logging
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-outbound-watch-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("APP_ACTIONS_STATE", "app-actions.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import code_sandbox  # noqa: E402
import held_actions  # noqa: E402
import jobs  # noqa: E402
import mail_box  # noqa: E402
import outbound_hosts  # noqa: E402
import outbound_watch  # noqa: E402
import research  # noqa: E402
import secret_scrub  # noqa: E402
from fake_app_servers import FakeImap, FakeSmtp  # noqa: E402
from test_review_brain import Server  # noqa: E402

CONFIGURED_KEY = "configured-service-key-7Hq2Lm9Zx4"
BEARER = "Bearer abcdEFGH1234ijklMNOP5678"
QUERY_VALUE = "q7Yt5PrivateQueryWord"
BODY_WORD = "privatebodyword"
LONG_PATH_TOKEN = "a1b2c3d4e5f6a7b8c9d0e1f2"
UNLISTED = "unlisted.example"
LISTED = "listed.example"
HOST_KEY = "Kx7pQ2mZ9vL4nR8t"
WORDY_KEY = "correcthorsebattery"
UPLOAD_PAUSE_SECONDS = 0.3


class Answering(BaseHTTPRequestHandler):
    def chunk_size(self) -> int:
        return int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)

    def read_chunked_body(self):
        while size := self.chunk_size():
            self.rfile.read(size + len(b"\r\n"))
        self.rfile.readline()

    def read_body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            self.read_chunked_body()
            return
        self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def answer(self):
        self.read_body()
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    do_GET = answer
    do_POST = answer

    def log_message(self, *arguments):
        return None


class WatchCase(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answering)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log_file = Path(folder.name) / "state" / "outbound.log"
        for patcher in (unittest.mock.patch.object(http.client.HTTPConnection, "request", http.client.HTTPConnection.request),
                        unittest.mock.patch.object(http.client.HTTPConnection, "getresponse",
                                                   http.client.HTTPConnection.getresponse),
                        unittest.mock.patch.object(outbound_watch, "tally", outbound_watch.Tally()),
                        unittest.mock.patch.object(outbound_watch, "known_hosts", outbound_watch.KnownHosts()),
                        unittest.mock.patch.object(outbound_watch.log, "handlers", [])):
            patcher.start()
            self.addCleanup(patcher.stop)
        outbound_watch.install(lambda: [f"https://{LISTED}/api"], self.log_file)
        self.addCleanup(self.close_log_handlers)
        secret_scrub.remember(CONFIGURED_KEY, HOST_KEY, WORDY_KEY)

    def close_log_handlers(self):
        for handler in outbound_watch.log.handlers:
            handler.close()

    def treat_this_machine_as(self, host: str):
        self.treated_as = host
        patcher = unittest.mock.patch.object(outbound_watch, "target_host", lambda connection, target: host)
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self, path: str = "/", body: bytes | None = None, headers: dict | None = None) -> bytes:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, headers=headers or {})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read()

    def logged(self) -> str:
        for handler in outbound_watch.log.handlers:
            handler.flush()
        return self.log_file.read_text()


class LoggingTests(WatchCase):
    def test_a_tool_request_is_logged_without_its_secret(self):
        with outbound_watch.for_tool("read_web_page"):
            self.send(f"/page/{LONG_PATH_TOKEN}?api_key={CONFIGURED_KEY}&q={QUERY_VALUE}",
                      json.dumps({"password": "hunter2-Xy9", "note": BODY_WORD}).encode(), {"Authorization": BEARER})
        line = self.logged()
        for expected in ("tool=read_web_page", "method=POST", "host=127.0.0.1", f"path=/page/{secret_scrub.MASK}?api_key&q",
                         "status=200", "sent_bytes=54", "ms="):
            self.assertIn(expected, line)
        for private in (CONFIGURED_KEY, QUERY_VALUE, BODY_WORD, "hunter2", "abcdEFGH1234", LONG_PATH_TOKEN, "Authorization"):
            self.assertNotIn(private, line)

    def test_a_request_outside_any_tool_is_logged_as_the_brain_itself(self):
        self.send("/health")
        self.assertIn(f"tool={outbound_watch.BRAIN_ITSELF} method=GET host=127.0.0.1 path=/health sent_bytes=0 status=200",
                      self.logged())

    def test_a_refused_connection_is_logged_as_failed_and_still_raises(self):
        closed = ThreadingHTTPServer(("127.0.0.1", 0), Answering)
        port = closed.server_address[1]
        closed.server_close()
        with self.assertRaises(urllib.error.URLError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/x?token={CONFIGURED_KEY}", timeout=5)
        line = self.logged()
        self.assertIn("status=failed:ConnectionRefusedError", line)
        self.assertNotIn(CONFIGURED_KEY, line)

    def test_a_direct_connection_is_watched_too(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/api/chat", body=b"{}", headers={"Content-Type": "application/json"})
        connection.getresponse().read()
        self.assertIn("method=POST host=127.0.0.1 path=/api/chat sent_bytes=2 status=200", self.logged())

    def test_a_streamed_body_without_a_length_is_logged_as_unknown_size(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/upload", body=io.BytesIO(b"abc"), headers={"Content-Length": "3"})
        connection.getresponse().read()
        self.assertIn("sent_bytes=3", self.logged())
        self.assertEqual(outbound_watch.body_size(io.BytesIO(b"abc"), {}), None)

    def test_the_log_file_is_readable_by_its_owner_only(self):
        self.send("/")
        self.logged()
        self.assertEqual(stat.S_IMODE(self.log_file.stat().st_mode), outbound_watch.PRIVATE_FILE_MODE)

    def test_the_log_file_is_capped_and_rotated(self):
        handler = outbound_watch.log.handlers[0]
        self.assertEqual((handler.maxBytes, handler.backupCount), (outbound_watch.LOG_FILE_BYTES, outbound_watch.LOG_FILES_KEPT))


class FlagTests(WatchCase):
    def test_a_secret_to_an_unknown_host_is_flagged(self):
        self.treat_this_machine_as(UNLISTED)
        with outbound_watch.for_tool("read_web_page"), self.assertLogs("brain", logging.WARNING) as warned:
            self.send("/a", headers={"Authorization": BEARER})
        line = self.logged()
        self.assertIn(f"host={UNLISTED}", line)
        self.assertIn(f"WARNING tool=read_web_page", line)
        self.assertIn("flagged=secret", line)
        self.assertNotIn("abcdEFGH1234", line)
        self.assertIn(UNLISTED, warned.output[0])
        summary = outbound_watch.summary()
        self.assertEqual(summary["flagged"], {outbound_watch.SECRET_FLAG: 1, outbound_watch.BIG_UPLOAD_FLAG: 0,
                                              outbound_watch.UNKNOWN_SIZE_FLAG: 0})
        self.assertEqual(summary["recent_flags"][0]["host"], UNLISTED)
        self.assertEqual(summary["recent_flags"][0]["flags"], [outbound_watch.SECRET_FLAG])
        self.assertFalse(summary["blocking"])

    def test_a_configured_key_in_the_body_or_query_to_an_unknown_host_is_flagged(self):
        self.treat_this_machine_as(UNLISTED)
        with self.assertLogs("brain", logging.WARNING):
            self.send("/a", f"text {CONFIGURED_KEY} more".encode())
            self.send(f"/b?k={CONFIGURED_KEY}")
        self.assertEqual(outbound_watch.summary()["flagged"][outbound_watch.SECRET_FLAG], 2)
        self.assertNotIn(CONFIGURED_KEY, self.logged())

    def test_a_big_upload_to_an_unknown_host_is_flagged(self):
        self.treat_this_machine_as(UNLISTED)
        with self.assertLogs("brain", logging.WARNING):
            self.send("/upload", b"a" * (outbound_watch.BIG_UPLOAD_BYTES + 1))
        self.assertIn(f"sent_bytes={outbound_watch.BIG_UPLOAD_BYTES + 1}", self.logged())
        self.assertIn("flagged=big_upload", self.logged())
        self.assertEqual(outbound_watch.summary()["flagged"][outbound_watch.BIG_UPLOAD_FLAG], 1)

    def test_an_ordinary_request_to_an_unknown_host_is_not_flagged(self):
        self.treat_this_machine_as(UNLISTED)
        self.send("/search?q=weather+tomorrow", headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Arty",
                                                         "Accept": "text/html,application/xhtml+xml;q=0.9"})
        self.send("/upload", b"a" * outbound_watch.BIG_UPLOAD_BYTES)
        self.assertNotIn("flagged", self.logged())
        self.assertEqual(outbound_watch.summary()["requests"], 2)

    def test_known_hosts_are_not_flagged(self):
        for host in (LISTED, f"api.{LISTED}", "127.0.0.1"):
            with self.subTest(host=host):
                patcher = unittest.mock.patch.object(outbound_watch, "target_host", lambda connection, target: host)
                patcher.start()
                self.send(f"/a?token={CONFIGURED_KEY}", b"b" * (outbound_watch.BIG_UPLOAD_BYTES + 1), {"Authorization": BEARER})
                patcher.stop()
        self.assertNotIn("flagged", self.logged())
        self.assertEqual(outbound_watch.summary()["flagged"], {outbound_watch.SECRET_FLAG: 0, outbound_watch.BIG_UPLOAD_FLAG: 0,
                                                              outbound_watch.UNKNOWN_SIZE_FLAG: 0})

    def test_nothing_is_blocked(self):
        self.treat_this_machine_as(UNLISTED)
        with self.assertLogs("brain", logging.WARNING):
            self.assertEqual(self.send("/a", b"x" * (outbound_watch.BIG_UPLOAD_BYTES + 1), {"Authorization": BEARER}), b"ok")


class KnownHostTests(unittest.TestCase):
    def test_addresses_hosts_and_subdomains_are_known(self):
        known = outbound_watch.KnownHosts(lambda: ["https://Search.Example:8443/x", "mail.example", "", "http://10.0.0.5:8000"])
        for host in ("search.example", "deep.search.example", "mail.example", "10.0.0.5", "localhost", "127.0.0.1", "::1"):
            self.assertTrue(known.includes(host), host)
        for host in ("example", "notsearch.example", "10.0.0.6", "evil.example"):
            self.assertFalse(known.includes(host), host)

    def test_the_last_list_is_kept_when_the_settings_cannot_be_read(self):
        clock = unittest.mock.Mock(return_value=0.0)
        answers = iter([["https://kept.example"], OSError("settings file gone")])

        def addresses():
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        known = outbound_watch.KnownHosts(addresses, clock)
        self.assertTrue(known.includes("kept.example"))
        clock.return_value = outbound_watch.KNOWN_HOSTS_REFRESH_SECONDS + 1.0
        with self.assertLogs("brain", logging.WARNING):
            self.assertTrue(known.includes("kept.example"))

    def test_reading_the_services_may_itself_send_a_request(self):
        nested, answers = [], []

        def addresses():
            nested.append(known.includes("nested.example"))
            return ["https://nested.example"]
        known = outbound_watch.KnownHosts(addresses)
        worker = threading.Thread(target=lambda: answers.append(known.includes("nested.example")), daemon=True)
        worker.start()
        worker.join(5)
        self.assertEqual((nested, answers), ([False], [True]))

    def test_the_configured_services_are_listed(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-outbound-hosts-"))
        (folder / "own-apps.env").write_text("OWN_TASKS_URL=https://tasks.example\nOWN_TASKS_KEY=k\nOWN_DRIVE_USER=me\n")
        (folder / "mail.env").write_text("MAIL_IMAP_HOST=imap.mail.example\nMAIL_SMTP_HOST=smtp.mail.example\n")
        with unittest.mock.patch.object(outbound_hosts.own_web_apps, "SETTINGS_FILE", folder / "own-apps.env"), \
                unittest.mock.patch.object(outbound_hosts.mail_box, "SETTINGS_FILE", folder / "mail.env"), \
                unittest.mock.patch.object(outbound_hosts, "OUTBOUND_KNOWN_HOSTS", ("extra.example",)), \
                unittest.mock.patch.object(outbound_hosts.connections, "listed_own_apps", return_value=["https://photos.example"]):
            listed = outbound_hosts.service_addresses({"jobs": {"trainer_url": "http://trainer.example:7000"}})
        known = outbound_watch.KnownHosts(lambda: listed)
        for host in ("tasks.example", "imap.mail.example", "smtp.mail.example", "extra.example", "photos.example",
                     "trainer.example", "api.open-meteo.com", "api.frankfurter.dev"):
            self.assertTrue(known.includes(host), host)
        self.assertNotIn("me", listed)


class LabelTests(WatchCase):
    def test_a_tool_called_by_the_model_is_named_in_the_log(self):
        turn = unittest.mock.Mock(config={"model": "m"}, tool_log=[], recent_tools=(), split=None, run=unittest.mock.Mock(looked_up=None),
                                  context={}, messages=[], all_tools=[], state={"typed": []}, calls_made=agent_loop.repeated_calls.CallsMade())
        turn.run.client = "made-up-client"
        turn.run.client_tools = None
        with unittest.mock.patch.object(agent_loop, "was_offered", return_value=True), \
                unittest.mock.patch.object(agent_loop, "end_if_the_user_stopped"), \
                unittest.mock.patch.object(agent_loop.pc_turn, "steps", unittest.mock.Mock(**{"earlier.return_value": None})), \
                unittest.mock.patch.object(agent_loop.turn_records, "records"), \
                unittest.mock.patch.object(agent_loop, "carried_out", side_effect=lambda *_: (self.send("/t").decode(), None)), \
                unittest.mock.patch.object(agent_loop, "record_tool_result"):
            agent_loop.run_tool_call(turn, {"function": {"name": "check_price", "arguments": "{}"}}, [])
        self.assertIn("tool=check_price method=GET", self.logged())

    def test_a_scheduled_job_is_named_in_the_log(self):
        schedule = {"id": 4, "title": "Watch", "spec": json.dumps({"job": {"kind": jobs.WATCH_PAGE, "spec": {}, "state": {}}})}
        with unittest.mock.patch.object(jobs, "job_of", return_value={"kind": jobs.WATCH_PAGE, "spec": {}, "state": {}}), \
                unittest.mock.patch.object(jobs, "is_stale", return_value=False), \
                unittest.mock.patch.object(jobs.store, "get_schedule", return_value=schedule), \
                unittest.mock.patch.object(jobs, "save_state"), \
                unittest.mock.patch.dict(jobs.HANDLERS, {jobs.WATCH_PAGE: lambda run: self.send("/j")}):
            jobs.run(schedule, unittest.mock.Mock(), unittest.mock.Mock())
        self.assertIn(f"tool=job:{jobs.WATCH_PAGE} method=GET", self.logged())


class MailTests(WatchCase):
    def settings(self, smtp_port: int, imap_port: int) -> mail_box.MailSettings:
        return mail_box.load_settings({
            "MAIL_ADDRESS": "drew@example.org", "MAIL_PASSWORD": "app-password", "MAIL_IMAP_HOST": "127.0.0.1",
            "MAIL_IMAP_PORT": str(imap_port), "MAIL_IMAP_SECURITY": "none", "MAIL_SMTP_HOST": "127.0.0.1",
            "MAIL_SMTP_PORT": str(smtp_port), "MAIL_SMTP_SECURITY": "none"})

    def test_sent_mail_and_saved_drafts_are_logged_without_their_text(self):
        smtp, imap = FakeSmtp(), FakeImap({})
        self.addCleanup(smtp.stop)
        self.addCleanup(imap.stop)
        settings = self.settings(smtp.port, imap.port)
        composed = mail_box.compose(settings, ["sam@example.org"], "Plans", f"The {BODY_WORD} is here.")
        with outbound_watch.for_tool("email_send"):
            mail_box.send(settings, composed)
            mail_box.save_draft(settings, composed)
        line = self.logged()
        size = len(composed.as_bytes())
        self.assertIn(f"tool=email_send method=SMTP host=127.0.0.1 path=/ sent_bytes={len(smtp.messages[0]['data'])} status=ok",
                      line)
        self.assertIn(f"tool=email_send method=IMAP_LOGIN host=127.0.0.1 path=/ sent_bytes=0 status=ok", line)
        self.assertIn(f"tool=email_send method=IMAP_APPEND host=127.0.0.1 path=/ sent_bytes={size} status=ok", line)
        for private in (BODY_WORD, "Plans", "sam@example.org", "app-password"):
            self.assertNotIn(private, line)

    def test_a_failed_send_is_logged_as_failed(self):
        settings = self.settings(1, 1)
        with self.assertRaises(mail_box.MailError):
            mail_box.send(settings, mail_box.compose(settings, ["sam@example.org"], "x", "y"))
        self.assertIn("method=SMTP host=127.0.0.1 path=/", self.logged())
        self.assertIn("status=failed:", self.logged())


    def test_a_draft_whose_text_fails_still_closes_the_connection(self):
        imap = FakeImap({})
        self.addCleanup(imap.stop)
        settings = self.settings(1, imap.port)
        broken = unittest.mock.Mock(**{"as_bytes.side_effect": ValueError("bad header")})
        with self.assertRaises(ValueError):
            mail_box.save_draft(settings, broken)
        self.assertEqual(imap.commands[-1], "LOGOUT")

    def test_a_blind_copy_line_is_not_counted_as_sent(self):
        smtp = FakeSmtp()
        self.addCleanup(smtp.stop)
        settings = self.settings(smtp.port, 1)
        composed = mail_box.compose(settings, ["sam@example.org"], "Plans", "See you there.")
        composed["Bcc"] = "hidden-" + "x" * 200 + "@example.org"
        mail_box.send(settings, composed)
        self.assertIn(f"sent_bytes={len(smtp.messages[0]['data'])} ", self.logged())


class HostAndEncodingTests(WatchCase):
    def refuse_connections(self):
        patcher = unittest.mock.patch.object(http.client.HTTPConnection, "connect", side_effect=ConnectionRefusedError)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_never_shown(self, value: str, *texts: str):
        for text in texts:
            self.assertNotIn(value.casefold(), text.casefold())

    def test_a_known_key_in_the_host_name_is_flagged_in_any_case_and_never_shown(self):
        self.refuse_connections()
        for host in (f"{HOST_KEY}.evil.example", f"{HOST_KEY.lower()}.evil.example"):
            with self.subTest(host=host), self.assertLogs("brain", logging.WARNING) as warned:
                with self.assertRaises(ConnectionRefusedError):
                    http.client.HTTPConnection(host, 80, timeout=5).request("GET", "/")
                self.assert_never_shown(HOST_KEY, "\n".join(warned.output))
        summary = outbound_watch.summary()
        self.assertEqual(summary["flagged"][outbound_watch.SECRET_FLAG], 2)
        self.assert_never_shown(HOST_KEY, self.logged(), json.dumps(summary))

    def test_token_looking_and_cloud_host_names_are_shown_in_full(self):
        for host in ("x9k2m4p7q1z3.com", "d1a2b3c4d5e6f7.cloudfront.net", "ec2-54-12-33-1.compute-1.amazonaws.com"):
            with self.subTest(host=host):
                patcher = unittest.mock.patch.object(outbound_watch, "target_host", lambda connection, target: host)
                patcher.start()
                with self.assertLogs("brain", logging.WARNING):
                    self.send("/a", headers={"Authorization": BEARER})
                patcher.stop()
                self.assertIn(f"host={host} ", self.logged())
                self.assertEqual(outbound_watch.summary()["recent_flags"][0]["host"], host)

    def test_a_known_key_as_a_host_label_is_still_hidden(self):
        self.assertEqual(outbound_watch.shown_host(f"{HOST_KEY.lower()}.evil.example"), f"{secret_scrub.MASK}.evil.example")

    def test_a_percent_encoded_or_differently_cased_key_is_flagged_and_masked(self):
        self.treat_this_machine_as(UNLISTED)
        with self.assertLogs("brain", logging.WARNING):
            self.send(f"/a/%4B{HOST_KEY[1:]}")
            self.send(f"/a?x=%4B{HOST_KEY[1:]}")
            self.send("/a/CorrectHorseBattery/b")
            self.send(f"/a?{WORDY_KEY.upper()}=1")
        self.assertEqual(outbound_watch.summary()["flagged"][outbound_watch.SECRET_FLAG], 4)
        line = self.logged()
        self.assert_never_shown(HOST_KEY[1:], line)
        self.assert_never_shown(WORDY_KEY, line)
        self.assertIn(f"path=/a/{secret_scrub.MASK}/b", line)

    def test_query_names_and_fields_cannot_forge_log_lines(self):
        self.assertNotIn("\n", outbound_watch.shown_path("/x?evil%0A2026-12-17 WARNING fake=line=1"))
        self.send("/x?evil%0A2026-12-17%20WARNING%20fake=1&b%E2%80%A8c=2")
        self.assertEqual(len(self.logged().splitlines()), 1)
        self.assertEqual(outbound_watch.printable("a\u2028b\x85c\x7fd\ne\u2029f\x00g h"), "abcdefgh")
        shown = outbound_watch.shown_path("/x?" + "ab-" * 100 + "=1")
        self.assertLessEqual(len(shown), len("/x?") + outbound_watch.QUERY_NAME_CHARS)
        with outbound_watch.for_tool("tool\nWARNING fake"):
            self.send("/y")
        self.assertEqual(len(self.logged().splitlines()), 2)

    def test_shorter_token_like_parts_and_query_names_are_masked(self):
        shown = outbound_watch.shown_path("/files/abc123def456/notes/x1?abcdef123456=1&page=2&" + "q" * 24 + "=3")
        self.assertEqual(shown, f"/files/{secret_scrub.MASK}/notes/x1?{secret_scrub.MASK}&page&{secret_scrub.MASK}")
        self.assertEqual(outbound_watch.shown_path("/" + "7" * 24 + "/abc12345678"), f"/{secret_scrub.MASK}/abc12345678")


class RobustnessTests(WatchCase):
    def test_a_failing_service_list_neither_breaks_the_request_nor_freezes_the_list(self):
        clock = unittest.mock.Mock(return_value=0.0)
        answers = iter([AttributeError("'list' object has no attribute 'get'"), ["https://later.example"]])

        def addresses():
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        known = outbound_watch.KnownHosts(addresses, clock)
        self.treat_this_machine_as(UNLISTED)
        with unittest.mock.patch.object(outbound_watch, "known_hosts", known), self.assertLogs("brain", logging.WARNING):
            self.assertEqual(self.send("/a"), b"ok")
        self.assertFalse(known.loading)
        clock.return_value = outbound_watch.KNOWN_HOSTS_REFRESH_SECONDS + 1.0
        self.assertTrue(known.includes("later.example"))

    def test_a_fault_inside_the_watch_lets_the_request_through(self):
        for target in ("shown_path", "printable"):
            with self.subTest(target=target), \
                    unittest.mock.patch.object(outbound_watch, target, side_effect=RuntimeError("watch fault")), \
                    self.assertLogs("brain", logging.WARNING) as warned:
                self.assertEqual(self.send("/a"), b"ok")
            self.assertIn("RuntimeError", "\n".join(warned.output))

    def test_using_a_new_list_clears_a_stuck_refresh(self):
        known = outbound_watch.KnownHosts()
        known.loading = True
        known.use(lambda: ["https://fresh.example"])
        self.assertFalse(known.loading)
        self.assertTrue(known.includes("fresh.example"))

    def test_jobs_settings_of_the_wrong_shape_give_no_trainer(self):
        self.assertEqual(outbound_hosts.trainer_address({"jobs": ["trainer_url"]}), "")


def pieces_with_a_pause():
    yield b"abc"
    time.sleep(UPLOAD_PAUSE_SECONDS)
    yield b"def"


class BodyTests(WatchCase):
    def test_an_upload_of_unknown_size_to_an_unknown_host_is_flagged(self):
        self.treat_this_machine_as(UNLISTED)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        with self.assertLogs("brain", logging.WARNING):
            connection.request("POST", "/u", body=pieces_with_a_pause(), encode_chunked=True,
                               headers={"Transfer-Encoding": "chunked"})
            connection.getresponse().read()
        self.assertIn("sent_bytes=unknown", self.logged())
        self.assertIn(f"flagged={outbound_watch.UNKNOWN_SIZE_FLAG}", self.logged())

    def test_a_text_body_is_counted_as_http_client_sends_it(self):
        self.assertEqual(outbound_watch.body_size("\u00e9" * 3, {}), 3)

    def test_the_body_scan_covers_the_first_256_kb(self):
        self.assertEqual(outbound_watch.SCANNED_BODY_BYTES, 256 * 1024)
        self.treat_this_machine_as(UNLISTED)
        edge = outbound_watch.SCANNED_BODY_BYTES - len(CONFIGURED_KEY)
        with self.assertLogs("brain", logging.WARNING):
            self.send("/a", b"a" * edge + CONFIGURED_KEY.encode())
        self.send("/b", b"a" * outbound_watch.SCANNED_BODY_BYTES + CONFIGURED_KEY.encode())
        self.assertEqual(outbound_watch.summary()["flagged"][outbound_watch.SECRET_FLAG], 1)


class FileTests(WatchCase):
    def test_an_existing_wider_log_file_is_made_owner_only(self):
        wide = self.log_file.with_name("wide.log")
        wide.write_text("old\n")
        wide.chmod(0o644)
        outbound_watch.install(lambda: [], wide)
        self.assertEqual(stat.S_IMODE(wide.stat().st_mode), outbound_watch.PRIVATE_FILE_MODE)

    def test_installing_twice_keeps_one_log_handler(self):
        outbound_watch.install(lambda: [], self.log_file)
        self.assertEqual(len(outbound_watch.log.handlers), 1)
        self.send("/once")
        self.assertEqual(len(self.logged().splitlines()), 1)


class ThreadTests(WatchCase):
    def test_work_handed_to_another_thread_keeps_the_tool_name(self):
        seen = []
        with outbound_watch.for_tool("research"):
            worker = threading.Thread(target=outbound_watch.keeping_the_tool(lambda: seen.append(outbound_watch.current_tool.get())))
        worker.start()
        worker.join(5)
        self.assertEqual(seen, ["research"])

    def test_code_checks_keep_the_tool_name(self):
        seen = []
        with unittest.mock.patch.object(code_sandbox, "checked_unit",
                                        side_effect=lambda unit, seconds: seen.append(outbound_watch.current_tool.get()) or {}), \
                outbound_watch.for_tool("run_code"):
            code_sandbox.checked_units([code_sandbox.Unit("python", "print(1)")], 5)
        self.assertEqual(seen, ["run_code"])

    def test_pages_opened_ahead_keep_the_tool_name(self):
        seen = []

        def call_tool(name, arguments):
            seen.append(outbound_watch.current_tool.get())
            return ""
        with outbound_watch.for_tool("deep_research"):
            reader = research.PageReader(["https://site1.example/page"], call_tool, browser=True)
            reader.open_ahead(0)
        reader.ahead[0].result(timeout=5)
        reader.opener.shutdown(wait=True)
        self.assertEqual(set(seen), {"deep_research"})

    def test_a_held_send_keeps_the_tool_name(self):
        seen, started = [], []
        holding = held_actions.Holding(Path(tempfile.mkdtemp(prefix="arty-outbound-held-")) / "held.json",
                                       start=lambda run, name: started.append(run))
        with outbound_watch.for_tool("email_send"):
            holding.hold("email_send", "send", "an email", lambda: seen.append(outbound_watch.current_tool.get()) or "sent", 0)
        worker = threading.Thread(target=started[0])
        worker.start()
        worker.join(5)
        self.assertEqual(seen, ["email_send"])


class RouteTests(Server):
    def test_only_arty_s_own_key_reads_the_watch(self):
        tally = outbound_watch.Tally()
        tally.count(outbound_watch.Sent("read_web_page", "POST", UNLISTED, "/a", 5, (outbound_watch.SECRET_FLAG,), 0.0), "200")
        with unittest.mock.patch.object(outbound_watch, "tally", tally):
            status, body = self.request("GET", "/v1/outbound")
            device_key = json.loads(self.request("POST", "/v1/devices", body={"name": "Sam's phone"})[1])["api_key"]
            as_device = self.request("GET", "/v1/outbound", headers={"Authorization": f"Bearer {device_key}"}, authorised=False)
            nobody = self.request("GET", "/v1/outbound", authorised=False)
        answer = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual((answer["requests"], answer["flagged"][outbound_watch.SECRET_FLAG], answer["blocking"]), (1, 1, False))
        self.assertEqual(answer["recent_flags"][0]["tool"], "read_web_page")
        self.assertEqual((as_device[0], nobody[0]), (403, 401))

    def test_the_docs_describe_the_watch(self):
        docs = (Path(__file__).resolve().parents[2] / "docs" / "API.md").read_text()
        self.assertIn("GET /v1/outbound", docs)


if __name__ == "__main__":
    unittest.main()
