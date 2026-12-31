import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from process.asr_func.speaker_match import NOT_SURE, Heard, TeachingProblem, VoicePrint, decide, is_clear_enough, knows_its_own, print_from, sentences_agree, unit
from process.asr_func.voice_model import CANNOT_TELL, VoiceModel

DEFAULT_PRINT_FILE = "/var/lib/arty-voice/voice-print.json"
FILE_MODE = 0o600
LATEST_WHEN = 253_402_300_799
NOT_AVAILABLE = "There is no sound model here that can listen for a voice."
NOT_TAUGHT = "Teach Arty your voice first."
OTHER_MODEL = "The sound model has changed since you taught your voice. Teach it again."
UNREADABLE = ("The saved voice can't be read, so the voice check stays on and Arty follows nobody by voice. "
              "Teach it again, or forget it to go without the check.")
LEARN_AGAIN = "I can't read the voice I was taught, so I follow nobody by voice now. Please teach me your voice again."
TOO_NOISY = "There was too much noise behind your voice, so nothing changed. Teach it again when it's quieter."
NOT_ALIKE = "The sentences didn't sound enough like each other, so nothing changed. Teach it again in your normal voice."
KEPT_THE_OLD = "The new sentences weren't clear enough, so Arty kept the voice it knew."

log = logging.getLogger("arty-voice")


@dataclass(frozen=True)
class Saved:
    is_on: bool = False
    taught: VoicePrint | None = None
    knows_its_own: bool = False
    when: int = 0


class PrintFile:

    def __init__(self, path: Path):
        self.path = path
        self.staged = path.with_name(f".{path.name}.new")

    def load(self) -> Saved:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Saved()
        if not isinstance(saved.get("on"), bool) or not isinstance(saved.get("knows_its_own"), bool):
            raise ValueError("the switch of the voice check is missing")
        vector, when = tuple(float(value) for value in saved["vector"]), int(saved["when"])
        if unit(vector) is None or not 0 < when <= LATEST_WHEN:
            raise ValueError("the saved voice is damaged")
        return Saved(saved["on"], VoicePrint(str(saved["model"]), vector), saved["knows_its_own"], when)

    @property
    def is_there(self) -> bool:
        return os.path.exists(self.path)

    def save(self, saved: Saved) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clear_leftover()
        handle = os.open(self.staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as staged_file:
                json.dump({"on": saved.is_on, "model": saved.taught.model, "vector": saved.taught.vector,
                           "knows_its_own": saved.knows_its_own, "when": saved.when}, staged_file)
            os.chmod(self.staged, FILE_MODE)
            os.replace(self.staged, self.path)
        except BaseException:
            self.clear_leftover()
            raise

    def clear_leftover(self) -> None:
        self.staged.unlink(missing_ok=True)

    def forget(self) -> None:
        self.clear_leftover()
        self.path.unlink(missing_ok=True)


class VoiceGuard:

    def __init__(self, model: VoiceModel | None, file: PrintFile, clock=time.time):
        self.model = model
        self.file = file
        self.clock = clock
        self.is_unreadable = self.has_said_so = False
        self.saved = Saved()
        try:
            file.clear_leftover()
        except OSError as error:
            log.error("couldn't remove what a crash left of the taught voice: %s", type(error).__name__)
        try:
            self.saved = file.load()
        except Exception as error:
            log.error("couldn't read the taught voice, so nobody is followed by voice: %s", type(error).__name__)
            self.is_unreadable = True

    @property
    def is_on(self) -> bool:
        return self.saved.is_on or self.is_unreadable

    def words_when_not_sure(self, usual: str) -> str:
        if not self.is_unreadable:
            return usual
        has_said_so, self.has_said_so = self.has_said_so, True
        return "" if has_said_so else LEARN_AGAIN

    def verdict(self, audio: bytes) -> str:
        if self.why_not_taught():
            return NOT_SURE
        try:
            return decide(self.saved.taught, self.model.listen(audio), self.model.levels, self.model.name)
        except Exception:
            log.exception("the voice check failed, so this voice isn't trusted")
            return NOT_SURE

    def why_not_taught(self) -> str:
        return NOT_AVAILABLE if self.model is None else self.model.problem

    def why_not_on(self) -> str:
        if self.is_unreadable:
            return UNREADABLE
        if problem := self.why_not_taught():
            return problem
        if self.saved.taught is None:
            return NOT_TAUGHT
        if self.saved.taught.model != self.model.name:
            return OTHER_MODEL
        return "" if self.saved.knows_its_own else CANNOT_TELL

    def switch(self, is_on: bool) -> str:
        if self.is_unreadable or is_on:
            if problem := self.why_not_on():
                return problem
        if self.saved.taught is not None:
            self._keep(Saved(is_on, self.saved.taught, self.saved.knows_its_own, self.saved.when))
        return ""

    def learn(self, samples: Sequence[Heard]) -> str:
        if problem := self.why_not_taught():
            return problem
        if not all(map(is_clear_enough, samples)):
            return TOO_NOISY
        try:
            taught = print_from(samples, self.model.levels, self.model.name)
        except TeachingProblem as error:
            log.warning("couldn't learn the voice: %s", error)
            return KEPT_THE_OLD if self.saved.taught else CANNOT_TELL
        is_known = knows_its_own(samples, self.model.levels, self.model.name)
        if self.is_on and not is_known:
            return KEPT_THE_OLD if self.saved.taught else CANNOT_TELL
        if is_known and not sentences_agree(samples, self.model.levels):
            return NOT_ALIKE
        self._keep(Saved(self.is_on, taught, is_known, int(self.clock())))
        return "" if is_known else CANNOT_TELL

    def forget(self) -> None:
        self.file.forget()
        self.saved, self.is_unreadable = Saved(), False

    def status(self) -> dict:
        return {"available": not self.why_not_taught(), "taught": self.saved.when, "on": self.is_on, "kept": self.file.is_there,
                "note": self.why_not_on()}

    def _keep(self, saved: Saved) -> None:
        self.file.save(saved)
        self.saved, self.is_unreadable = saved, False


def voice_guard_from_settings(settings: Mapping[str, str], model: VoiceModel | None) -> VoiceGuard:
    return VoiceGuard(model, PrintFile(Path(settings.get("VOICE_PRINT_FILE", DEFAULT_PRINT_FILE))))
