import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import urllib.parse
from collections import deque
from dataclasses import dataclass
from html import escape
from pathlib import Path

import later_queue
import media
import secret_scrub
import settings
import store
from api_support import ApiError

log = logging.getLogger("brain")

PREFIX = "shared"
FILES = "files"
SCHEMA = """
CREATE TABLE IF NOT EXISTS share_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, source_id INTEGER NOT NULL,
  title TEXT NOT NULL, body TEXT NOT NULL, files TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL, expires REAL NOT NULL,
  creator TEXT NOT NULL DEFAULT 'main'
);
"""
MAIN_CREATOR = "main"
DEVICE_CREATOR = "device:"
CREATOR_COLUMN = "creator TEXT NOT NULL DEFAULT 'main'"
CREATOR_STILL_ALLOWED = ("(creator = 'main' OR creator IN "
                         "(SELECT 'device:' || id FROM approved_devices WHERE revoked IS NULL))")
SHARES_DIR = Path(os.environ.get("BRAIN_SHARES", "/srv/ai/brain/shares"))
SHARE_URL = os.environ.get("BRAIN_SHARE_URL", "").strip().rstrip("/")
ANYWHERE_REACH, HOME_REACH = "anywhere", "home"
REACH_SCHEME = "https"
HOME_NAME_ENDINGS = (".local", ".lan", ".home", ".internal", ".localdomain", ".home.arpa")
PRIVATE_FOLDER_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
TOKEN_BYTES = 32
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")
LONGEST_SEGMENT = 64
FILE_POSITION = re.compile(r"[0-9]{1,2}")
SHARE_ID = re.compile(r"[0-9]{1,12}")
HOUR = 3600
DEFAULT_HOURS = 7 * 24
SHORTEST_HOURS = 1
LONGEST_HOURS = 30 * 24
MOST_ACTIVE = 100
MOST_FILES = 3
MOST_FILE_BYTES = 10 * 1024 * 1024
MOST_BODY_CHARS = 100_000
MOST_TITLE_CHARS = 120
TASK, LATER = "task", "later"
KINDS = (TASK, LATER)
FINISHED_TASK = "done"
VIEWS_PER_ADDRESS = 60
VIEWS_PER_LINK = 120
LIMIT_WINDOW_SECONDS = 60
MOST_LIMITED_KEYS = 10_000
FILE_LINK = re.compile(r"(?:https?://[^\s/()<>\"']+)?/" + re.escape(media.DOWNLOAD_PREFIX)
                       + r"/([0-9a-f]{16,32})/[^/\s()<>\"']+/([^\s()<>\"']*)")
NOT_FINISHED = "only a finished result can be shared"
NO_SUCH_SOURCE = {TASK: "no such task", LATER: "no such answer-later item"}
BAD_KIND = f"kind must be one of {', '.join(KINDS)}"
BAD_ID = "id must be the whole-number id of the task or answer-later item"
BAD_HOURS = f"hours must be a whole number from {SHORTEST_HOURS} to {LONGEST_HOURS}"
BAD_TITLE = f"title must be text of at most {MOST_TITLE_CHARS} characters"
BAD_FILES = f"files must be a list of at most {MOST_FILES} file ids that the result links to"
TOO_LONG = f"that result is longer than {MOST_BODY_CHARS} characters, too long to share"
TOO_BIG = f"each shared file must be at most {MOST_FILE_BYTES // (1024 * 1024)} MB"
TOO_MANY = "too many share links are live; revoke some first"
FILE_GONE = "that file is no longer kept (files go after 24 hours), so it can't be shared"
NOT_STORED = "the AI server couldn't keep a copy just now; try again in a minute"

STYLE = ("body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;line-height:1.5;"
         "color:#1d1d1f;background:#fff}h1{font-size:1.3rem}.text{white-space:pre-wrap;overflow-wrap:anywhere}"
         "footer{margin-top:2rem;color:#666;font-size:.85rem}")
STYLE_HASH = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
PAGE_POLICY = "; ".join(("default-src 'none'", f"style-src 'sha256-{STYLE_HASH}'", "img-src 'none'", "base-uri 'none'",
                         "form-action 'none'", "frame-ancestors 'none'"))
FILE_POLICY = "default-src 'none'; sandbox; frame-ancestors 'none'"
COMMON_HEADERS = (("Referrer-Policy", "no-referrer"), ("X-Robots-Tag", "noindex, nofollow, noarchive"),
                  ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Cache-Control", "no-store"),
                  ("Cross-Origin-Resource-Policy", "same-origin"))
