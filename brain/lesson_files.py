import hashlib
import json
import os
import re
import secrets
import stat
import unicodedata
from pathlib import Path

FOLDER_MODE, FILE_MODE = 0o700, 0o600
RIGHTS_OF_OTHERS = 0o077
TRAINING_FILE, HELD_BACK_FILE, MANIFEST_FILE = "training.jsonl", "held-back.jsonl", "manifest.json"
PARTS = {"training": TRAINING_FILE, "held_back": HELD_BACK_FILE}
ADD_ON_FILE = "add-on.json"
WORD = re.compile(r"[^\W\d_]+")
ALIKE_SHARE = 0.6


class UnusableExport(ValueError):
    pass


class UnusableFolder(ValueError):
    pass


def words_of(prompt: str) -> list[str]:
    return WORD.findall(unicodedata.normalize("NFKC", prompt).casefold())


def task_key(prompt: str) -> str:
    return "".join(words_of(prompt))


def different_tasks(prompts) -> int:
    return len(set(map(task_key, prompts)))


def are_alike(one: str, other: str) -> bool:
    first, second = set(words_of(one)), set(words_of(other))
    return task_key(one) == task_key(other) or len(first & second) >= ALIKE_SHARE * len(first | second)


def private_folder(folder: Path) -> Path:
    folder.mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    os.chmod(folder, FOLDER_MODE)
    return folder


def folder_problem(folder: Path) -> str:
    if not folder.exists():
        return ""
    facts = folder.stat()
    if not stat.S_ISDIR(facts.st_mode):
        return f"{folder} is not a folder. Give another one"
    if facts.st_uid != os.geteuid():
        return f"{folder} belongs to another account, which could read what is written there. Give another folder"
    if facts.st_mode & RIGHTS_OF_OTHERS:
        return (f"other accounts can get into {folder} (its rights are {stat.S_IMODE(facts.st_mode):04o}), and what is written there holds "
                f"private words. Give a new folder, or close this one yourself: chmod 700 {folder}")
    return ""


def chosen_folder(folder: Path) -> Path:
    folder.mkdir(mode=FOLDER_MODE, parents=True, exist_ok=True)
    if problem := folder_problem(folder):
        raise UnusableFolder(problem)
    return folder


def write_text(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_json(path: Path, value) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def as_lines(entries: list[dict]) -> str:
    return "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def overlapping(training: list[dict], held_back: list[dict]) -> list[str]:
    return sorted({lesson["id"] for lesson in training for case in held_back
                   if lesson["id"] == case["id"] or are_alike(lesson["prompt"], case["prompt"])})


def write_export(folder: Path, training: list[dict], held_back: list[dict]) -> dict:
    if shared := overlapping(training, held_back):
        raise UnusableExport(f"these tasks are in both files or are too much alike: {', '.join(shared)}")
    texts = {"training": as_lines(training), "held_back": as_lines(held_back)}
    manifest = {part: {"file": PARTS[part], "sha256": digest(text), "count": text.count("\n")} for part, text in texts.items()}
    private_folder(folder)
    for part, text in texts.items():
        write_text(folder / PARTS[part], text)
    write_json(folder / MANIFEST_FILE, manifest)
    return manifest


def read_part(folder: Path, part: str, manifest: dict) -> list[dict]:
    text = (folder / PARTS[part]).read_text(encoding="utf-8")
    if digest(text) != manifest[part]["sha256"]:
        raise UnusableExport(f"{folder / PARTS[part]} was changed after the export; export again")
    return [json.loads(line) for line in text.split("\n") if line]


def read_export(folder: Path) -> tuple[dict, list[dict], list[dict]]:
    try:
        manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
        training, held_back = (read_part(folder, part, manifest) for part in PARTS)
        shared = overlapping(training, held_back)
    except UnusableExport:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise UnusableExport(f"{folder} holds no whole export ({type(error).__name__})") from None
    if shared:
        raise UnusableExport(f"these tasks are in both files or are too much alike: {', '.join(shared)}")
    return manifest, training, held_back
