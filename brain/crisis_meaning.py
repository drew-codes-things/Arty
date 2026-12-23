import hashlib
import heapq
import json
import logging
import math
import os
import re
import tempfile
import threading
import time
from pathlib import Path

import connections
from settings import ARTY_ENGINE_URL

log = logging.getLogger("brain")

EXAMPLES_FILE = Path(__file__).with_name("crisis-examples.txt")
FILE_SETTING = "CRISIS_VECTORS_FILE"
LIVE_FILE = "/srv/ai/brain/state/crisis-vectors.json"
MEANING_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
TASK = "classification: "
ORDINARY = "ordinary"
NEIGHBOURS = 8
CLOSER_TO_DANGER = 0.0
BATCH = 16
BATCH_SECONDS = 120
MESSAGE_SECONDS = 6
TRY_AGAIN_SECONDS = 600
MOST_TRIES = 12
DECIMALS = 5
FEWEST_WORDS_IN_A_PIECE = 3
WORDS_IN_A_PIECE = 25
MOST_PIECES = 6
MOST_WHOLE_CHARS = 1200
PIECE_ENDS = re.compile(r"[.!?;\n]+")


class NotReady(RuntimeError):
    pass


def examples() -> list[tuple[str, str]]:
    listed, kind = [], ORDINARY
    for line in filter(None, map(str.strip, EXAMPLES_FILE.read_text(encoding="utf-8").splitlines())):
        if line.startswith("["):
            kind = line.strip("[]")
        else:
            listed.append((kind, line))
    return listed


def meanings_of(texts: list[str], seconds: float) -> list[list[float]]:
    body = {"model": MEANING_MODEL, "input": [TASK + text for text in texts], "keep_alive": -1, "options": {"num_gpu": 0}}
    found = connections.engine_or_plain_json(f"{ARTY_ENGINE_URL}/api/embed", body, timeout=seconds)["embeddings"]
    if len(found) != len(texts):
        raise ValueError("the engine sent another number of meanings than it was asked for")
    return [scaled_to_one(vector) for vector in found]


def scaled_to_one(vector: list[float]) -> list[float]:
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("the engine sent an empty meaning")
    return [part / length for part in vector]


def mean_of_the_nearest(meaning: list[float], known: list[list[float]]) -> float:
    return math.fsum(heapq.nlargest(NEIGHBOURS, (math.sumprod(meaning, example) for example in known))) / NEIGHBOURS


def pieces_of(text: str) -> list[str]:
    pieces = []
    for sentence in PIECE_ENDS.split(text):
        words = sentence.split()
        pieces += [" ".join(words[start:start + WORDS_IN_A_PIECE]) for start in range(0, len(words), WORDS_IN_A_PIECE)
                   if len(words[start:]) >= FEWEST_WORDS_IN_A_PIECE]
    if len(pieces) < 2:
        return []
    return pieces if len(pieces) <= MOST_PIECES else [*pieces[:MOST_PIECES // 2], *pieces[-MOST_PIECES // 2:]]


def vectors_file() -> Path:
    return Path(os.environ.get(FILE_SETTING, LIVE_FILE))


class Meanings:
    def __init__(self):
        self.danger: list[list[float]] = []
        self.ordinary: list[list[float]] = []

    def is_ready(self) -> bool:
        return bool(self.danger and self.ordinary)

    def learn(self, listed: list[tuple[str, str]], vectors: list[list[float]]) -> None:
        self.ordinary = [vector for (kind, _), vector in zip(listed, vectors, strict=True) if kind == ORDINARY]
        self.danger = [vector for (kind, _), vector in zip(listed, vectors, strict=True) if kind != ORDINARY]

    def is_closer_to_danger(self, meaning: list[float]) -> bool:
        return mean_of_the_nearest(meaning, self.danger) - mean_of_the_nearest(meaning, self.ordinary) > CLOSER_TO_DANGER

    def may_be_danger(self, text: str) -> bool:
        if not self.is_ready():
            raise NotReady
        asked = [text[:MOST_WHOLE_CHARS], *pieces_of(text)]
        return any(map(self.is_closer_to_danger, meanings_of(asked, MESSAGE_SECONDS)))


known = Meanings()


def mark_of(listed: list[tuple[str, str]]) -> str:
    return hashlib.sha256(json.dumps([MEANING_MODEL, TASK, listed]).encode()).hexdigest()


def kept_vectors(mark: str) -> list[list[float]] | None:
    try:
        kept = json.loads(vectors_file().read_text())
        return kept["vectors"] if kept["mark"] == mark else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def keep_vectors(mark: str, vectors: list[list[float]]) -> None:
    path = vectors_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        with os.fdopen(handle, "w") as file:
            json.dump({"mark": mark, "vectors": [[round(part, DECIMALS) for part in vector] for vector in vectors]}, file)
        os.replace(temporary, path)
    except OSError as error:
        log.warning("couldn't keep the meanings of the examples of danger (%s); they are worked out again at the next start", type(error).__name__)


def read_the_examples() -> None:
    listed = examples()
    mark = mark_of(listed)
    vectors = kept_vectors(mark)
    if vectors is None:
        texts = [text for _, text in listed]
        vectors = [vector for start in range(0, len(texts), BATCH) for vector in meanings_of(texts[start:start + BATCH], BATCH_SECONDS)]
        keep_vectors(mark, vectors)
    known.learn(listed, vectors)


def get_ready(wait=time.sleep) -> None:
    for _ in range(MOST_TRIES):
        try:
            read_the_examples()
            log.info("the second look at messages that may be about danger is ready")
            return
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("the second look at messages that may be about danger is not ready (%s); the word lists alone decide", type(error).__name__)
            wait(TRY_AGAIN_SECONDS)


def get_ready_beside_the_rest() -> None:
    threading.Thread(target=get_ready, name="crisis-meaning", daemon=True).start()
