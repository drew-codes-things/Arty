"""Files people attach in chat, and files Arty makes for them.

Each file lives in FILES_DIR/<id>/ as `data` plus `meta.json`, and is deleted FILE_TTL_SECONDS
after it was added. Downloads need the file's own random token in the link, like the task hooks,
so a link can be opened in a browser or handed to a phone without the API key.

Attachments are turned into text the chat model can work with: images are described by the
vision model, audio is transcribed (faster-whisper, run by transcribe.py in its own venv), and
videos get frames taken at scene changes described (with their times) plus their soundtrack transcribed. convert_file uses
ImageMagick for images and ffmpeg for audio and video.
"""
import base64
import contextlib
import hashlib
import json
import logging
import math
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import file_reading
import missing_parts
import picture_command
import program_errors
import secret_scrub
import tryout_places
from xml_stream import FileReadError

FILES_DIR = Path(os.environ.get("BRAIN_FILES", "/srv/ai/brain/files"))
WHISPER_PYTHON = os.environ.get("WHISPER_PYTHON", "/srv/ai/media/venv/bin/python")
TRANSCRIBE_SCRIPT = Path(__file__).with_name("transcribe.py")
STANDARD_INPUT = "-"
DOWNLOAD_PREFIX = "arty-files"
# Download links go through Caddy's HTTPS front end: browsers block http downloads started from an https page.
FILES_PUBLIC_URL = (os.environ.get("BRAIN_FILES_URL") or f"http://127.0.0.1:{os.environ.get('BRAIN_PORT', '8081')}").rstrip("/")
FILE_TTL_SECONDS = 24 * 3600
PRIVATE_FOLDER_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
MAX_UPLOAD_BYTES = 95 * 1024 * 1024  # Cloudflare's free plan refuses request bodies over 100 MB
ANALYSIS_CHARS = 12_000
FRAME_WIDTH = 768
SCENE_THRESHOLD = 0.3
MAX_SCENE_FRAMES = 8
MIN_VIDEO_FRAMES = 4
FRAMES_PER_LOOK = 4
SCENE_SCAN_TIMEOUT_SECONDS = 300
SCENE_SETTLE_SECONDS = 0.3
EDGE_OFFSET_SECONDS = 0.5
MIN_FRAME_GAP_SECONDS = 1.0
MOMENT_SPREAD_SECONDS = 2.0
SCENE_TIME = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
IMAGE_HINT = ("\n(This is a general description. For the exact text call read_image_text, and to answer the user's own question "
              "about the picture call look_at_attachment with their words, file id {file_id}.)")
VIDEO_HINT = ("\n(For a particular moment or a question about the picture call look_at_attachment with the user's words and the time, "
              "file id {file_id}.)")
SONG_HINT = ("\n(If the user asks what song this is, call identify_song; to judge a sound such as an engine or a noise, call "
             "analyse_sound; file id {file_id}.)")
NO_FRAMES = "No picture could be taken from it, so you have not seen it: say so and never describe it."
NOT_READABLE_INSIDE = "You can't read inside this kind of file, but you can tell the user about it or convert it if it's media."
PREVIEW_EDGE = 1024  # larger previews made the 3B vision model take minutes on the GTX 1650
TRANSCRIBE_TIMEOUT_SECONDS = 30 * 60
CONVERT_TIMEOUT_SECONDS = 20 * 60
TEXT_PREVIEW_BYTES = 200_000

IMAGE_FORMATS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tiff", "ico", "avif", "heic"}
AUDIO_FORMATS = {"mp3", "wav", "ogg", "flac", "m4a", "aac", "opus"}
VIDEO_FORMATS = {"mp4", "webm", "mkv", "mov"}
SAFE_NAME = re.compile(r"[^\w.\- ()]+")
FILE_ID = re.compile(r"^[0-9a-f]{16,32}$")
MIME_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,63}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}")
UNKNOWN_MIME = "application/octet-stream"
SNIFF_BYTES = 512
SCRIPTED_IMAGE = re.compile(rb"\A(?:\xef\xbb\xbf)?\s*(?:<|push\s+graphic-context|viewbox\b|%!|%PDF|\{\\rtf)|\A\xc5\xd0\xd3\xc6",
                            re.IGNORECASE)
TEXTS_OF_A_RECORD = ("id", "name", "mime", "kind", "token")
NUMBERS_OF_A_RECORD = ("size", "created")
FFMPEG_LOCAL_ONLY = ["-protocol_whitelist", "file"]

