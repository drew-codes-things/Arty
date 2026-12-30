import collections
import difflib
import functools
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import borrowed_words
import coding
import content_screen
import named_model
import online_choice

log = logging.getLogger("brain.routing_rules")

SETTING = "request_router"
SMALL, BIG, ONLINE = "small", "big", "online"
SIZE_WORDS = {"small": SMALL, "smaller": SMALL, "smallest": SMALL, "little": SMALL, "tiny": SMALL,
              "big": BIG, "bigger": BIG, "biggest": BIG, "large": BIG, "larger": BIG, "largest": BIG, "online": ONLINE}
PLACE_WORDS = frozenset({"local", "home"})
APOSTROPHES = str.maketrans({"\u2018": "'", "\u2019": "'"})
REFUSING_WORDS = r"never|not|don't|do not"
EXCEPTING_WORDS = r"except(?:ing)?|excluding|apart from|aside from|other than|unless"
NEGATION = re.compile(r"\b(?:never|not|do not|cannot|no|nothing|none|without|neither|nor|avoid|stop)\b|\b\w+n't\b|"
                      r"\b(?:are|ca|could|do|does|is|must|should|wo|would)nt\b")
CLAUSE_BREAK = re.compile(rf"\s*[;.,\n]\s*|\s+and\s+|\s+(?=(?:but|while|whereas|yet|{REFUSING_WORDS}|{EXCEPTING_WORDS})\b)")
JOINING_WORD = re.compile(r"^(?:(?:but|while|whereas|yet)\s+)+")
TURNS_THE_SENSE = re.compile(rf"{NEGATION.pattern}|\b(?:{EXCEPTING_WORDS})\b")
EXCEPTING = re.compile(rf"\b(?:{EXCEPTING_WORDS})\b")
NAMES_A_NEW_SUBJECT = re.compile(rf"\b(?:about|for|with|any|anything|{EXCEPTING_WORDS})\b")
A_SIZE = "|".join(word for word, target in SIZE_WORDS.items() if target != ONLINE)
SIZED_MODEL = re.compile(rf"\b({A_SIZE})(?:\s+(?:local|home))*(?:\s+(?:models?|one|llm)\b|\s*$)")
SIZED_MODEL_NAMED = re.compile(rf"\b(?:{A_SIZE})(?:\s+(?:local|home))*\s+(?:models?|one|llm)\b")
ONLINE_PLACE = re.compile(r"\b(?:on-?line|internet|cloud|(?:on|over|to) the web|(?:outside|external|remote) (?:models?|services?))\b")
HOME_PLACE = re.compile(r"\b(?:(?:at )?home(?: model)?|local|locally|off-?line|in-house|the house|private|privately|"
                        r"(?:this|my|our) (?:machine|computer|pc|server|network))\b")
WORDS_WITHOUT_AN_ORDER = frozenset({"online", "home", "the", "is", "are"})
A_PLACE = re.compile(r"\b(?:on-?line|internet|cloud|at home|local|locally|off-?line)\b")
BETWEEN_WORDS = re.compile(r"[\s.,;:\"'\u2018\u2019\u201c\u201d]+")
A_TOPIC = r"(?P<topic>[^\W_]+)"
SENT_ONLINE = tuple(map(re.compile, (rf"{A_TOPIC} can go online", rf"{A_TOPIC} questions(?: can)? go online",
                                     rf"questions about {A_TOPIC}(?: can)? go online", rf"send {A_TOPIC}(?: questions)? online",
                                     rf"send questions about {A_TOPIC} online")))
EVERYTHING_SENT_ONLINE = frozenset({"everything can go online", "everything goes online", "send everything online"})
TOPIC_WORDS = r"(?P<topic>[^\W_]+(?: [^\W_]+)*?)"
SOME_QUESTIONS = rf"(?:{TOPIC_WORDS} questions|questions about (?P<asked_about>[^\W_]+(?: [^\W_]+)*?))"
ANYTHING_ABOUT = rf"(?:(?:anything|questions) about )?{TOPIC_WORDS}(?: questions)?"
SHAPES_THAT_NAME_A_TOPIC = tuple(map(re.compile, (
    rf"(?:never|don't|dont|do not) send {ANYTHING_ABOUT} online", rf"keep (?![^\W_]+ing\b){ANYTHING_ABOUT} (?:(?:at )?home|local)",
    rf"{TOPIC_WORDS} (?:never goes online|stays (?:(?:at )?home|local))", rf"{SOME_QUESTIONS} (?:never go online|stay (?:(?:at )?home|local))",
    rf"{TOPIC_WORDS}(?: questions)? (?:go(?:es)? to|uses?) the (?:{A_SIZE})(?: local| home)? model")))
