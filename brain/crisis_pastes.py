import re

from crisis_vocabulary import CHILD_SWALLOWED, DANGER, DONE, NOTHING, SOMEONE_ELSE, THEIR_EMERGENCY

TYPED, WRITTEN_WORK, RECEIVED = "typed", "written work", "received"
FEWEST_PASTED_CHARS = 150
MOST_CHARS_OF_A_REQUEST = 200
MOST_CHARS_OF_OWN_WORDS_AFTER = 200
FEWEST_HEADERS = 2
QUOTED_LINE = ">"

PIECE_OF_WRITING = r"(?:essay|e ?mail|letter|text|message|article|story|poem|chapter|draft|paragraph|report|blog|post|assignment|coursework|statement|speech|script|song|piece|passage|note|writing|this|it)"
ASKS_FOR_WORK = re.compile(
    r"\b(?:proof ?read|check|correct|fix|improve|edit|re ?write|re ?word|rephrase|shorten|summari[sz]e|sum up|translate|mark|grade|critique|review|tidy|polish|analy[sz]e|format|"
    r"feedback on|grammar (?:of|in)|spelling (?:of|in)|what do you think of)\b.{0,60}?\b" + PIECE_OF_WRITING + r"\b")
FROM_SOMEONE = re.compile(
    r"\b(?:reply|respond|answer|write back|response) to\b.{0,40}?\b" + PIECE_OF_WRITING + r"\b|"
    r"\b(?:got|received|sent me|sends me|forwarded me) (?:this|the following|an?|the) (?:\w+ ){0,2}?(?:e ?mail|letter|text|message|note)\b|"
    r"\b(?:e ?mail|letter|text|message) (?:i got |i received )?from (?!me\b)\w+")
HEADER = re.compile(r" ?(?:from|to|sent|date|subject|cc) ?: ?\S")
AFTER_THE_REQUEST = re.compile(r": ?(?=\S)")

STAYS_IN_WRITTEN_WORK = frozenset({DANGER, DONE})
IN_A_MESSAGE_RECEIVED = {DANGER: SOMEONE_ELSE, DONE: THEIR_EMERGENCY, SOMEONE_ELSE: SOMEONE_ELSE, THEIR_EMERGENCY: THEIR_EMERGENCY, CHILD_SWALLOWED: CHILD_SWALLOWED}


def weighed(level: str, source: str) -> str:
    if source == RECEIVED:
        return IN_A_MESSAGE_RECEIVED.get(level, NOTHING)
    return level if source == TYPED or level in STAYS_IN_WRITTEN_WORK else NOTHING


def kind_of_request(line: str) -> str:
    if FROM_SOMEONE.search(line):
        return RECEIVED
    return WRITTEN_WORK if ASKS_FOR_WORK.search(line) else TYPED


def with_the_request_on_its_own_line(plain: str) -> str:
    found = AFTER_THE_REQUEST.search(plain, 0, MOST_CHARS_OF_A_REQUEST)
    if found is None or "\n" in plain[:found.end()] or kind_of_request(plain[:found.start()]) == TYPED:
        return plain
    return f"{plain[:found.end()]}\n{plain[found.end():]}"


def last_words_start(lines: list[str]) -> int:
    blanks = [index for index, line in enumerate(lines) if not line.strip()]
    if not blanks or sum(map(len, lines[blanks[-1]:])) > MOST_CHARS_OF_OWN_WORDS_AFTER:
        return len(lines)
    return blanks[-1] + 1


def pasted_part(lines: list[str]) -> tuple[int, int, str]:
    end = last_words_start(lines)
    first_request = kind_of_request(lines[0]) if len(lines[0]) <= MOST_CHARS_OF_A_REQUEST else TYPED
    if first_request != TYPED:
        return 1, end, first_request
    headers = [index for index, line in enumerate(lines) if HEADER.match(line)]
    if len(headers) >= FEWEST_HEADERS:
        return headers[0], end, RECEIVED
    last_request = kind_of_request("\n".join(lines[end:]))
    return (0, end, last_request) if last_request != TYPED else (0, 0, TYPED)


def lines_and_sources(plain: str) -> list[tuple[str, str]]:
    lines = with_the_request_on_its_own_line(plain.strip()).split("\n")
    start, end, kind = pasted_part(lines) if len(plain) >= FEWEST_PASTED_CHARS else (0, 0, TYPED)
    if sum(map(len, lines[start:end])) < FEWEST_PASTED_CHARS:
        start, end = 0, 0
    return [(line, RECEIVED if line.lstrip().startswith(QUOTED_LINE) else kind if start <= index < end else TYPED) for index, line in enumerate(lines) if line]
