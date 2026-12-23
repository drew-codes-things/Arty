import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("BRAIN_FILES", tempfile.mkdtemp(prefix="arty-file-privacy-"))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import media  # noqa: E402

SERVER_UMASK = 0o022
PRIVATE_FOLDER = 0o700
PRIVATE_FILE = 0o600
OLD_FOLDER = 0o755
OLD_FILE = 0o644


def mode_of(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class StoredFilesStayPrivate(unittest.TestCase):
    def setUp(self):
        self.previous_umask = os.umask(SERVER_UMASK)

    def tearDown(self):
        os.umask(self.previous_umask)

    def assert_private(self, meta: dict):
        folder = media.FILES_DIR / meta["id"]
        self.assertEqual(mode_of(folder), PRIVATE_FOLDER)
        self.assertEqual(mode_of(folder / "meta.json"), PRIVATE_FILE)
        self.assertTrue(os.access(folder / "data", os.R_OK))

    def test_saved_bytes_are_in_a_private_folder_with_a_private_meta(self):
        self.assert_private(media.save_bytes(b"privacy bytes " + os.urandom(8), "a.txt", "text/plain", "chat"))

    def test_an_upload_is_in_a_private_folder_with_a_private_meta(self):
        content = b"privacy upload " + os.urandom(8)
        self.assert_private(media.save_stream(io.BytesIO(content), len(content), "b.bin", "", "upload"))

    def test_a_made_file_is_in_a_private_folder_with_a_private_meta(self):
        with tempfile.TemporaryDirectory() as scratch:
            made = Path(scratch) / "made.txt"
            made.write_bytes(b"privacy made " + os.urandom(8))
            self.assert_private(media.save_path(made, "made.txt", "converted"))

    def test_the_token_is_never_in_a_file_others_can_read(self):
        modes_before_replace = []
        real_replace = os.replace

        def record_then_replace(source, target):
            modes_before_replace.append(mode_of(Path(source)))
            return real_replace(source, target)

        with mock.patch.object(media.os, "replace", side_effect=record_then_replace):
            meta = media.save_bytes(b"privacy window " + os.urandom(8), "c.txt", "text/plain", "chat")
            media.touch(meta["id"])
        self.assertEqual(modes_before_replace, [PRIVATE_FILE, PRIVATE_FILE])

    def test_a_failed_meta_write_leaves_no_temporary_file(self):
        meta = media.save_bytes(b"privacy failed write " + os.urandom(8), "e.txt", "text/plain", "chat")
        folder = media.FILES_DIR / meta["id"]
        with mock.patch.object(media.os, "replace", side_effect=OSError("disk full")):
            self.assertFalse(media.touch(meta["id"]))
        with self.assertRaises(TypeError):
            media._update(meta["id"], unsaveable=object())
        self.assertEqual(sorted(entry.name for entry in folder.iterdir()), ["data", "meta.json"])

    def test_startup_makes_files_stored_before_private(self):
        meta = media.save_bytes(b"privacy old " + os.urandom(8), "d.txt", "text/plain", "chat")
        folder = media.FILES_DIR / meta["id"]
        folder.chmod(OLD_FOLDER)
        (folder / "meta.json").chmod(OLD_FILE)
        (folder / "data").chmod(OLD_FILE)
        media.init()
        self.assert_private(meta)
        self.assertEqual(media.for_download(meta["id"], meta["token"])["id"], meta["id"])

    def test_startup_without_a_files_folder_does_nothing(self):
        missing = Path(tempfile.mkdtemp(prefix="arty-file-privacy-missing-")) / "files"
        with mock.patch.object(media, "FILES_DIR", missing):
            media.init()
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