JOINS_TWO_TOPICS = frozenset({"and", "or"})
MOST_TOPIC_WORDS = 3
QUOTES = re.compile("[\"\u201c\u201d]")
SPACES_IN_A_LINE = re.compile(r"[^\S\n]+")
POLITE_WORDS = r"(?:please|kindly|arty|hey|hi|hello|ok|okay|thanks|thank you)"
POLITE_START_OR_END = re.compile(rf"^(?:{POLITE_WORDS}[ ,.!]+)+|(?:[ ,.!]+{POLITE_WORDS})+$")
NOTHING_GOES_ONLINE = "I read that as: nothing goes online automatically. To keep only one topic home, say: keep <topic> at home."
ONE_TOPIC_STAYS_HOME = "I read that as: only messages about that topic never go online automatically."
MAY_GO_ONLINE = "I read that as: this may go online automatically."
WIDE_WORDS = frozenset("""
    all although any apart aside besides both but complete each else entire entirely every everybody everyone everything except excepted
    excepting excluding full half however instead majority minus most mostly nobody none nothing nowt only other others otherwise period
    rather rest total unless whatever whole wholly without zero
""".split())
WIDE_WORDS_OFTEN_MISSPELT = ("everything", "except", "nothing", "unless")
CLOSE_ENOUGH_TO_BE_A_SLIP = 0.82
LINKING_WORDS = frozenset("""
    a about also always am an and anything are as at be been being by can could did do does ever for from get gets go goes going gone had
    has have i if in is it it's its just keep keeps kept let lets may me might must my of on online or our please put question questions send
    sending sends sent shall should so something still than that the their them then there these they thing things this those to too
    under us use used uses using very was we were what when whenever where which while who will with would yet you your
""".split())
WORDS_THAT_NAME_NO_TOPIC = frozenset("""
    absolutely access ai allow allowed answer answered answers anywhere api arty ask assistant automatically away ban banned between
    block blocked box chat chats chatting choose circumstance circumstances cloud completely computer connect connected connecting
    connection contact content conversation conversations data detail details device disable discussion discussions exception exceptions
    external forbid forbidden forever fully handle handled hate here home house indoors info information inside internet involve laptop
    leave leaves leaving limits llm local locally lot machine make me message messages mine model models need net network nowhere off
    offline ours out outside own pc personal pick place premises prevent private privately prompt prompts provider reach refuse remain
    remains remote replies reply request requests response responses route run safe safely said say secure server servers service
    services share shared sharing simply single stay staying stays strictly stuff sure switch talk talks task tasks tell text texts
    thank thanks time topic topics totally touch turn type typed upload uploaded uploads want web website websites wifi words write
    yours
""".split())
MORE_WORDS_THAT_NAME_NO_TOPIC = frozenset("""
    abroad activities activity actual additional affair affairs anybody anyone basic best better big bit bits body bot bots brain
    bulk bunch business bytes certain chatgpt claude command commands common communication communications computation confidential
    context correspondence countless critical current deal delicate dialog dialogs dialogue dialogues different document documents down
    dozen dozens earlier early eight eighty elsewhere enquiries enquiry exchange exchanges execution extra few file files first five
    folks follow four further future general gpt gpu guys he her hers him his histories history household human humanity humankind
    humans hundred hundreds idea ideas identity important incoming individual inference input inputs inquiries inquiry interaction
    interactions interesting intimate into jarvis job jobs last late later latest life lives loads log logs long lots main many mate
    material materials matter matters memories memory more much myself nada new next nil nine ninety normal numbers numerous old one
    ordinary original originals output outputs overseas packet packets paragraph paragraphs part particular parts past people percent
    person persons piece pieces plenty possessions previous privacy process processing program public queries query random real recent
    record records regular relevant same search searches secret secrets sensitive sentence sentences serious session sessions seven
    several she six small somebody someone somewhere special specific speech standard such system systems ten thinking thought thoughts
    thousand thousands three today tomorrow tonight tons traffic two typical unusual up urgent usage user users usual various vital
    voice word yesterday yourself zilch chatbot chatbots convo convos dm dms llms msg msgs sms transcript transcripts
""".split())
NO_TOPIC = LINKING_WORDS | WORDS_THAT_NAME_NO_TOPIC | MORE_WORDS_THAT_NAME_NO_TOPIC | WIDE_WORDS
FEWEST_LETTERS_TO_SPOT_A_SLIP = 6
NO_TOPIC_OFTEN_MISSPELT = tuple(sorted(word for word in NO_TOPIC if len(word) >= FEWEST_LETTERS_TO_SPOT_A_SLIP))
TOPICS_THAT_END_LIKE_AN_ADVERB = frozenset({"assembly", "family", "italy", "july", "supply"})
ONLY = re.compile(r"\bonly\b")
EVERYTHING_ELSE = re.compile(r"\b(?:else|other|others|rest|otherwise)\b")
SUBJECT_BREAK = re.compile(r"[,/:]|\band\b|\bor\b")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
FILLER = frozenset("""
    a about all allowed also always am an answer answered any anything apart are as aside ask at be been but by can case
    circumstance circumstances could do does either ever every everything except excepting excluding for from get gets give go
    goes going handle handled happens has have i if in is it it's its keep kept leave let llm local locally matter may me message
    messages model models must my of off on only one or other our please put question questions rather reason related request requests
    route run runs send sending sent should so some something stay stays stuff task tasks than that the them these they thing
    things this those to topic topics under unless until use uses using via want was were what whatever when where whether which
    while will with would yet you your
""".split())
CODE_WORDS = frozenset({"code", "coding", "programming", "software"})
HARD_WORDS = frozenset({"hard", "harder", "difficult", "complex", "complicated"})
SHORT_WORDS = frozenset({"short", "quick", "easy", "simple"})
HEALTH_WORDS = frozenset({"health", "medical", "medicine"})
MONEY_WORDS = frozenset({"money", "finance", "finances", "financial"})
MOST_WORDS_IN_A_SHORT_MESSAGE = 12
FEWEST_STEM_LETTERS = 3
MOST_CHARACTERS_COMPARED = 100_000
MOST_PARTS_OF_A_WORD = 4
COMPARED_TEXTS_KEPT = 16
LETTERS_AND_DIGITS = re.compile(r"[^\W_]+")
WRITTEN_WITHOUT_SPACES = re.compile(rf"[{borrowed_words.WRITTEN_WITHOUT_SPACES}]")
NOTHING_TO_MAKE_PLAIN = re.compile(rf"[\x00-\x7f{borrowed_words.WRITTEN_WITHOUT_SPACES}]*")
FIRST_IDEOGRAPH = "\u3400"
LETTERS_WITHOUT_CASE_OR_DIGITS = "\u3005-\u3007\u3040-\u30ff\u3400-\u9fff"
MAY_END_A_WORD = re.compile(rf"(?!^|$)(?:(?<=[^{LETTERS_WITHOUT_CASE_OR_DIGITS}])|(?=[^{LETTERS_WITHOUT_CASE_OR_DIGITS}]))(?:(?<![a-z])|(?![a-z]))")
ESCAPE_CHARACTER = r"(?:\x1b|\\(?:x0?1b|x\{0{0,6}1b\}|u001b|u\{0{0,6}1b\}|U0000001b|0{0,2}33|o\{0{0,6}33\}|e|N\{esc(?:ape)?\}|c\[|C-\[|\^\[)|\^\[)"
MAYBE_AN_ESCAPE = r"(?:\\0?27|\\1b|&#0{0,6}27;?|&#x0{0,6}1b;?|&esc;?|[%=]1b|[<\[({]?(?:esc|0x1b|1b|u\+001b)[>\])}]?|[\u241b\u2190])"
NOT_CLOSED = r"(?![^\[\]\n]*\])"
BARE_CODE = rf"(?:\(B(?=\[m))?\[(?:[0-9;:]+(?-i:m|[A-HJKSTM]{NOT_CLOSED})|(?-i:[mKJH]){NOT_CLOSED}|\?[0-9;]+[hl])"
COLOUR_CODE = re.compile(rf"{ESCAPE_CHARACTER}\[[0-?]*[ -/]*[@-~]|(?:\x9b|\\x9b|\\u009b|\\233)[0-?]*[ -/]*[@-~]|{ESCAPE_CHARACTER}[()][0-9AB]|\x1b[78c]"
                         rf"|{ESCAPE_CHARACTER}\][^\x07\x1b\n]{{0,200}}(?:\x07|{ESCAPE_CHARACTER}\\)|{MAYBE_AN_ESCAPE}?{BARE_CODE}"
                         r"|\u00a7[0-9a-fk-orx]", re.IGNORECASE)
