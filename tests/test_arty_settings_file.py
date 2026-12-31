import fcntl
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "arty-settings-file"
GIANT = 1 << 40
SAVERS = 3
TRIES = 40
SAVER = """
import pathlib, sys, time
import settings_file
path, name, stop = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3])
while not stop.exists():
    settings_file.change(path, lambda raw: {**raw, name: raw[name] + 1})
    print("saved", flush=True)
    time.sleep(0.01)
"""


def ran(*words: str, given: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, words)], input=given, capture_output=True, text=True, timeout=10)


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "brain.json"
    path.write_text('{"model": "main"}')
    path.chmod(0o640)
    return path


def swapped(settings: Path, kind: str) -> None:
    outside = settings.with_name("outside")
    outside.write_text("only root may read this")
    settings.unlink()
    if kind == "link":
        settings.symlink_to(outside)
    elif kind == "second name":
        os.link(outside, settings)
    elif kind == "pipe":
        os.mkfifo(settings)
    elif kind == "folder":
        settings.mkdir()
    elif kind == "giant":
        settings.touch()
        os.truncate(settings, GIANT)


def test_a_plain_file_is_read_as_it_is(settings):
    done = ran("read", settings)
    assert (done.returncode, done.stdout) == (0, '{"model": "main"}')


@pytest.mark.parametrize("kind", ["link", "second name", "pipe", "folder", "giant", "missing"])
def test_anything_but_a_plain_file_is_refused_at_once(settings, kind):
    swapped(settings, kind)
    done = ran("read", settings)
    assert (done.returncode, done.stdout) == (1, "")
    assert "can't be used as a settings file" in done.stderr


def test_a_device_is_refused():
    done = ran("read", "/dev/zero")
    assert (done.returncode, done.stdout) == (1, "") and "not a plain file" in done.stderr


def test_a_folder_that_is_a_link_is_refused(settings, tmp_path):
    way = tmp_path / "way"
    way.symlink_to(tmp_path)
    assert ran("read", way / settings.name).returncode == 1
    assert ran("save", way / settings.name, given="{}").returncode == 1
    assert json.loads(settings.read_text()) == {"model": "main"}


def test_saving_keeps_the_mode_or_sets_the_one_asked_for(settings):
    assert ran("save", settings, given='{"model": "other"}').returncode == 0
    assert (settings.read_text(), stat.S_IMODE(settings.stat().st_mode)) == ('{"model": "other"}', 0o640)
    assert ran("save", "--mode", "600", settings, given="{}").returncode == 0
    assert stat.S_IMODE(settings.stat().st_mode) == 0o600
    assert ran("save", settings.with_name("new.json"), given="{}").returncode == 0
    assert stat.S_IMODE(settings.with_name("new.json").stat().st_mode) == 0o600


@pytest.mark.parametrize("kind", ["link", "second name", "pipe"])
def test_saving_replaces_the_name_and_never_writes_through_it(settings, kind):
    swapped(settings, kind)
    assert ran("save", settings, given="{}").returncode == 0
    assert settings.read_text() == "{}" and not settings.is_symlink()
    assert settings.with_name("outside").read_text() == "only root may read this"


def test_saving_over_a_folder_fails_and_leaves_nothing_behind(settings, tmp_path):
    swapped(settings, "folder")
    assert ran("save", settings, given="{}").returncode == 1
    assert sorted(path.name for path in tmp_path.rglob("*")) == ["brain.json", "outside"]


def in_a_user_namespace(words: str, *arguments) -> subprocess.CompletedProcess:
    return subprocess.run(["unshare", "--user", "--map-root-user", "--map-auto", "sh", "-c", words, sys.executable, str(SCRIPT), *map(str, arguments)],
                          capture_output=True, text=True, timeout=30)


GIVES_A_FILE_AWAY = 'file=$(mktemp) && chown 990:991 "$file"; given=$?; chown 0:0 "$file"; rm -f "$file"; exit $given'


