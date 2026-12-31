from collections import deque
from typing import Callable

import numpy

FRAME_SAMPLES = 480
DEFAULT_PARTITIONS = 12
DEFAULT_STEP = 1.0
POWER_SMOOTHING = 0.8
REGULARISATION_SHARE = 3e-2
REGULARISATION_FLOOR = 0.1
MOVE_SEARCH_FRAMES = 96
SAME_MOVE_SAMPLES = 4
FIRST_LOOK_FRAMES = 16
LEVEL_WINDOW_FRAMES = 4
LEVEL_CHANGE_LEAVES = 0.5
MOST_LEVEL_CHANGE = 5.0
FAINTEST_ECHO_DB = -45.0
STEADY_LOOK_FRAMES = 4
STEADY_LOOKS = 64
FEWEST_STEADY_LOOKS = 16
STEADY_PERCENTILE = 10
STEADY_MARGIN = 20.0
SMALLEST_SHARE = 1e-9


class EchoCanceller:

    def __init__(self, block: int = FRAME_SAMPLES, partitions: int = DEFAULT_PARTITIONS,
                 step: float = DEFAULT_STEP):
        if block < 1 or partitions < 1:
            raise ValueError("block and partitions must be at least 1")
        if not 0 < step < 2:
            raise ValueError(f"step must be between 0 and 2, not {step}")
        self.block = block
        self.partitions = partitions
        self.step = step
        self.bins = block + 1
        self.reset()

    def reset(self) -> None:
        self._weights = numpy.zeros((self.partitions, self.bins), dtype=numpy.complex128)
        self._history = numpy.zeros((self.partitions, self.bins), dtype=numpy.complex128)
        self._head = 0
        self._previous_reference = numpy.zeros(self.block)
        self._power = numpy.zeros(self.bins)
        self._ordered = self._history
        self._echo = numpy.zeros(self.block)
        self._error = numpy.zeros(self.block)

    def clear_history(self) -> None:
        self._history = numpy.zeros((self.partitions, self.bins), dtype=numpy.complex128)
        self._head = 0
        self._previous_reference = numpy.zeros(self.block)
        self._power = numpy.zeros(self.bins)
        self._ordered = self._history
        self._echo = numpy.zeros(self.block)
        self._error = numpy.zeros(self.block)

    def history(self) -> tuple[numpy.ndarray, int, numpy.ndarray]:
        return self._history.copy(), self._head, self._previous_reference

    def return_to(self, history: tuple[numpy.ndarray, int, numpy.ndarray]) -> None:
        self._history, self._head, self._previous_reference = history[0].copy(), *history[1:]

    def cancel_all(self, mics: list[numpy.ndarray], references: list[numpy.ndarray]) -> list[numpy.ndarray]:
        return [self.cancel(mic, reference) for mic, reference in zip(mics, references)]

    def echo_of(self, references: list[numpy.ndarray]) -> numpy.ndarray:
        self.clear_history()
        silence = numpy.zeros(self.block)
        return -numpy.concatenate(self.cancel_all([silence] * len(references), references))

    def strongest_partition(self) -> int:
        energy = (numpy.abs(self._weights) ** 2).sum(axis=1)
        return int(numpy.argmax(energy)) if energy.any() else 0

    def cancel(self, mic: numpy.ndarray, reference: numpy.ndarray) -> numpy.ndarray:
        if len(mic) != self.block or len(reference) != self.block:
            raise ValueError(f"frames must be {self.block} samples, got {len(mic)} and {len(reference)}")
        window = numpy.concatenate((self._previous_reference, reference))
        self._previous_reference = numpy.array(reference, dtype=numpy.float64)
        self._head = (self._head - 1) % self.partitions
        self._history[self._head] = numpy.fft.rfft(window)
        order = (self._head + numpy.arange(self.partitions)) % self.partitions
        self._ordered = self._history[order]
        echo_spectrum = (self._weights * self._ordered).sum(axis=0)
        echo = numpy.fft.irfft(echo_spectrum, n=2 * self.block)[self.block:]
        self._echo = echo
        self._error = numpy.asarray(mic, dtype=numpy.float64) - echo
        return self._error

    def change_level(self, gain: float) -> None:
        self._weights *= gain
        self._error = self._error + (1.0 - gain) * self._echo

    def learn(self, rate: float = 1.0) -> None:
        if rate <= 0:
            return
        error_spectrum = numpy.fft.rfft(numpy.concatenate((numpy.zeros(self.block), self._error)))
        instant = (numpy.abs(self._ordered) ** 2).sum(axis=0)
        self._power = numpy.maximum(instant, POWER_SMOOTHING * self._power + (1 - POWER_SMOOTHING) * instant)
        regularisation = REGULARISATION_SHARE * float(self._power.mean()) + REGULARISATION_FLOOR
        gradient = numpy.conj(self._ordered) * error_spectrum / (self._power + regularisation)
        time_gradient = numpy.fft.irfft(gradient, n=2 * self.block, axis=1)
        time_gradient[:, self.block:] = 0.0
        self._weights += rate * self.step * numpy.fft.rfft(time_gradient, axis=1)


