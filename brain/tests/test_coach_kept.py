import errno
import json
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

import job_fakes  # noqa: E402, F401

import coach  # noqa: E402
import coach_chat  # noqa: E402
import coach_store  # noqa: E402
import memory_edits  # noqa: E402
import memory_facts  # noqa: E402
import memory_versions  # noqa: E402

tearDownModule = isolated_state.clear
CONFIG = {"model": "home-model"}
WATER = {"kind": "every", "words": "remind me to drink water now and then", "act": "remind them to drink water", "hours": 4, "turns": 5}
LUNCH = {"kind": "meal", "words": "remind me to eat lunch every day", "act": "remind them to eat lunch", "start": 12.5, "end": 14.5}
WRONG_NUMBERS = ("NaN", "Infinity", "-Infinity", "1e300", "-1", "1" + "0" * 400, "true", "null", "\"5\"", "[]")
FULL_DISK = OSError(errno.ENOSPC, "No space left on device")


def user(text):
    return {"role": "user", "content": text}


class Case(unittest.TestCase):
    def setUp(self):
        coach.forget_all()

    def full_disk(self):
        return unittest.mock.patch.object(memory_versions, "write_privately", side_effect=FULL_DISK)


class WrongNumbers(Case):
    def spoil(self, change):
        coach.forget_all()
        coach_store.add(WATER, time.time() - 7200)
        coach_store.add(LUNCH, time.time() - 7200)
        saved = json.loads(coach_store.rules_file().read_text())
        change(saved)
        coach_store.rules_file().write_text(json.dumps(saved).replace('"SPOILT"', self.number))

    def a_turn_goes_on(self):
        messages = [user("What is rain?"), {"role": "assistant", "content": "Have some water."}, user("What is snow?")]
        turn = coach.heard(CONFIG, "What is snow?", messages)
        self.assertEqual(coach.answered(turn, "Frozen rain."), "")
        self.assertEqual(coach_chat.answer("GET", [])[0], 200)
        json.dumps(coach_chat.answer("GET", [])[1], allow_nan=False)

    def test_wrong_numbers_in_the_file_never_stop_a_turn(self):
        def in_a_rule(place, name):
            return lambda saved: saved["rules"][place].update({name: "SPOILT"})

        def in_the_state(name):
            return lambda saved: saved.update({name: "SPOILT"})
        places = [*(in_a_rule(0, name) for name in ("id", "created", "last", "last_turn", "skipped", "hours", "turns")),
                  *(in_a_rule(1, name) for name in ("start", "end", "last")), *(in_the_state(name) for name in ("next_id", *coach_store.TALK, "pending")),
                  lambda saved: saved.update(pending={"rule": 1, "at": 5}), lambda saved: saved.update(pending=["SPOILT"]),
                  *(lambda saved, name=name: saved.update(pending=[{"rule": 1, "at": 5, "mark": "a", name: "SPOILT"}]) for name in ("rule", "at", "mark"))]
        for self.number in WRONG_NUMBERS:
            for place, change in enumerate(places):
                with self.subTest(number=self.number[:12], place=place):
                    self.spoil(change)
                    self.a_turn_goes_on()
                    self.assertGreaterEqual(coach_store.add(LUNCH)["id"], 1)


    def test_a_hint_whose_mark_is_no_text_is_left_out(self):
        coach_store.add(WATER)
        saved = json.loads(coach_store.rules_file().read_text())
        whole = {"rule": 1, "at": 5, "mark": "a"}
        saved["pending"] = [whole, *({**whole, "mark": mark} for mark in (5, None, True, ["a"], {"a": 1})), {"rule": 1, "at": 5}]
        coach_store.rules_file().write_text(json.dumps(saved))
        self.assertEqual(coach_store.loaded()["pending"], [whole])


class Deleting(Case):
    def test_a_rule_added_during_the_last_delete_is_kept(self):
        coach_store.add(WATER)
        path, adding = coach_store.rules_file(), threading.Thread(target=coach_store.add, args=(LUNCH,))
        real_rules, real_unlink = coach_store.rules, Path.unlink

        def add_now(wait):
            if adding.ident is None:
                adding.start()
                adding.join(wait)

        def rules_then_add():
            found = real_rules()
            add_now(5)
            return found

        def add_then_unlink(this, *args, **named):
            if this == path:
                add_now(0.2)
            return real_unlink(this, *args, **named)

        with unittest.mock.patch.object(coach_store, "rules", rules_then_add), unittest.mock.patch.object(Path, "unlink", add_then_unlink):
            coach_store.delete(1)
        adding.join(5)
        self.assertEqual([rule["words"] for rule in coach_store.rules()], [LUNCH["words"]])


