import re
from urllib.parse import unquote

from process.switch_commands import SPELLED_SIGN, sign
from process.tools import wildcards

FEWEST_PLAIN_CHARACTERS = 8
_SPELLED_QUOTE = re.compile(r"\$(?=['\"])")
_JOINED = re.compile(r"['\"]\s*\+\s*['\"]")
_CONTINUED = re.compile(r"[\\`^]\r?\n")
_QUOTES = re.compile("['\"`\u2018-\u201e]")
_CMD_ESCAPE = "^"
_EXPANSION = re.compile(r"\$\([^()]*\)|\$\{\w*\}|\$\w+|\$[@*#?!$-]")
_SEPARATORS = (";|&()<>=,:", "=,:")


def folded(text):
    return text.casefold() if wildcards.folds_case() else text


def is_one_of(name, private):
    return folded(name) in set(map(folded, private))


def _spellings(command):
    signs = SPELLED_SIGN.sub(sign, command) if "$'" in command else command
    for text in dict.fromkeys([command, signs, unquote(command)]):
        plain = _QUOTES.sub("", _JOINED.sub("", _SPELLED_QUOTE.sub("", _CONTINUED.sub("", text))))
        filled = [plain, _EXPANSION.sub("", plain)]
        for written in dict.fromkeys([*filled, *(each.replace(_CMD_ESCAPE, "") for each in filled)]):
            yield from dict.fromkeys([written.replace("\\", ""), written.replace("\\", "/")])


def _names_it(private):
    names = "|".join(re.escape(folded(name)) for name in private)
    return re.compile(rf"(?:(?<![\w.-])|(?<!\S)-\w+?)(?:{names})(?![\w-])")


def _could_be_one(piece, private):
    return (wildcards.has_wildcards(piece) and wildcards.plain_characters(piece) >= FEWEST_PLAIN_CHARACTERS
            and any(wildcards.fits(name, piece) for name in private))


def _pieces(word):
    for part in dict.fromkeys(word.split("/")):
        if wildcards.has_wildcards(part):
            for separators in _SEPARATORS:
                yield from wildcards.pieces(part, separators)


def names_one(command, private, brace_choices):
    named = _names_it(private)
    for text in dict.fromkeys(_spellings(command)):
        if named.search(folded(text)):
            return True
        for word in dict.fromkeys(text.split()):
            choices = brace_choices(word) if "{" in word else [word]
            if "{" in word and any(named.search(folded(choice)) for choice in choices):
                return True
            if any(_could_be_one(piece, private) for choice in choices for piece in _pieces(choice)):
                return True
    return False
