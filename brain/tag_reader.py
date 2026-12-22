import re
from collections.abc import Callable
from typing import NamedTuple

TYPES = ("emotion", "gesture", "outfit")
EMOTIONS = ("neutral", "happy", "laughing", "sad", "worried", "surprised", "curious", "thinking", "proud", "shy", "annoyed",
            "calm")
GESTURES = ("wave", "nod", "shake", "tilt", "bounce")
NAMES = {"emotion": EMOTIONS, "gesture": GESTURES}
OUTFIT_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
DEFAULT_STRENGTH = 0.6
DEFAULT_SECONDS = 5
MIN_SECONDS = 0.5
MAX_SECONDS = 15
MAX_TAG_CHARS = 120

OPENER = "[["
LONGEST_KEYWORD = 9
SHORTEST_MISSPELLING = 4
MAX_NESTING = 8
FENCE_LENGTH = 3
READ_AT_ONCE_CHARS = 1024
SPACES = (" ", "\t")
WORD = re.compile(r"[ \t]*([A-Za-z]*)")
OPENING = re.compile(r"\[\[[ \t]*([A-Za-z]*)([ \t]*[:=\uff1a]?[ \t]*)")
SEPARATOR = re.compile(r"[ \t]*[:=\uff1a]?[ \t]*")
MARK = re.compile(r"[:=\uff1a]")
FIRST_TOKEN = re.compile(r"[^\s,\[\]]+")
BETWEEN_TOKENS = re.compile(r"[\s,]+")
STRENGTH = re.compile(r"0?\.[0-9]+|0|1(?:\.0+)?")
SECONDS = re.compile(r"([0-9]+(?:\.[0-9]+)?)[sS]")
LEADING_SETTINGS = re.compile(r"(?:[ \t,]+(?:[0-9]+(?:\.[0-9]+)?[sS]|0?\.[0-9]+|0|1(?:\.0+)?)(?![A-Za-z0-9_.]))*")
HALF_A_SETTING = re.compile(r"[ \t,]*[0-9.]*")
CODE_MARKS = re.compile(r"[`~]+|\n|[^`~\n]+")


class Tag(NamedTuple):
    start: int
    length: int
    cue: dict | None


class BodyEnd(NamedTuple):
    how: str
    at: int = 0
    length: int = 0


WAIT, TEXT = "wait", "text"
CLOSED, HALF_CLOSED, UNFINISHED = "closed", "half closed", "unfinished"


class CodeTracker:
    def __init__(self):
        self.fence_mark = ""
        self.fence_length = 0
        self.on_opening_line = False
        self.inline = 0
        self.mark = ""
        self.run = 0
        self.line_is_blank = True
        self.starts_line = False

    def read(self, text: str) -> None:
        for found in CODE_MARKS.finditer(text):
            part = found.group()
            if part[0] in "`~":
                for mark in part:
                    self.read_mark(mark)
                continue
            self.settle()
            if part == "\n":
                self.inline = 0
                self.on_opening_line = False
                self.line_is_blank = True
            elif part.strip(" \t"):
                self.line_is_blank = False

    def is_in_code(self) -> bool:
        self.settle()
        return bool(self.fence_mark) or self.inline > 0

    def read_mark(self, mark: str) -> None:
        if mark != self.mark:
            self.settle()
        if self.run == 0:
            self.starts_line = self.line_is_blank
        self.mark = mark
        self.run += 1
        self.line_is_blank = False

    def settle(self) -> None:
        length, self.run = self.run, 0
        if length == 0:
            return
        if self.fence_mark:
            self.read_inside_a_fence(length)
        elif self.inline:
            self.inline = 0 if self.mark == "`" and length == self.inline else self.inline
        elif length >= FENCE_LENGTH and self.starts_line:
            self.fence_mark, self.fence_length, self.on_opening_line = self.mark, length, True
        elif self.mark == "`":
            self.inline = length

    def read_inside_a_fence(self, length: int) -> None:
        if self.mark != self.fence_mark:
            return
        closes_the_block = self.starts_line and length >= self.fence_length
        closes_on_its_own_line = self.on_opening_line and self.mark == "`" and length == self.fence_length
        if closes_the_block or closes_on_its_own_line:
            self.fence_mark = ""


def is_one_slip_apart(first: str, second: str) -> bool:
    start = 0
    while start < len(first) and first[start] == second[start:start + 1]:
        start += 1
    if first[start + 1:] == second[start + 1:] or first[start:] == second[start + 1:] or first[start + 1:] == second[start:]:
        return True
    is_swapped = first[start:start + 1] == second[start + 1:start + 2] and first[start + 1:start + 2] == second[start:start + 1]
    return is_swapped and first[start + 2:] == second[start + 2:]


