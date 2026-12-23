import hashlib
import threading
from collections import OrderedDict

MOST_KEPT = 500
FEWEST_WORDS = 3
_lock = threading.Lock()
_marks: OrderedDict[str, None] = OrderedDict()


def mark_of(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8", "surrogatepass")).hexdigest()


def remember(*texts: str) -> None:
    with _lock:
        for text in (text for text in texts if len(text.split()) >= FEWEST_WORDS):
            _marks[mark_of(text)] = None
            _marks.move_to_end(mark_of(text))
        while len(_marks) > MOST_KEPT:
            _marks.popitem(last=False)


def remember_what_was_said(words: str) -> None:
    remember(words, *words.split("\n"))


def is_known(text: str) -> bool:
    with _lock:
        return mark_of(text) in _marks


def forget_all() -> None:
    with _lock:
        _marks.clear()
