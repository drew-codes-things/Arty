import contextlib
import errno
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_key_proxy_switch import switch as key_proxy_script
from test_own_account_script import (
    ARTY_IDS,
    LOCK,
    MARKER,
    ROOT,
    ROOT_IDS,
    RUNNING,
    SCRIPT,
    SECRET,
    SOCKET,
    UNITS,
    Killed,
    can_use_a_user_namespace,
    change_settings,
    convert,  # noqa: F401
    in_a_user_namespace,
    is_untouched,
    made_by,
    owner_and_mode,
    picture_of,
    server,  # noqa: F401
    switch_the_key_proxy,
)

TOOLS_IDS = (994, 995)
PROXY, TOOLS = "arty-key-proxy.service", "arty-homelab-tools@1-2-990.service"
TOOLS_LINE = "arty-homelab:x:994:995::/nonexistent:/usr/sbin/nologin\n"
STATE = "srv/ai/brain/state"
RECORDS = "var/backups/arty-own-account"
NOT_A_REAL_PROCESS = 2 ** 22 + 1
NOBODY_IT_KNOWS = 1000
MEGABYTE = 1024 * 1024
IN_A_NAMESPACE = pytest.mark.skipif(not can_use_a_user_namespace(), reason="needs a user namespace with spare ids")


def turn_the_proxy_on(server, owners) -> None:
    server.write("srv/ai/secrets/homelab.env", f"PVE_TOKEN={SECRET}\n", 0o600)
    switch_the_key_proxy(server, owners, True)
    with (server.stubs / "passwd").open("a") as handle:
        handle.write(TOOLS_LINE)
    for unit in (PROXY, SOCKET, TOOLS):
        (server.stubs / "active" / unit).touch()


def process_of(server, user: int, state: str, threads: tuple[str, ...] = ()) -> Path:
    process = server.stubs / "processes" / str(NOT_A_REAL_PROCESS)
    for folder, its_state in ((process, state), *((process / "task" / str(number), each) for number, each in enumerate(threads))):
        folder.mkdir(parents=True)
        (folder / "status").write_text(f"Name:\tmade-up\nState:\t{its_state} (made up)\nUid:\t{user}\t{user}\t{user}\t{user}\n")
    return process


def test_undo_stops_the_homelab_tools_and_the_proxy_before_any_file_and_starts_the_proxy_again(server, convert, monkeypatch):
    convert("--apply")
    turn_the_proxy_on(server, convert.owners)
    seen, real = [], convert.module.look_before_going_back

    def look(back):
        seen.extend(server.running())
        real(back)

    monkeypatch.setattr(convert.module, "look_before_going_back", look)
    status, shown = convert("--undo")
    assert status == 0, shown
    assert seen == []
    assert set(server.running()) == {*RUNNING, PROXY}


@pytest.mark.parametrize("unit", [PROXY, SOCKET, TOOLS])
def test_undo_changes_no_file_while_the_proxy_or_the_homelab_tools_do_not_stop(server, convert, unit):
    convert("--apply")
    turn_the_proxy_on(server, convert.owners)
    converted = picture_of(server, convert.owners)
    (server.stubs / f"stop-fails-{unit}").touch()
    status, shown = convert("--undo")
    assert status == 1 and f"{unit} did not stop" in shown
    assert picture_of(server, convert.owners) == converted
    (server.stubs / f"stop-fails-{unit}").unlink()
    assert convert("--undo")[0] == 0


def test_undo_does_not_start_a_proxy_that_was_switched_off_since(server, convert):
    turn_the_proxy_on(server, convert.owners)
    convert("--apply")
    switch_the_key_proxy(server, convert.owners, False)
    (server.stubs / "active" / PROXY).unlink()
    assert convert("--undo")[0] == 0
    assert PROXY not in server.running()


@pytest.mark.parametrize("unit", [*UNITS, SOCKET, TOOLS, PROXY])
def test_undo_ends_a_unit_by_force_when_asking_is_not_enough(server, convert, unit):
    convert("--apply")
    if unit not in UNITS:
        turn_the_proxy_on(server, convert.owners)
    if unit not in ("arty-backup.service", "docs-library-refresh.service"):
        (server.stubs / "active" / unit).touch()
        (server.stubs / f"ends-only-by-force-{unit}").touch()
    status, shown = convert("--undo")
    assert status == 0, shown
    assert f"systemctl kill --signal=SIGKILL {unit}" in server.log()


