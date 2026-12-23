import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import remote  # noqa: E402

FOLDER = Path(__file__).resolve().parent
KEY = "made-up-engine-key-0123456789"


@pytest.mark.parametrize(("key", "sent"), [(KEY, f"Bearer {KEY}"), ("", None)])
def test_a_request_to_the_engine_carries_the_key_when_there_is_one(monkeypatch, key, sent):
    monkeypatch.setattr(remote, "ENGINE_KEY", key)
    request = remote.engine_request("http://127.0.0.1:11438/api/embed", {"model": "m"})
    assert json.loads(request.data) == {"model": "m"}
    assert request.get_header("Content-type") == "application/json"
    assert request.unredirected_hdrs.get("Authorization") == sent
    assert "Authorization" not in request.headers


@pytest.mark.parametrize("server", ["research_server.py", "workspace_server.py"])
def test_the_tool_servers_ask_the_engine_only_that_way(server):
    source = (FOLDER / server).read_text()
    assert "engine_request(f\"{ARTY_ENGINE_URL}/api/" in source
    assert "Request(f\"{ARTY_ENGINE_URL}" not in source
