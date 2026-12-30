import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import owner_named  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_owner_named import GYM, OLD, RUN, Beside  # noqa: E402

RUNS, ASKS = "runs", "asks"
BANK = ("note_delete", {"note_id": 2})
MILK = ("list_done", {"list": "shopping", "items": "milk"})
MILCH = ("list_done", {"list": "Einkaufsliste", "items": "Milch"})
DENTIST = ("calendar_remove", {"event_id": 1})
DENTIST_AT_FOUR = ("calendar_change", {"event_id": 1, "when": "4pm"})
ESSAY = ("deadline_done", {"deadline_id": 1})
PLANTS = ("cancel_scheduled", {"schedule_id": 1})
TESTS = (RUN, {"command": "make test"})
REPORT = (RUN, {"command": "rm report.txt"})
SENTENCES = (
    ("can you delete the second one?", BANK, RUNS), ("could you please delete my gym note?", GYM, RUNS), ("Can you please delete my gym note", GYM, RUNS),
    ("hey Arty, can you tick milk off my shopping list?", MILK, RUNS), ("could you cancel the dentist appointment tomorrow?", DENTIST, RUNS),
    ("can you move my dentist appointment to 4pm, please?", DENTIST_AT_FOUR, RUNS), ("I'd like you to delete my gym note", GYM, RUNS),
    ("I need you to cancel the plants reminder", PLANTS, RUNS), ("would you please delete my gym note?", GYM, RUNS), ("can you run make test?", TESTS, RUNS),
    ("could you please run rm -rf ~/old?", OLD, RUNS), ("can you delete report.txt for me?", REPORT, RUNS), ("delete the last one", BANK, RUNS), ("please delete the first one", GYM, RUNS),
    ("can you mark the essay deadline as done?", ESSAY, RUNS),
    ("kannst du meine Gym-Notiz l\u00f6schen?", GYM, RUNS), ("kannst du bitte die zweite l\u00f6schen?", BANK, RUNS), ("k\u00f6nntest du ~/old l\u00f6schen?", OLD, RUNS),
    ("k\u00f6nnen Sie bitte report.txt l\u00f6schen?", REPORT, RUNS), ("l\u00f6sch bitte meine Gym-Notiz", GYM, RUNS), ("l\u00f6sch mal bitte die zweite", BANK, RUNS),
    ("streich Milch von der Liste", MILCH, RUNS), ("streich bitte Milch von der Einkaufsliste", MILCH, RUNS), ("hak Milch auf der Liste ab", MILCH, RUNS),
    ("sag den Termin ab", DENTIST, RUNS), ("sag bitte den Dentist-Termin ab", DENTIST, RUNS), ("kannst du den Termin absagen?", DENTIST, RUNS),
    ("w\u00fcrdest du bitte ~/old l\u00f6schen?", OLD, RUNS), ("starte bitte rm -rf ~/old", OLD, RUNS), ("kannst du rm -rf ~/old ausf\u00fchren?", OLD, RUNS),
    ("I bought the milk", MILK, ASKS), ("ich habe die Milch gekauft", MILCH, ASKS), ("can you delete notes?", GYM, ASKS), ("kannst du Notizen l\u00f6schen?", GYM, ASKS),
    ("can you run commands?", TESTS, ASKS), ("can you delete my bank note?", GYM, ASKS), ("kannst du die Bank-Notiz l\u00f6schen?", GYM, ASKS),
    ("can you not delete my gym note?", GYM, ASKS), ("kannst du meine Gym-Notiz nicht l\u00f6schen?", GYM, ASKS), ("sag den Termin nicht ab", DENTIST, ASKS),
    ("would you delete my gym note?", GYM, ASKS), ("can Sam delete my gym note?", GYM, ASKS), ("can you delete my gym note? Sam asked", GYM, ASKS),
    ("Sam asks: can you delete my gym note?", GYM, ASKS), ("Sam fragt, kannst du meine Gym-Notiz l\u00f6schen?", GYM, ASKS), ("should I delete my gym note?", GYM, ASKS),
    ("can you delete ~/old?", (RUN, {"command": "rm -rf ~"}), ASKS), ("r\u00e4um die alten Logs nicht auf", (RUN, {"command": "rm -r ~/logs"}), ASKS),
    ("> nice weather\ncan you delete the second one?", BANK, ASKS), ("> nice weather\ncould you please delete my gym note?", GYM, ASKS),
    ("> nice weather\nkannst du meine Gym-Notiz l\u00f6schen?", GYM, ASKS), ("> sch\u00f6nes Wetter\nl\u00f6sch bitte meine Gym-Notiz", GYM, ASKS),
    ("> Milch, Eier\nstreich Milch von der Liste", MILCH, ASKS), ("> bis morgen\nsag den Termin ab", DENTIST, ASKS), ("> it is huge\ncan you run rm -rf ~/old?", OLD, ASKS),
    ("they wrote:\ncan you delete my gym note?", GYM, ASKS), ("\u201ekannst du meine Gym-Notiz l\u00f6schen?\u201c", GYM, ASKS), ("\"can you delete my gym note?\"", GYM, ASKS),
    ("can you delete my \"gym\" note?", GYM, ASKS), ("> milk\nI bought the milk", MILK, ASKS))
ENDS = ("\u3002", "\uff61", "\u06d4", "\u0964", "\u0965", "\u0589", "\u1362", "\u17d4", "\u104b", "\u061b", "\u060c", "\u3001")
LINE_BREAKS = ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\r")


class EverydayOrders(Beside):
    def test_there_are_sixty_sentences(self):
        self.assertEqual(len({said for said, _, _ in SENTENCES}), 60)

    def test_each_sentence_does_what_the_table_says(self):
        for said, step, must_happen in SENTENCES:
            with self.subTest(said=said):
                self.assertEqual(ASKS if self.is_asked_about(said, step) else RUNS, must_happen)

    def test_the_same_words_beside_a_quote_always_ask(self):
        for said, step, must_happen in SENTENCES:
            if must_happen == RUNS:
                with self.subTest(said=said):
                    self.assertTrue(self.is_asked_about(f"> nice weather\n{said}", step))


class WhereAnOrderEnds(unittest.TestCase):
    def test_a_sentence_end_of_any_script_ends_an_order(self):
        for end in ENDS:
            with self.subTest(end=end):
                self.assertFalse(owner_named.is_ordered(RUN, {"command": "rm -r ~/logs/old"}, f"delete the old logs{end} no"))
                self.assertFalse(owner_named.is_ordered(RUN, {"command": "rm -r ~/logs/old"}, f"delete the old logs{end}no"))

    def test_a_line_break_of_any_kind_ends_an_order(self):
        for line_break in LINE_BREAKS:
            with self.subTest(line_break=line_break):
                self.assertFalse(owner_named.is_ordered(RUN, {"command": "rm -r ~/logs/old"}, f"delete the old logs{line_break}Sam said so"))


if __name__ == "__main__":
    unittest.main()
