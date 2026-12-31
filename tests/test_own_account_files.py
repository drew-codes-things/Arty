import json
import os
import re
import shlex
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = (ROOT / "deploy.sh").read_text()
SETTINGS_BLOCK = re.compile(r"^cd /root && rm -rf deploy .*?\n(.*?)^mkdir -p /srv/ai/brain/state$", re.MULTILINE | re.DOTALL)
PRIVATE_BLOCK = re.compile(r"^private_group=.*?^fi$", re.MULTILINE | re.DOTALL)
MAIN = "bonsai2.5-27b-ptq1:latest"


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.fixture
def converted(tmp_path):
    live = tmp_path / "live"
    (live / "live-settings").mkdir(parents=True)
    (live / "live-settings" / "brain.json").write_text(json.dumps({"model": "chosen-at-home", "max_tool_rounds": 5}))
    (live / "brain.json").symlink_to("live-settings/brain.json")
    (tmp_path / "deploy" / "brain").mkdir(parents=True)
    (tmp_path / "deploy" / "brain" / "brain.json").write_text(json.dumps({"model": MAIN, "max_tool_rounds": 8}))
    (tmp_path / "deploy" / "brain" / "brain.py").write_text("new code")
    (tmp_path / "deploy" / "own-apps.json").write_text("{}")
    (tmp_path / "deploy" / "home-owned-extra.txt").write_text("")
    (tmp_path / "deploy" / "bin").mkdir()
    shutil.copy(ROOT / "bin" / "arty-settings-file", tmp_path / "deploy" / "bin")
    return tmp_path


def deploy_script(folder: Path) -> str:
    return SETTINGS_BLOCK.search(DEPLOY).group(1).replace("/srv/ai/brain", str(folder / "live"))


