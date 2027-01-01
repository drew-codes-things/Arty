import collections
import re
import threading
import time

KEPT_SECONDS = 600.0
MOST_KEPT = 20
FEWEST_LETTERS = 8
ASKED_FOR = "arty_plain_voice"
HELP_NUMBER = re.compile(r"\b(?:call|ring|dial|phone|text)\b[^.!?\n]{0,30}?(?<!\d)(?:999|112)(?!\d)|(?<!\d)(?:116 ?123|85258|0800 ?1111|0808 ?\d{4} ?\d{3}|0808 ?\d{3} ?\d{4})(?!\d)", re.I)
MARK = {"plain_voice": True}


def letters(text: str) -> str:
    return "".join(filter(str.isalnum, text.casefold()))


class HelpLines:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.kept: collections.deque = collections.deque(maxlen=MOST_KEPT)

    def remember(self, text: str) -> None:
        if len(said := letters(text)) < FEWEST_LETTERS:
            return
        with self.lock:
            self.kept = collections.deque((entry for entry in self.kept if entry[1] != said), MOST_KEPT)
            self.kept.append((self.clock(), said))

    def has(self, sentence: str) -> bool:
        if HELP_NUMBER.search(sentence):
            return True
        asked = letters(sentence)
        if len(asked) < FEWEST_LETTERS:
            return False
        with self.lock:
            return any(asked in said for at, said in self.kept if self.clock() - at < KEPT_SECONDS)


lines = HelpLines()


def are_marked(request: dict) -> bool:
    return request.get(ASKED_FOR) is True


def marked(send_chunk, has_help):
    is_marked = False

    def send(delta, finish=None, **extra):
        nonlocal is_marked
        if not is_marked and has_help():
            is_marked = True
            send_chunk(None, arty=MARK)
        return send_chunk(delta, finish, **extra)

    return send
