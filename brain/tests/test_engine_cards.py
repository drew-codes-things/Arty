import json
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import shelf_engine  # noqa: E402
from shelf_engine import BIG, FIRST_CARD, MAIN, SECOND_CARD, SPARE  # noqa: E402
from test_model_shelf import ShelfCase  # noqa: E402

import allow_cards  # noqa: E402
import engine_cards  # noqa: E402
import engine_extras  # noqa: E402
import engine_pulls  # noqa: E402
import settings_book  # noqa: E402
import settings_routes  # noqa: E402
import settings_versions  # noqa: E402

CARDS = "/api/model-cards"
SPLIT = [{"id": FIRST_CARD, "weight": 22}, {"id": SECOND_CARD, "weight": 10}]
AUTO, FILE = "auto", "file"
LOCKED_SECONDS = 1
UNUSED = "the card chosen in an app is not used: main_gpu"
FIRST_WORDS, SECOND_WORDS = "Card 1: Big Card", "Card 2: Small Card"


class CardsCase(ShelfCase):
    def setUp(self):
        super().setUp()
        self.engine.model_cards = {"note": "", "cards": [shelf_engine.choosable(FIRST_CARD, "Big Card", 24576, 20480, 23000),
                                                         shelf_engine.choosable(SECOND_CARD, "Small Card", 12288, None, 11000)],
                                   "models": [shelf_engine.on_card(MAIN, suggested={"gpu": FIRST_CARD, "split_mode": None, "why": "fits on this card"}),
                                              shelf_engine.on_card(SPARE, in_file=SECOND_CARD), shelf_engine.on_card(BIG, 30000, in_file=SPLIT)]}

    def of(self, name):
        return next(entry for entry in self.engine.model_cards["models"] if entry["model"] == name)

    def card(self, name):
        return self.entry(name)["card"]

    def ask_card(self, card, name=MAIN, **more):
        return self.shelf("POST", {"action": "choose_card", "model": name, "card": card, "via": "iphone", **more})

    def card_question(self, card, name=MAIN):
        status, answer = self.ask_card(card, name)
        self.assertEqual((status, answer["error"].get("type")), (409, "needs_approval"), answer)
        return answer["error"]

    def choose(self, card, name=MAIN):
        return self.ask_card(card, name, agreed=self.card_question(card, name)["agree"])

    def card_refusal(self, card, name=MAIN, **more):
        status, answer = self.ask_card(card, name, **more)
        self.assertGreaterEqual(status, 400, answer)
        self.assertNotEqual(answer["error"].get("type"), "needs_approval", answer)
        return status, answer["error"]["message"]

    def sent_choices(self):
        return self.engine.sent("POST", CARDS)

    def offered(self, name=MAIN):
        return [(choice["card"], choice["is_now"]) for choice in self.card(name)["choices"]]

    def leave_cards(self, count):
        self.engine.model_cards["cards"] = self.engine.model_cards["cards"][:count]

    def assert_waits_for_the_lock(self, work):
        done = threading.Thread(target=work, daemon=True)
        with engine_cards.change_lock:
            done.start()
            done.join(LOCKED_SECONDS)
            self.assertTrue(done.is_alive())
        done.join(shelf_engine.WAIT_SECONDS)
        self.assertFalse(done.is_alive())


