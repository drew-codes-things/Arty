import csv
import functools
import logging
import re
from dataclasses import dataclass, replace

import calendar_feed
import media
from archive import message_text

log = logging.getLogger("brain")

MINUTES_IN_HOUR = 60
MINUTES_IN_DAY = 24 * MINUTES_IN_HOUR
HOURS_ON_A_CLOCK_FACE = 12
MOST_TITLE_CHARS = 60
MOST_FILE_BYTES = 200_000
MOST_ROWS_PER_TABLE = 400
MOST_TABLES = 12
CACHED_CHATS = 32
TEXT_FILE_ENDINGS = (".csv", ".tsv", ".txt")
TEXT_FILE_TYPES = ("text/csv", "text/plain", "text/tab-separated-values")
UNNAMED_TABLE = "table {number}"

ARRIVES, DEPARTS, DURATION, DESTINATION, ORIGIN, SERVICE = "arrives", "departs", "duration", "destination", "origin", "service"
PLACE_KINDS = (ORIGIN, DESTINATION)
COLUMN_WORDS = (
    (ARRIVES, re.compile(r"\barr(?:ive|ives|ival|ivals|s)?\b\.?|\bgets? in\b", re.I)),
    (DEPARTS, re.compile(r"\bdep(?:art|arts|arture|artures|s)?\b\.?|\bleaves?\b", re.I)),
    (DURATION, re.compile(r"\bduration\b|\bjourney\b|\bmins?\b|\bminutes\b|\btakes\b|\btravel time\b", re.I)),
    (DESTINATION, re.compile(r"^\s*to\s*$|\bdestination\b|\bdest\b|\bgoing to\b|\btowards\b", re.I)),
    (ORIGIN, re.compile(r"^\s*from\s*$|\borigin\b|\bstation\b|\bstops?\b", re.I)),
    (SERVICE, re.compile(r"\btrain\b|\bservice\b|\bheadcode\b|\broute\b|^\s*(?:id|no\.?|number|bus)\s*$", re.I)),
)
ROUTE_COLUMN = re.compile(r"\broute\b", re.I)
MARKDOWN_RULE = re.compile(r"^\s*\|?\s*:?-{2,}")
SPACED_CELLS = re.compile(r"\S\s{2,}\S")
WIDE_GAP = re.compile(r"\s{2,}")
CELL_CLOCK = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*(?:([ap])\.?m\.?)?\s*$", re.I)
CELL_FOUR_DIGITS = re.compile(r"^\s*([01]\d|2[0-3])([0-5]\d)\s*$")
CLOCK_DURATION = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")
WORDED_DURATION = re.compile(r"^\s*(?:(\d{1,2})\s*h(?:ours?|rs?)?\s*)?(?:(\d{1,3})\s*m(?:in(?:ute)?s?)?)?\s*$", re.I)
PLAIN_MINUTES = re.compile(r"^\s*(\d{1,3})\s*$")
PLACE = r"[A-Z][\w'.&-]*(?:\s+[A-Z][\w'.&-]*)*"
TITLE_ROUTE = re.compile(rf"(?:(?P<origin>{PLACE})\s+)?(?:to|->|→)\s+(?P<destination>{PLACE})")
GENERIC_TITLE_WORDS = re.compile(r"^(?:trains?|buses|bus|services?|timetables?|departures|coaches|trams?|ferries|the)$", re.I)
SENTENCE_LIKE = re.compile(r"[.?!]\s*$|\b(?:me|my|i|i'm|you|please|can|could|which)\b", re.I)
WEEKDAYS = "weekdays"
SATURDAY = "Saturday"
SUNDAY = "Sunday"
DAY_WORDS = (
    (WEEKDAYS, re.compile(r"\b(?:mon(?:day)?s?\s*(?:-|to|\u2013)\s*fri(?:day)?s?|week\s*days?|mondays?|tuesdays?|"
                          r"wednesdays?|thursdays?|fridays?)\b", re.I)),
    (SATURDAY, re.compile(r"\bsat(?:urday)?s?\b", re.I)),
    (SUNDAY, re.compile(r"\bsun(?:day)?s?\b", re.I)),
)
CHANGE_WORDS = re.compile(r"\b(?:changes?|changed|delays?|delayed|cancel\w*|alterations?|amended|disruptions?|extra|"
                          r"added|additional|today only)\b", re.I)
