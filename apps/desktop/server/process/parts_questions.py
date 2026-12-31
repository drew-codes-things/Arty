import collections
import threading
import time
import unicodedata

from process import shown_text
from process.parts_told import length_in_the_app

MOST_TITLE = 80
MOST_WORDS = 1000
MOST_SECONDS = 45
SECONDS_BETWEEN = 1
MOST_CARDS_A_MINUTE = 20
MINUTE_SECONDS = 60
SPARE_SECONDS = 0.1
ALLOWED, DECLINED, UNANSWERED, WITHDRAWN = "allowed", "declined", "unanswered", "withdrawn"
TOO_SOON = "too soon"
STACKED_ACCENTS = 4
ACCENT_GROUP = "M"


def _has_stacked_accents(words):
    groups = "".join(unicodedata.category(character)[0] for character in words)
    return ACCENT_GROUP * STACKED_ACCENTS in groups


def has_unseen_characters(words):
    return _has_stacked_accents(words) or any(shown_text.is_hidden(character) for character in words if character != "\n")


def can_be_shown(words, most):
    return bool(words.strip()) and length_in_the_app(words) <= most and not has_unseen_characters(words)


class Question:
    def __init__(self, uses):
        self.number = None
        self.uses = uses
        self.outcome = None

    def is_any_use_over(self):
        return any(use.over.is_set() for use in self.uses)


class Questions:
    def __init__(self, say):
        self._say = say
        self._changed = threading.Condition()
        self._open = None
        self._last = 0
        self._asked_at = collections.deque(maxlen=MOST_CARDS_A_MINUTE)
        self._told_to_wait_until = 0.0

    def ask(self, use, others, title, words, read, is_over):
        uses = [use, *others]
        with self._changed:
            if self._open is not None:
                return WITHDRAWN
            question = self._open = Question(uses)
            try:
                while question.outcome in (None, TOO_SOON):
                    question.outcome = question.number = None
                    self._changed.wait_for(lambda: question.outcome, self._seconds_to_the_next_card())
                    if question.outcome or is_over() or question.is_any_use_over():
                        return WITHDRAWN
                    self._show(question, {"use": use.kind, "id": use.number, "title": title, "words": words, "read": read})
                return question.outcome
            finally:
                self._open = None

    def _seconds_to_the_next_card(self):
        times = self._asked_at
        pause_ends_at = times[-1] + SECONDS_BETWEEN + SPARE_SECONDS if times else 0.0
        minute_ends_at = times[0] + MINUTE_SECONDS + SPARE_SECONDS if len(times) == times.maxlen else 0.0
        return max(0.0, max(pause_ends_at, minute_ends_at, self._told_to_wait_until) - time.monotonic())

    def _show(self, question, card):
        seconds = int(min(MOST_SECONDS, *(use.seconds_left() for use in question.uses)))
        if seconds < 1:
            question.outcome = UNANSWERED
            return
        self._last += 1
        question.number = self._last
        self._asked_at.append(time.monotonic())
        self._say({"type": "ask", "ask": question.number, **card, "until": seconds})
        if not self._changed.wait_for(lambda: question.outcome, seconds):
            self._close(question, UNANSWERED)

    def answer(self, number, is_allowed):
        with self._changed:
            question = self._open
            if question is None or question.number != number or question.outcome:
                return
            if question.is_any_use_over():
                return
            question.outcome = ALLOWED if is_allowed else DECLINED
            self._changed.notify_all()

    def wait(self, number, seconds):
        with self._changed:
            question = self._open
            if question is None or question.number != number or question.outcome:
                return
            self._told_to_wait_until = time.monotonic() + seconds + SPARE_SECONDS
            question.outcome = TOO_SOON
            self._changed.notify_all()

    def withdraw(self, over=None):
        with self._changed:
            question = self._open
            if question is not None and question.outcome in (None, TOO_SOON) and (over is None or over in question.uses):
                self._close(question, WITHDRAWN)

    def _close(self, question, outcome):
        if question.number is not None and question.outcome is None:
            self._say({"type": "withdraw", "ask": question.number})
        question.outcome = outcome
        self._changed.notify_all()
