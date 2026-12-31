import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import numpy
import pytest

import voice_id
import voice_model
from voice_features import FEATURE_KIND, MEL_BINS, SAMPLE_RATE, fbank

SOUND_MODEL = b"made-up sound model"
CHECKED_BINS = [0, 10, 30, 40, 50, 60, 79]
NUMBERS_OF_ANOTHER_KALDI_FBANK = {0: [1.505, -0.0508, 1.1473, -0.9432, -3.314, -1.247, -0.3925],
                                  40: [1.4492, -0.0697, -0.3975, -1.321, -0.9561, -0.0661, 0.4381],
                                  97: [1.1825, -0.0616, 0.2619, -1.5737, -1.3261, 2.14, -0.0478]}


def rising_tone():
    seconds = numpy.arange(SAMPLE_RATE) / SAMPLE_RATE
    return 0.3 * numpy.sin(2 * numpy.pi * 220 * seconds) + 0.1 * numpy.sin(2 * numpy.pi * (1500 + 1000 * seconds) * seconds)


def model_from(folder, extra, load):
    (folder / "mine.onnx").write_bytes(SOUND_MODEL)
    card = {"name": "mine", "file": "mine.onnx", "same": 0.8, "different": 0.4, "sha256": hashlib.sha256(SOUND_MODEL).hexdigest(), **extra}
    (folder / voice_model.MODEL_CARD).write_text(json.dumps(card), encoding="utf-8")
    return voice_id.voice_model_from_settings({"VOICE_ID_MODEL": str(folder)}, load)


def test_the_features_have_the_numbers_another_kaldi_fbank_gives():
    features = fbank(rising_tone())
    assert (features.shape, features.dtype) == ((98, MEL_BINS), numpy.float32)
    for frame, numbers in NUMBERS_OF_ANOTHER_KALDI_FBANK.items():
        assert features[frame, CHECKED_BINS] == pytest.approx(numbers, abs=2e-4)


def test_the_mean_of_the_sentence_is_taken_away_so_loudness_does_not_matter():
    features = fbank(rising_tone())
    assert numpy.abs(features.mean(axis=0)).max() < 1e-5
    assert fbank(rising_tone() / 2) == pytest.approx(features, abs=1e-3)


def test_silence_gives_plain_numbers():
    assert numpy.abs(fbank(numpy.zeros(SAMPLE_RATE))).max() < 1e-6


@pytest.mark.parametrize("extra, shape", [({"features": FEATURE_KIND}, (98, MEL_BINS)), ({}, (SAMPLE_RATE,))])
def test_only_a_model_whose_card_says_so_is_given_features(tmp_path, extra, shape):
    given = []

    def embed(heard):
        given.append(heard)
        return numpy.ones((1, 4))

    model = model_from(tmp_path, extra, lambda path: embed)
    assert model.vector(rising_tone().astype(numpy.float32)) == (1.0, 1.0, 1.0, 1.0)
    assert [heard.shape for heard in given] == [shape] and not model.problem


def test_a_model_that_wants_unknown_features_is_not_used(tmp_path):
    assert model_from(tmp_path, {"features": "mfcc-30"}, lambda path: numpy.ones) is None