@pytest.mark.skipif(not shutil.which("unshare") or in_a_user_namespace(GIVES_A_FILE_AWAY).returncode != 0, reason="needs a user namespace that may give files away")
def test_root_reads_what_the_account_owns_and_saves_it_as_the_accounts(settings, tmp_path):
    folder = tmp_path / "live-settings"
    folder.mkdir()
    (folder / "brain.json").write_text("{}")
    (folder / "theirs.json").write_text("someone else's")
    words = ('chown 990:991 "$2" "$2/brain.json"; chown 1234 "$2/theirs.json"; "$0" -I "$1" read "$2/brain.json"; '
             'echo "[1]" | "$0" -I "$1" save "$2/brain.json"; stat -c " %u:%g" "$2/brain.json"; "$0" -I "$1" read "$2/theirs.json"; echo "ended $?"; chown -R 0:0 "$2"')
    done = in_a_user_namespace(words, folder)
    assert done.stdout.splitlines() == ["{} 990:991", "ended 1"], done.stderr
    assert "belongs to someone else" in done.stderr
    assert (folder / "brain.json").read_text() == "[1]\n"


@pytest.mark.parametrize("action", ["read", "save"])
def test_a_disk_that_never_answers_holds_nobody_up(settings, action):
    words = ("import importlib.machinery, sys, time\n"
             "script = importlib.machinery.SourceFileLoader('settings_file', sys.argv[1]).load_module()\n"
             "assert 0 < script.MOST_SECONDS <= 60\n"
             "script.MOST_SECONDS = 1\n"
             "script.content_of = script.save = lambda *ignored: time.sleep(20)\n"
             "sys.exit(script.main(sys.argv[2:]))\n")
    done = subprocess.run([sys.executable, "-I", "-B", "-W", "ignore", "-c", words, str(SCRIPT), action, str(settings)], input="{}", capture_output=True, text=True, timeout=15)
    assert done.returncode == -signal.SIGALRM, done.stderr
    assert settings.read_text() == '{"model": "main"}'


@pytest.fixture
def lock_of_another(settings):
    handle = os.open(settings.parent, os.O_RDONLY)
    fcntl.flock(handle, fcntl.LOCK_EX)
    yield handle
    os.close(handle)


def test_one_setting_is_changed_and_the_rest_stays(settings):
    settings.write_text('{"model": "main", "user_name": "Zo\u00eb", "deep": {"a": [1]}}')
    assert ran("set", settings, "settings_in_apps", "false").returncode == 0
    assert json.loads(settings.read_text()) == {"model": "main", "user_name": "Zo\u00eb", "deep": {"a": [1]}, "settings_in_apps": False}
    assert stat.S_IMODE(settings.stat().st_mode) == 0o640


@pytest.mark.parametrize(("content", "words"), [("[]", ["model", "1"]), ("{broken", ["model", "1"]), ("{}", ["model", "not json"]), ("{}", ["model"])])
def test_what_can_not_be_set_changes_nothing(settings, content, words):
    settings.write_text(content)
    done = ran("set", settings, *words)
    assert done.returncode != 0 and done.stderr and "Traceback" not in done.stderr
    assert settings.read_text() == content


def test_a_change_waits_for_the_lock_and_reading_does_not(settings, lock_of_another):
    assert ran("read", settings).stdout == '{"model": "main"}'
    waiting = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "set", str(settings), "model", '"other"'])
    with pytest.raises(subprocess.TimeoutExpired):
        waiting.wait(timeout=1)
    assert json.loads(settings.read_text()) == {"model": "main"}
    fcntl.flock(lock_of_another, fcntl.LOCK_UN)
    assert waiting.wait(timeout=10) == 0
    assert json.loads(settings.read_text()) == {"model": "other"}


