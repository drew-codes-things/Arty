import errno
import functools
import hashlib
import json
import os
import re
import shutil
import stat
import threading
import time
import uuid
from pathlib import Path

from process.config import DATA_ROOT, write_private
from process.tools import shell

RESTORE_FOLDER = DATA_ROOT / "restore_points"
MANIFEST_NAME = "manifest.json"
MAX_RESTORE_BYTES = 200 * 1024 * 1024
MAX_RESTORE_AGE_SECONDS = 7 * 24 * 3600
MAX_SNAPSHOT_FILE_BYTES = 50 * 1024 * 1024
HASH_CHUNK_BYTES = 1024 * 1024
PRIVATE_FOLDER_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
HIGHEST_FILE_MODE = 0o7777
COPY_SUFFIX = ".copy"
OTHER_VERSION_SUFFIX = ".other-version"
PUTTING_BACK_INFIX = "-putting-back-"
WRITING_INFIX = ".arty-write-"
NEW_FILE_MODE = 0o666
STALE_WRITE_SECONDS = 10 * 60
LEFT_OVER_WRITE = re.compile(r"\..+" + re.escape(WRITING_INFIX) + r"[0-9a-f]{32}")
READ_ONLY = "Permission denied: the file is read-only, so Arty didn't change it"
NOT_THEIRS = "Permission denied: the file belongs to another user, so Arty didn't change it"
SET_ASIDE_PREFIX = f"{MANIFEST_NAME}.unreadable-"
UNTRACKED_COPY_GRACE_SECONDS = 24 * 3600
UNDOABLE_TOOLS = ("computer_write_file", "computer_edit_file")
POINT_ID = re.compile(r"[0-9a-f]{32}")
NAMED_ID = re.compile(r"[0-9a-f]{32}")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
NOTHING_TO_UNDO = "There is no file change of Arty's to undo (restore points are kept for a week)."
NO_CARD = ("Didn't undo: there was no Allow card for this undo, so nothing was changed. Ask again and allow the card "
           "that names the file.")
NOT_WHAT_WAS_ASKED = ("Didn't undo: something else changed since you were asked, so the change you allowed is no longer "
                      "the last one. Nothing was changed. Ask again to see what would be undone now.")
TOO_BIG_NOTE = " No restore point was kept for this file because it is over 50 MB, so this change can't be undone."
_lock = threading.RLock()


def _process_umask():
    current = os.umask(0o022)
    os.umask(current)
    return current


UMASK = _process_umask()
_change_locks_guard = threading.Lock()
_change_locks = {}


class RestoreError(OSError):
    pass


class ChangedMeanwhile(RestoreError):
    pass


class StoppedPartway(RestoreError):
    pass


class LeftMixed(StoppedPartway):
    pass


def change_lock(path):
    with _change_locks_guard:
        return _change_locks.setdefault(str(path), threading.Lock())


def will_keep_copy(path):
    path = Path(path)
    return not path.is_file() or path.stat().st_size <= MAX_SNAPSHOT_FILE_BYTES


def _manifest_path():
    return RESTORE_FOLDER / MANIFEST_NAME


def _stored_path(point):
    return RESTORE_FOLDER / f"{point['id']}{COPY_SUFFIX}"


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_valid_point(point):
    if not isinstance(point, dict):
        return False
    after, mode, intended = point.get("after"), point.get("mode"), point.get("intended")
    return (isinstance(point.get("id"), str) and POINT_ID.fullmatch(point["id"]) is not None
            and "after" in point and "intended" in point and isinstance(point.get("putting_back", False), bool)
            and isinstance(point.get("is_back", False), bool)
            and _is_number(point.get("time")) and _is_number(point.get("size"))
            and isinstance(point.get("existed"), bool) and point.get("tool") in UNDOABLE_TOOLS
            and isinstance(point.get("path"), str) and Path(point["path"]).is_absolute()
            and isinstance(mode, int) and not isinstance(mode, bool) and 0 <= mode <= HIGHEST_FILE_MODE
            and _is_fingerprint_or_none(after) and _is_fingerprint_or_none(intended))


def _is_fingerprint_or_none(value):
    return value is None or (isinstance(value, str) and FINGERPRINT.fullmatch(value) is not None)


def _set_aside_manifest(reason):
    aside = RESTORE_FOLDER / f"{SET_ASIDE_PREFIX}{uuid.uuid4().hex}"
    os.replace(_manifest_path(), aside)
    print(f"[restore] the restore point list {reason}; set aside as {aside.name} and started afresh", flush=True)