class WhatIsShown(CardsCase):
    def test_each_model_says_its_card_who_set_it_whether_it_fits_and_the_suggestion(self):
        self.engine.chosen[BIG] = FIRST_CARD
        self.of(BIG).update(fits=False, fits_why="it needs 30000 MiB", waits_for_next_load=True)
        shown = {name: self.card(name) for name in (MAIN, SPARE, BIG)}
        self.assertEqual([(shown[name]["now"], shown[name]["set_by"], shown[name]["suggested"]) for name in (MAIN, SPARE, BIG)],
                         [("chosen automatically", "nobody, so it is automatic", "Card 1"), ("Card 2", "the engine's own file", "Card 2"),
                          ("Card 1", "an app", "Card 1")])
        self.assertEqual((shown[MAIN]["why"], shown[MAIN]["fits"], shown[MAIN]["waits"]), ("fits on this card", True, False))
        self.assertEqual((shown[BIG]["fits"], shown[BIG]["fits_why"], shown[BIG]["waits"]), (False, "it needs 30000 MiB", True))

    def test_the_choices_are_automatic_each_card_and_the_file_when_an_app_chose(self):
        self.engine.chosen[MAIN] = FIRST_CARD
        self.assertEqual(self.card(MAIN)["choices"], [{"card": AUTO, "words": "Automatic", "is_now": False}, {"card": FIRST_CARD, "words": FIRST_WORDS, "is_now": True},
                                                      {"card": SECOND_CARD, "words": SECOND_WORDS, "is_now": False},
                                                      {"card": FILE, "words": "The engine's own file", "is_now": False}])
        self.assertEqual([(choice["card"], choice["is_now"]) for choice in self.card(SPARE)["choices"]], [(AUTO, False), (FIRST_CARD, False), (SECOND_CARD, True)])
        listing = self.listing()
        self.assertEqual((listing["cards_how"], listing["no_card_choice"], listing["limits"]), (engine_cards.HOW_IN_AN_APP, "", []))

    def test_a_split_is_shown_and_not_offered(self):
        card = self.card(BIG)
        self.assertEqual((card["now"], card["set_by"]), ("split over Card 1 (69%) and Card 2 (31%)", "the engine's own file"))
        self.assertEqual([(choice["card"], choice["is_now"]) for choice in card["choices"]], [(AUTO, False), (FIRST_CARD, False), (SECOND_CARD, False)])
        for split in (SPLIT, {"id": FIRST_CARD}, None, 7, "", "a\nb"):
            self.assertEqual(self.card_refusal(split), (400, engine_cards.BAD_CARD))
        self.assertEqual(self.sent_choices(), [])

    def test_a_choice_the_engine_does_not_use_is_told_and_can_be_taken_back(self):
        self.of(SPARE)["note"] = "the card chosen in an app is not used: main_gpu"
        card = self.card(SPARE)
        self.assertEqual((card["note"], card["choices"][-1]["card"]), ("the card chosen in an app is not used: main_gpu", FILE))

    def test_a_card_without_an_id_is_not_offered(self):
        self.engine.model_cards["cards"][1]["id"] = None
        self.assertEqual([choice["card"] for choice in self.card(MAIN)["choices"]], [AUTO, FIRST_CARD])
        self.engine.model_cards["cards"][0]["id"] = None
        self.assertEqual((self.card(MAIN)["choices"], self.listing()["no_card_choice"], self.listing()["cards_how"]), ([], engine_cards.NO_IDS, ""))
        self.assertEqual(self.card_refusal(AUTO), (409, engine_cards.NO_IDS))

    def test_a_model_whose_choice_can_not_be_read_gets_no_choice(self):
        for more in ({"set_by": ["app"]}, {"set_by": "somebody"}, {"gpu": 7}, {"gpu": [{"id": FIRST_CARD, "weight": 0}]}, {"gpu": [7]}):
            with self.subTest(more=more), unittest.mock.patch.object(shelf_engine.ShelfHandler, "setting_of", lambda _self, entry, more=more: {"gpu": AUTO, "set_by": "app", **more}):
                self.assertEqual(self.card(MAIN)["choices"], [])
                self.assertEqual(self.card_refusal(FIRST_CARD), (404, engine_cards.MODEL_NOT_LISTED))

    def test_an_entry_without_a_usable_name_is_left_out(self):
        self.engine.model_cards["models"] += [shelf_engine.on_card(name) for name in (7, "a\nb", "", "x" * 400)]
        self.assertEqual(set(engine_cards.told().placed), {MAIN, SPARE, BIG})
        self.assertEqual(set(engine_cards.told().layout.use), {MAIN, SPARE, BIG})


