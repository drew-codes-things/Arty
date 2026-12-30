import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME = "a-model"
KEY = "a-key-only-for-this-model-0123456789"
SAID = "The login works again."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *arguments):
        return

    def reply(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(json.dumps({"object": "list", "data": [{"id": NAME}]}).encode())

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.asked.append(asked)
        done = sum(message["role"] == "tool" for message in asked["messages"])
        time.sleep(self.server.pause)
        if done < len(self.server.steps):
            name, given = self.server.steps[done]
            call = {"index": 0, "id": f"call_{done}", "type": "function", "function": {"name": name, "arguments": json.dumps(given)}}
            deltas, reason = [{"tool_calls": [call]}], "tool_calls"
        else:
            deltas, reason = [{"content": piece} for piece in self.server.said], "stop"
        chunks = [{"choices": [{"index": 0, "delta": delta}]} for delta in deltas]
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]})
        lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
        self.reply("".join([*lines, "data: [DONE]\n\n"]).encode(), "text/event-stream")


def serving(*steps, said=(SAID,), pause=0):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.steps, server.said, server.pause, server.asked = steps, said, pause, []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def settings_for(server):
    return {"remote_servers": [{"name": "local", "url": f"http://127.0.0.1:{server.server_port}/v1", "key": KEY, "protocol": "openai"}],
            "model": f"outside/local/{NAME}", "update_notice": "off", "context_tokens": "32000"}
