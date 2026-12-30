import os

import numpy as np
from note import note

RATE = 24000


class Kokoro:
    def __init__(self, *_files):
        return

    def create_timed(self, text, voice, speed, lang):
        note(f"said by {voice}: {text}")
        return np.zeros(int(RATE * float(os.environ.get("STAND_IN_SPEECH_SECONDS", "0.1"))), "float32"), RATE, []
