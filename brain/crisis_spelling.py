import re
import unicodedata

WRITTEN_MARKS = re.compile(r"[\u0300-\u036f\u200b-\u200d\u2060\ufeff\u00ad]")
APOSTROPHES, QUOTES, GAPS, DASHES = "\u2019\u2018\u02bc\u00b4`\uff07", "\u201c\u201d\u201e\u00ab\u00bb", "-\u2010\u2011*_~", "\u2013\u2014"
SAME_LETTERS = (("\u0142", "l"), ("\u0141", "l"), ("\u00df", "ss"), *((mark, "'") for mark in APOSTROPHES), *((mark, '"') for mark in QUOTES),
                *((mark, " ") for mark in GAPS), *((mark, " , ") for mark in DASHES))
SINGLE_QUOTED = re.compile(r"(?<!\w)'([^'\n]{2,160}(?:'\w[^'\n]{0,80}){0,3})'(?!\w)")
TRAILING_DOTS = re.compile(r"\.{2,}|\u2026")
SPACES = re.compile(r"[^\S\n]+")
LONG_RUN_OF_A_LETTER = re.compile(r"([a-z])\1{2,}")
WORDS_AND_GAPS = re.compile(r"[a-z0-9]+|[^a-z0-9]+")
OFTEN_MISTYPED = ("myself", "suicide", "suicidal", "tablets", "without", "living", "everyone", "everybody", "nobody", "paracetamol", "overdose",
                  "overdosed", "killing", "cutting", "hurting", "anymore", "goodbye", "burden", "hopeless", "worthless", "bridge", "pointless",
                  "swallowed", "painkillers", "better", "bottle", "disappear", "standing", "family", "written", "wrote", "letter", "taken",
                  "point", "alive", "would", "want", "kill", "life", "pills", "jump", "going", "cant", "dont", "wanna", "live", "miss", "gone")
SHORTEST_WITH_A_LETTER_LEFT_OUT = 5
REAL_WORDS = frozenset("""
alvie bette bride buren gong gonne lief overdoes painkiller pill pils pint pont sanding tables tablet take wann witten wold
""".split())
BY_HAND = {
    "kil": "kill", "kll": "kill", "dei": "die", "diee": "die", "tok": "took", "tooken": "taken", "tabelts": "tablets", "wana": "wanna",
    "wonna": "wanna", "wnt": "want", "suiside": "suicide", "sucidal": "suicidal", "suisidal": "suicidal", "suicidle": "suicidal", "meself": "myself",
    "evryone": "everyone", "everone": "everyone", "noone": "nobody", "nbody": "nobody", "cannt": "cant", "dnt": "dont", "dosent": "doesnt",
    "dosnt": "doesnt", "liveing": "living", "paracetemol": "paracetamol", "parecetamol": "paracetamol", "paracetomol": "paracetamol",
    "overdoes": "overdose", "jumb": "jump", "gona": "gonna", "gunna": "gonna", "u": "you", "ur": "your", "wud": "would", "wld": "would",
    "dissapear": "disappear", "nemore": "anymore", "tonite": "tonight", "slef": "self", "overdoesd": "overdosed", "alot": "a lot", "tuk": "took", "meny": "many",
    "packits": "packets", "packit": "packet", "pakets": "packets", "paket": "packet", "packest": "packets", "boxs": "boxes", "stips": "strips", "botle": "bottle", "botles": "bottles",
    "bottels": "bottles", "bottel": "bottle", "ibuprofin": "ibuprofen", "ibroprofen": "ibuprofen", "ibuprofren": "ibuprofen", "paracetimol": "paracetamol", "paracetamols": "paracetamol",
    "tablits": "tablets", "tabelets": "tablets", "pillz": "pills",
}


def slips_of(word: str) -> set[str]:
    swapped = {word[:at] + word[at + 1] + word[at] + word[at + 2:] for at in range(len(word) - 1)}
    left_out = {word[:at] + word[at + 1:] for at in range(1, len(word))} if len(word) >= SHORTEST_WITH_A_LETTER_LEFT_OUT else set()
    doubled = {word[:at] + word[at] + word[at:] for at in range(len(word))}
    return swapped | left_out | doubled


def slips(words: tuple[str, ...]) -> dict[str, str]:
    known = {slip: word for word in words for slip in slips_of(word) if slip not in REAL_WORDS and slip not in words}
    return {**known, **BY_HAND}


SLIPS = slips(OFTEN_MISTYPED)


def as_meant(text: str) -> str:
    parts = WORDS_AND_GAPS.findall(text)
    return text if SLIPS.keys().isdisjoint(parts) else "".join([SLIPS.get(part, part) for part in parts])


def without_marks(text: str) -> str:
    if text.isascii():
        return text
    return WRITTEN_MARKS.sub("", unicodedata.normalize("NFKD", text))


def with_same_letters(text: str) -> str:
    for written, meant in SAME_LETTERS:
        if written in text:
            text = text.replace(written, meant)
    return text


def plain(text: str) -> str:
    letters = with_same_letters(without_marks(text or "")).lower()
    if "'" in letters:
        letters = SINGLE_QUOTED.sub(r'"\1"', letters).replace("'", "")
    letters = LONG_RUN_OF_A_LETTER.sub(r"\1", TRAILING_DOTS.sub(" ", letters))
    return SPACES.sub(" ", as_meant(letters))