log = logging.getLogger("brain.media")
_lock = threading.Lock()
_analysing: dict[str, threading.Lock] = {}


class MediaError(Exception):
    """A problem worth telling the user about, e.g. an unsupported conversion."""


def kind_of(mime: str) -> str:
    major = (mime or "").split("/", 1)[0]
    return major if major in ("image", "audio", "video") else "other"


def safe_name(name: str, fallback: str = "file") -> str:
    cleaned = SAFE_NAME.sub("_", Path(name or "").name).strip(" .")
    return cleaned[:120] or fallback


def safe_mime(mime: str) -> str:
    mime = (mime or "").split(";", 1)[0].strip().lower()
    return mime if MIME_TYPE.fullmatch(mime) else UNKNOWN_MIME


def guess_mime(name: str, given: str = "") -> str:
    given = safe_mime(given)
    if given != UNKNOWN_MIME:
        return given
    return mimetypes.guess_type(name)[0] or UNKNOWN_MIME


# ---------- storage ----------

def files_folder() -> Path:
    return tryout_places.files_folder(FILES_DIR)


def _folder(file_id: str) -> Path:
    if not FILE_ID.match(file_id or ""):
        raise MediaError("no such file")
    own = files_folder() / file_id
    return own if own.exists() else FILES_DIR / file_id


def _own_folder(file_id: str) -> Path:
    found, own = _folder(file_id), files_folder() / file_id
    if found != own and found.exists():
        shutil.copytree(found, own)
    return own


def _is_a_record(meta) -> bool:
    return (isinstance(meta, dict) and all(isinstance(meta.get(name), str) for name in TEXTS_OF_A_RECORD)
            and all(isinstance(meta.get(name), (int, float)) and meta[name] < math.inf for name in NUMBERS_OF_A_RECORD))


def _record_in(folder: Path) -> dict | None:
    try:
        meta = json.loads((folder / "meta.json").read_text())
    except (OSError, ValueError, RecursionError):
        return None
    return meta if _is_a_record(meta) else None


def get(file_id: str) -> dict | None:
    """The file's metadata plus its local `path`, or None when it doesn't exist (or has expired)."""
    try:
        folder = _folder(file_id)
    except (MediaError, OSError):
        return None
    meta = _record_in(folder)
    return None if meta is None else {**meta, "path": str(folder / "data")}


def _private_folder(folder: Path, exist_ok: bool = False) -> Path:
    folder.mkdir(mode=PRIVATE_FOLDER_MODE, parents=True, exist_ok=exist_ok)
    folder.chmod(PRIVATE_FOLDER_MODE)
    return folder


def _write_meta(folder: Path, meta: dict):
    payload = json.dumps(meta)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".meta-", suffix=".json")
    try:
        with os.fdopen(handle, "w") as file:
            file.write(payload)
        os.replace(temporary, folder / "meta.json")
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _update(file_id: str, **fields):
    with _lock:
        folder = _own_folder(file_id)
        meta = _record_in(folder)
        if meta is None:
            raise MediaError("no such file")
        meta.update(fields)
        _write_meta(folder, meta)


def _new_meta(file_id: str, name: str, mime: str, size: int, source: str) -> dict:
    return {"id": file_id, "name": safe_name(name), "mime": mime, "kind": kind_of(mime), "size": size,
            "token": secrets.token_urlsafe(24), "created": time.time(), "source": source}


def _finish(folder: Path, name: str, mime: str, size: int, source: str) -> dict:
    meta = _new_meta(folder.name, name, mime, size, source)
    _write_meta(folder, meta)
    return {**meta, "path": str(folder / "data")}


def save_bytes(data: bytes, name: str, mime: str, source: str) -> dict:
    """Stores bytes. Identical content is stored once, so a chat app resending the same image every turn is cheap."""
    cleanup()
    file_id = hashlib.sha256(data).hexdigest()[:24]
    existing = get(file_id)
    if existing:
        return _kept_longer(existing)
    folder = _private_folder(files_folder() / file_id, exist_ok=True)
    (folder / "data").write_bytes(data)
    return _finish(folder, name, guess_mime(name, mime), len(data), source)


