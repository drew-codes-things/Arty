import threading
import time
from collections import deque

MOST_SAMPLES = 50

samples: deque = deque(maxlen=MOST_SAMPLES)
_lock = threading.Lock()


def record(tokens_per_second: float, at: float | None = None) -> None:
    with _lock:
        samples.append((time.time() if at is None else at, float(tokens_per_second)))


def recent(now: float, within_seconds: float, most: int) -> list[float]:
    with _lock:
        fresh = [speed for taken, speed in samples if 0 <= now - taken <= within_seconds]
    return fresh[-most:]


def clear() -> None:
    with _lock:
        samples.clear()
