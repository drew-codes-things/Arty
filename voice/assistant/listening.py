import asyncio
import logging
import time
from collections import deque
from typing import Callable, Iterator, Protocol

import numpy
import webrtcvad

from thought_pause import finished_question
from turn_models import (END_SILENCE_FRAMES, FRAME_MS, MIN_SPEECH_FRAMES, PAUSE_FRAMES, TURN_WAIT_FRAMES, WHISPER_RATE,
                         quiet_ends_turn)

HUB_RATE = 48000
DOWNSAMPLE = HUB_RATE // WHISPER_RATE
SAMPLE_BYTES = 2
FRAME_BYTES = WHISPER_RATE * FRAME_MS // 1000 * 2
PRE_ROLL_FRAMES = 10
START_FRAMES = 3
MAX_FRAMES = 15 * 1000 // FRAME_MS
VAD_AGGRESSIVENESS = 2
LOST_SOUND_SECONDS = 1.0
RUNS_ON_FRAMES = PAUSE_FRAMES + START_FRAMES

log = logging.getLogger("arty-voice")


class SpeechDetector(Protocol):

    def is_speech(self, frame: bytes) -> bool: ...


class TurnJudge(Protocol):

    def finished(self, audio: bytes) -> bool: ...


class LiveText(Protocol):

    def add(self, audio: bytes) -> None: ...

    def look(self) -> int: ...

    def seen(self, ticket: int) -> str | None: ...

    def failed(self) -> bool: ...

    def finish(self) -> str: ...

    def cancel(self) -> None: ...


class LiveEar(Protocol):

    def start(self) -> LiveText: ...


class Utterance(bytes):

    live: LiveText | None
    speech_ended: float | None
    overlapped: bool
    speech_began: float | None
    words: str | None
    look: asyncio.Task | None
    finding: str | None
    help_text: str
    help_after_name: str | None
    heard: list[str]
    waited_behind_help: bool
    is_withdrawn: bool
    cut_answer: str
    cut_at: int

    def __new__(cls, audio: bytes, live: LiveText | None = None, speech_ended: float | None = None,
                overlapped: bool = False, speech_began: float | None = None):
        utterance = super().__new__(cls, audio)
        utterance.live = live
        utterance.speech_ended = speech_ended
        utterance.overlapped = overlapped
        utterance.speech_began = speech_began
        utterance.words = utterance.look = utterance.finding = None
        utterance.help_text, utterance.help_after_name, utterance.heard = "", None, []
        utterance.waited_behind_help = utterance.is_withdrawn = False
        utterance.cut_answer, utterance.cut_at = "", 0
        return utterance


class WebrtcSpeech:

    def __init__(self, aggressiveness: int = VAD_AGGRESSIVENESS):
        self.vad = webrtcvad.Vad(aggressiveness)

    def is_speech(self, frame: bytes) -> bool:
        return self.vad.is_speech(frame, WHISPER_RATE)


class Downsampler:

    def __init__(self):
        self.leftover = numpy.zeros(0, dtype=numpy.int16)
        self.split_byte = b""

    def feed(self, chunk: bytes) -> bytes:
        data = self.split_byte + chunk
        whole = len(data) - len(data) % SAMPLE_BYTES
        self.split_byte = data[whole:]
        samples = numpy.concatenate([self.leftover, numpy.frombuffer(data[:whole], dtype=numpy.int16)])
        usable = len(samples) - len(samples) % DOWNSAMPLE
        self.leftover = samples[usable:]
        averaged = samples[:usable].reshape(-1, DOWNSAMPLE).mean(axis=1)
        return averaged.astype(numpy.int16).tobytes()


