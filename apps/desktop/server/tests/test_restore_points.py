import errno
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import HAS_POSIX_MODES, IS_WINDOWS
from process.tools import computer, registry, restore_points, shell

works_in_place_by_emptying = pytest.mark.skipif(
    IS_WINDOWS, reason="Windows never empties the file first; the tests with open_in_another_program cover its way")


@pytest.fixture(autouse=True)
def restore_folder_and_home(tmp_path, monkeypatch):
    monkeypatch.setattr(restore_points, "RESTORE_FOLDER", tmp_path / "restore")
    monkeypatch.setattr(computer, "HOME", tmp_path / "home")
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


def asked_then_undone():
    return computer.undo_for_card(computer.needs_ok("computer_undo_last_change", {}, set()))


def test_an_overwrite_can_be_undone(restore_folder_and_home):
    target = restore_folder_and_home / "notes.txt"
    target.write_text("first\n")
    assert "restore point" in computer.computer_write_file(str(target), "second\n").lower()
    assert target.read_text() == "second\n"
    assert "back the way it was" in asked_then_undone()
    assert target.read_text() == "first\n"


def test_an_edit_can_be_undone(restore_folder_and_home):
    target = restore_folder_and_home / "a.py"
    target.write_text("x = 1\ny = 2\n")
    computer.computer_edit_file(str(target), "y = 2", "y = 3")
    assert "y = 3" in target.read_text()
    asked_then_undone()
    assert target.read_text() == "x = 1\ny = 2\n"


def test_a_file_arty_created_is_removed_by_undo(restore_folder_and_home):
    target = restore_folder_and_home / "new" / "made.txt"
    computer.computer_write_file(str(target), "hello")
    assert target.exists()
    assert "Removed" in asked_then_undone()
    assert not target.exists()


