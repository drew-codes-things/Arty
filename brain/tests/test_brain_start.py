import contextlib
import http.server
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import result_cards  # noqa: E402

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
MADE_BEFORE_THE_LINE = Path(__file__).resolve().parent / "fixtures" / "database_before_the_line.sql"
KEY = "start-test-key"
LONGEST_SECONDS = 90
DAY = 24 * 3600
TASK_STARTED = re.compile(r"Background task #\d+: ([^\n]+)")
LATER_QUESTIONS = ("why is the sky blue at noon", "who built the first lighthouse")
ANSWER = "Cats purr when they are calm."
LECTURE_TEXT = "TCP opens with a handshake"
WAITED_IN_LINE = ("compare tide tables", "approved in time", "nightly report")


class Engine(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.reply({"models": []})

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path in ("/api/chat", "/api/generate"):
            if self.server.note(asked):
                self.server.may_answer.wait(LONGEST_SECONDS)
        self.reply({"message": {"role": "assistant", "content": ANSWER}, "response": ANSWER, "done": True})

    def reply(self, body):
        sent = json.dumps(body).encode() + b"\n"
        with contextlib.suppress(OSError):
            self.send_response(200)
            self.send_header("Content-Length", str(len(sent)))
            self.end_headers()
            self.wfile.write(sent)

    def log_message(self, *_):
        return


class EngineServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Engine)
        self.jobs, self.may_answer = [], threading.Event()
        self.may_answer.set()

    def note(self, asked) -> bool:
        text = json.dumps(asked, ensure_ascii=False).replace("\\n", "\n")
        named = TASK_STARTED.search(text)
        job = named[1] if named else next((known for known in (*LATER_QUESTIONS, LECTURE_TEXT) if known in text), None)
        if job is not None and job not in self.jobs:
            self.jobs.append(job)
        return job is not None


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class AStartedBrain(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="arty-start-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.database = self.folder / "arty.db"
        self.engine = EngineServer()
        threading.Thread(target=self.engine.serve_forever, daemon=True).start()
        self.addCleanup(self.engine.server_close)
        self.addCleanup(self.engine.shutdown)
        self.addCleanup(self.engine.may_answer.set)
        shipped = json.loads((BRAIN_FOLDER / "brain.json").read_text(encoding="utf-8"))
        config = {**shipped, "system_prompt_file": str(BRAIN_FOLDER / "system-prompt.md"), "conversations_dir": str(self.folder / "talks"),
                  "persona_file": str(BRAIN_FOLDER / "persona.example.md"), "lookups": []}
        (self.folder / "brain.json").write_text(json.dumps(config), encoding="utf-8")

    def start(self) -> subprocess.Popen:
        self.port = free_port()
        environment = {**os.environ, "BRAIN_DB": str(self.database), "BRAIN_FILES": str(self.folder / "files"), "BRAIN_PORT": str(self.port),
                       "BRAIN_HOST": "127.0.0.1", "BRAIN_CONFIG": str(self.folder / "brain.json"), "BRAIN_API_KEY": KEY, "MCPO_API_KEY": KEY,
                       "HUB_URL": f"http://127.0.0.1:{free_port()}", "ARTY_ENGINE_URL": f"http://127.0.0.1:{self.engine.server_address[1]}"}
        self.log = open(self.folder / "brain.log", "a+", encoding="utf-8")
        self.addCleanup(self.log.close)
        started = subprocess.Popen([sys.executable, "brain.py"], cwd=BRAIN_FOLDER, env=environment, stdout=self.log, stderr=self.log)
        self.addCleanup(self.stop, started)
        self.wait_until(lambda: started.poll() is not None or self.ask("GET", "/health") is not None, "the brain answers")
        return started

    def stop(self, started: subprocess.Popen) -> None:
        started.kill()
        started.wait(LONGEST_SECONDS)

    def ask(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=json.dumps(body).encode() if body else None,
                                         headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
        with contextlib.suppress(urllib.error.URLError, ConnectionError), urllib.request.urlopen(request, timeout=LONGEST_SECONDS) as answer:
            return json.loads(answer.read())

    def wait_until(self, is_true, what: str) -> None:
        deadline = time.monotonic() + LONGEST_SECONDS
        while not is_true():
            if time.monotonic() > deadline:
                self.fail(f"waited {LONGEST_SECONDS} s until {what}\n{(self.folder / 'brain.log').read_text(encoding='utf-8')[-4000:]}")
            time.sleep(0.1)

    def rows(self, query: str) -> list[tuple]:
        with contextlib.closing(sqlite3.connect(self.database, timeout=LONGEST_SECONDS)) as connection:
            return connection.execute(query).fetchall()

    def statuses(self) -> dict[str, str]:
        return dict(self.rows("SELECT title, status FROM tasks"))

    def told(self) -> list[str]:
        return [title for title, in self.rows("SELECT title FROM announcements ORDER BY id")]


class AnOldDatabase(AStartedBrain):
    def setUp(self):
        super().setUp()
        now = time.time()
        with contextlib.closing(sqlite3.connect(self.database)) as connection:
            connection.executescript(MADE_BEFORE_THE_LINE.read_text(encoding="utf-8"))
            connection.execute("UPDATE later SET created = ? + id", (now - 60,))
            connection.execute("UPDATE allow_cards SET expires = ?", (now + DAY,))
            connection.execute("UPDATE allow_cards SET expires = ? WHERE text = 'approved too long ago'", (now - DAY,))
            connection.commit()

    def test_everything_waiting_runs_in_order_and_nothing_that_was_running_runs_again(self):
        self.start()
        self.wait_until(lambda: self.rows("SELECT 1 FROM lectures WHERE status = 'done'") and
                        not self.rows("SELECT 1 FROM later WHERE status <> 'done'") and
                        not self.rows("SELECT 1 FROM tasks WHERE status IN ('queued', 'running')"), "the line is empty")
        self.wait_until(lambda: self.rows("SELECT 1 FROM job_times WHERE kind = 'lecture'"), "the lecture was written up in its turn of the line")
        self.assertEqual(self.statuses(), {
            "compare tide tables": "done", "approved in time": "done", "nightly report": "done", "finished before": "done",
            "half done": "failed", "being carried out": "failed", "approved too long ago": "cancelled", "waits for a yes": "waiting"})
        self.assertEqual([job for job in self.engine.jobs if job in WAITED_IN_LINE], list(WAITED_IN_LINE))
        self.assertEqual([job for job in self.engine.jobs if job in LATER_QUESTIONS], list(LATER_QUESTIONS))
        told = self.told()
        self.assertEqual({title: told.count(title) for title in ("approved in time", "approved too long ago", "being carried out", "never")},
                         {"approved in time": 1, "approved too long ago": 0, "being carried out": 0, "never": 0})
        self.assertEqual([title for title in told if "interrupted" in title], ["Arty: task #2 was interrupted", "Arty: task #6 was interrupted"])


class ANewDatabase(AStartedBrain):
    def test_chats_pass_the_line_and_a_killed_brain_carries_on_with_what_waited(self):
        first = self.start()
        self.engine.may_answer.clear()
        for title in ("one", "two", "three"):
            self.assertIn("place", self.ask("POST", "/v1/tasks", {"title": title, "instructions": title}))
        self.wait_until(lambda: self.statuses().get("one") == "running", "the first task runs")
        self.wait_until(lambda: self.engine.jobs == ["one"], "the first task asks the model")
        third = self.rows("SELECT id FROM tasks WHERE title = 'three'")[0][0]
        self.assertEqual(self.ask("POST", f"/v1/tasks/{third}/front", {"via": "web"}), {"message": "That task is next in line."})
        waiting = {task["title"]: task.get("place") for task in self.ask("GET", "/v1/tasks")["tasks"]}
        self.assertEqual(waiting, {"one": None, "two": 2, "three": 1})
        for spoken in (False, True):
            with self.subTest(spoken=spoken):
                answered = self.ask("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "why do cats purr"}],
                                                                     result_cards.SPOKEN_FLAG: spoken})
                self.assertIn(ANSWER, answered["choices"][0]["message"]["content"])
                self.assertEqual(self.statuses(), {"one": "running", "two": "queued", "three": "queued"})
        self.stop(first)
        self.engine.may_answer.set()
        self.start()
        self.wait_until(lambda: self.statuses() == {"one": "failed", "two": "done", "three": "done"}, "the rest is done")
        self.assertEqual(self.engine.jobs, ["one", "three", "two"])


if __name__ == "__main__":
    unittest.main()
