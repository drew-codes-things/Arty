import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pretend_linux import DEBIAN, ROOMY, ROOT, SCRIPT, PretendLinux, installer, linking, options, replacing

SHELL = ROOT / "install" / "install.sh"
NOW = (3, 13, 1)
DROP_INS = "etc/systemd/system/brain.service.d"


def everything_under(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file() and not path.is_symlink()}


class InATemporaryRoot(unittest.TestCase):
    def setUp(self):
        self.root = self.folder()
        self.write("etc/os-release", DEBIAN)
        self.said = []
        self.machine = installer.Machine(root=self.root, says=self.said.append)
        self.patch(installer.machine_look, "look", lambda *_, **__: dict(ROOMY))
        self.patch(installer, "owner_of", lambda _: 0)
        self.patch(installer.os, "symlink", linking(os.symlink))
        self.patch(installer.os, "replace", replacing(os.replace))

    def folder(self) -> Path:
        made = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(made.cleanup)
        return Path(made.name).resolve()

    def patch(self, target, name, value):
        patched = mock.patch.object(target, name, value, create=True)
        patched.start()
        self.addCleanup(patched.stop)

    def write(self, path: str, text: str):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def read(self, path: str) -> str:
        return (self.root / path).read_text()

    def install(self, **given):
        installer.install(self.machine, options(**given))

    def release(self) -> str:
        return installer.current_release(self.machine)

    def a_newer_source(self, brain: str):
        folder = self.folder()
        ignored = shutil.ignore_patterns("__pycache__", "local_addon", ".venv")
        for name in ("brain", "mcp", "services", "install", "apps/start", "apps/authorise"):
            shutil.copytree(ROOT / name, folder / name, ignore=ignored)
        for name in ("LICENSE", "NOTICE"):
            shutil.copy(ROOT / name, folder / name)
        (folder / "brain/brain.py").write_text(brain)
        self.patch(installer, "SOURCE", folder)

    def as_the_real_machine(self, typed: str = "", at_a_terminal: bool = True, answers: dict | None = None):
        linux = PretendLinux(self.root)
        linux.add_account(note=installer.ACCOUNT_NOTE)

        def command(machine, *words, **_):
            machine.ran.append(words)
            linux.obey(*words)
            return linux.state() if words[:2] == ("systemctl", "show") else (answers or {}).get(words[0], "")
        self.patch(installer.Machine, "own", lambda *given: linux.own(*given))
        self.patch(installer, "PROCESSES", self.folder())
        self.patch(installer, "found_account", lambda: linux.account)
        self.patch(installer, "found_group", lambda: linux.group)
        self.patch(installer.Machine, "is_rehearsal", False)
        self.patch(installer.Machine, "command", command)
        self.patch(installer.os, "geteuid", lambda: 0)
        self.patch(installer.sys, "stdin", SimpleNamespace(isatty=lambda: at_a_terminal))
        self.patch(installer, "input", lambda _: typed)


