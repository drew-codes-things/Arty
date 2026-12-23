import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import isolated_state

isolated_state.isolate()
for setting in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(setting, "test")

import online_calls  # noqa: E402
import online_models  # noqa: E402
import store  # noqa: E402

KEY = "made-up-key-for-tests-4417"
CHAT, MESSAGES = online_models.CHAT_STYLE, online_models.MESSAGES_STYLE
STYLES = (CHAT, MESSAGES)
MODEL = "vendor/big-model"
PROVIDER = "acme"
NAME = online_models.full_name(PROVIDER, MODEL)
PROMPT_TOKENS, WRITTEN_TOKENS = 100, 20


def chat_whole(text="", calls=(), reason="stop"):
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = [{"id": f"x{index}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
                                 for index, (name, arguments) in enumerate(calls)]
    return {"choices": [{"message": message, "finish_reason": reason}],
            "usage": {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": WRITTEN_TOKENS}}


def messages_whole(text="", calls=(), reason="end_turn"):
    blocks = [{"type": "text", "text": text}] if text else []
    blocks += [{"type": "tool_use", "id": f"x{index}", "name": name, "input": arguments}
               for index, (name, arguments) in enumerate(calls)]
    return {"type": "message", "content": blocks, "stop_reason": reason,
            "usage": {"input_tokens": PROMPT_TOKENS - 30, "cache_read_input_tokens": 30, "output_tokens": WRITTEN_TOKENS}}


def halves(text):
    middle = len(text) // 2
    return [piece for piece in (text[:middle], text[middle:]) if piece]


def chat_events(text="", calls=()):
    events = [{"choices": [{"delta": {"content": piece}}]} for piece in halves(text)]
    for index, (name, arguments) in enumerate(calls):
        first, *rest = halves(json.dumps(arguments))
        events.append({"choices": [{"delta": {"tool_calls": [{"index": index, "id": f"x{index}", "function": {
            "name": name, "arguments": first}}]}}]})
        events += [{"choices": [{"delta": {"tool_calls": [{"index": index, "function": {"arguments": piece}}]}}]} for piece in rest]
    events.append({"choices": [{"delta": {}, "finish_reason": "tool_calls" if calls else "stop"}]})
    events.append({"choices": [], "usage": {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": WRITTEN_TOKENS}})
    return [json.dumps(event) for event in events] + ["[DONE]"]


def messages_events(text="", calls=()):
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": PROMPT_TOKENS, "output_tokens": 1}}}]
    if text:
        events.append({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
        events.append({"type": "ping"})
        events += [{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": piece}} for piece in halves(text)]
        events.append({"type": "content_block_stop", "index": 0})
    for index, (name, arguments) in enumerate(calls, start=1):
        events.append({"type": "content_block_start", "index": index,
                       "content_block": {"type": "tool_use", "id": f"x{index}", "name": name, "input": {}}})
        events += [{"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": piece}}
                   for piece in halves(json.dumps(arguments))]
    events.append({"type": "message_delta", "delta": {"stop_reason": "tool_use" if calls else "end_turn"},
                   "usage": {"output_tokens": WRITTEN_TOKENS}})
    events.append({"type": "message_stop"})
    return [json.dumps(event) for event in events]


WHOLE = {CHAT: chat_whole, MESSAGES: messages_whole}
EVENTS = {CHAT: chat_events, MESSAGES: messages_events}


class Script:
    def __init__(self, text="", calls=(), status=200, body=None, cut_after=None, wait=0.0, headers=None, hang=0.0):
        self.text, self.calls, self.status, self.body = text, calls, status, body
        self.cut_after, self.wait, self.headers, self.hang = cut_after, wait, headers or {}, hang


class FakeProvider:
    def __init__(self, style):
        self.style, self.scripts, self.seen = style, [], []
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with fake.lock:
                    fake.seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
                    script = fake.scripts.pop(0) if fake.scripts else Script("Default answer.")
                time.sleep(script.wait)
                try:
                    fake.reply(self, script, body.get("stream"))
                except OSError:
                    return

            def log_message(self, *_):
                return
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.address = f"http://127.0.0.1:{self.server.server_port}/v1"

    def reply(self, handler, script, streams):
        if script.body is not None or not streams:
            data = script.body if script.body is not None else json.dumps(WHOLE[self.style](script.text, script.calls)).encode()
        else:
            events = EVENTS[self.style](script.text, script.calls)[:script.cut_after]
            data = "".join(f"event: x\r\ndata: {event}\r\n\r\n" for event in events).encode()
        handler.send_response(script.status)
        for name, value in script.headers.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(data)
        time.sleep(script.hang)

    def bodies(self):
        return [seen["body"] for seen in self.seen]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def provider_settings(address, style, /, **changes):
    prices = {name: changes.pop(name) for name in ("input_price", "output_price") if name in changes}
    return {"name": "Acme", "address": address, "style": style, "key": KEY, "timeout_seconds": 1,
            "models": [{"model": MODEL, "label": "Acme Big", **prices}], **changes}


class OnlineCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.settings_file = self.folder / "secrets" / "online-models.json"
        for patch in (unittest.mock.patch.dict(os.environ, {online_models.FILE_SETTING: str(self.settings_file)}),
                      unittest.mock.patch.object(online_calls, "_tool_refusals", {}),
                      unittest.mock.patch.object(store, "DB_FILE", str(self.folder / "state" / "arty.db"))):
            patch.start()
            self.addCleanup(patch.stop)

    def provider(self, style=CHAT, *scripts, **changes):
        fake = FakeProvider(style)
        self.addCleanup(fake.close)
        fake.scripts = list(scripts)
        online_models.save_provider(PROVIDER, provider_settings(fake.address, style, **changes))
        return fake
