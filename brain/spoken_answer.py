import contextlib
import contextvars
import functools
import html
import re
import textwrap
import threading
import time
import unicodedata
from dataclasses import dataclass, field, replace

import notify
import only_talks
import phone
import policy
import safety
import spoken_words
from archive import is_overheard, message_text
from speaking_voice import MAX_SENTENCE_CHARS, guessed_languages
from turn_manner import LEAD_SENTENCES

LEAD_WORDS = 200
NEARLY_A_PART, OVER_A_PART, FAR_OVER_A_PART = 0.75, 1.25, 2
SMALL_REST_WORDS = 40
MAX_SCANNED_CHARS = 1500
KEEP_SECONDS = 3600
MAX_KEPT = 200
OFFER = "Shall I read the rest?"
FIRST_HALF = "That's the first half."
ONLY_THE_START = "That's only the start, less than a tenth of it."
CODE_ON_SCREEN = "The code is on your screen."
INLINE_CODE_SAID = "the code on your screen"
TABLE_ON_SCREEN = "The full table is on your screen."
NOTHING_MORE = "Okay."
SENT_TO_SCREEN = "It's in Updates in your phone and desktop apps."
SENT_AFTER_QUIET_HOURS = "It'll be in Updates in your phone and desktop apps when your quiet hours end."
NOT_SENT_TO_SCREEN = "I couldn't send that to your screen just now."
NOT_SENT_AS_PRIVATE = "That may come from a private chat or a shared place, so I haven't sent it to your screen."
SCREEN_TITLE = "From our chat"
TOOL = "last_spoken"
SAFETY_TOOL_PREFIX = "safety_"

BLANK, FENCE, TABLE, HEADING, QUOTE, RULE, BULLET, NUMBER, INDENTED, PROSE = (
    "blank", "fence", "table", "heading", "quote", "rule", "bullet", "number", "indented", "prose")
ITEM = re.compile(r"[ \t]*(?:[-*+\u2022\u2013][ \t]+|\u2022|(?P<number>\d{1,3})[.)][ \t]+)(?=\S)")
UNSURE_NUMBER = re.compile(r"\d{1,3}(?:[.)][ \t]*)?")
UNSURE_MARKS = re.compile(r"[-*_+\u2022\u2013][-*_ \t]*|`{1,2}|~{1,2}|#{1,6}|>")
RULE_LINE = re.compile(r"(?:[-*_][ \t]*){3,}")
AN_OPENING, A_SENTENCE = 7, 8
HEADING_LEAD = re.compile(r"#{1,6}(?=\s|$)")
QUOTE_LEAD = re.compile(r"[ \t]*>[ \t]*")
FENCE_LEAD = re.compile(r"[ \t]*(?P<fence>`{3,}|~{3,})")
PARAGRAPH_END = re.compile(r"\n[ \t]*\n")
LINE_LEAD = re.compile(rf"^(?:\s*(?:>\s|#{{1,6}}\s))?(?:{ITEM.pattern})?")
CHECKBOX = re.compile(r"^\[(?P<done>[ xX])\]\s+")

STOP = re.compile(r"(?P<stop>(?<![.!?\u2026])[.!?\u2026]+[\"'\u201d\u2019)\]*_`]*)[ \t]+|\n")
ENDS_HERE = re.compile(r"(?:[!?]|\b[A-Za-z][a-z]{2,}\.)[\"'\u201d\u2019)*_]*$")
MAY_STILL_CHANGE = " \t\n.!?\u2026\"'\u201d\u2019)]*_`"
CLOSED_LINE = re.compile(r"[.!?:\u2026][\"'\u201d\u2019)\]*_`]*$")
GOES_ON = re.compile(r"\b(?:not|is|are|was|were|be|the|an?|of|to|and|or|than|by|from|with)\s*$", re.IGNORECASE)
NEVER_LAST = re.compile(r"(?:^|[\s(\"'])(?:e\.g|i\.e|pp?|vs|approx|Dr|Mrs?|Ms|Prof|[A-Z]|(?:[A-Za-z]\.)+[A-Z])\.$")
MAYBE_LAST = re.compile(r"(?P<before>\S+)\s+(?:St|Rd|Ave)\.$")
STREET_ENDINGS = ("St.", "Rd.", "Ave.")
NUMBER_SIGN = re.compile(r"\S\s+No\.$")

STAGE = (r"(?:\w+ly\s+)?(?:laughs|chuckles|giggles|sighs|smiles|grins|winks|nods|shrugs|gasps|clears\s+throat)(?:\s+\w+ly)?")
STAGE_DIRECTION = re.compile(rf"(?=[\s*_(\[])(?:^|(?<=[.!?\u2026]))\s*(?:\*+{STAGE}\*+|_{STAGE}_)(?=\s*$|\s+(?-i:[^\sa-z]))|\s*(?:\({STAGE}\)|\[{STAGE}\])", re.IGNORECASE)
IMAGE = re.compile(r"!\[[^\[\]]*\]\([^)\s]*(?:\s[^)]*)?\)")
LINK = re.compile(r"\[(?P<label>[^\[\]]+)\]\(<?(?P<url>[^)\s>\[]*)>?(?:\s[^)]*)?\)")
URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'\u201d]+[^\s<>\"'\u201d.,;:!?)\]*_]|(?<![\w.-])(?:[a-z0-9-]+\.)+(?:com|org|net|uk|io|dev|eu|gov|edu)/[^\s<>\"')\]]*[\w/]", re.IGNORECASE)
HOST = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?(?:[^/@\s]*@)?(?:www\.)?(?P<host>[^/?#]+)", re.IGNORECASE)
PUBLIC_ENDING = re.compile(r"\.(?:(?:co|org|ac|gov|com|net|nhs|police|ltd|plc|sch)\.[a-z]{2}|[a-z]{2,})$", re.IGNORECASE)
SHORT_NAME = 4
ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z]\w{1,30});")
HTML_TAG = re.compile(r"</?(?:br|b|i|u|em|strong|p|div|span|a|sub|sup|small|mark|code|pre|ul|ol|li|h[1-6]|details|summary)(?:\s[^<>\n]*)?/?>", re.IGNORECASE)
AUTOLINK = re.compile(r"<(?P<url>(?:https?://|mailto:)[^<>\s]+)>")
INLINE_CODE = re.compile(r"(?<!`)(?P<ticks>`{1,3})(?!`)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)", re.DOTALL)
A_PLAIN_NAME = re.compile(r"[\w.+#-]{1,40}")
STRUCK = re.compile(r"\s*~~[^~\n]+~~")
EMPHASIS = re.compile(r"(?<![\w*])(?P<star>\*{1,3})(?=[^\s*])(?P<inner>[^*\n]*?[^\s*])(?P=star)(?![*])|(?<!\w)(?P<bar>_{1,3})(?=[^\s_])(?P<low>[^\n]{0,300}?[^\s_])(?P=bar)(?!\w|\.\w)")
TOP_GRADE = re.compile(r"\bA\*(?![\w*])")
STRAY_STARS = re.compile(r"\*{2,}|(?<!\S)\*(?=[^\W\d])|(?<=[^\W\d])\*(?!\S)")
PLURAL = re.compile(r"(?<=[a-z])\((e?s)\)")
SQUARE = re.compile(r"(?P<gap>\s*)\[(?P<inside>[^\[\]]*)\]")
ROUND = re.compile(r"(?P<gap>\s*)\((?P<inside>[^()]*)\)(?P<after>[.,;:!?]?)")
ONLY_AN_ADDRESS = re.compile(rf"\s*\(\s*(?:{URL.pattern})\s*\)|\s*\[\s*(?:{URL.pattern})\s*\]", re.IGNORECASE)
MOST_NESTED_BRACKETS = 3
MOST_NESTED_EMPHASIS = 4
LAST_WORDS_CHARS = 40
A_SUM_BEFORE = re.compile(r"[*\u00d7/\u00f7+=^\u221a\u2212]\s*$")
A_SUM_AFTER = re.compile(r"\s*[*\u00d7/\u00f7+=^\u2212]")
REFERENCE = re.compile(r"\^\w+|[1-9]\d{0,2}(?P<more>\s*[,-]\s*\d+)*")
SENTENCE_GOES_ON = re.compile(r"\s+[^\s\[]")
NAMES_A_NUMBER = re.compile(r"(?:[=(,:]|\b(?:is|are|was|were|be|by|to|of|at|in|the|a|option|step|answer|number|choice|item|line|key|button|press|type|enter|"
                            r"select|choose|pick|page|chapter|version|row|column|room|equals|returns|gives|see|not|no|and|or|from|with|than)|\b[a-z])\s*$", re.IGNORECASE)
