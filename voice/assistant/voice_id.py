import logging
from pathlib import Path
from typing import Callable, Mapping

import numpy

from listening import WebrtcSpeech
from speaker_match import Levels
from voice_model import CANNOT_TELL, Embed, VoiceModel, carded_voice_model, embedder
from wake_spotter import CLASSIFIER_FILE, DEFAULT_SPOTTER_MODEL, EMBEDDING_FILE, EMBEDDING_SIZE, WINDOW_FRAMES

SPOTTER_NAME = "hey-arty-speech-embedding"
SPOTTER_LEVELS = Levels(same=0.86, different=-0.05)

log = logging.getLogger("arty-voice")


def spotter_voice_model(folder: Path, embed: Embed) -> VoiceModel:
    with numpy.load(folder / CLASSIFIER_FILE) as params:
        mean = params["mean"].reshape(WINDOW_FRAMES, EMBEDDING_SIZE).mean(axis=0)
        scale = numpy.sqrt(numpy.square(params["scale"].reshape(WINDOW_FRAMES, EMBEDDING_SIZE)).mean(axis=0))
    return VoiceModel(SPOTTER_NAME, embed, SPOTTER_LEVELS, WebrtcSpeech(), mean, scale, problem=CANNOT_TELL)


def voice_model_from_settings(settings: Mapping[str, str], load: Callable[[Path], Embed] = embedder) -> VoiceModel | None:
    chosen = settings.get("VOICE_ID_MODEL", "").strip()
    folder = Path(chosen or settings.get("WAKE_SPOTTER_MODEL", DEFAULT_SPOTTER_MODEL))
    try:
        if chosen:
            return carded_voice_model(folder, load, WebrtcSpeech())
        return spotter_voice_model(folder, load(folder / EMBEDDING_FILE))
    except Exception as error:
        log.warning("no sound model for the voice check in %s: %r", folder, error)
        return None
