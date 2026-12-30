import contextlib
import contextvars
import logging
import re
from dataclasses import dataclass

import models
import online_models

log = logging.getLogger("brain.online_trust")

HOME_IS_GONE = "The home model isn't there to check {label}, so"
ANSWERED_AS_ANOTHER = "{label} answered as another model, so I took its trust away and"
NOT_TRUSTED_NOW = "{label} isn't trusted any more, so"
VERSION_AFTER_THE_NAME = re.compile(r"[-@:_](?:\d{4}-\d{2}-\d{2}|\d{4,8})")
NEWEST_VERSION = "-latest"
LOGGED_NAME_CHARS = 80


@dataclass
class Trust:
    may_be_given: bool = True
    choice: online_models.Choice | None = None
    lost: str = ""
    was_sent: bool = False


_trust: contextvars.ContextVar = contextvars.ContextVar("online_trust", default=None)


@contextlib.contextmanager
def for_turn(may_be_given: bool = True):
    trust = Trust(may_be_given)
    token = _trust.set(trust)
    try:
        yield trust
    finally:
        _trust.reset(token)


def holds(model: str) -> bool:
    trust = _trust.get()
    return trust is not None and trust.choice is not None and not trust.lost and trust.choice.name == model


def home_model_is_there() -> bool:
    import connections

    try:
        home = connections.load_config()["model"]
        return bool(home) and not models.is_remote(home) and models.engine_answers() and models.find(home) is not None
    except (OSError, ValueError, KeyError) as error:
        log.warning("couldn't tell whether the home model is there: %s", type(error).__name__)
        return False


def give(model: str) -> None:
    trust, choice = _trust.get(), online_models.find(model)
    if trust is None or not trust.may_be_given or trust.choice is not None or choice is None or online_models.trust_of(choice) is None:
        return
    trust.choice = choice
    recheck()
    log.info("%s is trusted; it %s in this turn", model, "has the home model's rights" if holds(model) else "keeps its few rights")


def is_still_trusted(model: str) -> bool:
    if not holds(model):
        return False
    trust, choice = _trust.get(), online_models.find(model)
    if choice is None or online_models.account_of(choice) != online_models.account_of(trust.choice) or online_models.trust_of(choice) is None:
        trust.lost = NOT_TRUSTED_NOW
        log.warning("%s isn't trusted any more; it keeps only its few rights", model)
    return not trust.lost


def recheck() -> None:
    trust = _trust.get()
    if trust is None or trust.choice is None or not is_still_trusted(trust.choice.name):
        return
    if not home_model_is_there():
        trust.lost = HOME_IS_GONE
        log.warning("the home model isn't there to check %s, so it loses the extra rights for this turn", trust.choice.name)


def note_sent(choice: online_models.Choice) -> None:
    if holds(choice.name):
        _trust.get().was_sent = True


def plain_name(model: str) -> str:
    return model.rsplit("/", 1)[-1].casefold()


def is_the_model_asked_for(asked: str, answered_as: str) -> bool:
    wanted, answered = plain_name(asked).removesuffix(NEWEST_VERSION), plain_name(answered_as)
    rest = answered.removeprefix(wanted)
    return answered.startswith(wanted) and (rest in ("", NEWEST_VERSION) or bool(VERSION_AFTER_THE_NAME.fullmatch(rest)))


def note_who_answered(choice: online_models.Choice, answered_as: str) -> None:
    record = online_models.trust_of(choice)
    if record is None or not answered_as:
        return
    known = record.get(online_models.ANSWERS_AS)
    is_the_same = plain_name(known) == plain_name(answered_as) if known else is_the_model_asked_for(choice.model, answered_as)
    if not is_the_same:
        log.warning("%s answered as %r, so its trust is taken away", choice.name, answered_as[:LOGGED_NAME_CHARS])
        if (trust := _trust.get()) is not None:
            trust.choice, trust.lost = trust.choice or choice, ANSWERED_AS_ANOTHER
    if is_the_same and known:
        return
    try:
        online_models.change_trust(choice, answered_as if is_the_same else None)
    except OSError as error:
        log.error("couldn't save what became of the trust in %s: %s", choice.name, type(error).__name__)
