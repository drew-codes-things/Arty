import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}
FORGET_PICTURES = brain.forget_pictures
PICTURE = {"id": "p1", "state": "waiting", "description": "a boat", "made_by": "Drawn by Arty"}


class FakeAnswer:
    def __init__(self, status=200, content=b"", events=()):
        self.status_code, self.content, self.events = status, content, events

    def iter_lines(self, decode_unicode=False):
        yield from (f"data: {json.dumps(event)}" for event in self.events)
        yield "data: [DONE]"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_brain(monkeypatch, answer=None):
    calls = []

    def call(method, path, what, body=None, params=None):
        calls.append((method, path, params))
        return 200, answer or {"ok": True}

    monkeypatch.setattr(brain, "_brain_call", call)
    return calls


def test_a_chat_says_that_this_app_can_show_pictures(monkeypatch):
    sent = {}

    def record(*args, **kwargs):
        sent.update(kwargs["json"])
        return FakeAnswer(events=[{"choices": [{"delta": {"content": "Starting."}}]}])

    monkeypatch.setattr(brain.requests, "post", record)
    list(brain._stream([{"role": "user", "content": "draw me a boat"}], None))
    assert sent["features"] == ["pictures"]


def test_the_picture_of_a_reply_stays_in_its_report():
    assert brain.turn_numbers([{"model": "m", "picture": PICTURE}], 0)["picture"] == PICTURE
    assert "picture" not in brain.turn_numbers([{"model": "m", "picture": "p1"}], 0)


def test_pictures_are_read_and_stopped_through_the_brain(monkeypatch):
    calls = fake_brain(monkeypatch, PICTURE)
    assert client.get("/pictures/p1", headers=HEADERS).json() == PICTURE
    client.post("/pictures/p1/stop", headers=HEADERS)
    client.get("/pictures/status", headers=HEADERS)
    assert calls == [("GET", "/pictures/p1", None), ("POST", "/pictures/p1/stop", None), ("GET", "/pictures/status", None)]


def test_an_id_that_is_not_one_never_reaches_the_brain(monkeypatch):
    calls = fake_brain(monkeypatch)
    for path in ("/pictures/a.b", "/pictures/a.b/image", "/pictures/%3Fx"):
        assert client.get(path, headers=HEADERS).status_code == 400, path
    assert calls == []


def test_the_picture_itself_comes_through_and_is_not_kept(monkeypatch):
    monkeypatch.setattr(brain, "_headers", lambda **extra: {})
    monkeypatch.setattr(brain, "_base", lambda: "http://127.0.0.1:1/v1")
    monkeypatch.setattr(brain.requests, "get", lambda url, **options: FakeAnswer(content=url.encode()))
    answer = client.get("/pictures/p1/image", headers=HEADERS)
    assert (answer.content, answer.headers["cache-control"]) == (b"http://127.0.0.1:1/v1/pictures/p1/image", "no-store")
    monkeypatch.setattr(brain.requests, "get", lambda url, **options: FakeAnswer(status=404))
    assert client.get("/pictures/p1/image", headers=HEADERS).status_code == 502


def test_pictures_need_the_token_of_the_window(monkeypatch):
    calls = fake_brain(monkeypatch)
    assert client.get("/pictures/p1").status_code in (401, 403)
    assert calls == []


def test_a_new_conversation_deletes_the_pictures_of_the_old_one(monkeypatch):
    calls = fake_brain(monkeypatch, {"pictures": [PICTURE]})
    monkeypatch.setattr(brain, "forget_pictures", FORGET_PICTURES)
    monkeypatch.setattr(brain, "_saved_chat_id", lambda: "chat-1")
    monkeypatch.setattr(brain, "_save_history", lambda messages: None)
    monkeypatch.setattr(brain, "_new_chat_id", lambda: "chat-2")

    class AtOnce:
        def __init__(self, target, args, **options):
            self.start = lambda: target(*args)

    monkeypatch.setattr(brain.threading, "Thread", AtOnce)
    brain.reset_history()
    assert calls == [("GET", "/pictures", {"chat": "chat-1"}), ("DELETE", "/pictures/p1", None)]
