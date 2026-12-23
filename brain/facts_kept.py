import re
from collections import defaultdict

import fixed_parts
import online_words
import own_writing
import writing_habits
from style import NUMBER_WORDS, PLACEHOLDER

SHARED_WORDS = 0.6
STEM_CHARS = 5
SENTENCE_START = re.compile(r"(?:^|[.!?:\u2026]\s|\n)[^\w]*$")
MOST_CHARS_BEFORE_A_NAME = 20
CAPITALISED = re.compile(r"[^\W\d_a-z][^\W\d_]*(?:[-'\u2019][^\W\d_]+)*")
POSSESSIVE = re.compile(r"['\u2019]s?$")
CONTRACTED_I = re.compile(r"i(?:['\u2019](?:m|ve|ll|d))?")
SHORT_ENDING = re.compile(r"['\u2019](?:m|ve|ll|d|re|t)$|n['\u2019]t$")
COUNTING_WORDS = "|".join(word for word, value in NUMBER_WORDS.items() if value > 1)
AMOUNT = re.compile(rf"(?<!\w)(?P<number>[\u00a3$\u20ac]?\d\w*(?:[.,:/-]\w+)*%?|(?:{COUNTING_WORDS})\b)(?=\s+(?P<counted>[^\W\d_]+)|)", re.IGNORECASE)
MOMENT = re.compile(r"\b(?:today|tonight|tomorrow|yesterday|noon|midday|midnight|morning|afternoon|evening|weekend|"
                    r"(?:next|last|this) (?:week|month|year)|(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
                    r"january|february|april|june|july|august|september|october|november|december)\b", re.IGNORECASE)
REFUSING = re.compile(r"\b(?:not|never|no|none|nobody|nothing|without|cannot|unable|unless|except)\b|n['\u2019]t\b|"
                      r"\b(?:do|ca|wo|did|does|is|was|are|were|have|has|had|could|would|should)nt\b", re.IGNORECASE)
CLAUSE_END = re.compile("[.!?;:,()\\n\u2026\u2013\u2014]|\\s-\\s|\\b(?:and|but|or|so|because|as|since|if|when|while|although|though|that|which|who|"
                        "until|where|whereas|yet|then)\\b", re.IGNORECASE)
CONTENT_WORD = re.compile(r"[^\W\d_]{4,}")
PAUSE = re.compile("[\u2013\u2014\u2026]|\\.{2,}")
OPENS_A_WORD = "(\"'\u201c\u2018"
ENDS_A_WORD = ".,!?;:)\"'\u201d\u2019"
INSIDE_A_PLAIN_WORD = "'\u2019-"
CODE_SIGNS = frozenset("=+*/<>|\\^~@#$%&{}[]_")
CAPITAL_INSIDE = re.compile(r"[a-z][A-Z]")
ORDINARY_OPENERS = frozenset("""ask apparently because bring call can could cheers dear feel glad had happy her his hope hopefully
    looking lots luckily maybe my no none nobody or otherwise please probably quick ring sadly send shall she should so some sorry
    sure talk tell their them they unfortunately was we were would your yours""".split())


def names_in(text: str) -> set[str]:
    names = set()
    for found in CAPITALISED.finditer(text):
        word = POSSESSIVE.sub("", found[0])
        starts_a_sentence = SENTENCE_START.search(text, max(0, found.start() - MOST_CHARS_BEFORE_A_NAME), found.start()) is not None
        is_ordinary = word.lower() in ORDINARY_OPENERS or online_words.is_ordinary(word) or SHORT_ENDING.search(word) is not None
        if not CONTRACTED_I.fullmatch(word.lower()) and not (starts_a_sentence and is_ordinary):
            names.add(word)
    return names


def said_names(text: str, names: set[str]) -> list[str]:
    said = (POSSESSIVE.sub("", word) for word in own_writing.WORD.findall(text))
    return [word for word in said if word in names]


def amounts_in(text: str) -> list[tuple[str, str]]:
    found = ((amount["number"].casefold(), (amount["counted"] or "").casefold()) for amount in AMOUNT.finditer(text))
    return [(number, "" if counted in writing_habits.SMALL_WORDS else counted) for number, counted in found]


def moments_in(text: str) -> list[str]:
    return [found.casefold() for found in MOMENT.findall(text)]


def is_no_plain_word(piece: str) -> bool:
    if not any(letter.isalnum() for letter in piece):
        return not CODE_SIGNS.isdisjoint(piece)
    is_plain = all(letter.isalpha() or letter in INSIDE_A_PLAIN_WORD for letter in piece)
    return not is_plain or piece.startswith("-") or CAPITAL_INSIDE.search(piece) is not None


def literals_in(text: str) -> list[str]:
    pieces = PAUSE.sub(" ", writing_habits.SMILEY.sub(" ", text)).split()
    bare = (piece.lstrip(OPENS_A_WORD).rstrip(ENDS_A_WORD) if "(" not in piece[1:] else piece.rstrip(".,!?;:") for piece in pieces)
    return [piece for piece in bare if is_no_plain_word(piece)]


def places_of_words(text: str) -> dict[str, set[tuple[bool, bool]]]:
    places = defaultdict(set)
    clauses = (own_writing.WORD.findall(clause) for clause in CLAUSE_END.split(text))
    for words in (words for words in clauses if len(words) > 1):
        refusals = [position for position, word in enumerate(words) if REFUSING.search(word)]
        for position, word in enumerate(words):
            if position not in refusals and word.casefold() not in writing_habits.SMALL_WORDS and not SHORT_ENDING.search(word):
                places[word.casefold()[:STEM_CHARS]].add((bool(refusals), bool(refusals) and refusals[0] < position))
    return places


def refuses_the_same(before: str, after: str) -> bool:
    earlier, later = places_of_words(before), places_of_words(after)
    return len(REFUSING.findall(before)) == len(REFUSING.findall(after)) and all(earlier[word] == later[word] for word in earlier.keys() & later.keys())


def stems_in(text: str) -> set[str]:
    return {word[:STEM_CHARS] for word in CONTENT_WORD.findall(text.casefold())}


def says_most_of(text: str, other: str) -> bool:
    said, there = stems_in(text), stems_in(other)
    return len(said & there) >= SHARED_WORDS * len(said)


def without_courtesies(text: str) -> str:
    return "\n".join(own_writing.without_courtesy(line) for line in text.splitlines())


def are_the_same(before: str, after: str) -> bool:
    before, after = without_courtesies(before), without_courtesies(after)
    if any(facts(before) != facts(after) for facts in (fixed_parts.quoted_and_code_in, literals_in, amounts_in, moments_in, PLACEHOLDER.findall)):
        return False
    names = names_in(before) | names_in(after)
    return (said_names(before, names) == said_names(after, names) and refuses_the_same(before, after)
            and says_most_of(before, after) and says_most_of(after, before))
