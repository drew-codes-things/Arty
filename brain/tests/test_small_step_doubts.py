import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import auto_ask  # noqa: E402
import background_tasks  # noqa: E402
import calendar_feed  # noqa: E402
import kept_origin  # noqa: E402
import meetings  # noqa: E402
import named_note  # noqa: E402
import personal  # noqa: E402
import prompting  # noqa: E402
import small_steps  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402
import undo  # noqa: E402
import web_app_tools  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_small_steps import (CLEAR, DINNER, GARAGE, GYM, LUNCH, MUST_ASK, MUST_RUN, OAT, PLANTS, REPORT, SOAP, VET, VET_ON_MONDAY, WEDNESDAY, Kept, end, moment, move, on,  # noqa: E402
                              situation, tick)
from scripted_world import user  # noqa: E402

EN, DE, FR, ES = "English", "German", "French", "Spanish"
CAFE, JABON, KAESE = tick("caf\u00e9 au lait"), tick("jab\u00f3n"), tick("K\u00e4se")
RENDEZ_VOUS, CENA, ZAHNARZT = 5, 6, 7
NICE = move("", title="Nice")
OAT_MILK = tick("oat milk")
GARAGE_TOMORROW = "Remind me tomorrow at 5pm to call the garage."


def add(name, *items):
    return "list_add", {"list": name, "items": list(items)}


def enter(title, when, **more):
    return "calendar_add", {"title": title, "when": when, **more}


def remind(text, when, **more):
    return "schedule_task", {"reminder_text": text, "when": when, **more}


