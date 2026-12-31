import contextlib
import os
import tempfile
import unittest.mock
from pathlib import Path

SIX = "Version: ImageMagick 6.9.12-98 Q16 x86_64 18038 https://legacy.imagemagick.org"
SEVEN = "Version: ImageMagick 7.1.1-43 Q16 x86_64 22550 https://imagemagick.org"
DISKS = "Converts a FAT volume to NTFS."
COUSIN = "GraphicsMagick 1.3.42 2023-09-23 Q16 http://www.GraphicsMagick.org/ (not ImageMagick)"
MADE = b"\xff\xd8made"
PROGRAM = """#!/bin/sh
printf '%s\\n' "$@" "" >> "{log}"
if [ "$1" = -version ]; then echo "{version}"; exit {ends}; fi
for last; do :; done
printf '\\377\\330made' > "$last"
"""


class Programs:
    def __init__(self, folder: Path):
        self.folder = folder

    def put(self, name: str, version: str, ends: int = 0) -> Path:
        program = self.folder / name
        program.write_text(PROGRAM.format(log=self.folder / f"{name}.log", version=version, ends=ends))
        program.chmod(0o755)
        return program

    def calls(self, name: str) -> list[list[str]]:
        log = self.folder / f"{name}.log"
        return [call.split("\n") for call in log.read_text().removesuffix("\n\n").split("\n\n")] if log.exists() else []


@contextlib.contextmanager
def only(**versions: str):
    with tempfile.TemporaryDirectory(prefix="arty-picture-programs-") as folder, \
            unittest.mock.patch.dict(os.environ, {"PATH": folder}):
        programs = Programs(Path(folder))
        for name, version in versions.items():
            programs.put(name, version)
        yield programs