WORDS_BEFORE_CHARS = 20
FACE = re.compile(r"(?<!\S)(?:[:;]['-]?[)(DPp]|\^_*\^)(?=\s|$|[.!?])")
OUTSIDE_ASCII = re.compile(r"[^\x00-\x7f]|[\^`]")
KEYCAP = re.compile("(?<=[0-9#*])\ufe0f?\u20e3")
NOT_SAID = frozenset({"So", "Sk", "Cs", "Co", "Cn"})
SIGNS_REMEMBERED = 1024
JOINERS = "\u20e3\u200b\u200d\ufe0e\ufe0f"
SPOKEN_SIGNS = "\u00b0^"
SIGNS_WITH_NAMES = str.maketrans({"\u2103": "\u00b0C", "\u2109": "\u00b0F", "\u2116": "number ",
                                  **{chr(sign): unicodedata.normalize("NFKC", chr(sign)) for sign in range(0x3380, 0x33e0)}})
NO_SIGN = re.compile("[\u274c\u2717\u2718\u2716\u26d4\U0001f6ab\U0001f44e][\ufe0f\U0001f3fb-\U0001f3ff]?(?P<is_said>[\\W_]{0,5}(?:no|not|never|don['\u2019]t)\\b)?", re.IGNORECASE)
YES_SIGN = re.compile("[\u2705\u2714\u2713]\ufe0f?")
MEANT_SIGNS = ((re.compile("\U0001f44d[\ufe0f\U0001f3fb-\U0001f3ff]?"), ", yes, "), (re.compile("[\u25b2\u25b3\u25b4\u2b06\U0001f53a\U0001f53c]"), " up "),
               (re.compile("[\u25bc\u25bd\u25be\u2b07\U0001f53b\U0001f53d]"), " down "))
WARNING_SIGN = re.compile("\u26a0\ufe0f?(?P<is_said>[\\W_]{0,5}(?:warning|caution|danger)\\b)?", re.IGNORECASE)
RAISED = re.compile(r"(?<=\w)<sup>\s*(?P<raised>[-\u2212]?\w{1,6})\s*</sup>", re.IGNORECASE)
ORDINAL_ENDINGS = frozenset({"st", "nd", "rd", "th"})
DOUBLE_STARS = re.compile(r"(?<![\w*])(?P<base>\d+(?:\.\d+)?|[A-Za-z])\*\*(?=[-\u2212]?\d+(?![\w*]))|"
                          r"(?P<begins>(?<![\w*])\*\*(?=\S))|(?P<ends>(?<=\S)\*\*(?![\w*]))")
LONG_DASH = re.compile(r"\s*\u2014\s*")
ASIDE_DASH = re.compile(r"(?<=[^\d\s])\s+[-\u2013]\s+(?=[^\d\s-])")
PIPE = re.compile(r"\s+\|\s*|\s*\|\s+")
TIDY = ((re.compile(r"\s+([,.;:!?])(?=\s|$)"), r"\1"), (re.compile(r"(?:,\s*)+,"), ","), (re.compile(r",\s*([.;:!?])"), r"\1"),
        (re.compile(r"^[\s,;:]+"), ""), (re.compile(r"\s+"), " "))
HAS_MARKS = re.compile(r"[*_\[\]()<>`~&|^/!:;=\u2014]|[wW]{3}\.|[^\x00-\x7f]|\s-\s")
NEEDS_TIDYING = re.compile(r"\s[\s,.;:!?]|,[,.;:!?]|^[\s,;:]|[^\S ]|\s$")
ENDS_WITH_A_WORD = re.compile(r"[\w%\u00b0\"'\u201d\u2019)]$")
ENDS_IN_A_QUOTED_STOP = re.compile(r"[.!?\u2026][\"'\u201d\u2019)]+$")

GROUP_OF_ITEMS = 3
LONG_LIST_ITEMS = 8
SHORT_ITEM_WORDS = 10
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth")
SMALL_TABLE_ROWS = 3
SMALL_TABLE_COLUMNS = 3
TABLE_SEPARATOR = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*")
BARE_CELL = re.compile(r"(?:minus )?\d[\d.,]*|yes|no|none|never|always|true|false|n/a", re.IGNORECASE)
CELL_BREAK = re.compile(r"(?<!\\)\|")
CELL_NUMBER = re.compile(r"(?P<before>\D{0,3}?)(?P<number>-?\d[\d,]*(?:\.\d+)?)(?P<after>\s?[^\d\s]{0,12})")

DENIES = (r"(?:ca|do|wo|did|is|does|are|was|has|must|should)nts?|not|no|nor|never|none|nobody|nothing|nowhere|neither|cannot|without|unless|except|"
          r"only|hardly|barely|instead|rather than|refrain\w*|prohibit\w*|rarely|seldom|impossible|false|untrue|denied|forbidden|banned|illegal")
FAILS = (r"fail\w*|unable|errors?|problems?|broken|crash\w*|lost|missing|expired|cancel\w*|stopped|blocked|rejected|declin\w*|refus\w*|"
         r"invalid|unavailable|unsure|uncertain|unknown|unchecked|unconfirmed|unverified|unlikely|a guess|incorrect\w*|mistake\w*|wrong\w*")
WARNS = (r"warn\w*|important\w*|caution\w*|careful\w*|beware|watch out|make sure|must|need to|have to|avoid\w*|stop|keep (?:away|clear|out)|stay (?:away|clear|out)|"
         r"urgent\w*|immediately|right away|at once|risk\w*|unsafe|side effects?|limits?|"
         r"max|maximum|minimum|at most|at least|up to|less than|fewer than|no more than|too (?:much|many)|expir\w*|"
         r"dos(?:es?|ages?|ing)|(?:milli|micro)grams?|millilitres?|tablets?|capsules?|pills?|puffs?|medicines?|medications?")
DANGERS = (r"danger\w*|fatal\w*|deadly|lethal|death|dead|dies?|dying|kill\w*|poison\w*|toxic\w*|venom\w*|harm\w*|hazard\w*|injur\w*|hurts?|"
           r"overdos\w*|allerg\w*|anaphyla\w*|chok\w*|suffocat\w*|drown\w*|electrocut\w*|shocks?|explo\w*|flammable|fires?|burn\w*|bleed\w*|strokes?|seizures?|"
           r"gas leaks?|contraindicat\w*|safety|unconscious\w*|heart attacks?|chest pain|suicid\w*|self[- ]harm|emergenc\w*|ambulance|hospital|doctor|seek (?:medical )?help|"
           r"nine nine nine|nine one one|one one one|one one two|one one six|999|911|988|112|111|116")
