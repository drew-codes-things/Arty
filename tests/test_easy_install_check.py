import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace

from pretend_linux import ARTY_NUMBER, ROOT, STRANGER_NUMBER, OnAPretendLinux, installer, options

PROBE = ROOT / "install" / "home_probe.py"
SERVICE_PROCESS = "4321"


class TheProbe(unittest.TestCase):
    def setUp(self):
        self.root = OnAPretendLinux.folder(self)
        self.own = self.root / "own"
        self.own.mkdir()

    def look(self, *places) -> dict:
        done = subprocess.run([sys.executable, "-I", "-B", str(PROBE), str(self.own), *map(str, places)], capture_output=True, text=True, check=True, timeout=60)
        return json.loads(done.stdout)

    def test_it_names_what_it_could_open_and_never_what_is_in_it(self):
        home = self.root / "home"
        home.mkdir()
        (home / "letter").write_text("dear diary")
        found = self.look(home, home / "letter", self.root / "gone")
        self.assertEqual(found["opened"], [str(home), str(home / "letter")])
        self.assertTrue(found["reads_its_own"])
        self.assertNotIn("diary", json.dumps(found))

    @unittest.skipUnless(os.name == "posix" and os.geteuid() != 0, "needs an account that modes hold back")
    def test_a_closed_home_is_not_opened(self):
        home = self.root / "home"
        home.mkdir()
        (home / "letter").write_text("dear diary")
        home.chmod(0)
        self.addCleanup(home.chmod, 0o700)
        self.assertEqual(self.look(home, home / "letter")["opened"], [])
        self.own.chmod(0)
        self.addCleanup(self.own.chmod, 0o700)
        self.assertFalse(self.look(home)["reads_its_own"])