CODE_INSIDE_A_WORD = re.compile(r"\[(?<=[^\W_]\[)[0-9;:]*[A-HJKSTMm](?=[^\W_])")
MOST_LAYERS_OF_CODES = 5
LINK_CODE_START = re.compile(rf"{ESCAPE_CHARACTER}\]", re.IGNORECASE)
MOST_LINK_CODES = 5_000
MOST_CHARACTERS_LOOKED_THROUGH = 12 * MOST_CHARACTERS_COMPARED
MOST_WORDS_COMPARED, MOST_WORDS_MADE_PLAIN = 200_000, 15_000
CHARACTERS_SPELT_AT_ONCE = 1_000
SECOND_HALF_OF_A_KOREAN_LETTER = re.compile("[\u1160-\u11ff]")
HEALTH = re.compile(r"\b(?:health\w*|ill|illness\w*|sick\w*|diseases?|diagnos\w*|symptoms?|treatments?|medic\w*|doctors?|gp|hospitals?|"
                    r"pains?|painful|hurts?|headaches?|migraines?|allerg\w*|injur\w*|pregnan\w*|anxi\w*|depress\w*|diabet\w*|"
                    r"blood pressure|pills?|tablets)\b", re.IGNORECASE)
MONEY = re.compile(r"\b(?:money|financ\w*|bank\w*|salar\w*|wages?|debts?|loans?|mortgages?|pensions?|savings|invest\w*|tax\w*|rent|"
                   r"budget\w*|bills?|credit|insurance)\b|[$\u00a3\u20ac]", re.IGNORECASE)


