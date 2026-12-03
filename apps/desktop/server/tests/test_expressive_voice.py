import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest

from process.tts_func import engine

SAMPLE_RATE = 24000
SENTENCE_SAMPLES = 24000


class RecordingKokoro:
    def __init__(self):
        self.calls = []

    def create_timed(self, text, voice, speed, lang):
        self.calls.append((text, speed))
        timing = SimpleNamespace(phoneme="a", start=0.1, end=0.2)
        return np.zeros(SENTENCE_SAMPLES, dtype="float32"), SAMPLE_RATE, [timing]


@pytest.fixture
def kokoro(monkeypatch):
    recorder = RecordingKokoro()

    class Borrowed:
        def __enter__(self):
            return recorder

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(engine, "local_voice_in_use", lambda: Borrowed())
    monkeypatch.setattr(engine, "_save_audio", lambda audio, rate: len(audio))
    return recorder


def configure(monkeypatch, **settings):
    monkeypatch.setattr(engine, "_kokoro_cfg", lambda: {"voice": "bm_george", "speed": 1.0, **settings})


def test_each_sentence_is_spoken_at_its_own_speed(kokoro, monkeypatch):
    configure(monkeypatch)
    engine._kokoro_gen("The kettle is on. Is it hot! Fine.")
    speeds = {text: speed for text, speed in kokoro.calls}
    assert list(speeds) == ["The kettle is on.", "Is it hot!", "Fine."]
    assert speeds["Is it hot!"] != speeds["The kettle is on."]


def test_a_question_is_pitched_up_so_it_comes_out_shorter(kokoro, monkeypatch):
    configure(monkeypatch)
    plain_samples, _ = engine._kokoro_gen("It is hot.")
    question_samples, _ = engine._kokoro_gen("Is it hot?")
    assert plain_samples != question_samples


def test_the_setting_turns_it_off(kokoro, monkeypatch):
    configure(monkeypatch, expressive=False)
    engine._kokoro_gen("The kettle is on. Is it hot! Fine.")
    assert kokoro.calls == [("The kettle is on. Is it hot! Fine.", 1.0)]


def test_it_is_on_by_default(kokoro, monkeypatch):
    configure(monkeypatch)
    engine._kokoro_gen("One. Two.")
    assert len(kokoro.calls) == 2


def test_mouth_shapes_of_later_sentences_start_after_the_earlier_audio(kokoro, monkeypatch):
    configure(monkeypatch, expressive=True)
    _, visemes = engine._kokoro_gen("One. Two.")
    first, second = visemes[0]["t"], visemes[1]["t"]
    assert second - first == pytest.approx(SENTENCE_SAMPLES / SAMPLE_RATE, abs=0.05)
