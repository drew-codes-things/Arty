import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

USER_AGENT = "docs-library-refresh/1.0"
TIMEOUT_SECONDS = 120
CHUNK_BYTES = 1024 * 1024
MEGABYTE = 1024 * 1024
HTTPS_PORT = 443
OK, PARTIAL_CONTENT, NOT_MODIFIED, RANGE_REFUSED = 200, 206, 304, 416
WEAK_ETAG = "W/"
STATE_SUFFIX = ".state.json"
OFFICIAL_PLACES = (
    ("codeload.github.com", "/OWASP/CheatSheetSeries/"),
    ("codeload.github.com", "/OWASP/Top10/"),
    ("raw.githubusercontent.com", "/mitre-attack/attack-stix-data/"),
    ("cwe.mitre.org", "/data/"),
    ("nvd.nist.gov", "/feeds/json/cve/"),
    ("www.cisa.gov", "/sites/default/files/feeds/"),
)
MOST_BYTES = {"cheat-sheets": 150 * MEGABYTE, "top-ten": 400 * MEGABYTE, "attack": 200 * MEGABYTE, "cwe": 50 * MEGABYTE,
              "nvd": 100 * MEGABYTE, "kev": 30 * MEGABYTE}


class FetchError(RuntimeError):
    pass


class Unfinished(NamedTuple):
    path: Path
    size: int
    validator: str


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def is_official(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or port not in (None, HTTPS_PORT) or parts.username is not None or parts.password is not None:
        return False
    path = urllib.parse.unquote(parts.path)
    if "\\" in path or ".." in path.split("/"):
        return False
    return any(parts.hostname == host and path.startswith(start) for host, start in OFFICIAL_PLACES)


def refuse_elsewhere(url: str):
    if not is_official(url):
        raise FetchError(f"{url} isn't one of the official addresses; not downloaded")


class OfficialRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        refuse_elsewhere(new_url)
        return super().redirect_request(request, response, code, message, headers, new_url)


def open_official(request: urllib.request.Request):
    refuse_elsewhere(request.full_url)
    return urllib.request.build_opener(OfficialRedirects).open(request, timeout=TIMEOUT_SECONDS)


def state_file(partial: Path) -> Path:
    return partial.with_name(partial.name + STATE_SUFFIX)


def discard(partial: Path):
    partial.unlink(missing_ok=True)
    state_file(partial).unlink(missing_ok=True)


def validator_in(headers) -> str:
    etag = headers.get("ETag", "")
    return etag if etag and not etag.startswith(WEAK_ETAG) else headers.get("Last-Modified", "")


def unfinished(url: str, partial: Path) -> Unfinished:
    try:
        state = json.loads(state_file(partial).read_text())
        size = partial.stat().st_size
    except (FileNotFoundError, json.JSONDecodeError):
        return Unfinished(partial, 0, "")
    if state.get("url") != url or not state.get("validator"):
        return Unfinished(partial, 0, "")
    return Unfinished(partial, size, state["validator"])


def request_headers(started: Unfinished, previous: dict) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    if started.size:
        return {**headers, "Range": f"bytes={started.size}-", "If-Range": started.validator}
    if previous.get("etag"):
        headers["If-None-Match"] = previous["etag"]
    if previous.get("last_modified"):
        headers["If-Modified-Since"] = previous["last_modified"]
    return headers


def resumes_at(response, size: int) -> bool:
    return response.status == PARTIAL_CONTENT and response.headers.get("Content-Range", "").startswith(f"bytes {size}-")


def declared_size(response, already: int) -> int | None:
    length = response.headers.get("Content-Length", "")
    return already + int(length) if length.isdigit() else None


def save_body(url: str, response, started: Unfinished, most: int) -> int:
    if response.status == PARTIAL_CONTENT and not resumes_at(response, started.size):
        discard(started.path)
        raise FetchError(f"{url} sent a different part of the file than asked for; it starts again next time")
    copied = started.size if response.status == PARTIAL_CONTENT else 0
    declared = declared_size(response, copied)
    if declared is not None and declared > most:
        discard(started.path)
        raise FetchError(f"{url} is {declared} bytes, over the limit of {most}; not kept")
    state_file(started.path).write_text(json.dumps({"url": url, "validator": validator_in(response.headers)}))
    with open(started.path, "ab" if copied else "wb") as out:
        while chunk := response.read(CHUNK_BYTES):
            copied += len(chunk)
            if copied > most:
                discard(started.path)
                raise FetchError(f"{url} is over the limit of {most} bytes; not kept")
            out.write(chunk)
    if declared is not None and copied != declared:
        raise FetchError(f"{url} stopped after {copied} of {declared} bytes; it carries on from there next time")
    return copied


def download_official(url: str, partial: Path, most: int, previous: dict) -> dict | None:
    refuse_elsewhere(url)
    started = unfinished(url, partial)
    request = urllib.request.Request(url, headers=request_headers(started, previous))
    try:
        with open_official(request) as response:
            copied = save_body(url, response, started, most)
            headers = response.headers
    except urllib.error.HTTPError as error:
        if error.code == NOT_MODIFIED:
            return None
        if error.code == RANGE_REFUSED and started.size:
            discard(partial)
            return download_official(url, partial, most, previous)
        raise FetchError(f"{url} answered HTTP {error.code}") from error
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
        raise FetchError(f"couldn't download {url}: {error!r}; what arrived is kept for next time") from error
    return {"url": url, "etag": headers.get("ETag", ""), "last_modified": headers.get("Last-Modified", ""),
            "bytes": copied, "fetched": now()}


def fetch_official(url: str, kind: str, target: Path, partial: Path, previous: dict,
                   check: Callable[[Path], None]) -> dict | None:
    partial.parent.mkdir(parents=True, exist_ok=True)
    fresh = download_official(url, partial, MOST_BYTES[kind], previous if target.exists() else {})
    if fresh is None:
        return None
    try:
        check(partial)
    except (OSError, EOFError, ValueError, RuntimeError) as error:
        discard(partial)
        raise FetchError(f"{url} isn't in the expected format: {error}; not kept") from error
    target.parent.mkdir(parents=True, exist_ok=True)
    partial.replace(target)
    discard(partial)
    return fresh
