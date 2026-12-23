import contextlib
import importlib.machinery
import importlib.util
import io
import os
import re
import signal
import stat
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "arty-key-proxy"
UNIT = ROOT / "services" / "arty-key-proxy.service"
DEPLOY = ROOT / "deploy.sh"
KUMA_KEY = "uk1_madeUpKumaKey0123456789"
PVE_KEY = "ai@pve!arty=0a1b2c3d-made-4up5-key6-0123456789ab"
CLOUD_KEY = "madeUp-Cloud-Password-77"
GAME_SECRET = "madeUpGameSecret0123"
MEDIA_KEY, REQUEST_KEY = "madeUpMediaKey0123456789", "madeUpRequestKey0123456789"
OLD_KEY = "madeUpForgottenKey4567"
HOMELAB_ENV = (f"PVE_URL=https://192.0.2.1:8006\nPVE_TOKEN={PVE_KEY}\nUPTIME_KUMA_URL=http://192.0.2.5:3001\n"
               f"UPTIME_KUMA_API_KEY={KUMA_KEY}\nNEXTCLOUD_URL=https://cloud.example.org\nNEXTCLOUD_USER=arty\n"
               f"NEXTCLOUD_APP_PASSWORD={CLOUD_KEY}\nPUFFERPANEL_CLIENT_SECRET={GAME_SECRET}\nOLD_TOKEN={OLD_KEY}\n"
               f"MEDIA_SERVER_URL=https://192.0.2.7:8920\nMEDIA_SERVER_KEY={MEDIA_KEY}\n"
               f"MEDIA_REQUEST_URL=https://ask.example.org\nMEDIA_REQUEST_KEY={REQUEST_KEY}\n")
PLAIN_HTTP = "KEY_PROXY_PLAIN_HTTP=http://192.0.2.5:3001\n"
READ_BY_THE_TOOLS = re.compile(r'environ\.get\("([A-Z_]+)"')
NOT_FOR_THE_TOOL = {"PVE_TOKEN", "UPTIME_KUMA_API_KEY", "NEXTCLOUD_APP_PASSWORD", "MEDIA_SERVER_KEY", "MEDIA_REQUEST_KEY"}
HELD_BY_THE_PROXY = {"PVE_CA"}
READ_BEFORE_THE_FILE = {"HOMELAB_ENV", "WORKSPACE_ENV", "WORKSPACE_USER", "WORKSPACE_KEY", "WORKSPACE_KNOWN_HOSTS",
                        "WORKSPACE_CONTROL_DIR", "WORKSPACE_HOST_ALIAS", "ARTY_ENGINE_KEY"}


def loaded_as(name, script):
    loader = importlib.machinery.SourceFileLoader(name, str(script))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def loaded_script():
    os.environ["ARTY_HUB_DIR"] = str(ROOT / "hub")
    return loaded_as("arty_key_proxy", SCRIPT)


def loaded_account_script():
    return loaded_as("arty_own_account_beside_the_proxy", ROOT / "bin" / "arty-own-account")


switch = loaded_script()
key_proxy = switch.key_proxy


