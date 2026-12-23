import contextlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from imagegen.gpu_lock import GpuLock, LockUnreadable
from imagegen.vram import VramUnknown
from imagegen.wall import Wall

SPARE_VRAM_MB = 500
QUEUE_WAIT_SECONDS = 120
DEADLINE_SECONDS = 150
SECONDS_TO_LOAD_RENDER_AND_CHECK = 40
RESERVED_MESSAGE = ("the graphics card is reserved for another job right now ({holder}), so no picture was made; "
                    "chat is not affected, try the picture again later")
UNREADABLE_LOCK_MESSAGE = "{problem}, so the card may be reserved and no picture was made; chat is not affected"
NO_ROOM_MESSAGE = ("only {free} MB of the graphics card is free and a picture needs {needed} MB beside the chat model, "
                   "so no picture was made; chat is not affected, try again in a minute")
UNKNOWN_ROOM_MESSAGE = "the free room on the graphics card could not be read ({problem}), so no picture was made"
BUSY_MESSAGE = "another picture is still being made; pictures are made one at a time"

log = logging.getLogger("imagegen")


class Busy(Exception):
    pass


class GpuNotFree(Exception):
    def __init__(self, message: str, free_mb: int | None = None, needed_mb: int | None = None):
        super().__init__(message)
        self.free_mb, self.needed_mb = free_mb, needed_mb


class TooLate(Busy):
    pass


class Abandoned(Exception):
    pass


def always_wanted() -> bool:
    return True


@dataclass(frozen=True)
class CheckedPicture:
    png: bytes
    found: dict[str, str]


class Job:
    def __init__(self, seconds: float, clock, still_wanted):
        self.seconds, self.clock, self.still_wanted = seconds, clock, still_wanted
        self.ends_at = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self.ends_at - self.clock())

    def go_on(self, step: str, needs_seconds: float = 0.0) -> None:
        if not self.still_wanted():
            raise Abandoned(f"the caller hung up before the {step}")
        if self.remaining() <= needs_seconds:
            raise TooLate(f"the picture could not be ready within {self.seconds:.0f} s")


class Generator:
    def __init__(self, lock: GpuLock, backend, *, wall: Wall, spare_mb: int = SPARE_VRAM_MB,
                 queue_wait_seconds: float = QUEUE_WAIT_SECONDS, deadline_seconds: float = DEADLINE_SECONDS,
                 clock=time.monotonic):
        self.lock, self.backend, self.wall = lock, backend, wall
        self.spare_mb = spare_mb
        self.queue_wait_seconds, self.deadline_seconds = queue_wait_seconds, deadline_seconds
        self.clock = clock
        self.one_at_a_time = threading.Lock()

    def needed_vram_mb(self) -> int:
        return self.backend.needed_vram_mb() + self.spare_mb

    def generate(self, prompt: str, width: int, height: int, count: int, still_wanted=always_wanted) -> list[CheckedPicture]:
        self.wall.refuse_when_not_ready()
        prompt = self.wall.readable(prompt)
        self.wall.refuse_by_words(prompt)
        with self.turn(still_wanted) as job:
            self.wall.refuse_by_meaning(prompt)
            images = self.render_beside_the_chat_model(prompt, width, height, count, job, self.wall.refuse_by_meaning)
            job.go_on("picture check")
            pictures = [CheckedPicture(image, self.wall.refuse_picture(image)) for image in images]
            job.go_on("answer")
            return pictures

    def try_out(self, prompt: str, side: int) -> None:
        self.wall.refuse_when_not_ready()
        self.wall.refuse_by_words(prompt)
        with self.turn(always_wanted) as job:
            [image] = self.render_beside_the_chat_model(prompt, side, side, 1, job, self.wall.refuse_by_words)
            self.wall.refuse_test_picture(image)

    @contextlib.contextmanager
    def turn(self, still_wanted):
        job = Job(self.deadline_seconds, self.clock, still_wanted)
        if not self.one_at_a_time.acquire(timeout=min(self.queue_wait_seconds, job.remaining())):
            raise Busy(BUSY_MESSAGE)
        try:
            job.go_on("check of the wish", SECONDS_TO_LOAD_RENDER_AND_CHECK)
            self.refuse_when_the_card_is_reserved()
            self.refuse_without_room_beside_the_chat_model()
            yield job
        finally:
            self.one_at_a_time.release()

    def refuse_when_the_card_is_reserved(self) -> None:
        try:
            holder = self.lock.holder_name()
        except LockUnreadable as error:
            raise Busy(UNREADABLE_LOCK_MESSAGE.format(problem=error)) from error
        if holder:
            raise Busy(RESERVED_MESSAGE.format(holder=holder))

    def refuse_without_room_beside_the_chat_model(self) -> None:
        needed = self.needed_vram_mb()
        try:
            free = self.backend.free_vram_mb()
        except VramUnknown as error:
            raise GpuNotFree(UNKNOWN_ROOM_MESSAGE.format(problem=error), None, needed) from error
        if free < needed:
            raise GpuNotFree(NO_ROOM_MESSAGE.format(free=free, needed=needed), free, needed)

    def render_beside_the_chat_model(self, prompt: str, width: int, height: int, count: int, job: Job,
                                     refuse_drawn: Callable[[str], None]) -> list[bytes]:
        job.go_on("load", SECONDS_TO_LOAD_RENDER_AND_CHECK)
        self.refuse_when_the_card_is_reserved()
        self.refuse_without_room_beside_the_chat_model()
        started = self.clock()
        try:
            self.backend.load()
            log.info("image model ready in %.1f s", self.clock() - started)
            job.go_on("render")
            drawn = self.wall.readable(self.backend.fitted(prompt))
            if drawn != prompt:
                self.wall.refuse_by_words(drawn)
                refuse_drawn(drawn)
            rendered = self.clock()
            images = self.backend.render(drawn, width, height, count, lambda: job.go_on("last step"))
            log.info("rendered %d picture(s) at %dx%d in %.1f s, peak %d MB of VRAM in use", count, width, height,
                     self.clock() - rendered, self.backend.peak_vram_mb())
            return images
        finally:
            self.backend.free()
            log.info("picture done")