def _set_aside_text(text, dropped):
    aside = RESTORE_FOLDER / f"{SET_ASIDE_PREFIX}{uuid.uuid4().hex}"
    write_private(aside, text)
    print(f"[restore] dropped {dropped} restore point(s) that were not in the expected shape; the old list is kept as "
          f"{aside.name}", flush=True)

def _read_points():
    try:
        text = _manifest_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise RestoreError(f"the restore point list can't be read ({error})") from error
    try:
        loaded = json.loads(text)
    except ValueError:
        _set_aside_manifest("was not valid JSON")
        return []
    if not isinstance(loaded, list):
        _set_aside_manifest("was not a list")
        return []
    points = [point for point in loaded if _is_valid_point(point)]
    if len(points) != len(loaded):
        _set_aside_text(text, len(loaded) - len(points))
        _write_points(points)
    return points


def _write_points(points):
    RESTORE_FOLDER.mkdir(mode=PRIVATE_FOLDER_MODE, parents=True, exist_ok=True)
    temporary = RESTORE_FOLDER / f"{MANIFEST_NAME}.{uuid.uuid4().hex}"
    write_private(temporary, json.dumps(points, indent=1))
    os.replace(temporary, _manifest_path())


def _fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_leftover(path):
    try:
        path.unlink(missing_ok=True)
    except PermissionError as error:
        if not shell.is_windows():
            raise
        print(f"[restore] couldn't remove {path}, which is no longer needed ({error})", flush=True)


def _forget(point):
    _remove_leftover(_stored_path(point))


def _age(path, now):
    try:
        return now - path.stat().st_mtime
    except FileNotFoundError:
        return 0


def _drop_expired_set_asides(now):
    for aside in RESTORE_FOLDER.glob(f"{SET_ASIDE_PREFIX}*"):
        if _age(aside, now) > MAX_RESTORE_AGE_SECONDS:
            aside.unlink(missing_ok=True)


def _named_ids():
    named = set()
    for listing in [_manifest_path(), *RESTORE_FOLDER.glob(f"{SET_ASIDE_PREFIX}*")]:
        try:
            named.update(NAMED_ID.findall(listing.read_text(encoding="utf-8", errors="replace")))
        except FileNotFoundError:
            continue
    return named


def _sweep_untracked_copies(points):
    now = time.time()
    _drop_expired_set_asides(now)
    named = _named_ids() | {point["id"] for point in points}
    for copy in [*RESTORE_FOLDER.glob(f"*{COPY_SUFFIX}"), *RESTORE_FOLDER.glob(f"*{OTHER_VERSION_SUFFIX}")]:
        if copy.stem not in named and _age(copy, now) > UNTRACKED_COPY_GRACE_SECONDS:
            copy.unlink(missing_ok=True)


def _kept(points, now):
    fresh = [point for point in points if now - point["time"] <= MAX_RESTORE_AGE_SECONDS]
    for point in points:
        if point not in fresh:
            _forget(point)
    while fresh and sum(point["size"] for point in fresh) > MAX_RESTORE_BYTES:
        _forget(fresh.pop(0))
    return fresh


def _store_copy(path, point):
    shutil.copyfile(path, _stored_path(point))
    os.chmod(_stored_path(point), PRIVATE_FILE_MODE)


def begin(path, tool, now=None, intended=None):
    path = Path(path)
    existed = path.is_file()
    details = path.stat() if existed else None
    size = details.st_size if existed else 0
    if size > MAX_SNAPSHOT_FILE_BYTES:
        return None
    point = {"id": uuid.uuid4().hex, "time": now if now is not None else time.time(), "path": str(path), "tool": tool,
             "existed": existed, "size": size, "mode": stat.S_IMODE(details.st_mode) if existed else 0, "after": None,
             "intended": hashlib.sha256(intended).hexdigest() if intended is not None else None}
    with _lock:
        RESTORE_FOLDER.mkdir(mode=PRIVATE_FOLDER_MODE, parents=True, exist_ok=True)
        points = _read_points()
        try:
            if existed:
                _store_copy(path, point)
            kept = _kept([*points, point], point["time"])
            _write_points(kept)
        except BaseException:
            _forget(point)
            raise
        _sweep_untracked_copies(kept)
    return point


def finish(point):
    if point is None:
        return
    with _lock:
        points = _read_points()
        for kept in points:
            if kept["id"] == point["id"]:
                kept["after"] = _fingerprint(point["path"]) if Path(point["path"]).is_file() else None
        _write_points(points)
        if shell.is_windows():
            _leave_no_mark(point)


