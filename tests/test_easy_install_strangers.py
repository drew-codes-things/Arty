import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from pretend_linux import ARTY_NUMBER, NEWER, ROOT_ACCOUNT, SCRIPT, STRANGER_NUMBER, Cut, OnAPretendLinux, installer, options

MOST_STEPS = 1000
DEVICE = 77


class WithStrangers(OnAPretendLinux):
    def fresh(self) -> None:
        super().fresh()
        self.mount_list = self.folder() / "mountinfo"
        self.patch(installer, "MOUNT_LIST", self.mount_list)
        self.mounted()

    def mounted(self, *paths: str) -> None:
        places = ["/", *(str(self.root / path).replace(" ", "\\040") for path in paths)]
        self.mount_list.write_text("".join(f"{number} 1 8:1 / {place} rw - ext4 /dev/x rw\n" for number, place in enumerate(places, 20)))

    def strangers(self, *paths: str, owner: int = STRANGER_NUMBER) -> None:
        for path in paths:
            self.write(path, "theirs")
            self.linux.owners[str(self.root / path)] = owner

    def give(self, path: str) -> None:
        self.linux.owners[str(self.root / path)] = STRANGER_NUMBER

    def what_strangers_own(self) -> dict:
        return {name.replace(installer.KEPT_UNIT_FILE, installer.UNIT_FILE): found for name, found in self.everything().items() if found[-1] == STRANGER_NUMBER or found[0] == b"theirs"}

    def remove_all(self, strangers_too: str = "") -> None:
        answers = iter([installer.DELETE_WORDS, strangers_too])
        with mock.patch.object(installer, "input", lambda question: self.said.append(question) or next(answers)):
            self.remove(data=True)

    def told(self) -> str:
        return "\n".join(self.said)

    def is_there(self, path: str) -> bool:
        return os.path.lexists(self.root / path)


class ARemovalThatStops(WithStrangers):
    def prepare_a_folder_of_another(self) -> None:
        self.install()
        self.strangers("srv/ai/brain/files/theirs")
        self.give("srv/ai/brain/files")

    def prepare_files_in_every_place(self) -> None:
        self.install()
        self.strangers("srv/ai/brain/files/deep/theirs", "srv/ai/memory/theirs", "opt/arty/releases/theirs/file", "opt/arty/current-notes",
                       "srv/ai/brain/by-root", "srv/ai/secrets/brain/theirs", "var/cache/arty/theirs", "run/arty/theirs")
        self.linux.owners[str(self.root / "srv/ai/brain/by-root")] = ROOT_ACCOUNT
        self.strangers(installer.UNIT_FILE, owner=ROOT_ACCOUNT)

    def prepare_mounts(self) -> None:
        self.install()
        self.write("srv/ai/brain/files/disk/film", "theirs")
        self.write("srv/ai/memory/words", "theirs")
        self.mounted("srv/ai/brain/files/disk", "srv/ai/memory")

    def cut_everywhere(self, prepare) -> None:
        for steps in range(MOST_STEPS):
            self.fresh()
            prepare()
            before = self.what_strangers_own()
            self.linux.cut_after(steps)
            is_cut = False
            try:
                self.remove_all()
            except Cut:
                is_cut = True
            self.linux.cut_after(None)
            for _ in range(2):
                with self.subTest(cut_after=steps):
                    self.remove_all()
                    self.assertEqual(self.what_strangers_own(), before)
                    self.assertFalse(self.is_there("srv/ai/secrets/brain.env"))
            if not is_cut:
                self.assertGreater(steps, 20)
                return
        self.fail("the removal never came to its end")

    def test_a_folder_of_another_owner_survives_every_later_run(self):
        self.cut_everywhere(self.prepare_a_folder_of_another)

    def test_files_of_strangers_survive_every_later_run(self):
        self.cut_everywhere(self.prepare_files_in_every_place)

    def test_mounts_survive_every_later_run(self):
        self.cut_everywhere(self.prepare_mounts)

    def test_what_was_left_alone_stays_written_down_until_it_is_gone(self):
        self.prepare_a_folder_of_another()
        self.remove_all()
        made = self.machine.made()
        self.assertEqual(set(made), {"srv/ai/brain/files", "srv/ai/brain", "srv/ai"})
        self.assertIn("Left alone: /srv/ai/brain/files belongs to another account now", self.told())
        (self.root / "srv/ai/brain/files/theirs").unlink()
        (self.root / "srv/ai/brain/files").rmdir()
        self.remove_all()
        self.assertFalse(self.is_there("srv/ai"))
        self.assertFalse(self.is_there(installer.RECORD))


