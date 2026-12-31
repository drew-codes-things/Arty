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

from scripted_world import ScriptedWorld, arty, policy, user  # noqa: E402

import asked_calls  # noqa: E402
import click_rules  # noqa: E402
import model_levels  # noqa: E402
import turn_fixes  # noqa: E402
import turn_sources  # noqa: E402

READ, LISTED = "workspace__browser_read", "workspace__browser_listed"
CLICK, TYPE = "workspace__browser_click", "workspace__browser_type"
PRESS, UPLOAD, DOWNLOAD = "workspace__browser_press", "workspace__browser_upload", "workspace__browser_download"
SITE = "https://example.com/"
SAID = "click the 'Learn more' link and tell me the address you land on"
LINK, BUTTON, FIELD = "a", "button", "input:text"
ONE_LINK = [("Learn more", LINK)]
CYRILLIC_E = "\u0435"


def text_of(message):
    return message["content"]


class SameItem(ScriptedWorld):
    is_proven = False

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(model_levels, "is_proven", lambda model: self.is_proven)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.chats = 0
        self.hub.routes.update(dict.fromkeys((READ, LISTED, UPLOAD, DOWNLOAD), "x"))

    def show(self, items, address=SITE, **more):
        numbered = {str(number): item for number, item in enumerate(items, 1)}
        listing = {"url": address, "names": {number: name for number, (name, _) in numbered.items()},
                   "kinds": {number: kind for number, (_, kind) in numbered.items()}, "ties": click_rules.TIES, **more}
        self.hub.results.update({READ: f"Page: Example | {address}", LISTED: json.dumps(listing)})

    def done(self):
        return self.hub.changes()

    def ask(self, name, arguments):
        self.hub.calls.clear()
        self.chats += 1
        self.said = f"{SAID}, try {self.chats}"
        card = self.card_in(self.loop(self.said, (READ, {}), (name, arguments)))
        self.assertIn(policy.QUESTION_START, card)
        self.assertEqual(self.done(), [])
        return card

    def say_yes(self, card, name, arguments):
        chat = [user(self.said), arty(card), user("yes")]
        turn_sources.keep_reply(card, [], chat[:1])
        return self.loop(chat, (READ, {}), (name, arguments), "Done.", chat_approved=policy.approved_reason(chat, text_of))

    def after_a_yes(self, asked, called, before, now=None, name=CLICK, **more):
        self.show(*before)
        card = self.ask(name, {"target": asked, **more})
        self.show(*(now or before))
        return self.say_yes(card, name, {"target": called, **more})

    def assert_runs(self, *given, **more):
        self.after_a_yes(*given, **more)
        name = more.pop("name", CLICK)
        self.assertEqual(self.done(), [(name, {"target": given[1], **more})])

    def assert_asks_again(self, *given, **more):
        outcome = self.after_a_yes(*given, **more)
        self.assertEqual(self.done(), [])
        self.assertTrue(outcome["asks_approval"])
        self.assertIn(asked_calls.ASKED_AGAIN, outcome["answer"])


class TheNumberAndTheWords(SameItem):
    def test_they_are_one_target_when_the_page_lists_one_such_item(self):
        for asked, called in (("1", "Learn more"), ("Learn more", "1"), ("1", "learn  MORE"), ("learn more", "1")):
            with self.subTest(asked=asked, called=called):
                self.assert_runs(asked, called, (ONE_LINK,))

    def test_a_proven_model_needs_one_yes_too(self):
        self.is_proven = True
        for asked, called in (("2", "Delete"), ("Delete", "2")):
            with self.subTest(asked=asked):
                self.assert_runs(asked, called, ([("Home", LINK), ("Delete", BUTTON)],))

    def test_typing_and_uploading_go_by_the_same_rule(self):
        page = ([("Send", BUTTON), ("Answer", FIELD)],)
        for name, more in ((TYPE, {"text": "bye", "submit": True}), (UPLOAD, {"path": "~/projects/cv.pdf"})):
            for asked, called in (("2", "Answer"), ("Answer", "2")):
                with self.subTest(name=name, asked=asked):
                    self.assert_runs(asked, called, page, name=name, **more)

    def test_another_text_or_file_still_asks_again(self):
        self.show([("Answer", FIELD)])
        for name, shown, other in ((TYPE, {"text": "bye"}, {"text": "hello"}), (UPLOAD, {"path": "~/a.pdf"}, {"path": "~/b.pdf"})):
            with self.subTest(name=name):
                self.say_yes(self.ask(name, {"target": "1", **shown}), name, {"target": "Answer", **other})
                self.assertEqual(self.done(), [])

    def test_a_client_that_sends_the_whole_chat_needs_one_yes(self):
        self.show(ONE_LINK)
        said = [user(SAID)]
        card = self.chat(said, (READ, {}), (CLICK, {"target": "1"}))[0]
        self.assertIn(policy.QUESTION_START, card)
        self.assertEqual(self.done(), [])
        self.chat([*said, arty(card), user("yes")], (READ, {}), (CLICK, {"target": "Learn more"}), "You land on example.org.")
        self.assertEqual(self.done(), [(CLICK, {"target": "Learn more"})])


