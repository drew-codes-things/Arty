import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "made-up-engine-key"
MODEL = "Quill-8B-Q4"
SAID = "A clear sky at noon is blue."


class ChatEngine(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, key: str = "", refuses_extras: bool = False, uses_tools: bool = True, models=(MODEL,), window: int = 0):
        super().__init__(("127.0.0.1", 0), ChatHandler)
        self.key, self.refuses_extras, self.uses_tools, self.models, self.window = key, refuses_extras, uses_tools, models, window
        self.asked, self.heard, self.said, self.broken = [], [], SAID, ""
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def root(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    @property
    def address(self) -> str:
        return f"{self.root}/v1"

    def close(self) -> None:
        self.shutdown()
        self.server_close()


class ChatHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def reply(self, status: int, answer) -> None:
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def is_refused(self) -> bool:
        self.server.heard.append((self.command, self.path, self.headers.get("Authorization", "")))
        if self.server.key and self.headers.get("Authorization") != f"Bearer {self.server.key}":
            self.reply(401, {"error": {"message": "bad key"}})
            return True
        return False

    def do_GET(self):
        if self.is_refused():
            return None
        if self.path != "/v1/models":
            return self.reply(404, {"error": {"message": "no such page"}})
        window = {"max_model_len": self.server.window} if self.server.window else {}
        return self.reply(200, {"data": [{"id": name, **window} for name in self.server.models]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.is_refused():
            return None
        if self.path == "/v1/embeddings":
            return self.reply(200, {"data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]})
        self.server.asked.append(body)
        if self.server.refuses_extras and "chat_template_kwargs" in body:
            return self.reply(400, {"error": {"message": "unknown field chat_template_kwargs"}})
        if self.server.broken == "redirect":
            return self.reply(302, {"error": {"message": "moved"}})
        if self.server.broken == "status":
            return self.reply(500, {"error": {"message": "the request exceeds the available context size"}})
        message, reason = {"role": "assistant", "content": self.server.said}, "stop"
        if body.get("tools") and self.server.uses_tools and body["messages"][-1]["role"] == "user":
            name = body["tools"][0]["function"]["name"]
            call = {"id": "x1", "type": "function", "function": {"name": name, "arguments": '{"library": "Quillmere"}'}}
            message, reason = {"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls"
        if not body.get("stream"):
            return self.reply(200, {"choices": [{"message": message, "finish_reason": reason}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
        return self.stream(message, reason)

    def stream(self, message: dict, reason: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        text = message["content"] or ""
        self.event({"choices": [{"delta": {"reasoning_content": "Skies."}}]})
        for piece in filter(None, (text[:7], text[7:])):
            self.event({"choices": [{"delta": {"content": piece}}]})
        for index, call in enumerate(message.get("tool_calls") or []):
            self.event({"choices": [{"delta": {"tool_calls": [{"index": index, **call}]}}]})
        if self.server.broken == "cut":
            return
        self.event({"choices": [{"delta": {}, "finish_reason": reason}]})
        self.event({"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
        self.wfile.write(b"data: [DONE]\n\n")

    def event(self, content: dict) -> None:
        self.wfile.write(f"data: {json.dumps(content)}\n\n".encode())
        self.wfile.flush()


class NativeEngine(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, models=("quill:8b",)):
        super().__init__(("127.0.0.1", 0), NativeHandler)
        self.models, self.heard = models, []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    root = ChatEngine.root
    close = ChatEngine.close


class NativeHandler(BaseHTTPRequestHandler):
    reply = ChatHandler.reply
    log_message = ChatHandler.log_message

    def do_GET(self):
        self.server.heard.append(self.path)
        answers = {"/api/version": {"version": "0.1"}, "/api/tags": {"models": [{"name": name, "size": 5_000_000_000} for name in self.server.models]}}
        return self.reply(200, answers[self.path]) if self.path in answers else self.reply(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.heard.append(self.path)
        if self.path != "/api/chat":
            return self.reply(404, {"error": "not found"})
        lines = [{"model": body["model"], "message": {"role": "assistant", "content": piece}, "done": piece == "blue."} for piece in ("It is ", "blue.")]
        if body.get("stream") is False:
            return self.reply(200, {**lines[1], "message": {"role": "assistant", "content": "It is blue."}})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        return self.wfile.write(b"".join(json.dumps(line).encode() + b"\n" for line in lines))