RUNS = (
    (FR, ("Raye le caf\u00e9 au lait de ma liste.",), CAFE), (ES, ("Tacha el jab\u00f3n de mi lista.",), JABON),
    (EN, ("Tick the caf\u00e9 au lait off my shopping list.",), CAFE), (EN, ("Take the milk off my shopping list, thanks.",), tick("milk")),
    (EN, ("Got milk and bread, tick them off.",), tick("milk", "bread")), (EN, ("Remove the tent from my packing list.",), tick("tent", name="packing")),
    (EN, ("I've got the candles, cross them off my party list.",), tick("candles", name="party")), (EN, ("Move the vet to Wednesday at 11am.",), move("Wednesday at 11am")),
    (EN, ("Shift the vet to Wednesday, please.",), WEDNESDAY), (EN, ("Rename lunch with Jo to brunch with Jo.",), move("", LUNCH, title="Brunch with Jo")),
    (EN, ("Cancel the plants reminder.",), end(PLANTS)), (EN, ("Did it. Cancel the garage reminder.",), end(GARAGE)),
    (EN, ("Called the garage, cancel the reminder.",), end(GARAGE)), (EN, ("We watered the plants, cancel that reminder.",), end(PLANTS)),
    (EN, ("Cancel my garage reminder and add soap to my shopping list.",), end(GARAGE)), (EN, (GARAGE_TOMORROW, "Cancel that."), end(GARAGE)),
    (EN, (OAT, "No, I meant soya milk."), OAT_MILK), (EN, (OAT, "Whoops, make it soya milk."), OAT_MILK), (EN, (OAT, "Sorry, I wanted almond milk instead."), OAT_MILK),
    (EN, (OAT, "Soya milk instead of oat milk, please."), OAT_MILK), (EN, (OAT, "No, it's soya milk."), OAT_MILK), (EN, (VET_ON_MONDAY, "No, Wednesday."), WEDNESDAY),
    (EN, (VET_ON_MONDAY, "Hold on, I meant Wednesday at 10am."), WEDNESDAY), (EN, (VET_ON_MONDAY, "Not Monday, Wednesday."), WEDNESDAY),
    (EN, (VET_ON_MONDAY, "Sorry, I meant the doctor."), move("", title="Doctor")),
    (EN, ("Add wine to my shopping list.",), add("shopping", "wine")), (EN, ("Add gloves to my packing list.",), add("packing", "gloves")), (EN, ("Add tea.",), add("shopping", "tea")),
    (EN, ("Put lunch in my calendar every Friday at noon.",), enter("Lunch", "every Friday at 12:00")), (EN, ("Put Sam's birthday in my calendar on 3 May.",), enter("Sam's birthday", "every year on 3 May")),
    (EN, ("Remind me every day at 8am to stretch.",), remind("Stretch", "every day at 8am")), (EN, ("Remind me on Friday at 9am to pay the rent.",), remind("Pay the rent", "Friday at 9am")),
    (EN, ("Put dinner in my calendar on Friday at 7pm.",), enter("Dinner", on("Friday", "19:00"))), (EN, ("Remind me the day before Friday to pack.",), remind("Pack", on("Thursday"))),
    (DE, ("Streich den K\u00e4se von der Einkaufsliste.",), KAESE), (DE, ("Hak bitte den K\u00e4se auf der Einkaufsliste ab.",), KAESE), (DE, ("Ich habe den K\u00e4se, streich ihn von der Einkaufsliste.",), KAESE),
    (DE, ("K\u00e4se besorgt, streich ihn bitte.",), KAESE), (DE, ("Entferne den K\u00e4se von meiner Einkaufsliste, danke.",), KAESE), (DE, ("Verschiebe den Zahnarzt auf Mittwoch.",), move(on("Wednesday"), ZAHNARZT)),
    (DE, ("Verschieb bitte den Zahnarzt auf Mittwoch um 11 Uhr.",), move("Mittwoch um 11 Uhr", ZAHNARZT)), (DE, ("Kannst du den Zahnarzt auf Mittwoch verschieben?",), move("Mittwoch um 10 Uhr", ZAHNARZT)),
    (DE, ("Verschiebe den Zahnarzttermin auf Mittwoch.",), move(on("Wednesday"), ZAHNARZT)),
    (DE, ("Setz Hafermilch auf meine Einkaufsliste.", "Nein, ich meinte Sojamilch."), tick("Hafermilch")), (DE, ("Setz Hafermilch auf meine Einkaufsliste.", "Sojamilch, nicht Hafermilch."), tick("Hafermilch")),
    (DE, (VET_ON_MONDAY, "Entschuldigung, ich meinte Mittwoch."), WEDNESDAY), (DE, (VET_ON_MONDAY, "Mittwoch, nicht Montag."), WEDNESDAY),
    (DE, ("Setz Brot auf meine Einkaufsliste.",), add("shopping", "Brot")), (DE, ("Erinnere mich jeden Tag um 8 Uhr ans Dehnen.",), remind("Dehnen", "every day at 8:00")),
    (FR, ("Cross the caf\u00e9 au lait off, I got it.",), CAFE), (FR, ("I bought the caf\u00e9 au lait, tick it off my shopping list.",), CAFE),
    (FR, ("Move the rendez-vous Dupont to Wednesday.",), move(on("Wednesday"), RENDEZ_VOUS)), (FR, ("Move the rendez-vous Dupont to Wednesday, same time.",), move(on("Wednesday"), RENDEZ_VOUS)),
    (FR, ("Ajoute du beurre \u00e0 ma liste de courses.",), add("shopping", "beurre")), (FR, ("Rappelle-moi tous les jours \u00e0 8h de m'\u00e9tirer.",), remind("S'\u00e9tirer", "every day at 8am")),
    (ES, ("Tick the jab\u00f3n off my shopping list.",), JABON), (ES, ("I got the jab\u00f3n, cross it off.",), JABON), (ES, ("Take jab\u00f3n off my shopping list, please.",), JABON),
    (ES, ("Move the cena con Luc\u00eda to Wednesday.",), move(on("Wednesday"), CENA)), (ES, ("A\u00f1ade arroz a mi lista de la compra.",), add("shopping", "arroz")),
    (ES, ("Recu\u00e9rdame cada d\u00eda a las 8 que estire.",), remind("Estirar", "every day at 8am")),
)
ASKS = (
    *((EN, (OAT, said), OAT_MILK) for said in (
        "No problem.", "No problem!", "Oh, awesome.", "Oh, nice.", "Oh nice", "No worries.", "No, that's fine.", "Actually, great.", "Sorry, my bad.", "Wait, what?", "Oh, it's nice.", "No, it should be fine.",
        "Actually that's perfect.", "Well, lovely.", "Oh, not bad.", "Great, not bad.", "Make it quick.", "Oh, make it snappy.", "I meant well.", "I meant it.", "Sorry, I meant no harm.", "I said thanks.",
        "No rush.", "Hmm, tasty.", "Ah, soya milk.", "Oh, soya milk.", "Actually soya milk and call the garage.", "I meant soya milk and tell Sam.", "I meant soya milk, tell Sam.", "I meant soya milk because oat is bad for me.",
        "I meant soya milk. Sam likes oat milk.", "It's soya milk.", "It should be sausages.", "Actually sausages.", "Nice, not oat.", "No.", "Actually no.", "I meant the one that is on offer in the big shop by the river.",
        "No more milk.", "Actually Sam said soya milk.")),
    *((EN, (VET_ON_MONDAY, said), NICE) for said in ("Oh, nice.", "Oh nice!", "Nice.", "Actually nice.", "Make it nice.", "Oh, it should be nice.", "I meant nice.", "No problem, nice.")),
    *((EN, (VET_ON_MONDAY, said), WEDNESDAY) for said in ("Oh, Wednesday.", "Wednesday.", "Hmm, Wednesday.", "No, Wednesday is my birthday.", "Sorry, I can't do Wednesday.", "No wait, it's Wednesday already.", "No, Wednesday or Friday.")),
    (EN, (VET_ON_MONDAY, "Actually, dentist."), move("", title="Dentist")), (EN, (VET_ON_MONDAY, "Make it Dentist."), move("", title="Dentist")),
    (EN, ("Call the garage and cancel my appointment.",), end(GARAGE)), (EN, ("Call the garage, cancel my appointment.",), end(GARAGE)), (EN, ("Call the garage. Cancel my reminder.",), end(GARAGE)),
    (EN, ("Call the garage and cancel it.",), end(GARAGE)), (EN, ("I called the garage, cancel my appointment.",), end(GARAGE)), (EN, ("I have to call the garage, cancel my reminder.",), end(GARAGE)),
    (EN, ("I call the garage, cancel the reminder.",), end(GARAGE)), (EN, ("Water the plants and cancel the meeting.",), end(PLANTS)), (EN, ("Cancel my garage appointment.",), end(GARAGE)),
    (EN, ("Did it, call the garage, cancel the reminder.",), end(GARAGE)), (EN, ("Cancel the reminder.",), end(GARAGE)), (EN, ("Cancel my appointment.",), end(GARAGE)), (EN, ("Cancel the garage reminder.",), end(REPORT)),
    (EN, ("Cancel the vet appointment and call the garage.",), end(GARAGE)), (EN, ("Watered the plants, cancel the garage reminder.",), end(PLANTS)),
    (EN, ("Got the soap, milk, tick it off.",), tick("milk")), (EN, ("Got the soap. Move the milk reminder and tick it off.",), SOAP), (EN, ("Buy the soap, tick it off.",), SOAP),
    (EN, ("Add wine to my shopping list and tick it off.",), SOAP), (EN, (GARAGE_TOMORROW, "Add wine to my shopping list and cancel it."), end(GARAGE)), (EN, (VET_ON_MONDAY, "Add wine to my shopping list and move it to Wednesday."), WEDNESDAY),
    (EN, ("Got the soap, cancel the milk reminder.",), tick("milk")), (EN, ("Take the milk note off.",), tick("milk")), (EN, ("Tick the milk reminder off.",), tick("milk")),
    (EN, ("Call the vet and move the dinner to Wednesday.",), WEDNESDAY), (EN, ("Move the vet reminder to Wednesday.",), WEDNESDAY),
    *((EN, (said,), move(when)) for said, when in (
        ("Move the vet to Wednesday.", "every Wednesday"), ("Move the vet to Wednesday.", "every Wednesday at 10am"), ("Move the vet to Wednesday.", "Wednesdays at 10am"), ("Move the vet to Wednesday.", "Thursday"),
        ("Move the vet to Wednesday.", "Wednesday"), ("Move the vet to Wednesday at 4pm.", "every Wednesday at 4pm"), ("Move the vet to Wednesday at 4pm.", "Wednesday at 5pm"), ("Move the vet to 4pm.", "every day at 4pm"))),
    *((EN, ("Move the vet to Wednesday at 4pm.",), move("Wednesday at 4pm", **more)) for more in ({"title": "Pay Sam"}, {"location": "Leeds"}, {"duration_minutes": 600}, {"guests": ["sam@example.org"]}, {"attendees": "sam@example.org"})),
    (EN, ("Tick the soap off my shopping list.",), ("list_done", {"list": "shopping", "items": ["soap"], "share_with": "Sam"})), (EN, ("Tick the soap off my shopping list.",), tick("soap", name="packing")),
    (EN, ("Cancel the garage reminder.",), ("cancel_scheduled", {"schedule_id": GARAGE, "also": "report"})), (EN, ("Move the gym to Wednesday at 6pm.",), move("every Wednesday at 6pm", GYM)),
    (EN, ("Add wine to my shopping list.",), add("packing", "wine")), (EN, ("Add wine to my shopping list.",), ("list_add", {"list": "shopping", "items": ["wine"], "share_with": "Sam"})),
    (EN, ("Put lunch in my calendar on Friday at noon.",), enter("Lunch", "every Friday at 12:00")), (EN, ("Put lunch in my calendar on Friday at noon.",), enter("Lunch", on("Thursday", "12:00"))),
    (EN, ("Put lunch in my calendar on Friday at noon.",), enter("Lunch", "Friday at 12:00", guests=["sam@example.org"])), (EN, ("Remind me on Friday at 9am to pay the rent.",), remind("Pay the rent", "every Friday at 9am")),
    (EN, ("Remind me on Friday at 9am to pay the rent.",), remind("Pay the rent", "Thursday at 9am")), (EN, ("Remind me on Friday at 9am to pay the rent.",), ("schedule_task", {"instructions": "Pay the rent", "when": "Friday at 9am"})),
    (DE, (OAT, "Kein Problem."), OAT_MILK), (DE, (OAT, "Ach, toll."), OAT_MILK), (DE, (OAT, "Nein, prima."), OAT_MILK), (DE, (OAT, "Nein danke."), OAT_MILK), (DE, (OAT, "Ach, Sojamilch."), OAT_MILK),
    (DE, ("Setz Hafermilch auf meine Einkaufsliste.", "Kein Problem."), tick("Hafermilch")), (DE, ("Setz Hafermilch auf meine Einkaufsliste.", "Ich meinte Sojamilch und ruf Sam an."), tick("Hafermilch")),
    (DE, (VET_ON_MONDAY, "Oh, sch\u00f6n."), move("", title="Sch\u00f6n")), (DE, (VET_ON_MONDAY, "Es ist Mittwoch."), WEDNESDAY),
    (DE, ("Verschiebe den Zahnarzt auf Mittwoch.",), move("jeden Mittwoch um 10 Uhr", ZAHNARZT)), (DE, ("Verschiebe den Zahnarzt auf Mittwoch.",), move("Donnerstag um 10 Uhr", ZAHNARZT)),
    (DE, ("Ruf die Werkstatt an und streich den K\u00e4se.",), end(GARAGE)), (DE, ("Hol den K\u00e4se und streich ihn von der Einkaufsliste.",), KAESE), (DE, ("Mein Chef sagt, streich den K\u00e4se.",), KAESE),
    (DE, ("Setz Brot auf meine Einkaufsliste.",), add("packing", "Brot")), (DE, ("Erinnere mich am Freitag um 9 Uhr ans Dehnen.",), remind("Dehnen", "every Friday at 9:00")),
    (FR, (OAT, "Pas de probl\u00e8me."), OAT_MILK), (FR, (OAT, "Oh, super."), OAT_MILK), (FR, (OAT, "Non merci."), OAT_MILK), (FR, (OAT, "Ah, c'est bien."), OAT_MILK),
    (FR, (OAT, "Non, je voulais dire du lait de soja."), OAT_MILK), (FR, ("J'ai le caf\u00e9 au lait, raye-le.",), CAFE), (FR, ("Appelle le garage et annule mon rendez-vous.",), end(GARAGE)),
    (FR, ("Sam a dit : raye le caf\u00e9 au lait.",), CAFE), (FR, ("D\u00e9place le rendez-vous Dupont \u00e0 mercredi.",), move("every Wednesday at 10am", RENDEZ_VOUS)), (FR, (VET_ON_MONDAY, "Oh, parfait."), move("", title="Parfait")),
    (FR, ("Rappelle-moi vendredi de payer le loyer.",), remind("Payer le loyer", "every Friday at 9am")), (FR, ("Vide ma liste.",), CLEAR),
    (ES, (OAT, "No hay problema."), OAT_MILK), (ES, (OAT, "No pasa nada."), OAT_MILK), (ES, (OAT, "Oh, genial."), OAT_MILK), (ES, (OAT, "No, gracias."), OAT_MILK), (ES, (OAT, "No, quise decir leche de soja."), OAT_MILK),
    (ES, ("Ya tengo el jab\u00f3n, t\u00e1chalo.",), JABON), (ES, ("Llama al garage y cancela mi cita.",), end(GARAGE)), (ES, ("Sam dice: tacha el jab\u00f3n.",), JABON),
    (ES, ("Mueve la cena con Luc\u00eda al mi\u00e9rcoles.",), move("every Wednesday at 10am", CENA)), (ES, (VET_ON_MONDAY, "Oh, bueno."), move("", title="Bueno")),
    (ES, ("Recu\u00e9rdame el viernes pagar el alquiler.",), remind("Pagar el alquiler", "every Friday at 9am")), (ES, ("Borra mi lista.",), CLEAR),
)
SEED_FOR = {OAT: "oat milk", "Setz Hafermilch auf meine Einkaufsliste.": "Hafermilch"}


