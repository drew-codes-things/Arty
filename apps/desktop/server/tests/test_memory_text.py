import sys
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arty_server
from process import brain
from test_wave6 import BRAIN, HEADERS, Answer, brain_calls  # noqa: F401

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
TEXT = "## Rowan\n- Likes tea\n"


def test_the_memory_text_calls_go_to_the_brains_routes(brain_calls):
    brain_calls["answers"].extend([Answer(200, {"text": TEXT, "version": "v1"}), Answer(409, {"text": TEXT, "version": "v2"}),
                                   Answer(200, {"versions": []}), Answer(200, {"text": TEXT}), Answer(200, {"saved_version": 3})])
    assert brain.memory_text() == (200, {"text": TEXT, "version": "v1"})
    assert brain.save_memory_text({"text": TEXT, "version": "v1"}) == (409, {"text": TEXT, "version": "v2"})
    assert brain.memory_versions() == (200, {"versions": []})
    assert brain.memory_version(1) == (200, {"text": TEXT})
    assert brain.rollback_memory(1, {"version": "v2"}) == (200, {"saved_version": 3})
    assert [(method, url, body) for method, url, body, _ in brain_calls["sent"]] == [
        ("GET", f"{BRAIN}/memory/text", None),
        ("PUT", f"{BRAIN}/memory/text", {"text": TEXT, "version": "v1"}),
        ("GET", f"{BRAIN}/memory/versions", None),
        ("GET", f"{BRAIN}/memory/versions/1", None),
        ("POST", f"{BRAIN}/memory/versions/1/rollback", {"version": "v2"}),
    ]


def test_a_brain_that_cannot_be_reached_is_an_error(brain_calls):
    brain_calls["answers"].append(requests.ConnectionError("down"))
    with pytest.raises(brain.BrainError):
        brain.memory_text()


def test_the_window_edits_the_memory_text_through_the_local_service(monkeypatch):
    sent = []
    monkeypatch.setattr(arty_server.brain, "memory_text", lambda: (200, {"text": TEXT, "version": "v1"}))
    monkeypatch.setattr(arty_server.brain, "save_memory_text", lambda body: sent.append(("save", body)) or (409, {"text": TEXT, "version": "v2"}))
    monkeypatch.setattr(arty_server.brain, "memory_versions", lambda: (200, {"versions": [{"id": 1}]}))
    monkeypatch.setattr(arty_server.brain, "memory_version", lambda version_id: (200, {"version": {"id": version_id}}))
    monkeypatch.setattr(arty_server.brain, "rollback_memory", lambda version_id, body: sent.append(("rollback", version_id, body)) or (200, {}))
    assert client.get("/memory/text", headers=HEADERS).json() == {"text": TEXT, "version": "v1"}
    stale = client.put("/memory/text", json={"text": "## Rowan\n", "version": "v1"}, headers=HEADERS)
    assert (stale.status_code, stale.json()["version"]) == (409, "v2")
    assert client.get("/memory/versions", headers=HEADERS).json() == {"versions": [{"id": 1}]}
    assert client.get("/memory/versions/4", headers=HEADERS).json() == {"version": {"id": 4}}
    assert client.post("/memory/versions/4/rollback", json={"version": "v2"}, headers=HEADERS).status_code == 200
    assert client.get("/memory/versions/x", headers=HEADERS).status_code == 422
    assert client.put("/memory/text", json={"text": 5, "version": "v1"}, headers=HEADERS).status_code == 422
    assert client.get("/memory/text").status_code == 403
    assert client.put("/memory/text", json={"text": "", "version": "v1"}).status_code == 403
    confirmed = client.put("/memory/text", json={"text": "", "version": "v1", "confirm_large_delete": True}, headers=HEADERS)
    assert confirmed.status_code == 409
    assert sent == [("save", {"text": "## Rowan\n", "version": "v1", "confirm_large_delete": False}), ("rollback", 4, {"version": "v2"}),
                    ("save", {"text": "", "version": "v1", "confirm_large_delete": True})]
