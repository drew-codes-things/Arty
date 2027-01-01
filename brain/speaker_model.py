import json
import os
import re
from pathlib import Path
from typing import BinaryIO, NamedTuple

from api_support import ApiError
from settings import VOICE_ID_MODEL

ROUTE = ["v1", "voice", "speaker-model"]
NEEDS_OWN_KEY = "only the owner's own app can fetch the voice model"
NONE_HERE = "There is no voice model on this Arty. Whoever runs it can fetch it with voice/fetch-models.sh --voice-id and set VOICE_ID_MODEL."
MODEL_CARD = "voice-id.json"
MODEL_ENDING = ".onnx"
SHA256 = re.compile(r"[0-9a-f]{64}")
REST_OF_FILE = re.compile(r"bytes=([0-9]{1,12})-")


class Sending(NamedTuple):
    handle: BinaryIO
    status: int
    headers: tuple[tuple[str, str], ...]


def opened() -> tuple[BinaryIO, str]:
    folder = Path(VOICE_ID_MODEL)
    try:
        card = json.loads((folder / MODEL_CARD).read_text(encoding="utf-8")) if VOICE_ID_MODEL else None
        if not isinstance(card, dict):
            raise ApiError(404, NONE_HERE)
        name, sha256 = str(card.get("file", "")), str(card.get("sha256", ""))
        if name != Path(name).name or not name.endswith(MODEL_ENDING) or not SHA256.fullmatch(sha256):
            raise ApiError(404, NONE_HERE)
        return (folder / name).open("rb"), sha256
    except (OSError, ValueError) as error:
        raise ApiError(404, NONE_HERE) from error


def first_byte(asked: str, unless_changed: str, mark: str, size: int) -> int:
    found = REST_OF_FILE.fullmatch(asked.strip())
    start = int(found[1]) if found and unless_changed.strip() == mark else 0
    return start if start < size else 0


def sending(asked: str, unless_changed: str) -> Sending:
    handle, sha256 = opened()
    mark, size = f'"{sha256}"', os.fstat(handle.fileno()).st_size
    start = first_byte(asked, unless_changed, mark, size)
    handle.seek(start)
    headers = (("Content-Type", "application/octet-stream"), ("Content-Length", str(size - start)), ("ETag", mark), ("Accept-Ranges", "bytes"),
               ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"))
    if not start:
        return Sending(handle, 200, headers)
    return Sending(handle, 206, (*headers, ("Content-Range", f"bytes {start}-{size - 1}/{size}")))
