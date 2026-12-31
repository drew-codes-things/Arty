import contextlib
import hmac
import http.client
import json
import logging
import os
import re
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import engine_wire
import home_engine
import online_wire
import secret_scrub

from home_engine import Engine, EngineError

HOST = "127.0.0.1"
PORT_SETTING, KEY_SETTING = "ARTY_BRIDGE_PORT", "ARTY_ENGINE_KEY"
VERSION = "arty-engine-bridge"
MOST_BODY_BYTES = 64 * 1024 * 1024
MOST_COPIED_AT_ONCE = 64 * 1024
REQUEST_IDLE_SECONDS = 60
LONGEST_NATIVE_SECONDS = 6 * 3600
ASKS_FIRST = 428
NOT_SET_UP = "no engine is set up"
NOT_OFFERED = "this engine can't do that: only an engine with its own model tools can"
WRONG_KEY = "wrong or missing key"
NATIVE_PATHS = re.compile(r"/(?:api|v1)/[A-Za-z0-9._~:/%@+-]*")
MODEL_PATH = "/v1/models/"
BILLIONS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)b(?![a-z0-9])", re.IGNORECASE)
BROKEN_ANSWERS = (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError, IndexError)
GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

log = logging.getLogger("brain.engine_bridge")


def billions_in(name: str) -> float:
    found = BILLIONS.search(name)
    return float(found[1]) if found else 0.0


def known(engine: Engine, name: str) -> dict:
    return engine.models.get(name) or {}


def tag_of(engine: Engine, model: dict) -> dict:
    return {"name": model["name"], "model": model["name"], "size": 0, "details": details_of(model["name"])}


def details_of(name: str) -> dict:
    billions = billions_in(name)
    return {"parameter_size": f"{billions:g}B"} if billions else {}


def shown_model(engine: Engine, name: str) -> dict:
    listed = next((model for model in home_engine.listed(engine) if model["name"] == name), None)
    if listed is None:
        raise EngineError(404, f"model '{name}' not found")
    noted = known(engine, name)
    abilities = ["completion", *(ability for ability in ("tools", "vision", "thinking", "embedding") if noted.get(ability))]
    window = noted.get("context_tokens") or listed["context_tokens"]
    return {"capabilities": abilities, "details": details_of(name), "model_info": {"general.context_length": window} if window else {}}


def running(engine: Engine) -> dict:
    return {"models": [{**tag_of(engine, model), "size_vram": 0} for model in home_engine.listed(engine)]}


def generated(engine: Engine, body: dict) -> dict:
    if body.get("prompt"):
        raise EngineError(501, NOT_OFFERED)
    return {"model": body.get("model"), "response": "", "done": True, "done_reason": "load"}


def meanings(engine: Engine, body: dict) -> dict:
    raw = home_engine.asked(engine, "POST", "/embeddings", engine_wire.embed_request(body))
    return engine_wire.embed_answer(raw, str(body.get("model") or ""))


GET_ANSWERS = {
    "/api/version": lambda engine: {"version": VERSION},
    "/api/tags": lambda engine: {"models": [tag_of(engine, model) for model in home_engine.listed(engine)]},
    "/api/ps": running,
}
POST_ANSWERS = {
    "/api/show": lambda engine, body: shown_model(engine, str(body.get("model") or "")),
    "/api/generate": generated,
    "/api/embed": meanings,
}


def question_in(error: EngineError) -> dict | None:
    if error.status != ASKS_FIRST:
        return None
    with contextlib.suppress(ValueError):
        asked = json.loads(error.raw)
        return asked if isinstance(asked, dict) else None
    return None


def without_an_engine(path: str) -> dict:
    if path in ("/api/tags", "/api/ps"):
        return {"models": []}
    if path == "/api/version":
        return {"version": VERSION}
    raise EngineError(503, NOT_SET_UP)


class Bridge(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, key: str):
        super().__init__((HOST, port), Handler)
        self.key = key


class Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_IDLE_SECONDS

    def log_message(self, *_):
        return

    def do_GET(self):
        self.answered("GET")

    def do_POST(self):
        self.answered("POST")

    def do_DELETE(self):
        self.answered("DELETE")

    def has_the_key(self) -> bool:
        sent = self.headers.get("Authorization", "").encode()
        return hmac.compare_digest(sent, f"Bearer {self.server.key}".encode())

    def body(self) -> bytes:
        length = self.headers.get("Content-Length") or "0"
        if not length.isdigit() or int(length) > MOST_BODY_BYTES:
            raise EngineError(413, "the request is too large")
        return self.rfile.read(int(length))

    def answered(self, method: str) -> None:
        self.has_started = False
        try:
            if not self.has_the_key():
                raise EngineError(401, WRONG_KEY)
            self.route(method, self.body())
        except EngineError as error:
            asked = question_in(error)
            if asked is None:
                self.failed(error.status, str(error))
            else:
                self.send_json(error.status, asked)
        except home_engine.NotUsable as error:
            self.failed(503, str(error))
        except GONE:
            log.info("the brain hung up before the engine's answer")
        except online_wire.ReportedError as error:
            self.failed(502, str(error))
        except BROKEN_ANSWERS as error:
            log.warning("the engine's answer broke off: %s", type(error).__name__)
            self.failed(502, f"the engine's answer broke off ({type(error).__name__})")

    def failed(self, status: int, text: str) -> None:
        told = {"error": secret_scrub.scrubbed(text)}
        with contextlib.suppress(OSError):
            if self.has_started:
                self.send_line(told)
            else:
                self.send_json(status, told)

    def route(self, method: str, data: bytes) -> None:
        path, engine = self.path, home_engine.saved()
        if engine is None:
            return self.send_json(200, without_an_engine(path))
        if engine.style == home_engine.NATIVE:
            return self.passed_on(engine, method, path, data)
        if method == "GET" and path in GET_ANSWERS:
            return self.send_json(200, GET_ANSWERS[path](engine))
        if method == "GET" and path.startswith(MODEL_PATH):
            name = unquote(path.removeprefix(MODEL_PATH))
            shown_model(engine, name)
            return self.send_json(200, {"id": name})
        if method != "POST" or path not in (*POST_ANSWERS, "/api/chat"):
            raise EngineError(501, NOT_OFFERED)
        asked = self.parsed(data)
        return self.chat(engine, asked) if path == "/api/chat" else self.send_json(200, POST_ANSWERS[path](engine, asked))

    def parsed(self, data: bytes) -> dict:
        try:
            asked = json.loads(data or b"{}")
        except ValueError:
            asked = None
        if not isinstance(asked, dict):
            raise EngineError(400, "the body must be a JSON object")
        return asked

    def chat(self, engine: Engine, body: dict) -> None:
        if body.get("_debug_render_only"):
            raise EngineError(501, NOT_OFFERED)
        if body.get("stream") is False:
            return self.send_json(200, home_engine.whole_chat(engine, body))
        with home_engine.chat_answer(engine, body, True) as response:
            self.start("application/x-ndjson")
            for line in engine_wire.streamed_answer(home_engine.events_in(response), str(body.get("model") or ""), body.get("tools")):
                self.send_line(line)

    def passed_on(self, engine: Engine, method: str, path: str, data: bytes) -> None:
        if not NATIVE_PATHS.fullmatch(path) or ".." in unquote(path):
            raise EngineError(404, "not found")
        body = self.parsed(data) if data else None
        with home_engine.answer_from(engine, method, path, body, LONGEST_NATIVE_SECONDS) as response:
            self.start(response.headers.get("Content-Type") or "application/json")
            while piece := response.read1(MOST_COPIED_AT_ONCE):
                self.wfile.write(piece)

    def start(self, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.has_started = True

    def send_line(self, line: dict) -> None:
        self.wfile.write(json.dumps(line, ensure_ascii=False).encode() + b"\n")
        self.wfile.flush()

    def send_json(self, status: int, answer: dict) -> None:
        data = json.dumps(answer, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    secret_scrub.guard_output()
    key = os.environ.get(KEY_SETTING, "")
    if not key:
        sys.exit(f"{KEY_SETTING} is not set, so the engine bridge won't start")
    Bridge(int(os.environ[PORT_SETTING]), key).serve_forever()


if __name__ == "__main__":
    main()