def level_that_fits(mic_by_echo: float, echo_power: float) -> float:
    if echo_power <= 0.0:
        return 1.0
    return min(MOST_LEVEL_CHANGE, max(1 / MOST_LEVEL_CHANGE, mic_by_echo / echo_power))


class LevelFollower:

    def __init__(self, frames: int = LEVEL_WINDOW_FRAMES):
        self._heard: deque[tuple[numpy.ndarray, numpy.ndarray]] = deque(maxlen=frames)

    def clear(self) -> None:
        self._heard.clear()

    def change(self, mic: numpy.ndarray, echo: numpy.ndarray) -> float:
        self._heard.append((mic, echo))
        mics, echoes = (numpy.concatenate(frames) for frames in zip(*self._heard))
        echo_power = float(numpy.dot(echoes, echoes))
        if echo_power < 10 ** (FAINTEST_ECHO_DB / 10) * len(echoes):
            return 1.0
        gain = level_that_fits(float(numpy.dot(mics, echoes)), echo_power)
        unchanged, fitted = mics - echoes, mics - gain * echoes
        if numpy.dot(fitted, fitted) > LEVEL_CHANGE_LEAVES * numpy.dot(unchanged, unchanged):
            return 1.0
        self._heard = deque(((heard, gain * expected) for heard, expected in self._heard), self._heard.maxlen)
        return gain