def deploy_settings(folder: Path, environment: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-euo", "pipefail", "-c", deploy_script(folder)], cwd=folder, capture_output=True, text=True, timeout=30, env=environment)


def with_a_swap_at_the_first_look(folder: Path, secret: Path) -> dict:
    stubs, settings = folder / "stubs", folder / "live" / "live-settings" / "brain.json"
    stubs.mkdir()
    (stubs / "jq").write_text(f'#!/bin/sh\nif [ ! -L "{settings}" ]; then ln -sfn "{secret}" "{settings}"; fi\nexec "{shutil.which("jq")}" "$@"\n')
    (stubs / "jq").chmod(0o755)
    return {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}


def as_two_accounts(words: str, *arguments: str) -> subprocess.CompletedProcess:
    namespace = ["unshare", "--user", "--map-root-user", "--map-auto"]
    return subprocess.run([*namespace, "bash", "-c", words, "_", *arguments], capture_output=True, text=True, timeout=60)


def can_use_two_accounts() -> bool:
    return shutil.which("setpriv") is not None and as_two_accounts("setpriv --reuid 990 --regid 991 --clear-groups true").returncode == 0


def test_a_deploy_merges_into_the_settings_folder_and_keeps_the_link(converted):
    done = deploy_settings(converted)
    assert done.returncode == 0, done.stderr
    live = converted / "live"
    assert os.readlink(live / "brain.json") == "live-settings/brain.json"
    assert json.loads((live / "live-settings" / "brain.json").read_text()) == {"model": "chosen-at-home", "max_tool_rounds": 8}
    assert json.loads((live / "live-settings" / "brain.json.before-deploy").read_text())["max_tool_rounds"] == 5
    assert (live / "brain.py").read_text() == "new code"


def test_a_deploy_refuses_a_settings_file_that_is_a_link(converted):
    outside = converted / "outside.json"
    outside.write_text(json.dumps({"model": "other"}))
    real = converted / "live" / "live-settings" / "brain.json"
    real.unlink()
    real.symlink_to(outside)
    done = deploy_settings(converted)
    assert done.returncode != 0
    assert "link" in done.stderr
    assert json.loads(outside.read_text()) == {"model": "other"}


def test_a_deploy_never_writes_through_a_link_left_beside_the_settings(converted):
    outside = converted / "outside.txt"
    outside.write_text("untouched")
    (converted / "live" / "live-settings" / "brain.json.before-deploy").symlink_to(outside)
    assert deploy_settings(converted).returncode == 0
    assert outside.read_text() == "untouched"


def test_a_deploy_never_copies_what_a_link_points_at_when_the_settings_are_swapped(converted):
    secret = converted / "secret.json"
    secret.write_text(json.dumps({"only": "root may read this"}))
    deploy_settings(converted, with_a_swap_at_the_first_look(converted, secret))
    kept = converted / "live" / "live-settings"
    assert not [path for path in kept.iterdir() if not path.is_symlink() and "only" in path.read_text()]
    assert json.loads(secret.read_text()) == {"only": "root may read this"}


def test_a_deploy_saves_the_settings_for_the_brain_alone(converted):
    assert deploy_settings(converted).returncode == 0
    assert mode(converted / "live" / "live-settings" / "brain.json") == 0o600


@pytest.mark.parametrize("name", ["brain.json.before-deploy", "brain.json.for-root"])
def test_a_deploy_never_saves_into_a_folder_that_has_the_name_of_the_file(converted, name):
    place = converted / "live" / ("live-settings" if name.endswith("before-deploy") else "") / name
    place.mkdir()
    assert deploy_settings(converted).returncode != 0
    assert list(place.iterdir()) == []


def test_a_deploy_keeps_the_settings_root_goes_back_to_up_to_date(converted):
    kept = converted / "live" / "brain.json.for-root"
    kept.write_text(json.dumps({"model": "chosen-by-root", "max_tool_rounds": 5}))
    assert deploy_settings(converted).returncode == 0
    assert json.loads(kept.read_text()) == {"model": "chosen-by-root", "max_tool_rounds": 8}
    assert mode(kept) == 0o600


def test_a_deploy_makes_no_settings_for_root_on_a_server_that_never_changed(converted):
    assert deploy_settings(converted).returncode == 0
    assert not (converted / "live" / "brain.json.for-root").exists()


@pytest.mark.parametrize("work", ["deploy", "ai-toolless", "ai-use", "ai-app-settings"])
def test_a_pipe_in_place_of_the_settings_holds_nobody_up(converted, work):
    settings = converted / "live" / "live-settings" / "brain.json"
    settings.unlink()
    os.mkfifo(settings)
    words = ["bash", "-euo", "pipefail", "-c", deploy_script(converted)] if work == "deploy" else ["sh", str(model_script(converted, work)), "on"]
    done = subprocess.run(words, cwd=converted, capture_output=True, text=True, timeout=20, env={**os.environ, "BRAIN_CONFIG": ""})
    assert done.returncode != 0
    assert "is not a plain file" in done.stderr
    assert stat.S_ISFIFO(settings.lstat().st_mode)


def test_nothing_that_root_starts_runs_as_the_account_outside_its_unit():
    for name in ("deploy.sh", "bin/ai-engine-lib", "bin/ai-use", "bin/ai-toolless", "bin/ai-app-settings", "bin/arty-settings-file", "bin/arty-own-account"):
        assert not re.search(r"setpriv|runuser|setuid|setresuid|\bsu ", (ROOT / name).read_text()), name


def test_a_deploy_stops_before_anything_while_the_account_change_is_unfinished(tmp_path):
    refusal = re.search(r"^\[ ! -e /var/backups/arty-own-account/now/unfinished \].*$", DEPLOY, re.MULTILINE).group(0)
    assert DEPLOY.index(refusal) < min(DEPLOY.index(first) for first in ("cd /root && rm -rf deploy", "install -m 755 deploy/bin/*", "/opt/ai-hub/bin/python ] ||"))
    marker = tmp_path / "now" / "unfinished"
    words = ["bash", "-euc", f"{refusal.replace('/var/backups/arty-own-account', str(tmp_path))}\necho went on"]
    assert subprocess.run(words, capture_output=True, text=True, timeout=10).stdout == "went on\n"
    marker.parent.mkdir()
    marker.touch()
    done = subprocess.run(words, capture_output=True, text=True, timeout=10)
    assert done.returncode == 1 and done.stdout == ""
    assert "unfinished" in done.stderr and "--undo" in done.stderr and "--apply" in done.stderr


@pytest.mark.skipif(not can_use_two_accounts(), reason="needs a user namespace with spare ids")
@pytest.mark.parametrize("work", ["deploy", "ai-toolless"])
def test_root_reads_and_writes_the_settings_with_the_rights_of_their_owner(converted, work):
    live, outside = converted / "live", converted / "outside.txt"
    outside.write_text("only root may write this")
    for name in ("brain.json.before-deploy", "brain.json.before-deploy.new", "brain.json.new"):
        (live / "live-settings" / name).symlink_to(outside)
    command = deploy_script(converted) if work == "deploy" else f"sh {shlex.quote(str(model_script(converted, 'ai-toolless')))} on"
    look = 'cd "$1" && find live/live-settings -mindepth 1 -type f -printf "%f %U:%G\\n"; stat -c "%u:%g %a" outside.txt'
    words = f'cd "$1" && chmod 755 . live && chmod 600 outside.txt && chown -R 990:991 live/live-settings && ( set -euo pipefail; {command} ) >&2; echo "ended $?"; {look}; chown -R 0:0 "$1"'
    opened = f'for folder in "$1" "$1"/..  "$1"/../..; do chmod o+x "$folder"; done 2>/dev/null; {words}'
    done = as_two_accounts(opened, str(converted))
    lines = done.stdout.splitlines()
    assert lines[0] == "ended 0", done.stderr
    assert "brain.json 990:991" in lines and not [line for line in lines[1:-1] if not line.endswith(" 990:991")]
    assert lines[-1] == "0:0 600"
    assert outside.read_text() == "only root may write this"


def model_script(folder: Path, script: str) -> Path:
    place = folder / "bin"
    place.mkdir()
    for name in ("ai-engine-lib", "arty-settings-file", script):
        (place / name).write_text((ROOT / "bin" / name).read_text().replace("/srv/ai/brain", str(folder / "live")))
    return place / script


@pytest.mark.parametrize("script", ["ai-toolless", "ai-use", "ai-app-settings"])
def test_the_model_scripts_never_go_round_a_settings_file_that_is_a_link(converted, script):
    live, outside = converted / "live", converted / "outside.json"
    outside.write_text(json.dumps({"model": "from elsewhere"}))
    (live / "live-settings" / "brain.json").unlink()
    (live / "live-settings" / "brain.json").symlink_to(outside)
    environment = {name: value for name, value in os.environ.items() if name != "BRAIN_CONFIG"}
    done = subprocess.run(["sh", str(model_script(converted, script)), "on"], capture_output=True, text=True, timeout=30, env=environment)
    assert done.returncode != 0
    assert "is a link" in done.stderr
    assert json.loads(outside.read_text()) == {"model": "from elsewhere"}
    assert (live / "brain.json").is_symlink() and (live / "live-settings" / "brain.json").is_symlink()


@pytest.mark.parametrize(("script", "arguments", "changed"), [("ai-toolless", ["on"], ("allow_toolless_models", True)), ("ai-app-settings", ["off"], ("settings_in_apps", False))])
def test_the_model_scripts_write_the_settings_file_and_keep_the_link(converted, script, arguments, changed):
    live = converted / "live"
    text = (ROOT / "bin" / "ai-engine-lib").read_text()
    assert "/srv/ai/brain/live-settings/brain.json" in text
    environment = {name: value for name, value in os.environ.items() if name != "BRAIN_CONFIG"}
    done = subprocess.run(["sh", str(model_script(converted, script)), *arguments], capture_output=True, text=True, timeout=30, env=environment)
    assert done.returncode == 0, done.stderr
    assert (live / "brain.json").is_symlink()
    assert json.loads((live / "live-settings" / "brain.json").read_text())[changed[0]] == changed[1]


def test_both_model_scripts_ask_the_library_where_the_settings_are():
    for script in ("ai-use", "ai-toolless", "ai-app-settings"):
        assert "CONFIG=$(brain_settings_file)" in (ROOT / "bin" / script).read_text()


@pytest.mark.parametrize(("folder_mode", "expected"), [(0o700, "root 700 600"), (0o2750, "arty 750 640")])
def test_a_deploy_gives_private_files_to_the_group_that_may_read_the_keys(tmp_path, folder_mode, expected):
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "stat").write_text(f"#!/bin/sh\necho {expected.split()[0]}\n")
    (stub / "stat").chmod(0o755)
    block = PRIVATE_BLOCK.search(DEPLOY).group(0)
    done = subprocess.run(["bash", "-euc", f'{block}\necho "$private_group $private_folder_mode $private_file_mode"'], capture_output=True,
                          text=True, env={"PATH": f"{stub}:{os.environ['PATH']}"}, timeout=10)
    assert done.stdout.strip() == expected, done.stderr