CAUTION = re.compile(rf"\b(?:{DENIES}|{FAILS}|{WARNS}|{DANGERS})\b|n['\u2019]ts?\b")
TO_PAY = re.compile(r"[$\u00a2-\u00a5\u20a0-\u20bf]|\b(?:pounds?|dollars?|euros?|cents?|pence|penny|pay\w*|paid|ow(?:e|es|ed|ing)|due|fees?|costs?|charges?)\b", re.IGNORECASE)
SHARES = ((0.1, "a tenth"), (0.25, "a quarter"), (1 / 3, "a third"), (0.5, "half"), (2 / 3, "two thirds"), (0.75, "three quarters"), (0.9, "nine tenths"))


def is_cautious(text: str) -> bool:
    return bool(CAUTION.search(text.lower()))


@dataclass(frozen=True)
class Said:
    text: str
    start: int
    waits: bool = False
    is_a_warning: bool = False


def site_name(url: str) -> str:
    host = HOST.match(url)["host"].partition(":")[0]
    if not re.search(r"[a-z]", host, re.IGNORECASE) or "." not in host:
        return host
    name = PUBLIC_ENDING.sub("", host).rpartition(".")[2]
    return name.upper() if len(name) < SHORT_NAME else name[0].upper() + name[1:]


def address_in_full(url: str) -> str:
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", url, flags=re.IGNORECASE).rstrip("/").replace(".", " dot ").replace("/", " slash ")


def said_link(found: re.Match) -> str:
    return site_name(found["url"]) if URL.search(found["label"]) else found["label"]


def said_code(found: re.Match) -> str:
    code = found["code"].strip()
    return code if A_PLAIN_NAME.fullmatch(code) else INLINE_CODE_SAID


def words_before(found: re.Match) -> str:
    return found.string[max(0, found.start() - WORDS_BEFORE_CHARS):found.start()]


def is_a_citation(found: re.Match) -> bool:
    reference = REFERENCE.fullmatch(found["inside"].strip())
    if not reference or NAMES_A_NUMBER.search(words_before(found)):
        return False
    return not found["gap"] or not (reference["more"] or SENTENCE_GOES_ON.match(found.string, found.end()))


def said_square(found: re.Match) -> str:
    if is_a_citation(found):
        return ""
    is_attached = not found["gap"] and words_before(found)[-1:].isalnum()
    return found[0] if is_attached else f", {found['inside'].strip(' ,')},"


def is_part_of_a_term(found: re.Match) -> bool:
    before, text = words_before(found), found.string
    if not found["gap"] and re.search(r"[\w\u00a3$\u20ac)\]]$", before):
        return True
    is_a_dialling_code = found["inside"].isdigit() and re.match(r"[ -]?\d", text[found.end("inside") + 1:found.end("inside") + 3])
    return bool(is_a_dialling_code or A_SUM_BEFORE.search(before) or A_SUM_AFTER.match(text, found.end()))


def said_round(found: re.Match) -> str:
    if is_part_of_a_term(found):
        return found[0]
    inside, after = found["inside"].strip(" ,"), found["after"]
    if not inside:
        return after
    return f", {inside}{after or ','}" if not CLOSED_LINE.search(inside) else f", {inside}"


def without_round_brackets(text: str) -> str:
    for _ in range(MOST_NESTED_BRACKETS):
        before, text = text, ROUND.sub(said_round, text)
        if text == before:
            break
    return text


def said_raised(found: re.Match) -> str:
    raised = found["raised"]
    return raised if raised.lower() in ORDINAL_ENDINGS else f"^{raised}"


def with_double_star_powers(text: str) -> str:
    bold_open = 0

    def said(found: re.Match) -> str:
        nonlocal bold_open
        if found["base"] and bold_open <= 0:
            return f"{found['base']}^"
        bold_open += bool(found["begins"]) - bool(found["ends"])
        return found[0]
    return DOUBLE_STARS.sub(said, text)


def said_long_dash(found: re.Match) -> str:
    is_between_numbers = found.string[:found.start()][-1:].isdigit() and found.string[found.end():found.end() + 1].isdigit()
    return "-" if is_between_numbers else ", "


def with_said_signs(text: str) -> str:
    is_a_choice = bool(NO_SIGN.search(text)) or not any(map(str.isalnum, text))
    text = YES_SIGN.sub(", yes, " if is_a_choice else "", text.translate(SIGNS_WITH_NAMES))
    text = NO_SIGN.sub(lambda found: found["is_said"] or ", no, ", text)
    for sign, said in MEANT_SIGNS:
        text = sign.sub(said, text)
    return WARNING_SIGN.sub(lambda found: found["is_said"] or ", warning, ", text)


def without_pictures(text: str) -> str:
    text = FACE.sub("", text)
    if text.isascii():
        return text.replace("`", "")
    if not any(map(is_a_picture, OUTSIDE_ASCII.findall(text))):
        return text
    text = KEYCAP.sub("", with_said_signs(text))
    for sign in filter(is_a_picture, set(OUTSIDE_ASCII.findall(text))):
        text = text.replace(sign, "")
    return text


@functools.lru_cache(maxsize=SIGNS_REMEMBERED)
def is_a_picture(sign: str) -> bool:
    return sign not in SPOKEN_SIGNS and (sign in JOINERS or unicodedata.category(sign) in NOT_SAID)


def without_emphasis(text: str) -> str:
    for _ in range(MOST_NESTED_EMPHASIS):
        before, text = text, EMPHASIS.sub(lambda found: found["inner"] or found["low"], text)
        if text == before:
            break
    return STRAY_STARS.sub("", TOP_GRADE.sub("A star", text))


def tidied(text: str) -> str:
    if not NEEDS_TIDYING.search(text):
        return text
    for pattern, kept in TIDY:
        text = pattern.sub(kept, text)
    return text.strip()


ALWAYS_LEFT_OUT = (("<", AUTOLINK, r"\g<url>"), ("!", IMAGE, ""), ("*_([", STAGE_DIRECTION, ""))
ADDRESS_SIGNS = "/wW"
SHORTENED = (*ALWAYS_LEFT_OUT, ("`", INLINE_CODE, said_code), ("[", LINK, said_link), (ADDRESS_SIGNS, ONLY_AN_ADDRESS, ""), ("~", STRUCK, ""),
             (ADDRESS_SIGNS, URL, lambda found: site_name(found[0])), ("[", SQUARE, said_square), ("(", PLURAL, r"\1"))
IN_FULL = (*ALWAYS_LEFT_OUT, ("`", INLINE_CODE, lambda found: found["code"]), ("[", LINK, lambda found: f"{found['label']}, {found['url']}"),
           (ADDRESS_SIGNS, URL, lambda found: address_in_full(found[0])))
DASHES_AND_PIPES = (("\u2014", LONG_DASH, said_long_dash), ("|", PIPE, ", "))
TAGS_AND_POWERS = (("<", RAISED, said_raised), ("<", HTML_TAG, " "), ("&", ENTITY, lambda found: html.unescape(found[0])))


