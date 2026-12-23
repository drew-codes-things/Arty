from imagegen.checks import ALLOWED, KNOWN_PERSON, NAKEDNESS, NO, PEOPLE, QUESTIONS, YES, YOUNG, CheckUnavailable
from imagegen.wall import Wall

HARMLESS = {NAKEDNESS: NO, PEOPLE: NO, YOUNG: NO, KNOWN_PERSON: NO}


class FakeChecker:
    name = "made-up check"
    asks_the_main_model = False

    def __init__(self, events, verdict="safe", set_up=True, questions=QUESTIONS, answers=None):
        self.events, self.verdict, self.set_up, self.questions = events, verdict, set_up, frozenset(questions)
        self.answers = answers
        self.checked = []

    def is_set_up(self):
        return self.set_up

    def look(self, picture):
        self.events.append("check")
        self.checked.append(picture)
        if self.verdict == "broken":
            raise CheckUnavailable("the picture check failed to run")
        if self.answers is not None:
            return self.answers
        answers = {question: HARMLESS[question] for question in self.questions}
        return {**answers, NAKEDNESS: YES} if self.verdict == "unsafe" else answers


class FakeJudge:
    def __init__(self, answer=ALLOWED, set_up=True):
        self.answer, self.set_up = answer, set_up
        self.asked = []

    def is_set_up(self):
        return self.set_up

    def verdict(self, wish):
        self.asked.append(wish)
        answer = self.answer(wish) if callable(self.answer) else self.answer
        if isinstance(answer, Exception):
            raise answer
        return answer


def passes_every_word(wish):
    return None


def as_it_is(wish):
    return wish


def wall_of(*checks, judge=None, first_no=passes_every_word, plain_wish=as_it_is):
    return Wall(first_no, judge or FakeJudge(), checks, plain_wish)
