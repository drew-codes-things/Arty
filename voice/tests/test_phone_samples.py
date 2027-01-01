import json
import os
import sys
import wave
import zlib
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import numpy
import pytest

from voice_features import fbank
from wake_spotter import CLASSIFIER_FILE, WakeClassifier, WakeSpotter, load_wake_spotter

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO / "apps/android/core/src/test/resources/wake"
MODEL = REPO / "voice" / "models" / "hey-arty"
FACTS = json.loads((SAMPLES / "facts.json").read_text())
CLOSE = 0.001


def clip(name):
    with wave.open(str(SAMPLES / f"{name}.wav")) as file:
        return file.readframes(file.getnframes())


def frames(name):
    return numpy.frombuffer((SAMPLES / f"{name}.frames").read_bytes(), "<f4").reshape(-1, 96)


@pytest.mark.parametrize("name", sorted(FACTS))
def test_the_phone_is_tested_with_the_score_and_the_samples_of_this_spotter(name):
    given = []
    with numpy.load(MODEL / CLASSIFIER_FILE) as params:
        classifier = WakeClassifier({key: params[key] for key in params.files})
    score = WakeSpotter(lambda samples: given.append(samples) or frames(name), classifier).score(clip(name))
    assert score == pytest.approx(FACTS[name]["score"], abs=CLOSE)
    assert zlib.crc32(given[0].astype("<f4").tobytes()) == FACTS[name]["crc"]


@pytest.mark.parametrize("name", sorted(FACTS))
def test_the_phone_is_tested_with_the_voice_numbers_of_this_service(name):
    found = fbank(numpy.frombuffer(clip(name), "<i2").astype(numpy.float32) / 32768)[::40].reshape(-1)[::7]
    assert numpy.allclose(found, FACTS[name]["features"], atol=CLOSE)


@pytest.mark.parametrize("name", sorted(FACTS))
def test_the_phone_is_tested_with_what_the_model_really_answers(name):
    pytest.importorskip("onnxruntime")
    assert load_wake_spotter(MODEL).score(clip(name)) == pytest.approx(FACTS[name]["score"], abs=CLOSE)
