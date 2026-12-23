import contextlib
import gzip
import io
import json
import sqlite3
import sys
import tarfile
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import security_fixtures as fixtures  # noqa: E402

from doclib import build, fetch, official, refresh, search, security_pages, server, sources  # noqa: E402

FETCHED = "2026-12-20T04:30:00Z"
SECURITY = sources.security_sources(2024)
ONE_OF_EACH = [source for source in SECURITY if source.kind != "nvd" or source.key == "nvd-2024"]
BY_KIND = {source.kind: source for source in ONE_OF_EACH}
GO = sources.Source("go", "go", "", "devdocs", "go", "Go")
CSRF_QUESTION = "How does a CSRF attack work?"


class Folder(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.root = Path(held.name)


class Parsers(Folder):
    def pages(self, kind, content=None):
        file = self.root / security_pages.FILE_NAMES[kind]
        file.write_bytes(fixtures.CONTENTS[kind] if content is None else content)
        return {page.title: page for page in security_pages.security_pages(kind, file)}

    def text(self, page):
        return "\n\n".join(section.body for section in page.sections)

    def test_cheat_sheets(self):
        pages = self.pages("cheat-sheets")
        self.assertEqual(set(pages), {"Cross-Site Request Forgery Prevention Cheat Sheet", "Zebra Widget Hardening Cheat Sheet"})
        page = pages["Cross-Site Request Forgery Prevention Cheat Sheet"]
        self.assertEqual(page.url, "https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html")
        self.assertEqual(page.dated, fixtures.COMMIT_DAY)
        self.assertIn("```html\n<input", self.text(page))

    def test_the_top_ten_keeps_the_english_pages(self):
        (title, page), = self.pages("top-ten").items()
        self.assertEqual(title, "A01:2025 Broken Access Control")
        self.assertEqual(page.url, "https://owasp.org/Top10/2025/A01_2025-Broken_Access_Control/")

    def test_attack_techniques_with_their_mitigations_and_without_revoked_ones(self):
        pages = self.pages("attack")
        self.assertEqual(set(pages), {"T1059: Command and Scripting Interpreter", "T1059.001: PowerShell", "M1038: Execution Prevention"})
        page = pages["T1059: Command and Scripting Interpreter"]
        self.assertEqual((page.dated, page.url), ("2025-10-24", "https://attack.mitre.org/techniques/T1059"))
        self.assertIn("Adversaries may abuse command interpreters. See PowerShell.", self.text(page))
        self.assertIn("- M1038 Execution Prevention: Use application control.", self.text(page))
        self.assertIn("Platforms: Linux, Windows", self.text(page))

    def test_a_revoked_or_deprecated_mitigation_is_not_advised(self):
        for mark in ("revoked", "x_mitre_deprecated"):
            with self.subTest(mark=mark):
                bundle = {**fixtures.ATTACK, "objects": [{**item, mark: True} if item["type"] == "course-of-action" else item
                                                         for item in fixtures.ATTACK["objects"]]}
                pages = self.pages("attack", json.dumps(bundle).encode())
                self.assertNotIn("M1038: Execution Prevention", pages)
                self.assertNotIn("Execution Prevention", self.text(pages["T1059: Command and Scripting Interpreter"]))

    def test_only_real_files_of_an_archive_are_read(self):
        name = "CheatSheetSeries-master/cheatsheets/Linked_Cheat_Sheet.md"
        for kind in (tarfile.DIRTYPE, tarfile.FIFOTYPE, tarfile.SYMTYPE):
            with self.subTest(kind=kind):
                packed = io.BytesIO(gzip.decompress(fixtures.CONTENTS["cheat-sheets"]))
                with tarfile.open(fileobj=packed, mode="a") as tar:
                    member = tarfile.TarInfo(name)
                    member.type, member.linkname = kind, "Zebra_Widget_Hardening_Cheat_Sheet.md"
                    tar.addfile(member)
                urls = [page.url for page in self.pages("cheat-sheets", gzip.compress(packed.getvalue())).values()]
                self.assertEqual(len(urls), 2)
                self.assertNotIn("Linked", " ".join(urls))

    def test_the_weakness_list(self):
        (title, page), = self.pages("cwe").items()
        self.assertTrue(title.startswith("CWE-79: Improper Neutralization"))
        self.assertEqual((page.dated, page.url), ("2025-09-09", "https://cwe.mitre.org/data/definitions/79.html"))
        for words in ("Cross-site scripting (XSS)", "- Confidentiality: Read Application Data. Cookies can be read.",
                      "- Implementation: Encode the output."):
            self.assertIn(words, self.text(page))

    def test_the_cve_feed(self):
        for read_chars in (security_pages.READ_CHARS, 400):
            with self.subTest(read_chars=read_chars), unittest.mock.patch.object(security_pages, "READ_CHARS", read_chars):
                pages = self.pages("nvd")
                self.assertEqual(set(pages), {"CVE-2024-3094", "CVE-2024-30941"})
                text = self.text(pages["CVE-2024-3094"])
                self.assertEqual(pages["CVE-2024-3094"].dated, "2025-11-21")
                for words in (fixtures.XZ_WORDS, "Severity: CRITICAL 10.0 (CVSS 3.1", "Weaknesses: CWE-506", "https://example.org/advisory"):
                    self.assertIn(words, text)
                self.assertNotIn("nada", text)

    def test_the_known_exploited_catalogue(self):
        (title, page), = self.pages("kev").items()
        self.assertEqual((title, page.dated), ("CVE-2024-3094", "2024-04-02"))
        self.assertIn("known to be exploited, added 2024-04-02: xz Malicious Code (Tukaani xz).", self.text(page))
        self.assertIn("Required action: Go back to a safe version.", self.text(page))

    def test_a_file_that_is_not_what_it_should_be_is_an_error(self):
        entity = fixtures.CWE.replace("<Weakness_Catalog", '<!DOCTYPE x [<!ENTITY a "b">]><Weakness_Catalog', 1)
        whole = fixtures.CONTENTS["nvd"]
        endless = gzip.compress(gzip.decompress(whole)[:-40])
        cases = [(kind, content) for kind in fixtures.CONTENTS for content in (b"", b"<html>Not found</html>", b"{}")]
        cases += [("nvd", whole[:-20]), ("nvd", endless), ("nvd", fixtures.nvd_feed(fixtures.FEED_ITEMS, "OTHER")),
                  ("nvd", fixtures.nvd_feed([])), ("nvd", fixtures.nvd_feed([{"cve": {"id": "CVE-2024-1"}}])),
                  ("cwe", fixtures.zip_of({"a.xml": entity})), ("cwe", fixtures.zip_of({"a.xml": fixtures.CWE, "b.xml": fixtures.CWE})),
                  ("attack", b'{"type": "bundle", "objects": []}'), ("cheat-sheets", fixtures.tar_of({"x/readme.md": "# No"}))]
        for number, (kind, content) in enumerate(cases):
            with self.subTest(kind=kind, number=number):
                file = self.root / "downloaded"
                file.write_bytes(content)
                with self.assertRaises((ValueError, OSError)):
                    security_pages.refuse_unreadable(kind, file)

    def test_a_file_that_unpacks_too_large_is_refused(self):
        for kind, limit in (("nvd", "MOST_UNPACKED_BYTES"), ("cwe", "MOST_XML_BYTES"), ("attack", "MOST_UNPACKED_BYTES"),
                            ("kev", "MOST_XML_BYTES"), ("cheat-sheets", "MOST_PAGE_BYTES"), ("top-ten", "MOST_PAGE_BYTES")):
            with self.subTest(kind=kind), unittest.mock.patch.object(security_pages, limit, 60), self.assertRaises(ValueError):
                self.pages(kind)


class Searching(Folder):
    def setUp(self):
        super().setUp()
        fixtures.write_raw(self.root / "raw", ONE_OF_EACH, security_pages.FILE_NAMES, FETCHED)
        go = self.root / "raw" / "go"
        go.mkdir()
        for name, value in (("db", {"csrf": "<h1>Package csrf</h1><p>How a CSRF attack work is stopped in Go.</p>"}), ("index", {"entries": []})):
            with gzip.open(go / f"{name}.json.gz", "wt") as opened:
                json.dump(value, opened)
        self.database = self.root / "docs.db"
        self.all_sources = (GO, *ONE_OF_EACH)
        self.counts = build.build(list(self.all_sources), self.root / "raw", self.database)
        self.enterContext(unittest.mock.patch.object(search, "SOURCES", self.all_sources))

    def found(self, question):
        return [hit.page for hit in search.security_search(self.database, question)]

    def test_every_source_is_indexed_with_its_licence_and_dates(self):
        self.assertTrue(all(self.counts.values()))
        licences = {row["key"]: row["licence"] for row in search.library_summary(self.database)}
        for key, words in (("owasp-cheat-sheets", "CC BY-SA 4.0"), ("owasp-top-ten", "CC BY-SA 4.0"), ("mitre-attack", "The MITRE Corporation"),
                           ("mitre-cwe", "The MITRE Corporation"), ("nvd-2024", "Public domain"), ("cisa-kev", "Public domain")):
            self.assertIn(words, licences[key])
        hit = search.security_search(self.database, "CWE-79")[0]
        section = search.read(self.database, hit.id)
        self.assertEqual((section["name"], section["dated"], section["fetched"]), ("MITRE CWE", "2025-09-09", FETCHED))

    def test_an_entry_is_found_by_its_exact_number(self):
        for question, pages in (("what is CVE-2024-3094?", ["CVE-2024-3094"] * 2), ("explain cve-2024-30941", ["CVE-2024-30941"]),
                                ("What does MITRE ATT&CK technique T1059 mean?", ["T1059: Command and Scripting Interpreter"]),
                                ("what is T1059.001", ["T1059.001: PowerShell"])):
            with self.subTest(question=question):
                self.assertEqual(self.found(question), pages)
        self.assertEqual({hit.source for hit in search.security_search(self.database, "CVE-2024-3094")}, {"nvd-2024", "cisa-kev"})

    def test_an_unknown_number_finds_nothing_instead_of_a_near_one(self):
        for question in ("what is CVE-2024-309?", "what is CVE-2024-99999, the xz malicious code?", "what is CWE-7", "what is T1086"):
            with self.subTest(question=question):
                self.assertEqual(self.found(question), [])

    def test_a_question_in_words_finds_the_cheat_sheet(self):
        self.assertEqual(self.found(CSRF_QUESTION)[0], "Cross-Site Request Forgery Prevention Cheat Sheet")
        self.assertEqual(self.found("what is it?"), [])

    def test_coding_questions_never_read_the_security_entries(self):
        for question in (CSRF_QUESTION, "xz malicious code", "python powershell commands", "CVE-2024-3094"):
            with self.subTest(question=question):
                self.assertFalse([hit for hit in search.search(self.database, question, 10) if hit.family == sources.SECURITY])
        self.assertFalse([hit for hit in search.security_search(self.database, CSRF_QUESTION) if hit.family != sources.SECURITY])

    def test_the_service_answers_with_the_state_of_its_sources(self):
        answer = server.search_answer(self.database, {"q": ["what is CVE-2024-3094"], "topic": ["security"]})
        self.assertEqual({hit["source"] for hit in answer["results"]}, {"nvd-2024", "cisa-kev"})
        self.assertEqual({source["key"] for source in answer["sources"]}, {source.key for source in ONE_OF_EACH})
        self.assertEqual({source["fetched"] for source in answer["sources"]}, {FETCHED})
        section = server.read_answer(self.database, {"id": [str(answer["results"][0]["id"])]})
        self.assertTrue(section["dated"] and section["fetched"] and section["licence"])

    def test_an_index_from_before_the_security_sources_still_answers(self):
        with sqlite3.connect(self.database) as connection:
            connection.execute("DELETE FROM sources WHERE family = 'security'")
            connection.execute("ALTER TABLE sections DROP COLUMN dated")
        self.assertEqual(server.search_answer(self.database, {"q": [CSRF_QUESTION], "topic": ["security"]}),
                         {"query": CSRF_QUESTION, "results": [], "sources": []})
        hit = search.search(self.database, "Go csrf package", 1)[0]
        self.assertEqual(search.read(self.database, hit.id)["dated"], "")


class CheckTimes(Folder):
    checked = "2026-12-22T04:30:00Z"

    def setUp(self):
        super().setUp()
        self.source, self.database = BY_KIND["kev"], self.root / "docs.db"
        fixtures.write_raw(self.root / "raw", [self.source], security_pages.FILE_NAMES, FETCHED)
        self.enterContext(unittest.mock.patch.object(refresh, "by_key", return_value=[self.source]))
        build.build([self.source], self.root / "raw", self.database)

    def refresh_unchanged(self):
        def fetch_all(sources, raw):
            fetch.write_meta(raw / self.source.key, {"fetched": FETCHED, "checked": self.checked})
            return {self.source.key: "unchanged"}
        with unittest.mock.patch.object(refresh, "fetch_all", fetch_all), unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as printed:
            self.assertEqual(refresh.main(["--root", str(self.root), "--reserve-gb", "0"]), 0)
        self.assertIn("index kept", printed.getvalue())

    def times(self):
        listed, = server.search_answer(self.database, {"q": ["CVE-2024-3094"], "topic": ["security"]})["sources"]
        section = server.read_answer(self.database, {"id": ["1"]})
        self.assertEqual((listed["fetched"], listed["checked"]), (section["fetched"], section["checked"]))
        return section["fetched"], section["checked"]

    def test_a_refresh_that_finds_nothing_new_records_when_it_looked(self):
        self.assertEqual(self.times(), (FETCHED, FETCHED))
        self.refresh_unchanged()
        self.assertEqual(self.times(), (FETCHED, self.checked))

    def test_a_source_without_a_check_time_counts_as_checked_when_it_was_fetched(self):
        with contextlib.closing(sqlite3.connect(self.database)) as connection:
            connection.execute("UPDATE sources SET checked = ''")
            connection.commit()
        self.assertEqual(self.times(), (FETCHED, FETCHED))

    def test_an_index_from_before_the_check_time_answers_and_gets_it_at_the_next_refresh(self):
        with contextlib.closing(sqlite3.connect(self.database)) as connection:
            connection.execute("ALTER TABLE sources DROP COLUMN checked")
            connection.commit()
        self.assertEqual(self.times(), (FETCHED, FETCHED))
        self.refresh_unchanged()
        self.assertEqual(self.times(), (FETCHED, self.checked))


class Origin(BaseHTTPRequestHandler):
    body = b""
    etag = '"v1"'
    cut_after = None
    ranges_given = None
    range_answer = None
    seen = []

    def do_GET(self):
        Origin.seen.append(dict(self.headers))
        if self.headers.get("If-None-Match") == Origin.etag:
            self.send_response(304)
            self.end_headers()
            return
        if Origin.range_answer and self.headers.get("Range"):
            status, headers = Origin.range_answer
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            return
        start = 0
        if Origin.ranges_given and self.headers.get("Range") and self.headers.get("If-Range") == Origin.etag:
            start = int(self.headers["Range"].removeprefix("bytes=").rstrip("-"))
        self.send_response(206 if start else 200)
        self.send_header("ETag", Origin.etag)
        self.send_header("Content-Length", str(len(Origin.body) - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(Origin.body) - 1}/{len(Origin.body)}")
        self.end_headers()
        self.wfile.write(Origin.body[start:Origin.cut_after])

    def log_message(self, format, *args):
        pass


class Downloads(Folder):
    def setUp(self):
        super().setUp()
        http = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        Origin.body, Origin.etag, Origin.cut_after, Origin.ranges_given, Origin.seen = fixtures.CONTENTS["kev"], '"v1"', None, True, []
        Origin.range_answer = None
        self.asked = []

        def open_here(request):
            official.refuse_elsewhere(request.full_url)
            self.asked.append(request.full_url)
            return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{http.server_address[1]}/", headers=dict(request.header_items())))

        self.enterContext(unittest.mock.patch.object(official, "open_official", open_here))
        self.source = BY_KIND["kev"]
        self.kept = self.root / self.source.key / security_pages.FILE_NAMES["kev"]

    def fetch(self):
        return fetch.fetch_source(self.source, self.root, None)

    def refused(self, words):
        with self.assertRaises(fetch.FetchError) as raised:
            self.fetch()
        self.assertIn(words, str(raised.exception))

    def leftovers(self):
        return sorted(path.name for path in (self.root / fetch.UNFINISHED_FOLDER).glob("*"))

    def test_a_file_is_checked_kept_and_not_downloaded_twice(self):
        self.assertTrue(self.fetch())
        self.assertEqual(self.kept.read_bytes(), Origin.body)
        meta = fetch.read_meta(self.kept.parent)
        self.assertEqual(meta["checked"], meta["fetched"])
        fetch.write_meta(self.kept.parent, {**meta, "fetched": "2026-01-01T00:00:00Z", "checked": "2026-01-01T00:00:00Z"})
        self.assertFalse(self.fetch())
        kept = fetch.read_meta(self.kept.parent)
        self.assertEqual(kept["fetched"], "2026-01-01T00:00:00Z")
        self.assertGreater(kept["checked"], "2026-01-01T00:00:00Z")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.asked, [self.source.location] * 2)

    def test_a_download_that_was_cut_off_carries_on_where_it_stopped(self):
        Origin.cut_after = 100
        self.refused("carries on from there next time")
        self.assertFalse(self.kept.parent.exists())
        Origin.cut_after = None
        self.assertTrue(self.fetch())
        self.assertEqual(Origin.seen[-1]["Range"], "bytes=100-")
        self.assertEqual((self.kept.read_bytes(), self.leftovers()), (Origin.body, []))

    def test_a_cut_off_download_starts_again_when_the_file_changed(self):
        Origin.cut_after = 100
        self.refused("carries on from there next time")
        Origin.cut_after, Origin.etag = None, '"v2"'
        self.assertTrue(self.fetch())
        self.assertEqual(self.kept.read_bytes(), Origin.body)

    def cut_off(self):
        Origin.cut_after = 100
        self.refused("carries on from there next time")
        Origin.cut_after = None

    def test_the_rest_is_asked_for_only_of_the_same_version(self):
        self.cut_off()
        self.assertTrue(self.fetch())
        self.assertEqual((Origin.seen[-1]["Range"], Origin.seen[-1]["If-Range"]), ("bytes=100-", '"v1"'))

    def test_the_rest_is_not_added_to_a_file_from_another_address(self):
        self.cut_off()
        self.source = self.source._replace(location=self.source.location + "?v=2")
        self.assertTrue(self.fetch())
        self.assertNotIn("Range", Origin.seen[-1])
        self.assertEqual(self.kept.read_bytes(), Origin.body)

    def test_another_part_than_asked_for_is_refused_and_it_starts_again(self):
        self.cut_off()
        Origin.range_answer = (206, {"ETag": '"v1"', "Content-Range": f"bytes 50-{len(Origin.body) - 1}/{len(Origin.body)}", "Content-Length": "0"})
        self.refused("sent a different part of the file")
        self.assertEqual(self.leftovers(), [])
        self.assertTrue(self.fetch())
        self.assertNotIn("Range", Origin.seen[-1])
        self.assertEqual(self.kept.read_bytes(), Origin.body)

    def test_a_refused_range_starts_the_download_again_at_once(self):
        self.cut_off()
        Origin.range_answer = (416, {"Content-Length": "0"})
        self.assertTrue(self.fetch())
        self.assertEqual(["Range" in headers for headers in Origin.seen], [False, True, False])
        self.assertEqual((self.kept.read_bytes(), self.leftovers()), (Origin.body, []))

    def test_a_file_over_its_size_limit_is_refused(self):
        with unittest.mock.patch.dict(official.MOST_BYTES, {"kev": 50}):
            self.refused(f"is {len(Origin.body)} bytes, over the limit of 50")
            with unittest.mock.patch.object(official, "declared_size", return_value=None):
                self.refused("over the limit of 50")
        self.assertEqual((self.leftovers(), self.kept.exists()), ([], False))

    def test_a_file_in_another_format_is_refused_and_the_old_one_stays(self):
        self.fetch()
        good, Origin.body, Origin.etag = Origin.body, b"<html>Down for maintenance</html>", '"v2"'
        self.refused("isn't in the expected format")
        self.assertEqual((self.kept.read_bytes(), self.leftovers()), (good, []))

    def test_a_source_that_never_arrived_is_left_out_and_does_not_block_the_index(self):
        Origin.body = b"no"
        with self.assertLogs("doclib", "ERROR"):
            self.assertIn("failed", fetch.fetch_all([self.source], self.root)[self.source.key])
        self.assertEqual(build.build([self.source], self.root, self.root / "docs.db"), {})

    def test_every_kind_has_a_limit_a_parser_and_a_licence(self):
        for table in (official.MOST_BYTES, security_pages.PARSERS, security_pages.FILE_NAMES, sources.SECURITY_LICENCES):
            self.assertEqual(set(table), {source.kind for source in SECURITY})


class OfficialPlacesOnly(unittest.TestCase):
    def test_every_source_comes_from_an_official_place(self):
        for source in SECURITY:
            self.assertTrue(official.is_official(source.location), source.location)

    def test_other_addresses_are_refused(self):
        for url in ("http://nvd.nist.gov/feeds/json/cve/x", "https://nvd.nist.gov.evil.example/feeds/json/cve/x",
                    "https://nvd.nist.gov@evil.example/feeds/json/cve/x", "https://evil.example/feeds/json/cve/x",
                    "https://user@nvd.nist.gov/feeds/json/cve/x", "https://nvd.nist.gov:8443/feeds/json/cve/x",
                    "https://codeload.github.com/someone/CheatSheetSeries/tar.gz/x", "https://nvd.nist.gov/other/x",
                    "https://codeload.github.com/OWASP/Top10/../../someone/x", "https://codeload.github.com/OWASP/Top10/%2e%2e/%2e%2e/x",
                    "https://nvd.nist.gov:port/feeds/json/cve/x", "file:///etc/passwd", ""):
            with self.subTest(url=url):
                self.assertFalse(official.is_official(url))
                with unittest.mock.patch.object(urllib.request, "build_opener") as opener, self.assertRaises(official.FetchError):
                    official.download_official(url, Path("/nonexistent"), 10, {})
                opener.assert_not_called()

    def test_a_redirect_to_another_place_is_refused(self):
        redirects = official.OfficialRedirects()
        request = urllib.request.Request(BY_KIND["kev"].location)
        with self.assertRaises(official.FetchError):
            redirects.redirect_request(request, None, 302, "Found", {}, "https://evil.example/feed.json")
        moved = redirects.redirect_request(request, None, 302, "Found", {}, BY_KIND["kev"].location + "?v=2")
        self.assertEqual(urllib.parse.urlsplit(moved.full_url).hostname, "www.cisa.gov")

    def test_the_kept_cve_years_end_with_this_one(self):
        self.assertEqual([source.key for source in SECURITY if source.kind == "nvd"], [f"nvd-{year}" for year in range(2020, 2025)])


if __name__ == "__main__":
    unittest.main()
