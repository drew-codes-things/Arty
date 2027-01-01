import base64
import io
import json
import logging
import re
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import Server  # noqa: E402

import agent_loop  # noqa: E402
import app_settings  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import calendar_feed  # noqa: E402
import connections  # noqa: E402
import held_actions  # noqa: E402
import jobs  # noqa: E402
import later_queue  # noqa: E402
import lectures  # noqa: E402
import machine_speed  # noqa: E402
import main_calls  # noqa: E402
import native_calls  # noqa: E402
import open_page  # noqa: E402
import reading_tools  # noqa: E402
import scheduler  # noqa: E402
import secret_scrub  # noqa: E402
from api_support import ApiError  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

LOADED_KEY = "made-up-loaded-key-4f9a2c71e0"
SETTINGS_PASSWORD = "made-up-settings-pass-8812ab"
SHAPED_KEY = "sk-madeupmadeupmadeup0123456789"
BEARER_TOKEN = "madeUpBearer0123456789abcdef"
URL_PASSWORD = "madeUpUrlPass77"
CARRIED = (f"upstream said Authorization: Bearer {BEARER_TOKEN} for https://bot:{URL_PASSWORD}@api.example.org/v1"
           f"?api_key=madeUpQuery99 using {SHAPED_KEY} and {LOADED_KEY}")
EVERY_SECRET = (LOADED_KEY, SHAPED_KEY, BEARER_TOKEN, URL_PASSWORD, "madeUpQuery99")
ORDINARY = (
    "The token limit was reached", "max_tokens=512", "password reset link sent", "Bearer of bad news",
    "Basic authentication failed", '{"key": "Return", "max_tokens": 5}', "https://example.org/path?page=2",
    "the Authorization header is missing", "ValueError: invalid literal for int() with base 10: 'abc'",
    "password: reset link sent", "Error: invalid token: expired", "the session cookie was cleared",
    "authorization is required", "the secret: well-kept", "Bearer: the one who carries it", "max_tokens: 512",
    "see https://example.org/a.b-c+d and git+ssh://host/repo",
)
SCRUB_SECONDS = 1.0
ADVERSARIAL_BYTES = 64 * 1024
ADVERSARIAL_UNITS = ("eyJ-", "token:", "a_token:", "-----BEGIN PRIVATE KEY-----", '"token": "x', "bearer a", "Bearer: aB",
                     "cookie a=b ", "a://b:", "x://", "a_", '"a_', "token=", "secret: '")
PATTERN_SECONDS = 0.2
PATTERN_SIZES = (10_000, 100_000)
AWKWARD_KINDS = (*ADVERSARIAL_UNITS, "\\", '\\"', "\\\\'", '\\"token\\":', '\\"token\\": \\"x', "a", "A", "0", "aA0", "a-", "-", "--", "--a-", "--token ",
                 "-u ", "-u a:", " ", "\t", "\r", "\n", '"', "'", '"token"', '"token" , ', "'token', 'x", "token='", "password: ", "password is ", "basic aB",
                 "authorization:", "http://a:b", "@", "a@", "a@a.", "a@a-", ".", "1.", "1:", "::", "%", "%3D", "%20", "%3Dtoken", "/", "/shared/", "/arty-files/a",
                 "/bot1", "/services/T", "/private-a", "eyJaaaaaaaa.", "M.", "123456:", "sk-", "cfast_", "PVEAPIToken=", "--token=", "SG.", "tskey-a", "-----BEGIN ", "-----END ", "+", "=", ";", ",", "?a=",
                 "!", ")", "]", "\u00e9", "\u00a0", "aA0\n", "private-", "x-")
OPENINGS = {"PROSE_SECRET": "password: ", "QUOTED_FIELD": '"token": "', "COLON_FIELD": "token: '", "URL_PASSWORD": "a://", "AUTH_SCHEME": "bearer ",
            "HEADER_VALUE": "cookie", "ASSIGNED_FIELD": "token=", "OPTION_VALUE": "--token ", "ESCAPED_QUOTED_FIELD": '\\"token\\": '}
USED_FROM_THE_START = {"WHOLE_WORDS": "match", "LOWER_THEN_UPPER": "match", "HOST_NAME": "fullmatch", "SECRET_NAME": "search", "KEY_LINE": "fullmatch",
                       "KEY_START": "search", "KEY_END": "search", "STANDS_FOR_A_VALUE": "match", "CALLS_OR_LOOKS_UP": "match",
                       "DOTTED_NAME": "fullmatch", "FILE_NAME": "fullmatch", "TYPE_WITH_DIGITS": "fullmatch", "KEY_HEADER_STARTING": "fullmatch"}
KEY_LINES = ("MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7madeup0123456", "bWFkZXVwa2V5Ym9keQ0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJ", "c2hvcnQ=")


class Remembered(unittest.TestCase):
    def setUp(self):
        secret_scrub.forget_all()
        secret_scrub.remember_environment({"BRAIN_API_KEY": LOADED_KEY, "SSH_AUTH_SOCK": "/run/user/agent.sock",
                                           "SHORT_TOKEN": "abc", "HOME": "/home/someone"})
        self.addCleanup(secret_scrub.forget_all)

    def assertHidden(self, text):
        for secret in EVERY_SECRET:
            self.assertNotIn(secret, text)
        self.assertIn(secret_scrub.MASK, text)


