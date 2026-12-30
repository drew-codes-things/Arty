import json
import os
import subprocess
import unittest
from unittest import mock

from pretend_linux import ROOT, OnAPretendLinux, installer

import system_tools

SHELL_PART = ROOT / "install" / "install.sh"


@unittest.skipUnless(os.name == "posix", "the folders of a POSIX system")
class OnPosix(unittest.TestCase):
    def planted(self, name: str) -> str:
        folder = OnAPretendLinux.folder(self)
        (folder / name).write_text("#!/bin/sh\necho planted\n")
        (folder / name).chmod(0o755)
        return str(folder)

    def test_a_program_comes_from_the_system_whatever_the_path_of_the_caller_says(self):
        with mock.patch.dict(os.environ, {"PATH": self.planted("ls")}):
            self.assertIn(system_tools.full_path("ls"), {f"{folder}/ls" for folder in system_tools.SYSTEM_PATH.split(":")})
            with self.assertRaises(FileNotFoundError):
                system_tools.full_path("no-such-program")
        self.assertEqual(system_tools.full_path("/opt/tool"), "/opt/tool")

    def test_a_command_of_the_installer_runs_from_the_system_in_a_safe_folder(self):
        seen = "import os, sys, json; print(json.dumps([os.getcwd(), os.environ['PATH'], 'PYTHONPATH' in os.environ]))"
        with mock.patch.dict(os.environ, {"PATH": self.planted("env"), "PYTHONPATH": "/planted"}):
            said = installer.Machine().command("env", installer.PYTHON, "-c", seen)
        self.assertEqual(json.loads(said), ["/", system_tools.SYSTEM_PATH, False])

    def test_a_plain_run_is_in_a_safe_folder_too(self):
        with mock.patch.dict(os.environ, {"PATH": self.planted("pwd")}):
            self.assertEqual(system_tools.run(("pwd",), capture_output=True, text=True).stdout, "/\n")

    def test_the_look_at_the_graphics_card_does_not_run_a_planted_program(self):
        planted = self.planted("nvidia-smi")
        ran = []
        with mock.patch.dict(os.environ, {"PATH": planted}), mock.patch.object(system_tools.subprocess, "run", lambda words, **given: ran.append(given) or
                                                                               subprocess.CompletedProcess(words, 0, "Made-up card, 4096\n", "")):
            installer.looked_at(installer.Machine(), 8081)
        self.assertEqual([given for given in ran if not given["executable"].startswith(("/usr/", "/bin/", "/sbin/"))], [])

    def test_the_shell_part_sets_its_own_path_first(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.planted('dirname')}:{os.environ['PATH']}"}):
            done = subprocess.run(["/bin/sh", str(SHELL_PART), "--help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("arty-install", done.stdout)


class OnWindows(unittest.TestCase):
    def test_a_folder_that_windows_does_not_tell_ends_it(self):
        import ctypes
        kernel = mock.Mock(**{"GetSystemWindowsDirectoryW.return_value": 0})
        with mock.patch.object(ctypes, "WinDLL", lambda *_, **__: kernel, create=True), mock.patch.object(ctypes, "get_last_error", lambda: 5, create=True), \
                mock.patch.object(ctypes, "WinError", OSError, create=True), mock.patch.object(system_tools.os, "name", "nt"), self.assertRaises(OSError):
            system_tools.windows_folder()

    def test_a_program_comes_from_the_system_folder(self):
        with mock.patch.object(system_tools, "windows_folder", lambda: r"D:\Windows"):
            self.assertEqual(system_tools.windows_tool("sc.exe"), r"D:\Windows\System32\sc.exe")


if __name__ == "__main__":
    unittest.main()
