import gc
import importlib.util
import json
import logging
import os
import shutil
import sysconfig
import traceback
from pathlib import Path

import numpy

from engine import RATE, SAMPLE_BYTES, Said

MODEL_FILES = ("config.json", "tokenizer.json", "model.safetensors")
FRAME_SAMPLES = 3200
LARGEST_SAMPLE = 32767
WARM_UP_STEPS = 5
COMPILERS = ("gcc", "clang")
FAST_SOUND = {"codec_backend": "auto"}
PLAIN_SOUND = {}
CARD = {
    "name": "Arty", "backchannel": "mid", "other_name": "", "relationship": "a voice at home",
    "persona": "You are Arty, a warm and calm voice at home. You only talk. You can't do anything: no lights, messages, lists, "
               "reminders, searches or files. When someone asks for something to be done, say that you pass it on. Never say that "
               "you did something. Say so when you don't know.",
    "situation": "Someone at home speaks to you through a microphone in the room. Keep it short.",
}

log = logging.getLogger("arty-duplex")


class NotTheModel(ValueError):
    pass


def checked_folder(folder: Path) -> Path:
    found = {str(path.relative_to(folder)) for path in folder.rglob("*")}
    if extra := sorted(found - set(MODEL_FILES)):
        raise NotTheModel(f"only {', '.join(MODEL_FILES)} may be in {folder}, not {extra[0]}")
    for name in MODEL_FILES:
        if not (folder / name).is_file() or (folder / name).is_symlink():
            raise NotTheModel(f"{name} isn't a plain file in {folder}")
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    except ValueError as error:
        raise NotTheModel("config.json isn't JSON") from error
    if not isinstance(config, dict) or "auto_map" in config:
        raise NotTheModel("config.json names code to run or isn't an object")
    return folder


def missing_for_fast_sound() -> str:
    compilers = [os.environ["CC"]] if "CC" in os.environ else COMPILERS
    if importlib.util.find_spec("triton") is None:
        return "the package triton is"
    if not any(shutil.which(compiler) for compiler in compilers):
        return "a C compiler is"
    if not Path(sysconfig.get_path("include"), "Python.h").is_file():
        return "Python's header files are"
    return ""


class ModelTalk:

    def __init__(self, session):
        self.session = session
        session.start()

    def step(self, heard: bytes) -> Said:
        frame = self.session.step(numpy.frombuffer(heard, "<i2").astype(numpy.float32) / (LARGEST_SAMPLE + 1))
        sound = (numpy.clip(frame.audio, -1.0, 1.0) * LARGEST_SAMPLE).astype("<i2").tobytes()
        return Said(sound, frame.text, bool(frame.done))


class SpeechModel:
    frame_samples = FRAME_SAMPLES

    def __init__(self, folder: Path, voice_clip: Path | None, talk_seconds: float, device: str = "cuda"):
        checked_folder(folder)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRITON_DEFAULT_FP_FUSION"] = "1"
        from haru import HaruModel
        from haru.audio import load_audio, prepare_reference
        from haru.prompt import card_templates, render_card
        self.card = render_card(CARD, card_templates()["templates"]["en"])
        self.voice = prepare_reference(load_audio(str(voice_clip))) if voice_clip else None
        self.most_frames = round(talk_seconds * RATE / FRAME_SAMPLES)
        self.model = HaruModel.from_pretrained(str(folder), device=device)
        self.sound = self.built_sound()

    def built_sound(self) -> dict:
        if missing := missing_for_fast_sound():
            log.warning("sound is made the plain way, which is slower: %s missing", missing)
        else:
            try:
                self.warm_up(FAST_SOUND)
                return FAST_SOUND
            except Exception as error:
                log.warning("sound is made the plain way, which is slower: the fast way couldn't be built: %r", error)
                traceback.clear_frames(error.__traceback__)
            gc.collect()
        try:
            self.warm_up(PLAIN_SOUND)
        except Exception as error:
            traceback.clear_frames(error.__traceback__)
            self.close()
            raise
        return PLAIN_SOUND

    def warm_up(self, sound: dict) -> None:
        talk = self.talk_with(sound)
        for _ in range(WARM_UP_STEPS):
            if talk.step(bytes(FRAME_SAMPLES * SAMPLE_BYTES)).is_over:
                return

    def talk(self) -> ModelTalk:
        return self.talk_with(self.sound)

    def talk_with(self, sound: dict) -> ModelTalk:
        from haru import DuplexConfig, DuplexSession
        return ModelTalk(DuplexSession(self.model, system_prompt=self.card, reference=self.voice,
                                       config=DuplexConfig(max_frames=self.most_frames, **sound)))

    def close(self) -> None:
        import torch
        self.model = None
        gc.collect()
        torch.cuda.empty_cache()
