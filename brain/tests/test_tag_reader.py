import json
import random
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tag_reader  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CONTRACT = json.loads((FIXTURES / "emotions.json").read_text())
EXAMPLES = json.loads((FIXTURES / "reply_tag_examples.json").read_text())
SPLIT_ROUNDS = 25_000
LONGEST_PIECE = 12
FLOOD_CHARS = 200_000
FLOOD_SECONDS = 20
HAPPY = {"type": "emotion", "name": "happy", "strength": 0.6, "seconds": 5}
PARTS = ("[[emotion:happy 0.8 4s]]", "[[gesture:wave]]", "[[outfit:red-dress]]", "[[emotion:hapy]]", "[[emotoin:happy]]",
         "[emotion:sad]", "[[emotion:happy]", "[[emotion:happy [[gesture:nod]]]]", "[[emotion:calm ", "[[", "]]", "[", "]",
         "[[emo", ":", " ", "  ", "\t", "\n", "\n\n", "```\n", "`", "~~~", "[[Home]]", "a[[0]]", "Hello there. ", "0.5", "4s",
         "emotion", "happy", "x", "\U0001f600", "é", "word " * 30, "[[emotion:" + " " * 130)
ORDINARY = ("if [[ -f x ]]; then ", "[[Home page]] ", "a[[0]] = b[1][2]; ", "[link](https://x.test) ",
            "[Emotion: happy](https://x.test) ", "[outfit: red] ", "[gesture:wave]] ", "`[[emotion:happy]]` ",
            "\n```\n[[gesture:nod]]\n```\n", "\n~~~\n[[outfit:red]]\n~~~\n", "[x] ", "[1]", "] ", "]] ", "[[ ", "[[emo ",
            "[[note:happy]] ", "[[gesture drawing]] ", "words ", "\n", "  ", "\U0001f600")


def merged(parts: list) -> tuple[str, list]:
    text, cues = "", []
    for part in parts:
        if isinstance(part, str):
            text += part
        else:
            cues.append((len(text), part))
    return text, cues


def read(*pieces: str, cut_off: bool = False) -> tuple[str, list]:
    reader = tag_reader.TagReader()
    parts = [part for piece in pieces for part in reader.read(piece)]
    return merged(parts + reader.finish(cut_off))


def shown_cue(cue: dict) -> str:
    if cue["type"] == "emotion":
        return f"emotion {cue['name']} {cue['strength']} {cue['seconds']}s"
    return f"{cue['type']} {cue.get('name') or cue['id']}"


def cut_at_random(chance: random.Random, text: str) -> list[str]:
    pieces, start = [], 0
    while start < len(text):
        size = 1 if chance.random() < 0.4 else chance.randint(1, LONGEST_PIECE)
        pieces.append(text[start:start + size])
        start += size
    return pieces


class TheNamesMatchTheContract(unittest.TestCase):
    def test_the_lists_and_limits_are_the_ones_in_the_shared_file(self):
        self.assertEqual(list(tag_reader.TYPES), CONTRACT["types"])
        self.assertEqual(list(tag_reader.EMOTIONS), CONTRACT["emotions"])
        self.assertEqual(list(tag_reader.GESTURES), CONTRACT["gestures"])
        limits = CONTRACT["limits"]
        self.assertEqual((tag_reader.DEFAULT_STRENGTH, tag_reader.DEFAULT_SECONDS, tag_reader.MIN_SECONDS, tag_reader.MAX_SECONDS,
                          tag_reader.MAX_TAG_CHARS),
                         (limits["defaultStrength"], limits["defaultSeconds"], limits["minSeconds"], limits["maxSeconds"],
                          limits["maxTagCharacters"]))


