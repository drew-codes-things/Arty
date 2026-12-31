import io
import json
import logging
import os
import subprocess
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import secret_scrub  # noqa: E402

MODULE_FOLDER = str(Path(secret_scrub.__file__).resolve().parent)
LONG = "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Ja"
HEX = "9f3c1e7a5b2d8064c1f7e39ab5d20486"
UUID = "3b1f8c52-7a9e-4d06-b8c4-2f6e90d17a35"
LOADED_KEY = "made-up-engine-value-71c0de44"


def joined(*parts: str) -> str:
    return "".join(parts)


SECRET_LINES = (
    ("model provider key", "calling the provider with {}", joined("sk", "-proj-", LONG)),
    ("code host token", "remote said {} is not allowed", joined("gh", "p_", LONG, "abcd")),
    ("fine-grained code host token", "push used {}", joined("github", "_pat_", LONG)),
    ("project token", "clone with {}", joined("gl", "pat-", LONG[:20])),
    ("chat app token", "posting as {}", joined("xo", "xb-", "123456789012-", LONG[:24])),
    ("model hub token", "download with {}", joined("h", "f_", LONG, "ab")),
    ("cloud access id", "signed by {}", joined("AK", "IA", "ZX8QV2LM7RT4WK9B")),
    ("maps key", "geocoding with {}", joined("AI", "za", LONG, "abc")),
    ("approved device key", "device {} signed in", joined("arty_dev_", LONG)),
    ("payment key", "charge with {}", joined("sk", "_live_", LONG[:24])),
    ("package token", "publish as {}", joined("npm", "_", LONG, "abcd")),
    ("package index token", "upload as {}", joined("py", "pi-", "AgEIcHlwaS5vcmc", LONG)),
    ("mesh network key", "joining with {}", joined("ts", "key-auth-", LONG[:12], "CNTRL-", LONG)),
    ("signed web token", "session {} expired", joined("ey", "JhbGciOiJIUzI1NiJ9.", "eyJzdWIiOiJtYWRlIn0.", LONG)),
    ("chat bot token in its address", "POST https://api.telegram.org/bot{}/sendMessage failed",
     joined("7312345678", ":", "AAE", LONG)),
    ("webhook address", "POST https://hooks.chat.example.org/services/{} said 404", joined("T0MADEUP1/", "B0MADEUP2/", LONG[:24])),
    ("chat webhook", "POST https://chat.example.org/api/webhooks/123456789012345678/{} said 401", joined(LONG, LONG)),
    ("bearer header", "sent Authorization: Bearer {}", LONG),
    ("basic header", "sent Authorization: Basic {}", "bWFkZXVwOm1hZGV1cC1wYXNz"),
    ("api token header", "sent Authorization: PVEAPIToken={}", joined("ai@pve!arty=", UUID)),
    ("header in a list", "headers [('Host', 'x.example'), ('Authorization', 'Token {}')]", HEX),
    ("cookie header", "Cookie: session={}; theme=dark", LONG),
    ("set-cookie header", "Set-Cookie: sid={}; HttpOnly", HEX),
    ("key header", "X-Api-Key: {}", HEX),
    ("access header", "CF-Access-Client-Secret: {}", joined(HEX, HEX)),
    ("json field", '{{"model": "main", "api_key": "{}"}}', HEX),
    ("python field", "{{'user': 'arty', 'password': '{}'}}", "correct horse battery"),
    ("json inside json", '{{\\"access_token\\": \\"{}\\"}}', HEX),
    ("query token", '"GET /hooks/tasks/7/run?token={} HTTP/1.1" 200 -', LONG),
    ("query key", "GET https://maps.example.org/v1/geo?q=home&key={} said 403", LONG),
    ("escaped query", "back to https://login.example.org/?next=%2Fhook%3Ftoken%3D{}", LONG),
    ("fragment token", "sent to https://app.example.org/#access_token={}&type=bearer", LONG),
    ("password in an address", "cannot reach https://bot:{}@files.example.org/dav", "madeUpUrlPass77"),
    ("database address", "could not connect to postgres://arty:{}@db.example.org:5432/arty", "p4ss/with/slashes"),
    ("private calendar address", "reading https://calendar.example.org/calendar/ical/me%40example.org/private-{}/basic.ics", HEX),
    ("download link", '"GET /arty-files/0f1e2d3c4b5a69788796a5b4/{}/report.pdf HTTP/1.1" 200 -', LONG),
    ("settings line", "read MAIL_PASSWORD={} from the file", "made-up-pass-9917"),
    ("command option", "ran tool --user arty --password {} --quiet", "Hunter-Two-2222"),
    ("sign-in option", "ran curl -u arty:{} https://files.example.org", "Hunter-Two-2222"),
    ("remembered value", "the engine said no to {}", LOADED_KEY),
)

