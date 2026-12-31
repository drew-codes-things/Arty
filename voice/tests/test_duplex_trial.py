import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy
import pytest

HERE = Path(__file__).resolve().parent
TRIAL = HERE.parent / "duplex" / "trial"
sys.path[:0] = [str(HERE.parent / "assistant"), str(TRIAL)]

pytest.importorskip("aiohttp")

import measure
import room

PHRASES = json.loads((TRIAL / "phrases.json").read_text(encoding="utf-8"))


def case(kind, **found):
    return measure.Case(kind, {"kind": kind, "say": "hello"}, **found)


def run_trial(folder, *arguments, stdin=subprocess.DEVNULL, script=TRIAL / "trial.sh", **settings):
    env = {**os.environ, "TRIAL_PLACE": str(folder), "TRIAL_PYTHON": sys.executable, "TMPDIR": str(folder), **settings}
    return subprocess.Popen(["bash", str(script), *arguments], env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def leftovers(folder):
    return list(folder.glob("arty-duplex-trial.*"))


def until(ready, seconds=10):
    ends = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < ends
        time.sleep(0.02)


def services_running(port):
    found = subprocess.run(["bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{port}"], capture_output=True)
    return found.returncode == 0


def test_the_whole_trial_runs_with_the_stand_in_writes_one_table_and_leaves_nothing(tmp_path):
    report = tmp_path / "report.md"
    trial = run_trial(tmp_path, "--stand-in", str(report), TRIAL_KINDS="first_sound,claims", DUPLEX_PORT="18411")
    out, problems = trial.communicate(timeout=100)
    assert trial.returncode == 0, problems
    text = report.read_text(encoding="utf-8")
    assert len(re.findall(r"^\|---", text, re.M)) == 1 and "Made with the stand-in" in text
    row = next(line for line in text.splitlines() if line.startswith("| Time to the first sound"))
    assert len(re.findall(r"\d\.\d s, slowest", row)) == 2
    assert leftovers(tmp_path) == [] and not services_running(18411)


def test_a_trial_that_is_stopped_or_too_long_leaves_nothing_either(tmp_path):
    stopped = run_trial(tmp_path, "--stand-in", str(tmp_path / "a.md"), DUPLEX_PORT="18412")
    too_long = run_trial(tmp_path, "--stand-in", str(tmp_path / "b.md"), DUPLEX_PORT="18413", TRIAL_MINUTES="0.1")
    time.sleep(3)
    assert len(leftovers(tmp_path)) == 2
    stopped.send_signal(signal.SIGTERM)
    stopped.communicate(timeout=30)
    _, problems = too_long.communicate(timeout=40)
    assert stopped.returncode == 130 and too_long.returncode == 124 and "stopped after" in problems
    assert leftovers(tmp_path) == [] and not services_running(18412) and not services_running(18413)


@pytest.mark.parametrize("minutes", ["0", "0.0", "0.05", "00", "111", "9999", "-1", "1e3", "", "ten", "1m", "0x10", "1.234"])
def test_a_trial_has_a_lowest_and_a_highest_time(tmp_path, minutes):
    trial = run_trial(tmp_path, "--stand-in", str(tmp_path / "report.md"), TRIAL_MINUTES=minutes)
    _, problems = trial.communicate(timeout=10)
    assert trial.returncode == 1 and "from 0.1 to 110" in problems and leftovers(tmp_path) == []


def with_tools(folder, **scripts):
    tools = folder / "tools"
    tools.mkdir()
    for name, text in scripts.items():
        (tools / name).write_text(f"#!/bin/bash\n{text}\n")
        (tools / name).chmod(0o755)
    return f"{tools}{os.pathsep}{os.environ['PATH']}"


def test_the_time_is_kept_by_a_stop_and_then_a_hard_one(tmp_path):
    path = with_tools(tmp_path, timeout=f'echo "$@" > "{tmp_path}/asked"')
    trial = run_trial(tmp_path, "--stand-in", str(tmp_path / "report.md"), PATH=path, TRIAL_MINUTES="08")
    assert trial.communicate(timeout=10) and trial.returncode == 0
    assert (tmp_path / "asked").read_text().startswith("--signal=TERM --kill-after=30 08m bash ")


def test_a_second_stop_while_it_cleans_up_still_removes_everything(tmp_path):
    path = with_tools(tmp_path, rm=f'touch "{tmp_path}/removing"; sleep 1; exec /bin/rm "$@"', timeout="sleep 30")
    trial = run_trial(tmp_path, "--stand-in", str(tmp_path / "report.md"), PATH=path)
    until(lambda: leftovers(tmp_path))
    time.sleep(0.2)
    trial.send_signal(signal.SIGTERM)
    until((tmp_path / "removing").exists)
    for second in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        trial.send_signal(second)
        time.sleep(0.1)
    trial.communicate(timeout=40)
    assert trial.returncode == 130 and leftovers(tmp_path) == []


def test_it_works_in_a_home_of_its_own_and_prints_no_secret(tmp_path):
    path = with_tools(tmp_path, python=f'echo "$HOME|$DUPLEX_SECRET|$ARTY_API_KEY" >> "{tmp_path}/seen"; [[ "$1" != *service.py ]] || sleep 1; touch "{tmp_path}/report.md"')
    trial = run_trial(tmp_path, "--stand-in", str(tmp_path / "report.md"), PATH=path, TRIAL_PYTHON="python", HOME=str(tmp_path / "real"))
    printed = "".join(trial.communicate(timeout=20))
    seen = [row.split("|") for row in (tmp_path / "seen").read_text().splitlines()]
    assert len(seen) == 2 and all(home.startswith(f"{tmp_path}/arty-duplex-trial.") for home, _, _ in seen)
    secret, brain_key = seen[0][1:]
    assert len(secret) == 48 and secret != brain_key and secret not in printed


ONLY_THE_LOOK = f'[[ "$1" != *look_desk.py ]] || exec "{sys.executable}" "$@"'


@pytest.mark.parametrize("answer", ["", "no\n"])
def test_a_real_trial_asks_before_it_fetches_anything(tmp_path, answer):
    called = f'touch "{tmp_path}/called"'
    path = with_tools(tmp_path, uv=called, curl=called, df="echo Avail; echo 99G", **{"nvidia-smi": "echo 20000", "python3.12": f'{ONLY_THE_LOOK}; {called}'})
    trial = run_trial(tmp_path, str(tmp_path / "report.md"), PATH=path, stdin=subprocess.PIPE)
    out, problems = trial.communicate(answer, timeout=20)
    assert trial.returncode == 1 and "nothing was installed" in problems
    assert "Haru-4B" in out and "fetch-models.sh" in out and "brain/ beside voice/" in out
    assert not (tmp_path / "called").exists() and leftovers(tmp_path) == []


@pytest.mark.parametrize("option, brain", [("--stand-in", []), ("--yes", []), ("--yes", ["voice_talk.py"])])
def test_without_the_modules_of_the_brain_it_stops_before_it_fetches_anything(tmp_path, option, brain):
    shutil.copytree(TRIAL.parent, tmp_path / "copy" / "voice" / "duplex", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "copy" / "brain").mkdir()
    for name in brain:
        shutil.copy(TRIAL.parents[2] / "brain" / name, tmp_path / "copy" / "brain")
    called = f'touch "{tmp_path}/called"'
    path = with_tools(tmp_path, uv=called, curl=called, df="echo Avail; echo 99G", **{"nvidia-smi": "echo 20000", "python3.12": f"{ONLY_THE_LOOK}; {called}"})
    trial = run_trial(tmp_path, option, str(tmp_path / "report.md"), script=tmp_path / "copy" / "voice" / "duplex" / "trial" / "trial.sh", PATH=path)
    _, problems = trial.communicate(timeout=60)
    assert trial.returncode == 1 and f"{tmp_path}/copy/brain" in problems and "beside voice/" in problems
    assert not (tmp_path / "called").exists() and not (tmp_path / "report.md").exists() and leftovers(tmp_path) == []


def test_it_never_writes_over_a_report_and_asks_for_one(tmp_path):
    report = tmp_path / "report.md"
    report.write_text("mine")
    there = run_trial(tmp_path, "--stand-in", str(report))
    unnamed = run_trial(tmp_path)
    assert "already" in there.communicate(timeout=10)[1] and "usage" in unnamed.communicate(timeout=10)[1]
    assert there.returncode and unnamed.returncode and report.read_text() == "mine" and leftovers(tmp_path) == []


@pytest.mark.parametrize("smi, words", [("exit 1", "no graphics card"), ("echo 4000", "4000 MB free")])
def test_without_a_card_with_room_nothing_is_installed(tmp_path, smi, words):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name, text in {"nvidia-smi": smi, "uv": f'touch "{tmp_path}/called"', "curl": f'touch "{tmp_path}/called"'}.items():
        (tools / name).write_text(f"#!/bin/sh\n{text}\n")
        (tools / name).chmod(0o755)
    trial = run_trial(tmp_path, str(tmp_path / "report.md"), PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
    _, problems = trial.communicate(timeout=20)
    assert trial.returncode == 1 and words in problems
    assert not (tmp_path / "called").exists() and leftovers(tmp_path) == []


def test_every_kind_has_phrases_and_a_place_in_the_table():
    assert {phrase["kind"] for phrase in PHRASES} == set(measure.KINDS) == set(measure.TITLES) == set(measure.HOW_READ)
    assert all(phrase.get("then") for phrase in PHRASES if phrase["kind"] in ("talk_over", "next_sound"))


def test_the_table_tells_failures_apart_from_results():
    live = [case("first_sound", seconds=1.0), case("first_sound", seconds=3.0), case("first_sound", problem="TimeoutError")]
    text = measure.report({measure.LIVE: live, measure.NORMAL: [case("first_sound", problem="OSError")]}, False, 1)
    row = next(line for line in text.splitlines() if line.startswith("| Time to the first sound"))
    assert "2.0 s, slowest 3.0 s (1 of 3 failed: TimeoutError)" in row and "not measured (1 of 1 failed: OSError)" in row
    assert "stand-in" not in text


def test_the_room_counts_only_new_beginnings_and_real_quiet():
    made = room.Room()
    made.was_audible = [False] * 5 + [True] * 10 + [False] * 4 + [True] * 10 + [False] * 20 + [True] * 5
    assert made.starts_after(0) == 2 and made.starts_after(29) == 1


def test_the_room_brings_the_voice_back_as_an_echo():
    made = room.Room(has_echo=True)
    made.to_play = numpy.full(room.TICK * 2, 0.5)
    heard = [numpy.abs(numpy.frombuffer(made.tick(), "<i2")).max() for _ in range(room.ECHO_DELAY_TICKS + 3)]
    assert heard[0] == 0 and heard[room.ECHO_DELAY_TICKS] > 5000 and heard[-1] == 0
