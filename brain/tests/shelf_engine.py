import json
import select
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

KEY = "made-up-engine-key-0001"
GB = 10 ** 9
MAIN, SPARE, BIG, MEANING = "home:14b", "spare:7b", "huge:70b", "nomic-embed-text:latest"
OFFERED, SOURCE = "some-model:8b-q4", "hf.co/someone/Some-Model-GGUF:Q4"
WHY = "it is the best that fits this machine"
NOT_ITS_OWN = "it was not pulled by the engine; it is left alone"
BUSY = "another pull is running; the engine pulls one model at a time"
WAIT_SECONDS = 20
MIB = 1024 * 1024
SECOND, PARTLY, UNSIZED = "second:4b-q4", "sparse:30b-a3b-q4", "experts:8x7b-q4"
TOO_BIG, WHY_TOO_BIG = "giant:120b-q4", "it needs 70000 MiB and 20000 MiB is usable on the card"
FIRST_CARD, SECOND_CARD = "GPU-aaaa-1111", "GPU-bbbb-2222"
ONE_CARD_NOTE = "fewer than two cards with a readable id and memory were found, so there is nothing to choose"


def known_model(name, size, fits="fits", **more) -> dict:
    size_mb = None if size is None else size // MIB
    return {"model": name, "installed": False, "pull": name, "sparse": False, "parameters": 8 * GB, "size_mb": size_mb, "read_per_token_mb": size_mb,
            "memory_needed_mb": size_mb, "size_unknown": size is None, "context_length": 8192, "fits": fits, "estimated": True, "checks": None,
            "measured_tokens_per_second": None, "why": f"{name} is known", **more}


def card(card_id, name, total_mb, free_mb) -> dict:
    return {"id": card_id, "name": name, "free_mb": free_mb, "total_mb": total_mb}


def choosable(card_id, name, total_mb, free_mb, room_mb) -> dict:
    return {**card(card_id, name, total_mb, free_mb), "room_mb": room_mb}


def on_card(name, needed_mb=9000, in_file=None, suggested=None, **more) -> dict:
    return {"model": name, "in_file": in_file, "needed_mb": needed_mb, "context_length": 8192, "fits": True, "fits_why": "there is room",
            "waits_for_next_load": False, "suggested": suggested, "note": "", **more}


def placed(name, now, gpu, why, split_mode=None) -> dict:
    return {"model": name, "needed_mb": 9000, "context_length": 8192, "now": now, "gpu": gpu, "split_mode": split_mode, "why": why}