class UtteranceCollector:

    def __init__(self, aggressiveness: int = VAD_AGGRESSIVENESS, speech: SpeechDetector | None = None,
                 turn: TurnJudge | None = None, turn_wait_frames: int = TURN_WAIT_FRAMES,
                 live: LiveEar | None = None, pause_frames: int = PAUSE_FRAMES,
                 clock: Callable[[], float] = time.monotonic, question_frames: int = 0):
        self.question_frames = question_frames
        self.question_ticket = 0
        self.speech = speech or WebrtcSpeech(aggressiveness)
        self.clock = clock
        self.turn = turn
        self.turn_wait_frames = turn_wait_frames
        self.base_pause_frames = pause_frames
        self.pause_frames = pause_frames
        self.live = live
        self.live_text: LiveText | None = None
        self.sound_came_at = clock()
        self.reset()

    def is_collecting(self) -> bool:
        return bool(self.frames) and self.clock() - self.sound_came_at < LOST_SOUND_SECONDS

    def wait_longer_before_judging(self, pause_frames: int) -> None:
        self.pause_frames = max(self.base_pause_frames, pause_frames)

    def reset(self) -> None:
        self._drop_live_text()
        self.pending = b""
        self.overlapped = False
        self.overlapped_frames = 0
        self.pre_roll: deque[bytes] = deque(maxlen=PRE_ROLL_FRAMES)
        self.frames: list[bytes] = []
        self.speech_run = 0
        self.speech_frames = 0
        self.silence_run = 0
        self.talk_frames = 0
        self.quiet_frames = 0
        self.skipping_rest = False
        self.judge_failed = False
        self.judged_unfinished = False

    def pass_over(self, audio: bytes) -> None:
        if self.frames or self.skipping_rest:
            self.reset()
        for frame in self._whole_frames(audio):
            is_speech = self.speech.is_speech(frame)
            self._follow_the_talk(is_speech)
            if is_speech:
                self.pre_roll.append(frame)
                self.speech_run += 1
                self.overlapped_frames = RUNS_ON_FRAMES
            else:
                self.pre_roll.clear()
                self.speech_run = 0
                self.overlapped_frames -= 1

    def take_overlapped(self, audio: bytes, grace_frames: int = 0) -> list[Utterance]:
        self.reset()
        self.overlapped_frames = len(audio) // FRAME_BYTES + grace_frames + START_FRAMES
        return self.feed(audio)

    def _whole_frames(self, audio: bytes) -> Iterator[bytes]:
        self.pending += audio
        while len(self.pending) >= FRAME_BYTES:
            frame, self.pending = self.pending[:FRAME_BYTES], self.pending[FRAME_BYTES:]
            yield frame

    def feed(self, audio: bytes) -> list[Utterance]:
        finished = []
        self.sound_came_at = self.clock()
        for frame in self._whole_frames(audio):
            utterance = self._frame(frame, self.speech.is_speech(frame))
            if utterance:
                finished.append(utterance)
        return finished

    def _follow_the_talk(self, is_speech: bool) -> None:
        self.quiet_frames = 0 if is_speech else self.quiet_frames + 1
        if is_speech or self.talk_frames:
            self.talk_frames += 1
        if self.quiet_frames > RUNS_ON_FRAMES and not self.frames:
            self.talk_frames = 0

    def _frame(self, frame: bytes, is_speech: bool) -> Utterance | None:
        self.overlapped_frames -= 1
        self._follow_the_talk(is_speech)
        if self.skipping_rest:
            return self._skip_until_quiet(is_speech)
        if not self.frames:
            return self._waiting(frame, is_speech)
        self.frames.append(frame)
        if self.live_text:
            self.live_text.add(frame)
        self.speech_frames += is_speech
        self.silence_run = 0 if is_speech else self.silence_run + 1
        self.judged_unfinished = self.judged_unfinished and not is_speech
        quiet = self._turn_has_ended() or self._asked_a_whole_question()
        if not quiet and len(self.frames) < MAX_FRAMES:
            return None
        utterance = self._what_was_said()
        self._drop_live_text()
        self.skipping_rest = not quiet
        self.frames, self.speech_frames, self.silence_run, self.speech_run = [], 0, 0, 0
        self.talk_frames = 0
        self.pause_frames = self.base_pause_frames
        self.judge_failed = False
        self.judged_unfinished = False
        self.pre_roll.clear()
        return utterance

    def _what_was_said(self) -> Utterance | None:
        if self.speech_frames < MIN_SPEECH_FRAMES:
            return None
        live_text, self.live_text = self.live_text, None
        return Utterance(b"".join(self.frames), live_text, self._speech_ended(), self.overlapped, self._speech_began())

    def cut_off(self) -> Utterance | None:
        utterance = self._what_was_said()
        self.reset()
        return utterance

    def _speech_ended(self) -> float:
        return self.clock() - self.silence_run * FRAME_MS / 1000

    def _speech_began(self) -> float:
        frames_still_to_read = len(self.pending) // FRAME_BYTES
        return self.clock() - (self.talk_frames + frames_still_to_read) * FRAME_MS / 1000

    def _asked_a_whole_question(self) -> bool:
        if not self.question_frames or self.live_text is None or self.pause_frames > self.base_pause_frames:
            return False
        if self.silence_run == 1:
            self.question_ticket = self.live_text.look()
        if self.silence_run < self.question_frames or self.speech_frames < MIN_SPEECH_FRAMES:
            return False
        words = self.live_text.seen(self.question_ticket)
        return words is not None and finished_question(words) and self._judge_accepts_the_question()

    def _judge_accepts_the_question(self) -> bool:
        if self.turn is None or self.judge_failed:
            return True
        return not self.judged_unfinished and self._judge_says_finished()

    def _turn_has_ended(self) -> bool:
        has_judge = self.turn is not None and not self.judge_failed
        ended = quiet_ends_turn(self.silence_run, self.speech_frames, has_judge, self.pause_frames, self.turn_wait_frames)
        return self._judge_says_finished() if ended is None else ended

    def _judge_says_finished(self) -> bool:
        try:
            finished = self.turn.finished(b"".join(self.frames))
            self.judged_unfinished = not finished
            return finished
        except Exception:
            log.exception("the end-of-turn model failed, using the silence rule for this turn")
            self.judge_failed = True
            return self.silence_run >= END_SILENCE_FRAMES

    def _skip_until_quiet(self, is_speech: bool) -> None:
        self.silence_run = 0 if is_speech else self.silence_run + 1
        if self.silence_run >= END_SILENCE_FRAMES:
            self.skipping_rest = False
            self.silence_run = 0
        return None

    def _waiting(self, frame: bytes, is_speech: bool) -> None:
        self.pre_roll.append(frame)
        self.speech_run = self.speech_run + 1 if is_speech else 0
        if self.speech_run >= START_FRAMES:
            self.frames = list(self.pre_roll)
            self.speech_frames = min(self.speech_run, len(self.frames))
            self.overlapped = self.overlapped_frames > 0
            self._start_live_text()
        return None

    def _start_live_text(self) -> None:
        if self.live is None:
            return
        self.live_text = self.live.start()
        self.live_text.add(b"".join(self.frames))

    def _drop_live_text(self) -> None:
        if self.live_text is not None:
            self.live_text.cancel()
        self.live_text = None
