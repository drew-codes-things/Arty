import devices
import phone_link
import remote_sessions
import store

from api_support import ApiError, same_secret
from environment import BRAIN_KEY, APP_KEY, ROOM_KEY, HUB_KEY

MAIN_CALLER = remote_sessions.Caller(remote_sessions.MAIN_KEY_ID, "Arty's own key", True)
SHARED_ROOM_KEY = "ROOM_API_KEY must not be the same as BRAIN_API_KEY, ARTY_API_KEY or MCPO_API_KEY"


def issue_device_key(request: devices.Request) -> str:
    key = devices.new_device_key()
    store.add_device(request.name, request.address, devices.key_hash(key))
    return key


def make_device_key(name: str, address: str, kind: str = "") -> dict:
    if kind not in ("", devices.HOME_VOICE_KIND):
        raise ApiError(400, f"kind must be left out or {devices.HOME_VOICE_KIND}")
    if len(store.list_devices()) >= devices.MAX_ACTIVE_DEVICES:
        raise ApiError(429, "too many device keys are live; turn some off in Approved devices first")
    named = devices.cleaned_name(name)
    key = devices.new_device_key(kind)
    made = store.add_device(named, address, devices.key_hash(key), kind)
    return {"id": made, "name": named, "api_key": key}


def add_phone(name: str, address: str, key: str) -> int:
    if len(store.list_devices()) >= devices.MAX_ACTIVE_DEVICES:
        raise phone_link.LinkRefused(429, "Arty has too many linked devices. Remove some in Arty Desktop first.")
    return store.add_device(name, address, devices.key_hash(key), phone_link.PHONE_KIND)


def is_main_key(supplied: str) -> bool:
    return any(same_secret(supplied, f"Bearer {key}") for key in (BRAIN_KEY, APP_KEY) if key)


def room_key_is_shared(room_key: str = ROOM_KEY) -> bool:
    return bool(room_key) and any(same_secret(room_key, key) for key in (BRAIN_KEY, APP_KEY, HUB_KEY) if key)


def refuse_a_shared_room_key(room_key: str = ROOM_KEY) -> None:
    if room_key_is_shared(room_key):
        raise SystemExit(SHARED_ROOM_KEY)


def is_room_key(supplied: str) -> bool:
    return bool(ROOM_KEY) and not room_key_is_shared(ROOM_KEY) and same_secret(supplied, f"Bearer {ROOM_KEY}")


def is_device_key(supplied: str) -> bool:
    token = supplied.removeprefix("Bearer ")
    if not token.startswith(devices.DEVICE_KEY_PREFIX):
        return False
    return store.active_device(devices.key_hash(token)) is not None


def home_voice_device(supplied: str) -> int | None:
    token = supplied.removeprefix("Bearer ")
    if not token.startswith(devices.HOME_KEY_PREFIX):
        return None
    device = store.active_device(devices.key_hash(token))
    return device["id"] if device is not None and device["kind"] == devices.HOME_VOICE_KIND else None


def is_owners_app(supplied: str) -> bool:
    if is_main_key(supplied):
        return True
    device = store.active_device(devices.key_hash(supplied.removeprefix("Bearer ")))
    return device is not None and device["kind"] == phone_link.PHONE_KIND


def device_key_hash(supplied: str) -> str:
    token = supplied.removeprefix("Bearer ")
    return devices.key_hash(token) if token.startswith(devices.DEVICE_KEY_PREFIX) else ""


def device_caller(key_hash: str) -> remote_sessions.Caller | None:
    device = store.active_device(key_hash) if key_hash else None
    if device is None:
        return None
    return remote_sessions.Caller(f"device:{device['id']}", device["name"], bool(device["remote_control"]))


def remote_caller(supplied: str) -> remote_sessions.Caller:
    if is_main_key(supplied):
        return MAIN_CALLER
    found = device_caller(device_key_hash(supplied))
    if found is None:
        raise ApiError(401, "invalid API key")
    return found