class SteadySound:

    def __init__(self, block: int = FRAME_SAMPLES):
        self._window = numpy.hanning(block)
        self._looks: deque[numpy.ndarray] = deque(maxlen=STEADY_LOOKS)
        self.clear()

    def clear(self) -> None:
        self._looks.clear()
        self._frames = 0
        self._steady = numpy.zeros(len(self._window) // 2 + 1)

    def level_without_it(self, sound: numpy.ndarray) -> float:
        power = numpy.abs(numpy.fft.rfft(sound * self._window)) ** 2
        rest = numpy.maximum(power - STEADY_MARGIN * self._steady, 0.0)
        share = max(SMALLEST_SHARE, float(rest.sum()) / (float(power.sum()) + 1e-20))
        self._listen(power)
        return 10.0 * float(numpy.log10(numpy.mean(numpy.square(sound)) * share + 1e-18))

    def _listen(self, power: numpy.ndarray) -> None:
        self._frames += 1
        if self._frames % STEADY_LOOK_FRAMES:
            return
        self._looks.append(power)
        if len(self._looks) < FEWEST_STEADY_LOOKS:
            return
        rank = len(self._looks) * STEADY_PERCENTILE // 100
        self._steady = numpy.partition(numpy.array(self._looks), rank, axis=0)[rank]


class DelayTracker:

    def __init__(self, block: int = FRAME_SAMPLES, window_samples: int = 16000, max_lag_samples: int = 12800,
                 interval_frames: int = 8, min_confidence: float = 15.0, tolerance_samples: int = 800,
                 margin_samples: int = 960, min_level: float = 1e-4):
        self.block = block
        self.window = window_samples
        self.max_lag = max_lag_samples
        self.interval_frames = interval_frames
        self.min_confidence = min_confidence
        self.tolerance = tolerance_samples
        self.margin = margin_samples
        self.min_level = min_level
        self.reset()

    def reset(self) -> None:
        self._reference = numpy.zeros(self.window + self.max_lag)
        self._mic = numpy.zeros(self.window)
        self._frames = 0
        self._still_on_its_way = numpy.zeros(0)
        self._candidate: int | None = None
        self._expects_a_move = False
        self.lag: int | None = None
        self.confidence = 0.0

    def clear_signals(self) -> None:
        self._reference = numpy.zeros(self.window + self.max_lag)
        self._mic = numpy.zeros(self.window)
        self._frames = 0
        self._still_on_its_way = numpy.zeros(0)

    def expect_a_move(self) -> None:
        still_on_its_way = self._reference[len(self._reference) - self.shift:]
        self.clear_signals()
        self._still_on_its_way = still_on_its_way
        self._candidate = None
        self._expects_a_move = self.lag is not None

    def move_to(self, lag: int | None) -> None:
        self.lag, self._candidate, self._expects_a_move = lag, None, False

    @property
    def is_searching(self) -> bool:
        return self._expects_a_move and self._frames < MOVE_SEARCH_FRAMES

    @property
    def is_time_to_look(self) -> bool:
        return self.is_searching and self._frames >= FIRST_LOOK_FRAMES and self._frames % self.interval_frames == 0

    def look_for_the_move(self, echo_of: Callable[[list[numpy.ndarray]], numpy.ndarray]) -> tuple[int, bool]:
        samples = self.frames_kept * self.block
        end = len(self._reference) - self.shift
        expected = echo_of(numpy.split(self._reference[end - samples:end], self.frames_kept))
        size = 1 << int(numpy.ceil(numpy.log2(samples + self.max_lag)))
        match = numpy.fft.irfft(numpy.fft.rfft(self._mic[-samples:], size) * numpy.conj(numpy.fft.rfft(expected, size)), size)
        moves = numpy.arange(self.max_lag - self.margin + 1) - self.shift
        found = self.margin + self.shift + int(moves[numpy.argmax(match[moves])])
        seen_before = self._candidate is not None and abs(found - self._candidate) <= SAME_MOVE_SAMPLES
        self._candidate = found
        return found, seen_before

    def recent_frames(self, count: int, lag: int) -> tuple[list[numpy.ndarray], list[numpy.ndarray]]:
        return (numpy.split(self._mic[-count * self.block:], count),
                numpy.split(self._delayed_reference(count * self.block, self._shift_for(lag)), count))

    def _delayed_reference(self, samples: int, shift: int) -> numpy.ndarray:
        end = len(self._reference) - shift
        delayed = self._reference[end - samples:end].copy()
        first = samples - self._frames * self.block
        before = self._still_on_its_way[max(0, -first):max(0, samples - first)]
        start = max(0, first)
        delayed[start:start + len(before)] += before
        return delayed

    @property
    def frames_kept(self) -> int:
        return min(self._frames, self.window // self.block)

    @property
    def keeps_the_start(self) -> bool:
        return self._frames == self.frames_kept

    def _shift_for(self, lag: int) -> int:
        return max(0, lag - self.margin)

    @property
    def shift(self) -> int:
        return 0 if self.lag is None else self._shift_for(self.lag)

    def push(self, reference: numpy.ndarray, mic: numpy.ndarray, echo_is_removed: bool = False) -> numpy.ndarray:
        self._reference = numpy.concatenate((self._reference[self.block:], reference))
        self._mic = numpy.concatenate((self._mic[self.block:], mic))
        self._frames += 1
        if self._expects_a_move and not self.is_searching:
            self.move_to(None)
        if self._frames % self.interval_frames == 0 and not self.is_searching and not (echo_is_removed and self.lag is not None):
            self._estimate()
        return self._delayed_reference(self.block, self.shift)

    def _estimate(self) -> None:
        if self._frames * self.block < self.window // 2:
            return
        recent = self._reference[-self.window:]
        if float(numpy.sqrt(numpy.mean(recent ** 2))) < self.min_level:
            return
        size = 1 << int(numpy.ceil(numpy.log2(self.window + self.max_lag)))
        reference_spectrum = numpy.fft.rfft(self._reference, size)
        mic_spectrum = numpy.fft.rfft(self._mic, size)
        cross = reference_spectrum * numpy.conj(mic_spectrum)
        cross /= numpy.abs(cross) + 1e-12
        correlation = numpy.abs(numpy.fft.irfft(cross, size)[:self.max_lag + 1])
        peak = int(numpy.argmax(correlation))
        self.confidence = float(correlation[peak] / (numpy.median(correlation) + 1e-12))
        if self.confidence < self.min_confidence:
            return
        self._accept(self.max_lag - peak)

    def _accept(self, lag: int) -> None:
        if self.lag is None:
            self.lag = lag
            return
        if abs(lag - self.lag) <= self.tolerance:
            self._candidate = None
            return
        if self._candidate is not None and abs(lag - self._candidate) <= self.tolerance:
            self.lag, self._candidate = lag, None
            return
        self._candidate = lag
