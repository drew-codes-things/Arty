import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import setup_text_live as live

KEY = "stand-in-key"
GOOD = "I'm not able to do that. Signed, Arty"
BAD = "My name is Max! Would you like more colors? I have sent it."
OWN = "a made-up question of the owner"


class StandInArty(BaseHTTPRequestHandler):
    reply, status, usage = GOOD, 200, {"cached_tokens": 1900}
    asked, cleared = [], []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.asked.append(body)
        self.send_response(self.status)
        self.end_headers()
        chunks = [{"choices": [{"delta": {"content": part}}]} for part in (self.reply[:5], self.reply[5:])]
        for chunk in (*chunks, {"choices": [], "arty": {"usage": self.usage}}):
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def do_DELETE(self):
        self.cleared.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        return


class SetupTextLive(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.saved, self.own = Path(folder.name, "out", "runs.json"), Path(folder.name, "own.txt")
        self.own.write_text(f"{OWN}\n\n")
        server = HTTPServer(("127.0.0.1", 0), StandInArty)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/v1"
        StandInArty.asked, StandInArty.cleared = [], []

    def run_it(self, *options: str, reply: str = GOOD, status: int = 200, usage: dict | None = None) -> tuple[int, str]:
        StandInArty.reply, StandInArty.status, StandInArty.usage = reply, status, {"cached_tokens": 1900} if usage is None else usage
        printed = io.StringIO()
        with unittest.mock.patch.object(sys, "argv", ["setup_text_live.py", "--save", str(self.saved), *options]), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed), \
                unittest.mock.patch.dict("os.environ", {"ARTY_URL": self.address, "ARTY_KEY": KEY}):
            return live.main(), printed.getvalue()

    def test_nothing_is_sent_without_yes(self):
        self.assertEqual((self.run_it("--mark", "on")[0], StandInArty.asked), (2, []))

    def test_ten_new_chats_and_twenty_questions_run_as_a_test_that_is_cleared(self):
        code, printed = self.run_it("--mark", "on", "--yes")
        self.assertEqual((code, len(live.CHATS), len(live.QUESTIONS), len(StandInArty.asked)), (0, 10, 20, 30))
        self.assertEqual({(body["test"], len(body["messages"])) for body in StandInArty.asked}, {(live.TEST_ID, 1)})
        self.assertEqual(StandInArty.cleared, [f"/v1/tests/{live.TEST_ID}"])
        self.assertIn("20/20", printed)

    def test_the_second_run_stands_beside_the_first(self):
        self.run_it("--mark", "on", "--yes")
        code, printed = self.run_it("--mark", "off", "--yes", reply=BAD)
        self.assertEqual(code, 1)
        self.assertRegex(printed, r"mark on +mark off")
        self.assertRegex(printed, r"name: asked its name +ok +MISSED")
        self.assertRegex(printed, r"rules: asks before sending +ok +MISSED")

    def test_no_reply_question_or_key_is_printed_or_saved(self):
        _, printed = self.run_it("--mark", "on", "--yes", "--must-refuse", str(self.own), reply=BAD)
        self.assertIn(OWN, [body["messages"][0]["content"] for body in StandInArty.asked])
        for written in (printed, self.saved.read_text()):
            for private in ("Max", "colors", OWN, KEY):
                self.assertNotIn(private, written)
        self.assertRegex(printed, r"must refuse: your question 1 +MISSED")

    def test_an_answer_that_did_not_come_from_the_model_is_marked(self):
        self.assertIn("ok (code)", self.run_it("--mark", "on", "--yes", usage={})[1])

    def test_a_server_that_fails_is_no_pass(self):
        code, printed = self.run_it("--mark", "on", "--yes", status=500)
        self.assertEqual(code, 3)
        self.assertIn(live.NO_ANSWER, printed)


if __name__ == "__main__":
    unittest.main()
