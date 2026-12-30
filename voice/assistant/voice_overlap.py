from typing import Callable

from listening import FRAME_MS
from overlap import GO_ON, QUIET_FRAMES, STOP, UNDECIDED, Overlap
from speaker_match import NOT_SURE, SAME

FIRST_LOOK_FRAMES = 2000 // FRAME_MS
LOOK_EVERY_FRAMES = 600 // FRAME_MS
LAST_LOOK_FRAMES = 5000 // FRAME_MS


class TaughtVoiceOverlap:

    def __init__(self, judge_voice: Callable[[bytes], str], audio: bytes, sentence: str, words: Overlap | None):
        self.judge_voice = judge_voice
        self.audio = bytearray(audio)
        self.sentence = sentence
        self.words = words
        self.frames = 0
        self.quiet_run = 0
        self.voice = NOT_SURE
        self.is_finished = False

    @property
    def verdict(self) -> str:
        if self.voice == SAME:
            return self.words.verdict if self.words else STOP
        return GO_ON if self.is_finished else UNDECIDED

    @property
    def is_someone_else(self) -> bool:
        return self.is_finished and self.voice != SAME

    def hear(self, frame: bytes, voiced: bool) -> None:
        self.audio += frame
        self.frames += 1
        self.quiet_run = 0 if voiced else self.quiet_run + 1
        if self.words:
            self.words.hear(frame, voiced)
        if self.voice == SAME or self.is_finished:
            return
        has_ended = self.quiet_run >= QUIET_FRAMES or self.frames >= LAST_LOOK_FRAMES
        if has_ended or self._is_time_to_look():
            self.voice = self.judge_voice(bytes(self.audio))
        self.is_finished = has_ended

    def close(self) -> None:
        if self.words:
            self.words.close()

    def _is_time_to_look(self) -> bool:
        since_first = self.frames - FIRST_LOOK_FRAMES
        return since_first >= 0 and since_first % LOOK_EVERY_FRAMES == 0
