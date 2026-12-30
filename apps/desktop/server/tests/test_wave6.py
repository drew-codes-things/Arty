import json
import sys
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server
from process import brain
from test_brain import FakeStream, delta

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}
BRAIN = "http://brain:8081/v1"


class Answer:
    def __init__(self, status_code, body):
        self.status_code, self.body = status_code, body

    def json(self):
        return self.body


@pytest.fixture
def brain_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain.route, "base", lambda: BRAIN)
    sent = []
    answers = []

    def request(method, url, **kwargs):
        sent.append((method, url, kwargs.get("json"), kwargs.get("params")))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(brain.requests, "request", request)
    return {"sent": sent, "answers": answers}


def test_a_chat_has_one_id_that_stays_the_same_until_a_new_conversation(brain_calls):
    first = brain.chat_id()
    assert first and brain.chat_id() == first
    brain.reset_history()
    second = brain.chat_id()
    assert second and second != first
    assert brain.chat_id() == second


def test_every_chat_request_carries_the_chat_id_in_the_body_and_the_header(monkeypatch, brain_calls):
    seen = []

    def post(url, json, headers, **kwargs):
        seen.append((json, headers))
        return FakeStream([delta(content="Hi.")])

    monkeypatch.setattr(brain.requests, "post", post)
    list(brain._stream([{"role": "user", "content": "hello"}], None))
    list(brain._stream([{"role": "user", "content": "again"}], None))
    (first_body, first_headers), (second_body, second_headers) = seen
    assert first_body["chat_id"] == brain.chat_id() == second_body["chat_id"]
    assert first_headers["X-Arty-Chat-Id"] == brain.chat_id() == second_headers["X-Arty-Chat-Id"]


def test_a_new_conversation_sends_a_new_chat_id(monkeypatch, brain_calls):
    seen = []
    monkeypatch.setattr(brain.requests, "post", lambda url, json, **kwargs: seen.append(json["chat_id"]) or FakeStream([delta(content="Hi.")]))
    list(brain._stream([], None))
    brain.reset_history()
    list(brain._stream([], None))
    assert seen[0] != seen[1]


def test_held_lists_and_undoes_through_the_brains_held_routes(brain_calls):
    brain_calls["answers"] += [Answer(200, {"held": [{"id": "h1"}]}), Answer(200, {"undone": [{"id": "h1"}]})]
    assert brain.held() == (200, {"held": [{"id": "h1"}]})
    assert brain.undo_held("abc123") == (200, {"undone": [{"id": "h1"}]})
    assert [(method, url) for method, url, *_ in brain_calls["sent"]] == [
        ("GET", f"{BRAIN}/held"), ("POST", f"{BRAIN}/held/abc123/undo")]


def test_nothing_can_ask_the_brain_to_undo_everything(brain_calls):
    with pytest.raises(ValueError):
        brain.undo_held(None)
    assert brain_calls["sent"] == []


@pytest.mark.parametrize("hold_id", [".", "..", "../tasks/1", "%2E", "a/b", "", "ABC", "h1", "x" * 65, "abc def"])
def test_a_hold_id_outside_the_brains_pattern_is_refused_before_a_path_is_built(brain_calls, hold_id):
    with pytest.raises(ValueError):
        brain.undo_held(hold_id)
    assert brain_calls["sent"] == []


@pytest.mark.parametrize("hold_id", ["%2E", "%2E%2E", "..%2Ftasks%2F1", "H1", "x" * 65])
def test_the_local_route_answers_404_for_such_ids_without_asking_the_brain(monkeypatch, hold_id):
    asked = []
    monkeypatch.setattr(arty_server.brain, "undo_held", lambda value: asked.append(value) or (200, {"undone": []}))
    assert client.post(f"/held/{hold_id}/undo", headers=HEADERS).status_code == 404
    assert asked == []


def test_the_wait_is_asked_for_a_reply_of_this_app(brain_calls):
    brain_calls["answers"] += [Answer(200, {"busy": False})]
    brain.wait_estimate()
    assert brain_calls["sent"][0][3] == {"answering": 1}


def test_wait_later_and_cancel_use_the_brains_routes(brain_calls):
    brain_calls["answers"] += [Answer(200, {"busy": True}), Answer(200, {"items": [], "waiting": 0}), Answer(200, {"id": 3})]
    assert brain.wait_estimate() == (200, {"busy": True})
    assert brain.later_items() == (200, {"items": [], "waiting": 0})
    assert brain.cancel_later(3) == (200, {"id": 3})
    assert [(method, url) for method, url, *_ in brain_calls["sent"]] == [
        ("GET", f"{BRAIN}/wait"), ("GET", f"{BRAIN}/later"), ("DELETE", f"{BRAIN}/later/3")]


