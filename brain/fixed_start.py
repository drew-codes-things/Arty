import functools
import http.client
import json
import logging
import threading
import time
import urllib.error

import connections
import content_rules
import models
import plugin_tools
import policy
import prompting
import tool_guide

from native_tools import NATIVE_TOOLS

SETTING = "mark_fixed_prompt"
FIELD = "fixed_prompt"
STATE_PATH = "/api/status"
STATE_FIELD = "saved_prompts"
STATE_SECONDS = 3
SECONDS_LEFT_ALONE = 60
CORE_TOOLS = (policy.USE_TOOLS, "recall_conversations", "ask_user", "memory__create_entities", "memory__add_observations", "memory__search_nodes",
              "research__web_search", "fetch__fetch", "read_web_page", "calculate", "date_maths", "clock_maths", "convert_units", "convert_currency")
HAS_NO_STATE = frozenset({404, 405, 501})
log = logging.getLogger("brain")
_asking = threading.Lock()
_keeps_prompts: bool | None = None
_ask_again_at = 0.0


def is_on(config: dict) -> bool:
    return config.get(SETTING) is True


def has_a_name_of_its_own(config: dict) -> bool:
    return (config.get("assistant_name") or prompting.DEFAULT_ASSISTANT_NAME) != prompting.DEFAULT_ASSISTANT_NAME


def puts_the_shared_text_first(config: dict) -> bool:
    persona = config.get("persona")
    stand_in = prompting.STAND_IN_PERSONA.format(name=prompting.DEFAULT_ASSISTANT_NAME)
    has_a_persona_file = bool(persona) and persona != stand_in
    return is_on(config) and has_a_persona_file and not models.is_remote(config["model"]) and not has_a_name_of_its_own(config)


def with_its_order(config: dict) -> dict:
    return {**config, prompting.SHARED_TEXT_FIRST: puts_the_shared_text_first(config)}


def text_before_the_persona(config: dict, toolless: bool) -> str:
    return prompting.shared_text(config, toolless) if config.get(prompting.SHARED_TEXT_FIRST) else ""


@functools.lru_cache(maxsize=1)
def core_guide() -> str:
    return tool_guide.guide(list(CORE_TOOLS), first=list(CORE_TOOLS))


def core_definitions(config: dict) -> list[dict]:
    on_hand = [*connections.hub.tools, *NATIVE_TOOLS.values()]
    return [policy.use_tools_definition(config), *(tool for tool in on_hand if tool["function"]["name"] in CORE_TOOLS)]


def is_only_the_core(config: dict, tools: list[dict]) -> bool:
    if not config.get(prompting.SHARED_TEXT_FIRST) or plugin_tools.GROUP in config.get("tool_groups", {}):
        return False
    is_whole = sorted(tool_guide.offered_names(tools)) == sorted(CORE_TOOLS)
    return is_whole and json.dumps(tools) == json.dumps(core_definitions(config))


def with_the_core_guide(config: dict, start: str, system: str) -> str:
    longer = f"{start}\n\n{core_guide()}"
    return longer if config.get(prompting.SHARED_TEXT_FIRST) and system.startswith(f"{longer}\n\n") else start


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
    characters = len(with_the_core_guide(config, start, first["content"]))
    has_fixed_tools = tools_are_fixed or is_only_the_core(config, body.get("tools") or [])
    return {**body, FIELD: {"characters": characters, **({"tools": True} if has_fixed_tools else {})}}
