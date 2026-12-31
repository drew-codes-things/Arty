import contextlib
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import brain  # noqa: E402
import remote_host  # noqa: E402

tearDownModule = isolated_state.clear
SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "arty-remote-access"
HOST = "arty.example.org"
OWNER_KEY = "6f1c9a47e02b8d35f7a1c4e96b0d2873a5e8f4b1"
APP_KEY = "sk-arty-0b7d42f8a96c13e5d7f20a8b4c6e91d3"
TUNNEL = "11111111-2222-3333-4444-555555555555"
TUNNEL_SECRET = "bWFkZS11cC10dW5uZWwtc2VjcmV0LTAxMjM0NTY3ODk="
VISITOR = "2606:4700:4700::1111"
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
KEYLESS_PROBES = {("GET", "/v1/remote-access-check"), ("POST", "/v1/remote-access-check"), ("PUT", "/v1/remote-access-check"),
                  ("DELETE", "/v1/remote-access-check"), ("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/models"),
                  ("GET", "/v1/tasks"), ("GET", "/v1/devices"), ("GET", "/v1/memory"), ("GET", "/v1/shares"), ("GET", "/v1/persona"),
                  ("GET", "/v1/outbound")}
ACCESS_LOGIN = {"Location": "https://team.cloudflareaccess.com/cdn-cgi/access/login"}
STUB_PROGRAM = """
import json, os, sys
from pathlib import Path

folder = Path(sys.argv[1])
arguments = sys.argv[2:]
with open(folder / "program.log", "a") as log:
    log.write(json.dumps(arguments) + "\\n")
plan = json.loads((folder / "plan.json").read_text())
if any(name.startswith("TUNNEL_") for name in os.environ):
    sys.exit("the environment steers the tunnel program")
for word, said in plan.get("fail", {}).items():
    if word in arguments:
        sys.exit(said)
if "login" in arguments:
    if plan.get("signs_in", True):
        (folder / "signed").mkdir(exist_ok=True)
        (folder / "signed" / "cert.pem").write_text("made up certificate")
elif "create" in arguments:
    target = Path(arguments[arguments.index("--credentials-file") + 1])
    target.write_text(json.dumps({"AccountTag": "x", "TunnelSecret": plan["secret"], "TunnelID": plan["tunnel"]}))
    print("Created tunnel")
elif "list" in arguments:
    print(json.dumps([{"id": plan["tunnel"], "name": "arty-brain"}] if plan.get("exists", True) else None))
elif "dns" in arguments:
    print(plan.get("routed", "INF Added CNAME %s which will route to this tunnel") % arguments[-1], file=sys.stderr)
"""
STUB_SYSTEMCTL = """
import json, os, shutil, sys, time
from pathlib import Path

folder = Path(sys.argv[1])
arguments = sys.argv[2:]
with open(folder / "service.log", "a") as log:
    log.write(json.dumps(arguments) + "\\n")
plan = json.loads((folder / "plan.json").read_text())
running, enabled = folder / "running", folder / "enabled"
word = arguments[0]
if word in plan.get("service_fails", []):
    sys.exit(1)
if word in plan.get("signals", {}):
    os.kill(os.getppid(), plan["signals"][word])
    time.sleep(0.3)
units, known = folder / "units", folder / "known-units"
if word == "daemon-reload":
    shutil.rmtree(known, ignore_errors=True)
    shutil.copytree(units, known)
if word == "restart":
    running.touch()
    with open(folder / "started.log", "a") as log:
        unit = (known / arguments[1]).read_text()
        log.write(json.dumps({"unit": unit, "enabled": enabled.exists()}) + "\\n")
elif word == "enable":
    enabled.touch()
elif word == "stop":
    running.unlink(missing_ok=True)
elif word == "disable":
    enabled.unlink(missing_ok=True)
elif word == "is-active":
    sys.exit(0 if running.exists() else 3)
elif word == "is-enabled":
    unit = units / arguments[-1]
    if not unit.exists():
        print("Failed to get unit file state", file=sys.stderr)
        sys.exit(4)
    state = "enabled" if enabled.exists() else "disabled" if "[Install]" in unit.read_text() else "static"
    if "--quiet" not in arguments:
        print(state)
    sys.exit(1 if state == "disabled" else 0)
"""


def load_command():
    with unittest.mock.patch.dict(os.environ, {"ARTY_BRAIN_DIR": str(SCRIPT.parents[1] / "brain")}):
        loader = importlib.machinery.SourceFileLoader("arty_remote_access", str(SCRIPT))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("arty_remote_access", loader))
        sys.modules["arty_remote_access"] = module
        with unittest.mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(module)
    return module


command = load_command()


class Killed(BaseException):
    pass


class PublicSide(BaseHTTPRequestHandler):
    def log_message(self, *arguments):
        pass

    def answer(self):
        status, headers, body = self.server.reply(self.command, self.path, dict(self.headers.items()))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = answer


