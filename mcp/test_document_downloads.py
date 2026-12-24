import os
import socket
import sys

sys.path.insert(0, os.path.dirname(__file__))

import pytest

pytest.importorskip("mcp.server.fastmcp")
import research_server as research

PUBLIC_ADDRESS = "93.184.215.14"
NAMES = {"192.168.7.10.nip.io": ["192.168.7.10"], "localtest.me": ["127.0.0.1"], "mixed.example": [PUBLIC_ADDRESS, "10.0.0.5"],
         "cgnat.example": ["100.64.1.1"], "mapped.example": ["::ffff:192.168.7.10"], "nat64.example": ["64:ff9b::c0a8:10a"],
         "example.com": [PUBLIC_ADDRESS], "xn--bcher-kva.example": [PUBLIC_ADDRESS], "v6.example": ["2606:2800:220:1::1"],
         "two.example": [PUBLIC_ADDRESS, "2606:2800:220:1::1"]}
HOME_DOCUMENTS = ("http://192.168.7.10:5002/", "http://127.0.0.1:11438/", "http://localhost:8000/health", "http://[::1]/x.pdf",
                  "http://3232235786/x.pdf", "http://192.168.7.10.nip.io:5002/", "http://localtest.me:8000/",
                  "https://mixed.example/a.pdf", "https://cgnat.example/a.pdf", "https://mapped.example/a.pdf",
                  "https://nat64.example/a.pdf", "http://192.168.7.10。:5002/", "http://192．168.1.10/",
                  "https://unknown.example/a.pdf", "http://[::ffff:192.168.7.10]/a.pdf", "http://[::127.0.0.1]/a.pdf",
                  "http://[::7f00:1]/a.pdf", "http://[::ffff:0:7f00:1]/a.pdf", "http://[fec0::1]/a.pdf",
                  "http://[ff02::1]/a.pdf", "http://224.0.0.1/a.pdf")
UNCLEAR_DOCUMENTS = ("https://example.com\\@192.168.7.10/a.pdf", "https://user@example.com/a.pdf", "https://exa mple.com/a.pdf",
                     "https://example.com:99999/a.pdf", "https://\x01example.com/a.pdf")


def fake_resolver(host, port, *rest, **named):
    try:
        import ipaddress
        literal = [str(ipaddress.ip_address(host))]
    except ValueError:
        literal = [socket.inet_ntoa(socket.inet_aton(host))] if host.isdigit() else None
    found = literal or NAMES.get(host)
    if not found:
        raise socket.gaierror(socket.EAI_NONAME, "unknown name")
    return [(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
            for address in found]


@pytest.fixture
def resolver(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_resolver)


@pytest.fixture
def desktop(monkeypatch):
    commands = []

    def run(command, **settings):
        commands.append(command)
        return (0, "text of the document") if "doc2text" in command else (0, "a.pdf\n")
    monkeypatch.setattr(research, "remote_text", run)
    return commands


@pytest.mark.parametrize("url", HOME_DOCUMENTS)
def test_a_document_on_the_home_network_is_never_downloaded(resolver, desktop, url):
    answer = research.read_document(url)
    assert answer.startswith("could not download") and "home network" in answer, answer
    assert desktop == []


@pytest.mark.parametrize("url", UNCLEAR_DOCUMENTS)
def test_an_address_that_cannot_be_read_plainly_is_never_downloaded(resolver, desktop, url):
    answer = research.read_document(url)
    assert answer.startswith("could not download"), answer
    assert desktop == []


def test_a_public_document_is_downloaded_from_the_address_that_was_checked(resolver, desktop):
    assert research.read_document("https://Bücher.example/files/a.pdf") == "text of the document"
    download = desktop[0]
    assert f"--resolve xn--bcher-kva.example:443:{PUBLIC_ADDRESS}" in download
    assert "https://xn--bcher-kva.example/files/a.pdf" in download
    assert "--noproxy '*'" in download and "--max-redirs 0" in download and "--proto =http,https" in download


def test_an_ipv6_address_is_pinned_in_brackets(resolver, desktop):
    research.read_document("https://v6.example:8443/a.pdf")
    assert "--resolve 'v6.example:8443:[2606:2800:220:1::1]'" in desktop[0]


def test_every_checked_address_is_pinned(resolver, desktop):
    research.read_document("https://two.example/a.pdf")
    assert f"--resolve 'two.example:443:{PUBLIC_ADDRESS},[2606:2800:220:1::1]'" in desktop[0]


def test_curl_ignores_its_settings_file_and_never_expands_the_address(resolver, desktop):
    research.read_document("https://example.com/[1-3]/{a,b}.pdf")
    download = desktop[0]
    assert "curl -q " in download
    assert " -g " in download
