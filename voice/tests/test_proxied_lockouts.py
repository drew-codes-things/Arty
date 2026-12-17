import asyncio
import logging
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hub"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assistant"))
os.environ.setdefault("HUB_TOKEN", "hub-test")
os.environ.setdefault("ARTY_API_KEY", "brain-test")
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=object))

import pytest

import caller_bucket
import headset
import pairing
import voice_hub

PROXY = "127.0.0.1"
TRUSTING_THE_PROXY = frozenset({PROXY})
TRUSTING_NONE = frozenset()
DIRECT_PEER = "198.51.100.20"
FIRST_CLIENT = {"Cf-Connecting-Ip": "203.0.113.9"}
SECOND_CLIENT = {"Cf-Connecting-Ip": "198.51.100.7"}
FRESH_CLIENT = {"Cf-Connecting-Ip": "198.51.100.250"}
WRONG_CODE = "AAAA-AAAA"
LOCKED_PAGE = "/login?error=locked"
WRONG_PAGE = "/login?error=wrong"
LOCKED_STATUS = 429
BEGINNING = 1_000_000.0
IPV6_NETWORK = "2001:db8:1:2:"
SAME_IPV6_NETWORK = "2001:db8:1:2:ffff::1"
OTHER_IPV6_NETWORK = "2001:db8:1:3::1"
PROXY_SETTING = "TEST_TRUSTED_PROXIES"


def claimed_client(attempt: int) -> dict:
    return {"Cf-Connecting-Ip": f"203.0.113.{attempt % 250 + 1}", "X-Forwarded-For": f"192.0.2.{attempt % 250 + 1}"}


def ipv6_caller(address: str, through_proxy: bool) -> tuple[str, dict]:
    return (PROXY, {"Cf-Connecting-Ip": address}) if through_proxy else (address, {})


def ipv6_host(attempt: int) -> str:
    return f"{IPV6_NETWORK}:{attempt + 1:x}"


class NoAccount:
    def verify(self, email, password):
        return False


class FakeRequest:
    def __init__(self, app, peer, headers, body=None):
        self.app, self.remote, self.headers, self.body = app, peer, headers, body
        self.scheme, self.host, self.method, self.path = "http", "voice.test", "POST", "/login"
        self.cookies, self.query = {}, {}

    async def post(self):
        return self.body

    async def json(self):
        return self.body


def hub_app() -> dict:
    return {"failures": voice_hub.FailedLogins(), "accounts": NoAccount()}


def login_page(app, peer, headers, email):
    request = FakeRequest(app, peer, headers, {"email": email, "password": "nope nope"})
    with pytest.raises(voice_hub.web.HTTPSeeOther) as raised:
        asyncio.run(voice_hub.login(request))
    return raised.value.location


def headset_app() -> dict:
    return {"pairing": pairing.PairingCodes(), "identity_limiter": headset.IdentityLimiter()}


def redeem_status(app, peer, headers):
    return asyncio.run(headset.pair_redeem(FakeRequest(app, peer, headers, {"code": WRONG_CODE}))).status


def identity_status(app, peer, headers):
    return asyncio.run(headset.identity(FakeRequest(app, peer, headers))).status


def test_behind_a_trusted_proxy_one_client_cannot_lock_everyone_out_of_the_login(monkeypatch):
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_PER_ADDRESS):
        assert login_page(app, PROXY, FIRST_CLIENT, f"guess{attempt}@b.co") == WRONG_PAGE
    assert login_page(app, PROXY, FIRST_CLIENT, "more@b.co") == LOCKED_PAGE
    assert login_page(app, PROXY, SECOND_CLIENT, "owner@b.co") == WRONG_PAGE


@pytest.mark.parametrize("trusted", [TRUSTING_NONE, TRUSTING_THE_PROXY])
def test_a_direct_caller_cannot_dodge_its_login_lockout_by_claiming_other_clients(monkeypatch, trusted):
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", trusted, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_PER_ADDRESS):
        login_page(app, DIRECT_PEER, claimed_client(attempt), f"guess{attempt}@b.co")
    assert login_page(app, DIRECT_PEER, SECOND_CLIENT, "owner@b.co") == LOCKED_PAGE
    assert login_page(app, DIRECT_PEER, {}, "owner@b.co") == LOCKED_PAGE


def test_with_no_trusted_proxy_the_client_header_is_not_believed(monkeypatch):
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", TRUSTING_NONE, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_PER_ADDRESS):
        login_page(app, PROXY, claimed_client(attempt), f"guess{attempt}@b.co")
    assert login_page(app, PROXY, SECOND_CLIENT, "owner@b.co") == LOCKED_PAGE
    assert login_page(app, PROXY, {}, "owner@b.co") == WRONG_PAGE


@pytest.mark.parametrize("through_proxy", [True, False])
def test_login_counts_an_ipv6_client_by_its_slash_64(monkeypatch, through_proxy):
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_PER_ADDRESS):
        login_page(app, *ipv6_caller(ipv6_host(attempt), through_proxy), f"guess{attempt}@b.co")
    assert login_page(app, *ipv6_caller(SAME_IPV6_NETWORK, through_proxy), "owner@b.co") == LOCKED_PAGE
    assert login_page(app, *ipv6_caller(OTHER_IPV6_NETWORK, through_proxy), "owner@b.co") == WRONG_PAGE


