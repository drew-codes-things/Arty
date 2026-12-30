import logging
from pathlib import Path
from typing import Callable, Mapping

from listening import LiveEar, SpeechDetector, TurnJudge, UtteranceCollector, WebrtcSpeech
from thought_pause import switched_on
from turn_models import (FRAME_MS, PAUSE_FRAMES, TURN_WAIT_FRAMES, SileroSpeech, SmartTurn, load_silero,
                         load_smart_turn)

DEFAULT_QUESTION_WAIT_MS = 300
DEFAULT_SMART_TURN_MODEL = "/opt/ai-arty/models/smart-turn-v3.2-cpu.onnx"
DEFAULT_SILERO_MODEL = "/opt/ai-arty/models/silero_vad.onnx"
DEFAULT_MOONSHINE_MODEL = "/opt/ai-arty/models/moonshine-tiny-streaming-en"
TURN_END_CHOICES = ("smart", "silence")
VAD_CHOICES = ("silero", "webrtc")
COMMAND_ENGINE_CHOICES = ("moonshine", "whisper")

log = logging.getLogger("arty-voice")


class Listening:

    def __init__(self, make_speech: Callable[[], SpeechDetector], turn: TurnJudge | None,
                 turn_wait_frames: int = TURN_WAIT_FRAMES, live: LiveEar | None = None,
                 pause_frames: int = PAUSE_FRAMES, question_frames: int = 0):
        self.question_frames = question_frames
        self.make_speech = make_speech
        self.turn = turn
        self.turn_wait_frames = turn_wait_frames
        self.live = live
        self.pause_frames = pause_frames

    def new_collector(self) -> UtteranceCollector:
        return UtteranceCollector(speech=self.make_speech(), turn=self.turn, turn_wait_frames=self.turn_wait_frames,
                                  live=self.live, pause_frames=self.pause_frames,
                                  question_frames=self.question_frames)


def load_listening(settings: Mapping[str, str]) -> Listening:
    turn_end = choice(settings, "VOICE_TURN_END", TURN_END_CHOICES)
    vad = choice(settings, "VOICE_VAD", VAD_CHOICES)
    wait_frames = turn_wait_frames(settings)
    pause_frames = turn_pause_frames(settings, wait_frames)
    command_engine = choice(settings, "COMMAND_ENGINE", COMMAND_ENGINE_CHOICES)
    make_speech = WebrtcSpeech
    if vad == "silero":
        make_speech = silero_or_none(Path(settings.get("SILERO_VAD_MODEL", DEFAULT_SILERO_MODEL))) or WebrtcSpeech
    turn = None
    if turn_end == "smart":
        turn = smart_turn_or_none(Path(settings.get("SMART_TURN_MODEL", DEFAULT_SMART_TURN_MODEL)))
    live = None
    if command_engine == "moonshine":
        live = moonshine_or_none(Path(settings.get("MOONSHINE_MODEL", DEFAULT_MOONSHINE_MODEL)))
    log.info("listening with %s speech detection, %s end-of-turn and %s commands",
             "silero" if make_speech is not WebrtcSpeech else "webrtc", "smart" if turn else "silence",
             "moonshine" if live else "whisper")
    return Listening(make_speech, turn, wait_frames, live, pause_frames, question_wait_frames(settings))


def choice(settings: Mapping[str, str], name: str, allowed: tuple[str, ...]) -> str:
    value = settings.get(name, allowed[0]).strip().lower()
    if value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}, not {value!r}")
    return value


def turn_wait_frames(settings: Mapping[str, str]) -> int:
    raw = settings.get("VOICE_TURN_WAIT_MS", str(TURN_WAIT_FRAMES * FRAME_MS))
    try:
        frames = int(raw) // FRAME_MS
    except ValueError:
        raise ValueError(f"VOICE_TURN_WAIT_MS must be a whole number of milliseconds, not {raw!r}") from None
    if frames <= PAUSE_FRAMES:
        raise ValueError(f"VOICE_TURN_WAIT_MS must be more than {PAUSE_FRAMES * FRAME_MS}, not {raw!r}")
    return frames


def turn_pause_frames(settings: Mapping[str, str], wait_frames: int) -> int:
    raw = settings.get("VOICE_TURN_PAUSE_MS", str(PAUSE_FRAMES * FRAME_MS))
    try:
        frames = int(raw) // FRAME_MS
    except ValueError:
        raise ValueError(f"VOICE_TURN_PAUSE_MS must be a whole number of milliseconds, not {raw!r}") from None
    if not 1 <= frames < wait_frames:
        raise ValueError(f"VOICE_TURN_PAUSE_MS must be from {FRAME_MS} up to less than VOICE_TURN_WAIT_MS, not {raw!r}")
    return frames


def question_wait_frames(settings: Mapping[str, str]) -> int:
    if not switched_on(settings, "VOICE_TURN_WORDS"):
        return 0
    raw = settings.get("VOICE_TURN_QUESTION_MS", str(DEFAULT_QUESTION_WAIT_MS))
    try:
        frames = int(raw) // FRAME_MS
    except ValueError:
        raise ValueError(f"VOICE_TURN_QUESTION_MS must be a whole number of milliseconds, not {raw!r}") from None
    if frames < 0:
        raise ValueError(f"VOICE_TURN_QUESTION_MS cannot be negative, not {raw!r}")
    return frames


def silero_or_none(path: Path) -> Callable[[], SileroSpeech] | None:
    if not path.is_file():
        log.warning("no Silero VAD model at %s, using webrtcvad", path)
        return None
    return load_silero(path)


def smart_turn_or_none(path: Path) -> SmartTurn | None:
    if not path.is_file():
        log.warning("no Smart Turn model at %s, ending turns on silence", path)
        return None
    return load_smart_turn(path)


def moonshine_or_none(folder: Path) -> LiveEar | None:
    if not folder.is_dir():
        log.warning("no Moonshine model at %s, transcribing commands with whisper", folder)
        return None
    from live_text import MoonshineEar
    return MoonshineEar.load(folder)
