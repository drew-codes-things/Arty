import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "services"
DROP_INS = SERVICES / "own-account"
OPTIONAL = SERVICES / "optional"
DEPLOY = (ROOT / "deploy.sh").read_text()
ACCOUNTS = {"brain.service": "arty", "tool-hub.service": "arty", "docs-library-refresh.service": "arty-docs"}
STAYS_ROOT = "arty-backup.service"
NAMELESS = "docs-library.service"
HUB = "tool-hub.service"
UNITS = (*ACCOUNTS, STAYS_ROOT, NAMELESS)
HOMELAB_SOCKET, HOMELAB_TOOLS = "arty-homelab-tools.socket", "arty-homelab-tools@.service"
ARTY_CODE = "arty-code.service"
MARKER = "/var/backups/arty-own-account/now/unfinished"
LOCKS = {
    "NoNewPrivileges": "yes", "ProtectSystem": "strict", "ProtectHome": "yes", "PrivateTmp": "yes", "PrivateDevices": "yes",
    "ProtectKernelTunables": "yes", "ProtectKernelModules": "yes", "ProtectKernelLogs": "yes", "ProtectControlGroups": "yes",
    "ProtectClock": "yes", "ProtectHostname": "yes", "RestrictSUIDSGID": "yes", "RestrictNamespaces": "yes",
    "RestrictRealtime": "yes", "LockPersonality": "yes", "SystemCallArchitectures": "native", "AmbientCapabilities": "",
}
WORST_SCORE = {"brain.service": 2.0, "tool-hub.service": 2.0, "docs-library-refresh.service": 2.0, "docs-library.service": 2.0,
               "arty-backup.service": 2.5}
CODE_FOLDERS = ("/srv/ai/brain", "/srv/ai/hub", "/srv/ai/mcp", "/srv/ai/doclib", "/srv/ai", "/srv", "/")
SCORE = re.compile(r"Overall exposure level for \S+: ([0-9.]+)")


def settings_of(unit: str) -> dict[str, list[str]]:
    return settings_in(DROP_INS / f"{unit}.conf")


