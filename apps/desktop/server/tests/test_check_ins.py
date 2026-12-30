import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain, notifications

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}
CHAT = "check-in-3-0123456789abcdef"
OPENING = "Hello. How was your day?"
DUE = 1790000000.0


@pytest.fixture
def asked(monkeypatch, tmp_path):
    calls, answers = [], {}

    def call(method, path, what, body=None, **_more):
        calls.append((method, path, body))
        return answers.get(path, (200, {"ok": True}))

    monkeypatch.setattr(brain, "_brain_call", call)
    monkeypatch.setattr(brain, "_history_path", lambda: tmp_path / "history.json")
    monkeypatch.setattr(brain, "_unsaved_chat", {"id": ""})
    monkeypatch.setattr(arty_server, "synthesize", lambda text: (f"voice of {text}".encode(), []))
    arty_server.call.end()
    yield calls, answers
    arty_server.call.end()


def test_the_check_ins_are_read_and_switched(asked):
    calls, answers = asked
    answers["/check-ins"] = 200, {"check_ins": [], "most": 8}
    assert client.get("/check-ins", headers=HEADERS).json() == {"check_ins": [], "most": 8}
    client.get("/check-ins/waiting", headers=HEADERS)
    for step in ("skip", "missed", "declined", "go-on", "pause", "resume"):
        assert client.post(f"/check-ins/3/{step}", headers=HEADERS, json={"due": DUE}).status_code == 200
    client.delete("/check-ins/3", headers=HEADERS)
    assert calls == [("GET", "/check-ins", None), ("GET", "/check-ins/waiting", None),
                     *[("POST", f"/check-ins/3/{step}", {"due": DUE}) for step in ("skip", "missed", "declined")],
                     *[("POST", f"/check-ins/3/{step}", None) for step in ("go-on", "pause", "resume")], ("DELETE", "/check-ins/3", None)]


def test_a_step_that_is_not_one_goes_nowhere(asked):
    assert client.post("/check-ins/3/explode", headers=HEADERS, json={}).status_code == 404
    assert asked[0] == []


def test_starting_one_opens_a_new_chat_with_artys_words(asked):
    calls, answers = asked
    answers["/check-ins/3/start"] = 200, {"id": 3, "chat_id": CHAT, "opening": OPENING}
    brain.save_turn("an older question", "an older answer")
    answer = client.post("/check-ins/3/start", headers=HEADERS, json={"due": DUE, "by": "chat"})
    assert (answer.status_code, answer.json()) == (200, {"opening": OPENING, "audio": ""})
    assert calls == [("POST", "/check-ins/3/start", {"due": DUE, "by": "chat"})]
    assert [(said["role"], said["content"]) for said in brain.load_history()] == [("assistant", OPENING)]
    assert brain.chat_id() == CHAT
    assert not arty_server.call.is_on()


def test_the_opening_goes_along_with_the_answer(asked):
    asked[1]["/check-ins/3/start"] = 200, {"id": 3, "chat_id": CHAT, "opening": OPENING}
    client.post("/check-ins/3/start", headers=HEADERS, json={})
    brain.save_turn("It was fine.", "Good to hear.")
    assert [said["content"] for said in brain._as_sent(brain.load_history())[0]] == [OPENING, "It was fine.", "Good to hear."]
    assert brain.chat_id() == CHAT


def test_an_answered_ring_is_a_call_that_begins_with_the_opening(asked):
    asked[1]["/check-ins/3/start"] = 200, {"id": 3, "chat_id": CHAT, "opening": OPENING}
    answer = client.post("/check-ins/3/start", headers=HEADERS, json={"due": DUE, "by": "call"})
    assert answer.json() == {"opening": OPENING, "audio": base64.b64encode(f"voice of {OPENING}".encode()).decode()}
    assert arty_server.call.is_on()


def test_one_that_no_longer_waits_leaves_the_conversation_alone(asked):
    asked[1]["/check-ins/3/start"] = 409, {"error": {"message": "already started"}}
    brain.save_turn("question", "answer")
    chat = brain.chat_id()
    answer = client.post("/check-ins/3/start", headers=HEADERS, json={"due": DUE, "by": "call"})
    assert (answer.status_code, answer.json()["error"]["message"]) == (409, "already started")
    assert (len(brain.load_history()), brain.chat_id()) == (2, chat)
    assert not arty_server.call.is_on()


@pytest.mark.parametrize("sent", [{"id": 3, "chat_id": "../elsewhere", "opening": OPENING}, {"id": 3, "opening": OPENING}, {"id": 3, "chat_id": CHAT}, []])
def test_an_answer_that_is_no_check_in_changes_nothing(asked, sent):
    asked[1]["/check-ins/3/start"] = 200, sent
    brain.save_turn("question", "answer")
    assert client.post("/check-ins/3/start", headers=HEADERS, json={}).status_code == 502
    assert len(brain.load_history()) == 2


def test_arty_is_told_whether_this_computer_can_ring(asked, monkeypatch):
    monkeypatch.setattr(arty_server.socket, "gethostname", lambda: "Rowan's PC.local")
    client.post("/check-ins/app", headers=HEADERS, json={"calls": True, "in_call": False})
    assert asked[0] == [("POST", "/check-ins/app", {"app": "desktop-Rowan-s-PC.local", "calls": True, "in_call": False})]
    monkeypatch.setattr(arty_server.socket, "gethostname", lambda: "x" * 90)
    client.post("/check-ins/app", headers=HEADERS, json={"calls": False, "in_call": True})
    assert len(asked[0][1][2]["app"]) == 40


def test_a_check_in_that_arty_announces_keeps_its_number(monkeypatch):
    kept = []
    monkeypatch.setattr(notifications, "_record", lambda *given, **more: kept.append(more))
    notifications.record_announcement({"id": 9, "kind": "check_in", "title": "Your check-in is ready", "check_in": 3, "actions": ["start", "skip"]})
    assert (kept[0]["update_kind"], kept[0]["check_in"], kept[0]["actions"]) == ("check_in", 3, ["start", "skip"])