def test_memory_facts_pass_the_page_and_search_on(brain_calls):
    brain_calls["answers"].append(Answer(200, {"facts": [], "total": 0}))
    brain.memory_facts(limit=8, offset=0, query="tea")
    method, url, _body, params = brain_calls["sent"][0]
    assert (method, url, params) == ("GET", f"{BRAIN}/memory/facts", {"limit": 8, "offset": 0, "q": "tea"})


def test_forgetting_recent_learning_is_a_memory_change(monkeypatch, brain_calls):
    sent = []
    monkeypatch.setattr(brain.requests, "post", lambda url, json, **kwargs: sent.append((url, json)) or Answer(200, {"minutes": 10, "removed": 1}))
    assert brain.change_memory("forget-recent", {"minutes": 10}) == (200, {"minutes": 10, "removed": 1})
    assert sent == [(f"{BRAIN}/memory/forget-recent", {"minutes": 10})]


def test_a_rating_goes_to_the_brain_as_a_desktop_rating(brain_calls):
    brain_calls["answers"].append(Answer(201, {"id": 1}))
    status, _ = brain.rate_reply({"reply": "A redwood.", "message": "Tallest tree?", "rating": "up"})
    assert status == 201
    method, url, body, _params = brain_calls["sent"][0]
    assert (method, url) == ("POST", f"{BRAIN}/ratings")
    assert body == {"reply": "A redwood.", "message": "Tallest tree?", "rating": "up", "client": "desktop"}


def test_a_rating_the_brain_refuses_comes_back_as_its_403(brain_calls):
    brain_calls["answers"].append(Answer(403, {"error": {"message": "not kept"}}))
    assert brain.rate_reply({"reply": "x", "message": "y", "rating": "down"})[0] == 403


def test_an_unreachable_brain_is_an_error_that_says_what_failed(brain_calls):
    brain_calls["answers"].append(requests.ConnectionError("refused"))
    with pytest.raises(brain.BrainError, match="what is held"):
        brain.held()


def test_the_window_asks_the_local_service_and_gets_the_brains_status_back(monkeypatch):
    monkeypatch.setattr(arty_server.brain, "held", lambda: (200, {"held": [{"id": "h1"}]}))
    monkeypatch.setattr(arty_server.brain, "undo_held", lambda hold_id: (409, {"error": {"message": "already ran"}}) if hold_id == "abc123" else (200, {"undone": []}))
    monkeypatch.setattr(arty_server.brain, "wait_estimate", lambda: (200, {"busy": False}))
    monkeypatch.setattr(arty_server.brain, "later_items", lambda: (200, {"items": []}))
    monkeypatch.setattr(arty_server.brain, "cancel_later", lambda item_id: (409, {"error": {"message": "answering"}}))
    monkeypatch.setattr(arty_server.brain, "memory_facts", lambda **kwargs: (200, {"facts": [kwargs]}))
    assert client.get("/held", headers=HEADERS).json() == {"held": [{"id": "h1"}]}
    assert client.post("/held/abc123/undo", headers=HEADERS).status_code == 409
    assert client.post("/held/undo", headers=HEADERS).status_code in (404, 405)
    assert client.get("/wait", headers=HEADERS).json() == {"busy": False}
    assert client.get("/later", headers=HEADERS).json() == {"items": []}
    assert client.delete("/later/3", headers=HEADERS).status_code == 409
    assert client.get("/memory/facts?limit=8&q=tea", headers=HEADERS).json() == {"facts": [{"limit": 8, "offset": 0, "query": "tea"}]}
    assert client.get("/held").status_code == 403


def test_the_window_rates_a_reply_through_the_local_service(monkeypatch):
    rated = []
    monkeypatch.setattr(arty_server.brain, "rate_reply", lambda body: rated.append(body) or (403, {"error": {"message": "private"}}))
    answer = client.post("/rating", json={"reply": "x", "message": "y", "rating": "up"}, headers=HEADERS)
    assert answer.status_code == 403
    assert rated == [{"reply": "x", "message": "y", "rating": "up"}]
    assert client.post("/rating", json={"reply": "x", "rating": "sideways"}, headers=HEADERS).status_code == 422


def test_a_brain_that_cannot_be_reached_is_a_502_with_the_reason(monkeypatch):
    def down():
        raise brain.BrainError("Couldn't check what is held: refused")

    monkeypatch.setattr(arty_server.brain, "held", down)
    answer = client.get("/held", headers=HEADERS)
    assert answer.status_code == 502
    assert "what is held" in answer.json()["error"]["message"]


