import errno
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import HAS_POSIX_MODES
from process import link, shown_text
from process.tools import computer, edit_journal, registry, restore_points, three_way

FIRST_TEXT = "".join(f"line {number}\n" for number in range(1, 11))
SECOND_TEXT = "alpha\nbeta\ngamma\n"
NO_SPACE = "No space left on device"
UNDO_TASK = "computer_undo_task"
RETRY = "computer_retry_failed_step"


class Crash(BaseException):
    pass


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(computer, "available", lambda: True)
    monkeypatch.setattr(registry, "_allowed", lambda key: True)
    monkeypatch.setattr(computer, "HOME", tmp_path / "home")
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


@pytest.fixture
def failing_second_write(monkeypatch):
    real_write = restore_points._write_atomically
    failing = {"name": "second.txt"}

    def write(path, data):
        if path.name == failing["name"]:
            raise OSError(errno.ENOSPC, NO_SPACE)
        return real_write(path, data)

    monkeypatch.setattr(restore_points, "_write_atomically", write)
    return failing


def two_files(home):
    first, second = home / "first.txt", home / "second.txt"
    first.write_text(FIRST_TEXT)
    second.write_text(SECOND_TEXT)
    return first, second


def two_file_edit(first, second):
    computer.new_reply()
    first_answer = computer.computer_edit_file(str(first), "line 2\n", "line two by arty\n")
    second_answer = computer.computer_edit_file(str(second), "beta\n", "beta by arty\n")
    return first_answer, second_answer


def asked(name, args=None):
    question = registry.needs_ok(name, args or {}, set())
    assert question, f"{name} asked nothing"
    return question


def asked_and_run(name, args=None):
    question = asked(name, args)
    return question, registry.run(name, args or {}, card=question)


def statuses(task):
    return dict(edit_journal.owned_changes(task))


def test_a_two_file_edit_whose_second_write_fails_changes_only_the_first(home, failing_second_write):
    first, second = two_files(home)
    first_answer, second_answer = two_file_edit(first, second)
    assert first_answer.startswith("Edited")
    assert NO_SPACE in second_answer
    assert "line two by arty" in first.read_text()
    assert second.read_text() == SECOND_TEXT
    task = edit_journal.latest_with_failures()
    assert statuses(task) == {str(first): "done", str(second): f"failed ({NO_SPACE})"}
    assert "computer_retry_failed_step" in second_answer


