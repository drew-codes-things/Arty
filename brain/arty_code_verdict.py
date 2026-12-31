import re
from collections.abc import Iterator
from itertools import islice

MOST_REPORT_CHARS, MOST_LINE_CHARS, MOST_VERDICTS = 100_000, 2000, 5000
CUT_MARK, TOO_MANY = "\n...\n", "..."
OUTCOME, ALONE, TOLD_BELOW = "outcome", "alone", "told below"
SEPARATORS = frozenset(":|=\u2013\u2014\uff1a\u2192\u21d2>")
MARKS = " \t*_#>|:=\u2013\u2014-\uff1a\u2192\u21d2"
SIGNS, SIGNS_BEFORE_A_NOTE, WORD_ENDS = r"(?:[^\w\n]+|_+)*+", r"(?:[^\w\n(]+|_+)*+", r"(?![^\W_])"
LABEL = rf"(?i:(?:(?:the|final|overall){WORD_ENDS}{SIGNS})*(?P<name>outcome|status|result|verdict)){WORD_ENDS}"
BESIDE_THE_LABEL = r"(?:(?:\([^()\n]{1,60}\)|is)(?=[ \t*_]*[-:=|>\u2013\u2014\uff1a\u2192\u21d2]))?"
WORD_ALONE = r"(?:NOT DONE|DONE|PARTIAL|BLOCKED|UNVERIFIED)(?![^\S\n]*\w|['\u2019-]\w)"
A_LABEL, A_WORD_ALONE = re.compile(LABEL), re.compile(WORD_ALONE)
A_CLEAR_DOUBT = re.compile(rf"(?<![^\W_])(?:NOT DONE|PARTIAL|BLOCKED|UNVERIFIED){WORD_ENDS}")
A_VERDICT = re.compile(rf"{SIGNS}(?:\d+[.)]{SIGNS})?(?:{LABEL}(?P<before>{SIGNS_BEFORE_A_NOTE}){BESIDE_THE_LABEL}(?P<gap>{SIGNS})(?P<rest>[^\n]*)|(?P<alone>{WORD_ALONE}[^\n]*))")
A_TABLE = re.compile(r"(?P<head>[^\n|]*\|[^\n]*)\n[ \t>|:]*-[ \t>|:-]*$", re.MULTILINE)
ROWS = re.compile(r"(?:\n[^\n|]*\|[^\n]*)*+")
TELLING_WORD = re.compile(r"outcome|status|result|verdict|DONE|PARTIAL|BLOCKED|UNVERIFIED", re.IGNORECASE)
TO_THE_NEXT_WORD = re.compile(r"[\W_]*")
STARTS_DONE = re.compile(rf"[\W_]*(?:done|completed?|finished|success|succeeded|passed|ok){WORD_ENDS}", re.IGNORECASE)
REMARK = re.compile(r"(?<![^\W_])(?:not|no\s+longer|but|except|partial|partially|partly|blocked|failed|failing|untested|unverified|incomplete|unfinished"
                    rf"|todo|missing|[a-z]{{1,12}}n['\u2019]t){WORD_ENDS}", re.IGNORECASE)


def shortened(report: str) -> str:
    half = MOST_REPORT_CHARS // 2
    return report if len(report) <= MOST_REPORT_CHARS else report[:half] + CUT_MARK + report[-half:]


def is_simply_done(value: str) -> bool:
    return bool(STARTS_DONE.match(value)) and not REMARK.search(value)


def plain(text: str) -> str:
    return " ".join(text[:MOST_LINE_CHARS].split()).replace("**", "").replace("`", "").strip(MARKS)


def cells_in(row: str) -> list[str]:
    return [plain(cell) for cell in row[:MOST_LINE_CHARS].strip().removeprefix("|").removesuffix("|").split("|")]


def columns_in(table: re.Match | None) -> dict[int, str]:
    cells = cells_in(table["head"]) if table else []
    return {at: label["name"].casefold() for at, (cell, beside) in enumerate(zip(cells, [*cells[1:], ""]))
            if (label := A_LABEL.fullmatch(cell)) and (at or not is_simply_done(beside) and not REMARK.search(beside))}


def has_a_label(line: re.Match | None) -> bool:
    if not line or line["alone"]:
        return False
    gap, rest = line["before"] + line["gap"], line["rest"]
    return not rest or not SEPARATORS.isdisjoint(gap) or "-" in gap and " " in gap or bool(A_WORD_ALONE.match(rest))


def labelled_verdict(text: str, line: re.Match) -> tuple[str, str, str]:
    value = plain(line["before"] + line["gap"] + line["rest"])
    word = TO_THE_NEXT_WORD.match(text, line.end()).end()
    if not value and word < len(text):
        below = text.rfind("\n", 0, word) + 1
        if columns_in(A_TABLE.match(text, below)) or has_a_label(A_VERDICT.match(text, below)):
            return TOLD_BELOW, "", ""
        value = plain(text[below:below + MOST_LINE_CHARS].partition("\n")[0])
    return line["name"].casefold(), value, value or plain(line[0])


def verdicts_in(text: str) -> Iterator[tuple[str, str, str]]:
    at = 0
    while found := TELLING_WORD.search(text, at):
        start = text.rfind("\n", at, found.start()) + 1 or at
        table, line = A_TABLE.match(text, start), A_VERDICT.match(text, start)
        at = text.find("\n", found.end()) + 1 or len(text)
        if columns := columns_in(table):
            rows = ROWS.match(text, table.end())
            at = rows.end()
            for cells in map(cells_in, rows[0].split("\n")[1:]):
                yield from ((name, "".join(cells[column:column + 1]), " | ".join(filter(None, cells))) for column, name in columns.items())
        elif has_a_label(line):
            yield labelled_verdict(text, line)
        elif line and line["alone"]:
            yield ALONE, line["alone"], plain(line["alone"])


def line_in_doubt(report: str) -> str:
    report = report.replace("\r\n", "\n").replace("\r", "\n")
    doubts: dict[str, str] = {}
    for count, (name, value, line) in enumerate(islice(verdicts_in(report), MOST_VERDICTS + 1)):
        if count == MOST_VERDICTS:
            return TOO_MANY
        kind = ALONE if name != OUTCOME and A_CLEAR_DOUBT.search(value) else name
        doubts[kind] = doubts.get(kind) or ("" if is_simply_done(value) else line)
    others = (doubt for name, doubt in doubts.items() if name not in (OUTCOME, ALONE) and doubt)
    return (doubts[OUTCOME] if OUTCOME in doubts else next(others, "")) or doubts.get(ALONE, "")