@pytest.mark.parametrize("user", [ARTY_IDS[0], TOOLS_IDS[0]])
@pytest.mark.parametrize(("state", "threads"), [("D", ()), ("S", ()), ("Z", ("Z", "S"))], ids=["waits for a disk", "sleeps", "only a thread is left"])
def test_undo_changes_no_file_while_a_process_of_any_kind_is_left(server, convert, user, state, threads):
    convert("--apply")
    turn_the_proxy_on(server, convert.owners)
    converted = picture_of(server, convert.owners)
    process = process_of(server, user, state, threads)
    status, shown = convert("--undo")
    assert status == 1 and "1 processes of the brain's own accounts do not end" in shown
    assert picture_of(server, convert.owners) == converted
    shutil.rmtree(process)
    assert convert("--undo")[0] == 0


def test_a_process_whose_every_thread_has_ended_holds_nothing_up(server, convert):
    convert("--apply")
    process_of(server, ARTY_IDS[0], "Z", ("Z", "X"))
    assert convert("--undo")[0] == 0


@pytest.mark.parametrize("unit", ["docs-library.service", TOOLS])
def test_undo_ends_the_whole_control_group_of_a_unit(server, convert, unit):
    convert("--apply")
    turn_the_proxy_on(server, convert.owners)
    converted = picture_of(server, convert.owners)
    group = server.stubs / "control-groups/system.slice" / unit
    group.mkdir(parents=True)
    (server.stubs / f"control-group-of-{unit}").write_text(f"/system.slice/{unit}\n")
    (group / "cgroup.events").write_text("populated 1\nfrozen 0\n")
    status, shown = convert("--undo")
    assert status == 1 and f"1 units do not end ({unit})" in shown
    assert (group / "cgroup.kill").read_text() == "1"
    assert picture_of(server, convert.owners) == converted
    (group / "cgroup.events").write_text("populated 0\nfrozen 0\n")
    assert convert("--undo")[0] == 0


def test_undo_never_ends_the_control_group_that_holds_everything(server, convert):
    convert("--apply")
    everything = server.stubs / "control-groups"
    (everything / "cgroup.events").write_text("populated 1\n")
    (server.stubs / "control-group-of-brain.service").write_text("/\n")
    assert convert("--undo")[0] == 0
    assert not (everything / "cgroup.kill").exists()


def test_undo_looks_more_than_once_for_a_process(server, convert, monkeypatch):
    convert("--apply")
    real, looks = convert.module.processes_of, []

    def appears_after_the_first_look(users):
        found = real(users)
        looks.append(found)
        if len(looks) == 1:
            process_of(server, ARTY_IDS[0], "S")
        return found

    monkeypatch.setattr(convert.module, "processes_of", appears_after_the_first_look)
    status, shown = convert("--undo")
    assert status == 1 and "do not end" in shown


@pytest.mark.parametrize("verb", ["show", "list-units"])
def test_undo_changes_no_file_when_systemd_does_not_say_what_runs(server, convert, verb):
    convert("--apply")
    converted = picture_of(server, convert.owners)
    (server.stubs / f"fails-{verb}").touch()
    status, shown = convert("--undo")
    assert status == 1 and "systemd does not say which" in shown
    assert picture_of(server, convert.owners) == converted
    (server.stubs / f"fails-{verb}").unlink()
    assert convert("--undo")[0] == 0


def test_a_number_that_went_to_another_process_is_never_killed(server, convert, monkeypatch):
    real = os.pidfd_open
    with subprocess.Popen(["sleep", "60"]) as stand_in:
        process = server.stubs / "processes" / str(stand_in.pid)
        process.mkdir()

        def belongs_to(user: int) -> None:
            (process / "status").write_text(f"Name:\tmade-up\nState:\tS (sleeping)\nUid:\t{user}\t{user}\t{user}\t{user}\n")

        def reused_before_it_is_held(number):
            belongs_to(NOBODY_IT_KNOWS)
            return real(number)

        try:
            belongs_to(ARTY_IDS[0])
            with monkeypatch.context() as patched:
                patched.setattr(convert.module.os, "pidfd_open", reused_before_it_is_held)
                convert.module.end_process(process, frozenset({ARTY_IDS[0]}))
            with pytest.raises(subprocess.TimeoutExpired):
                stand_in.wait(0.3)
            belongs_to(ARTY_IDS[0])
            convert.module.end_process(process, frozenset({ARTY_IDS[0]}))
            assert stand_in.wait(5) == -signal.SIGKILL
        finally:
            stand_in.kill()


