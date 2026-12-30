from pathlib import Path
from typing import Mapping

DEFAULT_FOLDER = "/opt/ai-arty/models"
FETCHED = ("tiny.en", "small.en")


def folder_from(settings: Mapping[str, str]) -> Path:
    return Path(settings.get("WHISPER_FOLDER", DEFAULT_FOLDER))


def fetched_folder(name: str, folder: Path) -> Path:
    return folder / f"faster-whisper-{name}"


def source_of(name: str, folder: Path) -> str:
    fetched = fetched_folder(name, folder)
    return str(fetched) if (fetched / "model.bin").is_file() else name


def how_to_get(name: str, folder: Path) -> str:
    if name in FETCHED:
        return f"run fetch-models.sh {folder}"
    return f"put its files in {fetched_folder(name, folder)} or choose {' or '.join(FETCHED)}, the sizes fetch-models.sh has"
