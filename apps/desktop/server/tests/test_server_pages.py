import json
import re
import socket
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests
import urllib3
from fastapi.testclient import TestClient

import arty_server
from process import brain, route

client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")
HEADERS = {"X-Arty-Token": arty_server.TOKEN}
OWN_KEY = "made-up-own-key"
TYPED_KEY = "made-up-typed-key"
PICTURE = b"\xff\xd8 a picture"


class Answer:
    def __init__(self, status_code=200, body=None, content=b"", headers=None):
        self.status_code, self.body, self.headers = status_code, body, headers or {}
        self.content = content or (json.dumps(body).encode() if body is not None else b"")

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return self.body


@pytest.fixture
def asked(monkeypatch):
    calls = []
    calls_answer = {"now": Answer(body={"ok": True})}

    def request(method, url, **sent):
        calls.append({"method": method, "path": url.removeprefix("http://brain/v1"), **sent})
        answer = calls_answer["now"]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(brain, "API_KEY", OWN_KEY)
    monkeypatch.setattr(route, "base", lambda: "http://brain/v1")
    monkeypatch.setattr(route, "access_headers", lambda: {})
    monkeypatch.setattr(brain.requests, "request", request)
    monkeypatch.setattr(brain.requests, "get", lambda url, **sent: request("GET", url, **sent))
    return calls, calls_answer


def test_the_state_of_artys_pc_is_followed_as_this_computer(asked):
    calls, answers = asked
    answers["now"] = Answer(body={"state": "free", "seen": 3})
    assert client.get("/own-pc?seen=2&wait=20", headers=HEADERS).json() == {"state": "free", "seen": 3}
    assert (calls[0]["path"], calls[0]["params"]) == ("/own-pc", {"via": "desktop", "seen": "2", "wait": 20})
    assert calls[0]["timeout"] > 20


@pytest.mark.parametrize("step", ["tickets", "sessions", "take", "input", "release", "leave", "hand-back"])
def test_a_step_on_artys_pc_goes_on_with_its_session(asked, step):
    calls, answers = asked
    answers["now"] = Answer(409, {"error": {"message": "Pixel has it"}})
    answer = client.post(f"/own-pc/{step}", headers={**HEADERS, "X-Arty-Pc-Session": "s1"}, json={"n": 1})
    assert (answer.status_code, answer.json()) == (409, {"error": {"message": "Pixel has it"}})
    assert (calls[0]["method"], calls[0]["path"], calls[0]["json"]) == ("POST", f"/own-pc/{step}", {"n": 1})
    assert calls[0]["headers"]["X-Arty-Pc-Session"] == "s1"


def test_no_other_step_goes_on(asked):
    assert client.post("/own-pc/reboot", headers=HEADERS, json={}).status_code == 404
    assert asked[0] == []


def test_a_picture_of_artys_pc_comes_with_its_mark(asked):
    calls, answers = asked
    answers["now"] = Answer(content=PICTURE, headers={"X-Arty-Pc-Picture": "m2"})
    answer = client.get("/own-pc/frame?after=m1", headers={**HEADERS, "X-Arty-Pc-Session": "s1"})
    assert (answer.status_code, answer.content, answer.headers["x-arty-pc-picture"]) == (200, PICTURE, "m2")
    assert answer.headers["cache-control"] == "no-store"
    assert (calls[0]["params"], calls[0]["headers"]["X-Arty-Pc-Session"]) == ({"after": "m1"}, "s1")


def test_a_picture_that_has_not_changed_and_a_view_that_ended_keep_their_status(asked):
    answers = asked[1]
    answers["now"] = Answer(204)
    assert client.get("/own-pc/frame", headers=HEADERS).status_code == 204
    answers["now"] = Answer(410, {"error": {"message": "it has ended"}})
    ended = client.get("/own-pc/frame", headers=HEADERS)
    assert (ended.status_code, ended.json()["error"]["message"]) == (410, "it has ended")


def test_a_brain_that_was_not_reached_is_told_apart_from_one_that_refused(asked):
    asked[1]["now"] = requests.ConnectionError("no route")
    for answer in (client.get("/own-pc/frame", headers=HEADERS), client.post("/own-pc/input", headers=HEADERS, json={})):
        assert (answer.status_code, answer.json()["unreached"]) == (502, True)


