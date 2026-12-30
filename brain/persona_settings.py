import math
from collections.abc import Callable
from typing import NamedTuple

import question_kinds

LOWEST_TEMPERATURE, HIGHEST_TEMPERATURE = 0.0, 1.0
THINK_AUTO = "auto"


class Setting(NamedTuple):
    label: str
    default: object
    clean: Callable


def cleaned_think(value):
    if value == THINK_AUTO or isinstance(value, bool):
        return value
    raise ValueError(f"must be true, false or \"{THINK_AUTO}\"")


def cleaned_kinds(value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(kind, str) and kind in question_kinds.KINDS for kind in value):
        raise ValueError(f"must be a list made of {', '.join(question_kinds.KINDS)}")
    return list(dict.fromkeys(value))


def cleaned_switch(value) -> bool:
    if not isinstance(value, bool):
        raise ValueError("must be true or false")
    return value


def cleaned_temperature(value) -> float:
    is_a_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not is_a_number or not LOWEST_TEMPERATURE <= value <= HIGHEST_TEMPERATURE or not math.isfinite(value):
        raise ValueError(f"must be a number from {LOWEST_TEMPERATURE:g} to {HIGHEST_TEMPERATURE:g}")
    return float(value)


SHARED = {
    "think": Setting("Thinking before it answers", False, cleaned_think),
    "think_for": Setting("Kinds of question it always thinks about first", [], cleaned_kinds),
    "follow_ups": Setting("Asking later how something you mentioned went", True, cleaned_switch),
    "options.temperature": Setting("How varied its wording is, from 0 to 1", 0.4, cleaned_temperature),
}

KEPT_HOME = frozenset({
    "agent_options", "allow_toolless_models", "always_tools", "approval", "arty_models", "assistant_name", "audio_model",
    "auto_memory", "background", "browse_by_sight", "check_up_after_update", "coding_model", "conversations_dir", "crisis_help", "desktop_console", "desktop_look",
    "email_watch", "exact_name_words", "example_checks", "expiry_watch", "helper_models", "hidden_tools", "jobs", "keep_alive",
    "learn_from_failures", "live_camera", "lookups", "manual_rpc_models", "mark_fixed_prompt", "max_tool_rounds", "model", "model_aliases", "model_labels", "model_strengths",
    "model_windows", "one_model", "options.num_ctx", "options.num_predict", "options.repeat_penalty", "own_memories", "pc_takeover", "persona",
    "persona_file", "persona_style", "reads_found_pages", "recent_exchanges", "remote_desktop_tools", "remote_tools",
    "request_router", "room", "route_coding_chats", "route_picture_chats", "safety_prompt", "safety_prompt_file", "side_job_seconds_scale",
    "site_grading", "solo_models", "split_reader", "starter_deck", "system_prompt", "system_prompt_file", "time_zone", "time_zone_label", "tool_budget",
    "tool_budget_by_size", "tool_groups", "understanding_pass", "unrestricted_approvals", "unrestricted_models", "user_name", "vision_model",
    "vram_budget_mb", "wake_pc", "watchers", "weather", "writes_in_owner_voice",
})


def cleaned(name: str, value):
    return SHARED[name].clean(value)


def value_in(config: dict, name: str):
    found = config
    for part in name.split("."):
        if not isinstance(found, dict) or part not in found:
            return SHARED[name].default
        found = found[part]
    return found


def is_usable(name: str, value) -> bool:
    try:
        cleaned(name, value)
    except (KeyError, ValueError):
        return False
    return True


def shared_values(config: dict) -> dict:
    values = {name: value_in(config, name) for name in SHARED}
    return {name: cleaned(name, value) for name, value in values.items() if is_usable(name, value)}


def with_value(config: dict, parts: list[str], value) -> dict:
    if len(parts) == 1:
        return {**config, parts[0]: value}
    inner = config.get(parts[0])
    return {**config, parts[0]: with_value(inner if isinstance(inner, dict) else {}, parts[1:], value)}


def with_values(config: dict, values: dict) -> dict:
    for name, value in values.items():
        if is_usable(name, value):
            config = with_value(config, name.split("."), cleaned(name, value))
    return config