@dataclass(frozen=True)
class Clause:
    target: str
    forbids: bool
    subjects: tuple = ()
    is_the_rest: bool = False
    is_the_only_use: bool = False

    def is_about(self, said: str) -> bool:
        return not self.subjects or any(is_on_the_subject(words, said) for words in self.subjects)

    def touches(self, said: str) -> bool:
        return not self.subjects or is_too_much_to_compare(said) or any(names_the_word(word, said) for words in self.subjects for word in words)

    def refuses(self, said: str) -> bool:
        if self.forbids:
            return self.touches(said) if self.target == ONLINE else self.is_about(said)
        return self.is_the_only_use and not self.is_about(said)

    @property
    def is_a_last_resort(self) -> bool:
        return self.is_the_rest or not self.subjects


@dataclass(frozen=True)
class Rule:
    text: str
    clauses: tuple

    def allows(self, target: str) -> bool:
        wanted = {clause.target for clause in self.clauses if not clause.forbids}
        refused = {clause.target for clause in self.clauses if clause.forbids}
        return target not in refused and (not wanted or target in wanted)

    @property
    def reading(self) -> str:
        online = next(clause for clause in self.clauses if clause.target == ONLINE)
        if not online.forbids:
            return MAY_GO_ONLINE
        return ONE_TOPIC_STAYS_HOME if online.subjects else NOTHING_GOES_ONLINE


