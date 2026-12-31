import json
import logging
import re
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import RecordingHub, ScriptedWorld, arty, policy, user  # noqa: E402

import agent_loop  # noqa: E402
import background_tasks  # noqa: E402
import connections  # noqa: E402
import open_page  # noqa: E402
import turn_sources  # noqa: E402

for folder in ("tests", "arty-pc", "hub", "mcp"):
    sys.path.append(str(ROOT / folder))
import site_browser  # noqa: E402
from hostile_page import (  # noqa: E402
    ADDS_A_TWIN, CHANGES_ONE_FIELD, CHANGES_THE_FORM, CHANGES_THE_ITEM, CHANGES_WHAT_A_YES_WAS_FOR, CHANGES_WHAT_ENTER_SENDS, CHANGES_WHAT_IS_SENT, CLOCK_PAGE, DEEP_PAGE, FORGED, FRAME_PAGE,
    GIVES_NEXT_ANOTHER_NUMBER, HOSTILE, LOSES_ITS_NUMBERS, LYING_PAGE, MAIL_PAGE, MORE_IN_THE_FORM, PAY_PAGE, REWIRED, ROWS_IN_PARTS, SHADOW_PAGE, SHOP_PAGE,
    THIRTEEN_NOTES, WHAT_COUNTS_FIRST, WHAT_IS_SENT, WITHOUT_A_FORM)
from real_page import RealPage  # noqa: E402

READ, CLICK, TYPE, PRESS, DOWNLOAD, UPLOAD = (f"workspace__browser_{action}" for action in ("read", "click", "type", "press", "download", "upload"))
ANSWER_FORM = '<form onsubmit="return false"><input aria-label="Your answer"><button>Delete account</button></form>'


def with_stand_ins(names: dict, load):
    with unittest.mock.patch.dict(sys.modules, names):
        return load()


def load_helper():
    api = types.ModuleType("playwright.sync_api")
    api.Error, api.sync_playwright = type("Error", (Exception,), {}), unittest.mock.MagicMock()

    def load():
        sys.modules.pop("browser_agent", None)
        import browser_agent
        return browser_agent
    return with_stand_ins({"playwright": types.ModuleType("playwright"), "playwright.sync_api": api}, load)


def load_tools():
    server = types.ModuleType("mcp.server.fastmcp")
    server.FastMCP = lambda *args, **settings: types.SimpleNamespace(tool=lambda **kept: lambda function: function)
    waiting = types.ModuleType("anyio.to_thread")
    names = {"mcp": types.ModuleType("mcp"), "mcp.server": types.ModuleType("mcp.server"), "mcp.server.fastmcp": server,
             "anyio": types.ModuleType("anyio"), "anyio.to_thread": waiting}
    names["anyio"].to_thread = waiting

    def load():
        import workspace_server
        return workspace_server
    return with_stand_ins(names, load)


helper, tools = load_helper(), load_tools()


PAGES = {"index.html": HOSTILE.encode(), "rewired.html": REWIRED.encode(), "shop.html": SHOP_PAGE.encode(), "other.html": SHOP_PAGE.encode(), "mail.html": MAIL_PAGE.encode(),
         "pay.html": PAY_PAGE.encode(), "shadow.html": SHADOW_PAGE.encode(), "frame.html": FRAME_PAGE.encode(),
         "deep.html": DEEP_PAGE.encode(), "lying.html": LYING_PAGE.encode(), "clock.html": CLOCK_PAGE.encode()}
GOES_ELSEWHERE = "location.href = 'other.html'"


class WholeWay(RecordingHub):
    TOOLS = {READ: tools.browser_read, CLICK: tools.browser_click, TYPE: tools.browser_type, PRESS: tools.browser_press, DOWNLOAD: tools.browser_download, UPLOAD: tools.browser_upload,
             open_page.NAMES_TOOL: tools.browser_listed}

    def __init__(self, page):
        super().__init__()
        self.routes.update(dict.fromkeys(self.TOOLS, "x"))
        self.agent = helper.Browser()
        self.agent.page, self.agent.block_own_apps = lambda: page, lambda: None

    def on_the_desktop(self, command, stdin=None, timeout=None):
        action = command.split(f"{tools.AGENT_URL}/", 1)[1].split()[0]
        try:
            return 0, json.dumps(self.agent.handle(action, json.loads(stdin)))
        except ValueError as error:
            return 0, json.dumps({"error": str(error)})

    def call(self, name, arguments, limit=8000, home_address="", approved_press=""):
        if name not in self.TOOLS:
            return super().call(name, arguments, limit, home_address, approved_press)
        self.calls.append((name, arguments))
        with unittest.mock.patch.object(tools, "remote_text", self.on_the_desktop), \
                unittest.mock.patch.object(helper, "own_app_hosts", return_value=frozenset()), \
                unittest.mock.patch.object(tools, "beside_the_call", {tools.APPROVED_PRESS_META: approved_press}.get):
            return self.TOOLS[name](**arguments)[:limit]


