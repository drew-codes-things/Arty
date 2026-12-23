import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "arty-settings-file"
GIANT = 1 << 40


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