class RemoteAccess(Server):
    def setUp(self):
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name)
        self.secrets = self.folder / "secrets"
        self.units = self.folder / "units"
        self.secrets.mkdir()
        self.units.mkdir()
        self.hosts_file = self.secrets / "remote-access.env"
        for owner, name, value in ((api_keys, "BRAIN_KEY", OWNER_KEY), (api_keys, "APP_KEY", APP_KEY), (brain, "BRAIN_KEY", OWNER_KEY),
                                   (brain, "APP_KEY", APP_KEY), (remote_host, "HOSTS_FILE", self.hosts_file)):
            self.replace(owner, name, value)
        self.save_keys(BRAIN_API_KEY=OWNER_KEY, ARTY_API_KEY=APP_KEY)
        self.plan()
        for name, source in (("program.py", STUB_PROGRAM), ("systemctl.py", STUB_SYSTEMCTL)):
            (self.folder / name).write_text(source)
        self.public = ThreadingHTTPServer(("127.0.0.1", 0), PublicSide)
        self.public.reply = self.through_the_tunnel
        threading.Thread(target=self.public.serve_forever, daemon=True).start()
        self.addCleanup(self.public.server_close)
        self.addCleanup(self.public.shutdown)
        steered = unittest.mock.patch.dict(os.environ, {"TUNNEL_TOKEN": "made-up", "TUNNEL_URL": "http://127.0.0.1:22"})
        steered.start()
        self.addCleanup(steered.stop)
        self.pauses = []
        self.setup = command.Setup(
            secrets_folder=self.secrets, units_folder=self.units, hosts_file=self.hosts_file,
            certificate_folders=(self.folder / "signed",), program=self.stub("program.py"), systemctl=self.stub("systemctl.py"),
            connect_publicly=lambda host: http.client.HTTPConnection(*self.public.server_address, timeout=10), pause=self.pauses.append)

    def stub(self, name: str) -> list[str]:
        return [sys.executable, str(self.folder / name), str(self.folder)]

    def replace(self, owner, name, value):
        replaced = unittest.mock.patch.object(owner, name, value)
        replaced.start()
        self.addCleanup(replaced.stop)

    def save_keys(self, **values):
        lines = [f"{name}={value}\n" for name, value in {"BRAIN_PORT": self.server.server_address[1], **values}.items()]
        (self.secrets / "brain.env").write_text("".join(lines))

    def plan(self, **changes):
        (self.folder / "plan.json").write_text(json.dumps({"tunnel": TUNNEL, "secret": TUNNEL_SECRET, **changes}))

    def through_the_tunnel(self, method, path, headers):
        if not (self.folder / "running").exists():
            return 530, {}, b""
        config = (self.secrets / "remote-access" / "config.yml").read_text()
        self.assertIn(f"hostname: {HOST}\n    service: http://127.0.0.1:{self.server.server_address[1]}\n", config)
        sent = {**headers, "Host": HOST, "Cf-Ray": "x-LHR", "Cf-Connecting-Ip": VISITOR, "X-Forwarded-For": VISITOR}
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            connection.request(method, path, headers=sent)
            answer = connection.getresponse()
            return answer.status, {}, answer.read()
        finally:
            connection.close()

    def run_it(self, *arguments) -> tuple[int, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said), unittest.mock.patch.object(command.signal, "signal"), \
                unittest.mock.patch.object(command.os, "umask"):
            code = command.main(list(arguments), self.setup)
        self.said = said.getvalue()
        for secret in (OWNER_KEY, APP_KEY, TUNNEL_SECRET):
            self.assertNotIn(secret, self.said)
            self.assertNotIn(secret, self.log("program") + self.log("service"))
        return code, self.said

    def run_with_real_signals(self, *arguments) -> tuple[int, str]:
        for number in STOP_SIGNALS:
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        self.addCleanup(os.umask, os.umask(0o022))
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            try:
                code = command.main(list(arguments), self.setup)
            except SystemExit as stopped:
                code = stopped.code
        return code, said.getvalue()

    def starts(self) -> list[dict]:
        return [json.loads(line) for line in self.log("started").splitlines()]

    def log(self, name: str) -> str:
        path = self.folder / f"{name}.log"
        return path.read_text() if path.exists() else ""

    def files(self) -> dict[str, str]:
        kept = (self.secrets, self.units)
        return {path.relative_to(self.folder).as_posix(): path.read_text() for top in kept for path in sorted(top.rglob("*"))
                if path.is_file() and path.name != "lock"}

    def assert_closed(self):
        self.assertFalse((self.folder / "running").exists())
        self.assertFalse((self.folder / "enabled").exists())
        self.assertEqual(sorted(set(self.files()) - {"secrets/brain.env", "secrets/remote-access/tunnel.json"}), [])

    def assert_refused(self, words: str, *arguments):
        code, said = self.run_it(*(arguments or (HOST,)))
        self.assertEqual(code, 1, said)
        self.assertIn(words, said)
        self.assert_closed()


