import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

import arty_server
from process import brain

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}


def fake_brain(monkeypatch, status=200, answer=None):
    calls = []

    def call(method, path, what, body=None, params=None):
        calls.append((method, path, body))
        return status, answer if answer is not None else {"ok": True}

    monkeypatch.setattr(brain, "_brain_call", call)
    return calls


def test_the_quiet_hours_are_read_and_saved_through_the_brain(monkeypatch):
    calls = fake_brain(monkeypatch, answer={"enabled": False})
    assert client.get("/quiet-hours", headers=HEADERS).json() == {"enabled": False}
    body = {"enabled": True, "timezone": "UTC", "windows": [{"days": ["mon"], "start": "22:00", "end": "07:00"}]}
    assert client.put("/quiet-hours", headers=HEADERS, json=body).status_code == 200
    assert calls == [("GET", "/quiet-hours", None), ("PUT", "/quiet-hours", body)]


def test_watchers_are_listed_added_changed_and_deleted_through_the_brain(monkeypatch):
    calls = fake_brain(monkeypatch)
    client.get("/watchers", headers=HEADERS)
    client.post("/watchers", headers=HEADERS, json={"kind": "disk_space", "name": "Disk"})
    client.put("/watchers/4", headers=HEADERS, json={"enabled": False})
    client.delete("/watchers/4", headers=HEADERS)
    assert calls == [("GET", "/watchers", None), ("POST", "/watchers", {"kind": "disk_space", "name": "Disk"}),
                     ("PUT", "/watchers/4", {"enabled": False}), ("DELETE", "/watchers/4", None)]


def test_a_refusal_from_the_brain_reaches_the_window_with_its_status(monkeypatch):
    fake_brain(monkeypatch, status=400, answer={"error": {"message": "at least 5"}})
    answered = client.post("/watchers", headers=HEADERS, json={"kind": "model_server", "name": "x", "interval_minutes": 1})
    assert (answered.status_code, answered.json()["error"]["message"]) == (400, "at least 5")


def test_the_brain_being_away_is_a_502(monkeypatch):
    def down(*arguments, **keywords):
        raise brain.BrainError("Couldn't read the watchers: no route")

    monkeypatch.setattr(brain, "_brain_call", down)
    assert client.get("/watchers", headers=HEADERS).status_code == 502


def test_a_watcher_id_must_be_a_number(monkeypatch):
    fake_brain(monkeypatch)
    assert client.delete("/watchers/abc", headers=HEADERS).status_code == 422
