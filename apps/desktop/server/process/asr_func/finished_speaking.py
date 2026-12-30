import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

from process import config as cfg
from process.asr_func.turn_models import load_silero, load_smart_turn
from process.asr_func.turn_watch import TurnWatch, no_watch

AUTOMATIC = "automatic"
SIMPLE = "simple"
CHOICES = (AUTOMATIC, SIMPLE)
SETTING = ("listen", "finished_speaking")
FOLDER = Path("models", "turn")
AUTOMATIC_LINE = "Automatic: Arty waits a moment longer when your words sound unfinished."
SIMPLE_LINE = "Simple, by how loud it is: "


@dataclass(frozen=True)
class ModelFile:
    name: str
    sha256: str
    size: int | None = None

    @property
    def offered(self):
        return bool(self.sha256 and self.size)


VOICE_FILE = ModelFile("silero_vad.onnx", "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3")
TURN_FILE = ModelFile("smart-turn-v3.2-cpu.onnx", "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f")
FILES = (VOICE_FILE, TURN_FILE)


class CannotUse(Exception):
    pass


def find(file):
    places = (root / FOLDER / file.name for root in (cfg.DATA_ROOT, cfg.models_root()))
    return next((place for place in places if place.is_file()), None)


def _is_present(file):
    try:
        return find(file) is not None
    except OSError:
        return False


def _missing_line(missing):
    names = " and ".join(file.name for file in missing)
    line = f"{names} {'is' if len(missing) == 1 else 'are'} not on this computer"
    return line if all(file.offered for file in missing) else f"{line}, and Arty does not offer a download yet"


def _checked_paths():
    paths = {file: find(file) for file in FILES}
    missing = [file for file, path in paths.items() if path is None]
    if missing:
        raise CannotUse(_missing_line(missing))
    for file, path in paths.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != file.sha256:
            raise CannotUse(f"{file.name} is not the file Arty expects")
    return paths[VOICE_FILE], paths[TURN_FILE]


class FinishedSpeaking:
    def __init__(self, open_voice=load_silero, open_turn=load_smart_turn):
        self.open_voice = open_voice
        self.open_turn = open_turn
        self.lock = threading.Lock()
        self.models = None
        self.said = None

    @staticmethod
    def choice():
        return SIMPLE if cfg.setting(*SETTING, AUTOMATIC) == SIMPLE else AUTOMATIC

    def choose(self, choice):
        cfg.set_value(*SETTING, choice)
        return self.state()

    def watch_maker(self):
        models, _line = self._ready()
        if models is None:
            return no_watch
        new_speech, judge = models
        return lambda: TurnWatch(new_speech(), judge)

    def state(self):
        choice = self.choice()
        models, line = self._ready()
        return {"choice": choice, "using": SIMPLE if models is None else AUTOMATIC, "line": line,
                "files": [{"name": file.name, "size": file.size, "sha256": file.sha256, "offered": file.offered,
                           "present": _is_present(file)} for file in FILES]}

    def _ready(self):
        with self.lock:
            models, line, cause = self._models_line_and_cause()
            if line != self.said:
                kind = f" ({type(cause).__name__})" if cause else ""
                print(f"[listen] noticing when you have finished speaking. {line}{kind}", flush=True)
                self.said = line
            return models, line

    def _models_line_and_cause(self):
        if self.choice() == SIMPLE:
            return None, f"{SIMPLE_LINE}you chose this.", None
        try:
            self.models = self.models or self._open()
        except CannotUse as reason:
            return None, f"{SIMPLE_LINE}{reason}.", reason.__cause__
        return self.models, AUTOMATIC_LINE, None

    def _open(self):
        try:
            voice, turn = _checked_paths()
            return self.open_voice(voice), self.open_turn(turn)
        except CannotUse:
            raise
        except Exception as error:
            raise CannotUse("the files could not be opened") from error
