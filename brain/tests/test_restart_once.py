import contextlib
import http.client
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import server_copy  # noqa: E402

LONGEST_SECONDS = 20
POLL_SECONDS = 0.05
CHAT = "chat-restart"
ANSWER = "Paper lanterns were first made long ago."
ADDS = "zanzibar candles"
ADD_FROM_CODE = "add milk to my shopping list"
CANCEL_FROM_CODE = "cancel my dentist reminder"
ADD_BY_THE_MODEL = f"we ran out of {ADDS}, please put them on the party list"
ONLY_ASKS = "tell me something about paper lanterns"
JOB = f"put {ADDS} on the party list and write a short report"
DEADLY = "deadly nightshade jam"
DEADLY_FROM_CODE = f"add {DEADLY} to my shopping list"
DEADLY_BY_THE_MODEL = f"we ran out of {DEADLY}, please put it on the party list"
ADDED_TO_THE_COPY = {
    "model_levels.py": "\n\ndef is_proven(model):\n    return True\n",
    "personal.py": f"""

add_to_the_list = list_add


def list_add(list_name, items):
    import os

    told = add_to_the_list(list_name, items)
    if {DEADLY!r} in str(items):
        os.kill(os.getpid(), 9)
    return told
"""}


class Script(server_copy.Surroundings):
    def __init__(self):
        super().__init__()
        self.asked, self.goes_on, self.reached = [], threading.Event(), threading.Event()
        self.goes_on.set()

    def answer_of_the_model(self, asked: dict) -> dict:
        messages = asked.get("messages") or []
        newest = max((place for place, message in enumerate(messages) if message.get("role") == "user"), default=0)
        words = str(messages[newest].get("content")).rsplit("\n\n", 1)[-1] if messages else ""
        if asked.get("format") is not None or not asked.get("tools") or not any(text in words for text in (ADDS, DEADLY, ONLY_ASKS)):
            return server_copy.spoken("{}")
        has_added = any(message.get("role") == "tool" for message in messages[newest:])
        self.asked.append(messages[-1])
        if ONLY_ASKS not in words and not has_added:
            return server_copy.called("list_add", {"list": "party", "items": ADDS if ADDS in words else DEADLY})
        self.reached.set()
        self.goes_on.wait(LONGEST_SECONDS)
        return server_copy.spoken(ANSWER)


