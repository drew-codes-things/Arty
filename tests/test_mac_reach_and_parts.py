import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from pretend_linux import BROKEN, NEWER, ROOT, installer
from pretend_service import OWNER, Cut, OnAPretendMac, arty_mac, home_reach, options, own_service, setup_parts

HOME_ADDRESS, HOME_NETWORK = "192.0.2.20", "192.0.2.0/24 192.0.2.1 0a:00:5e:00:53:01"
INTEL, SILICON = "/usr/local/bin", "/opt/homebrew/bin"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
ONLY_ON_LINUX_OR_NEW_SHELLS = re.compile(r"readlink|realpath|sed -i|date -d|grep -P|stat -c|mktemp --|\[\[|mapfile|readarray|declare -A|\$\{\w+(?:,,|\^\^)|&>|\|&")


@unittest.skipIf(os.name == "nt", "a Mac has POSIX paths and links")
class OnAMacThatIsSetUp(OnAPretendMac):
    def prepare(self) -> None:
        super().prepare()
        self.service.install(options())
        self.system.setup_done().write_text("{}")
        self.service.install(options())
        self.said.clear()

    def settings(self) -> dict:
        return plistlib.loads((self.root / arty_mac.Mac.PLIST).read_bytes())["EnvironmentVariables"]

    def open_it(self) -> None:
        self.service.reach(options(who="home"))

    def lose(self, program: str) -> None:
        real = self.system.run

        def run(words, **given):
            if words[0].endswith(f"/{program}"):
                raise FileNotFoundError(2, "No such file or directory")
            return real(words, **given)
        self.service.run = run

    def assert_closed(self) -> None:
        self.assertNotIn(home_reach.SETTING, self.settings())
        self.assertFalse(self.system.answers(8081, HOME_ADDRESS))

    def status(self) -> str:
        self.said.clear()
        self.service.status(options())
        return self.told()