def test_the_characters_are_installed_for_that_group():
    lines = [line for line in DEPLOY.splitlines() if "/srv/ai/artybox" in line and "install " in line and "-o root" in line]
    assert len(lines) == 6
    assert all('-g "$private_group"' in line for line in lines)
    assert not [line for line in lines if re.search(r"-m [0-9]", line)]


def saved_by(script: str, folder: Path) -> Path:
    text = (ROOT / "bin" / script).read_text()
    command = re.search(r"pct exec \$CT -- bash -c '(umask 077; cat > .*?)'\"", text).group(1)
    name = {"set-mail": "mail.env", "set-calendar": "calendar.env"}[script]
    command = command.replace("$SECRETS_FILE", f"{folder}/{name}").replace("/srv/ai/secrets", str(folder)).replace("\\$", "$").replace('\\"', '"')
    subprocess.run(["bash", "-euc", command], input="NAME=value\n", text=True, check=True, timeout=10)
    return folder / name


@pytest.mark.parametrize("script", ["set-mail", "set-calendar"])
@pytest.mark.parametrize(("folder_mode", "file_mode"), [(0o700, 0o600), (0o750, 0o640)])
def test_a_saved_key_file_is_as_open_as_its_folder(tmp_path, script, folder_mode, file_mode):
    folder = tmp_path / "secrets"
    folder.mkdir()
    folder.chmod(folder_mode)
    assert mode(saved_by(script, folder)) == file_mode


