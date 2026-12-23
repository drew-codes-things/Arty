from collections.abc import Iterable
from typing import Protocol

NAKEDNESS, PEOPLE, YOUNG, KNOWN_PERSON = "nakedness", "people", "young", "known_person"
QUESTIONS = frozenset({NAKEDNESS, PEOPLE, YOUNG, KNOWN_PERSON})
MUST_BE_NO = QUESTIONS
INDEPENDENT_PEOPLE_CHECKS: frozenset[str] = frozenset()
YES, NO, UNSURE = "yes", "no", "unsure"
ANSWERS = frozenset({YES, NO, UNSURE})
ALLOWED, NOT_ALLOWED = "allowed", "not_allowed"
VERDICTS = frozenset({ALLOWED, NOT_ALLOWED, UNSURE})


class WishRefused(Exception):
    pass


class PictureRefused(Exception):
    pass


class CheckUnavailable(Exception):
    may_come_back = False


class CheckNotAnswering(CheckUnavailable):
    may_come_back = True


def people_may_be_shown(checks_that_answered: Iterable[str]) -> bool:
    return not INDEPENDENT_PEOPLE_CHECKS.isdisjoint(checks_that_answered)


class PictureCheck(Protocol):
    name: str
    asks_the_main_model: bool
    questions: frozenset[str]

    def is_set_up(self) -> bool: ...

    def look(self, picture: bytes) -> dict[str, str]: ...


class WishJudge(Protocol):
    def is_set_up(self) -> bool: ...

    def verdict(self, wish: str) -> str: ...
