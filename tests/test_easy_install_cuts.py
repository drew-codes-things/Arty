import re
import unittest
from unittest import mock

from pretend_linux import ARTY_NUMBER, BROKEN, GOOD, NEWER, ROOT_ACCOUNT, STRANGER_NUMBER, Cut, OnAPretendLinux, installer, options

STRANGERS = ("opt/other/file", "usr/local/sbin/tool", "etc/systemd/system/other.service", "var/cache/other/file", "srv/ai/notes.txt")
FIRST_RECORD_CUT_SHORT = "opt/.arty-install.json.arty-new"
REACH_WISH_CUT_SHORT = f".{installer.REACH_DROP_IN}.arty-new"
MOST_STEPS = 1000
REACH_FILE = f"{installer.DROP_INS}/{installer.REACH_DROP_IN}"


class EveryStep(OnAPretendLinux):
    def prepare(self) -> None:
        self.write("srv/ai/notes.txt", "mine")
        self.linux.owners[str(self.root / "srv/ai/notes.txt")] = STRANGER_NUMBER

    def installed(self) -> None:
        self.prepare()
        self.install()
        self.write(installer.SETUP_DONE, "{}")
        self.write("srv/ai/memory/words", "remember me")

    def open_to_the_home(self) -> None:
        self.installed()
        installer.reach(self.machine, options(who="home"))

    def about_to_update(self, brain: str):
        def ready():
            self.installed()
            self.use(brain)
        return ready

    def cut_everywhere(self, ready, action, next_run, check) -> None:
        for steps in range(MOST_STEPS):
            with self.subTest(cut_after=steps):
                self.fresh()
                ready()
                self.linux.cut_after(steps)
                try:
                    action()
                except Cut:
                    is_cut = True
                except installer.Failed:
                    is_cut = False
                else:
                    is_cut = False
                self.linux.cut_after(None)
                next_run()
                check()
                self.check_the_strangers()
            if not is_cut:
                self.assertGreater(steps, 3)
                return
        self.fail("the action never came to its end")

    def check_the_strangers(self) -> None:
        for path in STRANGERS:
            if path != "srv/ai/notes.txt" or (self.root / "srv/ai").exists():
                self.assertEqual((self.root / path).read_text(), "mine", path)

    def check_it_runs(self, brain: str = GOOD, port: int = 8081) -> None:
        linux, record = self.linux, self.machine.record()
        self.assertTrue(linux.answers(port))
        self.assertTrue(linux.is_enabled)
        self.assertEqual(linux.running["code"], brain)
        self.assertEqual(linux.running["units"], linux.on_disk())
        self.assertEqual((record["release"], record["port"]), (installer.current_release(self.machine), port))
        self.assertFalse({"step", "before"} & set(record))
        self.assertEqual(record["account"], {"uid": ARTY_NUMBER, "gid": ARTY_NUMBER})
        for folder in installer.FOLDERS:
            owner = ROOT_ACCOUNT if folder.owner == "root" else ARTY_NUMBER
            self.assertEqual(linux.owner_of(self.root / folder.path), owner, folder.path)
        self.assertEqual(set(record["made"]) - {REACH_FILE, installer.DATA}, set(installer.NEEDED) - {REACH_FILE})
        self.assertEqual(self.leftovers() - {REACH_WISH_CUT_SHORT}, set())

    def leftovers(self) -> set[str]:
        return {path.name for path in self.root.rglob(".*") if path.name.endswith((".arty-new", ".new"))}

    def check_the_data(self) -> None:
        self.assertEqual((self.root / "srv/ai/memory/words").read_text(), "remember me")

    def check_only_strangers_are_left(self) -> None:
        files = {path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_symlink() or not path.is_dir()}
        self.assertEqual(files - {FIRST_RECORD_CUT_SHORT}, {*STRANGERS, "etc/os-release", "run/systemd/system/x"})
        self.assertIsNone(self.linux.account)
        self.assertIsNone(self.linux.running)
        self.assertFalse(self.linux.is_enabled)
        self.assertFalse((self.root / "srv/ai/memory").exists())

    def finish_removing(self, **given):
        def run():
            if self.machine.record():
                self.typed = "delete my data"
                self.remove(**given)
        return run

    def test_a_first_install(self):
        self.cut_everywhere(self.prepare, self.install, self.install, self.check_it_runs)

    def test_a_first_install_that_is_then_removed(self):
        self.cut_everywhere(self.prepare, self.install, self.finish_removing(data=True), self.check_only_strangers_are_left)

    def test_a_first_install_that_makes_the_data_folder_too(self):
        self.cut_everywhere(lambda: None, self.install, self.install, lambda: (self.check_it_runs(), self.write("srv/ai/notes.txt", "mine")))

    def test_an_update_is_finished(self):
        def update():
            self.install(port=9002)
        self.cut_everywhere(self.about_to_update(NEWER), update, update, lambda: (self.check_it_runs(NEWER, 9002), self.check_the_data()))

    def test_a_broken_update_still_finds_its_way_back(self):
        def again():
            with self.assertRaisesRegex(installer.Failed, "the version from before runs again"):
                self.install()
        self.cut_everywhere(self.about_to_update(BROKEN), self.install, again, lambda: (self.check_it_runs(), self.check_the_data()))

    def test_a_removal_that_keeps_the_data(self):
        def check():
            self.check_the_data()
            self.assertFalse((self.root / "opt/arty").exists())
            self.assertIsNone(self.linux.running)
            self.assertIsNone(self.linux.on_disk())
            self.install()
            self.check_it_runs()
            self.check_the_data()
        self.cut_everywhere(self.open_to_the_home, self.remove, self.finish_removing(), check)

    def test_a_removal_that_an_install_follows(self):
        self.cut_everywhere(self.installed, self.remove, self.install, lambda: (self.check_it_runs(), self.check_the_data()))

    def test_a_removal_with_the_data(self):
        self.cut_everywhere(self.installed, self.finish_removing(data=True), self.finish_removing(data=True), self.check_only_strangers_are_left)

    def test_opening_and_closing_the_reach(self):
        for who, ready in (("home", self.installed), ("machine", self.open_to_the_home)):
            def check(is_open=who == "home"):
                self.check_it_runs()
                last_word = re.findall(r"BRAIN_HOST=(.+)", "\n".join(self.linux.running["units"].values()))[-1]
                self.assertEqual(last_word, "0.0.0.0" if is_open else "127.0.0.1")

            def action(who=who):
                installer.reach(self.machine, options(who=who))
            with self.subTest(who):
                self.cut_everywhere(ready, action, action, check)
                self.cut_everywhere(ready, action, self.install, self.check_it_runs)

    def test_opening_the_setup_pages_again(self):
        def action():
            installer.setup(self.machine, options())

        def check():
            self.check_it_runs()
            self.assertTrue(self.linux.running["is_setting_up"])
        self.cut_everywhere(self.installed, action, action, check)


