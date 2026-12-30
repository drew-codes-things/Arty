import os
import re
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).parent
SHIPPED = ("setup-browser", "requirements-browser.txt", "arty-browser.service", "browser_agent.py", "page_sight.py", "page_target.py",
           "web_host.py", "click_rules.py", "site_check.py", "site_gate.py", "site_measures.py", "site_window.py", "run.sh")
SHIPPED_FROM_THE_HUB = "public_proxy.py"
STAND_INS = {
    "python3": """#!/bin/sh
[ "$1" != -c ] || exit "${NO_VENV:-0}"
mkdir -p "$3/bin"
cat > "$3/bin/pip" <<'PIP'
#!/bin/sh
echo "$*" >> "$LOGS/pip"
[ -z "${PIP_FAILS:-}" ] || exit 1
touch "$(dirname "$0")/playwright-is-here"
PIP
cat > "$3/bin/python" <<'PYTHON'
#!/bin/sh
[ -e "$(dirname "$0")/playwright-is-here" ]
PYTHON
chmod +x "$3/bin/pip" "$3/bin/python"
""",
    "systemctl": """#!/bin/sh
echo "$*" >> "$LOGS/systemctl"
case "$*" in
  *show-environment*) exit "${NO_USER_MANAGER:-0}" ;;
  *is-active*) [ -e "$LOGS/active" ] ;;
  *restart*) [ -n "${WILL_NOT_START:-}" ] || touch "$LOGS/active" ;;
  *disable*) rm -f "$LOGS/active" ;;
esac
""",
    "pgrep": """#!/bin/sh
[ -z "${RUNNING:-}" ] || echo "$RUNNING"
""",
    "pkill": """#!/bin/sh
echo "$*" >> "$LOGS/pkill"
""",
}


@pytest.fixture
def pc(tmp_path):
    source, home, logs, tools = (tmp_path / name for name in ("source", "home", "logs", "tools"))
    for folder in (source, home, logs, tools):
        folder.mkdir()
    chrome = tmp_path / "google-chrome"
    chrome.write_text("")
    chrome.chmod(0o755)
    for name in SHIPPED:
        shutil.copy(HERE / name, source / name)
    (tmp_path / "hub").mkdir()
    shutil.copy(HERE.parent / "hub" / SHIPPED_FROM_THE_HUB, tmp_path / "hub" / SHIPPED_FROM_THE_HUB)
    script = source / "setup-browser"
    script.write_text(script.read_text().replace("CHROME=/usr/bin/google-chrome", f"CHROME={chrome}"))
    for name, body in STAND_INS.items():
        (tools / name).write_text(body)
        (tools / name).chmod(0o755)
    environment = {**os.environ, "HOME": str(home), "LOGS": str(logs), "PATH": f"{tools}:{os.environ['PATH']}"}

    def run(*words, script=script, **settings):
        return subprocess.run(["sh", str(script), *words], env={**environment, **settings}, capture_output=True, text=True,
                              timeout=60)

    def calls(tool):
        log = logs / tool
        return log.read_text().splitlines() if log.exists() else []

    return SimpleNamespace(run=run, calls=calls, home=home, chrome=chrome, tools=tools, source=source,
                           agent=home / ".local/browser-agent", unit=home / ".config/systemd/user/arty-browser.service")


def wait_until_open(pid: int, name: str) -> None:
    until = time.monotonic() + 10
    while not any(path.is_symlink() and os.readlink(path).endswith(name) for path in Path(f"/proc/{pid}/fd").iterdir()):
        assert time.monotonic() < until, f"process {pid} never opened {name}"
        time.sleep(0.02)


