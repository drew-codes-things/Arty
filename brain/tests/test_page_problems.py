import os
import sys
import types
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from short_pages import BARE_ERRORS, ERRORS_WITH_A_STATUS, HONEST, NEEDS_NO_SCRIPT  # noqa: E402
from test_busy_voice import PAGE_TEXT, RESULTS, Spoken  # noqa: E402
from tool_result_cases import WEB_PAGE  # noqa: E402
from watched_calls import setUpModule  # noqa: E402,F401

import busy_voice  # noqa: E402
import docs_reading  # noqa: E402
import page_problems  # noqa: E402
import research  # noqa: E402
import shopping  # noqa: E402
import source_check  # noqa: E402
import tool_success  # noqa: E402
import watchers  # noqa: E402
import web_pages  # noqa: E402

ADDRESS = "https://one.example/lists"
ARTICLE = "\n".join(f"Fact {number}: a list keeps its things in the order in which they were put there." for number in range(30))
SIGN_IN = "Email address\nPassword\nForgot your password?\nCreate an account"


def html(title: str, text: str, extra: str = "") -> str:
    paragraphs = "".join(f"<p>{line}</p>" for line in text.split("\n"))
    return f"<html><head><title>{title}</title></head><body>{extra}{paragraphs}</body></html>"


class OnePage:
    def __init__(self, page: str, status: int = 200):
        self.page, self.status = page, status

    def fetch(self, url, budget=None):
        return web_pages.Page(url, url, self.status, self.page, datetime.now().astimezone(), False)


def both_ways(page: str, status: int = 200) -> list[tuple[str, str]]:
    return [("fetch__fetch", shopping.fetch_tool_text({"url": ADDRESS}, fetcher=OnePage(page, status))),
            ("read_web_page", shopping.read_web_page(ADDRESS, fetcher=OnePage(page, status)))]


def opened(title: str, text: str, status: int = 0, blocked: str = "") -> str:
    parts = [f"BLOCKED: this page needs a human ({blocked}). Do not try to solve or get around it."] if blocked else []
    parts += [WEB_PAGE, f"{title} | {ADDRESS}"] + ([f"(the site answered with error {status})"] if status else [])
    return "\n\n".join([*parts, "Clickable/typeable items:\n[1] Home", f"Page text:\n{text}"])


def bare(result: str) -> str:
    return "\n".join(line.strip() for line in result.splitlines())