def settings_in(path: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        name, separator, value = line.partition("=")
        if separator:
            found.setdefault(name, []).append(value)
    return found


def writable(unit: str) -> list[str]:
    return [path.lstrip("-") for line in settings_of(unit).get("ReadWritePaths", []) for path in line.split()]


@pytest.fixture
def installed(tmp_path):
    folder = tmp_path / "etc" / "systemd" / "system"
    for unit in UNITS:
        (folder / f"{unit}.d").mkdir(parents=True)
        shutil.copy(SERVICES / unit, folder / unit)
        shutil.copy(DROP_INS / f"{unit}.conf", folder / f"{unit}.d" / "90-own-account.conf")
    return tmp_path


def test_there_is_one_drop_in_for_every_unit_in_the_brains_container():
    assert sorted(path.name for path in DROP_INS.iterdir()) == sorted(f"{unit}.conf" for unit in (*UNITS, HOMELAB_SOCKET))


@pytest.mark.parametrize(("unit", "account"), ACCOUNTS.items())
def test_a_unit_runs_as_its_own_account(unit, account):
    settings = settings_of(unit)
    assert settings["User"] == settings["Group"] == [account]


@pytest.mark.parametrize("unit", UNITS)
def test_every_unit_has_the_usual_locks(unit):
    settings = settings_of(unit)
    assert {name: settings.get(name) for name in LOCKS} == {name: [value] for name, value in LOCKS.items()}
    assert settings["SystemCallFilter"][0] == "@system-service"


@pytest.mark.parametrize("unit", [unit for unit in UNITS if unit != STAYS_ROOT])
def test_only_the_backup_keeps_any_capability(unit):
    assert settings_of(unit)["CapabilityBoundingSet"] == ["CAP_NET_RAW" if unit == HUB else ""]


def test_the_hub_can_start_ping_without_ever_holding_its_capability():
    settings = settings_of(HUB)
    assert settings["NoNewPrivileges"] == ["yes"] and settings["AmbientCapabilities"] == [""] and settings["User"] == ["arty"]


def test_the_hub_cannot_see_what_only_the_brain_reads():
    assert "/srv/ai/secrets/brain" in " ".join(settings_of(HUB)["InaccessiblePaths"])


def test_the_backup_keeps_only_what_reading_and_saving_other_accounts_files_needs():
    settings = settings_of(STAYS_ROOT)
    assert "User" not in settings
    assert set(settings["CapabilityBoundingSet"][0].split()) == {"CAP_DAC_OVERRIDE", "CAP_DAC_READ_SEARCH", "CAP_CHOWN"}


@pytest.mark.parametrize("unit", UNITS)
def test_no_unit_can_write_code_or_a_folder_above_it(unit):
    assert not set(writable(unit)) & set(CODE_FOLDERS)
    assert not [path for path in writable(unit) if path.startswith(("/etc", "/usr", "/opt", "/root", "/home"))]


def own_account_script():
    loader = importlib.machinery.SourceFileLoader("arty_own_account_units", str(ROOT / "bin" / "arty-own-account"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("arty_own_account_units", loader))
    sys.modules["arty_own_account_units"] = module
    loader.exec_module(module)
    return module


def test_the_gate_and_the_lock_down_cover_every_unit_that_runs_the_brains_code():
    script = own_account_script()
    assert set(script.GATED_UNITS) == set(UNITS)
    assert set(script.CONVERTED_UNITS) == {*UNITS, HOMELAB_SOCKET}
    assert f"/{script.UNFINISHED}" == MARKER
    assert script.GATE_NAME < script.DROP_IN_NAME < "key-proxy.conf"


def is_let_through(folder: Path, unit: str, has_marker: bool) -> bool:
    words = ('mount -t tmpfs none /var/backups; if [ "$HAS_MARKER" = yes ]; then mkdir -p "${MARKER%/*}"; : > "$MARKER"; fi; '
             'exec systemd-analyze --man=no condition --unit="$0"')
    settings = {"PATH": os.environ["PATH"], "MARKER": MARKER, "HAS_MARKER": "yes" if has_marker else "no", "SYSTEMD_UNIT_PATH": f"{folder}/etc/systemd/system:"}
    done = subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "sh", "-c", words, unit], env=settings, capture_output=True, text=True, timeout=60)
    assert "not found" not in done.stderr, done.stderr
    return done.returncode == 0


def can_ask_systemd_in_a_namespace() -> bool:
    try:
        return bool(shutil.which("systemd-analyze")) and subprocess.run(["unshare", "--user", "--map-root-user", "--mount", "mount", "-t", "tmpfs", "none", "/var/backups"],
                                                                        capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not can_ask_systemd_in_a_namespace(), reason="needs systemd-analyze and a user namespace that may mount")
@pytest.mark.parametrize("unit", UNITS)
def test_systemd_itself_keeps_a_unit_from_starting_as_root_while_the_change_is_unfinished(installed, unit, monkeypatch):
    script = own_account_script()
    monkeypatch.setattr(script, "ROOT", installed)
    monkeypatch.setattr(script, "command", lambda *words: subprocess.CompletedProcess(words, 0, "", ""))
    script.close_the_gate()
    folder = installed / "etc/systemd/system" / f"{unit}.d"
    assert is_let_through(installed, unit, has_marker=True) and is_let_through(installed, unit, has_marker=False)
    (folder / "90-own-account.conf").unlink()
    assert is_let_through(installed, unit, has_marker=False)
    assert not is_let_through(installed, unit, has_marker=True)
    (folder / "key-proxy.conf").write_text("[Unit]\nWants=arty-key-proxy.service\nAfter=arty-key-proxy.service\n")
    assert not is_let_through(installed, unit, has_marker=True)


