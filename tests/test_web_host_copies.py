import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "web_host.py"
OTHER_COPIES = (ROOT / "hub" / "web_host.py", ROOT / "arty-pc" / "web_host.py")
OWN_HOSTS = ("drive.example.org", "calendar.example.org", "starfire.example.org")
OWN_APP_ADDRESSES = (
    "https://drive.example.org/", "https://DRIVE.example.org/", "https://drive.example.org./",
    "https://drive.example.org:8443/", "http://drive.example.org/",
    "https://x.drive.example.org/", "https://ｄrive.example.org/", "https://drive。example。org/",
    "https://drive．example.org/", "https://drive%2Eexample.org/", "ws://drive.example.org/",
)
OTHER_ADDRESSES = (
    "https://notdrive.example.org/", "https://drive.example.org.evil.example/",
    "https://evil.example/?next=https://drive.example.org", "https://[::ffff:203.0.113.5]/", "",
)
UNCLEAR_ADDRESSES = (
    "https://drive.example.org\\@evil.example/x", "https:\\\\drive.example.org/", "https://drive.example.org\\api/x",
    "https://dri\tve.example.org/", "https://drive.example.org/\x00", "https://drive.example.org\x7f/",
    "https://user@drive.example.org/", "https://drive.example.org%2f@evil.example/", "https:drive.example.org",
)


def loaded(path):
    spec = importlib.util.spec_from_file_location(f"web_host_{path.parent.name.replace('-', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_hub_and_the_desktop_agent_carry_the_brains_own_copy():
    for copy in OTHER_COPIES:
        assert copy.read_bytes() == BRAIN_COPY.read_bytes(), copy


@pytest.mark.parametrize("url", OWN_APP_ADDRESSES)
def test_every_way_of_writing_an_own_app_is_an_own_app(url):
    assert loaded(BRAIN_COPY).is_own_app_address(url, OWN_HOSTS)


@pytest.mark.parametrize("url", OTHER_ADDRESSES)
def test_other_hosts_are_not_own_apps(url):
    assert not loaded(BRAIN_COPY).is_own_app_address(url, OWN_HOSTS)


@pytest.mark.parametrize("url", UNCLEAR_ADDRESSES)
def test_a_backslash_or_control_character_is_refused(url):
    web_host = loaded(BRAIN_COPY)
    with pytest.raises(web_host.UnclearAddress):
        web_host.is_own_app_address(url, OWN_HOSTS)


def test_listed_hosts_are_read_the_same_way():
    web_host = loaded(BRAIN_COPY)
    assert web_host.is_own_app_address("https://drive.example.org/", ["https://ｄrive.example.org"[8:]])
    assert web_host.canonical_host("Bücher.example") == "xn--bcher-kva.example"
    with pytest.raises(web_host.UnclearAddress):
        web_host.canonical_host("*.example.org")


@pytest.mark.parametrize(("url", "plain", "host", "port"), [
    ("garden.example", "https://garden.example/", "garden.example", 443),
    ("HTTP://Garden.example:80/a?b=1#c", "http://garden.example/a?b=1#c", "garden.example", 80),
    ("https://garden.example:8443", "https://garden.example:8443/", "garden.example", 8443),
    ("http://127.1/", "http://127.0.0.1/", "127.0.0.1", 80),
    ("http://[fd00::1]:81/x", "http://[fd00::1]:81/x", "fd00::1", 81),
    ("https://garden.example/\u202eb", "https://garden.example/%E2%80%AEb", "garden.example", 443),
])
def test_a_page_address_has_one_reading(url, plain, host, port):
    page = loaded(BRAIN_COPY).page_address(url)
    assert (page.url, page.host, page.port) == (plain, host, port)
    assert loaded(BRAIN_COPY).page_address(page.url) == page


@pytest.mark.parametrize(("written", "compared"), [
    ("stra\u00dfe.example", "stra%C3%9Fe.example"), ("stra\u1e9ee.example", "stra%E1%BA%9Ee.example"), ("\u03b1\u03c2.example", "%CE%B1%CF%82.example"),
    ("\u0391\u03a3.example", "xn--mxa0b.example"), ("ga\u200crden.example", "ga%E2%80%8Crden.example"), ("ga\u200drden.example", "ga%E2%80%8Drden.example"),
    ("strasse.example", "strasse.example"), ("B\u00fccher.example", "xn--bcher-kva.example"), ("\u03b1\u03c3.example", "xn--mxa0b.example")])
def test_a_host_read_in_two_ways_is_compared_as_it_is_written(written, compared):
    web_host = loaded(BRAIN_COPY)
    page = web_host.page_address(f"https://{written}/x")
    assert (web_host.host_to_compare(f"https://{written}/x"), page.url) == (compared, f"https://{compared}/x")
    assert web_host.page_address(page.url) == page


@pytest.mark.parametrize("url", [
    "evil.example://garden.example/", "ftp://garden.example/", "https://user@garden.example/", "https://garden.example\\@evil.example/",
    "https://garden.example/a b", "https://garden.example:0/", "https://garden.example:99999/", "javascript:alert(1)", "https://", "", None])
def test_what_is_not_a_plain_page_address_is_refused(url):
    web_host = loaded(BRAIN_COPY)
    with pytest.raises(web_host.UnclearAddress):
        web_host.page_address(url)


@pytest.mark.parametrize(("url", "local"), [
    ("http://127.0.0.1:11438", True), ("http://127.9.9.9", True), ("http://localhost:1", True), ("http://[::1]:11438", True),
    ("http://[::ffff:127.0.0.1]", True), ("http://192.0.2.20", False), ("http://0.0.0.0", False), ("", False),
    ("http://localhost.example.org", False), ("http://127.0.0.1.example.org", False), ("https://engine.example.org", False),
])
def test_only_a_loopback_address_is_this_machine(url, local):
    assert loaded(BRAIN_COPY).is_this_machine(url) is local
