import asyncio
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(__file__))

import pytest

pytest.importorskip("mcp.server.fastmcp")
import workspace_server as ws

SLOW_CALL_SECONDS = 1.0
LOOP_TICK_SECONDS = 0.05
FREE_LOOP_LIMIT_SECONDS = 0.5


def slow_desktop(running: list, overlaps: list):
    guard = threading.Lock()

    def answer(*arguments, **settings):
        with guard:
            running.append(1)
            overlaps.append(len(running) > 1)
        time.sleep(SLOW_CALL_SECONDS)
        with guard:
            running.pop()
        return 0, "1920 1080"
    return answer


def test_a_long_tool_call_leaves_the_event_loop_free_for_pings(monkeypatch):
    monkeypatch.setattr(ws, "remote_text", slow_desktop([], []))

    async def call_and_time_the_loop():
        call = asyncio.create_task(ws.mcp.call_tool("screen_size", {}))
        began = time.monotonic()
        await asyncio.sleep(LOOP_TICK_SECONDS)
        waited = time.monotonic() - began
        await call
        return waited

    assert asyncio.run(call_and_time_the_loop()) < FREE_LOOP_LIMIT_SECONDS


def test_tools_still_run_one_at_a_time(monkeypatch):
    running, overlaps = [], []
    monkeypatch.setattr(ws, "remote_text", slow_desktop(running, overlaps))

    async def three_calls_at_once():
        return await asyncio.gather(*(ws.mcp.call_tool("screen_size", {}) for _ in range(3)))

    results = asyncio.run(three_calls_at_once())
    assert len(results) == 3
    assert overlaps == [False, False, False]


def test_a_look_at_a_file_waits_for_no_other_tool(monkeypatch):
    monkeypatch.setattr(ws, "remote_text", lambda command, **settings: (0, "1\ta"))

    async def look_beside_a_long_call():
        with ws.TOOL_TURN:
            return await asyncio.wait_for(ws.mcp.call_tool("read_file", {"path": "a.txt", "just_a_look": True}), SLOW_CALL_SECONDS)

    assert asyncio.run(look_beside_a_long_call())


def test_the_module_names_are_still_the_plain_functions():
    assert ws.screen_size.__name__ == "screen_size"
    assert not asyncio.iscoroutinefunction(ws.run_command)