LATE_WORD = re.compile(r"\blate\b", re.I)
TITLE_CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


@dataclass(frozen=True)
class Header:
    separator: str
    kinds: tuple
    width: int
    names_a_route: bool

    def kind_positions(self) -> dict[str, int]:
        return dict(self.kinds)


@dataclass(frozen=True)
class Row:
    table: str
    table_index: int
    service: str
    origin: str
    destination: str
    departs: int
    arrives: int
    duration: int | None
    derived: bool
    day: str = ""


@dataclass(frozen=True)
class Table:
    title: str
    index: int
    message_index: int
    written: tuple | None
    rows: tuple
    day: str = ""
    worded_as_change: bool = False


@dataclass(frozen=True)
class Change:
    old: Row
    new: Row | None
    newer: Table


@dataclass(frozen=True)
class Source:
    message_index: int
    text: str
    name: str


def clock(minutes: int) -> str:
    minutes %= MINUTES_IN_DAY
    return f"{minutes // MINUTES_IN_HOUR:02d}:{minutes % MINUTES_IN_HOUR:02d}"


def from_hour_and_minute(hour: int, minute: int, half: str = "") -> int | None:
    if minute >= MINUTES_IN_HOUR:
        return None
    if half:
        if not 1 <= hour <= HOURS_ON_A_CLOCK_FACE:
            return None
        hour = hour % HOURS_ON_A_CLOCK_FACE + (HOURS_ON_A_CLOCK_FACE if half.lower() == "p" else 0)
    if hour >= 24:
        return None
    return hour * MINUTES_IN_HOUR + minute


def cell_time(cell: str) -> int | None:
    if found := CELL_CLOCK.match(cell):
        return from_hour_and_minute(int(found.group(1)), int(found.group(2)), found.group(3) or "")
    if found := CELL_FOUR_DIGITS.match(cell):
        return from_hour_and_minute(int(found.group(1)), int(found.group(2)))
    return None


def cell_duration(cell: str) -> int | None:
    if found := CLOCK_DURATION.match(cell):
        return int(found.group(1)) * MINUTES_IN_HOUR + int(found.group(2))
    if found := PLAIN_MINUTES.match(cell):
        return int(found.group(1))
    found = WORDED_DURATION.match(cell)
    if not found or not any(found.groups()):
        return None
    return int(found.group(1) or 0) * MINUTES_IN_HOUR + int(found.group(2) or 0)


def separator_of(line: str) -> str:
    for separator in ("|", "\t", ","):
        if separator in line:
            return separator
    return "  " if SPACED_CELLS.search(line) else " "


def cells_of(line: str, separator: str) -> list[str]:
    if separator == "|":
        return [cell.strip() for cell in line.strip().strip("|").split("|")]
    if separator in ("\t", ","):
        return [cell.strip() for cell in next(csv.reader([line], delimiter=separator), [])]
    if separator == "  ":
        return WIDE_GAP.split(line.strip())
    return line.split()


def column_kinds(cells: list[str]) -> dict[str, int]:
    kinds: dict[str, int] = {}
    for position, cell in enumerate(cells):
        kind = next((kind for kind, words in COLUMN_WORDS if words.search(cell)), None)
        if kind and kind not in kinds:
            kinds[kind] = position
    return kinds


