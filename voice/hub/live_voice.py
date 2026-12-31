import json
import logging
import os
import time
from collections.abc import Callable

from devices import write_private_json

FILE_NAME = "live_voice.json"
MAX_NOTE_CHARS = 300
TOLD_SECONDS = 60
NOTHING_KNOWN = {"available": False, "ready": False, "note": ""}

log = logging.getLogger("my-voice")


def checked_status(body) -> dict | None:
    if not isinstance(body, dict) or not isinstance(body.get("note"), str):
        return None
    if not all(isinstance(body.get(name), bool) for name in ("available", "ready")):
        return None
    return {"available": body["available"], "ready": body["ready"], "note": body["note"][:MAX_NOTE_CHARS]}


class LiveVoice:

    def __init__(self, folder: str, clock: Callable[[], float] = time.monotonic):
        self.path = os.path.join(folder, FILE_NAME)
        self.clock = clock
        self.status = dict(NOTHING_KNOWN)
        self.told_at = 0.0

    @property
    def is_on(self) -> bool:
        try:
            with open(self.path, "r", encoding="utf-8") as file:
                return json.load(file).get("enabled") is True
        except FileNotFoundError:
            return False
        except (OSError, ValueError, AttributeError) as error:
            log.warning("couldn't read the switch of the live voice, so it is off: %r", error)
            return False

    def set(self, enabled: bool) -> None:
        write_private_json(self.path, {"enabled": enabled})

    def told(self, status: dict) -> None:
        self.status, self.told_at = status, self.clock()

    def state(self) -> dict:
        is_fresh = self.clock() - self.told_at <= TOLD_SECONDS
        return {**(self.status if is_fresh else NOTHING_KNOWN), "on": self.is_on}
