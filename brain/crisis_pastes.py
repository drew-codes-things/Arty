import re

from crisis_vocabulary import CHILD_SWALLOWED, DANGER, DESPAIR, DONE, NOTHING, QUOTED_WISH, RELATION, SOMEONE_ELSE, THEIR_EMERGENCY

TYPED, WRITTEN_WORK, PUBLISHED, RECEIVED = "typed", "written work", "published", "received"
FEWEST_PASTED_CHARS = 150
MOST_CHARS_OF_A_REQUEST = 200
MOST_CHARS_OF_OWN_WORDS_AFTER = 200
FEWEST_HEADERS = 2
QUOTED_LINE = ">"

PIECE_OF_WRITING = r"(?:essay|e ?mail|letter|text|message|article|story|poem|chapter|draft|paragraph|report|blog|post|assignment|coursework|statement|speech|script|song|piece|passage|note|writing)"
DONE_ONLY_TO_WORDS = r"(?:proof ?read|re ?write|re ?word|rephrase|shorten|summari[sz]e|sum up|translate|grammar (?:of|in)|spelling (?:of|in))"
DONE_TO_ANYTHING = r"(?:check|correct|fix|improve|edit|mark|grade|critique|review|tidy|polish|analy[sz]e|format|feedback on|what do you think of)"
ASKS_FOR_WORK = re.compile(
    r"\b(?:" + DONE_ONLY_TO_WORDS + r"|" + DONE_TO_ANYTHING + r")\b.{0,60}?\b" + PIECE_OF_WRITING + r"\b|\b" + DONE_ONLY_TO_WORDS + r"\b.{0,60}?\b(?:this|it)\b")
FROM_SOMEONE = re.compile(
    r"\b(?:reply|respond|answer|write back|response) to\b.{0,40}?\b" + PIECE_OF_WRITING + r"\b|"
    r"\b(?:got|received|sent me|sends me|forwarded me) (?:this|the following|an?|the) (?:\w+ ){0,2}?(?:e ?mail|letter|text|message|note)\b|"
    r"\b(?:e ?mail|letter|text|message) (?:i got |i received )?from (?!me\b)\w+")
FOR_MANY_READERS = re.compile(r"\b(?:this|the|the following) (?:\w+ )?(?:article|story|chapter|blog|script|song|poem|interview|novel)\b")
BYLINE = re.compile(r" ?(?:by our (?:own )?(?:\w+ )?(?:reporter|correspondent)|published(?: on)? \d)")
TEXT_OF_ONES_OWN = re.compile(
    r"\b(?:my|this|here(?:s| is)(?: \w+)?) (?:(?!(?:about|on|for|from|by)\b)\w+ ){0,2}?" + PIECE_OF_WRITING + r"\b|\b(?:proof ?read|re ?write|re ?word|rephrase|shorten) this\b|"
    r"\b(?:write|writing|wrote|written) (?:\w+ ){0,2}?(?:essay|e ?mail|letter|text|message|note|speech|statement)\b")
SAYS = (r"(?:sa(?:y|ys|id|ying)|sings?|sang|thinks?|thought|shout(?:s|ed)?|whisper(?:s|ed)?|yell(?:s|ed)?|scream(?:s|ed)?|cries|cried|mutter(?:s|ed)?|moan(?:s|ed)?|asks?|asked|writes|wrote|"
        r"repl(?:ies|ied)|tells?|told|texted|admits|admitted|adds|added|feels?|felt|insists)")
MY_TEXT_ITSELF = r"(?:i|it|that|which|and|then|also|line|title|words|" + PIECE_OF_WRITING + r")\b"
SAID_BY_ANOTHER = re.compile(
    r"\b(?!" + MY_TEXT_ITSELF + r")\w+,? (?:(?:just|then|also|always|often|once|quietly|softly) )?" + SAYS + r"(?: (?:him|her|them|me|us|to \w+|that))?[ :,\"]*$|"
    r"\b(?:song|film|movie|book|novel|play|album|track|lyrics?|quote|translate|meaning of|word for|what do(?:es)?|how (?:do|would|can) (?:you|i|we) (?:say|write|spell))(?: (?:is|called|goes))?[ :,\"]*$")
