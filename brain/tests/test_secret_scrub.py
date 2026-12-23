import io
import json
import logging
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
import main_calls  # noqa: E402
import native_calls  # noqa: E402
import reading_tools  # noqa: E402
import scheduler  # noqa: E402
import secret_scrub  # noqa: E402
from api_support import ApiError  # noqa: E402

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
        turn = unittest.mock.Mock(tool_log=[], recent_tools=(), run=unittest.mock.Mock(looked_up=None),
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
            in_order = background_tasks.run_in_order([{"name": "made_up_tool"}])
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
        routes = {name: "http://hub/made/up" for name in ("made_up_tool", agent_loop.PAGE_READER, "research__web_search",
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
            agent_loop.know_the_page("made_up_tool", {})
        self.assertNotIn(LOADED_KEY, remembered.call_args.args[2])

    def test_a_search_run_for_the_model_is_scrubbed(self):
        turn = unittest.mock.Mock(tool_log=[], last_request="what is new", config={"model": "home:14b"}, run=agent_loop.AgentRun(),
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
            self.assertHidden(background_tasks.run_in_order([{"name": "made_up_tool"}]))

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
