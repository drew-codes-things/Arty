import itertools
import re
import unicodedata
from dataclasses import dataclass, replace

PRINTABLE_BUT_INVISIBLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")
GAP = r"[ _\u2010-]"
LICENCE_WORD = "licen[cs]e"
CC = ("cc", "creative commons", "\U0001f16d")
CC_VERSIONS = ("1.0", "2.0", "2.1", "2.5", "3.0", "4.0")
CC_PARTS = {
    "by": ("by", "attribution"), "nc": ("nc", "noncommercial", "non commercial"), "sa": ("sa", "sharealike", "share alike"),
    "nd": ("nd", "noderivatives", "noderivs", "no derivatives"),
}
CC_TERMS = ("by", "by sa", "by nc", "by nd", "by nc sa", "by nc nd")
CC_ENDINGS = ("international", "unported", "generic")
GNU_ENDINGS = ("only", "or later", "or any later version")


@dataclass(frozen=True)
class KnownLicence:
    short: str
    spellings: tuple[str, ...]
    versions: tuple[str, ...] = ()
    endings: tuple[str, ...] = ()
    needs_a_version: bool = False


def cc_licence(terms: str) -> KnownLicence:
    spellings = tuple(map(" ".join, itertools.product(CC, *(CC_PARTS[term] for term in terms.split()))))
    return KnownLicence(f"cc {terms}", spellings, CC_VERSIONS, CC_ENDINGS)


