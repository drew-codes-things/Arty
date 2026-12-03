import asyncio
import functools
import io
import math
import struct
import wave
from typing import Awaitable, Callable, Mapping

DEFAULT_CUE_SECONDS = 1.8
MIN_CUE_SECONDS = 0.5
OFF_VALUES = ("off", "0", "false", "no")
SAMPLE_RATE = 22050
CUE_VOLUME = 0.12
NOTE_HZ = (196.0, 247.0)
NOTE_SECONDS = 0.16
GAP_SECONDS = 0.07
FADE_SECONDS = 0.04


def cue_seconds_from(environment: Mapping[str, str]) -> float | None:
    if environment.get("THINKING_CUE", "on").strip().lower() in OFF_VALUES:
        return None
    try:
        seconds = float(environment.get("THINKING_CUE_SECONDS", DEFAULT_CUE_SECONDS))
    except ValueError:
        return DEFAULT_CUE_SECONDS
    return max(MIN_CUE_SECONDS, seconds)


def soft_note(frequency: float) -> list[float]:
    count = int(NOTE_SECONDS * SAMPLE_RATE)
    fade = int(FADE_SECONDS * SAMPLE_RATE)
    samples = []
    for index in range(count):
        envelope = min(1.0, index / fade, (count - index) / fade)
        samples.append(CUE_VOLUME * envelope * math.sin(2 * math.pi * frequency * index / SAMPLE_RATE))
    return samples


@functools.cache
def acknowledgement_wav() -> bytes:
    low, high = NOTE_HZ
    silence = [0.0] * int(GAP_SECONDS * SAMPLE_RATE)
    samples = soft_note(low) + silence + soft_note(high)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SAMPLE_RATE)
        writer.writeframes(b"".join(struct.pack("<h", int(sample * 32767)) for sample in samples))
    return buffer.getvalue()


class ThinkingCue:

    def __init__(self, delay: float, play: Callable[[], Awaitable[None]], stop: Callable[[], Awaitable[None]],
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.delay = delay
        self.play = play
        self.stop = stop
        self.sleep = sleep
        self.answer_started = False
        self.playing = False
        self.fired = 0
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.wait_then_acknowledge())

    async def wait_then_acknowledge(self) -> None:
        await self.sleep(self.delay)
        if self.answer_started or self.fired:
            return
        self.fired += 1
        self.playing = True
        try:
            await self.play()
        finally:
            self.playing = False

    async def answer_began(self) -> None:
        self.answer_started = True
        was_playing = self.playing
        task, self.task = self.task, None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if was_playing:
            await self.stop()

    def abandon(self) -> None:
        self.answer_started = True
        if self.task is not None:
            self.task.cancel()
            self.task = None
