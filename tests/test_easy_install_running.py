import io
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pretend_linux import ARTY_NUMBER, NEWER, STRANGER_NUMBER, Cut, installer, options
from pretend_service import Watch
from test_easy_install_strangers import WithStrangers

import setup_code

EDITED = "[Service]\nExecStart=/bin/true\n"
MOST_STEPS = 1000
PROCESS = "4321"
CODE = "Setup code: made up"
INTERRUPTS_ITS_CALLER = """import os, pathlib, signal, sys, time
os.kill(os.getppid(), signal.SIGINT)
time.sleep(0.6)
pathlib.Path(sys.argv[1]).write_text(str(os.getsid(0) == os.getpid()))
"""
REAL_OWN = installer.Machine.own


class AServiceThatWasChanged(WithStrangers):
    def setUp(self):
        super().setUp()
        self.changed_and_open()

    def changed_and_open(self) -> None:
        self.install()
        self.write("srv/ai/memory/words", "mine")
        self.write(installer.UNIT_FILE, EDITED)
        installer.reach(self.machine, options(who="home"))
        self.said.clear()

    def check_it_stopped(self) -> None:
        self.assertIsNone(self.linux.running)
        self.assertFalse(self.linux.is_enabled)
        self.assertFalse(self.is_there(installer.UNIT_FILE))
        self.assertFalse(self.is_there(installer.PROGRAMS))

    def check_all_is_gone(self) -> None:
        self.check_it_stopped()
        self.assertEqual((self.root / installer.KEPT_UNIT_FILE).read_text(), EDITED)
        self.assertIsNone(self.linux.account)
        self.assertFalse(self.is_there("srv/ai"))
        self.assertFalse(self.is_there(installer.RECORD))

    def test_it_is_stopped_and_the_file_is_kept_and_named(self):
        self.assertTrue(self.linux.running)
        self.remove()
        self.check_it_stopped()
        self.assertEqual((self.root / installer.KEPT_UNIT_FILE).read_text(), EDITED)
        plan = "\n".join(self.said[:next(number for number, line in enumerate(self.said) if "it was kept as" in line)])
        self.assertIn(f"it becomes /{installer.KEPT_UNIT_FILE}", plan)
        self.assertIn(f"it was kept as /{installer.KEPT_UNIT_FILE}", self.told())
        self.assertIn("Arty is removed", self.told())
        self.install()
        self.assertTrue(self.linux.answers(8081))

    def test_the_data_and_the_account_go_too(self):
        self.remove_all()
        self.check_all_is_gone()

    def test_whatever_stands_in_its_place_is_kept(self):
        for name, change in (("empty", lambda: place.write_text("")), ("link", lambda: (place.unlink(), place.symlink_to(outside))),
                             ("folder", lambda: (place.unlink(), place.mkdir())), ("owner", lambda: self.give(installer.UNIT_FILE))):
            with self.subTest(name):
                self.fresh()
                self.changed_and_open()
                place, outside = self.root / installer.UNIT_FILE, self.folder() / "file"
                outside.write_text(EDITED)
                change()
                self.remove()
                self.check_it_stopped()
                self.assertTrue(self.is_there(installer.KEPT_UNIT_FILE))
                self.assertEqual(outside.read_text(), EDITED)

    def test_an_earlier_kept_file_is_not_overwritten(self):
        self.write(installer.KEPT_UNIT_FILE, "first")
        self.remove()
        self.assertEqual((self.root / installer.KEPT_UNIT_FILE).read_text(), "first")
        self.assertEqual((self.root / f"{installer.KEPT_UNIT_FILE}-2").read_text(), EDITED)

    def test_it_starts_with_the_machine_no_more_whatever_starts_it(self):
        self.write("etc/systemd/system/graphical.target.wants/brain.service", "")
        self.remove()
        self.assertFalse(self.linux.is_enabled)

    def test_a_disk_on_the_file_does_not_keep_it_running(self):
        self.mounted(installer.UNIT_FILE)
        self.remove()
        self.assertIsNone(self.linux.running)
        self.assertEqual((self.root / installer.UNIT_FILE).read_text(), EDITED)

    def test_a_removal_that_was_cut_is_finished_by_the_next(self):
        for steps in range(MOST_STEPS):
            self.fresh()
            self.changed_and_open()
            self.linux.cut_after(steps)
            is_cut = False
            try:
                self.remove_all()
            except Cut:
                is_cut = True
            self.linux.cut_after(None)
            with self.subTest(cut_after=steps):
                if self.is_there(installer.RECORD):
                    self.remove_all()
                self.check_all_is_gone()
            if not is_cut:
                self.assertGreater(steps, 20)
                return
        self.fail("the removal never came to its end")

    def test_a_removal_after_any_command_that_failed_finishes(self):
        self.linux.ran.clear()
        self.remove_all()
        for failing in dict.fromkeys(self.linux.ran):
            with self.subTest(failing):
                self.fresh()
                self.changed_and_open()
                self.linux.refuses = lambda words, failing=failing: words == failing
                try:
                    self.remove_all()
                except installer.Failed:
                    self.assertNotIn("Arty is removed", self.told())
                self.linux.refuses = lambda words: False
                if self.is_there(installer.RECORD):
                    self.remove_all()
                self.check_all_is_gone()


