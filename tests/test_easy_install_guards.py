import contextlib
import io
import json
import os
import subprocess
import sys
import tracemalloc
import unittest
from unittest import mock

from pretend_linux import ARTY_NUMBER, NEWER, ROOT_ACCOUNT, SCRIPT, STRANGER_NUMBER, OnAPretendLinux, installer, options
from test_easy_install_strangers import WithStrangers

DEEP, DEEPER_THAN_OPEN_FILES, USUAL_OPEN_FILES = 900, 1500, 1024
LONG_NAME, MOST_MEMORY = "d" * 200, 5_000_000
START_FILE = f"{installer.DROP_INS}/{installer.START_DROP_IN}"
QUESTION = "type: delete these too"


class WhatRootPutThere(WithStrangers):
    BACKUP = "srv/ai/brain/files/backup.tar"

    def setUp(self):
        super().setUp()
        self.install()
        self.strangers(self.BACKUP, owner=ROOT_ACCOUNT)
        self.write("srv/ai/brain/files/words", "mine")

    def test_a_backup_of_root_in_the_data_is_named_first_and_stays(self):
        self.remove_all()
        first = next(number for number, line in enumerate(self.said) if installer.DELETE_WORDS in line)
        self.assertIn(f"/{self.BACKUP} belongs to another account", "\n".join(self.said[:first]))
        self.assertEqual((self.root / self.BACKUP).read_text(), "theirs")
        self.assertFalse(self.is_there("srv/ai/brain/files/words"))

    def test_it_goes_with_the_exact_words(self):
        self.remove_all(installer.STRANGER_WORDS)
        self.assertFalse(self.is_there("srv/ai"))
        self.assertIsNone(self.linux.account)


