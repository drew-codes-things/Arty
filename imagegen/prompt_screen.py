import importlib
import sys
from pathlib import Path

DEFAULT_SCREEN_DIR = Path("/srv/ai/brain")
SCREEN_MODULE = "picture_screen"


class ScreenMissing(Exception):
    pass


def part_of_the_screen(folder: Path, name: str):
    folder = Path(folder)
    if not (folder / f"{SCREEN_MODULE}.py").is_file():
        raise ScreenMissing(f"the picture screen {SCREEN_MODULE}.py is not in {folder}")
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
    try:
        return getattr(importlib.import_module(SCREEN_MODULE), name)
    except (ImportError, AttributeError) as error:
        raise ScreenMissing(f"the picture screen in {folder} could not be loaded: {error}") from error


def load_picture_screen(folder: Path):
    return part_of_the_screen(folder, "picture_request_refusal")


def load_plain_wish(folder: Path):
    return part_of_the_screen(folder, "plain_wish")
