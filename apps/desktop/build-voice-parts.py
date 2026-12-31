import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
PROGRAMS = {"linux-x64": "python/bin/python3", "darwin-x64": "python/bin/python3", "darwin-arm64": "python/bin/python3",
            "win32-x64": "python/python.exe"}
TRIED = {"linux-x64"}
START = "server/parts.py"
MODELS = "models"
MODEL_ADDRESSES = {
    "models/kokoro/": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/",
    "models/whisper/base.en/": "https://huggingface.co/Systran/faster-whisper-base.en/resolve/main/"}
WEB_SERVER_PACKAGES = ("fastapi", "starlette", "uvicorn")
LEFT_OUT = re.compile(r"(?:^|/)(?:__pycache__|\.cache|tests/__pycache__)(?:/|$)|\.pyc$|^server/(?:arty_server\.py|tests)(?:/|$)"
                      r"|^python/bin/(?!python3$)|/site-packages/(?:" + "|".join(WEB_SERVER_PACKAGES) + r")(?:-[^/]*\.dist-info)?(?:/|$)")
PYTHONS_LIBRARY = re.compile(r"^python/lib/libpython3\.\d+t?\.so$")
NOT_ON_WINDOWS = re.compile(r'[<>:"\\|?*\x00-\x1f]|[. ]$|^(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)', re.I)
FILE_MODE, PROGRAM_MODE = 0o644, 0o755
CHUNK_BYTES = 1024 * 1024
BIGGEST_SHOWN = 15
MEGABYTE = 1_000_000


class CannotPack(Exception):
    pass


def check_name(name):
    parts = name.split("/")
    if name.startswith("/") or not name.isascii() or any(part in ("", ".", "..") or NOT_ON_WINDOWS.search(part) for part in parts):
        raise CannotPack(f"{name!r} can't be a name in the archive")


def _target_inside(path, stage):
    try:
        target = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise CannotPack(f"{path} leads nowhere") from None
    if not target.is_relative_to(stage):
        raise CannotPack(f"{path} leads out of the folder")
    return target


def _is_second_name_of_pythons_library(inner, path):
    return PYTHONS_LIBRARY.search(inner) is not None and path.is_symlink()


def found_in(folder, stage, name="", above=()):
    found = {}
    for path in folder.iterdir():
        inner = f"{name}{path.name}"
        if LEFT_OUT.search(inner) or _is_second_name_of_pythons_library(inner, path):
            continue
        check_name(inner)
        target = _target_inside(path, stage)
        if target.is_dir():
            if target in above:
                raise CannotPack(f"{inner} leads back into itself")
            found[inner] = target
            found.update(found_in(target, stage, f"{inner}/", (*above, target)))
        elif target.is_file():
            found[inner] = target
        else:
            raise CannotPack(f"{inner} is neither a file nor a folder")
    return found


def sha256_of(path):
    with open(path, "rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


def address_of(model):
    for folder, address in MODEL_ADDRESSES.items():
        if model.startswith(folder):
            return address + model.removeprefix(folder)
    raise CannotPack(f"no address is known for {model}")


def named_models(found):
    return [{"url": address_of(name), "bytes": path.stat().st_size, "sha256": sha256_of(path), "path": name}
            for name, path in sorted(found.items()) if name.startswith(f"{MODELS}/") and path.is_file()]


def _member(name, path):
    member = tarfile.TarInfo(name)
    if path.is_dir():
        member.type, member.mode = tarfile.DIRTYPE, PROGRAM_MODE
        return member
    status = path.stat()
    member.size = status.st_size
    member.mode = PROGRAM_MODE if status.st_mode & 0o100 else FILE_MODE
    return member


def write_archive(found, out):
    with open(out, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name in sorted(found):
                member = _member(name, found[name])
                try:
                    if member.isdir():
                        archive.addfile(member)
                        continue
                    with open(found[name], "rb") as content:
                        archive.addfile(member, content)
                except ValueError as problem:
                    raise CannotPack(f"{name}: {problem}") from None


def entry_for(system, found, out, url):
    return {"url": url, "bytes": out.stat().st_size, "sha256": sha256_of(out),
            "unpackedBytes": sum(path.stat().st_size for path in found.values() if path.is_file()),
            "program": PROGRAMS[system], "programSha256": sha256_of(found[PROGRAMS[system]]), "args": [START]}


def _group_of(name):
    library = re.search(r"/site-packages/([^/]+)", name)
    return f"library {library.group(1)}" if library else name.split("/")[0]


def sizes(found):
    groups = Counter()
    for name, path in found.items():
        if path.is_file():
            groups[_group_of(name)] += path.stat().st_size
    return groups


def pack(system, stage, out, url, with_models=False):
    if not url.startswith("https://"):
        raise CannotPack("the address has to start with https://")
    stage = stage.resolve(strict=True)
    found = found_in(stage, stage, above=(stage,))
    for needed in (PROGRAMS[system], START, "arty_config.example.yaml", "extension/background.js"):
        if needed not in found:
            raise CannotPack(f"{needed} is missing in {stage}")
    models = [] if with_models else named_models(found)
    if not with_models:
        found = {name: path for name, path in found.items() if name.split("/")[0] != MODELS}
    write_archive(found, out)
    entry = entry_for(system, found, out, url)
    return {**entry, "models": models} if models else entry, sizes(found)


def main(argv):
    asked = argparse.ArgumentParser(description="Packs the voice parts for one system out of the folder build-app.sh fills.")
    asked.add_argument("system", choices=sorted(PROGRAMS))
    asked.add_argument("--stage", type=Path, default=DESKTOP / "app" / "build" / "backend")
    asked.add_argument("--out", type=Path, required=True)
    asked.add_argument("--url", required=True)
    asked.add_argument("--with-models", action="store_true")
    options = asked.parse_args(argv)
    if options.system not in TRIED:
        print(f"{options.system}: not tried. See docs/desktop-starfire-link.md for the plan.", file=sys.stderr)
    try:
        entry, groups = pack(options.system, options.stage, options.out, options.url, options.with_models)
    except (CannotPack, OSError) as problem:
        options.out.unlink(missing_ok=True)
        raise SystemExit(f"Nothing was packed: {problem}") from None
    for group, size in groups.most_common(BIGGEST_SHOWN):
        print(f"{size / MEGABYTE:8.1f} MB  {group}", file=sys.stderr)
    print(f"{entry['unpackedBytes'] / MEGABYTE:8.1f} MB unpacked, {entry['bytes'] / MEGABYTE:.1f} MB to download", file=sys.stderr)
    if "models" in entry:
        print(f"{sum(model['bytes'] for model in entry['models']) / MEGABYTE:8.1f} MB of models to download beside it", file=sys.stderr)
    print(json.dumps({options.system: entry}, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