def test_forgetting_recent_learning_waits_longer_than_the_brains_own_wait(monkeypatch, brain_calls):
    timeouts = []
    monkeypatch.setattr(brain.requests, "post", lambda url, json, timeout, **kwargs: timeouts.append(timeout) or Answer(200, {"removed": 0}))
    brain.change_memory("forget-recent", {"minutes": 10})
    brain.change_memory("add", {"entity": "Rowan", "fact": "Likes tea"})
    assert timeouts[0] >= 75 and timeouts[0] > timeouts[1]


def test_a_forget_that_times_out_is_a_504_not_a_failure_to_reach_arty(monkeypatch, brain_calls):
    def slow(*args, **kwargs):
        raise requests.Timeout("read timed out")

    monkeypatch.setattr(brain.requests, "post", slow)
    with pytest.raises(brain.BrainTimeout):
        brain.change_memory("forget-recent", {"minutes": 10})
    answer = client.post("/memory/forget-recent", json={"minutes": 10}, headers=HEADERS)
    assert answer.status_code == 504
    assert "in time" in answer.json()["error"]["message"]


def test_a_rating_can_be_taken_back_by_its_id(monkeypatch, brain_calls):
    brain_calls["answers"].append(Answer(200, {"id": 7}))
    assert brain.delete_rating(7) == (200, {"id": 7})
    assert brain_calls["sent"][0][:2] == ("DELETE", f"{BRAIN}/ratings/7")
    seen = []
    monkeypatch.setattr(arty_server.brain, "delete_rating", lambda rating_id: seen.append(rating_id) or (200, {"id": rating_id}))
    assert client.delete("/rating/7", headers=HEADERS).status_code == 200
    assert client.delete("/rating/x", headers=HEADERS).status_code == 422
    assert seen == [7]


def corrupt(path, how):
    path.unlink(missing_ok=True)
    if how == "binary":
        path.write_bytes(b"\xff\xfe\x00bad")
    elif how == "two lines":
        path.write_text("abc\ndef")
    elif how == "huge":
        path.write_text("a" * 100000)
    elif how == "directory":
        path.mkdir()


@pytest.mark.parametrize("how", ["binary", "two lines", "huge", "directory"])
def test_a_damaged_chat_id_file_never_breaks_a_turn_and_the_id_stays_the_same(brain_calls, how, capsys):
    corrupt(brain._chat_id_path(), how)
    first = brain.chat_id()
    assert brain.CHAT_ID_PATTERN.fullmatch(first)
    assert brain.chat_id() == first
    brain.reset_history()
    assert brain.chat_id() != first


def test_a_chat_id_that_cannot_be_saved_is_kept_in_memory(monkeypatch, brain_calls):
    def refuse(path, text):
        raise PermissionError("read only")

    monkeypatch.setattr(brain, "write_private", refuse)
    first = brain.chat_id()
    assert brain.chat_id() == first


@pytest.fixture
def rounds(monkeypatch):
    monkeypatch.setattr(brain.tools, "definitions", lambda request_text=None: [])
    monkeypatch.setattr(brain.tools, "describe", lambda name, arguments: ("looking", "computer"))
    monkeypatch.setattr(brain.tools, "needs_ok", lambda name, arguments, consented: None)
    monkeypatch.setattr(brain.tools, "run", lambda name, arguments, card=None: "14 degrees")
    replies = []

    def stream(messages, offer, lead=""):
        reply = replies.pop(0)
        if reply.get("content"):
            yield lead + reply["content"]
        return reply

    monkeypatch.setattr(brain, "_stream", stream)
    monkeypatch.setattr(brain, "load_history", lambda: [])
    return replies


def tool_call():
    return {"id": "call_1", "type": "function", "function": {"name": "computer_open", "arguments": "{}"}}


def test_a_tool_turn_hands_back_only_the_last_rounds_words_for_rating(rounds):
    rounds += [{"content": "Let me check the weather.", "tool_calls": [tool_call()]},
               {"content": "It is 14 degrees and sunny in Leeds today, with light wind."}]
    pieces = list(brain.llm_stream("weather in Leeds?"))
    last = [piece for piece in pieces if isinstance(piece, brain.LastRound)]
    assert [piece.text for piece in last] == ["It is 14 degrees and sunny in Leeds today, with light wind."]


def test_a_plain_reply_hands_back_its_own_words(rounds):
    rounds += [{"content": "Hi there."}]
    assert [piece.text for piece in brain.llm_stream("hi") if isinstance(piece, brain.LastRound)] == ["Hi there."]