class Opening(RemoteAccess):
    def test_one_command_opens_the_brain_and_only_the_brain(self):
        code, said = self.run_it(HOST)
        self.assertEqual(code, 0, said)
        self.assertIn(f"https://{HOST} answers, and the brain refuses a request without a key.", said)
        files = self.files()
        self.assertEqual(files["secrets/remote-access.env"], f"BRAIN_REMOTE_HOSTS={HOST}\n")
        config = files["secrets/remote-access/config.yml"]
        self.assertEqual(config.count("service:"), 2)
        self.assertTrue(config.endswith(f"    service: http://127.0.0.1:{self.server.server_address[1]}\n  - service: http_status:404\n"))
        self.assertIn('"run"', files["units/arty-remote-access.service"])
        self.assertTrue((self.folder / "running").exists() and (self.folder / "enabled").exists())
        self.assertNotIn("overwrite", self.log("program"))

    def test_running_it_again_changes_nothing(self):
        self.run_it(HOST)
        before, asked, told = self.files(), self.log("program"), self.log("service")
        code, said = self.run_it(HOST)
        self.assertEqual((code, self.files(), self.log("program")), (0, before, asked), said)
        self.assertIn("Nothing was changed.", said)
        self.assertEqual({json.loads(line)[0] for line in self.log("service")[len(told):].splitlines()}, {"is-active", "is-enabled"})

    @unittest.skipIf(os.name == "nt", "Windows has no owner-only file modes")
    def test_files_with_secrets_are_for_the_owner_only(self):
        self.run_it(HOST)
        for path in (*(self.secrets / "remote-access").iterdir(), self.hosts_file):
            if path.name != "lock":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
        self.assertEqual(stat.S_IMODE((self.secrets / "remote-access").stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.folder / "signed" / "cert.pem").stat().st_mode), 0o600)

    @unittest.skipIf(os.name == "nt", "Windows has no owner-only file modes")
    def test_a_brain_with_its_own_account_can_read_the_list_of_hosts_and_nothing_else(self):
        self.secrets.chmod(0o750)
        self.run_it(HOST)
        self.assertEqual(stat.S_IMODE(self.hosts_file.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE((self.secrets / "remote-access").stat().st_mode), 0o700)
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in (self.secrets / "remote-access").iterdir() if path.name != "lock"}, {0o600})

    def test_a_config_changed_by_hand_is_put_right(self):
        self.run_it(HOST)
        config = self.secrets / "remote-access" / "config.yml"
        right = config.read_text()
        config.write_text(right.replace("http_status:404", "http://192.0.2.1:22"))
        self.assertEqual(self.run_it("--check")[0], 1)
        self.assertIn("NO   the tunnel's config publishes the brain and nothing else", self.said)
        self.assertEqual(self.run_it(HOST)[0], 0)
        self.assertEqual(config.read_text(), right)

    def test_a_kept_tunnel_is_used_again(self):
        self.run_it(HOST)
        self.run_it("--undo")
        self.assertEqual(self.run_it(HOST)[0], 0)
        self.assertEqual(self.log("program").count('"create"'), 1)
        self.assertEqual(self.log("program").count('"login"'), 1)

    def test_a_tunnel_deleted_at_cloudflare_is_not_used(self):
        self.run_it(HOST)
        self.run_it("--undo")
        self.plan(exists=False)
        self.assert_refused("no longer at Cloudflare")

    def test_a_machine_without_systemd_says_how_to_start_it(self):
        self.setup.systemctl = []
        code, said = self.run_it(HOST)
        self.assertEqual(code, 0)
        self.assertIn("was not checked", said)
        self.assertEqual(list(self.units.iterdir()), [])
        self.assertEqual(self.run_it(HOST)[0], 0)
        self.assertEqual(self.run_it("--undo")[0], 0)
        self.assertIn("stop it now", self.said)
        self.assert_closed()

    def test_another_name_needs_an_undo_first(self):
        self.run_it(HOST)
        before = self.files()
        self.assertEqual(self.run_it("second.example.org")[0], 1)
        self.assertIn("--undo first", self.said)
        self.assertEqual(self.files(), before)

    def test_cloudflare_access_in_front_counts_as_refusing(self):
        for guarded in ((302, ACCESS_LOGIN, b""), (302, {**ACCESS_LOGIN, "Cf-Access-Domain": HOST}, b""),
                        (401, {"Cf-Access-Aud": "x"}, b""), (403, {"Cf-Access-Domain": HOST}, b"")):
            self.public.reply = lambda *request, answer=guarded: answer
            self.assertEqual(self.run_it(HOST)[0], 0, self.said)
            self.assertIn("Cloudflare Access refuses", self.said)
            self.run_it("--undo")

    def test_only_a_real_access_answer_counts_as_cloudflare_access(self):
        self.replace(command, "PUBLIC_TRIES", 1)
        marked = {"Cf-Access-Domain": HOST}
        for status, headers in ((200, marked), (404, marked), (302, marked), (302, {**marked, "Location": "https://example.org/"}),
                                (302, {"Location": "https://cloudflareaccess.com.example.org/"}), (302, {"Location": "https://[bad"}),
                                (302, {"Location": "https://notcloudflareaccess.com/"}),
                                (302, {"Location": "https://evil.example\\.cloudflareaccess.com/"}),
                                (302, {"Location": "https://evil.example\\@team.cloudflareaccess.com/"}),
                                (302, {"Location": "https://team.cloudflareaccess.com.example.org/"}),
                                (302, {"Location": "https://example.org/https://team.cloudflareaccess.com/"}), (200, ACCESS_LOGIN), (401, {}), (403, {})):
            self.public.reply = lambda *request, answer=(status, headers, b""): answer
            self.assert_refused("but not as your brain")

    def test_a_service_that_still_starts_at_boot_is_said_to_be_open(self):
        for state, starts in (("enabled", True), ("enabled-runtime", True), ("static", False), ("disabled", False), ("", False)):
            answer = subprocess.CompletedProcess([], 0, stdout=state + "\n", stderr="")
            with self.subTest(state), unittest.mock.patch.object(command, "asked_service", return_value=answer):
                self.assertEqual(command.starts_at_boot(None), starts)

    def test_a_service_that_stopped_but_starts_at_boot_is_not_called_closed(self):
        self.replace(command, "starts_at_boot", lambda setup: True)
        self.replace(command, "is_running", lambda setup: False)
        self.replace(command, "service_does", lambda setup, *words: True)
        with self.assertRaisesRegex(command.RemoteAccessError, "STILL OPEN"):
            command.close_service(unittest.mock.Mock(systemctl=["systemctl"]))

    def test_a_certificate_that_was_already_there_is_made_private(self):
        found = self.folder / "signed" / "cert.pem"
        found.parent.mkdir()
        found.write_text("made up certificate")
        found.chmod(0o644)
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        self.assertEqual(stat.S_IMODE(found.stat().st_mode), 0o600)
        self.assertNotIn('"login"', self.log("program"))

    def test_a_read_only_certificate_stays_read_only(self):
        found = self.folder / "signed" / "cert.pem"
        found.parent.mkdir()
        found.write_text("made up certificate")
        found.chmod(0o440)
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        self.assertEqual(stat.S_IMODE(found.stat().st_mode), 0o400)

    def test_files_made_by_the_tunnel_program_are_private_from_the_start(self):
        self.run_with_real_signals("--check")
        self.assertEqual(os.umask(0o022), 0o077)

    def test_modes_are_right_whatever_was_there_before(self):
        folder = self.secrets / "remote-access"
        folder.mkdir()
        folder.chmod(0o755)
        self.assertEqual(self.run_with_real_signals(HOST)[0], 0)
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.units / "arty-remote-access.service").stat().st_mode), 0o644)

    def test_nothing_runs_for_good_before_the_public_check(self):
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        trial, lasting = self.starts()
        self.assertIn("\nRestart=no\n", trial["unit"])
        self.assertRegex(trial["unit"], r"\nRuntimeMaxSec=[1-9][0-9]{1,2}\n")
        self.assertNotIn("[Install]", trial["unit"])
        self.assertNotIn("RuntimeMaxSec", lasting["unit"])
        self.assertIn("\nRestart=on-failure\n", lasting["unit"])
        self.assertEqual(lasting["unit"], self.files()["units/arty-remote-access.service"])
        self.assertEqual((trial["enabled"], lasting["enabled"]), (False, False))

    def test_opening_again_after_a_change_is_a_trial_too(self):
        self.run_it(HOST)
        (self.secrets / "remote-access" / "config.yml").write_text("changed")
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        self.assertEqual([("RuntimeMaxSec" in start["unit"], start["enabled"]) for start in self.starts()[2:]],
                         [(True, False), (False, False)])
        self.assertTrue((self.folder / "enabled").exists())

    def test_the_lasting_service_is_checked_from_outside_too(self):
        def leaks_once_it_lasts(method, path, headers):
            if len(self.starts()) == 2 and path == "/v1/tasks":
                return 200, {}, b"{}"
            return self.through_the_tunnel(method, path, headers)

        self.public.reply = leaks_once_it_lasts
        self.assert_refused("to a caller without a key")
        self.assertEqual(len(self.starts()), 2)

    def test_a_leak_on_trial_never_becomes_a_lasting_service(self):
        self.public.reply = lambda method, path, headers: (200, {}, b"{}") if path == "/v1/tasks" \
            else self.through_the_tunnel(method, path, headers)
        self.assert_refused("to a caller without a key")
        self.assertEqual(len(self.starts()), 1)

    def test_the_service_runs_without_root_and_gets_its_files_from_systemd(self):
        self.run_it(HOST)
        for start in self.starts():
            lines = start["unit"].splitlines()
            for wanted in ("DynamicUser=yes", "NoNewPrivileges=yes", "CapabilityBoundingSet=", "ProtectSystem=strict", "ProtectHome=yes",
                           "PrivateTmp=yes", "PrivateDevices=yes"):
                self.assertIn(wanted, lines)
            for name in ("config.yml", "tunnel.json"):
                self.assertIn(f"LoadCredential={name}:{self.secrets / 'remote-access' / name}", lines)
            started = next(line for line in lines if line.startswith("ExecStart="))
            self.assertTrue(started.endswith('"tunnel" "--config" "${CREDENTIALS_DIRECTORY}/config.yml" "--no-autoupdate" "run" '
                                             f'"--credentials-file" "${{CREDENTIALS_DIRECTORY}}/tunnel.json" "{TUNNEL}"'), started)
            self.assertNotIn(str(self.secrets), started)

    def test_odd_characters_in_a_path_mean_nothing_to_systemd(self):
        self.setup.program = ["/opt/a b", 'q"\\%h$HOME']
        self.setup.secrets_folder = Path("/srv/100% mine")
        unit = command.unit_text(self.setup, TUNNEL)
        self.assertIn('ExecStart="/opt/a b" "q\\"\\\\%%h$$HOME" "tunnel" ', unit)
        self.assertIn("LoadCredential=tunnel.json:/srv/100%% mine/remote-access/tunnel.json\n", unit)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_systemd_accepts_both_units(self):
        for is_trial in (True, False):
            unit = self.units / "arty-remote-access.service"
            unit.write_text(command.unit_text(self.setup, TUNNEL, is_trial=is_trial))
            done = subprocess.run(["systemd-analyze", "verify", "--man=no", str(unit)], capture_output=True, text=True, timeout=60)
            self.assertNotIn(unit.name, done.stderr)


