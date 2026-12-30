import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from proven_model import setUpModule  # noqa: F401
from scripted_world import ScriptedWorld, connections, user

import background_tasks
import brain
import open_page
import policy

READ, TYPE, LISTED = "workspace__browser_read", "workspace__browser_type", "workspace__browser_listed"
CLICK, PRESS, UPLOAD = "workspace__browser_click", "workspace__browser_press", "workspace__browser_upload"
SENDING = {"target": "2", "text": "bye", "submit": True}
DELETES, UNKNOWN = "+enter=Delete%20account", "+enter=?"


def page_with(enter, site="tools.example.org"):
    address = f"https://{site}/me"
    listing = {"url": address, "names": {"2": "Answer", "3": "Delete account"}, "kinds": {"2": f"input:text{enter}", "3": "button"}}
    return {READ: f"Tools | {address}", LISTED: json.dumps(listing)}


class APressAfterAYes(ScriptedWorld):
    def on_a_page(self, enter, site="tools.example.org"):
        self.hub.results.update(page_with(enter, site))
        self.hub.routes.update({READ: "x", LISTED: "x"})

    def typed(self):
        return [(arguments, press) for (name, arguments), press in zip(self.hub.calls, self.hub.approved_presses) if name == TYPE]

    def test_one_yes_is_enough_and_goes_along_with_the_press_it_was_for(self):
        for enter, press, told in ((DELETES, "Delete%20account", 'Enter presses "Delete account"'), (UNKNOWN, "?", "does not say what Enter does")):
            for site in ("tools.example.org", "mail.google.com"):
                with self.subTest(enter=enter, site=site):
                    self.on_a_page(enter, site)
                    self.hub.calls.clear()
                    self.hub.approved_presses.clear()
                    card = self.card_in(self.loop("say bye there", (READ, {}), (TYPE, SENDING)))
                    self.assertIn(told, card)
                    self.assertEqual(self.typed(), [])
                    self.assertEqual(self.approve("say bye there", (READ, {}), (TYPE, SENDING)).get("answer"), "Done.")
                    self.assertEqual(self.typed(), [(SENDING, press)])

    def test_a_page_that_changed_after_the_yes_asks_again(self):
        self.on_a_page(UNKNOWN)
        kept = self.loop
        def changed(*steps, chat_approved=None, **more):
            if chat_approved:
                self.on_a_page(DELETES)
            return kept(*steps, chat_approved=chat_approved, **more)
        with unittest.mock.patch.object(self, "loop", changed):
            self.assertIn('Enter presses "Delete account"', self.card_in(self.approve("say bye there", (READ, {}), (TYPE, SENDING))))
        self.assertEqual(self.typed(), [])

    def test_a_press_nobody_had_to_agree_to_goes_alone(self):
        self.on_a_page("+searches")
        self.loop("say bye there", (READ, {}), (TYPE, SENDING), "Done.")
        self.assertEqual(self.typed(), [(SENDING, "")])


class OneYesIsOnePress(ScriptedWorld):
    def on_an_invoice(self, address):
        listing = {"url": address, "names": {"3": "Delete"}, "kinds": {"3": "button"}}
        self.hub.results.update({READ: f"Invoice | {address}", LISTED: json.dumps(listing)})
        self.hub.routes.update({READ: "x", LISTED: "x"})

    def clicked(self):
        return [arguments for name, arguments in self.hub.calls if name == CLICK]

    def after_a_yes_on(self, asked_on, pressed_on, *steps):
        self.on_an_invoice(asked_on)
        kept = self.loop

        def moved(*given, chat_approved=None, **more):
            if chat_approved:
                self.on_an_invoice(pressed_on)
            return kept(*given, chat_approved=chat_approved, **more)
        self.hub.calls.clear()
        with unittest.mock.patch.object(self, "loop", moved):
            return self.approve("tidy up", (READ, {}), *steps)

    def test_a_yes_holds_for_the_address_it_was_given_on(self):
        site, long = "https://shop.example.org", "/very" * 40
        for asked_on, pressed_on in ((f"{site}/invoice/1", f"{site}/invoice/2"), (f"{site}/invoice?id=1", f"{site}/invoice?id=2"),
                                     (f"{site}/#/invoice/1", f"{site}/#/invoice/2"), (f"{site}{long}/1", f"{site}{long}/2"),
                                     (f"{site}/invoice", f"{site}:8443/invoice"),
                                     (f"{site}/Ab", f"{site}/aB"), (f"{site}/bill", "http://shop.example.org/bill")):
            with self.subTest(asked_on):
                outcome = self.after_a_yes_on(asked_on, pressed_on, (CLICK, {"target": "3"}))
                self.assertRegex(self.card_in(outcome), r'clicking "Delete" on (http://)?shop\.example\.org')
                self.assertEqual(self.clicked(), [])
                self.after_a_yes_on(asked_on, asked_on, (CLICK, {"target": "3"}))
                self.assertEqual(self.clicked(), [{"target": "3"}])

    def test_a_yes_presses_once(self):
        address = "https://shop.example.org/invoice/1"
        self.after_a_yes_on(address, address, (CLICK, {"target": "3"}), (CLICK, {"target": "3"}))
        self.assertEqual(self.clicked(), [{"target": "3"}])


