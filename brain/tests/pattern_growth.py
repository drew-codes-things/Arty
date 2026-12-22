import random
import re
import time
from re import _constants as kinds
from re import _parser as parser

SPOILERS = ("", " zz!")
SLOW_SECONDS = 1
PIECES = 12
MOST_KINDS = 6
REPEATED = (kinds.MAX_REPEAT, kinds.MIN_REPEAT, kinds.POSSESSIVE_REPEAT)
LETTERS = {kinds.CATEGORY_WORD: "a", kinds.CATEGORY_DIGIT: "7", kinds.CATEGORY_SPACE: " ", kinds.CATEGORY_NOT_WORD: ",",
           kinds.CATEGORY_NOT_DIGIT: "a", kinds.CATEGORY_NOT_SPACE: "a"}


def letter_in(options, chance: random.Random) -> str:
    if options[0][0] is kinds.NEGATE:
        refused = re.compile("[" + "".join(re.escape(chr(value)) for kind, value in options if kind is kinds.LITERAL) + "]")
        return next(letter for letter in "a 7,Z" if not refused.match(letter))
    kind, value = chance.choice(options)
    if kind is kinds.RANGE:
        return chr(chance.randint(*value))
    return LETTERS[value] if kind is kinds.CATEGORY else chr(value)


def sample(tree, chance: random.Random, repeats: list, before: str = "") -> str:
    said = ""
    for kind, value in tree:
        if kind is kinds.LITERAL:
            said += chr(value)
        elif kind in (kinds.NOT_LITERAL, kinds.ANY):
            said += "a"
        elif kind is kinds.IN:
            said += letter_in(value, chance)
        elif kind is kinds.CATEGORY:
            said += LETTERS[value]
        elif kind is kinds.BRANCH:
            said += sample(chance.choice(value[1]), chance, repeats, before + said)
        elif kind is kinds.SUBPATTERN:
            said += sample(value[3], chance, repeats, before + said)
        elif kind is kinds.ATOMIC_GROUP:
            said += sample(value, chance, repeats, before + said)
        elif kind in REPEATED:
            fewest, most, body = value
            pieces = [sample(body, chance, [] if number else repeats, before + said) for number in range(PIECES)]
            if most > 1:
                repeats.append((before + said, pieces))
            said += "".join(pieces[:max(min(fewest, PIECES), chance.randint(0, min(int(most), 2)))])
    return said


def hostile_texts(pattern: re.Pattern, chance: random.Random, tries: int):
    tree = parser.parse(pattern.pattern, pattern.flags & ~re.UNICODE)
    everything = []
    for _ in range(tries):
        repeats: list = []
        whole = sample(tree, chance, repeats)
        everything += [whole, *(piece for _, pieces in repeats for piece in pieces if piece.strip())]
        yield "", [whole + " "]
        for before, pieces in repeats:
            for piece in list(dict.fromkeys(pieces))[:MOST_KINDS]:
                yield before, [piece]
            yield before, pieces[:3]
    for _ in range(tries):
        yield chance.choice(everything), [chance.choice(everything) + chance.choice(("", " ", ", ")) for _ in range(chance.randint(1, 5))]


def patterns_of(module):
    for value in vars(module).values():
        for held in value if isinstance(value, tuple) else (value,):
            pattern = held[0] if isinstance(held, tuple) and held else held
            if isinstance(pattern, re.Pattern):
                yield pattern


def repeated(before: str, pieces: list[str], chars: int, spoiler: str) -> str:
    piece = "".join(pieces) or " "
    return (before + piece * (chars // len(piece) + 1))[:chars - len(spoiler)] + spoiler


def first_slow(read, before: str, pieces: list[str], sizes) -> str:
    for chars in sizes:
        for spoiler in SPOILERS:
            text = repeated(before, pieces, chars, spoiler)
            started = time.thread_time()
            read(text)
            if time.thread_time() - started > SLOW_SECONDS:
                return text
    return ""
