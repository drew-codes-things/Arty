import json
import logging
import statistics
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Callable, Mapping

END_OF_SPEECH_TO_FIRST_WORD = "end_of_speech_to_first_word"
INTERRUPTION_TO_SILENCE = "interruption_to_silence"
KEPT_PER_NAME = 200
MILLISECONDS = 1000

log = logging.getLogger("arty-voice")


class VoiceTimings:

    def __init__(self, path: Path | None = None, keep: int = KEPT_PER_NAME, wall: Callable[[], float] = time.time):
        self.path = path
        self.wall = wall
        self.kept: defaultdict[str, deque[float]] = defaultdict(lambda: deque(maxlen=keep))
        self.file_failed = False

    def record(self, name: str, seconds: float) -> None:
        milliseconds = round(seconds * MILLISECONDS, 1)
        self.kept[name].append(milliseconds)
        log.info("timing %s: %.0f ms", name, milliseconds)
        self.write(name, milliseconds)

    def write(self, name: str, milliseconds: float) -> None:
        if self.path is None:
            return
        line = json.dumps({"at": self.wall(), "name": name, "ms": milliseconds})
        try:
            with open(self.path, "a", encoding="utf-8") as timings_file:
                timings_file.write(line + "\n")
        except OSError as error:
            if not self.file_failed:
                log.warning("can't write voice timings to %s, keeping them in memory only: %s", self.path, error)
            self.file_failed = True

    def recent(self, name: str) -> list[float]:
        return list(self.kept.get(name, ()))

    def summary(self, name: str) -> dict:
        values = self.recent(name)
        if not values:
            return {"count": 0}
        return {"count": len(values), "median_ms": statistics.median(values), "slowest_ms": max(values),
                "last_ms": values[-1]}


def timings_from_settings(settings: Mapping[str, str]) -> VoiceTimings:
    raw = settings.get("VOICE_TIMINGS_FILE", "").strip()
    return VoiceTimings(Path(raw) if raw else None)