def test_the_homelab_tools_get_from_their_unit_what_the_hub_would_have_given_them():
    server = json.loads((ROOT / "mcp" / "tool-hub.json").read_text())["mcpServers"]["homelab"]
    settings = settings_in(SERVICES / HOMELAB_TOOLS)
    given = dict(line.split("=", 1) for line in settings["Environment"])
    assert {name: given.get(name) for name in server["key_proxy"]["env"]} == server["key_proxy"]["env"]
    assert settings["User"] == settings["Group"] == [server["key_proxy"]["account"]]
    assert settings["ExecStart"] == [f"/usr/bin/python3 -I /srv/ai/hub/tool_account.py serve {' '.join([server['command'], *server['args']])}"]


def test_the_homelab_tools_are_locked_down_and_never_see_the_keys():
    settings = settings_in(SERVICES / HOMELAB_TOOLS)
    assert {name: settings.get(name) for name in LOCKS} == {name: [value] for name, value in LOCKS.items()}
    assert "-/srv/ai/secrets" in settings["InaccessiblePaths"][0].split()


def test_only_the_hubs_account_may_ask_for_the_homelab_tools():
    socket = settings_in(SERVICES / HOMELAB_SOCKET)
    assert (socket["SocketMode"], socket["SocketUser"], socket["Accept"]) == (["0660"], ["root"], ["yes"])
    assert "SocketGroup" not in socket and settings_of(HOMELAB_SOCKET) == {"SocketGroup": ["arty"]}
    assert f"ARTY_HOMELAB_TOOLS={socket['ListenStream'][0]}" in settings_of(HUB)["Environment"]
    assert socket["PartOf"] == ["arty-key-proxy.service"]
    assert HOMELAB_SOCKET in settings_in(SERVICES / "arty-key-proxy.service")["Wants"]
    assert "WantedBy" not in socket


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd-analyze")
def test_systemd_understands_the_socket_of_the_homelab_tools(tmp_path):
    folder = tmp_path / "etc/systemd/system"
    (folder / f"{HOMELAB_SOCKET}.d").mkdir(parents=True)
    for unit in (HOMELAB_SOCKET, HOMELAB_TOOLS, "arty-key-proxy.service"):
        shutil.copy(SERVICES / unit, folder / unit)
    shutil.copy(DROP_INS / f"{HOMELAB_SOCKET}.conf", folder / f"{HOMELAB_SOCKET}.d" / "90-own-account.conf")
    done = subprocess.run(["systemd-analyze", "verify", f"--root={tmp_path}", "--man=no", HOMELAB_SOCKET, "arty-homelab-tools@1.service"],
                          capture_output=True, text=True, timeout=60)
    assert not [line for line in (done.stdout + done.stderr).splitlines() if "homelab-tools" in line and ("Unknown" in line or "Failed to parse" in line or "ignoring" in line)]


def test_the_artycode_service_is_one_exact_command_in_a_locked_account_that_is_never_root():
    settings = settings_in(OPTIONAL / ARTY_CODE)
    assert settings["User"] == settings["Group"] == ["arty-code"]
    assert settings["ExecStart"] == ["/opt/arty-code/venv/bin/arty-cli serve --port 7787 --max-sessions 1 --permission-mode auto-edit "
                                     f"--project {settings['ReadWritePaths'][0]}"]
    assert {name: settings.get(name) for name in LOCKS} == {name: [value] for name, value in LOCKS.items()}
    assert (settings["CapabilityBoundingSet"], settings["KillMode"]) == ([""], ["control-group"])
    assert {"-/srv/ai/secrets", "-/srv/ai/memory", "-/srv/ai/brain", "-/srv/ai/backups", "-/srv/ai/mcp", "-/etc/arty-backup.key"} <= \
        set(settings["InaccessiblePaths"][0].split())
    assert (settings["ProtectProc"], settings["UMask"]) == (["invisible"], ["0027"])
    assert "SupplementaryGroups" not in settings


