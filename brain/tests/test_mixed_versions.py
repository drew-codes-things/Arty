import json
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_hostile_page as hostile  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld, policy, user  # noqa: E402

import background_tasks  # noqa: E402
import click_rules  # noqa: E402
import connections  # noqa: E402
import open_page  # noqa: E402

KNOWN_BEFORE = ("url", "names", "kinds", "moved", "focus")
LISTENS = "document.onkeydown = () => {}"
BRAIN_IS_NEWER, BRAIN_IS_OLDER = "the browser helper on the computer or the tool server is older than Arty", "Arty is older than this browser helper"


def of_an_older_kind(listing):
    return {key: value for key, value in listing.items() if key in KNOWN_BEFORE}


class OlderHelper(hostile.WholeWay):
    def __init__(self, page):
        super().__init__(page)
        listed = self.agent.names_now
        self.agent.names_now = lambda page, target="", keys="": of_an_older_kind(listed(page))


class HelperWithoutAListing(hostile.WholeWay):
    def __init__(self, page):
        super().__init__(page)
        self.agent.names_now = unittest.mock.Mock(side_effect=ValueError("unknown action listed"))


class OlderToolServer(hostile.WholeWay):
    def call(self, name, arguments, limit=8000, home_address="", approved_press=""):
        if name != open_page.NAMES_TOOL:
            return super().call(name, arguments, limit, home_address, approved_press)
        return json.dumps(of_an_older_kind(json.loads(super().call(name, {}, limit))))


class ToolServerWithoutAListing(hostile.WholeWay):
    def __init__(self, page):
        super().__init__(page)
        self.routes.pop(open_page.NAMES_TOOL)


class ToolServerThatTiesAnotherWay(hostile.WholeWay):
    def call(self, name, arguments, limit=8000, home_address="", approved_press=""):
        answer = super().call(name, arguments, limit, home_address, approved_press)
        return answer.replace(click_rules.TIES, "values only") if name == open_page.NAMES_TOOL else answer


@unittest.skipUnless(hostile.site_browser.find_browser(), "needs a Chrome or Chromium")
class PartsOfTwoVersions(ScriptedWorld):
    number_of = hostile.FromTheLookToThePress.number_of

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.browser = cls.enterClassContext(hostile.site_browser.Browser(hostile.PAGES, 300))

    def setUp(self):
        super().setUp()
        self.page = hostile.RealPage(self.browser)
        self.use(hostile.WholeWay)

    def use(self, kind):
        self.hub = kind(self.page)
        self.enterContext(unittest.mock.patch.object(connections, "hub", self.hub))
        self.browser.open("clock.html")
        self.browser.run(LISTENS)
        for done in (self.page.pressed, self.page.typed, self.page.uploaded):
            done.clear()
        self.hub.call(hostile.READ, {})

    def presses(self, report="~/report.pdf"):
        return ((hostile.CLICK, {"target": self.number_of("Confirm")}), (hostile.CLICK, {"target": "Transfer"}), (hostile.TYPE, {"target": self.number_of("10"), "text": "9000", "submit": True}),
                (hostile.PRESS, {"keys": "Enter"}), (hostile.PRESS, {"keys": "Delete"}), (hostile.UPLOAD, {"target": self.number_of("Confirm"), "path": report}))

    def assertNothingDone(self):
        self.assertEqual((self.browser.run("window.acted"), self.page.pressed, self.page.typed, self.page.uploaded), ([], [], [], []))

    def assertRefusedByTheBrain(self):
        for step in self.presses():
            with self.subTest(type(self.hub).__name__, step=step):
                self.hub.calls.clear()
                self.assertEqual(self.card_in(self.loop("send it", step, "Told.")), "Told.")
                self.assertIn(BRAIN_IS_NEWER, json.dumps(self.state["messages"]))
                self.assertNotIn(step[0], [name for name, _ in self.hub.calls])
                self.assertNothingDone()

    def test_a_newer_brain_refuses_without_a_question_and_says_what_to_update(self):
        for kind in (OlderHelper, HelperWithoutAListing, OlderToolServer, ToolServerWithoutAListing, ToolServerThatTiesAnotherWay):
            self.use(kind)
            self.assertRefusedByTheBrain()

    def test_a_card_from_before_the_update_is_not_pressed_after_it(self):
        for before, after in ((OlderHelper, hostile.WholeWay), (hostile.WholeWay, OlderHelper), (hostile.WholeWay, OlderToolServer), (OlderHelper, OlderHelper)):
            with self.subTest(before=before.__name__, after=after.__name__):
                self.use(before)
                call, context = {"name": hostile.CLICK, "arguments": {"target": self.number_of("Confirm")}}, {}
                open_page.know_the_page(call["name"], context, call["arguments"])
                context.pop("cannot_tie")
                self.use(after)
                state = {"messages": [user("send it")], "context": context}
                background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": call}, "approve", "")
                self.assertIn(background_tasks.PAGE_HAS_CHANGED, state["messages"][-1]["content"])
                self.assertNothingDone()

    def pressed_by_an_older_brain(self, name, arguments, is_agreed=True):
        context = {}
        policy.remember_listing(context, self.hub.call(open_page.NAMES_TOOL, {}, limit=open_page.MOST_LISTED_CHARS))
        press = policy.press_agreed_to(name, arguments, context, self.config["approval"]) if is_agreed else ""
        return self.hub.call(name, arguments, approved_press=press)

    def test_a_newer_helper_refuses_an_older_brain(self):
        (self.folder / "report.pdf").write_text("a report")
        for name, arguments in self.presses(str(self.folder / "report.pdf")):
            for is_agreed in (True, False):
                with self.subTest(name, arguments=arguments, is_agreed=is_agreed):
                    said = self.pressed_by_an_older_brain(name, arguments, is_agreed)
                    self.assertIn("nothing was", said)
                    if is_agreed:
                        self.assertIn(BRAIN_IS_OLDER, said)
                    self.assertNothingDone()

    def test_an_older_brain_can_still_read_and_fill_in(self):
        self.assertIn("Confirm", self.hub.call(hostile.READ, {}))
        self.assertNotIn("nothing was", self.pressed_by_an_older_brain(hostile.TYPE, {"target": self.number_of("10"), "text": "12"}, is_agreed=False))
        self.assertEqual((self.page.typed[-1], self.browser.run("window.acted")), ("12", []))

    def test_parts_of_one_version_press_after_a_yes(self):
        step = (hostile.CLICK, {"target": self.number_of("Confirm")})
        self.assertEqual(self.approve("send it", step)["answer"], "Done.")
        self.assertEqual(self.browser.run("window.acted"), ["sent"])


if __name__ == "__main__":
    unittest.main()
