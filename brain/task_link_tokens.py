import hashlib
import hmac
import json

import store

CANCEL = "cancel"


def token_for(task: dict, action: str) -> str:
    if task["source"] != store.ARTY_CODE:
        return task["token"]
    waiting = task["waiting"] or {}
    question = [CANCEL] if action == CANCEL else [waiting.get("card"), waiting.get("message")]
    return hmac.new(task["token"].encode(), json.dumps(question).encode(), hashlib.sha256).hexdigest()
