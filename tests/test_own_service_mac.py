import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pretend_linux import GOOD, ROOT, STRANGER_NUMBER, installer
from pretend_service import OnAPretendSystem, PretendMac, SameOnEverySystem, arty_mac, options, own_service

OWNER = 501


@unittest.skipIf(os.name == "nt", "a Mac has POSIX paths and links")
class OnAMac(SameOnEverySystem, OnAPretendSystem):
    SERVICE, SYSTEM = arty_mac.Mac, PretendMac

    def prepare(self) -> None:
        self.patch(arty_mac, "SANDBOX", "/bin/sh")
        self.patch(arty_mac, "owner_of", self.system.owner_of)
        self.system.users.update({"/Users/owner": {"UniqueID": str(OWNER), "NFSHomeDirectory": str(self.root / "Users/owner")},
                                  "/Users/nobody": {"UniqueID": "-2", "NFSHomeDirectory": "/var/empty"},
                                  "/Users/_window": {"UniqueID": "88", "NFSHomeDirectory": str(self.root)},
                                  "/Users/root": {"UniqueID": "0", "NFSHomeDirectory": f"/var/gone {self.root}/gone"}})

    def live_at(self, home) -> None:
        self.system.users["/Users/owner"]["NFSHomeDirectory"] = str(home)

    def test_the_homes_come_from_the_directory_of_the_mac(self):
        self.system.users.update({"/Users/all": {"UniqueID": "502", "NFSHomeDirectory": "/"}, "/Users/none": {"UniqueID": "503", "NFSHomeDirectory": "/var/empty"},
                                  "/Users/odd": {"UniqueID": "odd", "NFSHomeDirectory": "/odd"}})
        self.assertEqual(self.service.homes(), [str(self.root / "Users/owner"), "/var/gone", f"{self.root}/gone"])

    def account(self) -> int:
        return self.system.number()

    def check_nothing_is_left(self) -> None:
        self.assertNotIn("/Users/_arty", self.system.users)
        self.assertNotIn("/Groups/_arty", self.system.users)
        self.assertFalse(self.at("").exists())
        self.assertFalse((self.root / arty_mac.Mac.PLIST).exists())
        self.assertIsNone(self.system.running)

    def job(self) -> dict:
        return plistlib.loads((self.root / arty_mac.Mac.PLIST).read_bytes())

    def test_the_account_is_hidden_has_a_free_number_and_no_way_in(self):
        self.service.install(options())
        self.assertEqual(self.system.users["/Users/_arty"], {
            "UniqueID": "398", "PrimaryGroupID": "398", "UserShell": "/usr/bin/false", "NFSHomeDirectory": "/var/empty", "Password": "*",
            "IsHidden": "1", "RealName": "Arty brain made by arty-install"})

    def test_the_service_runs_as_the_account_with_every_home_closed(self):
        self.service.install(options())
        job = self.job()
        self.assertEqual((job["UserName"], job["GroupName"], job["Umask"]), ("_arty", "_arty", 0o077))
        self.assertEqual(job["ProgramArguments"][1:3], ["-f", "/Library/Arty/sandbox.sb"])
        self.assertTrue(job["ProgramArguments"][-1].endswith("/brain/easy_start.py"))
        rules = (self.root / arty_mac.Mac.RULES).read_text()
        denied = rules[rules.index("(deny file-read* file-write*"):]
        for folder in ("/Users", "/private/var/root", "/Volumes", str(self.root / "Users/owner")):
            self.assertIn(f'(subpath "{folder}")', denied)
        self.assertEqual(rules.count("("), rules.count(")"))

    def test_only_its_own_folders_belong_to_the_account(self):
        self.service.install(options())
        owned = {name.removeprefix(f"{self.root}/Library/Arty/") for name, number in self.system.owners.items() if number == self.system.number()}
        self.assertEqual(owned, {*(f"data/{name}" for name in own_service.ACCOUNT_FOLDERS), "log/arty.log"})
        places = [place for name, place in self.job()["EnvironmentVariables"].items() if place.startswith("/")]
        self.assertTrue(all(place.startswith("/Library/Arty/data/") for place in places), places)

    def test_an_account_or_group_of_somebody_else_is_left_alone(self):
        for place, field in (("/Users/_arty", "UniqueID"), ("/Groups/_arty", "PrimaryGroupID")):
            with self.subTest(place):
                self.fresh()
                self.system.users[place] = {field: "250"}
                with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
                    self.service.install(options())
                self.assertEqual(self.system.users[place], {field: "250"})
                self.assertNotIn("is not the one this installer made", self.told())

    def test_an_account_that_was_made_anew_is_not_deleted(self):
        self.with_chats()
        self.system.users["/Users/_arty"]["UniqueID"] = "250"
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("is not the one this installer made", self.told())
        self.service.remove(options(data=True))
        self.assertEqual(self.system.users["/Users/_arty"]["UniqueID"], "250")

    def test_files_of_others_in_the_data_stop_its_deletion(self):
        self.with_chats()
        theirs = self.at("data/memory/theirs")
        theirs.write_text("theirs")
        self.system.owners[str(theirs)] = STRANGER_NUMBER
        with self.assertRaisesRegex(own_service.Failed, "no data was deleted"):
            self.service.remove(options(data=True))
        self.assertIn(str(theirs), self.told())
        self.assertTrue(self.system.running)
        self.assertEqual(self.chats().read_text(), "mine")

    def test_files_behind_a_link_are_never_left_without_an_owner(self):
        self.with_chats()
        far = self.root / "far"
        far.mkdir()
        (far / "film").write_text("mine")
        self.system.owners[str(far)] = self.system.number()
        self.at("data/brain/files/far").symlink_to(far, target_is_directory=True)
        with self.assertRaisesRegex(own_service.Failed, "no data was deleted"):
            self.service.remove(options(data=True))
        self.assertIn(f"{far}, where a link in your data leads", self.told())
        self.assertIn(f"The link is {self.at('data/brain/files/far')}", self.told())
        self.assertIn("/Users/_arty", self.system.users)
        self.system.owners[str(far)] = OWNER
        self.service.remove(options(data=True))
        self.check_nothing_is_left()
        self.assertEqual((far / "film").read_text(), "mine")

    def test_a_number_counts_only_when_the_mac_tells_one(self):
        for answer in ((1, "UniqueID: 398"), (0, "UniqueID: many")):
            with self.subTest(answer), mock.patch.object(self.service, "asks", lambda *_, answer=answer: answer):
                self.assertIsNone(self.service.number_of("Users"))
        with mock.patch.object(self.service, "asks", lambda *_: (0, "\n_other  399\n\n")):
            self.assertEqual(self.service.free_number(), 398)

    def test_the_account_is_made_again_when_a_part_of_it_is_missing(self):
        self.with_chats()
        self.assertEqual(self.service.account_steps(), [])
        for place in ("/Users/_arty", "/Groups/_arty"):
            with self.subTest(place):
                kept = self.system.users.pop(place)
                self.assertNotEqual(self.service.account_steps(), [])
                self.system.users[place] = kept
        self.service.remember(step=own_service.INSTALLING)
        self.assertNotEqual(self.service.account_steps(), [])

    def test_the_account_keeps_its_number_for_the_files_it_owns(self):
        self.with_chats()
        for place in ("/Users/_arty", "/Groups/_arty", "/Users/_other", "/Groups/_other"):
            del self.system.users[place]
        self.assertEqual(self.service.free_number(), 399)
        self.service.install(options())
        self.assertEqual(self.system.number(), 398)

    def test_without_a_free_number_no_account_is_made(self):
        self.patch(arty_mac, "ACCOUNT_NUMBERS", ())
        with self.assertRaisesRegex(own_service.Failed, "no number is free"):
            self.service.install(options())
        self.assertNotIn("/Users/_arty", self.system.users)

    def test_processes_are_asked_for_only_with_a_number(self):
        self.service.install(options())
        self.assertEqual([words for words in self.system.ran if "None" in words], [])

    def test_two_runs_at_once_are_refused(self):
        with self.service.the_only_run(), self.assertRaisesRegex(own_service.Failed, "another run"), self.service.the_only_run():
            self.fail("both went ahead")
        with self.service.the_only_run():
            pass

    def test_nothing_is_deleted_while_the_account_still_runs_something(self):
        self.with_chats()
        self.system.keeps_running = True
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.remove(options(data=True))
        self.assertEqual(self.chats().read_text(), "mine")
        self.assertIn("/Users/_arty", self.system.users)

    def close_the_disk(self) -> None:
        self.system.has_full_disk_access = False
        real = open

        def opened(place, *given, **more):
            if place == self.root / arty_mac.CLOSED_WITHOUT_THE_RIGHT:
                raise PermissionError(1, "Operation not permitted")
            return real(place, *given, **more)
        self.patch(arty_mac, "open", opened)

    def test_without_full_disk_access_nothing_is_deleted_and_the_way_out_is_told(self):
        self.with_chats()
        self.close_the_disk()
        before = self.everything()
        with self.assertRaisesRegex(own_service.Failed, "Nothing was deleted") as refused:
            self.service.remove(options(data=True))
        for told in ("System Settings", "Full Disk Access", "Remote Login", "Allow full disk access for remote users"):
            self.assertIn(told, str(refused.exception))
        self.assertEqual(self.everything(), before)
        self.assertTrue(self.system.running)
        self.service.remove(options(data=True, dry_run=True))
        self.assertIn("It can't go ahead because of these:", self.told())
        self.assertIn("Allow full disk access for remote users", self.told())
        self.assertEqual(self.everything(), before)

    def test_full_disk_access_is_needed_only_to_delete_the_account(self):
        self.with_chats()
        self.close_the_disk()
        self.service.install(options())
        self.service.remove(options(dry_run=True))
        self.service.remove(options())
        self.assertNotIn("Full Disk Access", self.told())
        del self.system.users["/Users/_arty"]
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_an_account_that_macos_still_keeps_is_told_with_the_way_out_and_goes_later(self):
        self.with_chats()
        self.system.has_full_disk_access = False
        with self.assertRaisesRegex(own_service.Failed, "eDSPermissionError.*Full Disk Access.*run the same command again"):
            self.service.remove(options(data=True))
        self.system.has_full_disk_access = True
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_the_right_is_looked_for_in_a_file_that_macos_closes_without_it(self):
        self.with_chats()
        self.assertEqual(self.service.missing_right(), "")
        place = self.root / arty_mac.CLOSED_WITHOUT_THE_RIGHT
        place.parent.mkdir(parents=True)
        place.write_text("theirs")
        self.assertEqual(self.service.missing_right(), "")
        self.close_the_disk()
        self.assertIn("Full Disk Access", self.service.missing_right())
        self.assertEqual(place.read_text(), "theirs")

    def test_the_helpers_macos_started_for_the_account_do_not_stop_an_update_or_a_removal(self):
        self.with_chats()
        for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
            self.system.helpers = {self.system.number(), OWNER}
            act()
            self.assertEqual(self.system.helpers, {OWNER})
        self.check_nothing_is_left()

    def test_helpers_that_do_not_end_stop_every_change_after_a_while(self):
        for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
            with self.subTest(act):
                self.fresh()
                self.with_chats()
                self.system.helpers, self.system.helpers_stay = {self.system.number()}, True
                self.system.ran.clear()
                with self.assertRaisesRegex(own_service.Failed, "still runs"):
                    act()
                self.assertEqual(self.rights_given(), [])
                self.assertEqual(self.chats().read_text(), "mine")
                self.assertIn("/Users/_arty", self.system.users)

    def test_only_the_helpers_of_the_account_this_installer_made_are_ended(self):
        self.service.install(options())
        self.assertEqual([words for words in self.system.ran if any(word.startswith("user/") for word in words)], [])
        self.system.users["/Users/_arty"]["UniqueID"] = str(OWNER)
        self.system.helpers = {398, OWNER}
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.remove(options(data=True))
        self.assertEqual(self.system.helpers, {398, OWNER})

    def test_the_helpers_are_ended_only_after_the_service_is_gone(self):
        self.with_chats()
        self.system.keeps_running = True
        self.system.helpers = {self.system.number()}
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.install(options())
        self.assertEqual(self.system.helpers, {self.system.number()})

    def test_a_service_under_another_account_fails_the_check(self):
        self.service.install(options())
        real = self.system.obey
        self.system.obey = lambda words, given: (0, " 0\n") if words[:2] == ("ps", "-o") else real(words, given)
        with self.assertRaisesRegex(own_service.Failed, "does not run as the account _arty"):
            self.service.check(options())

    def test_a_python_without_certificates_is_told_with_the_command_that_fixes_it(self):
        command = "sudo '/Applications/Python {}.{}/Install Certificates.command'".format(*sys.version_info[:2])
        self.service.install(options())
        self.assertNotIn("Certificates", self.told())
        real = self.system.obey
        self.system.obey = lambda words, given: (1, "") if words[-1] == arty_mac.CERTIFICATES else real(words, given)
        for act, given in ((self.service.install, {"dry_run": True}), (self.service.install, {})):
            self.said.clear()
            act(options(**given))
            self.assertIn(command, self.told())
        self.assertTrue(self.system.answers(8081))
        self.service.is_here = False
        self.said.clear()
        self.service.install(options(dry_run=True))
        self.assertNotIn("Certificates", self.told())

    def test_the_look_for_certificates_sees_a_file_a_folder_and_neither(self):
        folder = self.folder()
        (folder / "certs").mkdir()
        (folder / "full").mkdir()
        (folder / "full/one.0").write_text("made up")
        (folder / "cert.pem").write_text("made up")
        (folder / "dangling.pem").symlink_to(folder / "gone.pem")
        for file, place, is_known in (("cert.pem", "gone", True), ("gone.pem", "full", True), ("gone.pem", "certs", False), ("dangling.pem", "gone", False)):
            with self.subTest(file=file, place=place):
                paths = mock.Mock(openssl_cafile=str(folder / file), openssl_capath=str(folder / place), cafile="theirs", capath="theirs")
                with mock.patch("ssl.get_default_verify_paths", lambda paths=paths: paths), self.assertRaises(SystemExit) as ended:
                    exec(arty_mac.CERTIFICATES, {})
                self.assertEqual(not ended.exception.code, is_known)

    def test_launchd_keeps_a_line_only_of_a_service_that_somebody_switched_off(self):
        self.with_chats()
        self.service.install(options())
        self.assertEqual(self.system.switched, "")
        for word in ("disabled", "true"):
            with self.subTest(word):
                self.system.switched = f'\t"{arty_mac.LABEL}" => {word}\n'
                self.service.install(options())
                self.assertIn("enabled", self.system.switched)
                self.assertTrue(self.system.answers(8081))

    def test_a_mac_without_the_sandbox_is_refused(self):
        self.patch(arty_mac, "SANDBOX", str(self.root / "gone"))
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("is what keeps Arty out of your home folder", self.told())

    def test_a_process_that_outlives_the_service_stops_a_removal(self):
        self.with_chats()
        real = self.system.obey
        self.system.obey = lambda words, given: (0, "77\n") if words[:2] == ("ps", "-U") else real(words, given)
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.remove(options(data=True))
        self.assertEqual(self.chats().read_text(), "mine")

    def test_a_service_that_is_still_loaded_stops_an_update(self):
        self.with_chats()
        real = self.system.obey
        self.system.obey = lambda words, given: (0, "state = waiting\n") if words[:2] == ("launchctl", "print") else real(words, given)
        self.system.ran.clear()
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.install(options())
        self.assertEqual(self.rights_given(), [])

    def test_the_modes_keep_everybody_else_out(self):
        self.service.install(options())
        data = "/Library/Arty/data"
        self.assertEqual([words[1:] for words in self.rights_given() if words[0] == "/bin/chmod"], [
            ("-h", "0700", *(f"{data}/{name}" for name in own_service.ACCOUNT_FOLDERS)), ("-h", "0750", f"{data}/secrets"),
            ("-h", "0600", "/Library/Arty/log/arty.log")])
        self.assertEqual(stat.S_IMODE(self.at("log/arty.log").stat().st_mode), 0o600)

    def test_the_log_is_never_made_through_a_link(self):
        outside = self.folder() / "made"
        self.at("log").mkdir(parents=True)
        self.at("log/arty.log").symlink_to(outside)
        with self.assertRaises(OSError):
            self.service.make_log()
        self.assertFalse(outside.exists())

    def test_the_look_has_the_account_and_the_rules_of_the_service(self):
        self.service.install(options())
        self.service.check(options())
        words = next(words for words in self.system.ran if any("home_probe" in word for word in words))
        self.assertEqual(words[:3], ("/usr/bin/sudo", "-u", "_arty"))
        self.assertEqual(words[words.index(arty_mac.SANDBOX):][:4], (arty_mac.SANDBOX, "-f", "/Library/Arty/sandbox.sb", self.service.python))

    def test_the_setup_code_loads_nothing_from_the_home_of_the_account(self):
        self.service.install(options())
        words = next(words for words in self.system.ran if any("setup_code" in word for word in words))
        flags = words[words.index(self.service.python) + 1:next(number for number, word in enumerate(words) if "setup_code" in word)]
        self.assertLessEqual({"-s", "-E"}, set(flags))
        home, program = self.folder(), self.folder()
        planted = Path(subprocess.run([sys.executable, "-c", "import site; print(site.getusersitepackages())"], env={"HOME": str(home)},
                                      capture_output=True, text=True).stdout.strip())
        for folder in (planted, home):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "planted.py").write_text("")
        (program / "beside.py").write_text("")
        (program / "code.py").write_text("import importlib.util as found\nprint(*(found.find_spec(name) is not None for name in ('beside', 'planted')))\n")
        said = subprocess.run([sys.executable, *flags, str(program / "code.py")], env={"HOME": str(home), "PYTHONPATH": str(home)}, capture_output=True, text=True)
        self.assertEqual(said.stdout, "True False\n", said.stderr)

    def test_a_link_in_the_place_of_a_program_file_is_replaced(self):
        self.with_chats()
        place = self.at("releases") / self.system.running["release"] / "brain/brain.py"
        outside = self.move_out(place)
        self.service.install(options())
        self.assertFalse(place.is_symlink())
        self.assertEqual((place.read_text(), outside.read_text()), (GOOD, GOOD))

    def test_a_python_in_a_closed_folder_is_refused(self):
        self.service.python = str(self.root / "Users/owner/python3")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("install Python from python.org", self.told())

    def test_the_command_for_later_is_a_script_that_runs(self):
        self.service.install(options())
        command = self.root / arty_mac.Mac.COMMAND
        self.assertTrue(os.access(command, os.X_OK))
        self.assertEqual(subprocess.run(["/bin/sh", "-n", str(command)]).returncode, 0)
        self.assertRegex(command.read_text(), r"exec /opt/python/bin/python3 -IB /Library/Arty/releases/[0-9a-f]{16}/install/arty_install.py \"\$@\"")


class TheShellPart(unittest.TestCase):
    @unittest.skipUnless(installer.IS_LINUX, "a Mac may have the Python that this looks for")
    def test_a_mac_is_told_which_python_it_needs(self):
        with tempfile.TemporaryDirectory() as folder:
            uname = Path(folder) / "uname"
            uname.write_text("#!/bin/sh\necho Darwin\n")
            uname.chmod(0o755)
            shell_part = Path(folder) / "install.sh"
            shell_part.write_text((ROOT / "install/install.sh").read_text().replace("PATH=/usr/sbin:", f"PATH={folder}:/usr/sbin:"))
            done = subprocess.run([shutil.which("sh"), str(shell_part), "--dry-run"], capture_output=True, text=True,
                                  env={"PATH": f"{folder}:{os.environ['PATH']}"})
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertTrue(re.search("from python.org is needed", done.stderr))


if __name__ == "__main__":
    unittest.main()