class WhoCanReachIt(OnAMacThatIsSetUp):
    def test_as_installed_only_this_mac_reaches_it(self):
        self.assert_closed()
        self.assertEqual(self.settings()["BRAIN_HOST"], "127.0.0.1")
        self.assertIn("reachable from: this machine only\n", f"{self.status()}\n")

    def test_after_a_yes_exactly_that_network_reaches_it_and_the_brain_keeps_its_own_address(self):
        self.open_it()
        self.assertEqual((self.settings()[home_reach.SETTING], self.settings()["BRAIN_HOST"]), (HOME_NETWORK, "127.0.0.1"))
        self.assertTrue(self.system.answers(8081) and self.system.answers(8081, HOME_ADDRESS))
        for told in ("192.0.2.0/24", "behind the router 192.0.2.1 (0a:00:5e:00:53:01)", "plain http", "still needs a key", "The setup pages stay on this Mac", "Firewall, Options",
                     "/opt/python/Resources/Python.app", "The firewall of this Mac is on.", "arty-install reach machine", f"home network, at http://{HOME_ADDRESS}:8081"):
            self.assertIn(told, self.told())
        self.assertNotIn("step", self.service.record())
        self.assertEqual(self.system.unsafe, [])

    def test_without_a_yes_nothing_changes(self):
        before, self.typed = self.everything(), "no"
        for is_there in (True, False):
            with self.subTest(is_there=is_there):
                self.patch(own_service.sys, "stdin", SimpleNamespace(isatty=lambda is_there=is_there: is_there))
                with self.assertRaises(own_service.Failed):
                    self.service.reach(options(who="home", yes=False))
                self.assertEqual(self.everything(), before)
                self.assertTrue(self.system.answers(8081))

    def test_a_place_that_can_not_be_known_again_or_is_no_home_is_refused(self):
        before = self.everything()
        for change, told in (({"router": ""}, "no router"), ({"router": "link#22"}, "no router"), ({"router_hardware": "(incomplete)"}, "did not tell which one it is"),
                             ({"address": "8.8.8.8", "router": "8.8.8.1"}, "no address of a home network"), ({"address": "198.51.100.4"}, "no address of a home network"),
                             ({"mask": "0x00000000"}, "no address of a home network")):
            with self.subTest(change):
                was = {name: getattr(self.system, name) for name in change}
                vars(self.system).update(change)
                with self.assertRaisesRegex(own_service.Failed, f"{told}.*Nothing was changed"):
                    self.open_it()
                vars(self.system).update(was)
                self.assertEqual(self.everything(), before)

    def test_it_can_be_closed_again(self):
        self.open_it()
        self.service.reach(options(who="machine"))
        self.assert_closed()
        self.assertTrue(self.system.answers(8081))
        self.assertNotIn("reach", self.service.record())
        self.assertIn("reachable from: this machine only\n", f"{self.status()}\n")

    def test_an_update_a_new_setup_and_a_way_back_keep_what_was_agreed(self):
        self.open_it()
        self.use(NEWER)
        self.service.install(options())
        self.assertEqual(self.settings()[home_reach.SETTING], HOME_NETWORK)
        self.use(BROKEN)
        with self.assertRaisesRegex(own_service.Failed, "the version from before runs again"):
            self.service.install(options())
        self.assertEqual(self.settings()[home_reach.SETTING], HOME_NETWORK)
        self.service.setup(options())
        self.assertFalse(self.system.answers(8081, HOME_ADDRESS))

    def test_a_removal_ends_the_agreement(self):
        self.open_it()
        self.service.remove(options())
        self.assertIn("If you allowed Python in the firewall", self.told())
        self.service.install(options())
        self.assert_closed()

    def test_before_the_setup_pages_are_finished_it_says_so(self):
        self.system.setup_done().unlink()
        self.service.install(options())
        self.open_it()
        self.assertIn("Finish the setup pages first", self.told())
        self.assertNotIn("Arty is reachable from your home network", self.told())

    def test_without_the_program_of_the_firewall_it_says_what_is_open_and_how_to_close_it(self):
        self.lose("socketfilterfw")
        self.open_it()
        for told in ("The firewall of this Mac is not known, because it could not be asked.", "To close it again: sudo /Library/Arty/arty-install reach machine",
                     f"Arty is reachable from your home network, at http://{HOME_ADDRESS}:8081"):
            self.assertIn(told, self.told())
        self.assertNotIn("step", self.service.record())
        self.assertTrue(self.system.answers(8081, HOME_ADDRESS))

    def test_a_brain_that_does_not_answer_the_network_is_told(self):
        self.service.answers = lambda port, address="127.0.0.1": address == "127.0.0.1"
        with self.assertRaisesRegex(own_service.Failed, f"does not answer at http://{HOME_ADDRESS}:8081"):
            self.open_it()

    def test_a_run_that_was_cut_is_finished_the_way_it_was_agreed(self):
        for who, was_open in (("home", False), ("machine", True)):
            self.fresh()
            if was_open:
                self.open_it()
            self.system.cut_after(None)
            self.service.reach(options(who=who))
            steps = self.system.steps
            for last in range(steps):
                with self.subTest(who, last=last):
                    self.fresh()
                    if was_open:
                        self.open_it()
                    self.system.cut_after(last)
                    with self.assertRaises(Cut):
                        self.service.reach(options(who=who))
                    self.system.cut_after(None)
                    agreed = self.service.record().get("reach")
                    self.service.install(options())
                    self.assertEqual(self.settings().get(home_reach.SETTING), agreed)
                    self.service.reach(options(who=who))
                    self.assertEqual(self.system.answers(8081, HOME_ADDRESS), who == "home")

    def test_a_changed_file_or_an_unfinished_install_stops_it_first(self):
        self.service.remember(step=own_service.INSTALLING)
        with self.assertRaisesRegex(own_service.Failed, "cut off"):
            self.open_it()
        self.service.remember(step=None)
        (self.root / arty_mac.Mac.RULES).write_text("mine")
        with self.assertRaisesRegex(own_service.Failed, "is not what this installer wrote"):
            self.open_it()
        self.assertTrue(self.system.answers(8081))

    def test_an_agreement_that_can_not_be_read_opens_nothing(self):
        self.service.remember(reach="0.0.0.0/0")
        self.service.install(options())
        self.assert_closed()
        self.service.replace(f"{arty_mac.Mac.HOME}/install.json", (self.at("install.json")).read_text().replace('"0.0.0.0/0"', "5"))
        with self.assertRaisesRegex(own_service.Failed, "can't be read or trusted"):
            self.service.status(options())