def test_an_artycode_job_can_write_only_its_project_and_a_folder_that_goes_with_the_service():
    settings = settings_in(OPTIONAL / ARTY_CODE)
    assert settings["ReadWritePaths"] == settings["WorkingDirectory"] == ["/srv/projects/webshop"]
    assert not {"StateDirectory", "CacheDirectory", "LogsDirectory", "ConfigurationDirectory", "BindPaths"} & settings.keys()
    assert (settings["RuntimeDirectory"], settings["RuntimeDirectoryMode"], settings["RuntimeDirectoryPreserve"]) == (["arty-code"], ["0700"], ["no"])
    assert settings["Environment"] == ["HOME=/run/arty-code"]


def test_nothing_an_artycode_job_can_write_is_run_or_read_at_the_next_start():
    settings = settings_in(OPTIONAL / ARTY_CODE)
    runs = {name: value for name, value in settings.items() if name.startswith("Exec")}
    assert runs.keys() == {"ExecStartPre", "ExecStart"}
    [prepare], [start] = runs["ExecStartPre"], runs["ExecStart"]
    program, *options = prepare.split()
    assert program == "/usr/bin/install" and options[:5] == ["-D", "-m", "600", "-t", "/run/arty-code/.config/arty-cli"]
    assert options[5:] == [f"/etc/arty-code/arty-cli/{name}" for name in ("config.json", "settings.json", "serve.key")]
    can_be_written = ("/run/arty-code", "/tmp", "/var/tmp", *settings["ReadWritePaths"])
    assert not start.split()[0].startswith(can_be_written) and "EnvironmentFile" not in settings


def test_the_guide_puts_artycode_and_its_settings_in_folders_of_root():
    guide = (ROOT / "docs" / "coding-with-artycode.md").read_text(encoding="utf-8")
    for line in ("ARTY_CLI_HOME=/opt/arty-code ARTY_CLI_BIN=/opt/arty-code/bin bash", "chown -R root:root /opt/arty-code",
                 "chown -R root:arty-code /etc/arty-code", "chmod -R u=rwX,g=rX,o= /etc/arty-code", "--no-create-home"):
        assert line in guide
    assert "/var/lib/arty-code" not in guide


def test_the_guide_moves_an_install_made_by_hand_without_taking_over_what_a_job_could_write():
    guide = (ROOT / "docs" / "coding-with-artycode.md").read_text(encoding="utf-8")
    assert "\n### Moving an install made by hand\n" in guide
    moving = guide.split("\n### Moving an install made by hand\n")[1].split("\n## ")[0]
    steps = ("take `arty_code` out", "ss -ltn 'sport = :7787'", "getent passwd arty-code | cut -d: -f6", "usermod --home /run/arty-code --shell /usr/sbin/nologin arty-code",
             "Log in anew and make a new key", "steps 4 to 6", "`.config/arty-cli` in the old home", "Never remove")
    assert [moving.find(step) for step in steps] == sorted(moving.find(step) for step in steps) and -1 not in map(moving.find, steps)
    assert "~/.config/arty-cli" not in moving
    assert re.findall(r"^(\d)\. ", moving, re.M) == ["1", "2", "3", "4", "5"]


def test_the_guide_says_what_the_git_warning_covers():
    guide = (ROOT / "docs" / "coding-with-artycode.md").read_text(encoding="utf-8")
    for part in ("core.hooksPath", ".gitattributes", ".gitmodules", "ignored folders", "could not check everything", "never runs git"):
        assert part in guide, part


def test_no_deploy_or_script_installs_the_artycode_service():
    assert not (SERVICES / ARTY_CODE).exists() and "services/optional" not in DEPLOY
    assert ARTY_CODE not in DEPLOY + (ROOT / "bin" / "arty-own-account").read_text()


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd-analyze")
def test_systemd_understands_the_artycode_service(tmp_path):
    folder = tmp_path / "etc/systemd/system"
    folder.mkdir(parents=True)
    shutil.copy(OPTIONAL / ARTY_CODE, folder)
    done = subprocess.run(["systemd-analyze", "verify", f"--root={tmp_path}", "--man=no", ARTY_CODE], capture_output=True, text=True, timeout=60)
    assert not [line for line in (done.stdout + done.stderr).splitlines() if "Unknown" in line or "Failed to parse" in line or "ignoring" in line]