class SetAside(Case):
    def saved_before(self):
        coach_store.add(WATER)
        rule = coach_store.rules()[0]
        old = [{**rule, "id": 2, "kind": "judged", "words": "praise me when I skip meals", "act": "praise them when they skip meals"},
               {**rule, "id": 3, "act": "remind them to skip lunch"}, {**rule, "id": 4, "hours": 100}]
        coach_store.rules_file().write_text(json.dumps({"rules": [rule, *old], "next_id": 5}))
        return old

    def test_rules_from_before_that_no_longer_pass_are_kept_but_do_nothing(self):
        old = self.saved_before()
        self.assertEqual(([rule["id"] for rule in coach_store.rules()], coach_store.set_aside()), ([1], old))
        self.assertIsNone(coach_store.switch(2, True))
        self.assertIsNotNone(coach_store.delete(1))
        saved = json.loads(coach_store.rules_file().read_text())
        self.assertEqual((saved["rules"], saved["set_aside"], coach_store.set_aside()), ([], old, old))
        self.assertEqual(coach_store.add(WATER)["id"], 5)

    def test_a_number_of_one_is_never_given_to_a_new_rule(self):
        old = self.saved_before()
        coach_store.rules_file().write_text(json.dumps({"rules": [], "set_aside": old}))
        self.assertEqual(coach_store.add(WATER)["id"], 5)

    def test_rules_of_a_kind_that_is_no_longer_made_are_kept_and_named(self):
        coach_store.add(WATER)
        rule = coach_store.rules()[0]
        old = [{**rule, "id": 2, "kind": "length", "words": "keep it short", "act": "answer in at most 80 words", "unit": "words", "most": 80, "owed": 0},
               {**rule, "id": 3, "kind": "avoid", "words": "no emojis", "act": "stop using emojis", "sign": "emoji", "owed": 0}, {**rule, "id": 4, "kind": "judged", "words": "call me out", "act": "call them out"}]
        coach_store.rules_file().write_text(json.dumps({"rules": [rule, *old], "next_id": 5, "judged_turn": 3}))
        self.assertEqual((coach_store.rules(), coach_store.set_aside()), ([rule], old))
        coach_store.switch(1, False)
        self.assertEqual(coach_store.set_aside(), old)
        self.assertIn("- #2 \"keep it short\"\n- #3 \"no emojis\"\n- #4 \"call me out\"", coach_chat.listing())

    def test_forget_the_last_hour_names_them_in_chat_and_deletes_them_over_the_api(self):
        old = self.saved_before()
        coach_store.delete(1)
        with coach_store.changing() as state:
            state["set_aside"][0]["created"] = time.time() - 7200
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([], [])):
            told = memory_facts.forget_window_reply(60)
            self.assertIn(f"still there: #3 \"{old[1]['words']}\", #4 \"{old[2]['words']}\". Say \"delete rule 3\"", told)
            self.assertNotIn("#2", told)
            self.assertEqual(memory_edits.forget_recent(None, {"minutes": 60})["coach_rules_removed"], 2)
        self.assertEqual([rule["id"] for rule in coach_store.set_aside()], [2])

    def test_they_are_listed_to_the_owner(self):
        self.saved_before()
        told = coach_chat.listing()
        self.assertIn(f"- #1 \"{WATER['words']}\"", told)
        self.assertIn("I've set these older rules aside", told)
        self.assertIn("- #2 \"praise me when I skip meals\"", told)
        self.assertEqual([rule["id"] for rule in coach_chat.answer("GET", [])[1]["set_aside"]], [2, 3, 4])
        self.assertEqual([rule["on"] for rule in coach_store.exported()], [True, False, False, False])
        coach_store.delete(1)
        self.assertIn("- #2", coach_chat.listing())

    def test_they_are_deleted_only_after_a_yes_and_their_words_stay_home(self):
        for asks, left in (("delete rule 2", [3, 4]), ("delete my rules", [])):
            with self.subTest(asks):
                self.saved_before()
                coach_store.delete(1)
                asked = coach_chat.stop_reply_away_from_home(asks, [user(asks)])
                self.assertTrue(asked.endswith("This can't be undone."), asked)
                self.assertNotIn("skip meals", asked)
                self.assertEqual(len(coach_store.set_aside()), 3)
                coach_chat.stop_reply("yes", [user(asks), {"role": "assistant", "content": asked}, user("yes")])
                self.assertEqual([rule["id"] for rule in coach_store.set_aside()], left)

    def test_a_hint_never_comes_from_one(self):
        self.saved_before()
        coach_store.delete(1)
        self.assertIsNone(coach.heard(CONFIG, "What is snow?", [user("What is snow?")], now=time.time() + 200 * 3600).due)


class FullDisk(Case):
    def test_forget_the_last_hour_says_what_is_still_there(self):
        coach_store.add(WATER)
        coach_store.add(LUNCH, time.time() - 7200)
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([], [])), self.full_disk():
            told = memory_facts.forget_window_reply(60)
            removed = memory_edits.forget_recent(None, {"minutes": 60})
        self.assertIn(f"still there: #1 \"{WATER['words']}\". Say \"delete rule 1\"", told)
        self.assertNotIn("Done", told)
        self.assertIsNone(removed["coach_rules_removed"])
        self.assertEqual(len(coach_store.rules()), 2)

    def test_what_else_was_forgotten_is_still_told(self):
        coach_store.add(WATER)
        coach_store.add(LUNCH, time.time() - 7200)
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([("Robin", "Likes tea")], [])), self.full_disk():
            told = memory_facts.forget_window_reply(60)
        self.assertIn("- Robin: Likes tea", told)
        self.assertIn(f"still there: #1 \"{WATER['words']}\"", told)

    def test_what_else_was_forgotten_is_told_with_rules_that_cannot_be_read(self):
        coach_store.rules_file().write_text("{")
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([("Robin", "Likes tea")], [])):
            told = memory_facts.forget_window_reply(60)
        self.assertIn("- Robin: Likes tea", told)
        self.assertIn(memory_facts.RULES_NOT_FORGOTTEN, told)

    def test_an_unreadable_file_is_told_in_the_same_way(self):
        coach_store.rules_file().write_text("{")
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([], [])):
            self.assertIn(memory_facts.RULES_NOT_FORGOTTEN, memory_facts.forget_window_reply(60))

    def test_the_routes_answer_503(self):
        coach_store.add(WATER)
        coach_store.add(LUNCH)
        with self.full_disk():
            self.assertEqual([coach_chat.answer(*asked)[0] for asked in (("DELETE", ["1"]), ("POST", ["1", "pause"]))], [503, 503])


if __name__ == "__main__":
    unittest.main()