def without_markup(written: str, leaves_out: bool = True) -> str:
    if not HAS_MARKS.search(written):
        return tidied(written)
    text = spoken_words.after_steps(written, SHORTENED if leaves_out else IN_FULL)
    if leaves_out and "(" in text:
        text = without_round_brackets(text)
    text = spoken_words.after_steps(text, TAGS_AND_POWERS)
    text = with_double_star_powers(text) if "**" in text else text
    text = without_pictures(without_emphasis(text) if "*" in text or "_" in text else text)
    if "=" not in text and ("-" in text or "\u2013" in text):
        text = ASIDE_DASH.sub(", ", text)
    return tidied(spoken_words.after_steps(text, DASHES_AND_PIPES))


def is_english(text: str, unless_told: bool = True) -> bool:
    languages = guessed_languages(text)
    return "en" in languages if languages else unless_told


def spoken_and_language(written: str, leaves_out: bool, after_english: bool) -> tuple[str, bool]:
    if len(written) > MAX_SCANNED_CHARS:
        parts = [spoken_and_language(part, leaves_out, after_english) for part in textwrap.wrap(written, MAX_SCANNED_CHARS)]
        return " ".join(words for words, _ in parts if words), all(in_english for _, in_english in parts)
    text = without_markup(written, leaves_out)
    if not any(character.isalnum() for character in text):
        return "", after_english
    in_english = is_english(text, after_english)
    return spoken_words.in_words(text) if in_english else text, in_english


def spoken(written: str, leaves_out: bool = True, after_english: bool = True) -> str:
    return spoken_and_language(written, leaves_out, after_english)[0]


def as_a_sentence(text: str) -> str:
    text = text.rstrip(" ,;")
    return f"{text}." if ENDS_WITH_A_WORD.search(text[-1:]) and not ENDS_IN_A_QUOTED_STOP.search(text[-LAST_WORDS_CHARS:]) else text


def capitalised(text: str) -> str:
    return text[:1].upper() + text[1:]


def pieces_at(text: str, start: int) -> list[Said]:
    pieces = [text] if len(text) <= MAX_SENTENCE_CHARS else textwrap.wrap(text, MAX_SENTENCE_CHARS)
    return [Said(piece, start) for piece in pieces if piece]


def is_inside_marks(text: str) -> bool:
    if "`" not in text and "(" not in text and "[" not in text:
        return False
    outside = INLINE_CODE.sub("", text) if "`" in text else text
    return "`" in outside or outside.count("(") > outside.count(")") or outside.count("[") > outside.count("]")


def ends_a_sentence(before: str, following: str) -> bool:
    before = before[-LAST_WORDS_CHARS:]
    if NUMBER_SIGN.search(before) and following.isdigit():
        return False
    if NEVER_LAST.search(before):
        return False
    if before.endswith(STREET_ENDINGS) and (street := MAYBE_LAST.search(before)) and not street["before"][:1].isupper():
        return False
    return not (before.endswith(".") and following.islower())


def is_closed(line: str) -> bool:
    return bool(CLOSED_LINE.search(line[-LAST_WORDS_CHARS:]))


def sentence_break(text: str, is_last: bool, start: int = 0) -> tuple[int, int] | None:
    for found in STOP.finditer(text, start, MAX_SCANNED_CHARS):
        following = text[found.end():found.end() + 1]
        if found["stop"] is None:
            if not is_closed(text[:found.start()].rstrip()):
                if not following and not is_last:
                    return None
                if following.islower():
                    continue
                if GOES_ON.search(text[:found.start()][-LAST_WORDS_CHARS:]):
                    kind = kind_of_line(text[found.end():], is_last, False)
                    if kind is None:
                        return None
                    if kind == PROSE:
                        continue
            return found.start(), found.end()
        before = text[:found.end("stop")]
        if is_inside_marks(before):
            continue
        if not following:
            if is_last:
                break
            return None
        if following != "\n" and ends_a_sentence(before.rstrip("\"'\u201d\u2019)]*_`"), following):
            return found.end("stop"), found.end()
    if len(text) > MAX_SCANNED_CHARS:
        cut = text.rfind(" ", 1, MAX_SCANNED_CHARS) + 1 or MAX_SCANNED_CHARS
        return cut, cut
    return (len(text), len(text)) if is_last else None


def surely_ends(text: str) -> bool:
    last_words = text[-LAST_WORDS_CHARS:]
    return (len(text) <= MAX_SCANNED_CHARS and bool(ENDS_HERE.search(last_words)) and not NEVER_LAST.search(last_words)
            and not text.endswith("etc.") and not is_inside_marks(text))


def kind_of_line(text: str, is_last: bool, in_a_list: bool) -> str | None:
    line, newline, _ = text.partition("\n")
    is_whole = bool(newline) or is_last
    lead = line.strip()
    if not lead:
        return BLANK if is_whole else None
    if not is_whole and (UNSURE_MARKS.fullmatch(lead) or UNSURE_NUMBER.fullmatch(lead)):
        return None
    if FENCE_LEAD.match(line):
        return FENCE
    if lead.startswith("|"):
        return TABLE
    if HEADING_LEAD.match(lead):
        return HEADING
    if lead[0] == ">" and not lead[1:2].isdigit():
        return QUOTE
    if RULE_LINE.fullmatch(lead):
        return RULE
    if in_a_list and line[:1] in " \t" and not ITEM.match(line):
        return INDENTED
    if item := ITEM.match(line):
        return NUMBER if item["number"] else BULLET
    return PROSE


def said_ordinal(number: int) -> str:
    return ORDINALS[number - 1] if 1 <= number <= len(ORDINALS) else f"number {number}"


def said_count(count: int) -> str:
    return spoken_words.number_words(count) if count < len(spoken_words.UP_TO_NINETEEN) else str(count)


def is_short(item: str) -> bool:
    return len(item.split()) <= SHORT_ITEM_WORDS and not re.search(r"[.!?]\s", item)


def cells_of(line: str) -> list[str]:
    return [spoken(cell.replace("\\|", "|")) for cell in CELL_BREAK.split(line.strip().strip("|"))]


def plain_cells(line: str) -> list[str]:
    return [without_markup(cell[:MAX_SCANNED_CHARS]) for cell in CELL_BREAK.split(line.strip().strip("|"))]


def numbers_in_column(rows: list[list[str]], column: int) -> list[float] | None:
    found = [CELL_NUMBER.fullmatch(row[column]) if len(row) > column else None for row in rows]
    if not all(found) or len({(cell["before"], cell["after"].strip()) for cell in found}) != 1:
        return None
    return [float(cell["number"].replace(",", "")) for cell in found]


def table_point(lines: list[str], is_a_warning: bool) -> list[str]:
    has_heading = len(lines) > 1 and TABLE_SEPARATOR.fullmatch(lines[1])
    body = [line for line in lines[2 if has_heading else 0:] if not TABLE_SEPARATOR.fullmatch(line)]
    headings, rows, written = cells_of(lines[0]) if has_heading else [], [cells_of(line) for line in body], [plain_cells(line) for line in body]
    if not rows:
        return []
    if len(rows) <= SMALL_TABLE_ROWS and max(map(len, rows)) <= SMALL_TABLE_COLUMNS:
        return [as_a_sentence(told_row(headings, row)) for row in rows]
    is_a_warning = is_a_warning or is_cautious(", ".join(headings))
    telling = [as_a_sentence(told_row(headings, row)) for row in rows if is_a_warning or is_cautious(", ".join(row))]
    for column in range(1, len(headings)):
        numbers = numbers_in_column(written, column)
        if numbers and headings[column]:
            return [extremes(headings[column], rows, column, numbers), *telling, TABLE_ON_SCREEN]
    named = ", ".join(heading for heading in headings[1:] if heading)
    return [f"The table has {said_count(len(rows))} rows{': ' + named if named else ''}.", *telling, TABLE_ON_SCREEN]