class AStoredChoiceCanBeTakenBack(CardsCase):
    def test_a_choice_whose_card_is_gone_is_told_and_goes_back_with_one_card_or_none(self):
        for count in (1, 0):
            for choice in (AUTO, FILE):
                with self.subTest(count=count, choice=choice):
                    self.engine.chosen[MAIN] = SECOND_CARD
                    self.leave_cards(count)
                    self.assertEqual(self.offered(), [(AUTO, False), (FILE, False)])
                    self.assertEqual((self.card(MAIN)["now"], self.card(MAIN)["set_by"]), (f"a card that isn't there now ({SECOND_CARD})", "an app"))
                    self.assertEqual(self.listing()["no_card_choice"], "")
                    self.assertEqual(self.choose(choice), (200, {"done": True, "warning": ""}))
                    self.assertEqual(self.engine.chosen, {MAIN: AUTO} if choice == AUTO else {})

    def test_the_other_models_and_a_card_get_no_choice_then(self):
        self.engine.chosen[MAIN] = SECOND_CARD
        self.leave_cards(1)
        self.assertEqual(self.card(SPARE)["choices"], [])
        self.assertEqual(self.card_refusal(AUTO, SPARE), (409, engine_cards.ONE_CARD))
        self.assertEqual(self.card_refusal(FIRST_CARD), (409, engine_cards.ONE_CARD))
        self.assertEqual(self.sent_choices(), [])

    def test_a_choice_can_be_taken_back_when_no_card_has_an_id(self):
        self.engine.chosen[MAIN] = SECOND_CARD
        for card in self.engine.model_cards["cards"]:
            card["id"] = None
        self.assertEqual(self.offered(), [(AUTO, False), (FILE, False)])
        self.assertEqual(self.choose(FILE)[0], 200)

    def test_a_choice_the_engine_does_not_use_goes_to_automatic_or_the_file(self):
        for count in (2, 1):
            for choice in (AUTO, FILE):
                with self.subTest(count=count, choice=choice):
                    self.engine.chosen[MAIN], self.engine.unused[MAIN] = SECOND_CARD, UNUSED
                    self.leave_cards(count)
                    offered = self.offered()
                    self.assertEqual((offered[0], offered[-1]), ((AUTO, False), (FILE, False)))
                    self.assertEqual(self.choose(choice), (200, {"done": True, "warning": ""}))
                    self.assertEqual(self.engine.chosen, {MAIN: AUTO} if choice == AUTO else {})


class NothingToChoose(CardsCase):
    def test_one_card_or_none_is_told_in_one_sentence(self):
        for count, words in ((1, engine_cards.ONE_CARD), (0, engine_cards.NO_CARD)):
            with self.subTest(count=count):
                self.engine.model_cards["cards"] = self.engine.model_cards["cards"][:count]
                listing = self.listing()
                self.assertEqual((listing["no_card_choice"], listing["cards_how"], listing["cards_note"], listing["limits"]), (words, "", "", []))
                self.assertEqual(self.card(MAIN)["choices"], [])
                self.assertEqual(self.card_refusal(AUTO), (409, words))
        self.assertEqual(self.sent_choices(), [])

    def test_an_older_engine_shows_its_cards_without_a_choice_and_without_a_line_in_the_log(self):
        cards, self.engine.model_cards = self.engine.model_cards["cards"], None
        self.engine.layout = {**self.engine.layout, "note": "", "cards": cards, "models": [shelf_engine.placed(MAIN, AUTO, FIRST_CARD, "fits")]}
        with self.assertNoLogs(level="WARNING"):
            listing = self.listing()
        self.assertEqual((len(listing["cards"]), listing["cards_how"], listing["no_card_choice"], listing["limits"]), (2, engine_cards.HOW_IN_THE_FILE, "", []))
        self.assertEqual(self.card(MAIN), {"now": "chosen automatically", "suggested": "Card 1", "why": "fits"})
        self.assertEqual(self.card_refusal(FIRST_CARD), (409, engine_cards.HOW_IN_THE_FILE))

    def test_another_engine_that_tells_no_cards_breaks_nothing(self):
        self.engine.model_cards = None
        self.engine.raw = {"/api/gpu-layout": (404, {})}
        with self.assertNoLogs(level="WARNING"):
            listing = self.listing()
        self.assertEqual((len(listing["models"]), listing["cards"], listing["cards_how"], listing["no_card_choice"], len(listing["limits"])), (4, [], "", "", 1))
        self.assertEqual(self.card_refusal(FIRST_CARD)[0], 404)

    def test_an_answer_it_can_not_read_or_may_not_see_leaves_the_cards_shown(self):
        self.engine.layout = {**self.engine.layout, "note": "", "cards": self.engine.model_cards["cards"]}
        for raw, reason in (((200, b"<html>"), engine_pulls.ANOTHER_PROGRAM), ((200, {"cards": []}), engine_pulls.ANOTHER_PROGRAM),
                            ((200, {"cards": [], "models": 7}), engine_pulls.ANOTHER_PROGRAM), ((403, {"error": "this key may not manage"}), "this key may not manage")):
            with self.subTest(raw=raw):
                self.engine.raw = {CARDS: raw}
                listing = self.listing()
                self.assertEqual(len(listing["cards"]), 2)
                self.assertIn(reason, listing["cards_how"])
                self.assertIn(reason, self.card_refusal(FIRST_CARD)[1])


