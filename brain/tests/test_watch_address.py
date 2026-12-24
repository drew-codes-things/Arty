import http.server
import ipaddress
import os
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import watch_address  # noqa: E402

SEEN: list = []


class Recorder(http.server.BaseHTTPRequestHandler):
    def log_message(self, *arguments):
        pass

    def answer(self):
        SEEN.append((self.command, self.path))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data")
            self.end_headers()
            return
        body = b"secret-body-text"
        self.send_response(500 if self.path == "/broken" else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = answer
    do_POST = answer
    do_HEAD = answer


class TheAddressRule(unittest.TestCase):
    def refused(self, url):
        self.assertIsNotNone(watch_address.url_problem(url), url)

    def test_odd_numeric_forms_and_metadata_names_are_refused(self):
        for url in ("http://2852039166/", "http://0xa9fea9fe/", "http://0251.0376.0251.0376/", "http://169.254.169.254./",
                    "http://metadata.google.internal./", "http://metadata.google.internal/", "http://169.254.169.254/",
                    "http://[fe80::1]/", "http://[::ffff:169.254.169.254]/", "http://0.0.0.0/", "http://0.1.2.3/",
                    "http://224.0.0.1/", "http://user:pass@models.example/", "http://models.example./", "ftp://models.example/",
                    "http://127.1/", "http://1.2.3/", "http://0x7f.1/", "",
                    "http://[64:ff9b::a9fe:a9fe]/", "http://[64:ff9b:1::a9fe:a9fe]/", "http://[::a9fe:a9fe]/",
                    "http://[2002:a9fe:a9fe::1]/", "http://[::ffff:a9fe:a9fe]/", "http://[64:ff9b::7f00:1]/x y",
                    "http://127.0.0.1:9/a b", "http://127.0.0.1:9/a\x00b"):
            self.refused(url)

    def test_ordinary_addresses_are_allowed(self):
        for url in ("http://models.example:8090/api/tags", "https://models.example/", "http://192.168.7.20:8080/", "http://127.0.0.1:9/",
                    "http://[::1]:8080/", "http://localhost:8080/", "http://10.0.0.5/"):
            self.assertIsNone(watch_address.url_problem(url), url)

    def test_every_address_a_name_gives_must_be_allowed(self):
        def lookup(host, port, **keywords):
            return [(2, 1, 6, "", ("192.168.7.5", port)), (2, 1, 6, "", ("169.254.169.254", port))]

        with unittest.mock.patch("socket.getaddrinfo", lookup):
            with self.assertRaises(watch_address.Refused):
                watch_address.checked_addresses("models.example", 80)

    def test_a_name_that_gives_only_allowed_addresses_is_pinned_to_the_first(self):
        def lookup(host, port, **keywords):
            return [(2, 1, 6, "", ("192.168.7.5", port)), (2, 1, 6, "", ("10.0.0.7", port))]

        with unittest.mock.patch("socket.getaddrinfo", lookup):
            self.assertEqual(watch_address.checked_addresses("models.example", 80)[0], "192.168.7.5")

    def test_the_address_rule_covers_each_blocked_range(self):
        for text in ("169.254.1.1", "fe80::1", "224.0.0.9", "ff02::1", "0.0.0.0", "0.9.9.9", "::", "::ffff:169.254.169.254",
                     "64:ff9b::a9fe:a9fe", "64:ff9b:1::a9fe:a9fe", "::a9fe:a9fe", "2002:a9fe:a9fe::", "2002:e000:1::", "64:ff9b::e000:1"):
            self.assertFalse(watch_address.address_allowed(ipaddress.ip_address(text)), text)
        for text in ("127.0.0.1", "::1", "192.168.0.4", "10.1.1.1", "93.184.216.34", "64:ff9b::5db8:d822", "2002:5db8:d822::1", "::5db8:d822"):
            self.assertTrue(watch_address.address_allowed(ipaddress.ip_address(text)), text)


class TheRequest(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def test_only_a_get_is_sent_and_the_status_comes_back(self):
        status, body = watch_address.get(f"{self.base}/ok?x=1")
        self.assertEqual((status, body), (200, b"secret-body-text"))
        self.assertEqual(SEEN, [("GET", "/ok?x=1")])

    def test_a_non_ascii_path_and_query_are_sent_percent_encoded(self):
        url = f"{self.base}/\u00e9/caf\u00e9?name=\u00fc&x=%20"
        self.assertIsNone(watch_address.url_problem(url))
        status, _ = watch_address.get(url)
        self.assertEqual(status, 200)
        self.assertEqual(SEEN, [("GET", "/%C3%A9/caf%C3%A9?name=%C3%BC&x=%20")])

    def test_a_redirect_is_not_followed(self):
        status, _ = watch_address.get(f"{self.base}/redirect")
        self.assertEqual(status, 302)
        self.assertEqual(SEEN, [("GET", "/redirect")])

    def test_it_connects_to_the_address_it_checked_with_no_second_lookup_of_the_name(self):
        looked_up = []
        real = __import__("socket").getaddrinfo

        def lookup(host, port, *arguments, **keywords):
            looked_up.append(host)
            return real("127.0.0.1" if host == "models.example" else host, port, *arguments, **keywords)

        with unittest.mock.patch("socket.getaddrinfo", lookup):
            status, _ = watch_address.get(f"http://models.example:{self.server.server_address[1]}/ok")
        self.assertEqual(status, 200)
        self.assertEqual(looked_up.count("models.example"), 1)

    def test_a_refused_address_is_never_connected_to(self):
        with self.assertRaises(watch_address.Refused):
            watch_address.get("http://169.254.169.254/latest/meta-data")
        self.assertEqual(SEEN, [])


if __name__ == "__main__":
    unittest.main()