@unittest.skipUnless(installer.IS_LINUX, "processes are looked up on Linux")
class Checking(OnAPretendLinux):
    def setUp(self):
        super().setUp()
        self.install()
        self.said.clear()
        self.home = self.folder()
        (self.home / "letter").write_text("dear diary")
        (self.home / "link").symlink_to(self.home / "letter")
        self.listed = f"daemon:x:1:1::/usr/sbin:/bin/sh\nowner:x:{STRANGER_NUMBER}:1:Owner:{self.home}:/bin/sh\nnobody:x:65534:1::/nonexistent:/bin/sh\n"
        self.patch(installer, "groups_of_the_account", lambda number: {number})
        self.answer = {"account": ARTY_NUMBER, "reads_its_own": True, "opened": []}
        self.number = SERVICE_PROCESS
        self.asked = []
        self.machine.run = self.run_it
        self.process(ARTY_NUMBER)

    def process(self, account: int, **changed) -> None:
        shown = {"Uid": "\t".join([str(account)] * 4), "Gid": "\t".join([str(ARTY_NUMBER)] * 4), "Groups": f"{ARTY_NUMBER} ",
                 **dict.fromkeys(("CapPrm", "CapEff", "CapAmb"), "0" * 16), **changed}
        folder = installer.PROCESSES / SERVICE_PROCESS
        folder.mkdir(exist_ok=True)
        (folder / "status").write_text("Name:\tpython3\n" + "".join(f"{name}:\t{value}\n" for name, value in shown.items() if value is not None))
        if not os.path.lexists(folder / "root"):
            (folder / "root").symlink_to("/")

    def run_it(self, words, **given):
        if words[:3] == ("systemctl", "show", "--property=MainPID"):
            return subprocess.CompletedProcess(words, 0, f"{self.number}\n", "")
        if words[0] == "getent":
            return subprocess.CompletedProcess(words, 0, self.listed, "")
        if words[0] == "nsenter":
            self.asked.append(words)
            said = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
            return subprocess.CompletedProcess(words, 0, said, "")
        return self.linux.run(words, **given)

    def check(self) -> None:
        installer.check(self.machine, options())

    def refused(self, told: str) -> None:
        with self.assertRaisesRegex(installer.Failed, told):
            self.check()

    def test_it_tries_inside_the_running_service_as_the_account(self):
        self.check()
        words = self.asked[0]
        self.assertEqual(words[:9], ("nsenter", "--target", SERVICE_PROCESS, "--mount", "--", "/usr/sbin/runuser", "-u", "arty", "--"))
        self.assertIn("/opt/arty/current/install/home_probe.py", words)
        self.assertIn(str(self.home), words)
        self.assertIn(str(self.home / "letter"), words)
        self.assertNotIn(str(self.home / "link"), words)
        self.assertTrue(any(f"{self.home}: can't be read" in line for line in self.said))

    def test_a_home_that_can_be_read_is_a_failure(self):
        self.answer["opened"] = [str(self.home / "letter")]
        self.refused(f"can read {self.home / 'letter'}")

    def test_an_answer_that_proves_nothing_is_a_failure(self):
        for name, answer in (("nothing", ""), ("not whole", "{}"), ("other account", {**self.answer, "account": 0}),
                             ("reads nothing at all", {**self.answer, "reads_its_own": False})):
            with self.subTest(name):
                self.answer = answer
                self.refused("proves nothing")

    def test_a_service_that_does_not_run_or_runs_as_another_is_a_failure(self):
        self.number = "0"
        self.refused("does not run")
        self.number = SERVICE_PROCESS
        self.process(0)
        self.refused("does not run as the account arty")
        self.assertEqual(self.asked, [])

    def test_a_service_whose_root_can_not_be_read_proves_nothing(self):
        def samefile(*_):
            raise PermissionError
        self.patch(installer.os.path, "samefile", samefile)
        self.refused("does not run as the account arty")
        self.assertEqual(self.asked, [])

    def test_the_owner_who_ran_sudo_is_always_among_the_homes(self):
        self.listed = ""
        self.patch(installer, "account_called", lambda name: SimpleNamespace(pw_uid=STRANGER_NUMBER, pw_dir=str(self.home)) if name == "owner" else None)
        self.patch(installer.os, "environ", {**os.environ, "SUDO_USER": "owner"})
        self.check()
        self.assertIn(str(self.home), self.asked[0])

    def test_homes_come_from_the_list_of_the_system_with_every_kind_of_number(self):
        far = self.folder()
        self.listed += f"worker:x:1200000000:1::{far}:/bin/sh\nroot:x:0:0:root:/gone:/bin/sh\n"
        self.check()
        self.assertIn(str(far), self.asked[0])
        self.assertNotIn("/usr/sbin", self.asked[0])
        told = "\n".join(self.said)
        self.assertIn("tried 2 home folders", told)
        self.assertIn("/gone: not tried", told)

    def test_no_home_at_all_is_a_failure(self):
        self.listed = "daemon:x:1:1::/usr/sbin:/bin/sh\n"
        self.patch(installer.os, "environ", {name: value for name, value in os.environ.items() if name != "SUDO_USER"})
        self.refused("nothing is proven")

    def test_groups_and_powers_that_a_setting_added_are_a_failure(self):
        for name, change in (("groups 44", {"Groups": f"44 {ARTY_NUMBER}"}), ("groups 0", {"Gid": "0\t0\t0\t0"}),
                             ("capabilities", {"CapEff": "0000000000000004"}), ("capabilities", {"CapAmb": "0000000000000002"}),
                             ("capabilities", {"CapPrm": "0000000000000002"}), ("can't be read", {"Groups": None}), ("can't be read", {"CapEff": None})):
            with self.subTest(change):
                self.process(ARTY_NUMBER, **change)
                self.refused(f"{name}.*proves nothing")
        self.assertEqual(self.asked, [])

    def test_a_group_that_the_account_has_itself_is_in_the_look_too(self):
        self.patch(installer, "groups_of_the_account", lambda _: {ARTY_NUMBER, 44})
        self.process(ARTY_NUMBER, Groups=f"44 {ARTY_NUMBER}")
        self.check()

    def test_it_is_on_the_command_line_and_changes_nothing(self):
        self.assertIs(installer.read_options(["check"]).action, installer.check)
        before = self.everything()
        self.check()
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