def test_undo_after_the_user_edited_the_first_file_keeps_their_edit(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    first.write_text(first.read_text().replace("line 9\n", "line 9 by the user\n"))
    question, answer = asked_and_run(UNDO_TASK)
    assert "done, edited since" in question
    assert f"{second}: failed ({NO_SPACE})" in question
    assert "your later lines are kept" in question
    assert "Preview of" in question and "-line two by arty" in question and "+line 2" in question
    assert first.read_text() == FIRST_TEXT.replace("line 9\n", "line 9 by the user\n")
    assert second.read_text() == SECOND_TEXT
    assert "your later lines are kept" in answer
    assert statuses(edit_journal.load(edit_journal.latest_task(edit_journal.STEP_STATES)["id"]))[str(second)] == (
        "failed, dropped by the undo")
    assert registry.needs_ok(RETRY, {}, set()) is None


def test_a_clean_undo_puts_the_file_back_exactly(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    question, _ = asked_and_run(UNDO_TASK)
    assert "put back the way it was" in question
    assert first.read_text() == FIRST_TEXT


def test_a_conflicting_user_edit_is_kept_by_default_and_previewed(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    users = first.read_text().replace("line two by arty\n", "line two by the user\n")
    first.write_text(users)
    question, answer = asked_and_run(UNDO_TASK)
    assert "kept exactly as you have it (the default)" in question
    assert "Preview of" in question and "-line two by the user" in question and "+line 2" in question
    assert first.read_text() == users
    assert "kept exactly as you have it" in answer


def test_the_version_before_arty_replaces_a_conflict_only_when_chosen_and_stays_recoverable(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    users = first.read_text().replace("line two by arty\n", "line two by the user\n")
    first.write_text(users)
    question, _ = asked_and_run(UNDO_TASK, {"conflicts": "take_before"})
    assert "replacing your edit" in question
    assert first.read_text() == FIRST_TEXT
    registry.run("computer_undo_last_change", {}, card=asked("computer_undo_last_change"))
    assert first.read_text() == users


def test_retry_runs_only_the_failed_step_against_the_current_text(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    second.write_text("a line the user added\n" + SECOND_TEXT)
    first_inode = first.stat().st_ino
    first_points = [point for point in restore_points._read_points() if point["path"] == str(first)]
    failing_second_write["name"] = ""
    question, answer = asked_and_run(RETRY)
    assert f"{second}: change part of a file again" in question
    assert str(first) not in question.split("It would retry:")[1]
    assert second.read_text() == "a line the user added\nalpha\nbeta by arty\ngamma\n"
    assert first.stat().st_ino == first_inode
    assert [point for point in restore_points._read_points() if point["path"] == str(first)] == first_points
    task = edit_journal.latest_with_changes()
    assert statuses(task) == {str(first): "done", str(second): "done"}
    assert "Retried" in answer


def test_retry_is_refused_when_its_precondition_no_longer_holds(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    second.write_text("the user rewrote it\n")
    failing_second_write["name"] = ""
    _, answer = asked_and_run(RETRY)
    assert "not retried" in answer
    assert second.read_text() == "the user rewrote it\n"


def test_a_failed_overwrite_is_retried_only_while_the_file_is_unchanged(home, failing_second_write):
    target = home / "second.txt"
    target.write_text("old\n")
    computer.new_reply()
    assert NO_SPACE in computer.computer_write_file(str(target), "new\n")
    failing_second_write["name"] = ""
    target.write_text("the user's own\n")
    _, answer = asked_and_run(RETRY)
    assert "changed since" in answer
    assert target.read_text() == "the user's own\n"


def test_a_crash_between_the_temporary_write_and_the_rename_leaves_the_old_file(home, monkeypatch):
    target = home / "notes.txt"
    target.write_text("the old text\n")
    real_replace = os.replace

    def crash_before_renaming(source, destination):
        if restore_points.WRITING_INFIX in str(source):
            raise Crash()
        return real_replace(source, destination)

    monkeypatch.setattr(restore_points.os, "replace", crash_before_renaming)
    computer.new_reply()
    with pytest.raises(Crash):
        computer.computer_write_file(str(target), "the new text\n")
    monkeypatch.setattr(restore_points.os, "replace", real_replace)
    assert target.read_text() == "the old text\n"
    assert [path.name for path in home.iterdir()] == ["notes.txt"]
    task = edit_journal.latest_with_failures()
    assert statuses(task) == {str(target): "failed (the write didn't finish)"}


def test_a_write_goes_through_a_temporary_file_and_a_rename(home, monkeypatch):
    target = home / "notes.txt"
    target.write_text("old")
    os.chmod(target, 0o640)
    renamed = []
    real_replace = os.replace

    def note(source, destination):
        renamed.append((Path(source).name, Path(destination)))
        return real_replace(source, destination)

    monkeypatch.setattr(restore_points.os, "replace", note)
    computer.computer_write_file(str(target), "new")
    assert any(restore_points.WRITING_INFIX in source and destination == target for source, destination in renamed)
    assert target.read_text() == "new"
    assert not HAS_POSIX_MODES or target.stat().st_mode & 0o777 == 0o640


def test_a_file_arty_created_is_removed_only_while_unchanged(home):
    made, kept = home / "made.txt", home / "kept.txt"
    computer.new_reply()
    computer.computer_write_file(str(made), "arty's\n")
    computer.computer_write_file(str(kept), "arty's\n")
    kept.write_text("arty's\nand the user's\n")
    question, _ = asked_and_run(UNDO_TASK)
    assert "Arty created it and you have changed it since: kept as it is" in question
    assert not made.exists()
    assert kept.read_text() == "arty's\nand the user's\n"


def test_undo_refuses_when_the_files_changed_after_the_card(home):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    question = asked(UNDO_TASK)
    target.write_text(target.read_text() + "typed meanwhile\n")
    assert computer.CHANGED_SINCE_CARD == registry.run(UNDO_TASK, {}, card=question)
    assert target.read_text().endswith("typed meanwhile\n")


def test_undo_without_an_allow_card_changes_nothing(home):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    assert "no Allow card" in registry.run(UNDO_TASK, {})
    assert "line two" in target.read_text()


def test_each_reply_is_its_own_task(home):
    first, second = home / "a.txt", home / "b.txt"
    first.write_text(FIRST_TEXT)
    second.write_text(SECOND_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(first), "line 2\n", "line two\n")
    computer.new_reply()
    computer.computer_edit_file(str(second), "beta\n", "BETA\n")
    asked_and_run(UNDO_TASK)
    assert second.read_text() == SECOND_TEXT
    assert "line two" in first.read_text()
    asked_and_run(UNDO_TASK)
    assert first.read_text() == FIRST_TEXT


def test_nothing_to_undo_says_so(home):
    assert registry.needs_ok(UNDO_TASK, {}, set()) is None
    assert "no task" in registry.run(UNDO_TASK, {}).lower()


def test_path_escapes_and_symlinks_out_of_home_are_still_refused(home, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("theirs\n")
    (home / "link.txt").symlink_to(outside)
    computer.new_reply()
    assert "outside their home folder" in computer.computer_edit_file(str(home / "link.txt"), "theirs", "mine")
    assert "outside their home folder" in computer.computer_write_file("../outside.txt", "mine")
    assert outside.read_text() == "theirs\n"
    assert edit_journal.latest_task(edit_journal.STEP_STATES) is None


def test_a_journal_naming_a_path_outside_home_is_not_undone(home, tmp_path):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    task = edit_journal.latest_with_changes()
    outside = tmp_path / "outside.txt"
    outside.write_text(target.read_text())
    task["steps"][0]["path"] = str(outside)
    edit_journal._save(task)
    question, _ = asked_and_run(UNDO_TASK)
    assert "outside the folders Arty may change" in question
    assert "line two" in outside.read_text()


def test_the_journals_are_off_limits_to_arty_s_own_file_tools():
    inside = str(edit_journal.JOURNAL_FOLDER / "x" / "journal.json")
    assert computer._is_a_record(inside, computer._artys_records())


def test_old_journals_are_pruned_with_their_task(home):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    old = edit_journal.latest_with_changes()["id"]
    then = time.time() - edit_journal.KEEP_SECONDS - 60
    os.utime(edit_journal.JOURNAL_FOLDER / old / edit_journal.JOURNAL_NAME, (then, then))
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 3\n", "line three\n")
    assert not (edit_journal.JOURNAL_FOLDER / old).exists()
    assert target.exists()


def test_the_linked_app_card_shows_the_owned_changes_on_one_line(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    question = asked(UNDO_TASK)
    change = computer.asked_change(UNDO_TASK, question)["change"]
    assert shown_text.is_shown_exactly(change)
    assert "first.txt done" in change and "second.txt failed" in change
    card = link.step_card("Phone", "undo", link.shown_step({"change": change}, {"change"}), True)
    assert computer.EDIT_TASK_LABEL.search(card)
    assert "put back the way it was" in registry.run(UNDO_TASK, {}, card=card)
    assert first.read_text() == FIRST_TEXT


def test_a_three_way_merge_keeps_both_sides_or_reports_a_conflict():
    base, mine, theirs = "a\nb\nc\nd\ne\n", "a\nb\nc\nd\nE\n", "A\nb\nc\nd\ne\n"
    assert three_way.merged(base, mine, theirs).text == "A\nb\nc\nd\nE\n"
    assert three_way.merged(base, "a\nB\nc\nd\ne\n", "a\nb2\nc\nd\ne\n").clean is False


def test_a_missing_saved_copy_means_no_undo_rather_than_a_guess(home):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    task = edit_journal.latest_with_changes()
    (edit_journal.JOURNAL_FOLDER / task["id"] / "0.before").unlink()
    question, _ = asked_and_run(UNDO_TASK)
    assert "saved copy of it is missing" in question
    assert "line two" in target.read_text()


def test_a_tampered_journal_is_skipped(home):
    target = home / "a.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    task = edit_journal.latest_with_changes()
    (edit_journal.JOURNAL_FOLDER / task["id"] / edit_journal.JOURNAL_NAME).write_text("not json")
    assert registry.needs_ok(UNDO_TASK, {}, set()) is None
    assert "line two" in target.read_text()


def end_step_fails(monkeypatch):
    real_end = edit_journal.end_step

    def disk_full(handle, error=None):
        raise OSError(errno.ENOSPC, NO_SPACE)

    monkeypatch.setattr(edit_journal, "end_step", disk_full)
    return lambda: monkeypatch.setattr(edit_journal, "end_step", real_end)


def test_a_write_whose_end_was_not_recorded_counts_as_done_and_is_not_applied_twice(home, monkeypatch):
    target = home / "draft.txt"
    target.write_text("draft\n")
    put_back = end_step_fails(monkeypatch)
    computer.new_reply()
    computer.computer_edit_file(str(target), "draft", "draft v2")
    put_back()
    assert target.read_text() == "draft v2\n"
    task = edit_journal.latest_task(edit_journal.STEP_STATES)
    assert statuses(task) == {str(target): "done"}
    assert registry.needs_ok(RETRY, {}, set()) is None
    assert "no failed file step" in registry.run(RETRY, {}).lower()
    asked_and_run(UNDO_TASK)
    assert target.read_text() == "draft\n"


def test_an_unrecorded_write_with_the_file_changed_since_is_edited_since_and_never_retried(home, monkeypatch):
    target = home / "draft.txt"
    target.write_text("draft\nmore\n")
    put_back = end_step_fails(monkeypatch)
    computer.new_reply()
    computer.computer_edit_file(str(target), "draft\n", "draft v2\n")
    put_back()
    target.write_text("their own\nmore\n")
    task = edit_journal.latest_task(edit_journal.STEP_STATES)
    assert statuses(task) == {str(target): "done, edited since"}
    assert registry.needs_ok(RETRY, {}, set()) is None
    assert target.read_text() == "their own\nmore\n"


def test_a_retry_of_an_unfinished_try_needs_the_file_as_it_was_before_it(home, monkeypatch):
    target = home / "draft.txt"
    target.write_text("draft\n")
    real_begin = edit_journal.begin_step
    begun = []

    def crash_after_begin(path, tool, request, after):
        begun.append(real_begin(path, tool, request, after))
        raise Crash()

    monkeypatch.setattr(edit_journal, "begin_step", crash_after_begin)
    computer.new_reply()
    with pytest.raises(Crash):
        computer.computer_edit_file(str(target), "draft", "draft v2")
    monkeypatch.setattr(edit_journal, "begin_step", real_begin)
    assert "draft.txt: change part of a file again" in asked(RETRY)
    target.write_text("draft\nand a line of theirs\n")
    raw = edit_journal._load_raw(begun[0].task)
    answer = edit_journal.retry_step(raw, raw["steps"][0], computer._rebuilt_step, computer._may_restore)
    assert "not retried" in answer
    assert target.read_text() == "draft\nand a line of theirs\n"


def test_a_read_only_file_is_not_overwritten(home):
    target = home / "locked.txt"
    target.write_text("keep me\n")
    os.chmod(target, 0o444)
    try:
        answer = computer.computer_write_file(str(target), "replaced\n")
        assert "Could not write" in answer and "read-only" in answer
        assert target.read_text() == "keep me\n"
        assert target.stat().st_mode & 0o777 == 0o444
    finally:
        os.chmod(target, 0o644)


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_a_file_owned_by_someone_else_is_not_replaced(home, monkeypatch):
    target = home / "theirs.txt"
    target.write_text("keep me\n")
    owner = target.stat().st_uid
    real_getuid = os.getuid
    monkeypatch.setattr(restore_points.os, "getuid", lambda: owner + 1)
    answer = computer.computer_edit_file(str(target), "keep me", "replaced")
    monkeypatch.setattr(restore_points.os, "getuid", real_getuid)
    assert "Could not edit" in answer and "another user" in answer
    assert target.read_text() == "keep me\n"


@pytest.mark.skipif(not HAS_POSIX_MODES, reason="Windows has no file modes or owners like these")
def test_the_temporary_file_is_private_while_it_holds_the_text(home, monkeypatch):
    target = home / "notes.txt"
    target.write_text("old")
    os.chmod(target, 0o644)
    modes = []
    real_fsync = os.fsync

    def note_mode(descriptor):
        modes.append(os.fstat(descriptor).st_mode & 0o777)
        return real_fsync(descriptor)

    monkeypatch.setattr(restore_points.os, "fsync", note_mode)
    computer.computer_write_file(str(target), "new")
    computer.computer_write_file(str(home / "fresh.txt"), "new")
    monkeypatch.setattr(restore_points.os, "fsync", real_fsync)
    assert modes == [0o600, 0o600]
    assert target.stat().st_mode & 0o777 == 0o644
    assert (home / "fresh.txt").stat().st_mode & 0o777 == 0o666 & ~restore_points.UMASK


def a_second_group_of_mine():
    if not HAS_POSIX_MODES:
        return None
    primary = os.getgid()
    return next((group for group in os.getgroups() if group != primary), None)


@pytest.mark.skipif(a_second_group_of_mine() is None, reason="needs a second group to move the file into")
def test_a_write_and_an_undo_keep_the_file_group(home):
    target = home / "shared.txt"
    target.write_text("title: draft\n")
    group = a_second_group_of_mine()
    os.chown(target, -1, group)
    os.chmod(target, 0o664)
    computer.computer_write_file(str(target), "title: final\n")
    assert target.stat().st_gid == group
    assert target.stat().st_mode & 0o777 == 0o664
    point = restore_points.last_point()
    assert restore_points._restored(point)
    assert target.read_text() == "title: draft\n"
    assert target.stat().st_gid == group


def test_stale_temporary_files_next_to_a_write_are_swept(home):
    stale = home / f".notes.txt{restore_points.WRITING_INFIX}{'a' * 32}"
    fresh = home / f".other.txt{restore_points.WRITING_INFIX}{'b' * 32}"
    theirs = home / f".notes.txt{restore_points.WRITING_INFIX}mine"
    for path in (stale, fresh, theirs):
        path.write_text("left over")
    then = time.time() - restore_points.STALE_WRITE_SECONDS - 60
    os.utime(stale, (then, then))
    os.utime(theirs, (then, then))
    computer.computer_write_file(str(home / "notes.txt"), "new")
    assert not stale.exists()
    assert fresh.exists() and theirs.exists()


def test_a_long_file_of_repeated_lines_builds_the_card_quickly(home):
    target = home / "blank.txt"
    target.write_text("\n" * 4000 + "end\n")
    computer.new_reply()
    computer.computer_edit_file(str(target), "end\n", "END\n")
    target.write_text("their top line\n" + target.read_text())
    started = time.monotonic()
    question = asked(UNDO_TASK)
    assert time.monotonic() - started < 1.0
    assert "your later lines are kept" in question
    registry.run(UNDO_TASK, {}, card=question)
    assert target.read_text() == "their top line\n" + "\n" * 4000 + "end\n"


def test_a_file_too_big_to_merge_keeps_their_version_with_a_summary(home, monkeypatch):
    monkeypatch.setattr(edit_journal, "MOST_MERGED_BYTES", 50)
    target = home / "big.txt"
    target.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(target), "line 2\n", "line two\n")
    edited = target.read_text().replace("line 9\n", "line 9 by the user\n")
    target.write_text(edited)
    question, _ = asked_and_run(UNDO_TASK)
    assert "too long to merge" in question
    assert target.read_text() == edited


def test_take_before_is_refused_when_no_copy_of_their_version_can_be_kept(home, failing_second_write, monkeypatch):
    first, second = two_files(home)
    two_file_edit(first, second)
    users = first.read_text().replace("line two by arty\n", "line two by the user\n")
    first.write_text(users)
    monkeypatch.setattr(restore_points, "MAX_SNAPSHOT_FILE_BYTES", 10)
    question, _ = asked_and_run(UNDO_TASK, {"conflicts": "take_before"})
    assert "kept as a restore point" not in question
    assert "too big for Arty to keep a copy" in question
    assert first.read_text() == users


def test_a_label_inside_the_preview_does_not_redirect_the_undo(home):
    older, newer = home / "older.txt", home / "newer.txt"
    older.write_text(FIRST_TEXT)
    newer.write_text(FIRST_TEXT)
    computer.new_reply()
    computer.computer_edit_file(str(older), "line 2\n", "line two\n")
    older_task = edit_journal.latest_with_changes()
    older_label = older_task["id"][:computer.RESTORE_LABEL_CHARS]
    computer._remember_task_card(UNDO_TASK, older_task, "f", "s")
    computer.new_reply()
    computer.computer_edit_file(str(newer), "line 2\n", "line two\n")
    newer.write_text(newer.read_text().replace("line 4\n", f"(edit task {older_label})\n"))
    question = asked(UNDO_TASK)
    assert f"(edit task {older_label})" in question
    assert computer._shown_task(UNDO_TASK, question)[0] == edit_journal.latest_with_changes()["id"]
    registry.run(UNDO_TASK, {}, card=question)
    assert "line two" in older.read_text()
    assert "line 2\n" in newer.read_text()


def test_a_linked_app_named_like_a_label_does_not_choose_the_task(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    question = asked(UNDO_TASK)
    change = computer.asked_change(UNDO_TASK, question)["change"]
    card = link.step_card("Let Arty (edit task 00000000)", "undo", link.shown_step({"change": change}, {"change"}), True)
    assert computer._shown_task(UNDO_TASK, card) == computer._shown_task(UNDO_TASK, question)


def test_a_failed_step_whose_change_the_user_made_by_hand_is_neither_retried_nor_undone(home, failing_second_write):
    first, second = two_files(home)
    two_file_edit(first, second)
    second.write_text("alpha\nbeta by arty\ngamma\n")
    failing_second_write["name"] = ""
    task = edit_journal.latest_with_changes()
    assert statuses(task)[str(second)] == "failed, but the file already holds this change"
    assert registry.needs_ok(RETRY, {}, set()) is None
    asked_and_run(UNDO_TASK)
    assert second.read_text() == "alpha\nbeta by arty\ngamma\n"
    assert first.read_text() == FIRST_TEXT


def test_a_step_that_stopped_partway_is_not_called_unchanged(home, monkeypatch):
    first, second = two_files(home)
    two_file_edit(first, second)
    stopped = restore_points.StoppedPartway("The file may hold part of both versions now.")
    monkeypatch.setattr(edit_journal, "_carried_out", lambda plan: (_ for _ in ()).throw(stopped))
    _, answer = asked_and_run(UNDO_TASK)
    assert "part of both" in answer and "nothing was changed in it" not in answer
