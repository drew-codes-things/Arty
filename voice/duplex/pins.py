import hashlib
import re
import sys
from pathlib import Path

PIN = re.compile(r"^([A-Za-z0-9._-]+)==([^\s\\;]+)")
HASH = re.compile(r"--hash=(\S+)")
CHUNK_BYTES = 1024 * 1024


def name_of(pin: re.Match) -> tuple[str, str]:
    return pin[1].lower().replace("_", "-").replace(".", "-"), pin[2]


def pins_in(text: str) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    hashes: set[str] = set()
    for line in text.splitlines():
        if pin := PIN.match(line):
            hashes = found.setdefault(name_of(pin), set())
        hashes.update(HASH.findall(line))
    return found


def problems_of(wanted: str, locked: str) -> list[str]:
    found = pins_in(locked)
    problems = [f"{name} {version} has no checksum" for (name, version), hashes in found.items() if not hashes]
    for (name, version), hashes in pins_in(wanted).items():
        if (name, version) not in found:
            problems.append(f"{name} isn't locked with the version {version} written down for it")
        elif hashes and not hashes & found[(name, version)]:
            problems.append(f"{name} {version} isn't locked with the checksum written down for it")
    return problems


def only_written(wanted: str, locked: str) -> str:
    written = pins_in(wanted)
    allowed: set[str] | None = None
    kept: list[str] = []
    for line in locked.splitlines():
        if pin := PIN.match(line):
            allowed = written.get(name_of(pin)) or None
        hashes = HASH.findall(line)
        rest = HASH.sub("", line).rstrip(" \\")
        if rest or not hashes:
            kept.append(rest)
        for value in hashes:
            if allowed is None or value in allowed:
                kept[-1] += " \\"
                kept.append(f"    --hash={value}")
    return "\n".join(kept) + "\n"


def git_blob_id(path: Path) -> str:
    content = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def matches(path: Path, size: int, checksum: str) -> bool:
    kind, _, value = checksum.partition(":")
    if not path.is_file() or path.stat().st_size != size:
        return False
    return {"sha256": sha256_of, "blob": git_blob_id}[kind](path) == value


def main(arguments: list[str]) -> int:
    if arguments[0] == "file":
        return 0 if matches(Path(arguments[1]), int(arguments[2]), arguments[3]) else 1
    *names, lock = map(Path, arguments[1:])
    wanted = "\n".join(name.read_text(encoding="utf-8") for name in names)
    lock.write_text(only_written(wanted, lock.read_text(encoding="utf-8")), encoding="utf-8")
    problems = problems_of(wanted, lock.read_text(encoding="utf-8"))
    print("\n".join(problems), file=sys.stderr, end="\n" if problems else "")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