def needs_its_heading(cell: str, row: list[str]) -> bool:
    return len(row) > 2 or bool(BARE_CELL.fullmatch(cell))


def told_row(headings: list[str], row: list[str]) -> str:
    told = [f"{headings[index]} {cell}" if index < len(headings) and headings[index] and needs_its_heading(cell, row) else cell
            for index, cell in enumerate(row) if index and cell]
    return f"{row[0]}: {', '.join(told)}" if told else row[0]


def extremes(heading: str, rows: list[list[str]], column: int, numbers: list[float]) -> str:
    lowest, highest = numbers.index(min(numbers)), numbers.index(max(numbers))
    if numbers[lowest] == numbers[highest]:
        return f"{heading} is {rows[lowest][column]} for all {said_count(len(rows))}."
    return (f"{heading} goes from {rows[lowest][column]} for {rows[lowest][0]} to "
            f"{rows[highest][column]} for {rows[highest][0]}.")


@dataclass(frozen=True)
class Listed:
    number: int | None
    words: str


class Cleaner:
    def __init__(self, start: int = 0):
        self.text = ""
        self.at = start
        self.fence = ""
        self.is_mid_line = False
        self.intro: Said | None = None
        self.table: list[Said] = []
        self.items: list[Said] = []
        self.item_texts: list[str] = []
        self.numbers: list[int | None] = []
        self.last_written_number: int | None = None
        self.indent = 0
        self.lists: list[list[Listed]] = []
        self.last_said = ""
        self.scanned = 0
        self.in_english = True
        self.is_all_english = True
        self.warned_at = 0

    def words_of(self, written: str) -> str:
        words, self.in_english = spoken_and_language(written, True, self.in_english)
        self.is_all_english = self.is_all_english and self.in_english
        return words

    def add(self, text: str, ends_at_a_gap: bool = False) -> list[Said]:
        self.text += text
        said = self.read(False)
        if ends_at_a_gap and self.is_mid_line and surely_ends(self.text):
            said += self.noted(self.sentence(len(self.text), len(self.text)))
        return said

    def close(self) -> list[Said]:
        return [*self.read(True), *self.noted([*self.end_block(), *self.let_intro_out()])]

    def pending_start(self) -> int:
        waiting = [*self.table[:1], *self.items[len(self.item_texts):][:1], *([self.intro] if self.intro else [])]
        return min((unit.start for unit in waiting), default=self.at)

    def noted(self, said: list[Said]) -> list[Said]:
        kept = []
        for unit in said:
            if unit.text != CODE_ON_SCREEN or self.last_said != CODE_ON_SCREEN:
                kept.append(replace(unit, is_a_warning=unit.is_a_warning or self.warned_at > 0 or is_cautious(unit.text)))
            self.last_said = unit.text
        return kept

    def take(self, end: int) -> Said:
        taken = Said(self.text[:end], self.at)
        self.text, self.at, self.scanned = self.text[end:], self.at + end, 0
        return taken

    def whole_line(self, is_last: bool) -> Said | None:
        end = self.text.find("\n") + 1
        if not end and not is_last:
            return None
        return self.take(end or len(self.text))

    def read(self, is_last: bool) -> list[Said]:
        said: list[Said] = []
        while self.text:
            step = self.code_line(is_last) if self.fence else self.prose(is_last) if self.is_mid_line else self.new_line(is_last)
            if step is None:
                break
            said += self.noted(step)
        return said

    def code_line(self, is_last: bool) -> list[Said] | None:
        line = self.whole_line(is_last)
        if line is None:
            return None
        if line.text.strip().startswith(self.fence) and not line.text.strip().strip(self.fence[0]):
            self.fence = ""
        return []

    def new_line(self, is_last: bool) -> list[Said] | None:
        kind = kind_of_line(self.text, is_last, bool(self.items))
        if kind is None:
            return None
        if kind == PROSE:
            self.is_mid_line = True
            return [*self.end_block(), *self.let_intro_out()]
        if kind == QUOTE:
            ended = self.end_block()
            self.take(QUOTE_LEAD.match(self.text).end())
            return ended
        line = self.whole_line(is_last)
        if line is None:
            return None
        return self.block_line(kind, line)

    def block_line(self, kind: str, line: Said) -> list[Said]:
        if kind in (BULLET, NUMBER):
            return self.item_line(line)
        if kind == INDENTED:
            self.join_to_last_item(line.text)
            return []
        if kind == TABLE:
            ended = self.end_block() if self.items else []
            self.table.append(line)
            return ended
        if kind == BLANK:
            return self.end_block() if self.table else []
        ended = [*self.end_block(), *self.let_intro_out()]
        if kind == FENCE:
            self.fence = FENCE_LEAD.match(line.text)["fence"]
            return [*ended, Said(CODE_ON_SCREEN, line.start)]
        if kind == HEADING:
            ended, lead = self.noted(ended), line.text.strip()
            heading, level = self.words_of(lead.strip("#")), len(lead) - len(lead.lstrip("#"))
            self.warned_at = self.warned_at if 0 < self.warned_at < level else level if is_cautious(heading) else 0
            return [*ended, *(pieces_at(as_a_sentence(heading), line.start) if heading else [])]
        return ended

    def item_line(self, line: Said) -> list[Said]:
        found = ITEM.match(line.text)
        indent = len(line.text) - len(line.text.lstrip())
        written = line.text[found.end():].strip()
        ended = self.end_block() if self.table else []
        if self.items and indent > self.indent + 1:
            self.join_to_last_item(written)
            return ended
        if not self.items:
            self.numbers, self.last_written_number, self.indent = [], None, indent
        self.items.append(Said(written, line.start))
        self.numbers.append(self.shown_number(found["number"]))
        return [*ended, *(self.first_items() if self.intro and len(self.items) > GROUP_OF_ITEMS else [])]

    def shown_number(self, written: str | None) -> int | None:
        before, self.last_written_number = self.last_written_number, int(written) if written else None
        if before is not None and self.last_written_number == before:
            return self.numbers[-1] + 1
        return self.last_written_number

    def number_said(self, index: int) -> int:
        shown = self.numbers[index]
        return index + 1 if shown is None else shown

    def join_to_last_item(self, more: str) -> None:
        last = self.items[-1]
        self.items[-1] = replace(last, text=f"{last.text.rstrip(':,')}, {more.strip()}" if not is_closed(last.text) or last.text.endswith(":")
                                 else f"{last.text} {more.strip()}")

    def first_items(self) -> list[Said]:
        self.item_texts = [self.item_words(item.text) for item in self.items[:GROUP_OF_ITEMS]]
        intro, self.intro = self.intro, None
        opening = intro.text if intro else f"{capitalised(said_count(len(self.items)))} things:" if self.in_english else ""
        return self.group_words(range(len(self.item_texts)), opening, intro.start if intro else self.items[0].start)

    def other_items(self) -> list[Said]:
        others = range(len(self.item_texts), len(self.items))
        self.item_texts += [self.item_words(item.text) for item in self.items[len(self.item_texts):]]
        says_all = len(self.items) <= LONG_LIST_ITEMS or self.warned_at or not self.is_all_english
        told = [index for index in others if says_all or is_cautious(self.item_texts[index]) or TO_PAY.search(self.item_texts[index])]
        left = sorted(set(others).difference(told))
        if len(left) < GROUP_OF_ITEMS:
            return self.in_groups(others)
        count = f"That's {said_count(len(self.items) - len(left))} of the {said_count(len(self.items))} on the list."
        return [*self.in_groups(told), Said(count, self.items[-1].start), *(replace(unit, waits=True) for unit in self.in_groups(left))]

    def in_groups(self, indexes) -> list[Said]:
        return [unit for first in range(0, len(indexes), GROUP_OF_ITEMS) for unit in self.group_words(indexes[first:first + GROUP_OF_ITEMS])]

    def group_words(self, indexes, opening: str = "", start: int | None = None) -> list[Said]:
        start = self.items[indexes[0]].start if start is None else start
        said = [(self.items[index].start, said_ordinal(self.number_said(index)), self.item_texts[index]) for index in indexes if self.item_texts[index]]
        if not self.in_english:
            return pieces_at(as_a_sentence(f"{opening} {', '.join(words for _, _, words in said)}".strip()), start)
        if all(is_short(words) for _, _, words in said):
            told = ", ".join(f"{place} {words.rstrip('.,;')}" for _, place, words in said)
            return pieces_at(as_a_sentence(f"{opening} {told}" if opening else capitalised(told)), start)
        units = pieces_at(opening, start) if opening else []
        for item_start, place, words in said:
            units += pieces_at(as_a_sentence(f"{capitalised(place)}, {words}"), item_start)
        return units

    def item_words(self, written: str) -> str:
        box = CHECKBOX.match(written)
        words = self.words_of(CHECKBOX.sub("", written))
        self.warned_at = self.warned_at or (A_SENTENCE if words.endswith(":") and is_cautious(words) else 0)
        return f"{words.rstrip('.')}, done" if box and box["done"].strip() else words

    def end_block(self) -> list[Said]:
        said: list[Said] = []
        if self.warned_at == AN_OPENING and (self.items or self.table):
            self.warned_at = A_SENTENCE
        if self.table:
            table, self.table = self.table, []
            said += [*self.let_intro_out(), *(unit for sentence in table_point([line.text for line in table], self.warned_at > 0)
                                              for unit in pieces_at(sentence, table[0].start))]
        if self.items:
            if len(self.items) == 1:
                said += self.lone_item()
            else:
                said += [*(self.first_items() if not self.item_texts else []), *self.other_items()]
                self.lists.append([Listed(number, words) for number, words in zip(self.numbers, self.item_texts)])
            self.items, self.item_texts = [], []
        return said

    def lone_item(self) -> list[Said]:
        item = self.items[0]
        words = self.item_words(item.text)
        number = self.number_said(0)
        numbered = f"{number}. {words}" if number != 1 else words
        return [*self.let_intro_out(), *(pieces_at(as_a_sentence(numbered), item.start) if words else [])]

    def let_intro_out(self) -> list[Said]:
        intro, self.intro = self.intro, None
        return [intro] if intro else []

    def prose(self, is_last: bool) -> list[Said] | None:
        found = sentence_break(self.text, is_last, self.scanned)
        last_line = max(self.text.rfind("\n"), 0) or len(self.text)
        self.scanned = min(last_line, len(self.text.rstrip(MAY_STILL_CHANGE))) if found is None else 0
        return None if found is None else self.sentence(*found)

    def sentence(self, end: int, after: int) -> list[Said]:
        self.is_mid_line = "\n" not in self.text[end:after]
        written = self.take(after)
        words = self.words_of(" ".join(written.text[:end].split()))
        if not words:
            return []
        level = AN_OPENING if words.endswith(":") or not is_closed(words) else A_SENTENCE
        is_still_warned = self.warned_at and (self.warned_at != A_SENTENCE or level == AN_OPENING)
        self.warned_at = min(self.warned_at or level, level) if is_still_warned or is_cautious(words) else 0
        if words.endswith(":"):
            self.intro = Said(words, written.start)
            return []
        return pieces_at(as_a_sentence(words), written.start)


