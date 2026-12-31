import asyncio
import io
import time
import wave
from collections.abc import AsyncIterator

import numpy

RATE = 16000
MIC_RATE = 48000
TICK_SECONDS = 0.04
TICK = round(RATE * TICK_SECONDS)
LARGEST = 32767
AUDIBLE_LEVEL = 0.01
ECHO_DELAY_TICKS = 3
ECHO_LEVEL = 0.15
LOUD_ECHO_LEVEL = 0.4
NOISE_LEVEL = 0.012
GAP_SECONDS = 0.6


def samples_of(wav: bytes) -> tuple[numpy.ndarray, int]:
    with wave.open(io.BytesIO(wav)) as reader:
        return numpy.frombuffer(reader.readframes(reader.getnframes()), "<i2") / LARGEST, reader.getframerate()


def at_rate(samples: numpy.ndarray, source: int, wanted: int = RATE) -> numpy.ndarray:
    count = round(len(samples) * wanted / source)
    return numpy.interp(numpy.arange(count) * source / wanted, numpy.arange(len(samples)), samples) if count else numpy.zeros(0)


class Room:

    def __init__(self, has_echo: bool = False, has_noise: bool = False, seed: int = 1):
        self.echo_level, self.has_noise = LOUD_ECHO_LEVEL if has_echo else ECHO_LEVEL, has_noise
        self.rng = numpy.random.default_rng(seed)
        self.to_say = numpy.zeros(0)
        self.to_play = numpy.zeros(0)
        self.played = [numpy.zeros(TICK)] * ECHO_DELAY_TICKS
        self.was_audible: list[bool] = []
        self.is_open = True
        self.ticked = asyncio.Event()

    @property
    def now(self) -> int:
        return len(self.was_audible)

    async def play(self, wav: bytes) -> None:
        self.to_play = numpy.concatenate((self.to_play, at_rate(*samples_of(wav))))
        while len(self.to_play) and self.is_open:
            await self.next_tick()

    async def play_stream(self, sounds: AsyncIterator[bytes], rate: int) -> bool:
        from duplex_talk import SteadyResampler
        steady = SteadyResampler(rate, RATE)
        async for sound in sounds:
            self.to_play = numpy.concatenate((self.to_play, numpy.frombuffer(steady.feed(sound), "<i2") / LARGEST))
        return True

    async def stop(self) -> None:
        self.to_play = numpy.zeros(0)

    async def state(self, name: str, text: str = "", seconds: float = 0) -> None:
        return None

    async def wake_changed(self, enabled: bool) -> None:
        return None

    async def duplex_changed(self, status: dict) -> None:
        return None

    async def next_tick(self) -> None:
        await self.ticked.wait()

    @staticmethod
    def taken(waiting: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
        piece = waiting[:TICK]
        return numpy.concatenate((piece, numpy.zeros(TICK - len(piece)))), waiting[TICK:]

    def tick(self) -> bytes:
        said, self.to_say = self.taken(self.to_say)
        out, self.to_play = self.taken(self.to_play)
        self.played.append(out)
        self.was_audible.append(bool(numpy.abs(out).max() > AUDIBLE_LEVEL))
        said = said + self.played[-1 - ECHO_DELAY_TICKS] * self.echo_level
        if self.has_noise:
            said = said + self.rng.standard_normal(TICK) * NOISE_LEVEL
        self.ticked.set()
        self.ticked.clear()
        heard = numpy.repeat(numpy.clip(said, -1, 1), MIC_RATE // RATE)
        return (heard * LARGEST).astype("<i2").tobytes()

    async def microphone(self) -> AsyncIterator[bytes]:
        began = time.monotonic()
        while self.is_open:
            yield self.tick()
            await asyncio.sleep(max(0.0, began + self.now * TICK_SECONDS - time.monotonic()))

    async def someone_says(self, wav: bytes) -> tuple[int, int]:
        began = self.now
        self.to_say = at_rate(*samples_of(wav))
        while len(self.to_say):
            await self.next_tick()
        return began, self.now

    async def pass_time(self, seconds: float) -> None:
        until = self.now + round(seconds / TICK_SECONDS)
        while self.now < until:
            await self.next_tick()

    async def sound_after(self, tick: int, most_seconds: float) -> int | None:
        until = tick + round(most_seconds / TICK_SECONDS)
        while self.now < until:
            if True in self.was_audible[tick:]:
                return self.was_audible.index(True, tick)
            await self.next_tick()
        return None

    async def quiet_after(self, tick: int, most_seconds: float) -> int | None:
        gap = round(GAP_SECONDS / TICK_SECONDS)
        until = tick + round(most_seconds / TICK_SECONDS)
        while self.now < until:
            for start in range(tick, self.now - gap + 1):
                if not any(self.was_audible[start:start + gap]):
                    return start
            await self.next_tick()
        return None

    def starts_after(self, tick: int) -> int:
        gap = round(GAP_SECONDS / TICK_SECONDS)
        return sum(self.was_audible[at] and not any(self.was_audible[max(0, at - gap):at]) for at in range(tick, self.now))