def stem(word: str) -> str:
    word = word.removesuffix("'s")
    if word.endswith("ies") and len(word) > FEWEST_STEM_LETTERS + 1:
        return f"{word.removesuffix('ies')}y"
    for ending in ("ing", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= FEWEST_STEM_LETTERS:
            return word.removesuffix(ending)
    return word


def can_start_a_piece(char: str) -> bool:
    first = unicodedata.normalize("NFKD", char)[0]
    return not unicodedata.category(first).startswith("M") and not SECOND_HALF_OF_A_KOREAN_LETTER.match(first)


def in_one_spelling(text: str) -> str:
    if text.isascii():
        return text
    pieces, start = [], 0
    while start < len(text):
        later = range(start + CHARACTERS_SPELT_AT_ONCE, len(text))
        end = next((at for at in later if can_start_a_piece(text[at])), len(text))
        pieces.append(unicodedata.normalize("NFKC", text[start:end]))
        start = end
    return "".join(pieces)


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT)
def words_in(text: str) -> tuple[str, ...]:
    plain = in_one_spelling(text).replace("\u2018", "'").replace("\u2019", "'").lower()
    return tuple(found.group() for found in WORD.finditer(plain))


def is_short(said: str) -> bool:
    return len(words_in(said)) <= MOST_WORDS_IN_A_SHORT_MESSAGE and not is_code(said) and not online_choice.is_hard(said)


def is_code(said: str) -> bool:
    return coding.is_request(coding.classified_part(said))


KINDS_KNOWN_BY_WORDS = ((HEALTH_WORDS, HEALTH), (MONEY_WORDS, MONEY))
KINDS = ((CODE_WORDS, is_code), (HARD_WORDS, online_choice.is_hard), (SHORT_WORDS, is_short),
         (HEALTH_WORDS, HEALTH.search), (MONEY_WORDS, MONEY.search))


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT)
def stems_in(said: str) -> frozenset[str]:
    return frozenset(map(stem, set(words_in(said))))


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT * len(KINDS))
def is_of_the_kind(matches: Callable, said: str) -> bool:
    return bool(matches(said))


def is_on_the_subject(words: frozenset, said: str) -> bool:
    if {stem(word) for word in words} <= stems_in(said):
        return True
    return any(words & kind and is_of_the_kind(matches, said) for kind, matches in KINDS)


def is_written_without_spaces(char: str) -> bool:
    return bool(WRITTEN_WITHOUT_SPACES.match(char))


def ends_a_word(run: str, at: int) -> bool:
    before, after = run[at - 1], run[at]
    if before.isdigit() != after.isdigit() or is_written_without_spaces(before) != is_written_without_spaces(after):
        return True
    if before.islower() and after.isupper():
        return True
    if not before.isupper():
        return False
    starts_a_word = after.isupper() and len(run) > at + 2 and run[at + 1:at + 3].islower()
    return starts_a_word or after.islower() and run[at - 2:at - 1].isupper()


def parts_of(run: str) -> list[str]:
    if run.isalpha() and run[1:].islower() and not WRITTEN_WITHOUT_SPACES.search(run):
        return [run]
    places = (found.start() for found in MAY_END_A_WORD.finditer(run))
    starts = [0, *(at for at in places if ends_a_word(run, at)), len(run)]
    return [run[start:end] for start, end in zip(starts, starts[1:])]


def with_each_replaced(text: str, is_replaced: Callable[[str], bool], by: str) -> str:
    table = {} if text.isascii() else {ord(char): by for char in set(text) if is_replaced(char)}
    return text.translate(table) if table else text


def is_a_sign(char: str) -> bool:
    return unicodedata.category(char) == "So"


def length_in_plain_characters(text: str) -> int:
    if text.isascii():
        return len(text)
    return sum(times * len(unicodedata.normalize("NFKC", char)) for char, times in collections.Counter(text).items())


def is_too_much_to_look_through(copies: Iterable[str], length: Callable[[str], int] = len) -> bool:
    return sum(map(length, copies)) > MOST_CHARACTERS_LOOKED_THROUGH


def without_a_layer_of_codes(text: str) -> tuple[str, str, str, str]:
    apart = COLOUR_CODE.sub(" ", text)
    bare = text if apart == text else COLOUR_CODE.sub("", text)
    return apart, CODE_INSIDE_A_WORD.sub("", bare), bare, borrowed_words.without_a_layer(bare, str)