class OptionalParts(OnAMacThatIsSetUp):
    def test_the_list_downloads_and_changes_nothing(self):
        before = self.everything()
        self.service.parts(options())
        for told in ("documents", "poppler ghostscript tesseract", "imagemagick", "ffmpeg", "size: not known without asking the network", "Homebrew, which is not on this Mac"):
            self.assertIn(told, self.told())
        self.assertEqual(self.everything(), before)

    def test_a_yes_brings_the_packages_as_the_owner_of_homebrew_and_the_brain_finds_them(self):
        for folder in (INTEL, SILICON):
            with self.subTest(folder):
                self.fresh()
                self.system.put_homebrew_in(folder)
                self.system.ran.clear()
                self.service.parts(options(names=["sound"]))
                brought = [words for words in self.system.ran if "install" in words]
                self.assertEqual(brought, [("/usr/bin/sudo", "-H", "-u", f"#{OWNER}", "/usr/bin/env", "HOMEBREW_NO_ANALYTICS=1", "HOMEBREW_NO_INSTALL_UPGRADE=1",
                                            f"{folder}/brew", "install", "--formula", "ffmpeg")])
                self.assertEqual(self.settings()["PATH"], f"{SYSTEM_PATH}:{folder}")
                self.assertIn("can change what Arty runs", self.told())
                self.assertTrue(self.system.answers(8081))
                self.assertIn("optional part sound: here\n", self.status())
                self.assertEqual(self.system.unsafe, [])

    def test_homebrew_can_not_wait_for_an_answer(self):
        self.system.put_homebrew_in(INTEL)
        real, given_to_brew = self.system.run, []

        def run(words, **given):
            given_to_brew.extend([given.get("stdin")] if "install" in words else [])
            return real(words, **given)
        self.service.run = run
        self.service.parts(options(names=["sound"]))
        self.assertEqual(given_to_brew, [subprocess.DEVNULL])

    def test_as_installed_the_brain_runs_nothing_from_homebrew(self):
        self.system.put_homebrew_in(INTEL, OWNER, "ffmpeg")
        self.service.install(options())
        self.assertNotIn("PATH", self.settings())
        self.assertIn("optional part sound: not here", self.status())

    def test_what_is_there_already_is_not_downloaded_but_still_asked_about(self):
        self.system.put_homebrew_in(INTEL, OWNER, "ffmpeg")
        self.typed = "no"
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.parts(options(names=["sound"], yes=False))
        self.assertNotIn("PATH", self.settings())
        self.system.ran.clear()
        self.service.parts(options(names=["sound"]))
        self.assertEqual([words for words in self.system.ran if "install" in words], [])
        self.assertIn("PATH", self.settings())

    def test_nothing_is_brought_without_homebrew_a_known_name_or_an_owner_who_is_a_person(self):
        before = self.everything()
        with self.assertRaisesRegex(own_service.Failed, "never installs Homebrew itself"):
            self.service.parts(options(names=["sound"]))
        with self.assertRaisesRegex(own_service.Failed, "no such part: voice"):
            self.service.parts(options(names=["voice"]))
        self.assertEqual(self.everything(), before)
        for owner in (0, self.system.number()):
            with self.subTest(owner):
                self.system.put_homebrew_in(INTEL, owner)
                with self.assertRaisesRegex(own_service.Failed, "does not belong to a person"):
                    self.service.parts(options(names=["sound"]))
        self.assertEqual([words for words in self.system.ran if "install" in words], [])

    def test_a_download_that_fails_or_brings_too_little_leaves_arty_as_it_was(self):
        self.system.put_homebrew_in(INTEL)
        before = self.everything()
        self.system.refuses = lambda words: "install" in words
        with self.assertRaisesRegex(own_service.Failed, "Arty was not changed"):
            self.service.parts(options(names=["sound"]))
        self.system.refuses, self.system.brews = lambda words: False, False
        with self.assertRaisesRegex(own_service.Failed, "still missing in /usr/local/bin: ffmpeg"):
            self.service.parts(options(names=["sound"]))
        self.assertEqual(self.everything(), before)
        self.assertTrue(self.system.answers(8081))

    def test_parts_add_up_and_live_beside_the_home_network(self):
        self.system.put_homebrew_in(INTEL)
        self.open_it()
        self.service.parts(options(names=["sound"]))
        self.service.parts(options(names=["documents"]))
        self.use(NEWER)
        self.service.install(options())
        self.assertEqual(self.service.record()["parts"], ["documents", "sound"])
        self.assertTrue({"PATH", home_reach.SETTING} <= set(self.settings()))

    def test_a_removal_leaves_the_packages_and_names_the_command_that_takes_them(self):
        for has_data_to_go in (False, True):
            with self.subTest(has_data_to_go):
                self.fresh()
                self.system.put_homebrew_in(INTEL)
                self.service.parts(options(names=["documents", "sound"]))
                self.service.remove(options(data=has_data_to_go))
                self.assertIn("brew uninstall poppler ghostscript tesseract ffmpeg", self.told())
                self.assertTrue((self.root / "usr/local/bin/ffmpeg").exists())
                self.assertEqual(self.at("").exists(), not has_data_to_go)
                self.service.install(options())
                self.assertNotIn("PATH", self.settings())

    def test_only_the_folders_of_homebrew_are_ever_added(self):
        self.service.remember(tools="/tmp/planted", parts=["sound"])
        self.service.install(options())
        self.assertNotIn("PATH", self.settings())

    def test_every_part_has_its_programs_from_homebrew(self):
        for part in setup_parts.PARTS:
            with self.subTest(part.name):
                self.assertTrue(part.packages[setup_parts.HOMEBREW])


