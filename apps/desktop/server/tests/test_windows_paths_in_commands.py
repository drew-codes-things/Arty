import math
import ntpath
import os
import sys
import time
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, guard_windows, trusted_projects
from test_private_files_in_commands import ASKS, REFUSED, RUNS, gate, git, home, needs_git, on_platform

pytestmark = [pytest.mark.usefixtures("all_of_home_has_a_yes"), needs_git]
on_real_windows = pytest.mark.skipif(sys.platform != "win32", reason="needs the paths of a real Windows")
ROUNDS_THAT_SHOW_LATE_TIMES = 60
LOOKS_AT_A_PATH = ("lexists", "exists", "isfile", "isdir", "islink", "realpath")


@pytest.fixture
def windows_home(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    (home / ".env").write_text("TOKEN=made-up\n")
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_rsa").write_text("made-up\n")
    (home / ".gitconfig").write_text("[user]\n\tname = t\n")
    (home / "notes.txt").write_text("milk\n")
    return home


@pytest.fixture
def looked_at(monkeypatch):
    seen = []

    def noting(look):
        def looks(path, *args, **options):
            if str(path).replace("\\", "/").startswith("//"):
                seen.append(str(path))
                return str(path) if look is realpath else False
            return look(path, *args, **options)
        return looks

    realpath = os.path.realpath
    for name in LOOKS_AT_A_PATH:
        monkeypatch.setattr(os.path, name, noting(getattr(os.path, name)))
    return seen


def asks(line):
    return computer.needs_ok("computer_run_command", {"command": line, "cwd": "~"}, set()) is not None


@pytest.mark.parametrize("line", [
    "gc //server/share/notes.txt", "dir //server/share", 'gc "//server/share/notes.txt"', r"gc \\server\share\notes.txt",
    "gc -Path://server/share/notes.txt", "gc FileSystem://server/share/notes.txt", "cd //server/share; dir",
    "git -C //server/share status", "git -C//server/share status", "gc //./PhysicalDrive0", "gc //./pipe/x",
    r"gc \??\UNC\server\share\x", "gc -Path:/??/UNC/server/share/x", 'gc /"/server/share/x"', "git -C//server/share log", "findstr /d://server/share x a.txt"])
def test_a_place_on_another_machine_or_a_device_asks_and_is_not_looked_at_before_the_yes(windows_home, looked_at, line):
    assert asks(line)
    assert looked_at == []


@pytest.mark.parametrize("line", ["curl.exe -s https://example.com/a", "irm https://example.com/a"])
def test_a_web_address_is_not_looked_for_on_the_network_as_a_folder(windows_home, looked_at, line):
    assert not asks(line)
    assert looked_at == []


@on_real_windows
def test_the_file_tools_refuse_another_machine_without_looking(windows_home, monkeypatch):
    monkeypatch.setattr(Path, "resolve", lambda path, strict=False: pytest.fail(f"looked at {path}"))
    for path in (r"\\server\share\notes.txt", "//server/share/notes.txt"):
        with pytest.raises(ValueError, match="outside their home folder"):
            computer._path(path)


def test_the_file_tools_look_at_nothing_on_another_machine(monkeypatch):
    class NeverLookedAt(PureWindowsPath):
        def resolve(self, strict=False):
            pytest.fail(f"looked at {self}")

    monkeypatch.setattr(computer, "Path", NeverLookedAt)
    monkeypatch.setattr(computer, "HOME", NeverLookedAt(r"C:\Users\made-up"))
    with pytest.raises(ValueError, match="outside their home folder"):
        computer._path(r"\\server\share\notes.txt")


def test_a_home_on_another_machine_is_still_their_home(monkeypatch):
    class Unresolved(PureWindowsPath):
        def resolve(self, strict=False):
            return self

    monkeypatch.setattr(computer, "Path", Unresolved)
    monkeypatch.setattr(computer, "HOME", Unresolved(r"\\server\people\made-up"))
    assert computer._path(r"\\server\people\made-up\notes.txt").name == "notes.txt"


def test_a_stream_is_taken_off_a_path_and_its_drive_is_not():
    assert guard_windows.without_streams("C:/me/.env:x") == "C:/me/.env"
    assert guard_windows.without_streams(r"C:\me:x\.env::$DATA") == r"C:\me\.env"


def test_the_objects_of_git_are_not_looked_through(windows_home):
    project = str(windows_home / "proj")
    seen = computer._subtree_stamps(project, computer._DEEP_CHANGE_DEPTH, computer.MOST_CHECKED_ENTRIES)
    objects = os.path.join(project, ".git", "objects")
    assert objects in seen and os.path.join(project, ".git", "HEAD") in seen
    assert [path for path in seen if path.startswith(objects + os.sep)] == []


@pytest.mark.parametrize("line", [
    "gc notes.txt:hidden", "type notes.txt:Zone.Identifier", "dir HKCU:/Software", "gc Function:prompt", "gc CON", "gc proj/NUL", "gc com1.txt",
    r"cd HKCU:\Software; dir", "sl Cert:", "gc notes.txt -Stream hidden", "gc notes.txt -s hidden", "gi notes.txt -Stream:hidden"])
def test_a_stream_a_device_and_a_drive_that_holds_no_files_ask(windows_home, line):
    assert gate(line) == ASKS


@pytest.mark.parametrize("line", [
    r"gc Z:\notes.txt", "gc Z:notes.txt", "dir z:", "cd Z:; dir", r"gc -Path:Z:\notes.txt", "git --git-dir=Z:/x status", "tree Z:/"])
def test_a_drive_that_is_neither_the_systems_nor_the_projects_asks(windows_home, line):
    assert gate(line) == ASKS


@pytest.mark.parametrize("line", ["git -C Z:/proj status", r"dir Z:\proj", "gc Z:notes.txt"])
def test_a_drive_with_a_project_they_said_yes_to_is_an_ordinary_one(windows_home, line):
    assert gate(line) == ASKS
    trusted_projects.allow({r"Z:\proj": {}})
    assert gate(line) == RUNS
    assert gate(line.replace("Z:", "Y:")) == ASKS
    trusted_projects.withdraw({r"Z:\proj"})
    assert gate(line) == ASKS


def test_the_drive_of_the_folder_a_line_runs_in_is_an_ordinary_one(windows_home):
    assert not computer._may_change_things("gc Z:/proj/notes.txt", "Z:/proj")
    assert computer._may_change_things("gc Y:/proj/notes.txt", "Z:/proj")


def test_their_home_is_known_while_a_line_runs_on_another_drive(windows_home, monkeypatch):
    monkeypatch.setattr(computer, "HOME", Path("Y:/made-up"))
    assert not computer._may_change_things("gc Y:/made-up/notes.txt", "Z:/proj")
    assert computer._may_change_things("gc X:/made-up/notes.txt", "Z:/proj")


@pytest.mark.parametrize("line", ["echo D:/x", r"echo D:\x", "write-host copied to D:/x", "dir; echo D:/x", "echo D:/x; dir", "Write-Output D:/x && dir"])
def test_a_drive_that_is_only_said_is_not_a_place(windows_home, line):
    assert gate(line) == RUNS


@pytest.mark.parametrize("line", [
    "echo D:/x | gc", "echo D:/x; gc D:/y", "gc D:/y; echo D:/x", "echo hi\ngc D:/y", "echo (gc D:/x)", 'echo "$(gc D:/x)"', "echo //server/share/x",
    "echo D:/x > D:/y", "gc echo D:/x", "echoes D:/x", "dir | echo D:/x | gc"])
def test_a_drive_beside_words_that_are_said_still_asks(windows_home, line):
    assert gate(line) != RUNS


@pytest.mark.parametrize("line,left", [
    ("ECHO D:/x", "ECHO /x"), ("echo d:/x", "echo /x"), ("dir\necho D:/x", "dir\necho /x"), ("dir && echo D:/x", "dir && echo /x"),
    ("echo D:/x\ndir", "echo /x\ndir"), ("echo D:/x && dir", "echo /x && dir"), ("echo D:/x || dir", "echo /x || dir"),
    (" \techo\tD:/x", " \techo\t/x"), ("echo D:/x & dir", "echo D:/x & dir"), ("echo D:/x | gc", "echo D:/x | gc"),
    ("dir | echo D:/x", "dir | echo D:/x"), ("write-output D:/x", "write-output /x"), ("write-host D:/x", "write-host /x")])
def test_words_are_said_from_the_start_of_a_line_to_its_end(line, left):
    assert guard_windows.without_drives_only_said(line) == left


def test_words_said_inside_brackets_may_go_on_to_another_program():
    for line in ("(dir; echo D:/x; dir) | gc", "gc -Path {dir; echo D:/x; dir}", 'gc "a; echo D:/x; b"'):
        assert guard_windows.without_drives_only_said(line) == line
    assert guard_windows.without_drives_only_said("dir; echo D:/x; dir") == "dir; echo /x; dir"


@pytest.mark.parametrize("line", [
    "findstr /f:D:x a", "findstr /F:D:x a", "findstr /if:D:x a", "findstr /f:notes.txt a", "findstr /F:notes.txt a", "findstr /g:D:x notes.txt", "findstr /d:D:x a notes.txt",
    'findstr "/d:proj;D:x" a README.md', "findstr /g:notes.txt:hidden notes.txt"])
def test_findstr_asks_before_it_reads_places_hidden_in_a_switch(windows_home, line):
    assert gate(line) == ASKS


@pytest.mark.parametrize("line", ["findstr /g:notes.txt notes.txt", 'findstr "/d:proj;C:/made-up" a README.md', "findstr /d:proj a README.md", "findstr /c:D:x notes.txt", "findstr /s /i milk notes.txt"])
def test_findstr_at_home_still_runs_alone(windows_home, line):
    assert gate(line) == RUNS


@pytest.mark.parametrize("line", ["type notes.txt -Stream hidden", "cat notes.txt -Stream hidden", "get-item notes.txt -Stream hidden",
                                  "gi notes.txt -Stream hidden", "get-content notes.txt -Stream hidden"])
def test_every_name_of_the_readers_asks_for_a_stream(windows_home, line):
    assert gate(line.partition(" -Stream")[0]) == RUNS
    assert gate(line) == ASKS


@pytest.mark.parametrize("text,leaves", [("gc notes.d:/x", False), ("gc ad:/x", False), ("gc d:/x", True), ("gc ./d:/x", True)])
def test_letters_after_a_dot_or_a_letter_are_no_drive(text, leaves):
    assert guard_windows.leaves_the_drives(text, r"C:\me") == leaves


@pytest.mark.parametrize("drive,answer", [("C:", RUNS), ("c:", RUNS), ("Z:", ASKS)])
def test_the_drive_of_windows_itself_is_an_ordinary_one(windows_home, monkeypatch, drive, answer):
    monkeypatch.delenv("SystemDrive", raising=False)
    assert gate(f"gc {drive}/Windows/win.ini") == answer
    monkeypatch.setenv("SystemDrive", "Z:")
    assert gate("gc Z:/Windows/win.ini") == RUNS


def test_the_drive_of_their_home_is_an_ordinary_one():
    assert not guard_windows.leaves_the_drives(r"gc d:\me\notes.txt", r"D:\me")
    assert guard_windows.leaves_the_drives(r"gc E:\me\notes.txt", r"D:\me")
    assert not guard_windows.names_more_than_a_file("gc", ["d:notes.txt"], r"D:\me")


@pytest.mark.parametrize("line", ["gc .env:x", "gc .env::$DATA", "gc -Path:.env", "type .ssh/id_rsa:x"])
def test_a_private_file_stays_refused_with_a_stream_or_a_parameter_beside_it(windows_home, line):
    assert gate(line) == REFUSED


@pytest.mark.parametrize("line", [r"gc proj\.git\config", "type .gitconfig"])
def test_settings_of_git_ask_on_windows_too(windows_home, line):
    assert gate(line) == ASKS


@pytest.mark.parametrize("line", [
    "gc notes.txt", "gc -Path:notes.txt", "dir /a:h", 'sls "TODO: x" notes.txt', 'findstr "error: x" notes.txt', "Get-Date -Format HH:mm",
    "GC NOTES.TXT", "git -C proj show HEAD:README.md", "cd proj; dir", "dir -s proj"])
def test_everyday_lines_with_a_colon_still_run_alone(windows_home, line):
    if line.isupper() and sys.platform != "win32":
        (windows_home / "NOTES.TXT").write_text("milk\n")
    assert gate(line) == RUNS


def test_a_linked_worktree_asks_when_the_main_repository_could_start_a_program(windows_home):
    git(windows_home / "proj", "worktree", "add", "-q", str(windows_home / "tree"))
    assert gate("git -C tree diff") == RUNS
    git(windows_home / "proj", "config", "diff.external", "made-up-program")
    assert gate("git -C tree diff") == ASKS


@pytest.fixture
def slow_git(windows_home, monkeypatch):
    real_run = computer.subprocess.run

    def takes(seconds):
        def run(words, **options):
            limit = options.pop("timeout")
            time.sleep(min(seconds, limit))
            if seconds >= limit:
                raise computer.subprocess.TimeoutExpired(words, limit)
            return real_run(words, timeout=limit, **options)
        monkeypatch.setattr(computer.subprocess, "run", run)
    return takes


@pytest.mark.parametrize("platform,seconds,answer", [("win32", 0.4, RUNS), ("win32", 1.5, ASKS), ("linux", 0.4, ASKS)])
def test_a_slow_start_of_git_is_no_reason_to_ask_on_windows(windows_home, monkeypatch, slow_git, platform, seconds, answer):
    git(windows_home / "proj", "worktree", "add", "-q", str(windows_home / "tree"))
    on_platform(monkeypatch, platform)
    slow_git(seconds)
    started = time.monotonic()
    assert gate("git -C tree diff") == answer
    assert time.monotonic() - started < 2 * (computer.MOST_SECONDS_TO_JUDGE + computer.MORE_SECONDS_FOR_GIT_ON_WINDOWS)


def test_looks_inside_one_another_share_the_time_for_git_and_later_ones_get_it_anew():
    with computer._limited_time_to_judge():
        ends = computer._waiting_for_git_ends.get()
        waited = computer._waited_for_git.set(computer._waited_for_git.get() + 1)
        with computer._limited_time_to_judge():
            assert computer._waiting_for_git_ends.get() == ends
        assert computer._waiting_for_git_ends.get() == ends
    assert computer._waiting_for_git_ends.get() == math.inf
    computer._waited_for_git.reset(waited)


def test_git_folders_are_known_by_their_windows_spelling(monkeypatch):
    monkeypatch.setattr(computer, "os", SimpleNamespace(path=ntpath, sep="\\"))
    assert computer._is_git_bookkeeping(r"C:\proj\.git\index")
    assert not computer._is_git_bookkeeping(r"C:\proj\src\git\index")
    assert computer._may_be_repository_config(r"C:\proj\.git\config")
    assert not computer._is_an_unusual_git_folder(r"C:\proj\.git\modules\part")
    assert computer._is_an_unusual_git_folder(r"C:\proj\bare")
    assert computer._pattern_reaches(r"C:\pro?\x", r"C:\proj\x")


def test_the_time_of_a_folder_is_asked_of_the_folder_where_the_listing_is_late(tmp_path, monkeypatch):
    folder = tmp_path / "inside"
    folder.mkdir()
    late = os.stat_result([0] * 10)
    entry = SimpleNamespace(path=str(folder), is_dir=lambda follow_symlinks: True, stat=lambda follow_symlinks: late)
    monkeypatch.setattr(computer, "_LISTS_FOLDER_TIMES_LATE", True, raising=False)
    now = os.lstat(folder)
    assert computer._entry_stamp(entry) == (now.st_ino, now.st_ctime_ns, now.st_mtime_ns)


@on_real_windows
def test_a_look_at_a_folder_sees_no_change_where_nothing_was_written(tmp_path):
    changed = []
    for number in range(ROUNDS_THAT_SHOW_LATE_TIMES):
        top = tmp_path / str(number)
        (top / "inside").mkdir(parents=True)
        (top / "inside" / "one.txt").write_text("x")
        before = computer._snapshot([str(top)])
        os.stat(top / "inside")
        time.sleep(0.02)
        changed += computer._changed_since(before, [str(top)])
    assert changed == []


@on_real_windows
def test_short_names_and_junctions_lead_to_the_same_refusal(windows_home):
    import _winapi
    import ctypes

    _winapi.CreateJunction(str(windows_home / ".ssh"), str(windows_home / "junction"))
    short = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(windows_home / ".ssh"), short, len(short))
    lines = [r"gc junction\id_rsa", "dir junction", f"gc {short.value}\\id_rsa", f"gc {str(windows_home).upper()}\\.SSH\\ID_RSA"]
    assert {line: gate(line) for line in lines} == dict.fromkeys(lines, REFUSED)
