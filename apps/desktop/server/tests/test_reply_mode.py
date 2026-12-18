import json
import queue
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain
from process.notice import Notice
from process.wake_words import SharedWakeWords

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}


class FakeStream:
    status_code = 200

    def iter_lines(self, decode_unicode=False):
        yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {"content": "Hi."}, "finish_reason": None}]})
        yield "data: [DONE]"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def sent_to_the_brain(monkeypatch, thinking):
    sent = {}

    def record(*args, **kwargs):
        sent.update(kwargs["json"])
        return FakeStream()

    monkeypatch.setattr(brain.requests, "post", record)
    list(brain._stream([{"role": "user", "content": "hi"}], None, thinking=thinking))
    return sent


def recorded_replies(monkeypatch):
    seen = []

    def reply(user_text, note="", arty_started=False, thinking=None, spoken=False):
        seen.append((user_text, thinking))
        yield "Done."

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: None)
    return seen


def test_the_chosen_reply_mode_goes_to_the_brain_as_a_real_boolean(monkeypatch):
    assert sent_to_the_brain(monkeypatch, True)[brain.THINKING_FIELD] is True
    assert sent_to_the_brain(monkeypatch, False)[brain.THINKING_FIELD] is False


def test_the_reply_mode_goes_under_the_field_name_the_brain_reads(monkeypatch):
    assert sent_to_the_brain(monkeypatch, True)["arty_thinking"] is True
    assert sent_to_the_brain(monkeypatch, False)["arty_thinking"] is False


def test_with_no_reply_mode_the_brain_is_sent_nothing_and_decides_as_before(monkeypatch):
    assert brain.THINKING_FIELD not in sent_to_the_brain(monkeypatch, None)


