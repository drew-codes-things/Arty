import wave

import numpy as np


def write(target, audio, rate, format=None, subtype=None):
    with wave.open(target, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes((audio * 32767).astype(np.int16).tobytes())
