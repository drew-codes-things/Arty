from pathlib import Path

import authorise_page
import start_page
import web_app

PREFIX = "ios"
ROOT = start_page.ROOT
PAGE = ROOT / "moved.html"
FILES = {**{name: ROOT / name for name in ("sw.js", "moved.js", "oldchats.js")}, "page.css": authorise_page.ROOT / "authorise.css"}
SECURITY_HEADERS = authorise_page.SECURITY_HEADERS
content_type = web_app.content_type


def find(segments: list[str]) -> Path:
    return FILES.get("/".join(segments[1:]), PAGE)
