import time

SIZES = (50, 400, 3_200, 25_600, 204_800)
TIMES_THE_WORK = 24
TOO_SHORT_TO_COMPARE = 0.01
LONG_ENOUGH_TO_TRUST = 0.2


def seconds_for(run, text: str) -> float:
    taken = []
    while len(taken) < 3 and max(taken, default=0) < LONG_ENOUGH_TO_TRUST:
        start = time.process_time()
        run(text)
        taken.append(time.process_time() - start)
    return min(taken)


def first_size_that_grows_too_fast(run, piece: str, before: str = "", after: str = "") -> int | None:
    earlier = None
    for size in SIZES:
        taken = seconds_for(run, before + (piece * (size // len(piece) + 1))[:size] + after)
        if earlier is not None and taken > TOO_SHORT_TO_COMPARE and taken > TIMES_THE_WORK * earlier:
            return size
        earlier = taken
    return None
