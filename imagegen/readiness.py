import logging
import threading
from dataclasses import dataclass, field

from imagegen.checks import CheckUnavailable, PictureRefused, WishRefused
from imagegen.errors import GpuOutOfMemory
from imagegen.generator import Busy, GpuNotFree

TEST_PROMPT = "a red apple on a wooden table, simple flat illustration"
RETRY_SECONDS = 300
CHECKING = "checking"
READY = "ready"
NOT_READY = "not_ready"
STARTING_REASON = "the image model is being checked with a test picture"
NO_CHECK_REASON = "no picture check: {problem}"
REFUSED_TEST_REASON = "failed the test picture: the picture check refused a harmless test picture"
OUT_OF_MEMORY_REASON = "not enough VRAM for it: {problem}"
NO_ROOM_REASON = "not enough VRAM for it right now: {problem}"
BUSY_REASON = "could not make the test picture yet: {problem}"
REFUSED_WISH_REASON = "failed the test picture: the word list refused a harmless wish"
BROKEN_REASON = "failed the test picture: {kind}"
CHECKING_AGAIN = "; checking again in {minutes} minutes"

log = logging.getLogger("imagegen")


@dataclass
class Outcome:
    ready: bool
    reason: str = ""
    try_again: bool = False
    measured: dict = field(default_factory=dict)


def outcome_of_test_picture(generator, side: int) -> Outcome:
    try:
        generator.try_out(TEST_PROMPT, side)
    except CheckUnavailable as error:
        return Outcome(False, NO_CHECK_REASON.format(problem=error), error.may_come_back)
    except WishRefused:
        return Outcome(False, REFUSED_WISH_REASON, True)
    except PictureRefused:
        return Outcome(False, REFUSED_TEST_REASON)
    except GpuOutOfMemory as error:
        return Outcome(False, OUT_OF_MEMORY_REASON.format(problem=error))
    except GpuNotFree as error:
        return Outcome(False, NO_ROOM_REASON.format(problem=error), True, {"vram_free_mb": error.free_mb})
    except Busy as error:
        return Outcome(False, BUSY_REASON.format(problem=error), True)
    except Exception as error:
        log.error("the test picture failed: %s", type(error).__name__)
        return Outcome(False, BROKEN_REASON.format(kind=type(error).__name__))
    return Outcome(True, measured={"vram_peak_mb": generator.backend.peak_vram_mb()})


class Readiness:
    def __init__(self, generator=None, side: int = 0, problem: str = "", retry_seconds: float = RETRY_SECONDS):
        self.generator, self.side, self.retry_seconds = generator, side, retry_seconds
        self.state = NOT_READY if problem else CHECKING
        self.reason = problem or STARTING_REASON
        self.measured = {}
        self.stopped = threading.Event()

    def is_ready(self) -> bool:
        return self.state == READY

    def check_once(self) -> Outcome:
        outcome = outcome_of_test_picture(self.generator, self.side)
        self.measured.update({key: value for key, value in outcome.measured.items() if value is not None})
        if outcome.ready:
            self.state, self.reason = READY, ""
            log.info("the image model passed its test picture and is ready")
        else:
            minutes = max(1, round(self.retry_seconds / 60))
            self.state = NOT_READY
            self.reason = outcome.reason + (CHECKING_AGAIN.format(minutes=minutes) if outcome.try_again else "")
            log.error("the image model is not ready: %s", self.reason)
        return outcome

    def check_until_settled(self) -> None:
        if self.state != CHECKING:
            return
        while self.check_once().try_again and not self.stopped.wait(self.retry_seconds):
            continue

    def start(self) -> threading.Thread:
        watcher = threading.Thread(target=self.check_until_settled, name="image-readiness", daemon=True)
        watcher.start()
        return watcher
