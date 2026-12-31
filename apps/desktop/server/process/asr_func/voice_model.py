import hashlib
import json
import math
from pathlib import Path
from typing import Callable, Protocol, Sequence

import numpy

from process.asr_func.speaker_match import USUAL_SPEECH_SECONDS, Heard, Levels
from process.asr_func.turn_models import FRAME_MS, WHISPER_RATE, to_float
from process.asr_func.voice_features import FEATURE_KIND, fbank

MODEL_CARD = "voice-id.json"
QUIETEST_PERCENT = 10
LEAST_POWER = 1.0
CANNOT_TELL = ("The sound model here can't tell your voice from other voices well enough, so the voice check stays off. "
               "It needs a sound model made for telling people apart.")
NOT_MEASURED = ("The limits of this sound model weren't measured with this very file, so the voice check stays off. "
                "Run voice-id/measure.py and put its numbers in voice-id.json.")
FRAME_BYTES = WHISPER_RATE * FRAME_MS // 1000 * 2
PIECE_SAMPLES = 2 * WHISPER_RATE
FEWEST_SAMPLES = 12400

Embed = Callable[[numpy.ndarray], numpy.ndarray]


class SpeechDetector(Protocol):

    def is_speech(self, frame: bytes) -> bool: ...


class VoiceModel:

    def __init__(self, name: str, embed: Embed, levels: Levels, speech: SpeechDetector, mean: numpy.ndarray | float = 0.0,
                 scale: numpy.ndarray | float = 1.0, problem: str = "", fingerprint: str = ""):
        self.name = name
        self.embed = embed
        self.levels = levels
        self.mean = mean
        self.scale = scale
        self.speech = speech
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
        missing = max(0, FEWEST_SAMPLES - len(samples))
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


def with_features(kind: str, embed: Embed) -> Embed:
    if not kind:
        return embed
    if kind != FEATURE_KIND:
        raise ValueError(f"the features {kind!r} of a sound model aren't known here")
    return lambda samples: embed(fbank(samples))


def carded_voice_model(folder: Path, load: Callable[[Path], Embed], speech: SpeechDetector) -> VoiceModel:
    card = json.loads((folder / MODEL_CARD).read_text(encoding="utf-8"))
    levels = Levels(float(card["same"]), float(card["different"]), float(card.get("speech_seconds", USUAL_SPEECH_SECONDS)))
    file = folder / Path(card["file"]).name
    fingerprint = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else ""
    embed = with_features(str(card.get("features", "")), load(file))
    if not fingerprint or card.get("sha256") != fingerprint:
        return VoiceModel(str(card["name"]), embed, levels, speech, problem=NOT_MEASURED, fingerprint=fingerprint)
    return VoiceModel(f"{card['name']} {fingerprint}", embed, levels, speech, fingerprint=fingerprint)