def closest_name(word: str, names: tuple[str, ...]) -> str | None:
    wanted = word.lower()
    if wanted in names:
        return wanted
    if len(wanted) < SHORTEST_MISSPELLING:
        return None
    return next((name for name in names if name[0] == wanted[0] and is_one_slip_apart(wanted, name)), None)


def is_known_value(keyword: str, value: str) -> bool:
    if keyword == "outfit":
        return bool(OUTFIT_ID.fullmatch(value))
    return closest_name(value, NAMES[keyword]) is not None


def is_setting(token: str) -> bool:
    return bool(STRENGTH.fullmatch(token) or SECONDS.fullmatch(token))


def tokens_of(body: str) -> list[str]:
    return [token for token in BETWEEN_TOKENS.split(body) if token]


def plain_number(value: float) -> int | float:
    return int(value) if value == int(value) else value


def emotion_cue(name: str, settings: list[str]) -> dict:
    strength = next((float(token) for token in settings if STRENGTH.fullmatch(token)), DEFAULT_STRENGTH)
    seconds = next((float(found.group(1)) for token in settings if (found := SECONDS.fullmatch(token))), DEFAULT_SECONDS)
    return {"type": "emotion", "name": name, "strength": plain_number(strength),
            "seconds": plain_number(min(MAX_SECONDS, max(MIN_SECONDS, seconds)))}


def cue_from(keyword: str, body: str) -> dict | None:
    value, *settings = tokens_of(body.lower()) or [""]
    if keyword == "outfit":
        return {"type": keyword, "id": value} if OUTFIT_ID.fullmatch(value) and not settings else None
    if value not in NAMES[keyword]:
        return None
    return emotion_cue(value, settings) if keyword == "emotion" else {"type": keyword, "name": value}


def find_body_end(text: str, start: int, ended: bool) -> BodyEnd:
    depth, nested, index = 1, False, start
    while index < len(text):
        character = text[index]
        if character == "\n":
            return BodyEnd(UNFINISHED, index)
        if character not in "[]":
            index += 1
            continue
        if index + 1 == len(text) and not ended:
            return BodyEnd(WAIT)
        doubled = text[index + 1:index + 2] == character
        if character == "[":
            if not doubled:
                return BodyEnd(UNFINISHED, index)
            depth, nested, index = depth + 1, True, index + 2
            continue
        if not doubled and nested:
            index += 1
            continue
        if not doubled:
            return BodyEnd(HALF_CLOSED, index, index + 1)
        depth, index = depth - 1, index + 2
        if depth == 0:
            return BodyEnd(CLOSED, index - 2, index)
    return BodyEnd(UNFINISHED, len(text)) if ended else BodyEnd(WAIT)


def unfinished_length(keyword: str, text: str, body_at: int, end_at: int, spaced: bool) -> int:
    body = text[body_at:end_at]
    found = FIRST_TOKEN.match(body)
    value = found.group() if found else ""
    is_last_word = end_at == len(text) and len(value) == len(body.rstrip())
    belongs_to_the_tag = not spaced or is_last_word or (keyword != "outfit" and is_known_value(keyword, value))
    if not belongs_to_the_tag:
        return body_at
    return body_at + len(value) + len(LEADING_SETTINGS.match(body[len(value):]).group())


def is_start_of_a_keyword(word: str) -> bool:
    return any(name.startswith(word.lower()) for name in TYPES) or closest_name(word, TYPES) is not None


def may_still_open_a_tag(head: str) -> bool:
    if head == "[":
        return True
    found = OPENING.fullmatch(head)
    if found is None:
        return False
    word, separator = found.groups()
    return closest_name(word, TYPES) is not None if separator else is_start_of_a_keyword(word)


def judge_inner(buffer: str, over: bool, cut_off: bool, depth: int) -> Tag | str:
    text = buffer[:MAX_TAG_CHARS]
    more_to_come = not over and len(buffer) < MAX_TAG_CHARS
    if more_to_come and text.endswith("[") and may_still_open_a_tag(text[:-1]):
        return WAIT
    at = text.find(OPENER, 1)
    if at < 0 or depth >= MAX_NESTING or not may_still_open_a_tag(text[:at]):
        return TEXT
    inner = judge(buffer[at:], over, cut_off, depth + 1)
    if isinstance(inner, str):
        return inner
    start = inner.start + at
    return TEXT if start + inner.length > MAX_TAG_CHARS else inner._replace(start=start)


def is_cut_off_by_the_end(end: BodyEnd, text: str, body_at: int) -> bool:
    if end.how == HALF_CLOSED:
        return end.length == len(text)
    return end.how == UNFINISHED and end.at == len(text) and "[" not in text[body_at:]


