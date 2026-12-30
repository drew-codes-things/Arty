import threading
import time
import unicodedata

MOST_WORDS = 2000
SECONDS_BETWEEN = 0.125
LINE_BREAKS = ("\r\n", "\r", "\u2028", "\u2029")
CONTROL_GROUP = "C"
HEARD, ANSWER, NOTE = "heard", "answer", "note"


def length_in_the_app(text):
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def pieces(text, most):
    piece, length = [], 0
    for character in text:
        width = length_in_the_app(character)
        if length + width > most:
            yield "".join(piece)
            piece, length = [], 0
        piece.append(character)
        length += width
    if piece:
        yield "".join(piece)


def plain_words(text):
    for line_break in LINE_BREAKS:
        text = text.replace(line_break, "\n")
    text = text.replace("\t", " ")
    return "".join(character for character in text
                   if character == "\n" or not unicodedata.category(character).startswith(CONTROL_GROUP)).strip()


class Teller:
    def __init__(self, say):
        self._say = say
        self._lock = threading.Lock()
        self._next_at = 0.0

    def tell(self, kind, words, over=None):
        over = over or threading.Event()
        for piece in pieces(plain_words(words), MOST_WORDS):
            with self._lock:
                if over.wait(max(0.0, self._next_at - time.monotonic())):
                    return
                self._next_at = time.monotonic() + SECONDS_BETWEEN
                self._say({"type": "told", "kind": kind, "words": piece})
