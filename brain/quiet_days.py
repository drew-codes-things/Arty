import logging
import sqlite3

import follow_ups
import openers
import turn_limits
from crisis_vocabulary import NOTHING, UNCLEAR_DOSE

log = logging.getLogger("brain")


def begin(is_danger: bool) -> None:
    mark_the_time(is_danger)
    openers.when_free(take_back_the_opener)


def begin_for_level(level: str, request: dict) -> None:
    if level not in (NOTHING, UNCLEAR_DOSE):
        with turn_limits.for_turn(turn_limits.Limits(private=turn_limits.asks_for_privacy(request))):
            begin(is_danger=True)


def mark_the_time(is_danger: bool) -> None:
    rests_everything = is_danger and not turn_limits.learns_nothing()
    for mark in (follow_ups.keep_quiet_for_days, openers.rest_after_a_crisis) if rests_everything else (openers.rest_after_a_crisis,):
        try:
            return mark()
        except OSError as error:
            log.warning("couldn't note that quiet days begin: %s", error)


def take_back_the_opener() -> None:
    try:
        openers.take_back()
    except (OSError, sqlite3.Error) as error:
        log.warning("couldn't take a waiting opener back: %s", error)
