import hashlib
import json
import logging
import math
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy

from listening import FRAME_BYTES, FRAME_MS, SpeechDetector, WebrtcSpeech
from speaker_match import USUAL_SPEECH_SECONDS, Heard, Levels
from turn_models import WHISPER_RATE, to_float
from wake_spotter import CLASSIFIER_FILE, DEFAULT_SPOTTER_MODEL, EMBEDDING_FILE, EMBEDDING_SIZE, FIRST_EMBEDDING_SAMPLES, WINDOW_FRAMES

MODEL_CARD = "voice-id.json"
QUIETEST_PERCENT = 10
LEAST_POWER = 1.0
CANNOT_TELL = ("The sound model on this server can't tell your voice from other voices well enough, so the voice check stays off. "
               "It needs a sound model made for telling people apart.")
NOT_MEASURED = ("The limits of this sound model weren't measured with this very file, so the voice check stays off. "
                "Run voice-id/measure.py and put its numbers in voice-id.json.")
PIECE_SAMPLES = 2 * WHISPER_RATE
SPOTTER_NAME = "hey-arty-speech-embedding"
SPOTTER_LEVELS = Levels(same=0.86, different=-0.05)

Embed = Callable[[numpy.ndarray], numpy.ndarray]

log = logging.getLogger("arty-voice")


class VoiceModel:

    def __init__(self, name: str, embed: Embed, levels: Levels, mean: numpy.ndarray | float = 0.0,
                 scale: numpy.ndarray | float = 1.0, speech: SpeechDetector | None = None, problem: str = "", fingerprint: str = ""):
        self.name = name
        self.embed = embed
        self.levels = levels
        self.mean = mean
        self.scale = scale
        self.speech = speech or WebrtcSpeech()
        self.problem = problem
        self.fingerprint = fingerprint

    def listen(self, audio: bytes) -> Heard:
        frames = [audio[at:at + FRAME_BYTES] for at in range(0, len(audio) - FRAME_BYTES + 1, FRAME_BYTES)]
        spoken = [index for index, frame in enumerate(frames) if self.speech.is_speech(frame)]
        if not spoken:
            return Heard((), 0.0)
        samples = to_float(b"".join(frames[spoken[0]:spoken[-1] + 1]))
        pieces = tuple(self.vector(piece) for piece in pieces_of(samples))
        return Heard(pieces, len(spoken) * FRAME_MS / 1000, db_over_the_noise(b"".join(frames)))

    def vector(self, samples: numpy.ndarray) -> tuple[float, ...]:
        missing = max(0, FIRST_EMBEDDING_SAMPLES - len(samples))
        found = numpy.asarray(self.embed(numpy.pad(samples, (0, missing))), dtype=numpy.float64)
        frames = found.reshape(-1, found.shape[-1])
        return tuple(((frames - self.mean) / self.scale).mean(axis=0).tolist())


def db_over_the_noise(audio: bytes) -> float:
    frames = numpy.frombuffer(audio, dtype="<i2").astype(numpy.float64).reshape(-1, FRAME_BYTES // 2)
    powers = numpy.square(frames).mean(axis=1)
    noise = max(LEAST_POWER, float(numpy.percentile(powers, QUIETEST_PERCENT)))
    return 10 * math.log10(max(LEAST_POWER, float(powers.mean()) - noise) / noise)


def pieces_of(samples: numpy.ndarray) -> Sequence[numpy.ndarray]:
    return numpy.array_split(samples, max(1, len(samples) // PIECE_SAMPLES))


def embedder(path: Path) -> Embed:
    import onnxruntime
    options = onnxruntime.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    session = onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    return lambda samples: session.run(None, {input_name: samples[numpy.newaxis]})[0]


def spotter_voice_model(folder: Path, embed: Embed) -> VoiceModel:
    with numpy.load(folder / CLASSIFIER_FILE) as params:
        mean = params["mean"].reshape(WINDOW_FRAMES, EMBEDDING_SIZE).mean(axis=0)
        scale = numpy.sqrt(numpy.square(params["scale"].reshape(WINDOW_FRAMES, EMBEDDING_SIZE)).mean(axis=0))
    return VoiceModel(SPOTTER_NAME, embed, SPOTTER_LEVELS, mean, scale, problem=CANNOT_TELL)


def carded_voice_model(folder: Path, load: Callable[[Path], Embed]) -> VoiceModel:
    card = json.loads((folder / MODEL_CARD).read_text(encoding="utf-8"))
    levels = Levels(float(card["same"]), float(card["different"]), float(card.get("speech_seconds", USUAL_SPEECH_SECONDS)))
    file = folder / Path(card["file"]).name
    fingerprint = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else ""
    if not fingerprint or card.get("sha256") != fingerprint:
        return VoiceModel(str(card["name"]), load(file), levels, problem=NOT_MEASURED, fingerprint=fingerprint)
    return VoiceModel(f"{card['name']} {fingerprint}", load(file), levels, fingerprint=fingerprint)


def voice_model_from_settings(settings: Mapping[str, str], load: Callable[[Path], Embed] = embedder) -> VoiceModel | None:
    chosen = settings.get("VOICE_ID_MODEL", "").strip()
    folder = Path(chosen or settings.get("WAKE_SPOTTER_MODEL", DEFAULT_SPOTTER_MODEL))
    try:
        if chosen:
            return carded_voice_model(folder, load)
        return spotter_voice_model(folder, load(folder / EMBEDDING_FILE))
    except Exception as error:
        log.warning("no sound model for the voice check in %s: %r", folder, error)
        return None