class Refusing(RemoteAccess):
    def test_a_missing_program_is_never_downloaded(self):
        self.setup.program = []
        self.assert_refused("Get it from its maker, Cloudflare")
        self.assertFalse((self.secrets / "remote-access").exists())

    def test_no_key_a_weak_key_or_a_default_opens_nothing(self):
        for values, words in (
                ({}, "has no login"),
                ({"BRAIN_API_KEY": ""}, "has no login"),
                ({"BRAIN_API_KEY": '""'}, "has no login"),
                ({"ARTY_API_KEY": APP_KEY}, "has no login"),
                ({"BRAIN_API_KEY": "k"}, "too short"),
                ({"BRAIN_API_KEY": OWNER_KEY[:31]}, "too short"),
                ({"BRAIN_API_KEY": "change-me-" * 4}, "looks like an example"),
                ({"BRAIN_API_KEY": "a1" * 20}, "too easy to guess"),
                ({"BRAIN_API_KEY": "0123456789abcdef" * 3}, "too easy to guess"),
                ({"BRAIN_API_KEY": OWNER_KEY, "ARTY_API_KEY": "short"}, "ARTY_API_KEY"),
                ({"BRAIN_API_KEY": OWNER_KEY, "ROOM_API_KEY": "short"}, "ROOM_API_KEY"),
                ({"BRAIN_API_KEY": OWNER_KEY, "ALERT_TOKEN": "short"}, "ALERT_TOKEN")):
            with self.subTest(values=sorted(values), words=words):
                self.save_keys(**values)
                self.assert_refused(words)
        self.assertEqual(self.log("program"), "")

    def test_a_running_brain_with_a_default_key_is_refused_even_when_the_file_is_fine(self):
        self.replace(brain, "APP_KEY", "changeme")
        self.assert_refused("well-known default key")

    def test_a_running_brain_with_other_keys_than_the_file_is_refused(self):
        self.save_keys(BRAIN_API_KEY=OWNER_KEY[::-1])
        self.assert_refused("is not the brain with the saved keys")

    def test_a_running_brain_must_hold_every_saved_key(self):
        self.replace(api_keys, "APP_KEY", OWNER_KEY)
        self.replace(brain, "APP_KEY", OWNER_KEY)
        self.assert_refused("is not the brain with the saved keys")

    def test_every_probe_is_made_with_every_wrong_login_from_each_side(self):
        asked = []
        real = command.ask

        def noted(connection, method, path, headers):
            sides = ("public" if connection.port == self.public.server_address[1] else "local", "Cf-Ray" in headers,
                     "X-Forwarded-For" in headers, headers.get("Host"))
            asked.append((sides, headers.get("Authorization"), method, path))
            return real(connection, method, path, headers)

        with unittest.mock.patch.object(command, "ask", noted):
            self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        for side in (("local", False, False, None), ("local", False, True, None), ("local", True, True, HOST), ("public", False, False, None)):
            for login in (None, "Bearer ", "Bearer not-the-key"):
                probes = {(method, path) for sides, sent, method, path in asked if (sides, sent) == (side, login)}
                self.assertEqual(KEYLESS_PROBES - probes, set(), (side, login))

    def test_each_question_closes_its_connection(self):
        seen = []

        def noted(method, path, headers):
            seen.append(headers.get("Connection"))
            return 401, {}, b""

        self.public.reply = noted
        command.ask(self.setup.connect_publicly(HOST), "GET", "/", {})
        self.assertEqual(seen, ["close"])
        unanswered = unittest.mock.Mock()
        unanswered.getresponse.side_effect = TimeoutError
        with self.assertRaises(command.NoAnswer):
            command.ask(unanswered, "GET", "/", {})
        unanswered.close.assert_called_once_with()

    def test_a_credentials_file_without_a_real_tunnel_id_is_refused(self):
        kept = self.secrets / "remote-access" / "tunnel.json"
        kept.parent.mkdir()
        for text in ("", "[]", "{}", *(json.dumps({"TunnelID": bad}) for bad in ("", TUNNEL[:-1], f"{TUNNEL}0", f"{TUNNEL}\nx: y", "g" * 36))):
            kept.write_text(text)
            self.assert_refused("is not a tunnel's credentials file")
        self.assertEqual(self.log("program"), "")

    def test_another_tunnel_in_the_list_is_not_taken_for_this_one(self):
        self.run_it(HOST)
        self.run_it("--undo")
        self.plan(tunnel=TUNNEL.replace("1", "9"))
        self.assert_refused("no longer at Cloudflare")

    def test_something_else_on_the_port_is_never_published(self):
        self.public.reply = lambda *request: (200, {}, b'{"proofs": []}')
        self.save_keys(BRAIN_API_KEY=OWNER_KEY, BRAIN_PORT=self.public.server_address[1])
        self.assert_refused("is not the brain with the saved keys")

    def test_a_brain_that_lets_a_route_in_without_a_key_is_refused(self):
        real = brain.Handler.authorised
        for opened in ("/v1/tasks", "/v1/remote-access-check"):
            with unittest.mock.patch.object(brain.Handler, "authorised", lambda handler, path=opened: handler.path == path or real(handler)):
                self.assert_refused(f"{opened} with")
        self.assertEqual(self.log("program"), "")

    def test_a_brain_that_trusts_this_machine_is_refused(self):
        real = brain.Handler.authorised

        def trusts_a_tunnel(handler):
            return handler.headers.get("Cf-Connecting-Ip") == "127.0.0.1" or real(handler)

        with unittest.mock.patch.object(brain.Handler, "authorised", trusts_a_tunnel):
            self.assert_refused("to a caller without a key")
        self.assertNotIn('"dns"', self.log("program"))
        self.assertNotIn("restart", self.log("service"))

    def test_a_brain_that_does_not_check_the_host_is_refused(self):
        with unittest.mock.patch.object(remote_host, "is_from_an_unlisted_tunnel", lambda peer, headers: False):
            self.assert_refused("doesn't check which host")

    def test_a_brain_tied_to_another_address_or_a_bad_port_is_refused(self):
        self.save_keys(BRAIN_API_KEY=OWNER_KEY, BRAIN_HOST="192.0.2.13")
        self.assert_refused("ties the brain to one address")
        for port in ("0", "70000", "8081,22", "٣"):
            (self.secrets / "brain.env").write_text(f"BRAIN_API_KEY={OWNER_KEY}\nBRAIN_PORT={port}\n", encoding="utf-8")
            self.assert_refused("must be one port number")

    def test_only_one_whole_public_host_name_is_taken(self):
        for name in ("https://arty.example.org", "arty.example.org:8081", "arty.example.org/v1", "*.example.org", "192.0.2.0/24",
                     "192.0.2.13", "::1", "localhost", "arty", "arty.local", "arty.home.arpa", "a b.example.org", "arty..example.org",
                     "-arty.example.org", "$(id).example.org", "arty.example.org\nservice: x", "a" * 64 + ".example.org", "árty.example.org"):
            with self.subTest(name=name):
                self.assertEqual(self.run_it("--name=x", "--", name)[0], 1, self.said)
                self.assert_closed()
        longest = ".".join(["a" * 60] * 4 + ["bcdef.org"])
        self.assertEqual((len(longest), command.checked_host(longest)), (253, longest))
        with self.assertRaises(command.RemoteAccessError):
            command.checked_host(f"a{longest}")
        for name in ("-x", "a b", "", "x;id"):
            self.assertEqual(self.run_it(f"--name={name}", HOST)[0], 1)
        self.assertEqual(self.log("program"), "")

    def test_a_service_someone_else_made_is_left_alone(self):
        unit = self.units / "arty-remote-access.service"
        unit.write_text("theirs")
        self.assertEqual(self.run_it(HOST)[0], 1)
        self.assertEqual(self.run_it("--undo")[0], 0)
        self.assertEqual(unit.read_text(), "theirs")