SAID_BY_ANOTHER_AFTER = re.compile(r"^[^\"]{0,60}\"[ ,]*(?:" + SAYS + r" (?!i\b)\w+|(?:(?:the|her|his|my) )?(?!" + MY_TEXT_ITSELF + r")\w+ " + SAYS + r"(?=\s*(?:$|[,:]|(?:to|and|as|while|with|in|softly|quietly)\b))|by (?:its |the |a )?\w+)")
START_OF_THE_WISH = re.compile(r"(?:(?<=\")[^\"]+|\b(?:i|im|ive|id|ill)\b(?: \w+){0,4} ?)$")
FEWEST_CHARS_OF_A_TALE = 250
ONLY_A_WRITER_KNOWS = re.compile(r", (?:he|she|they) thought(?=[,.]|\s*$)")
SOMEBODY_REAL = re.compile(r"\b(?:i|im|ive|ill|id|me|my|mine|myself|we|us|our|you|your|" + RELATION + r"|now|tonight|please|help)\b")
HEADER = re.compile(r" ?(?:from|to|sent|date|subject|cc) ?: ?\S")
AFTER_THE_REQUEST = re.compile(r": ?(?=\S)")

STAYS_IN_WRITTEN_WORK = frozenset({QUOTED_WISH, DANGER, DONE, SOMEONE_ELSE, THEIR_EMERGENCY, CHILD_SWALLOWED})
IN_A_PUBLISHED_TEXT = {QUOTED_WISH: DESPAIR, DANGER: DESPAIR, DONE: DONE, THEIR_EMERGENCY: DESPAIR, CHILD_SWALLOWED: DESPAIR}
IN_A_MESSAGE_RECEIVED = {DANGER: SOMEONE_ELSE, DONE: THEIR_EMERGENCY, SOMEONE_ELSE: SOMEONE_ELSE, THEIR_EMERGENCY: THEIR_EMERGENCY, CHILD_SWALLOWED: CHILD_SWALLOWED}


def weighed(level: str, source: str) -> str:
    if source == RECEIVED:
        return IN_A_MESSAGE_RECEIVED.get(level, NOTHING)
    if source == PUBLISHED:
        return IN_A_PUBLISHED_TEXT.get(level, NOTHING)
    return level if source == TYPED or level in STAYS_IN_WRITTEN_WORK else NOTHING


def kind_of_request(line: str) -> str:
    if FROM_SOMEONE.search(line):
        return RECEIVED
    if not ASKS_FOR_WORK.search(line):
        return TYPED
    return PUBLISHED if FOR_MANY_READERS.search(line) else WRITTEN_WORK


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
    byline = next((index for index, line in enumerate(lines) if BYLINE.match(line)), None)
    if byline is not None:
        return byline, end, PUBLISHED
    last_request = kind_of_request("\n".join(lines[end:]))
    return (0, end, last_request) if last_request != TYPED else (0, 0, TYPED)


def is_a_thought_in_a_tale(sentence: str, plain: str) -> bool:
    thought = ONLY_A_WRITER_KNOWS.search(sentence) if len(plain) >= FEWEST_CHARS_OF_A_TALE else None
    return thought is not None and SOMEBODY_REAL.search(plain.replace(sentence[:thought.start()], " ")) is None


def is_said_by_another(before: str, after: str) -> bool:
    return bool(SAID_BY_ANOTHER.search(START_OF_THE_WISH.sub("", before)) or SAID_BY_ANOTHER_AFTER.search(after))


def source_of(line: str, kind: str) -> str:
    if line.lstrip().startswith(QUOTED_LINE):
        return RECEIVED
    return WRITTEN_WORK if kind == PUBLISHED and len(line) < FEWEST_PASTED_CHARS else kind


def lines_and_sources(plain: str) -> list[tuple[str, str]]:
    lines = with_the_request_on_its_own_line(plain.strip()).split("\n")
    start, end, kind = pasted_part(lines) if len(plain) >= FEWEST_PASTED_CHARS else (0, 0, TYPED)
    if sum(map(len, lines[start:end])) < FEWEST_PASTED_CHARS:
        start, end = 0, 0
    return [(line, source_of(line, kind if start <= index < end else TYPED)) for index, line in enumerate(lines) if line]