def test_every_round_of_a_tool_turn_carries_the_reply_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain.tools, "definitions", lambda request_text=None: [])
    monkeypatch.setattr(brain.tools, "describe", lambda name, arguments: ("opening it", "computer"))
    monkeypatch.setattr(brain.tools, "needs_ok", lambda name, arguments, consented: None)
    monkeypatch.setattr(brain.tools, "run", lambda name, arguments, card=None: "opened")
    rounds = [{"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "computer_open", "arguments": "{}"}}]},
              {"content": "Opened it."}]
    asked = []

    def stream(messages, offer, lead="", thinking=None):
        asked.append(thinking)
        reply = rounds.pop(0)
        if reply.get("content"):
            yield lead + reply["content"]
        return reply

    monkeypatch.setattr(brain, "_stream", stream)
    list(brain.llm_stream("open dolphin", thinking=True))
    assert asked == [True, True]


def test_a_typed_chat_passes_the_reply_mode_on(monkeypatch):
    seen = recorded_replies(monkeypatch)
    client.post("/chat/stream", json={"text": "hi", "speak": False, "thinking": True}, headers=HEADERS)
    client.post("/chat/stream", json={"text": "and again", "speak": False}, headers=HEADERS)
    assert seen == [("hi", True), ("and again", None)]


def test_without_a_reply_mode_the_reply_loop_calls_on_as_it_always_did(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain.tools, "definitions", lambda request_text=None: [])
    asked = []
    real_reply = brain.llm_stream

    def stream(messages, offer, lead=""):
        asked.append(lead)
        yield "Hi."
        return {"content": "Hi."}

    def reply(user_text, note="", arty_started=False):
        yield from real_reply(user_text, note=note, arty_started=arty_started)

    monkeypatch.setattr(brain, "_stream", stream)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    response = client.post("/chat/stream", json={"text": "hi", "speak": False}, headers=HEADERS)
    assert response.status_code == 200
    assert asked == [""]


def test_a_reply_mode_that_is_not_a_real_boolean_is_refused(monkeypatch):
    seen = recorded_replies(monkeypatch)
    for value in ("yes", 1, "true"):
        response = client.post("/chat/stream", json={"text": "hi", "speak": False, "thinking": value}, headers=HEADERS)
        assert response.status_code == 422
    assert seen == []


def test_a_spoken_question_from_the_mic_button_carries_the_reply_mode(monkeypatch):
    seen = recorded_replies(monkeypatch)

    def heard(max_seconds, look=False, thinking=None):
        yield from arty_server._reply_to("what's on today", look, thinking)

    monkeypatch.setattr(arty_server, "_auto_stream", heard)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    client.get("/listen/auto?thinking=true", headers=HEADERS)
    client.get("/listen/auto", headers=HEADERS)
    assert seen == [("what's on today", True), ("what's on today", None)]


class OnePhrase:
    def __init__(self, *args, **kwargs):
        self.events = queue.Queue()
        self.events.put(("phrase", b"audio"))

    def open(self):
        return self

    def close(self):
        pass


def looked_at_the_screen(monkeypatch):
    monkeypatch.setattr(arty_server.computer, "computer_look", lambda question: "A web page with a login form.")
    monkeypatch.setattr(arty_server.tools, "screen_read_before_the_reply", lambda: None)


def test_a_screen_look_is_sent_without_thinking_whatever_was_chosen(monkeypatch):
    seen = recorded_replies(monkeypatch)
    looked_at_the_screen(monkeypatch)
    for thinking in (True, False, None):
        client.post("/chat/stream", json={"text": "what's this?", "speak": False, "look": True, "thinking": thinking},
                    headers=HEADERS)
    assert seen == [("what's this?", False)] * 3


def test_a_spoken_screen_look_is_sent_without_thinking(monkeypatch):
    seen = recorded_replies(monkeypatch)
    looked_at_the_screen(monkeypatch)

    def heard(max_seconds, look=False, thinking=None):
        yield from arty_server._reply_to("what's this?", look, thinking)

    monkeypatch.setattr(arty_server, "_auto_stream", heard)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    client.get("/listen/auto?look=true&thinking=true", headers=HEADERS)
    assert seen == [("what's this?", False)]


def test_explaining_copied_text_is_sent_without_thinking(monkeypatch):
    seen = recorded_replies(monkeypatch)
    client.post("/chat/stream", json={"text": "Explain this", "speak": False, "copied": True, "thinking": True},
                headers=HEADERS)
    assert seen == [("Explain this", False)]


def test_copied_must_be_a_real_boolean(monkeypatch):
    seen = recorded_replies(monkeypatch)
    response = client.post("/chat/stream", json={"text": "hi", "speak": False, "copied": "no"}, headers=HEADERS)
    assert response.status_code == 422
    assert seen == []


def test_a_wake_word_request_is_sent_without_thinking(monkeypatch, tmp_path):
    seen = recorded_replies(monkeypatch)
    monkeypatch.setattr(arty_server, "Ear", OnePhrase)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    monkeypatch.setattr(arty_server, "transcribe_audio", lambda *args, **kwargs: "Arty, what's the time")
    monkeypatch.setattr(arty_server, "WAKE_LIST", SharedWakeWords(None, None, tmp_path / "wake_words.json"))
    client.get("/wake/listen?timeout=5", headers=HEADERS)
    assert len(seen) == 1 and seen[0][1] is False


def test_a_notice_reply_is_sent_without_thinking(monkeypatch):
    seen = recorded_replies(monkeypatch)
    notice = Notice("back", 30)
    monkeypatch.setattr(arty_server, "take_notice", lambda notice_id: notice)
    client.post("/notice/reply", json={"id": 1, "speak": False}, headers=HEADERS)
    assert seen == [(notice.said(), False)]


def test_the_listen_thinking_query_takes_only_true_or_false(monkeypatch):
    seen = recorded_replies(monkeypatch)

    def heard(max_seconds, look=False, thinking=None):
        yield from arty_server._reply_to("hello", look, thinking)

    monkeypatch.setattr(arty_server, "_auto_stream", heard)
    monkeypatch.setattr(arty_server, "whisper", lambda: None)
    for value in ("1", "0", "yes", "on", "True", "FALSE", ""):
        assert client.get(f"/listen/auto?thinking={value}", headers=HEADERS).status_code == 422, value
    assert client.get("/listen/auto?thinking=false", headers=HEADERS).status_code == 200
    assert seen == [("hello", False)]