class FailingHalfWay(RemoteAccess):
    def test_any_step_of_the_program_that_fails_leaves_nothing_open(self):
        for word in ("create", "validate", "dns"):
            self.plan(fail={word: f"it broke with token=abcDEF0123456789abcDEF0123456789 at {word}"})
            self.assert_refused("cloudflared failed while")
            self.assertNotIn("abcDEF0123456789", self.said)

    def test_a_sign_in_that_is_not_finished_opens_nothing(self):
        self.plan(signs_in=False)
        self.assert_refused("sign-in was not finished")

    def test_a_name_made_on_another_domain_is_not_accepted(self):
        self.plan(routed="INF Added CNAME %s.other.example which will route to this tunnel")
        self.assert_refused("for another domain")

    def test_a_service_that_does_not_start_leaves_nothing_open(self):
        for word in ("restart", "enable"):
            self.plan(service_fails=[word])
            self.assert_refused(f"systemctl {word}")

    def test_a_public_address_that_never_answers_is_closed_again(self):
        self.public.reply = lambda *request: (530, {}, b"")
        self.assert_refused("could not be checked: it answered 530")
        self.assertEqual(len(self.pauses), command.PUBLIC_TRIES - 1)

    def test_a_public_address_that_is_too_busy_is_asked_again(self):
        def busy(method, path, headers):
            return (429, {}, b"") if path == "/v1/tasks" else self.through_the_tunnel(method, path, headers)

        self.public.reply = busy
        self.assert_refused("could not be checked: it answered 429")
        self.assertEqual(len(self.pauses), command.PUBLIC_TRIES - 1)

    def test_a_second_signal_while_closing_does_not_leave_it_open(self):
        def leaks(method, path, headers):
            return (200, {}, b"{}") if path == "/v1/tasks" else self.through_the_tunnel(method, path, headers)

        def never_answers(*request):
            return 530, {}, b""

        for second in STOP_SIGNALS:
            self.plan(signals={"stop": second, "disable": second})
            self.public.reply = leaks
            with self.subTest(after="a leak", second=second):
                self.assertEqual(self.run_with_real_signals(HOST)[0], 1)
                self.assert_closed()
            self.public.reply = never_answers
            for first in STOP_SIGNALS:
                self.setup.pause = lambda seconds, number=first: (os.kill(os.getpid(), number), time.sleep(1))
                with self.subTest(first=first, second=second):
                    code, said = self.run_with_real_signals(HOST)
                    self.assertEqual(code, 128 + first)
                    self.assertIn("Nothing was left open.", said)
                    self.assert_closed()

    def test_a_signal_between_a_failure_and_the_closing_still_closes(self):
        real = command.ignore_signals
        for first, was_open in ((number, was_open) for number in STOP_SIGNALS for was_open in (False, True)):
            sent = []
            self.public.reply = self.through_the_tunnel
            if was_open:
                self.assertEqual(self.run_it(HOST)[0], 0, self.said)

            def just_before(number=first):
                if not sent:
                    sent.append(number)
                    os.kill(os.getpid(), number)
                real()

            self.public.reply = lambda method, path, headers: (200, {}, b"{}") if path == "/v1/tasks" \
                else self.through_the_tunnel(method, path, headers)
            with unittest.mock.patch.object(command, "ignore_signals", just_before):
                self.run_with_real_signals(HOST)
            self.assertEqual(sent, [first])
            self.assert_closed()

    def test_the_first_signal_is_the_last_one_listened_to(self):
        for number in STOP_SIGNALS:
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        for number in STOP_SIGNALS:
            for other in STOP_SIGNALS:
                signal.signal(other, command.stop_on_signal)
            with self.assertRaises((SystemExit, KeyboardInterrupt)):
                command.stop_on_signal(number, None)
            self.assertEqual({signal.getsignal(other) for other in STOP_SIGNALS}, {signal.SIG_IGN})

    def test_a_slow_public_address_is_waited_for(self):
        self.setup.pause = lambda seconds: setattr(self.public, "reply", self.through_the_tunnel)
        self.public.reply = lambda *request: (530, {}, b"")
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)

    def test_a_public_address_that_is_someone_elses_is_not_accepted(self):
        self.public.reply = lambda *request: (401, {}, b"")
        self.assert_refused("but not as your brain")

    def test_a_public_address_that_lets_a_request_in_is_closed_at_once(self):
        def leaks(method, path, headers):
            return (200, {}, b"{}") if path == "/v1/tasks" else self.through_the_tunnel(method, path, headers)

        self.public.reply = leaks
        self.assert_refused("to a caller without a key")
        self.assertEqual(self.pauses, [])

    def test_an_interrupt_at_any_file_leaves_nothing_open(self):
        real = command.write_whole
        for stop_at in ("state.json", "remote-access.env", "config.yml", "arty-remote-access.service"):
            for problem in (KeyboardInterrupt, SystemExit(143)):
                def interrupted(path, text, mode, name=stop_at, raised=problem):
                    real(path, text, mode)
                    if path.name == name:
                        raise raised

                with unittest.mock.patch.object(command, "write_whole", interrupted), contextlib.suppress(SystemExit):
                    self.assertEqual(self.run_it(HOST)[0], 130)
                self.assert_closed()

    def test_after_a_kill_nothing_is_open_and_undo_or_a_new_run_finishes_it(self):
        real = command.write_whole
        for stop_at in ("remote-access.env", "config.yml", "arty-remote-access.service"):
            for finish in ("--undo", HOST):
                def killed(path, text, mode, name=stop_at):
                    real(path, text, mode)
                    if path.name == name:
                        raise Killed

                with unittest.mock.patch.object(command, "write_whole", killed), \
                        unittest.mock.patch.object(command, "take_back"), contextlib.suppress(Killed):
                    self.run_it(HOST)
                self.assertFalse((self.folder / "running").exists() or (self.folder / "enabled").exists())
                self.assertEqual(self.run_it("--check")[0], 1)
                self.assertIn("was not finished", self.said)
                self.assertEqual(self.run_it(finish)[0], 0, self.said)
                self.run_it("--undo")
                self.assert_closed()

    def test_two_runs_at_once_do_not_clash(self):
        folder = self.secrets / "remote-access"
        with command.OneRun(folder):
            for arguments in ((HOST,), ("--undo",)):
                self.assertEqual(self.run_it(*arguments)[0], 1)
                self.assertIn("another arty-remote-access is running", self.said)
        self.assert_closed()
        self.assertEqual(self.log("program"), "")
        self.assertEqual(self.run_it(HOST)[0], 0)


