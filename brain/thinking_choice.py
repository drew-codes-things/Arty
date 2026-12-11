import contextlib
import contextvars
import logging

import models

log = logging.getLogger("brain")

REQUEST_FIELD = "arty_thinking"
_chosen: contextvars.ContextVar = contextvars.ContextVar("thinking_choice", default=None)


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
    token = _chosen.set(choice)
    try:
        yield choice
    finally:
        _chosen.reset(token)


def is_instant() -> bool:
    return _chosen.get() is False


def model_can_think(name: str) -> bool:
    model = models.find(name)
    if model is None:
        log.info("can't tell whether %s can think, so it answers without thinking", name)
        return False
    return bool(model.get("thinking"))


def with_user_choice(config: dict) -> dict:
    choice = _chosen.get()
    if choice is None:
        return config
    return {**config, "think": choice and model_can_think(config["model"])}