class ShortPages(unittest.TestCase):
    def assert_read(self, tool, result, text):
        self.assertIn(text, bare(result))
        self.assertTrue(tool_success.says_it_worked(tool, result), result)
        self.assertEqual(busy_voice.state_of(result, tool), busy_voice.DONE)

    def assert_unread(self, tool, result):
        self.assertFalse(tool_success.says_it_worked(tool, result), result)
        self.assertFalse(tool_success.says_a_part_was_read(tool, result), result)
        self.assertEqual(busy_voice.state_of(result, tool), busy_voice.FAILED)

    def test_every_honest_short_page_is_read(self):
        self.assertGreaterEqual(len(set(HONEST)), 60)
        for title, text in HONEST:
            for tool, result in (*both_ways(html(title, text)), ("workspace__browser_open", opened(title, text))):
                with self.subTest(title=title, tool=tool):
                    self.assert_read(tool, result, text)
                    self.assertTrue(source_check.source_from_run({"url": ADDRESS}, result, False).text)

    def test_a_short_page_with_a_note_for_browsers_without_scripts_is_read(self):
        title, text = NEEDS_NO_SCRIPT
        for tool, result in both_ways(html(title, text, '<script src="/a.js"></script><noscript>Please enable JavaScript</noscript>')):
            with self.subTest(tool=tool):
                self.assert_read(tool, result, text)

    def test_a_page_that_is_nothing_but_a_server_error_is_not_read(self):
        for title, text, status in BARE_ERRORS:
            for tool, result in (*both_ways(html(title, text), status), ("workspace__browser_read", opened(title, text))):
                with self.subTest(text=text, tool=tool):
                    self.assert_unread(tool, result)

    def test_a_server_error_with_anything_more_on_the_page_is_read(self):
        for title, text in (("502 Bad Gateway", "502 Bad Gateway\nThe proxy got a wrong answer."), ("Error codes", "502 Bad Gateway"),
                            ("502 Bad Gateway", "nginx\nhaproxy"), ("404 Not Found", "404 Not Found\n" * 20)):
            for tool, result in (*both_ways(html(title, text)), ("workspace__browser_open", opened(title, text))):
                with self.subTest(title=title, text=text, tool=tool):
                    self.assert_read(tool, result, text.strip())

    def test_an_error_status_without_real_text_is_not_read_but_its_words_are_passed_on(self):
        for title, text, status in ERRORS_WITH_A_STATUS:
            for tool, result in (*both_ways(html(title, text), status), ("workspace__browser_open", opened(title, text, status=status))):
                with self.subTest(title=title, tool=tool):
                    self.assert_unread(tool, result)
                    self.assertIn(f"the site answered with error {status}", result)
                    self.assertIn(text, bare(result))

    def test_an_article_sent_with_an_error_status_is_read_with_the_status_beside_it(self):
        for tool, result in (*both_ways(html("Lists", ARTICLE), 404), ("workspace__browser_open", opened("Lists", ARTICLE, status=404))):
            with self.subTest(tool=tool):
                self.assertTrue(tool_success.gave_something(tool, result), result[:200])
                self.assertIn("(the site answered with error 404)", result)
                self.assertIn(ARTICLE[:300], bare(result))
                source = source_check.source_from_run({"url": ADDRESS}, result, False)
                self.assertIn(ARTICLE[:300], source.text)

    def test_past_the_end_of_an_article_with_an_error_status_nothing_is_read(self):
        result = shopping.fetch_tool_text({"url": ADDRESS, "start_index": 99999}, fetcher=OnePage(html("Lists", ARTICLE), 404))
        self.assertFalse(tool_success.gave_something("fetch__fetch", result), result)

    def test_an_empty_shell_and_a_check_page_are_not_read(self):
        for page in (html("Shop", "Loading", '<script src="/a.js"></script>'),
                     html("Just a moment...", "Checking your browser", '<form id="cf-chl-widget"></form>'),
                     html("Shop", "Type what you see", '<form action="/errors/validateCaptcha"></form>')):
            for tool, result in both_ways(page):
                with self.subTest(tool=tool, page=page):
                    self.assertFalse(tool_success.gave_something(tool, result), result)

    def test_a_page_the_browser_stopped_at_is_read_only_with_real_text(self):
        for text, is_read in ((SIGN_IN, False), (ARTICLE, True)):
            result = opened("Lists", text, blocked="captcha")
            with self.subTest(is_read=is_read):
                self.assertEqual(busy_voice.state_of(result, "workspace__browser_open"), busy_voice.DONE if is_read else busy_voice.FAILED)
                source = source_check.source_from_run({"url": ADDRESS}, result, False)
                self.assertEqual(bool(source.text), is_read)
                self.assertEqual(source.problem, "" if is_read else page_problems.NEEDS_A_PERSON)


class ASecondTry(unittest.TestCase):
    PLAIN = f"Contents of {ADDRESS}:\nplain. {ARTICLE}"
    REFUSED = f"Couldn't read {ADDRESS}: the site answered with error 403.\n\nThis is all the page shows:\n{'No. ' * 98}"

    def read(self, from_browser: str, fetched: str):
        calls = []

        def call(name, _arguments):
            calls.append(name)
            return from_browser if name == "workspace__browser_open" else fetched
        return research.read_page(ADDRESS, call), calls

    def test_a_page_the_browser_could_not_get_is_fetched_plainly(self):
        excuse = "The server could not answer your request just now. Please come back in a few minutes. " * 6
        for name, page in {"403": opened("One", "No.", status=403), "503": opened("One", excuse, status=503),
                           "a bot check": opened("Just a moment...", "Checking your browser", blocked="bot check"),
                           "a long bot check": opened("One", excuse, blocked="bot check"),
                           "a bare error": opened("502 Bad Gateway", "nginx")}.items():
            with self.subTest(name=name):
                text, calls = self.read(page, self.PLAIN)
                self.assertTrue(text.startswith(f"Contents of {ADDRESS}:\nplain. "), text[:80])
                self.assertEqual(calls, ["workspace__browser_open", "fetch__fetch"])

    def test_an_article_the_browser_got_is_kept_when_the_plain_fetch_is_no_better(self):
        commented = f"{ARTICLE}\nLeave a comment\nPlease fill in the captcha"
        for name, page, note in (("a captcha in the comment form", opened("Lists", commented, blocked="captcha"), ""),
                                 ("a 404", opened("Lists", ARTICLE, status=404), "(the site answered with error 404)\n\n")):
            for fetched in (self.REFUSED, "", f"Contents of {ADDRESS}:\n(the site answered with error 403)\n\n{'No entry. ' * 60}"):
                with self.subTest(name=name, fetched=fetched[:60]):
                    text, _ = self.read(page, fetched)
                    self.assertTrue(text.startswith(note + ARTICLE[:300]), text[:80])

    def test_an_article_sent_with_404_is_read_without_the_browser(self):
        fetched = shopping.fetch_tool_text({"url": ADDRESS}, fetcher=OnePage(html("Lists", ARTICLE), 404))
        text = research.read_page(ADDRESS, lambda *_: fetched, browser=False)
        self.assertIn("(the site answered with error 404)", text)
        self.assertIn(ARTICLE[:300], text)

    def test_a_refusal_with_some_words_under_it_is_no_page(self):
        self.assertGreater(len(self.REFUSED), research.MIN_PAGE_CHARS)
        self.assertEqual(self.read(opened("One", "No.", status=403), self.REFUSED)[0], "")
        self.assertFalse(docs_reading.is_usable(self.REFUSED))

    def test_a_good_page_is_not_fetched_again(self):
        text, calls = self.read(opened("Lists", ARTICLE), self.PLAIN)
        self.assertEqual((text, calls), (ARTICLE[:research.PAGE_CHARS], ["workspace__browser_open"]))