def _failure_of_a_real_request(is_answering):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/"
    if not is_answering:
        listener.close()
    else:
        listener.listen()
        threading.Thread(target=lambda: listener.accept()[0].close(), daemon=True).start()
    with pytest.raises(requests.ConnectionError) as failed:
        with requests.Session() as session:
            session.trust_env = False
            session.post(url, json={}, timeout=5)
    listener.close()
    return failed.value


def _no_address():
    reason = urllib3.exceptions.NameResolutionError("brain.invalid", None, OSError("no address"))
    return requests.ConnectionError(urllib3.exceptions.MaxRetryError(None, "/", reason))


@pytest.mark.parametrize("failure, marks", [
    (lambda: _failure_of_a_real_request(is_answering=False), {"unreached": True, "unsent": True}),
    (_no_address, {"unreached": True, "unsent": True}),
    (requests.ConnectTimeout, {"unreached": True, "unsent": True}),
    (lambda: route.UnprovenBrain("Not your brain."), {"unsent": True}),
    (lambda: _failure_of_a_real_request(is_answering=True), {"unreached": True}),
    (requests.ReadTimeout, {"unreached": True}),
    (lambda: Answer(502), {}),
    (lambda: Answer(401, {"error": {"message": "no"}}), {"refused": True}),
])
def test_a_change_says_whether_it_left_and_never_where_to(asked, failure, marks):
    asked[1]["now"] = failure()
    answer = client.post("/engine/models", headers=HEADERS, json={"action": "cancel", "model": "spare:7b"})
    said = answer.json()
    assert answer.status_code == 502
    assert {name: value for name, value in said.items() if name != "error"} == marks
    assert set(said["error"]) == {"message"}
    assert "127.0.0.1" not in answer.text and "brain.invalid" not in answer.text


def _answering_with_a_redirect_to_a_dead_address(status):
    dead = socket.socket()
    dead.bind(("127.0.0.1", 0))
    location = f"http://127.0.0.1:{dead.getsockname()[1]}/"
    dead.close()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def answer():
        connection = listener.accept()[0]
        with connection, listener:
            connection.recv(65536)
            connection.sendall(f"HTTP/1.1 {status} Elsewhere\r\nLocation: {location}\r\n"
                               "Content-Length: 0\r\nConnection: close\r\n\r\n".encode())

    threading.Thread(target=answer, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}"


@pytest.mark.parametrize("status", [303, 307])
def test_a_change_that_arrived_and_was_sent_on_to_a_dead_address_counts_as_sent(monkeypatch, status):
    url = _answering_with_a_redirect_to_a_dead_address(status)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(route, "base", lambda: url)
    monkeypatch.setattr(route, "access_headers", lambda: {})
    answer = client.post("/engine/models", headers=HEADERS, json={"action": "cancel", "model": "spare:7b"})
    said = answer.json()
    assert (answer.status_code, said["unreached"], said.get("unsent", False)) == (502, True, False)


def test_the_window_may_send_and_read_the_headers_of_these_pages():
    [(_, options)] = [given for given in getattr(arty_server.app, "middleware_given", []) if "allow_headers" in given[1]] \
        or [(None, next(found.kwargs for found in arty_server.app.user_middleware if "allow_headers" in found.kwargs))]
    assert {"X-Arty-Pc-Session", "X-Arty-Owner-Key"} <= set(options["allow_headers"])
    assert options["expose_headers"] == ["X-Arty-Pc-Picture"]


SETTINGS_CALLS = [
    ("GET", "/settings", None), ("GET", "/settings/rules", None), ("PUT", "/settings/rules", {"revision": "r1", "values": {"a": 1}, "via": "desktop"}),
    ("POST", "/settings/connections/test", {"id": "acme", "provider": {}}), ("GET", "/settings/versions", None),
    ("POST", "/models/check-up", {"model": "m"}),
    ("GET", "/engine/extra-runtimes", None), ("POST", "/engine/extra-runtimes", {"action": "install", "id": "extra-3"}),
    ("GET", "/engine/models", None), ("GET", "/engine/models/download", None), ("POST", "/engine/models", {"action": "remove", "model": "spare:7b"}),
    ("GET", "/online-models", None), ("PUT", "/online-models/acme/trust", {"model": "small", "trusted": True}),
    ("POST", "/settings/versions/v7/check", {"keys": {}}), ("POST", "/settings/versions/v7/undo", {"revision": "r1", "keys": {}, "via": "desktop"}),
]