class Choosing(CardsCase):
    def test_it_asks_first_and_then_tells_the_engine(self):
        message = self.card_question(SECOND_CARD)["message"]
        for told in ("Use Card 2 (Small Card)", f'"{MAIN}"', "Now: chosen automatically, set by nobody", "the next time the model is loaded"):
            self.assertIn(told, message)
        self.assertNotIn("doesn't fit", message)
        self.assertEqual(self.sent_choices(), [])
        self.assertEqual(self.choose(SECOND_CARD), (200, {"done": True, "warning": ""}))
        self.assertEqual(self.sent_choices(), [{"model": MAIN, "gpu": SECOND_CARD}])
        self.assertEqual((self.card(MAIN)["now"], self.card(MAIN)["set_by"]), ("Card 2", "an app"))

    def test_automatic_and_back_to_the_file(self):
        self.assertIn("Let the engine choose", self.card_question(AUTO, SPARE)["message"])
        self.choose(AUTO, SPARE)
        self.assertIn("There it says: Card 2.", self.card_question(FILE, SPARE)["message"])
        self.choose(FILE, SPARE)
        self.assertEqual(self.sent_choices(), [{"model": SPARE, "gpu": AUTO}, {"model": SPARE, "gpu": FILE}])
        self.choose(FIRST_CARD)
        self.assertIn("It sets no card there", self.card_question(FILE)["message"])

    def test_the_question_says_when_the_card_is_too_small(self):
        self.assertIn("It doesn't fit there: it needs 31.5 GB and the card has room for 11.5 GB.", self.card_question(SECOND_CARD, BIG)["message"])

    def test_a_model_as_large_as_the_room_fits(self):
        self.of(MAIN)["needed_mb"] = self.engine.model_cards["cards"][1]["room_mb"]
        self.assertNotIn("doesn't fit", self.card_question(SECOND_CARD)["message"])
        self.of(MAIN)["needed_mb"] += 1
        self.assertIn("doesn't fit", self.card_question(SECOND_CARD)["message"])

    def test_one_choice_waits_for_the_other(self):
        code, answers = self.card_question(FIRST_CARD)["agree"], []
        self.assert_waits_for_the_lock(lambda: answers.append(self.ask_card(FIRST_CARD, agreed=code)))
        self.assertEqual(answers, [(200, {"done": True, "warning": ""})])

    def test_a_yes_counts_once_for_its_model_card_and_state(self):
        code = self.card_question(FIRST_CARD)["agree"]
        self.assertEqual(self.ask_card(SECOND_CARD, agreed=code)[1]["error"]["type"], "needs_approval")
        code = self.card_question(FIRST_CARD)["agree"]
        self.assertEqual(self.ask_card(FIRST_CARD, SPARE, agreed=code)[1]["error"]["type"], "needs_approval")
        code = self.card_question(FIRST_CARD)["agree"]
        self.engine.chosen[MAIN] = SECOND_CARD
        self.assertEqual(self.ask_card(FIRST_CARD, agreed=code)[1]["error"]["type"], "needs_approval")
        self.assertEqual(self.sent_choices(), [])
        code = self.card_question(FIRST_CARD)["agree"]
        self.assertEqual(self.ask_card(FIRST_CARD, agreed=code)[0], 200)
        self.assertEqual(self.ask_card(SECOND_CARD, agreed=code)[1]["error"]["type"], "needs_approval")
        self.assertEqual(len(self.sent_choices()), 1)

    def test_what_is_set_already_or_unknown_is_not_sent(self):
        self.assertEqual(self.card_refusal(AUTO), (409, engine_cards.SET_ALREADY))
        self.assertEqual(self.card_refusal(FILE), (409, engine_cards.SET_ALREADY))
        self.assertEqual(self.card_refusal("GPU-gone"), (409, engine_cards.CARD_GONE))
        self.assertEqual(self.card_refusal(FIRST_CARD, "other:7b"), (404, engine_cards.MODEL_NOT_LISTED))
        self.assertEqual(self.sent_choices(), [])

    def test_it_needs_the_switch_and_the_main_key(self):
        body = {"action": "choose_card", "model": MAIN, "card": FIRST_CARD, "via": "iphone"}
        self.assertEqual(self.shelf("POST", body, authorised=False)[0], 401)
        with unittest.mock.patch("brain.is_main_key", return_value=False), unittest.mock.patch("brain.is_device_key", return_value=True):
            self.assertEqual(self.shelf("POST", body)[0], 403)
        self.write_config({**self.config(), "settings_in_apps": False})
        self.assertEqual(self.card_refusal(FIRST_CARD), (403, settings_routes.why_not()))
        self.assertEqual(self.engine.heard, [])


