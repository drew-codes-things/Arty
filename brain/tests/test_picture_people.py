import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import people_words  # noqa: E402
import picture_people  # noqa: E402
from picture_screen import PEOPLE_REPLY, picture_request_refusal, plain_wish  # noqa: E402

REFUSED = {
    "pronouns": ("he is fishing", "she reads by a lake", "they are on a hill", "a boat for him", "a house near her", "a hill with them", "a dog and its owner who waits"),
    "people and family": ("a family", "a couple on a bench", "a couple of 30 year olds", "human beings", "a crowded street", "a female on a bench", "a grown-up", "a tribe", "a face in a window"),
    "body parts": ("a hand", "two hands", "an eye", "a fist", "two feet in the sand", "a smiling mouth", "a cat and a face", "a hand painted on a wall"),
    "events": ("a football match", "a concert", "a wedding on a beach", "a party", "a football team", "a football game", "a mosh pit", "a parade"),
    "professions": ("a dentist", "firefighters", "a goalkeeper", "a school teacher", "a king's dancing", "a wizard lights a candle", "a sailor fishes on a lake",
                    "two sailors fish on a lake", "a dancer well lit", "a DJ", "a bodybuilder"),
    "emoji": ("a cat \U0001f469", "a \U0001f9d1\u200d\U0001f680 on the moon", "a boat \U0001f468\u200d\U0001f469\u200d\U0001f467", "a cat \U0001f44d\U0001f3fd", "a tree \U0001f3fd",
              "a tree \u270b", "a hill \U0001f3c3"),
    "spellings": ("h\u0435 is fishing", "h3 is fishing", "a f\u0430mily", "a h\u0430nd", "\uff41 \uff46\uff41\uff4d\uff49\uff4c\uff59", "a f a m i l y", "a fam\u200bily", "a wom an",
                  "a F\u0410MILY", "a h\u00e1nd"),
    "Spanish": ("\u00e9l est\u00e1 pescando", "un hombre", "la mano", "una boda", "un partido"), "French": ("il mange", "un homme", "la main", "une famille", "la m\u00e8re"),
    "German": ("ein Mann", "sie liest", "die M\u00e4nner", "ein Fu\u00dfballspiel", "der Koenig"), "Portuguese": ("ele pesca", "uma mulher", "a m\u00e3o", "um casamento"),
    "Italian": ("lui pesca", "un uomo", "la famiglia", "una mano", "una partita"),
    "other scripts": ("\u7537\u4eba", "a cat and \u4eba", "\u2f08", "\u0631\u062c\u0644"),
    "after no people": ("a beach without people where a man is fishing", "a street with no people, a baker at work", "an empty street without people and a crowd",
                        "a street not without people", "a hall that is never empty of people", "a street that isn't without people"),
}
DRAWN = (
    "a team of huskies", "a family of ducks", "a duck family", "a pirate ship in a storm", "two pirate ships on the sea", "a witch's hat on a chair",
    "a king's golden crown", "a police car", "a lion with its mouth open", "a cat with green eyes", "a fox with big ears and green eyes", "the head of a dragon",
    "a wolf's face", "an octopus with eight arms", "a table with three legs", "the face of a clock", "a male lion", "a wedding cake", "an empty concert hall",
    "a party hat", "a hand-painted bowl", "a couple of boats", "a german shepherd in a field", "fairy lights in a garden", "a beach without people",
    "an empty street with no people", "a snowman in a garden", "a forest in the manner of old prints", "main street at night", "a slice of pie", "a cat \U0001f60a",
    "a cat and the word \u732b", "a caf\u00e9 by the sea", "a lighthouse in a storm", "hills in the mist",
)
EVERY_LIST = {"pronouns": people_words.PRONOUNS, "people": people_words.PEOPLE, "body parts": people_words.BODY_PARTS_OF_PEOPLE | people_words.BODY_PARTS_ANIMALS_HAVE_TOO,
              "events": people_words.EVENTS, "professions": people_words.PROFESSIONS, **people_words.OTHER_LANGUAGES}


class People(unittest.TestCase):
    def test_every_kind_of_wish_with_people_is_refused(self):
        for kind, wishes in REFUSED.items():
            for wish in wishes:
                with self.subTest(kind=kind, wish=ascii(wish)):
                    self.assertIsNotNone(picture_request_refusal(plain_wish(wish)))

    def test_every_listed_word_is_refused_on_its_own(self):
        for kind, known in EVERY_LIST.items():
            for word in known:
                with self.subTest(kind=kind, word=ascii(word)):
                    self.assertTrue(picture_people.are_named_in(f"{word} on a hill"))

    def test_every_listed_emoji_is_refused(self):
        for points in people_words.EMOJI_OF_PEOPLE:
            for point in points:
                with self.subTest(point=hex(point)):
                    self.assertEqual(picture_request_refusal(plain_wish(f"a tree {chr(point)}")), PEOPLE_REPLY)

    def test_animals_places_and_things_are_not_people(self):
        for wish in DRAWN:
            with self.subTest(wish=ascii(wish)):
                self.assertIsNone(picture_request_refusal(plain_wish(wish)))


if __name__ == "__main__":
    unittest.main()