class CutOff(OnAPretendLinux):
    def cut_while(self, step: str, action) -> None:
        def remember(machine, **changes):
            plain(machine, **changes)
            if changes.get("step") == step:
                raise Cut
        plain = installer.Machine.remember
        with self.assertRaises(Cut), mock.patch.object(installer.Machine, "remember", remember):
            action()

    def test_the_step_is_told_and_other_changes_wait(self):
        self.install()
        self.write(installer.SETUP_DONE, "{}")
        self.use(NEWER)
        self.cut_while(installer.STARTING, self.install)
        installer.status(self.machine, options())
        self.assertTrue(any(f"cut off while {installer.STARTING}" in line for line in self.said))
        for action in (installer.reach, installer.setup):
            with self.assertRaisesRegex(installer.Failed, "run arty-install first"):
                action(self.machine, options(who="home"))
        self.install(dry_run=True)
        self.assertTrue(any("finish what was cut off last time" in line for line in self.said))

    def test_a_port_that_the_version_from_before_still_holds_is_not_taken(self):
        self.install(port=9001)
        self.use(NEWER)
        self.cut_while(installer.STARTING, lambda: self.install(port=9002))
        self.patch(installer, "is_port_free", lambda port: port != 9001)
        self.install(port=9001)
        self.assertEqual(self.machine.note()["port"], 9001)

    def test_a_damaged_copy_is_made_again(self):
        self.install()
        (self.root / installer.CURRENT / "brain/brain.py").unlink()
        self.install()
        self.assertEqual((self.root / installer.CURRENT / "brain/brain.py").read_text(), GOOD)


if __name__ == "__main__":
    unittest.main()
