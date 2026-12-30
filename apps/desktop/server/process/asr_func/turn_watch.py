from collections import deque
from concurrent.futures import ThreadPoolExecutor

from process.asr_func.turn_models import (
    FRAME_MS,
    SMART_TURN_SECONDS,
    quiet_ends_turn,
)

JUDGED_FRAMES = SMART_TURN_SECONDS * 1000 // FRAME_MS
PCM_PEAK = 32767
EXTRA_WAIT_FRAMES = 900 // FRAME_MS

_judging = ThreadPoolExecutor(max_workers=1, thread_name_prefix="end-of-turn")


def pcm_of(frame):
    import numpy as np

    return (np.clip(frame, -1.0, 1.0) * PCM_PEAK).astype("int16").tobytes()


class TurnWatch:
    def __init__(self, speech, judge, ask=_judging.submit):
        self.speech = speech
        self.judge = judge
        self.ask = ask
        self.heard = deque(maxlen=JUDGED_FRAMES)
        self.speech_frames = 0
        self.silence_run = 0
        self.answer = None
        self.sounds_unfinished = False
        self.waited_frames = None

    def is_over(self, frame, over_by_loudness):
        self._hear(frame)
        if self.waited_frames is not None:
            self.waited_frames += 1
        elif over_by_loudness:
            self.waited_frames = 0
        else:
            return False
        return not self.sounds_unfinished or self.waited_frames >= EXTRA_WAIT_FRAMES

    def _hear(self, frame):
        if self.speech is None:
            return
        pcm = pcm_of(frame)
        try:
            is_speech = self.speech.is_speech(pcm)
        except Exception as error:
            print(f"[listen] the voice detector failed, using loudness for this turn: {type(error).__name__}", flush=True)
            self.speech = None
            self.sounds_unfinished = False
            return
        self.heard.append(pcm)
        if is_speech:
            self._speech_goes_on()
        else:
            self._listen_to_the_pause()

    def _speech_goes_on(self):
        self.speech_frames += 1
        self.silence_run = 0
        self.answer = None
        if self.waited_frames is None:
            self.sounds_unfinished = False

    def _listen_to_the_pause(self):
        self.silence_run += 1
        is_judging_point = quiet_ends_turn(self.silence_run, self.speech_frames, self.judge is not None) is None
        if is_judging_point and self.answer is None:
            self.answer = self.ask(self.judge.finished, b"".join(self.heard))
        if self.answer is not None and self.answer.done():
            self._take_the_answer()

    def _take_the_answer(self):
        answer, self.answer = self.answer, None
        try:
            self.sounds_unfinished = not answer.result()
        except Exception as error:
            print(f"[listen] the end-of-turn model failed, using loudness for this turn: {type(error).__name__}", flush=True)
            self.judge = None
            self.sounds_unfinished = False


def no_watch():
    return None


def turn_is_over(watch, frame, over_by_loudness):
    return over_by_loudness if watch is None else watch.is_over(frame, over_by_loudness)