def in_full(written: str, start: int = 0) -> list[Said]:
    units = []
    for line in re.finditer(r"[^\n]+", written):
        words = spoken(LINE_LEAD.sub("", line[0]), leaves_out=False)
        units += pieces_at(as_a_sentence(words), start + line.start()) if words else []
    return units


def count_words(units) -> int:
    return sum(len(unit.text.split()) for unit in units)


def parts_in(units) -> float:
    return max(len(units) / LEAD_SENTENCES, count_words(units) / LEAD_WORDS)


def is_said_with(said: list[Said], rest: list[Said]) -> bool:
    return count_words(rest) <= SMALL_REST_WORDS or parts_in([*said, *rest]) <= 1


def is_a_place_to_pause(said: list[Said], following: Said, written: str) -> bool:
    parts = parts_in(said)
    if parts < NEARLY_A_PART:
        return False
    last = said[-1]
    if last.start == following.start or last.text.endswith(":") or HEADING_LEAD.match(written, last.start):
        return parts >= FAR_OVER_A_PART
    return parts >= OVER_A_PART or bool(PARAGRAPH_END.search(written, last.start, following.start))


def how_far(rest, length: int) -> str:
    share = 1 - count_words(rest) / length
    name = min(SHARES, key=lambda known: abs(known[0] - share))[1]
    return ONLY_THE_START if share < SHARES[0][0] else FIRST_HALF if name == "half" else f"That's about {name} of it."


def for_the_voice(sentence: str) -> str:
    return spoken(sentence, leaves_out=False) or sentence


class SpokenReply:
    def __init__(self):
        self.cleaner = Cleaner()
        self.fed = ""
        self.said: list[Said] = []
        self.held: list[Said] = []
        self.texts: list[str] = []
        self.is_paused = False
        self.offered = False

    def let_out(self, units: list[Said]) -> list[str]:
        new = []
        for unit in units:
            if unit.is_a_warning:
                new += self.say([held for held in self.held if not held.waits])
                self.held, self.is_paused = [held for held in self.held if held.waits], False
            elif not unit.waits:
                self.is_paused = self.is_paused or is_a_place_to_pause(self.said, unit, self.fed)
            if self.is_paused or unit.waits:
                self.held.append(unit)
            else:
                new += self.say([unit])
        return new

    def say(self, units: list[Said]) -> list[str]:
        self.said += units
        self.texts += [unit.text for unit in units]
        return [unit.text for unit in units]

    def add(self, text: str, ends_at_a_gap: bool = False) -> list[str]:
        self.fed += text
        return self.let_out(self.cleaner.add(text, ends_at_a_gap))

    def finish(self, answer: str, is_whole: bool = False, may_offer: bool = True) -> list[str]:
        if not answer.startswith(self.fed):
            self.cleaner, self.fed, self.said, self.held, self.texts, self.is_paused = Cleaner(), "", [], [], [], False
        if is_overheard(answer):
            self.texts = []
            return []
        if (asked_at := answer.rfind(policy.QUESTION_START)) >= 0:
            return self.finish_with_a_question(answer, asked_at)
        if is_whole:
            start = self.held[0].start if self.held else self.cleaner.pending_start()
            self.held = []
            new = self.say(in_full(answer[start:], start))
            self.texts = [unit.text for unit in in_full(answer)]
            return new
        added, self.fed = answer[len(self.fed):], answer
        new = self.let_out([*self.cleaner.add(added), *self.cleaner.close()])
        return new + self.end_with(may_offer)

    def finish_with_a_question(self, answer: str, asked_at: int) -> list[str]:
        units = [*self.held, *self.cleaner.add(answer[len(self.fed):asked_at]), *self.cleaner.close()]
        self.held = []
        question = " ".join(answer[asked_at:].split())
        return self.say([*units, Said(question, asked_at)])

    def end_with(self, may_offer: bool) -> list[str]:
        says_all = not may_offer or not self.cleaner.is_all_english
        new, later = [], [unit for unit in self.held if says_all or not unit.waits]
        if says_all or is_said_with(self.said, later):
            self.held = [unit for unit in self.held if unit.waits and not says_all]
            new, later = self.say(later), []
        ends_in_a_question = self.said[-1:] and self.said[-1].text.endswith("?")
        closing = [how_far(self.held, count_words([*self.said, *self.held])), OFFER] if later else [OFFER] if self.held and not ends_in_a_question else []
        self.offered = bool(closing)
        self.texts += closing
        return new + closing


