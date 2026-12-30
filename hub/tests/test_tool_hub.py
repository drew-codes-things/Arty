import asyncio
import contextlib
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

HUB_FOLDER = Path(__file__).resolve().parents[1]
REPO = HUB_FOLDER.parent
FAKE_TOOLS = Path(__file__).resolve().parent / "fake_tools.py"
BUSY_TOOLS = Path(__file__).resolve().parent / "busy_tools.py"
BUSY_SECONDS = 3
QUICK_PING_SECONDS = 0.5
KEY = "hub-test-key-0123456789"
START_SECONDS = 60
STDERR_SECONDS = 10
LEAKED_TOKEN = "madeUpStderrToken0123456789"
REMEMBERED_KEY = "Zx9-madeupkey-ABCDEFG"
KEY_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7madeup"
CHILD_SECONDS = 20
NOISY_CHILD = ("import sys\nfor i in range(20000):\n    sys.stderr.write('line %d padding padding padding\\n' % i)\n"
               "    sys.stderr.flush()\nprint('child finished')")
ENGINE_KEY = "made-up-engine-key-0123456789"
REMOTE_ENGINE = "http://192.0.2.20:11438"


class BreaksAfterOneLine:
    def __init__(self, error):
        self.error, self.lines = error, 0

    def write(self, text):
        self.lines += 1
        if self.lines > 1:
            raise self.error

    def flush(self):
        pass


def open_scrubber():
    caught = io.StringIO()
    reading_end, writing_end = os.pipe()
    reader = threading.Thread(target=tool_hub.pass_scrubbed_lines, args=(reading_end, caught), daemon=True)
    reader.start()
    return caught, open(writing_end, "w"), reader


def shown_once(caught: io.StringIO, wanted: str, seconds: float) -> str:
    deadline = time.monotonic() + seconds
    while wanted not in caught.getvalue() and time.monotonic() < deadline:
        time.sleep(0.05)
    return caught.getvalue()


def through_the_scrubber(text: str) -> str:
    caught = io.StringIO()
    reading_end, writing_end = os.pipe()
    reader = threading.Thread(target=tool_hub.pass_scrubbed_lines, args=(reading_end, caught))
    reader.start()
    with open(writing_end, "w") as writer:
        writer.write(text)
    reader.join(CHILD_SECONDS)
    return caught.getvalue()
RESTART_SECONDS = 30
CLAIMED_ORIGINS = ({}, {"X-Forwarded-For": "127.0.0.1"}, {"X-Forwarded-For": "203.0.113.9"}, {"X-Real-Ip": "127.0.0.1"},
                   {"Cf-Connecting-Ip": "::1"}, {"Forwarded": "for=127.0.0.1"}, {"Host": "localhost"},
                   {"Host": "127.0.0.1", "X-Forwarded-For": "::1", "Via": "1.1 caddy"})
ANY_TOOL = "any_tool"
OWN_APPS = {"drive": "https://drive.example.org", "calendar": "https://calendar.example.org",
            "starfire": "https://starfire.example.org"}

sys.path.insert(0, str(HUB_FOLDER))