def test_a_process_that_comes_back_keeps_root_stopped(server, convert, monkeypatch):
    convert("--apply")

    def comes_back(back):
        process_of(server, TOOLS_IDS[0], "S")

    turn_the_proxy_on(server, convert.owners)
    with monkeypatch.context() as patched:
        patched.setattr(convert.module, "STEPS_BACK", (*convert.module.STEPS_BACK, comes_back))
        status, shown = convert("--undo")
    assert status == 1 and "runs again" in shown
    assert server.running() == []


def test_a_descriptor_from_before_reaches_no_file_that_was_given_back(server, convert):
    convert("--apply")
    names = (f"{STATE}/arty.db", f"{STATE}/fail-cases/one.json", "srv/ai/memory/memory.json", "srv/ai/docs-library/docs.db", "var/cache/arty/one")
    made_by(server, convert.owners, names[-1], ARTY_IDS)
    key = made_by(server, convert.owners, "srv/ai/secrets/brain/recall-left-out.key", ARTY_IDS, text="later")
    held = {name: (server.root / name).open("a") for name in names} | {"srv/ai/secrets/recall-left-out.key": key.open("a")}
    contents = {name: Path(handle.name).read_bytes() for name, handle in held.items()}
    long_ago = 1_600_000_000
    os.utime(server.root / names[0], (long_ago, long_ago))
    assert convert("--undo")[0] == 0
    for handle in held.values():
        with handle:
            handle.write("written late")
    assert {name: (server.root / name).read_bytes() for name in held} == contents
    assert {owner_and_mode(server, convert.owners, name)[0] for name in held} == {ROOT_IDS}
    assert (server.root / names[0]).stat().st_mtime == long_ago


def test_a_file_with_holes_comes_back_whole_and_with_its_holes(server, convert):
    convert("--apply")
    path = made_by(server, convert.owners, f"{STATE}/holes", ARTY_IDS, text="")
    with path.open("wb") as handle:
        handle.write(b"start")
        handle.seek(64 * MEGABYTE)
        handle.write(b"middle")
        handle.truncate(1 << 40)
    status, shown = convert("--undo")
    assert status == 0, shown
    with path.open("rb") as handle:
        assert handle.read(6) == b"start\0"
        handle.seek(64 * MEGABYTE - 1)
        assert handle.read(8) == b"\0middle\0"
    assert path.stat().st_size == 1 << 40 and path.stat().st_blocks * 512 < MEGABYTE


@pytest.mark.parametrize("kind", ["pipe", "link", "second name", "other file", "device"])
def test_only_the_plain_file_that_was_checked_is_copied(convert, tmp_path, kind):
    place, target = tmp_path / "place", tmp_path / "target"
    place.write_text("checked")
    expected = place.lstat()
    place.rename(tmp_path / "checked")
    if kind == "pipe":
        os.mkfifo(place)
    elif kind == "link":
        place.symlink_to(tmp_path / "checked")
    elif kind == "second name":
        os.link(tmp_path / "checked", place)
    elif kind == "other file":
        place.write_text("swapped")
    else:
        place = Path("/dev/null")
    with pytest.raises((convert.module.Failed, OSError)):
        convert.module.copy_as_a_new_file(place, target, expected)
    assert not target.exists()


@pytest.mark.parametrize("kind", ["pipe", "folder", "second name"])
def test_nothing_but_a_plain_file_is_copied_even_when_it_is_what_was_checked(convert, tmp_path, kind):
    place, target = tmp_path / "place", tmp_path / "target"
    if kind == "pipe":
        os.mkfifo(place)
    elif kind == "folder":
        place.mkdir()
    else:
        place.write_text("checked")
        os.link(place, tmp_path / "second")
    with pytest.raises(convert.module.Failed, match="is not the plain file"):
        convert.module.copy_as_a_new_file(place, target, place.lstat())
    assert not target.exists()


