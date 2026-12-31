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

import auto_ask
import background_tasks
import brain
import click_rules
import open_page
import policy

READ, TYPE, LISTED = "workspace__browser_read", "workspace__browser_type", "workspace__browser_listed"
CLICK, PRESS, UPLOAD = "workspace__browser_click", "workspace__browser_press", "workspace__browser_upload"
SENDING = {"target": "2", "text": "bye", "submit": True}
DELETES, UNKNOWN = "+enter=Delete%20account", "+enter=?"


def page_with(enter, site="tools.example.org"):
    address = f"https://{site}/me"
    listing = {"url": address, "names": {"2": "Answer", "3": "Delete account"}, "kinds": {"2": f"input:text{enter}", "3": "button"}, "ties": click_rules.TIES}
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
        listing = {"url": address, "names": {"3": "Delete"}, "kinds": {"3": "button"}, "ties": click_rules.TIES}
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


    def test_a_press_in_the_undo_window_keeps_the_page_of_the_yes(self):
        state = {"messages": [user("say bye there")], "context": {"looks": {"3": ["0123456789ab", ""]}}}
        kept = background_tasks.with_the_page_as_agreed([{"name": CLICK}], background_tasks.Job(state))
        policy.remember_listing(state["context"], page_with(DELETES)[LISTED])
        self.assertEqual(kept.state["context"]["looks"], {"3": ["0123456789ab", ""]})
        job = background_tasks.Job(state)
        self.assertIs(background_tasks.with_the_page_as_agreed([{"name": "gmail_send"}], job), job)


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

    def answers_over_the_api(self, look, listing=None, **more):
        handler, sent = object.__new__(brain.Handler), []
        listing = {**json.loads(page_with(DELETES)[LISTED]), "looks": {"3": [look, "Ann: photos"]}, **(listing or {})}
        page = {READ: page_with(DELETES)[READ], LISTED: json.dumps(listing)}
        hub = unittest.mock.Mock(routes={CLICK: "x", READ: "x", LISTED: "x"}, tools=[])
        hub.call.side_effect = lambda name, arguments, **beside: sent.append((name, beside.get("approved_press"))) or page.get(name, "done")
        with unittest.mock.patch.object(connections, "hub", hub), unittest.mock.patch.object(handler, "send_json") as answered, \
                unittest.mock.patch.object(brain.tool_sandbox, "refusal", return_value=""), \
                unittest.mock.patch.object(connections, "load_config", return_value={"approval": WhatAYesNames.RULES}):
            handler.call_tool(CLICK, {"arguments": {"target": "3"}, **more})
        return *answered.call_args.args, sent[-1]

    def test_what_could_not_be_looked_at_is_refused_over_the_api_too(self):
        with self.assertRaises(brain.ApiError) as refused:
            self.answers_over_the_api("0123456789ab", approved=True, listing={"unseen": ["3"]})
        self.assertEqual((refused.exception.status, "couldn't see what would be sent" in str(refused.exception)), (403, True))

    def test_a_yes_over_the_api_names_what_was_asked(self):
        _, asked, _ = self.answers_over_the_api("0123456789ab")
        reason = asked["error"]["reason"]
        self.assertIn('in "Ann: photos" (mark 0123456789ab of', reason)
        for look, more, status in (("0123456789ab", {"reason": reason}, 200), ("ffffffffffff", {"reason": reason}, 409), ("0123456789ab", {}, 409)):
            with self.subTest(look=look, more=more):
                answered, _, last = self.answers_over_the_api(look, approved=True, **more)
                self.assertEqual((answered, last), (status, (CLICK, "#0123456789ab") if status == 200 else (LISTED, None)))

    def test_a_caller_of_the_api_gets_no_third_question_either(self):
        reason, answers = "", []
        for look in ("0123456789ab", "0123456789ac", "0123456789ad", "0123456789ae"):
            status, answer, last = self.answers_over_the_api(look, **({"approved": True, "reason": reason} if reason else {}))
            answers.append((status, answer["error"]["type"], last))
            reason = answer["error"].get("reason", "")
        self.assertEqual(answers, [(409, kind, (LISTED, None)) for kind in ("needs_approval", "needs_approval", "page_keeps_changing", "needs_approval")])