class ACorrectedMessage(SameItem):
    def assert_one_yes_is_enough(self, *call):
        with turn_fixes.for_turn(turn_fixes.Fix("click it", True, ())):
            card = self.ask(*call)
        self.say_yes(card, *call)
        self.assertEqual(self.done(), [call])

    def test_a_step_on_a_page_needs_one_yes(self):
        self.show([("Delete", BUTTON), ("Answer", FIELD), ("Report", LINK)], focus={"name": "Answer", "enter": ""})
        for call in ((CLICK, {"target": "Delete"}), (CLICK, {"target": "1"}), (TYPE, {"target": "Answer", "text": "bye"}),
                     (UPLOAD, {"target": "Answer", "path": "~/projects/cv.pdf"}), (PRESS, {"keys": "Enter"}), (DOWNLOAD, {"target": "Report"})):
            with self.subTest(call=call):
                self.assert_one_yes_is_enough(*call)


class WhatIsNotProven(SameItem):
    def test_two_items_of_one_name_ask_again(self):
        for kind in (LINK, BUTTON):
            for asked, called in (("1", "Learn more"), ("Learn more", "1"), ("1", "2"), ("2", "Learn more")):
                with self.subTest(kind=kind, asked=asked, called=called):
                    self.assert_asks_again(asked, called, ([("Learn more", kind), ("learn more", kind)],))

    def test_a_number_that_is_not_listed_asks_again(self):
        for page in (([],), ([("Home", LINK)],)):
            for asked, called in (("7", "Learn more"), ("Learn more", "7")):
                with self.subTest(page=page, asked=asked):
                    self.assert_asks_again(asked, called, page)

    def test_a_page_without_a_listing_gets_no_press_and_no_question(self):
        self.show(ONE_LINK)
        del self.hub.routes[LISTED]
        for target in ("1", "Learn more"):
            with self.subTest(target=target):
                outcome = self.loop(SAID, (READ, {}), (CLICK, {"target": target}), "Done.")
                self.assertEqual(self.done(), [])
                self.assertFalse(outcome.get("asks_approval"))
                self.assertIn(policy.NOT_DONE_TOO_OLD, str(self.state["messages"]))

    def test_a_part_of_a_name_is_not_the_name(self):
        for asked, called in (("1", "Learn"), ("Learn", "1")):
            with self.subTest(asked=asked):
                self.assert_asks_again(asked, called, (ONE_LINK,))
        self.assert_runs("1", "Learn more", ([*ONE_LINK, ("Learn more about us", LINK)],))

    def test_steps_asked_together_count_as_the_same_items_only_when_each_is_proven(self):
        context = {}
        policy.remember_listing(context, json.dumps({"url": SITE, "names": {"1": "Learn more"}, "kinds": {"1": LINK}}))
        proven, unproven = (CLICK, {"target": "Learn more"}), (CLICK, {"target": "7"})
        self.assertTrue(asked_calls.item_mark_of("both", [proven, proven], context))
        for calls in ([proven, unproven], [unproven, proven]):
            with self.subTest(calls=calls):
                self.assertEqual(asked_calls.item_mark_of("both", calls, context), "")

    def test_a_changed_listing_asks_again(self):
        moved = ([("Home", LINK), *ONE_LINK],)
        for asked, called in (("1", "Learn more"), ("Learn more", "2"), ("1", "1"), ("1", "2")):
            with self.subTest(asked=asked, called=called):
                self.assert_asks_again(asked, called, (ONE_LINK,), moved)

    def test_an_item_whose_name_changed_asks_again(self):
        for called in ("1", "Learn more", "Delete all"):
            with self.subTest(called=called):
                self.assert_asks_again("1", called, (ONE_LINK,), ([("Delete all", LINK)],))

    def test_an_item_of_the_approved_name_on_another_page_asks_again(self):
        for asked, called in (("1", "Learn more"), ("Learn more", "1"), ("1", "1"), ("Learn more", "Learn more")):
            with self.subTest(asked=asked, called=called):
                self.assert_asks_again(asked, called, (ONE_LINK,), (ONE_LINK, "https://other.example/"))

    def test_typing_into_a_field_of_that_name_on_another_page_asks_again(self):
        page = [("Answer", FIELD)]
        for asked, called in (("1", "1"), ("1", "Answer"), ("Answer", "Answer")):
            with self.subTest(asked=asked, called=called):
                self.assert_asks_again(asked, called, (page,), (page, f"{SITE}other"), name=TYPE, text="bye")

    def test_letters_that_only_look_alike_ask_again(self):
        fake = f"L{CYRILLIC_E}arn more"
        for asked, called in (("1", fake), (fake, "1")):
            with self.subTest(asked=asked):
                self.assert_asks_again(asked, called, (ONE_LINK,))
        self.assert_asks_again("Learn more", "1", (ONE_LINK,), ([(fake, LINK)],))

    def test_a_download_asks_again_because_the_helper_finds_its_words_another_way(self):
        self.assert_asks_again("1", "Learn more", (ONE_LINK,), name=DOWNLOAD)

    def test_words_for_typing_must_name_a_field(self):
        self.assert_asks_again("1", "Learn more", ([("Learn more", BUTTON)],), name=TYPE, text="bye")


