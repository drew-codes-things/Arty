import asyncio
import time

import pytest

from test_duplex_orders import JumpingLoop

THREAD_SECONDS = 0.01


@pytest.fixture
def clock_without_load(monkeypatch):
    loops = [JumpingLoop()]

    def new_loop():
        loops.append(JumpingLoop())
        return loops[-1]

    async def at_once(work, *details, **named):
        await asyncio.sleep(THREAD_SECONDS)
        return work(*details, **named)

    monkeypatch.setattr(asyncio.events, "new_event_loop", new_loop)
    monkeypatch.setattr(asyncio, "to_thread", at_once)
    monkeypatch.setattr(JumpingLoop, "run_in_executor", lambda loop, _executor, work, *details: loop.create_task(at_once(work, *details)), raising=False)
    monkeypatch.setattr(time, "monotonic", lambda: loops[-1].time())
    monkeypatch.setattr(time, "time", lambda: loops[-1].time())
    yield
    loops[0].close()
