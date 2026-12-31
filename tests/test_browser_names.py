import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in ("hub", "arty-pc", "tests"):
    sys.path.insert(0, str(ROOT / folder))
import site_browser  # noqa: E402

FAR = "Read all of this first, because it goes on and on before it comes to the point of it: "
PAGE = f"""<!doctype html><title>Names</title><style>button, a, div, span {{ font: 14px sans-serif }}</style>
<button id=part>Delete <span id=inner>account</span></button>
<div id=card style="cursor: pointer">Close <span id=word>my account</span></div>
<button id=icon title="Move to Trash">x</button>
<button id=named aria-label="Settings">Sign out</button>
<button id=picture><img alt="Unsubscribe" width=9 height=9></button>
<button id=long>{FAR}delete everything</button>
<label id=tick>Send to everyone <input type=checkbox id=box></label>
<input id=note aria-label="Delete reason"><a id=link href="/x">Read more</a> <a id=ref href="#x">Read on</a>
<form onsubmit="return false"><input id=sure><textarea id=lines></textarea><button id=go>Delete account</button></form>
<form><input id=find type=search><button>Search</button></form>
<form onsubmit="return false"><input id=image><input type=image alt="Pay now"></form>"""


def load_agent():
    sync_api = types.ModuleType("playwright.sync_api")
    sync_api.Error = type("Error", (Exception,), {})
    sync_api.sync_playwright = mock.MagicMock()
    with mock.patch.dict(sys.modules, {"playwright": types.ModuleType("playwright"), "playwright.sync_api": sync_api}):
        sys.modules.pop("browser_agent", None)
        loaded = importlib.import_module("browser_agent")
        sys.modules.pop("browser_agent", None)
    return loaded


agent = load_agent()


@unittest.skipUnless(site_browser.find_browser(), "needs a Chrome or Chromium")
class NamesOnARealPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = cls.enterClassContext(site_browser.Browser({"index.html": PAGE.encode()}, 60))
        cls.browser.open("index.html")

    def on(self, element, script):
        return self.browser.run(f"({script.strip()})(document.getElementById({json.dumps(element)}))")

    def test_the_name_is_that_of_the_whole_thing_that_is_clicked(self):
        for element, name in (("part", "Delete account"), ("inner", "Delete account"), ("word", "Close my account"), ("icon", "Move to Trash"),
                              ("named", "Sign out"), ("picture", "Unsubscribe"), ("box", "Send to everyone"), ("ref", "Read on")):
            with self.subTest(element):
                self.assertEqual(self.on(element, agent.CLICK_NAME_JS), {"name": name, "shown": name, "acts": True})

    def test_a_field_and_a_harmless_link_do_not_act(self):
        for element, name in (("note", "Delete reason"), ("link", "Read more")):
            with self.subTest(element):
                self.assertEqual(self.on(element, agent.CLICK_NAME_JS), {"name": name, "shown": name, "acts": False})

    def test_a_long_name_is_shown_with_the_word_that_acts(self):
        seen = self.on("long", agent.CLICK_NAME_JS)
        self.assertEqual((seen["shown"], seen["acts"]), (FAR[:agent.SHOWN_NAME_CHARS] + " ... delete", True))

    def test_the_list_gives_each_thing_the_name_a_click_finds(self):
        items = self.browser.run(f"({agent.LIST_ELEMENTS_JS.strip()})({json.dumps([agent.ELEMENT_LIMIT, []])})")
        listed = {item["number"]: item["name"] for item in items}
        for number, shown in listed.items():
            seen = self.browser.run(f"({agent.CLICK_NAME_JS.strip()})(document.querySelector('[data-agent-id=\"{number}\"]'))")
            self.assertEqual(seen["shown"], shown)
        self.assertIn("Move to Trash", listed.values())
        now = self.browser.run(f"({agent.NAMES_NOW_JS.strip()})([])")
        self.assertEqual({number: name for number, name, *_ in now}, listed)
        self.assertEqual({number: kind for number, _, kind, *_ in now}, {item["number"]: item["kind"] for item in items})

    def test_signing_out_is_known_however_it_is_written(self):
        for name, acts in (("Sign me out", True), ("Sign\u2011out", True), ("Log this device out", True), ("Del\u00adete account", True), ("Log about", False)):
            with self.subTest(name):
                self.browser.run(f"document.getElementById('link').textContent = {json.dumps(name)}")
                self.assertEqual(self.on("link", agent.CLICK_NAME_JS)["acts"], acts)
        self.browser.run("document.getElementById('link').textContent = 'Read more'")

    def test_enter_in_a_field_tells_the_button_that_acts(self):
        for element, name in (("sure", "Delete account"), ("image", "Pay now"), ("find", ""), ("lines", ""), ("note", ""), ("go", "Delete account")):
            with self.subTest(element):
                self.assertEqual(self.on(element, agent.ENTER_IN_FIELD_JS), name)

    def test_a_key_on_the_page_goes_to_what_has_the_focus(self):
        for element, forced, space, name in (("sure", False, False, "Delete account"), ("sure", False, True, ""), ("lines", True, False, "Delete account"),
                                             ("go", False, True, "Delete account"), ("find", False, False, "")):
            with self.subTest(element=element, forced=forced, space=space):
                self.browser.run(f"document.getElementById({json.dumps(element)}).focus()")
                keys = json.dumps([forced, space])
                self.assertEqual(self.browser.run(f"({agent.ENTER_ON_PAGE_JS.strip()})({keys})"), name)


if __name__ == "__main__":
    unittest.main()