class WhatAYesNames(unittest.TestCase):
    RULES = json.loads((Path(brain.__file__).parent / "brain.json").read_text())["approval"]

    def on(self, site="tools.example.org", **more):
        page = json.loads(page_with(DELETES, site)[LISTED])
        context = {}
        policy.remember_listing(context, json.dumps({**page, **more}))
        return context

    def reason(self, name, arguments, context):
        return policy.approval_reason(name, arguments, context, self.RULES)

    def test_a_yes_to_enter_names_the_place_and_the_button(self):
        for focus, told in (({"name": "Answer", "enter": "Delete%20account"}, 'pressing Enter in "Answer", where Enter presses "Delete account", on mail.google.com/me'),
                            ({"name": "Answer", "enter": "?"}, 'pressing Enter in "Answer", where the page does not say what Enter does, on mail.google.com/me'),
                            ({"name": "Answer", "enter": ""}, 'pressing Enter in "Answer" on mail.google.com/me'),
                            (None, "pressing Enter on mail.google.com/me"), ("odd", "pressing Enter on mail.google.com/me")):
            with self.subTest(focus):
                self.assertEqual(self.reason(PRESS, {"keys": "Enter"}, self.on("mail.google.com", focus=focus)), told)

    def test_a_yes_to_an_upload_names_the_field(self):
        self.assertEqual(self.reason(UPLOAD, {"target": "2", "path": "/tmp/cv.pdf"}, self.on()), 'uploading /tmp/cv.pdf with "Answer" on tools.example.org/me')

    def test_only_a_yes_to_words_that_are_not_listed_lets_the_helper_look_for_them(self):
        for name, more in ((CLICK, {}), (UPLOAD, {"path": "/tmp/cv.pdf"})):
            for target, press in (("Delete account", ""), ("3", ""), ("delete everything", "?")):
                with self.subTest(name=name, target=target):
                    self.assertEqual(policy.approved_press(name, {"target": target, **more}, self.on(), self.RULES), press)

    def test_words_ask_on_a_page_that_moved_and_not_on_one_without_items(self):
        nothing = {"names": {}, "kinds": {}}
        self.assertIsNone(self.reason(CLICK, {"target": "Continue"}, self.on(**nothing)))
        self.assertIsNotNone(self.reason(CLICK, {"target": "Continue"}, self.on(**nothing, moved=True)))


class StillTheSameThing(unittest.TestCase):
    def agreed_then(self, name=CLICK, arguments=None, routes=(READ, LISTED), **more):
        before = json.loads(page_with(DELETES)[LISTED])
        context = {}
        policy.remember_listing(context, json.dumps(before))
        hub = unittest.mock.Mock(routes=dict.fromkeys(routes, "x"))
        hub.call.return_value = json.dumps({**before, **more})
        with unittest.mock.patch.object(connections, "hub", hub):
            return open_page.is_as_agreed({"name": name, "arguments": arguments or {"target": "3"}}, context)

    def test_the_same_name_at_another_address_is_not_what_was_agreed(self):
        self.assertTrue(self.agreed_then())
        for address in ("https://tools.example.org/you", "https://bank.example/me"):
            with self.subTest(address):
                self.assertFalse(self.agreed_then(url=address))

    def test_a_number_of_another_row_is_not_what_was_agreed(self):
        rows, kinds = {"1": "Anna", "2": "Delete", "3": "Ben", "4": "Delete"}, dict.fromkeys("1234", "button")
        context, now = {}, {"url": "https://tools.example.org/me", "names": rows, "kinds": kinds}
        policy.remember_listing(context, json.dumps(now))
        hub = unittest.mock.Mock(routes={LISTED: "x"})
        for names, is_same in ((rows, True), ({**rows, "3": "Cleo"}, False)):
            hub.call.return_value = json.dumps({**now, "names": names})
            with self.subTest(names), unittest.mock.patch.object(connections, "hub", hub):
                self.assertIs(open_page.is_as_agreed({"name": CLICK, "arguments": {"target": "4"}}, context), is_same)

    def test_enter_in_another_place_is_not_what_was_agreed(self):
        for name, arguments in ((PRESS, {"keys": "Enter"}), (CLICK, {"target": "3"})):
            with self.subTest(name):
                self.assertFalse(self.agreed_then(name, arguments, focus={"name": "Answer", "enter": "Delete%20account"}))

    def test_without_the_tool_for_names_an_older_list_does_not_count(self):
        self.assertFalse(self.agreed_then(routes=(READ,)))
        context = {}
        policy.remember_listing(context, page_with("")[LISTED])
        with unittest.mock.patch.object(connections, "hub", unittest.mock.Mock(routes={READ: "x"})):
            open_page.know_the_page(CLICK, context)
        self.assertEqual((context["elements"], context["element_kinds"], context["has_no_items"]), ({}, {}, False))
        self.assertIsNotNone(policy.approval_reason(CLICK, {"target": "2"}, context, WhatAYesNames.RULES))