KNOWN_LICENCES = (
    *map(cc_licence, CC_TERMS),
    KnownLicence("cc", CC),
    KnownLicence("cc0", ("cc0", "cc 0", "cc zero", "creative commons zero", "\U0001f10d"), ("1.0",), ("universal",)),
    KnownLicence("public domain", ("public domain", "public domain dedication", "no rights reserved", "cc pddc")),
    KnownLicence("public domain mark", ("public domain mark", "cc pdm", "\U0001f16e"), ("1.0",), ("universal",)),
    KnownLicence("mit", ("mit", "expat")),
    KnownLicence("mit 0", ("mit 0", "mit no attribution")),
    KnownLicence("x11", ("x11",)),
    KnownLicence("isc", ("isc",)),
    KnownLicence("zlib", ("zlib",)),
    KnownLicence("ncsa", ("ncsa",)),
    KnownLicence("postgresql", ("postgresql",)),
    KnownLicence("unlicense", ("unlicense",)),
    KnownLicence("wtfpl", ("wtfpl",), ("2.0",)),
    KnownLicence("bsd", ("bsd",)),
    KnownLicence("0bsd", ("0bsd", "bsd zero clause")),
    KnownLicence("bsd 2 clause", ("bsd 2 clause", "bsd 2", "2 clause bsd")),
    KnownLicence("bsd 3 clause", ("bsd 3 clause", "bsd 3", "3 clause bsd")),
    KnownLicence("bsd 4 clause", ("bsd 4 clause", "bsd 4", "4 clause bsd")),
    KnownLicence("apache", ("apache", "apache software"), ("1.0", "1.1", "2.0")),
    KnownLicence("gpl", ("gpl", "gnu gpl", "gnu general public"), ("1.0", "2.0", "3.0"), GNU_ENDINGS),
    KnownLicence("lgpl", ("lgpl", "gnu lgpl", "gnu lesser general public", "gnu library general public"), ("2.0", "2.1", "3.0"), GNU_ENDINGS),
    KnownLicence("agpl", ("agpl", "gnu agpl", "gnu affero general public"), ("1.0", "3.0"), GNU_ENDINGS),
    KnownLicence("fdl", ("fdl", "gfdl", "gnu fdl", "gnu free documentation"), ("1.1", "1.2", "1.3"), GNU_ENDINGS),
    KnownLicence("mpl", ("mpl", "mozilla public"), ("1.0", "1.1", "2.0")),
    KnownLicence("ofl", ("ofl", "sil ofl", "open font", "sil open font"), ("1.0", "1.1")),
    KnownLicence("eupl", ("eupl", "european union public"), ("1.0", "1.1", "1.2")),
    KnownLicence("bsl", ("boost software",), ("1.0",)),
    KnownLicence("bsl", ("bsl",), ("1.0",), needs_a_version=True),
    KnownLicence("artistic", ("artistic",), ("1.0", "2.0"), needs_a_version=True),
    KnownLicence("odbl", ("odbl", "open database"), ("1.0",)),
    KnownLicence("pddl", ("pddl",), ("1.0",)),
    KnownLicence("cddl", ("cddl",), ("1.0", "1.1")),
    KnownLicence("cecill", ("cecill",), ("1.0", "1.1", "2.0", "2.1")),
    KnownLicence("epl", ("eclipse public",), ("1.0", "2.0")),
    KnownLicence("epl", ("epl",), ("1.0", "2.0"), needs_a_version=True),
    KnownLicence("afl", ("afl",), ("1.1", "1.2", "2.0", "2.1", "3.0"), needs_a_version=True),
    KnownLicence("osl", ("osl",), ("1.0", "1.1", "2.0", "2.1", "3.0"), needs_a_version=True),
    KnownLicence("free art", ("free art",), ("1.2", "1.3")),
    KnownLicence("free art", ("lal",), ("1.2", "1.3"), needs_a_version=True),
    KnownLicence("ms pl", ("ms pl",)),
    KnownLicence("ms rl", ("ms rl",)),
)
WITH_ITS_LANGUAGE = r"(?:/(?:(?:deed|legalcode)(?:\.[a-z]{2}(?:-[a-z]{2,4})?)?)?)?"
OFFICIAL_ADDRESSES = tuple((re.compile(rf"(?:https?://)?(?:www\.)?{address}(?=$|[ ),]|\.(?: |$))", re.IGNORECASE | re.ASCII), short) for address, short in (
    (rf"creativecommons\.org/licenses/(by(?:-nc)?(?:-sa|-nd)?)/(\d\.\d){WITH_ITS_LANGUAGE}", r"cc \1 \2"),
    (rf"creativecommons\.org/publicdomain/zero/(1\.0){WITH_ITS_LANGUAGE}", r"cc0 \1"),
    (rf"creativecommons\.org/publicdomain/mark/(1\.0){WITH_ITS_LANGUAGE}", r"public domain mark \1"),
    (r"apache\.org/licenses/LICENSE-(\d\.\d)(?:\.txt|\.html)?", r"apache \1"),
    (r"gnu\.org/licenses/([al]?gpl|fdl)-(\d\.\d)(?:\.[a-z]{2})?(?:\.html|\.txt)?", r"\1 \2"),
    (r"mozilla\.org/(?:en-US/)?MPL/(\d\.\d)/?", r"mpl \1"),
    (r"opensource\.org/licenses?/([a-z0-9-]+(?:\.\d)?)/?", r"\1"),
    (r"unlicense\.org/?", "unlicense"),
    (r"openfontlicense\.org/?", "ofl"),
))
JOINS_LICENCES = re.compile(r" ?[,/] ?(?:(?:and|or) )?| (?:and|or) | ", re.IGNORECASE)
CREDIT = re.compile(r"(?P<what>[^.,]{1,60}) by (?P<maker>[^\W_]+(?: [^\W_]+)?)(?=$|[.,])", re.IGNORECASE)
ENDS_A_PART, STARTS_A_CREDIT = re.compile(r"[.,] "), re.compile(r"[.,]? ")
MAKING = frozenset({"made", "uploaded"})
QUOTES = "\"\u201c\u201d"
MOST_WORDS_OF_A_TITLE = 4
MOST_CHARACTERS_READ = 2000
MOST_CHARACTERS_NAMED = 60


def spelled(known: KnownLicence) -> re.Pattern:
    def any_of(texts: tuple[str, ...]) -> str:
        return "|".join(GAP.join(map(re.escape, text.split())) for text in sorted(texts, key=len, reverse=True))

    versions = "|".join(re.escape(version).removesuffix(r"\.0") + (r"(?:\.0)?" if version.endswith(".0") else "") for version in known.versions)
    version = rf"(?:,?{GAP}?(?:version |v)?(?P<version>{versions})\+?)" + ("" if known.needs_a_version else "?") if versions else ""
    ending = rf"(?:{GAP}(?:{any_of(known.endings)}))?" if known.endings else ""
    return re.compile(rf"(?:the )?(?:{any_of(known.spellings)})(?: {LICENCE_WORD})?{version}{ending}(?: (?:public )?{LICENCE_WORD})?(?![\w+\u2010-]|\.\d)",
                      re.IGNORECASE | re.ASCII)


