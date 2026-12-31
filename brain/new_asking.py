import time
from typing import NamedTuple

NEW_AFTER_SECONDS = 30 * 60
A_YES_COUNTS_FOR_SECONDS = 30 * 24 * 3600


class Asking(NamedTuple):
    at: float
    asked_in: str = ""
    answered_in: str = ""

    def turns(self) -> list[str]:
        return [self.asked_in, self.answered_in]


class Use(NamedTuple):
    at: float
    turns: tuple = ()


def use_now(asking: Asking | None) -> Use:
    return Use(time.time(), tuple(asking.turns()) if asking else ())


def may_still_count(at: float) -> bool:
    return time.time() - at <= A_YES_COUNTS_FOR_SECONDS


def is_new_since(asking: Asking | None, uses: list[Use]) -> bool:
    if asking is None:
        return False
    used_in = [turn for use in uses for turn in use.turns or ("",)]
    if any(turn and turn in used_in for turn in asking.turns()):
        return False
    wait = 0 if all([*asking.turns(), *used_in]) else NEW_AFTER_SECONDS
    return all(asking.at > use.at + wait for use in uses)