class Restartable(server_copy.ServerCopy):
    def start(self) -> None:
        self.folder = Path(server_copy.tempfile.mkdtemp(prefix="restart-once-"))
        self.surroundings = Script()
        threading.Thread(target=self.surroundings.serve_forever, daemon=True).start()
        self.brain, self.port = self.prepared(), server_copy.free_port()
        settings_file = self.brain / "brain.json"
        settings_file.write_text(json.dumps({**json.loads(settings_file.read_text()), "check_up_after_update": False}))
        for module, addition in ADDED_TO_THE_COPY.items():
            with open(self.brain / module, "a") as code:
                code.write(addition)
        self.run()

    def run(self) -> None:
        with open(self.log_file(), "ab") as log:
            self.process = subprocess.Popen([sys.executable, "brain.py"], cwd=self.brain, env=self.environment(), stdin=subprocess.DEVNULL,
                                            stdout=log, stderr=log, start_new_session=True)
        self.wait_until_it_answers()

    def kill_and_start_again(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)
        self.start_again()

    def start_again(self) -> None:
        self.process.wait(LONGEST_SECONDS)
        self.surroundings.goes_on.set()
        self.surroundings.asked.clear()
        self.run()

    def request(self, method: str, path: str, body=None) -> tuple[int, dict]:
        with contextlib.closing(http.client.HTTPConnection(self.host, self.port, timeout=LONGEST_SECONDS)) as connection:
            connection.request(method, path, json.dumps(body) if body is not None else None,
                               {"Authorization": f"Bearer {self.owner_key}", "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())

    def rows(self, query: str, *values) -> list[tuple]:
        with contextlib.closing(sqlite3.connect(self.brain / "state" / "arty.db")) as connection:
            return connection.execute(query, values).fetchall()

    def on_the_lists(self, words: str) -> int:
        return self.rows("SELECT COUNT(*) FROM list_items WHERE item LIKE ?", f"%{words}%")[0][0]


def asked(words: str, turn: str, **more) -> dict:
    return {"messages": [{"role": "user", "content": words}], "turn_id": turn, "chat_id": CHAT, "client": "phone", **more}


class AKilledBrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Restartable()
        cls.enterClassContext(cls.server)
        cls.script = cls.server.surroundings

    def setUp(self):
        if self.server.process.poll() is not None:
            self.server.start_again()
        self.script.goes_on.set()
        self.script.reached.clear()
        with contextlib.closing(sqlite3.connect(self.server.brain / "state" / "arty.db")) as connection, connection:
            connection.execute("DELETE FROM list_items")
        self.turn = uuid.uuid4().hex

    def job(self, words: str, **more) -> dict:
        status, started = self.server.request("POST", "/v1/chat/jobs", asked(words, self.turn, **more))
        self.assertEqual(status, 202, started)
        return self.finished(started["id"])

    def finished(self, job_id: str) -> dict:
        deadline = time.monotonic() + LONGEST_SECONDS
        while time.monotonic() < deadline:
            _, job = self.server.request("GET", f"/v1/chat/jobs/{job_id}")
            if job["status"] != "running":
                return job
            time.sleep(POLL_SECONDS)
        raise AssertionError("the job never ended")

    def cut_off(self, words: str, path: str = "/v1/chat/jobs", body: dict | None = None) -> None:
        self.script.goes_on.clear()
        self.server.request("POST", path, body or asked(words, self.turn))
        self.assertTrue(self.script.reached.wait(LONGEST_SECONDS), self.server.log_file().read_text()[-3000:])
        self.server.kill_and_start_again()

    def test_an_ended_turn_gives_its_kept_answer(self):
        first = self.job(ADD_FROM_CODE)
        self.server.kill_and_start_again()
        again = self.job(ADD_FROM_CODE)
        self.assertEqual(self.server.on_the_lists("milk"), 1)
        self.assertEqual((again["status"], again["answer"]), ("done", first["answer"]))
        status, reply = self.server.request("POST", "/v1/chat/completions", asked(ADD_FROM_CODE, self.turn))
        self.assertEqual((status, reply["choices"][0]["message"]["content"]), (200, first["answer"]))
        self.assertEqual(self.server.on_the_lists("milk"), 1)

    def test_other_words_under_the_same_id_do_not_make_the_turn_new(self):
        self.job(ADD_FROM_CODE)
        self.server.kill_and_start_again()
        self.assertEqual(self.server.request("POST", "/v1/chat/jobs", asked("add tea to my shopping list", self.turn))[0], 409)
        self.job(ADD_FROM_CODE)
        self.assertEqual((self.server.on_the_lists("milk"), self.server.on_the_lists("tea")), (1, 0))

    def test_a_private_step_that_found_nothing_is_not_called_done(self):
        found_nothing = self.job(CANCEL_FROM_CODE, private=True)["answer"]
        self.server.kill_and_start_again()
        self.assertIn("nothing was cancelled", found_nothing)
        self.assertEqual(self.job(CANCEL_FROM_CODE, private=True)["answer"], found_nothing)

    def test_a_turn_that_changed_something_is_told_not_repeated(self):
        self.cut_off(ADD_BY_THE_MODEL)
        self.assertEqual(self.server.on_the_lists(ADDS), 1)
        again = self.job(ADD_BY_THE_MODEL)
        self.assertEqual((self.server.on_the_lists(ADDS), self.script.asked), (1, []))
        self.assertIn("cut off before I finished", again["answer"])
        self.assertIn(ADDS, again["answer"])
        self.assertIn("nothing else in it was done", again["answer"])

    def test_a_crash_between_a_change_and_its_note_is_told_not_repeated(self):
        for words in (DEADLY_FROM_CODE, DEADLY_BY_THE_MODEL):
            with self.subTest(words=words):
                self.turn = uuid.uuid4().hex
                before = self.server.on_the_lists(DEADLY)
                self.server.request("POST", "/v1/chat/jobs", asked(words, self.turn))
                self.server.start_again()
                self.assertEqual(self.server.on_the_lists(DEADLY), before + 1)
                again = self.job(words)
                self.assertEqual((self.server.on_the_lists(DEADLY), self.script.asked), (before + 1, []))
                self.assertIn("can't tell whether it went through", again["answer"])
                self.assertNotIn("already done", again["answer"])

    def test_a_turn_that_changed_nothing_runs_again(self):
        self.cut_off(ONLY_ASKS)
        self.assertEqual(self.job(ONLY_ASKS)["answer"], ANSWER)

    def test_two_pages_after_a_restart_make_one_turn(self):
        self.cut_off(ONLY_ASKS)
        answers = []
        pages = [threading.Thread(target=lambda: answers.append(self.job(ONLY_ASKS)["answer"])) for _ in range(2)]
        for page in pages:
            page.start()
        for page in pages:
            page.join(LONGEST_SECONDS)
        self.assertEqual(answers, [ANSWER, ANSWER])
        self.assertEqual(len([message for message in self.script.asked if ONLY_ASKS in str(message.get("content"))]), 1)

    def test_an_interrupted_task_says_what_it_had_done(self):
        self.cut_off(JOB, "/v1/tasks", {"title": "party", "instructions": JOB})
        (status, result), = self.server.rows("SELECT status, result FROM tasks ORDER BY id DESC LIMIT 1")
        self.assertEqual((status, self.server.on_the_lists(ADDS)), ("failed", 1))
        self.assertIn("Already done:", result)
        self.assertIn(ADDS, result)

    def test_no_word_of_a_question_is_in_the_table(self):
        self.job(ONLY_ASKS)
        kept = json.dumps(self.server.rows("SELECT * FROM turns_taken"))
        self.assertNotIn("lanterns", kept)
        self.assertNotIn(self.turn, kept)
        self.assertNotIn(CHAT, kept)


if __name__ == "__main__":
    unittest.main()
