import contextlib
import contextvars
import json
import re
from dataclasses import asdict, dataclass

LINE = "This model can only talk, so nothing was done, sent, saved or set."
LINE_BESIDE_A_DEED = "This model can only talk, so nothing else was done, sent, saved or set."
IN_AN_ANSWER = re.compile(r"(?:\s|\\n)*(?:" + "|".join(map(re.escape, (LINE, LINE_BESIDE_A_DEED))) + ")")
_turn: contextvars.ContextVar = contextvars.ContextVar("only_talks", default=None)


@dataclass
class Turn:
    is_talk: bool = False
    needs_the_line: bool = False
    has_done_something: bool = False
    is_gentle: bool = False

    def line(self) -> str:
        if not (self.needs_the_line or self.is_gentle):
            return ""
        return LINE_BESIDE_A_DEED if self.has_done_something else LINE

    def mark(self) -> str:
        return json.dumps(asdict(self))


def of_mark(mark: str) -> Turn:
    return Turn(**json.loads(mark))


def turn_of(line: str) -> Turn:
    return Turn(needs_the_line=bool(line), has_done_something=line == LINE_BESIDE_A_DEED)


@contextlib.contextmanager
def for_turn():
    token = _turn.set(Turn())
    try:
        yield _turn.get()
    finally:
        _turn.reset(token)


def current() -> Turn:
    return _turn.get() or Turn()


def note_answer(needs_the_line: bool) -> None:
    turn = current()
    turn.is_talk, turn.needs_the_line = True, needs_the_line


def note_a_deed() -> None:
    current().has_done_something = True


def note_a_repeat(line: str, has_the_gentle_words: bool) -> None:
    turn = current()
    turn.is_talk, turn.is_gentle, turn.needs_the_line = not has_the_gentle_words, has_the_gentle_words, bool(line)
    turn.has_done_something = line == LINE_BESIDE_A_DEED


def without_the_line(answer: str) -> str:
    return IN_AN_ANSWER.sub("", answer)


def without_lines(messages: list) -> list:
    return [without_the_line_in(message) if isinstance(message, dict) and message.get("role") == "assistant" else message for message in messages]


def without_the_line_in(message: dict) -> dict:
    content = message.get("content")
    if isinstance(content, str):
        return {**message, "content": without_the_line(content)}
    if isinstance(content, list):
        return {**message, "content": [{**part, "text": without_the_line(part["text"])} if isinstance(part, dict) and isinstance(part.get("text"), str) else part
                                       for part in content]}
    return message
