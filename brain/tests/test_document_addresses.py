import os
import socket
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import connections  # noqa: E402
import web_pages  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

HOME_DOCUMENTS = ("http://192.168.7.10:5002/", "http://127.0.0.1:11438/", "HTTP://localhost:8000/health",
                  "https://nas.local/report.pdf", "http://[::1]/x.pdf", "http://3232235786/x.pdf")
DOT_LOOKALIKE_HOMES = ("http://192.168.7.10。:5002/", "http://192。168。1。10/", "http://192．168.1.10/",
                       "http://192.168.7.10｡/", "http://localhost。/", "http://nas。local/")
LEFT_ALONE = ("notes/plan.docx", "~/Downloads/report.pdf", "https://example.com/report.pdf", "")


def resolving_to(address):
    return lambda host, *rest, **named: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]


class DocumentAddresses(unittest.TestCase):
    def test_a_document_on_the_home_network_is_refused_before_the_hub(self):
        for url in HOME_DOCUMENTS:
            with self.subTest(url=url):
                refused = agent_loop.home_network_fetch("research__read_document", {"path_or_url": url})
                self.assertIsNotNone(refused)
                self.assertIn("home network", refused)

    def test_a_local_path_or_a_public_document_is_left_alone(self):
        for target in LEFT_ALONE:
            with self.subTest(target=target):
                self.assertIsNone(agent_loop.home_network_fetch("research__read_document", {"path_or_url": target}))

    def test_a_home_address_written_with_another_kind_of_dot_is_refused(self):
        for url in DOT_LOOKALIKE_HOMES:
            for name, argument in (("fetch__fetch", "url"), ("research__read_document", "path_or_url")):
                with self.subTest(url=url, tool=name):
                    self.assertIsNotNone(agent_loop.home_network_fetch(name, {argument: url}))
                    self.assertTrue(web_pages.is_home_address(url))

    def test_the_fetch_tool_reads_through_the_pinned_reader_and_never_asks_the_hub(self):
        hub = connections.ToolHub()
        hub.routes = {connections.PAGE_FETCH_TOOL: "http://127.0.0.1:9/fetch/fetch"}
        with unittest.mock.patch.object(socket, "getaddrinfo", resolving_to("192.168.7.10")), \
                unittest.mock.patch.object(connections, "http_json", side_effect=AssertionError("the hub was asked")):
            said = hub.call(connections.PAGE_FETCH_TOOL, {"url": "http://192.168.7.10.nip.io:5002/"})
        self.assertTrue(said.startswith("Couldn't read") and "home network" in said, said)


if __name__ == "__main__":
    unittest.main()