def header_of(line: str) -> Header | None:
    separator = separator_of(line)
    cells = cells_of(line, separator)
    kinds = column_kinds(cells)
    if len(cells) < 2 or DEPARTS not in kinds or not ({ARRIVES, DURATION} & kinds.keys()):
        return None
    return Header(separator, tuple(kinds.items()), len(cells), any(ROUTE_COLUMN.search(cell) for cell in cells))


def is_timetable(header: Header, title_route: tuple[str, str]) -> bool:
    kinds = header.kind_positions()
    return any(kind in kinds for kind in PLACE_KINDS) or header.names_a_route or bool(title_route[1])


def day_written(text: str) -> tuple | None:
    if found := calendar_feed.ISO_DATE.search(text):
        return int(found.group(1)), int(found.group(2)), int(found.group(3))
    if found := calendar_feed.DAY_MONTH.search(text):
        return int(found.group(3) or 0), calendar_feed.MONTHS[found.group(2).lower()], int(found.group(1))
    if found := calendar_feed.MONTH_DAY.search(text):
        return int(found.group(3) or 0), calendar_feed.MONTHS[found.group(1).lower()], int(found.group(2))
    return None


def written_of(text: str) -> tuple | None:
    day = day_written(text)
    at = TITLE_CLOCK.search(text)
    minutes = int(at.group(1)) * MINUTES_IN_HOUR + int(at.group(2)) if at else None
    if day is None and minutes is None:
        return None
    return day, minutes


def route_of(title: str) -> tuple[str, str]:
    found = TITLE_ROUTE.search(title)
    if not found:
        return "", ""
    origin = found.group("origin") or ""
    return ("" if GENERIC_TITLE_WORDS.match(origin) else origin.strip()), found.group("destination").strip()


def cell(cells: list[str], kinds: dict[str, int], kind: str) -> str:
    position = kinds.get(kind)
    return cells[position].strip() if position is not None and position < len(cells) else ""


def day_of(text: str) -> str:
    return next((day for day, words in DAY_WORDS if words.search(text)), "")


def row_of(cells: list[str], kinds: dict[str, int], table: str, table_index: int, route: tuple[str, str],
           day: str = "") -> Row | None:
    departs = cell_time(cell(cells, kinds, DEPARTS))
    arrives = cell_time(cell(cells, kinds, ARRIVES))
    duration = cell_duration(cell(cells, kinds, DURATION)) if DURATION in kinds else None
    if departs is None:
        return None
    derived = arrives is None and duration is not None
    if derived:
        arrives = departs + duration
    if arrives is None:
        return None
    if arrives < departs:
        arrives += MINUTES_IN_DAY
    return Row(table=table, table_index=table_index, service=cell(cells, kinds, SERVICE),
               origin=cell(cells, kinds, ORIGIN) or route[0], destination=cell(cells, kinds, DESTINATION) or route[1],
               departs=departs, arrives=arrives, duration=duration, derived=derived, day=day)


def is_a_title(line: str) -> bool:
    text = line.strip()
    return 0 < len(text) <= MOST_TITLE_CHARS and (text.endswith(":") or not SENTENCE_LIKE.search(text))


def title_from(lines: list[tuple[int, str]], source_name: str, number: int) -> tuple[str, int | None]:
    found = next(((index, line.strip().rstrip(":").strip()) for index, line in reversed(lines) if is_a_title(line)), None)
    if found:
        index, title = found
        return title, index
    return source_name or UNNAMED_TABLE.format(number=number), None


def rows_after(lines: list[str], start: int, header: Header) -> tuple[list[list[str]], int]:
    found, index = [], start
    while index < len(lines):
        line = lines[index]
        if MARKDOWN_RULE.match(line):
            index += 1
            continue
        cells = cells_of(line, header.separator) if line.strip() else []
        if len(cells) != header.width:
            break
        found.append(cells)
        index += 1
    return found, index


