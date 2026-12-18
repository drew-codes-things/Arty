import re
import unicodedata

MAX_WORD_CHARS = 40
MIN_NAME_LETTERS = 3
WORD_CHARACTERS = re.compile(r"(?:[^\W_]|['. -])+")
OTHER_SPACE = re.compile(r"[^\S ]")
PART_EDGES = "'.-"
APOSTROPHE = "'"
APOSTROPHE_LOOK_ALIKES = str.maketrans(dict.fromkeys("\u2018\u2019\u201b\u02bc\u02b9\u00b4\u2032\uff07", APOSTROPHE))
REPEATED_LETTER = re.compile(r"(.)\1+")
UNPRINTABLE_STAND_IN = "?"
ASCII_DIGITS = frozenset("0123456789")
LATIN_PREFIX = "LATIN "
GREETINGS = frozenset({"hey", "hay", "hi", "hiya", "hello", "ok", "okay", "oi", "oy", "yo"})
SWITCH_WORDS = frozenset({"on", "off", "of", "yes", "no"})
COMMON_WORDS = frozenset({
    "a", "about", "after", "again", "all", "also", "am", "an", "and", "any", "are", "as", "ask", "at", "back", "be",
    "because", "been", "but", "by", "call", "can", "come", "could", "day", "did", "do", "does", "even", "first", "for",
    "from", "get", "give", "go", "good", "had", "has", "have", "he", "her", "here", "him", "his", "how", "i", "if",
    "in", "into", "is", "it", "its", "just", "know", "let", "like", "look", "make", "me", "more", "most", "much", "music",
    "my", "new", "not", "now", "one", "only", "or", "other", "our", "out", "over", "people", "play", "please", "put",
    "really", "right", "say", "see", "she", "so", "some", "still", "stop", "take", "tell", "than", "thanks", "that",
    "the", "their", "them", "then", "there", "these", "they", "think", "this", "time", "to", "today", "too", "two",
    "up", "us", "use", "very", "want", "was", "way", "we", "weather", "well", "were", "what", "when", "where", "which",
    "who", "why", "will", "with", "work", "would", "year", "you", "your",
})
FILLER_WORDS = frozenset({
    "ah", "alright", "cool", "er", "erm", "got", "hm", "hmm", "huh", "like", "lol", "man", "mhm", "mm", "nah", "nice",
    "nope", "oh", "ooh", "right", "so", "sure", "uh", "um", "umm", "well", "wow", "yay", "yeah", "yep", "yup",
})
NEVER_A_NAME = GREETINGS | SWITCH_WORDS | COMMON_WORDS

NOT_TEXT = "each wake word must be text, not {kind}"
BLANK_WORD = "a wake word can't be blank"
TOO_LONG = "{word} is too long: a wake word can be at most " + str(MAX_WORD_CHARS) + " characters"
BAD_CHARACTERS = ("{word} has a character a wake word can't use: only letters, digits, spaces, apostrophes, hyphens "
                  "and full stops")
NOT_LATIN = "{word} has a letter that is not a Latin letter or a digit other than 0 to 9"
EMPTY_PART = "{word} has a part with no letter or digit in it"
ONLY_A_GREETING = "{word} is only a greeting: a wake word needs a name"
TOO_SHORT = "{word} is too short: the name needs at least " + str(MIN_NAME_LETTERS) + " letters"
TOO_COMMON = "{word} is a word people say all the time, so it would wake Arty by mistake"
FILLER = ("{word} is a filler sound or slang word (stretched spellings such as \"ummm\" count too), "
          "so it would wake Arty by mistake")


def bare_part(part: str) -> str:
    return part.strip(PART_EDGES).casefold()


def squeezed(part: str) -> str:
    return REPEATED_LETTER.sub(r"\1", part)


SQUEEZED_FILLERS = frozenset(squeezed(word) for word in FILLER_WORDS)


def filler_part(part: str) -> bool:
    return squeezed(bare_part(part)) in SQUEEZED_FILLERS


def quoted(word: str) -> str:
    shown = "".join(character if character.isprintable() else UNPRINTABLE_STAND_IN for character in word)
    if len(shown) > MAX_WORD_CHARS:
        shown = shown[:MAX_WORD_CHARS] + "..."
    return f'"{shown}"'


def name_without_greeting(word: str) -> str:
    parts = word.split()
    while parts and bare_part(parts[0]) in GREETINGS:
        parts = parts[1:]
    return " ".join(parts)


def foreign_character(word: str) -> bool:
    for character in word:
        if character.isalpha() and not unicodedata.name(character, "").startswith(LATIN_PREFIX):
            return True
        if character.isalnum() and not character.isalpha() and character not in ASCII_DIGITS:
            return True
    return False


def name_problem(name: str) -> str | None:
    if not name:
        return ONLY_A_GREETING
    parts = name.split()
    if all(bare_part(part) in NEVER_A_NAME for part in parts):
        return TOO_COMMON
    if all(bare_part(part) in NEVER_A_NAME or filler_part(part) for part in parts):
        return FILLER
    if sum(character.isalpha() for character in name) < MIN_NAME_LETTERS:
        return TOO_SHORT
    return None


def word_problem(word: str) -> str | None:
    if len(word) > MAX_WORD_CHARS:
        return TOO_LONG
    if not WORD_CHARACTERS.fullmatch(word):
        return BAD_CHARACTERS
    if foreign_character(word):
        return NOT_LATIN
    if not all(any(character.isalnum() for character in part) for part in word.split()):
        return EMPTY_PART
    return name_problem(name_without_greeting(word))


def checked_word(raw) -> tuple[str | None, str | None]:
    if not isinstance(raw, str):
        return None, NOT_TEXT.format(kind=type(raw).__name__)
    trimmed = raw.strip().translate(APOSTROPHE_LOOK_ALIKES)
    if not trimmed:
        return None, BLANK_WORD
    if OTHER_SPACE.search(trimmed):
        return None, BAD_CHARACTERS.format(word=quoted(trimmed))
    word = " ".join(unicodedata.normalize("NFKC", trimmed).split())
    problem = word_problem(word)
    return (None, problem.format(word=quoted(word))) if problem else (word, None)


def sorted_words(raw) -> tuple[list[str], list[str]]:
    if not isinstance(raw, (list, tuple)):
        return [], []
    seen, words, problems = set(), [], []
    for item in raw:
        word, problem = checked_word(item)
        if problem:
            problems.append(problem)
        elif word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    return words, problems


def usable_words(raw) -> list[str]:
    return sorted_words(raw)[0]