@unittest.skipUnless(installer.IS_LINUX, "folders are held open on Linux only")
class ASwapWhileItLooks(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()
        self.write("srv/ai/memory/sub/file", "mine")
        self.sub, self.moved = self.root / "srv/ai/memory/sub", self.root / "srv/ai/memory/zz"
        self.outside = self.folder()
        (self.outside / "file").write_text("theirs")
        self.linux.owners[str(self.outside / "file")] = ARTY_NUMBER

    def swap_when_opened(self, swap, is_before: bool) -> None:
        real, is_swapped = os.open, []

        def opened(path, *more, **named):
            is_the_time = str(path).endswith("/sub") and not is_swapped and self.is_deleting()
            if is_the_time and is_before:
                is_swapped.append(swap())
            handle = real(path, *more, **named)
            if is_the_time and not is_before:
                is_swapped.append(swap())
            return handle
        self.patch(installer.os, "open", opened)

    def is_deleting(self) -> bool:
        return self.machine.record().get("step") == installer.REMOVING

    def put_a_link_there(self) -> None:
        os.rename(self.sub, self.moved)
        os.symlink(self.outside, self.sub)
        self.linux.owners[str(self.moved / "file")] = ARTY_NUMBER

    def test_a_link_put_there_after_the_look_is_not_followed(self):
        self.swap_when_opened(self.put_a_link_there, is_before=True)
        with self.assertRaises(OSError):
            self.remove_all()
        self.assertEqual((self.outside / "file").read_text(), "theirs")

    def test_a_link_put_there_after_it_was_opened_is_not_followed(self):
        self.swap_when_opened(self.put_a_link_there, is_before=False)
        with self.assertRaises(OSError):
            self.remove_all()
        self.assertEqual((self.outside / "file").read_text(), "theirs")

    def test_the_owner_is_that_of_the_file_that_would_go(self):
        self.linux.owners[str(self.sub / "file")] = STRANGER_NUMBER

        def swap():
            os.rename(self.sub, self.moved)
            self.linux.owners[str(self.moved / "file")] = STRANGER_NUMBER
            self.write("srv/ai/memory/sub/file", "mine")
            self.linux.owners[str(self.sub / "file")] = ARTY_NUMBER
        self.swap_when_opened(swap, is_before=False)
        self.remove_all()
        self.assertTrue((self.moved / "file").exists())


class ARecordOfTheFirstVersion(WithStrangers):
    def as_the_first_version_kept_it(self) -> None:
        record = {name: value for name, value in self.machine.record().items() if name not in ("version", "copied", "mounts")}
        for path in (START_FILE, installer.UNIT_FILE):
            record["made"][path]["meant"] = installer.mark_of(b"what the first install wrote")
        (self.root / installer.RECORD).write_text(json.dumps(record))

    def setUp(self):
        super().setUp()
        self.install(port=9002)
        self.first = f"{installer.RELEASES}/{installer.current_release(self.machine)}"
        self.as_the_first_version_kept_it()

    def test_a_port_that_was_changed_is_no_reason_to_refuse_an_update(self):
        self.use(NEWER)
        self.install()
        self.assertTrue(self.linux.answers(9002))

    def test_a_port_change_that_was_cut_off_is_finished(self):
        for is_written in (False, True):
            with self.subTest(is_written=is_written):
                self.fresh()
                self.install(port=9002)
                before = self.machine.note()
                if is_written:
                    self.install(port=9003)
                self.machine.remember(step=installer.STARTING, port=9003, before=before)
                self.as_the_first_version_kept_it()
                self.install()
                self.assertTrue(self.linux.answers(9003))

    def test_a_service_file_that_somebody_changed_is_still_refused(self):
        self.write(installer.UNIT_FILE, "theirs")
        self.use(NEWER)
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertIn("somebody changed or replaced it", self.told())

    def test_its_version_goes_when_two_newer_ones_are_there(self):
        for brain in (NEWER, "third = 1\n"):
            self.use(brain)
            self.install()
        self.assertFalse(self.is_there(self.first))
        self.assertNotIn("Left alone", self.told())

    def test_a_removal_leaves_nothing_of_it(self):
        self.remove_all()
        self.assertFalse(self.is_there(installer.PROGRAMS))
        self.assertFalse(self.is_there(installer.RECORD))

    def test_a_version_with_something_more_in_it_is_not_taken_for_ours(self):
        self.write(f"{self.first}/brain/by-root", "theirs")
        self.remove_all()
        self.assertTrue(self.is_there(f"{self.first}/brain/by-root"))


class ALinkAboveTheData(WithStrangers):
    def test_what_a_link_leads_to_stays(self):
        for is_a_mount in (False, True):
            with self.subTest(is_a_mount=is_a_mount):
                self.fresh()
                self.install()
                self.write("srv/ai/brain/files/words", "mine")
                (self.root / "srv/ai/brain").rename(self.root / "disk")
                for name in ("state", "files", "shares", "live-settings"):
                    self.linux.owners[str(self.root / "disk" / name)] = ARTY_NUMBER
                self.linux.owners[str(self.root / "disk/files/words")] = ARTY_NUMBER
                (self.root / "srv/ai/brain").symlink_to(self.root / "disk", target_is_directory=True)
                self.mounted(*(["disk"] if is_a_mount else []))
                before = {name: found for name, found in self.everything().items() if name.startswith("disk")}
                self.remove_all()
                self.assertEqual({name: found for name, found in self.everything().items() if name.startswith("disk")}, before)
                self.assertIn("/srv/ai/brain/files can't be reached safely, because /srv/ai/brain is a link now", self.told())
                self.assertIsNotNone(self.linux.account)


class WhatIsAskedAndTold(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()
        self.said.clear()

    def test_a_mount_is_never_offered_for_deletion(self):
        self.write("srv/ai/memory/disk/film", "theirs")
        self.mounted("srv/ai/memory/disk")
        self.remove_all(installer.STRANGER_WORDS)
        self.assertNotIn(QUESTION, self.told())
        self.assertNotIn("stays unless you say yes", self.told())
        told = self.said[self.said.index("This is not the installer's and stays in any case:") + 1]
        self.assertIn("/srv/ai/memory/disk is a mounted disk", told)

    def test_a_folder_that_holds_a_listed_one_says_so(self):
        self.give("srv/ai/brain/files")
        self.remove_all()
        self.assertIn("Left alone: /srv/ai/brain holds /srv/ai/brain/files", self.told())
        self.assertNotIn("/srv/ai/brain/files was not made by this installer", self.told())
        self.assertNotIn("holds", "\n".join(self.said[:next(number for number, line in enumerate(self.said) if installer.DELETE_WORDS in line)]))

    def test_the_yes_option_asks_nothing(self):
        self.strangers("opt/arty/theirs")
        self.patch(installer, "input", mock.Mock(side_effect=AssertionError("it asked")))
        self.remove(yes=True)
        self.assertTrue(self.is_there("opt/arty/theirs"))

    def test_the_yes_option_does_not_delete_the_data(self):
        self.typed = "yes"
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.remove(yes=True, data=True)
        self.assertTrue(self.is_there("srv/ai/memory"))

    def test_without_a_terminal_nothing_is_asked_or_deleted(self):
        self.strangers("opt/arty/theirs")
        self.patch(installer.sys, "stdin", mock.Mock(isatty=lambda: False))
        self.patch(installer, "input", mock.Mock(side_effect=AssertionError("it asked")))
        before = self.everything()
        for given, told in (({"yes": False}, "nobody is there to say yes.* with --yes$"), ({"data": True}, f'nobody is there to type "{installer.DELETE_WORDS}".*in a terminal'),
                            ({"yes": False, "data": True}, f'nobody is there to type "{installer.DELETE_WORDS}".*in a terminal')):
            with self.subTest(given), self.assertRaisesRegex(installer.Failed, told) as refused:
                self.remove(**given)
            self.assertEqual("again with --yes" in str(refused.exception), "data" not in given)
        self.assertEqual(self.everything(), before)

    def test_the_account_stays_when_the_owner_of_what_stays_can_not_be_read(self):
        self.mounted("srv/ai/memory")
        real, memory = installer.owner_of, self.root / "srv/ai/memory"

        def owner_of(place):
            if place == memory:
                raise OSError(5, "Input/output error")
            return real(place)
        self.patch(installer, "owner_of", owner_of)
        with self.assertRaises(OSError):
            self.remove_all()
        self.assertIsNotNone(self.linux.account)
        self.assertNotIn("Arty is removed", self.told())

    def test_the_list_of_copied_files_holds_only_versions_that_are_there(self):
        for brain in (NEWER, "third = 1\n", "fourth = 1\n"):
            self.use(brain)
            self.install()
        self.assertEqual(set(self.machine.record()["copied"]), set(os.listdir(self.root / installer.RELEASES)))
        self.assertEqual(len(self.machine.record()["copied"]), installer.RELEASES_KEPT)


@unittest.skipUnless(installer.IS_LINUX, "locks and modes need Linux")
class OnTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.root = OnAPretendLinux.folder(self)
        (self.root / "etc").mkdir()
        (self.root / "etc/os-release").write_text("ID=debian\n")

    def run_it(self, *words: str, **given) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-IB", str(SCRIPT), "--root", str(self.root), *words], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, **given)

    def test_a_link_in_the_place_of_the_lock_is_not_followed(self):
        outside = OnAPretendLinux.folder(self) / "made"
        (self.root / installer.LOCK).parent.mkdir()
        (self.root / installer.LOCK).symlink_to(outside)
        done = self.run_it()
        self.assertEqual(done.returncode, 1)
        self.assertFalse(outside.exists())
        self.assertFalse((self.root / "opt").exists())

    def test_nothing_is_open_to_others_even_before_its_mode_is_set(self):
        before = os.umask(0)
        try:
            with mock.patch.object(installer.Path, "chmod", lambda *_: None), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(installer.main(["--root", str(self.root)]), 0)
        finally:
            os.umask(before)
        made = [path for place in ("opt", "srv", "usr", "var", "run") for path in (self.root / place).rglob("*") if not path.is_symlink()]
        self.assertGreater(len(made), 100)
        self.assertEqual([path for path in made if path.stat().st_mode & 0o022], [])

    def test_a_rehearsal_asks_nothing_about_strangers(self):
        self.assertEqual(self.run_it().returncode, 0)
        (self.root / "opt/arty/theirs").write_text("theirs")
        done = self.run_it("remove")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertTrue((self.root / "opt/arty/theirs").exists())

    def make_folders_inside_each_other(self, depth: int, name: str) -> None:
        self.assertEqual(self.run_it().returncode, 0)
        make = f"import os\nos.chdir({str(self.root / 'srv/ai/memory')!r})\nfor _ in range({depth}):\n    os.mkdir({name!r})\n    os.chdir({name!r})\n"
        subprocess.run([sys.executable, "-c", make], check=True, timeout=60)

    def remove_folders_inside_each_other(self, depth: int) -> None:
        import resource
        most = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        self.make_folders_inside_each_other(depth, "d")
        done = self.run_it("remove", "--data", preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (min(USUAL_OPEN_FILES, most), most)))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertFalse((self.root / "srv/ai").exists())

    def test_deep_folders_with_long_names_need_little_memory(self):
        self.make_folders_inside_each_other(DEEP // 2, LONG_NAME)
        clearing = installer.Clearing(installer.Machine(root=self.root), frozenset({"srv/ai/memory"}), deletes=True)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(clearing.look("srv/ai/memory"), [])
        self.assertLess(tracemalloc.get_traced_memory()[1], MOST_MEMORY)
        self.assertFalse((self.root / "srv/ai/memory").exists())

    def test_deep_folders_go_without_a_traceback(self):
        self.remove_folders_inside_each_other(DEEP)

    def test_more_folders_inside_each_other_than_files_are_usually_open(self):
        import resource
        if resource.getrlimit(resource.RLIMIT_NOFILE)[1] <= DEEPER_THAN_OPEN_FILES + USUAL_OPEN_FILES:
            self.skipTest("this system lets nobody open that many files")
        self.remove_folders_inside_each_other(DEEPER_THAN_OPEN_FILES)


class WhatIsRefusedOrAsked(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()
        self.write(installer.SETUP_DONE, "done")
        self.linux.ran.clear()
        self.said.clear()
        self.before = self.everything()

    def assert_refused(self, why: str, action, **given) -> None:
        with self.assertRaisesRegex(installer.Failed, why):
            action(self.machine, options(**{"yes": False, **given}))

    def assert_nothing_ran(self) -> None:
        self.assertEqual(self.linux.ran, [])
        self.assertEqual(self.everything(), self.before)

    def packages_are_missing(self) -> None:
        self.patch(installer.setup_parts, "missing_programs", lambda *_: ["reader"])
        self.patch(installer, "size_of", lambda *_: "1 MB")

    def test_a_no_to_the_plan_changes_nothing(self):
        self.typed = "no"
        self.use(NEWER)
        self.assert_refused("nothing was changed", installer.install)
        self.assert_nothing_ran()

    def test_a_no_to_answering_the_setup_pages_again_changes_nothing(self):
        self.typed = "no"
        self.assert_refused("nothing was changed", installer.setup)
        self.assert_nothing_ran()

    def test_a_no_to_the_packages_adds_none(self):
        self.typed = "no"
        self.packages_are_missing()
        self.assert_refused("nothing was changed", installer.parts, names=[installer.setup_parts.NAMES[0]])
        self.assert_nothing_ran()

    def test_after_a_cut_off_install_the_other_commands_wait_for_it(self):
        self.machine.remember(step=installer.STARTING)
        for action, given in ((installer.setup, {}), (installer.reach, {"who": installer.HOME})):
            with self.subTest(action.__name__):
                self.assert_refused("run arty-install first", action, yes=True, **given)
        self.assertEqual(self.linux.ran, [])

    def test_a_system_without_a_list_of_packages_is_refused(self):
        self.write("etc/os-release", "ID=other\n")
        (self.root / installer.MACHINE_NOTE).unlink()
        self.assert_refused("no list of packages", installer.parts)

    def test_programs_that_are_missing_after_the_packages_are_named(self):
        self.packages_are_missing()
        self.assert_refused("still missing on this system: reader", installer.parts, yes=True, names=[installer.setup_parts.NAMES[0]])

    def test_a_new_reach_that_does_not_answer_is_no_success(self):
        self.patch(installer, "answers", lambda _: False)
        self.assert_refused("does not answer", installer.reach, yes=True, who=installer.HOME)
        self.assertTrue(installer.is_cut_off(self.machine))
        self.assertNotIn("Arty is reachable", self.told())

    def test_an_account_of_somebody_else_that_came_in_between_is_not_used(self):
        self.machine.remember(account=None)
        for note in ("somebody", installer.ACCOUNT_NOTE):
            with self.subTest(note):
                self.linux.add_account(note=note)
                with self.assertRaisesRegex(installer.Failed, "did not make"):
                    installer.make_account(self.machine)
                self.assertEqual(self.linux.ran, [])

    def test_a_group_of_somebody_else_stays(self):
        self.linux.account = None
        self.linux.group.gr_gid = STRANGER_NUMBER
        self.typed = installer.DELETE_WORDS
        self.remove(data=True, yes=False)
        self.assertIsNotNone(self.linux.group)

    def test_a_record_with_a_value_of_the_wrong_kind_is_not_trusted(self):
        place = self.root / installer.RECORD
        sound = json.loads(place.read_text())
        entry = sound["made"][installer.UNIT_FILE]
        wrong = {"a number below zero": {"port": -1}, "a mark that is no text": {"made": {**sound["made"], installer.UNIT_FILE: {**entry, "meant": 5}}},
                 "a mount that is no text": {"mounts": [5]}}
        for name, value in wrong.items():
            with self.subTest(name):
                place.write_text(json.dumps({**sound, **value}))
                with self.assertRaisesRegex(installer.Failed, "can't be read or trusted"):
                    self.machine.record()

    def test_what_stays_on_the_list_is_said_after_a_removal(self):
        self.write("opt/arty/theirs", "theirs")
        self.linux.owners[str(self.root / "opt/arty/theirs")] = STRANGER_NUMBER
        self.typed = "yes"
        self.remove(yes=False)
        self.assertIn("What was left alone is named above", self.told())
        self.fresh()
        self.said.clear()
        self.install()
        self.remove()
        self.assertNotIn("What was left alone", self.told())

    def test_the_state_says_when_a_run_was_cut_off(self):
        installer.status(self.machine, options())
        self.assertNotIn("cut off", self.told())
        self.machine.remember(step=installer.STARTING)
        installer.status(self.machine, options())
        self.assertIn(f"cut off while {installer.STARTING}", self.told())


class ThePort(unittest.TestCase):
    def test_only_a_free_port_number_is_taken(self):
        for text in ("80", "1023", "65536", "-1", "x", ""):
            with self.subTest(text), self.assertRaises(installer.argparse.ArgumentTypeError):
                installer.port_number(text)
        self.assertEqual([installer.port_number(text) for text in ("1024", "65535")], [1024, 65535])


if __name__ == "__main__":
    unittest.main()