@pytest.mark.parametrize("method, path, body", SETTINGS_CALLS)
def test_the_settings_go_through_with_the_key_of_this_computer(asked, method, path, body):
    calls, answers = asked
    answers["now"] = Answer(409, {"error": {"message": "sure?"}, "type": "needs_yes", "asks": [{"sentence": "It may cost more."}]})
    answer = client.request(method, path, headers=HEADERS, json=body)
    assert (answer.status_code, answer.json()["type"], len(calls)) == (409, "needs_yes", 1)
    assert (calls[0]["method"], calls[0]["path"], calls[0]["json"]) == (method, path, body)
    assert calls[0]["headers"]["Authorization"] == f"Bearer {OWN_KEY}"


@pytest.mark.parametrize("method, path, body", SETTINGS_CALLS)
def test_a_typed_key_is_used_for_that_request_and_kept_nowhere(asked, method, path, body, capsys):
    client.request(method, path, headers={**HEADERS, "X-Arty-Owner-Key": TYPED_KEY}, json=body)
    assert asked[0][0]["headers"]["Authorization"] == f"Bearer {TYPED_KEY}"
    assert brain.API_KEY == OWN_KEY and TYPED_KEY not in "".join(capsys.readouterr())


@pytest.mark.parametrize("typed", ["wr%20ong", "caf%C3%A9", "a%0D%0AX-Other: 1", "a" * 600])
def test_a_typed_key_that_can_not_be_one_is_never_sent(asked, typed):
    answer = client.get("/settings", headers={**HEADERS, "X-Arty-Owner-Key": typed})
    assert (answer.status_code, answer.json()["error"]["message"], asked[0]) == (403, brain.NOT_THE_OWNER_KEY, [])


def test_a_typed_key_the_brain_refuses_is_not_blamed_on_the_connection(asked):
    asked[1]["now"] = Answer(401, {"error": {"message": "bad key"}})
    typed = client.get("/settings", headers={**HEADERS, "X-Arty-Owner-Key": TYPED_KEY})
    assert (typed.status_code, typed.json()["error"]["message"]) == (403, brain.NOT_THE_OWNER_KEY)
    assert client.get("/settings", headers=HEADERS).json()["error"]["message"] == route.KEY_REFUSED


@pytest.mark.parametrize("path", ["/settings/Rules", "/settings/a.b", "/settings/versions/a.b/undo", "/online-models/a.b/trust"])
def test_a_name_that_is_not_one_goes_nowhere(asked, path):
    method, body = {"undo": ("POST", {}), "trust": ("PUT", {})}.get(path.rsplit("/", 1)[1], ("GET", None))
    assert client.request(method, path, headers=HEADERS, json=body).status_code == 404
    assert asked[0] == []


APPS = Path(__file__).resolve().parents[3]
SHARED_PAGES = APPS / "desktop" / "app" / "tools" / "copy-iphone-pages.js"
IPHONE = APPS / "ios" / "js"
IPHONE_ONLY = {"withKey"}
ROOT = "/v1/own-pc"


def filled_in(address):
    return re.sub(r"\$\{[^{}]*\}", "x1", re.sub(r"(\?.*|\$\{\w+ \?.*)$", "", address)).removeprefix("/v1")


def with_its_own_root(page):
    root = re.search(r'^const ROOT = "(.+?)";', page, re.M)
    return page.replace("${ROOT}", root[1]) if root else page


def addresses_of_the_shared_pages():
    names = re.search(r"const MODULES = \[(.+?)\];", SHARED_PAGES.read_text(encoding="utf-8"))[1]
    pages = "\n".join(with_its_own_root((IPHONE / f"{name}.js").read_text(encoding="utf-8")) for name in re.findall(r"'(\w+)'", names))
    calls = (IPHONE / "api.js").read_text(encoding="utf-8")
    used = set(re.findall(r"\bapi\.(\w+)\(", pages)) - {"request", "exchange"} - IPHONE_ONLY
    found = {name: re.search(rf"^  async {name}\(.*?\"([A-Z]+)\", [`\"](/v1/.*?)[`\"][,)]", calls, re.M | re.S) for name in used}
    assert [name for name, address in found.items() if not address] == []
    direct = re.findall(r"request\(\"([A-Z]+)\", `(.+?)`", pages)
    on_the_pc = [(method, ROOT + path) for method, path in re.findall(r"\.send\(\"([A-Z]+)\", [`\"](.+?)[`\"]", pages)]
    return sorted({(method, filled_in(address)) for method, address in [*(match.groups() for match in found.values()), *direct, *on_the_pc]})


