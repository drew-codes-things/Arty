import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

KEY = "made-up-engine-key-0001"
PATH = "/api/extra-runtimes"
MODEL = "home:14b"
QUICK, BIG, ODD, LATER, OTHER_FILES = "extra-3", "extra-4", "extra-2", "extra-5", "extra-6"
OFF = "extra runtimes are switched off; set extra_runtimes to true in engine.json and restart the engine"
TOO_LITTLE = "needs 512 GB of memory, you have 31 GB"
NOT_THIS_FILE = "it can't read this model's file"
SAY_YES = "Send agreed true to install it"
RECORDED = json.loads(Path(__file__).with_name("fixtures").joinpath("engine_extra_runtimes.json").read_text())


class ExtrasEngine(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, key: str = KEY, is_on: bool = True, port: int = 0):
        super().__init__(("127.0.0.1", port), ExtrasHandler)
        self.key, self.is_on = key, is_on
        self.best_pick, self.runtimes = copy.deepcopy(RECORDED["best_pick"]), copy.deepcopy(RECORDED["runtimes"])
        self.heard, self.uses, self.installs = [], {}, 0
        self.raw, self.trickle, self.location, self.install_error = None, 0.0, "", None
        self.is_endless = False
        self.may_finish = threading.Event()
        self.may_finish.set()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def close(self) -> None:
        self.may_finish.set()
        self.shutdown()
        self.server_close()

    def sent(self, action: str) -> list[dict]:
        return [body for method, _, body in self.heard if method == "POST" and body.get("action") == action]

    def found(self, wanted) -> dict | None:
        return next((entry for entry in self.runtimes if entry["id"] == wanted), None)

    def listing(self, model: str = "") -> dict:
        shown = copy.deepcopy(self.runtimes)
        if model == "other:1b":
            for entry in shown:
                entry.update(greyed_out=True, why_not=entry["why_not"] or NOT_THIS_FILE)
        return {**RECORDED, "switched_on": self.is_on, "switch_note": "" if self.is_on else OFF, "best_pick": self.best_pick, "runtimes": shown}


class ExtrasHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def reply(self, status: int, answer) -> None:
        data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        self.send_response(status)
        if self.server.location:
            self.send_header("Location", self.server.location)
        self.send_header("Content-Type", "application/json")
        if not self.server.is_endless:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        while self.server.is_endless:
            try:
                self.wfile.write(b" " * 65536)
            except OSError:
                return
        pause = self.server.trickle if urlsplit(self.path).path == PATH else 0
        if not pause:
            self.wfile.write(data)
            return
        for place in range(len(data)):
            time.sleep(pause)
            try:
                self.wfile.write(data[place:place + 1])
            except OSError:
                return

    def is_answered_oddly(self) -> bool:
        if self.server.key and self.headers.get("Authorization") != f"Bearer {self.server.key}":
            self.reply(401, {"error": "bad key"})
            return True
        if self.server.raw is not None and urlsplit(self.path).path == PATH:
            self.reply(*self.server.raw)
            return True
        return False

    def do_GET(self):
        parts = urlsplit(self.path)
        self.server.heard.append(("GET", self.path, None))
        if self.is_answered_oddly():
            return None
        if parts.path == "/api/version":
            return self.reply(200, {"version": "1"})
        if parts.path == "/api/tags":
            return self.reply(200, {"models": [{"name": MODEL, "size": 9}]})
        if parts.path != PATH:
            return self.reply(404, {"error": "not found"})
        return self.reply(200, self.server.listing((parse_qs(parts.query).get("model") or [""])[0]))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.heard.append(("POST", self.path, body))
        if self.is_answered_oddly():
            return None
        if body["action"] == "check":
            return self.reply(200, self.server.listing())
        if body["action"] == "normal":
            self.server.uses.pop(body["model"], None)
            return self.reply(200, {"model": body["model"], "runtime": "normal"})
        if not self.server.is_on:
            return self.reply(403, {"error": OFF})
        entry = self.server.found(body["id"])
        if entry is None or not entry["can_run"]:
            return self.reply(409, {"error": entry["why_not"]} if entry else {"error": "no such runtime"})
        if body["action"] == "use":
            self.server.uses[body["model"]] = body["id"]
            return self.reply(200, {"model": body["model"], "runtime": body["id"]})
        return self.install(entry, body)

    def install(self, entry: dict, body: dict) -> None:
        if body.get("agreed") is not True:
            return self.reply(428, {"error": SAY_YES})
        self.server.may_finish.wait(20)
        if self.server.install_error:
            return self.reply(*self.server.install_error)
        self.server.installs += 1
        entry["installed"] = True
        return self.reply(200, {"id": entry["id"], "version": entry["version"], "installed": True})