def test_wrong_logins_from_many_clients_lock_the_login_for_everyone(monkeypatch):
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_EVERYWHERE):
        assert login_page(app, PROXY, claimed_client(attempt), f"guess{attempt}@b.co") == WRONG_PAGE
    assert login_page(app, PROXY, FRESH_CLIENT, "owner@b.co") == LOCKED_PAGE
    assert login_page(app, DIRECT_PEER, {}, "owner@b.co") == LOCKED_PAGE


def test_the_login_wide_lock_lifts_after_the_lockout(monkeypatch):
    clock = [BEGINNING]
    monkeypatch.setattr(voice_hub.time, "time", lambda: clock[0])
    monkeypatch.setattr(voice_hub, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = hub_app()
    for attempt in range(voice_hub.MAX_FAILED_LOGINS_EVERYWHERE):
        login_page(app, PROXY, claimed_client(attempt), f"guess{attempt}@b.co")
    clock[0] += voice_hub.LOCKOUT_SECONDS - 1
    assert login_page(app, PROXY, FRESH_CLIENT, "owner@b.co") == LOCKED_PAGE
    clock[0] += 1
    assert login_page(app, PROXY, FRESH_CLIENT, "owner@b.co") == WRONG_PAGE


def test_behind_a_trusted_proxy_one_headset_cannot_lock_another_out_of_pairing(monkeypatch):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = headset_app()
    for _ in range(pairing.MAX_WRONG_TRIES):
        redeem_status(app, PROXY, FIRST_CLIENT)
    assert redeem_status(app, PROXY, FIRST_CLIENT) == LOCKED_STATUS
    assert redeem_status(app, PROXY, SECOND_CLIENT) != LOCKED_STATUS


@pytest.mark.parametrize("trusted", [TRUSTING_NONE, TRUSTING_THE_PROXY])
def test_a_direct_caller_cannot_dodge_its_pairing_lockout_by_claiming_other_clients(monkeypatch, trusted):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", trusted, raising=False)
    app = headset_app()
    for attempt in range(pairing.MAX_WRONG_TRIES):
        redeem_status(app, DIRECT_PEER, claimed_client(attempt))
    assert redeem_status(app, DIRECT_PEER, SECOND_CLIENT) == LOCKED_STATUS
    assert redeem_status(app, DIRECT_PEER, {}) == LOCKED_STATUS


def test_with_no_trusted_proxy_the_client_header_is_not_believed_for_pairing(monkeypatch):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", TRUSTING_NONE, raising=False)
    app = headset_app()
    for attempt in range(pairing.MAX_WRONG_TRIES):
        redeem_status(app, PROXY, claimed_client(attempt))
    assert redeem_status(app, PROXY, SECOND_CLIENT) == LOCKED_STATUS
    assert redeem_status(app, PROXY, {}) != LOCKED_STATUS


@pytest.mark.parametrize("through_proxy", [True, False])
def test_pairing_counts_an_ipv6_headset_by_its_slash_64(monkeypatch, through_proxy):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = headset_app()
    for attempt in range(pairing.MAX_WRONG_TRIES):
        redeem_status(app, *ipv6_caller(ipv6_host(attempt), through_proxy))
    assert redeem_status(app, *ipv6_caller(SAME_IPV6_NETWORK, through_proxy)) == LOCKED_STATUS
    assert redeem_status(app, *ipv6_caller(OTHER_IPV6_NETWORK, through_proxy)) != LOCKED_STATUS


def test_the_global_pairing_lockout_still_covers_every_client(monkeypatch):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = headset_app()
    for attempt in range(pairing.MAX_WRONG_TRIES_EVERYWHERE):
        redeem_status(app, PROXY, claimed_client(attempt))
    assert redeem_status(app, PROXY, FRESH_CLIENT) == LOCKED_STATUS


def test_behind_a_trusted_proxy_one_client_cannot_use_up_identity_questions_for_another(monkeypatch):
    monkeypatch.setattr(headset, "TRUSTED_PROXIES", TRUSTING_THE_PROXY, raising=False)
    app = headset_app()
    for _ in range(headset.IDENTITY_LIMIT):
        identity_status(app, PROXY, FIRST_CLIENT)
    assert identity_status(app, PROXY, FIRST_CLIENT) == LOCKED_STATUS
    assert identity_status(app, PROXY, SECOND_CLIENT) != LOCKED_STATUS


def test_proxy_entries_that_are_not_plain_addresses_are_dropped_with_one_warning_each(monkeypatch, caplog):
    monkeypatch.setenv(PROXY_SETTING, "192.0.2.0/24, 127.0.0.1, proxy.example, ::1, 127.0.0.1")
    with caplog.at_level(logging.WARNING):
        trusted = caller_bucket.trusted_proxies(PROXY_SETTING)
    assert trusted == frozenset({"127.0.0.1", "::1"})
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert any("192.0.2.0/24" in warning for warning in warnings)
    assert any("proxy.example" in warning for warning in warnings)


def test_an_empty_proxy_setting_trusts_nothing_and_says_nothing(monkeypatch, caplog):
    monkeypatch.delenv(PROXY_SETTING, raising=False)
    with caplog.at_level(logging.WARNING):
        assert caller_bucket.trusted_proxies(PROXY_SETTING) == frozenset()
    assert caplog.records == []
