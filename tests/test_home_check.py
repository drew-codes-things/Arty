import os
import unittest
from unittest import mock

from pretend_linux import OnAPretendLinux, installer

home_check = installer.home_check


class Homes(unittest.TestCase):
    def setUp(self):
        self.home = OnAPretendLinux.folder(self)

    def told(self, *homes) -> str:
        return "\n".join(home_check.told(home_check.tries_in(map(str, homes))))

    def fill(self, many: int) -> None:
        for number in range(many):
            (self.home / f"{number:03}").write_text("")

    def test_entries_that_were_not_tried_are_told(self):
        self.fill(49)
        self.assertIn("(50 places tried)", self.told(self.home))
        self.fill(120)
        self.assertIn("(50 of 121 places tried)", self.told(self.home))

    def test_a_home_that_can_not_be_listed_says_so(self):
        for error in (PermissionError(13, "Permission denied"), OSError(5, "Input/output error")):
            with self.subTest(error), mock.patch.object(home_check.Path, "iterdir", side_effect=error):
                self.assertIn("what is in it can't be listed", self.told(self.home))

    def test_a_home_that_is_not_there_is_named_and_never_counted(self):
        tries = home_check.tries_in([str(self.home / "gone"), "/", str(self.home)])
        self.assertIn(f"{self.home / 'gone'}: not tried", "\n".join(home_check.told(tries)))
        self.assertEqual(home_check.how_many(tries), "1 home folder")
        self.assertEqual(home_check.places_in_all(tries), [str(self.home)])

    @unittest.skipIf(os.name == "nt", "Windows has no such files")
    def test_folders_and_files_are_tried_and_what_would_hang_or_lead_away_is_not(self):
        (self.home / "folder").mkdir()
        (self.home / "file").write_text("")
        (self.home / "link").symlink_to(self.home / "file")
        os.mkfifo(self.home / "pipe")
        self.assertEqual(home_check.tries_in([str(self.home)])[str(self.home)].places, tuple(str(self.home / name) for name in ("", "file", "folder")))

    def test_an_answer_without_a_list_proves_nothing(self):
        good = {"account": "a", "reads_its_own": True, "opened": []}
        self.assertEqual(home_check.trouble_in(good, "a", "a"), "")
        for wrong in ({"opened": None}, {"opened": ""}, {"account": "b"}, {"reads_its_own": False}):
            with self.subTest(wrong):
                self.assertIn("proves nothing", home_check.trouble_in({**good, **wrong}, "a", "a"))

    def test_no_home_at_all_is_never_fine(self):
        for homes in ([], ["/"], [str(self.home / "gone")]):
            with self.subTest(homes):
                self.assertIn("nothing is proven", home_check.nothing_to_try(home_check.tries_in(homes)))
        self.assertEqual(home_check.nothing_to_try(home_check.tries_in([str(self.home)])), "")


if __name__ == "__main__":
    unittest.main()
