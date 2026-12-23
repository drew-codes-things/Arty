import http.server
import json
import threading

MODEL_NAME = "made-up-model"


class FakeEngine:
    def __init__(self, reply=None, sees: bool = False):
        self.reply = reply or (lambda body: ("I don't know.", []))
        self.capabilities = ["completion", "tools", *(["vision"] if sees else [])]
        self.requests: list = []
        engine = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def do_GET(self):
                self.send({"models": [{"name": MODEL_NAME, "size": 1}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if self.path == "/api/show":
                    self.send({"capabilities": engine.capabilities, "details": {"parameter_size": "8B"}, "model_info": {}})
                    return
                engine.requests.append(body)
                content, calls = ("{}", []) if body.get("format") is not None else engine.reply(body)
                message = {"role": "assistant", "content": content,
                           "tool_calls": [{"function": {"name": name, "arguments": arguments}} for name, arguments in calls]}
                self.send({"message": message, "done": True, "done_reason": "stop"})

            def send(self, answer: dict):
                data = json.dumps(answer).encode() + b"\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
