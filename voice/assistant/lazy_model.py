import ctypes
import gc
import threading
import time
from typing import Callable, Generic, TypeVar

Model = TypeVar("Model")
Result = TypeVar("Result")


def trim_malloc() -> None:
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        return


class LazyModel(Generic[Model]):

    def __init__(self, load: Callable[[], Model], idle_seconds: float, clock: Callable[[], float] = time.monotonic,
                 trim: Callable[[], None] = trim_malloc):
        self._load = load
        self._idle_seconds = idle_seconds
        self._clock = clock
        self._trim = trim
        self._lock = threading.Lock()
        self._model: Model | None = None
        self._last_used = 0.0
        self._timer: threading.Timer | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def use(self, work: Callable[[Model], Result]) -> Result:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            try:
                return work(self._model)
            finally:
                self._last_used = self._clock()
                self._arm_idle_timer()

    def unload_if_idle(self, force: bool = False) -> bool:
        with self._lock:
            if self._model is None:
                return False
            if not force and not self._has_been_idle_long_enough():
                return False
            self._model = None
        gc.collect()
        self._trim()
        return True

    def _has_been_idle_long_enough(self) -> bool:
        return self._idle_seconds > 0 and self._clock() - self._last_used >= self._idle_seconds

    def _arm_idle_timer(self) -> None:
        if self._idle_seconds <= 0:
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self._idle_seconds, self.unload_if_idle)
        self._timer.daemon = True
        self._timer.start()
