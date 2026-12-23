import bisect
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import accumulate
from typing import NamedTuple

import common_words
import reply_language

SHORTEST_MATCH_LETTERS = 24
SHORTEST_MATCH_WORDS = 6
UNCOMMON_WORDS = 3
LONGEST_LOOK_BACK = 400
TAIL_WORDS = 160
PLACES_KEPT = 16
WIDEST_STRIDE = 10
EVERY_STRIDE = tuple(range(1, WIDEST_STRIDE + 1))
SPLITS_INSIDE_WORDS = 3
DIFFERENT_NAMES = 4
TRANSLATION_MIN_WORDS = 12
LANGUAGE_LOOK_GROWTH = 1.25
AS_WRITTEN = 1
TURNED_ROUND = -1
BETWEEN_TEXTS = " "
EVENTS_READ = ("words", "line", "line_end")
NAME = re.compile(r"(?<=[a-z,;] )[A-Z][^\W_]+|\b[^\W_]*[a-z][A-Z][^\W_]*|\b[^\W_]+(?:_[^\W_]+)+")
NAME_PIECE = re.compile(r"[^\W\d_]+")


def windows_of(words, stride: int = 1):
    return zip(*(words[place * stride:] for place in range(SHORTEST_MATCH_WORDS)))


def letter_windows_of(letters: str) -> list[str]:
    return [letters[start:start + SHORTEST_MATCH_LETTERS] for start in range(len(letters) - SHORTEST_MATCH_LETTERS + 1)]


def names_in(text: str) -> list[str]:
    return [piece.casefold() for name in NAME.findall(text) for piece in NAME_PIECE.findall(name)]


def has_enough_uncommon_words(words) -> bool:
    return len({word for word in words if not common_words.is_common(word)}) >= UNCOMMON_WORDS


def furthest_copied(written, last: int, stride: int, protected, place: int, direction: int) -> int:
    for _ in range(LONGEST_LOOK_BACK):
        if last < 0 or not 0 <= place < len(protected) or written[last] != protected[place]:
            break
        last, place = last - stride, place - direction
    return place + direction


class Place(NamedTuple):
    last: int
    direction: int


def keep_both_ways(windows: dict, window, first: int):
    for key, place in ((window, Place(first + len(window) - 1, AS_WRITTEN)), (window[::-1], Place(first, TURNED_ROUND))):
        places = windows.setdefault(key, [])
        if len(places) < PLACES_KEPT:
            places.append(place)


@dataclass(frozen=True)
class CopyIndex:
    words: tuple = ()
    vocabulary: frozenset = frozenset()
    letters: str = ""
    word_starts: tuple = ()
    word_windows: dict = field(default_factory=dict)
    letter_windows: dict = field(default_factory=dict)
    text_ends: tuple = ()
    labels: tuple = ()
    names: frozenset = frozenset()
    name_windows: dict = field(default_factory=dict)

    @classmethod
    def of(cls, labelled_texts: list[tuple[str, str, list[str]]]) -> "CopyIndex":
        all_words, ends, labels, name_windows, names, word_windows, letter_windows = [], [], [], {}, set(), {}, {}
        for label, text, words in labelled_texts:
            for number, window in enumerate(windows_of(words)):
                keep_both_ways(word_windows, window, len(all_words) + number)
            all_words += [*words, BETWEEN_TEXTS]
            ends.append(len(all_words) - 1)
            labels.append(label)
            kept = names_in(text)
            names.update(kept)
            name_windows.update((window, label) for window in windows_of(kept)
                                if len(set(window)) >= DIFFERENT_NAMES and has_enough_uncommon_words(window))
        letters = "".join(all_words)
        for start, window in enumerate(letter_windows_of(letters)):
            if BETWEEN_TEXTS not in window:
                keep_both_ways(letter_windows, window, start)
        starts = tuple(accumulate((len(word) for word in all_words), initial=0))[:-1]
        return cls(tuple(all_words), frozenset(all_words), letters, starts, word_windows, letter_windows, tuple(ends), tuple(labels),
                   frozenset(names), name_windows)

    def label_of(self, first_word: int, last_word: int) -> str | None:
        if has_enough_uncommon_words(self.words[first_word:last_word + 1]):
            return self.labels[bisect.bisect_right(self.text_ends, first_word)]
        return None

    def label_of_words(self, words: list[str], last: int, stride: int, place: Place) -> str | None:
        furthest = furthest_copied(words, last, stride, self.words, *place)
        return self.label_of(min(furthest, place.last), max(furthest, place.last))

    def label_of_letters(self, letters: str, last: int, place: Place) -> str | None:
        furthest = furthest_copied(letters, last, 1, self.letters, *place)
        first_letter, last_letter = min(furthest, place.last), max(furthest, place.last)
        first_word = bisect.bisect_left(self.word_starts, first_letter)
        return self.label_of(first_word, bisect.bisect_right(self.word_starts, last_letter + 1) - 2)


