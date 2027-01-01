import concurrent.futures
import os
import sys
import time
import types
import wave
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))

import pytest

from prosody import NEUTRAL, sentence_prosody, split_sentences
from speaking import Voice, expressive_setting, sentence_plan

BASE_LENGTH = 1.0


class FakeConfig:
    sample_rate = 22050

    def __init__(self, length_scale=BASE_LENGTH):
        self.length_scale = length_scale


class FakePiper:
    def __init__(self):
        self.config = FakeConfig(BASE_LENGTH)
        self.calls = []

    def synthesize_wav(self, text, writer, syn_config=None, set_wav_format=True):
        self.calls.append((text, syn_config.length_scale, set_wav_format))
        if not any(character.isalnum() for character in text):
            return
        if set_wav_format:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(22050)
        writer.writeframes(bytes(200))


def voice(expressive=True):
    made = Voice.__new__(Voice)
    made.voice = FakePiper()
    made.make_config = FakeConfig
    made.expressive = expressive
    return made


def test_a_statement_has_a_neutral_shape():
    assert sentence_prosody("The kettle is on.") == NEUTRAL


def test_a_question_rises_and_an_exclamation_is_faster_and_brighter():
    assert sentence_prosody("Is it on?").pitch > 0
    shout = sentence_prosody("It is on!")
    assert shout.speed > 1.0 and shout.pitch > 0


def test_long_sentences_and_lists_are_slower():
    assert sentence_prosody(" ".join(["word"] * 30) + ".").speed < 1.0
    assert sentence_prosody("Milk, eggs, bread and butter.").speed < 1.0


def test_sentences_are_split_on_their_end_marks():
    assert split_sentences("One. Two? Three!") == ["One.", "Two?", "Three!"]


def test_each_sentence_gets_its_own_length_scale():
    spoken = voice()
    spoken.wav("The kettle is on. It is on!")
    (first, first_scale, first_sets), (second, second_scale, second_sets) = spoken.voice.calls
    assert (first, second) == ("The kettle is on.", "It is on!")
    assert second_scale < first_scale == BASE_LENGTH
    assert not first_sets and not second_sets


def test_the_wav_is_one_valid_file_with_every_sentence():
    import io
    data = voice().wav("One. Two.")
    with wave.open(io.BytesIO(data)) as reader:
        assert reader.getnframes() == 200


def test_turned_off_it_speaks_the_text_in_one_piece_at_the_voice_default():
    spoken = voice(expressive=False)
    spoken.wav("One. Is it on?")
    assert spoken.voice.calls == [("One. Is it on?", BASE_LENGTH, False)]


@pytest.mark.parametrize("value,expected", [("on", True), ("off", False), ("0", False), ("FALSE", False), ("yes", True)])
def test_the_environment_setting_defaults_on(value, expected):
    assert expressive_setting({"EXPRESSIVE_VOICE": value}) is expected


def test_an_unset_setting_is_on():
    assert expressive_setting({}) is True


def test_plan_without_expressive_is_whole_text():
    assert sentence_plan("A. B?", False) == [("A. B?", 1.0)]


@pytest.mark.parametrize("text,expected", [
    (". Done, the timer is set", [". Done, the timer is set"]),
    ("...", ["..."]),
    ("?! Really. Yes.", ["?! Really.", "Yes."]),
    ("Use e.g. this one. Next.", ["Use e.g. this one.", "Next."]),
    ("That is, i.e. the same. Fine.", ["That is, i.e. the same.", "Fine."]),
    ("The U.K. team won. Good.", ["The U.K. team won.", "Good."]),
    ("Dr. Who is here. Hi.", ["Dr. Who is here.", "Hi."]),
    ("It costs 1.5 pounds. Fine.", ["It costs 1.5 pounds.", "Fine."]),
    ("(See above.) Next.", ["(See above.)", "Next."]),
    ('He said "go." Then left.', ['He said "go."', "Then left."]),
])
def test_sentences_split_only_where_a_sentence_really_ends(text, expected):
    assert split_sentences(text) == expected


def test_at_first_is_not_a_list():
    assert sentence_prosody("At first, I thought so.") == NEUTRAL


def test_a_price_is_not_a_list():
    assert sentence_prosody("It costs 1.5 pounds.") == NEUTRAL


def test_first_at_the_start_still_opens_a_list():
    assert sentence_prosody("First, open the lid.").speed < 1.0


def test_a_chunk_that_starts_with_no_audio_is_still_spoken():
    import io
    spoken = voice()
    data = spoken.wav(". Done, the timer is set")
    with wave.open(io.BytesIO(data)) as reader:
        assert reader.getnframes() == 100


def test_a_chunk_with_no_audio_at_all_is_a_valid_empty_wav():
    import io
    with wave.open(io.BytesIO(voice().wav("..."))) as reader:
        assert reader.getnframes() == 0


def test_a_silent_first_sentence_of_many_does_not_stop_the_rest():
    import io
    spoken = voice()
    with wave.open(io.BytesIO(spoken.wav("... Okay. Here it is."))) as reader:
        assert reader.getnframes() == 200


def piper_named(made_by):
    loader = types.SimpleNamespace(load=lambda path: (made_by, path))
    return types.SimpleNamespace(PiperVoice=loader, SynthesisConfig=f"{made_by} settings")


@pytest.mark.parametrize("installed,used", [
    (["piper"], "piper"),
    (["piper", "piper_tts"], "piper_tts"),
    (["piper_tts"], "piper_tts"),
])
def test_piper_is_found_under_its_new_name_and_under_its_old_one(monkeypatch, installed, used):
    for name in ("piper", "piper_tts"):
        monkeypatch.setitem(sys.modules, name, piper_named(name) if name in installed else None)
    spoken = Voice("alan.onnx")
    assert (spoken.voice, spoken.make_config) == ((used, "alan.onnx"), f"{used} settings")


def test_a_piper_that_lacks_one_of_its_own_parts_is_not_taken_for_a_missing_one(monkeypatch, tmp_path):
    (tmp_path / "piper_tts.py").write_text("import a_part_that_is_missing\n")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.delitem(sys.modules, "piper_tts", raising=False)
    monkeypatch.setitem(sys.modules, "piper", piper_named("piper"))
    with pytest.raises(ModuleNotFoundError, match="a_part_that_is_missing"):
        Voice("alan.onnx")


def test_the_versions_the_service_is_known_to_work_with_are_pinned():
    pinned = (Path(__file__).parents[1] / "requirements.txt").read_text(encoding="utf-8").split()
    assert {"piper-tts==1.8.0", "faster-whisper==1.2.1", "onnxruntime==1.31.1"} <= set(pinned)


def test_two_texts_at_once_never_share_the_part_of_piper_that_makes_the_phonemes(monkeypatch):
    inside, most = [], []

    def phonemize(text):
        inside.append(text)
        most.append(len(inside))
        time.sleep(0.02)
        inside.remove(text)
        return [list(text)]

    piper = types.SimpleNamespace(phonemize=phonemize)
    package = types.SimpleNamespace(PiperVoice=types.SimpleNamespace(load=lambda path: piper), SynthesisConfig=None)
    monkeypatch.setitem(sys.modules, "piper_tts", package)
    spoken = Voice("alan.onnx")
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        assert list(pool.map(spoken.voice.phonemize, "abcd")) == [[[letter]] for letter in "abcd"]
    assert set(most) == {1}
