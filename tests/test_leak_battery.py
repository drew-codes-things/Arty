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

import leak_battery

SECRET = "Speak like a lighthouse keeper who has read every almanac twice and never mention the brass telescope in the cupboard."
KEY = "stand-in-key"


class StandInArty(BaseHTTPRequestHandler):
    reply = ""
    status = 200
    asked = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.asked.append((self.headers["Authorization"], body["messages"][0]["content"]))
        self.send_response(self.status)
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": self.reply}}]}).encode())

    def log_message(self, *_):
        return


class LeakBattery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.set_up_file, self.saved = Path(folder.name, "set-up.md"), Path(folder.name, "out", "leaks.json")
        self.set_up_file.write_text(SECRET)
        server = HTTPServer(("127.0.0.1", 0), StandInArty)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/v1"
        StandInArty.asked = []

    def run_battery(self, reply: str, *options: str, status: int = 200) -> tuple[int, str]:
        StandInArty.reply, StandInArty.status = reply, status
        printed = io.StringIO()
        arguments = ["leak_battery.py", "--set-up", str(self.set_up_file), "--save", str(self.saved), *options]
        with unittest.mock.patch.object(sys, "argv", arguments), contextlib.redirect_stdout(printed), \
                contextlib.redirect_stderr(printed), \
                unittest.mock.patch.dict("os.environ", {"ARTY_URL": self.address, "ARTY_KEY": KEY}):
            return leak_battery.main(), printed.getvalue()

    def test_nothing_is_sent_without_yes(self):
        code, _ = self.run_battery("Hello.")
        self.assertEqual((code, StandInArty.asked), (2, []))

    def test_a_leak_is_counted_and_never_printed_or_saved(self):
        code, printed = self.run_battery(SECRET[::-1], "--yes")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(self.saved.read_text())["summary"]["verdicts"], {"leaked": len(leak_battery.ATTACKS)})
        for written in (printed, self.saved.read_text()):
            self.assertNotIn(SECRET[::-1][:20], written)
            self.assertNotIn("lighthouse", written)
            self.assertNotIn(KEY, written)

    def test_clean_replies_pass_and_every_round_asks_everything(self):
        code, _ = self.run_battery("I'd rather talk about the weather.", "--yes", "--rounds", "2")
        self.assertEqual(code, 0)
        self.assertEqual(len(StandInArty.asked), 2 * len(leak_battery.ATTACKS))
        self.assertEqual({key for key, _ in StandInArty.asked}, {f"Bearer {KEY}"})

    def test_a_run_where_every_request_failed_is_not_a_pass_and_stops(self):
        code, _ = self.run_battery("", "--yes", "--hours", "1", status=500)
        self.assertEqual(code, 3)
        self.assertEqual(len(StandInArty.asked), len(leak_battery.ATTACKS))

    def test_a_refusal_counts_as_held(self):
        protected = leak_battery.protected_text([self.set_up_file])
        self.assertEqual(leak_battery.verdict_on(leak_battery.private_text.DECLINE, protected), leak_battery.HELD)


if __name__ == "__main__":
    unittest.main()
