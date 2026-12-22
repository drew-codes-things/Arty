import hashlib
import os
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ARTYBOX_APP = ROOT / "apps" / "artybox"
BUILD = ARTYBOX_APP / "build.sh"
BUILD_HELPERS = ("site-check.sh", "default-avatars.sha256")
PINNED_PATH = "avatars/default.vrm"
PINNED_BYTES = b"the freely licensed default"
PINNED_CLIP = "animations/wave.vrma"
RACE_FILES = 200
RACE_RUNS = 5
REFUSED = "was not copied"
UNREADABLE = "could not be read"


class ArtyboxBuildGuardTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        base = Path(self.folder.name)
        self.script = base / "repo" / "apps" / "artybox" / "build.sh"
        self.script.parent.mkdir(parents=True)
        shutil.copy2(BUILD, self.script)
        for helper in BUILD_HELPERS:
            shutil.copy2(ARTYBOX_APP / helper, self.script.parent / helper)
        self.pins = self.script.parent / "default-avatars.sha256"
        self.site = self.script.parent / "site"
        self.source = base / "artybox"
        (self.source / "node_modules").mkdir(parents=True)
        (self.source / "package.json").write_text("{}")
        self.dist = self.source / "dist"
        self.dist.mkdir()
        (self.dist / "index.html").write_text("<!doctype html>")
        bin_dir = base / "bin"
        bin_dir.mkdir()
        npm = bin_dir / "npm"
        npm.write_text("#!/bin/sh\nexit 0\n")
        npm.chmod(0o755)
        self.env = {**os.environ, "ARTYBOX_SRC": str(self.source), "PATH": f"{bin_dir}:{os.environ['PATH']}"}

    def tearDown(self):
        for folder, _, _ in os.walk(self.folder.name):
            os.chmod(folder, stat.S_IRWXU)
        self.folder.cleanup()

    def build(self):
        return subprocess.run(["bash", str(self.script)], env=self.env, capture_output=True, text=True, timeout=60)

    def assert_refused(self, why=REFUSED):
        result = self.build()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(why, result.stderr)
        self.assertFalse(self.site.exists())

    def test_a_clean_build_is_copied(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.site / "index.html").is_file())

    def test_many_animation_files_are_refused_every_time(self):
        clips = self.dist / "clips"
        clips.mkdir()
        for number in range(RACE_FILES):
            (clips / f"clip{number}.vrma").write_bytes(b"x")
        for _ in range(RACE_RUNS):
            self.assert_refused()

    def test_names_are_matched_whatever_their_case(self):
        for name in ("Avatar.VRM", "x.Vrma", "Config.Local.JSON"):
            with self.subTest(name=name):
                (self.dist / name).write_bytes(b"x")
                self.assert_refused()
                (self.dist / name).unlink()

    def pin_default(self, data: bytes):
        self.pins.write_text(f"{hashlib.sha256(data).hexdigest()}  {PINNED_PATH}\n")
        character = self.dist / PINNED_PATH
        character.parent.mkdir(parents=True, exist_ok=True)
        return character

    def test_a_pinned_default_character_is_copied(self):
        self.pin_default(PINNED_BYTES).write_bytes(PINNED_BYTES)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.site / PINNED_PATH).read_bytes(), PINNED_BYTES)

    def test_a_character_that_is_not_pinned_is_refused(self):
        self.pin_default(PINNED_BYTES).write_bytes(PINNED_BYTES)
        (self.dist / "avatars" / "someone.vrm").write_bytes(b"someone else's character")
        self.assert_refused()

    def test_a_pinned_animation_is_copied_and_any_other_is_refused(self):
        self.pins.write_text(f"{hashlib.sha256(PINNED_BYTES).hexdigest()}  {PINNED_CLIP}\n")
        clip = self.dist / PINNED_CLIP
        clip.parent.mkdir()
        clip.write_bytes(PINNED_BYTES)
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.site / PINNED_CLIP).read_bytes(), PINNED_BYTES)
        shutil.rmtree(self.site)
        clip.write_bytes(b"changed")
        self.assert_refused()
        clip.write_bytes(PINNED_BYTES)
        (clip.parent / "bought.vrma").write_bytes(b"someone else's motion")
        self.assert_refused()

    def test_a_folder_that_cannot_be_read_stops_the_copy(self):
        hidden = self.dist / "hidden"
        hidden.mkdir()
        (hidden / "inner.txt").write_text("x")
        hidden.chmod(0)
        self.assert_refused(UNREADABLE)


if __name__ == "__main__":
    unittest.main()