@pytest.mark.parametrize(("folder_mode", "file_mode"), [(0o700, 0o600), (0o750, 0o640)])
def test_the_own_apps_file_is_as_open_as_its_folder(tmp_path, folder_mode, file_mode):
    folder = tmp_path / "secrets"
    folder.mkdir()
    folder.chmod(folder_mode)
    subprocess.run(["python3", str(ROOT / "bin" / "merge-own-apps"), str(folder / "own-apps.env")], input="OWN_KEEP_URL=http://192.0.2.9\n",
                   text=True, check=True, timeout=10, capture_output=True)
    assert mode(folder / "own-apps.env") == file_mode


@pytest.mark.parametrize(("folder_mode", "file_mode"), [(0o700, 0o600), (0o750, 0o640)])
def test_provisioning_saves_a_key_as_open_as_its_folder(tmp_path, folder_mode, file_mode):
    folder = tmp_path / "secrets"
    folder.mkdir()
    folder.chmod(folder_mode)
    command = re.search(r"^set_secret\(\) \{\n.*?bash -c '(.*?)' _ ", (ROOT / "provision.sh").read_text(), re.S | re.M).group(1)
    subprocess.run(["bash", "-c", command.replace("/srv/ai/secrets", str(folder)), "_", "homelab.env", "PVE_URL"], input="made-up", text=True,
                   check=True, timeout=10)
    assert (folder / "homelab.env").read_text() == "PVE_URL=made-up\n"
    assert mode(folder / "homelab.env") == file_mode


def test_the_backup_covers_the_moved_settings():
    assert '"brain/live-settings"' in (ROOT / "bin" / "arty-backup").read_text()
