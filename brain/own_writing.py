import re
from typing import NamedTuple

MOST_NAME_WORDS = 4
MOST_SIGNATURE_WORDS = 8
FEWEST_QUOTED_WORDS = 5
HEADER_LOOKAHEAD = 5
WROTE_LINES = 3
FEWEST_SPEAKERS = 2
FEWEST_SPEAKER_LINES = 4
QUOTE_MARK = ">"
OWNER_WORDS = frozenset({"me", "myself"})
GREETINGS = ("to whom it may concern", "good morning", "good afternoon", "good evening", "greetings", "morning", "afternoon",
             "evening", "hello", "hiya", "dear", "hey", "hi", "yo")
SIGN_OFFS = ("yours sincerely", "yours faithfully", "yours truly", "with kind regards", "with best wishes", "kindest regards",
             "kind regards", "best regards", "warm regards", "many thanks", "thank you", "thanks again", "thanks so much", "thanks",
             "best wishes", "all the best", "lots of love", "much love", "all my love", "speak soon", "see you soon", "talk soon",
             "take care", "sincerely", "regards", "cheers", "best", "love", "ta", "xx", "x")
MARKS = ",.!:;- \t"
GREETING_LINE = re.compile(rf"(?P<phrase>{'|'.join(GREETINGS)})\b(?P<who>[^,.!?:;\n]*)(?P<mark>[,.!:;-]*)(?P<rest>.*)", re.IGNORECASE)
SIGN_OFF_START = re.compile(rf"\W*(?P<phrase>{'|'.join(SIGN_OFFS)})\b", re.IGNORECASE)
FORWARDED = re.compile(r"\W*(?:begin forwarded message|(?:original|forwarded|weitergeleitete|urspr\u00fcngliche) (?:message|nachricht)"
                       r"|message transf\u00e9r\u00e9)\b", re.IGNORECASE)
WROTE = re.compile(r"\W*(?:on|le|am|el|il|op)\b.{4,240}\b(?:wrote|a \u00e9crit|schrieb|escribi\u00f3|ha scritto|schreef)\b.{0,80}:\s*",
                   re.IGNORECASE)
SOMEONE_WROTE = re.compile(r"(?:quoting\s+.{1,80}|[^.!?]{1,80}\bwrote)\s*:\s*", re.IGNORECASE)
SENDER_LINE = re.compile(r"\W*(?:from|von|de)\W*:\s*(?P<who>.+)", re.IGNORECASE)
HEADER_LINE = re.compile(r"\W*(?:from|sent|date|to|cc|bcc|subject|reply-to|von|gesendet|an|betreff|de|envoy\u00e9|\u00e0|objet)\W*:",
                         re.IGNORECASE)
SIGNATURE_START = re.compile(r"--\s*")
ADDED_BY_A_PROGRAM = re.compile(r"\W*(?:sent from my|sent from outlook|sent via|sent with|get outlook for|this email and any)\b.*",
                                re.IGNORECASE)
STAMPED = re.compile(r"\W*\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4},?\s+\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:\s?[ap]\.?m\.?)?\]?\s*(?:-\s*)?"
                     r"(?P<who>[^:\n]{1,40}):\s?(?P<said>.*)", re.IGNORECASE)
NAMED = re.compile(r"\W*(?P<who>[^\W\d_][\w.'-]*(?: [^\W\d_a-z][\w.'-]*){0,2}): (?P<said>.+)")
QUOTE_PAIRS = {"\"": "\"", "\u201c": "\u201d", "\u00ab": "\u00bb"}
QUOTE_OPENING = re.compile(f"[{''.join(QUOTE_PAIRS)}]")
WITHOUT_SPACES = re.compile(r"\S+")
LINK_START = re.compile(r"(?:https?://|www\.)(?=.)")
ADDRESS_END = re.compile(r".+\.\w+")
FENCE = "```"
WORD = re.compile(r"[^\W\d_]+(?:['\u2019-][^\W\d_]+)*")


class Letter(NamedTuple):
    body: str
    greeting: str = ""
    sign_off: str = ""


class OwnWords(NamedTuple):
    letters: list[Letter]
    left_something_out: bool

    def words(self) -> int:
        return sum(len(WORD.findall(letter.body)) for letter in self.letters)