def _drop(point):
    with _lock:
        _forget(point)
        _write_points([kept for kept in _read_points() if kept["id"] != point["id"]])


def _matches_the_copy(point):
    path = Path(point["path"])
    return path.is_file() and _fingerprint(path) == _fingerprint(_stored_path(point))


def _put_back_after_a_failed_write(point):
    path = Path(point["path"])
    if point["existed"] and not _matches_the_copy(point):
        _put_back(point, recheck=False)
    elif not point["existed"] and path.is_file():
        path.unlink()
    _drop(point)


def _recover(point):
    try:
        _put_back_after_a_failed_write(point)
    except OSError as error:
        print(f"[restore] couldn't put {point['path']} back after a failed write ({error}); its restore point is kept "
              "so it can still be undone", flush=True)


def _finish_or_log(point):
    try:
        finish(point)
    except OSError as error:
        print(f"[restore] couldn't record Arty's finished write to {point['path']} ({error}); undo will compare the file "
              "with Arty's text and the saved copy instead", flush=True)


def _write_some(handle, data):
    return handle.write(data)


def _fill(handle, data):
    handle.seek(0)
    left = memoryview(data)
    while left:
        left = left[_write_some(handle, left):]
    handle.truncate(len(data))
    os.fsync(handle.fileno())


def _is_filled_again(handle, former):
    try:
        _fill(handle, former)
    except OSError:
        return False
    return True


def _overwrite_without_emptying(path, data, may_replace=None):
    with open(path, "r+b", buffering=0) as handle:
        former = handle.read()
        if may_replace is not None and not may_replace(former):
            return False
        try:
            _fill(handle, data)
        except OSError as error:
            stopped = f"writing to {path} stopped partway ({error.strerror}). The file"
            if _is_filled_again(handle, former):
                raise StoppedPartway(f"{stopped} holds what it held before.") from error
            raise LeftMixed(f"{stopped} may hold part of both versions now.") from error
    return True


def _write_in_place(path, data):
    if shell.is_windows() and path.is_file():
        _overwrite_without_emptying(path, data)
    else:
        path.write_bytes(data)


def _swap_in(temporary, path, data):
    try:
        os.replace(temporary, path)
    except PermissionError:
        _write_in_place(path, data)


def _took_the_group_of(path, temporary):
    if not path.exists():
        return True
    wanted = path.stat().st_gid
    if os.stat(temporary).st_gid == wanted:
        return True
    try:
        os.chown(temporary, -1, wanted)
    except PermissionError:
        return False
    return True


def _write_beside_then_swap(path, data, descriptor, temporary):
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    if not path.is_file():
        os.chmod(temporary, NEW_FILE_MODE & ~UMASK)
        return _swap_in(temporary, path, data)
    if not _took_the_group_of(path, temporary):
        return _write_in_place(path, data)
    shutil.copymode(path, temporary)
    _swap_in(temporary, path, data)


def _is_stale_write(entry, now):
    if not LEFT_OVER_WRITE.fullmatch(entry.name) or not entry.is_file(follow_symlinks=False):
        return False
    return now - entry.stat(follow_symlinks=False).st_mtime > STALE_WRITE_SECONDS


def _sweep_stale_writes(folder):
    now = time.time()
    try:
        with os.scandir(folder) as entries:
            stale = [entry.path for entry in entries if _is_stale_write(entry, now)]
    except OSError as error:
        print(f"[restore] couldn't look for left over temporary files in {folder} ({error})", flush=True)
        return
    for leftover in stale:
        try:
            os.unlink(leftover)
        except OSError as error:
            print(f"[restore] couldn't remove the left over temporary file {leftover} ({error})", flush=True)


def _refuse_unwritable(path):
    if not path.exists():
        return
    if not os.access(path, os.W_OK):
        raise PermissionError(errno.EACCES, READ_ONLY, str(path))
    if hasattr(os, "getuid") and path.stat().st_uid != os.getuid():
        raise PermissionError(errno.EACCES, NOT_THEIRS, str(path))


def _write_atomically(path, data):
    if _has_other_links(path):
        _write_in_place(path, data)
        return
    _sweep_stale_writes(path.parent)
    temporary = path.with_name(f".{path.name}{WRITING_INFIX}{uuid.uuid4().hex}")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    except PermissionError:
        _write_in_place(path, data)
        return
    try:
        _write_beside_then_swap(path, data, descriptor, temporary)
    finally:
        temporary.unlink(missing_ok=True)


