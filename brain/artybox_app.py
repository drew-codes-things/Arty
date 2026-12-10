import os
from pathlib import Path

import web_app

PREFIX = "artybox"
AVATAR_ROUTE = "avatar.vrm"
AVATAR_SUFFIX = ".vrm"
MAX_AVATAR_BYTES = 64 * 1024 * 1024
AVATAR_CONTENT_TYPE = "model/gltf-binary"
ROOT = Path(os.environ.get("ARTY_ARTYBOX_DIR", Path(__file__).resolve().parents[1] / "apps" / "artybox" / "site"))
AVATAR_ENV = "ARTYBOX_VRM_FILE"
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'", "script-src 'self'", "style-src 'self'", "font-src 'self'", "connect-src 'self' blob:",
    "img-src 'self' blob: data:", "media-src 'self' blob:", "worker-src 'self' blob:", "manifest-src 'self'",
    "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
))
SECURITY_HEADERS = {**web_app.SECURITY_HEADERS, "Content-Security-Policy": CONTENT_SECURITY_POLICY}
AVATAR_HEADERS = {
    "Content-Type": AVATAR_CONTENT_TYPE,
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def find(segments: list[str], root: Path | None = None) -> Path | None:
    return web_app.find(segments, root or ROOT)


def content_type(path: Path) -> str:
    return web_app.content_type(path)


def is_avatar_route(segments: list[str]) -> bool:
    return segments == [PREFIX, AVATAR_ROUTE]


def avatar_file() -> Path | None:
    configured = os.environ.get(AVATAR_ENV, "").strip()
    if not configured:
        return None
    candidate = Path(configured).expanduser().resolve()
    if candidate.suffix.lower() != AVATAR_SUFFIX or not candidate.is_file():
        return None
    if candidate.stat().st_size > MAX_AVATAR_BYTES:
        return None
    return candidate
