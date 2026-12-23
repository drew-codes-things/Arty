import argparse
import hashlib
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from imagegen.classifier import PINNED_FILES, files_listing, folder_sha256  # noqa: E402

REPO_ID = "Falconsai/nsfw_image_detection"
REVISION = "96cb0d0342c7afb80cab76ecc58b265fa44da256"
FILE_SHA256 = {
    "config.json": "cd8c0a19566f199b5c64da402f1d6a9daf80d094fe6536befb060a2cc59449c2",
    "preprocessor_config.json": "a34861a24e781942424ad790b82bc99348404a2e64ea882de88c40905851698d",
    "model.safetensors": "97b2ce64ec146884b37f98ee7944ca4891aa72f6827dc0cb10684a1cbecd5830",
}
DOWNLOAD_URL = "https://huggingface.co/{repo}/resolve/{revision}/{name}"
DOWNLOAD_TIMEOUT_SECONDS = 120
CHUNK_BYTES = 1024 * 1024
MAX_FILE_BYTES = 512 * 1024 * 1024


class SetupFailed(Exception):
    pass


def pinned_folder_sha256() -> str:
    return hashlib.sha256(files_listing(FILE_SHA256).encode("utf-8")).hexdigest()


def download(name: str, target: Path, opener) -> None:
    url = DOWNLOAD_URL.format(repo=REPO_ID, revision=REVISION, name=name)
    digest, written = hashlib.sha256(), 0
    with opener(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response, open(target, "wb") as kept:
        for chunk in iter(lambda: response.read(CHUNK_BYTES), b""):
            written += len(chunk)
            if written > MAX_FILE_BYTES:
                raise SetupFailed(f"{name} is larger than {MAX_FILE_BYTES // CHUNK_BYTES} MB")
            digest.update(chunk)
            kept.write(chunk)
    if digest.hexdigest() != FILE_SHA256[name]:
        raise SetupFailed(f"{name} does not have the pinned sha256, so nothing was kept")


def set_up(folder: Path, opener=urllib.request.urlopen) -> str:
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        if folder_sha256(folder) == pinned_folder_sha256():
            return pinned_folder_sha256()
        raise SetupFailed(f"{folder} already holds other files; point this at an empty or missing folder")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".picture-check-") as scratch:
        staged = Path(scratch) / "files"
        staged.mkdir()
        for name in PINNED_FILES:
            download(name, staged / name, opener)
        if folder.exists():
            folder.rmdir()
        shutil.move(str(staged), str(folder))
    return pinned_folder_sha256()


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the pinned picture check model into a folder and print its settings.")
    parser.add_argument("folder", type=Path, help="an empty or missing folder for the picture check")
    folder = parser.parse_args(arguments).folder.resolve()
    try:
        digest = set_up(folder)
    except (OSError, SetupFailed) as error:
        print(f"picture check: not set up: {error}", file=sys.stderr)
        return 1
    print(f"IMAGE_CLASSIFIER={folder}")
    print(f"IMAGE_CLASSIFIER_SHA256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
