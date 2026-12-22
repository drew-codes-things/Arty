import array
import math
import operator
import random
import wave
from pathlib import Path

RAIN, WAVES, WARM, NONE = "rain", "waves", "warm", "none"
BACKGROUNDS = (RAIN, WAVES, WARM, NONE)
LOOP_SECONDS = 8
BED_UNDER_VOICE = 0.1
FADE_SECONDS = 2.0
LOUDEST = 32767
QUIETEST = -32768
FILTER_WARM_UP_SAMPLES = 2000
NOISE_SMOOTHING = {RAIN: 0.45, WAVES: 0.06}
SWELL_FLOOR = 0.25
WARM_TONES = ((110, 1.0), (165, 0.5), (220, 0.25))
BLOCK_FRAMES = 1 << 16


def loudness(samples: array.array) -> float:
    return math.sqrt(sum(map(operator.mul, samples, samples)) / len(samples)) if samples else 0.0


def smoothed_noise(length: int, smoothing: float, seed: int) -> list[float]:
    source = random.Random(seed)
    noise = [source.uniform(-1.0, 1.0) for _ in range(length)]
    level = 0.0
    for sample in noise[-FILTER_WARM_UP_SAMPLES:]:
        level += smoothing * (sample - level)
    smooth = []
    for sample in noise:
        level += smoothing * (sample - level)
        smooth.append(level)
    return smooth


def warm_tone(length: int, rate: int) -> list[float]:
    return [sum(weight * math.sin(2 * math.pi * pitch * index / rate) for pitch, weight in WARM_TONES)
            for index in range(length)]


def bed_shape(kind: str, rate: int, seed: int) -> list[float]:
    length = LOOP_SECONDS * rate
    if kind == WARM:
        return warm_tone(length, rate)
    noise = smoothed_noise(length, NOISE_SMOOTHING[kind], seed)
    if kind == RAIN:
        return noise
    return [sample * (SWELL_FLOOR + (1 - SWELL_FLOOR) * math.sin(math.pi * index / length) ** 2)
            for index, sample in enumerate(noise)]


def bed_loop(kind: str, rate: int, seed: int, voice_loudness: float) -> array.array:
    shape = bed_shape(kind, rate, seed)
    natural = math.sqrt(sum(sample * sample for sample in shape) / len(shape))
    scale = BED_UNDER_VOICE * voice_loudness / natural
    return array.array("h", (int(max(QUIETEST, min(LOUDEST, sample * scale))) for sample in shape))


def fade(index: int, total: int, ramp: int) -> float:
    return max(0.0, min(1.0, index / ramp, (total - 1 - index) / ramp))


def bed_block(loop: array.array, start: int, frames: int, total: int, ramp: int) -> array.array:
    offset = start % len(loop)
    block = loop[offset:offset + frames]
    while len(block) < frames:
        block += loop[:frames - len(block)]
    if start < ramp or start + frames > total - ramp:
        block = array.array("h", (int(sample * fade(start + index, total, ramp)) for index, sample in enumerate(block)))
    return block


def mixed(voice: array.array, bed: array.array) -> array.array:
    if not any(voice):
        return bed
    return array.array("h", (QUIETEST if total < QUIETEST else LOUDEST if total > LOUDEST else total
                             for total in map(operator.add, voice, bed)))


def write_wav(voice_path: Path, wav_path: Path, rate: int, loop: array.array | None, check_wanted) -> None:
    total = voice_path.stat().st_size // 2
    ramp = max(1, min(int(FADE_SECONDS * rate), total // 2))
    start = 0
    with open(voice_path, "rb") as source, wave.open(str(wav_path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.setnframes(total)
        while data := source.read(BLOCK_FRAMES * 2):
            check_wanted()
            voice = array.array("h", data)
            if loop is not None:
                voice = mixed(voice, bed_block(loop, start, len(voice), total, ramp))
            writer.writeframesraw(voice.tobytes())
            start += len(data) // 2
