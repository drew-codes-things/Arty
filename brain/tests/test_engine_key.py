import http.client
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for name in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(name, "test")
_scratch = tempfile.mkdtemp(prefix="arty-engine-key-")
for name, place in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files")):
    os.environ.setdefault(name, os.path.join(_scratch, place))

import brain  # noqa: E402,F401
import connections  # noqa: E402
import crisis_meaning  # noqa: E402
import engine_guard  # noqa: E402
import engine_key  # noqa: E402
import models  # noqa: E402

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
KEY = "made-up-engine-key-0123456789"
CHAT = {"model": "main", "messages": [{"role": "user", "content": "hello"}]}
DONE = {"message": {"role": "assistant", "content": "ok"}, "done": True, "models": []}
LOCAL = ("http://127.0.0.1:11438", "http://localhost:11438", "http://[::1]:11438", "http://127.0.0.9:80")
NOT_LOCAL = ("http://192.0.2.20:11438", "https://engine.example.org", "http://0.0.0.0:11438", "http://127.0.0.1.example.org:11438",
             "http://localhost.example.org", "http://[2001:db8::5]:11438")


class Recorder(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answered(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.path, self.headers.get("Authorization")))
        if self.server.sends_on_to:
            self.send_response(302)
            self.send_header("Location", self.server.sends_on_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = json.dumps(DONE).encode() + b"\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = answered


class Engine(unittest.TestCase):
    def setUp(self):
        self.engine = self.started()
        for module in (connections, crisis_meaning, engine_guard, models, engine_key):
            patch = unittest.mock.patch.object(module, "ARTY_ENGINE_URL", self.engine.url)
            patch.start()
            self.addCleanup(patch.stop)
        self.use_key(KEY)

    def started(self) -> http.server.ThreadingHTTPServer:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        server.seen, server.sends_on_to = [], ""
        server.url = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def use_key(self, key: str):
        patch = unittest.mock.patch.object(engine_key, "ARTY_ENGINE_KEY", key)
        patch.start()
        self.addCleanup(patch.stop)

    def ask_every_way(self):
        models._engine("/api/tags")
        models._engine("/api/show", {"model": "main"})
        connections.plain_json(f"{self.engine.url}/api/chat", CHAT)
        connections.plain_stream_chat(CHAT, lambda text: None)
        engine_guard.EngineCall(f"{self.engine.url}/api/chat", 10).ask({**CHAT, "stream": True}, None, None)

    def test_every_way_of_asking_the_engine_carries_the_key(self):
        self.ask_every_way()
        self.assertEqual([path for path, _ in self.engine.seen], ["/api/tags", "/api/show", "/api/chat", "/api/chat", "/api/chat"])
        self.assertEqual({sent for _, sent in self.engine.seen}, {f"Bearer {KEY}"})

    def test_without_a_key_nothing_is_added(self):
        self.use_key("")
        self.ask_every_way()
        self.assertEqual({sent for _, sent in self.engine.seen}, {None})

    def test_another_server_never_gets_the_engine_key(self):
        other = self.started()
        connections.plain_json(f"{other.url}/memory/read_graph", {}, headers={"Authorization": "Bearer hub"})
        connections.plain_json(f"{other.url}/v1/thing")
        self.assertEqual([sent for _, sent in other.seen], ["Bearer hub", None])

    def test_a_redirect_does_not_carry_the_key_away(self):
        other = self.started()
        self.engine.sends_on_to = f"{other.url}/elsewhere"
        models._engine("/api/tags")
        connections.plain_json(f"{self.engine.url}/api/chat", CHAT)
        connections.plain_stream_chat(CHAT, lambda text: None)
        self.assertEqual({sent for _, sent in self.engine.seen}, {f"Bearer {KEY}"})
        self.assertEqual({sent for _, sent in other.seen}, {None})

    def test_a_guarded_call_keeps_https_for_an_https_engine(self):
        call = engine_guard.EngineCall("https://engine.example.org/api/chat", 5)
        self.assertIsInstance(call.connection, http.client.HTTPSConnection)
        self.assertEqual(call.connection.port, 443)

    def test_the_second_look_by_meaning_sends_the_key(self):
        with self.assertRaises(KeyError):
            crisis_meaning.meanings_of(["hello"], 5)
        self.assertEqual(self.engine.seen, [("/api/embed", f"Bearer {KEY}")])

    def test_no_module_opens_its_own_way_to_the_engine(self):
        opens = [path.name for path in sorted(BRAIN_FOLDER.glob("*.py"))
                 if "Request(f\"{ARTY_ENGINE_URL}" in path.read_text() or "connection_kind(parts" in path.read_text()]
        self.assertEqual(opens, ["connections.py", "engine_guard.py", "models.py"])
        for name in opens:
            self.assertIn("engine_key.", (BRAIN_FOLDER / name).read_text())


class Start(unittest.TestCase):
    def test_an_engine_on_this_machine_needs_no_key(self):
        for url in LOCAL:
            with self.subTest(url=url):
                engine_key.refuse_an_open_engine(url, "")

    def test_an_engine_anywhere_else_needs_a_key(self):
        for url in NOT_LOCAL:
            with self.subTest(url=url):
                with self.assertRaisesRegex(SystemExit, "ARTY_ENGINE_KEY"):
                    engine_key.refuse_an_open_engine(url, "")
                engine_key.refuse_an_open_engine(url, KEY)

    def test_an_address_that_cannot_be_read_plainly_is_refused(self):
        for url in ("http://127.0.0.1\\@engine.example.org", "http://user:pass@127.0.0.1:11438", "engine", ""):
            with self.subTest(url=url), self.assertRaises(SystemExit):
                engine_key.refuse_an_open_engine(url, KEY)

    def test_a_key_that_cannot_go_in_a_header_is_refused_and_not_shown(self):
        for key in ("two words", "line\nbreak", "caf\u00e9-key", "short"):
            with self.subTest(key=key), self.assertRaises(SystemExit) as refused:
                engine_key.refuse_an_open_engine(LOCAL[0], key)
            self.assertNotIn(key, str(refused.exception))

    def test_the_brain_itself_stops_before_it_listens(self):
        done = subprocess.run([sys.executable, "brain.py"], cwd=BRAIN_FOLDER, capture_output=True, text=True, timeout=120,
                              env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/nonexistent"), "BRAIN_API_KEY": "k",
                                   "MCPO_API_KEY": "k", "PYTHONDONTWRITEBYTECODE": "1", "BRAIN_PORT": "0",
                                   "BRAIN_CONFIG": "/nonexistent/brain.json", "ARTY_ENGINE_URL": "http://192.0.2.20:11438"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("ARTY_ENGINE_KEY", done.stderr)
        self.assertNotIn("brain listening", done.stderr)


if __name__ == "__main__":
    unittest.main()
