import functools
import importlib
import importlib.util
import io
import os
import wave
from pathlib import Path
from types import ModuleType

import numpy

from prosody import sentence_prosody

PACKAGES = ("kokoro_onnx", "onnxruntime")
DEFAULT_FOLDER = "/opt/ai-arty/models/kokoro"
MODEL_FILE = "kokoro-v1.0.int8.onnx"
VOICES_FILE = "voices-v1.0.bin"
BRITISH, AMERICAN = "british", "american"
VOICES = {BRITISH: ("bm_fable", "en-gb"), AMERICAN: ("am_michael", "en-us")}
DEFAULT_VOICE = BRITISH
MOST_MEMORY_BYTES = 500 * 1024 * 1024
GROW_ONLY_AS_NEEDED = 1
WARM_UP = "Ready."
SAMPLE_BYTES = 2
FULL_SCALE = 32767
AS_LOUD_AS_PIPER = 2.3
SOFT_FROM = 0.7
FADE_SECONDS = 0.005
PAUSE_AFTER_A_SENTENCE_SECONDS = 0.2
PAUSE_INSIDE_A_SENTENCE_SECONDS = 0.08
SENTENCE_ENDS = (".", "!", "?", "\u2026")
CLOSING_MARKS = "\"')]\u201d\u2019"


def is_set_up(folder: Path) -> bool:
    return all((folder / name).is_file() for name in (MODEL_FILE, VOICES_FILE)) and all(map(importlib.util.find_spec, PACKAGES))


@functools.lru_cache(maxsize=1)
def limit_the_memory(runtime: ModuleType) -> None:
    memory = runtime.OrtMemoryInfo("Cpu", runtime.OrtAllocatorType.ORT_ARENA_ALLOCATOR, 0, runtime.OrtMemType.DEFAULT)
    limits = runtime.OrtArenaCfg({"max_mem": MOST_MEMORY_BYTES, "arena_extend_strategy": GROW_ONLY_AS_NEEDED})
    runtime.create_and_register_allocator(memory, limits)


def opened_session(runtime: ModuleType, model: Path):
    limit_the_memory(runtime)
    options = runtime.SessionOptions()
    options.intra_op_num_threads = len(os.sched_getaffinity(0))
    options.add_session_config_entry("session.use_env_allocators", "1")
    return runtime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])


def softly_limited(samples: numpy.ndarray) -> numpy.ndarray:
    level = numpy.abs(samples)
    room = 1.0 - SOFT_FROM
    limited = numpy.where(level > SOFT_FROM, SOFT_FROM + room * numpy.tanh((level - SOFT_FROM) / room), level)
    return numpy.sign(samples) * limited


def with_faded_edges(samples: numpy.ndarray, rate: int) -> numpy.ndarray:
    count = min(int(FADE_SECONDS * rate), len(samples) // 2)
    shape = numpy.ones(len(samples))
    shape[:count] = numpy.arange(count) / max(1, count)
    shape[len(samples) - count:] = shape[:count][::-1]
    return samples * shape


def pause_after(text: str) -> float:
    is_a_whole_sentence = text.rstrip(CLOSING_MARKS).endswith(SENTENCE_ENDS)
    return PAUSE_AFTER_A_SENTENCE_SECONDS if is_a_whole_sentence else PAUSE_INSIDE_A_SENTENCE_SECONDS


def as_wav(samples: numpy.ndarray, rate: int, pause_seconds: float) -> bytes:
    if not len(samples) or not numpy.isfinite(samples).all() or not samples.any():
        raise RuntimeError("the engine made no sound")
    spoken = with_faded_edges(softly_limited(samples * AS_LOUD_AS_PIPER), rate)
    sound = numpy.concatenate((spoken, numpy.zeros(int(pause_seconds * rate))))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(SAMPLE_BYTES)
        writer.setframerate(rate)
        writer.writeframes((sound * FULL_SCALE).astype("<i2").tobytes())
    return buffer.getvalue()


class KokoroVoice:

    def __init__(self, folder: Path, expressive: bool = True):
        package, runtime = map(importlib.import_module, PACKAGES)
        self.engine = package.Kokoro.from_session(opened_session(runtime, folder / MODEL_FILE), str(folder / VOICES_FILE))
        self.expressive = expressive
        self.wav(WARM_UP, DEFAULT_VOICE)

    def wav(self, text: str, name: str) -> bytes:
        voice, language = VOICES[name]
        speed = sentence_prosody(text).speed if self.expressive else 1.0
        samples, rate = self.engine.create(text, voice=voice, speed=speed, lang=language)
        return as_wav(samples, rate, pause_after(text))
