import threading

import devices

_lock = threading.Lock()
_key_hashes: set[str] = set()


def note(key_hash: str) -> None:
    with _lock:
        _key_hashes.add(key_hash)


def is_key_gone(authorization: str) -> bool:
    token = authorization.removeprefix("Bearer ")
    if not token.startswith((devices.DEVICE_KEY_PREFIX, devices.HOME_KEY_PREFIX)):
        return False
    key_hash = devices.key_hash(token)
    with _lock:
        return key_hash in _key_hashes