class StillRunning(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()
        self.said.clear()

    def refused(self, told: str) -> None:
        before = {name: found for name, found in self.everything().items() if name != installer.RECORD}
        with self.assertRaisesRegex(installer.Failed, told):
            self.remove_all()
        self.assertEqual({name: found for name, found in self.everything().items() if name != installer.RECORD}, before)
        self.assertNotIn("Arty is removed", self.told())

    def a_process(self, account: int, root: str = "/") -> None:
        folder = installer.PROCESSES / PROCESS
        folder.mkdir()
        (folder / "status").write_text(f"Name:\tpython3\nUid:\t{account}\t{account}\t{account}\t{account}\nGid:\t0\t0\t0\t0\n")
        (folder / "root").symlink_to(root)

    def test_nothing_goes_while_the_service_does_not_stop(self):
        self.linux.refuses = lambda words: words[:2] == ("systemctl", "stop")
        self.refused("brain.service .active.")
        self.linux.refuses = lambda words: False
        self.remove_all()
        self.assertFalse(self.is_there("srv/ai"))
        self.assertIsNone(self.linux.account)

    def test_a_removal_that_is_not_finished_is_told_as_one(self):
        self.linux.refuses = lambda words: words[:2] == ("systemctl", "stop")
        self.refused("brain.service .active.")
        for name, look in (("status", installer.status), ("check", installer.check), ("key", installer.key), ("setup", installer.setup)):
            with self.subTest(name), self.assertRaisesRegex(installer.Failed, "cut off while removing Arty.*install.sh remove"):
                look(self.machine, options())

    def test_a_removal_that_stops_half_way_says_what_is_stopped_and_what_starts_it_again(self):
        broken = OSError(5, "Input/output error")
        for part, error, command in (("processes_of", installer.Failed("it runs"), "sudo arty-install"), ("processes_of", KeyboardInterrupt(), "sudo arty-install"),
                                     ("take_the_account_away", broken, "sudo arty-install"), ("remove_the_record", broken, "sudo ./install/install.sh")):
            with self.subTest(part, error=error):
                self.fresh()
                self.install()
                self.said.clear()
                if part == "remove_the_record":
                    breaking = self.unlink_that_fails_at(installer.RECORD, error)
                else:
                    breaking = mock.patch.object(installer, part, mock.Mock(side_effect=error))
                with breaking, self.assertRaises(type(error)):
                    self.remove_all()
                self.assertIn(f"The removal is not finished: brain.service is stopped. To start Arty again: {command}", self.told())
                self.install()
                self.assertTrue(self.linux.answers(8081))

    def unlink_that_fails_at(self, path: str, error: OSError):
        unlinks = installer.Path.unlink

        def unlink(place, **given):
            if place == self.root / path:
                raise error
            unlinks(place, **given)
        return mock.patch.object(installer.Path, "unlink", unlink)

    def test_a_removal_that_stopped_nothing_names_no_command(self):
        self.linux.refuses = lambda words: words[:2] == ("systemctl", "stop")
        self.refused("brain.service .active.")
        self.assertNotIn("To start Arty again", self.told())

    def test_a_state_that_is_not_known_is_not_taken_for_stopped(self):
        self.linux.state = lambda: ""
        self.refused("state not known")

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_nothing_goes_while_the_account_still_runs_something(self):
        self.a_process(ARTY_NUMBER)
        self.refused(f"process {PROCESS} of the account arty")
        (installer.PROCESSES / PROCESS / "status").unlink()
        self.remove_all()
        self.assertFalse(self.is_there(installer.RECORD))

    def looking_at_the_root_of_a_process_fails_with(self, error: type[OSError]) -> None:
        def samefile(*_):
            raise error
        self.a_process(ARTY_NUMBER)
        self.patch(installer.os.path, "samefile", samefile)

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_a_process_whose_root_can_not_be_read_counts_as_running(self):
        self.looking_at_the_root_of_a_process_fails_with(PermissionError)
        self.refused(f"process {PROCESS} of the account arty")

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_a_process_that_ended_during_the_look_does_not_count(self):
        for error in (FileNotFoundError, ProcessLookupError):
            with self.subTest(error.__name__):
                self.fresh()
                self.install()
                self.looking_at_the_root_of_a_process_fails_with(error)
                self.remove_all()
                self.assertFalse(self.is_there(installer.RECORD))

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_a_process_of_another_account_or_of_a_container_does_not_count(self):
        for account, is_in_a_container in ((STRANGER_NUMBER, False), (ARTY_NUMBER, True)):
            with self.subTest(account=account, is_in_a_container=is_in_a_container):
                self.fresh()
                self.install()
                self.a_process(account, str(self.folder()) if is_in_a_container else "/")
                self.remove_all()
                self.assertFalse(self.is_there(installer.RECORD))

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_a_process_whose_place_root_may_not_see_counts_as_running(self):
        self.a_process(ARTY_NUMBER)
        with mock.patch.object(installer.os.path, "samefile", side_effect=PermissionError(13, "Permission denied")):
            self.refused(f"process {PROCESS} of the account arty")

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_a_process_of_an_account_that_somebody_made_anew_does_not_count(self):
        self.linux.add_account(uid=STRANGER_NUMBER)
        self.a_process(STRANGER_NUMBER)
        self.remove_all()
        self.assertFalse(self.is_there(installer.RECORD))
        self.assertEqual(self.linux.account.pw_uid, STRANGER_NUMBER)

    def test_a_service_that_a_stranger_made_after_a_cut_is_not_stopped(self):
        self.remove_all()
        self.machine.remember_made(installer.UNIT_FILE, {"kind": "file", "meant": installer.mark_of(b"ours")})
        self.write(installer.UNIT_FILE, "theirs")
        self.linux.ran.clear()
        self.remove()
        self.assertFalse(any({"stop", "disable"} & set(words) for words in self.linux.ran))
        self.assertEqual((self.root / installer.UNIT_FILE).read_text(), "theirs")
        self.assertFalse(os.path.lexists(self.root / installer.KEPT_UNIT_FILE))


class StoppedBeforeAChange(WithStrangers):
    def setUp(self):
        super().setUp()
        self.install()
        self.write("srv/ai/memory/words", "mine")
        self.outside = self.folder()
        self.linux.ran.clear()
        self.given = []

    def note_the_rights(self) -> None:
        real = self.linux.own
        self.linux.own = lambda machine, place, *more: (self.given.append((place.name, bool(self.linux.running))), real(machine, place, *more))

    def when_it_stops(self, change) -> None:
        real = self.linux.serve

        def serve(wish, *more):
            if wish == "stop" and self.linux.running:
                change()
            return real(wish, *more)
        self.linux.serve = serve

    def becomes_a_link(self) -> None:
        (self.root / "srv/ai/memory").rename(self.outside / "moved")
        (self.root / "srv/ai/memory").symlink_to(self.outside, target_is_directory=True)

    def check_no_rights_were_given(self) -> None:
        self.assertEqual({name for name, _ in self.given} & {"memory", "state", "files", "brain", "secrets"}, set())

    def test_an_update_stops_it_before_it_gives_rights_to_the_account(self):
        self.use(NEWER)
        self.note_the_rights()
        self.install()
        self.assertIn(("memory", False), self.given)
        self.assertEqual([name for name, was_running in self.given if was_running and name in ("memory", "state", "brain", "secrets")], [])
        self.assertTrue(self.linux.answers(8081))

    def test_a_folder_that_becomes_a_link_while_it_stops_gets_no_rights(self):
        self.use(NEWER)
        self.when_it_stops(self.becomes_a_link)
        self.note_the_rights()
        with self.assertRaisesRegex(installer.Failed, "srv/ai/memory is a link .*stays stopped"):
            self.install()
        self.check_no_rights_were_given()
        self.assertIsNone(self.linux.running)

    def test_a_removal_does_not_follow_a_link_that_comes_while_it_stops(self):
        self.when_it_stops(self.becomes_a_link)
        self.remove_all()
        self.assertEqual((self.outside / "moved/words").read_text(), "mine")
        self.assertIn("Left alone: /srv/ai/memory is a link", self.told())

    @unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
    def test_an_update_changes_nothing_while_the_account_still_runs_something(self):
        self.use(NEWER)
        folder = installer.PROCESSES / PROCESS
        folder.mkdir()
        (folder / "status").write_text("Uid:" + f"\t{ARTY_NUMBER}" * 4 + "\n")
        (folder / "root").symlink_to("/")
        self.note_the_rights()
        with self.assertRaisesRegex(installer.Failed, f"process {PROCESS} of the account arty"):
            self.install()
        self.check_no_rights_were_given()

    def test_rights_that_somebody_changed_are_put_right_after_a_stop(self):
        for name, change in (("mode", lambda: (self.root / "srv/ai/memory").chmod(0o755)),
                             ("group", lambda: self.linux.groups.update({str(self.root / "srv/ai/secrets"): STRANGER_NUMBER}))):
            with self.subTest(name):
                change()
                self.given.clear()
                self.note_the_rights()
                self.install()
                self.assertIn(("memory", False), self.given)
                self.assertTrue(self.linux.answers(8081))


class WhileItRuns(WithStrangers):
    def changed_beside_the_service(self, act) -> list:
        theirs, found, acting = tuple(str(self.root / path) for path in installer.ACCOUNT_FOLDERS), [], []

        def told(event, places):
            if self.linux.running and not acting:
                found.extend((event, place) for place in places if place.startswith(theirs))

        def run(words, **given):
            acting.append(words)
            try:
                return self.linux.run(words, **given)
            finally:
                acting.clear()
        self.machine.run = run
        with mock.patch.object(Watch, "told", staticmethod(told)):
            act()
        return found

    def test_nothing_is_changed_where_the_service_can_change_things_while_it_runs(self):
        acts = {"install": self.install, "update": lambda: (self.use(NEWER), self.install()), "again": self.install,
                "setup": lambda: installer.setup(self.machine, options()), "key": lambda: installer.key(self.machine, options()),
                "reach": lambda: installer.reach(self.machine, options(who="home")), "status": lambda: installer.status(self.machine, options()),
                "remove": lambda: self.remove(data=True)}
        self.typed = installer.DELETE_WORDS
        for name, act in acts.items():
            with self.subTest(name):
                if name == "setup":
                    self.write(installer.SETUP_DONE, "{}")
                self.assertEqual(self.changed_beside_the_service(act), [])
        codes = [words for words in self.linux.ran if any("setup_code" in word for word in words)]
        self.assertEqual([words[:3] for words in codes], [("runuser", "-u", "arty")] * len(codes))
        self.assertGreater(len(codes), 1)

    def test_a_setup_whose_restart_fails_names_the_next_command_and_that_one_finishes_it(self):
        for failing in ("daemon-reload", "restart"):
            with self.subTest(failing):
                self.fresh()
                self.install()
                self.write(installer.SETUP_DONE, "{}")
                self.linux.refuses = lambda words, failing=failing: words[:2] == ("systemctl", failing)
                with self.assertRaisesRegex(installer.Failed, f"systemctl {failing}.*failed: refused.*journalctl -u brain.service.*run: sudo arty-install setup"):
                    installer.setup(self.machine, options())
                self.linux.refuses = lambda words: False
                installer.setup(self.machine, options())
                self.assertTrue(self.linux.running["is_setting_up"])
                self.assertNotIn("step", self.machine.record())

    def test_a_setup_shows_the_code_only_when_the_pages_are_open(self):
        for is_open in (True, False):
            with self.subTest(is_open=is_open):
                self.fresh()
                self.install()
                self.write(installer.SETUP_DONE, "{}")
                self.said.clear()
                looks = iter([False, is_open])
                shown_before = []

                def answers(_, looks=looks, shown_before=shown_before):
                    shown_before.append(CODE in self.said)
                    return next(looks, is_open)
                self.patch(installer, "answers", answers)
                self.machine.run = self.with_a_code
                if is_open:
                    installer.setup(self.machine, options())
                else:
                    with self.assertRaisesRegex(installer.Failed, "does not answer on port 8081.*run: sudo arty-install setup"):
                        installer.setup(self.machine, options())
                self.assertEqual((CODE in self.said, set(shown_before)), (is_open, {False}))

    def test_changing_settings_from_the_apps_takes_a_person_who_types_it(self):
        self.install()
        with self.assertRaisesRegex(installer.Failed, "Finish the setup pages first"):
            installer.apps(self.machine, options(switch="on"))
        self.write(installer.SETUP_DONE, "{}")

        def asked(switch) -> list:
            self.linux.ran.clear()
            installer.apps(self.machine, options(switch=switch))
            return [words[words.index("apps"):] for words in self.linux.ran if "apps" in words]
        for typed, is_there in (("yes", True), ("allow it", False)):
            with self.subTest(typed=typed, is_there=is_there), mock.patch.object(installer.sys, "stdin", mock.Mock(isatty=lambda is_there=is_there: is_there)):
                self.typed = typed
                with self.assertRaisesRegex(installer.Failed, "(?i)nothing was changed"):
                    asked("on")
                self.assertFalse([words for words in self.linux.ran if "apps" in words])
        self.assertIn(setup_code.ABOUT_APPS, self.said)
        self.typed = "allow it"
        self.assertEqual([asked("on"), asked("off"), asked(None)], [[("apps", "on", "agreed")], [("apps", "off")], [("apps",)]])
        self.machine.remember(step=installer.COPYING)
        with self.assertRaisesRegex(installer.Failed, "was cut off"):
            asked("off")

    def test_the_words_for_the_apps_are_read(self):
        for words, switch, is_a_question in ((["apps"], None, True), (["apps", "on"], "on", False), (["apps", "off"], "off", False)):
            with self.subTest(words):
                read = installer.read_options(words)
                self.assertEqual((read.action, read.switch, installer.is_a_question(read)), (installer.apps, switch, is_a_question))

    def with_a_code(self, words, **given):
        done = self.linux.run(words, **given)
        return subprocess.CompletedProcess(words, 0, CODE, "") if words[0] == "runuser" else done

    def test_words_of_the_account_can_not_steer_the_terminal(self):
        self.install()
        self.said.clear()
        with mock.patch.object(installer.Machine, "command", lambda *_: "Code\x1b[2J\nnext\n"):
            installer.show_code(self.machine)
        self.assertEqual(self.said, ["Code\\x1b[2J\nnext"])
        for error in (installer.Failed("a\x1b[2Jb\nc"), OSError("a\x1b[2Jb\nc")):
            with self.subTest(error), mock.patch.object(installer, "other_system", side_effect=error), mock.patch("sys.stderr", io.StringIO()) as told:
                self.assertEqual(installer.main(["status"]), 1)
                self.assertEqual(told.getvalue(), "arty-install: a\\x1b[2Jb\nc\n")

    def test_the_watch_over_changes_sees_one(self):
        self.install()
        self.assertEqual(self.changed_beside_the_service(lambda: (self.root / "srv/ai/memory/x").write_text("")), [("open", str(self.root / "srv/ai/memory/x"))])


@unittest.skipUnless(installer.IS_LINUX, "modes and accounts of Linux")
class GivingRights(WithStrangers):
    def test_it_never_goes_through_a_link(self):
        target, link = self.root / "target", self.root / "link"
        target.mkdir()
        target.chmod(0o755)
        link.symlink_to(target)
        with self.assertRaises(OSError):
            REAL_OWN(self.machine, link, os.getuid(), os.getgid(), 0o700)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        REAL_OWN(self.machine, target, os.getuid(), os.getgid(), 0o700)
        self.assertEqual(target.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.name == "posix", "signals between processes")
class Interrupted(unittest.TestCase):
    def test_a_change_to_the_accounts_is_finished_before_it_stops(self):
        for program in ("useradd", "userdel", "groupdel"):
            with self.subTest(program), tempfile.TemporaryDirectory() as folder:
                told = Path(folder) / "told"

                def run(_, told=told, **given):
                    return subprocess.run([sys.executable, "-c", INTERRUPTS_ITS_CALLER, str(told)], **{**given, "executable": sys.executable})
                before = signal.getsignal(signal.SIGINT)
                with mock.patch.object(installer.system_tools, "full_path", str), self.assertRaises(KeyboardInterrupt):
                    installer.Machine(run=run).command(program, "arty")
                self.assertEqual(told.read_text() if told.exists() else "cut off", "True")
                self.assertIs(signal.getsignal(signal.SIGINT), before)
