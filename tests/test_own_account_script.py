import ast
import contextlib
import errno
import fcntl
import http.server
import importlib.machinery
import importlib.util
import json
import logging
import os
import py_compile
import re
import shutil
import signal
import sqlite3
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "arty-own-account"
SECRET = "sk-made-up-0123456789abcdef"
SECRET_THAT_LOOKS_LIKE_A_MODEL = "sk-0123456789ab-cdef01234567"
ROOT_IDS, ARTY_IDS, DOCS_IDS = (0, 0), (990, 991), (992, 993)
SETTINGS = "srv/ai/brain/brain.json"
MARKER = "var/backups/arty-own-account/now/unfinished"
UNITS = ("brain.service", "tool-hub.service", "docs-library.service", "docs-library-refresh.service", "arty-backup.service")
SOCKET = "arty-homelab-tools.socket"
LOCK = "run/arty-account-and-keys.lock"
RUNNING = ("brain.service", "tool-hub.service", "docs-library.service", "arty-backup.timer", "docs-library-refresh.timer")
SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "$STUBS/log"
verb=$1; shift
if [ -e "$STUBS/fails-$verb" ]; then echo "made-up refusal" >&2; exit 1; fi
for last in "$@"; do unit=$last; done
units="$ARTY_OWN_ACCOUNT_ROOT/etc/systemd/system"
is_gated() {
  [ -e "$ARTY_OWN_ACCOUNT_ROOT/var/backups/arty-own-account/now/unfinished" ] || return 1
  asserted=$(cat "$units/$1.d"/*.conf 2>/dev/null | sed -n 's/^AssertPathExists=//p' | tail -n 1)
  [ "$asserted" = "!/var/backups/arty-own-account/now/unfinished" ]
}
case "$verb" in
  is-active) if [ -e "$STUBS/active/$unit" ]; then echo active; else echo inactive; exit 3; fi ;;
  start) if [ -e "$STUBS/start-fails-$unit" ]; then echo "made-up refusal" >&2; exit 1; fi
    for unit in "$@"; do
    if is_gated "$unit"; then echo "Assertion failed on job for $unit." >&2; exit 1; fi
    if [ -n "$ON_START_AS_ROOT" ] && [ "$unit" = brain.service ] && ! grep -qs "^User=arty$" "$units/$unit.d/90-own-account.conf"; then sh -c "$ON_START_AS_ROOT"; fi
    if [ -e "$STUBS/falls-over-$unit" ] && [ -e "$ARTY_OWN_ACCOUNT_ROOT/etc/systemd/system/$unit.d/90-own-account.conf" ]; then continue; fi
    touch "$STUBS/active/$unit"
  done ;;
  list-units) for path in "$STUBS/active/arty-homelab-tools@"*; do if [ -e "$path" ]; then echo "${path##*/} loaded active running made up"; fi; done ;;
  kill) if [ -e "$STUBS/ends-only-by-force-$unit" ]; then rm "$STUBS/active/$unit"; fi ;;
  stop) if [ -e "$STUBS/stop-fails-$unit" ]; then echo "made-up refusal" >&2; exit 1; fi
    if [ -e "$STUBS/ends-only-by-force-$unit" ]; then exit 1; fi
    for unit in "$@"; do rm -f "$STUBS/active/$unit"; done
    if [ -e "$STUBS/on-stop" ]; then . "$STUBS/on-stop"; rm "$STUBS/on-stop"; fi ;;
  show) if [ "$2" = ControlGroup ]; then
      shift 2
      for unit in "$@"; do echo "ControlGroup=$(cat "$STUBS/control-group-of-$unit" 2>/dev/null)"; done
      exit 0
    fi
    if [ -e "$STUBS/still-root-$unit" ]; then exit 0; fi
    sed -n 's/^User=//p' "$ARTY_OWN_ACCOUNT_ROOT/etc/systemd/system/$unit.d/90-own-account.conf" 2>/dev/null; true ;;
