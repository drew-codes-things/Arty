import re
import unicodedata

_WORD = r"""(?:"[^"]*"|'[^']*'|\\\ |[^ "'|&;<>\\])+"""
_TOKEN = re.compile(
    rf""" +|(?P<join>\|\||&&|[|;])|(?P<redirect>(?<=\ )2>(?:/dev/null|&1)(?=[ |;&]|$))"""
    rf"""|\[\ -[def]\ (?P<tested>{_WORD})\ \](?=\ *(?:[|;&]|$))|(?P<word>{_WORD})""")
_OPTION = re.compile(r"--?[A-Za-z][A-Za-z-]*=(?=[\"'])")
_PART = re.compile(r"""(?:"[^"]*"|'[^']*'|[^/"'])+""")
_BARE = re.compile(r"(?:[A-Za-z0-9._:=,+@%^-]|\\ |(?<=[A-Za-z0-9^~])~)*")
_BARE_PATTERN = re.compile(r"[A-Za-z0-9._:=,+@%*?-]*")
_IN_QUOTES = r"\- !#&()*+,./0-9:;<=>?@A-Z_a-z{|}~"
_QUOTED = re.compile(rf"""\"[{_IN_QUOTES}%\[\]^']*\"|'[{_IN_QUOTES}%\[\]^$]*'""")
_WINDOWS_BARE = re.compile(r"[A-Za-z0-9._:=,+@-]*|HEAD~[0-9]+")
_WINDOWS_BARE_PATTERN = re.compile(r"[A-Za-z0-9._:=,+@*?-]*")
_WINDOWS_QUOTED = re.compile(rf"""\"[{_IN_QUOTES}']*\"|'[{_IN_QUOTES}]*'""")
_WITH_QUOTES = re.compile(r"""([\"'])(.*?)\1""")
_LONE_BACKSLASH = re.compile(r"(?<![\\/])\\(?![\\/\"'])")
_NET_CALL = "::"
_PRINTS_WORDS, _TEST = "echo", "["
_HARMLESS_NAMES = frozenset({"$HOME", "$PATH", "$USER", "$SHELL"})
_PATTERN_SIGNS = frozenset("*?")
_SIGNS_BESIDE_A_PATTERN = frozenset("*?[](){}")
_HOME_ALONE, _HOME = "~", "~/"
_LETTERS = frozenset({"Lu", "Ll", "Lo"})
_JOINED_LETTERS = range(0x1100, 0x1200)


def _is_an_ordinary_letter(character):
    return (unicodedata.category(character) in _LETTERS and unicodedata.normalize("NFKC", character) == character
            and ord(character) not in _JOINED_LETTERS)


def _with_plain_letters(line):
    return "".join("a" if not character.isascii() and _is_an_ordinary_letter(character) else character for character in line)


def _is_plain_word(word, is_windows):
    bare, pattern, quoted = ((_WINDOWS_BARE, _WINDOWS_BARE_PATTERN, _WINDOWS_QUOTED) if is_windows
                             else (_BARE, _BARE_PATTERN, _QUOTED))
    option = _OPTION.match(word)
    word = word[option.end():] if option else word.removeprefix(_HOME)
    if word == _HOME_ALONE:
        return not option
    has_quotes_with_signs = has_pattern = False
    for part in _PART.findall(word):
        if quoted.fullmatch(part):
            if has_pattern:
                return False
            has_quotes_with_signs |= not _SIGNS_BESIDE_A_PATTERN.isdisjoint(part)
        elif not _PATTERN_SIGNS.isdisjoint(part) and pattern.fullmatch(part):
            has_pattern = True
        elif not bare.fullmatch(part):
            return False
    return not (has_pattern and has_quotes_with_signs)


def _unquoted(word):
    return _WITH_QUOTES.sub(lambda quoted: quoted[2], word).replace("\\ ", " ")


def _is_a_plain_test(tested, is_windows):
    return not is_windows and _PATTERN_SIGNS.isdisjoint(tested) and _is_plain_word(tested, is_windows)


def steps(line, is_windows):
    plain = _with_plain_letters(_LONE_BACKSLASH.sub("/", line) if is_windows else line)
    joins = [token for token in _TOKEN.finditer(plain) if token["join"]]
    starts, ends = [0, *(join.end() for join in joins)], [*(join.start() for join in joins), len(line)]
    return list(zip([None, *(join["join"] for join in joins)], starts, ends))


def words(line, is_windows=False):
    if is_windows:
        if _NET_CALL in line:
            return None
        line = _LONE_BACKSLASH.sub("/", line)
    masked, found, index, program = _with_plain_letters(line), [], 0, None
    while index < len(masked):
        token = _TOKEN.match(masked, index)
        if not token:
            return None
        if token["tested"]:
            if program or not _is_a_plain_test(token["tested"], is_windows):
                return None
            program = _TEST
            found.append(_unquoted(line[slice(*token.span("tested"))]))
        elif token["word"]:
            is_harmless_name = token["word"] in _HARMLESS_NAMES and program == _PRINTS_WORDS and not is_windows
            if not is_harmless_name and not _is_plain_word(token["word"], is_windows):
                return None
            program = program or token["word"]
            found.append(_unquoted(line[index:token.end()]))
        elif token["join"] or token["redirect"]:
            if not program or (is_windows and token["redirect"] == "2>/dev/null"):
                return None
            program = None if token["join"] else program
        index = token.end()
    return found if program else None
