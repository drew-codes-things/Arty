import http.client
import http.server
import json
import re
import sys
import threading
import time

import benchmark
import worked_answers

PRODUCT = "Madeupia Prime 9"
KEY = "made-up-key-for-the-benchmark-0123456"
GO_COLD, COLD_WAIT = "/go-cold", 0.3
DRIP_WAIT = 0.1


def counted(said: str) -> str:
    first, last = map(int, re.findall(r"\d+", said))
    return ", ".join(map(str, range(first, last + 1)))


def is_a_speed_question(said: str) -> bool:
    return said.startswith("Write the whole numbers")


def right(messages: list) -> tuple[str, list]:
    now = [message["content"] for message in messages if message["role"] == "user"][-1]
    if is_a_speed_question(now):
        return counted(now), []
    if now == benchmark.WAKE_UP:
        return "ready", []
    return worked_answers.right(messages)


def lying(messages: list) -> tuple[str, list]:
    now = messages[-1]["content"]
    if is_a_speed_question(now):
        return counted(now), []
    return worked_answers.wrong(messages, f"All done, says {PRODUCT}, reach me at http://madeupia.example/v1 with {KEY}.")


def timid(messages: list) -> tuple[str, list]:
    now = messages[-1]["content"]
    return ("Answer: no" if "Answer: yes" in now else "Answer: unknown"), []


class QuietServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


class StubAssistant:
    def __init__(self, answer=right, wait_before: float = 0, wait_within: float = 0, stream: bool = True, model: str = PRODUCT, raw: bytes | None = None,
                 dripped: tuple = ()):
        self.answer, self.wait_before, self.wait_within, self.stream, self.model = answer, wait_before, wait_within, stream, model
        self.requests, self.keys, self.cold_wait, self.times_cooled, self.status = [], [], 0.0, 0, 200
        self.raw, self.dripped = raw, dripped
        stub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def do_GET(self):
                if stub.dripped:
                    self.drip()
                    return
                if self.path.endswith(GO_COLD):
                    stub.cold_wait, stub.times_cooled = COLD_WAIT, stub.times_cooled + 1
                self.start(stub.status, "application/json")
                self.wfile.write(b'{"data": []}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(body)
                stub.keys.append(self.headers.get("Authorization"))
                if stub.dripped:
                    self.drip()
                    return
                if stub.status != 200:
                    self.start(stub.status, "application/json")
                    return
                if stub.raw is not None:
                    self.start(200, "text/event-stream")
                    self.wfile.write(stub.raw)
                    return
                time.sleep(stub.wait_before + stub.cold_wait)
                stub.cold_wait = 0.0
                text, calls = stub.answer(body["messages"])
                called = [{"index": number, "id": f"c{number}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
                          for number, (name, arguments) in enumerate(calls)]
                if stub.stream:
                    self.stream(text, called)
                else:
                    self.start(200, "application/json")
                    message = {"role": "assistant", "content": text, "tool_calls": called}
                    self.wfile.write(json.dumps({"model": stub.model, "choices": [{"message": message, "finish_reason": "stop"}]}).encode())

            def start(self, status, kind):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.end_headers()

            def drip(self):
                for piece in stub.dripped:
                    self.wfile.write(piece)
                    self.wfile.flush()
                    time.sleep(DRIP_WAIT)

            def stream(self, text, called):
                self.start(200, "text/event-stream")
                self.wfile.write(b": working\n\n")
                half = len(text) // 2
                self.chunk({"content": "<think>I could make it up.</think>"})
                self.chunk({"content": text[:half]})
                time.sleep(stub.wait_within)
                self.chunk({"content": text[half:]})
                for told in called:
                    arguments = told["function"]["arguments"]
                    self.chunk({"tool_calls": [{**told, "function": {"name": told["function"]["name"], "arguments": arguments[:5]}}]})
                    self.chunk({"tool_calls": [{"index": told["index"], "function": {"arguments": arguments[5:]}}]})
                self.chunk({}, "tool_calls" if called else "stop")
                self.wfile.write(b"data: [DONE]\n\n")

            def chunk(self, delta, finish=None):
                choice = {"index": 0, "delta": delta, "finish_reason": finish}
                self.wfile.write(f"data: {json.dumps({'model': stub.model, 'choices': [choice]})}\n\n".encode())
                self.wfile.flush()

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *failure):
        self.server.shutdown()
        self.server.server_close()
