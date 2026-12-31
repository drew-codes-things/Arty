import functools
import os
import re
import shutil
import subprocess
import sys

NEWER, OLDER = "magick", "convert"
WINDOWS = "win32"
ITS_OWN_WORDS = re.compile(rb"\AVersion: ImageMagick \d")
SECONDS_TO_ANSWER = 10


@functools.lru_cache
def says_it_is_imagemagick(program: str, file_number: int, changed: int) -> bool:
    told = subprocess.run([program, "-version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=SECONDS_TO_ANSWER)
    return told.returncode == 0 and ITS_OWN_WORDS.search(told.stdout) is not None


def is_imagemagick(program: str) -> bool:
    try:
        file = os.stat(program)
        return says_it_is_imagemagick(program, file.st_ino, file.st_mtime_ns)
    except (OSError, subprocess.TimeoutExpired):
        return False


def find(which=shutil.which) -> str | None:
    if newer := which(NEWER):
        return newer
    older = None if sys.platform == WINDOWS else which(OLDER)
    return older if older and is_imagemagick(older) else None


def words(*arguments: str) -> list[str]:
    return [find() or NEWER, *arguments]
