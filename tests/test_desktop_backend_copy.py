import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "apps" / "desktop"
APPIMAGE_SCRIPT = DESKTOP / "build-app.sh"
MAC_SCRIPT = DESKTOP / "build-app-mac.sh"
INSTALLER_SCRIPT = DESKTOP / "build-installer.ps1"
LEFT_OUT = ("__pycache__", "tests", ".pytest_cache", ".mypy_cache", ".ruff_cache")
ROBOCOPY_SERVER = re.compile(r"^& robocopy server .*?/XD (?P<names>.+?) /NFL", re.M)


def appimage_server_copy_line() -> str:
    lines = [line for line in APPIMAGE_SCRIPT.read_text().splitlines()
             if line.startswith("rsync ") and line.rstrip().endswith('server "$STAGE/"')]
    if len(lines) != 1:
        raise AssertionError(f"expected one rsync line copying server in build-app.sh, found {lines}")
    return lines[0]


def make_fake_server(workdir: Path) -> None:
    server = workdir / "server"
    for name in LEFT_OUT:
        (server / name).mkdir(parents=True)
        (server / name / "kept-out.txt").write_text("x")
    (server / "process" / ".ruff_cache").mkdir(parents=True)
    (server / "process" / "brain.py").write_text("x")
    (server / "arty_server.py").write_text("x")


@unittest.skipUnless(shutil.which("rsync"), "needs rsync, as build-app.sh does")
class AppImageBackendCopy(unittest.TestCase):
    def test_the_server_copy_leaves_out_tests_and_tool_caches(self):
        workdir = Path(tempfile.mkdtemp(prefix="arty-backend-copy-"))
        self.addCleanup(shutil.rmtree, workdir, True)
        make_fake_server(workdir)
        stage = workdir / "stage"
        stage.mkdir()
        result = subprocess.run(["bash", "-c", appimage_server_copy_line()], cwd=workdir,
                                env={"PATH": "/usr/bin:/bin", "STAGE": str(stage)},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        copied = sorted(str(path.relative_to(stage)) for path in stage.rglob("*"))
        self.assertEqual(copied, ["server", "server/arty_server.py", "server/process", "server/process/brain.py"])


def only_line(script: Path, start: str) -> str:
    lines = [line for line in script.read_text().splitlines() if line.startswith(start)]
    if len(lines) != 1:
        raise AssertionError(f"expected one line starting with {start} in {script.name}, found {lines}")
    return lines[0]


class WhatIsPackedAlong(unittest.TestCase):
    def run_line(self, line: str, folder: Path, stage: Path) -> None:
        result = subprocess.run(["bash", "-c", line], cwd=folder, env={"PATH": "/usr/bin:/bin", "STAGE": str(stage)},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_python_itself_stays_among_its_programs(self):
        for script in (APPIMAGE_SCRIPT, MAC_SCRIPT):
            with self.subTest(script.name), tempfile.TemporaryDirectory(prefix="arty-python-bin-") as made:
                stage = Path(made)
                programs = stage / "python" / "bin"
                programs.mkdir(parents=True)
                for name in ("python3.12", "pip", "uvicorn", "hf"):
                    (programs / name).write_text(f"#!{programs}/python3.12\n")
                (programs / "python3").symlink_to("python3.12")
                self.run_line(only_line(script, 'find "$STAGE/python/bin" '), stage, stage)
                self.assertEqual(sorted(path.name for path in programs.iterdir()), ["python3", "python3.12"])

    def test_the_licence_and_the_notices_come_along(self):
        for script in (APPIMAGE_SCRIPT, MAC_SCRIPT):
            with self.subTest(script.name), tempfile.TemporaryDirectory(prefix="arty-licence-") as made:
                stage = Path(made)
                self.run_line(only_line(script, "cp ../../LICENSE "), DESKTOP, stage)
                for name in ("LICENSE", "NOTICE"):
                    self.assertEqual((stage / name).read_bytes(), (ROOT / name).read_bytes())
        self.assertEqual(only_line(INSTALLER_SCRIPT, "Copy-Item ..\\..\\LICENSE"), "Copy-Item ..\\..\\LICENSE, ..\\..\\NOTICE $Stage")


class WindowsBackendCopy(unittest.TestCase):
    def test_the_robocopy_of_server_leaves_out_tests_and_tool_caches(self):
        match = ROBOCOPY_SERVER.search(INSTALLER_SCRIPT.read_text())
        self.assertIsNotNone(match, "no robocopy of server with /XD in build-installer.ps1")
        self.assertEqual(sorted(match.group("names").split()), sorted(LEFT_OUT))


if __name__ == "__main__":
    unittest.main()