def write_while_held(path, tool, data, holds=None):
    path = Path(path)
    if holds is not None and not holds():
        raise ChangedMeanwhile(f"{path} changed after Arty checked it, so it was not written")
    _refuse_unwritable(path)
    point = begin(path, tool, intended=data)
    try:
        _write_atomically(path, data)
    except BaseException:
        if point is not None:
            _recover(point)
        raise
    _finish_or_log(point)
    return point


def protected_write(path, tool, data, holds=None):
    path = Path(path)
    with change_lock(path):
        return write_while_held(path, tool, data, holds)


def written_paths():
    with _lock:
        points = _kept(_read_points(), time.time())
    return {point["path"] for point in points}


def last_point():
    with _lock:
        points = _kept(_read_points(), time.time())
        _sweep_untracked_copies(points)
    return points[-1] if points else None


def _states_of_an_unfinished_write(point):
    states = {point["intended"]} if point["intended"] else set()
    if point["existed"] and _stored_path(point).is_file():
        states.add(_fingerprint(_stored_path(point)))
    return states


def _holds_what_arty_left(point, current):
    if point["after"] is not None:
        return current == point["after"]
    return current in _states_of_an_unfinished_write(point)


def _is_already_back(point):
    return point.get("putting_back", False) and _matches_the_copy(point)


def _is_only_the_cleanup_left(point):
    return point.get("is_back", False) and (not _stored_path(point).is_file() or _matches_the_copy(point))


def _changed_since(point):
    path = Path(point["path"])
    if not path.is_file() or _holds_what_arty_left(point, _fingerprint(path)):
        return False
    return not _is_already_back(point)


def _give_the_mode(handle, mode):
    if hasattr(os, "fchmod"):
        os.fchmod(handle.fileno(), mode)


def _write_copy(point, destination):
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, point["mode"])
    with os.fdopen(descriptor, "wb") as handle, _stored_path(point).open("rb") as source:
        shutil.copyfileobj(source, handle)
        _give_the_mode(handle, point["mode"])


def _note(point, **facts):
    point.update(facts)
    with _lock:
        points = _read_points()
        for kept in points:
            if kept["id"] == point["id"]:
                kept.update(facts)
        _write_points(points)


def _mark_putting_back(point):
    _note(point, putting_back=True)


def _note_it_is_back_or_log(point):
    try:
        _note(point, is_back=True)
    except OSError as error:
        print(f"[restore] couldn't note that {point['path']} is back ({error})", flush=True)


def _leave_no_mark(point):
    if point.get("putting_back"):
        _note(point, putting_back=False)


def _may_replace(point, recheck, former):
    return not recheck or _holds_what_arty_left(point, hashlib.sha256(former).hexdigest())


def _stage_in_restore_folder(point, staged):
    shutil.copyfile(_stored_path(point), staged)
    os.chmod(staged, PRIVATE_FILE_MODE)


def _put_back_in_place(point, recheck):
    path = Path(point["path"])
    if recheck and _changed_since(point):
        return False
    if shell.is_windows():
        return _overwrite_without_emptying(path, _stored_path(point).read_bytes(), functools.partial(_may_replace, point, recheck))
    staged = RESTORE_FOLDER / f"{point['id']}{PUTTING_BACK_INFIX}{uuid.uuid4().hex}{COPY_SUFFIX}"
    try:
        _stage_in_restore_folder(point, staged)
        with staged.open("rb") as source, path.open("ab") as handle:
            _mark_putting_back(point)
            handle.truncate(0)
            shutil.copyfileobj(source, handle)
            _give_the_mode(handle, point["mode"])
    finally:
        staged.unlink(missing_ok=True)
    return True


def _has_other_links(path):
    return path.is_file() and path.stat().st_nlink > 1


def _written_beside(point, temporary):
    try:
        _write_copy(point, temporary)
    except PermissionError:
        return False
    return True


def _check_it_holds_the_copy(point):
    try:
        is_back = _matches_the_copy(point)
    except OSError as error:
        raise StoppedPartway(f"{point['path']} was written but could not be read back ({error.strerror}).") from error
    if not is_back:
        _leave_no_mark(point)
        raise StoppedPartway(f"{point['path']} was written but does not hold the saved copy now.")


