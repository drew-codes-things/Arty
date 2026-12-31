import os
import shutil
import sys

import setup_parts
import setup_state

BROUGHT_BY = {"ffprobe": "ffmpeg", "pdfinfo": "pdftotext", "pdftoppm": "pdftotext"}
FEDORAS_INSTALLER = "dnf"
WHERE = "on the machine Arty runs on"
IN_A_CONTAINER = ("To add it, put {name} in the line ARTY_PARTS of the file .env in the install folder there (ARTY_PARTS={name} if there is no such line), "
                  "then run this in that folder: docker compose up -d --build")
BY_HAND = "To add it, install {package} there and start Arty again"
BY_COMMAND = "To add it, run this there: {command} (or install the package {package}, if Arty was set up without arty-install)"


def in_words(program: str) -> str:
    program = BROUGHT_BY.get(program, program)
    part = next((part for part in setup_parts.PARTS if program in part.programs), None)
    if part is None:
        return f"{program} isn't installed {WHERE} (run provision.sh)"
    return f"the part \"{part.title}\" isn't installed {WHERE}. {how_to_add(part, package_with(program, part))}"


def family() -> str:
    if sys.platform == "darwin":
        return setup_parts.HOMEBREW
    return setup_parts.FEDORA if shutil.which(FEDORAS_INSTALLER) else setup_parts.DEBIAN


def package_with(program: str, part: setup_parts.Part) -> str:
    return part.packages[family()][part.programs.index(program)]


def how_to_add(part: setup_parts.Part, package: str) -> str:
    if os.environ.get(setup_state.CONTAINER_SETTING):
        return IN_A_CONTAINER.format(name=part.name)
    if sys.platform in setup_parts.WITHOUT_PARTS:
        return BY_HAND.format(package=package)
    return BY_COMMAND.format(command=setup_state.own_command(f"parts {part.name}"), package=package)
