from functools import lru_cache

import numpy

FEATURE_KIND = "fbank-80"
SAMPLE_RATE = 16000
MEL_BINS = 80
WINDOW_SAMPLES = SAMPLE_RATE * 25 // 1000
STEP_SAMPLES = SAMPLE_RATE * 10 // 1000
FFT_SIZE = 512
SAMPLE_SCALE = 32768.0
PREEMPHASIS = 0.97
LOWEST_HZ = 20.0
LEAST_ENERGY = float(numpy.finfo(numpy.float32).eps)


def mel_of(hertz):
    return 1127.0 * numpy.log1p(numpy.asarray(hertz, dtype=numpy.float64) / 700.0)


@lru_cache(maxsize=1)
def mel_filters() -> numpy.ndarray:
    lowest, highest = mel_of(LOWEST_HZ), mel_of(SAMPLE_RATE / 2)
    edges = numpy.linspace(lowest, highest, MEL_BINS + 2)
    bins = mel_of(numpy.arange(FFT_SIZE // 2 + 1) * SAMPLE_RATE / FFT_SIZE)
    left, middle, right = edges[:-2, numpy.newaxis], edges[1:-1, numpy.newaxis], edges[2:, numpy.newaxis]
    return numpy.clip(numpy.minimum((bins - left) / (middle - left), (right - bins) / (right - middle)), 0.0, None)


def fbank(samples: numpy.ndarray) -> numpy.ndarray:
    scaled = numpy.asarray(samples, dtype=numpy.float64) * SAMPLE_SCALE
    frames = numpy.lib.stride_tricks.sliding_window_view(scaled, WINDOW_SAMPLES)[::STEP_SAMPLES]
    centred = frames - frames.mean(axis=1, keepdims=True)
    before = numpy.concatenate([centred[:, :1], centred[:, :-1]], axis=1)
    windowed = (centred - PREEMPHASIS * before) * numpy.hamming(WINDOW_SAMPLES)
    powers = numpy.square(numpy.abs(numpy.fft.rfft(windowed, FFT_SIZE)))
    energies = numpy.log(numpy.maximum(powers @ mel_filters().T, LEAST_ENERGY))
    return (energies - energies.mean(axis=0)).astype(numpy.float32)