def link_or_address_in(piece: str) -> tuple[int, int] | None:
    link, at_sign = LINK_START.search(piece), piece.find("@")
    address = ADDRESS_END.match(piece, at_sign + 1) if at_sign > 0 else None
    if address and not (link and link.start() == 0):
        return 0, address.end()
    return (link.start(), len(piece)) if link else None


def links_and_addresses_in(text: str) -> list[tuple[int, int]]:
    pieces = ((piece.start(), link_or_address_in(piece[0])) for piece in WITHOUT_SPACES.finditer(text))
    return [(start + found[0], start + found[1]) for start, found in pieces if found]


def quotes_in_line(line: str) -> list[tuple[int, int]]:
    last = {closing: line.rfind(closing) for closing in QUOTE_PAIRS.values()}
    spans, position = [], 0
    while opening := QUOTE_OPENING.search(line, position):
        closing, position = QUOTE_PAIRS[opening[0]], opening.end()
        if last[closing] >= position:
            position = line.index(closing, position) + 1
            spans.append((opening.start(), position))
    return spans


def quotes_in(text: str) -> list[tuple[int, int]]:
    spans, line_start = [], 0
    for line in text.split("\n"):
        if QUOTE_OPENING.search(line):
            spans += [(line_start + start, line_start + end) for start, end in quotes_in_line(line)]
        line_start += len(line) + 1
    return spans


def without_spans(text: str, spans: list[tuple[int, int]]) -> str:
    kept, position = [], 0
    for start, end in spans:
        kept.append(text[position:start])
        position = end
    return "".join([*kept, text[position:]])


def without_links(text: str) -> str:
    return without_spans(text, links_and_addresses_in(text))


def is_the_owner(who: str, name: str) -> bool:
    said, own = WORD.findall(who.casefold()), WORD.findall(name.casefold())
    if not said:
        return False
    return said[0] in OWNER_WORDS or bool(own) and said[0] == own[0] and (len(said) == 1 or len(own) == 1 or said[-1] == own[-1])


def speaker_of(line: str) -> re.Match | None:
    if ":" not in line:
        return None
    found = STAMPED.fullmatch(line) or NAMED.fullmatch(line)
    return None if found is None or HEADER_LINE.match(line) else found


def is_a_conversation(lines: list[str]) -> bool:
    if sum(STAMPED.fullmatch(line) is not None for line in lines) >= FEWEST_SPEAKERS:
        return True
    speakers = [found["who"].casefold() for line in lines if (found := speaker_of(line))]
    return len(set(speakers)) >= FEWEST_SPEAKERS and len(speakers) >= FEWEST_SPEAKER_LINES and len(set(speakers)) < len(speakers)


def said_by_the_owner(lines: list[str], name: str) -> list[str]:
    kept, is_own = [], False
    for line in lines:
        found = speaker_of(line)
        if found is not None:
            is_own = is_the_owner(found["who"], name)
            line = found["said"]
        if is_own:
            kept.append(line)
    return kept


def next_with_words(lines: list[str], position: int) -> str:
    return next((line.strip() for line in lines[position:] if line.strip()), "")


def quote_heading_lines(lines: list[str], position: int) -> int:
    if lines[position].rstrip().endswith(":") and SOMEONE_WROTE.fullmatch(lines[position]):
        return 1
    joined, near = "", lines[position:position + WROTE_LINES]
    if not any(line.rstrip().endswith(":") for line in near):
        return 0
    for count, line in enumerate(near, 1):
        if not line.strip():
            return 0
        joined = f"{joined} {line.strip()}".strip()
        if joined.endswith(":") and WROTE.fullmatch(joined):
            return count
    return 0


def ends_in_a_quote_heading(lines: list[str]) -> bool:
    return any(quote_heading_lines(lines[-count:], 0) == count for count in range(1, min(WROTE_LINES, len(lines)) + 1))


def starts_someone_elses_mail(lines: list[str], position: int, name: str) -> bool:
    sender = SENDER_LINE.fullmatch(lines[position]) if ":" in lines[position] else None
    if sender is None:
        return False
    others = [line for line in lines[position + 1:position + 1 + HEADER_LOOKAHEAD] if HEADER_LINE.match(line)]
    return bool(others) and not is_the_owner(without_links(sender["who"]), name)


