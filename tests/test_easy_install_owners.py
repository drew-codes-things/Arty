import os
import unittest
from unittest import mock

from pretend_linux import ARTY_NUMBER, ROOT_ACCOUNT, Cut, OnAPretendLinux, installer
from test_easy_install_strangers import WithStrangers

MOST_STEPS = 1000


class DataBehindALink(WithStrangers):
    def setUp(self):
        super().setUp()
        self.linked()

    def linked(self) -> None:
        self.install()
        self.move_away("srv/ai/memory", "disk/memory")
        self.a_file_of_the_account("disk/memory/chats")
        self.said.clear()

    def move_away(self, path: str, target: str) -> None:
        (self.root / target).parent.mkdir(exist_ok=True)
        (self.root / path).rename(self.root / target)
        self.linux.owners[str(self.root / target)] = ARTY_NUMBER
        (self.root / path).symlink_to(self.root / target, target_is_directory=True)
        self.linux.owners[str(self.root / path)] = ROOT_ACCOUNT

    def a_file_of_the_account(self, path: str) -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text("mine")
        self.linux.owners[str(self.root / path)] = ARTY_NUMBER

    def check_the_account_stays(self, *places: str) -> None:
        self.assertIsNotNone(self.linux.account)
        self.assertEqual(self.machine.record()["account"]["uid"], ARTY_NUMBER)
        for place in places:
            self.assertIn(f"{self.root / place}", self.told())

    def test_the_account_stays_with_the_chats_and_both_are_told_before_the_question(self):
        self.remove_all()
        self.assertEqual((self.root / "disk/memory/chats").read_text(), "mine")
        self.check_the_account_stays("disk/memory")
        first = next(number for number, line in enumerate(self.said) if installer.DELETE_WORDS in line)
        self.assertIn(f"{self.root / 'disk/memory'} holds files of the account arty", "\n".join(self.said[:first]))
        self.assertNotIn("DELETE the account", self.told())
        self.assertIn("Left alone: the account arty", self.told())
        self.assertIn("To try again: sudo ./install/install.sh remove --data", self.told())

    def test_it_stays_too_when_the_link_itself_is_deleted(self):
        self.remove_all(installer.STRANGER_WORDS)
        self.assertFalse(self.is_there("srv/ai"))
        self.assertTrue(self.is_there("disk/memory/chats"))
        self.check_the_account_stays("disk/memory")

    def test_the_account_goes_once_the_files_are_gone(self):
        self.remove_all(installer.STRANGER_WORDS)
        (self.root / "disk/memory/chats").unlink()
        (self.root / "disk/memory").rmdir()
        self.remove_all()
        self.assertIsNone(self.linux.account)
        self.assertFalse(self.is_there(installer.RECORD))

    def test_a_link_deep_in_the_data_and_a_link_behind_it_count_too(self):
        self.fresh()
        self.install()
        self.a_file_of_the_account("far/file")
        (self.root / "near").mkdir()
        (self.root / "near/next").symlink_to(self.root / "far", target_is_directory=True)
        (self.root / "srv/ai/brain/files/near").symlink_to(self.root / "near", target_is_directory=True)
        self.linux.owners[str(self.root / "srv/ai/brain/files/near")] = ARTY_NUMBER
        self.remove_all()
        self.assertFalse(self.is_there("srv/ai"))
        self.check_the_account_stays("far")

    def test_files_on_a_disk_in_a_folder_of_root_count_too(self):
        self.fresh()
        self.install()
        self.a_file_of_the_account("srv/ai/brain/disk/file")
        self.mounted("srv/ai/brain/disk")
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/brain/disk/file"))
        self.check_the_account_stays()

    def test_a_link_to_what_goes_or_to_what_others_own_keeps_nothing(self):
        self.fresh()
        self.install()
        self.strangers("theirs/file")
        for name, target in (("inside", "srv/ai/memory"), ("theirs", "theirs"), ("nowhere", "gone"), ("around", ".")):
            place = self.root / "srv/ai/brain/files" / name
            place.symlink_to(self.root / target, target_is_directory=True)
            self.linux.owners[str(place)] = ARTY_NUMBER
        self.remove_all()
        self.assertIsNone(self.linux.account)
        self.assertFalse(self.is_there(installer.RECORD))
        self.assertTrue(self.is_there("theirs/file"))

    def test_a_place_that_can_not_be_looked_into_keeps_the_account(self):
        real, closed = installer.behind_links.Path.iterdir, self.root / "disk/memory"

        def iterdir(place):
            if place == closed:
                raise PermissionError(13, "Permission denied")
            return real(place)
        self.linux.owners[str(closed)] = ROOT_ACCOUNT
        self.patch(installer.behind_links.Path, "iterdir", iterdir)
        self.remove_all(installer.STRANGER_WORDS)
        self.check_the_account_stays("disk/memory")

    def test_a_removal_that_was_cut_never_forgets_them(self):
        for steps in range(MOST_STEPS):
            self.fresh()
            self.linked()
            self.linux.cut_after(steps)
            is_cut = False
            try:
                self.remove_all(installer.STRANGER_WORDS)
            except Cut:
                is_cut = True
            self.linux.cut_after(None)
            with self.subTest(cut_after=steps):
                self.remove_all(installer.STRANGER_WORDS)
                self.check_the_account_stays("disk/memory")
            if not is_cut:
                self.assertGreater(steps, 20)
                return
        self.fail("the removal never came to its end")

    def test_a_removal_can_be_looked_at_first(self):
        before = self.everything()
        self.linux.ran.clear()
        self.remove(data=True, dry_run=True)
        self.assertEqual((self.everything(), self.linux.ran), (before, []))
        self.assertIn("holds files of the account arty", self.told())
        self.assertIn("nothing was changed", self.told())

    def test_a_removal_that_keeps_the_data_says_nothing_about_it(self):
        self.remove()
        self.assertTrue(os.path.lexists(self.root / "srv/ai/memory"))
        self.assertNotIn("holds files of the account", self.told())


@unittest.skipUnless(installer.IS_LINUX, "rights are given like this on Linux")
class GivingRights(unittest.TestCase):
    def test_no_rights_are_given_through_a_link(self):
        root = OnAPretendLinux.folder(self)
        place, link = root / "place", root / "link"
        place.write_text("theirs")
        place.chmod(0o600)
        link.symlink_to(place)
        given = []
        with mock.patch.object(installer.shutil, "chown", lambda *words: given.append(words[1:])):
            with self.assertRaises(OSError):
                installer.Machine().own(link, "root", "arty", 0o644)
            self.assertEqual((given, place.stat().st_mode & 0o777), ([], 0o600))
            installer.Machine().own(place, "root", "arty", 0o644)
        self.assertEqual((given, place.stat().st_mode & 0o777), ([("root", "arty")], 0o644))


if __name__ == "__main__":
    unittest.main()