class Shapes(Remembered):
    def test_known_values_and_common_token_shapes_are_masked(self):
        cases = {
            CARRIED: None,
            "Cookie: session=madeUpCookie1; theme=dark": "madeUpCookie1",
            "Set-Cookie: sid=31d4d96e407aad42; Path=/": "31d4d96e407aad42",
            "{'Authorization': 'Bearer madeUp0123456789', 'Accept': 'json'}": "madeUp0123456789",
            'json {"access_token": "ya29.madeUpAccess", "expires_in": 3599}': "ya29.madeUpAccess",
            "client_secret='s3cr3tvalue'": "s3cr3tvalue",
            "fetching https://ghp_madeupmadeupmadeupmadeup0123456789@github.com/x": "ghp_madeup",
            "X-Drive-Proxy-Secret: madeUpProxy42": "madeUpProxy42",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.madeUpSignature0123": "madeUpSignature0123",
            "device arty_dev_madeUpDeviceKey123456 refused": "madeUpDeviceKey123456",
            "device arty_home_madeUpHomeKey1234567 refused": "madeUpHomeKey1234567",
        }
        for text, secret in cases.items():
            masked = secret_scrub.scrubbed(text)
            self.assertIn(secret_scrub.MASK, masked, text)
            if secret:
                self.assertNotIn(secret, masked, text)
        self.assertHidden(secret_scrub.scrubbed(CARRIED))

    def test_ordinary_text_is_left_alone(self):
        for text in ORDINARY:
            self.assertEqual(secret_scrub.scrubbed(text), text)

    def test_only_secret_named_long_values_are_remembered(self):
        self.assertEqual(secret_scrub.scrubbed("/run/user/agent.sock abc /home/someone"),
                         "/run/user/agent.sock abc /home/someone")
        self.assertEqual(secret_scrub.scrubbed(f"x {LOADED_KEY} y"), f"x {secret_scrub.MASK} y")

    def test_a_url_encoded_copy_of_a_known_value_is_masked(self):
        secret_scrub.remember("made+up/key=value0123")
        self.assertNotIn("made%2Bup%2Fkey%3Dvalue0123", secret_scrub.scrubbed("q=made%2Bup%2Fkey%3Dvalue0123"))

    def test_a_private_key_cut_off_before_its_end_is_masked(self):
        cut = "sent -----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ cut here"
        self.assertEqual(secret_scrub.scrubbed(cut), f"sent {secret_scrub.MASK}")
        whole = "a -----BEGIN RSA PRIVATE KEY-----\nMIIEmadeup\n-----END RSA PRIVATE KEY----- b"
        self.assertEqual(secret_scrub.scrubbed(whole), f"a {secret_scrub.MASK} b")
        cut_then_whole = ("-----BEGIN PRIVATE KEY-----\nMIIEcutoff\n-----BEGIN EC PRIVATE KEY-----\nMHcmadeup\n"
                          "-----END EC PRIVATE KEY-----")
        self.assertEqual(secret_scrub.scrubbed(cut_then_whole), secret_scrub.MASK * 2)

    def test_more_written_forms_of_secrets_are_masked(self):
        cases = {
            "Bearer: madeUpBearer0123456789": "madeUpBearer0123456789",
            "token: 'madeup'": "madeup",
            'password: "made up words"': "made up words",
            "secret: madeUpSecret77": "madeUpSecret77",
            "api_key: madeUpCamelCaseKey": "madeUpCamelCaseKey",
            "cookie session=madeUpSession": "madeUpSession",
            "authorization=Bearer%20madeUpEncoded": "madeUpEncoded",
            "Authorization: Bearer abcdefghijKLMNOPqrstuv": "abcdefghijKLMNOPqrstuv",
            "then bearer abcdefghijKLMNOPqrstuv was refused": "abcdefghijKLMNOPqrstuv",
        }
        for text, secret in cases.items():
            with self.subTest(text=text):
                masked = secret_scrub.scrubbed(text)
                self.assertNotIn(secret, masked)
                self.assertIn(secret_scrub.MASK, masked)

    def test_an_option_with_its_value_joined_on_is_masked(self):
        for text in ("curl --token=madeUpValue1", "login --password=madeUpValue1 now", "run -token=madeUpValue1", '--api-key="madeUpValue1"',
                     "--service-password=madeUpValue1"):
            for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                shown = scrub(text)
                self.assertNotIn("madeUpValue1", shown, text)
                self.assertIn("=", shown)
        for text in ("--max-tokens=512", "--key-file=/etc/arty.key", "--tokenizer=plain", "a--b=c"):
            self.assertEqual(secret_scrub.scrubbed_for_log(text), text)

    def test_a_quoted_value_of_more_words_is_masked_whole(self):
        for text in ("login --password='two madeUpWords'", 'login --password="two madeUpWords" now', "PASSWORD='two madeUpWords'", "token=\"it's madeUpWords\""):
            for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                shown = scrub(text)
                self.assertNotIn("madeUpWords", shown, text)
                self.assertNotIn("two", shown, text)
        for text in ("login --password 'two madeUpWords'", 'login --password "two madeUpWords" now'):
            shown = secret_scrub.scrubbed_for_log(text)
            self.assertNotIn("madeUpWords", shown, text)
            self.assertNotIn("two", shown, text)

    def test_an_escaped_quote_does_not_end_a_quoted_value(self):
        for text in (r'PASSWORD="a\"b madeUpTail" next', r"PASSWORD='a\'b madeUpTail' next", r'password: "a\"b madeUpTail" next', r'PASSWORD="a\"b madeUpTail',
                     r'{"password": "a\"b madeUpTail", "x": 1} next', r'"Authorization": "a\"b madeUpTail", next', r'--token="a\\\"b madeUpTail" next'):
            for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                with self.subTest(text=text, scrub=scrub.__name__):
                    shown = scrub(text)
                    self.assertNotIn("madeUpTail", shown)
                    self.assertEqual("next" in text, "next" in shown)
        for text in (r'--password "a\"b madeUpTail" next', r'("password", "a\"b madeUpTail") next'):
            shown = secret_scrub.scrubbed_for_log(text)
            self.assertNotIn("madeUpTail", shown)
            self.assertIn("next", shown)

    def test_an_escaped_backslash_does_not_keep_a_quoted_value_open(self):
        self.assertEqual(secret_scrub.scrubbed(r'PASSWORD="madeUp\\" and "ordinary words"'), 'PASSWORD="[hidden]" and "ordinary words"')

    def test_a_quoted_value_that_is_never_closed_is_masked_to_the_end_of_the_line(self):
        for value in ('ab cd madeUpTail', r'ab\"cd madeUpTail', "ab 'cd madeUpTail", "ab cd madeUpTail\\", "ab " * 400 + "madeUpTail"):
            for start in ('password: "', '{"password": "', 'PASSWORD="'):
                for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                    with self.subTest(start=start, value=value[-24:], scrub=scrub.__name__):
                        self.assertEqual(scrub(f"{start}{value}\nnext line"), f"{start}[hidden]\nnext line")
            for start in ('("password", "', *(() if '\\"' in value else (r'{\"password\": \"',))):
                with self.subTest(start=start, value=value[-24:]):
                    self.assertEqual(secret_scrub.scrubbed_for_log(f"{start}{value}\nnext line"), f"{start}[hidden]\nnext line")

    def test_a_long_or_escaped_quoted_value_is_masked_up_to_its_own_end(self):
        for value in (r'ab\"cd madeUpTail', r"ab cd madeUpTail\\", "ab " * 400 + "madeUpTail", "ab\rcd madeUpTail"):
            for start in ('password: "', '{"password": "', 'PASSWORD="'):
                for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                    with self.subTest(start=start, value=value[-24:], scrub=scrub.__name__):
                        self.assertEqual(scrub(f'{start}{value}", "x": 1'), f'{start}[hidden]", "x": 1')
        for value in (r'ab\\\"cd madeUpTail', "ab'cd madeUpTail", "ab " * 400 + "madeUpTail"):
            with self.subTest(value=value[-24:]):
                self.assertEqual(secret_scrub.scrubbed_for_log(rf'{{\"password\": \"{value}\", \"x\": 1}}'), r'{\"password\": \"[hidden]\", \"x\": 1}')

    def test_an_empty_quoted_value_hides_nothing_after_it(self):
        for text in ('{"password": "", "x": "ordinary words"}', 'password: "" and ordinary words'):
            self.assertEqual(secret_scrub.scrubbed_for_log(text), text)

    def test_a_tunnel_token_without_any_name_beside_it_is_masked(self):
        for size in (60, 61, 62):
            token = base64.b64encode(f'{{"a":"{"0f" * 16}","t":"{"m" * size}"}}'.encode()).decode()
            for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                self.assertEqual(scrub(f"started with {token} today"), "started with [hidden] today")
                self.assertEqual(scrub(token.rstrip("=")), "[hidden]")

    def test_service_tokens_with_a_shape_of_their_own_are_masked(self):
        cloud, uuid = "cfast_" + "madeUp0123456789" * 3, "0a1b2c3d-1111-2222-3333-444455556666"
        for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
            self.assertEqual(scrub(f"signed in with {cloud} today"), "signed in with [hidden] today")
            for text in (f"sent PVEAPIToken=arty@pve!made-up={uuid} to it", f"-H 'PVEAPIToken=arty@pve!made-up={uuid}'",
                         f"Authorization: PVEAPIToken=arty@pve!made-up={uuid}"):
                self.assertNotIn(uuid, scrub(text), text)
        for ending in ("made-Up-0123456789-made-Up", "made_Up_0123456789_made_Up"):
            for scrub in (secret_scrub.scrubbed, secret_scrub.scrubbed_for_log):
                self.assertEqual(scrub(f"signed in with cfast_{ending} today"), "signed in with [hidden] today")
        self.assertEqual(secret_scrub.scrubbed("cfast_mode is on"), "cfast_mode is on")

    def test_the_end_of_a_key_on_the_line_of_its_last_part_is_masked_and_the_rest_is_kept(self):
        out = io.StringIO()
        guarded = secret_scrub.ScrubbedOutput(out)
        guarded.write(f"-----BEGIN PRIVATE KEY-----\n{KEY_LINES[0]}\nbWFkZXVwbGFzdA==-----END PRIVATE KEY----- and then this\nordinary\n")
        self.assertEqual(out.getvalue().splitlines()[-2:], ["[hidden] and then this", "ordinary"])
        self.assertNotIn("bWFkZXVwbGFzdA", out.getvalue())

    def test_a_value_with_spaces_is_remembered_with_and_without_them(self):
        secret_scrub.remember_named({"GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"})
        self.assertEqual(secret_scrub.scrubbed("login abcd efgh ijkl mnop"), f"login {secret_scrub.MASK}")
        self.assertEqual(secret_scrub.scrubbed("login abcdefghijklmnop"), f"login {secret_scrub.MASK}")

    def test_plain_words_and_host_names_are_not_remembered(self):
        plain = ("localhost", "password", "changeme", "example.org", "mail.example.com", "12345678")
        secret_scrub.remember(*plain)
        for value in plain:
            self.assertEqual(secret_scrub.scrubbed(f"x {value} y"), f"x {value} y")

    def test_a_secret_named_setting_is_remembered_even_when_it_looks_plain(self):
        plain = {"MAIL_PASSWORD": "sunshine", "OTHER_PASSWORD": "letmeinplease", "WIFI_PASS": "correcthorsebat",
                 "SHOP_SECRET": "redbanana", "LOUD_TOKEN": "ABCDEFGHIJ", "PIN_KEY": "12345678901234567890"}
        secret_scrub.remember_named(plain)
        for value in plain.values():
            with self.subTest(value=value):
                self.assertEqual(secret_scrub.scrubbed(f"x {value} y"), f"x {secret_scrub.MASK} y")

    def test_a_secret_named_setting_that_is_a_placeholder_or_address_is_not_remembered(self):
        ignored = {"A_PASSWORD": "localhost", "B_PASSWORD": "changeme", "C_TOKEN": "undefined", "D_SECRET": "xxxxxxxxxx",
                   "E_KEY": "https://calendar.example.org/private-abc", "F_KEY": "/srv/ai/key-file",
                   "G_PASSWORD": "mail.example.org", "H_PASSWORD": "Your_Password", "I_TOKEN": "short"}
        secret_scrub.remember_named(ignored)
        for value in ignored.values():
            with self.subTest(value=value):
                self.assertEqual(secret_scrub.scrubbed(f"x {value} y"), f"x {value} y")

    def test_values_not_from_secret_names_keep_the_stricter_rule(self):
        secret_scrub.remember("sunshine", "letmeinplease", "redbanana", "mail.example.org", "12345678901234567890")
        prose = ("The mail server at mail.example.org said the login failed. Check the password and try again later; "
                 "the calendar sync is fine, sunshine expected tomorrow. Error 404 for https://example.org/page?id=7. "
                 "Token budget: 4096 tokens. key: value pairs, secret: the plan, password: unchanged, Bearer of bad news, "
                 "basic idea, cookie jar, author: Sam, authorization pending, set-cookie header missing.")
        self.assertEqual(secret_scrub.scrubbed(prose), prose)

    def test_real_looking_secrets_are_remembered(self):
        kept = ("Password1", "hunter2hunter", "abcdefghijklmnopq", "s3cr3t_value")
        secret_scrub.remember(*kept)
        for value in kept:
            self.assertEqual(secret_scrub.scrubbed(f"x {value} y"), f"x {secret_scrub.MASK} y")

    def test_private_calendar_links_are_remembered(self):
        links = ("https://calendar.google.com/calendar/ical/made.up%40gmail.com/private-0a1b2c3d4e5f/basic.ics",
                 "https://calendar.google.com/calendar/ical/other%40group.calendar.google.com/private-9f8e7d6c/basic.ics")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calendar.env"
            path.write_text(f"CALENDAR_ICS_URLS={','.join(links)}\n")
            with unittest.mock.patch.object(calendar_feed, "ENV_FILE", path):
                self.assertEqual(calendar_feed._google_urls(), ",".join(links))
        for link in links:
            self.assertEqual(secret_scrub.scrubbed(f"fetching {link} failed"), f"fetching {secret_scrub.MASK} failed")

    def test_settings_files_teach_the_scrubber_their_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "apps.env"
            path.write_text(f"OWN_DRIVE_URL=https://drive.example.org\nOWN_DRIVE_PASSWORD={SETTINGS_PASSWORD}\n")
            app_settings.read_settings(path)
        self.assertEqual(secret_scrub.scrubbed(f"login with {SETTINGS_PASSWORD} failed"), f"login with {secret_scrub.MASK} failed")
        self.assertEqual(secret_scrub.scrubbed("https://drive.example.org"), "https://drive.example.org")


