import time

HOSTILE_PIECES = ("a", "1 ", " ", ",", "\n", "at ", "at 5 ", "half ", "in 1 hour ", "in a ", "1:", "1", "five to ", "every monday and ", "the ",
                  "remind me ", "and remind me at 5 to x ", "can you ", "please, ", "and add ", "about ", "set a reminder ",
                  "on telegram ", "a.m. ")
CORRECTING_PIECES = ("no, ", "make it 5 or ", "no, make it 6. ", "scratch that, ")
SMALL_SIZE, LARGE_SIZE = 25_000, 100_000
MOST_GROWTH = 12
NOISE_SECONDS = 0.25
MOST_SECONDS = 20


def seconds(read, text: str) -> float:
    started = time.thread_time()
    read(text)
    return time.thread_time() - started


def check_growth(case, read, lead: str = "", pieces: tuple[str, ...] = HOSTILE_PIECES) -> None:
    for piece in pieces:
        with case.subTest(piece=piece):
            small, large = (seconds(read, (lead + piece * size)[:size]) for size in (SMALL_SIZE, LARGE_SIZE))
            case.assertLess(large, MOST_SECONDS)
            case.assertLess(large, small * MOST_GROWTH + NOISE_SECONDS)
