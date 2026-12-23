import hashlib

import own_writing

PIECE_WORDS = 5
KEPT_PIECES = 40
MARK_CHARS = 12
SAME_SHARE = 0.6


def marks_in(text: str) -> set[str]:
    words = own_writing.WORD.findall((text or "").casefold())
    pieces = (" ".join(words[start:start + PIECE_WORDS]) for start in range(len(words) - PIECE_WORDS + 1))
    return {hashlib.sha256(piece.encode("utf-8", "surrogateescape")).hexdigest()[:MARK_CHARS] for piece in pieces}


def fingerprint(text: str) -> list[str]:
    return sorted(marks_in(text))[:KEPT_PIECES]


def is_in(kept: list[str], marks: set[str]) -> bool:
    return bool(kept) and len(marks.intersection(kept)) >= SAME_SHARE * len(kept)