class WhatTheEngineRefuses(CardsCase):
    def test_a_refusal_is_told_in_plain_words_and_leaves_no_record(self):
        for status, reason, told in ((409, "the card is gone", 'Nothing was changed. The engine says: "the card is gone"'),
                                     (400, "main_gpu does not go with gpu", 'Nothing was changed. The engine says: "main_gpu does not go with gpu"'),
                                     (403, "only from its own machine", "Nothing was changed. The engine doesn't let Arty do this. The engine says: \"only from its own machine\"")):
            with self.subTest(status=status):
                self.engine.choice_answer = (status, {"error": reason})
                code, answer = self.choose(FIRST_CARD)
                self.assertEqual((code, answer["error"]["message"]), (409, told))
        self.assertEqual(self.versions(), [])

    def test_a_card_that_went_after_the_question_is_not_sent(self):
        code = self.card_question(SECOND_CARD)["agree"]
        self.engine.model_cards["cards"].append(shelf_engine.choosable("GPU-third", "Third", 1000, 1000, 900))
        self.engine.model_cards["cards"].pop(1)
        self.assertEqual(self.card_refusal(SECOND_CARD, agreed=code), (409, engine_cards.CARD_GONE))
        self.assertEqual(self.sent_choices(), [])

    def test_an_answer_that_was_lost_is_looked_up_before_it_is_told(self):
        self.engine.choice_answer = (500, {"error": "broken pipe"})
        self.assertEqual(self.choose(FIRST_CARD), (200, {"done": True, "warning": ""}))
        self.assertEqual(len(self.versions()), 1)
        code = self.card_question(SECOND_CARD)["agree"]
        with unittest.mock.patch.object(engine_cards, "is_set_now", return_value=False):
            status, message = self.card_refusal(SECOND_CARD, agreed=code)
        self.assertEqual(status, 503)
        self.assertIn(engine_cards.NOT_KNOWN_WHETHER, message)
        self.assertNotIn(engine_cards.NOTHING_CHANGED, message)
        self.assertEqual(len(self.versions()), 1)

    def test_what_the_engine_adds_to_its_yes_is_told(self):
        self.engine.choice_answer, self.engine.keeps_choices = (200, {"note": "it is loaded on another card now"}), True
        self.assertEqual(self.choose(FIRST_CARD), (200, {"done": True, "warning": 'The engine says: "it is loaded on another card now"'}))

    def test_a_yes_without_the_change_is_not_told_as_a_change(self):
        same = {"model": MAIN, "gpu": AUTO, "set_by": "nothing"}
        for answer, told in (({"error": "no room to write"}, 'Nothing was changed. The engine says: "no room to write"'), ({}, engine_cards.NOTHING_CHANGED),
                             (same, engine_cards.NOTHING_CHANGED), ({"model": SPARE, "gpu": FIRST_CARD, "set_by": "app"}, engine_cards.NOTHING_CHANGED),
                             ({"error": "no room to write", "model": MAIN, "gpu": FIRST_CARD, "set_by": "app"}, 'Nothing was changed. The engine says: "no room to write"')):
            with self.subTest(answer=answer):
                self.engine.choice_answer = (200, answer)
                status, answered = self.choose(FIRST_CARD)
                self.assertEqual((status, answered.get("error", {}).get("message")), (409, told))
        self.assertEqual(self.versions(), [])

    def test_a_yes_that_names_the_model_and_the_card_needs_no_second_look(self):
        code = self.card_question(FIRST_CARD)["agree"]
        looks = len(self.engine.sent("GET", CARDS))
        self.assertEqual(self.ask_card(FIRST_CARD, agreed=code)[0], 200)
        self.assertEqual(len(self.engine.sent("GET", CARDS)), looks + 1)

    def test_a_yes_that_can_not_be_looked_up_is_told_as_not_known(self):
        self.engine.choice_answer = (200, {})
        code = self.card_question(FIRST_CARD)["agree"]
        with unittest.mock.patch.object(engine_cards, "placed_now", return_value=None, create=True):
            status, message = self.card_refusal(FIRST_CARD, agreed=code)
        self.assertEqual((status, message), (503, engine_cards.NOT_KNOWN_WHETHER))
        self.assertEqual(self.versions(), [])

    def test_a_choice_the_engine_keeps_and_does_not_use_is_told_as_not_known_with_its_reason(self):
        self.engine.unused[MAIN] = UNUSED
        status, answer = self.choose(FIRST_CARD)
        self.assertEqual((status, answer.get("error", {}).get("message")), (503, f'{engine_cards.NOT_KNOWN_WHETHER} The engine says: "{UNUSED}"'))
        self.assertEqual(self.versions(), [])

    def test_a_lost_answer_without_the_change_leaves_no_record(self):
        self.engine.choice_answer, self.engine.keeps_choices = (500, {"error": "broken pipe"}), False
        status, answer = self.choose(FIRST_CARD)
        self.assertEqual(status, 503, answer)
        self.assertIn(engine_cards.NOT_KNOWN_WHETHER, answer["error"]["message"])
        self.assertEqual(self.versions(), [])

    def test_an_engine_that_hangs_is_given_up_and_told_as_not_known(self):
        code = self.card_question(FIRST_CARD)["agree"]
        self.engine.hangs_at_a_choice = True
        self.patch(engine_cards, "CHOOSE_SECONDS", 0.3)
        self.patch(engine_cards, "LOOK_SECONDS", 1)
        self.assertEqual(self.card_refusal(FIRST_CARD, agreed=code), (503, f"{engine_extras.TOO_SLOW} {engine_cards.NOT_KNOWN_WHETHER}"))
        self.assertEqual((len(self.sent_choices()), self.versions()), (1, []))


