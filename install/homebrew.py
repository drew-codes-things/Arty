import os
from pathlib import Path

import setup_parts

TOOL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")
SYSTEM_FOLDERS = "/usr/bin:/bin:/usr/sbin:/sbin"
SETTINGS = ("HOMEBREW_NO_ANALYTICS=1", "HOMEBREW_NO_INSTALL_UPGRADE=1")
SUDO, ENV = "/usr/bin/sudo", "/usr/bin/env"


def tool_folder(root: Path) -> str:
    return next((folder for folder in TOOL_FOLDERS if is_a_program(root, f"{folder}/brew")), "")


def is_a_program(root: Path, place: str) -> bool:
    inside = root / place.lstrip("/")
    return inside.is_file() and os.access(inside, os.X_OK)


def missing(root: Path, folder: str, part: setup_parts.Part) -> list[str]:
    return [program for program in part.programs if not folder or not is_a_program(root, f"{folder}/{program}")]


def packages(parts: list[setup_parts.Part]) -> tuple[str, ...]:
    return tuple(package for part in parts for package in part.packages[setup_parts.HOMEBREW])


def install_words(folder: str, owner: int, names: tuple[str, ...]) -> tuple[str, ...]:
    return (SUDO, "-H", "-u", f"#{owner}", ENV, *SETTINGS, f"{folder}/brew", "install", "--formula", *names)


def path_with(folder: str) -> str:
    return f"{SYSTEM_FOLDERS}:{folder}"