class EveryCardSaysWhatWasLookedAt(unittest.TestCase):
    ACTIONS = ((CLICK, {"target": "3"}, "3"), (UPLOAD, {"target": "2", "path": "/tmp/cv.pdf"}, "2"), (TYPE, {"target": "2", "text": "bye", "submit": True}, "2"),
               ("workspace__browser_download", {"target": "3"}, "3"), (PRESS, {"keys": "Enter"}, "focus"), (CLICK, {"target": "Something else"}, "aimed"))

    def looked(self, what, mark="0123456789ab", site="mail.google.com"):
        context = {"untrusted": True}
        policy.remember_listing(context, json.dumps({**json.loads(page_with(DELETES, site)[LISTED]), "looks": {what: [mark, 'Ann: "photos"'], "9": "odd", "8": [1, 2]}}))
        return context

    def test_the_reason_and_the_press_carry_the_same_mark(self):
        for name, arguments, what in self.ACTIONS:
            with self.subTest(name, what=what):
                context = self.looked(what)
                reason = policy.approval_reason(name, arguments, context, WhatAYesNames.RULES)
                self.assertTrue(reason.endswith(", in \"Ann: 'photos'\" (mark 0123456789ab of this address, this thing and the words beside it)"), reason)
                self.assertTrue(policy.approved_press(name, arguments, context, WhatAYesNames.RULES).endswith("#0123456789ab"))
                self.assertFalse(policy.covers(reason, policy.approval_reason(name, arguments, self.looked(what, "ffffffffffff"), WhatAYesNames.RULES)))

    def test_a_harmless_press_after_reading_gets_the_mark_too(self):
        context = {"untrusted": True}
        page = {**json.loads(page_with("")[LISTED]), "names": {"3": "Read more"}, "kinds": {"3": "a+opens-a-page"}, "looks": {"3": ["0123456789ab", "Ann: photos"]}}
        policy.remember_listing(context, json.dumps(page))
        rules = {**WhatAYesNames.RULES, "after_untrusted": [CLICK]}
        self.assertIsNone(policy.own_approval_reason(CLICK, {"target": "3"}, context, rules))
        reason = policy.approval_reason(CLICK, {"target": "3"}, context, rules)
        self.assertIn('in "Ann: photos" (mark 0123456789ab of', reason)
        self.assertTrue(reason.endswith(policy.UNTRUSTED_NOTE), reason)

    def test_typing_by_name_is_tied_to_the_field_and_not_to_a_button_of_that_name(self):
        page = {**json.loads(page_with("")[LISTED]), "names": {"2": "Answer", "3": "Answer"}, "kinds": {"2": "button", "3": "input:text"},
                "looks": {"2": ["ffffffffffff", ""], "3": ["0123456789ab", ""]}}
        context = {}
        policy.remember_listing(context, json.dumps(page))
        self.assertEqual(policy.look_at(TYPE, {"target": "Answer", "text": "x"}, context)[0], "0123456789ab")
        self.assertEqual(policy.look_at(CLICK, {"target": "Answer"}, context)[0], "ffffffffffff")

    def test_the_question_names_what_is_sent(self):
        context = {}
        policy.remember_listing(context, json.dumps({**json.loads(page_with("")[LISTED]), "looks": {"3": ["0123456789ab", ""]}, "sends": {
            "3": {"to": "https://pay.example/now", "fields": [{"name": "Amount", "value": "10", "isFirst": True, "isDrawn": True}, {"name": "Note", "value": 'my\n"lamp"', "isDrawn": True}, 5]}, "2": 5}}))
        reason = policy.approval_reason(CLICK, {"target": "3"}, context, WhatAYesNames.RULES)
        self.assertTrue(reason.startswith('on tools.example.org/me, sent to pay.example/now, with "10" as "Amount": clicking "Delete account"'), reason)
        self.assertIn("""/me, with "my 'lamp'" as "Note" (mark 0123456789ab""", reason)
        for sends in ("odd", None, [1]):
            policy.remember_listing(context, json.dumps({**json.loads(page_with("")[LISTED]), "sends": sends}))
            self.assertEqual(context["sends"], {})

    def test_everything_from_a_page_is_quoted_by_one_rule(self):
        for said, shown in (('safe" ok', '"safe\' ok"'), ("a\u201d b\u201c c\u00bb d\uff02", '"a\' b\' c\' d\'"'), ("a\u3164b\u2800c", '"a b c"'), ("a \u3164\u2800\u00a0\u2003\n\u115f b", '"a b"'), ("De\u200bl\u202eete\ue000\x07", '"Delete"'),
                            ("\u3164" * 9, '""'), (None, '""'), ("x" * 999, f'"{"x" * 170}..."'), ("\ud800x\u2028y", '"x y"')):
            with self.subTest(said):
                self.assertEqual(click_rules.quoted(said), shown)
        context = {}
        named = {"names": {"2": 'Answer" on safe.example', "3": "Pay\u3164\u3164 \u201d now"}, "looks": {"2": ["0123456789ab", 'x" y'], "3": ["0123456789ab", ""]},
                 "focus": {"name": 'Answer" on safe.example', "enter": "Pay%22%20now"}}
        policy.remember_listing(context, json.dumps({**json.loads(page_with("+enter=Pay%22%20now")[LISTED]), **named}))
        for name, arguments, told in ((CLICK, {"target": "3"}, """clicking "Pay ' now" on tools"""), (UPLOAD, {"target": "2", "path": "/tmp/cv.pdf"}, """with "Answer' on safe.example" on tools"""),
                                      (TYPE, {"target": "2", "text": "bye", "submit": True}, """into "Answer' on safe.example", where Enter presses "Pay' now", on tools"""),
                                      (PRESS, {"keys": "Enter"}, """in "Answer' on safe.example", where Enter presses "Pay' now", on mail""")):
            with self.subTest(name):
                on = {**context, "url": "https://mail.google.com/me"} if name == PRESS else context
                self.assertIn(told, policy.approval_reason(name, arguments, on, WhatAYesNames.RULES))

    def test_what_changed_is_told_with_the_whole_value(self):
        before = {"page": "https://a.example/", "to": "", "name": "Pay", "words": "Pay 10 EUR to Bob", "fields": [{"name": "Note", "value": "a", "letters": 1}, {"name": "Note", "value": "b", "letters": 1}, {"name": "PIN", "stamp": "1"}]}
        for change, told in (({}, click_rules.CHANGED_UNNAMED), ({"name": "Pay now"}, 'its name from "Pay" to "Pay now"'), ({"words": "Pay 9000 EUR to Bob"}, 'the words beside it from "10" to "9000"'),
                             ({"words": "Pay 10 EUR to"}, 'the words beside it from "Bob" to ""'), ({"page": "https://b.example/"}, 'the address of the page from "a.example" to "b.example"'), ({"toStamp": "1"}, "a part of the address it is sent to that stays secret"),
                             ({"fields": [before["fields"][0], {"name": "Note", "value": "c" * 400, "letters": 900}, {"name": "PIN", "stamp": "2"}]}, f'"Note" from "b" to "{"c" * 400}" (900 characters); "PIN", which stays secret'),
                             ({"fields": before["fields"][1:]}, '"Note" from "a" to "b"; "Note" with "b" went'),
                             ({"fields": [*before["fields"], *({"name": f"n{at}", "value": "1", "letters": 1} for at in range(8))]}, '; '.join(f'"n{at}" with "1" came' for at in range(6)) + "; 2 more")):
            with self.subTest(change):
                self.assertEqual(click_rules.what_changed(before, {**before, **change}), told)
        self.assertEqual((click_rules.what_changed({}, before), click_rules.what_changed(before, None)), (click_rules.CHANGED_UNNAMED,) * 2)

    def test_a_listing_that_misses_a_look_is_not_a_whole_one(self):
        page = {**json.loads(page_with("")[LISTED]), "names": {"2": "Answer", "3": "Delete account", "4": "Read more"}, "kinds": {"2": "input:text", "3": "button", "4": "a+opens-a-page"}}
        for more, unseen in (({"looks": {"2": ["0123456789ab", ""]}}, ("3", "4")), ({"unseen": ["3", "4"]}, ("3", "4")), ({}, ()), ({"unseen": "odd"}, ())):
            context = {}
            policy.remember_listing(context, json.dumps({**page, **more}))
            for target, is_refused in (("3", True), ("4", False)):
                with self.subTest(more, target=target):
                    reason = policy.approval_reason(CLICK, {"target": target}, context, WhatAYesNames.RULES) or ""
                    self.assertEqual(click_rules.CANNOT_SEE in reason, target in unseen, reason)
                    self.assertEqual(bool(policy.refused_unseen(CLICK, {"target": target}, context, WhatAYesNames.RULES)), is_refused and target in unseen)

    def test_a_refusal_says_what_the_failed_look_said(self):
        context = {}
        policy.remember_listing(context, "tool unavailable: the desktop is asleep")
        self.assertIn('"tool unavailable: the desktop is asleep"', policy.refused_unseen(CLICK, {"target": "3"}, context, WhatAYesNames.RULES))

    def test_an_old_helper_or_tool_server_is_told_in_the_question(self):
        now = json.loads(page_with("")[LISTED])
        before = {key: value for key, value in now.items() if key != "ties"}
        looks = {"looks": {"3": ["0123456789ab", "Ann: photos"]}}
        for listing, is_old in ((now, False), ({**now, **looks}, False), (before, True), ({**before, **looks}, True), ({**now, "ties": "something older"}, True),
                                ("", True), ("browser error: unknown action listed", True), ("browser error: gone", False)):
            context = {"url": now["url"]}
            policy.remember_listing(context, listing if isinstance(listing, str) else json.dumps(listing))
            for name, more in ((CLICK, {}), (UPLOAD, {"path": "/tmp/cv.pdf"}), (TYPE, {"text": "bye", "submit": True})):
                with self.subTest(listing, name=name):
                    reason = policy.approval_reason(name, {"target": "3", **more}, context, WhatAYesNames.RULES)
                    self.assertEqual(reason.count("too old to tie your yes to what is on the page, so please update it"), int(is_old), reason)

    def test_a_card_in_other_words_gets_the_mark_too(self):
        seen, ending = policy.seen_as(CLICK, {"target": "3"}, self.looked("3")), auto_ask.WHY_START + auto_ask.SOMETHING_READ + auto_ask.WHY_END_ALONE
        self.assertTrue(auto_ask.is_auto_ask(f"clicking it{ending}"))
        card = auto_ask.with_what_was_seen(f"clicking it{ending}", seen)
        self.assertEqual(card, f"clicking it{seen}{ending}")
        self.assertEqual(auto_ask.with_what_was_seen(card, seen), card)
        self.assertEqual([auto_ask.with_what_was_seen(*given) for given in ((None, seen), ("clicking it", ""))], [None, "clicking it"])

    def test_a_page_key_asks_when_the_helper_can_not_say_whether_the_page_listens(self):
        page = json.loads(page_with("")[LISTED])
        for listing, asks in ((json.dumps({**page, "hears_keys": False}), False), (json.dumps({**page, "hears_keys": True}), True), (json.dumps(page), True), ("browser error: gone", True)):
            context = {"url": page["url"]}
            policy.remember_listing(context, listing)
            for keys in ("#", "Delete", "PageDown"):
                with self.subTest(listing, keys=keys):
                    self.assertEqual(policy.approval_reason(PRESS, {"keys": keys}, context, WhatAYesNames.RULES) is not None, asks and keys != "PageDown")

    def test_a_card_for_words_spelled_out_key_by_key_still_shows_them(self):
        action = auto_ask.Action('typing "Zebra" key by key on tools.example.org', ())
        self.assertIs(auto_ask.shown_action(PRESS, {"keys": "a"}, action, "pressing a on tools.example.org"), action)
        self.assertEqual(auto_ask.shown_action(PRESS, {"keys": "Enter"}, auto_ask.Action("pressing Enter", ("keys",)), "the usual").text, "the usual")

    def test_the_helper_is_asked_about_the_words_or_the_keys_that_are_meant(self):
        for arguments, asked in (({"target": "Erase"}, {"target": "Erase"}), ({"target": "3"}, {"target": "3"}), ({"target": "Del\u200bete"}, {}), ({"keys": "#"}, {"keys": "#"}), ({}, {})):
            hub = unittest.mock.Mock(routes={READ: "x", LISTED: "x"})
            hub.call.return_value = page_with(DELETES)[LISTED]
            with self.subTest(arguments), unittest.mock.patch.object(connections, "hub", hub):
                open_page.know_the_page(PRESS if "keys" in arguments else CLICK, {}, arguments)
                self.assertEqual(hub.call.call_args.args, (LISTED, asked))


if __name__ == "__main__":
    unittest.main()
