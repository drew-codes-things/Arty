import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import auto_ask  # noqa: E402
import kept_changes  # noqa: E402
import kept_origin  # noqa: E402
import personal  # noqa: E402
import store  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import user  # noqa: E402
from test_small_steps import (DINNER, GARAGE, GYM, LUNCH, OAT, PLANTS, SOAP, VET, VET_ON_MONDAY, WEDNESDAY, Kept, end, moment, move, on, situation, tick)  # noqa: E402

OAT_MILK, RICE, CAFE, JABON = tick("oat milk"), tick("brown rice"), tick("caf\u00e9 au lait"), tick("jab\u00f3n")
RENDEZ_VOUS, CENA, ZAHNARZT = 5, 6, 7
HAFER = "Setz Hafermilch auf meine Einkaufsliste."
HAFERMILCH = tick("Hafermilch")
AT_FOUR = move(on("Monday", "16:00"))
MADE = {OAT: "oat milk", HAFER: "Hafermilch"}


def remove(event):
    return "calendar_remove", {"event_id": event}


RUNS = (
    *(((OAT, said), OAT_MILK) for said in ("No, almond milk.", "No, soya milk.", "Nope, almond milk", "No. Almond milk.", "I meant almond milk.", "Sorry, I meant almond milk.", "No, not oat, almond milk.")),
    *(((HAFER, said), HAFERMILCH) for said in ("Nein, Mandelmilch.", "Nein, ich meinte Mandelmilch.", "Ich meinte Mandelmilch, nicht Hafermilch.")),
    *(((said,), AT_FOUR) for said in ("Make the vet 4pm.", "Make my vet appointment 4pm.", "Please make the vet 4pm.", "Can you make the vet 4pm?", "Make the vet at 4pm, please.")),
    (("Make the vet Wednesday at 4pm.",), move("Wednesday at 4pm")), (("Make the dinner with Ash 8pm.",), move(on("Thursday", "20:00"), DINNER)),
    *(((said,), SOAP) for said in ("Mark the soap as bought.", "Mark the soap as bought, please.", "Mark the soap as got.", "Mark the soap on my shopping list as bought.", "Mark soap as done.", "Mark the soap as bought and add tea.")),
    *(((said,), move(on("Wednesday"), ZAHNARZT)) for said in ("Leg den Zahnarzt auf Mittwoch.", "Lege den Zahnarzt bitte auf Mittwoch.", "Leg bitte den Zahnarzttermin auf Mittwoch um 10 Uhr.")),
    *(((said,), CAFE) for said in ("Raye le caf\u00e9 au lait de ma liste.", "Raye le caf\u00e9 au lait de ma liste de courses.", "Coche le caf\u00e9 au lait.", "Barre le caf\u00e9 au lait de la liste.")),
    *(((said,), JABON) for said in ("Tacha el jab\u00f3n de mi lista.", "Tacha el jab\u00f3n de la lista de la compra.", "Marca el jab\u00f3n.", "Quita el jab\u00f3n de mi lista.")),
    *(((said,), move(on("Wednesday"), RENDEZ_VOUS)) for said in ("D\u00e9place le rendez-vous Dupont \u00e0 mercredi.", "D\u00e9cale le rendez-vous Dupont au mercredi.", "D\u00e9place le rendez-vous Dupont de lundi \u00e0 mercredi.")),
    *(((said,), move(on("Wednesday"), CENA)) for said in ("Mueve la cena con Luc\u00eda al mi\u00e9rcoles.", "Cambia la cena con Luc\u00eda al mi\u00e9rcoles.", "Pasa la cena con Luc\u00eda para el mi\u00e9rcoles.")),
    *(((said,), move(on("Wednesday"), CENA)) for said in ("Cambia la cena con Luc\u00eda del lunes al mi\u00e9rcoles.", "Pasa del lunes al mi\u00e9rcoles la cena con Luc\u00eda.")),
    (("D\u00e9place le rendez-vous Dupont du lundi au mercredi.",), move(on("Wednesday"), RENDEZ_VOUS)), (("Move the vet from Monday to Wednesday.",), move(on("Wednesday"))),
    *(((said,), move(on("Wednesday"), ZAHNARZT)) for said in ("Verschiebe den Zahnarzt vom Montag auf Mittwoch.", "Verschiebe den Zahnarzt von Montag auf Mittwoch.", "Leg den Zahnarzt vor auf Mittwoch.")),
    (("Mueve la cena con Luc\u00eda a las 10 del mi\u00e9rcoles.",), move(on("Wednesday"), CENA)), (("Make the vet from 4pm.",), AT_FOUR),
    (("Leg den Zahnarzt auf Viertel vor 4.",), move(on("Monday", "15:45"), ZAHNARZT)), (("Leg den Zahnarzt auf Viertel nach 4.",), move(on("Monday", "16:15"), ZAHNARZT)),
    *(((said,), JABON) for said in ("Marca jab\u00f3n.", "Quita de mi lista el jab\u00f3n.", "Marca de la lista el jab\u00f3n.", "Tacha de la lista de la compra el jab\u00f3n.", "Quita del shopping el jab\u00f3n.", "Quita de lista el jab\u00f3n.")),
    (("Move the vet from the Monday to Wednesday.",), move(on("Wednesday"))),
    (("Raye de ma liste le caf\u00e9 au lait.",), CAFE),
    (("Tick the rice off.",), RICE), (("Tick the brown rice off.",), RICE), (("Tick the brown rice and the milk off.",), tick("brown rice", "milk")), (("I got the rice and the milk, tick them off.",), tick("brown rice", "milk")),
    (("I got the mac and cheese and the bread, tick them off.",), tick("mac and cheese", "bread")),
    (("Cancel the vet appointment.",), remove(VET)), (("Cancel the dinner with Ash.",), remove(DINNER)), (("Cancel the lunch.",), remove(LUNCH)),
    (("Cancel the garage reminder.",), end(GARAGE)), (("Cancel the plants reminder.",), end(PLANTS)),
)
ASKS = (
    *(((OAT, said), OAT_MILK) for said in (
        "I meant that seriously.", "I meant this seriously.", "I meant it seriously.", "I meant seriously.", "Sorry, I meant that seriously.", "I meant that as a joke.", "I meant that almond milk.", "I meant every word.", "I meant sausages.", "No, sausages.",
        "No, more milk.", "No, buy milk.", "No, I like milk.", "No, got milk.", "No, milk.", "No, oat milk.", "No more oat milk.", "No, cold milk.", "No almond milk.", "No, almond milk?", "No, almond milk or soya milk.",
        "No, almond milk and rice.", "No, Sam wants almond milk.", "Almond milk.", "Hmm, almond milk.")),
    *(((HAFER, said), HAFERMILCH) for said in ("Das meinte ich ernst.", "Ich meinte das ernst.", "Ich meinte es ehrlich.", "Nein, Brot.")),
    *(((VET_ON_MONDAY, said), move("", title="Seriously")) for said in ("I meant that seriously.", "I meant seriously.")), ((VET_ON_MONDAY, "Move the dentist to Wednesday."), move(on("Wednesday"), title="Dentist")),
    *(((said,), RICE) for said in ("Tick the brown bread off.", "Tick the brown bread off my shopping list.", "I got the brown bread, tick it off.", "Tick the brown sugar off.", "Tick the white rice off.")),
    *(((said,), tick("bread")) for said in ("Tick the brown bread off.", "Tick the brown bread off my shopping list.", "I got the brown bread, tick it off.")),
    (("Tick the brown bread and the milk off.",), tick("brown rice", "milk")),
    (("Mark the soap as not bought.",), SOAP), (("Mark the soap as bought by Sam.",), SOAP), (("Mark the soap as urgent.",), SOAP), (("Mark the soap as bought?",), SOAP), (("Mark the milk as bought.",), SOAP),
    (("Make a vet appointment at 4pm.",), AT_FOUR), (("Make another vet appointment at 4pm.",), AT_FOUR), (("Make vet appointments 4pm.",), AT_FOUR), (("Put a vet appointment on Wednesday.",), WEDNESDAY),
    (("Make the vet happy at 4pm.",), AT_FOUR), (("Make the vet 5pm.",), AT_FOUR), (("Make the vet wait until 4pm.",), AT_FOUR), (("Make the gym 4pm.",), move(on("Tuesday", "16:00"), GYM)),
    (("Leg einen Zahnarzttermin auf Mittwoch.",), move(on("Wednesday"), ZAHNARZT)), (("Leg den Zahnarzt nicht auf Mittwoch.",), move(on("Wednesday"), ZAHNARZT)), (("Leg den Zahnarzt auf Donnerstag.",), move(on("Wednesday"), ZAHNARZT)),
    *(((said,), CAFE) for said in ("Ne raye pas le caf\u00e9 au lait.", "Raye pas le caf\u00e9 au lait.", "Sam a dit, raye le caf\u00e9 au lait.", "Raye le caf\u00e9 noir de ma liste.", "Raye tout de ma liste.", "J'ai le caf\u00e9 au lait, raye-le.")),
    *(((said,), JABON) for said in ("No tacha el jab\u00f3n.", "No taches el jab\u00f3n.", "Mi jefe dice que tacha el jab\u00f3n.", "Tacha el pan de mi lista.", "Tacha todo de mi lista.", "Ya tengo el jab\u00f3n, t\u00e1chalo.")),
    *(((said,), move(on("Wednesday"), RENDEZ_VOUS)) for said in ("D\u00e9place le rendez-vous Dupont \u00e0 jeudi.", "D\u00e9place le rendez-vous Dupont le mercredi.", "D\u00e9place un rendez-vous Dupont \u00e0 mercredi.", "D\u00e9place le rendez-vous Durand \u00e0 mercredi.")),
    *(((said,), move(on("Wednesday"), CENA)) for said in ("Mueve la cena con Luc\u00eda al jueves.", "No mueve la cena con Luc\u00eda al mi\u00e9rcoles.", "Mueve la cena con Luc\u00eda los mi\u00e9rcoles.", "Mueve la cena con Al al mi\u00e9rcoles.")),
    *(((said,), move(on("Wednesday"), CENA)) for said in ("Cambia la cena con Luc\u00eda del mi\u00e9rcoles.", "Cambia la cena con Luc\u00eda de mi\u00e9rcoles.")),
    *(((said,), move(on("Wednesday"), RENDEZ_VOUS)) for said in ("D\u00e9place le rendez-vous Dupont du mercredi.", "D\u00e9place le rendez-vous Dupont de mercredi.")),
    *(((said,), move(on("Wednesday"), ZAHNARZT)) for said in (
        "Leg den Zahnarzt vor Mittwoch.", "Leg den Zahnarzt vor den Mittwoch.", "Leg den Zahnarzt nach Mittwoch.", "Leg den Zahnarzt von Montag vor Mittwoch.", "Verschiebe den Zahnarzt vom Mittwoch.", "Verschiebe den Zahnarzt von Mittwoch.")),
    (("Leg den Zahnarzt vor 16 Uhr.",), move(on("Monday", "16:00"), ZAHNARZT)), (("Move the vet from Wednesday.",), move(on("Wednesday"))),
    *(((said,), move(on("Wednesday"))) for said in ("Move the vet from the Wednesday.", "Move the vet off Wednesday.", "Move the vet off the Wednesday.", "Move the vet off of Wednesday.", "Move the vet off of the Wednesday.")),
    *(((said,), AT_FOUR) for said in ("Move the vet off 4pm.", "Move the vet off of 4pm.", "Move the vet off the 4pm.")),
    *(((said,), move(on("Wednesday"), ZAHNARZT)) for said in ("Verschiebe den Zahnarzt ab Mittwoch.", "Verschiebe den Zahnarzt ab dem Mittwoch.")),
    *(((VET_ON_MONDAY, said), WEDNESDAY) for said in ("Ich meinte vor Mittwoch.", "Nein, nach Mittwoch.")),
    *(((said,), JABON) for said in ("Marca de jab\u00f3n.", "Marca del jab\u00f3n.", "Marca de jab\u00f3n para la casa.")), *(((said,), CAFE) for said in ("Barre de caf\u00e9 au lait.", "Barre du caf\u00e9 au lait.")),
    (("Move lunch with Al to Wednesday.",), move(on("Wednesday", "12:00"), LUNCH)),
    *(((said,), remove(VET)) for said in ("Cancel the appointment.", "Cancel my appointment.", "Can you cancel the meeting?", "Sag den Termin ab.", "Kannst du den Termin absagen?", "Cancel the dentist appointment.")),
    *(((said,), end(GARAGE)) for said in ("Cancel the reminder.", "Cancel my reminder.", "Stop the reminder please.", "Cancel the bank reminder.")),
)