def test_a_copy_never_goes_into_a_file_that_someone_else_just_made(convert, monkeypatch, tmp_path):
    place, target, unlink = tmp_path / "place", tmp_path / "target", Path.unlink
    place.write_text("checked")

    def unlinked_and_made_again(path, missing_ok=False):
        unlink(path, missing_ok=missing_ok)
        path.write_text("someone else's")

    monkeypatch.setattr(Path, "unlink", unlinked_and_made_again)
    with pytest.raises(FileExistsError):
        convert.module.copy_as_a_new_file(place, target, place.lstat())
    assert target.read_text() == "someone else's"


def test_a_copy_that_a_killed_run_left_is_replaced(convert, tmp_path):
    place, target = tmp_path / "place", tmp_path / "target"
    place.write_text("checked")
    target.write_text("half of something longer")
    held = target.open()
    convert.module.copy_as_a_new_file(place, target, place.lstat())
    with held:
        assert (target.read_text(), held.read()) == ("checked", "half of something longer")


def test_a_copy_goes_on_until_every_byte_is_there(convert, monkeypatch, tmp_path):
    place, target, sendfile = tmp_path / "place", tmp_path / "target", os.sendfile
    place.write_text("ten bytes!")
    monkeypatch.setattr(convert.module.os, "sendfile", lambda to, source, start, count: sendfile(to, source, start, min(count, 3)))
    convert.module.copy_as_a_new_file(place, target, place.lstat())
    assert target.read_text() == "ten bytes!"


def test_a_file_that_becomes_shorter_while_it_is_copied_is_an_error(convert, monkeypatch, tmp_path):
    place, sendfile, tries = tmp_path / "place", os.sendfile, []
    place.write_text("ten bytes!")

    def shortened(to, source, start, count):
        assert not tries, "went on although nothing was left to copy"
        tries.append(start)
        os.truncate(place, 0)
        return sendfile(to, source, start, count)

    monkeypatch.setattr(convert.module.os, "sendfile", shortened)
    with pytest.raises(convert.module.Failed, match="became shorter"):
        convert.module.copy_as_a_new_file(place, tmp_path / "target", place.lstat())


def test_a_copy_that_fails_is_not_left_behind(server, convert, monkeypatch):
    convert("--apply")

    def full(source, target, size):
        os.write(target, b"half")
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(convert.module, "copy_content", full)
        status, shown = convert("--undo")
    assert status == 1 and "No space left" in shown
    assert not list(server.root.glob("srv/**/*.copy"))
    assert convert("--undo")[0] == 0


def test_a_file_is_on_the_disk_under_its_own_name_before_the_old_one_goes(server, convert, monkeypatch):
    convert("--apply")
    events, name = [], f"{STATE}/arty.db"
    target, copy_ending = str(server.root / name), ".copy"
    fsync, rename, unlink = os.fsync, os.rename, Path.unlink

    def is_the_old_one(path) -> bool:
        return ".set-aside-" in str(path) and str(path).endswith("/arty.db")

    def synced(descriptor):
        fsync(descriptor)
        path = os.readlink(f"/proc/self/fd/{descriptor}")
        events.append("old one flushed" if is_the_old_one(path) else "copy flushed" if path.endswith(copy_ending) else "folder flushed" if path == os.path.dirname(target) else path)

    def renamed(source, to):
        rename(source, to)
        events.append("renamed" if str(to) == target else f"renamed to {to}")

    def unlinked(path, missing_ok=False):
        unlink(path, missing_ok=missing_ok)
        if is_the_old_one(path):
            events.append("old one gone")

    monkeypatch.setattr(convert.module.os, "fsync", synced)
    monkeypatch.setattr(convert.module.os, "rename", renamed)
    monkeypatch.setattr(Path, "unlink", unlinked)
    assert convert("--undo")[0] == 0
    end = events.index("old one gone") + 1
    assert events[end - 5:end] == ["old one flushed", "copy flushed", "renamed", "folder flushed", "old one gone"]