def with_and_without_colour_codes(copies: Iterable[str], known: dict[str, tuple]) -> dict[str, None] | None:
    copies = dict.fromkeys(copies)
    found = dict(copies)
    for _ in range(MOST_LAYERS_OF_CODES):
        if is_too_much_to_look_through(found) or any(len(LINK_CODE_START.findall(text)) > MOST_LINK_CODES for text in copies):
            return None
        for text in copies.keys() - known.keys():
            known[text] = without_a_layer_of_codes(text)
        if all(known[text][0] == text for text in copies):
            return found | dict.fromkeys(known[text][1] for text in copies)
        found |= dict.fromkeys(form for text in copies for form in known[text])
        copies = dict.fromkeys(known[text][-1] for text in copies)
    return None


def in_plain_characters(copies: Iterable[str]) -> tuple[str, ...] | None:
    known = {}
    found = with_and_without_colour_codes(copies, known)
    if found is None or all(map(str.isascii, found)):
        return found and tuple(found)
    apart = dict.fromkeys(form for text in found for form in (text, with_each_replaced(text, is_a_sign, " ")))
    if is_too_much_to_look_through(apart, length_in_plain_characters):
        return None
    seen = (with_each_replaced(in_one_spelling(text), content_screen.is_invisible, "") for text in apart)
    found = with_and_without_colour_codes(seen, known)
    return found and tuple(found)


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT)
def readings_of(text: str) -> tuple[str, ...] | None:
    readings = [text]
    while len(text) <= MOST_CHARACTERS_COMPARED and len(readings) <= borrowed_words.MOST_LAYERS_OF_ESCAPES + 1:
        undone = borrowed_words.without_a_layer(readings[-1], str)
        if undone == readings[-1]:
            return in_plain_characters(readings)
        readings.append(undone)
    return None


@functools.cache
def plain_letters_without_spaces() -> dict[int, str]:
    letters = filter(is_written_without_spaces, map(chr, range(ord(FIRST_IDEOGRAPH))))
    return {ord(letter): content_screen.plain_text(letter) for letter in letters}


def with_plain_letters_without_spaces(text: str) -> str:
    return text if text.isascii() else text.translate(plain_letters_without_spaces())


def in_plain_letters(words: Iterable[str]) -> frozenset[str] | None:
    found, others = set(), []
    for word in words:
        if word.isascii() or NOTHING_TO_MAKE_PLAIN.fullmatch(word):
            found.add(word.lower())
        else:
            others.append(word)
    if len(others) > MOST_WORDS_MADE_PLAIN:
        return None
    for word in others:
        plain, folded = content_screen.plain_text(word), word.casefold()
        found |= {plain.casefold(), plain if folded == word else content_screen.plain_text(folded)}
    return frozenset(map(stem, found))


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT)
def words_with_parts(text: str) -> tuple[frozenset, str] | None:
    copies = readings_of(text)
    if copies is None:
        return None
    runs = [run for seen in copies for run in LETTERS_AND_DIGITS.findall(with_plain_letters_without_spaces(seen))]
    parts_by_run = {run: parts_of(run) for run in dict.fromkeys(runs)}
    words = {"".join(parts[start:end]) for parts in parts_by_run.values() for start in range(len(parts))
             for end in range(start + 1, min(len(parts), start + MOST_PARTS_OF_A_WORD) + 1)}
    plain = in_plain_letters(words) if len(words) <= MOST_WORDS_COMPARED else None
    if plain is None:
        return None
    spaced = {run: " ".join(parts) for run, parts in parts_by_run.items()}
    neighbours = dict.fromkeys(zip(runs, [*runs[1:], ""]))
    return plain, "\n".join(f"{spaced[run]} {spaced.get(following, '')}" for run, following in neighbours)


def is_too_much_to_compare(text: str) -> bool:
    return words_with_parts(text) is None


@functools.lru_cache(maxsize=COMPARED_TEXTS_KEPT * len(KINDS_KNOWN_BY_WORDS))
def is_of_the_kind_by_its_parts(pattern: re.Pattern, said: str) -> bool:
    return pattern.search(words_with_parts(said)[1]) is not None


