from pathlib import Path

import authorise_page
import web_app

PREFIX = "start"
ROOT = Path(__file__).resolve().parents[1] / "apps" / "start"
SECURITY_HEADERS = authorise_page.SECURITY_HEADERS
content_type = web_app.content_type


def find(segments: list[str]) -> Path | None:
    return web_app.find(segments, ROOT)