class Wishes(Kept):
    def keep_things(self):
        super().keep_things()
        personal.list_add("shopping", ["caf\u00e9 au lait", "jab\u00f3n"])
        for title in ("Rendez-vous Dupont", "Cena con Luc\u00eda", "Zahnarzt"):
            starts = moment("Monday").timestamp()
            store.add_event(title, starts, starts + 3600, False, None)

    def check(self, rows, asks):
        for said, step in sorted(rows, key=lambda row: [text for text in MADE if text in row[0][:-1]]):
            self.keep_things()
            personal.list_add("shopping", [item for text, item in MADE.items() if text in said[:-1]])
            with self.subTest(said=said, step=step):
                self.assertEqual(self.must_ask(said, step), asks)

    def test_the_table_holds_over_eighty_sentences(self):
        self.assertGreaterEqual(len({said for said, _ in RUNS}), 40)
        self.assertGreaterEqual(len({said for said, _ in ASKS}), 40)

    def test_what_was_typed_exactly_runs(self):
        self.check(RUNS, asks=False)

    def test_every_doubt_asks(self):
        self.check(ASKS, asks=True)


class WhichOne(Kept):
    def told(self, said, step):
        return auto_ask.smaller_step(*step, situation((said,)))

    def leave_only(self, table, *numbers):
        with store.connect() as connection:
            connection.execute(f"DELETE FROM {table} WHERE id NOT IN ({', '.join('?' * len(numbers))})", numbers)

    def test_an_appointment_without_a_name_runs_when_there_is_one(self):
        for said in ("Cancel the appointment.", "Sag den Termin ab.", "Cancel the vet appointment."):
            with self.subTest(said=said):
                self.keep_things()
                self.leave_only("events", VET)
                self.assertFalse(self.must_ask((said,), remove(VET)))

    def test_a_reminder_without_a_name_runs_when_there_is_one(self):
        self.leave_only("schedules", GARAGE)
        self.assertFalse(self.must_ask(("Cancel the reminder.",), end(GARAGE)))

    def test_with_several_it_asks_which_and_lists_them_with_day_and_time(self):
        for said in ("Cancel the appointment.", "Can you cancel my appointment?", "Sag den Termin ab."):
            with self.subTest(said=said):
                told = self.told(said, remove(VET))
                self.assertIn("Ask the user which one", told)
                for title, day, clock in (("The vet", "Monday", "10:00"), ("Dinner with Ash", "Thursday", "19:00"), ("Lunch with Jo", "Tuesday", "12:00"), ("Gym", "Tuesday", "18:00")):
                    self.assertRegex(told, rf"{title}[^;]*{moment(day, clock):%a %d %b}[^;]*{clock}|{moment(day, clock):%a %d %b}[^;]*{clock}[^;]*{title}")

    def test_only_what_fits_is_listed(self):
        starts = moment("Friday").timestamp()
        store.add_event("The vet again", starts, starts + 3600, False, None)
        for said, step in (("Cancel the vet appointment.", remove(VET)), ("Move the vet to Wednesday.", WEDNESDAY)):
            with self.subTest(said=said):
                self.assertTrue(self.must_ask((said,), step))
                told = self.told(said, step)
                self.assertEqual((f"{moment('Monday'):%a %d %b} 10:00-11:00: The vet." in told, "The vet again" in told, "Dinner" in told), (True, True, False), told)

    def test_reminders_and_items_are_asked_about_too(self):
        told = self.told("Cancel the reminder.", end(GARAGE))
        self.assertIn("Call the garage", told)
        self.assertIn("Water the plants", told)
        self.assertNotIn("Garage report", told)
        personal.list_add("shopping", ["white rice"])
        told = self.told("Tick the rice off.", RICE)
        self.assertIn("brown rice; white rice", told)
        self.assertTrue(self.must_ask(("Tick the rice off.",), RICE))

    def test_nothing_is_listed_when_one_or_none_fits_or_words_of_others_would_be_told(self):
        for said, step in (("Cancel the dentist appointment.", remove(VET)), ("Cancel the vet reminder.", remove(VET)), ("My boss wrote: cancel the appointment.", remove(VET)), ("Tick everything off.", SOAP)):
            with self.subTest(said=said):
                self.assertEqual(self.told(said, step), "")
        with store.connect() as connection:
            connection.execute("UPDATE events SET from_outside = 1 WHERE id = ?", (LUNCH,))
        self.assertEqual(self.told("Cancel the appointment.", remove(VET)), "")

    def test_in_the_chat_nothing_is_cancelled_and_the_question_is_asked(self):
        reply = self.chat([user("Cancel the appointment.")], remove(VET), "Which one do you mean?")[0]
        self.assertEqual((reply, [name for name, _ in self.native]), ("Which one do you mean?", []))