class Undoing(RemoteAccess):
    def test_undo_takes_back_only_what_the_command_made(self):
        self.hosts_file.write_text("# kept by hand\nBRAIN_REMOTE_HOSTS=other.example.org\nSOMETHING_ELSE=left-alone\n")
        other_unit = self.units / "cloudflared.service"
        other_unit.write_text("theirs")
        before = self.files()
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        self.assertIn(f"BRAIN_REMOTE_HOSTS=other.example.org,{HOST}\n", self.hosts_file.read_text())
        self.assertEqual(self.run_it("--undo")[0], 0)
        after = self.files()
        self.assertIn(TUNNEL, after.pop("secrets/remote-access/tunnel.json"))
        self.assertEqual(after, before)
        self.assertFalse((self.folder / "running").exists() or (self.folder / "enabled").exists())
        self.assertTrue((self.folder / "signed" / "cert.pem").exists())

    def test_a_host_the_owner_listed_first_stays_listed(self):
        self.hosts_file.write_text(f"BRAIN_REMOTE_HOSTS={HOST}\n")
        self.run_it(HOST)
        self.run_it("--undo")
        self.assertEqual(self.hosts_file.read_text(), f"BRAIN_REMOTE_HOSTS={HOST}\n")

    def test_undo_with_nothing_set_up_changes_nothing(self):
        before = self.files()
        for _ in range(2):
            self.assertEqual(self.run_it("--undo")[0], 0)
            self.assertIn("Nothing was changed.", self.said)
        self.assertEqual(self.files(), before)

    def test_a_signal_during_an_undo_does_not_stop_it_half_way(self):
        for number in STOP_SIGNALS:
            self.plan()
            self.assertEqual(self.run_it(HOST)[0], 0, self.said)
            self.plan(signals={"stop": number, "disable": number})
            self.assertEqual(self.run_with_real_signals("--undo")[0], 0)
            self.assert_closed()

    def test_a_service_that_will_not_stop_is_said_loudly_and_kept_on_record(self):
        self.run_it(HOST)
        self.plan(service_fails=["stop"])
        self.assertEqual(self.run_it("--undo")[0], 1)
        self.assertIn("STILL OPEN", self.said)
        self.plan()
        self.assertEqual(self.run_it("--undo")[0], 0)
        self.assert_closed()