class Machine(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root, self.units = self.folder / "ai", self.folder / "units"
        for folder in (self.root / "secrets", self.root / "mcp", self.units):
            folder.mkdir(parents=True)
        self.keys_file = self.root / "secrets" / "homelab.env"
        self.keys_file.write_text(HOMELAB_ENV + PLAIN_HTTP)
        (self.root / "secrets" / "workspace.env").write_text("WORKSPACE_HOST=192.0.2.14\n")
        (self.root / "secrets" / "pve-root-ca.pem").write_text("made up certificate")
        (self.root / "mcp" / "workspace_key").write_text("made up desktop key")
        self.ran, self.fails, self.fails_too, self.has_account, self.proxy = [], "", "", False, None
        self.proxy_answers = True
        lock_file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "lock"
        self.setup = switch.Setup(root=self.root, units_folder=self.units, socket_path=self.folder / "proxy.sock", lock_file=lock_file,
                                  unfinished_account=self.folder / "nothing",
                                  run=self.run_it, ids=lambda name: (os.getuid(), os.getgid()) if self.has_account else None, start_seconds=0.3)
        self.addCleanup(self.stop_proxy)

    def run_it(self, words):
        line = " ".join(words)
        self.ran.append(line)
        if any(failing and failing in line for failing in (self.fails, self.fails_too)):
            return False
        if words[0] == "useradd":
            self.has_account = True
        if line == f"systemctl restart {switch.UNIT}":
            self.stop_proxy()
            if self.proxy_answers:
                self.start_proxy()
        if line == f"systemctl disable --now {switch.UNIT}":
            self.stop_proxy()
        return True

    def start_proxy(self):
        self.proxy = key_proxy.KeyProxy(self.setup.socket_path, [], {})
        threading.Thread(target=self.proxy.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def stop_proxy(self):
        if self.proxy is not None:
            self.proxy.shutdown()
            self.proxy.server_close()
            self.setup.socket_path.unlink(missing_ok=True)
            self.proxy = None

    def switch(self, action):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            status = switch.main([action], self.setup)
        for key in (KUMA_KEY, PVE_KEY, CLOUD_KEY, GAME_SECRET, OLD_KEY):
            self.assertNotIn(key, said.getvalue())
        return status, said.getvalue()

    def files(self):
        return {str(path.relative_to(self.folder)): path.read_bytes() for path in self.folder.rglob("*") if path.is_file()}


class SwitchingOn(Machine):
    def test_the_tool_gets_placeholders_and_only_the_settings_it_reads(self):
        status, said = self.switch("on")
        self.assertEqual(status, 0, said)
        tool_file = self.root / "key-proxy" / "homelab.env"
        settings = key_proxy.settings_in(tool_file.read_text())
        for name in NOT_FOR_THE_TOOL:
            self.assertTrue(settings[name].startswith(key_proxy.PLACEHOLDER_START), name)
        self.assertEqual(len({settings[name] for name in NOT_FOR_THE_TOOL}), 5)
        for key in (KUMA_KEY, PVE_KEY, CLOUD_KEY, OLD_KEY):
            self.assertNotIn(key, tool_file.read_text())
        self.assertEqual((settings["PVE_URL"], settings["WORKSPACE_HOST"]), ("https://192.0.2.1:8006", "192.0.2.14"))
        self.assertEqual(stat.S_IMODE(tool_file.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE((self.root / "key-proxy" / "workspace_key").stat().st_mode), 0o600)

    def test_the_proxy_can_use_what_was_written(self):
        self.switch("on")
        placeholders = key_proxy.settings_in((self.root / "key-proxy" / "homelab.env").read_text())
        keys = key_proxy.made_keys(key_proxy.settings_in(self.keys_file.read_text()), placeholders, self.root / "key-proxy" / "proxmox-ca.pem")
        self.assertEqual({key.name for key in keys}, NOT_FOR_THE_TOOL)

    def test_the_keys_file_is_left_alone(self):
        before = self.keys_file.read_bytes()
        self.switch("on")
        self.assertEqual(self.keys_file.read_bytes(), before)

    def test_the_hub_is_switched_only_after_the_proxy_answers(self):
        self.switch("on")
        self.assertLess(self.ran.index(f"systemctl restart {switch.UNIT}"), self.ran.index("systemctl restart tool-hub.service"))
        text = (self.units / "tool-hub.service.d" / "key-proxy.conf").read_text()
        self.assertIn("Environment=ARTY_KEY_PROXY=on\n", text)

    def test_the_hub_sees_an_empty_secrets_folder_with_only_the_file_it_needs(self):
        self.switch("on")
        lines = self.setup.hub_switch.read_text().splitlines()
        secrets = self.root / "secrets"
        self.assertIn(f"TemporaryFileSystem={secrets}:ro,mode=0711", lines)
        self.assertEqual([line for line in lines if "Paths=" in line], [f"BindReadOnlyPaths=-{secrets / 'workspace.env'}"])

    def test_no_tool_server_reads_another_file_from_the_secrets_folder(self):
        code = "".join(path.read_text() for folder in ("mcp", "hub") for path in (ROOT / folder).glob("*.py") if not path.name.startswith("test_"))
        self.assertEqual(set(re.findall(r"/srv/ai/secrets/([\w.-]+)", code)), {"homelab.env", "pve-root-ca.pem", "workspace.env"})

    def test_the_hub_in_its_own_account_loses_the_keys_while_the_proxy_holds_them(self):
        spare = next((group for group in os.getgroups() if group != os.getegid()), None)
        if spare is None:
            self.skipTest("needs a second group")
        self.keys_file.chmod(0o640)
        os.chown(self.keys_file, -1, spare)
        os.chown(self.keys_file.parent, -1, spare)
        self.assertEqual(self.switch("on")[0], 0)
        self.assertEqual((self.keys_file.stat().st_gid, stat.S_IMODE(self.keys_file.stat().st_mode)), (os.getegid(), 0o600))
        self.assertEqual(self.switch("off")[0], 0)
        self.assertEqual((self.keys_file.stat().st_gid, stat.S_IMODE(self.keys_file.stat().st_mode)), (spare, 0o640))

    def test_nothing_is_switched_while_the_account_change_is_unfinished(self):
        self.setup.unfinished_account = self.folder / "unfinished"
        self.setup.unfinished_account.touch()
        before = self.files()
        for action in ("on", "off"):
            status, said = self.switch(action)
            self.assertEqual((status, self.files(), self.ran), (1, before, []))
            self.assertIn("arty-own-account", said)

    def test_the_hub_isn_t_switched_when_the_proxy_never_answers(self):
        self.proxy_answers = False
        status, said = self.switch("on")
        self.assertEqual(status, 1)
        self.assertIn("the key proxy didn't start", said)
        self.assertEqual(self.ran.count(f"systemctl restart {switch.HUB_UNIT}"), 1)

    def test_a_proxy_that_needs_a_moment_is_waited_for(self):
        self.proxy_answers = False
        self.setup.start_seconds = 10
        late = threading.Timer(0.5, self.start_proxy)
        self.addCleanup(late.join)
        late.start()
        self.assertEqual(self.switch("on")[0], 0)

    def test_each_file_belongs_to_the_account_that_needs_it(self):
        self.has_account = True
        self.setup.ids = lambda name: (4321, 8765)
        with unittest.mock.patch.object(switch.os, "chown") as given:
            self.switch("on")
        owners = {Path(call.args[0]).name.rsplit(".", 2)[0].lstrip("."): call.args[1:] for call in given.call_args_list}
        self.assertEqual(owners, {"homelab.env": (os.geteuid(), 8765), "workspace_key": (4321, 8765)})

    def test_a_planted_file_is_never_written_to(self):
        victim = self.folder / "victim"
        victim.write_text("untouched")
        with unittest.mock.patch.object(switch.secrets, "token_hex", return_value="0" * 8):
            (self.folder / ".copy.00000000.tmp").write_text("planted")
            with self.assertRaises(FileExistsError):
                switch.write_whole(self.folder / "copy", b"a key", 0o600)
            (self.folder / ".copy.00000000.tmp").unlink(missing_ok=True)
            (self.folder / ".copy.00000000.tmp").symlink_to(victim)
            with self.assertRaises(FileExistsError):
                switch.write_whole(self.folder / "copy", b"a key", 0o600)
        self.assertEqual((victim.read_text(), (self.folder / "copy").exists()), ("untouched", False))

    def test_an_address_over_plain_http_stops_it_before_anything_changes(self):
        self.keys_file.write_text(HOMELAB_ENV)
        before = self.files()
        status, said = self.switch("on")
        self.assertEqual((status, self.files(), self.ran), (1, before, []))
        self.assertIn("KEY_PROXY_PLAIN_HTTP=http://192.0.2.5:3001", said)

    def test_nothing_to_hold_stops_it_before_anything_changes(self):
        self.keys_file.unlink()
        self.assertEqual(self.switch("on")[0], 1)
        self.assertEqual(self.ran, [])

    def test_any_failing_step_puts_everything_back(self):
        before = self.files()
        for step in ("useradd", "setpriv", f"enable {switch.UNIT}", f"restart {switch.UNIT}"):
            with self.subTest(step=step):
                self.has_account, self.fails = False, step
                status, said = self.switch("on")
                self.assertEqual((status, self.files()), (1, before), said)

    def test_the_way_back_takes_every_step_and_says_which_failed(self):
        before = self.files()
        for step in (f"restart {switch.HUB_UNIT}", f"disable --now {switch.UNIT}", "daemon-reload"):
            with self.subTest(step=step):
                self.ran.clear()
                self.has_account, self.fails = False, step
                self.fails_too = f"restart {switch.HUB_UNIT}"
                status, said = self.switch("on")
                self.assertEqual((status, self.files()), (1, before), said)
                self.assertFalse(self.setup.folder.exists())
                self.assertEqual(self.ran[-3:], ["systemctl daemon-reload", f"systemctl restart {switch.HUB_UNIT}",
                                                 f"systemctl disable --now {switch.UNIT}"])
                self.assertIn("not everything could be put back. These steps failed: ", said)
                self.assertIn(step, said.partition("These steps failed: ")[2].splitlines()[0])
                self.assertNotIn("put back as it was", said)

    def test_a_failure_while_it_is_on_never_goes_back_to_the_real_keys_by_itself(self):
        self.switch("on")
        self.fails = f"restart {switch.UNIT}"
        status, said = self.switch("on")
        self.assertEqual(status, 1)
        self.assertTrue(self.setup.hub_switch.exists())
        self.assertIn("still switched on", said)

    def test_every_setting_the_tool_reads_is_passed_on_or_left_out_on_purpose(self):
        read = {name for file in ("homelab_server.py", "remote.py") for name in READ_BY_THE_TOOLS.findall((ROOT / "mcp" / file).read_text())}
        self.assertEqual(read, set(switch.TOOL_KEEPS) | {switch.DESKTOP_HOST} | NOT_FOR_THE_TOOL | HELD_BY_THE_PROXY | READ_BEFORE_THE_FILE)


class SwitchingOff(Machine):
    def test_one_step_goes_back_to_how_it_was(self):
        before = self.files()
        self.switch("on")
        status, said = self.switch("off")
        self.assertEqual((status, self.files()), (0, before), said)
        self.assertFalse((self.root / "key-proxy").exists())
        self.assertEqual(self.ran[-1], f"systemctl disable --now {switch.UNIT}")

    def test_off_takes_every_step_when_one_fails(self):
        before = self.files()
        for step in ("daemon-reload", f"restart {switch.HUB_UNIT}", f"disable --now {switch.UNIT}"):
            with self.subTest(step=step):
                self.fails = ""
                self.switch("on")
                self.fails = step
                status, said = self.switch("off")
                self.assertEqual((status, self.files()), (1, before), said)
                self.assertFalse(self.setup.folder.exists())
                self.assertIn(f"These steps failed: systemctl {step}", said)

    @unittest.skipIf(os.geteuid() == 0, "root may write everywhere")
    def test_a_step_that_isn_t_allowed_says_to_run_it_as_root(self):
        self.switch("on")
        self.setup.hub_switch.parent.chmod(0o500)
        self.addCleanup(self.setup.hub_switch.parent.chmod, 0o700)
        status, said = self.switch("off")
        self.assertEqual((status, self.setup.folder.exists()), (1, False), said)
        self.assertIn("Run this as root", said)

    def test_off_twice_is_fine(self):
        self.assertEqual([self.switch("off")[0], self.switch("off")[0]], [0, 0])

    def test_status_says_what_is_going_on(self):
        self.assertIn("Off.", self.switch("status")[1])
        self.switch("on")
        self.assertEqual(self.switch("status"), (0, "On. The key proxy is answering.\n"))
        later = self.keys_file.stat().st_mtime + 60
        os.utime(self.keys_file, (later, later))
        status, said = self.switch("status")
        self.assertEqual(status, 1)
        self.assertIn("changed since", said)
        self.stop_proxy()
        self.assertIn("NOT answering", self.switch("status")[1])

    def test_status_says_when_a_copied_file_changed(self):
        certificate, desktop_key = self.root / "secrets" / "pve-root-ca.pem", self.root / "mcp" / "workspace_key"
        for changed, change in ((certificate, lambda: certificate.write_text("a new certificate")), (certificate, certificate.unlink),
                                (desktop_key, lambda: desktop_key.write_text("a new desktop key")), (desktop_key, desktop_key.unlink)):
            with self.subTest(changed=changed.name):
                certificate.write_text("made up certificate")
                desktop_key.write_text("made up desktop key")
                self.assertEqual(self.switch("on")[0], 0)
                self.assertEqual(self.switch("status")[0], 0)
                long_ago = self.keys_file.stat().st_mtime - 3600
                change()
                if changed.exists():
                    os.utime(changed, (long_ago, long_ago))
                self.assertEqual(self.switch("status"), (1, "On. The key proxy is answering.\n" + self.changed_line(changed)))
        self.assertEqual(self.switch("on")[0], 0)
        self.assertEqual(self.switch("status")[0], 0)
        desktop_key.write_text("the first desktop key")
        self.assertEqual(self.switch("status"), (1, "On. The key proxy is answering.\n" + self.changed_line(desktop_key)))

    def test_status_says_when_the_address_of_the_desktop_changed(self):
        desktop = self.root / "secrets" / "workspace.env"
        for changed in ("WORKSPACE_HOST=192.0.2.15\n", "", None):
            with self.subTest(changed=changed):
                desktop.write_text("WORKSPACE_HOST=192.0.2.14\n")
                self.assertEqual(self.switch("on")[0], 0)
                desktop.write_text("WORKSPACE_HOST=192.0.2.14\nWORKSPACE_USER=ai\n")
                self.assertEqual(self.switch("status")[0], 0)
                desktop.unlink() if changed is None else desktop.write_text(changed)
                self.assertEqual(self.switch("status"), (1, "On. The key proxy is answering.\n" + self.changed_line(desktop)))
                self.assertEqual(self.switch("on")[0], 0)
                self.assertEqual(self.switch("status")[0], 0)

    def changed_line(self, path):
        return f"{path} changed since. To use the new values: arty-key-proxy on\n"

    def test_status_with_no_proxmox_doesn_t_ask_for_a_certificate(self):
        self.keys_file.write_text(self.keys_file.read_text().replace("PVE_TOKEN=", "UNUSED="))
        self.switch("on")
        self.assertEqual(self.switch("status")[0], 0)


class CutShort(Machine):
    def killed_at_write(self, number):
        child = os.fork()
        if child == 0:
            writes = iter(range(1, number))
            replace = os.replace
            os.replace = lambda *paths: replace(*paths) if next(writes, None) else os._exit(9)
            with contextlib.suppress(BaseException):
                self.switch("on")
            os._exit(0)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
        leftovers = [path for path in self.folder.rglob(".*.tmp")]
        self.assertEqual(len(leftovers), 1)
        return leftovers[0]

    def test_a_kill_in_the_middle_of_a_write_is_cleaned_up_by_both_commands(self):
        before = self.files()
        for number, name in enumerate(("homelab.env", "proxmox-ca.pem", "workspace_key", "key-proxy.conf"), 1):
            for action in ("off", "on"):
                with self.subTest(file=name, action=action):
                    self.assertIn(name, self.killed_at_write(number).name)
                    status, said = self.switch(action)
                    self.assertEqual((status, list(self.folder.rglob(".*.tmp"))), (0, []), said)
                    self.assertEqual(self.switch("off")[0], 0)
                    self.assertEqual(self.files(), before)

    def test_status_names_what_a_killed_run_left_behind(self):
        copies = ("homelab.env", "proxmox-ca.pem", "workspace_key")
        for number in range(1, 5):
            with self.subTest(write=number):
                leftover = self.killed_at_write(number)
                status, said = self.switch("status")
                left = [*(self.setup.folder / name for name in copies[:number - 1]), leftover]
                self.assertEqual((status, said), (1, "Off, but a run that was cut short, or one that is still going, left these files, which can "
                                                  "hold keys:\n" + "".join(f"{path}\n" for path in left) + "To remove them: arty-key-proxy off\n"))
                self.assertEqual(self.switch("off")[0], 0)
                self.assertEqual(self.switch("status"), (0, "Off. The homelab tools hold their own keys. To switch on: arty-key-proxy on\n"))

    def test_status_names_a_leftover_while_it_is_on(self):
        self.assertEqual(self.switch("on")[0], 0)
        self.stop_proxy()
        leftover = self.killed_at_write(3)
        self.start_proxy()
        status, said = self.switch("status")
        self.assertEqual(status, 1)
        self.assertIn("On. The key proxy is answering.\n", said)
        self.assertIn(f"\n{leftover}\nTo remove them: arty-key-proxy on\n", said)
        self.assertEqual(self.switch("on")[0], 0)
        self.assertEqual(self.switch("status"), (0, "On. The key proxy is answering.\n"))

    def test_a_file_that_isn_t_ours_is_left_alone(self):
        self.switch("on")
        names = [".homelab.env.0123456789.tmp", ".homelab.env.backup.tmp", ".homelab.env.original.tmp", "notes.txt"]
        for name in names:
            (self.setup.folder / name).write_text("mine")
        status, said = self.switch("off")
        self.assertEqual((status, sorted(path.name for path in self.setup.folder.iterdir())), (1, names))
        self.assertIn(f"These steps failed: removing {self.setup.folder}", said)


class OneAtATime(Machine):
    def test_a_second_run_stops_with_a_clear_message_and_changes_nothing(self):
        for first in ("on", "off"):
            for second in ("on", "off"):
                with self.subTest(first=first, second=second):
                    self.setup.run = self.run_it
                    self.switch("on")
                    seen = []

                    def run_in_between(words):
                        if not seen:
                            before, ran = self.files(), list(self.ran)
                            seen.append(self.switch(second))
                            self.assertEqual((self.files(), self.ran), (before, ran))
                        return self.run_it(words)
                    self.setup.run = run_in_between
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(switch.main([first], self.setup), 0)
                    self.assertEqual(seen, [(1, "arty-key-proxy: another arty-key-proxy or arty-own-account is running; wait for it to finish. Nothing was changed.\n")])

    def test_a_killed_run_leaves_no_lock(self):
        ready, tell = os.pipe()
        self.addCleanup(os.close, ready)
        child = os.fork()
        if child == 0:
            self.setup.run = lambda words: os.write(tell, b"x") and time.sleep(60)
            with contextlib.suppress(BaseException):
                self.switch("on")
            os._exit(0)
        os.close(tell)
        self.assertEqual(os.read(ready, 1), b"x")
        refused = self.switch("off")[0]
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
        self.assertEqual(refused, 1)
        self.assertEqual([self.switch("on")[0], self.switch("off")[0]], [0, 0])

    def test_it_shares_its_lock_and_the_marker_with_the_change_of_the_account(self):
        account, setup = loaded_account_script(), switch.Setup()
        self.assertEqual((setup.lock_file, setup.unfinished_account), (Path("/", account.LOCK), Path("/", account.UNFINISHED)))

    def test_status_doesn_t_wait_for_a_run(self):
        with switch.one_at_a_time(self.setup):
            self.assertEqual(self.switch("status")[0], 0)

    def test_no_other_account_can_hold_the_lock(self):
        self.addCleanup(os.umask, os.umask(0))
        self.switch("on")
        self.assertEqual(stat.S_IMODE(self.setup.lock_file.stat().st_mode), 0o600)


class Shipped(unittest.TestCase):
    def test_the_unit_has_its_own_account_and_gets_the_keys_from_systemd(self):
        unit = UNIT.read_text()
        for line in ("DynamicUser=yes", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "ProtectSystem=strict", "LimitCORE=0",
                     "LoadCredential=keys.env:/srv/ai/secrets/homelab.env", "LoadCredential=placeholders.env:/srv/ai/key-proxy/homelab.env"):
            self.assertIn(f"\n{line}\n", unit)
        self.assertNotIn("EnvironmentFile", unit)
        self.assertEqual(key_proxy.LISTEN_SOCKET, "/run/arty-key-proxy/requests.sock")
        self.assertIn("\nRuntimeDirectory=arty-key-proxy\n", unit)

    def test_a_deploy_ships_it_and_never_switches_it_on(self):
        script = DEPLOY.read_text()
        for part in (" hub/key_proxy.py hub/tool_account.py ", " bin/arty-key-proxy ", "deploy/hub/key_proxy.py deploy/hub/tool_account.py /srv/ai/hub/",
                     "systemctl try-restart arty-key-proxy\nsystemctl restart tool-hub"):
            self.assertIn(part, script)
        self.assertNotIn("enable arty-key-proxy", script)
        self.assertNotIn("arty-key-proxy on", script)

    def test_the_hub_unit_is_unchanged_for_an_install_that_does_not_switch_it_on(self):
        self.assertNotIn("KEY_PROXY", (ROOT / "services" / "tool-hub.service").read_text())


if __name__ == "__main__":
    unittest.main()