def names_the_word(word: str, said: str) -> bool:
    words, _ = words_with_parts(said)
    return is_on_the_subject(frozenset({word}), said) or not words.isdisjoint(in_plain_letters([with_plain_letters_without_spaces(word)])) \
        or any(word in kind and is_of_the_kind_by_its_parts(pattern, said) for kind, pattern in KINDS_KNOWN_BY_WORDS)


def normalised(text: str) -> str:
    return BETWEEN_WORDS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip(" !")


def is_a_wide_word(word: str) -> bool:
    return word in WIDE_WORDS or bool(difflib.get_close_matches(word, WIDE_WORDS_OFTEN_MISSPELT, 1, CLOSE_ENOUGH_TO_BE_A_SLIP))


def can_be_a_topic(word: str) -> bool:
    names_nothing = word in LINKING_WORDS or word in WORDS_THAT_NAME_NO_TOPIC or bool(NEGATION.search(word))
    return not names_nothing and not is_a_wide_word(word)


def topic_sent_online(text: str) -> str:
    found = next(filter(None, (order.fullmatch(normalised(text)) for order in SENT_ONLINE)), None)
    return found["topic"] if found and can_be_a_topic(found["topic"]) else ""


def is_nearly_a_word_that_names_no_topic(word: str) -> bool:
    return len(word) >= FEWEST_LETTERS_TO_SPOT_A_SLIP \
        and bool(difflib.get_close_matches(word, NO_TOPIC_OFTEN_MISSPELT, 1, CLOSE_ENOUGH_TO_BE_A_SLIP))


def can_be_kept_home_alone(word: str) -> bool:
    is_an_adverb = word.endswith("ly") and word not in TOPICS_THAT_END_LIKE_AN_ADVERB
    is_plain = can_be_a_topic(word) and word not in MORE_WORDS_THAT_NAME_NO_TOPIC and not word.isdigit()
    return is_plain and not is_an_adverb and not is_nearly_a_word_that_names_no_topic(word)


def without_polite_words(text: str) -> str:
    plain = QUOTES.sub("", unicodedata.normalize("NFKC", text).translate(APOSTROPHES).casefold())
    return POLITE_START_OR_END.sub("", SPACES_IN_A_LINE.sub(" ", plain).strip(" \n.!")).strip(" .,!")


def topic_kept_home(text: str) -> frozenset:
    plain = without_polite_words(text)
    found = next(filter(None, (shape.fullmatch(plain) for shape in SHAPES_THAT_NAME_A_TOPIC)), None)
    named = next(filter(None, found.groupdict().values())).split() if found else []
    topic = frozenset(named) - JOINS_TWO_TOPICS
    return topic if len(topic) <= MOST_TOPIC_WORDS and all(map(can_be_kept_home_alone, topic)) else frozenset()


def about_online(text: str) -> Clause:
    if normalised(text) in EVERYTHING_SENT_ONLINE:
        return Clause(ONLINE, False)
    if topic := topic_sent_online(text):
        return Clause(ONLINE, False, (frozenset({topic}),))
    kept_home = topic_kept_home(text)
    return Clause(ONLINE, True, (kept_home,) if kept_home else ())


def subjects_in(text: str) -> tuple:
    found = (frozenset(words_in(part)) - FILLER for part in SUBJECT_BREAK.split(text))
    return tuple(words for words in found if words)


def names_a_place(text: str) -> bool:
    return bool(set(words_in(text)) - WORDS_WITHOUT_AN_ORDER) and any(place.search(text) for place in (SIZED_MODEL_NAMED, ONLINE_PLACE, HOME_PLACE))


def sentences_in(text: str) -> list[list[str]]:
    sentences, waiting = [], []
    for piece in filter(None, map(str.strip, CLAUSE_BREAK.split(text))):
        waiting.append(piece)
        if names_a_place(piece):
            sentences.append(waiting)
            waiting = []
    if waiting and sentences and not TURNS_THE_SENSE.search(waiting[0]):
        sentences[-1] += waiting
    elif waiting:
        sentences.append(waiting)
    return sentences