def everything_in(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def imported_by(source: str) -> set[str]:
    return set(re.findall(r"^(?:import|from) (\w+)", source, re.MULTILINE))


def test_every_module_the_agent_needs_is_put_beside_it(pc):
    assert pc.run().returncode == 0
    own = {path.stem for folder in (HERE, HERE.parent / "hub") for path in folder.glob("*.py")}
    left, there = {"browser_agent"}, set()
    while left:
        name = left.pop()
        there.add(name)
        left |= (imported_by((pc.agent / f"{name}.py").read_text()) & own) - there
    assert {"site_check", "site_gate", "site_measures", "site_window", "public_proxy"} <= there


def test_a_new_pc_gets_the_folder_the_environment_and_a_running_service(pc):
    done = pc.run()
    assert done.returncode == 0, done.stderr
    assert {path.name for path in pc.agent.iterdir()} >= {*SHIPPED, "venv"}
    assert stat.S_IMODE(pc.agent.stat().st_mode) == 0o700
    assert pc.calls("pip") == [f"install -q -r {pc.agent}/requirements-browser.txt"]
    assert "ExecStart=/bin/sh %h/.local/browser-agent/run.sh" in pc.unit.read_text()
    assert [call for call in pc.calls("systemctl") if "is-active" not in call and "show" not in call] == [
        "--user daemon-reload", "--user enable --quiet arty-browser.service", "--user restart arty-browser.service"]


def test_every_package_is_pinned_to_one_version():
    pins = (HERE / "requirements-browser.txt").read_text().splitlines()
    assert pins and all(re.fullmatch(r"[\w-]+==[\d.]+", pin) for pin in pins)


def test_a_second_run_installs_nothing_and_only_restarts_the_agent(pc):
    pc.run()
    done = pc.run()
    assert done.returncode == 0, done.stderr
    assert len(pc.calls("pip")) == 1
    assert sum("restart" in call for call in pc.calls("systemctl")) == 1
    assert len(pc.calls("pkill")) == 1


def test_an_update_brings_new_code_and_packages_and_keeps_the_settings(pc):
    pc.run()
    (pc.agent / "token").write_text("made up token")
    (pc.agent / "selectors.json").write_text("{}")
    (pc.source / "web_host.py").write_text("changed = True\n")
    (pc.source / "requirements-browser.txt").write_text("playwright==0.0.1\n")
    (pc.source / "run.sh").write_text("#!/bin/sh\n")
    done = pc.run()
    assert done.returncode == 0, done.stderr
    assert (pc.agent / "web_host.py").read_text() == "changed = True\n"
    assert len(pc.calls("pip")) == 2
    assert sum("restart" in call for call in pc.calls("systemctl")) == 2
    assert ((pc.agent / "token").read_text(), (pc.agent / "selectors.json").read_text()) == ("made up token", "{}")


def test_it_sets_up_from_its_own_folder_the_way_deploy_runs_it(pc):
    pc.agent.mkdir(parents=True)
    for name in SHIPPED:
        shutil.copy(pc.source / name, pc.agent / name)
    done = pc.run(script=pc.agent / "setup-browser")
    assert done.returncode == 0, done.stderr
    assert pc.unit.is_file() and (pc.agent / "venv").is_dir()


def test_everything_missing_is_named_at_once_and_nothing_is_changed(pc):
    pc.chrome.unlink()
    done = pc.run(NO_VENV="1", NO_USER_MANAGER="1")
    assert done.returncode == 1
    for part in ("nothing was set up", "Google Chrome", "python3-venv", "systemd for this user"):
        assert part in done.stderr
    assert everything_in(pc.home) == []


@pytest.mark.parametrize("words", [(), ("remove",)])
def test_root_is_refused(pc, words):
    (pc.tools / "id").write_text("#!/bin/sh\necho 0\n")
    (pc.tools / "id").chmod(0o755)
    done = pc.run(*words)
    assert done.returncode == 1 and "not as root" in done.stderr
    assert everything_in(pc.home) == []


def test_an_unknown_word_changes_nothing(pc):
    assert pc.run("removed").returncode == 1
    assert everything_in(pc.home) == []


def test_a_failed_download_is_told_and_the_next_run_finishes(pc):
    done = pc.run(PIP_FAILS="1")
    assert done.returncode == 1 and "could not be installed" in done.stderr
    assert not pc.unit.exists()
    assert pc.run().returncode == 0
    assert pc.unit.exists()


def test_a_service_that_does_not_start_is_told(pc):
    done = pc.run(WILL_NOT_START="1")
    assert done.returncode == 1 and "did not start" in done.stderr


def test_a_pc_that_starts_run_sh_another_way_gets_no_second_loop(pc):
    autostart = pc.home / ".config/autostart/agent.desktop"
    autostart.parent.mkdir(parents=True)
    autostart.write_text(f"[Desktop Entry]\nExec={pc.agent}/run.sh\n")
    done = pc.run()
    assert done.returncode == 0, done.stderr
    assert str(autostart) in done.stdout
    assert not pc.unit.exists()
    assert (pc.agent / "browser_agent.py").exists() and len(pc.calls("pkill")) == 1


def test_a_loop_already_running_gets_no_second_one(pc):
    done = pc.run(RUNNING="4242")
    assert done.returncode == 0 and "process 4242" in done.stdout
    assert not pc.unit.exists()


@pytest.mark.parametrize("shell", ["sh", "bash"])
@pytest.mark.parametrize("place", ["agent", "source"])
def test_a_loop_started_from_its_own_folder_gets_no_second_one(pc, shell, place):
    pc.run()
    pc.run("remove")
    pc.agent.mkdir(parents=True, exist_ok=True)
    shutil.copy(pc.source / "run.sh", pc.agent / "run.sh")
    (pc.tools / "pgrep").unlink()
    loop = subprocess.Popen([shell, "./run.sh"], cwd=getattr(pc, place), env={**os.environ, "HOME": str(pc.home)}, start_new_session=True,
                            stderr=subprocess.DEVNULL)
    try:
        wait_until_open(loop.pid, "run.sh")
        for _ in range(2):
            done = pc.run()
            assert done.returncode == 0, done.stderr
            assert f"process {loop.pid} already starts run.sh" in done.stdout
            assert not pc.unit.exists()
        assert f"process {loop.pid}" in pc.run("remove").stderr
    finally:
        os.killpg(loop.pid, signal.SIGKILL)
        loop.wait()


def test_another_program_called_run_sh_is_no_loop(pc):
    (pc.tools / "pgrep").unlink()
    (pc.source / "other").mkdir()
    (pc.source / "other/run.sh").write_text("while true; do sleep 1; done\n")
    other = subprocess.Popen(["sh", "./run.sh"], cwd=pc.source / "other", start_new_session=True)
    try:
        wait_until_open(other.pid, "run.sh")
        assert pc.run().returncode == 0
        assert pc.unit.is_file()
    finally:
        os.killpg(other.pid, signal.SIGKILL)
        other.wait()


def test_an_environment_made_by_hand_is_kept(pc):
    pc.run()
    (pc.agent / "venv/.arty-requirements").unlink()
    done = pc.run()
    assert done.returncode == 0 and "kept the Python environment" in done.stdout
    assert len(pc.calls("pip")) == 1


def test_removing_takes_the_program_away_and_names_what_stays(pc):
    pc.run()
    (pc.agent / "token").write_text("made up token")
    profile = pc.home / ".browser-profile"
    profile.mkdir()
    done = pc.run("remove")
    assert done.returncode == 0, done.stderr
    assert "--user disable --now arty-browser.service" in pc.calls("systemctl")
    assert not pc.unit.exists()
    assert everything_in(pc.agent) == ["token"]
    assert f"  {pc.agent}\n" in done.stdout and f"  {profile}\n" in done.stdout


def test_removing_twice_or_before_a_setup_is_harmless(pc):
    assert pc.run("remove").returncode == 0
    pc.run()
    assert pc.run("remove").returncode == 0
    assert not pc.agent.exists()
    assert pc.run("remove").returncode == 0


def test_removing_stops_while_something_else_starts_run_sh(pc):
    pc.run(RUNNING="4242")
    done = pc.run("remove", RUNNING="4242")
    assert done.returncode == 1 and "process 4242" in done.stderr
    assert (pc.agent / "browser_agent.py").exists()
