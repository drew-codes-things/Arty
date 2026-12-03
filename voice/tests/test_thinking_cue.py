import asyncio
import io
import os
import sys
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")

import pytest

from thinking_cue import DEFAULT_CUE_SECONDS, MIN_CUE_SECONDS, ThinkingCue, acknowledgement_wav, cue_seconds_from


class Scene:

    def __init__(self):
        self.log = []
        self.release_sleep = asyncio.Event()
        self.release_play = asyncio.Event()
        self.hold_play = False

    async def sleep(self, seconds):
        self.log.append(("sleep", seconds))
        await self.release_sleep.wait()

    async def play(self):
        self.log.append("play")
        if self.hold_play:
            await self.release_play.wait()
        self.log.append("played")

    async def stop(self):
        self.log.append("stop")

    def cue(self, delay=1.8):
        return ThinkingCue(delay, self.play, self.stop, self.sleep)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_it_fires_once_after_the_threshold():
    async def run():
        scene = Scene()
        cue = scene.cue(1.8)
        cue.start()
        await settle()
        assert scene.log == [("sleep", 1.8)]
        scene.release_sleep.set()
        await settle()
        await cue.answer_began()
        return scene.log, cue.fired

    log, fired = asyncio.run(run())
    assert log == [("sleep", 1.8), "play", "played"]
    assert fired == 1


def test_it_never_fires_when_the_answer_starts_before_the_threshold():
    async def run():
        scene = Scene()
        cue = scene.cue()
        cue.start()
        await settle()
        await cue.answer_began()
        scene.release_sleep.set()
        await settle()
        return scene.log, cue.fired

    log, fired = asyncio.run(run())
    assert "play" not in log and "stop" not in log
    assert fired == 0


def test_the_answer_cuts_the_cue_off_at_once_and_it_does_not_come_back():
    async def run():
        scene = Scene()
        scene.hold_play = True
        cue = scene.cue()
        cue.start()
        scene.release_sleep.set()
        await settle()
        assert cue.playing
        await cue.answer_began()
        scene.release_play.set()
        await settle()
        return scene.log, cue.playing, cue.fired

    log, playing, fired = asyncio.run(run())
    assert log == [("sleep", 1.8), "play", "stop"]
    assert not playing
    assert fired == 1


def test_a_cue_that_has_already_finished_is_not_stopped_again():
    async def run():
        scene = Scene()
        cue = scene.cue()
        cue.start()
        scene.release_sleep.set()
        await settle()
        await cue.answer_began()
        return scene.log

    assert "stop" not in asyncio.run(run())


def test_abandoning_the_turn_cancels_a_waiting_cue():
    async def run():
        scene = Scene()
        cue = scene.cue()
        cue.start()
        await settle()
        cue.abandon()
        scene.release_sleep.set()
        await settle()
        return scene.log

    assert "play" not in asyncio.run(run())


def test_with_the_real_clock_a_fast_answer_is_never_interrupted():
    async def run():
        plays = []

        async def play():
            plays.append(time.monotonic())

        async def stop():
            plays.append("stop")

        cue = ThinkingCue(0.2, play, stop)
        cue.start()
        await asyncio.sleep(0.05)
        await cue.answer_began()
        await asyncio.sleep(0.3)
        return plays

    assert asyncio.run(run()) == []


def test_the_cue_is_a_short_quiet_valid_wav():
    with wave.open(io.BytesIO(acknowledgement_wav())) as reader:
        seconds = reader.getnframes() / reader.getframerate()
        peak = max(abs(int.from_bytes(reader.readframes(reader.getnframes())[i:i + 2], "little", signed=True))
                   for i in range(0, reader.getnframes() * 2, 2))
    assert 0.2 < seconds < 0.6
    assert peak < 0.2 * 32767


@pytest.mark.parametrize("environment,expected", [
    ({}, DEFAULT_CUE_SECONDS),
    ({"THINKING_CUE": "off"}, None),
    ({"THINKING_CUE": "FALSE"}, None),
    ({"THINKING_CUE_SECONDS": "2.5"}, 2.5),
    ({"THINKING_CUE_SECONDS": "0"}, MIN_CUE_SECONDS),
    ({"THINKING_CUE_SECONDS": "soon"}, DEFAULT_CUE_SECONDS),
])
def test_the_settings(environment, expected):
    assert cue_seconds_from(environment) == expected