def test_the_done_event_carries_the_last_rounds_words(monkeypatch):
    def reply(user_text, note="", arty_started=False):
        yield "Let me check the weather. "
        yield brain.Activity("looking", "computer")
        yield "It is 14 degrees."
        yield brain.LastRound("It is 14 degrees.")

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: None)
    events = [json.loads(line) for line in arty_server._stream_reply("weather?", speak=False)]
    assert events[-1]["type"] == "done"
    assert events[-1]["rate_text"] == "It is 14 degrees."


def test_a_saved_turn_keeps_the_last_rounds_words_and_sends_nothing_extra_to_the_brain(monkeypatch, tmp_path):
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    brain.save_turn("weather?", "Let me check. It is 14 degrees.", rate_text="It is 14 degrees.")
    brain.save_turn("hi", "Hello.")
    saved = brain.load_history()
    assert saved[1]["rate_text"] == "It is 14 degrees."
    assert "rate_text" not in saved[3]
    sent, _ = brain._as_sent(saved)
    assert all(set(message) == {"role", "content", "time"} for message in sent)


def test_the_stream_saves_the_last_round_unless_the_reply_was_cut_off(monkeypatch):
    saved = []

    def reply(user_text, note="", arty_started=False):
        yield "It is 14 degrees."
        yield brain.LastRound("It is 14 degrees.")

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(kwargs))
    list(arty_server._stream_reply("weather?", speak=False))
    assert saved[0]["rate_text"] == "It is 14 degrees."


def test_a_reply_cut_off_after_its_last_round_saves_no_rate_text(monkeypatch):
    saved = []

    def reply(user_text, note="", arty_started=False):
        yield "It is 14 degrees."
        yield brain.LastRound("It is 14 degrees.")
        arty_server._stream["stop_at"] = 0
        yield "And tomorrow it will be warmer."

    monkeypatch.setattr(arty_server.brain, "llm_stream", reply)
    monkeypatch.setattr(arty_server.brain, "save_turn", lambda *args, **kwargs: saved.append(kwargs))
    events = [json.loads(line) for line in arty_server._stream_reply("weather?", speak=False)]
    assert events[-1]["type"] == "interrupted"
    assert "rate_text" not in saved[0]


def test_share_links_use_the_brains_routes(brain_calls):
    made = {"id": 9, "path": "/shared/abc"}
    brain_calls["answers"] += [Answer(201, made), Answer(200, {"shares": [made]}), Answer(200, {"ok": True})]
    assert brain.create_share({"kind": "later", "id": 4, "hours": 24}) == (201, made)
    assert brain.shares() == (200, {"shares": [made]})
    assert brain.revoke_share(9) == (200, {"ok": True})
    assert [(method, url, body) for method, url, body, _params in brain_calls["sent"]] == [
        ("POST", f"{BRAIN}/shares", {"kind": "later", "id": 4, "hours": 24}), ("GET", f"{BRAIN}/shares", None),
        ("DELETE", f"{BRAIN}/shares/9", None)]


def test_the_window_shares_through_the_local_service(monkeypatch):
    asked = []
    monkeypatch.setattr(arty_server.brain, "create_share", lambda body: asked.append(body) or (409, {"error": {"message": "not done"}}))
    monkeypatch.setattr(arty_server.brain, "shares", lambda: (200, {"shares": []}))
    monkeypatch.setattr(arty_server.brain, "revoke_share", lambda share_id: (404, {"ok": False}) if share_id == 5 else (200, {"ok": True}))
    assert client.post("/shares", json={"kind": "later", "id": 4, "hours": 24}, headers=HEADERS).status_code == 409
    assert client.post("/shares", json={"kind": "later", "id": 4}, headers=HEADERS).status_code == 409
    assert asked == [{"kind": "later", "id": 4, "hours": 24}, {"kind": "later", "id": 4}]
    assert client.get("/shares", headers=HEADERS).json() == {"shares": []}
    assert client.delete("/shares/5", headers=HEADERS).status_code == 404
    assert client.delete("/shares/6", headers=HEADERS).status_code == 200
    assert client.get("/shares").status_code == 403
    assert client.post("/shares", json={"kind": "later", "id": 4}).status_code == 403


@pytest.mark.parametrize("body", [{"kind": "chat", "id": 4}, {"kind": "later"}, {"kind": "later", "id": 4, "hours": 0},
                                  {"kind": "later", "id": 4, "hours": 721}, {"kind": "later", "id": 4, "files": ["x"]}])
def test_the_local_service_refuses_a_bad_share_without_asking_the_brain(monkeypatch, body):
    asked = []
    monkeypatch.setattr(arty_server.brain, "create_share", lambda sent: asked.append(sent) or (201, {}))
    assert client.post("/shares", json=body, headers=HEADERS).status_code == 422
    assert asked == []