class Installing(InATemporaryRoot):
    def test_a_look_changes_nothing(self):
        before = everything_under(self.root)
        self.install(dry_run=True)
        self.assertEqual(everything_under(self.root), before)
        self.assertEqual(self.machine.ran, [])
        told = "\n".join(self.said)
        self.assertIn("reachable from this machine only at http://127.0.0.1:8081", told)
        self.assertIn("download nothing", told)

    def test_everything_gets_its_place(self):
        self.install()
        self.assertEqual((self.root / "opt/arty/current/brain/brain.py").read_bytes(), (ROOT / "brain/brain.py").read_bytes())
        start = self.read(f"{DROP_INS}/95-easy-install.conf")
        self.assertIn("Environment=BRAIN_HOST=127.0.0.1\n", start)
        self.assertIn("ExecStart=\nExecStart=/usr/bin/python3 /opt/arty/current/brain/easy_start.py\n", start)
        locks = self.read(f"{DROP_INS}/90-own-account.conf")
        self.assertIn("User=arty\n", locks)
        writable = re.findall(r"^ReadWritePaths=(.+)$", locks, re.MULTILINE)
        self.assertTrue(writable)
        needed = [path for path in " ".join(writable).split() if not path.startswith("-")]
        for path in needed:
            self.assertTrue((self.root / path.lstrip("/")).is_dir(), path)
        link = os.readlink(self.root / "usr/local/sbin/arty-install").replace("\\", "/")
        self.assertEqual(link, "/opt/arty/current/install/arty_install.py")
        self.assertEqual(self.machine.ran[0][:3], ("useradd", "--system", "--user-group"))
        self.assertIn("/usr/sbin/nologin", self.machine.ran[0])
        self.assertEqual(self.machine.ran[-1][:4], ("runuser", "-u", "arty", "--"))

    def test_tests_the_add_on_and_personal_words_are_left_out(self):
        self.install()
        copied = [name for name in everything_under(self.root / "opt/arty") if name.startswith("releases/")]
        self.assertGreater(len(copied), 300)
        private = re.compile(r"/tests/|/test_|local_addon|persona\.md|\.env|history\.md|scratchpad\.md")
        self.assertEqual([name for name in copied if private.search(name)], [])
        data = {name.split("/", 2)[2] for name in copied if re.search(r"/(?:brain|mcp)/[^/]+\.json$", name)}
        self.assertEqual(data, {"brain/brain.json", "brain/fail_case_seeds.json"})

    def test_keys_are_made_once_and_never_shown(self):
        self.install()
        files = (installer.HUB_KEYS, installer.BRAIN_KEYS)
        keys = [self.read(file) for file in files]
        values = [line.split("=", 1)[1] for text in keys for line in text.splitlines()]
        self.assertEqual(len(set(values)), 3)
        self.assertTrue(all(len(value) >= 48 for value in values))
        self.install()
        self.assertEqual([self.read(file) for file in files], keys)
        told = "\n".join([*self.said, *(" ".join(words) for words in self.machine.ran)])
        self.assertFalse(any(value in told for value in values))

    def test_a_key_the_owner_set_and_other_lines_stay(self):
        self.write(installer.BRAIN_KEYS, "ARTY_API_KEY=mine\nCALENDAR_TIMEZONE=Europe/Oslo")
        installer.make_keys(self.machine)
        values = installer.values_in(self.root / installer.BRAIN_KEYS)
        self.assertEqual((values["ARTY_API_KEY"], values["CALENDAR_TIMEZONE"]), ("mine", "Europe/Oslo"))
        self.assertGreaterEqual(len(values["BRAIN_API_KEY"]), 48)

    def test_an_install_made_another_way_is_left_alone(self):
        for made_before in ("srv/ai/brain/brain.py", "etc/systemd/system/brain.service", "opt/arty/something"):
            with self.subTest(made_before):
                self.write(made_before, "made by hand")
                before = everything_under(self.root)
                with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
                    self.install()
                self.assertEqual(everything_under(self.root), before)
                self.assertEqual(self.machine.ran, [])
                shutil.rmtree(self.root / made_before.split("/")[0])
                self.write("etc/os-release", DEBIAN)

    def test_a_link_in_the_place_of_a_data_folder_stops_it(self):
        self.install()
        shutil.rmtree(self.root / "srv/ai/memory")
        (self.root / "srv/ai/memory").symlink_to(self.folder(), target_is_directory=True)
        with self.assertRaisesRegex(installer.Failed, "nothing was changed"):
            self.install()
        self.assertTrue(any("srv/ai/memory is a link" in line for line in self.said))

    def test_without_a_yes_nothing_happens(self):
        self.as_the_real_machine(at_a_terminal=False)
        with self.assertRaisesRegex(installer.Failed, "--yes"):
            installer.agreed(self.machine, False)

    @unittest.skipIf(os.name == "nt", "modes need a POSIX system")
    def test_the_files_have_tight_modes(self):
        self.install()
        expected = {"srv/ai/secrets": 0o750, "srv/ai/secrets/brain": 0o700, "srv/ai/memory": 0o700,
                    installer.BRAIN_KEYS: 0o640, installer.HUB_KEYS: 0o640}
        self.assertEqual({path: stat.S_IMODE((self.root / path).stat().st_mode) for path in expected}, expected)
        for path in (self.root / "opt/arty").rglob("*"):
            self.assertFalse(stat.S_IMODE(path.stat().st_mode) & 0o022, path)