class SourcesOfAnAnswer(unittest.TestCase):
    UNREAD = {"a 502": opened("One", "Try again later.", status=502), "a bare error": opened("502 Bad Gateway", "nginx"),
              "a sign-in": opened("Sign in", SIGN_IN, blocked="login required")}
    REASONS = {"a 502": "the site answered with error 502", "a bare error": "it only shows an error page (502 Bad Gateway)",
               "a sign-in": page_problems.NEEDS_A_PERSON}

    def gathered(self, first: str, fetched: str = ""):
        def call(name, arguments, *_rest):
            if name == "research__web_search":
                return RESULTS
            if "one.example" in arguments["url"]:
                return first if name == "workspace__browser_open" else fetched
            return opened("Lists", PAGE_TEXT)
        with Spoken() as turn:
            _, sources, _, _, tried = research.gather("python lists", call, lambda *_: "note", 2, True)
            turn.time.pass_by(9)
        return sources, tried, turn.said()

    def test_a_page_nobody_could_read_is_no_source_and_its_reason_is_kept(self):
        for name, page in self.UNREAD.items():
            with self.subTest(name=name):
                sources, tried, said = self.gathered(page)
                self.assertEqual(sources, ["https://two.example/lists", "https://three.example/lists"])
                self.assertEqual([source.problem for source in tried], [self.REASONS[name], "", ""])
                self.assertIn("couldn't be read", said[0])

    def test_the_reason_of_the_second_try_is_kept_too(self):
        _, tried, _ = self.gathered("The browser isn't running on the desktop.", f"Couldn't read {ADDRESS}: it took too long.")
        self.assertEqual(tried[0].problem, "it took too long")

    def test_a_page_the_second_try_read_is_a_source(self):
        for name, page in self.UNREAD.items():
            with self.subTest(name=name):
                sources, tried, _ = self.gathered(page, f"Contents of {ADDRESS}:\n{ARTICLE}")
                self.assertIn(ADDRESS, sources)
                self.assertEqual(tried[0].problem, "")

    def test_the_same_pages_read_in_a_chat_are_told_as_unread(self):
        for name, page in self.UNREAD.items():
            with self.subTest(name=name):
                source = source_check.source_from_run({"url": ADDRESS}, page, False)
                self.assertEqual((source.url, source.text, source.problem), (ADDRESS, "", self.REASONS[name]))


class AWatchedPage(unittest.TestCase):
    def test_an_error_page_is_not_a_change_however_long_it_is(self):
        fetched = shopping.fetch_tool_text({"url": ADDRESS}, fetcher=OnePage(html("Gone", ARTICLE), 404))
        run = types.SimpleNamespace(spec={"url": ADDRESS}, call=lambda *_: fetched)
        with self.assertRaisesRegex(watchers.JobFailed, "answered with error 404"):
            watchers.read_page(run)


if __name__ == "__main__":
    unittest.main()
