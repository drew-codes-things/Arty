import re
import urllib.parse
import urllib.request

import web_host

from settings import ARTY_ENGINE_KEY, ARTY_ENGINE_URL

AUTHORIZATION = "Authorization"
USABLE_KEY = re.compile(r"[!-~]{16,512}")
UNUSABLE_KEY = ("ARTY_ENGINE_KEY must be 16 to 512 plain characters without spaces, so the brain won't start with the one set "
                "(make one with: openssl rand -hex 32)")
OPEN_ENGINE = ("the engine address in ARTY_ENGINE_URL is on another machine and ARTY_ENGINE_KEY is not set, so the brain won't "
               "start: anyone on the way could use the engine. Set the key in /srv/ai/secrets/engine.env (docs/setup.md, The engine's key)")
UNCLEAR_ENGINE = "the engine address in ARTY_ENGINE_URL isn't a plain http:// or https:// address, so the brain won't start"


def place_of(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.netloc


def headers(url: str) -> dict:
    if not ARTY_ENGINE_KEY or place_of(url) != place_of(ARTY_ENGINE_URL):
        return {}
    return {AUTHORIZATION: f"Bearer {ARTY_ENGINE_KEY}"}


def sign(request: urllib.request.Request) -> urllib.request.Request:
    for name, value in headers(request.full_url).items():
        request.add_unredirected_header(name, value)
    return request


def refuse_an_open_engine(url: str = ARTY_ENGINE_URL, key: str = ARTY_ENGINE_KEY) -> None:
    if key and not USABLE_KEY.fullmatch(key):
        raise SystemExit(UNUSABLE_KEY)
    try:
        is_plain = bool(web_host.WEB_SCHEME.match(url) and web_host.host_of(url))
        is_here = web_host.is_this_machine(url)
    except web_host.UnclearAddress:
        is_plain = is_here = False
    if not is_plain:
        raise SystemExit(UNCLEAR_ENGINE)
    if not is_here and not key:
        raise SystemExit(OPEN_ENGINE)
