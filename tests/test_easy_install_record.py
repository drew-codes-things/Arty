import shutil
import unittest

from pretend_linux import ARTY_NUMBER, BROKEN, NEWER, STRANGER_NUMBER, OnAPretendLinux, installer, options

MARK = "was not made by this installer"


class WhatWasThereBefore(OnAPretendLinux):
    def refused(self, told: str, **given) -> None:
        before, self.said[:] = self.everything(), []
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install(**given)
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.linux.ran, [])
        self.assertTrue(any(told in line for line in self.said), self.said)

    def test_every_place_it_needs_must_be_free(self):
        for path in (*installer.NEEDED, *(f"{place}/brain.service" for place in installer.OTHER_UNIT_PLACES)):
            with self.subTest(path):
                self.fresh()
                self.write(f"{path}/file" if path in {folder.path for folder in installer.FOLDERS} else path, "mine")
                self.linux.owners[str(self.root / path)] = STRANGER_NUMBER
                self.refused(f"/{path} is there already and {MARK}")

    def test_a_folder_of_a_stranger_survives_a_removal_too(self):
        for path in ("srv/ai/memory", "srv/ai/secrets"):
            with self.subTest(path):
                self.fresh()
                self.write(f"{path}/file", "mine")
                self.linux.owners[str(self.root / path)] = STRANGER_NUMBER
                self.refused(MARK)
                with self.assertRaisesRegex(installer.Failed, "not installed here"):
                    self.remove(data=True)
                self.assertEqual((self.root / path / "file").read_text(), "mine")
                self.assertEqual(self.linux.owner_of(self.root / path), STRANGER_NUMBER)

    def test_an_account_or_group_that_was_there_is_never_used_or_deleted(self):
        self.linux.add_account()
        self.refused("already an account called arty")
        self.linux.account = None
        self.refused("already a group called arty")
        self.assertIsNotNone(self.linux.group)

    def test_an_account_that_somebody_can_log_in_with_stops_it(self):
        self.install()
        for changed in ({"pw_shell": "/bin/bash"}, {"pw_uid": 1000}):
            with self.subTest(changed):
                self.linux.account.pw_shell, self.linux.account.pw_uid = "/usr/sbin/nologin", ARTY_NUMBER
                vars(self.linux.account).update(changed)
                self.linux.ran.clear()
                if "pw_uid" in changed:
                    self.machine.remember(account={"uid": 1000, "gid": ARTY_NUMBER})
                self.refused("somebody can log in")

    def test_a_record_that_somebody_else_wrote_is_not_believed(self):
        self.write(installer.RECORD, '{"release": "x", "made": {"srv/ai/memory": {"kind": "folder", "owner": 1001}}}')
        self.linux.owners[str(self.root / installer.RECORD)] = STRANGER_NUMBER
        self.write("srv/ai/memory/file", "mine")
        self.typed = "delete my data"
        for action in (self.install, lambda: self.remove(data=True)):
            with self.assertRaisesRegex(installer.Failed, "can't be read or trusted"):
                action()
        self.linux.owners.clear()
        self.write(installer.RECORD, '{"rele')
        with self.assertRaisesRegex(installer.Failed, "can't be read or trusted"):
            self.install()

    def test_a_shared_data_folder_that_was_there_is_kept_as_it_was(self):
        self.write("srv/ai/notes.txt", "mine")
        self.linux.owners[str(self.root / "srv/ai")] = STRANGER_NUMBER
        self.install()
        self.typed = "delete my data"
        self.remove(data=True)
        self.assertEqual([path.name for path in (self.root / "srv/ai").iterdir()], ["notes.txt"])
        self.assertEqual(self.linux.owner_of(self.root / "srv/ai"), STRANGER_NUMBER)


