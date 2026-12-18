import errno
import hashlib
import json
import os
import shutil
import stat
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, registry, restore_points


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


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores folder permissions")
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


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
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


def test_an_in_place_put_back_that_dies_part_way_can_be_retried(restore_folder_and_home, monkeypatch):
    target = restore_folder_and_home / "n.txt"
    twin = restore_folder_and_home / "twin.txt"
    target.write_text("version one\n")
    os.link(target, twin)
    computer.computer_write_file(str(target), "version two\n")
    with monkeypatch.context() as patch:
        patch.setattr(restore_points.shutil, "copyfileobj", _copy_that_dies_part_way_into(target, 3))
        assert "No space left" in asked_then_undone()
    assert target.read_text() == "ver"
    assert "back the way it was" in asked_then_undone()
    assert (target.read_text(), twin.read_text()) == ("version one\n", "version one\n")
    assert sorted(path.name for path in restore_folder_and_home.iterdir()) == ["n.txt", "twin.txt"]
    assert list(restore_points.RESTORE_FOLDER.glob("*.copy")) == []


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


def test_their_edit_after_a_put_back_cut_short_is_not_overwritten(restore_folder_and_home, monkeypatch):
    target = _hard_linked_and_overwritten(restore_folder_and_home)
    with monkeypatch.context() as patch:
        patch.setattr(restore_points.shutil, "copyfileobj", _copy_that_dies_part_way_into(target, 3))
        assert "No space left" in asked_then_undone()
    target.write_text("ver and their own words\n")
    assert "has changed since" in asked_then_undone()
    assert target.read_text() == "ver and their own words\n"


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


def test_a_staged_copy_that_fails_part_way_is_removed(restore_folder_and_home, monkeypatch):
    target = _hard_linked_and_overwritten(restore_folder_and_home)

    def half_copied(source, destination, *args, **kwargs):
        Path(destination).write_text("vers")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(restore_points.shutil, "copyfile", half_copied)
    assert "No space left" in asked_then_undone()
    assert target.read_text() == "version two\n"
    assert list(restore_points.RESTORE_FOLDER.glob(f"*{restore_points.PUTTING_BACK_INFIX}*")) == []
