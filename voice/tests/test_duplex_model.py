import json
import logging
import os
import sys
import types
import wave
import weakref

import numpy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "duplex"))

import service
import speech_model


@pytest.fixture
def folder(tmp_path):
    for name in speech_model.MODEL_FILES:
        (tmp_path / name).write_text("{}")
    return tmp_path


@pytest.mark.parametrize("name", ["modeling.py", "voice.pt", "weights.bin", "old.pkl", "more.ckpt", "deep/inside.py", "notes.txt"])
def test_a_folder_with_anything_but_the_known_files_is_refused(folder, name):
    (folder / name).parent.mkdir(exist_ok=True)
    (folder / name).write_text("x")
    with pytest.raises(speech_model.NotTheModel, match="only"):
        speech_model.checked_folder(folder)


def test_a_link_out_of_the_folder_is_refused(folder, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "config.json"
    elsewhere.write_text("{}")
    (folder / "config.json").unlink()
    (folder / "config.json").symlink_to(elsewhere)
    with pytest.raises(speech_model.NotTheModel):
        speech_model.checked_folder(folder)


def test_a_missing_file_is_named(folder):
    (folder / "tokenizer.json").unlink()
    with pytest.raises(speech_model.NotTheModel, match="tokenizer.json"):
        speech_model.checked_folder(folder)


@pytest.mark.parametrize("text", [json.dumps({"auto_map": {"AutoModel": "modeling.Model"}}), "[]", "not json"])
def test_a_config_that_names_code_or_makes_no_sense_is_refused(folder, text):
    (folder / "config.json").write_text(text)
    with pytest.raises(speech_model.NotTheModel):
        speech_model.checked_folder(folder)


class Session:
    made = []

    def __init__(self, model, system_prompt, reference, config):
        self.model, self.card, self.reference, self.config = model, system_prompt, reference, config
        self.heard = []
        Session.made.append(self)

    def start(self):
        return types.SimpleNamespace(audio=numpy.zeros(3200, numpy.float32), text="", done=False)

    def step(self, heard):
        self.heard.append(heard)
        return types.SimpleNamespace(audio=numpy.full(3200, 2.0, numpy.float32), text="hi", done=len(self.heard) > 1)


@pytest.fixture
def library(monkeypatch):
    Session.made = []
    loads = []

    def load(place, device=None):
        loads.append((place, device, os.environ.get("HF_HUB_OFFLINE")))
        return "the model"

    def clip(path):
        with wave.open(path) as reader:
            return numpy.zeros(reader.getnframes(), numpy.float32)

    top = types.ModuleType("haru")
    top.HaruModel = types.SimpleNamespace(from_pretrained=load)
    top.DuplexSession, top.DuplexConfig = Session, lambda **named: named
    audio, prompt = types.ModuleType("haru.audio"), types.ModuleType("haru.prompt")
    audio.load_audio, audio.prepare_reference = clip, lambda samples: samples
    prompt.card_templates = lambda: {"templates": {"en": "english"}}
    prompt.render_card = lambda card, template: f"{template}: {card['name']}, {card['persona']}"
    for name, module in {"haru": top, "haru.audio": audio, "haru.prompt": prompt}.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    return loads


def test_the_model_is_read_from_the_folder_and_from_nowhere_else(folder, library):
    speech_model.SpeechModel(folder, None, talk_seconds=60)
    assert library == [(str(folder), "cuda", "1")]


def test_a_talk_gives_whole_frames_and_tells_the_model_it_can_do_nothing(folder, library, tmp_path_factory):
    clip = tmp_path_factory.mktemp("voice") / "voice.wav"
    with wave.open(str(clip), "wb") as writer:
        writer.setnchannels(1), writer.setsampwidth(2), writer.setframerate(24000)
        writer.writeframes(bytes(4800))
    talk = speech_model.SpeechModel(folder, clip, talk_seconds=60).talk()
    said = talk.step(bytes(6400))
    session = Session.made[-1]
    assert "can't do anything" in session.card and session.config == {"max_frames": 450}
    assert len(session.reference) == 2400
    assert session.heard[0].dtype == numpy.float32 and len(session.heard[0]) == 3200
    assert said.text == "hi" and not said.is_over
    assert numpy.frombuffer(said.sound, "<i2").tolist() == [32767] * 3200
    assert talk.step(bytes(6400)).is_over


def test_the_model_goes_to_the_card_whose_memory_was_read(folder, library):
    environment = {"DUPLEX_MODEL_FOLDER": str(folder), "DUPLEX_CARD": "1"}
    service.engine_from(environment)()
    assert library[0][:2] == (str(folder), "cuda:1")


@pytest.fixture
def workbench(tmp_path_factory, monkeypatch):
    place = tmp_path_factory.mktemp("workbench")
    for name in ("triton.py", "Python.h", "gcc"):
        (place / name).write_text("")
    (place / "gcc").chmod(0o755)
    monkeypatch.setenv("PATH", str(place))
    monkeypatch.delenv("CC", raising=False)
    monkeypatch.delenv("TRITON_DEFAULT_FP_FUSION", raising=False)
    monkeypatch.syspath_prepend(str(place))
    monkeypatch.setattr("sysconfig.get_path", lambda name: str(place))
    return place


def warnings_in(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]


def test_the_fast_way_of_making_sound_is_built_before_the_model_is_ready(folder, library, workbench, caplog):
    model = speech_model.SpeechModel(folder, None, talk_seconds=60)
    assert [session.config for session in Session.made] == [{"max_frames": 450, "codec_backend": "auto"}]
    assert Session.made[0].heard and not any(sound.any() for sound in Session.made[0].heard)
    assert os.environ["TRITON_DEFAULT_FP_FUSION"] == "1" and warnings_in(caplog) == []
    model.talk()
    assert Session.made[1].config["codec_backend"] == "auto" and Session.made[1].heard == []


@pytest.mark.parametrize("gone, words", [("triton.py", "triton"), ("gcc", "C compiler"), ("Python.h", "header files")])
def test_the_plain_way_is_taken_with_one_line_in_the_log_when_something_is_missing(folder, library, workbench, caplog, gone, words):
    (workbench / gone).unlink()
    speech_model.SpeechModel(folder, None, talk_seconds=60).talk()
    assert [session.config for session in Session.made] == [{"max_frames": 450}] * 2 and Session.made[0].heard
    assert len(warnings_in(caplog)) == 1 and words in warnings_in(caplog)[0] and "plain way" in warnings_in(caplog)[0]


@pytest.mark.parametrize("compiler, is_fast", [("clang", True), ("not-there", False)])
def test_the_compiler_named_in_the_settings_is_the_one_that_counts(folder, library, workbench, monkeypatch, compiler, is_fast):
    (workbench / "gcc").rename(workbench / "clang")
    monkeypatch.setenv("CC", compiler)
    speech_model.SpeechModel(folder, None, talk_seconds=60)
    assert ("codec_backend" in Session.made[0].config) == is_fast


@pytest.mark.parametrize("breaks_at", ["start", "step"])
def test_a_failed_build_falls_back_to_the_plain_way(folder, library, workbench, monkeypatch, caplog, breaks_at):
    works = getattr(Session, breaks_at)

    def build(session, *heard):
        if "codec_backend" in session.config:
            raise RuntimeError("gcc said no\nand more")
        return works(session, *heard)

    monkeypatch.setattr(Session, breaks_at, build)
    talk = speech_model.SpeechModel(folder, None, talk_seconds=60).talk()
    assert talk.step(bytes(6400)).text == "hi"
    assert [session.config for session in Session.made[1:]] == [{"max_frames": 450}] * 2 and Session.made[1].heard
    assert len(warnings_in(caplog)) == 1 and "gcc said no" in warnings_in(caplog)[0] and "\n" not in warnings_in(caplog)[0]


def test_the_memory_of_the_card_is_let_go_when_both_ways_of_making_sound_fail(folder, library, workbench, monkeypatch):
    class Weights:
        pass

    def load(place, device=None):
        weights = Weights()
        loaded.append(weakref.ref(weights))
        return weights

    def breaks(session, heard):
        raise RuntimeError("no room on the card")

    loaded, held_when_emptied = [], []
    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(empty_cache=lambda: held_when_emptied.append(loaded[0]() is not None))
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(sys.modules["haru"].HaruModel, "from_pretrained", load)
    monkeypatch.setattr(Session, "step", breaks)
    monkeypatch.setattr(Session, "made", types.SimpleNamespace(append=lambda session: None))
    with pytest.raises(RuntimeError, match="no room on the card"):
        speech_model.SpeechModel(folder, None, talk_seconds=60)
    assert held_when_emptied == [False]


def test_the_unit_lets_the_built_parts_be_kept():
    unit = os.path.join(os.path.dirname(__file__), "..", "..", "services", "optional", "arty-duplex.service")
    with open(unit, encoding="utf-8") as file:
        assert "Environment=TRITON_CACHE_DIR=/var/cache/arty-duplex/triton" in file.read().splitlines()