def test_the_addresses_of_the_shared_pages_are_all_found():
    found = addresses_of_the_shared_pages()
    assert {("GET", "/settings"), ("GET", "/engine/extra-runtimes"), ("GET", "/engine/models/download"), ("PUT", "/online-models/x1/trust"), ("POST", "/own-pc/take"), ("POST", "/live-camera/stop")} <= set(found)
    assert ("POST", "/own-pc/stop") not in found


@pytest.mark.parametrize("method, path", addresses_of_the_shared_pages())
def test_every_address_the_shared_pages_ask_for_is_passed_on(asked, method, path):
    client.request(method, path, headers=HEADERS, json=None if method == "GET" else {})
    assert [(call["method"], call["path"]) for call in asked[0]] == [(method, path)]


def test_the_extra_runtimes_are_asked_for_one_model(asked):
    client.get("/engine/extra-runtimes", params={"model": "home:14b&all=1"}, headers=HEADERS)
    assert (asked[0][0]["path"], asked[0][0]["params"]) == ("/engine/extra-runtimes", {"model": "home:14b&all=1"})


@pytest.mark.parametrize("path", ["/settings", "/engine/extra-runtimes", "/engine/models", "/engine/models/download", "/own-pc", "/own-pc/frame"])
def test_only_the_window_gets_in(asked, path):
    assert client.get(path).status_code == 403
    assert asked[0] == []


@pytest.fixture
def live(asked, monkeypatch):
    monkeypatch.setattr(brain, "chat_id", lambda: "a" * 24)
    monkeypatch.setitem(brain._live_camera, "session", "")
    monkeypatch.setitem(brain._live_camera, "chat", "")
    return asked


def test_the_live_camera_starts_for_this_computer_and_the_chat_on_screen(live):
    calls, answers = live
    answers["now"] = Answer(201, {"session": "s1", "seconds_left": 600})
    answer = client.post("/live-camera", headers=HEADERS, json={"agreed": True, "chat_id": "here", "via": "iphone", "minutes": 30})
    assert (answer.status_code, answer.json()["session"]) == (201, "s1")
    assert (calls[0]["path"], calls[0]["json"]) == ("/live-camera", {"agreed": True, "chat_id": "a" * 24, "via": "desktop"})
    assert brain._live_camera_field("a" * 24) == {"live_camera": "s1"}
    assert brain._live_camera_field("b" * 24) == {}


def test_a_yes_is_never_added_on_the_way(live):
    client.post("/live-camera", headers=HEADERS, json={})
    assert "agreed" not in live[0][0]["json"]


@pytest.mark.parametrize("step", ["frame", "alive", "stop"])
def test_a_step_of_the_live_camera_goes_on(live, step):
    calls, answers = live
    answers["now"] = Answer(body={"seconds_left": 5})
    client.post(f"/live-camera/{step}", headers=HEADERS, json={"session": "s1", "picture": "p"})
    assert (calls[0]["path"], calls[0]["json"]["session"], calls[0]["json"]["via"]) == (f"/live-camera/{step}", "s1", "desktop")


@pytest.mark.parametrize("step, status", [("stop", 200), ("alive", 410)])
def test_messages_stop_carrying_a_session_that_is_over(live, step, status):
    brain._live_camera.update(session="s1", chat="a" * 24)
    live[1]["now"] = Answer(status, {})
    client.post(f"/live-camera/{step}", headers=HEADERS, json={"session": "s1"})
    assert brain._live_camera_field("a" * 24) == {}


def test_no_other_step_of_the_live_camera_goes_on_and_only_the_window_gets_in(live):
    assert client.post("/live-camera/prolong", headers=HEADERS, json={}).status_code == 404
    assert client.get("/live-camera").status_code == 403
    assert live[0] == []


def test_a_message_carries_the_session_of_its_own_chat(live, monkeypatch):
    sent = []

    def post(url, json, **more):
        sent.append(json)
        raise requests.Timeout

    monkeypatch.setattr(brain.requests, "post", post)
    monkeypatch.setattr(route, "recheck", lambda: None)
    for chat in ("a" * 24, "b" * 24):
        brain._live_camera.update(session="s1", chat=chat)
        with pytest.raises(brain.BrainError):
            next(brain._stream([{"role": "user", "content": "hi"}], []))
    assert [body.get("live_camera") for body in sent] == ["s1", None]