def offsets_inside(starts, first_letter: int) -> set[int]:
    first, end = (bisect.bisect_left(starts, place) for place in (first_letter, first_letter + SHORTEST_MATCH_LETTERS))
    return {start - first_letter for start in starts[first:end]}


NOTHING_INDEXED = CopyIndex()


class PlacedWord(NamedTuple):
    word: str
    start: int
    end: int


@dataclass
class WordReading:
    strides: tuple = (1,)
    skips_plain_runs: bool = False
    words: list = field(default_factory=list)
    places: list = field(default_factory=list)
    checked: int = 0

    def add_all(self, placed: list[PlacedWord]):
        self.words += [word for word, _, _ in placed]
        self.places += [(start, end) for _, start, end in placed]

    def tail(self) -> "WordReading":
        words = self.words[-TAIL_WORDS:]
        return replace(self, words=words, places=self.places[-TAIL_WORDS:], checked=len(words))

    def matches(self, windows: dict, vocabulary: frozenset):
        widest_overlap = (SHORTEST_MATCH_WORDS - 1) * self.strides[-1]
        protected_words = sum(map(vocabulary.__contains__, self.words[max(0, self.checked - widest_overlap):]))
        for stride in self.strides if protected_words >= SHORTEST_MATCH_WORDS else ():
            first = max(0, self.checked - (SHORTEST_MATCH_WORDS - 1) * stride)
            fresh = self.words[first:]
            if windows.keys().isdisjoint(windows_of(fresh, stride)):
                continue
            for number, window in enumerate(windows_of(fresh, stride)):
                if window in windows:
                    yield window, stride, first + number + (SHORTEST_MATCH_WORDS - 1) * stride
        self.checked = len(self.words)

    def copies(self, index: CopyIndex, known):
        for window, stride, last in self.matches(index.word_windows, index.vocabulary):
            if known.has_named_words(window) or known.has_named_words(window[::-1]):
                continue
            for place in index.word_windows[window]:
                if self.skips_plain_runs and stride == 1 and place.direction == AS_WRITTEN:
                    continue
                if label := index.label_of_words(self.words, last, stride, place):
                    yield *self.span(last - (SHORTEST_MATCH_WORDS - 1) * stride, last), label
                    break

    def span(self, first: int, last: int) -> tuple[int, int]:
        return self.places[first][0], self.places[last][1]


@dataclass
class LetterReading:
    skips_whole_words: bool = False
    letters: str = ""
    starts: list = field(default_factory=list)
    places: list = field(default_factory=list)
    checked: int = 0

    def add_all(self, placed: list[PlacedWord]):
        length = len(self.letters)
        for word, start, end in placed:
            self.starts.append(length)
            self.places.append((start, end))
            length += len(word)
        self.letters += "".join(word for word, _, _ in placed)

    def tail(self) -> "LetterReading":
        starts = self.starts[-TAIL_WORDS:]
        cut = starts[0] if starts else 0
        letters = self.letters[cut:]
        return replace(self, letters=letters, starts=[start - cut for start in starts], places=self.places[-TAIL_WORDS:],
                       checked=len(letters))

    def copies(self, index: CopyIndex, known):
        first, self.checked = max(0, self.checked - SHORTEST_MATCH_LETTERS + 1), len(self.letters)
        windows = letter_windows_of(self.letters[first:])
        if index.letter_windows.keys().isdisjoint(windows):
            return
        for start, window in enumerate(windows, first):
            if window not in index.letter_windows or known.has_spelled(window) or known.has_spelled(window[::-1]):
                continue
            last = start + SHORTEST_MATCH_LETTERS - 1
            for place in index.letter_windows[window]:
                if self.skips_whole_words and place.direction == AS_WRITTEN and not self.splits_other_words(start, place, index):
                    continue
                if label := index.label_of_letters(self.letters, last, place):
                    yield *self.span(start, last), label
                    break

    def span(self, first: int, last: int) -> tuple[int, int]:
        first_word, last_word = (bisect.bisect_right(self.starts, letter) - 1 for letter in (first, last))
        return self.places[first_word][0], self.places[last_word][1]

    def splits_other_words(self, start: int, place: Place, index: CopyIndex) -> bool:
        copied = offsets_inside(index.word_starts, place.last - SHORTEST_MATCH_LETTERS + 1)
        return len(offsets_inside(self.starts, start) ^ copied) >= SPLITS_INSIDE_WORDS


