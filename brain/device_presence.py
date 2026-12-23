import math
import threading
import time
from dataclasses import dataclass

import allow_cards
import remote_sessions
import store
from api_support import ApiError

ROUTE = ["v1", "device", "in-use"]
IN_USE_SECONDS = 120
OWN_KEY_DEVICES = ("iphone", "android", "desktop", "web")
FIELDS = frozenset({"in_use", "seconds_ago", "via"})
HERE, ELSEWHERE, EVERYWHERE = "here", "elsewhere", "everywhere"
ONLY_THESE_FIELDS = "send only in_use (true or false), seconds_ago (a number, 0 for now) and via"
BAD_IN_USE = "in_use must be true or false"
BAD_SECONDS = "seconds_ago must be a number of seconds, 0 for now"
WHICH_DEVICE = f"with Arty's own key, say which device this is in via: {', '.join(OWN_KEY_DEVICES)}"


@dataclass(frozen=True)
class Device:
    id: str
    name: str


def device_of(caller: remote_sessions.Caller, via) -> Device | None:
    if caller.key_id != remote_sessions.MAIN_KEY_ID:
        return Device(caller.key_id, caller.name)
    if isinstance(via, str) and via in OWN_KEY_DEVICES:
        return Device(f"{remote_sessions.MAIN_KEY_ID}:{via}", allow_cards.SURFACES[via])
    return None


class Presence:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.touched: dict[str, tuple[float, Device]] = {}

    def note(self, device: Device, seconds_ago: float) -> None:
        with self.lock:
            self.touched.pop(device.id, None)
            self.touched[device.id] = (self.clock() - seconds_ago, device)

    def forget(self, device_id: str) -> None:
        with self.lock:
            self.touched.pop(device_id, None)

    def held(self) -> Device | None:
        with self.lock:
            oldest = self.clock() - IN_USE_SECONDS
            self.touched = {name: seen for name, seen in self.touched.items() if seen[0] > oldest}
            newest = max(reversed(self.touched.values()), key=lambda seen: seen[0], default=None)
        return newest[1] if newest is not None else None


presence = Presence()


def is_seconds(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def offered(card: dict, asker: Device | None, held: Device | None) -> dict:
    if card["state"] != allow_cards.PENDING:
        return {**card, "offer": None, "offered_to": None}
    if held is None:
        return {**card, "offer": EVERYWHERE, "offered_to": None}
    return {**card, "offer": HERE if held == asker else ELSEWHERE, "offered_to": held.name}


def with_offers(cards: list[dict], asker: Device | None) -> list[dict]:
    held = presence.held()
    return [offered(card, asker, held) for card in cards]


def note_in_use(caller: remote_sessions.Caller, request: dict) -> dict:
    if set(request) - FIELDS:
        raise ApiError(400, ONLY_THESE_FIELDS)
    in_use, seconds_ago = request.get("in_use"), request.get("seconds_ago", 0)
    if not isinstance(in_use, bool):
        raise ApiError(400, BAD_IN_USE)
    if not is_seconds(seconds_ago):
        raise ApiError(400, BAD_SECONDS)
    device = device_of(caller, request.get("via"))
    if device is None:
        raise ApiError(400, WHICH_DEVICE)
    if in_use:
        presence.note(device, seconds_ago)
    else:
        presence.forget(device.id)
    return answer_for(device)


def answer_for(device: Device) -> dict:
    held = presence.held()
    is_held = held == device
    waiting = store.pending_allow_cards(allow_cards.OWNER) if is_held else []
    return {"in_use": is_held, "device_in_use": held.name if held is not None else None, "lasts_seconds": IN_USE_SECONDS,
            "cards": [offered(allow_cards.public(card), device, held) for card in waiting]}