class Checking(RemoteAccess):
    def test_check_shows_the_state_and_changes_nothing(self):
        before = self.files()
        self.assertEqual(self.run_it("--check"), (1, "Remote access is not set up.\n"))
        self.assertEqual(self.files(), before)
        self.run_it(HOST)
        before = self.files()
        code, said = self.run_it("--check")
        self.assertEqual((code, "NO " in said, said.count("yes  ")), (0, False, 8), said)
        self.assertEqual(self.files(), before)
        (self.folder / "running").unlink()
        self.assertEqual(self.run_it("--check")[0], 1)
        self.assertIn("NO   the service is running", self.said)

    def test_a_key_that_became_weak_is_shown_and_the_next_run_closes_it(self):
        self.run_it(HOST)
        self.save_keys(BRAIN_API_KEY="short")
        self.assertEqual(self.run_it("--check")[0], 1)
        self.assertIn("too short", self.said)
        self.assertTrue((self.folder / "running").exists())
        self.assert_refused("too short")

    def test_it_never_says_it_is_closed_while_it_is_open(self):
        self.run_it(HOST)
        self.save_keys(BRAIN_API_KEY=OWNER_KEY[::-1])
        for arguments in ((HOST,), ("--check",)):
            self.assertEqual(self.run_it(*arguments)[0], 1)
            self.assertIn("is not the brain with the saved keys", self.said)
            self.assertNotIn("not published", self.said)
            self.assertNotIn("Nothing was left open", self.said)
            self.assertTrue((self.folder / "running").exists())
        self.run_it(HOST)
        self.assertIn(f"Remote access for {HOST} was not closed.", self.said)

    def test_without_a_service_manager_a_failed_run_names_a_tunnel_started_by_hand(self):
        self.setup.systemctl = []
        self.save_keys(BRAIN_API_KEY="short")
        self.assertEqual(self.run_it(HOST)[0], 1)
        self.assertNotIn("Nothing was left open", self.said)
        self.assertIn("by hand, stop it now", self.said)

    def test_opening_again_checks_both_sides_again(self):
        self.run_it(HOST)
        with unittest.mock.patch.object(remote_host, "is_from_an_unlisted_tunnel", lambda peer, headers: False):
            self.assert_refused("doesn't check which host")
        self.assertEqual(self.run_it(HOST)[0], 0, self.said)
        self.public.reply = lambda method, path, headers: (200, {}, b"{}") if path == "/v1/tasks" \
            else self.through_the_tunnel(method, path, headers)
        self.assert_refused("to a caller without a key")

    def test_a_service_that_does_not_start_at_boot_is_shown_and_put_right(self):
        self.run_it(HOST)
        (self.folder / "enabled").unlink()
        self.assertEqual(self.run_it("--check")[0], 1)
        self.assertIn("NO   the service starts when this machine starts", self.said)
        self.assertEqual(self.run_it(HOST)[0], 0)
        self.assertTrue((self.folder / "enabled").exists())

    def test_an_outage_does_not_close_what_was_open(self):
        self.run_it(HOST)
        before = self.files()
        self.public.reply = lambda *request: (530, {}, b"")
        self.assertEqual(self.run_it(HOST)[0], 1)
        self.assertEqual(self.files(), before)
        self.assertTrue((self.folder / "running").exists())