ORDINARY_LINES = (
    "2026-12-22 03:20:11,418 INFO brain listening on 0.0.0.0:8081",
    '2026-12-22 03:20:12,001 INFO 192.0.2.14 "POST /v1/chat/completions HTTP/1.1" 200 -',
    '192.0.2.14 "GET /v1/tasks/41?limit=20&after=2026-12-01 HTTP/1.1" 200 -',
    "tool hub listening on 127.0.0.1:8000 with memory, time, fetch, workspace, research, homelab",
    "tool server research is up with 14 tools",
    "calling workspace/run_command",
    "this turn runs on bonsai2.5-27b-ptq1:latest with a 32768-token window",
    "an agent reply ran into the end of qwen3-8b-q4km's 24576-token window",
    "max_tokens=512 temperature=0.7 top_p=0.95",
    "prompt tokens: 2048, reply tokens: 311, total tokens: 2359",
    "tokens=2359 seconds=4.1 rate=75.8",
    "deployed commit 7ef7d869c0b14a2f9d3e5b8c6a1f0e2d4c7b9a83",
    "sha256 9f3c1e7a5b2d8064c1f7e39ab5d204869f3c1e7a5b2d8064c1f7e39ab5d20486 matches",
    "job 3b1f8c52-7a9e-4d06-b8c4-2f6e90d17a35 finished in 12.4 s",
    "schedule 18 queued task 204",
    "refused workspace/read_file: Refused: that path is private",
    "model error: the engine stream ended before the reply was finished",
    "couldn't ask the engine which models are loaded: <urlopen error [Errno 111] Connection refused>",
    "GET http://127.0.0.1:11438/api/tags said 503",
    "reading https://docs.python.org/3/library/asyncio-task.html#creating-tasks",
    "https://example.org/watch?v=dQw4w9WgXcQ&t=42s was opened",
    "https://hf.co/owner/some-model-27b-gguf:q2_k_xl is already installed",
    "invalid key or missing Authorization header",
    "the password was wrong, so the mailbox stays unread",
    "couldn't read /srv/ai/secrets/mail.env: PermissionError",
    "BRAIN_API_KEY is not set, refusing to start",
    "room turn refused: another room turn is still running",
    "the token budget for tools is 4000 characters",
    "author: Sam, keyboard: UK, monkey=banana",
    "the --token option needs a value",
    "sort key: name, secondary key: date",
    "basic authentication is off, bearer tokens are needed",
    '  File "/srv/ai/brain/agent_loop.py", line 484, in shown_prompt',
    "ValueError: invalid literal for int() with base 10: '12a'",
    "KeyError: 'secret_question_hint'",
    "nc: connect to 192.0.2.253 port 8006 (tcp) failed: No route to host",
    "2001:db8::14 asked for /ios/js/app-1.9.1.min.js",
    "saved notes/2026-12-22T03-20-11Z-meeting-summary-final-v2.md (18344 bytes)",
    "GPU-5f1c2b3a-9d8e-7f60-1a2b-3c4d5e6f7081: 11264 MiB of 12288 MiB used",
    "sent 3 of 4 updates; ran arty-backup --keep 7 --user root",
)
FORTY = 40
LINES_TIMED = 2000
MOST_SECONDS_FOR_THE_TIMED_LINES = 2.0
HUGE_LINE_CHARS = 1024 * 1024
MOST_SECONDS_FOR_A_HUGE_LINE = 2.0


def filled(template: str, secret: str) -> str:
    return template.format(secret)


def leaked(secret: str, text: str) -> bool:
    return secret in text or any(part in text for part in secret.replace("=", "/").split("/") if len(part) >= 12)