def test_undo_goes_back_one_change_at_a_time(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    computer.computer_write_file(str(target), "v3")
    asked_then_undone()
    assert target.read_text() == "v2"
    asked_then_undone()
    assert target.read_text() == "v1"
    assert asked_then_undone() == restore_points.NOTHING_TO_UNDO


def test_undo_will_not_overwrite_a_later_change_by_the_user(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    target.write_text("their own edit")
    answer = asked_then_undone()
    assert "has changed since" in answer
    assert target.read_text() == "their own edit"


def test_nothing_to_undo_says_so():
    assert asked_then_undone() == restore_points.NOTHING_TO_UNDO


@works_in_place_by_emptying
def test_a_write_in_place_that_fails_after_truncating_puts_the_original_back(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("the original text")
    os.link(target, restore_folder_and_home / "twin.txt")

    def fails_part_way(self, data):
        with open(self, "wb") as handle:
            handle.write(data[:2])
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "write_bytes", fails_part_way)
    assert "No space left on device" in computer.computer_write_file(str(target), "the new text")
    assert target.read_text() == "the original text"
    assert restore_points.last_point() is None
    assert list(restore_points.RESTORE_FOLDER.glob("*.copy")) == []


def test_points_older_than_the_limit_are_dropped(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    old = restore_points.begin(target, "computer_write_file", now=1.0)
    restore_points.finish(old)
    stored = restore_points._stored_path(old)
    assert stored.exists()
    restore_points.begin(target, "computer_write_file")
    assert not stored.exists()
    assert restore_points.last_point()["id"] != old["id"]


def test_the_total_size_is_bounded(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(restore_points, "MAX_RESTORE_BYTES", 25)
    first, second, third = (restore_folder_and_home / name for name in ("a", "b", "c"))
    for each in (first, second, third):
        each.write_text("0123456789")
    points = [restore_points.begin(each, "computer_write_file") for each in (first, second, third)]
    kept = restore_points._read_points()
    assert [point["id"] for point in kept] == [point["id"] for point in points[1:]]
    assert not restore_points._stored_path(points[0]).exists()


def test_a_file_over_the_size_limit_is_changed_but_flagged_as_not_undoable(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(restore_points, "MAX_SNAPSHOT_FILE_BYTES", 5)
    target = restore_folder_and_home / "big.txt"
    target.write_text("0123456789")
    answer = computer.computer_write_file(str(target), "new")
    assert target.read_text() == "new"
    assert "can't be undone" in answer
    assert restore_points.last_point() is None


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_stored_copies_are_private(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    point = restore_points.begin(target, "computer_write_file")
    assert stat.S_IMODE(os.stat(restore_points._stored_path(point)).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(restore_points.RESTORE_FOLDER).st_mode) == 0o700


def test_the_undo_asks_first_and_names_the_file(restore_folder_and_home):
    assert computer.needs_ok("computer_undo_last_change", {}, set()) is None
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    question = computer.needs_ok("computer_undo_last_change", {}, set())
    assert str(target) in question


def test_the_allow_cards_say_what_cannot_be_undone(monkeypatch):
    monkeypatch.setattr(computer, "setting", lambda section, key, default=None: default)
    assert "Clicks and typing can't be undone" in computer.needs_ok("computer_click", {"target": "the Inbox tab"}, set())
    assert "can't be undone" in computer.needs_ok("computer_run_command", {"command": "rm -rf build"}, set())


def test_the_undo_tool_is_registered():
    assert "computer_undo_last_change" in {name for name, *_ in registry.SPECS}


def _offered(request):
    return {tool["function"]["name"] for tool in registry.definitions(request) or []}


@pytest.mark.parametrize("request_text", ["undo that", "undo the last change", "put it back the way it was", "revert that",
                                          "undo your edit to the file", "roll that back", "restore the old version"])
def test_the_undo_tool_is_offered_when_they_ask_to_undo(monkeypatch, request_text):
    monkeypatch.setattr(computer, "available", lambda: True)
    assert "computer_undo_last_change" in _offered(request_text)


def test_the_undo_tool_stays_offered_after_a_write(monkeypatch):
    monkeypatch.setattr(computer, "available", lambda: True)
    monkeypatch.setitem(registry._last_used, "computer_write_file", time.time())
    assert "computer_undo_last_change" in _offered("thanks, that looks good")


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_undo_keeps_the_file_mode(restore_folder_and_home):
    script = restore_folder_and_home / "deploy.sh"
    script.write_text("echo one\n")
    os.chmod(script, 0o755)
    computer.computer_write_file(str(script), "echo two\n")
    assert "back the way it was" in asked_then_undone()
    assert script.read_text() == "echo one\n"
    assert stat.S_IMODE(os.stat(script).st_mode) == 0o755


def test_undo_acts_only_on_the_change_the_card_named(restore_folder_and_home):
    first, second = restore_folder_and_home / "a.txt", restore_folder_and_home / "b.txt"
    first.write_text("a1")
    second.write_text("b1")
    computer.computer_write_file(str(first), "a2")
    question = computer.needs_ok("computer_undo_last_change", {}, set())
    assert str(first) in question
    computer.computer_write_file(str(second), "b2")
    answer = computer.undo_for_card(question)
    assert "Didn't undo" in answer
    assert "since you were asked" in answer
    assert (first.read_text(), second.read_text()) == ("a2", "b2")


def test_an_undo_with_no_card_is_refused_when_a_change_has_appeared(restore_folder_and_home):
    assert computer.needs_ok("computer_undo_last_change", {}, set()) is None
    target = restore_folder_and_home / "a.txt"
    target.write_text("a1")
    computer.computer_write_file(str(target), "a2")
    assert "Didn't undo" in computer.computer_undo_last_change()
    assert target.read_text() == "a2"


def test_text_that_cannot_be_encoded_leaves_the_file_alone(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    assert "Could not write" in computer.computer_write_file(str(target), "broken \ud83d")
    assert "Could not edit" in computer.computer_edit_file(str(target), "v1", "broken \ud83d")
    assert target.read_text() == "v1"
    assert restore_points.last_point() is None


def test_a_half_finished_write_is_not_overwritten(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    restore_points.begin(target, "computer_write_file", intended=b"the whole new text")
    target.write_text("the who")
    assert "may not have finished" in asked_then_undone()
    assert target.read_text() == "the who"


def test_a_file_they_deleted_after_the_edit_is_put_back(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    target.unlink()
    assert "back the way it was" in asked_then_undone()
    assert target.read_text() == "v1"


def test_a_missing_saved_copy_is_named_and_the_older_change_can_still_be_undone(restore_folder_and_home):
    older, newer = restore_folder_and_home / "a.txt", restore_folder_and_home / "b.txt"
    older.write_text("a1")
    newer.write_text("b1")
    computer.computer_write_file(str(older), "a2")
    computer.computer_write_file(str(newer), "b2")
    restore_points._stored_path(restore_points.last_point()).unlink()
    answer = asked_then_undone()
    assert "saved copy" in answer and "missing" in answer
    card = computer.needs_ok("computer_undo_last_change", {}, set())
    assert str(older) in card
    computer.undo_for_card(card)
    assert older.read_text() == "a1"


@pytest.mark.parametrize("manifest", ["null", '["a"]', '[{"id": "x"}]', '{"a": 1}', "not json at all",
                                      '[{"id": "0123456789abcdef0123456789abcdef", "time": "soon", "path": "/x", '
                                      '"tool": "computer_write_file", "existed": true, "size": 1, "mode": 420, "after": null}]'])
def test_a_bad_manifest_never_blocks_a_write(restore_folder_and_home, manifest):
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    (restore_points.RESTORE_FOLDER / restore_points.MANIFEST_NAME).write_text(manifest)
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    assert "Restore point saved" in computer.computer_write_file(str(target), "v2")
    assert restore_points.last_point()["path"] == str(target)
    assert computer.needs_ok("computer_undo_last_change", {}, set()) is not None


def _forged_point(path, point_id="0123456789abcdef0123456789abcdef"):
    return {"id": point_id, "time": time.time(), "path": str(path), "tool": "computer_write_file", "existed": True,
            "size": 3, "mode": 0o644, "after": None, "intended": None}


@pytest.mark.parametrize("mode,is_kept", [
    (0, True), (0o7777, True), (-1, False), (0o10000, False), (True, False), (False, False), ("420", False), (420.0, False), (None, False)])
def test_a_point_is_kept_only_with_a_mode_a_file_can_have(restore_folder_and_home, mode, is_kept):
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    restore_points._write_points([{**_forged_point(restore_folder_and_home / "n.txt"), "mode": mode}])
    assert (restore_points.last_point() is not None) is is_kept


def test_a_forged_restore_point_outside_home_is_refused(restore_folder_and_home, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me")
    point = {**_forged_point(outside), "after": hashlib.sha256(b"keep me").hexdigest()}
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    restore_points._stored_path(point).write_text("payload")
    restore_points._write_points([point])
    answer = asked_then_undone()
    assert "Didn't undo" in answer
    assert outside.read_text() == "keep me"


def test_a_forged_id_is_dropped(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    restore_points._write_points([_forged_point(target, point_id="../../payload")])
    assert restore_points.last_point() is None


def test_a_failed_begin_leaves_no_copy_behind(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")

    def cannot_save(points):
        raise OSError("read-only file system")

    monkeypatch.setattr(restore_points, "_write_points", cannot_save)
    assert "read-only file system" in computer.computer_write_file(str(target), "v2")
    assert target.read_text() == "v1"
    assert list(restore_points.RESTORE_FOLDER.glob("*.copy")) == []


def test_copies_nothing_points_at_are_swept(restore_folder_and_home):
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    stray = restore_points.RESTORE_FOLDER / "fedcba9876543210fedcba9876543210.copy"
    stray.write_text("old copy of a private file")
    _age(stray, restore_points.UNTRACKED_COPY_GRACE_SECONDS + 60)
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    assert not stray.exists()


def test_the_overwrite_card_says_when_no_copy_can_be_kept(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(restore_points, "MAX_SNAPSHOT_FILE_BYTES", 5)
    target = restore_folder_and_home / "big.txt"
    target.write_text("0123456789")
    question = computer.needs_ok("computer_write_file", {"path": str(target), "content": "x"}, set())
    assert "keeps a copy" not in question
    assert "can't be undone" in question


def test_the_undo_card_for_a_file_arty_created_says_it_will_be_removed(restore_folder_and_home):
    target = restore_folder_and_home / "made.txt"
    computer.computer_write_file(str(target), "hello")
    question = computer.needs_ok("computer_undo_last_change", {}, set())
    assert "remove" in question.lower()
    assert "back the way it was" not in question


def test_the_linked_apps_undo_card_names_the_file(restore_folder_and_home):
    import arty_server

    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    card = arty_server._link_question("computer_undo_last_change", {})
    assert str(target) in card


def test_an_editor_save_during_the_undo_is_not_overwritten(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    card = computer.needs_ok("computer_undo_last_change", {}, set())
    real_copy = restore_points._write_copy

    def copy_while_they_save(point, destination):
        target.write_text("saved by the editor meanwhile")
        return real_copy(point, destination)

    monkeypatch.setattr(restore_points, "_write_copy", copy_while_they_save)
    assert "Didn't undo" in computer.undo_for_card(card)
    assert target.read_text() == "saved by the editor meanwhile"
    assert [path.name for path in restore_folder_and_home.iterdir()] == ["n.txt"]


def test_the_write_happens_while_the_file_is_held(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    held = []
    real_write = restore_points._write_atomically

    def note_the_lock(path, data):
        held.append(restore_points.change_lock(path).locked())
        return real_write(path, data)

    monkeypatch.setattr(restore_points, "_write_atomically", note_the_lock)
    computer.computer_write_file(str(target), "v2")
    assert held == [True]



def _age(path, seconds):
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_each_undo_card_undoes_only_its_own_change(restore_folder_and_home):
    first, second = restore_folder_and_home / "a.txt", restore_folder_and_home / "b.txt"
    first.write_text("a1")
    second.write_text("b1")
    computer.computer_write_file(str(first), "a2")
    chat_card = computer.needs_ok("computer_undo_last_change", {}, set())
    computer.computer_write_file(str(second), "b2")
    link_card = computer.needs_ok("computer_undo_last_change", {}, set())
    assert "Didn't undo" in computer.undo_for_card(chat_card)
    assert (first.read_text(), second.read_text()) == ("a2", "b2")
    assert "back the way it was" in computer.undo_for_card(link_card)
    assert second.read_text() == "b1"


def test_a_card_that_was_never_shown_undoes_nothing(restore_folder_and_home):
    target = restore_folder_and_home / "a.txt"
    target.write_text("a1")
    computer.computer_write_file(str(target), "a2")
    point = restore_points.last_point()
    forged = f"Let Arty put {target} back (restore point {point['id'][:8]})?"
    assert "Didn't undo" in computer.undo_for_card(forged)
    assert target.read_text() == "a2"


def test_an_undo_without_a_card_says_so(restore_folder_and_home):
    target = restore_folder_and_home / "a.txt"
    target.write_text("a1")
    computer.computer_write_file(str(target), "a2")
    answer = computer.computer_undo_last_change()
    assert "no Allow card" in answer
    assert target.read_text() == "a2"


def test_the_registry_hands_the_allowed_card_to_the_undo(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(computer, "available", lambda: True)
    target = restore_folder_and_home / "a.txt"
    target.write_text("a1")
    computer.computer_write_file(str(target), "a2")
    card = registry.needs_ok("computer_undo_last_change", "{}", set())
    assert "back the way it was" in registry.run("computer_undo_last_change", "{}", card=card)
    assert target.read_text() == "a1"


def test_the_model_cannot_pass_a_card_as_an_argument(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(computer, "available", lambda: True)
    target = restore_folder_and_home / "a.txt"
    target.write_text("a1")
    computer.computer_write_file(str(target), "a2")
    card = registry.needs_ok("computer_undo_last_change", "{}", set())
    answer = registry.run("computer_undo_last_change", json.dumps({"card": card}))
    assert target.read_text() == "a2"
    assert "back the way it was" not in answer


def test_an_unfinished_write_followed_by_their_own_edit_is_not_overwritten(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    restore_points.begin(target, "computer_write_file", intended=b"arty's text")
    target.write_text("their own edit")
    answer = asked_then_undone()
    assert "Didn't undo" in answer
    assert target.read_text() == "their own edit"


def test_an_unfinished_write_that_did_land_can_be_undone(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    restore_points.begin(target, "computer_write_file", intended=b"arty's text")
    target.write_bytes(b"arty's text")
    assert "back the way it was" in asked_then_undone()
    assert target.read_text() == "v1"


def test_a_failing_finish_still_reports_the_write_and_stays_undoable(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")

    def cannot_finish(point):
        raise OSError("No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "finish", cannot_finish)
        answer = computer.computer_write_file(str(target), "v2")
    assert answer.startswith("Wrote ")
    assert target.read_text() == "v2"
    assert "back the way it was" in asked_then_undone()
    assert target.read_text() == "v1"


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_the_temporary_copy_never_has_a_wider_mode_than_the_file(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "secret-notes.txt"
    target.write_text("v1")
    os.chmod(target, 0o600)
    computer.computer_write_file(str(target), "v2")
    card = computer.needs_ok("computer_undo_last_change", {}, set())
    seen = []
    real_replace = os.replace

    def note_the_mode(source, destination):
        seen.append(stat.S_IMODE(os.stat(source).st_mode))
        return real_replace(source, destination)

    real_chmod = os.chmod

    def note_chmod(path, mode, **kwargs):
        if ".arty-undo-" in str(path):
            seen.append(stat.S_IMODE(os.stat(path).st_mode))
        return real_chmod(path, mode, **kwargs)

    monkeypatch.setattr(restore_points.os, "replace", note_the_mode)
    monkeypatch.setattr(restore_points.os, "chmod", note_chmod)
    computer.undo_for_card(card)
    assert seen and all(mode == 0o600 for mode in seen)
    assert target.read_text() == "v1"


def test_a_hard_linked_file_is_put_back_in_place(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    twin = restore_folder_and_home / "twin.txt"
    target.write_text("v1")
    os.link(target, twin)
    computer.computer_write_file(str(target), "v2")
    assert "back the way it was" in asked_then_undone()
    assert (target.read_text(), twin.read_text()) == ("v1", "v1")
    assert os.stat(target).st_ino == os.stat(twin).st_ino


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
@pytest.mark.skipif(HAS_POSIX_MODES and os.geteuid() == 0, reason="root ignores folder permissions")
def test_a_file_in_a_folder_arty_cannot_write_is_put_back_in_place(restore_folder_and_home):
    folder = restore_folder_and_home / "locked"
    folder.mkdir()
    target = folder / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    os.chmod(folder, 0o500)
    try:
        assert "back the way it was" in asked_then_undone()
    finally:
        os.chmod(folder, 0o700)
    assert target.read_text() == "v1"


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
@pytest.mark.skipif(HAS_POSIX_MODES and os.geteuid() == 0, reason="root ignores file permissions")
def test_a_file_arty_cannot_write_at_all_is_named_and_older_changes_stay_undoable(restore_folder_and_home):
    older = restore_folder_and_home / "older.txt"
    older.write_text("o1")
    computer.computer_write_file(str(older), "o2")
    folder = restore_folder_and_home / "locked"
    folder.mkdir()
    target = folder / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    os.chmod(target, 0o400)
    os.chmod(folder, 0o500)
    try:
        answer = asked_then_undone()
    finally:
        os.chmod(folder, 0o700)
        os.chmod(target, 0o600)
    assert "can't write" in answer
    assert str(older) in computer.needs_ok("computer_undo_last_change", {}, set())


def test_copies_a_set_aside_manifest_names_are_kept(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    kept_copy = restore_points._stored_path(restore_points.last_point())
    (restore_points.RESTORE_FOLDER / restore_points.MANIFEST_NAME).write_text("null")
    computer.needs_ok("computer_undo_last_change", {}, set())
    other = restore_folder_and_home / "other.txt"
    other.write_text("x")
    computer.computer_write_file(str(other), "y")
    assert kept_copy.exists()


def test_copies_of_points_that_fail_validation_are_kept(restore_folder_and_home):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    point = restore_points.last_point()
    kept_copy = restore_points._stored_path(point)
    _age(kept_copy, restore_points.UNTRACKED_COPY_GRACE_SECONDS + 60)
    restore_points._write_points([{key: value for key, value in point.items() if key != "mode"}])
    assert restore_points.last_point() is None
    assert kept_copy.exists()


def test_a_fresh_untracked_copy_is_not_swept(restore_folder_and_home):
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    fresh = restore_points.RESTORE_FOLDER / "fedcba9876543210fedcba9876543210.copy"
    fresh.write_text("being made right now")
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    assert fresh.exists()


def test_set_aside_manifests_go_once_they_are_past_the_age_limit(restore_folder_and_home):
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    aside = restore_points.RESTORE_FOLDER / f"{restore_points.MANIFEST_NAME}.unreadable-0123"
    aside.write_text('[{"id": "fedcba9876543210fedcba9876543210"}]')
    copy = restore_points.RESTORE_FOLDER / "fedcba9876543210fedcba9876543210.copy"
    copy.write_text("old")
    _age(aside, restore_points.MAX_RESTORE_AGE_SECONDS + 60)
    _age(copy, restore_points.MAX_RESTORE_AGE_SECONDS + 60)
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    assert not aside.exists()
    assert not copy.exists()


def test_a_file_whose_name_holds_a_restore_label_can_be_undone(restore_folder_and_home):
    target = restore_folder_and_home / "notes (restore point 0123abcd).txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    assert "back the way it was" in asked_then_undone()
    assert target.read_text() == "v1"


def _copy_that_dies_part_way_into(target, kept_bytes):
    real_copy = shutil.copyfileobj
    calls = {"died": False}

    def copy(source, destination, *args, **kwargs):
        if calls["died"] or getattr(destination, "name", None) != str(target):
            return real_copy(source, destination, *args, **kwargs)
        calls["died"] = True
        destination.write(source.read(kept_bytes))
        destination.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    return copy


@works_in_place_by_emptying
def test_an_in_place_put_back_that_dies_part_way_is_refused_and_the_copy_named(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    twin = restore_folder_and_home / "twin.txt"
    target.write_text("version one\n")
    os.link(target, twin)
    computer.computer_write_file(str(target), "version two\n")
    with monkeypatch.context() as patch:
        patch.setattr(restore_points.shutil, "copyfileobj", _copy_that_dies_part_way_into(target, 3))
        assert "No space left" in asked_then_undone()
    assert (target.read_text(), twin.read_text()) == ("ver", "ver")
    refused_as_changed(target, b"version one\n")
    assert sorted(path.name for path in restore_folder_and_home.iterdir()) == ["n.txt", "twin.txt"]
    assert saved_copies() == [b"version one\n"]


def refused_by_open(*_args, **_options):
    raise PermissionError(errno.EACCES, "Permission denied")


def refused_by_replace(code):
    def refuse(*_args, **_options):
        error = PermissionError(errno.EACCES, "The process cannot access the file because it is being used by another process")
        error.winerror = code
        raise error
    return refuse


def held_open(patch, target, refused=refused_by_open):
    real_open, real_io_open = Path.open, io.open

    def path_open(path, mode="r", *args, **options):
        return refused() if path == target and mode != "rb" else real_open(path, mode, *args, **options)

    def io_open(file, mode="r", *args, **options):
        return refused() if str(file) == str(target) and mode != "rb" else real_io_open(file, mode, *args, **options)

    patch.setattr(Path, "open", path_open)
    patch.setattr("builtins.open", io_open)


def saved_copies():
    return [path.read_bytes() for path in restore_points.RESTORE_FOLDER.glob("*.copy")]


@pytest.fixture(params=[5, 32, 33])
def open_in_another_program(restore_folder_and_home, monkeypatch, request):
    monkeypatch.setattr(shell.sys, "platform", "win32")
    target = restore_folder_and_home / "n.txt"
    target.write_bytes(b"version one\n")
    computer.computer_write_file(str(target), "the second version\n")
    real_replace = os.replace
    refuse = refused_by_replace(request.param)
    monkeypatch.setattr(restore_points.os, "replace", lambda source, place: (refuse if Path(place) == target else real_replace)(source, place))
    return target


def writes_that_fail_after(*written_before_each_failure):
    real_write, failures = restore_points._write_some, iter(written_before_each_failure)

    def write(handle, data):
        written = next(failures, None)
        if written is None:
            return real_write(handle, data)
        real_write(handle, data[:written])
        raise PermissionError(errno.EACCES, "Permission denied")

    return write


def test_undo_works_where_an_open_file_has_no_mode_to_set(restore_folder_and_home, monkeypatch):
    monkeypatch.delattr(os, "fchmod", raising=False)
    target, twin = restore_folder_and_home / "n.txt", restore_folder_and_home / "twin.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    assert "back the way it was" in asked_then_undone()
    os.link(target, twin)
    computer.computer_write_file(str(target), "v2")
    assert "back the way it was" in asked_then_undone()
    assert (target.read_text(), twin.read_text()) == ("v1", "v1")


def test_a_file_windows_will_not_swap_while_it_is_open_is_put_back_in_place(open_in_another_program):
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"
    assert [path.name for path in open_in_another_program.parent.iterdir()] == ["n.txt"]
    assert saved_copies() == []


def test_a_longer_version_is_put_back_over_a_shorter_one(open_in_another_program, monkeypatch):
    open_in_another_program.write_bytes(b"a much longer version than the one before\n")
    computer.computer_write_file(str(open_in_another_program), "short\n")
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"a much longer version than the one before\n"


def test_a_file_another_program_holds_keeps_its_undo_until_it_is_closed(open_in_another_program, monkeypatch):
    with monkeypatch.context() as patch:
        held_open(patch, open_in_another_program)
        answer = asked_then_undone()
    assert "another program" in answer and "Nothing was changed" in answer
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert saved_copies() == [b"version one\n"]
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"


def test_a_file_that_cannot_even_be_read_keeps_its_undo(open_in_another_program, monkeypatch):
    card = computer.needs_ok("computer_undo_last_change", {}, set())
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_fingerprint", refused_by_open)
        answer = computer.undo_for_card(card)
    assert "another program" in answer and "Nothing was changed" in answer
    assert saved_copies() == [b"version one\n"]


def test_a_write_refused_partway_leaves_the_file_as_it_was(open_in_another_program, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_that_fail_after(5))
        answer = asked_then_undone()
    assert "holds what it held before" in answer and "Permission denied" in answer
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert saved_copies() == [b"version one\n"]
    assert "back the way it was" in asked_then_undone()


def test_a_disk_that_fails_to_keep_the_text_counts_as_a_failed_write(open_in_another_program, monkeypatch):
    real_fsync, failures = os.fsync, iter([OSError(errno.EIO, "Input/output error")])

    def fail_once(descriptor):
        is_the_file = os.path.samestat(os.fstat(descriptor), os.stat(open_in_another_program))
        failure = next(failures, None) if is_the_file else None
        if failure:
            raise failure
        real_fsync(descriptor)

    monkeypatch.setattr(restore_points.os, "fsync", fail_once)
    assert "holds what it held before" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert saved_copies() == [b"version one\n"]


def test_a_file_left_half_written_is_named_so_and_can_be_undone_later(open_in_another_program, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_that_fail_after(5, 3))
        answer = asked_then_undone()
    assert "may hold part of both" in answer and "Nothing was changed" not in answer
    assert open_in_another_program.read_bytes() == b"thesiecond version\n"
    assert not restore_points.last_point()["putting_back"]
    assert saved_copies() == [b"version one\n"]
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"


def test_the_copy_stays_when_the_file_does_not_hold_it_afterwards(open_in_another_program, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_overwrite_without_emptying", lambda path, *_rest: path.write_bytes(b"something else"))
        answer = asked_then_undone()
    assert "does not hold the saved copy" in answer
    assert saved_copies() == [b"version one\n"]
    open_in_another_program.write_bytes(b"version one\n")
    refused_as_changed(open_in_another_program, b"version one\n")


def test_a_put_back_that_could_not_be_checked_is_settled_by_the_next_undo(open_in_another_program, monkeypatch):
    real_overwrite, real_fingerprint = restore_points._overwrite_without_emptying, restore_points._fingerprint
    with monkeypatch.context() as patch:
        def overwrite_then_lock(path, *rest):
            is_written = real_overwrite(path, *rest)
            patch.setattr(restore_points, "_fingerprint", lambda place: refused_by_open() if Path(place) == path else real_fingerprint(place))
            return is_written

        patch.setattr(restore_points, "_overwrite_without_emptying", overwrite_then_lock)
        assert "could not be read back" in asked_then_undone()
    assert saved_copies() == [b"version one\n"]
    open_in_another_program.write_bytes(b"versiecond version\n")
    assert "has changed since" in asked_then_undone()
    open_in_another_program.write_bytes(b"version one\n")
    assert "back the way it was" in asked_then_undone()
    assert saved_copies() == []


class TheComputerStopped(BaseException):
    pass


def writes_cut_off_after(written):
    real_write = restore_points._write_some

    def write(handle, data):
        real_write(handle, data[:written])
        raise TheComputerStopped

    return write


def undo_cut_off_after(monkeypatch, written):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_cut_off_after(written))
        with pytest.raises(TheComputerStopped):
            asked_then_undone()


def refused_as_changed(target, copy):
    theirs, stored = target.read_bytes(), restore_points._stored_path(restore_points.last_point())
    for _again in range(2):
        answer = asked_then_undone()
        assert "has changed since" in answer and f"The saved copy is kept in {stored}." in answer
        assert target.read_bytes() == theirs and stored.read_bytes() == copy


def test_an_undo_the_computer_cut_off_before_the_first_byte_is_finished_by_the_next_one(open_in_another_program, monkeypatch):
    undo_cut_off_after(monkeypatch, 0)
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"
    assert saved_copies() == []


@pytest.mark.parametrize("before,after,written,left", [
    (b"version one\n", "the second version\n", 5, b"versiecond version\n"), (b"version one\n", "the second version\n", 12, b"version one\nersion\n"),
    (b"a much longer version than the one before\n", "short\n", 20, b"a much longer versio")])
def test_a_mix_left_by_a_cut_off_undo_is_refused_as_it_could_be_their_edit(open_in_another_program, monkeypatch, before, after, written, left):
    open_in_another_program.write_bytes(before)
    computer.computer_write_file(str(open_in_another_program), after)
    undo_cut_off_after(monkeypatch, written)
    assert open_in_another_program.read_bytes() == left
    refused_as_changed(open_in_another_program, before)


def undo_stopped_once_the_file_is_whole(monkeypatch):
    def stop(_point):
        raise TheComputerStopped

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_check_it_holds_the_copy", stop)
        with pytest.raises(TheComputerStopped):
            asked_then_undone()


def test_an_undo_the_computer_stopped_once_the_file_was_whole_is_finished_by_the_next_one(open_in_another_program, monkeypatch):
    undo_stopped_once_the_file_is_whole(monkeypatch)
    assert open_in_another_program.read_bytes() == b"version one\n"
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"
    assert saved_copies() == [] and restore_points.last_point() is None


def undo_stopped_during_the_cleanup(folder, monkeypatch, is_copy_gone):
    target, real_forget = folder / "n.txt", restore_points._forget
    target.write_bytes(b"version one\n")
    computer.computer_write_file(str(target), "the second version\n")

    def stop_during_the_cleanup(point):
        if is_copy_gone:
            real_forget(point)
        raise TheComputerStopped

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_forget", stop_during_the_cleanup)
        with pytest.raises(TheComputerStopped):
            asked_then_undone()
    assert target.read_bytes() == b"version one\n"
    return target


@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize("is_copy_gone,now_in_the_file", [
    (True, b"version one\n"), (True, b"their own words\n"), (False, b"version one\n")])
def test_an_undo_stopped_during_the_cleanup_says_the_file_is_back(
        restore_folder_and_home, monkeypatch, platform, is_copy_gone, now_in_the_file):
    monkeypatch.setattr(shell.sys, "platform", platform)
    target = undo_stopped_during_the_cleanup(restore_folder_and_home, monkeypatch, is_copy_gone)
    target.write_bytes(now_in_the_file)
    answer = asked_then_undone()
    assert f"{target} was already put back the way it was" in answer and "missing" not in answer
    assert target.read_bytes() == now_in_the_file
    assert saved_copies() == [] and restore_points.last_point() is None


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
@pytest.mark.parametrize("now_in_the_file", [b"their own words\n", b"\0" * len(b"version one\n"), b"", b"version"])
def test_a_file_that_differs_after_an_undo_stopped_during_the_cleanup_keeps_its_copy(
        restore_folder_and_home, monkeypatch, platform, now_in_the_file):
    monkeypatch.setattr(shell.sys, "platform", platform)
    target = undo_stopped_during_the_cleanup(restore_folder_and_home, monkeypatch, is_copy_gone=False)
    target.write_bytes(now_in_the_file)
    refused_as_changed(target, b"version one\n")


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_a_file_that_holds_artys_text_after_an_undo_stopped_during_the_cleanup_is_put_back(restore_folder_and_home, monkeypatch, platform):
    monkeypatch.setattr(shell.sys, "platform", platform)
    target = undo_stopped_during_the_cleanup(restore_folder_and_home, monkeypatch, is_copy_gone=False)
    target.write_bytes(b"the second version\n")
    assert "Put " in asked_then_undone()
    assert target.read_bytes() == b"version one\n"
    assert saved_copies() == [] and restore_points.last_point() is None


@pytest.mark.parametrize("mark", ["putting_back", "is_back"])
@pytest.mark.parametrize("value,is_kept", [(True, True), (False, True), ("yes", False), (1, False), (None, False)])
def test_a_point_is_kept_only_with_marks_that_say_yes_or_no(restore_folder_and_home, mark, value, is_kept):
    point = {**_forged_point(restore_folder_and_home / "a.txt"), mark: value}
    restore_points._write_points([point])
    assert restore_points._read_points() == ([point] if is_kept else [])


def test_an_undo_that_cannot_note_the_file_is_back_still_says_so(restore_folder_and_home, monkeypatch, capsys):
    target = restore_folder_and_home / "n.txt"
    target.write_bytes(b"version one\n")
    computer.computer_write_file(str(target), "the second version\n")
    monkeypatch.setattr(restore_points, "_note", refused_by_open)
    assert "back the way it was" in asked_then_undone()
    assert target.read_bytes() == b"version one\n" and restore_points.last_point() is None
    assert f"couldn't note that {target} is back" in capsys.readouterr().out


@pytest.mark.parametrize("before,after,theirs", [
    (b"x=1,y=1", "x=2,y=2", b"x=1,y=2"), (b"x=1,y=1\n", "x=2\n", b"x=1,"), (b"x=1\n", "x=2,y=2\n", b"x=1\ny=2\n")])
def test_their_edit_after_the_whole_copy_was_back_but_not_noted_is_kept(open_in_another_program, monkeypatch, before, after, theirs):
    open_in_another_program.write_bytes(before)
    computer.computer_write_file(str(open_in_another_program), after)
    undo_stopped_once_the_file_is_whole(monkeypatch)
    open_in_another_program.write_bytes(theirs)
    refused_as_changed(open_in_another_program, before)


@pytest.mark.parametrize("theirs", [b"version ond version\n", b"vhe second version\n", b"versi and their own words\n", b"versi", b"", b"versiecond version\nmore\n"])
def test_their_edit_after_an_undo_was_cut_off_is_kept_and_the_copy_named(open_in_another_program, monkeypatch, theirs):
    undo_cut_off_after(monkeypatch, 5)
    open_in_another_program.write_bytes(theirs)
    refused_as_changed(open_in_another_program, b"version one\n")


def test_a_cut_off_undo_is_still_known_after_another_program_held_the_file(open_in_another_program, monkeypatch):
    undo_cut_off_after(monkeypatch, 0)
    with monkeypatch.context() as patch:
        held_open(patch, open_in_another_program)
        assert "another program" in asked_then_undone()
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"


@pytest.mark.parametrize("theirs", [b"A t second version\nmore\n", b"A third version\non\n", b"A t second version\n"])
def test_a_mix_left_by_a_cut_off_edit_of_artys_is_refused_as_it_could_be_theirs(open_in_another_program, monkeypatch, theirs):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_cut_off_after(3))
        patch.setattr(restore_points, "_recover", lambda point: None)
        with pytest.raises(TheComputerStopped):
            computer.computer_write_file(str(open_in_another_program), "A third version\n")
    assert open_in_another_program.read_bytes() == b"A t second version\n"
    refused_and_the_copy_named(open_in_another_program, theirs, b"the second version\n")


def finish_refused(patch):
    patch.setattr(restore_points, "finish", refused_by_open)


def refused_and_the_copy_named(target, theirs, copy):
    target.write_bytes(theirs)
    stored = restore_points._stored_path(restore_points.last_point())
    answer = asked_then_undone()
    assert "may not have finished" in answer and f"The saved copy is kept in {stored}." in answer
    assert target.read_bytes() == theirs and stored.read_bytes() == copy


def test_their_edit_after_a_whole_write_whose_end_was_not_noted_is_kept(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "win32")
    target = restore_folder_and_home / "n.txt"
    target.write_bytes(b"x=1,y=1")
    with monkeypatch.context() as patch:
        finish_refused(patch)
        assert "Wrote" in computer.computer_write_file(str(target), "x=2,y=2")
    refused_and_the_copy_named(target, b"x=2,y=1", b"x=1,y=1")


@pytest.mark.parametrize("before,written,theirs", [
    (b"x=1,y=1", "x=2,y=2", b"x=2,y=1"), (b"x=1,y=1\n", "x=2,y=2\n", b"x=2,y=1\n"), (b"x=1,y=1\n", "x=2\n", b"x=2\ny=1\n"), (b"x=1\n", "x=2,y=2\n", b"x=2\n")])
def test_their_edit_after_a_whole_write_in_place_is_kept(open_in_another_program, monkeypatch, before, written, theirs):
    open_in_another_program.write_bytes(before)
    with monkeypatch.context() as patch:
        finish_refused(patch)
        assert "Wrote" in computer.computer_write_file(str(open_in_another_program), written)
    refused_and_the_copy_named(open_in_another_program, theirs, before)


@pytest.mark.parametrize("before,written,theirs", [
    (b"x=1,y=1", "x=2,y=2", b"x=2,y=1"), (b"x=1,y=1\n", "x=2,y=2\n", b"x=2,y=1\n"), (b"x=1,y=1\n", "x=2\n", b"x=2\ny=1\n"), (b"x=1\n", "x=2,y=2\n", b"x=2\n")])
def test_their_edit_after_the_computer_stopped_behind_the_last_byte_is_kept(open_in_another_program, monkeypatch, before, written, theirs):
    open_in_another_program.write_bytes(before)
    real_write = restore_points._write_some

    def stop_once_it_is_whole(handle, data):
        count = real_write(handle, data)
        if open_in_another_program.read_bytes().startswith(written.encode()):
            raise TheComputerStopped
        return count

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", stop_once_it_is_whole)
        patch.setattr(restore_points, "_recover", lambda point: None)
        with pytest.raises(TheComputerStopped):
            computer.computer_write_file(str(open_in_another_program), written)
    refused_and_the_copy_named(open_in_another_program, theirs, before)


def test_a_file_too_big_for_a_copy_is_written_in_place_all_the_same(open_in_another_program, monkeypatch):
    monkeypatch.setattr(restore_points, "MAX_SNAPSHOT_FILE_BYTES", 5)
    assert "can't be undone" in computer.computer_write_file(str(open_in_another_program), "a third version\n")
    assert open_in_another_program.read_bytes() == b"a third version\n"


def test_a_refused_undo_clears_its_mark_and_does_not_settle_what_was_never_begun(open_in_another_program, monkeypatch):
    open_in_another_program.write_bytes(b"version one\n")
    with monkeypatch.context() as patch:
        finish_refused(patch)
        computer.computer_write_file(str(open_in_another_program), "a third version\n")
        open_in_another_program.write_bytes(b"version one\n")
        patch.setattr(restore_points, "_write_some", writes_that_fail_after(5))
        assert "holds what it held before" in asked_then_undone()
    point = restore_points.last_point()
    assert (point["after"], point["putting_back"]) == (None, False)


def test_an_old_second_version_nobody_lists_is_removed(open_in_another_program):
    left = restore_points.RESTORE_FOLDER / f"{'0' * 32}.other-version"
    left.write_bytes(b"left\n")
    _age(left, restore_points.UNTRACKED_COPY_GRACE_SECONDS + 60)
    restore_points.last_point()
    assert not left.exists()


def no_room(*_args, **_options):
    raise OSError(errno.ENOSPC, "No space left on device")


@pytest.mark.parametrize("place,name,refusal", [
    (restore_points, "_overwrite_without_emptying", refused_by_open), (restore_points, "_write_some", "fails once"),
    (restore_points, "_write_copy", no_room)])
def test_after_a_refused_undo_their_own_edit_is_never_overwritten(open_in_another_program, monkeypatch, place, name, refusal):
    with monkeypatch.context() as patch:
        patch.setattr(place, name, writes_that_fail_after(5) if refusal == "fails once" else refusal)
        assert "back the way it was" not in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"the second version\n"
    for theirs in (b"", b"version", b"versiecond version\n"):
        open_in_another_program.write_bytes(theirs)
        assert "has changed since" in asked_then_undone()
        assert open_in_another_program.read_bytes() == theirs
    assert saved_copies() == [b"version one\n"]


def test_an_edit_saved_right_after_the_put_back_is_never_overwritten(open_in_another_program, monkeypatch):
    real_overwrite = restore_points._overwrite_without_emptying

    def overwrite_then_they_save(path, *rest):
        is_written = real_overwrite(path, *rest)
        path.write_bytes(b"versiecond version\n")
        return is_written

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_overwrite_without_emptying", overwrite_then_they_save)
        assert "does not hold the saved copy" in asked_then_undone()
    assert "has changed since" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"versiecond version\n"


def test_an_edit_saved_just_before_the_file_is_opened_is_never_overwritten(open_in_another_program, monkeypatch):
    real_overwrite = restore_points._overwrite_without_emptying

    def they_save_first(path, *rest):
        path.write_bytes(b"their own words\n")
        return real_overwrite(path, *rest)

    monkeypatch.setattr(restore_points, "_overwrite_without_emptying", they_save_first)
    assert "has changed since" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"their own words\n"


def test_a_disk_that_takes_a_few_bytes_at_a_time_gets_them_all(open_in_another_program, monkeypatch):
    monkeypatch.setattr(restore_points, "_write_some", lambda handle, data: handle.write(data[:5]))
    assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"


def test_a_new_file_windows_will_not_swap_in_is_written_all_the_same(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "win32")
    target, real_replace = restore_folder_and_home / "new.txt", os.replace
    monkeypatch.setattr(restore_points.os, "replace",
                        lambda source, place: (refused_by_replace(5) if Path(place) == target else real_replace)(source, place))
    assert "Wrote" in computer.computer_write_file(str(target), "made\n")
    assert target.read_bytes() == b"made\n"


def test_leftovers_a_program_holds_do_not_make_a_finished_undo_look_undone(open_in_another_program, monkeypatch):
    real_unlink = Path.unlink
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", lambda path, **options: real_unlink(path, **options) if path.suffix == ".json" else refused_by_replace(32)())
        assert "back the way it was" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"version one\n"
    assert restore_points.last_point() is None


def test_an_edit_saved_while_windows_refuses_the_swap_is_not_overwritten(open_in_another_program, monkeypatch):
    def save_then_refuse(_source, place):
        Path(place).write_bytes(b"their own words\n")
        refused_by_replace(5)()

    real_replace = os.replace
    monkeypatch.setattr(restore_points.os, "replace",
                        lambda source, place: (save_then_refuse if Path(place) == open_in_another_program else real_replace)(source, place))
    assert "has changed since" in asked_then_undone()
    assert open_in_another_program.read_bytes() == b"their own words\n"
    assert not restore_points.last_point()["putting_back"]


def test_a_write_of_artys_refused_partway_on_windows_leaves_the_file_as_it_was(open_in_another_program, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_that_fail_after(5))
        assert "Could not write" in computer.computer_write_file(str(open_in_another_program), "a third version\n")
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert saved_copies() == [b"version one\n"]


@pytest.mark.parametrize("failures,kind,told", [
    ((5,), restore_points.StoppedPartway, "holds what it held before."), ((5, 3), restore_points.LeftMixed, "may hold part of both versions now.")])
def test_a_write_of_artys_that_failed_says_what_the_file_holds_and_is_put_back(open_in_another_program, monkeypatch, failures, kind, told):
    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_write_some", writes_that_fail_after(*failures))
        with pytest.raises(OSError) as problem:
            restore_points.protected_write(open_in_another_program, "computer_write_file", b"a third version\n")
    assert type(problem.value) is kind and isinstance(problem.value.__cause__, PermissionError)
    assert str(problem.value) == f"writing to {open_in_another_program} stopped partway (Permission denied). The file {told}"
    assert open_in_another_program.read_bytes() == b"the second version\n"
    assert saved_copies() == [b"version one\n"]


CHANGED = ("Didn't undo: {} has changed since Arty's edit, and putting the old copy back would overwrite that. Nothing was changed.")
MAY_NOT_HAVE_FINISHED = ("Didn't undo: Arty's write to {} may not have finished, and the file now holds something other than Arty's text or the "
                         "saved copy, so putting the copy back could lose changes. Nothing was changed.")


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
@pytest.mark.parametrize("existed", [True, False])
@pytest.mark.parametrize("is_noted,told", [(True, CHANGED), (False, MAY_NOT_HAVE_FINISHED)])
def test_a_refused_undo_names_the_saved_copy_only_if_there_is_one(
        restore_folder_and_home, monkeypatch, platform, existed, is_noted, told):
    monkeypatch.setattr(shell.sys, "platform", platform)
    target = restore_folder_and_home / "n.txt"
    if existed:
        target.write_bytes(b"version one\n")
    with monkeypatch.context() as patch:
        if not is_noted:
            finish_refused(patch)
        computer.computer_write_file(str(target), "the second version\n")
    target.write_bytes(b"their own words\n")
    stored = restore_points._stored_path(restore_points.last_point())
    where = f" The saved copy is kept in {stored}." if existed else ""
    assert asked_then_undone() == told.format(target) + where


def test_a_created_file_another_program_holds_is_removed_by_a_later_undo(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "win32")
    target = restore_folder_and_home / "made.txt"
    computer.computer_write_file(str(target), "made")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", refused_by_replace(32))
        assert "another program" in asked_then_undone()
    assert "Removed" in asked_then_undone()


def test_a_refused_swap_off_windows_is_told_as_it_always_was(restore_folder_and_home, monkeypatch):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    real_replace = os.replace
    monkeypatch.setattr(restore_points.os, "replace",
                        lambda source, place: refused_by_open() if Path(place) == target else real_replace(source, place))
    answer = asked_then_undone()
    assert "can't write to" in answer and "restore point was dropped" in answer
    assert target.read_text() == "v2"


@pytest.mark.parametrize("place,name", [(restore_points, "_fingerprint"), (Path, "unlink")])
def test_a_refusal_around_the_undo_is_told_off_windows_as_it_always_was(restore_folder_and_home, monkeypatch, place, name):
    monkeypatch.setattr(shell.sys, "platform", "linux")
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")
    card = computer.needs_ok("computer_undo_last_change", {}, set())
    with monkeypatch.context() as patch:
        patch.setattr(place, name, refused_by_open)
        assert computer.undo_for_card(card).startswith("Could not undo that")


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_undo_gives_the_file_its_mode_past_the_umask_on_both_ways(restore_folder_and_home):
    target, twin = restore_folder_and_home / "n.txt", restore_folder_and_home / "twin.txt"
    target.write_text("v1")
    os.chmod(target, 0o666)
    computer.computer_write_file(str(target), "v2")
    asked_then_undone()
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o666
    os.link(target, twin)
    computer.computer_write_file(str(target), "v2")
    os.chmod(target, 0o600)
    asked_then_undone()
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o666


HOLDS_A_FILE = """
import _winapi, sys
handle = _winapi.CreateFile(sys.argv[1], _winapi.GENERIC_READ, int(sys.argv[2]), 0, _winapi.OPEN_EXISTING, 0, 0)
print("held", flush=True)
sys.stdin.read()
"""
SHARES_NOTHING, SHARES_READING, SHARES_READING_AND_WRITING = 0, 1, 3


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows keeps an open file from being written or removed")
@pytest.mark.parametrize("shared", [SHARES_NOTHING, SHARES_READING, SHARES_READING_AND_WRITING])
def test_a_file_a_second_program_holds_on_a_real_windows_never_loses_its_copy(restore_folder_and_home, shared):
    target = restore_folder_and_home / "n.txt"
    target.write_bytes(b"version one\n")
    computer.computer_write_file(str(target), "the second version\n")
    holder = subprocess.Popen([sys.executable, "-c", HOLDS_A_FILE, str(target), str(shared)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert holder.stdout.readline().strip() == b"held"
        answer = asked_then_undone()
    finally:
        holder.communicate()
    if shared != SHARES_READING_AND_WRITING:
        assert "another program" in answer and "Nothing was changed" in answer
        assert target.read_bytes() == b"the second version\n"
        assert saved_copies() == [b"version one\n"]
        answer = asked_then_undone()
    assert "back the way it was" in answer
    assert target.read_bytes() == b"version one\n"
    assert saved_copies() == []


@works_in_place_by_emptying
def test_an_in_place_put_back_stages_the_copy_in_artys_own_folder(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    twin = restore_folder_and_home / "twin.txt"
    target.write_text("v1")
    os.link(target, twin)
    computer.computer_write_file(str(target), "v2")
    saved_copy = restore_points._stored_path(restore_points.last_point())
    sources = []
    real_copy = shutil.copyfileobj

    def note_source(source, destination, *args, **kwargs):
        if getattr(destination, "name", None) == str(target):
            sources.append(Path(source.name))
        return real_copy(source, destination, *args, **kwargs)

    monkeypatch.setattr(restore_points.shutil, "copyfileobj", note_source)
    assert "back the way it was" in asked_then_undone()
    assert len(sources) == 1
    assert sources[0].parent == restore_points.RESTORE_FOLDER
    assert sources[0] != saved_copy
    assert not sources[0].exists()


def test_a_put_back_that_fails_part_way_leaves_no_temporary_file(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    target.write_text("v1")
    computer.computer_write_file(str(target), "v2")

    def half_written(point, destination):
        Path(destination).write_text("v")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(restore_points, "_write_copy", half_written)
    assert "No space left" in asked_then_undone()
    assert target.read_text() == "v2"
    assert sorted(path.name for path in restore_folder_and_home.iterdir()) == ["n.txt"]


@pytest.mark.parametrize("missing_key", ["intended", "after"])
def test_a_point_missing_a_key_is_set_aside_without_an_error(restore_folder_and_home, missing_key):
    target = restore_folder_and_home / "n.txt"
    target.write_text("their own text")
    point = _forged_point(target)
    restore_points.RESTORE_FOLDER.mkdir(parents=True)
    restore_points._stored_path(point).write_text("old")
    restore_points._write_points([{key: value for key, value in point.items() if key != missing_key}])
    assert asked_then_undone() == restore_points.NOTHING_TO_UNDO
    assert target.read_text() == "their own text"
    assert restore_points._stored_path(point).exists()


def _hard_linked_and_overwritten(folder):
    target = folder / "n.txt"
    target.write_text("version one\n")
    os.link(target, folder / "twin.txt")
    computer.computer_write_file(str(target), "version two\n")
    return target


@works_in_place_by_emptying
@pytest.mark.parametrize("theirs", [b"ver and their own words\n", b"version one", b"vers", b"ver", b"v", b""])
def test_their_edit_after_a_put_back_cut_short_is_not_overwritten(restore_folder_and_home, monkeypatch, theirs):
    target = _hard_linked_and_overwritten(restore_folder_and_home)
    with monkeypatch.context() as patch:
        patch.setattr(restore_points.shutil, "copyfileobj", _copy_that_dies_part_way_into(target, 3))
        assert "No space left" in asked_then_undone()
    target.write_bytes(theirs)
    refused_as_changed(target, b"version one\n")


@works_in_place_by_emptying
def test_a_put_back_in_place_the_computer_stopped_once_it_was_whole_is_finished_by_the_next_one(restore_folder_and_home, monkeypatch):
    target = _hard_linked_and_overwritten(restore_folder_and_home)

    def stop(_handle, _mode):
        raise TheComputerStopped

    with monkeypatch.context() as patch:
        patch.setattr(restore_points, "_give_the_mode", stop)
        with pytest.raises(TheComputerStopped):
            asked_then_undone()
    assert target.read_bytes() == b"version one\n"
    assert "back the way it was" in asked_then_undone()
    assert (target.read_bytes(), saved_copies()) == (b"version one\n", [])


def test_the_first_version_they_saved_themselves_counts_as_their_edit(restore_folder_and_home):
    target = _hard_linked_and_overwritten(restore_folder_and_home)
    target.write_bytes(b"version one\n")
    refused_as_changed(target, b"version one\n")


@works_in_place_by_emptying
def test_their_edit_after_a_put_back_that_could_not_open_the_file_is_not_overwritten(
        restore_folder_and_home, monkeypatch):
    target = _hard_linked_and_overwritten(restore_folder_and_home)
    real_open = Path.open

    def open_fails_for_writing(self, mode="r", *args, **kwargs):
        if self == target and any(letter in mode for letter in "wa+"):
            raise OSError(errno.EIO, "Input/output error")
        return real_open(self, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_fails_for_writing)
        assert "Input/output error" in asked_then_undone()
    assert target.read_text() == "version two\n"
    target.write_text("their own words\n")
    assert "has changed since" in asked_then_undone()
    assert target.read_text() == "their own words\n"


@works_in_place_by_emptying
def test_a_staged_copy_that_fails_part_way_is_removed(restore_folder_and_home, monkeypatch):
    target = _hard_linked_and_overwritten(restore_folder_and_home)

    def half_copied(source, destination, *args, **kwargs):
        Path(destination).write_text("vers")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(restore_points.shutil, "copyfile", half_copied)
    assert "No space left" in asked_then_undone()
    assert target.read_text() == "version two\n"
    assert list(restore_points.RESTORE_FOLDER.glob(f"*{restore_points.PUTTING_BACK_INFIX}*")) == []
