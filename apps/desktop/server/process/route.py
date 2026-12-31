import threading
import time
from urllib.parse import urlsplit

import requests
import urllib3

from process import identity
from process.config import load_config

_brain = load_config().get("brain") or {}
DEFAULT_LOCAL_URL = "http://127.0.0.1:8081/v1"
LOCAL_URL = str(_brain.get("base_url") or DEFAULT_LOCAL_URL).rstrip("/")
REMOTE_URL = str(_brain.get("remote_url") or "").rstrip("/")
ACCESS_CLIENT_ID = str(_brain.get("access_client_id") or "")
ACCESS_CLIENT_SECRET = str(_brain.get("access_client_secret") or "")
API_KEY = str(_brain.get("api_key") or "")
LOCAL_CONNECT_SECONDS = 1.5
LOCAL_CHECK_SECONDS = 4
LOCAL_CHECK_TRIES = 2
ROUTE_CHECK_SECONDS = 30
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_route = {"checked": float("-inf"), "base": LOCAL_URL, "reachable": True}
_probe = threading.local()


REFUSED_KEY_STATUS = 401
KEY_REFUSED = "Arty's brain refused the API key. Change it under Connect to another Arty in the tray menu."


class UnprovenBrain(requests.ConnectionError):
    pass


def refused_key(response):
    return response.status_code == REFUSED_KEY_STATUS


def never_reached(error):
    if isinstance(error, (UnprovenBrain, requests.ConnectTimeout)):
        return True
    reason = getattr(error.args[0] if error.args else None, "reason", None)
    return isinstance(reason, urllib3.exceptions.NewConnectionError)


def trouble(error):
    if isinstance(error, UnprovenBrain):
        return str(error)
    if isinstance(error, requests.Timeout):
        return "Arty's brain took too long to answer"
    if isinstance(error, requests.HTTPError) and error.response is not None:
        if refused_key(error.response):
            return KEY_REFUSED
        return f"Arty's brain answered {error.response.status_code}"
    if isinstance(error, (requests.exceptions.ChunkedEncodingError, requests.exceptions.ContentDecodingError)):
        return "Arty's brain stopped answering partway"
    if isinstance(error, (ValueError, KeyError)):
        return "Arty's brain sent an answer this app can't read"
    return "Couldn't reach Arty's brain. Is Arty's server on, and is this PC online?"


def _identity_answer(nonce):
    for _attempt in range(LOCAL_CHECK_TRIES):
        try:
            return requests.get(f"{LOCAL_URL.removesuffix('/v1')}/v1/identity", params={"nonce": nonce},
                                timeout=(LOCAL_CONNECT_SECONDS, LOCAL_CHECK_SECONDS))
        except requests.ReadTimeout:
            continue
        except requests.RequestException:
            return None
    return None


def _home_brain_proves_itself():
    nonce = identity.new_nonce()
    response = _identity_answer(nonce)
    _probe.reachable = response is not None
    if response is None:
        return False
    try:
        proofs = response.json().get("proofs") if response.status_code == 200 else None
    except (ValueError, AttributeError):
        return False
    return identity.is_proven(proofs, API_KEY, nonce)


def _home_needs_proof():
    parts = urlsplit(LOCAL_URL)
    return parts.scheme == "http" and (parts.hostname or "") not in LOOPBACK_HOSTS


def _proven_home():
    if not _home_needs_proof():
        return LOCAL_URL
    if time.monotonic() - _route["checked"] > ROUTE_CHECK_SECONDS:
        proven = _home_brain_proves_itself()
        _route.update(checked=time.monotonic(), base=LOCAL_URL if proven else None,
                      reachable=getattr(_probe, "reachable", True))
    state = dict(_route)
    if state["base"] is None and not state.get("reachable", True):
        raise UnprovenBrain(f"Can't reach Arty's brain at {LOCAL_URL}. Check that this computer is on the same network "
                            "(a VPN can hide it) and that the Arty server is on. If you're away from home, add the "
                            "address through Cloudflare under Connect to another Arty in the tray menu.")
    if state["base"] is None:
        raise UnprovenBrain(f"Arty's brain at {LOCAL_URL} didn't prove it holds this computer's API key, so nothing was sent "
                            "to it. If you're away from home, add the address through Cloudflare under Connect to another "
                            "Arty in the tray menu.")
    return LOCAL_URL


def recheck():
    _route["checked"] = float("-inf")


def base():
    if not REMOTE_URL:
        return _proven_home()
    if time.monotonic() - _route["checked"] > ROUTE_CHECK_SECONDS:
        chosen = LOCAL_URL if _home_brain_proves_itself() else REMOTE_URL
        if chosen != _route["base"]:
            print(f"[brain] using {chosen}", flush=True)
        _route.update(checked=time.monotonic(), base=chosen)
    return _route["base"]


def access_headers_for(chosen):
    if not REMOTE_URL or chosen != REMOTE_URL or not ACCESS_CLIENT_ID:
        return {}
    return {"CF-Access-Client-Id": ACCESS_CLIENT_ID, "CF-Access-Client-Secret": ACCESS_CLIENT_SECRET}


def access_headers():
    if not REMOTE_URL:
        return {}
    return access_headers_for(base())


def describe():
    return f"{LOCAL_URL} or {REMOTE_URL}" if REMOTE_URL else LOCAL_URL