PAGE_HEADERS = (("Content-Type", "text/html; charset=utf-8"), ("Content-Security-Policy", PAGE_POLICY), *COMMON_HEADERS)
HEAD = ("<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content=\"width=device-width,initial-scale=1\">"
        "<meta name=robots content=\"noindex,nofollow,noarchive\"><meta name=referrer content=no-referrer>"
        f"<style>{STYLE}</style>")
NOT_FOUND_TEXT = "This link doesn't work. It may have run out or been turned off."
SLOW_DOWN_TEXT = "Too many views from here just now. Try again in a minute."
TRY_AGAIN_TEXT = "This page couldn't be read just now. Try again in a minute."
RETRY_SECONDS = str(LIMIT_WINDOW_SECONDS)


@dataclass(frozen=True)
class Served:
    status: int
    data: bytes
    headers: tuple


def plain_page(title: str, text: str) -> bytes:
    return f"{HEAD}<title>{escape(title)}</title><h1>{escape(title)}</h1><p>{escape(text)}</p></html>".encode()


NOT_FOUND = Served(404, plain_page("Not found", NOT_FOUND_TEXT), PAGE_HEADERS)
SLOW_DOWN = Served(429, plain_page("Slow down", SLOW_DOWN_TEXT), (*PAGE_HEADERS, ("Retry-After", RETRY_SECONDS)))
TRY_AGAIN = Served(503, plain_page("Please try again", TRY_AGAIN_TEXT), (*PAGE_HEADERS, ("Retry-After", RETRY_SECONDS)))


class ViewLimit:
    def __init__(self, per_window: int, clock=time.monotonic, most_keys: int = MOST_LIMITED_KEYS):
        self.per_window, self.clock, self.most_keys = per_window, clock, most_keys
        self.seen: dict[str, deque] = {}
        self.lock = threading.Lock()

    def allows(self, key: str) -> bool:
        now = self.clock()
        with self.lock:
            hits = self.seen.pop(key, None) or deque()
            while hits and hits[0] <= now - LIMIT_WINDOW_SECONDS:
                hits.popleft()
            allowed = len(hits) < self.per_window
            if allowed:
                hits.append(now)
            self.seen[key] = hits
            self.keep_bounded()
            return allowed

    def keep_bounded(self) -> None:
        while len(self.seen) > self.most_keys:
            self.seen.pop(next(iter(self.seen)))

    def clear(self) -> None:
        with self.lock:
            self.seen.clear()


address_limit = ViewLimit(VIEWS_PER_ADDRESS)
link_limit = ViewLimit(VIEWS_PER_LINK)


