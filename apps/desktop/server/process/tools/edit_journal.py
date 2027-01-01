import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from process.config import DATA_ROOT, write_private
from process.tools import restore_points, three_way

JOURNAL_FOLDER = DATA_ROOT / "edit_journals"
JOURNAL_NAME = "journal.json"
TASK_ID = re.compile(r"[0-9a-f]{32}")
KEEP_SECONDS = restore_points.MAX_RESTORE_AGE_SECONDS
MOST_TASKS = 50
TASK_IDLE_SECONDS = 15 * 60
MAX_KEPT_FILE_BYTES = 5 * 1024 * 1024
MOST_MERGED_BYTES = 1024 * 1024
HASH_CHUNK_BYTES = 1024 * 1024
PRIVATE_FOLDER_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
STARTED, DONE, FAILED, UNDONE, DROPPED = "started", "done", "failed", "undone", "dropped"
STEP_STATES = (STARTED, DONE, FAILED, UNDONE, DROPPED)
BEFORE, AFTER = "before", "after"
KEEP_MINE, TAKE_BEFORE = "keep_mine", "take_before"
CONFLICT_CHOICES = (KEEP_MINE, TAKE_BEFORE)
UNDO_TOOL_NAME = "computer_write_file"
PREVIEW_LINES_PER_FILE = 30
MOST_PREVIEW_CHARS = 4000
REVERT, MERGE, REMOVE, TAKE, KEEP_CONFLICT, KEEP_CREATED, GONE, CANNOT, OUTSIDE = (
    "revert", "merge", "remove", "take_before", "keep_conflict", "keep_created", "gone", "cannot", "outside")
TOO_LONG, NO_COPY_FOR_TAKE = "too_long", "no_copy_for_take"
WRITING_ACTIONS = (REVERT, MERGE, TAKE)
_lock = threading.RLock()
_current = {"task": None, "last": 0.0, "fresh": True}


class JournalError(OSError):
    pass


@dataclass(frozen=True)
class StepHandle:
    task: str
    index: int


@dataclass(frozen=True)
class FilePlan:
    path: str
    action: str
    current: str | None
    steps: tuple
    data: bytes | None = None
    preview: str = ""


@dataclass
class RetryOutcome:
    retried: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