class TheVeryCallThatMeansSomethingElseNow(SameItem):
    def test_a_number_of_another_item_with_the_same_name_asks_again(self):
        rows = [("Anna", LINK), ("Delete", BUTTON), ("Ben", LINK), ("Delete", BUTTON)]
        for name, more in ((CLICK, {}), (UPLOAD, {"path": "~/projects/cv.pdf"})):
            for is_proven in (False, True):
                with self.subTest(name=name, is_proven=is_proven):
                    self.is_proven = is_proven
                    self.assert_asks_again("4", "4", (rows,), ([*rows[:2], ("Cleo", LINK), rows[3]],), name=name, **more)
                    self.assert_runs("4", "4", (rows,), ([("Zoe", LINK), *rows[1:]],), name=name, **more)

    def test_a_row_reaches_from_the_button_before_to_the_next_one(self):
        rows = [("Anna", LINK), ("Delete", BUTTON), ("Ben", LINK), ("Delete", BUTTON), ("Cleo", LINK)]
        self.assert_runs("2", "2", (rows,), ([*rows[:4], ("Zoe", LINK)],))
        self.assert_asks_again("2", "2", (rows,), ([*rows[:2], ("Zoe", LINK), *rows[3:]],))

    def test_a_number_in_the_row_that_changed_asks_again(self):
        bills = [[(f"Invoice {number}", LINK), ("Delete", BUTTON)] for number in (5, 6, 7)]
        self.assert_asks_again("2", "2", ([*bills[0], *bills[1]],), ([*bills[1], *bills[2]],))

    def test_a_target_that_is_no_text_is_only_ever_itself(self):
        context = {}
        policy.remember_listing(context, json.dumps({"url": SITE, "names": {"1": "Learn more"}, "kinds": {"1": LINK}}))
        for target in (["1"], {"1": "1"}, 1, None):
            with self.subTest(target=target):
                self.assertEqual(policy.only_item(CLICK, {"target": target}, context), "")
                self.assertEqual(policy.what_a_call_is_about(CLICK, {"target": target}, context)[0], SITE)

    def test_a_link_that_became_a_button_asks_again(self):
        self.assert_asks_again("1", "1", (ONE_LINK,), ([("Learn more", BUTTON)],))

    def test_a_key_pressed_in_another_place_asks_again(self):
        self.show(ONE_LINK, focus={"name": "Answer", "enter": ""})
        card = self.ask(PRESS, {"keys": "Enter"})
        for address, field in ((SITE, "Search"), (f"{SITE}other", "Answer")):
            with self.subTest(address=address, field=field):
                self.show(ONE_LINK, address, focus={"name": field, "enter": ""})
                self.assertIn(asked_calls.ASKED_AGAIN, self.say_yes(card, PRESS, {"keys": "Enter"})["answer"])
                self.assertEqual(self.done(), [])
                self.show(ONE_LINK, focus={"name": "Answer", "enter": ""})
                card = self.ask(PRESS, {"keys": "Enter"})
        self.show(ONE_LINK, focus={"name": "Answer", "enter": ""})
        self.say_yes(self.ask(PRESS, {"keys": "Enter"}), PRESS, {"keys": "Enter"})
        self.assertEqual(self.done(), [(PRESS, {"keys": "Enter"})])


if __name__ == "__main__":
    unittest.main()
