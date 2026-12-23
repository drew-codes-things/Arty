import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import picture_words  # noqa: E402
from picture_words import SQUARE, TALL, WIDE, Wish  # noqa: E402

ASKS = {
    "draw me a boat on a lake": ("a boat on a lake", SQUARE), "Draw a cat please": ("a cat", SQUARE),
    "hey arty, can you draw me a picture of a lighthouse at dusk?": ("a lighthouse at dusk", SQUARE),
    "make a picture of a red boat": ("a red boat", SQUARE), "create an image of mountains in the snow": ("mountains in the snow", SQUARE),
    "paint me a sunset": ("a sunset", SQUARE), "paint a picture of the sea": ("the sea", SQUARE),
    "generate a logo for a bakery": ("a logo for a bakery", SQUARE), "I\u2019d like a drawing of two foxes": ("two foxes", SQUARE),
    "make me a wide picture of a beach": ("a wide picture of a beach", WIDE), "sketch a dragon": ("a dragon", SQUARE),
    "can you make a cute cartoon of a robot": ("a cute cartoon of a robot", SQUARE), "draw a tree in portrait format": ("a tree in portrait format", TALL),
}
DOES_NOT_ASK = (
    "", "draw", "can you draw?", "how do I draw a cat", "draw a conclusion", "draw a quick diagram of the network", "draw me a chart of sales",
    "paint the fence", "paint my room blue", "draw a cat in ascii", "draw up a plan", "sketch out a plan", "make a picture of my screen",
    "draw a line under it", "draw on what you know", "drawing is fun", "draw the curtains", "make a table of prices", "make me a sandwich",
    "show me a picture of a kestrel", "make a note of the picture of dad", "create a picture frame shopping list", "draw a cat " * 80,
)
LAST = Wish("a cat", WIDE)
LEFT_TO_THE_MODEL = {"with a hat": "a cat, with a hat", "make it blue": "a cat, blue", "add a tree please": "a cat, add a tree", "": None, "make it svg": None,
                     "in the snow " * 20: None}
CHANGES = {
    "again": LAST, "another one please": LAST, "draw it again": LAST, "try once more": None, "wider": LAST, "make it a bit taller": Wish("a cat", TALL),
    "square": Wish("a cat", SQUARE), "a bit darker": Wish("a cat, a bit darker", WIDE),     "can you make it more colourful?": Wish("a cat, more colourful", WIDE), "make the picture blue": Wish("a cat, blue", WIDE),
    "brighter please": Wish("a cat, brighter", WIDE), "in french": None, "make it rhyme": None, "make it blue": None, "with a hat": None, "in the snow": None,
    "but at night": None, "add a tree": None, "more formal": None, "less words": None, "turn it into a poem": None, "what is in the picture": None,
    "thanks": None, "more": None, "what is it?": None, "why is it darker?": None, "in 5 minutes remind me": None, "add milk to the shopping list": None,
    "with whom?": None, "": None, "a bit darker " * 20: None,
}


class Words(unittest.TestCase):
    def test_what_asks_for_a_picture(self):
        for said, (text, size) in ASKS.items():
            with self.subTest(said):
                self.assertEqual(picture_words.wish_in(said), Wish(text, size))

    def test_what_does_not(self):
        for said in DOES_NOT_ASK:
            with self.subTest(said[:60]):
                self.assertIsNone(picture_words.wish_in(said))

    def test_only_clear_changes_to_the_last_picture_are_read_from_the_words(self):
        for said, wish in CHANGES.items():
            with self.subTest(said[:60]):
                self.assertEqual(picture_words.clear_change(said, LAST), wish)

    def test_the_change_the_model_asks_for_is_the_persons_own_words(self):
        for said, text in LEFT_TO_THE_MODEL.items():
            with self.subTest(said[:60]):
                self.assertEqual(picture_words.any_change(said, LAST), Wish(text, WIDE) if text else None)

    def test_what_stops_it(self):
        for said, stops in {"stop": True, "stop drawing": True, "cancel the picture please": True, "never mind": True, "don't draw it": True,
                            "stop the music": False, "stop it raining": False, "draw a stop sign": False}.items():
            with self.subTest(said):
                self.assertEqual(picture_words.asks_to_stop(said), stops)


if __name__ == "__main__":
    unittest.main()