class Mounts(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()

    def test_a_mount_in_a_folder_stays_with_what_is_above_it(self):
        self.write("srv/ai/brain/files/my disk/film", "theirs")
        self.write("srv/ai/brain/files/words", "mine")
        self.mounted("srv/ai/brain/files/my disk")
        self.remove_all(installer.STRANGER_WORDS)
        self.assertEqual((self.root / "srv/ai/brain/files/my disk/film").read_text(), "theirs")
        self.assertFalse(self.is_there("srv/ai/brain/files/words"))
        self.assertFalse(self.is_there("srv/ai/memory"))
        self.assertIn("/srv/ai/brain/files/my disk is a mounted disk or folder", self.told())
        self.assertEqual(self.linux.account.pw_uid, ARTY_NUMBER)
        self.mounted()
        self.install()
        self.assertTrue(self.linux.answers(8081))
        self.assertEqual((self.root / "srv/ai/brain/files/my disk/film").read_text(), "theirs")

    def test_a_mount_on_a_listed_folder_and_on_a_file_stays(self):
        self.write("srv/ai/memory/words", "theirs")
        self.mounted("srv/ai/memory", installer.BRAIN_KEYS)
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/memory/words"))
        self.assertTrue(self.is_there(installer.BRAIN_KEYS))
        self.assertFalse(self.is_there(installer.HUB_KEYS))
        self.mounted()
        self.remove_all()
        self.assertFalse(self.is_there("srv/ai"))
        self.assertIsNone(self.linux.account)

    def test_another_device_number_is_a_mount_too(self):
        self.write("srv/ai/memory/disk/film", "theirs")
        real, disk = installer.device_of, os.stat(self.root / "srv/ai/memory/disk").st_ino
        self.patch(installer, "device_of", lambda place: DEVICE if place.stat().st_ino == disk else real(place))
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/memory/disk/film"))

    def test_a_disk_over_the_folder_above_hides_nothing_from_the_record(self):
        for folder in ("srv/ai", "srv"):
            with self.subTest(folder):
                self.fresh()
                self.install()
                made = set(self.machine.made())
                self.mounted(folder)
                (self.root / "srv").rename(self.root / "hidden")
                self.write("srv/ai/memory/words", "theirs")
                self.linux.owners[str(self.root / "srv/ai/memory")] = ARTY_NUMBER
                self.remove_all(installer.STRANGER_WORDS)
                self.assertTrue(self.is_there("srv/ai/memory/words"))
                self.assertEqual({path for path in made if path.startswith("srv/")}, {path for path in self.machine.made() if path.startswith("srv/")})

    def test_a_disk_over_the_data_folder_is_seen_without_a_list_from_the_install(self):
        self.machine.remember(mounts=None)
        self.write("srv/ai/memory/words", "theirs")
        self.mounted("srv/ai")
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/memory/words"))

    def test_a_disk_on_the_reach_file_is_not_said_to_be_closed(self):
        installer.reach(self.machine, options(who="home"))
        self.mounted(f"{installer.DROP_INS}/{installer.REACH_DROP_IN}")
        with self.assertRaisesRegex(installer.Failed, "can still be reached"):
            installer.reach(self.machine, options(who="machine"))

    def test_a_disk_that_was_there_at_the_install_is_no_reason_to_stop(self):
        self.fresh()
        self.write("srv/ai/notes", "theirs")
        self.mounted("srv", "srv/ai")
        self.install()
        self.remove_all()
        self.assertEqual(os.listdir(self.root / "srv/ai"), ["notes"])

    def test_a_disk_that_is_away_keeps_its_entries(self):
        self.fresh()
        self.mounted("srv")
        self.install()
        self.mounted()
        (self.root / "srv").rename(self.root / "away")
        self.remove_all()
        self.assertIn("srv/ai/memory", self.machine.made())

    def test_nothing_is_deleted_when_the_mounts_are_not_known(self):
        self.mount_list.unlink()
        before = self.everything()
        with self.assertRaisesRegex(installer.Failed, "mounted disks can't be read"):
            self.remove_all()
        self.assertEqual(self.everything(), before)

    def test_an_update_does_not_empty_a_mount_in_an_old_version(self):
        old = f"{installer.RELEASES}/{installer.current_release(self.machine)}"
        self.write(f"{old}/disk/film", "theirs")
        self.mounted(f"{old}/disk")
        for brain in (NEWER, "third = 1\n"):
            self.use(brain)
            self.install()
        self.assertTrue(self.is_there(f"{old}/disk/film"))
        self.assertFalse(self.is_there(f"{old}/brain"))


class TheQuestion(WithStrangers):
    THEIRS = ("srv/ai/brain/files/theirs", "srv/ai/brain/by-root", "opt/arty/by-root", "srv/ai/secrets/notify.env")

    def setUp(self):
        super().setUp()
        self.install()
        self.strangers(self.THEIRS[0])
        self.strangers(*self.THEIRS[1:], installer.UNIT_FILE, owner=ROOT_ACCOUNT)
        self.said.clear()

    def test_what_is_not_ours_is_named_before_the_first_question(self):
        self.remove_all()
        first = next(number for number, line in enumerate(self.said) if installer.DELETE_WORDS in line)
        named = "\n".join(self.said[:first])
        for path, place in (*zip(self.THEIRS, self.THEIRS), (installer.UNIT_FILE, installer.KEPT_UNIT_FILE)):
            self.assertIn(f"/{path} ", named)
            self.assertEqual((self.root / place).read_text(), "theirs", path)
        self.assertIn(f"/{installer.KEPT_UNIT_FILE}", named)

    def test_only_the_exact_words_delete_it_and_only_what_was_named(self):
        for answer in ("yes", installer.DELETE_WORDS, ""):
            self.remove_all(answer)
            self.assertTrue(all(self.is_there(path) for path in (*self.THEIRS, installer.KEPT_UNIT_FILE)))
        self.write("srv/ai/notes", "theirs")
        self.remove_all(installer.STRANGER_WORDS)
        self.assertFalse(any(self.is_there(path) for path in (*self.THEIRS, installer.UNIT_FILE)))
        self.assertEqual((self.root / installer.KEPT_UNIT_FILE).read_text(), "theirs")
        self.assertTrue(self.is_there("srv/ai/notes"))

    def test_what_appears_after_the_question_stays(self):
        answers = iter([installer.DELETE_WORDS, installer.STRANGER_WORDS])

        def answer(_):
            typed = next(answers)
            if typed == installer.STRANGER_WORDS:
                self.strangers("srv/ai/brain/files/late")
            return typed
        with mock.patch.object(installer, "input", answer):
            self.remove(data=True)
        self.assertTrue(self.is_there("srv/ai/brain/files/late"))
        self.assertFalse(self.is_there(self.THEIRS[0]))

    def test_a_folder_of_another_can_go_when_it_is_named(self):
        self.give("srv/ai/memory")
        self.write("srv/ai/memory/theirs", "theirs")
        self.remove_all(installer.STRANGER_WORDS)
        self.assertIn("/srv/ai/memory belongs to another account now", self.told())
        self.assertFalse(self.is_there("srv/ai/memory"))

    def test_a_name_we_use_with_another_owner_is_not_ours(self):
        for path in (installer.BRAIN_KEYS, installer.MACHINE_NOTE):
            self.give(path)
        self.remove_all()
        self.assertTrue(self.is_there(installer.BRAIN_KEYS))
        self.assertTrue(self.is_there(installer.MACHINE_NOTE))

    def test_the_yes_option_never_covers_it(self):
        self.remove(yes=True)
        self.assertTrue(self.is_there("opt/arty/by-root"))
        self.assertFalse(self.is_there(installer.CURRENT))

    def test_a_replaced_service_file_is_not_overwritten_by_an_install(self):
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertEqual((self.root / installer.UNIT_FILE).read_text(), "theirs")
        self.assertIn("somebody changed or replaced it", self.told())

    def test_a_strange_name_can_not_write_on_the_screen(self):
        self.strangers("srv/ai/brain/files/a\x1b[2Jb")
        self.remove_all()
        self.assertNotIn("\x1b", self.told())
        self.assertIn("\\x1b[2Jb", self.told())

    def test_a_link_leads_nowhere(self):
        outside = self.folder()
        (outside / "file").write_text("theirs")
        (self.root / "srv/ai/memory/link").symlink_to(outside, target_is_directory=True)
        self.linux.owners[str(self.root / "srv/ai/memory/link")] = ARTY_NUMBER
        self.remove_all()
        self.assertTrue((outside / "file").exists())
        self.assertFalse(self.is_there("srv/ai/memory"))


class ARecordThatIsWrong(WithStrangers):
    def refused(self, told: str) -> None:
        before = self.everything()
        for action in (self.install, self.remove_all, lambda: installer.status(self.machine, options())):
            with self.assertRaisesRegex(installer.Failed, told):
                action()
        self.assertEqual(self.everything(), before)

    def test_malformed_entries_are_refused_without_a_traceback(self):
        self.install()
        good = self.machine.record()
        path = "srv/ai/memory"
        wrong = [{"made": []}, {"made": {path: "x"}}, {"made": {path: {}}}, {"made": {path: {"kind": "disk"}}}, {"made": {"etc/passwd": {"kind": "file", "meant": ""}}},
                 {"made": {path: {"kind": "folder", "owner": "990"}}}, {"made": {installer.UNIT_FILE: {"kind": "file"}}}, {"account": {"uid": 1}}, {"account": 3},
                 {"release": "../../srv"}, {"release": 1}, {"port": "8081"}, {"port": None}, {"before": {"release": good["release"]}}, {"step": 1}, {"version": "1"},
                 {"copied": {good["release"]: "x"}}, {"copied": []}, {"mounts": "srv"}]
        for change in wrong:
            with self.subTest(change):
                (self.root / installer.RECORD).write_text(json.dumps({**good, **change}))
                (self.root / installer.RECORD).chmod(0o644)
                self.refused("can't be read or trusted")

    def test_a_newer_version_of_it_is_left_to_the_newer_installer(self):
        self.install()
        (self.root / installer.RECORD).write_text(json.dumps({**self.machine.record(), "version": installer.RECORD_VERSION + 1}))
        self.refused("newer version of this installer")

    def test_a_link_in_its_place_is_refused(self):
        self.install()
        place, elsewhere = self.root / installer.RECORD, self.folder() / "record.json"
        elsewhere.write_text(place.read_text())
        elsewhere.chmod(0o644)
        place.unlink()
        place.symlink_to(elsewhere)
        for is_rehearsal in (False, True):
            self.patch(installer.Machine, "is_rehearsal", is_rehearsal)
            self.refused("can't be read or trusted")

    @unittest.skipIf(os.name == "nt", "modes need a POSIX system")
    def test_one_that_others_can_write_is_refused(self):
        self.install()
        for mode in (0o664, 0o646):
            (self.root / installer.RECORD).chmod(mode)
            self.refused("can't be read or trusted")

    def test_one_that_can_not_be_written_stops_it_before_anything_changes(self):
        self.install()
        before = self.everything()
        with mock.patch.object(installer.Machine, "write", side_effect=OSError(30, "Read-only file system")):
            with self.assertRaisesRegex(installer.Failed, "can't be written .Read-only file system"):
                self.remove_all()
        self.assertEqual(self.everything(), before)


class AfterACut(WithStrangers):
    def pending(self, path: str, entry: dict) -> None:
        self.install()
        self.remove_all()
        self.assertFalse(self.is_there(installer.RECORD))
        self.machine.remember_made(path, entry)

    def test_an_empty_folder_of_a_stranger_keeps_its_owner(self):
        self.pending("srv/ai/memory", {"kind": "folder"})
        (self.root / "srv/ai/memory").mkdir(parents=True)
        self.give("srv/ai/memory")
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        with self.assertRaisesRegex(installer.Failed, "/srv/ai/memory is there already"):
            installer.make_folder(self.machine, installer.Folder("srv/ai/memory", 0o700, "arty", "arty"))
        self.assertEqual(self.linux.owner_of(self.root / "srv/ai/memory"), STRANGER_NUMBER)
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/memory"))

    def test_a_folder_with_something_in_it_is_not_what_was_meant(self):
        self.pending("srv/ai/memory", {"kind": "folder"})
        self.write("srv/ai/memory/by-root", "theirs")
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai/memory/by-root"))

    def test_a_data_folder_that_a_stranger_made_is_shared(self):
        self.pending("srv/ai", {"kind": "folder"})
        (self.root / "srv/ai").mkdir(parents=True)
        self.give("srv/ai")
        self.install()
        self.assertEqual(self.linux.owner_of(self.root / "srv/ai"), STRANGER_NUMBER)
        self.assertNotIn("srv/ai", self.machine.made())
        self.remove_all()
        self.assertTrue(self.is_there("srv/ai"))

    def test_a_file_with_other_content_is_not_what_was_meant(self):
        self.pending(installer.UNIT_FILE, {"kind": "file", "meant": installer.mark_of(b"ours")})
        self.write(installer.UNIT_FILE, "theirs")
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        with self.assertRaisesRegex(installer.Failed, "brain.service is there already"):
            installer.make_file(self.machine, installer.UNIT_FILE, "ours")
        self.remove_all()
        self.assertEqual((self.root / installer.UNIT_FILE).read_text(), "theirs")


class TheRefusals(WithStrangers):
    def test_the_data_place_must_be_a_folder(self):
        self.write("srv/ai", "theirs")
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertIn("/srv/ai is not a folder", self.told())

    def test_a_group_with_another_number_is_never_deleted(self):
        self.install()
        self.linux.account, self.linux.group.gr_gid = None, STRANGER_NUMBER
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertIn("already a group called arty", self.told())
        self.remove_all()
        self.assertEqual(self.linux.group.gr_gid, STRANGER_NUMBER)

    def test_a_folder_and_a_file_that_are_not_listed_are_refused(self):
        self.install()
        for path in ("srv/ai/memory", installer.UNIT_FILE):
            self.machine.remember_made(path, None)
        before = self.everything()
        with self.assertRaisesRegex(installer.Failed, "not made by this installer"):
            installer.make_folder(self.machine, installer.Folder("srv/ai/memory", 0o755))
        with self.assertRaisesRegex(installer.Failed, "not made by this installer"):
            installer.make_file(self.machine, installer.UNIT_FILE, "new")
        self.assertEqual(self.everything(), before)

    def test_a_size_that_is_not_known_is_said_in_plain_words(self):
        self.install()
        self.patch(installer.setup_parts, "missing_programs", lambda *_: ["ffmpeg"])
        installer.parts(self.machine, options())
        self.assertIn("size: not known without asking the network, which happens only after your yes", self.told())

    def test_a_damaged_version_with_a_file_of_a_stranger_is_not_replaced(self):
        self.install()
        release = f"{installer.RELEASES}/{installer.current_release(self.machine)}"
        (self.root / release / "brain/brain.py").unlink()
        self.strangers(f"{release}/brain/theirs")
        with self.assertRaisesRegex(installer.Failed, "brain/theirs was not made by this installer"):
            self.install()
        self.assertTrue(self.is_there(f"{release}/brain/theirs"))


class AnEarlierVersion(WithStrangers):
    def refused(self, *told: str) -> None:
        before = self.everything()
        for action in (self.install, self.remove_all, lambda: installer.status(self.machine, options())):
            self.said.clear()
            with self.assertRaises(installer.Failed) as failed:
                action()
            for words in ("earlier version of this installer", "From an Earlier Version", *told):
                self.assertIn(words, f"{self.told()}\n{failed.exception}")
            self.assertNotIn("not made by this installer", self.told())
            self.assertNotIn("move what is named above away", self.told())
        self.assertEqual(self.everything(), before)

    def test_it_is_told_what_is_true(self):
        self.write("opt/arty/install.json", '{"port": 8081, "release": "0123456789abcdef"}')
        self.write("etc/systemd/system/brain.service", "old")
        self.write("srv/ai/.arty-easy-install", "Made by install/arty_install.py.")
        self.write("srv/ai/memory/words", "mine")
        self.linux.add_account()
        self.refused("sudo arty-install", "this Arty")

    def test_its_data_alone_is_told_too(self):
        self.write("srv/ai/.arty-easy-install", "Made by install/arty_install.py.")
        self.write("srv/ai/memory/words", "mine")
        self.refused("the data in /srv/ai")


@unittest.skipUnless(installer.IS_LINUX, "locks and modes need Linux")
class OnTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.root = OnAPretendLinux.folder(self)
        (self.root / "etc").mkdir()
        (self.root / "etc/os-release").write_text("ID=debian\n")

    def run_it(self, *words: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-IB", str(SCRIPT), "--root", str(self.root), *words], capture_output=True, text=True, timeout=120)

    def test_an_install_and_a_removal_never_run_at_once(self):
        import fcntl
        lock = self.root / installer.LOCK
        lock.parent.mkdir()
        with lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            for words in ((), ("remove",), ("remove", "--data"), ("reach", "home"), ("setup",)):
                done = self.run_it(*words)
                self.assertEqual(done.returncode, 1, words)
                self.assertIn("another run of arty-install is still going on", done.stderr)
            self.assertFalse((self.root / "opt").exists())
        self.assertEqual(self.run_it().returncode, 0)

    def test_a_malformed_record_gives_no_traceback(self):
        (self.root / "opt").mkdir()
        (self.root / installer.RECORD).write_text('{"made": {"srv/ai/memory": 3}}')
        done = self.run_it("remove")
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("Traceback", done.stderr)


@unittest.skipIf(os.name == "nt", "modes need a POSIX system")
class Modes(WithStrangers):
    def modes_with(self, mask: int) -> dict[str, int]:
        self.fresh()
        before = os.umask(mask)
        try:
            self.install()
            self.use(NEWER)
            self.install()
            installer.reach(self.machine, options(who="home"))
        finally:
            os.umask(before)
        ours = ("opt/arty", "srv", "var/cache/arty", "run/arty", "usr/local/sbin/arty-install", "etc/systemd/system/brain.service", "opt/arty-install.json")
        return {path.relative_to(self.root).as_posix(): path.stat().st_mode & 0o777 for path in self.root.rglob("*")
                if not path.is_symlink() and path.relative_to(self.root).as_posix().startswith(ours)}

    def test_a_folder_that_was_open_to_the_group_is_closed(self):
        self.install()
        (self.root / installer.RELEASES).chmod(0o775)
        self.install()
        self.assertEqual((self.root / installer.RELEASES).stat().st_mode & 0o777, 0o755)

    def test_they_are_the_same_with_every_umask(self):
        usual = self.modes_with(0o022)
        self.assertEqual({path for path, mode in usual.items() if mode & 0o022}, set())
        self.assertEqual((usual["opt/arty/releases"], usual["srv"], usual["srv/ai/secrets"]), (0o755, 0o755, 0o750))
        for mask in (0o002, 0o077, 0o000):
            with self.subTest(oct(mask)):
                self.assertEqual(self.modes_with(mask), usual)


if __name__ == "__main__":
    unittest.main()