def _put_back(point, recheck=True):
    if not shell.is_windows():
        return _swap_or_write_back(point, recheck)
    if _is_already_back(point):
        return True
    _mark_putting_back(point)
    try:
        is_put_back = _swap_or_write_back(point, recheck)
    except LeftMixed:
        _finish_or_log(point)
        raise
    except OSError:
        _leave_no_mark(point)
        raise
    if is_put_back:
        _check_it_holds_the_copy(point)
    else:
        _leave_no_mark(point)
    return is_put_back


def _swap_or_write_back(point, recheck):
    path = Path(point["path"])
    if _has_other_links(path):
        return _put_back_in_place(point, recheck)
    temporary = path.with_name(f".{path.name}.arty-undo-{uuid.uuid4().hex}")
    try:
        if not _written_beside(point, temporary) or not _took_the_group_of(path, temporary):
            return _put_back_in_place(point, recheck)
        if recheck and _changed_since(point):
            return False
        try:
            os.replace(temporary, path)
        except PermissionError:
            if not shell.is_windows():
                raise
            return _put_back_in_place(point, recheck)
    finally:
        _remove_leftover(temporary)
    return True


def _where_the_copy_is(point):
    return f" The saved copy is kept in {_stored_path(point)}." if point["existed"] else ""


def _changed_refusal(point):
    return _changed_text(point) + _where_the_copy_is(point)


def _changed_text(point):
    path = point["path"]
    if point["after"] is None:
        return (f"Didn't undo: Arty's write to {path} may not have finished, and the file now holds something other than "
                "Arty's text or the saved copy, so putting the copy back could lose changes. Nothing was changed.")
    return (f"Didn't undo: {path} has changed since Arty's edit, and putting the old copy back would overwrite that. "
            "Nothing was changed.")


def _is_unwritable(error):
    return isinstance(error, PermissionError) or error.errno == errno.EROFS


def _restored(point):
    path = Path(point["path"])
    if point["existed"]:
        if not _put_back(point):
            return None
        return f"Put {path} back the way it was before Arty's {point['tool'].removeprefix('computer_').replace('_', ' ')}."
    if _changed_since(point):
        return None
    path.unlink()
    return f"Removed {path}, which Arty had created."


def _dead_end(point, may_restore):
    path = Path(point["path"])
    if not may_restore(path):
        return (f"Didn't undo: {path} is outside the folders Arty may change. Nothing was changed, and that restore point "
                "was dropped.")
    if point["existed"] and not _stored_path(point).is_file():
        return f"Didn't undo: the saved copy of {path} is missing, so it can't be put back. That restore point was dropped."
    if not point["existed"] and not path.exists():
        return f"{path}, which Arty had created, is already gone, so there was nothing to remove."
    return None


def _undo_point(point, may_restore):
    try:
        return _undo_or_drop(point, may_restore)
    except StoppedPartway as problem:
        return f"Didn't finish the undo: {problem} The saved copy is kept in {_stored_path(point)}, so ask for the undo again later.", False
    except PermissionError as error:
        if not shell.is_windows():
            raise
        return (f"Didn't undo: another program has {point['path']} open, or Windows won't let Arty change it "
                f"({error.strerror}). Nothing was changed. Close it there, then ask for the undo again."), False


def _undo_or_drop(point, may_restore):
    if _is_only_the_cleanup_left(point):
        _forget(point)
        return (f"{point['path']} was already put back the way it was before Arty's change; only the cleanup after that undo "
                "was left, and it is done now."), True
    dead_end = _dead_end(point, may_restore)
    if dead_end:
        _forget(point)
        return dead_end, True
    if _changed_since(point):
        return _changed_refusal(point), False
    try:
        outcome = _restored(point)
    except OSError as error:
        if shell.is_windows() or not _is_unwritable(error):
            raise
        _forget(point)
        return (f"Didn't undo: Arty can't write to {point['path']} or its folder ({error.strerror}). Nothing was changed, "
                "and that restore point was dropped so older changes can still be undone."), True
    if outcome is None:
        return _changed_refusal(point), False
    if point["existed"]:
        _note_it_is_back_or_log(point)
    _forget(point)
    return outcome, True


def undo(expected_id, may_restore):
    point = last_point()
    if point is None:
        return NOTHING_TO_UNDO
    if expected_id is None:
        return NO_CARD
    if point["id"] != expected_id:
        return NOT_WHAT_WAS_ASKED
    with change_lock(point["path"]):
        with _lock:
            points = _kept(_read_points(), time.time())
            if not points or points[-1]["id"] != expected_id:
                return NOT_WHAT_WAS_ASKED
            answer, finished = _undo_point(points[-1], may_restore)
            if finished:
                _write_points(points[:-1])
    return answer
