import http.client
import logging
import threading
import time
import urllib.error

import connections
import content_rules
import prompting

SETTING = "mark_fixed_prompt"
FIELD = "fixed_prompt"
STATE_PATH = "/api/status"
STATE_FIELD = "saved_prompts"
STATE_SECONDS = 3
SECONDS_LEFT_ALONE = 60
HAS_NO_STATE = frozenset({404, 405, 501})
log = logging.getLogger("brain")
_asking = threading.Lock()
_keeps_prompts: bool | None = None
_ask_again_at = 0.0


def is_on(config: dict) -> bool:
    return config.get(SETTING) is True


def has_a_name_of_its_own(config: dict) -> bool:
    return (config.get("assistant_name") or prompting.DEFAULT_ASSISTANT_NAME) != prompting.DEFAULT_ASSISTANT_NAME


def asked_whether_it_keeps_prompts() -> bool | None:
    global _ask_again_at
    try:
        state = connections.plain_json(f"{connections.ARTY_ENGINE_URL}{STATE_PATH}", timeout=STATE_SECONDS)
    except urllib.error.HTTPError as error:
        return False if error.code in HAS_NO_STATE else None
    except (OSError, ValueError, http.client.HTTPException) as error:
        _ask_again_at = time.monotonic() + SECONDS_LEFT_ALONE
        log.warning("the engine did not say whether it keeps prompts (%s), so this one is not marked", type(error).__name__)
        return None
    return isinstance(state, dict) and isinstance(state.get(STATE_FIELD), dict)


def engine_keeps_prompts() -> bool:
    global _keeps_prompts
    if _asking.acquire(blocking=False):
        try:
            if _keeps_prompts is None and time.monotonic() >= _ask_again_at:
                _keeps_prompts = asked_whether_it_keeps_prompts()
        finally:
            _asking.release()
    return _keeps_prompts is True


def marked(config: dict, body: dict, toolless: bool, tools_are_fixed: bool) -> dict:
    if not is_on(config) or content_rules.is_remote(body["model"]) or has_a_name_of_its_own(config):
        return body
    start = prompting.start_for_everybody(config, toolless)
    first = body["messages"][0]
    if not start or first.get("role") != "system" or not first["content"].startswith(start) or not engine_keeps_prompts():
        return body
    return {**body, FIELD: {"characters": len(start), **({"tools": True} if tools_are_fixed else {})}}