class WhatBecameAnothers(OnAPretendLinux):
    def setUp(self):
        super().setUp()
        self.install()
        self.typed = "delete my data"

    def test_a_link_in_the_place_of_a_folder_is_left_alone_with_what_it_leads_to(self):
        place, outside = self.root / "srv/ai/memory", self.folder()
        (outside / "file").write_text("mine")
        shutil.rmtree(place)
        place.symlink_to(outside, target_is_directory=True)
        self.remove(data=True)
        self.assertTrue(place.is_symlink())
        self.assertEqual((outside / "file").read_text(), "mine")
        self.assertTrue(any("Left alone: /srv/ai/memory is a link" in line for line in self.said))

    def test_a_folder_with_another_owner_is_left_alone(self):
        for path in ("srv/ai/memory", "srv/ai/brain/files"):
            self.write(f"{path}/file", "mine")
            self.linux.owners[str(self.root / path)] = STRANGER_NUMBER
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertTrue(any("/srv/ai/memory belongs to another account now" in line for line in self.said))
        self.remove(data=True)
        for path in ("srv/ai/memory", "srv/ai/brain/files"):
            self.assertEqual((self.root / path / "file").read_text(), "mine")
        self.assertFalse((self.root / "srv/ai/secrets").exists())

    def test_a_command_that_was_swapped_is_left_alone_and_a_swapped_service_is_stopped_and_kept(self):
        for path in (installer.UNIT_FILE, installer.COMMAND_LINK):
            (self.root / path).unlink()
        self.write(installer.COMMAND_LINK, "mine")
        self.write(installer.UNIT_FILE, "mine")
        self.linux.owners[str(self.root / installer.UNIT_FILE)] = STRANGER_NUMBER
        self.linux.ran.clear()
        self.remove()
        self.assertEqual([(self.root / path).read_text() for path in (installer.KEPT_UNIT_FILE, installer.COMMAND_LINK)], ["mine", "mine"])
        self.assertEqual(self.linux.owner_of(self.root / installer.KEPT_UNIT_FILE), STRANGER_NUMBER)
        self.assertFalse((self.root / installer.UNIT_FILE).exists())
        self.assertIsNone(self.linux.running)
        self.assertFalse(self.linux.is_enabled)

    def test_an_account_that_was_made_anew_by_somebody_is_left_alone(self):
        self.linux.add_account(uid=STRANGER_NUMBER)
        self.remove(data=True)
        self.assertEqual(self.linux.account.pw_uid, STRANGER_NUMBER)
        self.assertIsNotNone(self.linux.group)

    def test_a_setting_that_the_owner_added_to_the_service_stays(self):
        self.write(f"{installer.DROP_INS}/override.conf", "mine")
        self.remove()
        self.assertEqual([path.name for path in (self.root / installer.DROP_INS).iterdir()], ["override.conf"])

    def test_a_reach_file_that_was_swapped_is_not_said_to_be_closed(self):
        installer.reach(self.machine, options(who="home"))
        self.linux.owners[str(self.root / installer.DROP_INS / installer.REACH_DROP_IN)] = STRANGER_NUMBER
        with self.assertRaisesRegex(installer.Failed, "belongs to another account"):
            installer.reach(self.machine, options(who="machine"))

    def test_a_service_file_that_is_gone_does_not_stop_a_removal(self):
        (self.root / installer.UNIT_FILE).unlink()
        self.remove()
        self.assertIsNone(self.linux.running)
        self.assertFalse((self.root / "opt/arty").exists())

    def test_the_data_can_be_deleted_after_the_program_is_gone(self):
        self.remove()
        self.assertTrue((self.root / "srv/ai/memory").exists())
        self.remove(data=True)
        self.assertFalse((self.root / "srv/ai").exists())
        self.assertFalse((self.root / installer.RECORD).exists())
        self.assertIsNone(self.linux.account)


