import os
import time
from pathlib import Path
from types import SimpleNamespace

from note import note

time.sleep(float(os.environ.get("STAND_IN_LOAD_SECONDS", "0")))


class WhisperModel:
    def __init__(self, *_arguments, **_options):
        Path(f"{os.environ['STAND_IN_NOTES']}.offline").write_text(os.environ.get("HF_HUB_OFFLINE", ""))

    def transcribe(self, _audio, **_options):
        if "STAND_IN_HEARING_SECONDS" in os.environ:
            note("hearing")
            time.sleep(float(os.environ["STAND_IN_HEARING_SECONDS"]))
        return [SimpleNamespace(text=os.environ.get("STAND_IN_HEARD", "Arty, what is up?"))], None