def test_the_docs_refresh_cannot_see_the_keys_or_the_memory():
    hidden = " ".join(settings_of("docs-library-refresh.service")["InaccessiblePaths"])
    assert "/srv/ai/secrets" in hidden and "/srv/ai/memory" in hidden and "/srv/ai/brain" in hidden
    assert writable("docs-library-refresh.service") == ["/srv/ai/docs-library"]


def test_the_brain_cannot_reach_the_backups_or_their_key():
    for unit in ("brain.service", "tool-hub.service"):
        hidden = " ".join(settings_of(unit)["InaccessiblePaths"])
        assert "/srv/ai/backups" in hidden and "/etc/arty-backup.key" in hidden


def test_the_files_the_brain_rewrites_are_in_folders_it_may_write():
    environment = dict(line.split("=", 1) for line in settings_of("brain.service")["Environment"])
    for name in ("BRAIN_CONFIG", "ONLINE_MODELS_FILE", "RECALL_KEY_FILE"):
        assert str(Path(environment[name]).parent) in writable("brain.service"), name
    assert environment["BRAIN_GPU_LOCK"].startswith("/run/arty/")


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd-analyze")
@pytest.mark.parametrize("unit", UNITS)
def test_systemd_understands_every_line(installed, unit):
    done = subprocess.run(["systemd-analyze", "verify", f"--root={installed}", "--man=no", unit], capture_output=True, text=True, timeout=60)
    complaints = [line for line in (done.stdout + done.stderr).splitlines()
                  if "own-account.conf" in line or "Unknown" in line or "Failed to parse" in line or "ignoring" in line]
    assert complaints == []


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="needs systemd-analyze")
@pytest.mark.parametrize("unit", UNITS)
def test_the_exposure_score_stays_low(installed, unit):
    done = subprocess.run(["systemd-analyze", "security", "--offline=true", f"--root={installed}", "--no-pager", unit], capture_output=True,
                          text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"})
    score = SCORE.search(done.stdout)
    assert score, done.stdout + done.stderr
    assert float(score.group(1)) <= WORST_SCORE[unit]


def test_a_deploy_ships_the_drop_ins_and_only_refreshes_them_on_a_converted_server():
    assert "services/own-account/*.conf" in DEPLOY
    assert "bin/arty-own-account" in DEPLOY
    assert "services/*.socket" in DEPLOY and "deploy/services/*.socket" in DEPLOY and "bin/arty-settings-file" in DEPLOY
    assert "/usr/local/share/arty/own-account" in DEPLOY
    refresh = re.search(r"^if \[ -f /etc/systemd/system/brain\.service\.d/90-own-account\.conf \]; then\n(.*?)^fi$", DEPLOY, re.S | re.M)
    assert refresh and "90-own-account.conf" in refresh.group(1)
    assert "deploy/own-account-add-on.conf" in refresh.group(1) and "brain.service.d/91-own-account-add-on.conf" in refresh.group(1)


def test_the_guide_names_every_folder_the_units_may_write():
    guide = (ROOT / "docs" / "setup.md").read_text().split("## Its Own Account")[1].split("\n## ")[0]
    for unit in ACCOUNTS:
        for path in writable(unit):
            assert f"`{path.removeprefix('/srv/ai/')}`" in guide, (unit, path)


def test_the_script_owns_exactly_what_the_units_may_write():
    script = (ROOT / "bin" / "arty-own-account").read_text()
    for unit in ACCOUNTS:
        for path in writable(unit):
            assert f'"{path.lstrip("/")}"' in script, (unit, path)