def about_a_size(text: str, earlier: tuple) -> Clause:
    is_refused = bool(NEGATION.search(text))
    rest = NEGATION.sub(" ", text)
    size = SIZED_MODEL.search(rest)
    rest = SIZED_MODEL.sub(" ", rest)
    subjects = subjects_in(EVERYTHING_ELSE.sub(" ", A_PLACE.sub(" ", rest))) or earlier
    return Clause(SIZE_WORDS[size[1]], is_refused, subjects, is_the_rest=bool(EVERYTHING_ELSE.search(rest)) and not is_refused,
                  is_the_only_use=bool(ONLY.search(rest)) and not is_refused)


def about_a_place(text: str) -> tuple:
    return subjects_in(EVERYTHING_ELSE.sub(" ", TURNS_THE_SENSE.sub(" ", HOME_PLACE.sub(" ", ONLINE_PLACE.sub(" ", text)))))


def about_the_last_size(text: str, last: Clause) -> Clause:
    subjects = subjects_in(EVERYTHING_ELSE.sub(" ", TURNS_THE_SENSE.sub(" ", text)))
    is_all_it_means = bool(subjects) and bool(NAMES_A_NEW_SUBJECT.search(text)) and not (last.subjects and EXCEPTING.search(text))
    return Clause(last.target, True, subjects if is_all_it_means else (*subjects, *last.subjects))


def sizes_in(text: str) -> list[Clause]:
    clauses, subjects, follows_a_size = [], (), False
    for pieces in sentences_in(text.translate(APOSTROPHES).lower()):
        sentence = JOINING_WORD.sub("", ", ".join(pieces))
        if SIZED_MODEL.search(NEGATION.sub(" ", sentence)):
            clauses.append(about_a_size(sentence, subjects))
        elif names_a_place(sentence):
            subjects, follows_a_size = about_a_place(sentence) or subjects, False
            continue
        elif follows_a_size and TURNS_THE_SENSE.search(sentence):
            clauses.append(about_the_last_size(sentence, clauses[-1]))
        else:
            continue
        subjects, follows_a_size = clauses[-1].subjects, True
    return clauses


def read(texts: list[str]) -> list[Rule]:
    return [Rule(text, (*sizes_in(text), about_online(text))) for text in texts]


def refused_targets(rules: list[Rule], said: list[str]) -> set[str]:
    return {clause.target for rule in rules for clause in rule.clauses if any(map(clause.refuses, said))}


def settings_in(config: dict) -> dict | None:
    settings = config.get(SETTING)
    return settings if isinstance(settings, dict) and settings.get("enabled") is True else None


def rules_in(config: dict) -> list[Rule]:
    settings = config.get(SETTING)
    written = (settings.get("rules") if isinstance(settings, dict) else None) or []
    texts = map(str, written if isinstance(written, list) else [written])
    rules = read([text.strip() for text in texts if text.strip()])
    tell_how_they_were_read(tuple(rules))
    return rules


@functools.lru_cache(maxsize=1)
def tell_how_they_were_read(rules: tuple) -> None:
    for number, rule in enumerate(rules, start=1):
        log.info("online rule %d: %s", number, rule.reading)


def bans_everything(rules: list[Rule]) -> bool:
    return any(rule.reading == NOTHING_GOES_ONLINE for rule in rules)


def plain_choice(rules: list[Rule], said: str, targets) -> tuple[Rule, str] | None:
    wanted = [(rule, clause) for rule in rules for clause in rule.clauses if not clause.forbids and clause.target in targets]
    first = [(rule, clause.target) for rule, clause in wanted if not clause.is_a_last_resort and clause.is_about(said)]
    last = [(rule, clause.target) for rule, clause in wanted if clause.is_a_last_resort]
    return next(iter([*first, *last]), None)


def asked_for(said: str) -> str:
    for instruction in named_model.instructions_in(said):
        for phrase in instruction.phrases:
            words, model_word = named_model.key_of(phrase)
            size = set(words.split()) - PLACE_WORDS
            if model_word in ("model", "llm") and len(size) == 1 and (target := SIZE_WORDS.get(size.pop())):
                return target
    return ""
