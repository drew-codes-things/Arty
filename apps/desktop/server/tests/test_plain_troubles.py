import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process import brain, phone_setup, route

BRAIN = "http://brain:8081/v1"
REFUSED = "HTTPConnectionPool(host='brain', port=8081): Max retries exceeded (Caused by NewConnectionError)"
CALLS = [
    lambda: brain.decide_task(1, "approve"), lambda: brain.media("http://brain:8081/arty-files/a/b/c.png"), brain.updates,
    lambda: brain.calendar_call("GET"), brain.list_models, brain.memory, lambda: brain.change_memory("add", {}),
    lambda: brain._brain_call("GET", "/undo", "read what can be undone"), lambda: brain.picture_image("0123456789abcdef"),
    lambda: phone_setup.brain_call("GET", "/devices"),
]


def failed_with(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(route, "base", lambda: BRAIN)
    for name in ("get", "post", "request"):
        monkeypatch.setattr(requests, name, fail)


@pytest.mark.parametrize("call", CALLS)
def test_a_brain_that_is_away_is_told_in_plain_words(monkeypatch, call):
    failed_with(monkeypatch, requests.ConnectionError(REFUSED))
    with pytest.raises((brain.BrainError, phone_setup.BrainRefused)) as told:
        call()
    assert "Couldn't reach Arty's brain" in str(told.value)
    assert "HTTPConnectionPool" not in str(told.value)


@pytest.mark.parametrize("error, words", [
    (requests.ReadTimeout("read timed out. (read timeout=30)"), "took too long to answer"),
    (requests.ConnectTimeout("timed out"), "took too long to answer"),
    (requests.JSONDecodeError("Expecting value", "<html>", 0), "an answer this app can't read"),
    (KeyError("announcements"), "an answer this app can't read"),
    (route.UnprovenBrain("Arty's brain didn't prove it."), "Arty's brain didn't prove it."),
    (requests.exceptions.ChunkedEncodingError("IncompleteRead(3 bytes read)"), "stopped answering partway"),
])
def test_each_kind_of_trouble_has_its_own_words(error, words):
    assert words in route.trouble(error)


def test_an_error_answer_gives_its_number_and_not_the_address():
    response = requests.Response()
    response.status_code, response.url = 500, f"{BRAIN}/memory"
    with pytest.raises(requests.HTTPError) as failed:
        response.raise_for_status()
    assert route.trouble(failed.value) == "Arty's brain answered 500"


def refused_answer(*args, **kwargs):
    response = requests.Response()
    response.status_code, response._content = 401, b'{"error": {"message": "invalid API key"}}'
    return response


@pytest.mark.parametrize("call", [brain.updates, lambda: brain.calendar_call("GET"), brain.memory, lambda: brain._brain_call("GET", "/later", "read it")])
def test_a_refused_key_is_told_with_what_to_do(monkeypatch, call):
    monkeypatch.setattr(route, "base", lambda: BRAIN)
    for name in ("get", "request"):
        monkeypatch.setattr(requests, name, refused_answer)
    with pytest.raises(brain.BrainError, match="refused the API key. Change it under Connect to another Arty"):
        call()
