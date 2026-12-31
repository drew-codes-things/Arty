import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_hostile_page as hostile  # noqa: E402
from online_fakes import STYLES, Script  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_online_trust import TrustCase  # noqa: E402
from test_online_turns import SHIPPED  # noqa: E402

import connections  # noqa: E402
import reply_steps  # noqa: E402

VALUES = "".join(f'<input type=hidden name={name} value=kq{at}>' for at, name in enumerate(("pass", "sid", "sms_code", "wachtwoord", "kodea")))
SEEN = '<input aria-label="C\u00f3digo" value=kq6><input name=accessToken value=kq7><select aria-label=Card><option>4111 1111 1111 1111</option></select>'
BEFORE = f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(VALUES + SEEN)}); document.forms[0].setAttribute('action', '/transfer?session_code=kq8')"
CHANGE = "for (const it of document.querySelectorAll('[value^=kq]')) it.value += 'z'; document.forms[0].action += 'z'"


@unittest.skipUnless(hostile.site_browser.find_browser(), "needs a Chrome or Chromium")
class WhatAnOnlineModelSees(TrustCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.browser = cls.enterClassContext(hostile.site_browser.Browser(hostile.PAGES, 120))

    def setUp(self):
        super().setUp()
        self.config["approval"], self.page = SHIPPED["approval"], hostile.RealPage(self.browser)
        self.hub = hostile.WholeWay(self.page)
        self.enterContext(unittest.mock.patch.object(connections, "hub", self.hub))

    def told_after_two_late_yeses(self, style):
        self.browser.open("clock.html")
        self.browser.run(BEFORE)
        self.hub.call(hostile.READ, {})
        press = Script("", [(hostile.CLICK, {"target": next(number for number, name in self.hub.agent.listed.items() if name == "Transfer")})])
        fake, timeline, said = self.trusted(press, press, press, Script("Told."), style=style), reply_steps.Timeline(), []
        with reply_steps.recording(timeline):
            for words in ("send it", "yes", "yes", "what does that mean?"):
                answer = self.turn(words, earlier=list(said))[0]
                said += [hostile.user(words), hostile.arty(answer)]
                self.browser.run(CHANGE)
        return said, {"chat": json.dumps(said), "online model": json.dumps(fake.bodies()), "steps": json.dumps(timeline.view())}

    def test_no_hidden_value_reaches_an_online_model_or_the_steps(self):
        for style in STYLES:
            said, ways_out = self.told_after_two_late_yeses(style)
            self.assertIn("asking again", said[3]["content"])
            self.assertIn("I've stopped asking", said[5]["content"])
            self.assertIn("which stays secret", ways_out["online model"])
            for way, told in ways_out.items():
                with self.subTest(way, style=style):
                    self.assertNotRegex(told, r"kq\d|4111 1111")
        self.assertEqual((self.page.pressed, self.browser.run("window.acted")), ([], []))


if __name__ == "__main__":
    unittest.main()