class TagsInAReply(unittest.TestCase):
    def test_every_example_of_the_contract_whole_and_letter_by_letter(self):
        self.assertGreater(len(EXAMPLES), 20)
        for example in EXAMPLES:
            for pieces in ([example["written"]], list(example["written"])):
                with self.subTest(written=example["written"], pieces=len(pieces)):
                    text, cues = read(*pieces)
                    self.assertEqual(text, example["shown"])
                    self.assertEqual(", ".join(shown_cue(cue) for _, cue in cues) or "none", example["effect"])

    def test_a_cue_stands_where_its_sentence_starts(self):
        self.assertEqual(read("Hello there. [[emotion:happy]] I am glad."), ("Hello there. I am glad.", [(13, HAPPY)]))

    def test_settings_are_moved_into_their_limits(self):
        for written, strength, seconds in (("happy 0s", 0.6, 0.5), ("happy 3s 0", 0, 3), ("happy 7 -1 loud", 0.6, 5),
                                           ("happy 1.0 900s", 1, 15)):
            with self.subTest(written=written):
                self.assertEqual(read(f"[[emotion:{written}]] Hi"),
                                 ("Hi", [(0, {**HAPPY, "strength": strength, "seconds": seconds})]))

    def test_damaged_tags_go_without_an_effect(self):
        for written, shown in (("A [[emotoin:happy]] [[gestur:wave]] [[outfits:red]] b", "A b"),
                               ("A [[emo[[emotion:sleepy]]tion:sleepy]] b", "A b"),
                               ("A [[[gesture:nob]][emotion:sleepy]] b", "A b"), ("A [[emotion:]] b", "A b"),
                               ("A [[emotion:happy 0.7 4s I am glad.\nNext", "A I am glad.\nNext"),
                               ("A [[emotion:happy\ncalm]] b", "A \ncalm]] b"),
                               ("A [[emotion:h\u0430ppy]] b", "A b")):
            with self.subTest(written=written):
                self.assertEqual(read(written), (shown, []))

    def test_nothing_is_put_together_from_nested_tags(self):
        self.assertEqual(read("[[emo[[ges[[gesture:nod]]ture:wave]]tion:sad]] Hi")[0], "Hi")

    def test_tags_are_read_again_after_code_ends(self):
        self.assertEqual(read("Type `[[gesture:nod]]` or\n```\n[[outfit:red]]\n```\n[[emotion:happy]] Hi"),
                         ("Type `[[gesture:nod]]` or\n```\n[[outfit:red]]\n```\nHi", [(49, HAPPY)]))
        self.assertEqual(read("A lone ` here\n[[emotion:happy]] go")[0], "A lone ` here\ngo")

    def test_look_alike_letters_and_digits_are_not_keywords_or_numbers(self):
        self.assertEqual(read("[[ge\u017fture:nod]] Hi")[1], [])
        self.assertEqual(read("[[emotion:happy \u0661]] Hi"), ("Hi", [(0, HAPPY)]))

    def test_only_an_unfinished_tag_is_held_back(self):
        reader = tag_reader.TagReader()
        self.assertEqual(reader.read("Hi [[emo"), ["Hi "])
        self.assertEqual(merged(reader.read("ji]] ok"))[0], "[[emoji]] ok")
        self.assertEqual(merged(reader.read(" [b"))[0], " [b")
        self.assertEqual(merged(reader.read("ig] ["))[0], "ig] ")
        self.assertEqual(reader.finish(), ["["])

    def test_a_reply_that_is_cut_off_keeps_no_half_tag(self):
        tag = "[[emotion:happy 0.85 4s]]"
        for end in range(2, len(tag)):
            with self.subTest(end=tag[:end]):
                self.assertEqual(read(f"I am glad. {tag[:end]}", cut_off=True), ("I am glad. ", []))
        for written in ("[[outfit:red-dr", "[[gesture:no", "[[ gest"):
            self.assertEqual(read(f"I am glad. {written}", cut_off=True), ("I am glad. ", []))

    def test_a_reply_that_is_cut_off_keeps_its_ordinary_text(self):
        for written in ("a list [", "a[[0", "see [[Home pa", "`[[emotion:ha", "plain words"):
            with self.subTest(written=written):
                self.assertEqual(read(written, cut_off=True), (written, []))


class HoweverTheReplyIsCutUp(unittest.TestCase):
    def test_pieces_read_the_same_as_the_whole(self):
        chance = random.Random(73)
        for _ in range(SPLIT_ROUNDS):
            reply = "".join(chance.choice(PARTS) for _ in range(chance.randint(1, 9)))
            cut_off = chance.random() < 0.3
            pieces = cut_at_random(chance, reply)
            self.assertEqual(read(*pieces, cut_off=cut_off), read(reply, cut_off=cut_off), pieces)

    def test_ordinary_text_comes_through_unchanged(self):
        chance = random.Random(1973)
        for _ in range(SPLIT_ROUNDS):
            reply = "".join(chance.choice(ORDINARY) for _ in range(chance.randint(0, 9)))
            pieces = cut_at_random(chance, reply)
            self.assertEqual(read(*pieces), (reply, []), pieces)

    def test_a_flood_of_brackets_is_read_in_time(self):
        for unit in ("[", "[[", "]", "[[emotion:", "[[emo", "[[gesture:nod]]", "[[emo[[gesture:nod]]tion:sad]]", "[[ "):
            flood = (unit * (FLOOD_CHARS // len(unit) + 1))[:FLOOD_CHARS]
            started = time.monotonic()
            text, _ = read(flood)
            took = time.monotonic() - started
            print(f"{FLOOD_CHARS} characters of {unit!r}: {took:.2f}s", file=sys.stderr)
            self.assertLess(took, FLOOD_SECONDS, unit)
            self.assertEqual(text, read(*[flood[start:start + 777] for start in range(0, len(flood), 777)])[0])
        self.assertEqual(read("[" * FLOOD_CHARS)[0], "[" * FLOOD_CHARS)


if __name__ == "__main__":
    unittest.main()
