import os
import threading
import time

import numpy as np
from note import note

BLOCK_SECONDS = 0.003
LOUD_BLOCKS = range(40, 90)
BLOCKS_IN_A_ROUND = 250


def _terminate():
    return


def _initialize():
    return


class PortAudioError(Exception):
    pass


def query_devices(kind):
    return {"name": os.environ.get("STAND_IN_SPEAKER", "Speakers")}


class InputStream:
    def __init__(self, blocksize, callback, **_options):
        self.blocksize, self.callback = blocksize, callback
        self.is_on = False

    def _feed(self):
        number = 0
        while self.is_on:
            level = 0.3 if number % BLOCKS_IN_A_ROUND in LOUD_BLOCKS else 0.0001
            self.callback(np.full((self.blocksize, 1), level, dtype="float32"), self.blocksize, None, None)
            number += 1
            time.sleep(BLOCK_SECONDS)

    def start(self):
        note("microphone opened")
        self.is_on = True
        threading.Thread(target=self._feed, daemon=True).start()

    def stop(self):
        self.is_on = False

    def close(self):
        note("microphone closed")


class RawOutputStream:
    def __init__(self, samplerate, channels, dtype):
        self.samplerate = samplerate

    def start(self):
        note("speaker opened")

    def write(self, block):
        time.sleep(len(block) / 2 / self.samplerate)

    def abort(self):
        note("speaker cut")

    def stop(self):
        return

    def close(self):
        note("speaker closed")