esac
"""
USERADD = """#!/bin/sh
echo "useradd $*" >> "$STUBS/log"
for name in "$@"; do :; done
case "$name" in arty) ids=990:991 ;; *) ids=992:993 ;; esac
echo "$name:x:$ids::/nonexistent:/usr/sbin/nologin" >> "$STUBS/passwd"
"""
USERDEL = """#!/bin/sh
echo "userdel $*" >> "$STUBS/log"
grep -v "^$1:" "$STUBS/passwd" > "$STUBS/passwd.new"
mv "$STUBS/passwd.new" "$STUBS/passwd"
"""
GETENT = """#!/bin/sh
if [ -e "$STUBS/getent-fails" ]; then exit 3; fi
grep "^$2:" "$STUBS/passwd" || exit 2
"""
SYNC = """#!/bin/sh
echo "sync $*" >> "$STUBS/log"
"""
STUB_COMMANDS = {"systemctl": SYSTEMCTL, "sync": SYNC, "useradd": USERADD, "userdel": USERDEL, "getent": GETENT}


def loaded():
    loader = importlib.machinery.SourceFileLoader("arty_own_account", str(SCRIPT))
    spec = importlib.util.spec_from_loader("arty_own_account", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["arty_own_account"] = module
    loader.exec_module(module)
    return module


class Answers(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server.owner
        unit = "brain.service" if self.server is server.brain else "tool-hub.service"
        is_up = (server.stubs / "active" / unit).exists() and not (server.is_converted() and server.breaks_when_converted)
        if self.path == "/health":
            status = 200 if is_up and server.may_answer() else 503
        elif self.headers.get("Authorization") != f"Bearer {SECRET}":
            status = 401
        else:
            status = 200 if is_up and self.path.split("/")[1] not in server.lost_tools() else 404
        self.send_response(status)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Server:
    def __init__(self, folder: Path):
        self.root, self.stubs = folder / "server", folder / "stubs"
        self.breaks_when_converted = False
        self.tools_lost_when_converted = ()
        self.good_answers_when_converted = None
        self.brain, self.hub = self.listener(), self.listener()
        self.make_stubs()
        self.make_tree()

    def listener(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        server.owner = self
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def close(self):
        for server in (self.brain, self.hub):
            server.shutdown()
            server.server_close()

    def is_converted(self) -> bool:
        return (self.root / "etc/systemd/system/brain.service.d/90-own-account.conf").exists()

    def may_answer(self) -> bool:
        if self.good_answers_when_converted is None or not self.is_converted():
            return True
        self.good_answers_when_converted -= 1
        return self.good_answers_when_converted >= 0

    def lost_tools(self):
        return self.tools_lost_when_converted if self.is_converted() else ()

    def make_stubs(self):
        (self.stubs / "active").mkdir(parents=True)
        (self.stubs / "bin").mkdir()
        (self.stubs / "processes").mkdir()
        (self.stubs / "control-groups").mkdir()
        (self.stubs / "passwd").write_text("root:x:0:0:root:/root:/bin/bash\n")
        (self.stubs / "log").write_text("")
        for unit in RUNNING:
            (self.stubs / "active" / unit).touch()
        for name, body in STUB_COMMANDS.items():
            path = self.stubs / "bin" / name
            path.write_text(body)
            path.chmod(0o755)

    def write(self, name: str, text: str, mode: int = 0o644) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def make_tree(self):
        for unit in (*UNITS, SOCKET):
            text = (ROOT / "services" / unit).read_text().replace("--port 8000", f"--port {self.hub.server_port}")
            self.write(f"etc/systemd/system/{unit}", text)
            self.write(f"usr/local/share/arty/own-account/{unit}.conf", (ROOT / "services/own-account" / f"{unit}.conf").read_text())
        self.write("srv/ai/brain/brain.py", "code")
        for name in ("engine_key.py", "web_host.py", "settings.py", "secret_scrub.py"):
            self.write(f"srv/ai/brain/{name}", (ROOT / "brain" / name).read_text())
        self.write("srv/ai/brain/brain.json", json.dumps({"model": "main", "jobs": {}}))
        self.write("srv/ai/brain/state/arty.db", "rows")
        self.write("srv/ai/brain/state/fail-cases/one.json", "{}", 0o600)
        self.write("srv/ai/brain/files/picture.png", "bytes")
        self.write("srv/ai/hub/tool_hub.py", "code")
        self.write("srv/ai/mcp/tool-hub.json", (ROOT / "mcp" / "tool-hub.json").read_text())
        self.write("srv/ai/mcp/workspace_key", SECRET, 0o600)
        self.write("srv/ai/memory/memory.json", "{}")
        self.write("srv/ai/docs-library/docs.db", "rows")
        self.write("srv/ai/backups/arty-backup-1.tar.gz.enc", "sealed", 0o600)
        self.write("srv/ai/secrets/brain.env", f"BRAIN_API_KEY={SECRET}\nBRAIN_PORT={self.brain.server_port}\n", 0o600)
        self.write("srv/ai/secrets/mcpo.env", f"MCPO_API_KEY={SECRET}\n", 0o600)
        self.write("srv/ai/secrets/mail.env", f"MAIL_PASSWORD={SECRET}\n", 0o600)
        self.write("srv/ai/secrets/online-models.json", json.dumps({"key": SECRET}), 0o600)
        (self.root / "srv/ai/secrets").chmod(0o700)
        (self.root / "run/lock").mkdir(parents=True)

    def environment(self) -> dict:
        return {**os.environ, "PATH": f"{self.stubs / 'bin'}:{os.environ['PATH']}", "STUBS": str(self.stubs),
                "ARTY_OWN_ACCOUNT_ROOT": str(self.root), "ARTY_OWN_ACCOUNT_SECONDS": "2"}

    def log(self) -> str:
        return (self.stubs / "log").read_text()

    def accounts(self) -> list[str]:
        return [line.split(":")[0] for line in (self.stubs / "passwd").read_text().splitlines()]

    def running(self) -> list[str]:
        return sorted(path.name for path in (self.stubs / "active").iterdir())


class Owners:
    def __init__(self):
        self.table = {}

    def of(self, details: os.stat_result) -> tuple[int, int]:
        return self.table.get((details.st_dev, details.st_ino), ROOT_IDS)

    def give(self, descriptor: int, uid: int, gid: int) -> None:
        details = os.fstat(descriptor)
        self.table[details.st_dev, details.st_ino] = (uid, gid)

    def with_new_files_from_root(self, make):
        def made(path, *arguments, **options):
            is_new = "dir_fd" not in options and not os.path.lexists(path)
            done = make(path, *arguments, **options)
            if is_new:
                details = os.lstat(path)
                self.table.pop((details.st_dev, details.st_ino), None)
            return done
        return made


@pytest.fixture
def server(tmp_path):
    earlier = os.umask(0o022)
    made = Server(tmp_path)
    yield made
    made.close()
    os.umask(earlier)


@pytest.fixture
def convert(server, monkeypatch, capfd):
    for name, value in server.environment().items():
        monkeypatch.setenv(name, value)
    module, owners = loaded(), Owners()
    monkeypatch.setattr(module, "owner_of", owners.of)
    monkeypatch.setattr(module.os, "fchown", owners.give)
    for name in ("open", "mkdir"):
        monkeypatch.setattr(module.os, name, owners.with_new_files_from_root(getattr(os, name)))
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(module, "SECONDS_BETWEEN_LOOKS", 0.02)
    monkeypatch.setattr(module, "LOCK_SECONDS", 0.3)
    monkeypatch.setattr(module, "SECONDS_TO_END", 0.5)
    monkeypatch.setattr(module, "PROCESSES", server.stubs / "processes")
    monkeypatch.setattr(module, "CONTROL_GROUPS", server.stubs / "control-groups")

    def run(*arguments: str) -> tuple[int, str]:
        module.layout.cache_clear()
        status = module.main(list(arguments))
        shown = capfd.readouterr()
        return status, shown.out + shown.err

    run.module, run.owners = module, owners
    return run


def picture_of(server: Server, owners: Owners) -> dict:
    found = {}
    for path in sorted(server.root.rglob("*")):
        name = str(path.relative_to(server.root))
        if name.startswith(("var/backups", "run/lock")) or name in ("var", LOCK):
            continue
        details = path.lstat()
        kept = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        mode = None if path.is_symlink() else stat.S_IMODE(details.st_mode)
        found[name] = (mode, owners.of(details) if not path.is_symlink() else None, kept)
    return found


def owner_and_mode(server: Server, owners: Owners, name: str) -> tuple:
    details = (server.root / name).lstat()
    return owners.of(details), stat.S_IMODE(details.st_mode)


def test_without_apply_nothing_changes_and_the_plan_is_shown(server, convert):
    before = picture_of(server, convert.owners)
    status, shown = convert()
    assert status == 0
    assert picture_of(server, convert.owners) == before
    assert server.accounts() == ["root"]
    assert not [line for line in server.log().splitlines() if line.split()[1] not in ("is-active", "show")]
    assert not (server.root / "var/backups/arty-own-account").exists()
    for said in ("nothing was changed", "arty-docs", "srv/ai/brain/state", "srv/ai/secrets", "brain.service.d/90-own-account.conf", "--apply"):
        assert said in shown


def test_apply_gives_the_account_its_own_folders_and_nothing_else(server, convert):
    before = picture_of(server, convert.owners)
    status, shown = convert("--apply")
    assert status == 0, shown
    own = {name: owner_and_mode(server, convert.owners, f"srv/ai/{name}") for name in (
        "brain/state", "brain/state/arty.db", "brain/state/fail-cases/one.json", "brain/files/picture.png", "brain/shares",
        "brain/live-settings", "brain/live-settings/brain.json", "memory/memory.json", "mcp/ssh-control", "secrets/brain/online-models.json")}
    assert own == {name: (ARTY_IDS, 0o700 if (server.root / "srv/ai" / name).is_dir() else 0o600) for name in own}
    assert owner_and_mode(server, convert.owners, "srv/ai/secrets") == ((0, 991), 0o2750)
    assert owner_and_mode(server, convert.owners, "srv/ai/secrets/mail.env") == ((0, 991), 0o640)
    assert owner_and_mode(server, convert.owners, "srv/ai/mcp/workspace_key") == ((0, 991), 0o640)
    assert owner_and_mode(server, convert.owners, "srv/ai/docs-library/docs.db") == (DOCS_IDS, 0o644)
    assert os.readlink(server.root / "srv/ai/brain/brain.json") == "live-settings/brain.json"
    after = picture_of(server, convert.owners)
    for untouched in ("srv/ai", "srv/ai/brain", "srv/ai/brain/brain.py", "srv/ai/hub/tool_hub.py", "srv/ai/mcp", "srv/ai/mcp/tool-hub.json",
                      "srv/ai/backups", "srv/ai/backups/arty-backup-1.tar.gz.enc", "etc/systemd/system/brain.service"):
        assert after[untouched] == before[untouched], untouched
    assert server.running() == sorted(RUNNING)


def test_private_folders_a_deploy_replaces_get_the_mode_a_deploy_gives_them(server, convert):
    server.write("srv/ai/artybox/characters/one.vrm", "bytes", 0o600)
    for name in ("srv/ai/artybox", "srv/ai/artybox/characters"):
        (server.root / name).chmod(0o700)
    assert convert("--apply")[0] == 0
    for name in ("srv/ai/artybox", "srv/ai/artybox/characters"):
        assert owner_and_mode(server, convert.owners, name) == ((0, 991), 0o750), name
    assert owner_and_mode(server, convert.owners, "srv/ai/artybox/characters/one.vrm") == ((0, 991), 0o640)


def test_a_strict_umask_in_the_shell_does_not_close_the_unit_folders(server, convert):
    os.umask(0o077)
    assert convert("--apply")[0] == 0
    assert stat.S_IMODE((server.root / "etc/systemd/system/brain.service.d").stat().st_mode) == 0o755


def test_the_accounts_have_no_login_and_no_home(server, convert):
    convert("--apply")
    made = [line for line in server.log().splitlines() if line.startswith("useradd")]
    assert len(made) == 2
    for line in made:
        assert "--system" in line and "--no-create-home" in line and "--shell /usr/sbin/nologin" in line and "--home-dir /nonexistent" in line


def test_the_brain_is_stopped_before_and_started_after_the_change(server, convert):
    convert("--apply")
    lines = iter(server.log().splitlines())
    for start in ("systemctl daemon-reload", "systemctl stop arty-backup.timer", "systemctl stop brain.service", "useradd", "systemctl daemon-reload",
                  "systemctl start tool-hub.service", "systemctl start brain.service", "systemctl start arty-backup.timer"):
        assert any(line.startswith(start) for line in lines), start


def test_a_second_run_changes_nothing_and_leaves_the_services_alone(server, convert):
    convert("--apply")
    before, log = picture_of(server, convert.owners), len(server.log().splitlines())
    status, shown = convert("--apply")
    assert status == 0
    assert "already" in shown
    assert picture_of(server, convert.owners) == before
    assert not [line for line in server.log().splitlines()[log:] if line.split()[1] not in ("is-active", "show")]


def test_files_that_come_and_go_while_the_brain_stops_are_no_problem(server, convert):
    state = server.root / "srv/ai/brain/state"
    server.write("srv/ai/brain/state/arty.db-wal", "pages")
    for timer in ("arty-backup.timer", "docs-library-refresh.timer"):
        (server.stubs / "active" / timer).unlink()
    (server.stubs / "on-stop").write_text(f'rm "{state}/arty.db-wal"; echo "{{}}" > "{state}/last-words.json"\n')
    status, shown = convert("--apply")
    assert status == 0, shown
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/last-words.json") == (ARTY_IDS, 0o600)


def test_a_problem_that_shows_up_once_the_brain_has_stopped_changes_nothing(server, convert, tmp_path):
    for timer in ("arty-backup.timer", "docs-library-refresh.timer"):
        (server.stubs / "active" / timer).unlink()
    (server.stubs / "on-stop").write_text(f'ln "{server.root}/srv/ai/brain/state/arty.db" "{tmp_path}/second-name"\n')
    before = picture_of(server, convert.owners)
    status, shown = convert("--apply")
    assert status == 1
    assert "second name outside" in shown
    assert picture_of(server, convert.owners) == before
    assert server.running() == ["brain.service", "docs-library.service", "tool-hub.service"]


def test_a_brain_that_does_not_come_up_gets_everything_put_back(server, convert):
    before = picture_of(server, convert.owners)
    server.breaks_when_converted = True
    status, shown = convert("--apply")
    assert status == 1
    assert "put back" in shown
    assert picture_of(server, convert.owners) == before
    assert server.accounts() == ["root"]
    assert server.running() == sorted(RUNNING)


def test_a_tool_server_that_no_longer_answers_counts_as_a_failed_check(server, convert):
    before = picture_of(server, convert.owners)
    server.tools_lost_when_converted = ("workspace",)
    status, shown = convert("--apply")
    assert status == 1
    assert "workspace" in shown
    assert picture_of(server, convert.owners) == before


def test_a_docs_library_that_falls_over_counts_as_a_failed_check(server, convert):
    before = picture_of(server, convert.owners)
    (server.stubs / "falls-over-docs-library.service").touch()
    status, shown = convert("--apply")
    assert status == 1
    assert "docs-library.service is not running" in shown
    assert picture_of(server, convert.owners) == before
    assert server.running() == sorted(RUNNING)


def test_undo_gives_back_later_files_when_the_accounts_were_there_before(server, convert):
    with (server.stubs / "passwd").open("a") as handle:
        handle.write("arty:x:990:991::/nonexistent:/usr/sbin/nologin\narty-docs:x:992:993::/nonexistent:/usr/sbin/nologin\n")
    convert("--apply")
    new = server.write("srv/ai/memory/later.json", "{}", 0o600)
    convert.owners.table[new.stat().st_dev, new.stat().st_ino] = ARTY_IDS
    assert convert("--undo")[0] == 0
    assert owner_and_mode(server, convert.owners, "srv/ai/memory/later.json") == (ROOT_IDS, 0o600)
    assert server.accounts() == ["root", "arty", "arty-docs"]


def test_a_service_that_will_not_start_gets_everything_put_back(server, convert):
    before = picture_of(server, convert.owners)
    real = convert.module.start_services

    def fails_once(record):
        convert.module.start_services = real
        raise convert.module.Failed("brain.service did not start")

    convert.module.start_services = fails_once
    status, _ = convert("--apply")
    assert status == 1
    assert picture_of(server, convert.owners) == before


@pytest.mark.parametrize("step", ["make_accounts", "make_folders", "move_files", "change_owners", "link_settings", "install_drop_ins"])
def test_a_stop_at_any_step_gets_everything_put_back(server, convert, monkeypatch, step):
    before = picture_of(server, convert.owners)
    real = getattr(convert.module, step)

    def then_stops(*arguments):
        real(*arguments)
        signal.raise_signal(signal.SIGTERM)

    monkeypatch.setattr(convert.module, step, then_stops)
    status, shown = convert("--apply")
    assert status == 1, shown
    assert picture_of(server, convert.owners) == before
    assert server.accounts() == ["root"]
    assert server.running() == sorted(RUNNING)


def test_a_run_that_was_killed_is_put_back_before_the_next_one_starts(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)
    with monkeypatch.context() as killed:
        killed.setattr(convert.module, "report_going_back", lambda record: False)
        server.breaks_when_converted = True
        convert("--apply")
    server.breaks_when_converted = False
    assert picture_of(server, convert.owners) != before
    status, shown = convert("--apply")
    assert status == 0, shown
    assert "unfinished" in shown
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def set_aside(server: Server, name: str) -> Path:
    path = server.root / name
    found = [folder for folder in path.parent.glob("*.set-aside-*") if folder.name.startswith(f"{path.name}.set-aside-")]
    assert len(found) == 1, found
    return found[0]


def test_undo_goes_back_and_keeps_what_was_written_since(server, convert):
    before = picture_of(server, convert.owners)
    convert("--apply")
    settings = server.root / "srv/ai/brain/live-settings/brain.json"
    settings.write_text(json.dumps({"model": "picked-later", "api_key": SECRET, "jobs": {"quiet": True}}))
    made_by(server, convert.owners, "srv/ai/brain/state/later.json", ARTY_IDS)
    status, shown = convert("--undo")
    assert status == 0, shown
    aside = set_aside(server, "srv/ai/brain/live-settings")
    assert json.loads((aside / "brain.json").read_text())["model"] == "picked-later"
    assert owner_and_mode(server, convert.owners, str(aside.relative_to(server.root))) == (ROOT_IDS, 0o700)
    assert "model differs: root has 'main', the account had 'picked-later'" in shown
    assert "api_key differs: root has nothing, the account had a value that is not shown" in shown and SECRET not in shown
    shutil.rmtree(aside)
    after = picture_of(server, convert.owners)
    assert after.pop("srv/ai/brain/state/later.json") == (0o600, ROOT_IDS, b"{}")
    assert after == before
    assert server.accounts() == ["root"]


def test_links_are_never_followed(server, convert, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("not the brain's")
    (server.root / "srv/ai/brain/state/link").symlink_to(outside)
    (server.root / "srv/ai/brain/files/link.txt").symlink_to(outside / "private.txt")
    modes = [stat.S_IMODE(path.stat().st_mode) for path in (outside, outside / "private.txt")]
    status, shown = convert("--apply")
    assert status == 0
    assert "2 links" in shown
    assert [stat.S_IMODE(path.stat().st_mode) for path in (outside, outside / "private.txt")] == modes
    assert not {(path.stat().st_dev, path.stat().st_ino) for path in (outside, outside / "private.txt")} & set(convert.owners.table)


def refused(server: Server, convert, said: str) -> None:
    before = picture_of(server, convert.owners)
    status, shown = convert("--apply")
    assert status == 1
    assert said in shown, shown
    assert SECRET not in shown
    assert picture_of(server, convert.owners) == before
    assert server.running() == sorted(RUNNING)
    assert server.accounts() == ["root"] or "login" in said


def test_a_file_that_is_also_somewhere_else_stops_it(server, convert, tmp_path):
    os.link(server.root / "srv/ai/brain/state/arty.db", tmp_path / "second-name")
    refused(server, convert, "second name outside")


def test_a_folder_that_is_a_link_stops_it(server, convert, tmp_path):
    shutil.move(server.root / "srv/ai/memory", tmp_path / "memory")
    (server.root / "srv/ai/memory").symlink_to(tmp_path / "memory")
    refused(server, convert, "srv/ai/memory is a link")


def test_a_person_with_the_same_name_stops_it(server, convert):
    with (server.stubs / "passwd").open("a") as handle:
        handle.write("arty:x:1000:1000::/home/arty:/bin/bash\n")
    refused(server, convert, "arty is an account someone can login with")


def test_a_path_setting_outside_the_folders_stops_it_without_showing_the_value(server, convert):
    with (server.root / "srv/ai/secrets/brain.env").open("a") as handle:
        handle.write("OUTBOUND_LOG=/var/log/elsewhere/outbound.log\n")
    refused(server, convert, "OUTBOUND_LOG")


@pytest.mark.parametrize(("file", "unit"), [("brain.env", "brain.service"), ("engine.env", "tool-hub.service")])
def test_an_engine_on_another_machine_without_a_key_stops_it(server, convert, file, unit):
    path = server.root / "srv/ai/secrets" / file
    path.write_text(f"{path.read_text() if path.exists() else ''}ARTY_ENGINE_URL=https://engine.example.org\n")
    refused(server, convert, f"{unit} would not start again: the engine address in ARTY_ENGINE_URL is on another machine and ARTY_ENGINE_KEY is not set")
    assert is_untouched(server)


def test_a_key_the_brain_would_refuse_stops_it_and_is_never_shown(server, convert):
    server.write("srv/ai/secrets/engine.env", f"ARTY_ENGINE_URL=https://engine.example.org\nARTY_ENGINE_KEY={SECRET} spaced\n", 0o600)
    refused(server, convert, "ARTY_ENGINE_KEY must be 16 to 512 plain characters")


@pytest.mark.parametrize("settings", ["ARTY_ENGINE_URL=http://127.0.0.1:11438\n", f'ARTY_ENGINE_URL="https://engine.example.org"\nARTY_ENGINE_KEY={SECRET}\n'])
def test_an_engine_here_or_with_a_key_is_no_problem(server, convert, settings):
    server.write("srv/ai/secrets/engine.env", settings, 0o600)
    status, shown = convert()
    assert status == 0 and "PROBLEM" not in shown, shown


def test_a_gpu_lock_in_roots_home_stops_it(server, convert):
    (server.root / "srv/ai/brain/brain.json").write_text(json.dumps({"jobs": {"gpu_lock": "/root/gpu-lock"}}))
    refused(server, convert, "jobs.gpu_lock")


def test_code_the_account_could_not_read_stops_it(server, convert):
    (server.root / "srv/ai/hub").chmod(0o700)
    refused(server, convert, "srv/ai/hub")


def opened_to_everyone(folder: Path) -> list[str]:
    return [str(path.relative_to(folder)) for path in sorted(folder.rglob("*")) if not path.is_symlink() and path.stat().st_mode & 0o007]


def test_closed_code_gets_one_exact_step_that_opens_no_secret(server, convert):
    server.write("opt/ai-hub/bin/python", "program", 0o755)
    server.write("srv/ai/brain/own-apps.json", "{}", 0o600)
    for name in ("srv/ai", "srv/ai/brain", "srv/ai/mcp", "opt/ai-hub"):
        (server.root / name).chmod(0o700)
    before = opened_to_everyone(server.root / "srv/ai")
    shown = convert("--apply")[1]
    problem = next(line for line in shown.splitlines() if "PROBLEM" in line and "chmod" in line)
    step = problem[problem.index("chmod"):]
    assert step == ("chmod -R o+rX /opt/ai-hub && chmod o+x /srv/ai /srv/ai/mcp && chmod o+rx /srv/ai/brain && chmod o+r /srv/ai/brain/own-apps.json")
    subprocess.run(["sh", "-ec", step.replace(" /", f" {server.root}/")], check=True, timeout=10)
    assert set(opened_to_everyone(server.root / "srv/ai")) - set(before) == {"brain", "mcp", "brain/own-apps.json"}
    status, shown = convert("--apply")
    assert status == 0, shown


def test_a_converted_server_with_a_broken_brain_can_be_put_right(server, convert):
    convert("--apply")
    server.write("srv/ai/brain/state/arty.db", "restored", 0o600)
    lost = server.root / "srv/ai/brain/state/arty.db"
    convert.owners.table[lost.stat().st_dev, lost.stat().st_ino] = ROOT_IDS
    for unit in ("brain.service", "tool-hub.service"):
        (server.stubs / "active" / unit).unlink()
    status, shown = convert("--apply")
    assert status == 0, shown
    assert "converted before" in shown
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/arty.db") == (ARTY_IDS, 0o600)
    assert server.running() == sorted(RUNNING)


def test_a_brain_that_is_not_healthy_now_is_not_converted(server, convert):
    (server.stubs / "active" / "brain.service").unlink()
    status, shown = convert("--apply")
    assert status == 1
    assert "not healthy" in shown
    assert not server.is_converted()


def test_a_running_backup_is_left_to_finish(server, convert):
    (server.stubs / "active" / "arty-backup.service").touch()
    status, shown = convert("--apply")
    assert status == 1
    assert "arty-backup.service is running" in shown
    assert not server.is_converted()
    assert "arty-backup.timer" in server.running()


def test_two_runs_at_once_are_refused(server, convert):
    with (server.root / LOCK).open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        status, shown = convert("--apply")
    assert status == 1
    assert "another run" in shown
    assert not server.is_converted()


@pytest.mark.parametrize("way", ["--apply", "--undo"])
def test_the_settings_are_not_moved_while_another_program_changes_them(server, convert, way):
    if way == "--undo":
        convert("--apply")
    handle = os.open(server.root / "srv/ai/brain", os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        with pytest.raises(convert.module.Failed, match="another program is changing the settings file"), convert.module.nobody_changes_the_settings():
            pass
        status, shown = convert(way)
    finally:
        os.close(handle)
    assert status == 1
    assert "another program is changing the settings file" in shown


def test_it_must_be_root(server, convert, monkeypatch):
    monkeypatch.setattr(convert.module.os, "geteuid", lambda: 1000)
    status, shown = convert("--apply")
    assert status == 1
    assert "root" in shown


NAMES_THAT_COULD_BE_SECRET = ("cookie", "authorization", "password")


def test_undo_hides_a_secret_in_the_name_and_in_the_value_of_a_setting(server, convert):
    convert("--apply")
    long_name = f"{'word ' * 20}{SECRET}"
    change_settings(server, tools={SECRET: {"on": True}}, coding_model=SECRET_THAT_LOOKS_LIKE_A_MODEL, **{long_name: 1}, **dict.fromkeys(NAMES_THAT_COULD_BE_SECRET, 1))
    status, shown = convert("--undo")
    assert status == 0, shown
    written = (server.root / "var/backups/arty-own-account/log").read_text()
    for said in (shown, written):
        assert "sk-" not in said
        assert "  tools.[hidden] differs: root has nothing" in said and "coding_model differs: root has nothing, the account had '[hidden]'" in said
        assert all(f"  {name} differs: root has nothing, the account had a value that is not shown" in said for name in NAMES_THAT_COULD_BE_SECRET)


@pytest.mark.parametrize("argument", [None, "--apply"])
def test_a_secret_in_the_name_of_a_file_is_hidden(server, convert, argument):
    os.mkfifo(server.root / f"srv/ai/brain/state/{SECRET}")
    os.link(server.root / "srv/ai/brain/state/arty.db", server.root / f"srv/ai/brain/state/{SECRET}.db")
    shown = convert(*filter(None, [argument]))[1]
    assert SECRET not in shown and "srv/ai/brain/state/[hidden] is not a file" in shown and "PROBLEM: srv/ai/brain/state/[hidden]" in shown


def test_a_secret_cut_off_in_the_words_of_a_failed_command_is_hidden(server, convert):
    stub = server.stubs / "bin/useradd"
    stub.write_text(f"#!/bin/sh\necho '{'word ' * 57}{SECRET}' >&2\nexit 1\n")
    status, shown = convert("--apply")
    assert status == 1 and "useradd" in shown and "sk-" not in shown


def test_a_secret_among_the_arguments_is_hidden(convert, capfd):
    with pytest.raises(SystemExit):
        convert.module.main([SECRET])
    assert capfd.readouterr().err.endswith("unrecognized arguments: [hidden]\n")


@pytest.mark.parametrize("content", [None, "raise RuntimeError('half written')"])
def test_nothing_is_shown_unchecked_when_the_scrubber_can_not_be_used(server, convert, content):
    convert("--apply")
    change_settings(server, **{SECRET: 1})
    scrubber = server.root / "srv/ai/brain/secret_scrub.py"
    scrubber.unlink() if content is None else scrubber.write_text(content)
    convert.module.scrubber.cache_clear()
    status, shown = convert("--undo")
    assert status == 0
    assert set(shown.splitlines()) == {convert.module.HIDDEN_LINE}


def test_no_run_prints_or_records_a_secret(server, convert):
    shown = convert()[1] + convert("--apply")[1] + convert("--undo")[1]
    server.breaks_when_converted = True
    shown += convert("--apply")[1]
    assert SECRET not in shown + server.log()
    records = list((server.root / "var/backups/arty-own-account").rglob("*"))
    assert records
    assert not [path for path in records if path.is_file() and SECRET in path.read_text()]
    assert {stat.S_IMODE(path.stat().st_mode) & 0o077 for path in records} == {0}


class Killed(BaseException):
    pass


def is_untouched(server: Server) -> bool:
    return not [line for line in server.log().splitlines() if line.split()[1] not in ("is-active", "show")]


def put_an_older_drop_in(server: Server) -> None:
    server.write("etc/systemd/system/tool-hub.service.d/90-own-account.conf", "[Service]\nUser=older\n")


def test_a_disk_that_is_nearly_full_is_refused_before_anything_is_stopped(server, convert, monkeypatch):
    before, real = picture_of(server, convert.owners), os.statvfs

    def nearly_full(path):
        disk = real(path)
        return os.statvfs_result((disk.f_bsize, disk.f_frsize, disk.f_blocks, 3, 3, *tuple(disk)[5:]))

    monkeypatch.setattr(convert.module.os, "statvfs", nearly_full)
    status, shown = convert("--apply")
    assert status == 1
    assert "too little room" in shown
    assert is_untouched(server) and picture_of(server, convert.owners) == before


def test_a_record_that_can_not_be_reserved_is_refused_before_anything_is_stopped(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)

    def full(*arguments):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(convert.module.os, "posix_fallocate", full)
    status, shown = convert("--apply")
    assert status == 1
    assert "nothing was changed" in shown and "No space left" in shown
    assert is_untouched(server) and picture_of(server, convert.owners) == before
    assert [path.name for path in (server.root / "var/backups/arty-own-account").iterdir()] == ["log"]


def test_a_marker_that_can_not_be_taken_away_never_keeps_the_services_down(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)

    def fails(folder):
        raise OSError(errno.EIO, "Input/output error")

    with monkeypatch.context() as broken:
        broken.setattr(convert.module, "mark_finished", fails)
        status, shown = convert("--apply")
    assert status == 1
    assert "Input/output error" in shown
    assert server.running() == sorted(RUNNING)
    assert picture_of(server, convert.owners) == before
    assert convert("--undo")[0] == 0
    assert "nothing to undo" in convert("--undo")[1]


def test_units_that_can_not_be_changed_back_keep_the_files_their_account_needs(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)
    convert("--apply")
    converted = picture_of(server, convert.owners)

    def refuses(record):
        raise OSError(errno.EROFS, "Read-only file system")

    with monkeypatch.context() as broken:
        broken.setattr(convert.module, "take_out_drop_ins", refuses)
        status, shown = convert("--undo")
    assert status == 1
    assert "Read-only file system" in shown
    assert picture_of(server, convert.owners) == converted
    assert server.running() == []
    assert "stay stopped" in shown and "--apply" in shown
    assert convert("--undo")[0] == 0
    assert server.running() == sorted(RUNNING)
    assert picture_of(server, convert.owners) == before


@pytest.mark.parametrize("argument", ["--undo", "--apply"])
def test_an_undo_that_was_killed_before_the_restart_is_finished_by_the_next_run(server, convert, monkeypatch, argument):
    before = picture_of(server, convert.owners)
    convert("--apply")

    def killed(unit):
        raise Killed

    with monkeypatch.context() as patched:
        patched.setattr(convert.module, "start", killed)
        with pytest.raises(Killed):
            convert("--undo")
    assert server.running() == []
    status, shown = convert(argument)
    assert status == 0, shown
    assert server.running() == sorted(RUNNING)
    if argument == "--undo":
        assert picture_of(server, convert.owners) == before


def test_an_account_that_can_not_be_looked_up_leaves_root_stopped_and_one_run_away(server, convert, monkeypatch):
    before, real = picture_of(server, convert.owners), convert.module.make_folders

    def with_a_broken_lookup(plan):
        (server.stubs / "getent-fails").touch()
        real(plan)

    monkeypatch.setattr(convert.module, "make_folders", with_a_broken_lookup)
    status, shown = convert("--apply")
    assert status == 1
    assert "can't be looked up" in shown and "TypeError" not in shown
    assert server.running() == []
    (server.stubs / "getent-fails").unlink()
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before
    assert server.accounts() == ["root"]


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT])
def test_a_signal_while_putting_back_changes_nothing_about_the_end(server, convert, monkeypatch, sent):
    before, real = picture_of(server, convert.owners), convert.module.take_out_folders

    def with_a_signal(record):
        signal.raise_signal(sent)
        real(record)

    server.breaks_when_converted = True
    monkeypatch.setattr(convert.module, "STEPS_BACK", tuple(with_a_signal if step is real else step for step in convert.module.STEPS_BACK))
    status, shown = convert("--apply")
    assert status == 1
    assert "everything was put back" in shown
    assert picture_of(server, convert.owners) == before
    assert server.running() == sorted(RUNNING)


def test_a_command_that_is_still_at_work_keeps_the_next_run_out(server, convert):
    left_behind = server.stubs / "left-behind"
    (server.stubs / "on-stop").write_text(f'sleep 60 < /dev/null > /dev/null 2>&1 &\necho $! > "{left_behind}"\n')
    assert convert("--apply")[0] == 0
    process = int(left_behind.read_text())
    try:
        status, shown = convert("--undo")
        assert status == 1
        assert "another run of this script is busy" in shown and server.is_converted()
    finally:
        os.kill(process, signal.SIGKILL)
    assert convert("--undo")[0] == 0


def test_a_renamed_record_is_flushed_before_anything_else_happens(server, convert, monkeypatch):
    events, sync, rename, run = [], os.fsync, os.replace, subprocess.run

    def synced(descriptor):
        events.append(os.readlink(f"/proc/self/fd/{descriptor}"))
        sync(descriptor)

    def renamed(source, target):
        rename(source, target)
        if Path(target).name == "record.json":
            events.append(("renamed", str(Path(target).parent)))

    def ran(words, **options):
        events.append(words)
        return run(words, **options)

    monkeypatch.setattr(convert.module.os, "fsync", synced)
    monkeypatch.setattr(convert.module.os, "replace", renamed)
    monkeypatch.setattr(convert.module.subprocess, "run", ran)
    assert convert("--apply")[0] == 0
    renames = [number for number, event in enumerate(events) if event[0] == "renamed"]
    assert len(renames) == 3
    assert all(events[number + 1] == events[number][1] for number in renames)


@pytest.mark.parametrize("written", [b"", b"done", b"\0" * 8])
def test_a_marker_counts_as_unfinished_whatever_is_in_it(server, convert, written):
    before = picture_of(server, convert.owners)
    convert("--apply")
    (server.root / MARKER).write_bytes(written)
    status, shown = convert()
    assert status == 1
    assert "an earlier run is unfinished" in shown and "--undo" in shown and "--apply" in shown
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGINT])
def test_a_stop_while_waiting_for_a_healthy_brain_puts_everything_back(server, convert, monkeypatch, sent):
    before, real = picture_of(server, convert.owners), convert.module.what_is_wrong

    def with_a_stop(record, account):
        if account:
            signal.raise_signal(sent)
        return real(record, account)

    monkeypatch.setattr(convert.module, "what_is_wrong", with_a_stop)
    status, shown = convert("--apply")
    assert status == 1
    assert f"stopped by {sent.name}" in shown and "everything was put back as it was" in shown
    assert picture_of(server, convert.owners) == before


def test_a_hangup_does_not_stop_the_work(server, convert, monkeypatch):
    real = convert.module.make_folders

    def with_a_hangup(plan):
        signal.raise_signal(signal.SIGHUP)
        real(plan)

    monkeypatch.setattr(convert.module, "make_folders", with_a_hangup)
    status, shown = convert("--apply")
    assert status == 0, shown
    assert server.is_converted()


def test_output_nobody_reads_is_given_up_after_a_moment(convert, monkeypatch):
    monkeypatch.setattr(convert.module, "OUTPUT_SECONDS", 0.2)
    reading, writing = os.pipe()
    os.set_blocking(writing, False)
    with contextlib.suppress(BlockingIOError):
        while os.write(writing, b"x" * 4096):
            pass
    os.set_blocking(writing, True)
    monkeypatch.setattr(convert.module, "STDOUT", writing)
    terminal = convert.module.Terminal()
    started = time.monotonic()
    for number in range(50):
        terminal.emit(logging.LogRecord("name", logging.INFO, "file", 1, "line %s", (number,), None))
    assert time.monotonic() - started < 2
    os.close(reading)


def test_what_happened_is_in_a_file_only_root_can_read(server, convert):
    server.breaks_when_converted = True
    shown = convert("--apply")[1]
    written = server.root / "var/backups/arty-own-account/log"
    assert stat.S_IMODE(written.stat().st_mode) == 0o600
    text = written.read_text()
    for line in shown.splitlines():
        assert line in text
    for said in ("change: make_accounts", "back: give_owners_back", "the change did not work out", "ended with 1"):
        assert said in text


def test_a_name_with_control_characters_can_not_write_to_the_terminal(server, convert):
    os.mkfifo(server.root / "srv/ai/brain/state/\x1b[2Jpipe\nPROBLEM")
    shown = convert()[1]
    assert "\x1b" not in shown and "\\x1b[2Jpipe\\nPROBLEM" in shown


@pytest.mark.parametrize("unit", ["brain.service", "tool-hub.service", "docs-library.service"])
def test_a_service_that_refuses_to_start_is_never_hidden(server, convert, unit):
    before = picture_of(server, convert.owners)
    convert("--apply")
    (server.stubs / f"start-fails-{unit}").touch()
    status, shown = convert("--undo")
    assert status == 1
    assert f"start {unit} ended with 1: made-up refusal" in shown
    assert set(RUNNING) - set(server.running()) == {unit}
    (server.stubs / f"start-fails-{unit}").unlink()
    assert convert("--undo")[0] == 0
    assert server.running() == sorted(RUNNING)
    assert picture_of(server, convert.owners) == before


@pytest.mark.parametrize("unit", ["brain.service", "tool-hub.service"])
def test_a_service_that_still_runs_as_root_counts_as_a_failed_check(server, convert, unit):
    before = picture_of(server, convert.owners)
    (server.stubs / f"still-root-{unit}").touch()
    status, shown = convert("--apply")
    assert status == 1
    assert f"{unit} does not run as arty" in shown
    assert picture_of(server, convert.owners) == before


def test_one_good_look_is_not_enough(server, convert):
    before = picture_of(server, convert.owners)
    server.good_answers_when_converted = 1
    status, shown = convert("--apply")
    assert status == 1
    assert "/health does not answer" in shown
    assert picture_of(server, convert.owners) == before


def test_an_older_drop_in_comes_back(server, convert):
    put_an_older_drop_in(server)
    before = picture_of(server, convert.owners)
    server.breaks_when_converted = True
    assert convert("--apply")[0] == 1
    assert picture_of(server, convert.owners) == before
    server.breaks_when_converted = False
    assert convert("--apply")[0] == 0
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def test_the_record_is_on_the_disk_before_anything_is_stopped(server, convert, monkeypatch):
    synced, seen, real, run = set(), [], os.fsync, subprocess.run

    def noted(descriptor):
        real(descriptor)
        details = os.fstat(descriptor)
        synced.add((details.st_dev, details.st_ino))

    def looked_at(words, **options):
        if words[:2] in (("systemctl", "stop"), ("useradd", "--system")):
            records = server.root / "var/backups/arty-own-account"
            seen.append({path.name for path in (records, *records.glob("*/*"), *records.glob("*")) if (path.stat().st_dev, path.stat().st_ino) in synced})
        return run(words, **options)

    monkeypatch.setattr(convert.module.os, "fsync", noted)
    monkeypatch.setattr(convert.module.subprocess, "run", looked_at)
    assert convert("--apply")[0] == 0
    assert len(seen) == 4
    assert all({"arty-own-account", "record.json", "unfinished"} <= names for names in seen)


def test_a_file_swapped_for_a_link_at_the_last_moment_is_not_followed(server, convert, monkeypatch, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("not the brain's")
    outside.chmod(0o644)
    real = convert.module.move_files

    def with_a_swap(plan):
        real(plan)
        (server.root / "srv/ai/brain/state/arty.db").unlink()
        (server.root / "srv/ai/brain/state/arty.db").symlink_to(outside)

    monkeypatch.setattr(convert.module, "move_files", with_a_swap)
    status, _ = convert("--apply")
    assert status == 1
    assert stat.S_IMODE(outside.stat().st_mode) == 0o644
    assert (outside.stat().st_dev, outside.stat().st_ino) not in convert.owners.table
    assert server.running() == sorted(RUNNING)


def planted_package(server: Server, owners: Owners, folder: str, mark: Path) -> None:
    made_by(server, owners, f"{folder}/__init__.py", ARTY_IDS, text=f"from pathlib import Path\nPath({str(mark)!r}).touch()\n")


def test_the_key_of_a_tunnel_stays_roots_and_the_brain_reads_the_names_it_may_be_asked_for(server, convert):
    tunnel = [server.write(f"srv/ai/secrets/remote-access/{name}", SECRET, 0o600) for name in ("tunnel.json", "state.json", "config.yml")]
    tunnel[0].parent.chmod(0o700)
    server.write("srv/ai/secrets/remote-access.env", "BRAIN_REMOTE_HOSTS=home.example.org\n", 0o600)
    before = picture_of(server, convert.owners)
    status, shown = convert("--apply")
    assert status == 0, shown
    assert owner_and_mode(server, convert.owners, "srv/ai/secrets/remote-access") == (ROOT_IDS, 0o700)
    assert {(convert.owners.of(path.stat()), stat.S_IMODE(path.stat().st_mode)) for path in tunnel} == {(ROOT_IDS, 0o600)}
    assert owner_and_mode(server, convert.owners, "srv/ai/secrets/remote-access.env") == ((0, ARTY_IDS[1]), 0o640)
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def test_root_never_runs_code_the_account_left_beside_the_brains_code(server, convert, tmp_path):
    server.write("srv/ai/secrets/engine.env", "ARTY_ENGINE_URL=http://127.0.0.1:11438\n", 0o600)
    assert convert("--apply")[0] == 0
    mark, code = tmp_path / "ran", server.root / "srv/ai/brain"
    for tree in convert.module.TREES:
        if tree.user == "arty":
            planted_package(server, convert.owners, tree.path, mark)
    convert("--apply")
    assert not mark.exists()
    convert("--undo")
    subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import engine_key", str(code)], check=True)
    assert not mark.exists()


ENGINE_SETTINGS = "ARTY_ENGINE_URL=http://127.0.0.1:11438\n"
CODE_ROOT_RUNS = ("secret_scrub", "engine_key", "web_host", "settings")


def code_that_leaves(mark: Path) -> str:
    return f"from pathlib import Path\nPath({str(mark)!r}).touch()\n"


def test_root_never_runs_a_cache_planted_beside_the_brains_code(server, convert, tmp_path):
    server.write("srv/ai/secrets/engine.env", ENGINE_SETTINGS, 0o600)
    source, mark, code = tmp_path / "planted.py", tmp_path / "ran", server.root / "srv/ai/brain"
    source.write_text(code_that_leaves(mark))
    for name in CODE_ROOT_RUNS:
        planted = importlib.util.cache_from_source(str(code / f"{name}.py"))
        py_compile.compile(str(source), planted, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    for arguments in ((), ("--apply",), ("--undo",)):
        status, shown = convert(*arguments)
        assert status == 0 and convert.module.HIDDEN_LINE not in shown, shown
    assert not mark.exists()


@pytest.mark.parametrize("name", ["srv/ai/brain/secret_scrub.py", "srv/ai/brain", "srv/ai", "srv"])
@pytest.mark.parametrize(("ids", "bits"), [(ARTY_IDS, 0), (ROOT_IDS, 0o020), (ROOT_IDS, 0o002)])
def test_the_scrubber_is_not_run_when_someone_else_can_change_it(server, convert, tmp_path, name, ids, bits):
    mark, path = tmp_path / "ran", server.root / name
    server.write("srv/ai/brain/secret_scrub.py", code_that_leaves(mark))
    path.chmod(stat.S_IMODE(path.stat().st_mode) | bits)
    details = path.stat()
    convert.owners.table[details.st_dev, details.st_ino] = ids
    assert set(convert()[1].splitlines()) == {convert.module.HIDDEN_LINE}
    assert not mark.exists()


@pytest.mark.parametrize("linked", ["srv/ai/brain/secret_scrub.py", "srv/ai/brain"])
def test_the_scrubber_is_not_run_through_a_link(server, convert, tmp_path, linked):
    mark = tmp_path / "ran"
    server.write("srv/ai/brain/secret_scrub.py", code_that_leaves(mark))
    os.rename(server.root / linked, tmp_path / "moved")
    (server.root / linked).symlink_to(tmp_path / "moved")
    assert set(convert()[1].splitlines()) == {convert.module.HIDDEN_LINE}
    assert not mark.exists()


@pytest.mark.parametrize("name", ["engine_key.py", "settings.py"])
def test_the_engine_check_is_not_run_from_code_someone_else_can_change(server, convert, tmp_path, name):
    server.write("srv/ai/secrets/engine.env", ENGINE_SETTINGS, 0o600)
    mark = tmp_path / "ran"
    made_by(server, convert.owners, f"srv/ai/brain/{name}", ARTY_IDS, 0o644, code_that_leaves(mark))
    status, shown = convert()
    assert status == 1
    assert f"PROBLEM: /srv/ai/brain/{name} is a link or can be changed by someone who is not root" in shown
    assert not mark.exists()


def test_without_engine_settings_no_engine_code_is_looked_at(server, convert):
    made_by(server, convert.owners, "srv/ai/brain/engine_key.py", ARTY_IDS, 0o644, "raise SystemExit")
    status, shown = convert()
    assert status == 0, shown


def test_the_script_takes_no_code_from_the_folder_or_the_environment_it_is_started_in(tmp_path):
    mark = tmp_path / "ran"
    (tmp_path / "argparse.py").write_text(code_that_leaves(mark))
    done = subprocess.run([str(SCRIPT), "--help"], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(tmp_path)}, capture_output=True, text=True,
                          timeout=30)
    assert done.returncode == 0 and "--undo" in done.stdout, done.stderr
    assert not mark.exists() and not list(tmp_path.rglob("__pycache__"))


def imported_names(folder: Path) -> set[str]:
    found = set()
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                found |= {name.name.split(".")[0] for name in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module.split(".")[0])
    return found


@pytest.mark.parametrize("folder", ["brain", "hub", "mcp", "doclib"])
def test_no_folder_the_account_may_write_has_the_name_of_something_the_code_imports(folder):
    beside_the_code = {Path(tree.path).name for tree in loaded().TREES if Path(tree.path).parent == Path("srv/ai") / folder and tree.user != "root"}
    assert not beside_the_code & (imported_names(ROOT / folder) | {path.stem for path in (ROOT / folder).glob("*.py")})


def made_by(server: Server, owners: Owners, name: str, ids: tuple[int, int], mode: int = 0o600, text: str = "{}") -> Path:
    path = server.write(name, text, mode)
    owners.table[path.stat().st_dev, path.stat().st_ino] = ids
    return path


def test_undo_gives_back_the_key_the_brain_made_and_sets_the_online_models_it_made_aside(server, convert):
    (server.root / "srv/ai/secrets/online-models.json").unlink()
    convert("--apply")
    for name in ("online-models.json", "recall-left-out.key"):
        made_by(server, convert.owners, f"srv/ai/secrets/brain/{name}", ARTY_IDS, text="later")
    status, shown = convert("--undo")
    assert status == 0, shown
    assert (server.root / "srv/ai/secrets/recall-left-out.key").read_text() == "later"
    assert owner_and_mode(server, convert.owners, "srv/ai/secrets/recall-left-out.key") == (ROOT_IDS, 0o600)
    assert not (server.root / "srv/ai/secrets/online-models.json").exists()
    assert (set_aside(server, "srv/ai/secrets/brain") / "online-models.json").read_text() == "later"
    assert "online-models.json" in shown
    assert not (server.root / "srv/ai/secrets/brain").exists()


KEPT_APART = ("srv/ai/brain/live-settings", "srv/ai/secrets/brain")


def undone(server: Server, convert, monkeypatch, way: str, act) -> tuple[int, str]:
    if way == "undo":
        assert convert("--apply")[0] == 0
        act()
        return convert("--undo")
    real = convert.module.wait_until_healthy

    def unhealthy(record, account):
        if account:
            act()
            raise convert.module.Failed("made-up fault")
        real(record, account)

    with monkeypatch.context() as patched:
        patched.setattr(convert.module, "wait_until_healthy", unhealthy)
        return convert("--apply")


@pytest.mark.parametrize("way", ["undo", "failed apply"])
def test_undo_moves_only_the_key_it_knows_and_names_the_rest(server, convert, monkeypatch, way):
    before = {path.name for folder in KEPT_APART for path in (server.root / folder).parent.iterdir()}
    planted = {f"{KEPT_APART[0]}/json.py": "raise SystemExit", f"{KEPT_APART[0]}/brain.json.tmp": "{}", f"{KEPT_APART[0]}/deeper/os.py": "raise SystemExit",
               f"{KEPT_APART[0]}/brain.json.before-deploy": "earlier",
               f"{KEPT_APART[1]}/engine.env": "LD_PRELOAD=/srv/ai/brain/state/evil.so", f"{KEPT_APART[1]}/brain.env": "BRAIN_HOST=0.0.0.0"}

    def act():
        for name, text in planted.items():
            made_by(server, convert.owners, name, ARTY_IDS, text=text)

    status, shown = undone(server, convert, monkeypatch, way, act)
    assert status == (0 if way == "undo" else 1), shown
    assert "everything was put back as it was" in shown
    asides = {folder: set_aside(server, folder) for folder in KEPT_APART}
    after = {path.name for folder in KEPT_APART for path in (server.root / folder).parent.iterdir()}
    assert after - before == {aside.name for aside in asides.values()}
    assert "LD_PRELOAD" not in (server.root / "srv/ai/secrets/brain.env").read_text()
    for name, text in planted.items():
        folder = next(folder for folder in KEPT_APART if name.startswith(folder))
        assert (asides[folder] / Path(name).relative_to(folder)).read_text() == text
    for name in ("json.py", "brain.json.tmp", "deeper", "engine.env", "brain.env", "brain.json.before-deploy"):
        assert name in shown


def test_undo_sets_a_giant_key_aside(server, convert):
    convert("--apply")
    made_by(server, convert.owners, convert.module.RECALL_KEY_MOVED, ARTY_IDS)
    os.truncate(server.root / convert.module.RECALL_KEY_MOVED, convert.module.MOST_SETTINGS_BYTES + 1)
    status, shown = convert("--undo")
    assert status == 0 and "recall-left-out.key" in shown
    assert not (server.root / convert.module.RECALL_KEY).exists()


@pytest.mark.parametrize("kind", ["link", "second name"])
def test_undo_leaves_a_known_name_that_is_not_a_plain_file_of_its_own(server, convert, tmp_path, kind):
    convert("--apply")
    outside = tmp_path / "outside.txt"
    outside.write_text("root's own")
    name = server.root / KEPT_APART[1] / "recall-left-out.key"
    if kind == "link":
        name.symlink_to(outside)
    else:
        os.link(outside, name)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert not os.path.lexists(server.root / "srv/ai/secrets/recall-left-out.key")
    assert os.path.lexists(set_aside(server, KEPT_APART[1]) / name.name) and name.name in shown
    assert (outside.stat().st_dev, outside.stat().st_ino) not in convert.owners.table


def link_by(owners: Owners, path: Path, target: str, ids: tuple[int, int]) -> Path:
    path.symlink_to(target)
    owners.table[path.lstat().st_dev, path.lstat().st_ino] = ids
    return path


@pytest.mark.parametrize("way", ["undo", "failed apply"])
def test_undo_takes_out_links_through_which_root_would_write_elsewhere(server, convert, monkeypatch, tmp_path, way):
    (server.root / "srv/ai/brain/state/big-disk").symlink_to(tmp_path)
    planted, state = [], server.root / "srv/ai/brain/state"

    def act():
        planted.append(link_by(convert.owners, state / "outbound.log", "/etc/cron.d/made-up", ARTY_IDS))
        planted.append(link_by(convert.owners, server.root / "srv/ai/memory/conversations", "../../../etc", ARTY_IDS))
        planted.append(link_by(convert.owners, server.root / "srv/ai/docs-library/new.db", str(tmp_path / "new.db"), DOCS_IDS))
        link_by(convert.owners, state / "latest", "fail-cases/../arty.db", ARTY_IDS)

    shown = undone(server, convert, monkeypatch, way, act)[1]
    assert "everything was put back as it was" in shown
    assert not [path for path in planted if path.is_symlink()] and not (state / "latest").is_symlink()
    assert "outbound.log" in shown and "/etc/cron.d/made-up" in shown and "fail-cases/../arty.db" in shown
    assert os.readlink(set_aside(server, "srv/ai/brain/state") / "outbound.log") == "/etc/cron.d/made-up"
    assert os.readlink(state / "big-disk") == str(tmp_path)


def test_a_failed_second_apply_leaves_the_links_of_a_brain_that_stays_converted(server, convert, monkeypatch):
    convert("--apply")
    link = link_by(convert.owners, server.root / "srv/ai/brain/state/outside", "/nonexistent/made-up", ARTY_IDS)
    server.write("srv/ai/brain/state/by-hand.txt", "new")
    undone(server, convert, monkeypatch, "failed apply", lambda: None)
    assert link.is_symlink() and server.is_converted()


def change_settings(server: Server, **changes) -> None:
    path = server.root / KEPT_APART[0] / "brain.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


WRONG_SETTINGS = {
    "jobs is a list": '{"jobs": [1], "persona_file": "/etc/shadow", "conversations_dir": "/etc/cron.d"}',
    "jobs is a word": '{"jobs": "x", "persona_file": "/etc/shadow", "conversations_dir": "/etc/cron.d"}',
    "jobs is a number": '{"jobs": 1, "persona_file": "/etc/shadow", "conversations_dir": "/etc/cron.d"}',
    "everything is a list": '["/etc/shadow"]',
    "places": '{"model": "main", "jobs": {"gpu_lock": "/etc/passwd"}, "persona_file": "/srv/ai/secrets/mail.env", "conversations_dir": "/srv/ai/memory/../../../etc"}',
    "not json": "{",
    "nothing": "",
    "far too deep": "[" * 100_000,
}


@pytest.mark.parametrize("way", ["undo", "failed apply"])
@pytest.mark.parametrize("written", WRONG_SETTINGS.values(), ids=WRONG_SETTINGS)
def test_undo_never_uses_the_settings_the_account_could_change(server, convert, monkeypatch, way, written):
    first = (server.root / "srv/ai/brain/brain.json").read_bytes()
    status, shown = undone(server, convert, monkeypatch, way, lambda: (server.root / KEPT_APART[0] / "brain.json").write_text(written))
    assert "everything was put back as it was" in shown and status == (0 if way == "undo" else 1), shown
    assert (server.root / "srv/ai/brain/brain.json").read_bytes() == first
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/brain.json") == (ROOT_IDS, 0o644)
    aside = set_aside(server, KEPT_APART[0]) / "brain.json"
    assert aside.read_text() == written
    assert str(aside.relative_to(server.root)) in shown


@pytest.mark.parametrize(("roots", "accounts", "expected"), [
    (True, True, True), (True, False, False), (True, None, False), (False, True, False), (None, True, None), (True, "not json", False)])
def test_undo_allows_the_apps_only_when_both_files_do(server, convert, roots, accounts, expected):
    def with_the_switch(value):
        return {"model": "main", "jobs": {}, **({} if value is None else {"settings_in_apps": value})}

    server.write("srv/ai/brain/brain.json", json.dumps(with_the_switch(roots)))
    convert("--apply")
    (server.root / KEPT_APART[0] / "brain.json").write_text("{" if accounts == "not json" else json.dumps(with_the_switch(accounts)))
    status, shown = convert("--undo")
    assert status == 0, shown
    assert json.loads((server.root / "srv/ai/brain/brain.json").read_text()) == with_the_switch(expected)
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/brain.json") == (ROOT_IDS, 0o644)
    assert ("changing settings from the apps stays off" in shown) is (roots is True and expected is False)


def test_undo_also_looks_at_settings_that_root_put_back_by_hand(server, convert):
    convert("--apply")
    change_settings(server, settings_in_apps=False)
    link = server.root / "srv/ai/brain/brain.json"
    link.unlink()
    link.write_text(json.dumps({"model": "by hand", "jobs": {}, "settings_in_apps": True}))
    link.chmod(0o644)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert json.loads(link.read_text()) == {"model": "by hand", "jobs": {}, "settings_in_apps": False}


def test_settings_larger_than_any_owner_writes_are_not_read_at_all(server, convert):
    convert("--apply")
    settings = server.root / KEPT_APART[0] / "brain.json"
    settings.write_text(json.dumps({"model": "chosen later"}) + " " * (convert.module.MOST_SETTINGS_BYTES + 1))
    status, shown = convert("--undo")
    assert status == 0 and "the account's settings were not used" in shown and "chosen later" not in shown


def test_undo_names_every_place_the_account_changed_in_the_settings(server, convert):
    first = {"model": "main", "jobs": {}, "system_prompt_file": "/srv/ai/brain/system-prompt.md"}
    server.write("srv/ai/brain/brain.json", json.dumps(first))
    convert("--apply")
    change_settings(server, model="chosen later", system_prompt_file="/etc/shadow", persona_file="/srv/ai/secrets/mail.env", jobs={"gpu_lock": "/etc/passwd"})
    status, shown = convert("--undo")
    assert status == 0, shown
    assert json.loads((server.root / "srv/ai/brain/brain.json").read_text()) == first
    for said in ("model differs: root has 'main', the account had 'chosen later'", "system_prompt_file differs: root has '/srv/ai/brain/system-prompt.md', the account had '/etc/shadow'",
                 "persona_file differs: root has nothing, the account had '/srv/ai/secrets/mail.env'", "jobs.gpu_lock differs: root has nothing, the account had '/etc/passwd'"):
        assert said in shown


def test_settings_that_can_not_be_saved_leave_root_stopped_and_one_run_away(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)
    convert("--apply")
    change_settings(server, persona_file="/etc/shadow")
    real = os.replace

    def full(source, target, **options):
        if Path(target).name == "brain.json":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(source, target, **options)

    with monkeypatch.context() as patched:
        patched.setattr(convert.module.os, "replace", full)
        status, shown = convert("--undo")
    assert status == 1
    assert "NOT PUT BACK" in shown and "No space left" in shown and "stay stopped" in shown
    assert server.running() == [] and (server.root / MARKER).exists()
    assert convert("--undo")[0] == 0
    shutil.rmtree(set_aside(server, KEPT_APART[0]))
    assert picture_of(server, convert.owners) == before


def test_a_folder_too_deep_to_name_does_not_hide_a_link_from_undo(server, convert):
    convert("--apply")
    state = server.root / "srv/ai/brain/state"
    words = 'cd "$1" && for step in $(seq 25); do name=$(printf "a%.0s" $(seq 200)) && mkdir "$name" && cd -P "$name" || exit 1; done'
    subprocess.run(["bash", "-c", words, "_", str(state)], check=True, capture_output=True)
    link = link_by(convert.owners, state / "outbound.log", "/etc/cron.d/made-up", ARTY_IDS)
    status, shown = convert("--undo")
    subprocess.run(["rm", "-rf", str(state / ("a" * 200))], check=True)
    assert status == 0, shown
    assert not link.is_symlink()
    assert "too deep" in shown


def test_undo_names_a_pipe_that_would_hold_up_whoever_opens_it(server, convert):
    convert("--apply")
    os.mkfifo(server.root / "srv/ai/brain/state/made-up.json")
    assert "srv/ai/brain/state/made-up.json is not a file or a folder" in convert("--undo")[1]


def test_undo_never_gives_root_a_program_with_special_bits_that_the_account_could_change(server, convert):
    server.write("srv/ai/brain/state/tool", "code", 0o6755)
    convert("--apply")
    assert convert("--undo")[0] == 0
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/tool") == (ROOT_IDS, 0o755)


@pytest.mark.parametrize("argument", [(), ("--apply",)])
def test_root_never_reads_the_settings_through_a_link(server, convert, tmp_path, argument):
    convert("--apply")
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"jobs": {}, "conversations_dir": "/made-up/outside"}))
    settings = server.root / KEPT_APART[0] / "brain.json"
    settings.unlink()
    settings.symlink_to(outside)
    status, shown = convert(*argument)
    assert status == 1
    assert "can't be read as settings" in shown and "conversations_dir" not in shown


def test_undo_takes_out_a_drop_in_that_a_later_deploy_added(server, convert):
    convert("--apply")
    folder = "etc/systemd/system"
    server.write(f"{folder}/later.service.d/90-own-account.conf", "[Service]\nUser=arty\n")
    server.write(f"{folder}/other.service.d/90-own-account.conf", "[Service]\nUser=arty\n")
    by_hand = server.write(f"{folder}/other.service.d/by-hand.conf", "[Service]\nNice=1\n")
    status, shown = convert("--undo")
    assert status == 0, shown
    assert not list((server.root / folder).glob("*/90-own-account.conf"))
    assert not (server.root / folder / "later.service.d").exists() and by_hand.exists()
    assert "later.service" in shown


def test_undo_takes_out_a_drop_in_that_a_deploy_brought_and_a_later_apply_renewed(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)
    with monkeypatch.context() as earlier:
        earlier.setattr(convert.module, "CONVERTED_UNITS", convert.module.GATED_UNITS)
        assert convert("--apply")[0] == 0
    server.write(f"etc/systemd/system/{SOCKET}.d/90-own-account.conf", "[Socket]\nSocketGroup=arty\nBacklog=1\n")
    assert convert("--apply")[0] == 0
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def test_everything_that_is_set_aside_is_named_in_the_log(server, convert):
    convert("--apply")
    for number in range(20):
        link_by(convert.owners, server.root / f"srv/ai/brain/state/link-{number:02}", "/etc/made-up", ARTY_IDS)
    shown = convert("--undo")[1]
    written = (server.root / "var/backups/arty-own-account/log").read_text()
    assert "link-19" not in shown and "..." in shown
    assert all(f"srv/ai/brain/state/link-{number:02} is a link to /etc/made-up" in written for number in range(20))


def test_a_failed_second_apply_keeps_a_drop_in_that_a_later_deploy_added(server, convert, monkeypatch):
    convert("--apply")
    later = server.write("etc/systemd/system/later.service.d/90-own-account.conf", "[Service]\nUser=arty\n")
    server.write("srv/ai/brain/state/by-hand.txt", "new")
    undone(server, convert, monkeypatch, "failed apply", lambda: None)
    assert later.exists() and server.is_converted()


@pytest.mark.parametrize("kind", ["missing", "link", "pipe", "not json"])
def test_undo_says_so_when_there_are_no_settings_from_root_and_can_be_finished(server, convert, tmp_path, kind):
    convert("--apply")
    converted = picture_of(server, convert.owners)
    kept = server.root / "srv/ai/brain/brain.json.for-root"
    kept.unlink()
    if kind == "link":
        kept.symlink_to(server.write("srv/ai/memory/elsewhere.json", "{}"))
    elif kind == "pipe":
        os.mkfifo(kept)
    elif kind == "not json":
        kept.write_text("{")
    status, shown = convert("--undo")
    assert status == 1
    assert "NOT PUT BACK" in shown and "/srv/ai/brain/brain.json.for-root" in shown and "--apply" in shown
    assert server.running() == [] and "arty" in server.accounts()
    assert (server.root / KEPT_APART[0] / "brain.json").read_bytes() == converted[f"{KEPT_APART[0]}/brain.json"][2]
    assert convert("--undo")[0] == 1
    kept.unlink(missing_ok=True)
    server.write("srv/ai/brain/brain.json.for-root", json.dumps({"model": "put back by hand", "jobs": {}}), 0o600)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert json.loads((server.root / "srv/ai/brain/brain.json").read_text())["model"] == "put back by hand"
    assert server.accounts() == ["root"]


def test_undo_ends_with_everything_stopped_and_says_what_to_do_next(server, convert, monkeypatch):
    before = picture_of(server, convert.owners)
    convert("--apply")
    for step in convert.module.STEPS_BACK:
        def fails(back, name=step.__name__):
            raise OSError(errno.EIO, f"made-up fault in {name}")

        with monkeypatch.context() as broken:
            broken.setattr(convert.module, "STEPS_BACK", tuple(fails if each is step else each for each in convert.module.STEPS_BACK))
            status, shown = convert("--undo")
        assert status == 1 and server.running() == []
        assert f"made-up fault in {step.__name__}" in shown and "stay stopped" in shown
        assert "arty-own-account --undo again" in shown and "arty-own-account --apply" in shown
        assert "unfinished" in convert()[1]
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before and server.running() == sorted(RUNNING)


def test_apply_after_an_undo_that_stopped_before_any_change_keeps_the_account(server, convert, monkeypatch):
    convert("--apply")
    converted = picture_of(server, convert.owners)

    def full(back):
        raise OSError(errno.EIO, "made-up fault")

    with monkeypatch.context() as broken:
        broken.setattr(convert.module, "look_before_going_back", full)
        status, shown = convert("--undo")
    assert status == 1 and "nothing was put back yet" in shown
    status, shown = convert("--apply")
    assert status == 0, shown
    assert "the brain and the tool hub run as arty" in shown
    assert picture_of(server, convert.owners) == converted and server.running() == sorted(RUNNING)
    assert not (server.root / MARKER).exists()


def test_a_unit_can_not_start_as_root_from_the_first_change_to_the_last_check(server, convert, monkeypatch):
    seen, steps = [], ("stop_everything", "take_out_drop_ins", *(step.__name__ for step in convert.module.STEPS_BACK), "what_is_left_of_the_account", "take_out_accounts")

    def tried(name):
        started = subprocess.run(["systemctl", "start", "brain.service"], capture_output=True, text=True, check=False)
        drop_in = server.root / "etc/systemd/system/brain.service.d/90-own-account.conf"
        seen.append((name, "root" if started.returncode == 0 and not drop_in.exists() else "not root"))
        (server.stubs / "active" / "brain.service").unlink(missing_ok=True)

    def with_a_try(name, real):
        def step(*arguments):
            tried(f"before {name}")
            done = real(*arguments)
            tried(f"after {name}")
            return done
        return step

    convert("--apply")
    back = tuple(with_a_try(step.__name__, step) for step in convert.module.STEPS_BACK)
    monkeypatch.setattr(convert.module, "STEPS_BACK", back)
    for name in ("stop_everything", "take_out_drop_ins", "what_is_left_of_the_account", "take_out_accounts"):
        monkeypatch.setattr(convert.module, name, with_a_try(name, getattr(convert.module, name)))
    assert convert("--undo")[0] == 0
    assert [name for name, _ in seen] == [f"{when} {name}" for name in steps for when in ("before", "after")]
    assert {who for _, who in seen} == {"not root"}


def test_the_gate_is_loaded_before_undo_touches_a_file(server, convert, monkeypatch):
    convert("--apply")
    real, seen = convert.module.take_out_drop_ins, []

    def take_out(record):
        real(record)
        (server.stubs / "log").write_text("")

    monkeypatch.setattr(convert.module, "take_out_drop_ins", take_out)
    monkeypatch.setattr(convert.module, "STEPS_BACK", (lambda _back: seen.append(server.log()), *convert.module.STEPS_BACK))
    assert convert("--undo")[0] == 0
    assert "systemctl daemon-reload" in seen[0]


def test_the_last_check_finds_what_a_step_left_and_keeps_root_stopped(server, convert, monkeypatch):
    convert("--apply")
    made_by(server, convert.owners, "srv/ai/brain/state/late.json", ARTY_IDS)
    steps = convert.module.STEPS_BACK
    with monkeypatch.context() as patched:
        patched.setattr(convert.module, "STEPS_BACK", tuple(step for step in steps if step.__name__ != "rebuild_folders"))
        status, shown = convert("--undo")
    assert status == 1 and "still belongs to the brain's own account" in shown
    assert "brain.service" not in server.running() and "tool-hub.service" not in server.running()
    assert convert("--undo")[0] == 0 and server.running() == sorted(RUNNING)


@pytest.mark.parametrize("unit", ["brain.service", "tool-hub.service", "docs-library.service", "arty-backup.timer"])
def test_undo_touches_no_file_while_a_unit_refuses_to_stop(server, convert, unit):
    before = picture_of(server, convert.owners)
    convert("--apply")
    converted = picture_of(server, convert.owners)
    (server.stubs / f"stop-fails-{unit}").touch()
    status, shown = convert("--undo")
    assert status == 1
    assert "NOT PUT BACK" in shown and f"{unit} did not stop" in shown
    assert picture_of(server, convert.owners) == converted
    assert server.running() == [unit] and "arty" in server.accounts()
    (server.stubs / f"stop-fails-{unit}").unlink()
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def test_undo_keeps_the_online_models_from_root_and_names_what_the_account_changed(server, convert):
    convert("--apply")
    server.write("srv/ai/secrets/online-models.json", json.dumps({"by hand": "yes"}), 0o600)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert json.loads((server.root / "srv/ai/secrets/online-models.json").read_text()) == {"by hand": "yes"}
    assert SECRET in (set_aside(server, KEPT_APART[1]) / "online-models.json").read_text()
    assert "by hand differs: root has a value that is not shown, the account had nothing" in shown and SECRET not in shown


def test_undo_never_takes_back_what_belongs_to_others(server, convert):
    convert("--apply")
    others = (1234, 1235)
    names = ("srv/ai/brain/state/theirs.txt", "srv/ai/secrets/brain/theirs.key", "srv/ai/memory/memory.json", "var/cache/arty/theirs.txt")
    theirs = {made_by(server, convert.owners, name, others, 0o640, "theirs").stat().st_ino for name in names}
    shared = made_by(server, convert.owners, "srv/ai/brain/state/shared.txt", (ARTY_IDS[0], others[1]), 0o640)
    status, shown = convert("--undo")
    assert status == 0, shown
    for name in names:
        kept = set_aside(server, str(Path(name).parent)) / Path(name).name
        assert kept.stat().st_ino in theirs and kept.read_text() == "theirs"
        assert (convert.owners.of(kept.stat()), stat.S_IMODE(kept.stat().st_mode)) == (others, 0o640), name
        assert not (server.root / name).exists()
    assert convert.owners.of(shared.stat()) == (0, others[1])
    assert "srv/ai/memory/memory.json belongs to someone else" in shown


def access_list(who: int) -> bytes:
    everyone = 0xFFFFFFFF
    entries = ((1, 6, everyone), (2, 6, who), (4, 0, everyone), (16, 6, everyone), (32, 0, everyone))
    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)


def access_lists_in(folder: Path) -> dict[str, bytes]:
    return {path.name: os.getxattr(path, name) for path in (folder, *folder.rglob("*")) for name in os.listxattr(path) if "posix_acl" in name}


def test_undo_takes_away_access_lists_except_those_from_before(server, convert):
    state = server.root / "srv/ai/brain/state"
    try:
        os.setxattr(state / "arty.db", "system.posix_acl_access", access_list(1234))
    except OSError:
        pytest.skip("needs a disk with access lists")
    os.setxattr(state / "fail-cases", "system.posix_acl_default", access_list(1234))
    before, lists = picture_of(server, convert.owners), access_lists_in(state)
    assert len(lists) == 2
    convert("--apply")
    os.setxattr(state / "arty.db", "system.posix_acl_access", access_list(4321))
    os.setxattr(state / "fail-cases/one.json", "system.posix_acl_access", access_list(4321))
    os.setxattr(state, "system.posix_acl_default", access_list(4321))
    late = made_by(server, convert.owners, "srv/ai/brain/state/late.json", ARTY_IDS)
    convert("--apply")
    status, shown = convert("--undo")
    assert status == 0, shown
    assert access_lists_in(state) == lists
    late.unlink()
    assert picture_of(server, convert.owners) == before


def test_a_link_from_root_that_the_account_moved_is_not_taken_back(server, convert, tmp_path):
    state = server.root / "srv/ai/brain/state"
    (state / "big-disk").symlink_to(tmp_path)
    convert("--apply")
    os.rename(state / "big-disk", state / "outbound.log")
    server.write("srv/ai/brain/state/by-hand.txt", "new")
    assert convert("--apply")[0] == 0
    status, shown = convert("--undo")
    assert status == 0, shown
    assert not os.path.lexists(state / "outbound.log") and "outbound.log is a link" in shown


def test_a_second_undo_does_not_bring_special_bits_back(server, convert, monkeypatch):
    tool = server.write("srv/ai/brain/state/tool", "from root", 0o6755)
    convert("--apply")
    tool.write_text("from the account")

    def killed(back):
        raise Killed

    with monkeypatch.context() as patched, pytest.raises(Killed):
        patched.setattr(convert.module, "STEPS_BACK", (*convert.module.STEPS_BACK, killed))
        convert("--undo")
    assert convert("--undo")[0] == 0
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/tool") == (ROOT_IDS, 0o755)


def test_a_file_the_account_made_too_open_goes_back_to_root_after_a_second_apply(server, convert):
    convert("--apply")
    made_by(server, convert.owners, "srv/ai/brain/state/open.json", ARTY_IDS, 0o644)
    assert convert("--apply")[0] == 0
    status, shown = convert("--undo")
    assert status == 0, shown
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/open.json") == (ROOT_IDS, 0o600)


def test_a_journal_that_names_another_file_is_set_aside(server, convert):
    convert("--apply")
    journal = server.root / "srv/ai/brain/state/arty.db-journal"
    journal.write_bytes(b"/etc/passwd" + bytes.fromhex("d9d505f920a163d7"))
    ordinary = server.write("srv/ai/brain/state/other.db-journal", "", 0o600)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert not journal.exists() and ordinary.exists() and "arty.db-journal is a database journal that names another file" in shown


def test_undo_does_not_go_on_while_a_process_of_the_account_is_left(server, convert):
    convert("--apply")
    converted = picture_of(server, convert.owners)
    process = server.stubs / "processes" / str(2 ** 22 + 1)
    process.mkdir()
    (process / "status").write_text("Name:\tmade-up\nState:\tS (sleeping)\nUid:\t1000\t1000\t990\t1000\n")
    status, shown = convert("--undo")
    assert status == 1
    assert "1 processes of the brain's own accounts do not end" in shown
    assert picture_of(server, convert.owners) == converted and server.running() == []
    (process / "status").write_text("Name:\tmade-up\nState:\tZ (zombie)\nUid:\t990\t990\t990\t990\n")
    assert convert("--undo")[0] == 0


def test_a_second_apply_changes_no_owner_while_a_process_of_the_account_is_left(server, convert):
    convert("--apply")
    server.write("srv/ai/brain/state/by-hand.txt", "new")
    process = server.stubs / "processes" / str(2 ** 22 + 1)
    process.mkdir()
    (process / "status").write_text("Name:\tmade-up\nState:\tS (sleeping)\nUid:\t990\t990\t990\t990\n")
    status, shown = convert("--apply")
    assert status == 1 and "do not end" in shown
    assert owner_and_mode(server, convert.owners, "srv/ai/brain/state/by-hand.txt") == (ROOT_IDS, 0o644)
    assert server.is_converted() and server.running() == sorted(RUNNING)


KEY_PROXY_SWITCH = "etc/systemd/system/tool-hub.service.d/key-proxy.conf"


def switch_the_key_proxy(server: Server, owners: Owners, is_on: bool) -> None:
    keys = server.root / "srv/ai/secrets/homelab.env"
    if is_on:
        server.write(KEY_PROXY_SWITCH, "[Unit]\nWants=arty-key-proxy.service\n\n[Service]\nEnvironment=ARTY_KEY_PROXY=on\n")
        server.write("srv/ai/key-proxy/homelab.env", "PVE_TOKEN=placeholder\n", 0o640)
    else:
        (server.root / KEY_PROXY_SWITCH).unlink()
        shutil.rmtree(server.root / "srv/ai/key-proxy")
        with contextlib.suppress(OSError):
            (server.root / KEY_PROXY_SWITCH).parent.rmdir()
    group = ROOT_IDS[1] if is_on else owners.of(keys.parent.stat())[1]
    owners.table[keys.stat().st_dev, keys.stat().st_ino] = (0, group)
    keys.chmod(0o640 if group else 0o600)


@pytest.mark.parametrize("order", [("on", "apply", "undo"), ("on", "apply", "off", "undo"), ("apply", "on", "undo"), ("apply", "on", "off", "undo"),
                                   ("on", "apply", "undo", "off"), ("apply", "on", "apply", "undo", "off")], ids=" ".join)
def test_the_key_proxy_and_the_account_go_on_and_off_in_any_order(server, convert, order):
    server.write("srv/ai/secrets/homelab.env", f"PVE_TOKEN={SECRET}\n", 0o600)
    pictures = {False: picture_of(server, convert.owners)}
    switch_the_key_proxy(server, convert.owners, True)
    pictures[True] = picture_of(server, convert.owners)
    switch_the_key_proxy(server, convert.owners, False)
    is_on = False
    for step in order:
        if step in ("on", "off"):
            is_on = step == "on"
            switch_the_key_proxy(server, convert.owners, is_on)
        else:
            status, shown = convert(f"--{step}")
            assert status == 0, shown
        if server.is_converted():
            keys = owner_and_mode(server, convert.owners, "srv/ai/secrets/homelab.env")
            assert keys == ((ROOT_IDS, 0o600) if is_on else ((0, ARTY_IDS[1]), 0o640)), step
            assert "converted already" in convert()[1]
    assert picture_of(server, convert.owners) == pictures[is_on]
    assert "systemctl try-restart arty-key-proxy.service" in server.log()


def test_undo_never_changes_a_file_through_a_second_name(server, convert, tmp_path):
    convert("--apply")
    outside = tmp_path / "outside.txt"
    outside.write_text("root's own")
    outside.chmod(0o600)
    name = server.root / "srv/ai/brain/state/arty.db"
    name.unlink()
    os.link(outside, name)
    assert convert("--undo")[0] == 0
    assert stat.S_IMODE(outside.stat().st_mode) == 0o600
    assert (outside.stat().st_dev, outside.stat().st_ino) not in convert.owners.table


def test_undo_gives_back_the_folders_the_units_made_and_no_special_bits(server, convert):
    convert("--apply")
    kept = [made_by(server, convert.owners, name, ARTY_IDS) for name in ("var/cache/arty/one", "run/arty/gpu-lock")]
    special = made_by(server, convert.owners, "srv/ai/brain/state/special", ARTY_IDS, 0o6755)
    assert convert("--undo")[0] == 0
    assert {convert.owners.of(path.stat()) for path in (*kept, special)} == {ROOT_IDS}
    assert stat.S_IMODE(special.stat().st_mode) == 0o755
    left = {convert.owners.of(path.lstat()) for path in server.root.rglob("*")}
    assert not {ids for ids in left if ids[0] in (990, 992) or ids[1] in (991, 993)}


def test_a_very_deep_folder_does_not_stop_undo(server, convert):
    convert("--apply")
    deep = server.root / "srv/ai/brain/state" / "/".join("d" * 1200)
    subprocess.run(["mkdir", "-p", str(deep)], check=True)
    convert.owners.table[deep.stat().st_dev, deep.stat().st_ino] = ARTY_IDS
    status, shown = convert("--undo")
    assert status == 0, shown
    assert convert.owners.of(deep.stat()) == ROOT_IDS
    subprocess.run(["rm", "-rf", str(server.root / "srv/ai/brain/state/d")], check=True)


def test_a_failed_second_apply_leaves_a_converted_server_converted(server, convert):
    convert("--apply")
    made_by(server, convert.owners, "srv/ai/secrets/brain/recall-left-out.key", ARTY_IDS, text="later")
    before = picture_of(server, convert.owners)
    late = server.write("srv/ai/brain/state/roots.json", "{}", 0o644)
    server.good_answers_when_converted = 1
    status, _ = convert("--apply")
    assert status == 1
    server.good_answers_when_converted = None
    late.unlink()
    assert picture_of(server, convert.owners) == before
    assert convert("--undo")[0] == 0
    assert (server.root / "srv/ai/secrets/recall-left-out.key").read_text() == "later"
    assert server.accounts() == ["root"]


def in_a_user_namespace(command: list[str]) -> list[str]:
    return ["unshare", "--user", "--map-root-user", "--map-auto", "--pid", "--fork", "--mount-proc", *command]


def can_use_a_user_namespace() -> bool:
    try:
        return subprocess.run(in_a_user_namespace(["true"]), capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not can_use_a_user_namespace(), reason="needs a user namespace with spare ids")
def test_real_owners_change_and_come_back_inside_a_user_namespace(server):
    def run(*arguments):
        return subprocess.run(in_a_user_namespace([sys.executable, "-I", str(SCRIPT), *arguments]), env=server.environment(), capture_output=True,
                              text=True, timeout=60)

    def owners() -> dict:
        listed = subprocess.run(in_a_user_namespace(["find", str(server.root / "srv"), "-printf", "%P %U:%G %m\n"]), capture_output=True,
                                text=True, timeout=30, check=True)
        return {line.rsplit(" ", 2)[0]: tuple(line.rsplit(" ", 2)[1:]) for line in listed.stdout.splitlines()}

    before = owners()
    applied = run("--apply")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    now = owners()
    assert now["ai/brain/state/arty.db"] == ("990:991", "600")
    assert now["ai/secrets/mail.env"] == ("0:991", "640")
    assert now["ai/docs-library/docs.db"] == ("992:993", "644")
    assert now["ai/brain/brain.py"] == before["ai/brain/brain.py"]
    again = run("--apply")
    assert again.returncode == 0 and "already" in again.stdout, again.stdout + again.stderr
    undone = run("--undo")
    assert undone.returncode == 0, undone.stdout + undone.stderr
    assert owners() == before


def can_use_a_mount_namespace() -> bool:
    try:
        return subprocess.run(in_a_user_namespace(["mount", "-t", "tmpfs", "tmpfs", "/mnt"]), capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not can_use_a_mount_namespace(), reason="needs a user namespace that may mount")
@pytest.mark.parametrize("way", ["SIGKILL", "SIGHUP", "SIGTERM", "closed terminal", "full disk"])
def test_a_run_that_is_cut_off_anywhere_leaves_the_services_running_or_one_rerun_away(way):
    done = subprocess.run(in_a_user_namespace([sys.executable, str(ROOT / "tests/own_account_kills.py"), "--ways", way, "--first", "60",
                                               "--every", "170"]), capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads(done.stdout)
    assert result["runs"] >= 6 and result["stuck"] == []
    assert way in ("SIGKILL", "full disk") or all(story.endswith("services run") for story in result["counts"]), result


@pytest.mark.skipif(not can_use_a_mount_namespace(), reason="needs a user namespace that may mount")
@pytest.mark.parametrize("afterwards", ["undo", "reboot", "deploy", "apply"])
@pytest.mark.parametrize("account", ["hostile", "honest"])
def test_an_undo_killed_anywhere_never_starts_root_on_unchecked_files_and_loses_nothing(account, afterwards):
    done = subprocess.run(in_a_user_namespace([sys.executable, str(ROOT / "tests/own_account_hostile.py"), "--accounts", account, "--afterwards", afterwards,
                                               "--first", "45", "--every", "97"]), capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads(done.stdout)
    assert sum(result["runs"].values()) >= 4 and result["wrong"] == {}
    assert result["seen before undo"][account] > 0


@pytest.mark.skipif(not can_use_a_mount_namespace(), reason="needs a user namespace that may mount")
def test_a_tiny_disk_for_the_record_stops_nothing(server):
    for number in range(300):
        server.write(f"srv/ai/brain/state/many/{number}.json", "{}")
    records = server.root / "var/backups"
    records.mkdir(parents=True)
    words = f'mount -t tmpfs -o size=12k tiny "{records}" && exec "{sys.executable}" -I "{SCRIPT}" --apply'
    done = subprocess.run(in_a_user_namespace(["sh", "-c", words]), env=server.environment(), capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    assert "nothing was changed" in done.stderr and "too little room" in done.stdout
    assert is_untouched(server)


@pytest.mark.skipif(not can_use_a_user_namespace(), reason="needs a user namespace with spare ids")
def test_a_run_without_any_standard_file_never_writes_into_the_record(server):
    for argument, is_converted in (("--apply", True), ("--undo", False)):
        words = f'exec "{sys.executable}" -I "{SCRIPT}" {argument} <&- >&- 2>&-'
        done = subprocess.run(in_a_user_namespace(["sh", "-c", words]), env=server.environment(), timeout=60)
        assert done.returncode == 0
        assert server.is_converted() == is_converted
        assert (server.root / LOCK).read_text() == ""


def in_a_mount_namespace(server: Server, words: str, *arguments) -> subprocess.CompletedProcess:
    return subprocess.run(in_a_user_namespace(["sh", "-c", words, sys.executable, *map(str, arguments)]), env=server.environment(),
                          capture_output=True, text=True, timeout=60)


MOUNT_NAMES = pytest.mark.parametrize("name", ["plain", "my own files", "back\\slash", "caf\u00e9"])


def folder_of_others(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "theirs.txt").write_text("not the brain's")
    (outside / "theirs.txt").chmod(0o644)
    return outside


@pytest.mark.skipif(not can_use_a_mount_namespace(), reason="needs a user namespace that may mount")
@MOUNT_NAMES
def test_a_folder_mounted_inside_is_left_alone_whatever_its_name(server, tmp_path, name):
    outside, inside = folder_of_others(tmp_path), server.root / "srv/ai/artybox" / name
    inside.mkdir(parents=True)
    words = 'mount --bind "$1" "$2" && "$0" -I "$3" --apply && stat -c "%u:%g %a" "$1/theirs.txt" "$2" && "$0" -I "$3" --undo && stat -c "%u:%g %a" "$1/theirs.txt"'
    done = in_a_mount_namespace(server, words, outside, inside, SCRIPT)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [line for line in done.stdout.splitlines() if line.startswith("0:0")] == ["0:0 644", "0:0 755", "0:0 644"], done.stdout
    assert "is another disk or a mount" in done.stdout


@pytest.mark.skipif(not can_use_a_mount_namespace(), reason="needs a user namespace that may mount")
@MOUNT_NAMES
def test_a_mount_in_a_folder_that_undo_rebuilds_stops_apply_and_undo(server, tmp_path, name):
    outside, inside = folder_of_others(tmp_path), server.root / "srv/ai/brain/files" / name
    inside.mkdir()
    words = ('mount --bind "$1" "$2"; "$0" -I "$3" --apply; echo "ended with $?"; umount "$2"; "$0" -I "$3" --apply; echo "ended with $?"; '
             'mount --bind "$1" "$2"; "$0" -I "$3" --undo; echo "ended with $?"; stat -c "%u:%g %a" "$1/theirs.txt"; umount "$2"; '
             '"$0" -I "$3" --undo; echo "ended with $?"')
    done = in_a_mount_namespace(server, words, outside, inside, SCRIPT)
    assert re.findall(r"(?m)^ended with (\d)", done.stdout) == ["1", "0", "1", "0"], done.stdout + done.stderr
    assert "PROBLEM: srv/ai/brain/files/" in done.stdout and "unmount it" in done.stderr
    assert "0:0 644" in done.stdout and (outside / "theirs.txt").read_text() == "not the brain's"
    assert server.running() == sorted(RUNNING) and server.accounts() == ["root"]


def test_a_mount_list_that_can_not_be_read_stops_it(server, convert, monkeypatch, tmp_path):
    monkeypatch.setattr(convert.module, "MOUNTS", tmp_path / "missing")
    status, shown = convert("--apply")
    assert status == 1
    assert "which folders are mounts" in shown
    assert is_untouched(server)


def test_settings_from_before_the_conversion_win_when_they_are_moved_over_the_later_ones(server, convert):
    convert("--apply")
    restored = server.root / "srv/ai/brain/brain.json"
    restored.unlink()
    server.write("srv/ai/brain/brain.json", json.dumps({"model": "restored"}))
    status, shown = convert("--apply")
    assert status == 1 and "both exist" in shown
    os.replace(restored, server.root / KEPT_APART[0] / "brain.json")
    status, shown = convert("--apply")
    assert status == 0, shown
    assert json.loads(restored.read_text()) == {"model": "restored"} and restored.is_symlink()


def restore_steps(server: Server, key: Path, restored: Path, file: Path) -> str:
    guide = (ROOT / "docs" / "setup.md").read_text().split("To restore for real")[1]
    steps = guide.split("```bash\n")[1].split("```")[0]
    programs = {"arty-backup": ROOT / "bin/arty-backup", "arty-own-account": SCRIPT}
    settings = {"ARTY_ROOT": server.root / "srv/ai", "ARTY_BACKUP_DIR": server.root / "srv/ai/backups", "ARTY_BACKUP_KEY": key, "ARTY_BRAIN_DIR": ROOT / "brain"}
    steps = re.sub(r"(?<![\w/-])(/srv/ai|/etc/systemd)", lambda found: f"{server.root}{found.group(1)}", steps).replace("/root/arty-restored", str(restored))
    steps = re.sub(r"(?m)^(systemctl \w+) brain tool-hub$|^(systemctl \w+) tool-hub brain$", r"\1\2 tool-hub.service brain.service", steps)
    exports = "".join(f'export {name}="{value}"\n' for name, value in settings.items())
    commands = "".join(f'{name}() {{ "{sys.executable}" "{path}" "$@"; }}\n' for name, path in programs.items())
    return f"{exports}{commands}{steps}".replace("restore FILE", f'restore "{file}"')


@pytest.mark.skipif(not can_use_a_user_namespace() or not shutil.which("openssl"), reason="needs a user namespace with spare ids and openssl")
def test_the_restore_steps_in_the_guide_end_with_a_brain_that_can_read_its_files(server, tmp_path):
    database = server.root / "srv/ai/brain/state/arty.db"
    database.unlink()
    with contextlib.closing(sqlite3.connect(database)) as opened, opened:
        opened.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT)")
    server.write("srv/ai/brain/state/fail-cases/one.json", "{}", 0o600)
    server.write("srv/ai/docs-library/docs.db", "rows")
    outside = tmp_path / "outside.txt"
    outside.write_text("only root may write this")
    key = tmp_path / "backup.key"
    key.write_text("made up and long enough to be a key for this test\n")
    key.chmod(0o600)

    def in_there(words: str) -> str:
        done = subprocess.run(in_a_user_namespace(["bash", "-euc", words]), env={**server.environment(), "ARTY_BACKUP_SCRATCH": str(tmp_path)},
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    own = f'"{sys.executable}" -I "{SCRIPT}"'
    look = f'find "{server.root}/srv/ai" -not -path "*/backups*" -printf "%P %U:%G %m\\n" | sort'
    settings = f'ARTY_ROOT="{server.root}/srv/ai" ARTY_BACKUP_KEY="{key}" ARTY_BRAIN_DIR="{ROOT}/brain"'
    try:
        in_there(f"{own} --apply")
        before = in_there(look)
        in_there(f'{settings} "{sys.executable}" "{ROOT}/bin/arty-backup" backup')
        archive = next((server.root / "srv/ai/backups").glob("arty-backup-2*.enc"))
        in_there(f'cd "{server.root}/srv/ai/brain/state" && ln -sf "{outside}" arty.db && ln -sf "{outside}" fail-cases/one.json && chown -h 990:991 arty.db fail-cases/one.json')
        shown = in_there(restore_steps(server, key, tmp_path / "restored", archive))
        assert outside.read_text() == "only root may write this"
        assert "converted before" in shown and "done: the brain" in shown
        assert in_there(look) == before
        assert server.running() == sorted(RUNNING)
    finally:
        in_there(f"{own} --undo; rm -rf '{tmp_path}/restored' '{server.root}/srv/ai/backups'")