class BeforeAnythingChanges(OnAPretendLinux):
    def stopped(self, told: str, action=None) -> None:
        before = self.everything()
        with self.assertRaises(installer.Failed) as failed:
            (action or self.install)()
        self.assertIn(told, "\n".join([*self.said, str(failed.exception)]))
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.linux.ran, [])

    def test_a_taken_port_stops_it(self):
        self.patch(installer, "is_port_free", lambda _: False)
        self.stopped("port 8081 is taken")

    def test_only_root_may_install(self):
        self.patch(installer.os, "geteuid", lambda: 1000)
        self.stopped("run this with sudo")

    def test_only_root_may_change_or_remove_it(self):
        self.install()
        self.linux.ran.clear()
        self.patch(installer.os, "geteuid", lambda: 1000)
        for action in (installer.setup, installer.key, installer.parts, installer.reach, installer.status, installer.remove):
            with self.subTest(action.__name__):
                self.stopped("run this with sudo", lambda: action(self.machine, options(who="home")))

    def test_a_machine_without_systemd_stops_it(self):
        shutil.rmtree(self.root / installer.SYSTEMD_RUNS)
        self.stopped("systemd is not running here")

    def test_a_link_in_the_copy_of_arty_stops_it(self):
        secret = self.folder() / "secret.py"
        secret.write_text("mine")
        (installer.SOURCE / "brain/linked.py").symlink_to(secret)
        self.stopped("brain/linked.py in")

    def test_nothing_changed_leaves_the_service_running(self):
        self.install()
        self.linux.ran.clear()
        self.install()
        self.assertFalse(any({"restart", "daemon-reload"} & set(words) for words in self.linux.ran))
        self.assertTrue(any("Nothing changed" in line for line in self.said))
        self.linux.running = None
        self.install()
        self.assertTrue(self.linux.answers(8081))


class InOrder(OnAPretendLinux):
    def is_in_order(self, port: int = 8081) -> bool:
        return installer.is_in_order(self.machine, self.machine.record()["release"], port)

    def replaced_by_a_link(self, path: str) -> None:
        moved = self.folder() / "moved"
        (self.root / path).rename(moved)
        (self.root / path).symlink_to(moved, target_is_directory=True)
        for known in (self.linux.owners, self.linux.groups):
            known[str(self.root / path)] = known.get(str(self.root / path), 0)

    def replaced_by_a_file(self, path: str) -> None:
        (self.root / path).rmdir()
        (self.root / path).write_text("")
        (self.root / path).chmod(0o700)
        for known in (self.linux.owners, self.linux.groups):
            known[str(self.root / path)] = ARTY_NUMBER

    def without_a_key(self) -> None:
        keys = self.root / installer.BRAIN_KEYS
        keys.write_text("".join(line for line in keys.read_text().splitlines(True) if installer.APP_KEY not in line))

    def test_an_install_is_in_order_and_a_shared_data_folder_is_nobodys_business(self):
        self.install()
        self.assertTrue(self.is_in_order())
        (self.root / installer.DATA).chmod(0o777)
        self.assertTrue(self.is_in_order())

    def test_each_part_that_is_missing_or_other_than_meant_is_seen(self):
        for name, change in {
                "version": lambda: installer.point_at(self.machine, installer.CURRENT, "releases/other"),
                "data": lambda: self.machine.remember_made(installer.DATA, {"kind": installer.FOLDER}),
                "key": self.without_a_key,
                "command": lambda: (self.root / installer.COMMAND_LINK).unlink(),
                "service file": lambda: (self.root / installer.UNIT_FILE).unlink(),
                "link": lambda: self.replaced_by_a_link("srv/ai/memory"),
                "file": lambda: self.replaced_by_a_file("srv/ai/memory")}.items():
            with self.subTest(name):
                self.fresh()
                self.install()
                change()
                self.assertFalse(self.is_in_order())

    def test_a_link_is_never_a_folder_as_meant_whatever_its_mode(self):
        self.install()
        self.replaced_by_a_link("srv/ai/memory")
        mode = (self.root / "srv/ai/memory").lstat().st_mode & 0o777
        self.assertFalse(installer.is_as_meant(self.machine, installer.Folder("srv/ai/memory", mode, installer.ACCOUNT, installer.ACCOUNT)))

    def test_another_port_is_not_in_order(self):
        self.install()
        self.assertFalse(self.is_in_order(9000))


class ThePlan(OnAPretendLinux):
    def test_an_update_says_who_can_reach_it(self):
        self.install()
        installer.reach(self.machine, options(who="home"))
        self.said.clear()
        self.use(NEWER)
        self.install(dry_run=True)
        told = "\n".join(self.said)
        self.assertIn("reachable from your home network too", told)
        self.assertNotIn("this machine only", told)

    def test_a_version_that_never_answered_is_no_way_back(self):
        self.use(BROKEN)
        for _ in range(2):
            with self.assertRaisesRegex(installer.Failed, "does not answer on port 8081"):
                self.install()
        self.use(NEWER)
        self.install()
        self.assertTrue(self.linux.answers(8081))


if __name__ == "__main__":
    unittest.main()