def scanned(text: str, source_name: str = "", first_index: int = 0, message_index: int = 0) -> tuple[list[Table], set[int]]:
    lines = text.splitlines()
    tables, before, used, index = [], [], set(), 0
    while index < len(lines):
        header = header_of(lines[index])
        number = first_index + len(tables)
        title, title_line = title_from(before, source_name, number + 1) if header else ("", None)
        route = route_of(title)
        if header is None or not is_timetable(header, route):
            before.append((index, lines[index]))
            index += 1
            continue
        start = index
        cells_list, index = rows_after(lines, index + 1, header)
        day = day_of(f"{title} {source_name}")
        rows = tuple(row for cells in cells_list[:MOST_ROWS_PER_TABLE]
                     if (row := row_of(cells, header.kind_positions(), title, number, route, day)) is not None)
        before = []
        if rows:
            tables.append(Table(title=title, index=number, message_index=message_index,
                                written=written_of(f"{title} {source_name}"), rows=rows, day=day))
            used |= set(range(start, index)) | ({title_line} if title_line is not None else set())
    return worded(tables, text, used), used


def is_a_change_title(title: str) -> bool:
    return bool(CHANGE_WORDS.search(title) or LATE_WORD.search(title))


def worded(tables: list[Table], text: str, used: set[int]) -> list[Table]:
    words_around = "\n".join(line for index, line in enumerate(text.splitlines()) if index not in used)
    around_says_change = bool(CHANGE_WORDS.search(words_around))
    return [replace(table, worded_as_change=around_says_change or is_a_change_title(table.title)) for table in tables]


def tables_in(text: str, source_name: str = "", first_index: int = 0, message_index: int = 0) -> list[Table]:
    return scanned(text, source_name, first_index, message_index)[0]


def without_tables(text: str) -> str:
    _, used = scanned(text)
    return "\n".join(line for index, line in enumerate(text.splitlines()) if index not in used)


def is_text_file(meta: dict) -> bool:
    name = str(meta.get("name") or "").lower()
    return name.endswith(TEXT_FILE_ENDINGS) or str(meta.get("mime") or "") in TEXT_FILE_TYPES


def attached_text(part: dict) -> tuple[str, str] | None:
    if not isinstance(part, dict) or part.get("type") != "file":
        return None
    meta = media.get(str((part.get("file") or {}).get("file_id", "")))
    if not meta or not meta.get("path") or not is_text_file(meta):
        return None
    try:
        with open(meta["path"], "rb") as handle:
            text = handle.read(MOST_FILE_BYTES).decode("utf-8", errors="replace")
    except OSError as error:
        log.warning("couldn't read the attached table %s: %s", meta.get("id"), error)
        return None
    return text, str(meta.get("name") or "").rsplit(".", 1)[0]


def sources_in(message_index: int, message: dict) -> list[Source]:
    content = message.get("content")
    attached = [attached_text(part) for part in content] if isinstance(content, list) else []
    return [Source(message_index, message_text(message), ""),
            *(Source(message_index, text, name) for text, name in filter(None, attached))]


def sources_of(messages: list[dict]) -> tuple[Source, ...]:
    users = [message for message in messages if isinstance(message, dict) and message.get("role") == "user"]
    return tuple(source for message_index, message in enumerate(users) for source in sources_in(message_index, message))


@functools.lru_cache(maxsize=CACHED_CHATS)
def tables_from(sources: tuple[Source, ...]) -> tuple[Table, ...]:
    tables: list[Table] = []
    for source in sources:
        if len(tables) >= MOST_TABLES:
            break
        tables.extend(tables_in(source.text, source.name, len(tables), source.message_index))
    return tuple(tables[:MOST_TABLES])


def tables_in_messages(messages: list[dict]) -> list[Table]:
    return list(tables_from(sources_of(messages)))


def place_key(place: str) -> str:
    return " ".join(place.casefold().split())


def same_place(first: str, second: str) -> bool:
    return bool(first) and place_key(first) == place_key(second)


def written_order(written: tuple) -> tuple:
    day, minutes = written
    return (day[1:] if day else (0, 0)), (minutes if minutes is not None else -1)


