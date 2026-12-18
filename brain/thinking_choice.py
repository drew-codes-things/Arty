import contextlib
import contextvars
import logging

import models

log = logging.getLogger("brain")

REQUEST_FIELD = "arty_thinking"
THINKING_USED_KEY = "thinking_used"
_chosen: contextvars.ContextVar = contextvars.ContextVar("thinking_choice", default=None)
_calls: contextvars.ContextVar = contextvars.ContextVar("thinking_calls", default=None)


def requested(request: dict) -> bool | None:
    if REQUEST_FIELD not in request:
        return None
    value = request[REQUEST_FIELD]
    if isinstance(value, bool):
        return value
    log.warning("ignored the chat request's %s setting: it must be true or false", REQUEST_FIELD)
    return None


@contextlib.contextmanager
def for_turn(choice: bool | None):
    token, calls_token = _chosen.set(choice), _calls.set([])
    try:
        yield choice
    finally:
        _chosen.reset(token)
        _calls.reset(calls_token)


def is_instant() -> bool:
    return _chosen.get() is False


def model_can_think(name: str) -> bool:
    model = models.find(name)
    if model is None:
        log.info("can't tell whether %s can think, so it answers without thinking", name)
    return can_think(model)


def can_think(model: dict | None) -> bool:
    return bool(model and model.get("thinking"))


def note_call(think) -> None:
    calls = _calls.get()
    if calls is not None:
        calls.append(bool(think))


def reported_in(raw: dict) -> dict:
    calls = _calls.get()
    if _chosen.get() is None or not calls:
        return raw
    return {**raw, THINKING_USED_KEY: any(calls)}


def for_solo_model(body: dict) -> dict:
    choice = _chosen.get()
    if choice is None:
        return body
    think = choice and model_can_think(body["model"])
    note_call(think)
    return {**body, "think": think}


def with_user_choice(config: dict) -> dict:
    choice = _chosen.get()
    if choice is None:
        return config
    return {**config, "think": choice and model_can_think(config["model"])}