SPELLED_LICENCES = tuple((known.short, spelled(known)) for known in KNOWN_LICENCES)
WORDS_OF_THE_GRAMMAR = MAKING | {"by", "and", "or", "the", "version", "licence", "license"} | {
    word for known in KNOWN_LICENCES for text in (*known.spellings, *known.endings) for word in text.split()}


@dataclass(frozen=True)
class NamedLicence:
    short: str
    version: str | None
    end: int
    address: str = ""

    def is_the_address_of(self, other: "NamedLicence") -> bool:
        return self.short == other.short and other.version in (None, self.version)


def plain_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", PRINTABLE_BUT_INVISIBLE.sub("", text)).split())


def licence_name_at(text: str, start: int) -> NamedLicence | None:
    found = ((short, pattern.match(text, start)) for short, pattern in SPELLED_LICENCES)
    named = [NamedLicence(short, match.groupdict().get("version"), match.end()) for short, match in found if match]
    return max(named, key=lambda licence: licence.end, default=None)


def licence_address_at(text: str, start: int) -> NamedLicence | None:
    for pattern, short_name in OFFICIAL_ADDRESSES:
        if match := pattern.match(text, start):
            licence = licence_name_at(match.expand(short_name), 0)
            return replace(licence, end=match.end(), address=match.group()) if licence else None
    return None


def licences_from(text: str, start: int) -> tuple[list[NamedLicence], int]:
    named, end, at, is_in_brackets = [], start, start, False
    while True:
        opens = text.startswith("(", at)
        found = licence_name_at(text, at + opens) or licence_address_at(text, at + opens)
        if found is None or opens and is_in_brackets:
            break
        named.append(found)
        end = found.end
        is_in_brackets = is_in_brackets or opens
        if is_in_brackets and text.startswith(")", end):
            is_in_brackets, end = False, end + 1
        joint = JOINS_LICENCES.match(text, end)
        if joint is None:
            break
        at = joint.end()
    return ([], start) if is_in_brackets else (named, end)


def is_a_capitalised_latin_word(word: str) -> bool:
    is_latin = all(unicodedata.name(letter, "").startswith("LATIN ") for letter in word if not letter.isdigit())
    return is_latin and word[0].isupper() and any(map(str.islower, word))


def has_words_of_the_grammar(text: str) -> bool:
    return not WORDS_OF_THE_GRAMMAR.isdisjoint(text.casefold().split())


def titles_among(names: list[str]) -> set[str]:
    plain = {plain_text(name).casefold() for name in names}
    return {title for title in plain if len(title.split()) <= MOST_WORDS_OF_A_TITLE and not has_words_of_the_grammar(title)}


def end_of_a_credit(text: str, start: int, titles: set[str]) -> int | None:
    credit = CREDIT.match(text, start)
    if credit is None or credit["what"].strip(QUOTES).casefold() not in MAKING | titles:
        return None
    maker = credit["maker"]
    is_a_maker = all(map(is_a_capitalised_latin_word, maker.split())) and not has_words_of_the_grammar(maker)
    return credit.end() if is_a_maker else None


def address_of_another_licence(named: list[NamedLicence]) -> str | None:
    names = [licence for licence in named if not licence.address]
    others = (licence.address for licence in named if names and licence.address and not any(map(licence.is_the_address_of, names)))
    return next(others, None)


def part_not_understood(text: str, names_of_the_item: list[str]) -> str | None:
    text, titles = plain_text(text), titles_among(names_of_the_item)
    if len(text) > MOST_CHARACTERS_READ:
        return text
    credit_end = end_of_a_credit(text, 0, titles)
    parting = ENDS_A_PART.match(text, credit_end) if credit_end else None
    start = parting.end() if parting else 0
    named, end = licences_from(text, start)
    if not named:
        return text[start:]
    if other := address_of_another_licence(named):
        return other
    if not start:
        parting = STARTS_A_CREDIT.match(text, end)
        end = parting and end_of_a_credit(text, parting.end(), titles) or end
    rest = text[end:]
    return None if rest in ("", ".") else rest.strip(" ,.") or rest


def named_part(part: str) -> str:
    return part if len(part) <= MOST_CHARACTERS_NAMED else f"{part[:MOST_CHARACTERS_NAMED]}..."
