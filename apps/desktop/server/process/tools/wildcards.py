import functools
import re
import sys
from dataclasses import dataclass

from process.tools import shell

_MARKS = "*?["
_GROUP = re.compile(r"[?*+@!]\(")
_FIRST_MARK = re.compile(r"[*?\[]|[+@!]\(")
_STAR, _ANY_ONE = "any text", "any one"
ANY_FOLDERS = "**"
_CLASS_OPENERS = ":=."
_CLOSED_CLASS = re.compile(r"\[(?::\w*:|\.[^\]]*\.)\]")
_HARD_TO_FOLLOW = re.compile(r"\[[:=.]")
_EVERYTHING_IN_CMD = "*.*"
_MOST_NESTED = 8
_MOST_UNCLOSED = 4
_MOST_LISTED = 4
_LONGEST_NAME = 255
_MOST_REMEMBERED = 4096
_FEWEST_PLAIN_FOR_A_DOT = 2
_CLASSES = {
    "alpha": str.isalpha, "digit": str.isdigit, "alnum": str.isalnum, "space": str.isspace, "word": lambda c: c.isalnum() or c == "_",
    "lower": str.islower, "upper": str.isupper, "blank": lambda c: c in " \t", "cntrl": lambda c: not c.isprintable(),
    "print": str.isprintable, "graph": lambda c: c.isprintable() and c != " ", "ascii": str.isascii,
    "punct": lambda c: c.isascii() and c.isprintable() and not c.isalnum() and c != " ",
    "xdigit": lambda c: c in "0123456789abcdefABCDEF",
}


def folds_case():
    return shell.is_macos() or shell.is_windows()


@dataclass(frozen=True)
class _Choice:
    negated: bool
    listed: frozenset
    ranges: tuple
    classes: tuple
    is_unsure: bool

    def fits(self, character):
        cases = {character, character.swapcase()} if folds_case() else {character}
        is_in = self.is_unsure or any(map(self._may_hold, cases))
        is_out = not all(map(self._surely_holds, cases))
        if shell.is_windows() and self.negated:
            return is_in or is_out
        return is_out if self.negated else is_in

    def _may_hold(self, character):
        return self._surely_holds(character) or any(
            low.casefold() <= character.casefold() <= high.casefold() for low, high in self.ranges)

    def _surely_holds(self, character):
        return (character in self.listed or any(low <= character <= high for low, high in self.ranges)
                or any(_CLASSES[name](character) for name in self.classes))

    @property
    def is_nearly_plain(self):
        return not (self.negated or self.is_unsure or self.ranges or self.classes) and len(self.listed) <= _MOST_LISTED


@dataclass(frozen=True, eq=False)
class _Group:
    mark: str
    choices: tuple

    @property
    def tokens(self):
        return [token for choice in self.choices for token in choice]


@dataclass(frozen=True, eq=False)
class _Pattern:
    tokens: tuple
    plain: int
    fewest: int
    may_start_with_a_dot: bool


_UNSURE = _Pattern(None, sys.maxsize, 0, True)
_SPECIAL = frozenset({_STAR, _ANY_ONE})


def has_wildcards(text):
    return any(mark in text for mark in _MARKS) or bool(_GROUP.search(text))


def before_wildcards(text):
    first = _FIRST_MARK.search(text)
    return text[:first.start()] if first else text


def _bracket_end(text, start):
    index = start + 2 if text[start + 1:start + 2] in ("!", "^") else start + 1
    index += text[index:index + 1] == "]"
    while index < len(text):
        if text[index] == "]":
            return index
        opener = text[index + 1:index + 2]
        closed = text.find(opener + "]", index + 2) if text[index] == "[" and opener and opener in _CLASS_OPENERS else -1
        index = closed + 2 if closed >= 0 else index + (2 if text[index] == "\\" else 1)
    return None


def _brackets(text):
    ends, index, unclosed, last = {}, 0, 0, text.rfind("]")
    while 0 <= (index := text.find("[", index)) < last:
        end = _bracket_end(text, index)
        if end is None:
            unclosed += 1
            if unclosed > _MOST_UNCLOSED:
                return None
        else:
            ends[index] = end
        index = index + 1 if end is None else end + 1
    return ends


