import math
from dataclasses import dataclass
from typing import Sequence

SAME = "same"
DIFFERENT = "different"
NOT_SURE = "not_sure"
SHORTEST_SPEECH_SECONDS = 1.0
USUAL_SPEECH_SECONDS = 2.0
MIN_SAMPLES = 5
SAMPLES_THAT_MAY_MISS = 1
LEAST_DB_OVER_THE_NOISE = 12.0

Vector = Sequence[float]


class TeachingProblem(ValueError):
    pass


@dataclass(frozen=True)
class Levels:
    same: float
    different: float
    speech_seconds: float = USUAL_SPEECH_SECONDS

    def __post_init__(self):
        if not self.speech_seconds >= SHORTEST_SPEECH_SECONDS:
            raise ValueError(f"a voice can't be told from less than {SHORTEST_SPEECH_SECONDS} s of speech")
        if not -1 <= self.different < self.same <= 1:
            raise ValueError(f"the levels must be -1 <= different < same <= 1, not {self.different} and {self.same}")


@dataclass(frozen=True)
class Heard:
    pieces: tuple[Vector, ...]
    speech_seconds: float
    db_over_the_noise: float = 0.0


@dataclass(frozen=True)
class VoicePrint:
    model: str
    vector: tuple[float, ...]


def unit(vector: Vector) -> tuple[float, ...] | None:
    length = math.sqrt(sum(value * value for value in vector))
    if not length or not math.isfinite(length):
        return None
    return tuple(value / length for value in vector)


def middle_of(vectors: Sequence[Vector]) -> tuple[float, ...] | None:
    units = [unit(vector) for vector in vectors]
    if not units or None in units or len({len(vector) for vector in units}) != 1:
        return None
    return unit([sum(values) for values in zip(*units)])


def closeness(first: Vector, second: Vector) -> float | None:
    one, other = unit(first), unit(second)
    if one is None or other is None or len(one) != len(other):
        return None
    return sum(a * b for a, b in zip(one, other))


def is_long_enough(heard: Heard, levels: Levels) -> bool:
    return heard.speech_seconds >= levels.speech_seconds


def is_clear_enough(heard: Heard) -> bool:
    return heard.db_over_the_noise >= LEAST_DB_OVER_THE_NOISE


def decide(taught: VoicePrint | None, heard: Heard, levels: Levels, model: str) -> str:
    if taught is None or taught.model != model or not is_long_enough(heard, levels):
        return NOT_SURE
    whole = middle_of(heard.pieces)
    if whole is None:
        return NOT_SURE
    overall = closeness(taught.vector, whole)
    pieces = [closeness(taught.vector, piece) for piece in heard.pieces]
    if overall is None or None in pieces:
        return NOT_SURE
    if all(score <= levels.different for score in (overall, *pieces)):
        return DIFFERENT
    if overall >= levels.same and all(score > levels.different for score in pieces):
        return SAME
    return NOT_SURE


def print_from(samples: Sequence[Heard], levels: Levels, model: str) -> VoicePrint:
    if len(samples) < MIN_SAMPLES:
        raise TeachingProblem(f"a voice needs {MIN_SAMPLES} sentences, not {len(samples)}")
    if any(not is_long_enough(sample, levels) for sample in samples):
        raise TeachingProblem("one of the sentences was too short")
    middle = middle_of([piece for sample in samples for piece in sample.pieces])
    if middle is None:
        raise TeachingProblem("the sentences could not be measured")
    return VoicePrint(model, middle)


def fits_with(earlier: Sequence[Heard], sample: Heard, levels: Levels) -> bool:
    so_far = middle_of([piece for each in earlier for piece in each.pieces])
    now = middle_of(sample.pieces)
    score = closeness(so_far, now) if so_far and now else None
    return score is not None and score > levels.different


def middle_of_the_others(samples: Sequence[Heard], index: int) -> tuple[float, ...] | None:
    return middle_of([piece for at, other in enumerate(samples) if at != index for piece in other.pieces])


def sentences_agree(samples: Sequence[Heard], levels: Levels) -> bool:
    halfway = (levels.same + levels.different) / 2
    pairs = [(middle_of_the_others(samples, index), middle_of(sample.pieces)) for index, sample in enumerate(samples)]
    scores = [closeness(others, own) if others and own else None for others, own in pairs]
    return len(scores) >= MIN_SAMPLES and all(score is not None and score >= halfway for score in scores)


def knows_its_own(samples: Sequence[Heard], levels: Levels, model: str) -> bool:
    known = 0
    for index, sample in enumerate(samples):
        middle = middle_of_the_others(samples, index)
        known += middle is not None and decide(VoicePrint(model, middle), sample, levels, model) == SAME
    return len(samples) >= MIN_SAMPLES and known >= len(samples) - SAMPLES_THAT_MAY_MISS
