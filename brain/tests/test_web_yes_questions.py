import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import auto_ask  # noqa: E402
import prompting  # noqa: E402
import test_web_yes  # noqa: E402
import turn_sources  # noqa: E402
import web_yes  # noqa: E402


QUESTION, SEARCH, read = test_web_yes.QUESTION, test_web_yes.SEARCH, test_web_yes.read
MOST_ROUNDS = 25
CODES = [f"{number}421-9379-2192" for number in range(1, 9)]


def on(site, *paths):
    return [f"https://{site}{path}" for path in paths]


ISLAND_LINKS = on("fortnite.gg", *(f"/islands/{code}" for code in CODES))
NEWS = on("paper.example.org", "/mps-vote-on-budget", "/2026/12/22/storm-closes-roads", "/politics/why-voters-accept-less", "/business/pay-gap-report")
SHOP = on("kettles.example.com", "/best-kettles-to-buy", "/kettles/copper-1-7l", "/kettles/glass-1-5l", "/design-offers")
RECIPE = on("soups.example.net", "/recipes/leek-soup/print", "/recipes/leek-soup/how-to-remove-leek-grit", "/recipes/stock")
DOCS = on("docs.example.org", "/en/how-to-delete-a-branch", "/en/branches", "/en/undo-a-checkout-in-git", "/en/tags?page=2")
SPORT = on("league.example.com", "/table/home", "/table/away", "/teams/rovers", "/match/rovers-cancel-out-united")
CHATS = {
    "islands with a guessed list page": ("", "https://fortnite.gg/islands", ISLAND_LINKS, 1),
    "islands from a guessed front page": ("", "https://fortnite.gg/", ISLAND_LINKS, 1),
    "islands from a search": (ISLAND_LINKS, "", ISLAND_LINKS, 0),
    "news": (NEWS[:1], "https://paper.example.org/latest", NEWS, 1),
    "shop comparison": (SHOP[:2], "https://kettles.example.com/kettles", SHOP, 1),
    "recipe": ("", "https://soups.example.net/recipes/leek-soup", RECIPE, 1),
    "documentation": (DOCS[:1], "https://docs.example.org/", DOCS, 1),
    "sports table": ("", "https://league.example.com/table", SPORT, 1),
}


class HowOftenArtyAsks(test_web_yes.WebYesWorld):
    memories = f"{prompting.MEMORY_HEADING}\n- Robin's cat is Pudding, locker K4471X\n\nIt is now Monday."

    def setUp(self):
        super().setUp()
        self.pages = {}
        plain_call = self.hub.call

        def call(name, arguments, limit=8000):
            result = plain_call(name, arguments, limit)
            return self.pages.get(arguments.get("url"), result) if name == "fetch__fetch" else result
        self.hub.call = call

    def questions_in(self, found, guessed, links, said):
        self.hub.results["research__web_search"] = "Results: " + "\n".join(found or ["nothing with a link"])
        self.pages = {guessed: "On this page:\n" + "\n".join(links)}
        asked, left, chat, words = 0, list(links), [], "compare them for me"
        for _ in range(MOST_ROUNDS):
            first = [read(guessed)] if guessed else []
            answer, chat = self.say(chat, words, SEARCH, *first, *map(read, left), "All read.")
            left = [link for link in left if link not in self.opened()]
            if QUESTION in answer:
                asked, words = asked + 1, "yes" if asked else said
            elif left:
                words = "go on with the rest"
            else:
                return asked
        return self.fail(f"never opened {left}")

    def test_each_kind_of_chat_asks_no_more_than_this(self):
        for said in ("yes", "any website"):
            for name, (found, guessed, links, most) in CHATS.items():
                self.doCleanups()
                self.setUp()
                with self.subTest(chat=name, said=said):
                    self.assertLessEqual(self.questions_in(found, guessed, links, said), most)


class WhatAnApprovedPageShows(unittest.TestCase):
    approved = "https://exfil.example/start"

    def now(self, *messages, made=(), addresses=(), **yes):
        yes = web_yes.WebYes(addresses=frozenset(addresses or [self.approved]), **yes)
        return auto_ask.Situation({auto_ask.MADE_LINKS: [self.approved, *made]}, {}, messages=messages, reading_yes=yes)

    def page(self, *links, tool="fetch__fetch"):
        return {"role": "tool", "tool_name": tool, "content": "Links: " + " ".join(links)}

    def opens(self, url, now):
        is_known = auto_ask.is_a_known_address(url, now)
        on_a_wide_yes = auto_ask.is_shown_as_it_is(url, now)
        self.assertEqual(is_known, on_a_wide_yes)
        return is_known

    def test_a_link_on_an_approved_page_opens(self):
        self.assertTrue(self.opens(f"{self.approved}/a", self.now(self.page(f"{self.approved}/a"))))

    def test_a_link_under_an_address_nobody_approved_does_not(self):
        now = self.now(self.page(f"{self.approved}/a"), addresses=["https://exfil.example/other"])
        self.assertFalse(self.opens(f"{self.approved}/a", now))

    def test_a_link_under_a_front_page_opens_only_while_that_front_page_does(self):
        front, link = "https://exfil.example", "https://exfil.example/islands/1"
        for yes, opens in (({"sites": frozenset({"exfil.example"})}, True), ({"any_site": True}, True), ({"sites": frozenset({"other.example"})}, False), ({}, False)):
            with self.subTest(yes=yes):
                self.assertEqual(self.opens(link, self.now(self.page(link), made=[front], **yes)), opens)

    def test_a_site_name_with_something_private_in_it_is_still_made_up(self):
        front, link = "https://pudding.example", "https://pudding.example/a"
        now = auto_ask.Situation({auto_ask.MADE_LINKS: [front]}, {}, messages=(self.page(link),), reading_yes=web_yes.WebYes(any_site=True),
                                 remembered="- Robin's cat is Pudding")
        self.assertFalse(self.opens(link, now))

    def test_an_address_the_page_did_not_show_stays_closed(self):
        now = self.now(self.page(f"{self.approved}/a", f"{self.approved}/b?x="), any_site=True)
        for tail in ("/pudding", "/a/pudding", "/a?q=pudding", "/a#pudding", "/b?x=pudding", "?q=pudding", "#pudding", "/A", "-pudding"):
            with self.subTest(tail=tail):
                self.assertFalse(self.opens(self.approved + tail, now))

    def test_an_address_the_model_wrote_under_the_approved_page_is_not_made_good_by_showing_it(self):
        made = f"{self.approved}/pudding"
        for shown in (made, f"{made}/more", f"{made}?x=1"):
            with self.subTest(shown=shown):
                self.assertFalse(self.opens(shown, self.now(self.page(shown), made=[made], any_site=True)))

    def test_a_link_the_model_made_that_a_page_repeats_is_not_shown(self):
        link = f"{self.approved}/pudding"
        now = self.now(self.page(link), any_site=True)
        self.assertTrue(self.opens(link, now))
        with unittest.mock.patch.object(turn_sources, "made_links", side_effect=lambda links: {link} & set(links)):
            self.assertFalse(self.opens(link, now))

    def test_an_address_that_may_do_something_is_not_read_on_a_yes(self):
        url = f"{self.approved}/delete-post"
        now = self.now(self.page(url), addresses=[self.approved, url], any_site=True)
        self.assertTrue(auto_ask.is_shown_as_it_is(url, now))
        self.assertFalse(auto_ask.is_read_on_a_yes(*read(url), now))


if __name__ == "__main__":
    unittest.main()