class EarlierChanges(CardsCase):
    def test_a_change_is_listed_and_undone(self):
        self.choose(FIRST_CARD, SPARE)
        version = self.versions()[0]
        self.assertEqual((version["group_label"], version["source"], version["changes"]), ("Graphics cards", "app", [
            {"setting": "engine_card", "label": "Graphics card", "item": SPARE, "before": "the engine's own file (Card 2)", "after": "Card 1"}]))
        status, answer = self.undo(version["id"])
        self.assertEqual((status, answer["saved"], answer["warning"]), (200, True, ""))
        self.assertEqual(self.sent_choices()[-1], {"model": SPARE, "gpu": FILE})
        self.assertEqual((self.versions()[0]["source"], self.versions()[0]["undone"]), ("undo", version["id"]))
        self.assertEqual(self.undo(version["id"]), (400, {"error": {"message": settings_book.NOTHING_TO_UNDO}, "problems": {"version": settings_book.NOTHING_TO_UNDO}}))

    def test_an_undo_brings_back_a_split_and_an_earlier_card(self):
        self.engine.chosen.update({MAIN: SPLIT, SPARE: SECOND_CARD})
        for name, before in ((MAIN, SPLIT), (SPARE, SECOND_CARD)):
            self.choose(FIRST_CARD, name)
            self.assertEqual(self.undo(self.versions()[0]["id"])[0], 200)
            self.assertEqual(self.engine.chosen[name], before)

    def test_an_undo_still_works_when_only_one_card_is_left(self):
        self.choose(SECOND_CARD)
        self.engine.model_cards["cards"].pop()
        self.assertEqual(self.undo(self.versions()[0]["id"])[0], 200)
        self.assertEqual(self.engine.chosen, {})

    def test_an_undo_of_a_choice_the_engine_ignores_takes_it_out(self):
        self.choose(FIRST_CARD, SPARE)
        self.engine.unused[SPARE] = UNUSED
        version = self.versions()[0]["id"]
        plan = self.ask("POST", f"/versions/{version}/check", {})[1]
        self.assertEqual([(line["before"], line["after"]) for line in plan.get("changes", [])],
                         [("a choice the engine doesn't use, so the engine's own file (Card 2)", "the engine's own file (Card 2)")])
        self.assertEqual(self.undo(version)[0], 200)
        self.assertEqual((self.engine.chosen, self.versions()[0]["undone"]), ({}, version))
        self.assertEqual(self.undo(version)[0], 400)

    def test_an_undo_the_engine_does_not_carry_out_is_not_told_as_done(self):
        self.choose(FIRST_CARD)
        self.engine.choice_answer = (200, {})
        self.assertEqual(self.undo(self.versions()[0]["id"]), (409, {"error": {"message": engine_cards.NOTHING_CHANGED}}))
        self.assertEqual(len(self.versions()), 1)

    def test_an_undo_for_a_model_that_was_removed_is_told(self):
        self.choose(FIRST_CARD)
        self.engine.model_cards["models"].pop(0)
        self.assertEqual(self.undo(self.versions()[0]["id"]), (404, {"error": {"message": engine_cards.MODEL_NOT_LISTED}}))
        self.assertEqual(len(self.sent_choices()), 1)

    def test_an_undo_waits_for_a_choice(self):
        self.choose(FIRST_CARD)
        version, answers = self.versions()[0]["id"], []
        self.assert_waits_for_the_lock(lambda: answers.append(self.undo(version)[0]))
        self.assertEqual((answers, self.engine.chosen), ([200], {}))

    def test_an_undo_keeps_a_change_made_since_the_look(self):
        self.choose(FIRST_CARD)
        version = self.versions()[0]["id"]
        plan = self.ask("POST", f"/versions/{version}/check", {})[1]
        self.engine.chosen[MAIN] = SECOND_CARD
        status, answer = self.ask("POST", f"/versions/{version}/undo", {"revision": plan["revision"], "via": "iphone"})
        self.assertEqual((status, answer["type"], self.engine.chosen[MAIN]), (409, "changed_elsewhere", SECOND_CARD))

    def test_an_undo_the_engine_refuses_or_can_not_hear_is_told(self):
        self.choose(FIRST_CARD)
        version = self.versions()[0]["id"]
        self.engine.choice_answer = (409, {"error": "the card is gone"})
        self.assertEqual(self.undo(version), (409, {"error": {"message": 'Nothing was changed. The engine says: "the card is gone"'}}))
        self.point_at("http://127.0.0.1:9")
        self.assertEqual(self.undo(version), (503, {"error": {"message": engine_pulls.NOT_ANSWERING}}))
        self.write_config({**self.config(), "settings_in_apps": False})
        self.assertEqual(self.undo(version)[0], 403)

    def test_nothing_is_sent_while_the_record_can_not_be_read_and_a_full_disk_is_told(self):
        code = self.card_question(FIRST_CARD)["agree"]
        settings_versions.versions_file().parent.mkdir(parents=True, exist_ok=True)
        settings_versions.versions_file().write_text("{", encoding="utf-8")
        self.assertIn(settings_versions.UNREADABLE, self.card_refusal(FIRST_CARD, agreed=code)[1])
        self.assertEqual(self.sent_choices(), [])
        settings_versions.versions_file().unlink()
        code = self.card_question(FIRST_CARD)["agree"]
        with unittest.mock.patch.object(settings_versions, "write", side_effect=OSError(28, "full")), self.assertLogs("brain", "ERROR"):
            answer = self.ask_card(FIRST_CARD, agreed=code)
        self.assertEqual(answer, (200, {"done": True, "warning": settings_book.HISTORY_NOT_WRITTEN}))

    def test_the_change_names_the_app_it_came_from(self):
        code = self.card_question(FIRST_CARD)["agree"]
        self.assertEqual(self.ask_card(FIRST_CARD, agreed=code)[0], 200)
        self.assertEqual(self.versions()[0]["who"], allow_cards.SURFACES["iphone"])
        for via in ("somewhere", None):
            self.assertEqual(self.card_refusal(SECOND_CARD, via=via)[0], 403)

    def test_the_file_of_the_settings_stays_as_it_was(self):
        before = self.config()
        self.choose(FIRST_CARD)
        self.assertEqual(self.config(), before)
        self.assertNotIn(engine_cards.GROUP, json.dumps(self.ask("GET", "")[1]))


if __name__ == "__main__":
    unittest.main()