class Updating(InATemporaryRoot):
    def test_the_code_changes_and_the_data_stays(self):
        self.install()
        first = self.release()
        self.write("srv/ai/brain/state/arty.db", "my chats")
        self.a_newer_source("newer = True\n")
        data = everything_under(self.root / "srv")
        self.install()
        self.assertNotEqual(self.release(), first)
        self.assertEqual(self.read("opt/arty/current/brain/brain.py"), "newer = True\n")
        self.assertEqual(everything_under(self.root / "srv"), data)

    def test_a_new_version_that_does_not_answer_is_taken_back(self):
        self.install()
        first = self.release()
        self.a_newer_source("broken\n")
        self.patch(installer, "starts_well", lambda machine, port: installer.current_release(machine) == first)
        with self.assertRaisesRegex(installer.Failed, "the version from before runs again"):
            self.install()
        self.assertEqual(self.release(), first)
        self.assertEqual(self.machine.note()["release"], first)

    def test_going_back_brings_the_old_service_and_port_back(self):
        self.install(port=9001)
        first, before = self.release(), self.read(f"{DROP_INS}/95-easy-install.conf")
        self.a_newer_source("broken\n")
        self.patch(installer, "starts_well", lambda machine, port: installer.current_release(machine) == first)
        with self.assertRaises(installer.Failed):
            self.install(port=9002)
        self.assertEqual(self.read(f"{DROP_INS}/95-easy-install.conf"), before)
        self.assertEqual(self.machine.note(), {"port": 9001, "release": first})

    def test_an_interrupted_install_is_finished_by_the_next(self):
        for step in ("put_release", "make_folders", "make_keys", "write_units"):
            with self.subTest(step):
                self.setUp()
                with mock.patch.object(installer, step, side_effect=OSError("the disk is full")), self.assertRaises(OSError):
                    self.install()
                self.install()
                self.assertTrue(self.release())

    def test_a_copy_that_broke_off_is_finished_by_the_next(self):
        with mock.patch.object(installer.Path, "rename", side_effect=OSError("the disk is full")), self.assertRaises(OSError):
            self.install()
        self.install()
        self.assertEqual([path.name for path in (self.root / installer.RELEASES).iterdir()], [self.release()])

    def test_a_half_made_folder_is_put_right(self):
        self.install()
        owned = []
        self.patch(installer.Machine, "own", lambda _, path, owner, group, mode: owned.append((path.name, owner, mode)))
        installer.make_folders(self.machine)
        self.assertIn(("memory", "arty", 0o700), owned)
        self.assertNotIn("ai", [name for name, *_ in owned])

    def test_old_versions_are_cleared(self):
        self.install()
        for name in ("old-one", "old-two"):
            (self.root / installer.RELEASES / name).mkdir()
        self.install()
        self.assertEqual([path.name for path in (self.root / installer.RELEASES).iterdir()], [self.release()])


class Removing(InATemporaryRoot):
    def test_the_data_stays_and_a_new_install_finds_it(self):
        self.install()
        self.write("srv/ai/memory/notes", "remember me")
        data = everything_under(self.root / "srv")
        installer.remove(self.machine, options())
        self.assertEqual(everything_under(self.root / "srv"), data)
        for gone in ("opt/arty", "etc/systemd/system/brain.service", DROP_INS):
            self.assertFalse((self.root / gone).exists(), gone)
        self.assertFalse((self.root / "usr/local/sbin/arty-install").is_symlink())
        self.assertFalse(any("userdel" in words for words in self.machine.ran))
        self.install()
        self.assertEqual(everything_under(self.root / "srv"), data)

    def test_the_data_goes_only_when_asked_and_typed(self):
        self.install()
        before = everything_under(self.root)
        for typed in ("yes", "", "delete"):
            self.as_the_real_machine(typed)
            with self.subTest(typed), self.assertRaisesRegex(installer.Failed, "nothing was changed"):
                installer.remove(self.machine, options(data=True))
        self.assertEqual(everything_under(self.root), before)
        self.as_the_real_machine("delete my data")
        installer.remove(self.machine, options(data=True))
        self.assertFalse((self.root / "srv/ai").exists())
        self.assertEqual(self.machine.ran[-1], ("userdel", "arty"))

    def test_data_of_another_install_is_never_deleted(self):
        self.install()
        self.machine.remember(made={path: entry for path, entry in self.machine.made().items() if path not in installer.DATA_FOLDERS})
        before = everything_under(self.root)
        with self.assertRaisesRegex(installer.Failed, "left alone"):
            installer.remove(self.machine, options(data=True))
        self.assertEqual(everything_under(self.root), before)