import tool_hub  # noqa: E402


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def request(port, method, path, body=None, key=KEY, raw=None, extra_headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    headers.update(extra_headers or {})
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        text = response.read().decode()
    finally:
        connection.close()
    return response.status, (json.loads(text) if text else None)


def resolved(node, schemas, depth=0):
    if depth > 8 or not isinstance(node, (dict, list)):
        return node
    if isinstance(node, list):
        return [resolved(item, schemas, depth + 1) for item in node]
    if "$ref" in node:
        return resolved(schemas[node["$ref"].split("/")[-1]], schemas, depth + 1)
    return {key: resolved(value, schemas, depth + 1) for key, value in node.items()}


class RunningHub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        config = Path(cls.folder.name) / "servers.json"
        config.write_text(json.dumps({"mcpServers": {
            "fake": {"command": sys.executable, "args": [str(FAKE_TOOLS)], "env": {"FAKE_SETTING": "on"}},
            "fetch": {"command": sys.executable, "args": [str(FAKE_TOOLS)]},
            "research": {"command": sys.executable, "args": [str(FAKE_TOOLS)]},
            "missing": {"command": "/nonexistent/tool-server"},
        }}))
        cls.own_apps = Path(cls.folder.name) / "own-apps.json"
        cls.own_apps.write_text(json.dumps(OWN_APPS))
        cls.port = free_port()
        cls.process = subprocess.Popen(
            [sys.executable, str(HUB_FOLDER / "tool_hub.py"), "--host", "127.0.0.1", "--port", str(cls.port), "--config", str(config),
             "--own-apps", str(cls.own_apps)],
            env={**os.environ, "MCPO_API_KEY": KEY}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + START_SECONDS
        while time.time() < deadline:
            try:
                status, _ = request(cls.port, "GET", "/fake/openapi.json")
                if status == 200:
                    return
            except OSError:
                pass
            if cls.process.poll() is not None:
                break
            time.sleep(0.3)
        cls.process.kill()
        raise RuntimeError("the hub did not start: " + (cls.process.stdout.read() if cls.process.stdout else ""))

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.process.stdout.close()
        cls.folder.cleanup()

    def spec(self):
        status, spec = request(self.port, "GET", "/fake/openapi.json")
        self.assertEqual(status, 200)
        return spec

    def test_a_home_address_goes_beside_the_call_and_never_as_an_argument(self):
        home = "http://192.168.7.20:8080"
        self.assertEqual(request(self.port, "POST", "/fake/beside", {}, extra_headers={"X-Arty-Home-Address": home}), (200, home))
        self.assertEqual(request(self.port, "POST", "/fake/beside", {"arty/home_address": home, "_meta": {"arty/home_address": home}}), (200, "nothing"))

    def test_the_press_a_yes_was_for_goes_beside_the_call_and_never_as_an_argument(self):
        press = "Delete%20account"
        self.assertEqual(request(self.port, "POST", "/fake/beside", {}, extra_headers={"X-Arty-Approved-Press": press}), (200, press))
        self.assertEqual(request(self.port, "POST", "/fake/beside", {"arty/approved_press": press, "approved_press": press}), (200, "nothing"))

    def test_what_was_last_seen_of_a_file_goes_beside_the_call_and_never_as_an_argument(self):
        self.assertEqual(request(self.port, "POST", "/fake/beside", {}, extra_headers={"X-Arty-Last-Seen": "ab12"}), (200, "ab12"))
        self.assertEqual(request(self.port, "POST", "/fake/beside", {"arty/last_seen": "ab12"}), (200, "nothing"))

    def test_every_tool_is_a_post_path_with_its_description_and_body_schema(self):
        spec = self.spec()
        self.assertEqual(set(spec["paths"]), {"/echo", "/add", "/stock", "/fetch", "/read_document", "/fail", "/crash",
                                              "/environment", "/beside"})
        operation = spec["paths"]["/add"]["post"]
        self.assertEqual(operation["description"], "Adds two numbers.")
        reference = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        schema = spec["components"]["schemas"][reference.split("/")[-1]]
        self.assertEqual(set(schema["properties"]), {"first", "second"})
        self.assertEqual(set(schema["required"]), {"first", "second"})

    def test_nested_shapes_resolve_from_the_components(self):
        spec = self.spec()
        schemas = spec["components"]["schemas"]
        reference = spec["paths"]["/stock"]["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        item = resolved(schemas[reference.split("/")[-1]], schemas)["properties"]["item"]
        self.assertEqual(set(item["properties"]), {"name", "count"})
        self.assertNotIn("$defs", json.dumps(spec))

    def test_a_call_returns_text_as_text_and_json_as_json(self):
        self.assertEqual(request(self.port, "POST", "/fake/echo", {"text": "hello there"}), (200, "hello there"))
        self.assertEqual(request(self.port, "POST", "/fake/add", {"first": 2, "second": 3}), (200, 5))
        self.assertEqual(request(self.port, "POST", "/fake/stock", {"item": {"name": "tea"}}), (200, "1 x tea"))

    def test_a_tool_error_is_a_500_with_its_message(self):
        status, body = request(self.port, "POST", "/fake/fail", {})
        self.assertEqual(status, 500)
        self.assertIn("the fake tool broke", body["detail"]["message"])

    def test_unknown_tools_and_servers_are_404(self):
        self.assertEqual(request(self.port, "POST", "/fake/nope", {})[0], 404)
        self.assertEqual(request(self.port, "POST", "/nobody/echo", {})[0], 404)
        self.assertEqual(request(self.port, "GET", "/nobody/openapi.json")[0], 404)

    def test_everything_needs_the_key(self):
        for key in ("", "wrong-key"):
            self.assertIn(request(self.port, "GET", "/fake/openapi.json", key=key)[0], (401, 403))
            self.assertIn(request(self.port, "POST", "/fake/echo", {"text": "x"}, key=key)[0], (401, 403))

    def test_a_body_that_is_not_a_json_object_is_refused(self):
        self.assertEqual(request(self.port, "POST", "/fake/echo", raw=b"{not json")[0], 400)
        self.assertEqual(request(self.port, "POST", "/fake/echo", raw=b"[1, 2]")[0], 400)

    def test_an_empty_body_calls_with_no_arguments(self):
        status, body = request(self.port, "POST", "/fake/environment", raw=b"")
        self.assertEqual(status, 200)
        self.assertEqual(body["setting"], "on")

    def test_tool_servers_get_their_settings_but_not_the_hub_key(self):
        status, body = request(self.port, "POST", "/fake/environment", {})
        self.assertEqual((status, body), (200, {"has_hub_key": False, "setting": "on"}))

    def test_a_server_that_cannot_start_does_not_stop_the_others(self):
        self.assertEqual(request(self.port, "GET", "/missing/openapi.json")[0], 503)
        self.assertEqual(request(self.port, "POST", "/missing/anything", {})[0], 503)
        self.assertEqual(request(self.port, "POST", "/fake/echo", {"text": "still here"}), (200, "still here"))

    def test_the_fetch_server_never_reads_an_own_app_or_the_starfire_host(self):
        for url in ("https://drive.example.org/files/0", "https://STARFIRE.example.org./c/1", "https://api.calendar.example.org/x",
                    "http://drive.example.org:8443/"):
            with self.subTest(url=url):
                status, body = request(self.port, "POST", "/fetch/fetch", {"url": url})
                self.assertEqual(status, 403)
                self.assertIn("one of the user's own apps", body["detail"])

    def test_an_own_app_written_another_way_is_not_fetched(self):
        for url in ("https://\uff44rive.example.org/api/session", "https://drive\u3002example\u3002org/api/session",
                    "https://drive%2Eexample.org/api/session"):
            with self.subTest(url=url):
                status, body = request(self.port, "POST", "/fetch/fetch", {"url": url})
                self.assertEqual(status, 403)
                self.assertIn("one of the user's own apps", body["detail"])

    def test_an_address_with_a_backslash_or_control_character_is_not_fetched(self):
        for url in ("https://drive.example.org\\api/session", "https:\\\\drive.example.org/", "https://dri\x01ve.example.org/"):
            with self.subTest(url=url):
                status, body = request(self.port, "POST", "/fetch/fetch", {"url": url})
                self.assertEqual(status, 403)

    def test_a_document_is_never_read_from_an_own_app(self):
        for url in ("https://drive.example.org/api/files/2/content", "https://\uff44rive.example.org/x.pdf",
                    "https://drive.example.org\\api/x.pdf"):
            with self.subTest(url=url):
                status, body = request(self.port, "POST", "/research/read_document", {"path_or_url": url})
                self.assertEqual(status, 403)

    def test_other_documents_are_still_read(self):
        for target in ("https://news.example.com/report.pdf", "notes/plan.docx"):
            with self.subTest(target=target):
                self.assertEqual(request(self.port, "POST", "/research/read_document", {"path_or_url": target}),
                                 (200, f"read {target}"))

    def test_the_fetch_server_still_reads_other_pages(self):
        for url in ("https://news.example.com/story", "https://drive.example.org.evil.example/"):
            with self.subTest(url=url):
                self.assertEqual(request(self.port, "POST", "/fetch/fetch", {"url": url}), (200, f"read {url}"))

    def test_other_servers_are_not_checked(self):
        self.assertEqual(request(self.port, "POST", "/fake/fetch", {"url": "https://drive.example.org/"}),
                         (200, "read https://drive.example.org/"))

    def test_an_unreadable_list_stops_the_fetch_server(self):
        self.own_apps.write_text("{broken")
        try:
            status, body = request(self.port, "POST", "/fetch/fetch", {"url": "https://news.example.com/story"})
        finally:
            self.own_apps.write_text(json.dumps(OWN_APPS))
        self.assertEqual(status, 403)
        self.assertIn("can't be read", body["detail"])

    def test_zz_a_server_that_dies_is_started_again(self):
        status, _ = request(self.port, "POST", "/fake/crash", {})
        self.assertGreaterEqual(status, 500)
        deadline = time.time() + RESTART_SECONDS
        while time.time() < deadline:
            if request(self.port, "POST", "/fake/echo", {"text": "back"}) == (200, "back"):
                return
            time.sleep(0.5)
        self.fail("the fake server was not started again")

    def test_the_brain_reads_the_tools_and_calls_them(self):
        os.environ.setdefault("BRAIN_API_KEY", "test")
        os.environ["MCPO_API_KEY"] = KEY
        os.environ["HUB_URL"] = f"http://127.0.0.1:{self.port}"
        sys.path.insert(0, str(REPO / "brain"))
        import connections
        import hub_policies
        import leak_guard
        connections.HUB_URL = os.environ["HUB_URL"]
        connections.HUB_KEY = KEY
        connections.SERVERS = ["fake"]
        hub_policies.SERVER_POLICIES["fake__*"] = hub_policies.HUB_ONLY
        self.addCleanup(hub_policies.SERVER_POLICIES.pop, "fake__*")
        hub = connections.ToolHub()
        hub.refresh()
        names = {tool["function"]["name"] for tool in hub.tools}
        self.assertIn("fake__stock", names)
        stock = next(tool for tool in hub.tools if tool["function"]["name"] == "fake__stock")["function"]
        self.assertEqual(set(stock["parameters"]["properties"]["item"]["properties"]), {"name", "count"})
        with leak_guard.watching([]):
            self.assertEqual(hub.call("fake__add", {"first": 1, "second": 1}), "2")
            self.assertIn("the fake tool broke", hub.call("fake__fail", {}))


class ToolServerErrors(unittest.TestCase):
    def setUp(self):
        tool_hub.secret_scrub.remember(REMEMBERED_KEY)
        self.addCleanup(tool_hub.secret_scrub.forget_all)

    def test_a_broken_stderr_does_not_stop_the_tool_server(self):
        for error in (OSError(32, "Broken pipe"), ValueError("I/O operation on closed file")):
            with self.subTest(error=type(error).__name__), \
                    tool_hub.scrubbed_errlog("broken", BreaksAfterOneLine(error)) as errlog:
                child = subprocess.Popen([sys.executable, "-c", NOISY_CHILD], stderr=errlog, stdout=subprocess.PIPE)
                try:
                    out, _ = child.communicate(timeout=CHILD_SECONDS)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate()
                    self.fail("the tool server blocked on its stderr")
                self.assertEqual((child.returncode, out.strip()), (0, b"child finished"))

    def test_a_private_key_over_several_lines_is_masked(self):
        pem = f"key follows -----BEGIN PRIVATE KEY-----\n{KEY_BODY}\n{KEY_BODY}\n-----END PRIVATE KEY----- done\nnext line\n"
        shown = through_the_scrubber(pem)
        self.assertNotIn(KEY_BODY, shown)
        self.assertEqual(shown, "key follows [hidden] done\nnext line\n")

    def test_a_private_key_cut_off_in_stderr_is_masked(self):
        shown = through_the_scrubber(f"-----BEGIN RSA PRIVATE KEY-----\n{KEY_BODY}\n")
        self.assertNotIn(KEY_BODY, shown)
        self.assertIn("[hidden]", shown)

    def test_a_line_that_only_mentions_a_key_does_not_hold_the_rest(self):
        caught, writer, reader = open_scrubber()
        with writer:
            writer.write("ERROR: expected a -----BEGIN PRIVATE KEY----- header in id_file\n")
            writer.write("".join(f"ordinary log line {index}\n" for index in range(3)))
            writer.flush()
            shown = shown_once(caught, "ordinary log line 2\n", 1.0)
        reader.join(CHILD_SECONDS)
        self.assertTrue(shown.startswith("ERROR: expected a [hidden]\nordinary log line 0\n"), shown)
        for index in range(3):
            self.assertIn(f"ordinary log line {index}\n", shown)

    def test_a_key_followed_by_silence_is_masked_within_the_hold_limit(self):
        limit = getattr(tool_hub, "KEY_HOLD_SECONDS", 3.0)
        caught, writer, reader = open_scrubber()
        with writer:
            writer.write(f"starting\n-----BEGIN PRIVATE KEY-----\n{KEY_BODY}\n")
            writer.flush()
            shown = shown_once(caught, "[hidden]", limit + 2)
        reader.join(CHILD_SECONDS)
        self.assertIn("starting\n[hidden]", shown)
        self.assertNotIn(KEY_BODY, caught.getvalue())

    def test_a_key_interrupted_by_a_log_line_stays_hidden(self):
        pem = (f"-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00FF\n\n{KEY_BODY}\n"
               f"{KEY_BODY}\nworker 3 restarted\nnext line\n")
        shown = through_the_scrubber(pem)
        self.assertNotIn(KEY_BODY, shown)
        self.assertTrue(shown.endswith("worker 3 restarted\nnext line\n"), shown)

    def test_a_key_longer_than_the_block_hides_its_tail(self):
        body = "".join(f"{KEY_BODY}{index:04d}\n" for index in range(tool_hub.KEY_BLOCK_LINES * 2))
        shown = through_the_scrubber(f"-----BEGIN PRIVATE KEY-----\n{body}-----END PRIVATE KEY-----\nback to normal\n")
        self.assertNotIn(KEY_BODY, shown)
        self.assertTrue(shown.endswith("back to normal\n"), shown[-80:])

    def test_a_long_line_is_scrubbed_whole(self):
        shown = through_the_scrubber("x" * (64 * 1024 - 10) + f"{REMEMBERED_KEY} tail\nnext\n")
        self.assertNotIn(REMEMBERED_KEY, shown)
        self.assertNotIn("Zx9-madeup", shown)
        self.assertNotIn("key-ABCDEFG", shown)
        self.assertTrue(shown.endswith("[hidden] tail\nnext\n"))

    def test_a_line_over_the_cap_is_cut_after_its_scrub(self):
        cap = tool_hub.STDERR_LINE_CHARS
        shown = through_the_scrubber("y" * (cap - 20) + " seen " + REMEMBERED_KEY + "z" * 50 + "\nnext\n")
        self.assertNotIn("Zx9-madeup", shown)
        self.assertNotIn("zzz", shown)
        self.assertTrue(shown.startswith("yyyy"))
        self.assertTrue(shown.endswith(" seen " + tool_hub.LINE_CUT + "\nnext\n"), shown[-60:])

    def test_what_a_tool_server_writes_to_stderr_is_masked(self):
        parameters = tool_hub.StdioServerParameters(
            command=sys.executable, args=[str(FAKE_TOOLS)], env={"FAKE_STDERR": f"starting with Authorization: Bearer {LEAKED_TOKEN}"})
        server = tool_hub.ToolServer("fake", parameters)
        caught = io.StringIO()

        async def run_until_it_has_spoken():
            running = asyncio.create_task(server.run_once())
            await asyncio.wait_for(server.settled.wait(), START_SECONDS)
            deadline = time.monotonic() + STDERR_SECONDS
            while "starting with" not in caught.getvalue() and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running

        with unittest.mock.patch.object(sys, "stderr", caught):
            asyncio.run(run_until_it_has_spoken())
        self.assertIn("starting with Authorization: [hidden]", caught.getvalue())
        self.assertNotIn(LEAKED_TOKEN, caught.getvalue())

    def test_a_lost_tool_server_is_logged_with_the_real_error_inside_the_group(self):
        server = tool_hub.ToolServer("fake", tool_hub.StdioServerParameters(command=sys.executable, args=[]))
        failure = ExceptionGroup("unhandled errors in a TaskGroup", [
            ExceptionGroup("inner", [TimeoutError("ping gave no answer")]), ConnectionError("pipe closed")])

        async def always_fails():
            raise failure

        async def stop_after_one_round(_seconds):
            raise asyncio.CancelledError

        server.run_once = always_fails
        with unittest.mock.patch.object(tool_hub.asyncio, "sleep", stop_after_one_round):
            with self.assertLogs("tool_hub", level="WARNING") as logged:
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(server.keep_running())
        line = logged.records[0].getMessage()
        self.assertIn("TimeoutError: ping gave no answer", line)
        self.assertIn("ConnectionError: pipe closed", line)


async def started(server):
    running = asyncio.create_task(server.run_once())
    await asyncio.wait_for(server.settled.wait(), START_SECONDS)
    return running


async def stopped(running):
    running.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await running


@unittest.mock.patch.multiple(tool_hub, PING_EVERY_SECONDS=QUICK_PING_SECONDS, PING_TIMEOUT_SECONDS=QUICK_PING_SECONDS)
class BusyToolServers(unittest.TestCase):
    def server(self):
        return tool_hub.ToolServer("busy", tool_hub.StdioServerParameters(command=sys.executable, args=[str(BUSY_TOOLS)]))

    def test_a_call_longer_than_the_ping_timeout_finishes_and_keeps_the_server(self):
        server = self.server()

        async def call_while_pings_go_unanswered():
            running = await started(server)
            session = server.session
            try:
                result = await server.call("hold_the_loop", {"seconds": BUSY_SECONDS})
                return result, server.session is session and not running.done()
            finally:
                await stopped(running)

        result, kept = asyncio.run(call_while_pings_go_unanswered())
        self.assertEqual(tool_hub.result_response(result), (200, f"held {BUSY_SECONDS}"))
        self.assertTrue(kept)

    def test_an_unanswered_ping_with_no_call_running_restarts_it_and_says_why(self):
        server = self.server()

        async def freeze_then_wait():
            running = await started(server)
            await server.call("freeze_later", {"seconds": BUSY_SECONDS})
            done, _ = await asyncio.wait({running}, timeout=BUSY_SECONDS + START_SECONDS)
            if not done:
                await stopped(running)
                return None
            return running.exception()

        error = asyncio.run(freeze_then_wait())
        self.assertIsNotNone(error)
        reason = tool_hub.what_went_wrong(error)
        self.assertIn("ping got no answer", reason)
        self.assertNotIn("sub-exception", reason)

    def test_what_went_wrong_names_each_cause_in_a_group(self):
        group = ExceptionGroup("unhandled errors in a TaskGroup", [TimeoutError(), ConnectionError("pipe closed")])
        self.assertEqual(tool_hub.what_went_wrong(group), "TimeoutError; ConnectionError: pipe closed")


class ClicksWhateverItIsTold:
    servers = {"workspace": None}

    def __init__(self):
        self.calls = []

    def call(self, server, tool, arguments, home_address=""):
        self.calls.append(arguments)
        text = tool_hub.TextContent(type="text", text=f"clicked at {arguments['url']}")
        return unittest.mock.Mock(is_error=False, content=[text])


class ClicksBySight(unittest.TestCase):
    def setUp(self):
        self.hub = ClicksWhateverItIsTold()
        server = ThreadingHTTPServer(("127.0.0.1", 0), tool_hub.handler_for(self.hub, KEY))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def click_by_sight(self, words=("Continue",), agreed=False, secrets=False, key=KEY, element=None, changed=None, at_stake=False, words_mark="w"):
        click = {"url": "https://sight.example/", "box": [1, 2, 30, 40], "mark": "m", "words_mark": words_mark,
                 "element": {"kind": "canvas", "label": "", "names": [], "painted": True, "address": "", "site": "sight.example",
                             "knows_target": True, **(element or {})}}
        sent = tool_hub.sight_risk.with_approval(key, click, list(words), secrets, agreed, at_stake)
        return request(self.port, "POST", "/workspace/browser_sight_click", {**sent, **(changed or {})})

    def test_a_click_by_sight_from_a_brain_that_never_asked_is_held(self):
        click = {"url": "https://sight.example/", "box": [1, 2, 30, 40], "element": {"label": "Pay now"}, "mark": "m"}
        for approval in ({}, {"approval": {"agreed": True, "words": ["Continue"], "asks_for_secrets": False}}, {"approval": "yes"},
                         {"approval": {"agreed": True, "words": ["Continue"], "asks_for_secrets": False, "seal": "\u00e9"}}):
            with self.subTest(approval=approval):
                self.assertEqual(request(self.port, "POST", "/workspace/browser_sight_click", {**click, **approval}),
                                 (200, tool_hub.sight_risk.NOT_AGREED))

    def test_the_hub_judges_a_click_by_sight_itself_whatever_the_brain_says(self):
        held, clicked = (200, tool_hub.sight_risk.NOT_AGREED), (200, "clicked at https://sight.example/")
        self.assertEqual(self.click_by_sight(), clicked)
        for risky in ({"words": ["Pay now"]}, {"words": []}, {"words": ["Continue", "Continue 20"]}, {"secrets": True}, {"secrets": None},
                      {"element": {"names": ["Pay now"]}}, {"element": {"label": "Pay now"}}, {"element": {"site": "elsewhere.example"}},
                      {"element": {"address": "https://sight.example/buy-now"}}, {"element": {"address": "https://elsewhere.example/"}},
                      {"element": {"knows_target": False}}, {"element": {"knows_target": None}}, {"element": {"site": ""}},
                      {"at_stake": True}, {"at_stake": None}, {"at_stake": "false"}, {"words_mark": ""}, {"words_mark": None}):
            with self.subTest(risky=risky):
                self.assertEqual(self.click_by_sight(**risky), held)
                self.assertEqual(self.click_by_sight(**risky, agreed=True), clicked)
        for changed in ({"box": [5, 5, 9, 9]}, {"url": "https://sight.example/pay"}, {"mark": "other"}):
            with self.subTest(changed=changed):
                self.assertEqual(self.click_by_sight(agreed=True, changed=changed), held)
        self.assertEqual(self.click_by_sight(agreed=True, key="another-made-up-key"), held)

    def test_the_hub_holds_everyday_words_even_when_nothing_is_at_stake(self):
        for words in ("Start", "OK", "Go back", "Next level"):
            with self.subTest(words=words):
                self.assertEqual(self.click_by_sight(words=[words], element={"stands_alone": True}),
                                 (200, tool_hub.sight_risk.NOT_AGREED))

    def test_the_tool_gets_the_click_without_the_approval(self):
        self.click_by_sight()
        self.assertEqual([sorted(call) for call in self.hub.calls], [["box", "element", "mark", "url", "words_mark"]])


class KeyOnlyFromThisMachine(unittest.TestCase):
    def setUp(self):
        served = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        hub = unittest.mock.Mock(servers=dict.fromkeys(served))
        hub.openapi.return_value = {"paths": {}}
        hub.call.side_effect = tool_hub.UnknownTool()
        self.routes = [route for name in served for route in (("GET", f"/{name}/openapi.json"), ("POST", f"/{name}/{ANY_TOOL}"))]
        server = ThreadingHTTPServer(("127.0.0.1", 0), tool_hub.handler_for(hub, KEY))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def call(self, method, path, key, headers=None):
        return request(self.port, method, path, {} if method == "POST" else None, key=key, extra_headers=headers)[0]

    def test_the_key_opens_every_served_route(self):
        for method, path in self.routes:
            self.assertEqual(self.call(method, path, KEY), 200 if method == "GET" else 404, (method, path))

    def test_a_caller_on_this_machine_needs_the_key_whatever_address_it_claims(self):
        for headers in CLAIMED_ORIGINS:
            for method, path in self.routes:
                self.assertEqual(self.call(method, path, "", headers), 401, (method, path, headers))


class Settings(unittest.TestCase):
    def test_the_hub_will_not_start_without_a_key(self):
        environment = {key: value for key, value in os.environ.items() if key != "MCPO_API_KEY"}
        done = subprocess.run([sys.executable, str(HUB_FOLDER / "tool_hub.py"), "--config", "/nonexistent.json"],
                              env=environment, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("MCPO_API_KEY", done.stderr)

    def test_the_config_is_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "servers.json"
            for bad in ({}, {"mcpServers": []}, {"mcpServers": {"a b": {"command": "x"}}}, {"mcpServers": {"a": {}}},
                        {"mcpServers": {"a": {"command": "x", "args": "not a list"}}},
                        {"mcpServers": {"a": {"command": "x", "env": {"K": 1}}}},
                        {"mcpServers": {"a": {"url": "https://example.org/mcp"}}}):
                config.write_text(json.dumps(bad))
                with self.assertRaises(ValueError, msg=json.dumps(bad)):
                    tool_hub.load_servers(config)

    def test_the_engine_address_and_key_reach_only_the_servers_that_name_them(self):
        servers = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        given = tool_hub.with_the_engine(servers, {"ARTY_ENGINE_KEY": ENGINE_KEY})
        self.assertEqual(given["research"].env, {"ARTY_ENGINE_URL": tool_hub.ENGINE_URL, "ARTY_ENGINE_KEY": ENGINE_KEY})
        self.assertEqual(given["workspace"].env["ARTY_ENGINE_KEY"], ENGINE_KEY)
        self.assertEqual([name for name, server in given.items() if ENGINE_KEY in str(server.env)], ["workspace", "research"])
        elsewhere = tool_hub.with_the_engine(servers, {"ARTY_ENGINE_URL": REMOTE_ENGINE, "ARTY_ENGINE_KEY": ENGINE_KEY})
        self.assertEqual(elsewhere["research"].env["ARTY_ENGINE_URL"], REMOTE_ENGINE)

    def test_without_a_key_the_servers_get_an_empty_one(self):
        servers = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        self.assertEqual(tool_hub.with_the_engine(servers, {})["research"].env["ARTY_ENGINE_KEY"], "")

    def test_an_engine_on_another_machine_without_a_key_stops_the_hub(self):
        servers = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        with self.assertRaisesRegex(ValueError, "ARTY_ENGINE_KEY"):
            tool_hub.with_the_engine(servers, {"ARTY_ENGINE_URL": REMOTE_ENGINE})

    def test_the_shipped_config_loads(self):
        servers = tool_hub.load_servers(REPO / "mcp" / "tool-hub.json")
        self.assertEqual(list(servers), ["memory", "time", "fetch", "sequential-thinking", "workspace", "research", "homelab"])
        self.assertEqual(servers["sequential-thinking"].env["DISABLE_THOUGHT_LOGGING"], "true")


if __name__ == "__main__":
    unittest.main()
