import contextlib
import errno
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import file_lock
import private_files
import settings_file
import setup_code
import setup_settings
import setup_state

try:
    import fcntl
except ImportError:
    fcntl = None

BRAIN = Path(__file__).resolve().parents[1]
SWITCH = setup_code.IN_APPS_SWITCH
TRIES = 200
SAVERS = 3
SHORT_WAIT = 0.3
START_SECONDS = 30
SAVER = """
import pathlib, sys, time
import settings_file
path, name, stop = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
written, lost = 0, 0
while not stop.exists():
    def changed(raw):
        global lost
        lost += raw[name] != written
        return {**raw, name: written + 1}
    settings_file.change(path, changed)
    written += 1
    time.sleep(0.01)
    if written == 1:
        print("saving", flush=True)
print(written, lost, flush=True)
"""
HOLDER = """
import sys, time
import settings_file
with settings_file.held(sys.argv[1]):
    print("held", flush=True)
    time.sleep(600)
"""


def ended(process: subprocess.Popen) -> None:
    process.kill()
    process.wait()
    process.stdout.close()


def started(test: unittest.TestCase, script: str, *words) -> subprocess.Popen:
    process = subprocess.Popen([sys.executable, "-c", script, *map(str, words)], stdout=subprocess.PIPE, text=True,
                               env={**os.environ, "PYTHONPATH": str(BRAIN)})
    test.addCleanup(ended, process)
    process.stdout.readline()
    return process


class LockCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "live" / "brain.json"
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({"model": "main", SWITCH: True}), encoding="utf-8")
        places = mock.patch.dict(os.environ, {setup_state.FOLDER_SETTING: str(self.folder / "secrets"), setup_settings.SETTINGS_SETTING: str(self.path),
                                              setup_settings.TALKS_SETTING: str(self.folder / "talks")})
        places.start()
        self.addCleanup(places.stop)

    def saved(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def switched(self, *words: str) -> tuple[int, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            return setup_code.main(["apps", *words]), said.getvalue()

    def holder(self) -> subprocess.Popen:
        return started(self, HOLDER, self.path)


@unittest.skipUnless(fcntl, "folders are locked on Linux and macOS")
class BetweenPrograms(LockCase):
    def test_off_stays_off_and_no_save_is_lost_while_others_save(self):
        setup_state.finish([])
        names, stop = [f"saver_{number}" for number in range(SAVERS)], self.folder / "stop"
        settings_file.change(self.path, lambda raw: {**raw, **dict.fromkeys(names, 0)})
        savers = [started(self, SAVER, self.path, name, stop) for name in names]
        came_back = 0
        for _ in range(TRIES):
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: True})
            self.assertEqual(self.switched("off")[0], 0)
            seen = {name: self.saved()[name] for name in names}
            ends = time.monotonic() + START_SECONDS
            while any(self.saved()[name] <= seen[name] + 1 for name in names) and time.monotonic() < ends:
                time.sleep(0.001)
            came_back += self.saved()[SWITCH] is not False
        stop.touch()
        told = [process.communicate(timeout=START_SECONDS)[0].split() for process in savers]
        self.assertEqual((came_back, [lost for _, lost in told]), (0, ["0"] * SAVERS))
        self.assertGreater(min(int(written) for written, _ in told), TRIES)

    def test_a_lock_ends_with_the_program_that_held_it(self):
        holder = self.holder()
        with mock.patch.object(settings_file, "MOST_SECONDS_WAITED", SHORT_WAIT), self.assertRaises(settings_file.BusySettingsFile):
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        self.assertIs(self.saved()[SWITCH], True)
        holder.send_signal(signal.SIGKILL)
        holder.wait()
        settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        self.assertIs(self.saved()[SWITCH], False)
        self.assertEqual([found.name for found in self.path.parent.iterdir()], [self.path.name])

    def test_the_command_says_in_plain_words_that_the_file_is_busy(self):
        setup_state.finish([])
        holder = self.holder()
        who = Path(f"/proc/{holder.pid}/comm").read_text().strip() if sys.platform == "linux" else ""
        said = settings_file.BUSY.replace("Another program", f"Another program ({who}, process {holder.pid})") if who else settings_file.BUSY
        with mock.patch.object(settings_file, "MOST_SECONDS_WAITED", SHORT_WAIT):
            self.assertEqual(self.switched("off"), (1, f"{said}\n"))

    def test_the_setup_waits_for_the_same_lock(self):
        self.holder()
        before = self.path.read_bytes()
        for work in (setup_settings.bring_up_to_date, lambda: setup_settings.change({"user_name": "Sam"})):
            with mock.patch.object(settings_file, "MOST_SECONDS_WAITED", SHORT_WAIT), self.assertRaises(settings_file.BusySettingsFile):
                work()
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_file_that_moved_while_waiting_is_locked_in_its_new_folder(self):
        old, new = self.folder / "live", self.folder / "moved"
        new.mkdir()
        handle = os.open(old, os.O_RDONLY)
        fcntl.flock(handle, fcntl.LOCK_EX)
        found = []

        def change():
            with settings_file.held(self.path):
                found.extend(settings_file._folders_held)

        waiting = threading.Thread(target=change)
        waiting.start()
        time.sleep(SHORT_WAIT)
        self.path.rename(new / self.path.name)
        self.path.symlink_to(new / self.path.name)
        os.close(handle)
        waiting.join()
        self.assertEqual(found, [Path(os.path.realpath(new))])


    def test_a_folder_that_was_replaced_while_waiting_is_not_taken_for_the_new_one(self):
        folder = self.path.parent
        handle = os.open(folder, os.O_RDONLY)
        fcntl.flock(handle, fcntl.LOCK_EX)
        is_new_one_locked = []

        def change():
            with settings_file.held(self.path):
                other = os.open(folder, os.O_RDONLY)
                try:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    is_new_one_locked.append(False)
                except BlockingIOError:
                    is_new_one_locked.append(True)
                finally:
                    os.close(other)

        waiting = threading.Thread(target=change)
        waiting.start()
        time.sleep(SHORT_WAIT)
        folder.rename(self.folder / "old")
        folder.mkdir()
        self.path.write_text("{}", encoding="utf-8")
        os.close(handle)
        waiting.join()
        self.assertEqual(is_new_one_locked, [True])

    def test_answers_of_the_setup_are_written_under_the_lock(self):
        setup_settings.bring_up_to_date()
        is_locked, real = [], private_files.write_json

        def noted(path, content):
            other = os.open(self.path.parent, os.O_RDONLY)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                is_locked.append(False)
            except BlockingIOError:
                is_locked.append(True)
            finally:
                os.close(other)
            real(path, content)

        with mock.patch.object(private_files, "write_json", noted):
            setup_settings.change({"user_name": "Sam"})
        self.assertEqual((is_locked, self.saved()["user_name"]), ([True], "Sam"))