class ShelfEngine(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), ShelfHandler)
        self.sizes = {MAIN: 9 * GB, SPARE: 4 * GB, BIG: 40 * GB, MEANING: GB // 4}
        self.loaded, self.heard, self.raw = [], [], {}
        self.old_names, self.digests = {}, {}
        first = known_model(OFFERED, 5 * GB, pull=SOURCE, why=WHY)
        self.suggestion = {"device": "card", "usable_mb": 20000, "suggested": first, "why": f"{OFFERED} comes first as the best: {WHY}",
                           "models": [first, known_model(SPARE, 4 * GB, installed=True, pull=None, estimated=False), known_model(SECOND, 3 * GB),
                                      known_model(PARTLY, 18 * GB, "partly", sparse=True), known_model(UNSIZED, None, "unknown", sparse=True)],
                           "left_out": [{"model": TOO_BIG, "why": WHY_TOO_BIG}], "notes": []}
        self.layout = {"cards": [card(FIRST_CARD, "Big Card", 24576, 20480)], "models": [], "model_settings": {}, "vram_budget_mb": 11500,
                       "suggested_vram_budget_mb": None, "note": ONE_CARD_NOTE}
        self.model_cards, self.chosen, self.choice_answer = None, {}, None
        self.keeps_choices, self.unused, self.hangs_at_a_choice, self.is_hanging = None, {}, False, False
        self.lines = [{"status": "pulling 01", "total": 5 * GB, "completed": GB}]
        self.last_line = {"status": "success"}
        self.pauses, self.goes_on, self.has_paused, self.client_left = False, threading.Event(), threading.Event(), threading.Event()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def close(self) -> None:
        self.goes_on.set()
        self.shutdown()
        self.server_close()

    def sent(self, method: str, path: str) -> list[dict]:
        return [body for found, asked, body in self.heard if (found, asked) == (method, path)]


class ShelfHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def reply(self, status: int, answer) -> None:
        data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handled(self, method: str) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        engine = self.server
        engine.heard.append((method, self.path, body))
        if engine.is_hanging:
            engine.goes_on.wait(WAIT_SECONDS)
            return None
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.reply(401, {"error": "bad key"})
        if self.path in engine.raw:
            return self.reply(*engine.raw[self.path])
        ways = {"/api/tags": self.tags, "/api/show": self.show, "/api/ps": self.running, "/api/suggest": self.suggest, "/api/pull": self.pull,
                "/api/delete": self.delete, "/api/gpu-layout": self.gpu_layout}
        if engine.model_cards is not None:
            ways["/api/model-cards"] = self.cards_of_models if method == "GET" else self.choose_card
        if self.path.startswith("/v1/models/"):
            return self.named_model(unquote(self.path.removeprefix("/v1/models/")))
        return ways[self.path](body) if self.path in ways else self.reply(404, {"error": "not found"})

    def do_GET(self):
        self.handled("GET")

    def do_POST(self):
        self.handled("POST")

    def do_DELETE(self):
        self.handled("DELETE")

    def tags(self, _) -> None:
        self.reply(200, {"models": [{"name": name, "size": size, "digest": self.server.digests.get(name, f"sha-{size}")} for name, size in self.server.sizes.items()]})

    def show(self, body: dict) -> None:
        self.reply(200, {"capabilities": ["embedding"] if body["model"] == MEANING else ["completion", "tools"]})

    def running(self, _) -> None:
        self.reply(200, {"models": [{"name": name, "size_vram": 1} for name in self.server.loaded]})

    def suggest(self, _) -> None:
        self.reply(200, self.server.suggestion)

    def gpu_layout(self, _) -> None:
        self.reply(200, self.server.layout)

    def cards_of_models(self, _) -> None:
        shown = [{**entry, **self.setting_of(entry)} for entry in self.server.model_cards["models"]]
        self.reply(200, {**self.server.model_cards, "models": shown})

    def setting_of(self, entry: dict) -> dict:
        name, in_file = entry["model"], entry["in_file"]
        chosen, of_the_file = self.server.chosen.get(name), {"gpu": in_file or "auto", "set_by": "file" if in_file else "nothing"}
        if chosen not in (None, "auto") and name in self.server.unused:
            return {**of_the_file, "note": self.server.unused[name]}
        return {"gpu": chosen, "set_by": "app"} if chosen else of_the_file

    def choose_card(self, body: dict) -> None:
        engine = self.server
        entry = next(entry for entry in engine.model_cards["models"] if entry["model"] == body["model"])
        if engine.hangs_at_a_choice:
            engine.is_hanging = True
            engine.goes_on.wait(WAIT_SECONDS)
            return None
        is_kept = engine.keeps_choices if engine.keeps_choices is not None else not engine.choice_answer or engine.choice_answer[0] >= 500
        if not is_kept:
            return self.reply(*engine.choice_answer)
        if body["gpu"] == "file":
            engine.chosen.pop(body["model"], None)
        else:
            engine.chosen[body["model"]] = body["gpu"]
        if engine.choice_answer:
            return self.reply(*engine.choice_answer)
        self.reply(200, {"model": body["model"], "note": "", **self.setting_of(entry), "waits_for_next_load": False, "when": "from the next load"})

    def named_model(self, name: str) -> None:
        served = self.server.old_names.get(name, name)
        is_known = served in self.server.sizes
        self.reply(200 if is_known else 404, {"id": served} if is_known else {"error": {"message": f"model '{name}' not found"}})

    def delete(self, body: dict) -> None:
        self.server.sizes.pop(body["model"], None)
        self.reply(200, b"")

    def line(self, told) -> None:
        self.wfile.write((told if isinstance(told, bytes) else json.dumps(told).encode()) + b"\n")
        self.wfile.flush()

    def is_left_before_it_may_go_on(self) -> bool:
        ends = time.monotonic() + WAIT_SECONDS
        while not self.server.goes_on.wait(0.02) and time.monotonic() < ends:
            if select.select([self.connection], [], [], 0)[0]:
                return True
        return False

    def pull(self, _) -> None:
        engine = self.server
        self.send_response(200)
        self.end_headers()
        for told in engine.lines:
            self.line(told)
        if engine.pauses:
            engine.has_paused.set()
            if self.is_left_before_it_may_go_on():
                engine.client_left.set()
                return
        if engine.last_line is not None:
            if engine.last_line == {"status": "success"}:
                engine.sizes[OFFERED] = 5 * GB
            self.line(engine.last_line)