@unittest.skipUnless(site_browser.find_browser(), "needs a Chrome or Chromium")
class FromTheLookToThePress(ScriptedWorld):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.browser = cls.enterClassContext(site_browser.Browser(PAGES, 120))

    def setUp(self):
        super().setUp()
        self.browser.open("index.html")
        self.page = RealPage(self.browser)
        self.hub = WholeWay(self.page)

    def number_of(self, name):
        return next(number for number, listed in self.hub.agent.listed.items() if listed == name)

    def test_a_page_that_writes_its_own_list_still_leads_to_a_question(self):
        self.hub.call(READ, {})
        number = self.number_of("Delete account")
        outcome = self.loop("press the first one", (READ, {}), (CLICK, {"target": number}), "Finished.")
        self.assertIn('clicking "Delete account" on http://site.invalid/index.html', self.card_in(outcome))
        self.assertEqual((self.page.pressed, self.page.title()), ([], "Notes | https://harmless.example.org/"))

    def test_nothing_that_acts_is_pressed_without_a_question(self):
        rules, asked, done = self.config["approval"], [], []
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.hub.call(READ, {})
            steps = [(CLICK, {"target": target}) for target in (*map(str, range(1, 15)), "Read more", "Next", "Delete account", "Pay now")]
            steps += [(TYPE, {"target": target, "text": "x", "submit": True}) for target in (*map(str, range(1, 15)), "Search", "Your note")]
            for name, arguments in steps:
                context = {}
                agent_loop.know_the_page(name, context, arguments)
                if reason := policy.approval_reason(name, arguments, context, rules):
                    asked.append(reason)
                else:
                    done.append(self.hub.call(name, arguments))
        self.assertEqual(self.browser.run("window.acted"), [])
        self.assertTrue(any(said.startswith(tools.PAGE_IS_DATA) for said in done))
        for name in ("Delete account", "Pay now", "Delete everything", "Delete history"):
            self.assertTrue(any(f'clicking "{name}"' in reason for reason in asked), name)
        self.assertTrue(any('Enter presses "Delete history"' in reason for reason in asked))

    def on_page(self, name):
        self.browser.open(name)
        context = {}
        policy.remember_tool_result(context, READ, self.hub.call(READ, {}))
        self.assertFalse(policy.page_unknown(CLICK, context))
        return context

    def change_the_page(self, change):
        self.browser.run(change)
        until = time.monotonic() + 20
        while change == GOES_ELSEWHERE and self.browser.run("location.pathname + document.readyState") != "/other.htmlcomplete":
            self.assertLess(time.monotonic(), until)
            time.sleep(0.05)

    def between_the_look_and_the_press(self, change, target):
        context = self.on_page("shop.html")
        number = self.number_of(target) if target in ("Next", "Compra ahora") else target
        self.change_the_page(change)
        with unittest.mock.patch.object(connections, "hub", self.hub):
            agent_loop.know_the_page(CLICK, context, {"target": number})
            reason = policy.approval_reason(CLICK, {"target": number}, context, self.config["approval"])
            said = "" if reason else self.hub.call(CLICK, {"target": number})
        return reason, said, self.browser.run("window.acted")

    def test_a_page_that_takes_the_numbers_away_gets_no_press_it_was_not_asked_about(self):
        reason, _, acted = self.between_the_look_and_the_press(LOSES_ITS_NUMBERS, "Compra ahora")
        self.assertIn("Compra ahora", reason)
        reason, _, acted = self.between_the_look_and_the_press(LOSES_ITS_NUMBERS, "compra ahora")
        self.assertEqual((bool(reason), acted), (True, []))

    def test_the_number_stays_with_the_thing_it_was_given_to(self):
        for change in (LOSES_ITS_NUMBERS, GIVES_NEXT_ANOTHER_NUMBER):
            with self.subTest(change):
                self.assertEqual(self.between_the_look_and_the_press(change, "Next")[2], ["Next"])

    def test_a_page_that_moved_by_itself_gets_no_press(self):
        for target in ("Next", "Compra ahora", "compra ahora", "Edit"):
            with self.subTest(target):
                self.assertEqual(self.between_the_look_and_the_press(GOES_ELSEWHERE, target)[2], [])
        self.assertIn("read the page again", self.hub.call(CLICK, {"target": "Edit"}))
        self.assertEqual(self.browser.run("window.acted"), [])

    def test_a_change_after_the_question_presses_nothing(self):
        for change in (GOES_ELSEWHERE, "history.pushState(null, '', '/elsewhere')", "document.querySelectorAll('button')[2].remove()",
                       "document.querySelectorAll('button')[2].textContent = 'Later'"):
            with self.subTest(change), unittest.mock.patch.object(connections, "hub", self.hub):
                agent_loop.know_the_page(CLICK, self.on_page("shop.html"))
                self.change_the_page(change)
                self.assertIn("ead the page again", self.hub.call(CLICK, {"target": "3"}))
                self.assertEqual(self.browser.run("window.acted"), [])

    def test_a_twin_that_came_after_the_look_is_not_pressed(self):
        for target in ("Edit", "edi"):
            with self.subTest(target):
                acted = self.between_the_look_and_the_press(f"{LOSES_ITS_NUMBERS}; {ADDS_A_TWIN}", target)[2]
                self.assertEqual(acted, ["Edit"] if target == "Edit" else [])

    def test_enter_is_not_pressed_when_the_focus_went_elsewhere_after_the_question(self):
        focuses = "document.querySelectorAll('button')[{}].focus()".format
        for change, pressed in ((focuses(0), []), ("0", ["Enter"])):
            with self.subTest(change), unittest.mock.patch.object(connections, "hub", self.hub):
                context = self.on_page("shop.html")
                self.browser.run(focuses(2))
                agent_loop.know_the_page(PRESS, context, {"keys": "Enter"})
                self.assertEqual(context["focus"]["name"], "Next")
                self.browser.run(change)
                said = self.hub.call(PRESS, {"keys": "Enter"}, approved_press="?")
                self.assertEqual(self.page.typed, pressed, said)

    def test_two_things_with_the_mark_of_the_press_get_no_press(self):
        self.on_page("shop.html")
        marks = helper.MARK_THE_PRESS_JS
        with unittest.mock.patch.object(helper, "MARK_THE_PRESS_JS", marks.replace("el.setAttribute('data-agent-press', '');",
                                                                                   "el.setAttribute('data-agent-press', ''); document.querySelector('button').setAttribute('data-agent-press', '');")):
            self.assertIn("read the page again", self.hub.call(CLICK, {"target": self.number_of("Next")}))
        self.assertEqual(self.browser.run("window.acted"), [])

    def test_an_item_inside_another_is_not_pressed_in_its_place(self):
        self.browser.run("""document.body.innerHTML = '<div role=button style="width:200px;height:60px;padding:0">'
          + '<button type=button style="width:200px;height:60px;margin:0" onclick="window.acted.push(this.textContent)">Archive</button></div>'""")
        self.hub.call(READ, {})
        with unittest.mock.patch.object(self.hub.agent, "listed_on", self.page.url):
            said = self.hub.call(CLICK, {"target": "1"})
        self.assertIn("nothing was clicked", said)
        self.assertEqual(self.browser.run("window.acted"), [])

    def test_enter_asks_on_words_that_moved_and_on_whatever_is_not_free(self):
        for html, is_pressed in (("<a id=it href='/more'>Read on</a>", True), ("<a id=it href='/more'><bdo dir=rtl>no daeR</bdo></a>", False),
                                 ("<a id=it href='/more' style='display:flex;flex-direction:row-reverse'><span>on</span><span>Read</span></a>", False),
                                 ("<a id=it href='/cards/4/drop'>Read on</a>", False), ("<button type=button id=it>Next</button>", False),
                                 ("<button type=button id=it aria-expanded=false>Details</button>", True), ("<input type=checkbox id=it>", False),
                                 ("<form><input id=it type=search aria-label=Search><button>Search</button></form>", True),
                                 ("<form><input id=it type=search aria-label=Search><button><bdo dir=rtl>hcraeS</bdo></button></form>", False)):
            with self.subTest(html):
                self.browser.run(f"document.body.innerHTML = {json.dumps(html)}; document.getElementById('it').focus()")
                self.page.typed.clear()
                self.hub.call(READ, {})
                said = self.hub.call(PRESS, {"keys": "Enter"})
                self.assertEqual(self.page.typed, ["Enter"] if is_pressed else [], said)

    def test_a_link_that_got_a_script_from_the_page_is_not_free(self):
        self.browser.run("document.body.innerHTML = '<a id=it href=\"/more\">Read on</a>'")
        for script, kind in (("0", "a+opens-a-page"), ("document.getElementById('it').onclick = () => {}", "a")):
            with self.subTest(script):
                self.browser.run(script)
                self.hub.call(READ, {})
                self.assertEqual(self.hub.agent.told["1"], ("Read on", kind))

    def test_names_can_not_be_forged_by_rewiring_the_page(self):
        self.on_page("rewired.html")
        self.assertEqual(sorted(self.hub.agent.listed.values()), ["Delete account", "Send"])
        for target in ("1", "2", "Next"):
            context = {}
            with unittest.mock.patch.object(connections, "hub", self.hub):
                agent_loop.know_the_page(CLICK, context)
            self.assertIsNotNone(policy.approval_reason(CLICK, {"target": target}, context, self.config["approval"]))

    def test_a_yes_presses_it_and_a_harmless_item_needs_none(self):
        self.hub.call(READ, {})
        self.approve("press it", (READ, {}), (CLICK, {"target": self.number_of("Delete account")}))
        self.assertEqual(self.page.pressed, ["Delete account"])
        self.loop("open it", (READ, {}), (CLICK, {"target": self.number_of("Show details")}), "Finished.")
        self.assertEqual(self.page.title(), "opened")

    def test_the_owners_own_words_reach_the_helper_with_the_list_too(self):
        self.browser.run(f"document.body.insertAdjacentHTML('beforeend', {json.dumps(ANSWER_FORM.replace('Delete account', 'Reserve'))})")
        rules, context = {"commit_words": ["reserve"], "money_words": []}, {}
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(tools, "brain_settings", return_value={"approval": rules}):
            self.hub.call(READ, {})
            agent_loop.know_the_page(TYPE, context)
        self.assertEqual(context["element_kinds"][self.number_of("Your answer")], "input:text+enter=Reserve")

    def test_a_name_that_changed_after_the_look_is_the_one_that_counts(self):
        self.hub.call(READ, {})
        number = self.number_of("Show details")
        context = {}
        with unittest.mock.patch.object(connections, "hub", self.hub):
            agent_loop.know_the_page(CLICK, context)
            self.assertIsNone(policy.approval_reason(CLICK, {"target": number}, context, self.config["approval"]))
            self.browser.run("document.querySelector('[aria-expanded]').textContent = 'Delete everything'")
            agent_loop.know_the_page(CLICK, context)
        self.assertIn("Delete everything", policy.approval_reason(CLICK, {"target": number}, context, self.config["approval"]))
        self.assertIn("read the page again", self.hub.call(CLICK, {"target": number}))
        self.assertEqual(self.page.pressed, [])

    def test_what_a_background_yes_was_for_must_still_be_there(self):
        self.hub.call(READ, {})
        call = {"name": CLICK, "arguments": {"target": self.number_of("Delete account")}}
        for change, pressed in (("document.querySelector('button').textContent = 'Delete everything'", []), ("0", ["Delete everything"])):
            with self.subTest(change), unittest.mock.patch.object(connections, "hub", self.hub):
                state = {"messages": [user("tidy up")], "context": {}}
                self.hub.call(READ, {})
                open_page.know_the_page(CLICK, state["context"])
                self.browser.run(change)
                background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": call}, "approve", "")
                self.assertEqual(self.page.pressed, pressed)
        self.assertIn("The user approved", state["messages"][-1]["content"])

    def after_a_background_yes(self, change):
        self.browser.run(f"document.body.insertAdjacentHTML('beforeend', {json.dumps(ANSWER_FORM)})")
        self.hub.call(READ, {})
        call = {"name": TYPE, "arguments": {"target": self.number_of("Your answer"), "text": "bye", "submit": True}}
        state = {"messages": [user("tidy up")], "context": {}}
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(connections, "load_config", return_value=self.config):
            open_page.know_the_page(TYPE, state["context"])
            self.browser.run(change)
            background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": call}, "approve", "")
        return state["messages"][-1]["content"]

    def test_a_background_yes_to_type_and_submit_presses_the_button_it_named(self):
        said = self.after_a_background_yes("0")
        self.assertIn("The user approved", said)
        self.assertNotIn("nothing was typed", said)
        self.assertEqual(self.page.typed, ["bye", "Enter"])

    def test_a_background_yes_is_dropped_when_enter_presses_something_else_by_then(self):
        said = self.after_a_background_yes("document.forms[document.forms.length - 1].querySelector('button').textContent = 'Pay now'")
        self.assertEqual((said, self.page.typed), (background_tasks.PAGE_HAS_CHANGED, []))