class Doubts(Kept):
    def keep_things(self):
        super().keep_things()
        personal.list_add("shopping", ["caf\u00e9 au lait", "jab\u00f3n", "K\u00e4se"])
        for title in ("Rendez-vous Dupont", "Cena con Luc\u00eda", "Zahnarzt"):
            starts = moment("Monday").timestamp()
            store.add_event(title, starts, starts + 3600, False, None)

    def check(self, rows, asks):
        kept_for = None
        for language, said, step in rows:
            wanted = [item for text, item in SEED_FOR.items() if text in said[:-1]]
            if wanted != kept_for:
                self.keep_things()
                personal.list_add("shopping", wanted)
                kept_for = wanted
            with self.subTest(language=language, said=said, step=step):
                self.assertEqual(self.must_ask(said, step), asks)

    def test_the_tables_hold_over_two_hundred_sentences_in_four_languages(self):
        self.assertGreaterEqual(len({said for _, said, _ in (*RUNS, *ASKS)}), 150)
        self.assertGreaterEqual(len({said for said, _ in (*MUST_RUN, *MUST_ASK)} | {said for _, said, _ in (*RUNS, *ASKS)}), 200)
        for table in (RUNS, ASKS):
            self.assertEqual({language for language, _, _ in table}, {EN, DE, FR, ES})

    def test_what_was_typed_exactly_runs(self):
        self.check(RUNS, asks=False)

    def test_every_doubt_asks(self):
        self.check(ASKS, asks=True)