class Speed(unittest.TestCase):
    def setUp(self):
        self.pattern_seconds = PATTERN_SECONDS * machine_speed.times_slower()

    def assertQuick(self, text):
        started = time.perf_counter()
        secret_scrub.scrubbed(text)
        self.assertLess(time.perf_counter() - started, SCRUB_SECONDS, repr(text[:40]))

    def test_scheme_like_runs_are_scrubbed_quickly(self):
        for text in ("a." * 32000, "a+b-c." * 8000):
            with self.subTest(start=text[:6]):
                self.assertQuick(text)

    def test_many_private_key_starts_are_scrubbed_quickly(self):
        for count in (1600, 4800):
            with self.subTest(count=count):
                self.assertQuick("-----BEGIN PRIVATE KEY-----" * count)

    def test_repeated_pattern_starts_are_scrubbed_quickly(self):
        for unit in ADVERSARIAL_UNITS:
            with self.subTest(unit=unit):
                self.assertQuick((unit * (ADVERSARIAL_BYTES // len(unit) + 1))[:ADVERSARIAL_BYTES])

    def seconds(self, pattern_name, text) -> float:
        pattern = getattr(secret_scrub, pattern_name)
        way = USED_FROM_THE_START.get(pattern_name)
        run = getattr(pattern, way) if way else (lambda found: pattern.sub("", found))
        started = time.thread_time()
        run(text)
        return time.thread_time() - started

    def test_no_pattern_is_slow_on_a_long_run_of_anything(self):
        names = [name for name, value in vars(secret_scrub).items() if isinstance(value, re.Pattern)]
        self.assertGreater(len(names), 20)
        for name in names:
            for unit in AWKWARD_KINDS:
                with self.subTest(pattern=name, unit=unit):
                    for size in PATTERN_SIZES:
                        text = f"{(OPENINGS.get(name, '') + unit * (size // len(unit) + 1))[:size]}a"
                        took = self.seconds(name, text)
                        self.assertLess(took if took < self.pattern_seconds else self.seconds(name, text), self.pattern_seconds, size)

    def test_a_request_line_full_of_backslashes_does_not_hold_the_log_up(self):
        started = time.thread_time()
        secret_scrub.scrubbed_for_log("GET /" + "\\" * 32_000)
        self.assertLess(time.thread_time() - started, self.pattern_seconds)


class PrintedKeys(Remembered):
    def printed(self, text, **options) -> str:
        stream = io.StringIO()
        output = secret_scrub.ScrubbedOutput(stream)
        for line in text.splitlines():
            print(line, file=output, **options)
        return stream.getvalue()

    def key(self, start="", kind="PRIVATE KEY") -> str:
        return "".join(f"{start}{line}\n" for line in (f"-----BEGIN {kind}-----", *KEY_LINES, f"-----END {kind}-----"))

    def assertNoKey(self, text):
        for line in KEY_LINES:
            self.assertNotIn(line, text)

    def test_the_body_of_a_printed_key_is_masked(self):
        for start in ("", "    ", "> "):
            for kind in ("PRIVATE KEY", "OPENSSH PRIVATE KEY", "RSA PRIVATE KEY"):
                with self.subTest(start=start, kind=kind):
                    shown = self.printed(f"before\n{self.key(start, kind)}after\n")
                    self.assertNoKey(shown)
                    self.assertTrue(shown.startswith("before\n") and shown.endswith("\nafter\n"), shown)

    def test_a_key_printed_piece_by_piece_is_masked(self):
        self.assertNoKey(self.printed(self.key(), flush=True))
        stream = io.StringIO()
        output = secret_scrub.ScrubbedOutput(stream)
        for piece in (f"-----BEGIN PRIVATE KEY-----\n{KEY_LINES[0][:30]}", f"{KEY_LINES[0][30:]}\n{KEY_LINES[1]}\n"):
            output.write(piece)
            output.flush()
        self.assertNotIn(KEY_LINES[0][:30], stream.getvalue())
        self.assertNotIn(KEY_LINES[0][30:], stream.getvalue())
        self.assertNotIn(KEY_LINES[1], stream.getvalue())

    def test_a_key_with_headers_and_no_end_is_masked_until_ordinary_text(self):
        cut = f"-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00FF\n\n{KEY_LINES[2]}\nworker 3 restarted\nnext\n"
        shown = self.printed(cut)
        self.assertNotIn(KEY_LINES[2], shown)
        self.assertTrue(shown.endswith("worker 3 restarted\nnext\n"), shown)

    def test_a_line_that_only_mentions_a_key_hides_nothing_after_it(self):
        self.assertEqual(self.printed("expected a -----BEGIN PRIVATE KEY----- header\ndone\n"), f"expected a {secret_scrub.MASK}\ndone\n")

    def test_a_body_line_without_its_start_is_masked_in_a_log(self):
        self.assertEqual(secret_scrub.scrubbed_for_log(f"INFO {KEY_LINES[1]}"), f"INFO {secret_scrub.MASK}")
        checksum = "0123456789abcdef" * 4
        self.assertEqual(secret_scrub.scrubbed_for_log(f"sha256 {checksum}"), f"sha256 {checksum}")

    def test_the_mark_at_the_end_of_a_said_password_stays(self):
        for text, shown in (("passphrase: madeup77.", "passphrase: [hidden]."), ("the password is madeup77!)", "the password is [hidden]!)"),
                            ("password is ...", "password is [hidden].."), ("passcode: a.b, then", "passcode: [hidden], then")):
            self.assertEqual(secret_scrub.scrubbed_with_said_passwords(text), shown)


class LoggedByAnyHandler(Remembered):
    def test_a_handler_added_after_the_guard_is_scrubbed_too(self):
        earlier, streams = logging.Handler.format, (sys.stdout, sys.stderr)
        try:
            secret_scrub.guard_output()
            stream = io.StringIO()
            logger = logging.Logger("later")
            logger.addHandler(logging.StreamHandler(stream))
            logger.error(CARRIED)
        finally:
            logging.Handler.format = earlier
            sys.stdout, sys.stderr = streams
        self.assertHidden(stream.getvalue())

    def test_two_threads_never_mix_half_lines(self):
        class Slow(io.StringIO):
            def write(self, text):
                time.sleep(0.0005)
                return super().write(text)

        stream = Slow()
        output = secret_scrub.ScrubbedOutput(stream)
        earlier = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        self.addCleanup(sys.setswitchinterval, earlier)

        def speak(name):
            for _ in range(200):
                output.write(name * 40)
                output.write("\n")

        with unittest.mock.patch.object(output, "checked", side_effect=lambda text: (time.sleep(0.0002), text)[1]):
            speakers = [threading.Thread(target=speak, args=(name,)) for name in "ab"]
            for speaker in speakers:
                speaker.start()
            for speaker in speakers:
                speaker.join()
        self.assertEqual(len(stream.getvalue().replace("\n", "")), 2 * 200 * 40)


class Logs(Remembered):
    def logged(self, write) -> str:
        stream = io.StringIO()
        logger = logging.Logger("scrub-test")
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(handler)
        secret_scrub.scrub_log_handlers(logger)
        write(logger)
        return stream.getvalue()

    def test_a_logged_traceback_is_masked(self):
        def write(logger):
            try:
                raise RuntimeError(CARRIED)
            except RuntimeError:
                logger.exception("call failed for %s", LOADED_KEY)
        text = self.logged(write)
        self.assertIn("Traceback", text)
        self.assertHidden(text)

    def test_the_brain_log_handlers_scrub(self):
        handlers = logging.getLogger().handlers
        self.assertTrue(handlers)
        self.assertTrue(all(isinstance(handler.formatter, secret_scrub.ScrubbingFormatter) for handler in handlers))

    def test_an_uncaught_thread_error_is_logged_masked(self):
        def fail():
            raise ValueError(CARRIED)
        with self.assertLogs("uncaught", level="CRITICAL") as caught, \
                unittest.mock.patch.object(threading, "excepthook", secret_scrub.log_uncaught_in_thread):
            worker = threading.Thread(target=fail, name="scrub-test")
            worker.start()
            worker.join()
        record = caught.records[0]
        formatted = secret_scrub.ScrubbingFormatter(logging.Formatter()).format(record)
        self.assertIn("Traceback", formatted)
        self.assertHidden(formatted)

    def test_the_brain_takes_over_uncaught_tracebacks(self):
        self.assertIs(sys.excepthook, secret_scrub.log_uncaught)
        self.assertIs(threading.excepthook, secret_scrub.log_uncaught_in_thread)

    def test_a_request_that_blows_up_the_server_is_logged_through_the_scrubber(self):
        server = brain.BrainServer(("127.0.0.1", 0), brain.Handler, bind_and_activate=False)
        try:
            raise RuntimeError(CARRIED)
        except RuntimeError:
            with self.assertLogs("brain", level="ERROR") as caught:
                server.handle_error(None, ("192.0.2.4", 5000))
        self.assertHidden(secret_scrub.ScrubbingFormatter(logging.Formatter()).format(caught.records[0]))


class ToolErrors(Remembered):
    def test_a_hub_error_body_is_masked_before_the_model_sees_it(self):
        failure = urllib.error.HTTPError("http://hub/x", 500, "boom", {}, io.BytesIO(CARRIED.encode()))
        with unittest.mock.patch.dict(connections.hub.routes, {"made_up_tool": "http://hub/made/up"}), \
                unittest.mock.patch.object(connections, "http_json", side_effect=failure):
            result = connections.hub.call("made_up_tool", {})
        self.assertTrue(connections.is_tool_failure(result))
        self.assertHidden(result)

    def test_a_long_hub_error_is_masked_before_it_is_cut(self):
        body = "x" * 470 + " token ghp_" + "A" * 36
        failure = urllib.error.HTTPError("http://hub/x", 500, "boom", {}, io.BytesIO(body.encode()))
        with unittest.mock.patch.dict(connections.hub.routes, {"made_up_tool": "http://hub/made/up"}), \
                unittest.mock.patch.object(connections, "http_json", side_effect=failure):
            result = connections.hub.call("made_up_tool", {})
        self.assertNotIn("ghp_", result)
        self.assertTrue(result.endswith(secret_scrub.MASK))

    def ran_through_the_agent_loop(self, carried) -> str:
        turn = unittest.mock.Mock(config={"model": "m"}, tool_log=[], recent_tools=(), split=None, run=unittest.mock.Mock(looked_up=None),
                                  context={}, messages=[], all_tools=[], state={"typed": []}, calls_made=agent_loop.repeated_calls.CallsMade())
        turn.run.client = "made-up-client"
        turn.run.client_tools = None
        recorded = unittest.mock.Mock()
        with unittest.mock.patch.object(agent_loop, "was_offered", return_value=True), \
                unittest.mock.patch.object(agent_loop, "end_if_the_user_stopped"), \
                unittest.mock.patch.object(agent_loop.pc_turn, "steps", unittest.mock.Mock(**{"earlier.return_value": None})), \
                unittest.mock.patch.object(agent_loop.turn_records, "records"), \
                unittest.mock.patch.object(agent_loop, "carried_out", side_effect=lambda *_: (carried(), None)), \
                unittest.mock.patch.object(agent_loop, "record_tool_result", recorded):
            self.assertIsNone(agent_loop.run_tool_call(turn, {"function": {"name": "read_attached_file", "arguments": "{}"}}, []))
        return recorded.call_args.args[3]

    def test_a_failed_tool_result_is_masked_before_the_model_sees_it(self):
        failure = urllib.error.URLError(f"open failed for http://x/?k {LOADED_KEY}")
        with unittest.mock.patch.object(reading_tools, "stored_file", side_effect=failure):
            result = self.ran_through_the_agent_loop(lambda: reading_tools.read_attached_file({"file_id": "1"}))
        self.assertTrue(result.startswith("Couldn't read it"))
        self.assertHidden(result)

    def test_a_tool_result_that_worked_is_not_touched(self):
        page = "set api_key=YOUR_KEY in the file, then send Authorization: Bearer abc123def456 with token: 'demo'"
        self.assertEqual(self.ran_through_the_agent_loop(lambda: page), page)

    def test_a_remembered_value_never_reaches_the_model(self):
        said = (f"The picture search isn't working right now: {LOADED_KEY}", f"Nothing was changed: {LOADED_KEY}.",
                f"gemma didn't answer: {LOADED_KEY}", f"Refused: http://x: {LOADED_KEY}.",
                f"Here is the file you asked for, it mentions {LOADED_KEY} once")
        for text in said:
            with self.subTest(text=text):
                self.assertEqual(self.ran_through_the_agent_loop(lambda: text), text.replace(LOADED_KEY, secret_scrub.MASK))

    def test_an_engine_error_is_masked(self):
        def engine_failure(message):
            body = json.dumps({"error": message}).encode()
            return urllib.error.HTTPError("http://engine/api/chat", 500, "boom", {}, io.BytesIO(body))
        for label, error in (("engine answer", engine_failure(CARRIED)), ("stream error", RuntimeError(CARRIED))):
            with self.subTest(path="engine_error_text", error=label):
                self.assertHidden(agent_loop.engine_error_text(error))
        short = f"stopped: {LOADED_KEY}"
        for label, error in (("engine answer", engine_failure(short)), ("stream error", RuntimeError(short))):
            with self.subTest(path="reason_of", error=label):
                self.assertNotIn(LOADED_KEY, main_calls.reason_of(error))

    def test_an_unreachable_hub_error_is_masked(self):
        failure = urllib.error.URLError(CARRIED)
        with unittest.mock.patch.dict(connections.hub.routes, {"made_up_tool": "http://hub/made/up"}), \
                unittest.mock.patch.object(connections, "http_json", side_effect=failure):
            result = connections.hub.call("made_up_tool", {})
        self.assertTrue(result.startswith(connections.TOOL_UNAVAILABLE))
        self.assertHidden(result)

    def test_a_native_tool_error_is_masked(self):
        with unittest.mock.patch.object(native_calls, "run_native", side_effect=ValueError(CARRIED)), \
                self.assertLogs("brain", level="WARNING"):
            result, waiting = native_calls.run_native_safely("made_up_tool", {}, {}, False, None)
        self.assertIsNone(waiting)
        self.assertTrue(result.startswith("tool error"))
        self.assertHidden(result)

    def test_a_held_action_that_fails_is_masked(self):
        with tempfile.TemporaryDirectory() as folder:
            holding = held_actions.Holding(Path(folder) / "held.json", start=lambda run, name: None)
            held = holding.hold("made_up_tool", "send", "made up", unittest.mock.Mock(side_effect=RuntimeError(CARRIED)), 0)
            with unittest.mock.patch.object(held_actions.notify, "send") as sent, self.assertLogs(level="ERROR"):
                holding.run_now(held)
        self.assertEqual(held.state, held_actions.FAILED)
        self.assertHidden(held.result)
        self.assertHidden(sent.call_args.args[1])


class ApprovedCalls(Remembered):
    def test_an_approved_call_result_is_scrubbed(self):
        cases = {"native": (f"Nothing was changed: {LOADED_KEY}.", f"Nothing was changed: {secret_scrub.MASK}."),
                 "failed": (f"tool error: {CARRIED}", None)}
        for label, (said, expected) in cases.items():
            with self.subTest(case=label), \
                    unittest.mock.patch.object(background_tasks, "run_native_safely", return_value=(said, None)), \
                    unittest.mock.patch.dict(background_tasks.NATIVE_TOOLS, {"made_up_tool": {}}), \
                    unittest.mock.patch.object(background_tasks.connections, "load_config", return_value={}):
                result = background_tasks.run_approved_call({"name": "made_up_tool"})
                self.assertNotIn(LOADED_KEY, result)
                if expected:
                    self.assertEqual(result, expected)
                else:
                    self.assertHidden(result)

    def test_approved_calls_report_scrubbed_results(self):
        said = f"Sent. Receipt mentions {LOADED_KEY}"
        state = {"messages": []}
        with unittest.mock.patch.object(background_tasks, "held_kinds", return_value=False), \
                unittest.mock.patch.object(background_tasks, "approved_call_result", return_value=said):
            background_tasks.run_approved_calls(state, [{"name": "made_up_tool"}], "", lambda kept: None)
            in_order = background_tasks.run_in_order([{"name": "made_up_tool"}], background_tasks.Job({"messages": []}))
        self.assertNotIn(LOADED_KEY, state["messages"][0]["content"])
        self.assertNotIn(LOADED_KEY, in_order)
        self.assertIn(secret_scrub.MASK, in_order)

    def test_a_held_action_result_is_scrubbed(self):
        with tempfile.TemporaryDirectory() as folder:
            holding = held_actions.Holding(Path(folder) / "held.json", start=lambda run, name: None)
            held = holding.hold("made_up_tool", "send", "made up", lambda: f"Sent, the server echoed {LOADED_KEY}", 0)
            holding.run_now(held)
        self.assertEqual(held.state, held_actions.DONE)
        self.assertEqual(held.result, f"Sent, the server echoed {secret_scrub.MASK}")


class Producers(Remembered):
    def hub_answers(self, answer=None):
        said = answer if answer is not None else f"Done. The page says {LOADED_KEY} at the top."
        routes = {name: "http://hub/made/up" for name in ("made_up_tool", open_page.PAGE_READER, "research__web_search",
                                                         "workspace__gmail_unread")}
        return (unittest.mock.patch.dict(connections.hub.routes, routes),
                unittest.mock.patch.object(connections, "http_json", return_value=said))

    def test_scrubbing_a_result_twice_changes_nothing(self):
        for text in (f"tool error: {CARRIED}", f"Done. {LOADED_KEY} and api_key=YOUR_KEY", "Couldn't read it: token: 'x'"):
            with self.subTest(text=text[:20]):
                once = held_actions.scrubbed_result(text)
                self.assertEqual(held_actions.scrubbed_result(once), once)

    def test_a_hub_result_and_its_listeners_are_scrubbed(self):
        heard = []
        routes, answer = self.hub_answers()
        with routes, answer, unittest.mock.patch.object(connections, "call_listeners", [lambda *told: heard.append(told[2])]):
            result = connections.hub.call("made_up_tool", {})
        self.assertEqual(result, f"Done. The page says {secret_scrub.MASK} at the top.")
        self.assertEqual(heard, [result])

    def test_a_native_result_is_scrubbed(self):
        with unittest.mock.patch.object(native_calls, "recall", return_value=f"You said {LOADED_KEY} last week"):
            result, _ = native_calls.run_native("recall_conversations", {"query": "key"}, {}, False, None)
        self.assertEqual(result, f"You said {secret_scrub.MASK} last week")

    def test_lookups_before_the_turn_are_scrubbed(self):
        config = {"lookups": [{"tool": "weather", "pattern": "rain"}, {"tool": "workspace__gmail_unread", "pattern": "emails?"}]}
        routes, answer = self.hub_answers(f"1 new email: your code is {LOADED_KEY}")
        with routes, answer, unittest.mock.patch.object(native_calls, "weather_for", return_value=f"Dry, 14C. {LOADED_KEY}"), \
                unittest.mock.patch.object(native_calls.weather, "not_a_home_forecast", return_value=False):
            used, notes, _, _ = native_calls.look_up_first(config, "will it rain, and any new emails?")
        self.assertEqual(used, ["weather", "workspace__gmail_unread"])
        self.assertNotIn(LOADED_KEY, notes)
        self.assertIn(secret_scrub.MASK, notes)

    def test_a_job_tool_result_is_scrubbed(self):
        routes, answer = self.hub_answers()
        with routes, answer:
            self.assertNotIn(LOADED_KEY, scheduler.job_tool_call("made_up_tool", {}))

    def test_the_page_reader_result_is_scrubbed(self):
        routes, answer = self.hub_answers()
        with routes, answer, unittest.mock.patch.object(agent_loop.policy, "page_unknown", return_value=True), \
                unittest.mock.patch.object(agent_loop.policy, "remember_tool_result") as remembered:
            agent_loop.know_the_page("workspace__browser_click", {})
        self.assertNotIn(LOADED_KEY, remembered.call_args.args[2])

    def test_a_search_run_for_the_model_is_scrubbed(self):
        turn = unittest.mock.Mock(tool_log=[], last_request="what is new", asked="what is new", config={"model": "home:14b"}, run=agent_loop.AgentRun(),
                                  context={}, rules={})
        routes, answer = self.hub_answers()
        with routes, answer, unittest.mock.patch.object(agent_loop.policy, "remember_tool_result") as remembered, \
                unittest.mock.patch.object(agent_loop, "send_back") as sent:
            agent_loop.search_for_the_model(turn, "Should I search?")
        self.assertNotIn(LOADED_KEY, remembered.call_args.args[2])
        self.assertNotIn(LOADED_KEY, sent.call_args.args[2])


class AppFacingErrors(Remembered):
    def test_a_failed_background_task_is_stored_and_sent_masked(self):
        with unittest.mock.patch.object(background_tasks.store, "update_task") as stored, \
                unittest.mock.patch.object(background_tasks.notify, "send") as sent:
            background_tasks.fail_task({"id": 7, "title": "made up"}, RuntimeError(CARRIED))
        self.assertHidden(stored.call_args.kwargs["result"])
        self.assertHidden(sent.call_args.args[1])

    def test_an_approved_call_that_fails_reports_masked(self):
        state = {"messages": []}
        with unittest.mock.patch.object(background_tasks, "held_kinds", return_value=False), \
                unittest.mock.patch.object(background_tasks, "run_approved_call", side_effect=RuntimeError(CARRIED)), \
                self.assertLogs(level="ERROR"):
            background_tasks.run_approved_calls(state, [{"name": "made_up_tool"}], "", lambda kept: None)
        self.assertHidden(state["messages"][0]["content"])
        with unittest.mock.patch.object(background_tasks, "run_approved_call", side_effect=RuntimeError(CARRIED)), \
                self.assertLogs(level="ERROR"):
            self.assertHidden(background_tasks.run_in_order([{"name": "made_up_tool"}], background_tasks.Job({"messages": []})))

    def test_a_failed_job_reason_is_masked(self):
        schedule = {"id": 9, "title": "made up"}
        job = {"kind": "made_up_kind", "spec": {}, "state": {}}
        with unittest.mock.patch.object(jobs, "job_of", return_value=job), \
                unittest.mock.patch.object(jobs, "is_stale", return_value=False), \
                unittest.mock.patch.object(jobs.store, "get_schedule", return_value=schedule), \
                unittest.mock.patch.dict(jobs.HANDLERS, {"made_up_kind": unittest.mock.Mock(side_effect=jobs.JobFailed(CARRIED))}), \
                unittest.mock.patch.object(jobs, "restricted", return_value=None), \
                unittest.mock.patch.object(jobs, "save_state"), \
                unittest.mock.patch.object(jobs, "record_failure", return_value=False) as recorded:
            jobs.run(schedule, unittest.mock.Mock(), None)
        self.assertHidden(recorded.call_args.args[2])

    def test_a_failed_queued_answer_is_stored_masked(self):
        item = {"id": 3, "message": "what is new", "context": "[]", "created": 0}
        with unittest.mock.patch.object(later_queue, "needs_doing", return_value=False), \
                unittest.mock.patch.object(later_queue.engine_guard, "run_background", side_effect=RuntimeError(CARRIED)), \
                unittest.mock.patch.object(later_queue, "finish") as finished, \
                unittest.mock.patch.object(later_queue.notify, "send"), self.assertLogs(level="ERROR"):
            self.assertEqual(later_queue.answer_one(item, None), later_queue.FAILED)
        self.assertHidden(finished.call_args.args[2])

    def test_a_failed_briefing_is_sent_masked(self):
        sent = unittest.mock.Mock()
        with unittest.mock.patch.dict(connections.hub.routes, {"made_up_tool": "http://hub/made/up"}), \
                unittest.mock.patch.object(scheduler.briefing, "build", side_effect=RuntimeError(CARRIED)), \
                unittest.mock.patch.object(scheduler.connections, "load_config", return_value={}), \
                self.assertLogs(level="ERROR"):
            scheduler.build_and_send_briefing("Morning", "morning", sent)
        self.assertHidden(sent.call_args.args[1])

    def test_a_failed_lecture_is_saved_masked(self):
        saved = {}
        stop = RuntimeError("stop the worker")

        def save(lecture_id, **outcome):
            saved.update(outcome)

        def announce(title, message, category=None):
            raise stop
        with unittest.mock.patch.object(lectures.engine_guard, "manual_rpc_busy", return_value=False), \
                unittest.mock.patch.object(lectures, "next_queued", return_value={"id": 5, "title": "made up"}), \
                unittest.mock.patch.object(lectures, "process", side_effect=RuntimeError(CARRIED)), \
                unittest.mock.patch.object(lectures, "_update", side_effect=save), self.assertLogs(level="ERROR"):
            with self.assertRaises(RuntimeError):
                lectures.worker(None, announce)
        self.assertHidden(saved["error"])


class HttpErrors(Server):
    def setUp(self):
        super().setUp()
        secret_scrub.forget_all()
        secret_scrub.remember(LOADED_KEY)
        self.addCleanup(secret_scrub.forget_all)

    def test_an_error_body_is_masked(self):
        with unittest.mock.patch.object(brain.Handler, "dispatch_get", side_effect=ApiError(400, CARRIED)):
            status, body = self.request("GET", "/v1/tasks")
        self.assertEqual(status, 400)
        message = json.loads(body)["error"]["message"]
        for secret in EVERY_SECRET:
            self.assertNotIn(secret, message)

    def test_a_bad_query_number_is_masked(self):
        with unittest.mock.patch.object(brain.Handler, "dispatch_get", side_effect=ValueError(CARRIED)):
            status, body = self.request("GET", "/v1/tasks")
        self.assertEqual(status, 400)
        self.assertNotIn(LOADED_KEY.encode(), body)
        self.assertNotIn(SHAPED_KEY.encode(), body)

    def test_an_owner_tool_call_result_is_scrubbed(self):
        with unittest.mock.patch.object(native_calls, "recall", return_value=f"You said {LOADED_KEY}"), \
                unittest.mock.patch.object(connections, "load_config", return_value={}):
            status, body = self.request("POST", "/v1/tools/recall_conversations", {"arguments": {"query": "key"}})
        self.assertEqual(status, 200)
        self.assertNotIn(LOADED_KEY.encode(), body)
        with unittest.mock.patch.dict(connections.hub.routes, {"made_up_tool": "http://hub/made/up"}), \
                unittest.mock.patch.object(connections.hub, "refresh"), \
                unittest.mock.patch.object(brain.policy, "approval_reason", return_value=None), \
                unittest.mock.patch.object(connections, "load_config", return_value={}), \
                unittest.mock.patch.object(connections, "http_json", return_value=f"Done with {LOADED_KEY}"):
            status, body = self.request("POST", "/v1/tools/made_up_tool", {"arguments": {}})
        self.assertEqual(status, 200)
        self.assertNotIn(LOADED_KEY.encode(), body)

    def test_a_good_answer_is_not_touched(self):
        status, body = self.request("GET", "/health")
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))


if __name__ == "__main__":
    unittest.main()