class APressAfterTheYesToAJob(ScriptedWorld):
    def pressed_after(self, seen, then, name=TYPE, arguments=SENDING):
        state = {"messages": [user("say bye there")], "context": {}}
        self.hub.calls.clear()
        self.hub.routes.update({READ: "x", LISTED: "x"})
        with unittest.mock.patch.object(connections, "hub", self.hub):
            self.hub.results.update(seen)
            open_page.know_the_page(name, state["context"])
            self.hub.results.update(then)
            background_tasks.apply_decision(state, {"kind": "approval", "message": "x", "call": {"name": name, "arguments": arguments}}, "approve", "")
        return (name, arguments) in self.hub.calls, state["messages"][-1]["content"] == background_tasks.PAGE_HAS_CHANGED

    def test_the_same_page_is_pressed(self):
        self.assertEqual(self.pressed_after(page_with(DELETES), page_with(DELETES)), (True, False))

    def test_another_address_with_the_same_items_is_not_pressed(self):
        self.assertEqual(self.pressed_after(page_with(DELETES), page_with(DELETES, "other.example.org")), (False, True))

    def test_an_item_that_became_something_else_at_the_same_address_is_not_pressed(self):
        renamed = page_with(DELETES)
        renamed[LISTED] = renamed[LISTED].replace("Answer", "Card number")
        for then in (page_with("+enter=Pay%20now"), renamed):
            with self.subTest(then=then[LISTED]):
                self.assertEqual(self.pressed_after(page_with(DELETES), then), (False, True))


class TheWordsForTheDesktopApp(unittest.TestCase):
    def test_only_an_app_with_a_browser_of_its_own_is_told_the_words(self):
        rules = {"approval": {"commit_words": ["post", "reserve"], "money_words": ["buy"]}}
        offered = [{"type": "function", "function": {"name": "computer_look"}}, {"type": "function", "function": {"name": brain.OWN_BROWSER_CLICK}}]
        with unittest.mock.patch.object(connections, "load_config", return_value=rules):
            self.assertEqual(brain.own_browser_words(offered), {"asking_words": ["buy", "post", "reserve"]})
            for others in (None, [], offered[:1], ["odd"]):
                self.assertEqual(brain.own_browser_words(others), {})

    def test_a_tool_called_over_the_api_with_a_yes_takes_the_press_along(self):
        handler, sent = object.__new__(brain.Handler), []
        page = page_with(DELETES)
        hub = unittest.mock.Mock(routes={TYPE: "x", READ: "x", LISTED: "x"}, tools=[])
        hub.call.side_effect = lambda name, arguments, **more: sent.append((name, {beside: value for beside, value in more.items() if beside != "limit"})) or page.get(name, "done")
        with unittest.mock.patch.object(connections, "hub", hub), unittest.mock.patch.object(handler, "send_json") as answered, \
                unittest.mock.patch.object(brain.tool_sandbox, "refusal", return_value=""), \
                unittest.mock.patch.object(connections, "load_config", return_value=json.loads((Path(brain.__file__).parent / "brain.json").read_text())):
            handler.call_tool(TYPE, {"arguments": SENDING})
            self.assertEqual((answered.call_args.args[0], [name for name, _ in sent]), (409, [READ, LISTED]))
            handler.call_tool(TYPE, {"arguments": SENDING, "approved": True})
        self.assertEqual(sent[-1], (TYPE, {"approved_press": "Delete%20account"}))


if __name__ == "__main__":
    unittest.main()