def save_stream(stream, length: int, name: str, mime: str, source: str) -> dict:
    """Stores an upload of a known length without holding it all in memory. Like save_bytes, the id
    comes from the content, so a file sent again (e.g. chat history resent each turn) reuses its analysis."""
    if length <= 0:
        raise MediaError("the upload is empty")
    if length > MAX_UPLOAD_BYTES:
        raise MediaError(f"files can be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    cleanup()
    staging = _private_folder(files_folder() / f".upload-{secrets.token_hex(8)}")
    digest = hashlib.sha256()
    remaining = length
    try:
        with open(staging / "data", "wb") as out:
            while remaining:
                chunk = stream.read(min(remaining, 1 << 20))
                if not chunk:
                    raise MediaError("the upload was cut off")
                digest.update(chunk)
                out.write(chunk)
                remaining -= len(chunk)
        file_id = digest.hexdigest()[:24]
        existing = get(file_id)
        if existing:
            shutil.rmtree(staging)
            if safe_name(name) != existing["name"]:  # same content picked under a new name: use the new one
                _update(file_id, name=safe_name(name))
                existing["name"] = safe_name(name)
            return _kept_longer(existing)
        folder = files_folder() / file_id
        meta = _new_meta(file_id, name, guess_mime(name, mime), length, source)
        _write_meta(staging, meta)
        try:
            staging.rename(folder)
        except OSError:
            if (finished := get(file_id)) is None:
                raise
            shutil.rmtree(staging, ignore_errors=True)
            return _kept_longer(finished)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {**meta, "path": str(folder / "data")}


def _kept_longer(meta: dict) -> dict:
    touch(meta["id"])
    return {**meta, "created": time.time()}


def touch(file_id: str) -> bool:
    try:
        _update(file_id, created=time.time())
    except (MediaError, OSError, ValueError):
        return False
    return True


def save_path(path: Path, name: str, source: str) -> dict:
    """Moves a file Arty made (e.g. a conversion) into the store."""
    cleanup()
    folder = _private_folder(files_folder() / secrets.token_hex(12))
    shutil.move(str(path), folder / "data")
    return _finish(folder, name, guess_mime(name), (folder / "data").stat().st_size, source)


def init():
    if not FILES_DIR.is_dir():
        return
    for folder in FILES_DIR.iterdir():
        if folder.is_dir() and not folder.is_symlink():
            _make_stored_file_private(folder)


def _make_stored_file_private(folder: Path):
    meta_file = folder / "meta.json"
    try:
        folder.chmod(PRIVATE_FOLDER_MODE)
        if meta_file.is_file() and not meta_file.is_symlink():
            meta_file.chmod(PRIVATE_FILE_MODE)
    except OSError as error:
        log.warning("couldn't make the stored file %s private: %s", folder.name, error)


def cleanup():
    if not files_folder().is_dir():
        files_folder().mkdir(parents=True, exist_ok=True)
        return
    cutoff = time.time() - FILE_TTL_SECONDS
    for folder in files_folder().iterdir():
        try:
            created = (_record_in(folder) or {"created": 0})["created"] if (folder / "meta.json").exists() else folder.stat().st_mtime
        except OSError:
            created = 0
        if created < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def download_path(meta: dict) -> str:
    """The link path (no host) that serves this file to anyone holding the link."""
    return f"/{DOWNLOAD_PREFIX}/{meta['id']}/{meta['token']}/{meta['name']}"


def link(meta: dict) -> str:
    target = f"[{meta['name']}]({FILES_PUBLIC_URL}{urllib.parse.quote(download_path(meta))})"
    return f"!{target}" if meta.get("kind") == "image" else target


def for_download(file_id: str, token: str) -> dict | None:
    if (found := opened_with(file_id, token)) is not None:
        return found
    for mark in tryout_places.open_marks():
        with tryout_places.in_test(mark), contextlib.suppress(tryout_places.TestIsGone):
            if (found := opened_with(file_id, token)) is not None:
                return found
    return None


def opens_a_file(file_id: str, token: str) -> bool:
    return for_download(file_id, token) is not None


secret_scrub.know_own_links(DOWNLOAD_PREFIX, opens_a_file)


def is_expired(meta: dict) -> bool:
    return meta.get("created", 0) < time.time() - FILE_TTL_SECONDS


def opened_with(file_id: str, token: str) -> dict | None:
    meta = get(file_id)
    if meta is None or is_expired(meta) or not secrets.compare_digest(str(token or "").encode(), str(meta["token"]).encode()):
        return None
    return meta


def public(meta: dict) -> dict:
    """What API clients see about a stored file."""
    return {key: meta[key] for key in ("id", "name", "mime", "kind", "size")} | {"download": download_path(meta)}


# ---------- tools ----------

def _as_text(result: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(result.args, result.returncode, result.stdout.decode(errors="replace"),
                                       result.stderr.decode(errors="replace"))


def _run(command: list[str], timeout: int, what: str, given: bytes | None = None) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout) if given is None else \
            _as_text(subprocess.run(command, capture_output=True, input=given, timeout=timeout))
    except FileNotFoundError:
        raise MediaError(missing_parts.in_words(command[0])) from None
    except subprocess.TimeoutExpired:
        raise MediaError(f"{what} took too long and was stopped") from None
    if result.returncode != 0:
        log.warning("%s failed: %s", what, result.stderr[-1500:])
        raise MediaError(f"{what} failed: {program_errors.last_line(result.stderr, command, 300)}")
    return result


def probe(path: str) -> dict:
    """Duration in seconds and whether the file has audio/video streams."""
    result = _run(["ffprobe", *FFMPEG_LOCAL_ONLY, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", path], 60, "Reading the file")
    info = json.loads(result.stdout or "{}")
    types = {stream.get("codec_type") for stream in info.get("streams", [])}
    try:
        duration = float(info.get("format", {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    return {"duration": duration, "audio": "audio" in types, "video": "video" in types}


def refuse_scripted_image(path: str):
    with open(path, "rb") as handle:
        start = handle.read(SNIFF_BYTES)
    if SCRIPTED_IMAGE.search(start):
        raise MediaError("that picture is in a drawing or document format (SVG, MVG, PostScript) I don't open")


def image_preview(path: str, edge: int = PREVIEW_EDGE) -> bytes:
    refuse_scripted_image(path)
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "preview.jpg"
        _run(picture_command.words(f"{path}[0]", "-auto-orient", "-resize", f"{edge}x{edge}>", "-quality", "85", str(target)), 120, "Reading the image")
        return target.read_bytes()


def clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole % 3600 // 60:02d}:{whole % 60:02d}" if whole >= 3600 else f"{whole // 60}:{whole % 60:02d}"


def scene_times(path: str) -> list[float]:
    result = _run(["nice", "-n", "10", "ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "info", "-i", path, "-vf",
                   f"select='gt(scene,{SCENE_THRESHOLD})',showinfo", "-an", "-f", "null", "-"],
                  SCENE_SCAN_TIMEOUT_SECONDS, "Finding the scenes in the video")
    return [float(found) for found in SCENE_TIME.findall(result.stderr)]


def evenly_chosen(items: list, count: int) -> list:
    if count <= 0:
        return []
    if len(items) <= count:
        return list(items)
    if count == 1:
        return [items[0]]
    return [items[round(position * (len(items) - 1) / (count - 1))] for position in range(count)]


def frame_times(scenes: list[float], duration: float) -> list[float]:
    if duration <= 0:
        return [0.0]
    last = max(duration - EDGE_OFFSET_SECONDS, 0.0)
    opening = min(EDGE_OFFSET_SECONDS, last)
    settled = [min(moment + SCENE_SETTLE_SECONDS, last) for moment in scenes if opening < moment < last]
    chosen = evenly_chosen(settled, MAX_SCENE_FRAMES - 2)
    missing = MIN_VIDEO_FRAMES - len(chosen) - 2
    chosen += [duration * (position + 1) / (missing + 1) for position in range(max(missing, 0))]
    times: list[float] = []
    for moment in sorted([opening, *chosen, last]):
        if not times or moment - times[-1] >= MIN_FRAME_GAP_SECONDS:
            times.append(moment)
    return times


def video_frame_times(path: str, duration: float) -> list[float]:
    try:
        scenes = scene_times(path)
    except MediaError as error:
        log.warning("no scene changes found, using evenly spaced frames: %s", error)
        scenes = []
    return frame_times(scenes, duration)


def video_frames(path: str, times: list[float]) -> list[tuple[float, bytes]]:
    frames = []
    with tempfile.TemporaryDirectory() as scratch:
        for index, at in enumerate(times):
            target = Path(scratch) / f"frame{index}.jpg"
            _run(["ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "error", "-ss", f"{at:.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2", "-y", str(target)],
                 120, "Reading the video")
            if target.exists():
                frames.append((at, target.read_bytes()))
    return frames


def moment_times(at: float, duration: float) -> list[float]:
    last = max(duration - 0.1, 0.0)
    moments = [min(max(at + offset, 0.0), last) for offset in (-MOMENT_SPREAD_SECONDS, 0.0, MOMENT_SPREAD_SECONDS)]
    return sorted(set(moments))


def describe_frames(frames: list[tuple[float, bytes]], look, asked: str) -> str:
    parts = []
    for begin in range(0, len(frames), FRAMES_PER_LOOK):
        batch = frames[begin:begin + FRAMES_PER_LOOK]
        stamps = ", ".join(clock(moment) for moment, _ in batch)
        encoded = [base64.b64encode(image).decode() for _, image in batch]
        parts.append(look(encoded, f"These are {len(batch)} frames taken in order from one video, at {stamps}. Write one line per "
                                   f"frame that starts with its time (for example 0:14), then what is on screen: people, setting, "
                                   f"and any text exactly as written.{asked}"))
    return "\n".join(parts)


def audio_clip(path: str, start: float, seconds: int) -> bytes:
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "clip.wav"
        _run(["ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "error", "-ss", f"{start:.2f}", "-t", str(seconds), "-i", path, "-vn", "-ac", "1",
              "-ar", "16000", "-y", str(target)], 120, "Cutting out the sound")
        return target.read_bytes()


def transcribe(path: str, timeout: int = TRANSCRIBE_TIMEOUT_SECONDS, background: bool = False) -> str:
    """Speech to text with timestamps. Empty when nothing was said. background: at low CPU priority, for long
    recordings (lectures), so chats and everything else on the server stay quick meanwhile."""
    command = [WHISPER_PYTHON, str(TRANSCRIBE_SCRIPT), path]
    return _spoken_lines(_run(["nice", "-n", "15", *command] if background else command, timeout, "Transcribing the audio"))


def transcribe_in_memory(sound: bytes, timeout: int = TRANSCRIBE_TIMEOUT_SECONDS) -> str:
    command = [WHISPER_PYTHON, str(TRANSCRIBE_SCRIPT), STANDARD_INPUT]
    return _spoken_lines(_run(command, timeout, "Transcribing the audio", sound))


def _spoken_lines(result: subprocess.CompletedProcess) -> str:
    lines = result.stdout.strip().splitlines()
    return "\n".join(lines) if any(line.startswith("[") for line in lines) else ""


def transcript_of(meta: dict) -> str:
    stored = get(meta["id"])
    if stored is not None and "transcript" in stored:
        return stored["transcript"]
    spoken = transcribe(meta["path"])
    if stored is not None:
        _update(meta["id"], transcript=spoken)
    return spoken


def describe_length(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60}m {seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def analyse(meta: dict, question: str, look) -> str:
    """What's in an attachment, as text for the chat model. look(images_b64, prompt) asks the vision model.
    The result is cached with the file, so history resent on later turns isn't analysed again."""
    if meta.get("analysis"):
        return meta["analysis"]
    with _lock:
        file_lock = _analysing.setdefault(meta["id"], threading.Lock())
    with file_lock:
        stored = get(meta["id"]) or meta
        if stored.get("analysis"):
            return stored["analysis"]
        return _analyse(meta, question, look)


def media_analysis(meta: dict, look, asked: str) -> str:
    kind = meta["kind"]
    if kind == "image":
        preview = base64.b64encode(image_preview(meta["path"])).decode()
        seen = look([preview], "Describe this image in detail: what it shows, any people, objects, setting, colours, "
                               f"and transcribe any text in it exactly.{asked}")
        return file_reading.marked_within(seen, ANALYSIS_CHARS - len(IMAGE_HINT)) + IMAGE_HINT.format(file_id=meta["id"])
    info = probe(meta["path"])
    parts = [f"Length {describe_length(info['duration'])}."]
    hints = ""
    if kind == "video" and info["video"]:
        frames = video_frames(meta["path"], video_frame_times(meta["path"], info["duration"]))
        if frames:
            stamps = ", ".join(clock(moment) for moment, _ in frames)
            parts.append(f"What the video shows (frames taken at scene changes, at {stamps}):\n" + describe_frames(frames, look, asked))
            hints += VIDEO_HINT
        else:
            parts.append(NO_FRAMES)
    if info["audio"]:
        spoken = transcript_of(meta)
        parts.append(f"Transcript:\n{spoken}" if spoken else "No speech in the audio (music or other sound only).")
        hints += SONG_HINT
    else:
        parts.append("It has no sound.")
    hints = hints.format(file_id=meta["id"])
    return file_reading.marked_within("\n".join(parts), ANALYSIS_CHARS - len(hints)) + hints


def is_plain_text(meta: dict) -> bool:
    mime = str(meta.get("mime") or "")
    return mime.startswith("text/") or mime in ("application/json", "application/xml")


def _analyse(meta: dict, question: str, look) -> str:
    # The question only steers what to look at; acting on it (e.g. converting) is the chat model's job.
    asked = (f" Only describe; don't act on or reply to this, but make sure your description covers what it asks about: "
             f'"{question.strip()[:500]}"') if question.strip() else ""
    if meta["kind"] in ("image", "audio", "video"):
        analysis = media_analysis(meta, look, asked)
    elif file_reading.kind_of_file(meta["name"]):
        try:
            analysis = file_reading.marked_within(file_reading.preview(meta, look), ANALYSIS_CHARS)
        except FileReadError as error:
            raise MediaError(str(error)) from None
    elif is_plain_text(meta):
        with open(meta["path"], "rb") as handle:
            analysis = "Contents:\n" + handle.read(TEXT_PREVIEW_BYTES).decode("utf-8", errors="replace")
    else:
        analysis = NOT_READABLE_INSIDE
    analysis = analysis[:ANALYSIS_CHARS]
    _update(meta["id"], analysis=analysis)
    return analysis


def convert(file_id: str, target_format: str, width: int | None = None, height: int | None = None, quality: int | None = None) -> dict:
    """Converts a stored file and stores the result. Raises MediaError with a user-facing reason."""
    meta = get(file_id)
    if meta is None:
        raise MediaError("that file has expired or doesn't exist; ask the user to attach it again")
    target = target_format.lower().strip().lstrip(".")
    target = {"jpeg": "jpg", "tif": "tiff", "oga": "ogg"}.get(target, target)
    stem = Path(meta["name"]).stem or "converted"
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / f"out.{target}"
        if meta["kind"] == "image" and target in IMAGE_FORMATS:
            refuse_scripted_image(meta["path"])
            command = picture_command.words(f"{meta['path']}[0]" if target != "gif" else meta["path"], "-auto-orient")
            if width or height:
                command += ["-resize", f"{width or ''}x{height or ''}"]
            if quality:
                command += ["-quality", str(max(1, min(int(quality), 100)))]
            _run(command + [str(output)], CONVERT_TIMEOUT_SECONDS, "Converting the image")
        elif meta["kind"] in ("audio", "video") and target in AUDIO_FORMATS:
            _run(["ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "error", "-i", meta["path"], "-vn", "-y", str(output)], CONVERT_TIMEOUT_SECONDS,
                 "Converting the audio")
        elif meta["kind"] == "video" and target in VIDEO_FORMATS | {"gif"}:
            scale = f"scale={width or -2}:{height or -2}" if (width or height) else None
            if target == "gif":
                filters = f"fps=10,{scale or 'scale=480:-2'}:flags=lanczos"
                command = ["ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "error", "-i", meta["path"], "-vf", filters, "-loop", "0", "-y",
                           str(output)]
            else:
                command = ["ffmpeg", *FFMPEG_LOCAL_ONLY, "-v", "error", "-i", meta["path"], *(["-vf", scale] if scale else []), "-y",
                           str(output)]
            _run(command, CONVERT_TIMEOUT_SECONDS, "Converting the video")
        elif meta["kind"] == "image" and target in VIDEO_FORMATS | AUDIO_FORMATS:
            raise MediaError("an image can't be turned into audio or video")
        else:
            supported = {"image": sorted(IMAGE_FORMATS), "audio": sorted(AUDIO_FORMATS), "video": sorted(VIDEO_FORMATS | AUDIO_FORMATS | {"gif"})}
            options = supported.get(meta["kind"])
            raise MediaError(f"can't convert {meta['name']} to {target}" + (f"; it can become {', '.join(options)}" if options else
                                                                             "; only images, audio and video can be converted"))
        if not output.exists() or output.stat().st_size == 0:
            raise MediaError("the conversion produced no file")
        return save_path(output, f"{stem}.{target}", "converted")