def with_free_room(convert, monkeypatch, free: int) -> None:
    real = os.statvfs

    def limited(path):
        disk = real(path)
        return os.statvfs_result((disk.f_bsize, disk.f_frsize, disk.f_blocks, free // disk.f_frsize, free // disk.f_frsize, *tuple(disk)[5:]))

    monkeypatch.setattr(convert.module.os, "statvfs", limited)


def test_there_has_to_be_room_to_copy_the_largest_file(server, convert, monkeypatch):
    server.write("srv/ai/memory/large", "x" * 3 * MEGABYTE)
    before = picture_of(server, convert.owners)
    with monkeypatch.context() as patched:
        with_free_room(convert, patched, 3 * MEGABYTE)
        status, shown = convert("--apply")
        assert status == 1 and "too little room on the disk of /srv/ai/memory to copy its largest file" in shown
    assert is_untouched(server) and picture_of(server, convert.owners) == before
    convert("--apply")
    converted = picture_of(server, convert.owners)
    asked = len(server.log().splitlines())
    with monkeypatch.context() as patched:
        with_free_room(convert, patched, 3 * MEGABYTE)
        status, shown = convert("--undo")
    assert status == 1 and "No file was changed" in shown
    assert picture_of(server, convert.owners) == converted
    assert server.running() == sorted(RUNNING) and not (server.root / MARKER).exists()
    assert {line.split()[1] for line in server.log().splitlines()[asked:]} <= {"is-active", "show"}
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before


def test_everything_is_on_the_disk_before_the_marker_goes_and_that_before_the_gate(server, convert, monkeypatch):
    convert("--apply")
    events, rename, sync, command = [], os.rename, os.fsync, convert.module.command
    gate_out, records = convert.module.take_out_the_gate, str(server.root / RECORDS)

    def renamed(source, target):
        rename(source, target)
        if Path(target).name.startswith("undone-"):
            events.append("marker goes")

    def synced(descriptor):
        sync(descriptor)
        if os.readlink(f"/proc/self/fd/{descriptor}") == records:
            events.append("records flushed")

    def ran(*words):
        if words[0] in ("sync", "userdel"):
            events.append(words)
        return command(*words)

    monkeypatch.setattr(convert.module.os, "rename", renamed)
    monkeypatch.setattr(convert.module.os, "fsync", synced)
    monkeypatch.setattr(convert.module, "command", ran)
    monkeypatch.setattr(convert.module, "take_out_the_gate", lambda: (events.append("gate goes"), gate_out()))
    assert convert("--undo")[0] == 0
    places = tuple(str(server.root / place) for place in ("srv/ai", "var", "etc/systemd/system"))
    end = events[events.index(("userdel", "arty-docs")) + 1:]
    assert end == [("sync", "--file-system", *places), "marker goes", "records flushed", "gate goes"]


def test_a_disk_that_can_not_be_flushed_keeps_the_marker(server, convert, monkeypatch):
    convert("--apply")
    stub = server.stubs / "bin/sync"
    words = stub.read_text()
    stub.write_text("#!/bin/sh\nexit 1\n")
    status, shown = convert("--undo")
    assert status == 1 and "sync --file-system" in shown
    assert (server.root / MARKER).exists() and server.running() == []
    stub.write_text(words)
    assert convert("--undo")[0] == 0


@pytest.mark.parametrize("argument", ["--apply", "--undo"])
def test_the_marker_is_there_before_the_gate_that_looks_for_it(server, convert, monkeypatch, argument):
    if argument == "--undo":
        convert("--apply")
    seen, real = [], convert.module.close_the_gate

    def closes():
        seen.append((server.root / MARKER).exists())
        real()

    monkeypatch.setattr(convert.module, "close_the_gate", closes)
    assert convert(argument)[0] == 0
    assert seen == [True]


def test_the_gate_waits_for_the_disk_that_holds_the_marker(server, convert, monkeypatch):
    convert("--apply")

    def killed(record):
        raise Killed

    monkeypatch.setattr(convert.module, "take_out_drop_ins", killed)
    with pytest.raises(Killed):
        convert("--undo")
    for unit in UNITS:
        lines = (server.root / f"etc/systemd/system/{unit}.d/10-own-account-unfinished.conf").read_text().splitlines()
        assert lines == ["[Unit]", f"RequiresMountsFor=/{RECORDS}", f"AssertPathExists=!/{MARKER}"]


def test_the_record_says_that_the_account_may_have_run_before_any_unit_could_run_as_it(server, convert, monkeypatch):
    seen, real = [], convert.module.install_drop_ins

    def installs(plan):
        seen.append(json.loads((server.root / RECORDS / "now/record.json").read_text())["has_run"])
        real(plan)

    monkeypatch.setattr(convert.module, "install_drop_ins", installs)
    assert convert("--apply")[0] == 0
    assert seen == [True]


def key_proxy_beside(server) -> key_proxy_script.Setup:
    lock = server.root / key_proxy_script.Setup().lock_file.relative_to("/")
    return key_proxy_script.Setup(root=server.root / "srv/ai", units_folder=server.root / "etc/systemd/system", socket_path=server.root / "nothing.sock",
                                  lock_file=lock, unfinished_account=server.root / "nothing", run=lambda words: True, ids=lambda name: ROOT_IDS, start_seconds=0)


@pytest.mark.parametrize("action", ["on", "off"])
@pytest.mark.parametrize("argument", ["--apply", "--undo"])
def test_the_key_proxy_can_not_be_switched_while_the_account_changes(server, convert, monkeypatch, argument, action):
    server.write("srv/ai/secrets/homelab.env", f"PVE_URL=https://192.0.2.1:8006\nPVE_TOKEN={SECRET}\n", 0o600)
    if argument == "--undo":
        convert("--apply")
    seen, real = [], convert.module.reload_the_units

    def reloads():
        before = picture_of(server, convert.owners)
        seen.append((key_proxy_script.main([action], key_proxy_beside(server)), picture_of(server, convert.owners) == before))
        real()

    monkeypatch.setattr(convert.module, "reload_the_units", reloads)
    status, shown = convert(argument)
    assert status == 0 and "arty-own-account is running" in shown
    assert seen == [(1, True)]


@pytest.mark.parametrize("argument", ["--apply", "--undo"])
def test_the_account_does_not_change_while_the_key_proxy_is_switched(server, convert, argument):
    if argument == "--undo":
        convert("--apply")
    before = picture_of(server, convert.owners)
    with key_proxy_script.one_at_a_time(key_proxy_beside(server)):
        status, shown = convert(argument)
    assert status == 1 and "is busy, or one of arty-key-proxy" in shown
    assert picture_of(server, convert.owners) == before


def test_no_other_account_can_hold_the_lock(server, convert):
    os.umask(0)
    convert("--apply")
    assert stat.S_IMODE((server.root / LOCK).stat().st_mode) == 0o600


@pytest.mark.parametrize(("name", "value"), [
    ("feed_url", "https://calendar.example.org/private-madeUp77/basic.ics"), ("authorization", "Basic bWFkZVVwOm1hZGVVcA"), ("authorization", "madeup"),
    ("webhook", "madeup"), ("cookie", "madeup"), ("place", "https://made:up77@example.org"), ("place", "hunter2hunter"), ("place", "abcd efgh ijkl mnop"),
    ("place", "0a1b2c3d4e5f"), ("place", "madeUpPassword"), ("place", 123456789012), ("place", "correct-horse-battery-staple"), ("place", "madeupmadeupmadeup"),
    ("model", SECRET), ("model", "madeUpPassword77"), ("persona_file", "/srv/ai/made-up/0a1b2c3d4e5f")])
def test_undo_never_shows_a_value_whose_name_or_shape_could_be_a_secret(server, convert, name, value):
    convert("--apply")
    change_settings(server, **{name: value, "jobs": {name: value}})
    status, shown = convert("--undo")
    assert status == 0, shown
    written = (server.root / RECORDS / "log").read_text()
    assert str(value) not in shown + written
    assert f"  {name} differs: root has " in shown and f"  jobs.{name} differs: root has nothing, the account had a value that is not shown" in shown


def test_undo_still_shows_ordinary_values(server, convert):
    convert("--apply")
    change_settings(server, model="made2.5-27b-up1:latest", coding_model="other:latest", max_tool_rounds=12, one_model=True, think="auto", think_for=None)
    shown = convert("--undo")[1]
    for said in ("'made2.5-27b-up1:latest'", "'other:latest'", "had 12", "had True", "'auto'", "had None"):
        assert said in shown, said


ASKER_THAT_DIES = """
import os, socket, sys, time
sys.path.insert(0, sys.argv[1])
import tool_account
code = open(tool_account.__file__).read()
pipe, rows = os.open(sys.argv[2], os.O_RDWR), os.open(sys.argv[3], os.O_WRONLY | os.O_APPEND)
connection, taken = socket.socketpair()
if os.fork() == 0:
    os.dup2(taken.fileno(), 0)
    os.closerange(3, 100)
    os.execvp("setpriv", ["setpriv", "--reuid=994", "--regid=995", "--clear-groups", "--", sys.executable, "-I", "-c", code, "serve",
                          "/bin/sh", "-c", "echo started; while read -r call; do echo answered $call; done"])
socket.send_fds(connection, [b"files"], (pipe, rows, rows))
"""
MAIN_THREAD_THAT_ENDS = """
import ctypes, os, threading, time
def writes():
    while True:
        os.write(3, b"late ")
        time.sleep(0.02)
threading.Thread(target=writes).start()
ctypes.CDLL(None).syscall(60, 0)
"""
AROUND_AN_UNDO = """
"$0" -I "$SCRIPT" --apply || exit 9
pipe="$ARTY_OWN_ACCOUNT_ROOT/srv/ai/brain/state/calls"
rows="$ARTY_OWN_ACCOUNT_ROOT/srv/ai/brain/state/arty.db"
{start}
tries=0
until grep -qE "started|late" "$rows"; do tries=$((tries + 1)); [ $tries -lt 200 ] || exit 8; sleep 0.05; done
"$0" -I "$SCRIPT" --undo; echo "undo ended with $?"
first=$(cat "$rows")
for aside in "$ARTY_OWN_ACCOUNT_ROOT"/srv/ai/brain/state.set-aside-*/calls "$pipe"; do [ -p "$aside" ] && timeout 1 sh -c 'echo "late call" > "$0"' "$aside"; done
sleep 0.5
[ "$first" = "$(cat "$rows")" ] && echo "nothing was written after undo"
stat -c "%u:%g %h %F" "$rows"
grep -lE "^Uid:.(990|994).*" /proc/[0-9]*/status 2>/dev/null | wc -l
"""


def around_an_undo(server, start: str, *arguments: str) -> list[str]:
    words = in_a_user_namespace(["bash", "-c", AROUND_AN_UNDO.replace("{start}", start), sys.executable, *arguments])
    done = subprocess.run(words, env={**server.environment(), "SCRIPT": str(SCRIPT)}, capture_output=True, text=True, timeout=90, check=False)
    assert "undo ended with" in done.stdout, done.stdout + done.stderr
    return done.stdout.splitlines()[-4:]


@IN_A_NAMESPACE
def test_a_tool_server_that_outlives_its_caller_never_writes_into_a_file_of_root(server):
    with (server.stubs / "passwd").open("a") as handle:
        handle.write(TOOLS_LINE)
    start = 'mkfifo "$pipe" && chown 990:991 "$pipe" && "$0" -c "$1" "$2" "$pipe" "$rows"'
    told = around_an_undo(server, start, ASKER_THAT_DIES, str(ROOT / "hub"))
    assert told == ["undo ended with 0", "nothing was written after undo", "0:0 1 regular file", "0"]


@IN_A_NAMESPACE
def test_a_process_whose_main_thread_ended_is_ended_too(server):
    start = 'setpriv --reuid 990 --regid 991 --clear-groups "$0" -c "$1" 3>> "$rows" &'
    told = around_an_undo(server, start, MAIN_THREAD_THAT_ENDS)
    assert told == ["undo ended with 0", "nothing was written after undo", "0:0 1 regular file", "0"]


@pytest.mark.parametrize("copy", [1, 2, 4])
@pytest.mark.parametrize("fault", [Killed, OSError])
def test_a_copy_that_is_cut_short_is_never_taken_for_the_file(server, convert, monkeypatch, copy, fault):
    key = "srv/ai/secrets/recall-left-out.key"
    server.write(key, "a key", 0o600)
    before = picture_of(server, convert.owners)
    convert("--apply")
    real, copied = convert.module.copy_content, []

    def cut_short(source, target, size):
        copied.append(size)
        if len(copied) == copy:
            os.write(target, b"half")
            raise fault("made-up fault")
        real(source, target, size)

    with monkeypatch.context() as patched, contextlib.suppress(Killed):
        patched.setattr(convert.module, "copy_content", cut_short)
        assert convert("--undo")[0] == 1
    assert not [path for path in server.root.glob("srv/**/*") if path.is_file() and path.read_bytes() == b"half" and ".set-aside-" not in path.name]
    assert convert("--undo")[0] == 0
    assert picture_of(server, convert.owners) == before
