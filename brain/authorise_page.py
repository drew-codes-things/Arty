import os
from pathlib import Path

import share_links
import web_app

PREFIX = "authorise"
ROOT = Path(os.environ.get("ARTY_AUTHORISE_DIR", Path(__file__).resolve().parents[1] / "apps" / "authorise"))
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'", "base-uri 'none'", "form-action 'none'",
    "frame-ancestors 'none'", "require-trusted-types-for 'script'",
))
SECURITY_HEADERS = {**dict(share_links.COMMON_HEADERS), "Content-Security-Policy": CONTENT_SECURITY_POLICY,
                    "Cross-Origin-Opener-Policy": "same-origin"}
content_type = web_app.content_type


def find(segments: list[str]) -> Path | None:
    return web_app.find(segments, ROOT)


def path_for(user_code: str) -> str:
    return f"/{PREFIX}?code={user_code}"
