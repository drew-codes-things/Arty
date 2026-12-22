import logging
import threading
import time

import turn_limits

log = logging.getLogger("brain")

LONGEST_WAIT_SECONDS = 120
CHECK_EVERY_SECONDS = 0.5
busy_checks: list = []


def is_replying() -> bool:
    return any(check() for check in busy_checks)


def wait_for_the_reply(longest: float = LONGEST_WAIT_SECONDS, sleep=None, clock=None) -> bool:
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    deadline = clock() + longest
    while is_replying():
        if clock() >= deadline:
            log.info("a reply is still being written after %.0f s; delivering anyway", longest)
            return False
        sleep(CHECK_EVERY_SECONDS)
    return True


def deliver_after_the_reply(deliver, *args, name: str = "delivery", start=None, **kwargs):
    if not is_replying():
        deliver(*args, **kwargs)
        return

    deliver = turn_limits.carrying(deliver)

    def wait_then_deliver():
        wait_for_the_reply()
        try:
            deliver(*args, **kwargs)
        except Exception:
            log.exception("%s failed after waiting for the reply", name)
    (start or start_thread)(wait_then_deliver, name)


def start_thread(work, name: str):
    threading.Thread(target=work, name=name, daemon=True).start()