@pytest.mark.parametrize("words", [["save"], ["set", "model", "1"]])
def test_waiting_ends_with_a_plain_message(settings, tmp_path, lock_of_another, words):
    quick = tmp_path / "quick"
    quick.write_text(SCRIPT.read_text().replace("MOST_SECONDS_WAITED = 10", "MOST_SECONDS_WAITED = 1"))
    command = [sys.executable, "-I", str(quick), words[0], str(settings), *words[1:]]
    done = subprocess.run(command, input="{}", capture_output=True, text=True, timeout=8)
    assert (done.returncode, done.stderr.count("\n")) == (1, 1) and "nothing was changed. Try again in a moment" in done.stderr
    assert json.loads(settings.read_text()) == {"model": "main"}


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="only Linux shows who holds a lock")
def test_the_message_names_the_program_that_holds_the_lock(settings, tmp_path, lock_of_another):
    quick = tmp_path / "quick"
    quick.write_text(SCRIPT.read_text().replace("MOST_SECONDS_WAITED = 10", "MOST_SECONDS_WAITED = 1"))
    done = subprocess.run([sys.executable, "-I", str(quick), "set", str(settings), "model", "1"], capture_output=True, text=True, timeout=8)
    assert f", process {os.getpid()}) is changing Arty's settings file" in done.stderr


def test_the_brain_finds_the_holder_by_the_same_rules():
    ours, brains = SCRIPT.read_text(), (ROOT / "brain" / "settings_file.py").read_text()
    for start, end in (("def name_of_the_program", "\n\n\ndef "), ("def who_holds", "\n\n\ndef "), ("RUNS_A_FILE =", "\nPLAIN_NAME"), ("PLAIN_NAME =", "\n")):
        rule = ours[ours.index(start):]
        assert rule[:rule.index(end)] + end in brains


def test_the_holder_of_the_lock_can_save(settings, lock_of_another):
    assert ran("save", "--lock-held", settings, given="{}").returncode == 0
    assert settings.read_text() == "{}"


@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
def test_off_stays_off_while_the_brain_saves(settings, tmp_path):
    names, stop = [f"saver_{number}" for number in range(SAVERS)], tmp_path / "stop"
    settings.write_text(json.dumps(dict.fromkeys(names, 0)))
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "brain"), "BRAIN_CONFIG": str(settings)}
    savers = [subprocess.Popen([sys.executable, "-c", SAVER, str(settings), name, str(stop)], env=environment, stdout=subprocess.DEVNULL) for name in names]
    came_back = 0
    try:
        for _ in range(TRIES):
            assert ran("set", settings, "settings_in_apps", "true").returncode == 0
            done = subprocess.run(["sh", str(ROOT / "bin" / "ai-app-settings"), "off"], env=environment, capture_output=True, text=True, timeout=30)
            assert (done.returncode, done.stdout) == (0, "Changing Arty's settings from the apps is off now.\n"), done.stderr
            seen, ends = json.loads(settings.read_text()), time.monotonic() + 20
            while any(json.loads(settings.read_text())[name] <= seen[name] + 1 for name in names) and time.monotonic() < ends:
                time.sleep(0.005)
            came_back += json.loads(settings.read_text())["settings_in_apps"] is not False
    finally:
        stop.touch()
        codes = [saver.wait(timeout=20) for saver in savers]
    assert (came_back, codes) == (0, [0] * SAVERS)


def test_a_file_that_is_replaced_while_it_is_read_is_no_refusal(settings, tmp_path):
    slow = tmp_path / "slow"
    replaced = "os.fdopen(descriptor, \"rb\") as handle:\n        os.replace(f'{name}.next', name, src_dir_fd=folder, dst_dir_fd=folder)"
    slow.write_text(SCRIPT.read_text().replace('os.fdopen(descriptor, "rb") as handle:', replaced))
    settings.with_name(f"{settings.name}.next").write_text('{"model": "newer"}')
    done = subprocess.run([sys.executable, "-I", str(slow), "read", str(settings)], capture_output=True, text=True, timeout=8)
    assert (done.returncode, done.stdout) == (0, '{"model": "main"}'), done.stderr
    assert json.loads(settings.read_text()) == {"model": "newer"}