class WhoHoldsIt(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.handle = os.open(self.folder, os.O_RDONLY)
        self.addCleanup(os.close, self.handle)
        programs = mock.patch.object(settings_file, "PROGRAMS", self.folder)
        programs.start()
        self.addCleanup(programs.stop)

    def program(self, name: str, *words: str) -> str:
        details = os.stat(self.folder)
        place = f"{os.major(details.st_dev):02x}:{os.minor(details.st_dev):02x}:{details.st_ino}"
        (self.folder / "locks").write_text(f"1: POSIX  ADVISORY  WRITE 5 {place} 0 EOF\n2: FLOCK  ADVISORY  WRITE 6 00:01:1 0 EOF\n"
                                           f"3: FLOCK  ADVISORY  WRITE 42 {place} 0 EOF\n3: -> FLOCK  ADVISORY  WRITE 7 {place} 0 EOF\n")
        (self.folder / "42").mkdir(exist_ok=True)
        (self.folder / "42" / "comm").write_text(f"{name}\n")
        (self.folder / "42" / "cmdline").write_text("\0".join((name, *words, "")))
        return settings_file.who_holds(self.handle)

    def test_a_program_is_named_as_a_person_knows_it(self):
        for words, name in ((("python3", "-I", "/usr/local/bin/arty-settings-file", "save"), "arty-settings-file"), (("python3.13", "brain.py"), "brain.py"),
                            (("python3", "-c", "secret words"), "python3"), (("vim", "/srv/private"), "vim"), (("bash", "deploy.sh"), "deploy.sh")):
            with self.subTest(words):
                self.assertEqual(self.program(*words), f" ({name}, process 42)")

    def test_what_can_not_be_seen_or_is_no_plain_name_is_not_told(self):
        self.assertEqual(settings_file.who_holds(self.handle), "")
        self.assertEqual(self.program("say yes to all"), "")
        (self.folder / "42" / "comm").unlink()
        self.assertEqual(settings_file.who_holds(self.handle), "")


class OneProgram(LockCase):
    def test_a_lock_inside_a_lock_of_the_same_folder_goes_on(self):
        with settings_file.held(self.path), settings_file.held(self.path.with_name("other.json")):
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        self.assertIs(self.saved()[SWITCH], False)
        self.assertEqual(settings_file._folders_held, set())

    def test_a_change_that_fails_lets_go(self):
        with self.assertRaises(ZeroDivisionError):
            settings_file.change(self.path, lambda _: 1 / 0)
        settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        self.assertIs(self.saved()[SWITCH], False)

    def test_a_folder_that_can_not_be_locked_is_told(self):
        refusal = OSError(errno.ENOLCK, "No locks available")
        with mock.patch.object(file_lock, "hold", side_effect=refusal), self.assertRaisesRegex(settings_file.UnreadableSettingsFile, "can't be locked"):
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        with self.assertRaisesRegex(settings_file.UnreadableSettingsFile, "nothing was changed"):
            settings_file.change(self.folder / "missing" / "brain.json", lambda raw: raw)

    def test_a_program_that_switches_it_back_at_the_same_moment_is_told(self):
        setup_state.finish([])
        for words, found in ((["off"], True), (["on", "agreed"], False)):
            self.path.write_text(json.dumps({SWITCH: found}), encoding="utf-8")
            with self.subTest(words), mock.patch.object(settings_file, "change"), self.assertRaisesRegex(setup_code.Refused, "Another program changed"):
                setup_code.answer(["apps", *words])

    def test_the_file_keeps_its_mode_and_its_owner(self):
        self.path.chmod(0o640)
        details = self.path.stat()
        with mock.patch.object(os, "geteuid", return_value=0), mock.patch.object(os, "chown") as given:
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
        self.assertEqual(given.call_args.args[1:], (details.st_uid, details.st_gid))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)

    def test_windows_locks_a_file_beside_it(self):
        held_by = []

        def locking(descriptor, way, _count):
            self.assertEqual(way, windows.LK_NBLCK)
            if held_by:
                raise PermissionError(errno.EACCES, "Permission denied")
            held_by.append(os.path.basename(os.readlink(f"/proc/self/fd/{descriptor}")) if sys.platform == "linux" else descriptor)

        windows = types.SimpleNamespace(locking=locking, LK_LOCK=1, LK_NBLCK=2)
        with mock.patch.object(file_lock, "fcntl", None), mock.patch.object(file_lock, "msvcrt", windows, create=True):
            settings_file.change(self.path, lambda raw: {**raw, SWITCH: False})
            self.assertEqual(len(held_by), 1)
            with mock.patch.object(settings_file, "MOST_SECONDS_WAITED", SHORT_WAIT), self.assertRaises(settings_file.BusySettingsFile):
                settings_file.change(self.path, lambda raw: {**raw, SWITCH: True})
        self.assertIs(self.saved()[SWITCH], False)
        self.assertTrue(self.path.with_name("brain.json.lock").exists())


if __name__ == "__main__":
    unittest.main()