def _choice(inside):
    negated = inside[:1] in ("!", "^")
    index, listed, ranges, classes, is_unsure = int(negated), set(), [], [], False
    while index < len(inside):
        opener = inside[index + 1:index + 2]
        closed = inside.find(opener + "]", index + 2) if inside[index] == "[" and opener and opener in _CLASS_OPENERS else -1
        if closed >= 0:
            name, index = inside[index + 2:closed], closed + 2
            if opener == ":" and name in _CLASSES:
                classes.append(name)
            elif opener == "." and len(name) == 1:
                listed.add(name)
            else:
                is_unsure = True
            is_unsure |= inside[index:index + 1] == "-" and index + 1 < len(inside)
            continue
        if inside[index] == "\\" and index + 1 < len(inside):
            index += 1
        low, high = inside[index], inside[index + 2:index + 3]
        if inside[index + 1:index + 2] != "-" or not high:
            listed.add(low)
            index += 1
            continue
        if _is_a_plain_range(low, high):
            ranges.append((low, high))
        else:
            is_unsure = True
        index += 3
    return _Choice(negated, frozenset(listed), tuple(ranges), tuple(classes), is_unsure)


def _is_a_plain_range(low, high):
    if not (low + high).isascii() or low > high:
        return False
    return any(kind(low) and kind(high) for kind in (str.isdigit, str.islower, str.isupper))


@functools.lru_cache(maxsize=_MOST_REMEMBERED)
def _read(pattern):
    tokens = _tokens(pattern)
    if tokens is None:
        return _UNSURE
    plain = _plain_among(tokens)
    fewest = sum(token not in _SPECIAL and not isinstance(token, _Group) for token in tokens)
    return _Pattern(tokens, plain, fewest, _may_start_with_a_dot(tokens, plain))


def _tokens(pattern):
    brackets = _brackets(pattern)
    if brackets is None:
        return None
    opened, tokens, choices, index, has_groups = [], [], [], 0, False
    while index < len(pattern):
        character = pattern[index]
        if _GROUP.match(pattern, index):
            if tokens[-1:] == [_STAR]:
                return _known_so_far(opened, tokens)
            opened.append((character, tokens, choices))
            tokens, choices, index, has_groups = [], [], index + 2, True
            if len(opened) > _MOST_NESTED:
                return None
            continue
        inside = pattern[index + 1:brackets[index]] if index in brackets else ""
        is_stray = has_groups and (character == "(" or (character == ")" and not opened))
        if is_stray or _HARD_TO_FOLLOW.search(_CLOSED_CLASS.sub("", inside)):
            return _known_so_far(opened, tokens)
        if opened and character in "|)":
            choices.append(tuple(tokens))
            tokens = []
            if character == ")":
                mark, before, above = opened.pop()
                tokens, choices = [*before, _STAR if mark == "!" else _Group(mark, tuple(choices))], above
        elif index in brackets:
            tokens.append(_choice(inside))
            index = brackets[index]
        elif character == "*":
            if tokens[-1:] != [_STAR]:
                tokens.append(_STAR)
        elif character == "?":
            _add_any_one(tokens)
        else:
            tokens.append(character)
        index += 1
    return _known_so_far(opened, tokens) if opened else tuple(tokens)


def _known_so_far(opened, tokens):
    return (*(opened[0][1] if opened else tokens), _STAR)


def _add_any_one(tokens):
    stars = [tokens.pop()] if tokens[-1:] == [_STAR] else []
    if tokens[-_LONGEST_NAME:] != [_ANY_ONE] * _LONGEST_NAME:
        tokens.append(_ANY_ONE)
    tokens.extend(stars)


