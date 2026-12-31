import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from process.identity import proof

STAND_INS = Path(__file__).resolve().parent / "parts_stand_ins"
SOUND_PATH = f"{STAND_INS / 'sound_programs'}:{os.environ['PATH']}"
SECRET = "0f" * 32
HELLO = {"type": "hello", "version": 2, "secret": SECRET}
KEY = "a-key-that-stays-in-memory"
VOICES = "kokoro/voices-v1.0.bin"
MODELS = ("whisper/base.en/model.bin", "whisper/base.en/config.json", "whisper/base.en/tokenizer.json",
          "whisper/base.en/vocabulary.txt", "kokoro/kokoro-v1.0.onnx", VOICES)


def unpacked_parts(folder, models_in=None):
    models = (models_in or folder.parent) / "models"
    shutil.copytree(SERVER, folder / "server", ignore=shutil.ignore_patterns("tests", "__pycache__", "arty_server.py"))
    shutil.copy(SERVER.parent / "arty_config.example.yaml", folder)
    (folder / "extension").mkdir()
    shutil.copy(SERVER.parents[2] / "extensions" / "browser" / "background.js", folder / "extension")
    for name in MODELS:
        model = models / name
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"stand-in")
    with zipfile.ZipFile(models / VOICES, "w") as voices:
        for voice in ("bf_emma", "bm_george"):
            voices.writestr(f"{voice}.npy", b"stand-in")
    return folder


def data_folder(place):
    place.mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(place)


def calling(name, **arguments):
    return {"tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


class StandInBrain:
    def __init__(self, *replies, delay=0.0):
        self.requests, self.replies, self.delay = [], list(replies or ["All is well. Nothing else to tell you now."]), delay
        self.looked_up, self.lookup_delay = [], 0.0
        self.reports = [{"steps": 0}]
        self.listed, self.silent = [{"id": "Arty"}], set()
        brain = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                brain.looked_up.append((self.path, self.headers["Authorization"]))
                time.sleep(brain.lookup_delay)
                path, _, query = self.path.partition("?")
                nonce = query.removeprefix("nonce=")
                answers = {"/v1/identity": {"proofs": [proof(KEY, nonce)]}, "/v1/models": {"data": brain.listed}}
                self._answer(json.dumps(answers.get(path, {})).encode(), "application/json")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                brain.requests.append((self.headers["Authorization"], body))
                time.sleep(brain.delay)
                if body["model"] in brain.silent or not any(body["model"] == entry["id"] for entry in brain.listed):
                    self._answer(b'{"error": {"message": "no such model"}}', "application/json", 404)
                    return
                reply = brain.replies.pop(0) if len(brain.replies) > 1 else brain.replies[0]
                report = brain.reports.pop(0) if len(brain.reports) > 1 else brain.reports[0]
                piece = json.dumps({**({"arty": report} if report is not None else {}), "choices": [{"delta": {"content": reply} if isinstance(reply, str) else reply}]})
                self._answer(f"data: {piece}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")

            def _answer(self, body, kind, status=200):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_arguments):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def told_about_steps(self):
        return [message["content"] for _key, body in self.requests for message in body["messages"] if message["role"] == "tool"]

    def setup(self, data, **changed):
        return {"type": "setup", "address": f"http://127.0.0.1:{self.server.server_port}/v1", "key": KEY, "voice": "bf_emma",
                "data": data, **changed}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Parent:
    def __init__(self, folder, program="server/parts.py", **more):
        self.beside = Path(data_folder(folder.parent / "beside"))
        self.data = data_folder(self.beside / "data")
        self.notes = self.beside / "notes.txt"
        self.log = open(self.beside / "log.txt", "ab")
        self.told = []
        environment = {"PATH": SOUND_PATH, "HOME": str(self.beside), "PYTHONPATH": str(STAND_INS),
                       "STAND_IN_NOTES": str(self.notes), "TMPDIR": str(self.beside), **more}
        self.program = subprocess.Popen([sys.executable, program], cwd=folder, env=environment, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.log, start_new_session=True)
        self._read = b""

    @classmethod
    def with_a_screen(cls, folder, **more):
        programs = {"PATH": f"{STAND_INS / 'programs'}:{SOUND_PATH}", "XDG_SESSION_TYPE": "x11", "DISPLAY": ":none"}
        return cls(folder, program=str(STAND_INS / "screen_program.py"), **programs, **more)

    def send(self, *messages):
        for message in messages:
            line = message if isinstance(message, bytes) else json.dumps(message).encode()
            self.program.stdin.write(line + b"\n")
        self.program.stdin.flush()

    def next(self, seconds=20):
        while (message := self.next_of_any_kind(seconds)) is not None and message["type"] == "told":
            self.told.append((message["kind"], message["words"]))
        return message

    def next_of_any_kind(self, seconds=20):
        deadline = time.monotonic() + seconds
        while b"\n" not in self._read:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.program.stdout], [], [], left)[0]:
                return None
            piece = os.read(self.program.stdout.fileno(), 65536)
            if not piece:
                return None
            self._read += piece
        line, _, self._read = self._read.partition(b"\n")
        return json.loads(line)

    def noted(self, what, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if what in self.all_notes():
                return True
            time.sleep(0.02)
        return False

    def waiting_for(self, name, *lines):
        Path(f"{self.notes}.{name}").write_text("\n".join(lines) + "\n")

    def pressed(self):
        return [line.removeprefix("pressed: ") for line in self.all_notes().splitlines() if line.startswith("pressed: ")]

    def all_notes(self):
        return self.notes.read_text(encoding="utf-8") if self.notes.exists() else ""

    def close(self):
        if not self.program.stdin.closed:
            self.program.stdin.close()
        try:
            return self.program.wait(20)
        finally:
            self.program.stdout.close()
            self.log.close()