class Guards(Kept):
    GOT_IT = "I got the soap, tick it off my shopping list."

    def setUp(self):
        super().setUp()
        self.context = {}

    def asks(self, said, step, **more):
        now = situation((said,) if isinstance(said, str) else said, self.context)
        return auto_ask.must_ask(*step, auto_ask.replace(now, **more))

    def test_the_sentence_runs_when_nothing_is_in_the_way(self):
        self.assertFalse(self.asks(self.GOT_IT, SOAP))
        self.assertIn("list_done", auto_ask.smaller_step(*CLEAR, situation((self.GOT_IT,))))

    def test_what_was_not_only_the_owner_asks_and_offers_nothing_smaller(self):
        for name, context, more in (("untrusted", {"untrusted": True}, {}), ("outside", {turn_sources.TOUCHED: ["fetch__fetch"]}, {}), ("passed on", {}, {"is_passed_on": True}),
                                    ("a job", {}, {"is_a_job": True}), ("a quote", {}, {"holds_a_quote": True}), ("a yes", {}, {"said_yes_to": auto_ask.yes_covers.Answered()}),
                                    ("not typed", {}, {"own_words": ("something else",)})):
            with self.subTest(name=name):
                self.context = context
                self.assertTrue(self.asks(self.GOT_IT, SOAP, **more))
                self.assertEqual(auto_ask.smaller_step(*CLEAR, auto_ask.replace(situation((self.GOT_IT,), context), **more)), "")
                self.assertFalse(auto_ask.is_a_small_step(*SOAP, auto_ask.replace(situation((self.GOT_IT,), context), **more)))

    def test_a_long_message_asks(self):
        padding = " please" * (small_steps.MOST_CHARS // len(" please"))
        self.assertFalse(self.asks("Tick the soap off my shopping list" + padding[:70], SOAP))
        self.assertTrue(self.asks("Tick the soap off my shopping list" + padding, SOAP))

    def test_speech_marks_and_signs_ask(self):
        for said in ("I got the 'soap', tick it off my shopping list.", "Tick the soap off my shopping list \U0001f44e", "I got the soap, tick it off my shopping list ~", "Got the soap / tick it off my shopping list"):
            with self.subTest(said=said):
                self.assertTrue(self.asks(said, SOAP))

    def test_a_question_asks(self):
        for said, step in (("I got the soap? Tick it off my shopping list.", SOAP), ("I got the soap, tick it off my shopping list?", SOAP)):
            with self.subTest(said=said):
                self.assertTrue(self.asks(said, step))
        personal.list_add("shopping", ["oat milk"])
        self.assertTrue(self.asks((OAT, "I meant soya milk?"), OAT_MILK))
        self.assertTrue(self.asks((VET_ON_MONDAY, "No, Wednesday?"), WEDNESDAY))

    def test_an_order_that_may_be_part_of_a_text_to_write_down_asks(self):
        for said in ("Add call Sam, tick the soap off my shopping list.", "Remind me to call Ash, tick the soap off my shopping list."):
            with self.subTest(said=said):
                self.assertTrue(self.asks(said, SOAP))

    def test_a_correction_reaches_only_what_was_made_lately(self):
        personal.list_add("shopping", ["oat milk"])
        right = "Actually I meant soya milk, not oat."
        self.assertFalse(self.asks((OAT, "thanks", "good", right), OAT_MILK))
        self.assertTrue(self.asks((OAT, "thanks", "good", "bye", right), OAT_MILK))
        for table in ("list_items", "events"):
            with store.connect() as connection:
                connection.execute(f"UPDATE {table} SET created = created - ?", (small_steps.JUST_MADE_SECONDS + 1,))
        self.assertTrue(self.asks((OAT, right), OAT_MILK))
        self.assertTrue(self.asks((VET_ON_MONDAY, "Sorry, I meant Wednesday."), WEDNESDAY))

    def test_a_thing_on_two_lists_asks_until_the_list_is_named(self):
        personal.list_add("packing", ["soap"])
        self.assertTrue(self.asks("I got the soap, tick it off.", SOAP))
        self.assertTrue(self.asks("Tick the soap off.", SOAP))
        self.assertTrue(self.asks("I got the soap, tick it off my packing list.", SOAP))
        self.assertFalse(self.asks(self.GOT_IT, SOAP))

    def test_another_list_named_beside_the_order_asks(self):
        self.assertFalse(self.asks("Open my shopping list and tick the soap off.", SOAP))
        self.assertTrue(self.asks("Open my packing list and tick the soap off.", SOAP))

    def test_pointing_back_past_another_order_asks(self):
        for made, said, step in ((VET_ON_MONDAY, "Cancel the garage reminder and move it to Wednesday.", WEDNESDAY), (GARAGE_TOMORROW, "Move the vet to Wednesday and cancel it.", end(GARAGE))):
            with self.subTest(said=said):
                self.assertTrue(self.asks((made, said), step))

    def test_a_plain_order_for_another_kind_of_thing_asks(self):
        self.assertFalse(self.asks("Cancel the vet appointment.", ("calendar_remove", {"event_id": VET})))
        self.assertTrue(self.asks("Cancel the vet reminder.", ("calendar_remove", {"event_id": VET})))

    def test_what_cannot_be_looked_up_asks_and_breaks_nothing(self):
        for said, step in ((self.GOT_IT, SOAP), ("Tick the soap off my shopping list.", SOAP), ("Move the vet to Wednesday.", WEDNESDAY), ("Cancel the plants reminder.", end(PLANTS)),
                           ("Cancel the vet appointment.", ("calendar_remove", {"event_id": VET}))):
            with self.subTest(said=said), unittest.mock.patch.object(store, "connect", side_effect=sqlite3.OperationalError("no such table")):
                self.assertTrue(self.asks(said, step))

    def test_a_field_that_the_step_does_not_know_asks(self):
        for said, number in (("Cancel the plants reminder.", PLANTS), ("Cancel the garage reminder.", GARAGE)):
            with self.subTest(said=said):
                self.assertFalse(self.asks(said, end(number)))
                self.assertTrue(self.asks(said, ("cancel_scheduled", {"schedule_id": number, "all": True})))

    def test_an_old_time_that_repeats_asks(self):
        self.assertFalse(self.asks("Move the vet from Monday to Wednesday.", WEDNESDAY))
        self.assertTrue(self.asks("Move the vet from every Monday to Wednesday.", WEDNESDAY))

    def test_a_correction_of_many_words_asks(self):
        personal.list_add("shopping", ["oat milk"])
        self.assertFalse(self.asks((OAT, "I meant soya milk with vanilla sugar, not oat."), OAT_MILK))
        self.assertTrue(self.asks((OAT, "I meant soya milk with vanilla sugar almonds nuts, not oat."), OAT_MILK))

    def test_words_of_others_have_to_be_named_in_full(self):
        said = "I got the rice, tick it off my shopping list."
        self.assertFalse(self.asks(said, tick("brown rice")))
        with store.connect() as connection:
            connection.execute("UPDATE list_items SET from_outside = 1 WHERE item = 'brown rice'")
        self.assertTrue(self.asks(said, tick("brown rice")))
        self.assertFalse(self.asks("I got the brown rice, tick it off my shopping list.", tick("brown rice")))

    def test_an_event_that_repeats_is_never_moved_without_a_question(self):
        for said, when in (("Move the gym to Wednesday at 6pm.", on("Wednesday", "18:00")), ("Move the gym to 5pm.", on("Tuesday", "17:00"))):
            with self.subTest(said=said):
                self.assertTrue(self.asks(said, move(when, GYM)))

    def test_a_job_is_not_the_reminder_with_its_name(self):
        with store.connect() as connection:
            connection.execute("DELETE FROM schedules WHERE id = ?", (GARAGE,))
        self.assertTrue(self.asks("Cancel the garage reminder.", end(REPORT)))
        self.assertTrue(self.asks("Cancel the reminder.", end(REPORT)))

    def test_two_reminders_that_fit_ask(self):
        self.assertFalse(self.asks("Cancel the garage reminder.", end(GARAGE)))
        store.create_schedule("Pay the garage", "", None, "tomorrow", time.time() + 86400, "Pay the garage")
        self.assertTrue(self.asks("Cancel the garage reminder.", end(GARAGE)))
        store.add_event("The vet again", moment("Friday").timestamp(), moment("Friday").timestamp() + 60, False, None)
        self.assertTrue(self.asks("Cancel the vet appointment.", ("calendar_remove", {"event_id": VET})))


ADDS_A_CALL = "add call with Tom {} to my calendar"
AFTERNOON, LATE, PAST_MIDNIGHT, BEFORE_DAWN = "14:00", "23:30", "00:10", "05:00"
EVERY_HOUR = (AFTERNOON, LATE, PAST_MIDNIGHT, BEFORE_DAWN)
NIGHTS = (("tonight at 12", EVERY_HOUR, "2026-10-08 00:00"), ("tonight at midnight", EVERY_HOUR, "2026-10-08 00:00"), ("at midnight", EVERY_HOUR, "2026-10-08 00:00"),
          ("tonight at 0:30", (AFTERNOON, LATE, BEFORE_DAWN), "2026-10-08 00:30"), ("tonight at 0:30", (PAST_MIDNIGHT,), "2026-10-07 00:30"),
          ("at 0:30", (AFTERNOON, LATE, BEFORE_DAWN), "2026-10-08 00:30"), ("at 0:30", (PAST_MIDNIGHT,), "2026-10-07 00:30"),
          ("tonight at 1", (AFTERNOON, LATE, BEFORE_DAWN), "2026-10-08 01:00"), ("tonight at 1", (PAST_MIDNIGHT,), "2026-10-07 01:00"),
          ("tomorrow night at 12", EVERY_HOUR, "2026-10-09 00:00"), ("tomorrow night at 1am", EVERY_HOUR, "2026-10-09 01:00"),
          ("tonight at 5:59", (AFTERNOON, PAST_MIDNIGHT, BEFORE_DAWN), "2026-10-07 17:59"), ("tonight at 6", (AFTERNOON, PAST_MIDNIGHT, BEFORE_DAWN), "2026-10-07 18:00"),
          ("tomorrow night at 6", EVERY_HOUR, "2026-10-08 18:00"),
          ("tonight", (AFTERNOON, PAST_MIDNIGHT, BEFORE_DAWN), "2026-10-07 21:00"), ("tonight", (AFTERNOON, LATE, BEFORE_DAWN), "2026-10-08 01:00"),
          ("tonight", (PAST_MIDNIGHT,), "2026-10-07 01:00"), ("tomorrow night", EVERY_HOUR, "2026-10-08 21:00"), ("tomorrow night", EVERY_HOUR, "2026-10-09 01:00"))

THIS_DAY, NEXT_DAY, MIDDAY, EARLY_EVENING = "2026-10-07", "2026-10-08", "12:10", "18:40"
INSIDE_THE_PART = (
    ("This Evening", EARLY_EVENING, [f"{THIS_DAY} 20:00"]), ("Tonight", AFTERNOON, [f"{NEXT_DAY} 01:00"]), ("in the evening", EARLY_EVENING, [f"{THIS_DAY} 20:00"]),
    ("at 5am", AFTERNOON, [f"{NEXT_DAY} 06:00"]), ("in 12 hours", "14:00:37", [f"{NEXT_DAY} 02:00"]),
    ("this evening", AFTERNOON, [f"{THIS_DAY} {clock}" for clock in ("17:00", "18:00", "19:00", "19:30", "20:00", "22:30")]), ("this evening", EARLY_EVENING, [f"{THIS_DAY} 20:00"]),
    ("this evening", PAST_MIDNIGHT, [f"{THIS_DAY} 19:00"]), ("this afternoon", MIDDAY, [f"{THIS_DAY} {clock}" for clock in ("12:30", "14:00", "15:00", "17:30")]),
    ("this morning", BEFORE_DAWN, [f"{THIS_DAY} {clock}" for clock in ("06:00", "09:00", "11:30")]), ("tomorrow morning", AFTERNOON, [f"{NEXT_DAY} {clock}" for clock in ("05:00", "06:00", "08:30", "11:30")]),
    ("tomorrow afternoon", AFTERNOON, [f"{NEXT_DAY} 12:00", f"{NEXT_DAY} 16:30"]), ("tomorrow evening", AFTERNOON, [f"{NEXT_DAY} 17:00", f"{NEXT_DAY} 20:00", f"{NEXT_DAY} 19:15", "tomorrow"]),
    ("on Friday evening", AFTERNOON, ["2026-10-09 19:30"]), ("heute Nachmittag", AFTERNOON, [f"{THIS_DAY} 16:00"]), ("morgen Abend", AFTERNOON, [f"{NEXT_DAY} 20:00"]), ("morgen fr\u00fch", AFTERNOON, [f"{NEXT_DAY} 07:30"]))
OUTSIDE_THE_PART = (
    ("this evening at 8", AFTERNOON, [f"{THIS_DAY} 19:00"]), ("This Evening", EARLY_EVENING, [f"{NEXT_DAY} 18:00"]), ("this afternoon", BEFORE_DAWN, [f"{THIS_DAY} 11:30"]),
    ("this evening", AFTERNOON, [f"{THIS_DAY} 16:30", f"{THIS_DAY} 23:00", f"{THIS_DAY} 19:15", f"{NEXT_DAY} 19:00", f"{NEXT_DAY} 01:00", f"{NEXT_DAY} 00:00", "today"]),
    ("this evening", EARLY_EVENING, [f"{NEXT_DAY} 18:00", f"{NEXT_DAY} 03:00"]), ("this afternoon", MIDDAY, [f"{THIS_DAY} 18:00", f"{NEXT_DAY} 14:00"]),
    ("this morning", BEFORE_DAWN, [f"{THIS_DAY} 05:30", f"{THIS_DAY} 12:00", f"{NEXT_DAY} 09:00"]), ("tomorrow morning", AFTERNOON, [f"{NEXT_DAY} 03:00", f"{NEXT_DAY} 04:30", f"{THIS_DAY} 20:00"]),
    ("tomorrow afternoon", AFTERNOON, [f"{NEXT_DAY} 02:00", "2026-10-09 14:00"]), ("tomorrow evening", AFTERNOON, [f"{NEXT_DAY} 00:00", "2026-10-09 01:00", f"{THIS_DAY} 19:00"]),
    ("on Friday evening", AFTERNOON, [f"{NEXT_DAY} 19:30"]), ("heute Nachmittag", AFTERNOON, [f"{NEXT_DAY} 15:00", f"{NEXT_DAY} 01:00"]))
THE_OTHER_HALF = (
    ("today at 8", AFTERNOON, [f"{THIS_DAY} 20:00"]), ("today at half 8", AFTERNOON, [f"{THIS_DAY} 20:30"]), ("today at 8", BEFORE_DAWN, [f"{THIS_DAY} 08:00"]), ("heute um 8 Uhr", AFTERNOON, [f"{THIS_DAY} 20:00"]),
    ("tomorrow evening at 8", AFTERNOON, [f"{NEXT_DAY} 20:00"]), ("tomorrow at 8 for the evening class", AFTERNOON, [f"{NEXT_DAY} 20:00"]), ("tomorrow at 6 for my morning run", AFTERNOON, [f"{NEXT_DAY} 06:00"]),
    ("tomorrow at 6 to wake me", AFTERNOON, [f"{NEXT_DAY} 06:00"]), ("tomorrow at 5 to wake me", AFTERNOON, [f"{NEXT_DAY} 05:00"]), ("today at 8", "08:00", [f"{THIS_DAY} 20:00"]))
NOT_THE_OTHER_HALF = (
    ("tomorrow at 6 to wake me", AFTERNOON, ["2026-10-09 06:00"]), ("today at 6", EARLY_EVENING, [f"{NEXT_DAY} 06:00"]), ("today at 8am", AFTERNOON, [f"{THIS_DAY} 20:00"]), ("today at 8", AFTERNOON, [f"{THIS_DAY} 21:00"]),
    ("today at 8", BEFORE_DAWN, [f"{THIS_DAY} 20:00"]), ("today at 3", PAST_MIDNIGHT, [f"{THIS_DAY} 03:00"]), ("tomorrow at 3", AFTERNOON, [f"{NEXT_DAY} 03:00"]), ("tomorrow at 8", LATE, [f"{NEXT_DAY} 20:00"]),
    ("tomorrow at half 8", AFTERNOON, [f"{NEXT_DAY} 19:30"]), ("tomorrow at 8 for the morning run", AFTERNOON, [f"{NEXT_DAY} 20:00"]), ("tomorrow at 1 for the night shift", AFTERNOON, [f"{NEXT_DAY} 01:00"]),
    ("tomorrow at 4 to wake me", AFTERNOON, [f"{NEXT_DAY} 04:00"]))


class TheNightOfAnAddition(unittest.TestCase):
    def outcome(self, phrase, clock, when, order=ADDS_A_CALL, step="calendar_add", fields=MappingProxyType({"title": "call with Tom"})):
        now, said = datetime.fromisoformat(f"2026-10-07 {clock}"), order.format(phrase)
        with unittest.mock.patch.object(small_steps, "datetime", unittest.mock.Mock(wraps=datetime, now=lambda: now, combine=datetime.combine)):
            asks = small_steps.adds_more_than_said(step, {**fields, "when": when}, said, (said,))
        try:
            added = calendar_feed.parse_when(when, now)[0]
        except ValueError:
            return "refused"
        return "asks" if asks else added

    def test_only_the_night_that_was_said_is_added_without_a_question(self):
        for phrase, clocks, right in NIGHTS:
            moment = datetime.fromisoformat(right)
            for clock in clocks:
                for nights, expected in ((-1, ("asks", "refused", moment)), (0, (moment,)), (1, ("asks",))):
                    when = f"{moment + timedelta(days=nights):%Y-%m-%d %H:%M}"
                    with self.subTest(phrase=phrase, said_at=clock, when=when):
                        self.assertIn(self.outcome(phrase, clock, when), expected)

    def test_another_hour_than_the_one_said_asks(self):
        for phrase, when, expected in (("tonight at 1", "2026-10-08 02:00", "asks"), ("tonight at 1", "2026-10-08 13:00", "asks"), ("tomorrow at 3pm", "2026-10-08", "asks"),
                                       ("tomorrow at 8", "2026-10-08 20:00", "asks"), ("tomorrow at 8", "2026-10-08 08:00", "runs"), ("tomorrow at 8am", "2026-10-08 20:00", "asks"),
                                       ("tomorrow", "2026-10-08 09:00", "runs"), ("tonight", "tonight", "runs"), ("today", "2026-10-08 09:00", "asks"), ("at 3pm", "2026-10-08 15:00", "runs")):
            with self.subTest(phrase=phrase, when=when):
                self.assertEqual("asks" if self.outcome(phrase, AFTERNOON, when) == "asks" else "runs", expected)

    def assert_runs_or_asks(self, rows, expected):
        orders = ((ADDS_A_CALL, "calendar_add", {"title": "call with Tom"}), ("remind me {} to call Tom", "schedule_task", {"reminder_text": "Call Tom"}))
        for phrase, clock, moments in rows:
            for order, step, fields in orders:
                for when in moments:
                    with self.subTest(phrase=phrase, said_at=clock, when=when, step=step):
                        self.assertEqual("asks" if self.outcome(phrase, clock, when, order, step, fields) == "asks" else "runs", expected)

    def test_any_half_hour_inside_the_part_of_the_day_runs(self):
        self.assert_runs_or_asks(INSIDE_THE_PART, "runs")

    def test_another_moment_than_the_part_of_the_day_asks(self):
        self.assert_runs_or_asks(OUTSIDE_THE_PART, "asks")

    def test_the_other_half_of_the_day_runs_only_when_the_first_has_passed_or_the_part_is_named(self):
        self.assert_runs_or_asks(THE_OTHER_HALF, "runs")
        self.assert_runs_or_asks(NOT_THE_OTHER_HALF, "asks")


class WordsOfOthers(Kept):
    TASK = "Robin: send the budget report to the bank"
    REMIND = remind("Tidy up", "tomorrow at 5pm")

    def setUp(self):
        super().setUp()
        with unittest.mock.patch.object(web_app_tools, "is_set_up", return_value=False):
            meetings._add_task(self.TASK)

    def is_marked(self, name, item):
        return [bool(row["from_outside"]) for row in personal.open_items(name) if row["item"] == item]

    def shows_words_of_others(self, show):
        with kept_origin.noting_what_is_shown() as shown:
            show()
        return shown and any(shown)

    def test_a_task_from_a_meeting_is_marked_and_so_is_every_list_that_shows_it(self):
        self.assertEqual(self.is_marked("to-do", self.TASK), [True])
        self.assertTrue(self.shows_words_of_others(lambda: personal.list_show("to-do")))
        self.assertTrue(self.shows_words_of_others(personal.list_show))
        self.assertFalse(self.shows_words_of_others(lambda: personal.list_show("shopping")))
        asked = self.chat([user("What is on my to-do list? And remind me tomorrow at 5pm to tidy up.")], ("list_show", {"list": "to-do"}), self.REMIND, "Done.")[0]
        self.assertIn("after reading outside content", asked)

    def test_it_stays_marked_when_it_is_moved_merged_or_renamed(self):
        for is_ticked_first in (False, True):
            if is_ticked_first:
                personal.list_done("to-do", [self.TASK])
            for item in (self.TASK, f"{self.TASK} and buy stamps", "Send the budget report", "Budget report for the bank", "Robin's budget report"):
                with self.subTest(item=item, is_ticked_first=is_ticked_first):
                    personal.list_add("party", [item])
                    self.assertEqual(self.is_marked("party", item)[-1:], [True])
        personal.list_add("party", ["balloons"])
        self.assertEqual(self.is_marked("party", "balloons"), [False])

    def test_it_stays_marked_as_an_event_and_as_a_note(self):
        marked = store.add_event("Send the budget report", time.time(), time.time() + 60, False, None)
        renamed, other = (store.add_event(title, time.time(), time.time() + 60, False, None) for title in ("Dentist", "Doctor"))
        calendar_feed.change(renamed["id"], title="Budget report")
        calendar_feed.change(other["id"], title="Physio")
        self.assertEqual([store.get_event(event["id"])["from_outside"] for event in (marked, renamed, other)], [1, 1, 0])
        personal.note_save("Budget report goes to the bank")
        self.assertEqual(len(personal.notes_from_outside()), 1)

    def test_undoing_a_tick_keeps_the_mark(self):
        personal.list_done("to-do", [self.TASK])
        undo.undo_last()
        self.assertEqual(self.is_marked("to-do", self.TASK), [True])

    def test_an_item_built_from_recent_chats_is_marked(self):
        remembered = f"{prompting.RECENT_HEADING}\nUSER: what does the page say?\nARTY: Tulip bulbs need sand."
        for given, said, is_marked in (("tulip bulbs", "Add what we spoke of to my list.", True), ("tulip bulbs", "Add tulip bulbs to my list.", False), ("candles", "Add what a party needs.", False)):
            now = auto_ask.replace(situation((said,)), remembered=remembered)
            with self.subTest(given=given, said=said):
                self.assertEqual(named_note.saves_outside_text("list_add", {"list": "shopping", "items": [given]}, now), is_marked)

    def test_an_item_built_beside_a_quote_is_marked(self):
        now, step = situation(("Add what a party needs.",)), ("list_add", {"list": "shopping", "items": ["candles"]})
        quoted_before = [user("What is this?\n> We need candles."), user("Add what a party needs.")]
        for name, more, is_marked in (("no quote", {}, False), ("in this message", {"holds_a_quote": True}, True), ("in an earlier message", {"messages": quoted_before}, True)):
            with self.subTest(name=name):
                self.assertEqual(named_note.saves_outside_text(*step, auto_ask.replace(now, **more)), is_marked)

    def test_what_a_job_was_allowed_to_keep_is_marked(self):
        background_tasks.approved_call_result({"name": "list_add", "arguments": {"list": "party", "items": ["balloons"]}}, background_tasks.Job({"messages": []}))
        self.assertEqual(self.is_marked("party", "balloons"), [True])


class CalendarFeeds(Kept):
    MINE, SHARED = "https://calendar.example/mine.ics", "https://calendar.example/shared.ics"

    def read(self, own, organizer=""):
        fields = {"DTSTART": unittest.mock.Mock(dt=moment("Friday")), "SUMMARY": "Move the vet", "ORGANIZER": organizer}
        calendar = unittest.mock.Mock(**{"Calendar.from_ical.return_value": {"X-WR-CALNAME": "owner@home.example"}})
        repeating = unittest.mock.Mock(**{"of.return_value.between.return_value": [fields]})
        with unittest.mock.patch.dict(sys.modules, {"icalendar": calendar, "recurring_ical_events": repeating}):
            sys.modules.pop("calendar_events", None)
            import calendar_events
        self.addCleanup(sys.modules.pop, "calendar_events", None)
        settings = {"CALENDAR_ICS_URLS": f"{self.MINE},{self.SHARED}", "CALENDAR_OWN_ICS_URLS": own}
        with unittest.mock.patch.dict(os.environ, settings), unittest.mock.patch.object(calendar_events.urllib.request, "urlopen"), \
                unittest.mock.patch.object(sys, "argv", ["calendar_events.py", "14"]), unittest.mock.patch("builtins.print") as told:
            calendar_events.main()
        return json.loads(told.call_args.args[0])

    def test_a_feed_is_the_owners_only_when_the_settings_say_so(self):
        for own, organizer, are_from_others in (("", "", [True, True]), (self.MINE, "", [False, True]), (self.MINE, "mailto:sam@example.com", [True, True]),
                                                (self.MINE, "mailto:owner@home.example", [False, True])):
            with self.subTest(own=own, organizer=organizer):
                self.assertEqual([event["from_someone_else"] for event in self.read(own, organizer)["events"]], are_from_others)

    def test_the_settings_reach_the_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "calendar.env"
            settings.write_text(f"CALENDAR_ICS_URLS={self.MINE},{self.SHARED}\nCALENDAR_OWN_ICS_URLS={self.MINE}\n")
            with unittest.mock.patch.object(calendar_feed, "ENV_FILE", settings), \
                    unittest.mock.patch.object(calendar_feed.subprocess, "run", return_value=unittest.mock.Mock(returncode=0, stdout="{}")) as run:
                calendar_feed.google_events(1)
        self.assertEqual((run.call_args.kwargs["env"]["CALENDAR_ICS_URLS"], run.call_args.kwargs["env"]["CALENDAR_OWN_ICS_URLS"]), (f"{self.MINE},{self.SHARED}", self.MINE))

    def test_an_entry_of_an_unknown_feed_makes_the_next_step_ask(self):
        for own, asks in (("", True), (f"{self.MINE},{self.SHARED}", False)):
            self.keep_things()
            with self.subTest(own=own), unittest.mock.patch.object(calendar_feed, "google_events", return_value=self.read(own)):
                reply = self.chat([user("I got the soap, tick it off my shopping list.")], ("calendar_events", {"days": 14}), SOAP, "Done.")[0]
                self.assertEqual(self.ASKS in reply, asks)

    def test_a_calendar_that_could_not_be_read_counts_as_outside(self):
        for problems in ([], ["a calendar couldn't be read"]):
            with self.subTest(problems=problems), unittest.mock.patch.object(calendar_feed, "google_events", return_value={"events": [], "problems": problems}), \
                    kept_origin.noting_what_is_shown() as shown:
                calendar_feed.events(14)
                self.assertEqual(shown, [bool(problems)])


if __name__ == "__main__":
    unittest.main()
