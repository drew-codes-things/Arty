import functools
import importlib.util
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import site_browser  # noqa: E402
from site_check_browser import LocalSites, PUBLIC_ADDRESS, RealBrowser, site_gate, site_window  # noqa: E402
from test_site_gate import HEAD, OPENS_AND_SENDS  # noqa: E402

GOOD = HEAD.replace("<title>", '<meta name="viewport" content="width=device-width, initial-scale=1"><title>') + """
<button style="font-size:16px;min-height:40px" onclick="out.textContent = 'Nine to five'">Show hours</button></body></html>"""
HAS_PLAYWRIGHT = importlib.util.find_spec("playwright") is not None


@unittest.skipUnless(HAS_PLAYWRIGHT and site_browser.find_browser(), "no Playwright or no Chrome here")
class TheAgentItself(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import browser_agent

        cls.sites = LocalSites()
        cls.addClassCleanup(cls.sites.close)
        cls.made_up = RealBrowser(cls.sites)
        folder = cls.enterClassContext(tempfile.TemporaryDirectory())
        listed = Path(folder) / "own-apps.json"
        listed.write_text(json.dumps({"drive": "https://drive.test"}))
        for place, name, value in (
                (site_gate, "Places", functools.partial(site_gate.Places, resolve=cls.made_up.resolve)),
                (site_gate, "Gate", functools.partial(site_gate.Gate, connect=cls.made_up.connect)),
                (site_window, "GradingWindow", functools.partial(site_window.GradingWindow, stop=site_browser.stop_tree)),
                (browser_agent, "CHROME", site_browser.find_browser()), (browser_agent, "HEADED_ARGUMENTS", cls.made_up.more_arguments),
                (browser_agent, "OWN_APPS_FILE", str(listed))):
            cls.enterClassContext(unittest.mock.patch.object(place, name, value))
        cls.browser = browser_agent.browser
        cls.addClassCleanup(cls.browser.close)

    def grade(self, page: str, url: str = "http://garden.test/") -> str:
        self.sites.pages.clear()
        self.sites.asked.clear()
        self.made_up.dialled.clear()
        self.sites.pages.update({"": (200, page), "more": (200, "more")})
        return self.browser.handle("grade_site", {"url": url})["report"]

    def test_a_good_page_is_graded_through_the_gate(self):
        report = self.grade(GOOD)
        self.assertIn("LOOKS, measured by code: 10 out of 10", report)
        self.assertIn("WORKS, measured by trying: 10 out of 10", report)
        self.assertEqual({address for address, _ in self.made_up.dialled}, {PUBLIC_ADDRESS})

    def test_nothing_is_sent_to_a_new_window(self):
        self.assertIn("WORKS, measured by trying: no score", self.grade(OPENS_AND_SENDS))
        self.assertEqual({method for method, _, _ in self.sites.asked}, {"GET"})

    def test_the_home_network_and_own_apps_are_not_reached(self):
        self.assertIn("home network", self.grade(GOOD, "http://192.168.7.1/"))
        with self.assertRaises(ValueError):
            self.grade(GOOD, "https://drive.test/")
        self.assertEqual(self.made_up.dialled, [])


if __name__ == "__main__":
    unittest.main()
