import hashlib
import os
import re
from pathlib import Path

_LINK_TO_A_BRANCH = "ref: "
_BRANCHES = "refs/"
_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_COMMITTED = re.compile(rb"[0-9a-f]+ (?P<to>[0-9a-f]+) [^\t]*\tcommit(?: \((?:amend|initial)\))?:.*")
MOST_LOG_BYTES = 256 * 1024
_LEFT_BY_CHANGED_FILES = ("AUTO_MERGE", "MERGE_HEAD", "SQUASH_MSG", "CHERRY_PICK_HEAD", "REVERT_HEAD")
_LEFT_BY_AN_INSTALL = ("node_modules/.package-lock.json", "node_modules/.yarn-integrity", "node_modules/.yarn-state.yml",
                       "node_modules/.modules.yaml")
_MUST_STAY = ("folder", "stash", "installed")


def _text_of(*parts):
    try:
        return Path(*parts).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _mark_of(data):
    return hashlib.sha256(data).hexdigest()


def _mark_of_file(*parts):
    text = _text_of(*parts)
    return _mark_of(text.encode()) if text else ""


def _commit_of(name, git_folders):
    loose = next(filter(None, (_text_of(folder, name) for folder in git_folders)), "")
    if loose:
        return loose
    packed = (line.split(" ") for line in _text_of(git_folders[-1], "packed-refs").splitlines())
    return next((line[0] for line in packed if line[1:] == [name]), "")


def _head_of(git_folders):
    text = _text_of(git_folders[0], "HEAD")
    if _COMMIT.fullmatch(text):
        return text
    name = text.removeprefix(_LINK_TO_A_BRANCH)
    if name == text or not name.startswith(_BRANCHES) or name.endswith("/.invalid"):
        return None
    commit = _commit_of(name, git_folders)
    return commit if not commit or _COMMIT.fullmatch(commit) else None


def _log_of(git_folders):
    try:
        with open(os.path.join(git_folders[0], "logs", "HEAD"), "rb") as log:
            size = log.seek(0, os.SEEK_END)
            log.seek(max(0, size - MOST_LOG_BYTES))
            return size, log.read().splitlines()
    except OSError:
        return 0, []


def _installed_in(project):
    found = []
    for name in _LEFT_BY_AN_INSTALL:
        try:
            status = os.stat(os.path.join(project, name))
        except OSError:
            continue
        found.append(f"{name}:{status.st_ino}:{status.st_mtime_ns}")
    return " ".join(found)


def _identity_of(project):
    try:
        folder = os.stat(project)
    except OSError:
        return ""
    return f"{folder.st_dev}:{folder.st_ino}"


def of(project, git_folders):
    state = {"folder": _identity_of(project), "installed": _installed_in(project)}
    if git_folders:
        log_size, log = _log_of(git_folders)
        state.update({name: _mark_of_file(git_folders[0], name) for name in _LEFT_BY_CHANGED_FILES})
        state.update(head=_head_of(git_folders), stash=_commit_of("refs/stash", git_folders),
                     log=_mark_of(log[-1]) if log else "", log_size=log_size)
    return state


def _only_committed_since(seen, git_folders, head):
    size, log = _log_of(git_folders)
    known = [position for position, line in enumerate(log) if _mark_of(line) == seen]
    if not known and (seen or size > MOST_LOG_BYTES):
        return False
    committed = [_COMMITTED.fullmatch(line) for line in log[known[0] + 1 if known else 0:]]
    return bool(committed) and all(committed) and committed[-1]["to"].decode() == head


def is_as_it_was(seen, project, git_folders):
    now = of(project, git_folders)
    if not now["folder"] or any(seen.get(name) != now.get(name) for name in _MUST_STAY):
        return False
    if "head" not in now:
        return True
    if now["head"] is None or any(now[name] not in ("", seen.get(name)) for name in _LEFT_BY_CHANGED_FILES):
        return False
    stood_still = all(seen.get(name) == now[name] for name in ("head", "log", "log_size"))
    return stood_still or _only_committed_since(seen.get("log"), git_folders, now["head"])
