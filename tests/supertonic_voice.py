import importlib
import io
import os
import wave
from array import array
from pathlib import Path

PACKAGE = "sherpa_onnx"
DEFAULT_FOLDER = "/opt/ai-arty/models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
FILES = {
    "duration_predictor": "duration_predictor.int8.onnx",
    "text_encoder": "text_encoder.int8.onnx",
    "vector_estimator": "vector_estimator.int8.onnx",
    "vocoder": "vocoder.int8.onnx",
    "tts_json": "tts.json",
    "unicode_indexer": "unicode_indexer.bin",
    "voice_style": "voice.bin",
}
VOICES = ("F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5")
VOICE = "M1"
STEPS = 8
SPEED = 1.0
PEAK = 32767
PROCESSORS = Path("/sys/devices/system/cpu")


class NotInstalled(Exception):
    pass


def cores() -> int:
    processors = os.sched_getaffinity(0) if hasattr(os, "sched_getaffinity") else range(os.cpu_count() or 1)
    siblings = {processor: PROCESSORS / f"cpu{processor}" / "topology" / "thread_siblings_list" for processor in processors}
    return len({path.read_text(encoding="utf-8") if path.is_file() else processor for processor, path in siblings.items()})


def package_or_none():
    try:
        return importlib.import_module(PACKAGE)
    except ModuleNotFoundError as missing:
        if missing.name != PACKAGE:
            raise
        return None


def missing_files(folder: Path) -> list[str]:
    if not folder.is_dir():
        return [f"the folder {folder}"]
    names = [name for name in FILES.values() if not (folder / name).is_file()]
    return [f"{', '.join(names)} in {folder}"] if names else []


def pcm(samples: list[float]) -> bytes:
    return array("h", [max(-PEAK, min(PEAK, int(PEAK * sample))) for sample in samples]).tobytes()


class SupertonicVoice:

    def __init__(self, folder: Path):
        package = package_or_none()
        missing = ([] if package else ["the package sherpa-onnx"]) + missing_files(folder)
        if missing:
            raise NotInstalled(f"missing: {' and '.join(missing)}; docs/scores.md says how to get it")
        files = package.OfflineTtsSupertonicModelConfig(**{part: str(folder / name) for part, name in FILES.items()})
        settings = package.OfflineTtsConfig(model=package.OfflineTtsModelConfig(supertonic=files, num_threads=cores(), provider="cpu"))
        if not settings.validate():
            raise RuntimeError(f"the engine refused the files in {folder}")
        self.engine = package.OfflineTts(settings)
        self.how = package.GenerationConfig()
        self.how.sid = VOICES.index(VOICE)
        self.how.num_steps = STEPS
        self.how.speed = SPEED
        self.how.extra = {"lang": "en"}

    def wav(self, text: str) -> bytes:
        sound = self.engine.generate(text, self.how)
        samples = sound.samples
        if not samples:
            raise RuntimeError("the engine made no sound")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(sound.sample_rate)
            writer.writeframes(pcm(samples))
        return buffer.getvalue()


def installed_voice() -> SupertonicVoice:
    return SupertonicVoice(Path(os.environ.get("SUPERTONIC_MODEL", DEFAULT_FOLDER)))