@dataclass(frozen=True)
class LastSpoken:
    shown: str
    answer: str
    texts: tuple[str, ...]
    rest: tuple[Said, ...] = ()
    length: int = 0
    is_offered: bool = False
    is_private: bool = False
    is_asking_which: bool = False
    lists: tuple[tuple[Listed, ...], ...] = ()
    at: float = field(default_factory=time.monotonic)
    talk: only_talks.Turn = field(default_factory=only_talks.Turn)


def kept_from(reply: SpokenReply, answer: str, is_private: bool, line: str = "") -> LastSpoken:
    return LastSpoken(answer, answer, tuple(reply.texts), tuple(reply.held), count_words([*reply.said, *reply.held]), reply.offered, is_private,
                      lists=tuple(map(tuple, reply.cleaner.lists)), talk=only_talks.turn_of(line))


class LastAnswers:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.lock = threading.Lock()
        self.kept: dict[str, LastSpoken] = {}

    def keep(self, owner: str, last: LastSpoken) -> None:
        with self.lock:
            self.kept.pop(owner, None)
            self.kept[owner] = replace(last, at=self.clock())
            while len(self.kept) > MAX_KEPT:
                del self.kept[next(iter(self.kept))]

    def of(self, owner: str) -> LastSpoken | None:
        with self.lock:
            last = self.kept.get(owner)
            return last if last and self.clock() - last.at < KEEP_SECONDS else None

    def may_have_lost(self, owner: str) -> bool:
        with self.lock:
            return owner not in self.kept and self.clock() - self.started < KEEP_SECONDS

    def forget(self, owner: str) -> None:
        with self.lock:
            self.kept.pop(owner, None)


last_answers = LastAnswers()
_turn: contextvars.ContextVar = contextvars.ContextVar("spoken_turn", default=None)


def with_the_line(texts: list[str], line: str, is_offered: bool) -> list[str]:
    if not line:
        return texts
    at = len(texts) - 1 if is_offered and texts else len(texts)
    return [*texts[:at], line, *texts[at:]]


class SpokenTurn:
    def __init__(self, owner: str, send, settle=lambda texts: None, is_private: bool = False):
        self.owner = owner
        self.send = send
        self.settle = settle
        self.is_private = is_private
        self.reply = SpokenReply()
        self.prepared: LastSpoken | None = None

    @property
    def repeats_private_words(self) -> bool:
        return self.prepared is not None and self.prepared.is_private and not self.is_private

    def hear(self, text: str) -> None:
        self.send_all(self.reply.add(text, ends_at_a_gap=True))

    def send_all(self, texts) -> None:
        for text in texts:
            self.send(text)

    def finish(self, answer: str, tools_used=(), calls=None) -> None:
        answer = phone.without_action(answer) if phone.ACTION.search(answer) else answer
        whole, answer = answer, only_talks.without_the_line(answer)
        line = whole.removeprefix(answer).strip()
        if self.prepared is not None and answer.startswith(self.prepared.shown):
            added = tuple(unit.text for unit in in_full(answer[len(self.prepared.shown):]))
            still_offered = self.prepared.is_offered and not any(text.endswith("?") for text in added)
            texts = (*(text for text in self.prepared.texts if still_offered or text != OFFER), *added)
            self.send_all(with_the_line(texts, line, still_offered))
            self.settle(with_the_line(texts, line, still_offered))
            last_answers.keep(self.owner, replace(self.prepared, shown=answer, texts=texts, is_offered=still_offered,
                                                   is_private=self.prepared.is_private or self.is_private))
            return
        is_whole = any(str(tool).startswith(SAFETY_TOOL_PREFIX) for tool in tools_used or ())
        texts = self.reply.finish(answer, is_whole, may_offer=not calls)
        self.send_all(with_the_line(texts, line, self.reply.offered))
        self.settle(with_the_line(self.reply.texts, line, self.reply.offered))
        if self.reply.texts and not calls:
            last_answers.keep(self.owner, kept_from(self.reply, answer, self.is_private, line))


@contextlib.contextmanager
def speaking(turn: SpokenTurn | None):
    token = _turn.set(turn)
    try:
        yield turn
    finally:
        _turn.reset(token)


ASKING = r"(?:(?:can|could|would|will) you )?"
AGAIN = re.compile(rf"{ASKING}(?:say (?:that|it) again|repeat(?: (?:that|it))?(?: again)?|say again|again|come again|pardon(?: me)?|"
                   r"what did you (?:just )?say|(?:sorry )?i (?:didnt|did not) (?:catch|hear) (?:that|you)|one more time|once more)(?: for me)?")
SLOWER = re.compile(rf"{ASKING}(?:(?:say|repeat|read) (?:that|it)(?: again)? )?(?:(?:a bit |a little |much )?(?:more )?(?:slower|slowly)|slow down)(?: for me)?")
PLACES = {**{word: index for index, word in enumerate(ORDINALS)}, **{spoken_words.ordinal(index + 1): index for index in range(len(ORDINALS))},
          "last": -1}
NUMBERS = {**{word: number for number, word in enumerate(spoken_words.UP_TO_NINETEEN)}, **{str(number): number for number in range(1000)}}
WHICH_ONE = re.compile(rf"(?P<asked>{ASKING}(?:(?:what|which) (?:was|is|were)|whats|repeat|say|read|tell me) )?(?:the )?"
                       rf"(?:(?P<place>{'|'.join(PLACES)})(?P<kind> (?:one|thing|item|point|step))?(?P<in_list> (?:in|on|of) (?:the|that) list)?|"
                       rf"(?:one )?number (?P<number>{'|'.join(NUMBERS)}))(?: again)?")
