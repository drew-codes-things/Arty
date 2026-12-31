import shutil
from typing import NamedTuple

import picture_command

DEBIAN, FEDORA, HOMEBREW = "debian", "fedora", "homebrew"
WITHOUT_PARTS = ("win32",)


class Part(NamedTuple):
    name: str
    title: str
    gives: str
    programs: tuple[str, ...]
    packages: dict[str, tuple[str, ...]]


class ByHand(NamedTuple):
    title: str
    needs: str
    guide: str


PARTS = (
    Part("documents", "Documents", "reads PDF files, scanned pages and text in pictures",
         ("pdftotext", "gs", "tesseract"),
         {DEBIAN: ("poppler-utils", "ghostscript", "tesseract-ocr", "tesseract-ocr-eng"),
          FEDORA: ("poppler-utils", "ghostscript", "tesseract", "tesseract-langpack-eng"),
          HOMEBREW: ("poppler", "ghostscript", "tesseract")}),
    Part("pictures", "Photos", "shrinks, turns and converts photos you send", (picture_command.NEWER,),
         {DEBIAN: ("imagemagick",), FEDORA: ("ImageMagick",), HOMEBREW: ("imagemagick",)}),
    Part("sound", "Sound and video", "takes frames and sound out of recordings and converts them", ("ffmpeg",),
         {DEBIAN: ("ffmpeg",), FEDORA: ("ffmpeg-free",), HOMEBREW: ("ffmpeg",)}),
)
BY_HAND = (
    ByHand("Long-term memory and the tool servers", "Node 20 or newer, npm and the MCP Python library",
           "docs/setup.md, step 1, the tool hub"),
    ByHand("Private web search", "Docker, for SearXNG on this machine", "docs/setup.md, step 4"),
    ByHand("Speech to text", "a Python environment with faster-whisper and its speech model", "docs/setup.md, step 4"),
    ByHand("Code checking", "a second small machine or container with no way to your network", "docs/setup.md, step 8"),
)
NAMES = tuple(part.name for part in PARTS)


def named(name: str) -> Part:
    return next(part for part in PARTS if part.name == name)


def is_here(program: str, which) -> bool:
    return (picture_command.find(which) if program == picture_command.NEWER else which(program)) is not None


def missing_programs(part: Part, which=shutil.which) -> list[str]:
    return [program for program in part.programs if not is_here(program, which)]
