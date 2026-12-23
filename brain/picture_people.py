import re
import unicodedata

import people_words

WITHOUT_PEOPLE = re.compile(
    r"\b(?:without|with no|no|not any|empty of|free of)\s+(?:any\s+|other\s+)?(?:people|persons?|humans?|crowds?|tourists?|visitors|anyone|anybody)\b",
    re.IGNORECASE)
POSSESSIVE, BREAK = "'s", ","
TOKEN = re.compile(r"(?P<owns>'s\b|(?<=s)'(?!\w))|(?P<number>\d+)|(?P<word>[^\W\d_]+)|(?P<stop>[^\w\s'-])")
SHORTEST_SINGULAR = 3
PLURAL_ENDINGS = (("s", ""), ("es", ""), ("ies", "y"), ("ves", "f"))
SCRIPTS_THAT_ARE_READ = frozenset({"LATIN", "MODIFIER"})
OF, AND, ITS = "of", "and", "its"
ALWAYS_PEOPLE = people_words.PEOPLE | people_words.BODY_PARTS_OF_PEOPLE | frozenset().union(*people_words.OTHER_LANGUAGES.values())
FAMILY = "family"
PIECES_OF_A_SPLIT_WORD = (2, 3)
FEWEST_LETTERS_OF_A_SPLIT_WORD = 5
SPLIT_WORDS = frozenset(word for word in people_words.PEOPLE if len(word) >= FEWEST_LETTERS_OF_A_SPLIT_WORD)
OWNED = people_words.THINGS | people_words.ANIMALS
HAVE_PARTS = people_words.ANIMALS | people_words.THINGS_WITH_PARTS


def are_named_in(text: str) -> bool:
    shown = unicodedata.normalize("NFKC", text)
    return has_people_emoji(shown) or has_letters_nobody_reads(shown) or words_name_people(tokens_of(shown))


def has_people_emoji(text: str) -> bool:
    return any(ord(character) in points for character in text if not character.isascii() for points in people_words.EMOJI_OF_PEOPLE)


def has_letters_nobody_reads(text: str) -> bool:
    return any(unicodedata.name(character, "").split(" ")[0] not in SCRIPTS_THAT_ARE_READ and character not in people_words.HARMLESS_CHARACTERS
               for character in text if character.isalpha() and not character.isascii())


def left_out(found: re.Match) -> str:
    before = found.string[:found.start()].lower().rstrip()
    return found.group() if before.endswith(people_words.TURNED_AROUND) else f" {BREAK} "


def tokens_of(text: str) -> list[str]:
    plain = WITHOUT_PEOPLE.sub(left_out, text.replace("\u2019", "'").replace("\u2018", "'"))
    return [{"owns": POSSESSIVE, "stop": BREAK}.get(found.lastgroup, found.group().lower()) for found in TOKEN.finditer(plain)]


def singulars(word: str) -> list[str]:
    return [word, *(word[:-len(ending)] + instead for ending, instead in PLURAL_ENDINGS
                    if word.endswith(ending) and len(word) - len(ending) + len(instead) >= SHORTEST_SINGULAR)]


def is_in(word: str, known: frozenset[str]) -> bool:
    return any(form in known for form in singulars(word))


def at(tokens: list[str], position: int) -> str:
    return tokens[position] if 0 <= position < len(tokens) else BREAK


def places_of(tokens: list[str], phrases: frozenset[tuple[str, ...]]) -> list[range]:
    lengths = {len(phrase) for phrase in phrases}
    return [range(start, start + length) for start in range(len(tokens)) for length in lengths if tuple(tokens[start:start + length]) in phrases]


def harmless_places(tokens: list[str]) -> set[int]:
    made = [place for place in places_of(tokens, people_words.HOW_THINGS_ARE_MADE)
            if at(tokens, place.stop) != BREAK and at(tokens, place.stop) not in people_words.LINKS]
    return {position for place in (*places_of(tokens, people_words.HARMLESS_PHRASES), *made) for position in place}


def has_a_split_word(tokens: list[str]) -> bool:
    return any("".join(tokens[start:start + count]) in SPLIT_WORDS for start in range(len(tokens)) for count in PIECES_OF_A_SPLIT_WORD)


def words_name_people(tokens: list[str]) -> bool:
    if places_of(tokens, people_words.PHRASES_WITH_PEOPLE) or has_a_split_word(tokens):
        return True
    harmless = harmless_places(tokens)
    return any(names_people(tokens, position) for position in range(len(tokens)) if position not in harmless)


def names_people(tokens: list[str], position: int) -> bool:
    word = tokens[position]
    if is_in(word, people_words.GROUPS) and is_a_group_of_animals(tokens, position):
        return False
    if word in people_words.PRONOUNS or is_in(word, ALWAYS_PEOPLE):
        return True
    if is_in(word, people_words.SEXES):
        return not is_in(at(tokens, after_describing(tokens, position + 1)), people_words.ANIMALS)
    if is_in(word, people_words.PROFESSIONS | {FAMILY}) or ends_like_a_person(word):
        return not only_names_a_thing(tokens, position)
    if is_in(word, people_words.EVENTS):
        return not is_in(at(tokens, position + 1), OWNED)
    return is_in(word, people_words.BODY_PARTS_ANIMALS_HAVE_TOO) and not is_part_of_an_animal_or_a_thing(tokens, position)


def ends_like_a_person(word: str) -> bool:
    return word not in people_words.NOT_ABOUT_PEOPLE and any(
        word.endswith(ending) and len(word) - len(ending) >= people_words.FEWEST_LETTERS_BEFORE_AN_ENDING for ending in people_words.PERSON_ENDINGS)


def after_describing(tokens: list[str], position: int) -> int:
    while at(tokens, position) in people_words.DESCRIBING:
        position += 1
    return position


def is_a_group_of_animals(tokens: list[str], position: int) -> bool:
    if at(tokens, position + 1) == OF:
        return is_in(at(tokens, after_describing(tokens, position + 2)), people_words.ANIMALS)
    return is_in(at(tokens, position - 1), people_words.ANIMALS)


def only_names_a_thing(tokens: list[str], position: int) -> bool:
    thing, following = at(tokens, position + 1), at(tokens, position + 2)
    if thing == POSSESSIVE:
        return is_in(at(tokens, after_describing(tokens, position + 2)), OWNED)
    if is_plural(tokens[position]) or thing in people_words.THINGS_SOMEBODY_ALSO_DOES:
        return False
    return thing in OWNED or is_in(thing, OWNED) and (following == BREAK or following in people_words.LINKS or following.endswith("ing"))


def is_plural(word: str) -> bool:
    return word not in people_words.PROFESSIONS | {FAMILY} and word.endswith(("s", "men", "people"))


def is_part_of_an_animal_or_a_thing(tokens: list[str], position: int) -> bool:
    if at(tokens, position + 1) == OF:
        return is_in(at(tokens, after_describing(tokens, position + 2)), HAVE_PARTS)
    owner, is_one_more_part = position - 1, False
    while at(tokens, owner) in people_words.DESCRIBING | people_words.JOINS_A_PART_TO_ITS_OWNER | {AND, POSSESSIVE}:
        is_one_more_part = is_one_more_part or tokens[owner] == AND
        if tokens[owner] == ITS:
            return True
        owner -= 1
    if is_in(at(tokens, owner), people_words.BODY_PARTS_ANIMALS_HAVE_TOO):
        return is_part_of_an_animal_or_a_thing(tokens, owner)
    return not is_one_more_part and is_in(at(tokens, owner), HAVE_PARTS)
