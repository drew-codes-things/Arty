import re

from prosody import ABBREVIATIONS, DOTTED_INITIALS
from speaking import BRACKETS, plain_speech

CHARACTERS_PER_SECOND = 15.0
READY_SECONDS = 0.3
READY_SECONDS_PER_SECOND = 0.75
SHORT_ENOUGH_WORDS = 8
LONGEST_FIRST_CHARS = 60
LONGEST_PIECE_CHARS = 64
LONGEST_UNCUT_CHARS = 80
SHORTEST_PIECE_CHARS = 12
MORE_CHARS_IN_A_SPOKEN_DIGIT = 4
WORDS_LOOKED_AHEAD = 8
STREET_NAME_WORDS = 4
QUOTE = '"'
PAIRS = (*BRACKETS, "\u201c\u201d")
OUTER_MARKS = "\"'\u201c\u201d\u2018\u2019()[],;:.!?\u2026"
CLOSING_MARKS = "\"'\u201d\u2019)]"
SENTENCE_ENDS = (".", "!", "?", "\u2026")
LINKS = frozenset({"and", "but"})
PAIR_WORDS = frozenset({"between", "both"})
SKIPPED_BEFORE_A_VALUE = frozenset({"a", "an", "the", "of", "and"})
TITLES = frozenset("mr mrs ms miss dr prof professor sir lady lord rev sgt capt st".split())
MORE_ABBREVIATIONS = frozenset(
    "jr. sr. rev. sgt. capt. gen. lt. col. maj. sen. gov. rep. pres. mt. apt. dept. vol. pp. fig. ch. sec. rd. ave. ln. tel. ext. "
    "jan. feb. mar. apr. jun. jul. aug. sep. sept. oct. nov. dec.".split())
STREETS = frozenset(
    "street st road rd avenue ave lane ln drive square way court close place boulevard crescent terrace gardens hill".split())
NUMBER_WORDS = frozenset((
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen "
    "twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion half quarter dozen "
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth "
    "seventeenth eighteenth nineteenth twentieth thirtieth").split())
DATE_NAMES = frozenset((
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday "
    "January February March April May June July August September October November December").split())
MYSELF = re.compile(r"I(?:['\u2019]\w+)?\Z")
AN_INITIAL = re.compile(r"[A-HJ-Z]\.\Z")


def has_words(text: str) -> bool:
    return any(character.isalnum() for character in text)


def spoken_length(text: str) -> int:
    return len(text) + MORE_CHARS_IN_A_SPOKEN_DIGIT * sum(character.isdigit() for character in text)


def bare(word: str) -> str:
    return word.strip(OUTER_MARKS)


def is_value(word: str) -> bool:
    core = bare(word)
    return any(letter.isdigit() for letter in core) or core in DATE_NAMES or not NUMBER_WORDS.isdisjoint(core.lower().split("-"))


def is_name(word: str) -> bool:
    core = bare(word)
    return core[:1].isupper() and not MYSELF.match(core)


def begins_with_a_value(words: list[str]) -> bool:
    return is_value(next((word for word in words if word.lower() not in SKIPPED_BEFORE_A_VALUE), ""))


def belongs_together(before: list[str], after: list[str]) -> bool:
    is_a_name_going_on = (is_name(before[-1]) or is_value(before[-1])) and is_name(after[0])
    return begins_with_a_value(after) or is_a_name_going_on or bare(before[-1]).lower() in TITLES


def ends_in_a_street(before: list[str]) -> bool:
    return bare(before[-1]).lower() in STREETS and any(map(is_value, before[-1 - STREET_NAME_WORDS:-1]))


def is_a_place_before_a_link(before: list[str], after: list[str]) -> bool:
    is_a_pair = any(word.lower() in PAIR_WORDS for word in before)
    return len(after) > 1 and not is_a_pair and not belongs_together(before, after[1:])


