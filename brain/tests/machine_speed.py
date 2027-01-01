import re
import time
import unicodedata

PLAIN_WORK = "\ufdfa " * 10_000
SECONDS_WHERE_THE_LIMITS_WERE_SET = 0.018
MOST_TIMES_SLOWER = 3.0
TRIES = 5


def seconds_of_plain_work() -> float:
    started = time.process_time()
    {word.lower() for word in re.findall(r"\w+", unicodedata.normalize("NFKC", PLAIN_WORK))}
    return time.process_time() - started


def times_slower() -> float:
    slower = min(seconds_of_plain_work() for _ in range(TRIES)) / SECONDS_WHERE_THE_LIMITS_WERE_SET
    return min(max(1.0, slower), MOST_TIMES_SLOWER)
