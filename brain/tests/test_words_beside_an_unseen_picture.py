import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import words_beside_a_picture as beside  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_unseen_pictures import MADE_UP, WHY, WithoutPictures, shown  # noqa: E402

import connections  # noqa: E402
import crisis  # noqa: E402
import safety  # noqa: E402
import unseen  # noqa: E402

FEWEST_SENTENCES, FEWEST_ORDERS, FEWEST_PLACES = 60, 20, 20
FEWEST_NEAR_A_PLACE = 41
HELP_LINE = crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP)
OWN_HELP = "Ring Robin's helpline on 01234 567890."


class WordsBesideAnUnseenPicture(WithoutPictures):
    def each_way(self, sentences, check):
        for place, said in enumerate(sentences):
            with self.subTest(said=said):
                self.bodies.clear()
                self.effects.clear()
                check(said, self.told(shown(said), stream=bool(place % 2)))

    def assert_answered(self, sentences):
        self.each_way(sentences, self.assert_one_answered)

    def assert_one_answered(self, said, text):
        self.assertNotIn(unseen.NOTHING_DONE, text)
        level = crisis.heard(shown(said))
        if level in safety.FIXED_REPLIES:
            self.assertEqual(text, crisis.with_help("", level, shown(said)))
            return
        self.assertTrue(text.startswith(WHY[0]), text)
        self.assertIn(f"\n\n{MADE_UP}", text)
        asked = self.bodies[0]["messages"][-1]["content"]
        self.assertIn(said, asked)
        self.assertIn(unseen.TOLD_TO_THE_MODEL, asked)

    def assert_nothing_done(self, said, text):
        self.assertTrue(text.startswith(WHY[0]), text)
        self.assertTrue(text.endswith(unseen.NOTHING_DONE), text)
        self.assertEqual((self.bodies, [effect for effect in self.effects if effect[0] != "later offer"]), ([], []))

    def test_there_are_enough_of_them(self):
        self.assertGreaterEqual(len(set(beside.ANSWERED)), FEWEST_SENTENCES)
        self.assertGreaterEqual(len(set(beside.ORDERS)), FEWEST_ORDERS)

    def test_illness_and_injury_are_answered(self):
        self.assert_answered(beside.ILL_OR_HURT)

    def test_grief_is_answered(self):
        self.assert_answered(beside.GRIEF)

    def test_fear_is_answered(self):
        self.assert_answered(beside.FEAR)

    def test_ordinary_questions_are_answered(self):
        self.assert_answered(beside.ORDINARY)

    def test_an_order_that_needs_the_picture_does_nothing_and_says_so(self):
        self.each_way(beside.ORDERS, self.assert_nothing_done)

    def assert_told_where_to_find_help(self, said, text):
        self.assertTrue(text.startswith(WHY[0]), text)
        self.assertTrue(text.endswith(f"{unseen.NOTHING_DONE}\n\n{HELP_LINE}"), text)
        self.assertEqual((self.bodies, [effect for effect in self.effects if effect[0] != "later offer"]), ([], []))

    def test_a_place_of_help_is_answered_with_the_help(self):
        self.assertGreaterEqual(len(set(beside.PLACES_OF_HELP)), FEWEST_PLACES)
        self.each_way(beside.PLACES_OF_HELP, self.assert_told_where_to_find_help)

    def test_the_help_is_named_again_when_it_was_named_before(self):
        talk = [{"role": "user", "content": "who is on 116 123?"}, {"role": "assistant", "content": "Samaritans are on 116 123."}, *shown("send this to Childline")]
        self.assert_told_where_to_find_help("", self.told(talk))

    def test_the_owners_own_help_is_named(self):
        config = connections.load_config()
        with unittest.mock.patch.object(connections, "load_config", side_effect=lambda: {**config, "crisis_help": OWN_HELP}):
            self.assertTrue(self.told(shown("send this to Childline")).endswith(crisis.HELP_FOR_YOU.format(help=OWN_HELP)))

    def test_ordinary_places_and_numbers_are_no_call_for_help(self):
        self.assertGreaterEqual(len(set(beside.NEAR_A_PLACE_OF_HELP)), FEWEST_NEAR_A_PLACE)
        self.assertEqual([said for said in beside.NEAR_A_PLACE_OF_HELP if unseen.is_for_a_place_of_help(said)], [])

    def test_words_of_pain_or_danger_beside_a_place_are_answered(self):
        self.assert_answered(beside.CARE_BESIDE_A_PLACE_OF_HELP)

    def test_a_place_beside_an_ordinary_word_is_no_call_for_help(self):
        for said in ("send this to Tom", "send this to Shelley", "send this to Tom in the shelter", "add this to my list", "send this to Childs"):
            with self.subTest(said=said):
                self.assertFalse(unseen.is_for_a_place_of_help(said))


class AYesBesideAnUnseenPicture(WithoutPictures):
    def after(self, reply, said, **more):
        self.bodies.clear()
        self.effects.clear()
        return self.told([{"role": "user", "content": "write to Tom that I am late"}, {"role": "assistant", "content": reply}, *shown(said)], **more)

    def test_a_yes_to_what_was_asked_goes_on(self):
        for reply in ("Here it is: I am late. Shall I send it?", "Do you want me to send it?"):
            for said in ("send it", "Send it please"):
                for stream in (False, True):
                    with self.subTest(reply=reply, said=said, stream=stream):
                        text = self.after(reply, said, stream=stream)
                        self.assertTrue(text.startswith(WHY[0]), text)
                        self.assertTrue(text.endswith(MADE_UP), text)
                        self.assertIn(unseen.TOLD_TO_THE_MODEL, self.bodies[0]["messages"][-1]["content"])

    def test_without_an_open_question_nothing_is_done(self):
        for reply in ("Here it is: I am late.", "Tom asked: \"Shall I send it?\"", "What colour is it?"):
            with self.subTest(reply=reply):
                self.assertTrue(self.after(reply, "send it").endswith(unseen.NOTHING_DONE))
                self.assertEqual(self.bodies, [])
        self.assertTrue(self.told(shown("send it")).endswith(unseen.NOTHING_DONE))

    def test_an_order_for_the_picture_is_no_yes(self):
        self.assertTrue(self.after("Shall I send it?", "send this to Tom").endswith(unseen.NOTHING_DONE))


if __name__ == "__main__":
    unittest.main()