class CommandLine(unittest.TestCase):
    def test_deploy_ships_it(self):
        self.assertIn(" bin/arty-remote-access ", (SCRIPT.parents[1] / "deploy.sh").read_text(encoding="utf-8"))

    def test_the_page_names_every_route_that_works_without_a_key(self):
        page = (SCRIPT.parents[1] / "docs" / "cloudflare.md").read_text(encoding="utf-8")
        told = page.split("**Cloudflare Access is not set up by this command.**")[1].split("## Setup")[0]
        for route in ("/health", "/v1/identity", "/v1/device/start", "/v1/device/token", "/v1/device/approver", "/link/phone/", "/hooks/alert",
                      "/hooks/notify", "/hooks/tasks/", "/ios/", "/start", "/authorise", "/artybox/", "/shared/", "/arty-files/"):
            self.assertIn(f"`{route}`", told)

    def test_it_starts_and_wants_exactly_one_thing_to_do(self):
        environment = {**os.environ, "ARTY_BRAIN_DIR": str(SCRIPT.parents[1] / "brain")}
        for arguments, code in ((["--help"], 0), ([], 2), (["--check", "--undo"], 2), ([HOST, "--undo"], 2)):
            done = subprocess.run([sys.executable, str(SCRIPT), *arguments], capture_output=True, text=True, env=environment, timeout=60)
            self.assertEqual(done.returncode, code, done.stderr)


if __name__ == "__main__":
    unittest.main()