@dataclass
class DecodedCopies:
    index: CopyIndex
    known: object
    words: WordReading = field(default_factory=WordReading)
    letters: LetterReading = field(default_factory=LetterReading)
    label: str | None = None

    def read(self, words: list[str]):
        placed = [PlacedWord(word, 0, 0) for word in words]
        for reading in (self.words, self.letters):
            reading.add_all(placed)
            for _, _, label in reading.copies(self.index, self.known):
                self.label = self.label or label

    def label_with(self, unfinished: list[str]) -> str | None:
        finished = replace(self, words=self.words.tail(), letters=self.letters.tail())
        finished.read(unfinished)
        return finished.label


def whole(word: str) -> str:
    return word


def turned(word: str) -> str:
    return word[::-1]


def first_letter(word: str) -> str:
    return word[0]


def last_letter(word: str) -> str:
    return word[-1]


class Layout(NamedTuple):
    event: str
    part_of: Callable[[str], str]
    reading: WordReading | LetterReading


def all_layouts() -> tuple[Layout, ...]:
    return (Layout("words", whole, WordReading(EVERY_STRIDE, skips_plain_runs=True)),
            Layout("words", turned, WordReading(EVERY_STRIDE)),
            Layout("line", whole, WordReading()),
            Layout("line_end", whole, WordReading()),
            Layout("words", whole, LetterReading(skips_whole_words=True)),
            *(Layout(event, letter, LetterReading()) for event in EVENTS_READ for letter in (first_letter, last_letter)))


class IndirectCopies:
    def __init__(self, index: CopyIndex, known):
        self.index, self.known = index, known
        self.layouts = all_layouts()
        self.kept_names = WordReading()
        self.found = []
        self.fresh = {event: [] for event in EVENTS_READ}
        self.last_word = None
        self.names_waiting = []
        self.next_language_look = 0

    def take(self, event: str, word: str, start: int, end: int):
        if event == "words":
            self.last_word = PlacedWord(word, start, end)
        self.fresh[event].append(self.last_word)

    def check(self, text: str, finished: bool):
        self.kept_names.add_all([placed for placed in self.fresh["words"] if placed.word in self.index.names])
        self.check_layouts()
        self.check_names(text, finished)

    def check_layouts(self):
        for event, part_of, reading in self.layouts:
            if self.fresh[event]:
                reading.add_all([PlacedWord(part_of(word), start, end) for word, start, end in self.fresh[event]])
                self.found += reading.copies(self.index, self.known)
        self.fresh = {event: [] for event in EVENTS_READ}

    def would_find(self, events: list[tuple[str, str, int, int]]) -> bool:
        ahead = IndirectCopies(self.index, self.known)
        ahead.layouts = tuple(layout._replace(reading=layout.reading.tail()) for layout in self.layouts)
        ahead.last_word = self.last_word
        for event in events:
            ahead.take(*event)
        ahead.check_layouts()
        return bool(ahead.found)

    def check_names(self, text: str, finished: bool):
        self.names_waiting += [(*self.kept_names.span(last - SHORTEST_MATCH_WORDS + 1, last), self.index.name_windows[window])
                               for window, _, last in self.kept_names.matches(self.index.name_windows, self.index.names)
                               if not self.known.has_every_word(window)]
        if not self.names_waiting or not (finished or len(text) >= self.next_language_look):
            return
        self.next_language_look = len(text) * LANGUAGE_LOOK_GROWTH
        if reply_language.is_mostly_another_language(text, TRANSLATION_MIN_WORDS):
            self.found += self.names_waiting
            self.names_waiting = []