def starts_an_older_mail(lines: list[str], position: int, name: str) -> bool:
    bare = lines[position].strip()
    return bool(FORWARDED.match(bare) or SIGNATURE_START.fullmatch(bare)) or starts_someone_elses_mail(lines, position, name)


def is_an_own_line(bare: str) -> bool:
    return not (":" in bare and HEADER_LINE.match(bare)) and not ADDED_BY_A_PROGRAM.fullmatch(bare)


def own_lines(lines: list[str], name: str = "") -> list[bool]:
    are_own, position, in_code, after_quote = [False] * len(lines), 0, False, False
    while position < len(lines):
        bare = lines[position].strip()
        if bare.startswith(FENCE):
            in_code ^= bare.count(FENCE) % 2 == 1
        elif not in_code and not bare:
            after_quote, are_own[position] = False, True
        elif not in_code and bare.startswith(QUOTE_MARK):
            after_quote = True
        elif not in_code and not after_quote:
            if starts_an_older_mail(lines, position, name):
                break
            if heading := quote_heading_lines(lines, position):
                position += heading
                if not next_with_words(lines, position).startswith(QUOTE_MARK):
                    break
                continue
            are_own[position] = is_an_own_line(bare)
        position += 1
    return are_own


def without_other_people(lines: list[str], name: str) -> list[str]:
    return [line if line.strip() else "" for line, is_own in zip(lines, own_lines(lines, name)) if is_own]


def without_quotes(text: str) -> str:
    text = without_links(text)
    return without_spans(text, [(start, end) for start, end in quotes_in(text) if len(WORD.findall(text[start:end])) >= FEWEST_QUOTED_WORDS])


def looks_like_names(who: str) -> bool:
    words = who.split()
    return len(words) <= MOST_NAME_WORDS and all(not word[:1].islower() for word in words)


def greeting_in(line: str) -> tuple[str, str] | None:
    found = GREETING_LINE.fullmatch(line.strip())
    if found is None or len(found["who"].split()) > MOST_NAME_WORDS:
        return None
    is_whole_line = not found["rest"].strip()
    if not is_whole_line and (not found["mark"] or not looks_like_names(found["who"])):
        return None
    return found["phrase"].lower(), found["rest"].strip()


def sign_off_parts(line: str) -> tuple[str, str] | None:
    found = SIGN_OFF_START.match(line)
    return (found["phrase"].lower(), line[found.end():].strip(MARKS)) if found else None


def sign_off_in(line: str, is_near_the_end: bool) -> str:
    phrase, who = sign_off_parts(line.strip()) or ("", "")
    return phrase if looks_like_names(who) or is_near_the_end and len(who.split()) == 1 else ""


def without_courtesy(line: str) -> str:
    bare = line.strip()
    if greeting_in(bare):
        return bare[len(GREETING_LINE.fullmatch(bare)["phrase"]):]
    return sign_off_parts(bare)[1] if sign_off_in(bare, False) else line


def letters_in(lines: list[str]) -> list[Letter]:
    letters, body, greeting, in_signature = [], [], "", False
    lines_with_words_left = sum(1 for line in lines if line.strip())

    def close(sign_off: str = "") -> None:
        nonlocal body, greeting
        if any(line.strip() for line in body) or greeting or sign_off:
            letters.append(Letter("\n".join(body).strip(), greeting, sign_off))
        body, greeting = [], ""

    for line in lines:
        lines_with_words_left -= bool(line.strip())
        if opening := greeting_in(line):
            close()
            greeting, rest = opening
            body, in_signature = [rest] if rest else [], False
            continue
        if in_signature and len(line.split()) <= MOST_SIGNATURE_WORDS and not line.lower().lstrip().startswith("ps"):
            continue
        in_signature = False
        if sign_off := sign_off_in(line, is_near_the_end=lines_with_words_left <= 1):
            close(sign_off)
            in_signature = True
            continue
        body.append(line)
    close()
    return letters


def own_words(text: str, name: str = "") -> OwnWords:
    lines = (text or "").replace("\r\n", "\n").replace("\u00a0", " ").splitlines()
    kept = said_by_the_owner(lines, name) if is_a_conversation(lines) else lines
    kept = without_quotes("\n".join(without_other_people(kept, name))).splitlines()
    before, after = len(WORD.findall("\n".join(lines))), len(WORD.findall("\n".join(kept)))
    return OwnWords(letters_in(kept), after < before)