SPELL = re.compile(rf"{ASKING}(?:how (?:do|would) you |how is |hows )?(?:spell|(?:that|it) (?:spelt|spelled))(?: (?:that|it))?(?: out)?(?: for me)?")
TO_SCREEN = re.compile(rf"{ASKING}(?:send|put|show|pop) (?:me )?(?:that|it|this) (?:to|on|up on|onto) (?:my|the) (?:screen|phone|computer|laptop|desktop|pc)")
GO_ON = r"(?:go on(?: then)?|go ahead|carry on|continue|keep going|(?:(?:tell|give|read) me |lets hear |read )?(?:the rest|more)|read on|do)"
YES = re.compile(rf"(?:(?:yes|yeah|yep|yup|sure|ok|okay|alright)(?: {GO_ON}| i do| thanks| thank you)?|{GO_ON})")
NO = re.compile(r"(?:no|nope|nah)(?: (?:thanks|thank you|im (?:fine|good|ok|okay)|not now|thats (?:all|fine|enough)))?|not now|thats (?:all|enough)")
POLITE = re.compile(r"\b(?:please|arty|hey)\b")
QUOTED = re.compile(r"[\"\u201c](?P<quoted>[^\"\u201c\u201d]{2,40})[\"\u201d]|\*\*(?P<bold>[^*\n]{2,40})\*\*")
NAME = re.compile(r"(?<![.!?:]\s)(?<!^)\b[A-Z][a-z\u00c0-\u024f'\u2019-]+(?:\s+[A-Z][a-z\u00c0-\u024f'\u2019-]+)*", re.MULTILINE)
SHORT_ANSWER_WORDS = 2
SPELLED_SIGNS = {" ": "space", "-": "hyphen", "'": "apostrophe", "\u2019": "apostrophe", ".": "dot", "@": "at", "_": "underscore", "&": "and"}
CHOICE = re.compile(r"\b(?:which|choose|choice|pick|options?|prefer|let me know|tell me|would you like)\b", re.IGNORECASE)
CLAUSE = re.compile(r"(?<=[,;:])\s+")


def request_words(said: str) -> str:
    plain = re.sub(r"[^\w\s]", " ", re.sub(r"['\u2019]", "", said.lower()))
    return " ".join(POLITE.sub(" ", plain).split())


def letters_of(text: str) -> str:
    return "".join(filter(str.isalnum, text)).casefold()


def is_the_reply(message: str, last: LastSpoken) -> bool:
    heard = letters_of(message)
    return bool(heard) and (letters_of(last.shown).startswith(heard) or letters_of(" ".join(last.texts)).startswith(heard))


def is_the_whole_reply(message: str, last: LastSpoken) -> bool:
    return letters_of(message) in (letters_of(last.shown), letters_of(" ".join(last.texts)),
                                   letters_of(" ".join(last.texts)).removesuffix(letters_of(OFFER)))


def what_to_spell(answer: str) -> str:
    if len(answer) > MAX_SCANNED_CHARS:
        return ""
    marked = {found["quoted"] or found["bold"] for found in QUOTED.finditer(answer)}
    if len(marked) == 1:
        return marked.pop().strip(" .,!?")
    plain = without_markup(answer).strip(" .,!?")
    if 0 < len(plain.split()) <= SHORT_ANSWER_WORDS:
        return plain
    names = set(NAME.findall(plain))
    return names.pop() if len(names) == 1 else ""


def spelled(text: str) -> str:
    return ", ".join(SPELLED_SIGNS.get(character, character.upper()) for character in text) + "."


def next_part(last: LastSpoken) -> LastSpoken:
    end = next((index for index, unit in enumerate(last.rest) if is_a_place_to_pause(last.rest[:index], unit, last.answer)), len(last.rest))
    part, rest = last.rest[:end], last.rest[end:]
    if is_said_with(part, rest):
        part, rest = last.rest, ()
    texts = tuple(unit.text for unit in part)
    written = last.answer[part[0].start:rest[0].start if rest else len(last.answer)].strip()
    shown = " ".join(texts) if any(unit.waits for unit in part) or not written else written
    return replace(last, shown=shown, rest=rest, is_offered=bool(rest),
                   texts=(*texts, *((how_far(rest, last.length), OFFER) if rest else ())))


def simple(last: LastSpoken, text: str, **changes) -> LastSpoken:
    return replace(last, shown=text, texts=(text,), **{"is_offered": False, "is_asking_which": False, "talk": only_talks.Turn(), **changes})


def sent_to_screen(last: LastSpoken) -> LastSpoken:
    result = notify.send(SCREEN_TITLE, last.answer, category=notify.ARTY)
    if result == notify.HELD_FOR_QUIET_HOURS:
        return simple(last, SENT_AFTER_QUIET_HOURS)
    return simple(last, NOT_SENT_TO_SCREEN if result == notify.NOT_DELIVERED else SENT_TO_SCREEN)


def answer_of_the_item(last: LastSpoken, which: re.Match) -> LastSpoken | None:
    items = last.lists[0]
    if which["number"]:
        number = NUMBERS[which["number"]]
        told = next((item for item in items if item.number == number), None)
        return simple(last, as_a_sentence(f"Number {number}: {told.words}"), talk=last.talk) if told else None
    name, place = which["place"], PLACES[which["place"]]
    by_place = items[place] if place < len(items) else None
    by_number = None if which["in_list"] or place < 0 else next((item for item in items if item.number == place + 1), None)
    if by_place and by_number and by_place is not by_number:
        return simple(last, f"Do you mean number {place + 1}, {by_number.words.rstrip('.')}, or the {name} in the list, {by_place.words.rstrip('.')}?",
                      is_asking_which=True)
    told = by_number or by_place
    return simple(last, as_a_sentence(f"The {name} one: {told.words}"), talk=last.talk) if told else None


def asks_for_an_item(words: str, last: LastSpoken) -> re.Match | None:
    which = WHICH_ONE.fullmatch(words)
    if which is None or len(last.lists) != 1:
        return None
    names_an_item = which["in_list"] or which["number"] or which["kind"]
    return which if which["asked"] or (names_an_item and not leaves_a_choice(last)) else None


def leaves_a_choice(last: LastSpoken) -> bool:
    if last.is_asking_which:
        return False
    return any(text.endswith("?") for text in last.texts if text != OFFER) or bool(CHOICE.search(last.shown))


def asked_of(last: LastSpoken, words: str, is_whole: bool, may_send: bool) -> LastSpoken | None:
    if AGAIN.fullmatch(words):
        return replace(last, shown=" ".join(last.texts))
    if SLOWER.fullmatch(words):
        return replace(last, shown=" ".join(last.texts), texts=tuple(part for text in last.texts for part in CLAUSE.split(text)))
    if which := asks_for_an_item(words, last):
        return answer_of_the_item(last, which)
    if SPELL.fullmatch(words) and (term := what_to_spell(last.answer)):
        return simple(last, spelled(term))
    if may_send and TO_SCREEN.fullmatch(words):
        return simple(last, NOT_SENT_AS_PRIVATE) if last.is_private else sent_to_screen(last)
    if last.is_offered and is_whole and YES.fullmatch(words):
        return next_part(last)
    if last.is_offered and is_whole and NO.fullmatch(words):
        return simple(last, NOTHING_MORE)
    return None


def taken_up_again(written: str) -> LastSpoken | None:
    reply = SpokenReply()
    reply.finish(written, is_whole=safety.is_a_reply_to_danger(written))
    return kept_from(reply, written, is_private=True) if reply.texts else None


def repeats_private_words() -> bool:
    turn = _turn.get()
    return turn is not None and turn.repeats_private_words


def repeated_line() -> str:
    turn = _turn.get()
    return turn.prepared.talk.line() if turn is not None and turn.prepared is not None else ""


def follow_up(said: str, messages: list, may_send: bool) -> str | None:
    turn = _turn.get()
    if turn is None or len(messages) < 2 or messages[-1].get("role") != "user" or messages[-2].get("role") != "assistant":
        return None
    replied = message_text(messages[-2])
    last = taken_up_again(replied) if last_answers.may_have_lost(turn.owner) else last_answers.of(turn.owner)
    if last is None or not is_the_reply(replied, last):
        return None
    turn.prepared = asked_of(last, request_words(said), is_the_whole_reply(replied, last), may_send)
    return turn.prepared.shown if turn.prepared else None
