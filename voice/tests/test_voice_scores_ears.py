import sys
import types
from pathlib import Path

import numpy
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

import voice_scores

SAID = "The kettle is on."


class FakeLive:
    def __init__(self):
        self.audio = b""

    def add(self, audio):
        self.audio += audio

    def finish(self, timeout):
        return f"heard {len(self.audio) // 2} samples"


class FakeEar:
    def __init__(self):
        self.started = []

    def start(self):
        self.started.append(FakeLive())
        return self.started[-1]


class FakeWhisper:
    made = []

    def __init__(self, name, **settings):
        FakeWhisper.made.append((name, settings))

    def transcribe(self, audio, **settings):
        said = types.SimpleNamespace(text=f" {len(audio)} at most {numpy.abs(audio).max():.1f}", no_speech_prob=0.1)
        return [said, types.SimpleNamespace(text="noise", no_speech_prob=0.9)], None


@pytest.fixture
def recording(tmp_path):
    path = tmp_path / "said.wav"
    path.write_bytes(voice_scores.StandInVoice().wav(SAID))
    return path


@pytest.fixture
def whisper(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeWhisper))
    monkeypatch.setattr(FakeWhisper, "made", [])


def samples_at_16_khz(path):
    return len(voice_scores.service_samples(path)) // 2


def test_the_sound_reaches_the_recogniser_at_the_services_rate(recording):
    made = voice_scores.voice_rubric.read_sound(recording.read_bytes())
    assert samples_at_16_khz(recording) == len(made.samples) * 16000 // made.rate


def test_moonshine_hears_the_whole_sound(recording):
    ear = FakeEar()
    assert voice_scores.moonshine_ears(ear).hear(recording) == f"heard {samples_at_16_khz(recording)} samples"


def test_whisper_is_never_downloaded_and_noise_is_left_out(recording, whisper):
    ears = voice_scores.whisper_ears("small.en")
    assert ears.hear(recording) == f"{samples_at_16_khz(recording)} at most 0.3"
    [(name, settings)] = FakeWhisper.made
    assert name == "small.en" and settings["local_files_only"] is True


def test_the_whisper_that_was_fetched_is_the_one_that_hears(whisper, monkeypatch, tmp_path):
    folder = tmp_path / "faster-whisper-small.en"
    folder.mkdir()
    (folder / "model.bin").write_bytes(b"weights")
    monkeypatch.setenv("WHISPER_FOLDER", str(tmp_path))
    voice_scores.whisper_ears("small.en")
    assert [name for name, _ in FakeWhisper.made] == [str(folder)]


def test_without_a_moonshine_model_the_service_hears_with_whisper(whisper, monkeypatch, tmp_path):
    monkeypatch.setenv("MOONSHINE_MODEL", str(tmp_path / "none"))
    monkeypatch.delenv("COMMAND_ENGINE", raising=False)
    monkeypatch.delenv("COMMAND_MODEL", raising=False)
    assert voice_scores.service_ears().name == "whisper small.en"


def test_a_recogniser_that_is_not_there_is_not_installed(monkeypatch, tmp_path):
    monkeypatch.setenv("MOONSHINE_MODEL", str(tmp_path / "none"))
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(voice_scores.NotInstalled):
        voice_scores.service_ears()
