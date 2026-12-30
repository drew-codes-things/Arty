import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from speaker_match import NOT_SURE, Heard, TeachingProblem, VoicePrint, decide, is_clear_enough, knows_its_own, print_from, sentences_agree, unit
from voice_id import CANNOT_TELL, VoiceModel

DEFAULT_PRINT_FILE = "/var/lib/arty-voice/voice-print.json"
FILE_MODE = 0o600
LATEST_WHEN = 253_402_300_799
NOT_AVAILABLE = "There is no sound model here that can listen for a voice."
NOT_TAUGHT = "Teach Arty your voice first."
OTHER_MODEL = "The sound model has changed since you taught your voice. Teach it again."
UNREADABLE = "The saved voice can't be read, so Arty has no taught voice and the voice check is off. Teach it again."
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
        handle, staged = tempfile.mkstemp(dir=self.path.parent, prefix=".voice-print.")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as staged_file:
                json.dump({"on": saved.is_on, "model": saved.taught.model, "vector": saved.taught.vector,
                           "knows_its_own": saved.knows_its_own, "when": saved.when}, staged_file)
            os.chmod(staged, FILE_MODE)
            os.replace(staged, self.path)
        except BaseException:
            Path(staged).unlink(missing_ok=True)
            raise

    def forget(self) -> None:
        self.path.unlink(missing_ok=True)


class VoiceGuard:

    def __init__(self, model: VoiceModel | None, file: PrintFile, clock=time.time):
        self.model = model
        self.file = file
        self.clock = clock
        self.is_unreadable = False
        self.saved = Saved()
        try:
            self.saved = file.load()
        except Exception as error:
            log.error("couldn't read the taught voice, so the voice check is off: %s", type(error).__name__)
            self.is_unreadable = True

    @property
    def is_on(self) -> bool:
        return self.saved.is_on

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
        if is_on and (problem := self.why_not_on()):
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
            return KEPT_THE_OLD
        if is_known and not sentences_agree(samples, self.model.levels):
            return NOT_ALIKE
        self._keep(Saved(self.saved.is_on, taught, is_known, int(self.clock())))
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
