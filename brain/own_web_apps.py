import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

import app_settings
import tryout_places

SETTINGS_FILE = app_settings.settings_file("OWN_APPS_ENV", "/srv/ai/secrets/own-apps.env")
TIMEOUT_SECONDS = 30
MOST_ANSWER_BYTES = 2 * 1024 * 1024
MOST_ERROR_CHARS = 200
TASKS = "TASKS"
READ_LATER = "READ_LATER"
KEEP = "KEEP"
APP_NAMES = {TASKS: "Starfire Tasks", READ_LATER: "Starfire Read Later", KEEP: "Starfire Notes"}


class WebAppError(RuntimeError):
    pass


@dataclass(frozen=True)
class WebAppSettings:
    app: str
    url: str
    key: str = field(repr=False)

    @property
    def name(self) -> str:
        return APP_NAMES[self.app]


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


_OPENER = _make_opener()


def load_settings(app: str, values: dict[str, str] | None = None) -> WebAppSettings | None:
    values = app_settings.read_settings(SETTINGS_FILE) if values is None else values
    url, key = values.get(f"OWN_{app}_URL", "").rstrip("/"), values.get(f"OWN_{app}_KEY", "")
    if not url or not key:
        return None
    if not app_settings.is_safe_address(url):
        raise WebAppError(f"OWN_{app}_URL must be https (or http on this machine or the home network)")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise WebAppError(f"OWN_{app}_KEY must be plain ASCII characters without spaces")
    return WebAppSettings(app=app, url=url, key=key)


def _error_text(raw: bytes) -> str:
    try:
        return str(json.loads(raw).get("error", ""))[:MOST_ERROR_CHARS]
    except (ValueError, AttributeError):
        return "no details"


def call(settings: WebAppSettings, method: str, path: str, payload: dict | None = None, query: dict | None = None):
    if method != "GET":
        tryout_places.stay_inside("a change in one of your apps")
    address = settings.url + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(address, data=body, method=method)
    request.add_header("Authorization", f"Bearer {settings.key}")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with _OPENER.open(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MOST_ANSWER_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise WebAppError(f"the {settings.name} app answered {error.code}: {_error_text(error.read(MOST_ANSWER_BYTES))}") from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
        raise WebAppError(f"couldn't reach the {settings.name} app ({type(error).__name__})") from None
    if len(raw) > MOST_ANSWER_BYTES:
        raise WebAppError(f"the {settings.name} app sent back far more than expected")
    try:
        return json.loads(raw)
    except ValueError:
        raise WebAppError(f"the {settings.name} app sent back something that isn't JSON") from None