def fingerprint(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def file_fingerprint(path):
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
                digest.update(chunk)
    except (FileNotFoundError, IsADirectoryError):
        return None
    return digest.hexdigest()


def _read_kept(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_KEPT_FILE_BYTES:
        return None
    return path.read_bytes()


def _folder(task_id):
    if not TASK_ID.fullmatch(str(task_id)):
        raise JournalError(f"{task_id!r} is not an edit task")
    return JOURNAL_FOLDER / task_id


def _blob(task_id, index, side):
    return _folder(task_id) / f"{int(index)}.{side}"


def _write_blob(task_id, index, side, data):
    if data is None:
        _blob(task_id, index, side).unlink(missing_ok=True)
        return
    temporary = _folder(task_id) / f".{index}.{side}.{uuid.uuid4().hex}"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
    os.replace(temporary, _blob(task_id, index, side))


def blob(task_id, index, side):
    try:
        return _blob(task_id, index, side).read_bytes()
    except FileNotFoundError:
        return None


def _is_valid_step(step, index):
    return (isinstance(step, dict) and step.get("index") == index and step.get("state") in STEP_STATES
            and isinstance(step.get("path"), str) and os.path.isabs(step["path"]) and isinstance(step.get("tool"), str)
            and isinstance(step.get("existed"), bool) and isinstance(step.get("kept"), bool)
            and isinstance(step.get("request"), dict) and all(isinstance(value, str) for value in step["request"].values()))


def _is_valid_task(task, task_id):
    steps = task.get("steps") if isinstance(task, dict) else None
    return (isinstance(steps, list) and task.get("id") == task_id and isinstance(task.get("last"), (int, float))
            and isinstance(task.get("started"), (int, float))
            and all(_is_valid_step(step, index) for index, step in enumerate(steps)))


def _load_raw(task_id):
    try:
        text = (_folder(task_id) / JOURNAL_NAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        task = json.loads(text)
    except ValueError as error:
        raise JournalError(f"the edit journal for task {task_id[:8]} is not valid JSON ({error})") from error
    if not _is_valid_task(task, task_id):
        raise JournalError(f"the edit journal for task {task_id[:8]} is not in the expected shape")
    return task


def _was_never_applied(step, current_hash):
    if not step["existed"]:
        return current_hash is None
    return step["kept"] and current_hash == step["before"]


def _reconciled_step(step, current_hash):
    if step["state"] not in (STARTED, FAILED):
        return step
    if step["state"] == FAILED:
        return {**step, "state": DROPPED, "already": True} if current_hash == step["after"] else step
    if current_hash == step["after"]:
        return {**step, "state": DONE, "error": None}
    if _was_never_applied(step, current_hash):
        return {**step, "state": FAILED, "unfinished": True}
    return {**step, "state": DONE, "unfinished": True}


def _reconciled(task):
    hashes = {}
    steps = []
    for step in task["steps"]:
        if step["path"] not in hashes:
            hashes[step["path"]] = file_fingerprint(step["path"])
        steps.append(_reconciled_step(step, hashes[step["path"]]))
    return {**task, "steps": steps}


def load(task_id):
    task = _load_raw(task_id)
    return None if task is None else _reconciled(task)


def _save(task):
    folder = _folder(task["id"])
    temporary = folder / f".{JOURNAL_NAME}.{uuid.uuid4().hex}"
    write_private(temporary, json.dumps(task, indent=1))
    os.replace(temporary, folder / JOURNAL_NAME)


def _task_ids():
    if not JOURNAL_FOLDER.is_dir():
        return []
    return [entry.name for entry in JOURNAL_FOLDER.iterdir()
            if TASK_ID.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink()]


def _last_change(task_id):
    try:
        return (_folder(task_id) / JOURNAL_NAME).stat().st_mtime
    except FileNotFoundError:
        return 0.0


def _newest_first():
    return sorted(_task_ids(), key=_last_change, reverse=True)


def prune(now=None):
    now = time.time() if now is None else now
    with _lock:
        for position, task_id in enumerate(_newest_first()):
            if position >= MOST_TASKS or now - _last_change(task_id) > KEEP_SECONDS:
                shutil.rmtree(_folder(task_id), ignore_errors=True)


def start_task():
    with _lock:
        _current["fresh"] = True


def _new_task(now):
    JOURNAL_FOLDER.mkdir(mode=PRIVATE_FOLDER_MODE, parents=True, exist_ok=True)
    task = {"id": uuid.uuid4().hex, "started": now, "last": now, "steps": []}
    _folder(task["id"]).mkdir(mode=PRIVATE_FOLDER_MODE)
    _save(task)
    prune(now)
    return task


def _open_task(now):
    task_id = _current["task"]
    stale = _current["fresh"] or task_id is None or now - _current["last"] > TASK_IDLE_SECONDS
    task = None if stale else _load_raw(task_id)
    if task is None:
        task = _new_task(now)
    _current.update(task=task["id"], last=now, fresh=False)
    return task


def current_task():
    with _lock:
        if _current["fresh"] or _current["task"] is None:
            return None
        return load(_current["task"])


def begin_step(path, tool, request, after):
    path = Path(path)
    before = _read_kept(path)
    existed = path.is_file()
    kept = len(after) <= MAX_KEPT_FILE_BYTES and (before is not None or not existed)
    with _lock:
        now = time.time()
        task = _open_task(now)
        index = len(task["steps"])
        if kept:
            _write_blob(task["id"], index, BEFORE, before)
            _write_blob(task["id"], index, AFTER, after)
        task["steps"].append({"index": index, "path": str(path), "tool": tool, "state": STARTED, "error": None,
                              "existed": existed, "kept": kept, "before": fingerprint(before) if kept else None,
                              "after": fingerprint(after), "request": request, "time": now})
        task["last"] = now
        _save(task)
    return StepHandle(task["id"], index)


def end_step(handle, error=None):
    with _lock:
        task = _load_raw(handle.task)
        if task is None:
            return
        step = task["steps"][handle.index]
        step["state"] = DONE if error is None else FAILED
        step["error"] = None if error is None else str(error)
        task["last"] = time.time()
        _save(task)


def _began(path, tool, request, after):
    try:
        return begin_step(path, tool, request, after)
    except OSError as error:
        print(f"[edit journal] couldn't record Arty's write to {path} ({error}); it goes ahead without a task "
              "journal", flush=True)
        return None


def _ended(handle, error=None):
    if handle is None:
        return
    try:
        end_step(handle, error)
    except OSError as problem:
        print(f"[edit journal] couldn't mark step {handle.index} of task {handle.task[:8]} ({problem})", flush=True)


def _reason(error):
    return error.strerror or str(error)


def journaled_write(path, tool, data, request):
    path = Path(path)
    with restore_points.change_lock(path):
        handle = _began(path, tool, request, data)
        try:
            point = restore_points.write_while_held(path, tool, data)
        except OSError as error:
            _ended(handle, _reason(error))
            raise
        _ended(handle)
    return point


def _loaded_or_skipped(task_id):
    try:
        return load(task_id)
    except JournalError as error:
        print(f"[edit journal] skipped a journal: {error}", flush=True)
        return None


def _tasks_newest_first():
    tasks = [task for task in map(_loaded_or_skipped, _task_ids()) if task is not None]
    return sorted(tasks, key=lambda task: task["started"], reverse=True)


def _has_state(task, states):
    return any(step["state"] in states for step in task["steps"])


def latest_task(states):
    with _lock:
        return next((task for task in _tasks_newest_first() if _has_state(task, states)), None)


def latest_with_changes():
    return latest_task((DONE,))


def latest_with_failures():
    return latest_task((FAILED, STARTED))


def _paths_in_order(task):
    return list(dict.fromkeys(step["path"] for step in task["steps"]))


def _steps_for(task, path, states):
    return [step for step in task["steps"] if step["path"] == path and step["state"] in states]


def _failure_text(step):
    if step["state"] == STARTED or step.get("unfinished"):
        return "failed (the write didn't finish)"
    return f"failed ({step['error']})" if step["error"] else "failed"


def _dropped_text(step):
    return "failed, but the file already holds this change" if step.get("already") else "failed, dropped by the undo"


def file_status(task, path):
    done = _steps_for(task, path, (DONE,))
    failed = _steps_for(task, path, (FAILED, STARTED))
    parts = []
    if done:
        parts.append("done" if file_fingerprint(path) == done[-1]["after"] else "done, edited since")
    if _steps_for(task, path, (UNDONE,)) and not done:
        parts.append("undone")
    parts += [_failure_text(step) for step in failed]
    parts += [_dropped_text(step) for step in _steps_for(task, path, (DROPPED,))]
    return ", ".join(parts)


def owned_changes(task):
    return [(path, file_status(task, path)) for path in _paths_in_order(task)]


def owned_changes_text(task):
    return "\n".join(f"- {path}: {status}" for path, status in owned_changes(task))


def _decoded(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _step_reversed(task_id, step, running):
    before, after = blob(task_id, step["index"], BEFORE), blob(task_id, step["index"], AFTER)
    if fingerprint(running) == step["after"]:
        return before, True
    texts = [_decoded(data) for data in (after, running, before)]
    if any(text is None for text in texts):
        return None, False
    result = three_way.merged(*texts)
    return (result.text.encode("utf-8"), False) if result.clean else (None, False)


def _without_arty(task_id, steps, current):
    running, untouched = current, True
    for step in reversed(steps):
        running, clean = _step_reversed(task_id, step, running)
        if running is None:
            return None, False
        untouched = untouched and clean
    return running, untouched


def _shown(path, now, then):
    texts = [_decoded(data) for data in (now, then)]
    if any(text is None for text in texts):
        return "(not text, so there is no line preview)"
    return three_way.preview(Path(path).name, *texts, PREVIEW_LINES_PER_FILE)


def _created_file_plan(path, steps, current_hash):
    if current_hash == steps[-1]["after"]:
        return FilePlan(path, REMOVE, current_hash, tuple(step["index"] for step in steps))
    return FilePlan(path, KEEP_CREATED, current_hash, ())


def _conflict_plan(task_id, path, steps, current, current_hash, choice):
    original = blob(task_id, steps[0]["index"], BEFORE)
    indexes = tuple(step["index"] for step in steps)
    shown = _shown(path, current, original)
    if choice != TAKE_BEFORE:
        return FilePlan(path, KEEP_CONFLICT, current_hash, (), None, shown)
    if not restore_points.will_keep_copy(path):
        return FilePlan(path, NO_COPY_FOR_TAKE, current_hash, (), None, shown)
    return FilePlan(path, TAKE, current_hash, indexes, original, shown)


def _blobs_present(task_id, step):
    needed = [AFTER, BEFORE] if step["existed"] else [AFTER]
    return step["kept"] and all(_blob(task_id, step["index"], side).is_file() for side in needed)


def _is_too_long_to_merge(task_id, path, steps):
    blobs = [_blob(task_id, step["index"], side) for step in steps for side in (BEFORE, AFTER)]
    sizes = [Path(path).stat().st_size] + [blob_path.stat().st_size for blob_path in blobs if blob_path.is_file()]
    return max(sizes) > MOST_MERGED_BYTES


def _file_plan(task_id, path, steps, may_change, choice):
    if not may_change(Path(path)):
        return FilePlan(path, OUTSIDE, None, ())
    if not all(_blobs_present(task_id, step) for step in steps):
        return FilePlan(path, CANNOT, None, ())
    current_hash = file_fingerprint(path)
    if current_hash is None:
        return FilePlan(path, GONE, None, ())
    if not steps[0]["existed"]:
        return _created_file_plan(path, steps, current_hash)
    if current_hash != steps[-1]["after"] and _is_too_long_to_merge(task_id, path, steps):
        return FilePlan(path, TOO_LONG, current_hash, ())
    current = Path(path).read_bytes()
    result, untouched = _without_arty(task_id, steps, current)
    indexes = tuple(step["index"] for step in steps)
    if result is None:
        return _conflict_plan(task_id, path, steps, current, current_hash, choice)
    if untouched:
        return FilePlan(path, REVERT, current_hash, indexes, result)
    return FilePlan(path, MERGE, current_hash, indexes, result, _shown(path, current, result))


def undo_plan(task, may_change, choice=KEEP_MINE):
    if choice not in CONFLICT_CHOICES:
        raise ValueError(f"conflicts must be one of {', '.join(CONFLICT_CHOICES)}")
    plans = []
    for path in _paths_in_order(task):
        steps = _steps_for(task, path, (DONE,))
        if steps:
            plans.append(_file_plan(task["id"], path, steps, may_change, choice))
    return plans


def plan_fingerprint(task, plans, choice):
    shape = [task["id"], choice, *[(plan.path, plan.action, plan.current, plan.steps) for plan in plans]]
    return hashlib.sha256(json.dumps(shape).encode("utf-8")).hexdigest()


PLAN_WORDS = {
    REVERT: "put back the way it was before Arty's change",
    MERGE: "you edited it since: Arty's change is taken out and your later lines are kept",
    REMOVE: "removed, since Arty created it and nobody has changed it since",
    TAKE: "you edited it where Arty changed it: put back the version from before Arty's change, replacing your edit "
          "(your version is kept as a restore point)",
    KEEP_CONFLICT: "you edited it where Arty changed it: kept exactly as you have it (the default). To put back the "
                   "version from before Arty's change instead, ask Arty to undo it with your edits replaced",
    KEEP_CREATED: "Arty created it and you have changed it since: kept as it is",
    GONE: "already gone: nothing to put back",
    CANNOT: "Arty's saved copy of it is missing or was too big to keep: not undone here",
    TOO_LONG: "you edited it since, and it is too long to merge here: kept exactly as you have it",
    NO_COPY_FOR_TAKE: "you edited it where Arty changed it, and it is too big for Arty to keep a copy of your version, "
                      "so the version from before Arty's change is not put back: kept exactly as you have it",
    OUTSIDE: "outside the folders Arty may change: not undone",
}
SHORT_WORDS = {
    REVERT: "put back", MERGE: "Arty's change taken out, your edits kept", REMOVE: "removed (Arty made it)",
    TAKE: "your edit replaced by the version before Arty's", KEEP_CONFLICT: "kept as you have it, your edit overlaps",
    KEEP_CREATED: "kept", GONE: "already gone", CANNOT: "can't be undone here", OUTSIDE: "outside the allowed folders",
    TOO_LONG: "kept as you have it, too long to merge", NO_COPY_FOR_TAKE: "kept as you have it, too big to keep a copy",
}


def plan_line(plan):
    return f"- {plan.path}: {PLAN_WORDS[plan.action]}"


def plan_text(task, plans):
    lines = ["Arty's changes in this task:", owned_changes_text(task), "Undo would:"]
    lines += [plan_line(plan) for plan in plans] or ["- nothing: no change of Arty's is left in this task"]
    previews = "\n".join(f"Preview of {plan.path}:\n{plan.preview}" for plan in plans if plan.preview)
    if len(previews) > MOST_PREVIEW_CHARS:
        previews = previews[:MOST_PREVIEW_CHARS] + "\n... (preview cut short)"
    return "\n".join(lines + ([previews] if previews else []))


def plan_summary(task, plans):
    planned = {plan.path: SHORT_WORDS[plan.action] for plan in plans}
    parts = [f"{Path(path).name} {status}" + (f" -> {planned[path]}" if path in planned else "")
             for path, status in owned_changes(task)]
    return "; ".join(parts)


def _mark(task_id, indexes, state):
    with _lock:
        task = _load_raw(task_id)
        for index in indexes:
            task["steps"][index]["state"] = state
        task["last"] = time.time()
        _save(task)


def _still(plan):
    return file_fingerprint(plan.path) == plan.current


def _remove_if_unchanged(plan):
    path = Path(plan.path)
    with restore_points.change_lock(path):
        if not _still(plan):
            raise restore_points.ChangedMeanwhile(f"{path} changed after Arty checked it, so it was not removed")
        path.unlink()


def _refuse_take_without_a_copy(plan):
    if plan.action == TAKE and not restore_points.will_keep_copy(plan.path):
        raise restore_points.RestoreError(f"{plan.path} is too big for Arty to keep a copy of your version, so it was "
                                          "not replaced")


def _carried_out(plan):
    _refuse_take_without_a_copy(plan)
    if plan.action in WRITING_ACTIONS:
        restore_points.protected_write(Path(plan.path), UNDO_TOOL_NAME, plan.data, holds=lambda: _still(plan))
    elif plan.action == REMOVE:
        _remove_if_unchanged(plan)
    return plan.action in WRITING_ACTIONS or plan.action == REMOVE


def apply_plan(task, plans):
    lines, problems = [], 0
    for plan in plans:
        try:
            changed = _carried_out(plan)
        except OSError as error:
            problems += 1
            state = "" if isinstance(error, restore_points.StoppedPartway) else ", nothing was changed in it"
            lines.append(f"- {plan.path}: not undone{state} ({_reason(error)})")
            continue
        if changed:
            _mark(task["id"], plan.steps, UNDONE)
        lines.append(plan_line(plan))
    if not problems:
        _mark(task["id"], [step["index"] for step in failed_steps(task)], DROPPED)
    return lines


def failed_steps(task):
    return [step for step in task["steps"] if step["state"] in (FAILED, STARTED)]


def _record_retry(task_id, index, before, existed, after):
    with _lock:
        task = _load_raw(task_id)
        step = task["steps"][index]
        kept = len(after) <= MAX_KEPT_FILE_BYTES and (before is not None or not existed)
        if kept:
            _write_blob(task_id, index, BEFORE, before)
            _write_blob(task_id, index, AFTER, after)
        step.update(state=DONE, error=None, existed=existed, kept=kept, before=fingerprint(before) if kept else None,
                    after=fingerprint(after), retried=step.get("retried", 0) + 1)
        task["last"] = time.time()
        _save(task)


def _record_failed_retry(task_id, index, reason):
    with _lock:
        task = _load_raw(task_id)
        task["steps"][index].update(state=FAILED, error=reason)
        task["last"] = time.time()
        _save(task)


def _retried_write(path, step, data, current_hash):
    with restore_points.change_lock(path):
        current, existed = _read_kept(path), path.is_file()
        restore_points.write_while_held(path, step["tool"], data, holds=lambda: file_fingerprint(path) == current_hash)
    return current, existed


def _is_unfinished(step):
    return step["state"] == STARTED or bool(step.get("unfinished"))


def retry_step(task, step, rebuilt, may_change):
    path = Path(step["path"])
    if not may_change(path):
        return f"- {path}: outside the folders Arty may change, so it was not retried"
    current_hash = file_fingerprint(path)
    if _is_unfinished(step) and not _was_never_applied(step, current_hash):
        return f"- {path}: not retried, the file changed since the try that didn't finish"
    try:
        data = rebuilt(step, path, current_hash, blob(task["id"], step["index"], AFTER) if step["kept"] else None)
        before, existed = _retried_write(path, step, data, current_hash)
    except (ValueError, restore_points.ChangedMeanwhile) as reason:
        return f"- {path}: not retried, {reason}"
    except OSError as error:
        _record_failed_retry(task["id"], step["index"], _reason(error))
        return f"- {path}: retried, but it failed again ({_reason(error)})"
    _record_retry(task["id"], step["index"], before, existed, data)
    return None


def retry_failed(task, rebuilt, may_change):
    outcome = RetryOutcome()
    for step in failed_steps(task):
        problem = retry_step(task, step, rebuilt, may_change)
        if problem:
            outcome.skipped.append(problem)
        else:
            outcome.retried.append(step["path"])
    return outcome
