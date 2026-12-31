import json
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "brain" / "tests"))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

for folder in ("brain", "tests"):
    sys.path.insert(0, str(ROOT / folder))
import policy  # noqa: E402
import press_table  # noqa: E402
import site_browser  # noqa: E402
from press_table import ASKS, CLICK, GOES_AHEAD, SUBMIT  # noqa: E402
from real_page import RealPage  # noqa: E402
from test_browser_names import load_agent  # noqa: E402

agent = load_agent()
RULES = json.loads((ROOT / "brain" / "brain.json").read_text())["approval"]
RULES = {**RULES, "commit_words": [*RULES["commit_words"], press_table.OWNER_WORD]}
LISTED = {**RULES, "domains": ["shop.example.org"]}
WORDS = [*RULES["commit_words"], *RULES["money_words"]]


class TheTable(unittest.TestCase):
    def test_it_holds_at_least_a_hundred_different_presses(self):
        self.assertGreaterEqual(len(set(press_table.PRESSES)), 100)
        self.assertEqual(len(set(press_table.PRESSES)), len(press_table.PRESSES))


@unittest.skipUnless(site_browser.find_browser(), "needs a Chrome or Chromium")
class TheServersBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = cls.enterClassContext(site_browser.Browser({"index.html": b"<!doctype html><title>Shop</title><body></body>"}, 120))
        cls.browser.open("index.html")
        cls.browser.run(press_table.STAYS_ON_THE_PAGE)

    def on_it(self, script):
        return self.browser.run(f"({script.strip()})(document.getElementById('it'), {json.dumps(WORDS)})")

    def looked_at(self, press):
        self.browser.run(press_table.put_on_the_page(press))
        items = self.browser.run(f"({agent.LIST_ELEMENTS_JS.strip()})({json.dumps([agent.ELEMENT_LIMIT, WORDS])})")
        context = {}
        names, kinds = ({item["number"]: item[part] for item in items} for part in ("name", "kind"))
        policy.remember_tool_result(context, "workspace__browser_read", f"Shop | {press.url}")
        policy.remember_listing(context, json.dumps({"url": press.url, "names": names, "kinds": kinds}))
        return context, press.by_name or self.browser.run("document.getElementById('it').getAttribute('data-agent-id')")

    def reason(self, press, rules):
        context, target = self.looked_at(press)
        if press.action == SUBMIT:
            return policy.approval_reason("workspace__browser_type", {"target": target, "text": "hello", "submit": True}, context, rules)
        return policy.approval_reason("workspace__browser_click", {"target": target}, context, rules)

    def test_every_press_does_what_the_table_says(self):
        for press in press_table.PRESSES:
            with self.subTest(press_table.shown(press)):
                self.assertEqual(bool(self.reason(press, RULES)), press.outcome == ASKS)
                self.assertEqual(bool(self.reason(press, LISTED)), press.outcome == ASKS)

    def test_the_page_script_and_the_brain_find_the_same_acting_words(self):
        rules = agent.click_rules
        texts = [*sorted(rules.ACTING_WORDS), *rules.ACTING_PARTS, *(f"{word[0]} {' '.join(word[1:])}" for word in rules.COMMIT_WORDS),
                 "D\u0435l\u0435t\u0435", "\uff24elete", "De\u200blete", "Log this device out", "Log about", "Check out", "Sign\u2011out", "Read more", "Pay\u00eda", "BuyNow", "buynow", "BUYNow", "D\u0435leteIt", "YouTube", "iPhone", "\u8cb7\u3046", "How it knows", "snow", "\u01c5x",
                 "\u1d05\u1d07\u029f\u1d07\u1d1b\u1d07", "\u8a73\u7d30", "Stra\u00dfe", "frobnicate it", "no frobnicating", "", "1234", "book club", "ta bort"]
        seen = self.browser.run(f"((askingWords) => {{ {agent.NAMES_JS} return {json.dumps(texts)}.map(text => !!actIn(text)); }})({json.dumps([press_table.OWNER_WORD])})")
        self.assertEqual(dict(zip(texts, seen, strict=True)), {text: rules.tells_an_act(text, [press_table.OWNER_WORD]) for text in texts})

    def test_a_form_can_not_hide_what_is_around_it(self):
        inside = press_table.form(press_table.SEARCH_FIELD, "<input type=hidden name=parentElement><button>Search</button>")
        hidden = "".join(f"<input type=hidden name={name}>" for name in ("method", "getAttribute", "getAttributeNames", "attributes"))
        for around, outcome in ((inside, GOES_AHEAD), (press_table.form(press_table.SEARCH_FIELD, f"{hidden}<button>Search</button>", "method=post"), ASKS), (f"<div onclick='act()'>{inside}</div>", ASKS)):
            with self.subTest(around):
                self.assertEqual(bool(self.reason(press_table.Press(around, outcome, SUBMIT), RULES)), outcome == ASKS)

    def test_a_script_on_a_parent_makes_a_link_ask(self):
        around = press_table.Press(f"<p>{press_table.link('Read more')}</p>", ASKS)
        for script in ("0", *press_table.SCRIPTS_ON_A_PARENT):
            with self.subTest(script):
                self.browser.open("index.html")
                self.browser.run(f"{press_table.put_on_the_page(around)}; {script}")
                self.browser.run(f"({agent.MARK_SCRIPTS_JS})()")
                self.assertEqual("opens-a-page" in self.on_it("(el, askingWords) => {" + agent.NAMES_JS + "return pressKind(el); }"), script == "0")
        self.browser.open("index.html")
        self.browser.run(press_table.STAYS_ON_THE_PAGE)

    def links_that_ask(self, html, script):
        self.browser.open("index.html")
        self.browser.run(f"{press_table.put_on_the_page(press_table.Press(html, ASKS))}; {script}")
        self.browser.run(f"({agent.MARK_SCRIPTS_JS})()")
        items = self.browser.run(f"({agent.LIST_ELEMENTS_JS.strip()})({json.dumps([agent.ELEMENT_LIMIT, WORDS])})")
        found = [item for item in items if item["name"].startswith("Story")]
        self.assertEqual(len(found), 6)
        return sum(agent.click_rules.click_asks(item["name"], item["kind"], WORDS) for item in found)

    def test_a_script_on_the_root_of_the_page_does_not_make_its_links_ask(self):
        for name, (html, script) in press_table.PAGES_BUILT_BY_SCRIPTS.items():
            with self.subTest(name):
                self.assertEqual(self.links_that_ask(html, script), 0)
        for script in press_table.SCRIPTS_ON_THE_ROOT:
            with self.subTest(script):
                self.assertEqual(self.links_that_ask(press_table.SIX_LINKS, script), 0)
        self.browser.open("index.html")
        self.browser.run(press_table.STAYS_ON_THE_PAGE)

    def test_a_script_between_a_link_and_its_list_or_the_root_makes_it_ask(self):
        react = press_table.PAGES_BUILT_BY_SCRIPTS["React"][0]
        for html, scripts in ((react, press_table.SCRIPTS_BELOW_THE_ROOT), (press_table.LIST_OF_LINKS, press_table.IN_A_LIST)):
            for name, (asking, script) in scripts.items():
                with self.subTest(name):
                    self.assertEqual(self.links_that_ask(html, script), asking)
        self.browser.open("index.html")
        self.browser.run(press_table.STAYS_ON_THE_PAGE)

    def test_thousands_of_buttons_in_one_place_are_looked_at_quickly(self):
        looks = f"(() => {{ const look = {agent.NAMES_NOW_JS.strip()}; return Math.min(...[1, 2, 3].map(() => {{ const start = performance.now(); look([]); return performance.now() - start; }})); }})()"
        for name, html in press_table.MANY_BUTTONS.items():
            with self.subTest(name):
                self.browser.run(f"document.body.innerHTML = {json.dumps(html)}; document.body.offsetHeight")
                self.browser.run(f"({agent.LIST_ELEMENTS_JS.strip()})({json.dumps([agent.ELEMENT_LIMIT, WORDS])})")
                self.assertLess(self.browser.run(looks), press_table.MOST_MILLISECONDS)

    def test_reading_asks_as_little_as_when_it_was_reviewed(self):
        for name, html, count, asked in press_table.READING:
            with self.subTest(name):
                self.browser.open("index.html")
                self.browser.run(f"{press_table.put_on_the_page(press_table.Press(html, ASKS))}; {press_table.LISTENS_ON_ITS_BODY}")
                self.browser.run(f"({agent.MARK_SCRIPTS_JS})()")
                items = self.browser.run(f"({agent.LIST_ELEMENTS_JS.strip()})({json.dumps([agent.ELEMENT_LIMIT, WORDS])})")
                asks = [item["name"] for item in items if agent.click_rules.click_asks(item["name"], item["kind"], WORDS) and not agent.click_rules.is_field(item["kind"])]
                self.assertEqual(len(items), count)
                self.assertLessEqual(abs(len(asks) - asked), press_table.MOST_MORE, asks)
        self.browser.open("index.html")
        self.browser.run(press_table.STAYS_ON_THE_PAGE)

    def done_by_the_helper(self, press, listed_as=None, **beside):
        helper, page = agent.Browser(), RealPage(self.browser)
        helper.page, helper.block_own_apps = lambda: page, lambda: None
        action = "click" if press.action == CLICK else "type"
        more = {} if press.action == CLICK else {"text": "hello", "submit": True}
        self.browser.run(press_table.put_on_the_page(press))
        with unittest.mock.patch.object(agent, "own_app_hosts", return_value=frozenset()):
            helper.handle("read", {"asking_words": WORDS})
            target = self.browser.run("document.getElementById('it').getAttribute('data-agent-id')")
            if listed_as:
                helper.listed[target] = listed_as
            try:
                helper.handle(action, {"target": target, "asking_words": WORDS, **more, **beside})
            except ValueError as error:
                self.assertIn("nothing was", str(error))
        return bool(page.pressed if press.action == CLICK else page.typed)

    def test_the_helper_presses_what_goes_ahead_and_what_was_agreed(self):
        for press in press_table.PRESSES:
            with self.subTest(press_table.shown(press)):
                context, target = self.looked_at(press)
                sending = {"target": target, "text": "hello", "submit": True}
                agreed = policy.approved_press("workspace__browser_type", sending, context, RULES) if press.action == SUBMIT else ""
                self.assertTrue(self.done_by_the_helper(press, **({"approved_press": agreed} if agreed else {})))

    def test_the_helper_does_not_press_what_asks_when_it_is_not_what_was_agreed(self):
        for press in press_table.PRESSES:
            if press.outcome == GOES_AHEAD or press.by_name:
                continue
            with self.subTest(press_table.shown(press)):
                self.assertFalse(self.done_by_the_helper(press, listed_as="Something else" if press.action == CLICK else None))

    def test_the_pc_does_not_stop_what_goes_ahead(self):
        for press in press_table.PRESSES:
            if press.outcome != GOES_AHEAD:
                continue
            with self.subTest(press_table.shown(press)):
                context, target = self.looked_at(press)
                if press.action == CLICK:
                    self.assertEqual(self.on_it(agent.CLICK_NAME_JS)["shown"], context["elements"].get(target, target))
                else:
                    self.assertEqual((self.on_it(agent.ENTER_IN_FIELD_JS), self.on_it(agent.ENTER_UNCLEAR_JS)), ("", False))


if __name__ == "__main__":
    unittest.main()