def explicitly_newer(first: Table, second: Table) -> bool | None:
    if first.written and second.written and written_order(first.written) != written_order(second.written):
        return written_order(first.written) > written_order(second.written)
    if first.message_index != second.message_index:
        return first.message_index > second.message_index
    return None


def newer_than(first: Table, second: Table) -> bool:
    order = explicitly_newer(first, second)
    return order if order is not None else first.index > second.index


def same_route(first: Row, second: Row) -> bool:
    return same_place(first.destination, second.destination) and \
        (not first.origin or not second.origin or same_place(first.origin, second.origin))


@dataclass(frozen=True)
class RowIndex:
    numbered: dict
    unnumbered: dict
    by_departure: dict

    def covers_the_route_of(self, row: Row) -> bool:
        origins = self.unnumbered.get(place_key(row.destination))
        if not row.destination or origins is None:
            return False
        return not row.origin or "" in origins or place_key(row.origin) in origins


def row_index(table: Table) -> RowIndex:
    numbered: dict[tuple, list[Row]] = {}
    unnumbered: dict[str, set[str]] = {}
    by_departure: dict[tuple, Row] = {}
    for row in table.rows:
        destination = place_key(row.destination)
        if row.service:
            numbered.setdefault((row.service.casefold(), destination), []).append(row)
            continue
        unnumbered.setdefault(destination, set()).add(place_key(row.origin))
        by_departure.setdefault((destination, row.departs), row)
    return RowIndex(numbered, unnumbered, by_departure)


def numbered_match(row: Row, index: RowIndex) -> Row | None:
    if not row.service:
        return None
    candidates = index.numbered.get((row.service.casefold(), place_key(row.destination)), [])
    return next((other for other in candidates if same_route(other, row)), None)


def same_row(one: Row, other: Row) -> bool:
    return one.table_index == other.table_index and one.service == other.service and same_route(one, other) and \
        one.departs % MINUTES_IN_DAY == other.departs % MINUTES_IN_DAY and \
        one.arrives % MINUTES_IN_DAY == other.arrives % MINUTES_IN_DAY


def change_from(row: Row, older: Table, newer: Table, indexes: dict) -> Change | None:
    if older.index == newer.index or older.day != newer.day or not newer_than(newer, older):
        return None
    index = indexes[newer.index]
    if (match := numbered_match(row, index)) is not None:
        return Change(old=row, new=match, newer=newer)
    if not explicitly_newer(newer, older) or not index.covers_the_route_of(row):
        return None
    if not newer.worded_as_change:
        return Change(old=row, new=None, newer=newer)
    match = index.by_departure.get((place_key(row.destination), row.departs))
    return Change(old=row, new=match, newer=newer) if match is not None and same_route(match, row) else None


def current_rows(tables: list[Table]) -> tuple[list[Row], list[Change]]:
    indexes = {table.index: row_index(table) for table in tables}
    changes: dict[Row, Change] = {}
    for older in tables:
        for row in older.rows:
            for newer in tables:
                change = change_from(row, older, newer, indexes)
                if change is not None and (row not in changes or newer_than(newer, changes[row].newer)):
                    changes[row] = change
    kept = [row for table in tables for row in table.rows if row not in changes]
    return kept, list(changes.values())


def is_partial_update(newer: Table, older: Table) -> bool:
    return newer.worded_as_change and older.index != newer.index and older.day == newer.day and \
        bool(explicitly_newer(newer, older))


def unmatched_updates(tables: list[Table], changes: list[Change]) -> list[Row]:
    matched = {change.new for change in changes if change.new is not None}
    found = []
    for newer in tables:
        partly_updated = [older for older in tables if is_partial_update(newer, older)]
        for new in newer.rows:
            if new.service or new in matched:
                continue
            if any(same_route(new, row) for older in partly_updated for row in older.rows):
                found.append(new)
    return found
