import json
import sys
import wave
import zlib
from pathlib import Path

import numpy

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "voice" / "assistant"))

from turn_models import WHISPER_RATE
from voice_features import fbank
from wake_spotter import WakeSpotter, load_wake_spotter

OUT = REPO / "apps/android/core/src/test/resources/wake"
MODEL = REPO / "voice" / "models" / "hey-arty"
SEED = 7


def made_up():
    rng = numpy.random.default_rng(SEED)
    at = numpy.arange(WHISPER_RATE) / WHISPER_RATE
    yield "hiss", rng.normal(0, 900, WHISPER_RATE)
    yield "hum", 6000 * numpy.sin(2 * numpy.pi * 140 * at) * (1 + numpy.sin(2 * numpy.pi * 3 * at)) / 2
    yield "short", rng.normal(0, 3000, 5000)


def write_wav(path, samples):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(WHISPER_RATE)
        file.writeframes(samples)


def main():
    spotter = load_wake_spotter(MODEL)
    clips = {Path(name).stem: wave.open(name).readframes(-1) for name in sys.argv[1:]}
    clips |= {name: samples.astype("<i2").tobytes() for name, samples in made_up()}
    OUT.mkdir(parents=True, exist_ok=True)
    facts = {}
    for name, audio in clips.items():
        heard = []

        def embed(samples):
            heard.extend((samples, spotter.embed(samples)))
            return heard[1]

        score = WakeSpotter(embed, spotter.classifier).score(audio)
        samples, frames = heard
        write_wav(OUT / f"{name}.wav", audio)
        (OUT / f"{name}.frames").write_bytes(frames.astype("<f4").tobytes())
        features = fbank(numpy.frombuffer(audio, "<i2").astype(numpy.float32) / 32768)
        facts[name] = {"score": score, "crc": zlib.crc32(samples.astype("<f4").tobytes()), "frames": len(frames),
                       "features": [round(float(value), 5) for value in features[::40].reshape(-1)[::7]]}
    (OUT / "facts.json").write_text(json.dumps(facts, indent=1) + "\n")


if __name__ == "__main__":
    main()
