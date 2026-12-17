import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import pytest

pytest.importorskip("mcp.server.fastmcp")
import remote
import workspace_server as ws

HUB_CALL_SECONDS = 900


def ran_with(monkeypatch, asked: int) -> tuple[int, str]:
    seen = {}

    def remote_text(script, timeout):
        seen.update(script=script, timeout=timeout)
        return 0, "ok"

    monkeypatch.setattr(ws, "remote_text", remote_text)
    ws.run_command("echo hi", timeout_seconds=asked)
    return seen["timeout"], seen["script"]


@pytest.mark.parametrize("asked", [HUB_CALL_SECONDS, 5000, 10 ** 9])
def test_a_command_never_outlives_the_hub_call(monkeypatch, asked):
    timeout, script = ran_with(monkeypatch, asked)
    assert timeout + remote.SSH_GRACE_SECONDS < HUB_CALL_SECONDS
    assert f"timeout {timeout} bash -lc" in script


@pytest.mark.parametrize("asked", [0, -5])
def test_a_command_always_has_a_time_limit(monkeypatch, asked):
    timeout, script = ran_with(monkeypatch, asked)
    assert timeout == 1
    assert "timeout 1 bash -lc" in script


def test_an_ordinary_time_limit_is_kept(monkeypatch):
    assert ran_with(monkeypatch, 120)[0] == 120
