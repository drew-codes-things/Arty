import re
from typing import Mapping

from listening import FRAME_MS, LiveText
from single_words import words_of
from thought_pause import switched_on
from wake import LAUGH

GO_ON = "go_on"
STOP = "stop"
OVERLAPPED_YES = "overlapped_yes"
UNDECIDED = "undecided"
DEFAULT_LIMIT_MS = 1500
QUIET_FRAMES = 10
LOOK_EVERY_FRAMES = 8
UNREAD_LIMIT_FRAMES = 15
SENTENCE_WORDS = 3
GO_ON_PHRASES = re.compile(r"\b(?:i see|got it|go on|carry on|all right)\b")
STOP_PHRASES = re.compile(
    r"\b(?:stop|wait|no|nope|nah|nuh|uh uh(?! huh)|arty|artie|quiet|enough|pause|actually|shush|shut up|"
    r"hang on|hold on)\b")
LISTENING_WORDS = frozenset({
    "mm", "mmm", "mhm", "mmhm", "hm", "hmm", "uh", "huh", "um", "ah", "oh", "ooh", "aha", "wow", "lol", "yeah", "yes",
    "yep", "yup", "aye", "right", "okay", "ok", "sure", "cool", "nice", "lovely", "great", "good", "true", "fine",
    "really"})
YES_WORDS = frozenset({"yes", "yeah", "yep", "yup", "aye", "sure", "okay", "ok"})
POLITE_WORDS = frozenset({"please", "thanks", "pls", "plz"})
SAID_WITH_A_SNEER = re.compile(r"(?:oh )?(?:yeah|yea|sure) right")
HESITATIONS = frozenset({"mm", "mmm", "mhm", "mmhm", "hm", "hmm", "uh", "um", "ooh", "aha"})
NO_PART_OF_A_YES = frozenset({"nice", "lovely", "really", "true", "wow", "lol", "good", "huh"}) | HESITATIONS
YES_PHRASES = re.compile(r"\b(?:let's (?:do (?:it|this|that)|go)|that works|(?:yes|yeah|yep|yup|sure|okay|ok) you (?:can|may))\b")


def is_a_yes(words: list[str]) -> bool:
    said = " ".join(words)
    if SAID_WITH_A_SNEER.fullmatch(said):
        return False
    words = YES_PHRASES.sub("yes", said).split()
    return not YES_WORDS.isdisjoint(words) and (LISTENING_WORDS - NO_PART_OF_A_YES | POLITE_WORDS).issuperset(words)


def may_be_a_yes(words: list[str]) -> bool:
    return is_a_yes([word for word in words if word not in HESITATIONS])


def is_only_listening_noise(words: list[str]) -> bool:
    said = " ".join(words)
    if not words or STOP_PHRASES.search(said):
        return False
    remaining = words_of(GO_ON_PHRASES.sub(" ", said))
    return all(word in LISTENING_WORDS or LAUGH.match(word) for word in remaining)


def judge(text: str | None, quiet: bool, overdue: bool, asked: bool) -> str:
    words = words_of(text or "")
    if STOP_PHRASES.search(" ".join(words)):
        return STOP
    says_yes = asked and may_be_a_yes(words)
    harmless = says_yes or is_only_listening_noise(words)
    if quiet and harmless:
        return OVERLAPPED_YES if says_yes else GO_ON
    if quiet or overdue or (len(words) >= SENTENCE_WORDS and not harmless):
        return STOP
    return UNDECIDED


def limit_frames_from(settings: Mapping[str, str]) -> int | None:
    if not switched_on(settings, "VOICE_BACKCHANNEL"):
        return None
    raw = settings.get("VOICE_BACKCHANNEL_MS", str(DEFAULT_LIMIT_MS))
    try:
        frames = int(raw) // FRAME_MS
    except ValueError:
        raise ValueError(f"VOICE_BACKCHANNEL_MS must be a whole number of milliseconds, not {raw!r}") from None
    if frames <= QUIET_FRAMES:
        raise ValueError(f"VOICE_BACKCHANNEL_MS must be more than {QUIET_FRAMES * FRAME_MS}, not {raw!r}")
    return frames


class Overlap:

    def __init__(self, live: LiveText, audio: bytes, sentence: str, limit_frames: int):
        self.live = live
        self.audio = bytearray(audio)
        self.sentence = sentence
        self.asked = sentence.rstrip().endswith("?")
        self.limit_frames = limit_frames
        self.frames = 0
        self.quiet_run = 0
        self.quiet_ticket = 0
        self.text: str | None = None
        self.verdict = UNDECIDED
        live.add(audio)
        self.ticket = live.look()

    def hear(self, frame: bytes, voiced: bool) -> None:
        self.audio += frame
        if self.verdict != UNDECIDED:
            return
        self.live.add(frame)
        self.frames += 1
        self.quiet_run = 0 if voiced else self.quiet_run + 1
        if voiced:
            self.quiet_ticket = 0
        self._look_again()
        self.verdict = self._judge_now()

    def close(self) -> None:
        self.live.cancel()

    def _look_again(self) -> None:
        latest = self.live.seen(self.ticket)
        if latest is not None:
            self.text = latest
        if self.quiet_run == QUIET_FRAMES:
            self.ticket = self.quiet_ticket = self.live.look()
        elif self.quiet_run == 0 and self.frames % LOOK_EVERY_FRAMES == 0 and latest is not None:
            self.ticket = self.live.look()

    def _judge_now(self) -> str:
        if self.live.failed():
            return STOP
        after_quiet = self.live.seen(self.quiet_ticket) if self.quiet_ticket else None
        if after_quiet is not None:
            self.text = after_quiet
        if not self.text and self.frames >= UNREAD_LIMIT_FRAMES:
            return STOP
        return judge(self.text, after_quiet is not None, self.frames >= self.limit_frames, self.asked)
