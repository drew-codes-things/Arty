import re
from typing import NamedTuple

import own_writing

PIECE_WORDS = 5
MARK = "[kept-{number}]"
MARKED = re.compile(r"\[kept-\d+\]")
SHORT_CODE = re.compile(r"`[^`\n]+`")
SINGLE_QUOTED = re.compile(r"(?<!\w)'(?:[^'\n]|(?<=\w)'(?=\w))+'(?!\w)|(?<!\w)\u2018(?:[^\u2018\u2019\n]|(?<=\w)\u2019(?=\w))+\u2019(?!\w)")


class Marked(NamedTuple):
    text: str
    parts: dict[str, str]
    whole_lines: frozenset

    def is_kept_in(self, reworded: str) -> bool:
        return MARKED.findall(reworded) == list(self.parts) and self.whole_lines <= {line.strip() for line in reworded.splitlines()}

    def restored(self, reworded: str) -> str:
        return MARKED.sub(lambda mark: self.parts[mark[0]], reworded)


def without_marks(text: str) -> str:
    return MARKED.sub("", text)


def pieces_in(text: str) -> set[tuple]:
    words = own_writing.WORD.findall(text.casefold())
    return {tuple(words[start:start + PIECE_WORDS]) for start in range(len(words) - PIECE_WORDS + 1)}


def without_overlaps(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    apart: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if apart and start < apart[-1][1]:
            apart[-1] = (apart[-1][0], max(end, apart[-1][1]))
        else:
            apart.append((start, end))
    return apart


def spans_in_line(line: str) -> list[tuple[int, int]]:
    marked = [found.span() for pattern in (SHORT_CODE, SINGLE_QUOTED, MARKED) for found in pattern.finditer(line)]
    return without_overlaps([*marked, *own_writing.quotes_in_line(line), *own_writing.links_and_addresses_in(line)])


def quoted_and_code_in(text: str) -> list[str]:
    return [line[start:end] for line in text.splitlines() for start, end in spans_in_line(line)]


def spans_in(text: str) -> list[tuple[int, int]]:
    spans, line_start = [], 0
    for line in text.split("\n"):
        spans += [(line_start + start, line_start + end) for start, end in spans_in_line(line)]
        line_start += len(line) + 1
    return spans


def fills_its_lines(text: str, start: int, end: int) -> bool:
    return not text[text.rfind("\n", 0, start) + 1:start].strip() and not text[end:].partition("\n")[0].strip()


def marked(text: str) -> Marked:
    parts, whole_lines, written, position = {}, set(), [], 0
    for start, end in spans_in(text):
        mark = MARK.format(number=len(parts) + 1)
        parts[mark] = text[start:end]
        if fills_its_lines(text, start, end):
            whole_lines.add(mark)
        written += [text[position:start], mark]
        position = end
    return Marked("".join([*written, text[position:]]), parts, frozenset(whole_lines))