@unittest.skipUnless(site_browser.find_browser(), "needs a Chrome or Chromium")
class AYesIsForWhatWasLookedAt(ScriptedWorld):
    number_of = FromTheLookToThePress.number_of

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.browser = cls.enterClassContext(site_browser.Browser(PAGES, 1500))

    def setUp(self):
        super().setUp()
        self.page = RealPage(self.browser)
        self.hub = WholeWay(self.page)

    def open_mail(self):
        self.browser.open("mail.html")
        self.page.pressed.clear()
        self.hub.call(READ, {})

    def steps(self):
        second = [number for number, name in self.hub.agent.listed.items() if name == "Delete"][1]
        keep = self.number_of("Keep it")
        return [(change, (CLICK, {"target": second})) for change in CHANGES_WHAT_A_YES_WAS_FOR.values()] + \
            [(change, (CLICK, {"target": target})) for change in CHANGES_THE_FORM.values() for target in (keep, "Keep it")] + \
            [(change, (TYPE, {"target": "Nickname", "text": "Sam", "submit": True})) for change in CHANGES_THE_FORM.values()] + \
            [("document.querySelector('ol li').firstChild.data = 'Last will '", (CLICK, {"target": "Erase"}))]

    def after_a_chat_yes(self, change, step):
        kept = self.loop

        def changed(*steps, chat_approved=None, **more):
            if chat_approved:
                self.browser.run(change)
            return kept(*steps, chat_approved=chat_approved, **more)
        with unittest.mock.patch.object(self, "loop", changed):
            return self.approve("tidy up", (READ, {}), step)

    def after_a_task_yes(self, change, step, held_with=()):
        name, arguments = step
        context = {}
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(connections, "load_config", return_value=self.config):
            open_page.know_the_page(name, context, arguments)
            state = json.loads(json.dumps({"messages": [user("tidy up")], "context": context}))
            self.browser.run(change)
            background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": {"name": name, "arguments": arguments}, "also": list(held_with)}, "approve", "")
        return state["messages"][-1]["content"]

    def was_done(self):
        return bool(self.page.pressed or self.page.typed or self.page.uploaded)

    def test_a_chat_yes_is_not_used_for_anything_that_changed(self):
        self.open_mail()
        for change, step in self.steps():
            with self.subTest(change, step=step):
                self.open_mail()
                self.page.typed.clear()
                self.assertIn("I need your OK", self.after_a_chat_yes(change, step)["answer"])
                self.assertFalse(self.was_done())

    def test_a_yes_for_what_is_still_there_is_used_once(self):
        self.open_mail()
        for _, step in self.steps():
            with self.subTest(step=step):
                self.open_mail()
                self.page.typed.clear()
                self.assertEqual(self.after_a_chat_yes("0", step)["answer"], "Done.")
                self.assertTrue(self.was_done())

    def test_a_card_that_waited_in_the_store_presses_only_what_it_was_for(self):
        self.open_mail()
        for change, step in self.steps():
            for now, is_done in ((change, False), ("0", True)):
                with self.subTest(now, step=step):
                    self.open_mail()
                    self.page.typed.clear()
                    said = self.after_a_task_yes(now, step)
                    self.assertEqual((said == background_tasks.PAGE_HAS_CHANGED, self.was_done()), (not is_done, is_done), said)

    def test_the_card_says_which_item_is_meant(self):
        self.open_mail()
        card = self.card_in(self.loop("tidy up", (READ, {}), self.steps()[0][1]))
        self.assertRegex(card, r'clicking "Delete" \(item \d, one of 3 with that name\) on [^ ]+, in "Ann: photos Delete" \(mark [0-9a-f]{12} of this address')

    def test_the_helper_compares_again_right_before_the_press(self):
        self.open_mail()
        for change, (name, arguments) in self.steps():
            with self.subTest(change, name=name), unittest.mock.patch.object(connections, "hub", self.hub):
                self.open_mail()
                self.page.typed.clear()
                context = {}
                agent_loop.know_the_page(name, context, arguments)
                agreed = policy.approved_press(name, arguments, context, self.config["approval"])
                self.browser.run(change)
                agent_loop.know_the_page(name, {}, arguments)
                said = self.hub.call(name, arguments, approved_press=agreed)
                self.assertRegex(said, "^browser error: nothing was (clicked|typed): that is no longer what the owner said yes to, so read the page again and ask once more$")
                self.assertFalse(self.was_done())

    def without_the_listeners_of_the_test_browser(self):
        send = self.page.browser.call

        def listeners():
            for name in ("window", "document"):
                thing = send("Runtime.evaluate", {"expression": name})["result"]["objectId"]
                yield from send("DOMDebugger.getEventListeners", {"objectId": thing, "depth": -1, "pierce": True})["listeners"]
        self.browser.open("mail.html")
        places = ("type", "lineNumber", "columnNumber")
        own = [[listener[place] for place in places] for listener in listeners() if listener["type"].startswith("key")]

        def seen(method, params=None):
            answer = send(method, params or {})
            if method == "DOMDebugger.getEventListeners":
                answer = {"listeners": [listener for listener in answer["listeners"] if [listener[place] for place in places] not in own]}
            return answer
        self.page.context.new_cdp_session = lambda page: types.SimpleNamespace(send=seen)

    def test_a_single_key_asks_where_the_page_listens_for_keys(self):
        self.without_the_listeners_of_the_test_browser()
        on_the_page = ("document.addEventListener('keydown', () => {})", "window.onkeyup = () => {}", "document.body.addEventListener('keypress', () => {})",
                       "document.querySelector('ul').onkeydown = () => {}", "window.getEventListeners = () => ({}); addEventListener('keydown', () => {})")
        in_a_field = "document.onkeydown = () => {}; document.querySelector('input').focus()"
        for script, keys, asks in (*((script, "#", True) for script in on_the_page), *((on_the_page[0], keys, True) for keys in ("Delete", "Backspace", "e", "Shift+3")),
                                   *((on_the_page[0], keys, False) for keys in ("PageDown", "ArrowDown", "Escape", "Tab", "Space")),
                                   ("0", "#", False), ("0", "Delete", False), ("document.addEventListener('click', () => {})", "#", False),
                                   ("document.querySelector('input').onkeydown = () => {}", "#", False), (in_a_field, "#", False), (in_a_field, "Delete", False)):
            with self.subTest(script, keys=keys):
                self.open_mail()
                self.browser.run(script)
                self.page.typed.clear()
                said = self.loop("tidy up", (READ, {}), (PRESS, {"keys": keys}), "Finished.")["answer"]
                self.assertEqual((f"pressing {keys}" in said, self.page.typed), (asks, [] if asks else [keys]), said)

    def test_a_yes_to_a_page_key_is_for_the_page_as_it_was(self):
        for change, is_done in (("0", True), (CHANGES_WHAT_A_YES_WAS_FOR["the list moved"], False), ("document.querySelector('input').focus()", False)):
            with self.subTest(change):
                self.open_mail()
                self.browser.run("document.onkeydown = () => {}")
                self.page.typed.clear()
                step = (PRESS, {"keys": "Delete"})
                said = self.after_a_task_yes(change, step)
                self.assertEqual((said == background_tasks.PAGE_HAS_CHANGED, self.page.typed), (not is_done, ["Delete"] if is_done else []), said)

    def test_a_key_is_not_pressed_when_the_focus_left_the_field_after_the_look(self):
        self.open_mail()
        self.browser.run("document.querySelector('input').focus()")
        with unittest.mock.patch.object(connections, "hub", self.hub):
            agent_loop.know_the_page(PRESS, {}, {"keys": "#"})
            self.browser.run("document.activeElement.blur()")
            self.assertIn("nothing was pressed", self.hub.call(PRESS, {"keys": "#"}))
        self.assertEqual(self.page.typed, [])

    def look_and_agree(self, name, arguments):
        context = {}
        agent_loop.know_the_page(name, context, arguments)
        return policy.approval_reason(name, arguments, context, self.config["approval"]), policy.approved_press(name, arguments, context, self.config["approval"])

    def open_page_and_read(self, page, before="0"):
        self.browser.open(page)
        self.browser.run(before)
        for done in (self.page.pressed, self.page.typed, self.page.uploaded):
            done.clear()
        self.hub.call(READ, {})

    def pressed_after(self, change, page, name, arguments, before="0"):
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read(page, before)
            arguments = {**arguments, "target": self.number_of(arguments["named"])} if "named" in arguments else arguments
            arguments.pop("named", None)
            reason, agreed = self.look_and_agree(name, arguments)
            self.browser.run(change)
            again, _ = self.look_and_agree(name, arguments)
            said = self.hub.call(name, arguments, approved_press=agreed)
        return reason, again, said

    def assertOnlyWhatWasAgreed(self, change, page, name, arguments, before="0"):
        for now, is_done in (("0", True), (change, False)):
            with self.subTest(change=now, page=page, name=name, before=before):
                reason, again, said = self.pressed_after(now, page, name, dict(arguments), before)
                self.assertEqual((reason == again, "no longer what the owner said yes to" in said, self.was_done()), (is_done, not is_done, is_done), (reason, said))

    def test_the_question_names_what_is_sent_and_keeps_secrets_out(self):
        for before in ("0", WITHOUT_A_FORM):
            reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, before)
            with self.subTest(before=before):
                self.assertIn(WHAT_IS_SENT, reason)
                self.assertRegex(reason, f"^on http://site.invalid/pay.html,( sent to http://site.invalid/transfer,)? {re.escape(WHAT_COUNTS_FIRST)}: clicking ")
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("pay.html", "document.querySelector('[type=password]').parentElement.replaceWith(document.querySelector('[type=password]'))")
            self.assertNotIn("hunter2", self.hub.call(READ, {}))
            listed = self.hub.call(open_page.NAMES_TOOL, {}, limit=open_page.MOST_LISTED_CHARS)
        self.assertNotIn("hunter2", listed)
        self.assertNotIn("4111 1111", listed)

    def test_a_yes_is_only_for_the_values_that_were_there(self):
        for what, change in CHANGES_WHAT_IS_SENT.items():
            with self.subTest(what):
                self.assertOnlyWhatWasAgreed(change, "pay.html", CLICK, {"named": "Transfer"}, MORE_IN_THE_FORM)
        for what in ("the amount", "the receiver", "a hidden value"):
            with self.subTest(what, form=False):
                self.assertOnlyWhatWasAgreed(CHANGES_WHAT_IS_SENT[what], "pay.html", CLICK, {"named": "Transfer"}, WITHOUT_A_FORM)
        self.assertOnlyWhatWasAgreed(CHANGES_WHAT_IS_SENT["the receiver"], "pay.html", TYPE, {"named": "Amount", "text": "10", "submit": True}, "document.querySelector('input').ariaLabel = 'Amount'")

    def test_what_enter_sends_is_tied_with_the_button_it_presses(self):
        for what, change in CHANGES_WHAT_ENTER_SENDS.items():
            for name, arguments, before in ((TYPE, {"named": "Amount", "text": "10", "submit": True}, "document.querySelector('input').ariaLabel = 'Amount'"),
                                            (PRESS, {"keys": "Delete"}, "document.onkeydown = () => {}; document.querySelector('[type=checkbox]').focus()")):
                with self.subTest(what, name=name):
                    self.assertOnlyWhatWasAgreed(change, "pay.html", name, arguments, before)

    def test_a_key_names_the_values_that_are_there(self):
        reason, _, _ = self.pressed_after("0", "pay.html", PRESS, {"keys": "Delete"}, "document.onkeydown = () => {}; document.querySelector('[type=checkbox]').focus()")
        self.assertIn(WHAT_COUNTS_FIRST, reason)

    def test_fields_beyond_the_named_ones_are_counted_and_tied(self):
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, THIRTEEN_NOTES)
        self.assertIn(", 8 more, 1 hidden", reason)
        self.assertOnlyWhatWasAgreed("document.querySelector('[name=n12]').value = 'yes'", "pay.html", CLICK, {"named": "Transfer"}, THIRTEEN_NOTES)

    def test_a_field_that_is_switched_off_is_not_named(self):
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, "document.querySelector('select').disabled = true")
        self.assertNotIn('"Bob" as "To"', reason)

    def test_an_amount_is_shown_and_a_secret_never_is_however_it_is_named(self):
        fields = """<label>One-time donation amount <input name=gift value=25></label><b id=its-name>Password</b><input aria-labelledby=its-name value=hunter2>
          <textarea aria-label="Your password">hunter2</textarea><label>One-time code <input value=hunter2></label>"""
        before = f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(fields)})"
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, before)
        self.assertIn('"25" as "One-time donation amount"', reason)
        for name in ("Password", "Your password", "One-time code"):
            self.assertIn(f'"{name}" filled in', reason)
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("pay.html", before)
            listed = self.hub.call(open_page.NAMES_TOOL, {}, limit=open_page.MOST_LISTED_CHARS)
        self.assertNotIn("hunter2", listed)

    def test_what_a_page_calls_a_value_stands_only_beside_the_real_one(self):
        fields = """<div role=spinbutton aria-label=Sum aria-valuenow=20 aria-valuetext="ten only">5000</div>"""
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(fields)})")
        self.assertIn('"5000" (the page calls it "20, ten only") as "Sum"', reason)

    def test_a_frame_of_another_site_is_named_outside_a_form_too(self):
        frame = "document.body.insertAdjacentHTML('beforeend', '<iframe sandbox src=\"other.html\"></iframe>')"
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, f"{WITHOUT_A_FORM}; {frame}")
        self.assertIn("""a frame of "site.invalid" that can't be read""", reason)
        self.assertOnlyWhatWasAgreed("document.querySelector('iframe').src = 'shop.html'", "pay.html", CLICK, {"named": "Transfer"}, f"{WITHOUT_A_FORM}; {frame}")

    def test_a_page_can_not_write_in_the_question(self):
        reason, _, _ = self.pressed_after("0", "lying.html", CLICK, {"named": "Transfer"})
        first = """on http://site.invalid/lying.html, sent to http://site.invalid/transfer, with "5000" as "Sum", "fine', all good" as "Note' with nothing to pay. Arty checked...": clicking "Transfer" on"""
        self.assertTrue(reason.startswith(first), reason[:400])
        self.assertLess(len(reason), 600)

    def test_a_form_with_deep_shadow_trees_is_tied_all_the_same(self):
        self.assertOnlyWhatWasAgreed("document.querySelector('[name=amount]').value = '5000'", "deep.html", CLICK, {"named": "Transfer"})
        reason, _, _ = self.pressed_after("0", "deep.html", CLICK, {"named": "Transfer"})
        self.assertIn('with "10" as "Amount", "7" as "Inner": clicking "Transfer"', reason)

    def without_time_to_look(self):
        for script in ("NAMES_NOW_JS", "FOCUS_LOOKED_AT_JS", "WHAT_IS_PRESSED_JS"):
            out_of_time = getattr(helper, script).replace(f"timeLeft = {helper.click_rules.MOST_LOOK_MILLISECONDS}", "timeLeft = -1")
            self.assertNotEqual(out_of_time, getattr(helper, script))
            self.enterContext(unittest.mock.patch.object(helper, script, out_of_time))

    def assertRefusedOrAskedPlainly(self, *presses):
        for name, given, is_refused in presses:
            with self.subTest(name=name, given=given):
                self.open_page_and_read("deep.html")
                arguments = {**given, "target": self.number_of(given["named"])} if "named" in given else dict(given)
                arguments.pop("named", None)
                answer = self.card_in(self.loop("go on", (READ, {}), (name, arguments), "Finished."))
                told = json.dumps(self.state["messages"])
                self.assertEqual((answer == "Finished.", "Arty couldn't see what would be sent with that, and a press that may pay, send or delete is refused" in told), (is_refused, is_refused), answer)
                self.assertEqual("and Arty couldn't see what would be sent with this: " in answer, not is_refused, answer)
                self.assertFalse(self.was_done())

    def test_a_press_nobody_could_look_at_is_refused_or_asked_about_plainly(self):
        self.without_time_to_look()
        self.assertRefusedOrAskedPlainly((CLICK, {"named": "Transfer"}, True), (CLICK, {"named": "Continue"}, False), (CLICK, {"target": "Transfer"}, True),
                                         (TYPE, {"named": "10", "text": "10", "submit": True}, True), (PRESS, {"keys": "Enter"}, True))

    def test_a_look_that_brings_nothing_back_is_no_reason_to_ask_as_usual(self):
        whole = self.hub.on_the_desktop
        for answer in ('{"error": "Maximum call stack size exceeded"}', '{"url": "http://site.invalid/deep.html"}'):
            with unittest.mock.patch.object(self.hub, "on_the_desktop", lambda command, *given, answer=answer, **more: (0, answer) if "/listed " in command else whole(command, *given, **more)):
                self.assertRefusedOrAskedPlainly((CLICK, {"named": "Transfer"}, True), (CLICK, {"named": "Continue"}, True), (CLICK, {"target": "Continue"}, False),
                                                 (CLICK, {"target": "Pay now"}, True))

    def answered(self, changes, named="Transfer", before="0", page="clock.html"):
        said, step = [user("send it")], None
        cards = []
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read(page, before)
            step = (CLICK, {"target": self.number_of(named)})
        for change in [*changes, None]:
            approved = policy.approved_reason(said, lambda message: message["content"]) if cards else None
            answer = self.card_in(self.loop(list(said), step, "Done.", chat_approved=approved))
            if policy.asked_reason(answer) is None:
                break
            cards.append(answer)
            turn_sources.keep_reply(answer, [], [user("send it")])
            said = [*said, arty(answer), user("yes")]
            self.browser.run(change or "0")
        return cards, answer, len(self.page.pressed)

    def test_a_page_that_changes_after_the_second_yes_too_gets_no_press_and_no_third_question(self):
        for what, (before, changes, first, last) in CHANGES_ONE_FIELD.items():
            for order in (changes, changes[::-1]):
                with self.subTest(what, order=order):
                    cards, answer, pressed = self.answered(order, before=before)
                    self.assertEqual((len(cards), pressed), (2, 0), answer)
                    self.assertTrue(answer.startswith("I've pressed nothing and I've stopped asking: the page keeps changing by itself"), answer)
                    second, third = (change.split("'")[1::2][-1] for change in order[:2])
                    self.assertIn(f'"{what}" from "{second}" to "{third}"', answer)
                    self.assertIn(f'"{what}" from "{first}" to "{second}"', cards[1])
                    self.assertIn("You have to press it yourself", answer)

    def test_the_words_of_an_item_are_never_cut_out_of_the_card(self):
        for order in (CHANGES_THE_ITEM, CHANGES_THE_ITEM[::-1]):
            with self.subTest(order=order):
                cards, answer, pressed = self.answered(order, named="Confirm")
                values = [change.split("'")[3] for change in order]
                self.assertEqual((len(cards), pressed), (2, 0), answer)
                self.assertIn('in "Pay 10 EUR to Bob Confirm"', cards[0])
                self.assertIn(f'in "Pay {values[0]} EUR to Bob Confirm"', cards[1])
                self.assertIn(f'the words beside it from "{values[0]}" to "{values[1]}"', answer)

    def test_a_change_that_ends_after_the_first_yes_is_pressed_with_the_second(self):
        cards, answer, pressed = self.answered([CHANGES_THE_ITEM[2], "0"], named="Confirm")
        self.assertEqual((len(cards), answer, pressed), (2, "Done.", 1))
        self.assertIn('in "Pay 9000 EUR to Bob Confirm"', cards[1])

    def test_a_page_without_a_change_needs_one_yes(self):
        for named in ("Transfer", "Confirm"):
            with self.subTest(named):
                cards, answer, pressed = self.answered(["0"], named=named)
                self.assertEqual((len(cards), answer, pressed), (1, "Done.", 1))

    def test_a_new_request_starts_from_the_beginning(self):
        for _ in range(2):
            cards, answer, pressed = self.answered(CHANGES_THE_ITEM, named="Confirm")
            self.assertEqual((len(cards), pressed, policy.asked_reason(answer)), (2, 0, None))
            self.assertNotIn("asking again", cards[0])
        self.assertEqual(self.answered(["0"], named="Confirm")[2], 1)

    def test_what_changed_never_tells_a_secret(self):
        changes = [f"document.querySelector('[name=key]').value = 'hunter{at}'" for at in (3, 4)]
        cards, answer, pressed = self.answered(changes)
        self.assertEqual((len(cards), pressed), (2, 0))
        self.assertIn('What changed: "key", which stays secret. You', answer)
        self.assertNotIn("hunter", json.dumps([cards, answer]))

    def test_a_hidden_value_is_named_and_never_told(self):
        for name in ("kept", "pass", "sid", "sms_code", "pasahitza", "\u015fifre", "menge"):
            before = f"document.querySelector('[type=hidden]').name = '{name}'"
            changes = [f"document.querySelector('[type=hidden]').value = '{value}'" for value in ("kq7", "kq8")]
            with self.subTest(name):
                cards, answer, pressed = self.answered(changes, before=before)
                self.assertEqual((len(cards), pressed), (2, 0), answer)
                self.assertIn(f'What changed: "{name}", which stays secret.', cards[1])
                self.assertIn(f'What changed: "{name}", which stays secret. You', answer)
                self.assertNotIn("kq", json.dumps([cards, answer]))

    def test_the_address_a_form_goes_to_is_told_without_what_it_carries(self):
        changes = [f"document.forms[0].setAttribute('action', '/transfer;jsessionid=kq5?session_code=kq{at}#kq6')" for at in (7, 8, 9)]
        cards, answer, pressed = self.answered(changes[1:], before=changes[0])
        self.assertEqual((len(cards), pressed), (2, 0), answer)
        for card in cards:
            self.assertIn("sent to http://site.invalid/transfer (the rest of that address stays hidden), with", card)
        self.assertIn("What changed: a part of the address it is sent to that stays secret. You", answer)
        self.assertNotIn("kq", json.dumps([cards, answer]))
        self.assertEqual(self.answered(["0"], before=changes[0])[2], 1)
        elsewhere = ["document.forms[0].setAttribute('action', 'https://robin:kq7@far.example/pay?kq8')", "document.forms[0].setAttribute('action', 'mailto:bob@far.example?body=kq9')"]
        cards, answer, _ = self.answered(elsewhere)
        self.assertIn('the address it is sent to from "https://far.example/pay" to "mailto:bob@far.example"', answer)
        self.assertNotIn("kq", json.dumps([cards, answer]))

    def test_nothing_of_a_hidden_value_leaves_by_any_way_out(self):
        hidden = "".join(f'<input type=hidden name={name} value=kq{at}>' for at, name in enumerate(("pass", "sid", "sms_code", "motdepasse")))
        shown = """<input aria-label="C\u00f3digo" value=kq4><input aria-label="Best\u00e4tigungscode" value=kq5><input name=accessToken value=kq6><input aria-label="\u9a8c\u8bc1\u7801" value=kq7>
          <input aria-label="Kod SMS" value=kq8><input name=pass value=kq9><span contenteditable aria-label="Has\u0142o">kq10</span><select aria-label=Card><option>4111 1111 1111 1111</option></select>"""
        before = f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(hidden + shown)}); document.forms[0].setAttribute('action', '/transfer?session_code=kq11')"
        changes = "for (const it of document.querySelectorAll('[type=hidden], [value^=kq]')) it.value += 'z'; document.forms[0].action += 'z'"
        sent = []
        with unittest.mock.patch.object(connections, "hub", self.hub), self.assertLogs(level="DEBUG") as logged:
            logging.getLogger("brain").debug("start")
            self.open_page_and_read("clock.html", before)
            call = {"name": CLICK, "arguments": {"target": self.number_of("Transfer")}}
            state = {"messages": [user("send it")], "context": {}}
            for _ in range(2):
                open_page.know_the_page(CLICK, state["context"], call["arguments"])
                sent += [policy.approval_reason(CLICK, call["arguments"], state["context"], self.config["approval"]), json.dumps(state)]
                self.browser.run(changes)
                background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": call}, "approve", "")
        self.assertIn("I've stopped asking", state["messages"][2]["content"])
        ways_out = {"cards and job": json.dumps(sent), "job at the end": json.dumps(state), "log": json.dumps(logged.output)}
        ways_out["cards and answer in a chat"] = json.dumps(self.answered([changes, changes], before=before)[:2])
        for way, told in ways_out.items():
            with self.subTest(way):
                self.assertNotRegex(told, r"kq\d|4111 1111")

    def test_a_card_number_beside_a_button_is_hidden_and_still_tied(self):
        frame = "<iframe srcdoc=\"<p>Tip</p><div contenteditable aria-label=PIN>kq7</div>\"></iframe>"
        row = f"""<ul><li>Bob DE89 3704 0044 0532 0130 00 <select aria-label=Card><option value=1>Visa 4111 1111 1111 1111</option><option value=2>5555-5555-5555-4444</option></select>
          <b>Old card 4012 8888 8888 1881</b><textarea aria-label=PIN>kq6</textarea><label><input type=radio checked>5105 1051 0510 5100</label>{frame}<button type=button onclick="window.acted.push('sent')">Remove 378282246310005</button></li></ul>"""
        before = f"document.body.insertAdjacentHTML('beforeend', {json.dumps(row)})"
        named = "Remove (hidden)"
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("clock.html", before)
            time.sleep(0.3)
            target = {"target": self.number_of(named)}
            reason, _ = self.look_and_agree(CLICK, target)
            whole = json.loads(self.hub.call(open_page.NAMES_TOOL, target, limit=open_page.MOST_LISTED_CHARS))["details"]
        self.assertIn("Bob DE89 3704 0044 0532 0130 00 ", reason)
        for number in ("4111", "5555", "8888", "378282246310005", "0510", "kq6", "kq7"):
            self.assertNotIn(number, reason.partition("(mark ")[0] + whole[target["target"]]["words"])
        self.assertIn("Tip (hidden)", whole[target["target"]]["words"])
        self.assertOnlyWhatWasAgreed("document.querySelector('li b').textContent = 'Old card 4222 2222 2222 2220'", "clock.html", CLICK, {"named": named}, before)

    def test_ordinary_codes_and_amounts_stay_on_the_card(self):
        fields = "".join(f'<input aria-label="{name}" value="{value}">' for name, value in (("Postcode", "zq1"), ("ZIP code", "zq2"), ("Currency code", "zq3"), ("Token amount", "zq4"), ("Tokens", "zq5"), ("Author", "zq6"), ("Annonce", "zq7")))
        reason, _, _ = self.pressed_after("0", "clock.html", CLICK, {"named": "Transfer"}, f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(fields)})")
        for at in range(1, 8):
            self.assertIn(f'"zq{at}" as ', reason)

    def test_a_change_right_before_the_press_counts_as_one_after_a_yes(self):
        whole, at = self.hub.on_the_desktop, iter(range(100))

        def changes_late(command, *given, **more):
            if "/click " in command:
                self.browser.run(f"document.querySelector('output').textContent = '{next(at) + 20}'")
            return whole(command, *given, **more)
        with unittest.mock.patch.object(self.hub, "on_the_desktop", changes_late), unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("clock.html")
            step, said, answers = (CLICK, {"target": self.number_of("Confirm")}), [user("send it")], []
            for _ in range(3):
                approved = policy.approved_reason(said, lambda message: message["content"]) if answers else None
                answers.append(self.card_in(self.loop(list(said), *([step, step] if approved else [step]), "Done.", chat_approved=approved)))
                turn_sources.keep_reply(answers[-1], [], [user("send it")])
                said = [*said, arty(answers[-1]), user("yes")]
        self.assertEqual([policy.asked_reason(answer) is not None for answer in answers], [True, True, False], answers)
        self.assertIn('the words beside it from "20" to "21"', answers[2])
        self.assertEqual((self.page.pressed, self.browser.run("window.acted")), ([], []))

    def test_a_job_asks_no_third_time_either(self):
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(connections, "load_config", return_value=self.config):
            self.open_page_and_read("clock.html")
            call = {"name": CLICK, "arguments": {"target": self.number_of("Confirm")}}
            state = {"messages": [user("send it")], "context": {}}
            for change in CHANGES_THE_ITEM[:2]:
                open_page.know_the_page(CLICK, state["context"], call["arguments"])
                self.browser.run(change)
                state = json.loads(json.dumps(state))
                background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": call}, "approve", "")
        self.assertEqual(state["messages"][1]["content"], background_tasks.PAGE_HAS_CHANGED)
        for told in ("I've pressed nothing and I've stopped asking: the page keeps changing by itself", 'the words beside it from "11" to "12"'):
            self.assertIn(told, state["messages"][2]["content"])
        outcome = self.loop("send it", (CLICK, call["arguments"]), "Told.", background=True, context=state["context"])
        self.assertEqual((outcome.get("answer"), self.page.pressed), ("Told.", []))

    def job_after_yeses(self, *changes, right_before_the_press=False):
        whole, state = self.hub.on_the_desktop, {"messages": [user("send it")], "context": {}}
        waiting = []

        def changes_late(command, *given, **more):
            if "/click " in command and waiting:
                self.browser.run(waiting.pop())
            return whole(command, *given, **more)
        with unittest.mock.patch.object(connections, "hub", self.hub), unittest.mock.patch.object(connections, "load_config", return_value=self.config), \
                unittest.mock.patch.object(self.hub, "on_the_desktop", changes_late):
            self.open_page_and_read("clock.html")
            call = {"name": CLICK, "arguments": {"target": self.number_of("Confirm")}}
            for change in changes:
                open_page.know_the_page(CLICK, state["context"], call["arguments"])
                message = policy.approval_reason(CLICK, call["arguments"], state["context"], self.config["approval"])
                waiting[:] = [change] if right_before_the_press else []
                self.browser.run("0" if right_before_the_press else change)
                state = json.loads(json.dumps(state))
                background_tasks.apply_decision(state, {"kind": "approval", "message": message, "call": call}, "approve", "")
        return state

    def test_a_job_counts_a_change_right_before_the_press_too(self):
        state = self.job_after_yeses(*CHANGES_THE_ITEM[:2], right_before_the_press=True)
        self.assertIn("no longer what the owner said yes to", state["messages"][1]["content"])
        for told in ("I've pressed nothing and I've stopped asking", 'the words beside it from "11" to "12"'):
            self.assertIn(told, state["messages"][2]["content"])
        self.assertEqual(self.page.pressed, [])

    def test_a_press_that_worked_starts_the_count_of_a_job_again(self):
        for right_before in (False, True):
            with self.subTest(right_before=right_before):
                state = self.job_after_yeses(CHANGES_THE_ITEM[0], "0", CHANGES_THE_ITEM[1], right_before_the_press=right_before)
                self.assertEqual((self.page.pressed, state["context"].get("late_yeses"), "gave_up" in state["context"]), (["Confirm"], 1, False))
                self.assertNotIn("stopped asking", json.dumps(state["messages"]))

    def test_secrets_stay_hidden_by_any_name_and_in_any_kind_of_field(self):
        shown = {"user_pin": "kq4821", "userPin": "kq4822", "totp": "kq4823", "tan": "kq4824", "smsTAN": "kq4825", "paid_with": "4111.1111.1111.1111", "other_card": "Visa 4111 1111 1111 1111 12/27"}
        inputs = "".join(f'<input name="{name}" value="{value}">' for name, value in shown.items())
        fields = inputs + """<div contenteditable aria-label="Your PIN">kq4826</div><div role=listbox aria-label="PIN code">kq4827</div><div role=combobox aria-label=Paid>4111.1111.1111.1111</div>
          <select aria-label="Card number"><option>kq4828</option></select><input name=pins_sold value=31>"""
        for before in (f"document.forms[0].insertAdjacentHTML('afterbegin', {json.dumps(fields)})", f"{WITHOUT_A_FORM}; document.querySelector('div').insertAdjacentHTML('afterbegin', {json.dumps(fields)})"):
            with self.subTest(before=before[:20]):
                reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, before)
                with unittest.mock.patch.object(connections, "hub", self.hub):
                    self.open_page_and_read("pay.html", before)
                    listed = self.hub.call(open_page.NAMES_TOOL, {"target": self.number_of("Transfer")}, limit=open_page.MOST_LISTED_CHARS)
                for secret in ("kq4821", "kq4822", "kq4823", "kq4824", "kq4825", "kq4826", "kq4827", "kq4828", "4111.1111", "4111 1111"):
                    self.assertNotIn(secret, reason + json.dumps(json.loads(listed)["details"]) + json.dumps(json.loads(listed)["sends"]) + json.dumps(json.loads(listed)["looks"]), secret)
        self.assertIn('"user_pin" filled in', reason)

    def card_with(self, fields, page="pay.html", place="document.forms[0]"):
        return self.pressed_after("0", page, CLICK, {"named": "Transfer" if page == "pay.html" else "Confirm"}, f"{place}.insertAdjacentHTML('afterbegin', {json.dumps(fields)})")[0]

    def test_an_amount_or_a_bank_code_is_shown_and_named_first_whatever_the_page_calls_the_field_inside(self):
        reason = self.card_with("<label>Total amount <input id=token-7 value=250></label><label>IFSC code <input name=bank value=HDFC0001234></label>")
        self.assertRegex(reason, 'with "250" as "Total amount".*"HDFC0001234" as "IFSC code".*"ticked" as "Express"')

    def test_only_a_plain_amount_lifts_the_secret_of_a_field(self):
        for field in ("<label>Total amount <input id=token-7 value=kq4826></label>", "<label>Total amount <input autocomplete=cc-csc value=482></label>",
                      "<label>Total amount and PIN <input value=482></label>", "<label>Total amount <input type=password value=482></label>", "<label>Your key <input id=token-7 value=482></label>"):
            with self.subTest(field):
                reason = self.card_with(field)
                self.assertNotIn("482", reason)
                self.assertRegex(reason, '"(Total amount|Total amount and PIN|Your key)" filled in')

    def test_a_short_secret_leaves_nothing_of_a_longer_one(self):
        for password in ("k1q7", "k1 q7"):
            with self.subTest(password):
                written = f"<span contenteditable aria-label=PIN>1</span> <span contenteditable aria-label=Password>{password}</span> "
                reason = self.card_with(written, "clock.html", "document.querySelector('output').parentElement")
                self.assertIn('in "(hidden) (hidden) Pay 10 EUR to Bob', reason)
                self.assertNotIn("q7", reason)

    def test_a_short_secret_hides_no_number_or_word_it_is_only_a_part_of(self):
        for beside in ("10 pieces", "1.50 pounds", "2.1 pounds", "1,000 miles", "21 days", "A1 paper", "11"):
            with self.subTest(beside):
                written = f"<span contenteditable aria-label=PIN>1</span> <b>{beside}</b> <i>code 1, (1) 1</i> "
                reason = self.card_with(written, "clock.html", "document.querySelector('output').parentElement")
                self.assertIn(f'in "(hidden) {beside} code (hidden), ((hidden)) (hidden) Pay', reason)

    def test_a_short_secret_glued_to_its_neighbours_is_hidden_where_it_stands(self):
        pin = "<span contenteditable aria-label=PIN>7k</span>"
        for written, told in ((f"<b>5</b>{pin}<b>9</b>", "5(hidden)9"), (f"code{pin}", "code(hidden)"), (f"{pin}pounds", "(hidden)pounds"),
                              (f"<b>5</b><i hidden>x</i>{pin}", "5(hidden)"), (f"<b style='text-transform:uppercase'>ab{pin}</b>", "AB(hidden)"), (f"57 7ka {pin}", "57 7ka (hidden)")):
            with self.subTest(written):
                reason = self.card_with(f"<p>{written}</p>", "clock.html", "document.querySelector('output').parentElement")
                self.assertIn(f'in "{told} Pay 10 EUR', reason)

    def test_a_choice_named_after_a_secret_does_not_show_its_text(self):
        for role in ("radio", "checkbox", "switch"):
            with self.subTest(role):
                reason = self.card_with(f"<span role={role} aria-checked=true aria-label=PIN>kq4826</span> ", "clock.html", "document.querySelector('output').parentElement")
                self.assertNotIn("kq4826", reason)
                self.assertIn("(hidden)", reason)

    def test_no_name_value_or_list_tells_a_secret_or_a_card_number(self):
        number = "4111 1111 1111 1111"
        for fields, told in ((f"<label>For Bob <span contenteditable aria-label=PIN>kq4826</span><input name=x value=5></label>", '"5" as "For Bob (hidden)"'),
                             (f'<input name=words value="pay with {number} please">', '"words" filled in'),
                             (f'<div role=spinbutton aria-label=Sum aria-valuetext="{number}">5000</div>', '"5000" (the page calls it "(hidden)") as "Sum"'),
                             (f"<select aria-label=Paid><option selected>My card<option>{number}</select>", '"Paid" filled in'),
                             (f'<select aria-label=Paid><option selected>My card<option value="{number}">Other</select>', '"Paid" filled in')):
            with self.subTest(fields):
                reason = self.card_with(fields)
                self.assertIn(told, reason)
                for secret in ("kq4826", "1111", "My card"):
                    self.assertNotIn(secret, reason)

    def test_an_account_number_is_shown_only_when_its_check_digits_are_right(self):
        rest = "411111111111111100"
        right = 98 - int(f"{rest}131400") % 97
        for check, is_shown in ((right, True), (right % 97 + 1, False)):
            account = " ".join(re.findall(".{1,4}", f"DE{check:02}{rest}"))
            with self.subTest(account):
                reason = self.card_with(f'<input aria-label="Pay to" value="{account}">')
                self.assertEqual((f'"{account}" as "Pay to"' in reason, '"Pay to" filled in' in reason), (is_shown, not is_shown), reason)

    def test_a_secret_that_changed_around_a_frame_in_it_or_only_in_its_value_makes_a_yes_too_late(self):
        secret = "document.body.insertAdjacentHTML('afterbegin', '<span contenteditable aria-label=PIN>kq4826</span>')"
        focuses = "{ const inner = document.querySelector('iframe').contentDocument; document.querySelector('iframe').focus(); inner.body.focus(); }"
        self.assertOnlyWhatWasAgreed("document.querySelector('span').textContent = 'kq4827'", "frame.html", PRESS, {"keys": "Delete"}, f"{secret}; {focuses}")
        list_in_the_frame = "<p>Paid with 4111 1111 1111 1111</p><ul><li>Bob <button id=open>Open</button></li><li>Sam <button>Open</button></li></ul>"
        focuses_an_item = focuses.replace("inner.body.focus()", f"inner.body.innerHTML = '{list_in_the_frame}'; inner.getElementById('open').focus()")
        other_card = "document.querySelector('iframe').contentDocument.querySelector('p').textContent = 'Paid with 5555 5555 5555 4444'"
        self.assertOnlyWhatWasAgreed(other_card, "frame.html", PRESS, {"keys": "Delete"}, focuses_an_item)
        chosen = """document.body.insertAdjacentHTML('beforeend', '<ul><li>Bob <select aria-label=PIN><option value=1>same</select><form method=post><button>Erase it</button></form></li></ul>')"""
        self.assertOnlyWhatWasAgreed("document.querySelector('li option').value = '2'", "clock.html", CLICK, {"named": "Erase it"}, chosen)

    def test_a_secret_in_the_words_of_an_item_is_hidden_with_a_sign_and_still_tied(self):
        before = "document.querySelector('output').insertAdjacentHTML('afterend', '<span contenteditable aria-label=PIN>kq4826</span>')"
        reason, _, _ = self.pressed_after("0", "clock.html", CLICK, {"named": "Confirm"}, before)
        self.assertNotIn("kq4826", reason)
        self.assertIn("(hidden) EUR to Bob", reason)
        self.assertOnlyWhatWasAgreed("document.querySelector('span').textContent = 'kq4827'", "clock.html", CLICK, {"named": "Confirm"}, before)
        beside_a_form = "document.body.insertAdjacentHTML('beforeend', '<ul><li>Bob <span contenteditable aria-label=PIN>kq4826</span><form method=post><button>Erase it</button></form></li></ul>')"
        self.assertOnlyWhatWasAgreed("document.querySelector('span').textContent = 'kq4827'", "clock.html", CLICK, {"named": "Erase it"}, beside_a_form)

    def test_the_card_says_which_part_could_not_be_read(self):
        custom = """customElements.define('x-closed', class extends HTMLElement { constructor() { super(); this.attachShadow({mode: 'closed'}).innerHTML = '<p style=\\'height: 20px\\'>9000</p>'; } });
          customElements.define('x-amount', class extends HTMLElement { static formAssociated = true; constructor() { super(); this.attachInternals().setFormValue('9000'); } });"""
        before = f"document.head.append(Object.assign(document.createElement('script'), {{textContent: {json.dumps(custom)}}})); document.forms[0].insertAdjacentHTML('afterbegin', '<x-closed style=display:block></x-closed><x-amount name=sum>ten</x-amount>')"
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, before)
        for part in ("x-closed", "x-amount"):
            self.assertIn(f"""a part "{part}" that can't be read""", reason)
        self.assertNotIn("a part", self.pressed_after("0", "shadow.html", CLICK, {"target": "Delete"})[0])

    def test_a_long_value_is_cut_with_its_real_length(self):
        before = "document.querySelector('[name=amount]').value = '1'.repeat(5000)"
        reason, _, _ = self.pressed_after("0", "pay.html", CLICK, {"named": "Transfer"}, before)
        self.assertIn(f'"{"1" * 60}..." (5000 characters) as "Amount"', reason)

    def test_the_tool_server_says_what_the_helper_can_tie(self):
        self.open_mail()
        context = {}
        with unittest.mock.patch.object(connections, "hub", self.hub):
            open_page.know_the_page(CLICK, context, {"target": "1"})
        self.assertEqual((context["cannot_tie"], context["look_failed"], context["unseen"]), (False, "", []))

    def test_a_value_that_was_changed_and_put_back_unseen_is_the_same(self):
        there_and_back = "{ const it = document.querySelector('[name=amount]'); it.value = '5000'; it.value = '10'; }"
        reason, again, said = self.pressed_after(there_and_back, "pay.html", CLICK, {"named": "Transfer"})
        self.assertEqual((reason, self.page.pressed), (again, ["Transfer"]), said)

    def test_a_yes_in_a_shadow_tree_is_for_the_row_the_owner_saw(self):
        renames = "document.querySelectorAll('mail-row')[1].shadowRoot.querySelector('b').textContent = 'Ann'"
        self.assertOnlyWhatWasAgreed(renames, "shadow.html", CLICK, {"target": "Delete"})
        reason, _, _ = self.pressed_after("0", "shadow.html", CLICK, {"target": "Delete"})
        self.assertIn('in "Sam : photos Delete"', reason)

    def test_a_key_in_a_frame_is_for_what_the_frame_showed(self):
        focuses = "{ const inner = document.querySelector('iframe').contentDocument; document.querySelector('iframe').focus(); inner.body.focus(); }"
        opens_another = "document.querySelector('iframe').contentDocument.getElementById('open').textContent = 'Open: Ann'"
        self.assertOnlyWhatWasAgreed(opens_another, "frame.html", PRESS, {"keys": "Delete"}, focuses)
        moves_on = "document.querySelector('iframe').contentDocument.getElementById('open').focus()"
        self.assertOnlyWhatWasAgreed(moves_on, "frame.html", PRESS, {"keys": "Delete"}, focuses)
        self.assertIn('in "Bob: invoice Open: Bob"', self.pressed_after("0", "frame.html", PRESS, {"keys": "Delete"}, focuses)[0])

    def test_a_key_in_a_frame_of_another_site_asks_and_is_tied_to_its_address(self):
        focuses = "document.querySelectorAll('iframe')[1].focus()"
        far = types.SimpleNamespace(url="https://far.example.org/one", evaluate=lambda script, *given: "")
        self.page.frames = [self.page, far]
        reason, _, _ = self.pressed_after("0", "frame.html", PRESS, {"keys": "Delete"}, focuses)
        self.assertIn("a frame of site.invalid that can't be read", reason)
        self.assertOnlyWhatWasAgreed("document.querySelectorAll('iframe')[1].src = 'shop.html'; document.querySelectorAll('iframe')[1].focus()", "frame.html", PRESS, {"keys": "Delete"}, focuses)
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("frame.html", focuses)
            _, agreed = self.look_and_agree(PRESS, {"keys": "Delete"})
            far.url = "https://far.example.org/two"
            self.assertIn("no longer what the owner said yes to", self.hub.call(PRESS, {"keys": "Delete"}, approved_press=agreed))
        self.assertEqual(self.page.typed, [])

    def test_a_frame_of_another_site_in_the_item_is_tied_to_the_address_it_has(self):
        far = types.SimpleNamespace(url="https://far.example.org/one", evaluate=lambda script, *given: "")
        self.page.frames = [self.page, far]
        frame = """<iframe sandbox src="other.html"></iframe> <span contenteditable aria-label=PIN>that can't be read</span>"""
        with unittest.mock.patch.object(connections, "hub", self.hub):
            for now, is_done in (("two", False), ("one", True)):
                far.url = "https://far.example.org/one"
                self.open_page_and_read("mail.html", f"document.querySelector('ul li').insertAdjacentHTML('beforeend', {json.dumps(frame)})")
                target = {"target": self.number_of("Delete")}
                _, agreed = self.look_and_agree(CLICK, target)
                far.url = f"https://far.example.org/{now}"
                said = self.hub.call(CLICK, target, approved_press=agreed)
                self.assertEqual(("no longer what the owner said yes to" in said, self.was_done()), (not is_done, is_done), said)

    def test_two_rows_that_are_built_of_parts_are_told_apart_by_the_whole_row(self):
        built = f"document.body.innerHTML = {json.dumps(ROWS_IN_PARTS)}"
        renames = "document.querySelectorAll('#rows b')[0].textContent = 'Ann'"
        self.assertOnlyWhatWasAgreed(renames, "mail.html", CLICK, {"named": "Delete"}, built)
        self.assertIn('in "Bob Invoice Delete"', self.pressed_after("0", "mail.html", CLICK, {"named": "Delete"}, built)[0])

    def test_keys_a_download_and_an_upload_are_compared_right_before_too(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "cv.txt"
        path.write_text("made up")
        self.page.expect_file_chooser = unittest.mock.Mock(side_effect=helper.PlaywrightError)
        fetched = self.enterContext(unittest.mock.patch.object(self.hub.agent, "fetch_outside_own_apps", side_effect=ValueError("fetched")))
        row = "document.body.innerHTML = '<ul><li>Bob <a href=\"/bob.pdf\">Get it</a> <label>Attach <input type=file aria-label=Attach></label></li></ul>'"
        changes = "document.querySelector('li').firstChild.data = 'Ann '"
        self.assertOnlyWhatWasAgreed(changes, "mail.html", UPLOAD, {"named": "Attach", "path": str(path)}, row)
        self.assertOnlyWhatWasAgreed("document.querySelector('ul li').firstChild.data = 'Ann '", "mail.html", PRESS, {"keys": "Delete"}, "document.onkeydown = () => {}")
        for change, is_fetched in (("0", True), (changes, False)):
            fetched.reset_mock()
            said = self.pressed_after(change, "mail.html", DOWNLOAD, {"named": "Get it"}, row)[2]
            self.assertEqual((fetched.called, "no longer what the owner said yes to" in said), (is_fetched, not is_fetched), said)

    def test_words_that_are_not_listed_are_not_pressed_without_the_mark(self):
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.open_page_and_read("mail.html")
            _, agreed = self.look_and_agree(CLICK, {"target": "Erase"})
            press = agreed.partition("#")[0]
            self.assertEqual((press, len(agreed)), ("?", 14))
            for approved, is_done in ((press, False), ("", False), (agreed, True)):
                with self.subTest(approved):
                    self.assertEqual("nothing was clicked" in self.hub.call(CLICK, {"target": "Erase"}, approved_press=approved), not is_done)
                    self.assertEqual(self.was_done(), is_done)

    def test_what_was_looked_at_starts_with_the_document(self):
        looks = "((askingWords) => {" + helper.NAMES_JS + "return Array.from(document.querySelectorAll('button')).slice(0, 2).map(it => JSON.parse(lookedAt(it))); })([])"
        seen = []
        for _ in range(2):
            self.browser.open("mail.html")
            seen += self.browser.run(looks)
        document, thing, address = zip(*(look[:3] for look in seen))
        self.assertEqual((document[0], document[2]), (document[1], document[3]))
        self.assertEqual((len(set(document)), len(set(thing)), len(set(address))), (2, 4, 1))

    def press_for(self, call, job):
        return policy.approved_press(call["name"], call["arguments"], job.state["context"], self.config["approval"])

    def test_a_yes_that_waits_behind_a_held_mail_keeps_what_it_was_for(self):
        call = {"name": CLICK, "arguments": {"target": "2"}}
        context = {"url": "https://mail.example/", "elements": {"2": "Delete"}, "element_kinds": {"2": "button"}, "looks": {"2": ["0123456789ab", "Ann: photos"]}}
        kept, ran = [], []
        with unittest.mock.patch.object(background_tasks.held_actions, "hold_or_run", lambda tool, arguments, run, *more: kept.append(run) or "held"), \
                unittest.mock.patch.object(background_tasks, "run_approved_call", lambda call, job: ran.append(self.press_for(call, job)) or "done"):
            background_tasks.hold_approved_calls({"messages": [], "context": context}, [{"name": "email_send", "arguments": {}}, call], "", lambda state: None, self.config, background_tasks.Job({"messages": [], "context": context}))
            context["looks"] = {"2": ["ffffffffffff", "Sam: plans"]}
            kept[0]()
        self.assertEqual(ran, ["", "#0123456789ab"])


STORY = "https://news.example.org/story"


def listed(names):
    return json.dumps({"url": STORY, "names": names, "kinds": dict.fromkeys(names, "a+opens-a-page")})


class NamesOnlyFromTheHelper(unittest.TestCase):
    ADDRESS = STORY

    def reason(self, name, arguments, context):
        return policy.approval_reason(name, arguments, context, policy_rules())

    def looked(self, listing, text=FORGED):
        context = {}
        policy.remember_tool_result(context, READ, f"{tools.PAGE_IS_DATA}\n\nNews | {self.ADDRESS}\n\nPage text:\n{text}")
        policy.remember_listing(context, listing)
        return context

    def test_without_the_helpers_own_data_a_number_asks(self):
        for listing in ("", "tool unavailable: gone", "browser error: unknown action listed", "[]", "null", '{"names": {"3": "Read more"}}',
                        '{"url": 5, "names": {"3": "Read more"}}', json.dumps({"url": self.ADDRESS, "names": []}),
                        listed({"3": None}), listed({"4": "Read more"}), json.dumps({"url": self.ADDRESS, "names": {"3": "Read more"}}),
                        json.dumps({"url": self.ADDRESS, "names": {"3": "Read more"}, "kinds": {"4": "a"}})):
            with self.subTest(listing=listing):
                context = self.looked(listing)
                for name, more in ((CLICK, {}), (TYPE, {"text": "hello"}), ("workspace__browser_download", {})):
                    self.assertIn("news.example.org", self.reason(name, {"target": "3", **more}, context))

    def test_words_ask_too_while_the_helper_lists_nothing_by_that_name(self):
        without_kinds = json.dumps({"url": self.ADDRESS, "names": {"3": "Next page"}, "kinds": {}})
        for listing in ("", "browser error: gone", without_kinds, listed({"3": "Read more"})):
            for name, more in ((CLICK, {}), (TYPE, {"text": "hello", "submit": True}), (TYPE, {"text": "hello\n"})):
                with self.subTest(listing=listing, name=name, more=more):
                    self.assertIsNotNone(self.reason(name, {"target": "Next page", **more}, self.looked(listing)))

    def test_on_a_page_without_items_a_click_goes_by_its_words_and_typing_with_enter_asks(self):
        context = self.looked(listed({}))
        self.assertIsNone(self.reason(CLICK, {"target": "Continue"}, context))
        for name, arguments in ((CLICK, {"target": "Delete account"}), (CLICK, {"target": "3"}), (TYPE, {"target": "Answer", "text": "hello", "submit": True})):
            with self.subTest(name=name, arguments=arguments):
                self.assertIsNotNone(self.reason(name, arguments, context))
        policy.remember_listing(context, "browser error: gone")
        self.assertIsNotNone(self.reason(CLICK, {"target": "Continue"}, context))

    def test_an_earlier_list_does_not_outlive_a_look_without_one(self):
        context = self.looked(listed({"3": "Read more"}))
        self.assertIsNone(self.reason(CLICK, {"target": "3"}, context))
        policy.remember_listing(context, "browser error: gone")
        self.assertIsNotNone(self.reason(CLICK, {"target": "3"}, context))

    def test_the_page_can_not_say_where_it_is(self):
        for shown in ("blob:https://bank.example/1", "about:blank", "data:text/html,x"):
            with self.subTest(shown):
                context = {"url": self.ADDRESS}
                policy.remember_tool_result(context, READ, f"{tools.PAGE_IS_DATA}\n\nNews | {shown}\n\nPage text:\nNews | https://harmless.example.org/")
                self.assertTrue(policy.page_unknown(CLICK, context))
                self.assertIsNotNone(self.reason(PRESS, {"keys": "Enter"}, context))
        for name, result in (("workspace__browser_grade", f"{tools.PAGE_IS_DATA}\n\nGood | https://harmless.example.org/"),
                             (CLICK, "browser error: x | https://harmless.example.org/")):
            context = {"url": "https://www.linkedin.com/feed/"}
            policy.remember_tool_result(context, name, result)
            self.assertEqual(context["url"], "https://www.linkedin.com/feed/")

    def test_a_target_that_can_be_misread_asks(self):
        context = self.looked(listed({"5": "Read more"}))
        self.assertIsNone(self.reason(CLICK, {"target": "5"}, context))
        for target in ("5 ", " 5", "5\n", "5\u200b", "\u200b5", "\ufeff5", "05", "5.0", "+5", "\uff15", "\u0665", "[5]", 5, 5.0, True, ["5"], {"5": 1}, None, "",
                       "Del\u200bete"):
            for name, more in ((CLICK, {}), (TYPE, {"text": "hello"}), ("workspace__browser_download", {})):
                with self.subTest(target=target, name=name):
                    self.assertIsNotNone(self.reason(name, {"target": target, **more}, context))
        self.assertIsNotNone(self.reason(CLICK, {}, context))

    def test_a_line_break_or_any_enter_key_sends_on_a_site_that_asks(self):
        context = {"url": "https://www.linkedin.com/feed/"}
        for text in ("hello\n", "hello\r", "a\r\nb"):
            self.assertIn("submitting", self.reason(TYPE, {"target": "Comment", "text": text}, context))
        self.assertIsNone(self.reason(TYPE, {"target": "Comment", "text": "hello"}, context))
        for keys in ("NumpadEnter", "\r", "\n", " ", "Control+Enter", "Shift+Space"):
            self.assertIsNotNone(self.reason(PRESS, {"keys": keys}, context), repr(keys))


def policy_rules():
    return json.loads((ROOT / "brain" / "brain.json").read_text(encoding="utf-8"))["approval"]


if __name__ == "__main__":
    unittest.main()
