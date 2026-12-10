import pytest

import arty_server
from fastapi.testclient import TestClient
from process import artybox, route

WINDOW = {"X-Arty-Token": arty_server.TOKEN}
HOME = "http://arty-server:8081/v1"
AWAY = "https://arty.example.com/v1"
client = TestClient(arty_server.app, base_url="http://127.0.0.1:8765")


@pytest.fixture
def connected(monkeypatch):
    monkeypatch.setattr(route, "API_KEY", "k-123")
    monkeypatch.setattr(route, "REMOTE_URL", AWAY)
    monkeypatch.setattr(route, "ACCESS_CLIENT_ID", "abc.access")
    monkeypatch.setattr(route, "ACCESS_CLIENT_SECRET", "s-456")


@pytest.fixture
def home(connected, monkeypatch):
    monkeypatch.setattr(route, "base", lambda: HOME)


@pytest.fixture
def away(connected, monkeypatch):
    monkeypatch.setattr(route, "base", lambda: AWAY)


def test_the_page_is_on_the_brain_the_app_is_using_and_no_secret_is_in_the_address(home):
    link = artybox.page_link()
    assert link["url"] == "http://arty-server:8081/artybox/?native=1"
    assert "k-123" not in link["url"] and "#" not in link["url"]
    assert link["headers"] == {"Authorization": "Bearer k-123"}


def test_away_from_home_the_remote_address_and_the_access_token_go_in_headers(away):
    link = artybox.page_link()
    assert link["url"] == "https://arty.example.com/artybox/?native=1"
    assert link["headers"] == {
        "Authorization": "Bearer k-123",
        "CF-Access-Client-Id": "abc.access",
        "CF-Access-Client-Secret": "s-456",
    }
    assert "s-456" not in link["url"]


def test_the_route_is_chosen_once_so_home_never_gets_the_access_token(connected, monkeypatch):
    answers = iter([HOME, AWAY])
    monkeypatch.setattr(route, "base", lambda: next(answers))
    link = artybox.page_link()
    assert link["url"].startswith("http://arty-server:8081/")
    assert "CF-Access-Client-Id" not in link["headers"]


def test_the_route_is_chosen_once_so_away_always_gets_the_access_token(connected, monkeypatch):
    answers = iter([AWAY, HOME])
    monkeypatch.setattr(route, "base", lambda: next(answers))
    link = artybox.page_link()
    assert link["url"].startswith("https://arty.example.com/")
    assert link["headers"]["CF-Access-Client-Id"] == "abc.access"


def test_nothing_opens_before_this_computer_is_connected(monkeypatch):
    monkeypatch.setattr(route, "API_KEY", "")
    with pytest.raises(artybox.NothingToShare):
        artybox.page_link()


def test_only_the_arty_window_can_ask_for_the_link(home):
    assert client.get("/artybox-link").status_code == 403
    answer = client.get("/artybox-link", headers=WINDOW)
    assert answer.status_code == 200
    assert answer.json() == {"url": "http://arty-server:8081/artybox/?native=1", "headers": {"Authorization": "Bearer k-123"}}


def test_a_brain_that_cannot_prove_itself_gets_no_key(monkeypatch):
    monkeypatch.setattr(route, "API_KEY", "k-123")

    def unproven():
        raise route.UnprovenBrain("not proven")

    monkeypatch.setattr(route, "base", unproven)
    answer = client.get("/artybox-link", headers=WINDOW)
    assert answer.status_code == 502
    assert "k-123" not in answer.text


def test_the_window_gets_a_clear_error_when_not_connected(monkeypatch):
    monkeypatch.setattr(route, "API_KEY", "")
    answer = client.get("/artybox-link", headers=WINDOW)
    assert answer.status_code == 400
    assert "not connected" in answer.json()["error"]


def test_every_link_proves_the_home_brain_again_instead_of_trusting_the_cached_route(connected, monkeypatch):
    monkeypatch.setattr(route, "LOCAL_URL", HOME)
    monkeypatch.setattr(route, "_route", {"checked": route.time.monotonic(), "base": HOME})
    monkeypatch.setattr(route, "_home_brain_proves_itself", lambda: False)
    link = artybox.page_link()
    assert link["url"] == "https://arty.example.com/artybox/?native=1"
    assert link["headers"]["CF-Access-Client-Id"] == "abc.access"


def test_with_no_remote_a_home_brain_that_stopped_proving_itself_gets_nothing(monkeypatch):
    monkeypatch.setattr(route, "API_KEY", "k-123")
    monkeypatch.setattr(route, "REMOTE_URL", "")
    monkeypatch.setattr(route, "LOCAL_URL", HOME)
    monkeypatch.setattr(route, "_route", {"checked": route.time.monotonic(), "base": HOME})
    monkeypatch.setattr(route, "_home_brain_proves_itself", lambda: False)
    with pytest.raises(route.UnprovenBrain):
        artybox.page_link()
