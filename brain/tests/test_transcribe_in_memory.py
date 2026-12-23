import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import media  # noqa: E402

FAKE_WHISPER = """
from types import SimpleNamespace
class WhisperModel:
    def __init__(self, *arguments, **options):
        pass
    def transcribe(self, sound, **options):
        said = sound if isinstance(sound, str) else sound.read().decode()
        return [SimpleNamespace(start=61, text=said)], SimpleNamespace(language="en")
"""


class TranscribeScript(unittest.TestCase):
    def test_it_is_stopped_when_it_takes_too_long(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "slow.py").write_text("import time\ntime.sleep(10)\nprint('[00:00] too late')")
        with mock.patch.object(media, "WHISPER_PYTHON", sys.executable), \
                mock.patch.object(media, "TRANSCRIBE_SCRIPT", Path(folder.name) / "slow.py"), self.assertRaises(media.MediaError):
            media.transcribe_in_memory(b"made up sound", 1)

    def test_it_reads_the_sound_from_standard_input_and_still_takes_a_file(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "faster_whisper.py").write_text(FAKE_WHISPER)
        with mock.patch.dict(os.environ, {"PYTHONPATH": folder.name, "PYTHONDONTWRITEBYTECODE": "1"}), \
                mock.patch.object(media, "WHISPER_PYTHON", sys.executable):
            self.assertEqual("(language: en)\n[01:01] made up sound", media.transcribe_in_memory(b"made up sound"))
            self.assertEqual("(language: en)\n[01:01] a-file.m4a", media.transcribe("a-file.m4a"))


if __name__ == "__main__":
    unittest.main()
