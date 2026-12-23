import gzip
import json
import logging
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from doclib.official import CHUNK_BYTES, TIMEOUT_SECONDS, USER_AGENT, FetchError, fetch_official, now
from doclib.security_pages import FILE_NAMES, refuse_unreadable
from doclib.sources import DEVDOCS_CATALOGUE, DEVDOCS_DOCUMENTS, DOTNET_PATHS, PYTHON_ARCHIVE, SECURITY, Source

log = logging.getLogger("doclib.fetch")

MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024
META_FILE = "meta.json"
UNFINISHED_FOLDER = "unfinished"
SAVED_VERSION_KEYS = frozenset({"etag", "last_modified", "mtime", "commit", "file"})
NOT_MODIFIED = 304
GIT_SECONDS = 900
GIT_ARCHIVE = "docs.tar.gz"
GIT_KEPT_SUFFIXES = (".md", ".cs")
GIT_KEPT_NAMES = ("LICENSE", "LICENSE-CODE")
GIT_ENVIRONMENT = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}


def read_meta(folder: Path) -> dict:
    try:
        return json.loads((folder / META_FILE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def write_meta(folder: Path, meta: dict):
    (folder / META_FILE).write_text(json.dumps(meta, indent=1, sort_keys=True))


def forget_saved_version(folder: Path):
    meta = read_meta(folder)
    if not meta:
        return
    write_meta(folder, {key: value for key, value in meta.items() if key not in SAVED_VERSION_KEYS})


def request_for(url: str, previous: dict) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if previous.get("etag"):
        headers["If-None-Match"] = previous["etag"]
    if previous.get("last_modified"):
        headers["If-Modified-Since"] = previous["last_modified"]
    return urllib.request.Request(url, headers=headers)


def download(url: str, target: Path, previous: dict | None = None) -> dict | None:
    previous = previous or {}
    if not target.exists():
        previous = {}
    partial = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(request_for(url, previous), timeout=TIMEOUT_SECONDS) as response, open(partial, "wb") as out:
            copied = 0
            while chunk := response.read(CHUNK_BYTES):
                copied += len(chunk)
                if copied > MAX_DOWNLOAD_BYTES:
                    raise FetchError(f"{url} is over {MAX_DOWNLOAD_BYTES} bytes; not kept")
                out.write(chunk)
            headers = response.headers
    except urllib.error.HTTPError as error:
        partial.unlink(missing_ok=True)
        if error.code == NOT_MODIFIED:
            return None
        raise FetchError(f"{url} answered HTTP {error.code}") from error
    except FetchError:
        partial.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        partial.unlink(missing_ok=True)
        raise FetchError(f"couldn't download {url}: {error}") from error
    partial.replace(target)
    return {"url": url, "etag": headers.get("ETag", ""), "last_modified": headers.get("Last-Modified", ""),
            "bytes": copied, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def gzipped(source: Path, target: Path):
    with open(source, "rb") as plain, gzip.open(target, "wb", compresslevel=6) as packed:
        shutil.copyfileobj(plain, packed, CHUNK_BYTES)
    source.unlink()


def devdocs_catalogue(raw_dir: Path) -> dict[str, dict]:
    target = raw_dir / "devdocs-docs.json"
    download(DEVDOCS_CATALOGUE, target)
    return {entry["slug"]: entry for entry in json.loads(target.read_text())}


def fetch_devdocs(source: Source, folder: Path, catalogue: dict[str, dict]) -> bool:
    entry = catalogue.get(source.location)
    if entry is None:
        raise FetchError(f"DevDocs no longer lists {source.location}")
    meta = read_meta(folder)
    complete = (folder / "db.json.gz").exists() and (folder / "index.json.gz").exists()
    if complete and meta.get("mtime") == entry.get("mtime"):
        return False
    for name in ("db.json", "index.json"):
        plain = folder / name
        download(f"{DEVDOCS_DOCUMENTS.format(slug=source.location, name=name)}?{entry.get('mtime', '')}", plain)
        gzipped(plain, folder / f"{name}.gz")
    write_meta(folder, {"mtime": entry.get("mtime"), "release": entry.get("release") or "",
                        "attribution": entry.get("attribution") or "", "links": entry.get("links") or {},
                        "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    return True


def fetch_url(url: str, folder: Path, name: str) -> bool:
    meta = read_meta(folder)
    fresh = download(url, folder / name, meta)
    if fresh is None:
        return False
    write_meta(folder, fresh)
    return True


def fetch_deb(package: str, folder: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="doclib-deb-") as scratch:
        done = subprocess.run(["apt-get", "download", package], cwd=scratch, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
        if done.returncode != 0:
            raise FetchError(f"apt-get download {package} failed: {done.stderr.strip()[:300]}")
        fetched = sorted(Path(scratch).glob(f"{package}_*.deb"))
        if not fetched:
            raise FetchError(f"apt-get download {package} left no .deb file")
        newest = fetched[-1]
        if (folder / newest.name).exists() and read_meta(folder).get("file") == newest.name:
            return False
        for old in folder.glob(f"{package}_*.deb"):
            old.unlink()
        shutil.move(newest, folder / newest.name)
    write_meta(folder, {"package": package, "file": newest.name,
                        "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    return True


def git(arguments: list[str], cwd: Path | None = None) -> str:
    done = subprocess.run(["git", *arguments], cwd=cwd, capture_output=True, text=True, timeout=GIT_SECONDS,
                          env={**os.environ, **GIT_ENVIRONMENT})
    if done.returncode != 0:
        raise FetchError(f"git {arguments[0]} failed: {done.stderr.strip()[:300]}")
    return done.stdout


def remote_head(repository: str) -> str:
    listed = git(["ls-remote", repository, "HEAD"]).split()
    if not listed:
        raise FetchError(f"{repository} has no HEAD")
    return listed[0]


def is_kept(path: Path) -> bool:
    return path.is_file() and (path.suffix in GIT_KEPT_SUFFIXES or path.name in GIT_KEPT_NAMES)


def packed_checkout(checkout: Path, archive: Path):
    partial = archive.with_name(archive.name + ".part")
    try:
        with tarfile.open(partial, "w:gz") as tar:
            for path in sorted(checkout.rglob("*")):
                relative = path.relative_to(checkout)
                if relative.parts[0] != ".git" and is_kept(path):
                    tar.add(path, arcname=str(relative))
        if partial.stat().st_size > MAX_DOWNLOAD_BYTES:
            raise FetchError(f"the checkout packs to over {MAX_DOWNLOAD_BYTES} bytes; not kept")
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(archive)


def fetch_git_docs(source: Source, folder: Path) -> bool:
    meta = read_meta(folder)
    archive = folder / GIT_ARCHIVE
    head = remote_head(source.location)
    if archive.exists() and meta.get("commit") == head:
        return False
    with tempfile.TemporaryDirectory(prefix="doclib-git-", dir=folder.parent) as scratch:
        checkout = Path(scratch) / "checkout"
        git(["clone", "--quiet", "--depth", "1", "--filter=blob:none", "--sparse", source.location, str(checkout)])
        git(["sparse-checkout", "set", "--no-cone", *DOTNET_PATHS], cwd=checkout)
        commit = git(["rev-parse", "HEAD"], cwd=checkout).strip()
        packed_checkout(checkout, archive)
    write_meta(folder, {"url": source.location, "commit": commit, "release": commit[:12],
                        "bytes": archive.stat().st_size, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    return True


def fetch_security(source: Source, raw_dir: Path) -> bool:
    folder = raw_dir / source.key
    name = FILE_NAMES[source.kind]
    previous = read_meta(folder)
    fresh = fetch_official(source.location, source.kind, folder / name, raw_dir / UNFINISHED_FOLDER / f"{source.key}-{name}",
                           previous, lambda downloaded: refuse_unreadable(source.kind, downloaded))
    write_meta(folder, {**fresh, "checked": fresh["fetched"]} if fresh else {**previous, "checked": now()})
    return fresh is not None


def fetch_source(source: Source, raw_dir: Path, catalogue: dict[str, dict] | None) -> bool:
    if source.family == SECURITY:
        return fetch_security(source, raw_dir)
    folder = raw_dir / source.key
    folder.mkdir(parents=True, exist_ok=True)
    if source.kind == "devdocs":
        return fetch_devdocs(source, folder, catalogue or {})
    if source.kind == "python":
        return fetch_url(PYTHON_ARCHIVE.format(version=source.location), folder, "docs-html.tar.bz2")
    if source.kind == "peps":
        return fetch_url(source.location, folder, "peps.tar.gz")
    if source.kind == "page":
        return fetch_url(source.location, folder, "page.html")
    if source.kind == "deb":
        return fetch_deb(source.location, folder)
    if source.kind == "dotnet":
        return fetch_git_docs(source, folder)
    raise FetchError(f"unknown source kind {source.kind}")


def fetch_all(sources: list[Source], raw_dir: Path) -> dict[str, str]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    catalogue = devdocs_catalogue(raw_dir) if any(source.kind == "devdocs" for source in sources) else None
    outcome = {}
    for source in sources:
        try:
            outcome[source.key] = "updated" if fetch_source(source, raw_dir, catalogue) else "unchanged"
        except FetchError as error:
            log.error("%s: %s", source.key, error)
            outcome[source.key] = f"failed: {error}"
        log.info("%s: %s", source.key, outcome[source.key])
    return outcome