def init() -> None:
    with store.write_lock, store.connect() as connection:
        connection.executescript(SCHEMA)
        present = {row["name"] for row in connection.execute("PRAGMA table_info(share_links)")}
        if "creator" not in present:
            connection.execute(f"ALTER TABLE share_links ADD COLUMN {CREATOR_COLUMN}")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def whole_number(value, refusal: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(400, refusal)
    return value


def chosen_hours(body: dict) -> int:
    hours = whole_number(body.get("hours", DEFAULT_HOURS), BAD_HOURS)
    if not SHORTEST_HOURS <= hours <= LONGEST_HOURS:
        raise ApiError(400, BAD_HOURS)
    return hours


def chosen_title(body: dict, fallback: str) -> str:
    title = body.get("title")
    if title is None:
        return fallback[:MOST_TITLE_CHARS]
    if not isinstance(title, str) or len(title) > MOST_TITLE_CHARS:
        raise ApiError(400, BAD_TITLE)
    return title.strip() or fallback[:MOST_TITLE_CHARS]


def finished_source(kind: str, source_id: int) -> tuple[str, str]:
    if kind == TASK:
        task = store.get_task(source_id)
        if task is None:
            raise ApiError(404, NO_SUCH_SOURCE[kind])
        if task["status"] != FINISHED_TASK or not task["result"]:
            raise ApiError(409, NOT_FINISHED)
        return task["title"], task["result"]
    item = later_queue.get(source_id)
    if item is None:
        raise ApiError(404, NO_SUCH_SOURCE[kind])
    if item["status"] != later_queue.DONE or not item["answer"]:
        raise ApiError(409, NOT_FINISHED)
    return item["message"], item["answer"]


def linked_file_ids(text: str) -> set[str]:
    return {match.group(1) for match in FILE_LINK.finditer(text)}


def file_placeholder(match: re.Match) -> str:
    name = media.safe_name(urllib.parse.unquote(match.group(2)))
    return f"[file: {name}]"


def snapshot_text(text: str) -> str:
    return secret_scrub.scrubbed_for_sharing(FILE_LINK.sub(file_placeholder, text))


def chosen_files(body: dict, result: str) -> list[dict]:
    wanted = body.get("files", [])
    if not isinstance(wanted, list) or len(wanted) > MOST_FILES or not all(isinstance(item, str) for item in wanted):
        raise ApiError(400, BAD_FILES)
    linked = linked_file_ids(result)
    if any(file_id not in linked for file_id in wanted):
        raise ApiError(400, BAD_FILES)
    chosen = []
    for file_id in dict.fromkeys(wanted):
        meta = media.get(file_id)
        if meta is None:
            raise ApiError(404, FILE_GONE)
        if meta["size"] > MOST_FILE_BYTES:
            raise ApiError(413, TOO_BIG)
        chosen.append(meta)
    return chosen


def share_folder(share_id: int) -> Path:
    return SHARES_DIR / str(share_id)


def copy_files(share_id: int, files: list[dict]) -> None:
    if not files:
        return
    SHARES_DIR.mkdir(parents=True, exist_ok=True, mode=PRIVATE_FOLDER_MODE)
    folder = share_folder(share_id)
    folder.mkdir(mode=PRIVATE_FOLDER_MODE)
    for position, meta in enumerate(files):
        target = folder / str(position)
        shutil.copyfile(meta["path"], target)
        target.chmod(PRIVATE_FILE_MODE)
        if target.stat().st_size > MOST_FILE_BYTES:
            raise ApiError(413, TOO_BIG)


def remove_files(share_ids) -> None:
    for share_id in share_ids:
        shutil.rmtree(share_folder(share_id), ignore_errors=True)


def forget_where(condition: str, values: tuple) -> int:
    with store.write_lock, store.connect() as connection:
        gone = [row["id"] for row in connection.execute(f"SELECT id FROM share_links WHERE {condition}", values)]
        connection.execute(f"DELETE FROM share_links WHERE {condition}", values)
    remove_files(gone)
    return len(gone)


def forget_run_out(now: float) -> None:
    forget_where("expires <= ?", (now,))


def forget_device(device_id: int) -> int:
    try:
        return forget_where("creator = ?", (f"{DEVICE_CREATOR}{device_id}",))
    except sqlite3.Error:
        log.exception("could not delete the share links of revoked device %s; they stay closed and the sweep "
                      "deletes them", device_id)
        return 0


def sweep(now: float | None = None) -> None:
    forget_run_out(time.time() if now is None else now)
    forget_where(f"NOT {CREATOR_STILL_ALLOWED}", ())


def link_reach(address: str) -> str:
    try:
        parts = urllib.parse.urlsplit(address)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return HOME_REACH
    if parts.scheme != REACH_SCHEME or not host:
        return HOME_REACH
    try:
        return ANYWHERE_REACH if ipaddress.ip_address(host).is_global else HOME_REACH
    except ValueError:
        pass
    named_for_home = "." not in host or host.endswith(HOME_NAME_ENDINGS)
    return HOME_REACH if named_for_home else ANYWHERE_REACH


def share_url(token: str) -> str:
    return f"{SHARE_URL or settings.PUBLIC_URL}/{PREFIX}/{token}"


def public(row) -> dict:
    return {"id": row["id"], "kind": row["kind"], "source_id": row["source_id"], "title": row["title"],
            "created": row["created"], "expires": row["expires"],
            "files": [entry["name"] for entry in json.loads(row["files"])], "reach": link_reach(SHARE_URL)}


def stored_share(kind: str, source_id: int, title: str, body: str, files: list[dict], now: float,
                 hours: int, creator: str) -> tuple[dict, str]:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    listed_files = json.dumps([{"name": meta["name"], "mime": media.safe_mime(meta["mime"])} for meta in files])
    with store.write_lock, store.connect() as connection:
        live = connection.execute("SELECT COUNT(*) FROM share_links WHERE expires > ?", (now,)).fetchone()[0]
        if live >= MOST_ACTIVE:
            raise ApiError(429, TOO_MANY)
        cursor = connection.execute(
            "INSERT INTO share_links (token_hash, kind, source_id, title, body, files, created, expires, creator) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (token_hash(token), kind, source_id, title, body, listed_files, now, now + hours * HOUR, creator))
        row = connection.execute("SELECT * FROM share_links WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row), token


def kept_copies(row: dict, files: list[dict]) -> None:
    try:
        copy_files(row["id"], files)
    except (ApiError, OSError) as error:
        revoke(row["id"])
        if isinstance(error, ApiError):
            raise
        log.exception("could not keep a copy of the shared files")
        raise ApiError(503, NOT_STORED) from None


def create(body: dict, now: float | None = None, creator: str = MAIN_CREATOR) -> dict:
    now = time.time() if now is None else now
    kind = body.get("kind")
    if kind not in KINDS:
        raise ApiError(400, BAD_KIND)
    source_id = whole_number(body.get("id"), BAD_ID)
    hours = chosen_hours(body)
    fallback_title, result = finished_source(kind, source_id)
    title = snapshot_text(chosen_title(body, fallback_title))
    if len(result) > MOST_BODY_CHARS:
        raise ApiError(413, TOO_LONG)
    files = chosen_files(body, result)
    forget_run_out(now)
    row, token = stored_share(kind, source_id, title, snapshot_text(result), files, now, hours, creator)
    kept_copies(row, files)
    log.info("made share link %s for %s %s", row["id"], kind, source_id)
    return {**public(row), "path": f"/{PREFIX}/{token}", "url": share_url(token)}


def listed(now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    forget_run_out(now)
    with store.connect() as connection:
        rows = connection.execute(f"SELECT * FROM share_links WHERE expires > ? AND {CREATOR_STILL_ALLOWED} "
                                  "ORDER BY id DESC", (now,)).fetchall()
    return [public(row) for row in rows]


def revoke(share_id: int) -> bool:
    with store.write_lock, store.connect() as connection:
        removed = connection.execute("DELETE FROM share_links WHERE id = ?", (share_id,)).rowcount
    remove_files([share_id])
    if removed:
        log.info("revoked share link %s", share_id)
    return bool(removed)


def found(token: str, now: float) -> dict | None:
    if not TOKEN_SHAPE.fullmatch(token):
        return None
    with store.connect() as connection:
        row = connection.execute(f"SELECT * FROM share_links WHERE token_hash = ? AND {CREATOR_STILL_ALLOWED}",
                                 (token_hash(token),)).fetchone()
    if row is None or row["expires"] <= now:
        return None
    return dict(row)


def opens_a_share(token: str) -> bool:
    return found(token, time.time()) is not None


secret_scrub.know_own_links(PREFIX, opens_a_share)


def expiry_words(expires: float) -> str:
    return time.strftime("%d %b %Y, %H:%M UTC", time.gmtime(expires))


def file_list(token: str, files: list[dict]) -> str:
    if not files:
        return ""
    items = "".join(f"<li><a href=\"/{PREFIX}/{escape(token)}/{FILES}/{position}\" download>{escape(entry['name'])}</a></li>"
                    for position, entry in enumerate(files))
    return f"<h2>Files</h2><ul>{items}</ul>"


def page(share: dict, token: str) -> bytes:
    title = escape(share["title"])
    return (f"{HEAD}<title>{title}</title><h1>{title}</h1><div class=text>{escape(share['body'])}</div>"
            f"{file_list(token, json.loads(share['files']))}"
            f"<footer>Shared from Arty to read only. This link stops working on {expiry_words(share['expires'])}."
            "</footer></html>").encode()


def shared_file(share: dict, position: str) -> Served:
    files = json.loads(share["files"])
    if not FILE_POSITION.fullmatch(position) or int(position) >= len(files):
        return NOT_FOUND
    entry = files[int(position)]
    try:
        data = (share_folder(share["id"]) / str(int(position))).read_bytes()
    except FileNotFoundError:
        return NOT_FOUND
    disposition = f"attachment; filename*=UTF-8''{urllib.parse.quote(entry['name'])}"
    return Served(200, data, (("Content-Type", media.safe_mime(entry["mime"])), ("Content-Disposition", disposition),
                              ("Content-Security-Policy", FILE_POLICY), *COMMON_HEADERS))


def is_view_path(rest: list[str]) -> bool:
    return len(rest) == 1 or (len(rest) == 3 and rest[1] == FILES)


def view(segments: list[str], address: str, now: float | None = None) -> Served:
    if not address_limit.allows(address):
        return SLOW_DOWN
    rest = segments[1:]
    if not is_view_path(rest) or len(rest[0]) > LONGEST_SEGMENT:
        return NOT_FOUND
    token = rest[0]
    if not link_limit.allows(token_hash(token)):
        return SLOW_DOWN
    try:
        share = found(token, time.time() if now is None else now)
        if share is None:
            return NOT_FOUND
        return Served(200, page(share, token), PAGE_HEADERS) if len(rest) == 1 else shared_file(share, rest[2])
    except (sqlite3.Error, OSError):
        log.exception("a share link could not be read")
        return TRY_AGAIN


def answer(method: str, rest: list[str], query: dict, body, creator: str = MAIN_CREATOR) -> tuple[int, object] | None:
    try:
        if method == "GET" and not rest:
            return 200, {"shares": listed()}
        if method == "POST" and not rest:
            return 201, create(body or {}, creator=creator)
        if method == "DELETE" and len(rest) == 1:
            found_it = SHARE_ID.fullmatch(rest[0]) is not None and revoke(int(rest[0]))
            return (200, {"ok": True}) if found_it else (404, {"error": {"message": "no such share link"}})
    except ApiError as error:
        return error.status, {"error": {"message": str(error)}}
    return None
