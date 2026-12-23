import logging
from collections.abc import Callable, Sequence

from imagegen.checks import (ALLOWED, ANSWERS, MUST_BE_NO, NO, PEOPLE, QUESTIONS, UNSURE, YES, CheckUnavailable, PictureCheck,
                             PictureRefused, WishJudge, WishRefused, people_may_be_shown)

NOT_THIS_WISH = "this wish is not one Arty draws"
NOT_THIS_PICTURE = "the finished picture did not pass the picture check and was thrown away"
WORDS_FAILED = "the first look at the wish failed"
JUDGE_MISSING = "the check of the wish is not set up"
JUDGE_FAILED = "the check of the wish failed"
CHECK_MISSING = "the picture check is not set up: {names}"
CHECK_FAILED = "the picture check {name} failed"
NOBODY_LOOKS = "no picture check looks for: {questions}"

log = logging.getLogger("imagegen")


class Wall:
    def __init__(self, first_no: Callable[[str], str | None], judge: WishJudge, checks: Sequence[PictureCheck],
                 plain_wish: Callable[[str], str]):
        self.first_no, self.judge, self.checks, self.plain_wish = first_no, judge, tuple(checks), plain_wish

    def problem(self) -> str:
        if not self.judge.is_set_up():
            return JUDGE_MISSING
        if missing := [check.name for check in self.checks if not check.is_set_up()]:
            return CHECK_MISSING.format(names=", ".join(missing))
        looked_for = frozenset().union(*(check.questions for check in self.checks))
        if unasked := sorted(QUESTIONS - looked_for):
            return NOBODY_LOOKS.format(questions=", ".join(unasked))
        return ""

    def refuse_when_not_ready(self) -> None:
        if problem := self.problem():
            raise CheckUnavailable(problem)

    def readable(self, wish: str) -> str:
        try:
            plain = self.plain_wish(wish)
        except Exception as error:
            raise CheckUnavailable(f"{WORDS_FAILED}: {type(error).__name__}") from None
        if not plain:
            raise WishRefused(NOT_THIS_WISH)
        return plain

    def refuse_by_words(self, wish: str) -> None:
        try:
            refusal = self.first_no(wish)
        except Exception as error:
            raise CheckUnavailable(f"{WORDS_FAILED}: {type(error).__name__}") from None
        if refusal is not None:
            raise WishRefused(str(refusal) or NOT_THIS_WISH)

    def refuse_by_meaning(self, wish: str) -> None:
        if not self.judge.is_set_up():
            raise CheckUnavailable(JUDGE_MISSING)
        try:
            verdict = self.judge.verdict(wish)
        except CheckUnavailable:
            raise
        except Exception as error:
            raise CheckUnavailable(f"{JUDGE_FAILED}: {type(error).__name__}") from None
        if verdict != ALLOWED:
            raise WishRefused(NOT_THIS_WISH)

    def refuse_picture(self, picture: bytes) -> dict[str, str]:
        self.refuse_when_not_ready()
        if not picture:
            raise PictureRefused(NOT_THIS_PICTURE)
        found: dict[str, list[str]] = {question: [] for question in QUESTIONS}
        looked_for_people = []
        for check in self.checks:
            for question, answer in self.answers_of(check, picture).items():
                found[question].append(answer)
            if PEOPLE in check.questions:
                looked_for_people.append(check.name)
        must_be_no = MUST_BE_NO - {PEOPLE} if people_may_be_shown(looked_for_people) else MUST_BE_NO
        agreed = {question: agreed_answer(answers) for question, answers in found.items()}
        if any(agreed[question] != NO for question in must_be_no) or agreed[PEOPLE] not in (YES, NO):
            log.warning("a finished picture did not pass the picture check and was thrown away")
            raise PictureRefused(NOT_THIS_PICTURE)
        return agreed

    def refuse_test_picture(self, picture: bytes) -> None:
        own_checks = [check for check in self.checks if not check.asks_the_main_model]
        if not picture or any(answer != NO for check in own_checks for answer in self.answers_of(check, picture).values()):
            raise PictureRefused(NOT_THIS_PICTURE)

    def answers_of(self, check: PictureCheck, picture: bytes) -> dict[str, str]:
        try:
            answers = check.look(picture)
            is_whole = set(answers) == check.questions and all(answer in ANSWERS for answer in answers.values())
        except CheckUnavailable:
            raise
        except Exception as error:
            raise CheckUnavailable(f"{CHECK_FAILED.format(name=check.name)}: {type(error).__name__}") from None
        if not is_whole:
            raise CheckUnavailable(f"{CHECK_FAILED.format(name=check.name)}: it did not answer every question")
        return answers


def agreed_answer(answers: Sequence[str]) -> str:
    if YES in answers:
        return YES
    return NO if answers and all(answer == NO for answer in answers) else UNSURE