class Lines(unittest.TestCase):
    def setUp(self):
        secret_scrub.forget_all()
        self.addCleanup(secret_scrub.forget_all)
        secret_scrub.remember_environment({"ARTY_ENGINE_KEY": LOADED_KEY})

    def formatted(self, message: str, *arguments) -> str:
        record = logging.LogRecord("brain", logging.INFO, "x.py", 1, message, arguments, None)
        return secret_scrub.ScrubbingFormatter(logging.Formatter("%(message)s")).format(record)

    def test_there_are_forty_of_each(self):
        self.assertEqual((len(SECRET_LINES), len(ORDINARY_LINES)), (FORTY, FORTY))

    def test_every_secret_goes(self):
        for name, template, secret in SECRET_LINES:
            with self.subTest(shape=name):
                line = filled(template, secret)
                shown = self.formatted("%s", line)
                self.assertIn(secret, line)
                self.assertFalse(leaked(secret, shown), shown)
                self.assertIn(secret_scrub.MASK, shown)

    def test_every_ordinary_line_stays_as_it_is(self):
        for line in ORDINARY_LINES:
            with self.subTest(line=line):
                self.assertEqual(self.formatted("%s", line), line)

    def test_every_secret_goes_from_a_traceback_too(self):
        for name, template, secret in SECRET_LINES:
            with self.subTest(shape=name):
                try:
                    raise RuntimeError(filled(template, secret))
                except RuntimeError:
                    record = logging.LogRecord("brain", logging.ERROR, "x.py", 1, "it failed", (), sys.exc_info())
                shown = secret_scrub.ScrubbingFormatter(logging.Formatter()).format(record)
                self.assertIn("Traceback", shown)
                self.assertFalse(leaked(secret, shown), shown)

    def test_a_private_key_block_goes_whole(self):
        block = "\n".join(("-----BEGIN OPENSSH PRIVATE KEY-----", LONG * 2, LONG * 2, "-----END OPENSSH PRIVATE KEY-----"))
        shown = self.formatted("read %s here", block)
        self.assertEqual(shown, f"read {secret_scrub.MASK} here")

    def test_a_line_already_scrubbed_does_not_change_again(self):
        for name, template, secret in SECRET_LINES:
            with self.subTest(shape=name):
                once = secret_scrub.scrubbed_for_log(filled(template, secret))
                self.assertEqual(secret_scrub.scrubbed_for_log(once), once)

    def test_it_is_fast_on_ordinary_lines(self):
        started = time.perf_counter()
        for number in range(LINES_TIMED):
            secret_scrub.scrubbed_for_log(ORDINARY_LINES[number % FORTY])
        self.assertLess(time.perf_counter() - started, MOST_SECONDS_FOR_THE_TIMED_LINES)

    def test_a_huge_line_is_cut_and_still_quick(self):
        for unit in ("a", "a-", "token=", "https://a:", "bot1", "%3D", "--password ", "/private-", "\\\"token\\\": "):
            with self.subTest(unit=unit):
                line = (unit * (HUGE_LINE_CHARS // len(unit)))
                started = time.perf_counter()
                shown = secret_scrub.scrubbed_for_log(line)
                self.assertLess(time.perf_counter() - started, MOST_SECONDS_FOR_A_HUGE_LINE)
                self.assertLess(len(shown), HUGE_LINE_CHARS // 4)

    def test_a_secret_across_the_cut_does_not_show_its_start(self):
        for shift in range(0, 60, 7):
            line = "x " * ((secret_scrub.MOST_LOGGED_CHARS - shift) // 2) + joined("gh", "p_", LONG, "abcd") + " tail" * 50
            with self.subTest(shift=shift):
                self.assertNotIn(joined("gh", "p_", "Zx"), secret_scrub.scrubbed_for_log(line))


class WhenItFails(unittest.TestCase):
    def setUp(self):
        secret_scrub.forget_all()
        self.addCleanup(secret_scrub.forget_all)

    def handler_and_output(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        handler.setFormatter(secret_scrub.ScrubbingFormatter(logging.Formatter("%(levelname)s %(message)s")))
        return handler, output

    def test_a_broken_scrubber_hides_the_line_and_keeps_logging(self):
        handler, output = self.handler_and_output()
        record = logging.LogRecord("brain", logging.WARNING, "/srv/ai/brain/mail_box.py", 77, f"signed in with {LONG}", (), None)
        with unittest.mock.patch.object(secret_scrub, "without_keys_and_numbers", side_effect=RecursionError("deep")), \
                unittest.mock.patch.object(sys, "stderr", io.StringIO()) as errors:
            handler.handle(record)
        shown = output.getvalue()
        self.assertNotIn(LONG, shown + errors.getvalue())
        self.assertIn("mail_box.py:77", shown)
        self.assertIn("RecursionError", shown)
        handler.handle(logging.LogRecord("brain", logging.INFO, "x.py", 1, "the next line", (), None))
        self.assertIn("INFO the next line", output.getvalue())

    def test_a_line_that_cannot_be_put_together_does_not_print_its_parts_raw(self):
        handler, output = self.handler_and_output()
        record = logging.LogRecord("brain", logging.INFO, "/srv/ai/brain/notify.py", 12, "sent %d", (f"token={LONG}",), None)
        with unittest.mock.patch.object(sys, "stderr", io.StringIO()) as errors:
            handler.handle(record)
        self.assertNotIn(LONG, output.getvalue() + errors.getvalue())
        self.assertIn("notify.py:12", output.getvalue())

    def test_an_argument_whose_text_fails_does_not_stop_the_caller(self):
        class Broken:
            def __str__(self):
                raise OSError(f"token={LONG}")
        handler, output = self.handler_and_output()
        with unittest.mock.patch.object(sys, "stderr", io.StringIO()) as errors:
            handler.handle(logging.LogRecord("brain", logging.INFO, "a.py", 3, "%s", (Broken(),), None))
        self.assertNotIn(LONG, output.getvalue() + errors.getvalue())
        self.assertIn("a.py:3", output.getvalue())


GUARDED = """
import logging, sys, threading
sys.path.insert(0, sys.argv[1])
import secret_scrub
secret = sys.argv[2]
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
secret_scrub.guard_logging()
secret_scrub.guard_output()
"""


class WholeProcess(unittest.TestCase):
    def ran(self, body: str, **environment) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", GUARDED + body, MODULE_FOLDER, LONG], capture_output=True, text=True,
                              timeout=60, env={"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1", **environment})

    def assertHidden(self, done: subprocess.CompletedProcess):
        self.assertNotIn(LONG, done.stdout + done.stderr)
        self.assertIn(secret_scrub.MASK, done.stdout + done.stderr)

    def test_a_logger_with_its_own_handler_added_later_is_scrubbed(self):
        done = self.ran("""
late = logging.getLogger("late")
late.propagate = False
late.addHandler(logging.StreamHandler())
late.warning("token=%s", secret)
""")
        self.assertHidden(done)

    def test_what_is_printed_is_scrubbed(self):
        done = self.ran("""
print("Authorization: Bearer " + secret)
print("Authorization: Bearer " + secret, file=sys.stderr)
sys.stderr.write("password=")
sys.stderr.write(secret)
""")
        self.assertHidden(done)
        self.assertEqual(done.returncode, 0)
        self.assertEqual((done.stdout + done.stderr).count(secret_scrub.MASK), 3)

    def test_an_uncaught_error_is_scrubbed(self):
        self.assertHidden(self.ran("raise RuntimeError('https://bot:' + secret + '@files.example.org')"))

    def test_a_server_that_prints_its_own_traceback_is_scrubbed(self):
        done = self.ran("""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        raise RuntimeError("could not use " + self.path)
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/x?token={secret}", timeout=10)
except OSError:
    pass
server.shutdown()
server.server_close()
""")
        self.assertIn("Traceback", done.stderr)
        self.assertHidden(done)

    def test_python_warnings_are_scrubbed(self):
        self.assertHidden(self.ran("import warnings\nwarnings.warn('api_key=' + secret)"))

    def test_the_access_log_of_a_plain_server_is_scrubbed(self):
        done = self.ran("""
from http.server import BaseHTTPRequestHandler
handler = BaseHTTPRequestHandler.__new__(BaseHTTPRequestHandler)
handler.client_address = ("192.0.2.4", 1)
handler.requestline = "GET /hooks/alert?token=" + secret + " HTTP/1.1"
handler.log_request(200)
""")
        self.assertHidden(done)
        self.assertIn("GET /hooks/alert", done.stderr)

    def test_progress_without_a_line_end_still_comes_out(self):
        done = self.ran("sys.stderr.write('half a line')\nsys.stderr.flush()\nsys.stderr.write(' and the rest\\n')")
        self.assertEqual(done.stderr, "half a line and the rest\n")


class TheBrainsOwnLog(unittest.TestCase):
    def test_the_brain_and_its_helpers_guard_their_log_and_their_output(self):
        root = Path(__file__).resolve().parents[2]
        for name in ("brain/brain.py", "hub/tool_hub.py", "doclib/server.py", "doclib/refresh.py"):
            with self.subTest(file=name):
                source = (root / name).read_text()
                self.assertIn("secret_scrub.guard_logging()", source)
                self.assertIn("secret_scrub.guard_output()", source)

    def test_every_line_of_the_outbound_log_is_scrubbed_like_the_rest(self):
        record = logging.LogRecord("brain.outbound", logging.INFO, "x.py", 1, "%s", (json.dumps({"token": LONG}),), None)
        self.assertNotIn(LONG, secret_scrub.ScrubbingFormatter(logging.Formatter("%(message)s")).format(record))


if __name__ == "__main__":
    unittest.main()