class Checks(InATemporaryRoot):
    def look(self, python=NOW, **changed):
        return installer.looked_at(self.machine, 8081, python, {**ROOMY, **changed})

    def test_a_machine_that_can_not_run_it_is_told_why(self):
        self.assertIn("Python 3.12 or newer", " ".join(self.look((3, 11, 2)).stops))
        self.assertIn("free disk", " ".join(self.look(disk_free_mb=100).stops))
        self.write("etc/os-release", "ID=arch\n")
        self.assertIn("not Debian, Ubuntu or Fedora", " ".join(self.look().stops))

    def test_a_full_disk_is_named_for_the_program_and_for_the_data(self):
        for free, stops in ({"opt/arty": 2}, ["at least 100 MB of free disk is needed for /opt/arty"]), ({"opt/arty": 100}, []):
            with self.subTest(free):
                self.patch(installer.machine_look, "free_disk_mb", lambda place, free=free: free[place.relative_to(self.root).as_posix()])
                self.assertEqual(self.look().stops, stops)
        self.assertEqual(self.look(disk_free_mb=100).stops, ["at least 1024 MB of free disk is needed for /srv/ai"])

    def test_the_three_systems_pass(self):
        for system in ("ID=debian\n", "ID=ubuntu\nID_LIKE=debian\n", 'ID="fedora"\n'):
            self.write("etc/os-release", system)
            with self.subTest(system):
                self.assertEqual(self.look().stops, [])

    def test_little_memory_and_no_card_are_only_warnings(self):
        report = self.look(memory_mb=1000, cards=[])
        self.assertEqual((len(report.warnings), report.stops), (2, []))

    def test_a_taken_port_is_noticed(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            self.assertFalse(installer.is_port_free(taken.getsockname()[1]))


class Parts(InATemporaryRoot):
    def test_the_size_look_never_installs(self):
        for family in ("debian", "fedora"):
            words = set(installer.install_words(family, ("ffmpeg",), is_a_look=True))
            self.assertTrue({"--simulate", "--assumeno"} & words)
            self.assertFalse({"--yes", "--assumeyes"} & words)
            self.assertTrue({"--simulate", "--cacheonly"} & words)

    def test_an_unknown_size_is_told_before_the_question(self):
        self.install()
        self.patch(installer.setup_parts, "missing_programs", lambda *_: ["ffmpeg"])
        self.said.clear()
        installer.parts(self.machine, options(names=["sound"]))
        self.assertIn(f"size: {installer.SIZE_NOT_KNOWN}", self.said[0])

    def test_sizes_come_from_the_systems_own_lists(self):
        answers = {"apt-get": "Inst ffmpeg (7:7.1 Debian:13 [amd64])\nInst libx (1 Debian [amd64])\nConf ffmpeg\n",
                   "apt-cache": "Package: ffmpeg\nInstalled-Size: 2048\n\nPackage: libx\nInstalled-Size: 1024\n",
                   "dnf": "Total download size: 1.2 M\nInstalled size: 3.4 M\nIs this ok [y/N]: "}
        self.as_the_real_machine(answers=answers)
        self.assertEqual(installer.size_of(self.machine, "debian", ("ffmpeg",)), "3 MB")
        self.assertEqual(installer.size_of(self.machine, "fedora", ("ffmpeg-free",)), "3.4 M")
        answers["apt-cache"] = "N: Unable to locate package"
        self.assertEqual(installer.size_of(self.machine, "debian", ("ffmpeg",)), "")

    def test_a_part_is_asked_for_by_name(self):
        self.install()
        self.machine.ran.clear()
        installer.parts(self.machine, options())
        self.assertFalse(any("--yes" in words for words in self.machine.ran))
        installer.parts(self.machine, options(names=["sound"]))
        asked = ("apt-get", "install", "--no-install-recommends", "--yes", "ffmpeg")
        self.assertIn(asked, self.machine.ran)
        with self.assertRaisesRegex(installer.Failed, "no such part"):
            installer.parts(self.machine, options(names=["sound; rm"]))


class Reach(InATemporaryRoot):
    def test_the_home_network_is_opened_and_closed_again(self):
        self.install()
        drop_in = f"{DROP_INS}/96-reach.conf"
        self.assertFalse((self.root / drop_in).exists())
        installer.reach(self.machine, options(who="home"))
        self.assertIn("BRAIN_HOST=0.0.0.0", self.read(drop_in))
        self.assertIn(installer.REACH_WARNING, self.said)
        installer.reach(self.machine, options(who="machine"))
        self.assertFalse((self.root / drop_in).exists())


class TheCommandLine(InATemporaryRoot):
    def test_no_name_means_install(self):
        self.assertIs(installer.read_options([]).action, installer.install)
        self.assertEqual(installer.read_options(["--dry-run", "--port", "9000"]).port, 9000)
        self.assertEqual(installer.read_options(["--root", "folder", "--dry-run"]).root, Path("folder"))
        self.assertIs(installer.read_options(["remove", "--data"]).action, installer.remove)

    def test_a_rehearsal_runs_no_command(self):
        done = subprocess.run([sys.executable, "-IB", str(SCRIPT), "--root", str(self.root)],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("would run: useradd", done.stdout)
        self.assertEqual(json.loads(self.read("opt/arty-install.json"))["port"], 8081)

    def test_the_shell_part_is_plain_and_downloads_nothing(self):
        text = SHELL.read_text()
        self.assertTrue(text.startswith("#!/bin/sh\nset -eu\n"))
        self.assertNotRegex(text, r"curl|wget|pip |http")
        if shell := shutil.which("sh"):
            self.assertEqual(subprocess.run([shell, "-n", str(SHELL)]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