class _Name:
    def __init__(self, name):
        self.name = name
        self.seen = {}

    def _passes(self, token, place):
        character = self.name[place]
        if isinstance(token, _Choice):
            return token.fits(character)
        return token in (_ANY_ONE, character) or (folds_case() and token.casefold() == character.casefold())

    def ends(self, tokens, starts):
        places = set(starts)
        for token in tokens:
            if not places:
                return set()
            if token == _STAR:
                places = set(range(min(places), len(self.name) + 1))
            elif isinstance(token, _Group):
                places = set().union(*(self._group_ends(token, place) for place in places))
            else:
                passed = {place + 1 for place in places if place < len(self.name) and self._passes(token, place)}
                places = passed | places if token == _ANY_ONE and shell.is_windows() else passed
        return places

    def _group_ends(self, group, start):
        key = id(group), start
        if key not in self.seen:
            found = self._once(group, start)
            waiting = list(found) if group.mark in "*+" else []
            while waiting:
                new = self._once(group, waiting.pop()) - found
                found |= new
                waiting.extend(new)
            self.seen[key] = found | {start} if group.mark in "*?" else found
        return self.seen[key]

    def _once(self, group, start):
        return set().union(*(self.ends(choice, [start]) for choice in group.choices))


def fits(name, pattern):
    if not has_wildcards(pattern):
        return name == pattern or (folds_case() and name.casefold() == pattern.casefold())
    if shell.is_windows() and pattern.endswith(_EVERYTHING_IN_CMD):
        pattern = pattern.removesuffix(_EVERYTHING_IN_CMD) + "*"
    read = _read(pattern)
    if read is _UNSURE:
        return True
    return read.fewest <= len(name) and len(name) in _Name(name).ends(read.tokens, [0])


def expands_to(name, pattern, hidden_too=False):
    if not has_wildcards(pattern):
        return fits(name, pattern)
    read = _read(pattern)
    may_show = (hidden_too or not name.startswith(".") or read.may_start_with_a_dot
                or (shell.is_windows() and read.plain >= _FEWEST_PLAIN_FOR_A_DOT))
    return may_show and fits(name, pattern)


def _may_start_with_a_dot(tokens, plain):
    for token in tokens:
        if isinstance(token, _Group) and not _names_a_dot(token):
            continue
        if _names_a_dot(token):
            return True
        return isinstance(token, _Choice) and plain >= _FEWEST_PLAIN_FOR_A_DOT
    return False


def _names_a_dot(token):
    if isinstance(token, _Group):
        return any(map(_names_a_dot, token.tokens))
    return token == "." or (isinstance(token, _Choice) and not token.negated and "." in token.listed)


def plain_characters(pattern):
    return _read(pattern).plain


def _plain_among(tokens):
    return sum(_plain_in(token) for token in tokens)


def _plain_in(token):
    if isinstance(token, str):
        return token not in _SPECIAL
    return _plain_among(token.tokens) if isinstance(token, _Group) else token.is_nearly_plain


def _reached(pattern_parts, path_parts, hidden_too=False):
    waiting = _with_folders_skipped({0}, pattern_parts)
    yield waiting, set()
    for part in path_parts:
        named = {place + 1 for place in waiting if place < len(pattern_parts) and pattern_parts[place] != ANY_FOLDERS
                 and expands_to(part, pattern_parts[place], hidden_too)}
        passed = {place for place in waiting if pattern_parts[place:place + 1] == [ANY_FOLDERS] and expands_to(part, "*", hidden_too)}
        ended = named | {len(pattern_parts) for place in passed if place == len(pattern_parts) - 1}
        waiting = _with_folders_skipped(named | passed, pattern_parts)
        yield waiting, ended


def _with_folders_skipped(places, pattern_parts):
    reached = set(places)
    for place in sorted(places):
        while pattern_parts[place:place + 1] == [ANY_FOLDERS]:
            place += 1
            reached.add(place)
    return reached


def leads_into(pattern_parts, path_parts, hidden_too=False):
    *_before, (_waiting, ended) = _reached(list(pattern_parts), path_parts, hidden_too)
    return bool(ended)


def leads_above(pattern_parts, path_parts):
    return any(len(pattern_parts) in waiting for waiting, _ended in _reached(list(pattern_parts), path_parts))


def folders_of(pattern_parts):
    return [part for part, before in zip(pattern_parts, [None, *pattern_parts]) if part != ANY_FOLDERS or before != ANY_FOLDERS]


def pieces(text, separators):
    brackets = _brackets(text) or {}
    found, start, index = [], 0, 0
    while index < len(text):
        if index in brackets:
            index = brackets[index]
        elif text[index] in separators:
            found.append(text[start:index])
            start = index + 1
        index += 1
    return [piece for piece in dict.fromkeys([text, *found, text[start:]]) if piece]