class HowItStands(OnAMacThatIsSetUp):
    def test_when_all_is_well_there_is_nothing_to_do(self):
        told = self.status()
        for line in ("answers: yes", "setup finished: yes", "service home.arty.brain: process 4321", "firewall of this Mac: on", "What to do:\n  - nothing"):
            self.assertIn(line, told)

    def test_each_trouble_is_told_with_what_to_do(self):
        def stop():
            self.system.running = None

        def switch_off():
            stop()
            self.system.switched = f'\t"{arty_mac.LABEL}" => disabled\n'

        def block_all():
            self.open_it()
            self.system.firewall_state = 2

        def lose_a_program():
            self.system.put_homebrew_in(INTEL)
            self.service.parts(options(names=["sound"]))
            (self.root / "usr/local/bin/ffmpeg").unlink()
        again, look = "run the installer again: sudo ./install/install.sh", "tail -n 50 /Library/Arty/log/arty.log"
        for name, change, told in (("stopped", stop, ("the service does not run", again, look)), ("switched off", switch_off, ("somebody switched the service off", again)),
                                   ("silent", lambda: setattr(self.service, "answers", lambda *_: False), ("runs but does not answer", look)),
                                   ("no setup", lambda: self.system.setup_done().unlink(), ("sudo /Library/Arty/arty-install setup",)),
                                   ("changed", lambda: (self.root / arty_mac.Mac.RULES).write_text("x"), (f"/{arty_mac.Mac.RULES} was changed by somebody", again)),
                                   ("gone", lambda: (self.root / arty_mac.Mac.PLIST).unlink(), (f"/{arty_mac.Mac.PLIST} is gone", again)),
                                   ("no account", lambda: self.system.users.pop("/Users/_arty"), ("the account _arty is gone", again)),
                                   ("no sandbox", lambda: self.patch(arty_mac, "SANDBOX", "/gone"), ("is what keeps Arty out of your home folder",)),
                                   ("firewall", block_all, ("blocks all incoming connections, so",)), ("program", lose_a_program, ("arty-install parts sound",))):
            with self.subTest(name):
                self.fresh()
                change()
                shown = self.status()
                for words in told:
                    self.assertIn(words, shown.partition("What to do:")[2])

    def test_a_program_of_the_mac_that_is_missing_never_hides_what_to_do(self):
        for program in ("socketfilterfw", "arp", "ifconfig", "launchctl", "dscl"):
            with self.subTest(program):
                self.fresh()
                self.open_it()
                self.lose(program)
                self.assertIn("What to do:\n  - ", self.status())

    def test_it_changes_nothing(self):
        self.open_it()
        before = self.everything()
        self.status()
        self.assertEqual(self.everything(), before)

    def test_it_tells_when_the_home_network_can_not_reach_arty_now(self):
        self.open_it()
        self.assertIn(f"reachable from: your home network, at http://{HOME_ADDRESS}:8081", self.status())
        self.system.router_hardware = "a:0:5e:0:53:2"
        self.assertIn("this machine only at the moment, because this Mac is not on that network now. You agreed to 192.0.2.0/24", self.status())
        self.system.router_hardware = "a:0:5e:0:53:1"
        self.service.answers = lambda port, address="127.0.0.1": address == "127.0.0.1"
        self.assertIn("because the brain does not answer at its address there", self.status())