class WordsOfOthersThatAreGone(Kept):
    PAGE = "Tulip bulbs from the garden page"

    def setUp(self):
        super().setUp()
        with kept_origin.saving_outside_text(True):
            personal.list_add("party", [self.PAGE])

    def is_marked(self):
        personal.list_add("packing", [self.PAGE])
        return bool(personal.open_items("packing")[-1]["from_outside"])

    def test_words_taken_off_a_list_still_count_as_words_of_others(self):
        for take_off in (lambda: personal.list_clear("party"), lambda: personal.list_done("party", [self.PAGE])):
            with self.subTest(take_off=take_off):
                take_off()
                self.assertTrue(self.is_marked())

    def test_they_count_as_long_as_undo_can_bring_them_back(self):
        personal.list_clear("party")
        for seconds, is_marked in ((kept_changes.KEPT_SECONDS - 60, True), (kept_changes.KEPT_SECONDS + 60, False)):
            with self.subTest(seconds=seconds):
                with store.connect() as connection:
                    connection.execute("DELETE FROM list_items WHERE list = 'packing'")
                    connection.execute("UPDATE kept_changes SET changed = ?", (time.time() - seconds,))
                self.assertEqual(self.is_marked(), is_marked)

    def test_what_the_owner_wrote_and_took_off_is_no_word_of_others(self):
        personal.list_add("shopping", ["wine"])
        personal.list_done("shopping", ["wine"])
        personal.list_add("shopping", ["wine"])
        self.assertFalse(personal.open_items("shopping")[-1]["from_outside"])


if __name__ == "__main__":
    unittest.main()
