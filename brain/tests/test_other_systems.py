import os
import re
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import data_places  # noqa: E402
import easy_start  # noqa: E402
import file_lock  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
DATA_PATH = re.compile(r'"(/srv/ai/[^"\s]+)"')
NAMED = re.compile(r'"([A-Z][A-Z_]+)"')
LINUX_ONLY_FLAGS = ("O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_DIRECTORY")
LONGEST_SECONDS = 120
KEYS = {"BRAIN_API_KEY": "test", "MCPO_API_KEY": "test"}
WITHOUT_LINUX_PARTS = f"""
import os, subprocess, sys, types
sys.modules.update(dict.fromkeys(("fcntl", "grp", "pty", "pwd", "resource", "termios"), None))
sys.modules["msvcrt"] = types.SimpleNamespace(locking=lambda *_: None, LK_LOCK=1, LK_NBLCK=2)
for name in {LINUX_ONLY_FLAGS!r}:
    delattr(os, name)
import brain, easy_start, artybox_app
print("started")
"""


class WithoutLinux(unittest.TestCase):
    def test_the_brain_loads_without_what_windows_lacks(self):
        with tempfile.TemporaryDirectory() as folder:
            places = data_places.settings_under(folder)
            environment = {**os.environ, **places, "BRAIN_CONFIG": str(BRAIN / "brain.json"), "PYTHONPATH": str(BRAIN), **KEYS}
            (Path(folder) / "brain/state").mkdir(parents=True)
            done = subprocess.run([sys.executable, "-c", WITHOUT_LINUX_PARTS], cwd=folder, env=environment, capture_output=True, text=True,
                                  timeout=LONGEST_SECONDS)
        self.assertEqual((done.returncode, done.stdout), (0, "started\n"), done.stderr[-2000:])

    def test_a_file_is_locked_the_way_the_system_has(self):
        asked = []
        windows = types.SimpleNamespace(locking=lambda *given: asked.append(given), LK_LOCK=1, LK_NBLCK=2)
        with tempfile.TemporaryFile() as handle, mock.patch.object(file_lock, "fcntl", None), \
                mock.patch.object(file_lock, "msvcrt", windows, create=True):
            file_lock.hold(handle)
            file_lock.hold(handle, waits=False)
            self.assertEqual(asked, [(handle.fileno(), 1, 1), (handle.fileno(), 2, 1)])

    @unittest.skipIf(os.name == "nt", "the lock of Windows is tried above")
    def test_a_lock_that_somebody_holds_is_an_error_when_it_does_not_wait(self):
        with tempfile.NamedTemporaryFile() as first, open(first.name) as second:
            file_lock.hold(first)
            with self.assertRaises(OSError):
                file_lock.hold(second, waits=False)


class WhereTheProgramsWrite(unittest.TestCase):
    def test_a_service_without_a_screen_gives_them_its_log(self):
        with tempfile.TemporaryDirectory() as folder, open(Path(folder) / "log", "w+", encoding="utf-8") as log:
            (Path(folder) / "speaks.py").write_text("import sys\nprint('said')\nprint('warned', file=sys.stderr)\n")
            with mock.patch.object(easy_start, "CODE", Path(folder)), self.assertLogs("brain.easy_start"):
                easy_start.run_together(["speaks.py"], dict(os.environ), threading.Event(), log)
            log.seek(0)
            self.assertEqual(sorted(log.read().split()), ["said", "warned"])


class DataPlaces(unittest.TestCase):
    def written_in_the_code(self) -> dict[str, str]:
        found = {}
        for file in sorted(BRAIN.glob("*.py")):
            text = file.read_text(encoding="utf-8")
            if file.name != "data_places.py":
                found.update({path: file.name for path in DATA_PATH.findall(text)})
        return found

    def test_every_place_in_the_code_can_be_moved(self):
        code = "\n".join(file.read_text(encoding="utf-8") for file in BRAIN.glob("*.py") if file.name != "data_places.py")
        moved = {f"/srv/ai/{path}" for path in data_places.PLACES.values()}
        elsewhere = {"/srv/ai/brain/brain.json", "/srv/ai/secrets/online-models.json", "/srv/ai/secrets/recall-left-out.key"}
        written = self.written_in_the_code()
        self.assertGreater(len(written), 40)
        self.assertEqual({path: name for path, name in written.items() if path not in moved | elsewhere}, {})
        self.assertEqual(set(data_places.PLACES) - set(NAMED.findall(code)), set())

    def test_nothing_is_left_outside_the_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = data_places.settings_under(folder)
            self.assertTrue(all(Path(place).is_relative_to(folder) for place in settings.values()))
            self.assertEqual(settings["BRAIN_DB"], str(Path(folder) / "brain/state/arty.db"))
            self.assertEqual(settings["BRAIN_CONFIG"], str(Path(folder) / "brain/live-settings/brain.json"))


if __name__ == "__main__":
    unittest.main()