@unittest.skipIf(os.name == "nt", "a Mac has POSIX shells")
class TheShellParts(OnAPretendMac):
    def shells(self) -> list[list[str]]:
        known = (["dash"], ["bash", "--posix"], ["bash"], ["busybox", "sh"])
        return [words for words in known if shutil.which(words[0])]

    def command_text(self, python: str) -> str:
        self.service.python = python
        return self.service.command_text("/Library/Arty/it's here/arty_install.py")

    def test_nothing_needs_a_newer_shell_or_a_tool_that_a_mac_does_not_have(self):
        for text in ((ROOT / "install/install.sh").read_text(), self.command_text("/opt/python/bin/python3")):
            self.assertIsNone(ONLY_ON_LINUX_OR_NEW_SHELLS.search(text))
        self.assertIsNotNone(ONLY_ON_LINUX_OR_NEW_SHELLS.search("here=$(readlink -f x)"))

    def test_the_command_passes_every_word_on_and_tells_when_its_python_is_gone(self):
        with tempfile.TemporaryDirectory() as folder:
            python, script = Path(folder) / "python 3", Path(folder) / "arty-install"
            python.write_text('#!/bin/sh\nprintf "%s|" "$@"\n')
            python.chmod(0o755)
            for shell in self.shells():
                with self.subTest(shell):
                    script.write_text(self.command_text(str(python)))
                    done = subprocess.run([*shell, str(script), "reach", "a b"], capture_output=True, text=True)
                    self.assertEqual((done.returncode, done.stdout), (0, "-IB|/Library/Arty/it's here/arty_install.py|reach|a b|"))
                    script.write_text(self.command_text(f"{folder}/gone"))
                    done = subprocess.run([*shell, str(script), "status"], capture_output=True, text=True)
                    self.assertEqual((done.returncode, done.stdout), (1, ""))
                    self.assertIn("Install Python from python.org again, then run the installer again: sudo ./install/install.sh", done.stderr)

    def test_the_installer_starts_the_python_of_python_org_on_a_mac(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            (place / "uname").write_text("#!/bin/sh\necho Darwin\n")
            (place / "python3").write_text('#!/bin/sh\ncase "$*" in *version_info*) exit 0;; esac\nprintf "%s|" "$@"\n')
            for name in ("uname", "python3"):
                (place / name).chmod(0o755)
            text = (ROOT / "install/install.sh").read_text()
            known = "/Library/Frameworks/Python.framework/Versions/Current/bin/python3"
            self.assertIn(known, text)
            (place / "install.sh").write_text(text.replace(known, f"{folder}/python3").replace("PATH=/usr/sbin:", f"PATH={folder}:/usr/sbin:"))
            for shell in self.shells():
                with self.subTest(shell):
                    done = subprocess.run([*shell, str(place / "install.sh"), "--dry-run"], capture_output=True, text=True)
                    self.assertEqual((done.returncode, done.stdout, done.stderr), (0, f"-IB|{folder}/arty_install.py|--dry-run|", ""))


class TheListToTry(unittest.TestCase):
    def test_every_step_has_its_number_a_mark_and_a_way_back(self):
        rows = [[cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]] for line in (ROOT / "tests/mac_try.md").read_text(encoding="utf-8").splitlines()
                if re.match(r"\| \d+ \|", line)]
        self.assertGreater(len(rows), 40)
        self.assertEqual([int(row[0]) for row in rows], list(range(1, len(rows) + 1)))
        for row in rows:
            with self.subTest(row[0]):
                self.assertEqual(len(row), 5)
                self.assertRegex(row[1], r"^(ssh|screen|cuts ssh)$")
                self.assertTrue(all(row[2:]))

    def test_the_steps_of_ssh_alone_come_first_and_those_that_cut_it_last(self):
        text = (ROOT / "tests/mac_try.md").read_text(encoding="utf-8").partition("## Leave the Mac as it was")[0]
        marks = re.findall(r"^\| \d+ \| (ssh|screen|cuts ssh) \|", text, re.MULTILINE)
        self.assertEqual(marks, sorted(marks, key=("ssh", "screen", "cuts ssh").index))


class TheWordsOfTheCommand(unittest.TestCase):
    def test_reach_and_parts_reach_the_part_for_the_mac_as_they_were_typed(self):
        self.assertEqual(installer.read_options(["reach", "home"]).who, "home")
        self.assertEqual(installer.read_options(["parts", "sound", "--yes"]).names, ["sound"])


if __name__ == "__main__":
    unittest.main()