def is_a_sentence_end(before: list[str], after: list[str]) -> bool:
    last = before[-1].strip(CLOSING_MARKS + "\u201c\u2018([")
    is_shortened = last.lower() in ABBREVIATIONS | MORE_ABBREVIATIONS or DOTTED_INITIALS.match(last) or AN_INITIAL.match(last)
    is_a_number_going_on = is_value(last) and is_value(after[0])
    return last.endswith(SENTENCE_ENDS) and not is_shortened and not is_a_number_going_on and not bare(after[0])[:1].islower()


def is_a_natural_place(before: list[str], after: list[str]) -> bool:
    if before[-1].endswith(","):
        return not belongs_together(before, after) and not ends_in_a_street(before)
    return is_a_sentence_end(before, after) or (after[0].lower() in LINKS and is_a_place_before_a_link(before, after))


def is_closed(text: str) -> bool:
    return text.count(QUOTE) % 2 == 0 and all(text.count(opens) == text.count(closes) for opens, closes in PAIRS)


def seconds_until_ready(text: str) -> float:
    return READY_SECONDS + READY_SECONDS_PER_SECOND * spoken_length(text) / CHARACTERS_PER_SECOND


def lasts_until_the_rest_is_ready(first: str, rest: str) -> bool:
    return len(first) / CHARACTERS_PER_SECOND >= seconds_until_ready(rest)


def opening_pieces(text: str) -> list[str]:
    words = text.split()
    if len(words) <= SHORT_ENOUGH_WORDS:
        return [text]
    for place in range(1, len(words)):
        before, after = words[:place], words[place:]
        first, rest = " ".join(before), " ".join(after)
        if (is_a_natural_place(before, after) and is_closed(first) and lasts_until_the_rest_is_ready(first, rest)
                and plain_speech(rest) == rest):
            return [first, rest]
    return [text]


def sentences_in(text: str) -> list[str]:
    words, sentences, begin = text.split(), [], 0
    for place in range(1, len(words)):
        before, after = words[begin:place], words[place:place + WORDS_LOOKED_AHEAD]
        if is_a_sentence_end(before, after) and is_closed(" ".join(before)):
            sentences.append(" ".join(before))
            begin = place
    return [*sentences, " ".join(words[begin:])]


def place_to_cut(words: list[str], longest: int, longest_uncut: int) -> int | None:
    natural = anywhere = forced = None
    for place in range(1, len(words)):
        before, after = words[:place], words[place:]
        first, rest = " ".join(before), " ".join(after)
        if spoken_length(first) > longest:
            break
        forced = place
        if min(len(first), len(rest)) < SHORTEST_PIECE_CHARS:
            continue
        if is_a_natural_place(before, after) and is_closed(first):
            natural = place
        if not belongs_together(before, after):
            anywhere = place
    is_too_long_uncut = spoken_length(" ".join(words)) > longest_uncut
    return natural or (anywhere or forced if is_too_long_uncut else None)


def parts_of_a_word(word: str) -> list[str]:
    most = LONGEST_PIECE_CHARS * len(word) // spoken_length(word)
    return [word[start:start + most] for start in range(0, len(word), most)] if spoken_length(word) > LONGEST_UNCUT_CHARS else [word]


def short_pieces(sentence: str, longest: int = LONGEST_PIECE_CHARS, longest_uncut: int = LONGEST_UNCUT_CHARS) -> list[str]:
    words, pieces = [part for word in sentence.split() for part in parts_of_a_word(word)], []
    while spoken_length(" ".join(words)) > longest and (place := place_to_cut(words, longest, longest_uncut)):
        pieces.append(" ".join(words[:place]))
        words = words[place:]
    return [*pieces, " ".join(words)]


def pieces_of(text: str) -> list[str]:
    pieces = [piece for sentence in sentences_in(text) for piece in short_pieces(sentence) if has_words(piece)]
    opening = [piece for cut in opening_pieces(pieces[0]) for piece in short_pieces(cut, LONGEST_FIRST_CHARS, LONGEST_FIRST_CHARS)] if pieces else []
    return [*filter(has_words, opening), *pieces[1:]]
