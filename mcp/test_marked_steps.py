import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))

import pytest

import remote

pytestmark = pytest.mark.skipif(not (Path("/proc/self/stat").exists() and shutil.which("setsid")), reason="needs Linux")
SSH_THAT_RUNS_IT_HERE = '#!/bin/sh\nfor command; do :; done\nexec setsid sh -c "$command"\n'
WAIT_SECONDS = 10


@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "ssh").write_text(SSH_THAT_RUNS_IT_HERE)
    (tmp_path / "bin" / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("WORKSPACE_HOST", "desktop.invalid")
    monkeypatch.setattr(remote, "SETTINGS_FILE", str(tmp_path / "no-such.env"))
    monkeypatch.setattr(remote, "CONTROL_DIR", str(tmp_path / "control"))
    return tmp_path


def marks(home) -> list[str]:
    return sorted(mark.name.split(".")[0] for mark in (home / ".local/state/arty-steps").glob("*"))


def until(is_so) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while not is_so() and time.monotonic() < deadline:
        time.sleep(0.02)
    return is_so()


def test_a_step_is_marked_with_its_own_session_and_runs_as_before(home):
    code, output = remote.ssh('echo "$$ $(ls ~/.local/state/arty-steps)"; cat; exit 7', stdin=b"what was sent")
    session, mark, sent = output.decode().split(maxsplit=2)
    assert (code, sent) == (7, "what was sent")
    assert mark.split(".")[0] == session
    assert (home / ".local/state/arty-steps").stat().st_mode & 0o777 == 0o700


def test_what_the_owner_does_is_not_marked(home):
    assert remote.ssh("echo done", is_a_step=False) == (0, b"done\n")
    assert marks(home) == []


def test_the_mark_of_a_step_that_is_over_goes_and_that_of_what_it_left_running_stays(home):
    remote.ssh("true")
    left = remote.text("sleep 60 >/dev/null 2>&1 & echo $! $$")[1].split()
    try:
        last = remote.text("echo $$")[1].strip()
        assert marks(home) == sorted([left[1], last])
    finally:
        os.kill(int(left[0]), signal.SIGKILL)


def test_a_step_that_cannot_be_marked_is_not_run(home):
    (home / ".local").write_text("in the way")
    code, output = remote.text("touch ~/was-run")
    assert (code, output.strip()) == (1, remote.NOT_MARKED)
    assert not (home / "was-run").exists()


@pytest.mark.parametrize("name", ["999999999.x5", "0999999999.5", "999999999.5.5", "999999999.", ".5", "999999999", "notes.txt"])
def test_only_what_is_named_like_a_mark_is_cleared_away(home, name):
    folder = home / ".local/state/arty-steps"
    folder.mkdir(parents=True)
    for found in (name, "999999999.5"):
        (folder / found).touch()
    assert remote.ssh("true") == (0, b"")
    assert [(folder / found).exists() for found in (name, "999999999.5")] == [True, False]


def test_a_folder_of_marks_that_is_a_link_is_not_followed(home):
    (home / "elsewhere").mkdir()
    (home / "elsewhere" / "999999999.5").touch()
    (home / ".local/state").mkdir(parents=True)
    (home / ".local/state/arty-steps").symlink_to(home / "elsewhere")
    code, output = remote.text("touch ~/was-run")
    assert (code, output.strip()) == (1, remote.NOT_MARKED)
    assert [path.name for path in (home / "elsewhere").iterdir()] == ["999999999.5"]
    assert not (home / "was-run").exists()


def test_a_step_whose_start_is_not_known_is_not_run(home):
    (home / "bin" / "cut").write_text("#!/bin/sh\nexit 1\n")
    (home / "bin" / "cut").chmod(0o755)
    code, output = remote.text("touch ~/was-run")
    assert (code, output.strip()) == (1, remote.NOT_MARKED)
    assert not (home / "was-run").exists()


def test_a_place_that_does_not_close_is_killed(home, monkeypatch):
    (home / "bin" / "ssh").write_text(f"#!/bin/sh\nexec sleep {WAIT_SECONDS}\n")
    monkeypatch.setattr(remote, "SSH_GRACE_SECONDS", 0.2)
    began = time.monotonic()
    with remote.place_on_the_desktop() as place:
        pass
    assert place.returncode == -signal.SIGKILL
    assert time.monotonic() - began < WAIT_SECONDS / 2


def test_a_wait_gives_the_answer_and_leaves_its_place(home):
    assert remote.waited_for(lambda: until(lambda: marks(home)) and "an answer") == "an answer"
    with pytest.raises(ZeroDivisionError):
        remote.waited_for(lambda: 1 // 0)
    last = remote.text("echo $$")[1].strip()
    assert marks(home) == [last]


def test_a_wait_ends_with_its_place_and_the_work_goes_on(home):
    is_over, finished = threading.Event(), threading.Event()

    def work():
        is_over.wait(WAIT_SECONDS)
        finished.set()

    def end_the_place():
        if until(lambda: marks(home)):
            subprocess.run(["pkill", "-TERM", "-s", marks(home)[0]], check=False)
    ending = threading.Thread(target=end_the_place)
    ending.start()
    began = time.monotonic()
    with pytest.raises(remote.EndedOnTheDesktop):
        remote.waited_for(work)
    ending.join()
    assert time.monotonic() - began < WAIT_SECONDS / 2
    assert not finished.is_set()
    is_over.set()
    assert finished.wait(WAIT_SECONDS)
