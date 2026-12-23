DEFAULT_A_DAY, MOST_A_DAY = 2, 5
DEFAULTS = {"enabled": False, "a_day": DEFAULT_A_DAY}
SETTINGS, SAID, WAITING, CHAT, RESTING, HUSHED = "settings", "said", "waiting", "chat", "resting", "hushed_until"
TAKEN_BACK = "taken_back_until"
LATEST_MOMENT = 32_503_680_000


def is_text(value) -> bool:
    return isinstance(value, str)


def is_a_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_a_moment(value) -> bool:
    return (is_a_number(value) or isinstance(value, float)) and 0 <= value <= LATEST_MOMENT


def is_a_day_count(value) -> bool:
    return is_a_number(value) and 1 <= value <= MOST_A_DAY


def are_marks(value) -> bool:
    return isinstance(value, list) and all(map(is_text, value))


def are_resting(value) -> bool:
    return isinstance(value, dict) and all(map(is_a_moment, value.values()))


def has_shape(value, shape: dict) -> bool:
    return isinstance(value, dict) and all(name in value and fits(value[name]) for name, fits in shape.items())


def are_settings(value) -> bool:
    return isinstance(value, dict) and not set(value) - set(DEFAULTS) \
        and isinstance(value.get("enabled", False), bool) and is_a_day_count(value.get("a_day", DEFAULT_A_DAY))


def is_said(value) -> bool:
    return has_shape(value, {"at": is_a_moment, "topic": is_text, "marks": are_marks})


def is_waiting(value) -> bool:
    return has_shape(value, {"id": is_a_number, "topic": is_text, "text": is_text, "until": is_a_moment})


def is_a_chat(value) -> bool:
    return has_shape(value, {"topic": is_text, "opening": is_text})


SHAPES = {SETTINGS: are_settings, WAITING: is_waiting, CHAT: is_a_chat, RESTING: are_resting, HUSHED: is_a_moment, TAKEN_BACK: is_a_moment}


def repaired(saved) -> tuple[dict, bool]:
    if not isinstance(saved, dict):
        return {}, False
    state = {name: saved[name] for name, fits in SHAPES.items() if name in saved and fits(saved[name])}
    said = saved.get(SAID, [])
    state[SAID] = [item for item in said if is_said(item)] if isinstance(said, list) else []
    is_whole = state == {SAID: [], **saved}
    if not is_whole:
        state[SETTINGS] = {**DEFAULTS, **state.get(SETTINGS, {}), "enabled": False}
    if not state.get(SETTINGS, DEFAULTS).get("enabled"):
        state.pop(WAITING, None)
    return state, is_whole