def judge(buffer: str, over: bool, cut_off: bool = False, depth: int = 0) -> Tag | str:
    text = buffer[:MAX_TAG_CHARS]
    fills_a_tag = len(buffer) >= MAX_TAG_CHARS
    ended = over or fills_a_tag
    if len(text) == 1:
        return TEXT if ended else WAIT
    if text[1] != "[":
        return TEXT
    inner = judge_inner(buffer, over, cut_off, depth)
    if inner != TEXT:
        return inner
    if over and cut_off and not fills_a_tag and may_still_open_a_tag(text):
        return Tag(0, len(text), None)
    head = WORD.match(text, len(OPENER))
    word, word_end = head.group(1), head.end()
    if len(word) > LONGEST_KEYWORD:
        return TEXT
    if word_end == len(text):
        return TEXT if ended else WAIT
    keyword = closest_name(word, TYPES)
    separator = SEPARATOR.match(text, word_end).group()
    if not keyword or not separator:
        return TEXT
    body_at = word_end + len(separator)
    if body_at == len(text) and not ended:
        return WAIT
    end = find_body_end(text, body_at, ended)
    if end.how == WAIT:
        return WAIT
    stops_at_the_end = over and not fills_a_tag and is_cut_off_by_the_end(end, text, body_at)
    if stops_at_the_end and not cut_off:
        return TEXT
    return judged_tag(text, keyword, word, separator, body_at, end, stops_at_the_end)


def judged_tag(text: str, keyword: str, word: str, separator: str, body_at: int, end: BodyEnd, stops_at_the_end: bool) -> Tag | str:
    has_mark = bool(MARK.search(separator))
    body = text[body_at:end.at]
    value, *settings = tokens_of(body) or [""]
    only_settings = all(is_setting(token) for token in settings)
    if not has_mark and not (keyword != "outfit" and is_known_value(keyword, value) and only_settings):
        return TEXT
    if end.how == CLOSED:
        is_well_formed = has_mark and word.lower() == keyword and "[" not in body
        return Tag(0, end.length, cue_from(keyword, body) if is_well_formed else None)
    if end.how == HALF_CLOSED and only_settings:
        return Tag(0, end.length, None)
    length = unfinished_length(keyword, text, body_at, end.at, separator.endswith(SPACES))
    if stops_at_the_end and HALF_A_SETTING.fullmatch(text, length):
        length = len(text)
    return Tag(0, length, None)


class TagReader:
    def __init__(self, allows: Callable[[dict], bool] = lambda cue: True):
        self.allows = allows
        self.code = CodeTracker()
        self.buffer = ""
        self.last = ""
        self.may_drop_space = False
        self.may_drop_line = False

    def read(self, piece: str) -> list:
        parts: list = []
        for start in range(0, len(piece), READ_AT_ONCE_CHARS):
            self.buffer += piece[start:start + READ_AT_ONCE_CHARS]
            self.drain(parts)
        return joined(parts)

    def finish(self, cut_off: bool = False) -> list:
        parts: list = []
        self.drain(parts, over=True, cut_off=cut_off)
        return joined(parts)

    def drain(self, parts: list, over: bool = False, cut_off: bool = False) -> None:
        while self.buffer:
            if self.dropped_the_gap_after_a_tag():
                continue
            opening = self.buffer.find("[")
            if opening != 0:
                self.emit(parts, len(self.buffer) if opening < 0 else opening)
                continue
            verdict = TEXT if self.code.is_in_code() else judge(self.buffer, over, cut_off)
            if verdict == WAIT:
                return
            if verdict == TEXT:
                self.emit(parts, 1)
                continue
            self.take_out(parts, verdict)

    def take_out(self, parts: list, tag: Tag) -> None:
        if tag.cue and self.allows(tag.cue):
            parts.append(tag.cue)
        self.buffer = self.buffer[:tag.start] + self.buffer[tag.start + tag.length:]
        if tag.start:
            return
        self.may_drop_line = self.last in ("", "\n")
        self.may_drop_space = self.may_drop_line or self.last in SPACES

    def dropped_the_gap_after_a_tag(self) -> bool:
        following = self.buffer[0]
        if self.may_drop_space and following in SPACES:
            self.may_drop_space = False
        elif self.may_drop_line and following == "\n":
            self.may_drop_line = self.may_drop_space = False
        else:
            return False
        self.buffer = self.buffer[1:]
        return True

    def emit(self, parts: list, count: int) -> None:
        text, self.buffer = self.buffer[:count], self.buffer[count:]
        parts.append(text)
        self.code.read(text)
        self.last = text[-1]
        self.may_drop_line = self.may_drop_space = False


def joined(parts: list) -> list:
    whole: list = []
    texts: list[str] = []
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
            continue
        if texts:
            whole.append("".join(texts))
            texts = []
        whole.append(part)
    return [*whole, "".join(texts)] if texts else whole
