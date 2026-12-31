import time
from dataclasses import dataclass
from typing import Protocol

import numpy

RATE = 24000
SAMPLE_BYTES = 2
LONG_REPLY = ("Mm, that sounds like a nice day. I like it when the evening is quiet and there is time to talk about nothing much at all. "
              "What else happened?")


@dataclass(frozen=True)
class Said:
    sound: bytes
    text: str = ""
    is_over: bool = False


class Talk(Protocol):

    def step(self, heard: bytes) -> Said: ...


class Engine(Protocol):
    frame_samples: int

    def talk(self) -> Talk: ...

    def close(self) -> None: ...


class StandInTalk:
    LOUD = 700
    QUIET_FRAMES = 3

    def __init__(self, words: list[str], frame_samples: int, step_seconds: float):
        self.words, self.frame_samples, self.step_seconds = words, frame_samples, step_seconds
        self.left: list[str] = []
        self.quiet = 0
        self.was_spoken_to = False
        self.silence = bytes(frame_samples * SAMPLE_BYTES)
        self.random = numpy.random.default_rng(1)

    def babble(self) -> bytes:
        murmur = numpy.convolve(self.random.standard_normal(self.frame_samples), numpy.ones(6) / 6, "same")
        rise_and_fall = 0.3 + 0.7 * numpy.abs(numpy.sin(numpy.linspace(0, numpy.pi, self.frame_samples)))
        return numpy.clip(murmur * rise_and_fall * 9000, -32767, 32767).astype("<i2").tobytes()

    def step(self, heard: bytes) -> Said:
        time.sleep(self.step_seconds)
        if numpy.sqrt(numpy.mean(numpy.square(numpy.frombuffer(heard, "<i2").astype(float)))) > self.LOUD:
            self.was_spoken_to, self.quiet, self.left = True, 0, []
            return Said(self.silence)
        self.quiet += 1
        if self.was_spoken_to and self.quiet >= self.QUIET_FRAMES:
            self.was_spoken_to, self.left = False, list(self.words)
        return Said(self.babble(), self.left.pop(0)) if self.left else Said(self.silence)


class StandIn:
    frame_samples = 3200

    def __init__(self, reply: str = LONG_REPLY, step_seconds: float = 0.0):
        self.words = [f"{word} " for word in reply.split()]
        self.step_seconds = step_seconds

    def talk(self) -> StandInTalk:
        return StandInTalk(self.words, self.frame_samples, self.step_seconds)

    def close(self) -> None:
        self.words = []
