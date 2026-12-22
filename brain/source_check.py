import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

import page_problems
import turn_limits
from reply_rules import TOOL_FAILED, never_ran

log = logging.getLogger("brain.sources")

PAGE_TOOLS = ("fetch__fetch", "workspace__browser_open")
RESULT_ROLES = ("tool", "function")
NO_PAGE_REASON = "no readable page came back"
NOT_OPENED_REASON = "it was not opened"

READ_PAGE = re.compile(r"^\s*Contents of (\S+?):\s*\n")
UNREAD_PAGE = re.compile(r"^\W*Couldn't read (https?://\S+?):\s*([^\n]*)", re.IGNORECASE)
BROWSER_PAGE_TEXT = "Page text:"
DOCS_PAGE = re.compile(r"\[read from (\S+) just now \([^\]]*\]\n(.*?)(?=\n\n\[[^\]\n]*\]\n|\Z)", re.DOTALL)
FETCH_NOTE = re.compile(r"\n*<error>[^<]*</error>")
LINK = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
FENCED_CODE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)

NUMBER = r"\d{1,3}(?:\.\d{1,3}){0,2}"
DOTTED = r"\d{1,3}(?:\.\d{1,3}){1,2}"
UNITS = (r"%|°|degrees?|deg|c|f|litres?|liters?|l|ml|cl|kg|g|grams?|lbs?|pounds?|stone|oz|inch(?:es)?|in|ft|feet|foot|"
         r"miles?|mi|km|kms|m|metres?|meters?|cm|mm|mph|kph|am|pm|hours?|hrs?|mins?|minutes?|seconds?|secs?|years?|days?|"
         r"weeks?|months?|times|x|mb|gb|tb|kb|ghz|mhz|k|million|billion|bn|percent|per cent|points?|goals?|stars?|"
         r"o'clock|o\u2019clock")
NOT_A_UNIT = r"(?![\d.]*\d)(?!\s?(?:" + UNITS + r")(?![a-z]))"
CLOCK_RANGE = re.compile(r"(?:[01]?\d|2[0-3])\.[0-5]\d\s?[-\u2013]\s?(?:[01]?\d|2[0-3])\.[0-5]\d\b")
WORDED_VERSION = re.compile(r"\b(?:version|ver\.?|release|v)\s?(" + NUMBER + r")" + NOT_A_UNIT
                            + r"|\b(?:build|update|firmware)\s(" + DOTTED + r")" + NOT_A_UNIT, re.IGNORECASE)
NAMED_VERSION = re.compile(r"\b([A-Za-z][\w+#-]*)\s(" + DOTTED + r")" + NOT_A_UNIT)
BARE_VERSION = re.compile(r"\b(?:in|on|for|with|since|from|of)\s+v?(" + DOTTED + r")" + NOT_A_UNIT, re.IGNORECASE)
URL_VERSION = re.compile(r"/v?(" + DOTTED + r")(?=/|$|[.-](?!\d))")
KNOWN_PLATFORMS = {"ios", "ipados", "macos", "android", "windows", "linux", "python", "java", "kotlin", "node", "chrome",
                   "firefox"}
NOT_PRODUCT_NAMES = {"is", "was", "at", "of", "to", "from", "by", "and", "or", "the", "than", "under", "over", "around",
                     "about", "costs", "cost", "for", "in", "on", "only", "just", "now", "pay", "paid", "price", "rate",
                     "scored", "score", "rated", "weighs", "takes", "took", "section", "chapter", "page", "verse",
                     "figure", "fig", "table", "step", "rule", "clause", "paragraph", "para", "article", "part",
                     "exercise", "question", "lesson", "unit", "grade", "level", "it", "its", "be", "are", "drink",
                     "until", "before", "after", "approx", "roughly", "nearly", "almost", "maybe", "today", "tomorrow"}
PRODUCT_VERSION_NEAR = r"(?:\s+(?:version|release|v))?\s+v?" + DOTTED + NOT_A_UNIT
VERSION_WORD_NEAR = r".{0,40}\b(?:version|release notes?|changelog|what's new)\b"
HEAD_CHARS = 600
DATE_CHARS = 1500

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december")
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
ISO_DATE = re.compile(r"\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b")
DAY_MONTH_YEAR = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + MONTH + r",?\s+((?:19|20)\d\d)\b", re.IGNORECASE)
MONTH_DAY_YEAR = re.compile(r"\b" + MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d\d)\b", re.IGNORECASE)

MARKDOWN_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>\n]{1,200}>")
LINE_MARKS = re.compile(r"^\s*(?:#{1,6}|>+)\s+", re.MULTILINE)
LIST_MARK = re.compile(r"^\s*[*-]\s+", re.MULTILINE)
SHOWN_LIST_MARK = "\u2022 "
SENTENCE_STOP = re.compile(r"[.;!?](?=\s|$)")
CLAUSE_END = re.compile(r":(?=\s|$)|,\s*(?=(?:but|and|so|while|whereas|then)\b)|\s(?=(?:but|whereas)\s)", re.IGNORECASE)
LEAD_IN_END = re.compile(r":(?=\s|$)")
BULLET = re.compile(r"^(?:[-*•]|\d{1,3}[.)])\s+")
HEADING_MARK = re.compile(r"^#{1,6}\s*")
HEADING_WORDS = 8
HEADING_CHARS = 60
UNFINISHED_LINE = re.compile(r"[.!?,;]$")
LEAD_WORDS_BEFORE = r"^\W*(?:[\w.'-]+\s+){0,4}?(?:"
LEAD_WORDS_AFTER = r")(?:\s+[\w.'-]+){0,4}\W*$"
RETIRING_LEAD = re.compile(LEAD_WORDS_BEFORE + r"removed|removals?|dropped|discontinued|retired|obsolete|"
                           r"no longer (?:supported|available)|end[- ]of[- ]life" + LEAD_WORDS_AFTER, re.IGNORECASE)
DEPRECATING_LEAD = re.compile(LEAD_WORDS_BEFORE + r"deprecated|deprecations?" + LEAD_WORDS_AFTER, re.IGNORECASE)
NUMBERED_LABEL = re.compile(r"^\W*[A-Za-z][A-Za-z.]*[\s-]?#?\d[\w.-]*\W*$")
LEAD_ITEM_END = re.compile(r":\s|\s[-\u2013]\s|\(|;|\buse\b|\binstead\b|\breplaced by\b|\bsee\b", re.IGNORECASE)
RETIRE_VERB = re.compile(r"\b(?:removed|dropped|retired|discontinued|renamed|replaced|superseded|obsoleted|"
                         r"removes|drops|retires|replaces|supersedes|removals?)\b", re.IGNORECASE)
HEADING_RETIRE_VERB = re.compile(r"\b(?:remove|drop|retire|discontinue)\b", re.IGNORECASE)
DEPRECATE_VERB = re.compile(r"\b(?:deprecated|deprecates|deprecations?)\b", re.IGNORECASE)
HEADING_DEPRECATE_VERB = re.compile(r"\bdeprecate\b", re.IGNORECASE)
NOT_A_MARK = re.compile(r"(?!)")
TIED_VERSION = re.compile(r"\b(?:in|since|as of|from|with|starting with)\s+(?:\w+\s+)?v?(" + NUMBER + r")" + NOT_A_UNIT,
                          re.IGNORECASE)
READDED = re.compile(r"\b(?:re-?added|restored|reinstated|brought back|(?:is|was|came|comes) back|returns?|returned)\b",
                     re.IGNORECASE)
AUXILIARY_BEFORE = re.compile(r"\b(?:was|were|is|are|been|be|being|got|gets|get)\s+(?:\w+\s+)?$", re.IGNORECASE)
NO_LONGER = re.compile(r"\bno longer\b|\bis (?:gone|obsolete)\b|\b(?:reached|reaches|is at|at)\s+end[- ]of[- ]life\b",
                       re.IGNORECASE)
INSTEAD_OF = re.compile(r"\binstead of\b|\bin place of\b", re.IGNORECASE)
OBJECT_END = re.compile(r"\b(?:in favou?r of|with|by|for|to|and use|so use)\b|,\s+(?:then\s+)?(?:pass|use|run|set|call|add|"
                        r"try|see|type|enter|click|choose|select|open|install|enable|disable|turn)\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(?:not|never|no|none)\b|n't\b|n’t\b", re.IGNORECASE)
YES_NO_QUESTION = re.compile(r"^\W*(?:is|are|does|do|can|will|has|have|was|were|did)\b", re.IGNORECASE)
AFFIRMATIVE = re.compile(r"^\W*(?:yes|yeah|yep|it is|it's|it does|they are|still)\b", re.IGNORECASE)
CODE_SPAN = re.compile(r"`([^`\n]{2,80})`")
LONG_FLAG = re.compile(r"(?<![\w-])--[a-zA-Z][\w-]*[\w]")
SNAKE_NAME = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b")
CAMEL_NAME = re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b")
PLAIN_NAME = re.compile(r"^[\w.:=/-]{2,60}$")
ONLY_NUMBERS = re.compile(r"^[\d.\s]+$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
BLOCK_END = re.compile(r"\n\s*\n|\n(?=[#*-] )")
SAYS_UNCONFIRMED = re.compile(
    r"\b(?:couldn't|could not|can't|cannot|wasn't able to|was unable to|unable to)\s+(?:\w+\s+){0,2}?"
    r"(?:confirm|verify|find|check|tell)\b|\bnot (?:sure|certain)\b|"
    r"\bno (?:source|page)s?\b[^.!?\n]{0,40}\b(?:covers?|mentions?|confirms?|says?)\b", re.IGNORECASE)
NAMES_A_FAILURE = re.compile(r"\b(?:couldn't|could not|can't|cannot|dead|broken|failed|error|404|410|not load|"
                             r"wouldn't load|didn't load|unavailable|unreachable|down|not found)\b", re.IGNORECASE)
KEY_WORD = re.compile(r"[a-z][a-z0-9-]{3,}")
COMMON_WORDS = {"which", "what", "when", "where", "does", "work", "works", "with", "that", "this", "there", "their",
                "from", "have", "about", "version", "release", "option", "options", "still", "should", "would", "could",
                "using", "they", "them", "into", "your", "will"}

PASSAGE_CHARS = 280
SUPPORTED = "supported"
UNCERTAIN = "uncertain"
UNCONFIRMED = "unconfirmed"
OUT_OF_DATE = "possibly out of date"
NOT_BACKED = "not backed for the version"
NOT_VERSIONED = "no version asked"
NO_SOURCES = "no pages read"

UNCONFIRMED_NOTE = "**Couldn't confirm for version {version}:** none of the pages I could read covers {version}."
NEAREST_PAGE = " The nearest I found is {url}{described}, which says:\n\n{passage}\n\nThat may not hold for {version}."
OUT_OF_DATE_NOTE = ("**Possibly out of date:** for version {version}, {url}{described} lists {names} as removed or "
                    "replaced:\n\n{passage}")
OLDER_PAGE_LINE = "\n\nThe older {old_url}{old_described} still has it:\n\n{old_passage}"
DEPRECATED_NOTE = "**Marked deprecated:** for version {version}, {url}{described} marks {names} as deprecated:\n\n{passage}"
NO_BACKING_NOTE = ("**Couldn't confirm for version {version} from the pages read:** none of them mentions {names}. For "
                   "version {version}, {url}{described} says:\n\n{passage}")
UNSAID_NOTE = ("**Couldn't confirm for version {version}:** {url}{described} mentions {names} but doesn't say it works "
               "in {version}:\n\n{passage}")
NOT_BACKED_NOTE = ("**Couldn't confirm for version {version}:** only {old_url}{old_described} mentions {names}, and that page "
                   "isn't about {version}. For version {version}, {url}{described} says:\n\n{passage}")
DEPRECATION_WORD = re.compile(r"\bdeprecat", re.IGNORECASE)
DEAD_LINK_NOTE = "I left out what I said about a page that didn't load, because I couldn't check it."
SOURCES_LINE = "**Sources:** {pages}"
UNREAD_LINE = "**Couldn't check:** {pages}"
PASSAGE_LINE = "**Supporting passage** ({url}):\n\n{passage}"
NEWER_LINE = "**Newer source used:** {url}{described} over {others}: the newer page that matches version {version} wins."


@dataclass(frozen=True)
class Source:
    url: str
    read: bool
    problem: str = ""
    text: str = ""
    version: str = ""
    dated: str = ""
    day: date | None = None


@dataclass
class Review:
    verdict: str
    answer: str
    asked: str = ""
    winner: Source | None = None
    passage: str = ""
    sources: list = field(default_factory=list)
    note: str = ""


def read_source(url: str, text: str) -> Source:
    day, dated = page_date(text)
    return Source(url=url, read=True, text=text, version=page_version(url, text), dated=dated, day=day)


def unread_source(url: str, problem: str) -> Source:
    return Source(url=url, read=False, problem=problem.strip().rstrip(".") or NO_PAGE_REASON)


def numbers_of(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def same_version(asked: str, found: str) -> bool:
    asked_numbers, found_numbers = numbers_of(asked), numbers_of(found)
    if not asked_numbers or not found_numbers:
        return False
    shorter = min(len(asked_numbers), len(found_numbers))
    return asked_numbers[:shorter] == found_numbers[:shorter]


def version_mentions(text: str) -> list[tuple[int, str, str]]:
    found = [(match.start(), "", match.group(1) or match.group(2)) for match in WORDED_VERSION.finditer(text)]
    for match in NAMED_VERSION.finditer(text):
        name, version = match.group(1), match.group(2)
        is_platform = name.lower() in KNOWN_PLATFORMS
        if name.lower() in NOT_PRODUCT_NAMES or (CLOCK_RANGE.match(text, match.start(2)) and not is_platform):
            continue
        found.append((match.start(), name, version))
    return sorted(found)


def pages_name_product(name: str, page_texts) -> bool:
    if name.lower() in KNOWN_PLATFORMS:
        return True
    pattern = re.compile(r"\b" + re.escape(name) + r"\b(?:" + PRODUCT_VERSION_NEAR + r"|" + VERSION_WORD_NEAR + r")",
                         re.IGNORECASE | re.DOTALL)
    return any(pattern.search(text) for text in page_texts)


def pages_give_version(version: str, page_texts) -> bool:
    return any(name and same_version(version, found) and len(numbers_of(found)) >= len(numbers_of(version))
               for text in page_texts for _, name, found in version_mentions(text[:HEAD_CHARS]))


def asked_version(question: str, page_texts=()) -> str:
    page_texts = list(page_texts)
    for _, name, version in version_mentions(question or ""):
        if not name or pages_name_product(name, page_texts):
            return version
    for found in BARE_VERSION.finditer(question or ""):
        version = found.group(1)
        if pages_give_version(version, page_texts):
            return version
    return ""


def may_name_a_version(question: str) -> bool:
    return bool(version_mentions(question or "") or BARE_VERSION.search(question or ""))


def page_version(url: str, text: str) -> str:
    head = text[:HEAD_CHARS]
    versions = [version for _, name, version in version_mentions(head) if not name or pages_name_product(name, [head])]
    if versions:
        return versions[0]
    in_url = URL_VERSION.search(url.split("?", 1)[0])
    return in_url.group(1) if in_url else ""


def month_number(name: str) -> int:
    lowered = name.lower()
    return next(index for index, month in enumerate(MONTHS, 1) if month.startswith(lowered[:3]))


def found_date(text: str) -> tuple[date, str] | None:
    candidates = []
    for match in ISO_DATE.finditer(text):
        candidates.append((match.start(), (int(match.group(1)), int(match.group(2)), int(match.group(3))), match.group(0)))
    for match in DAY_MONTH_YEAR.finditer(text):
        candidates.append((match.start(), (int(match.group(3)), month_number(match.group(2)), int(match.group(1))),
                           match.group(0)))
    for match in MONTH_DAY_YEAR.finditer(text):
        candidates.append((match.start(), (int(match.group(3)), month_number(match.group(1)), int(match.group(2))),
                           match.group(0)))
    for _, (year, month, day), written in sorted(candidates):
        try:
            return date(year, month, day), written
        except ValueError:
            continue
    return None


def page_date(text: str) -> tuple[date | None, str]:
    found = found_date(text[:DATE_CHARS])
    return found if found else (None, "")


def page_body(result: str) -> str:
    marker = result.find(BROWSER_PAGE_TEXT)
    body = result[marker + len(BROWSER_PAGE_TEXT):] if marker >= 0 else READ_PAGE.sub("", result, count=1)
    return FETCH_NOTE.sub("", body).strip()


def arguments_of(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        found = json.loads(raw) if isinstance(raw, str) else None
    except (ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def calls_in(message: dict) -> list[tuple[str, str, dict]]:
    found = []
    for call in message.get("tool_calls") or []:
        function = (call.get("function") if isinstance(call, dict) else None) or {}
        if isinstance(function, dict):
            found.append((str(call.get("id") or ""), str(function.get("name") or ""), arguments_of(function.get("arguments"))))
    return found


def matching_arguments(waiting: list, call_id, name: str) -> dict:
    for index, (waiting_id, waiting_name, arguments) in enumerate(waiting):
        if (call_id and waiting_id == call_id) or (not call_id and waiting_name == name):
            waiting.pop(index)
            return arguments
    return {}


def page_runs(messages: list) -> list[tuple[dict, str, bool]]:
    last_request = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=-1)
    waiting, runs = [], []
    for message in messages[last_request + 1:]:
        role = message.get("role")
        if role == "assistant":
            waiting = calls_in(message)
            continue
        if role not in RESULT_ROLES:
            continue
        name = str(message.get("tool_name") or message.get("name") or "")
        call_id = message.get("tool_call_id") if isinstance(message.get("tool_call_id"), str) else ""
        arguments = matching_arguments(waiting, call_id, name)
        if name in PAGE_TOOLS:
            runs.append((arguments, str(message.get("content") or ""), never_ran(message)))
    return runs


def source_from_run(arguments: dict, result: str, was_not_run: bool) -> Source | None:
    asked_url = str(arguments.get("url") or "").strip()
    if was_not_run:
        return unread_source(asked_url, NOT_OPENED_REASON) if asked_url else None
    if unread := UNREAD_PAGE.match(result):
        return unread_source(unread.group(1).rstrip(".,"), unread.group(2))
    if asked_url and (problem := page_problems.problem_in(result)):
        return unread_source(asked_url, problem)
    if read := READ_PAGE.match(result):
        return read_source(read.group(1), page_body(result))
    if not asked_url:
        return None
    if TOOL_FAILED.search(result) and not page_problems.BROWSER_PAGE.match(result):
        return unread_source(asked_url, result.strip().splitlines()[0])
    body = page_body(result)
    return read_source(asked_url, body) if body else unread_source(asked_url, NO_PAGE_REASON)


def from_messages(messages: list) -> list[Source]:
    sources = [source_from_run(*run) for run in page_runs(messages)]
    return [source for source in sources if source]


def from_looked_up(notes: str) -> list[Source]:
    return [read_source(url, excerpt.strip()) for url, excerpt in DOCS_PAGE.findall(notes or "")]


def merged_by_page(sources: list[Source]) -> list[Source]:
    kept = {}
    for source in sources:
        earlier = kept.get(source.url)
        if earlier is None or (source.read and not earlier.read):
            kept[source.url] = source
        elif source.read and earlier.read and source.text not in earlier.text:
            kept[source.url] = read_source(source.url, f"{earlier.text}\n\n{source.text}")
    return list(kept.values())


def prose_of(text: str) -> str:
    return LINK.sub(" ", FENCED_CODE.sub(" ", text))


def is_claim_name(token: str) -> bool:
    return bool(PLAIN_NAME.match(token)) and not ONLY_NUMBERS.match(token)


def claim_names(text: str) -> set[str]:
    text = prose_of(text)
    names = set()
    for span in CODE_SPAN.findall(text):
        span = span.strip()
        if is_claim_name(span):
            names.add(span.lower())
    for pattern in (LONG_FLAG, SNAKE_NAME, CAMEL_NAME):
        names.update(found.lower() for found in pattern.findall(text))
    return {name for name in names if not ONLY_NUMBERS.match(name)}


def mentions(text: str, name: str) -> bool:
    return name.lower() in text.lower()


def mentions_version(text: str, version: str) -> bool:
    return bool(re.search(r"(?<![\d.])" + re.escape(version) + r"(?:\.\d+)*(?!\d)" + NOT_A_UNIT, text, re.IGNORECASE))


def sentences_of(text: str) -> list[str]:
    return [sentence for sentence in SENTENCE_END.split(text) if sentence.strip()]


@dataclass(frozen=True)
class Marks:
    lead: re.Pattern
    verbs: re.Pattern
    heading_verbs: re.Pattern
    gone_before: re.Pattern
    gone_after: re.Pattern


RETIRING = Marks(RETIRING_LEAD, RETIRE_VERB, HEADING_RETIRE_VERB, NO_LONGER, INSTEAD_OF)
DEPRECATING = Marks(DEPRECATING_LEAD, DEPRECATE_VERB, HEADING_DEPRECATE_VERB, NOT_A_MARK, NOT_A_MARK)


@dataclass(frozen=True)
class Clause:
    text: str
    sentence: str
    marked_whole: bool = False
    heading: bool = False


def is_heading(line: str) -> bool:
    if HEADING_MARK.match(line):
        return True
    return (not BULLET.match(line) and len(line) <= HEADING_CHARS and len(line.split()) <= HEADING_WORDS
            and not UNFINISHED_LINE.search(line))


def plain_clauses(text: str, sentence: str, heading: bool) -> list[Clause]:
    return [Clause(piece, sentence, heading=heading) for piece in CLAUSE_END.split(text) if piece.strip()]


def sentence_clauses(sentence: str, heading: bool, marks: Marks) -> list[Clause]:
    lead_in = LEAD_IN_END.search(sentence)
    if not lead_in:
        return plain_clauses(sentence, sentence, heading)
    head, rest = sentence[:lead_in.start()], sentence[lead_in.end():]
    if marks.lead.match(head):
        return [Clause(head, sentence, heading=heading), *([Clause(rest, sentence, marked_whole=True)] if rest.strip() else [])]
    if NUMBERED_LABEL.match(head) and len(rest.split()) <= HEADING_WORDS:
        return [Clause(head, sentence, heading=heading), *plain_clauses(rest, sentence, True)]
    return plain_clauses(sentence, sentence, heading)


def listed_item_clauses(item: str) -> list[Clause]:
    end = LEAD_ITEM_END.search(item)
    head, rest = (item[:end.start()], item[end.start():]) if end else (item, "")
    return [Clause(head, item, marked_whole=True), *plain_clauses(rest, item, False)]


def line_clauses(line: str, in_marked_section: bool, marks: Marks) -> list[Clause]:
    heading = is_heading(line)
    body = HEADING_MARK.sub("", line)
    if BULLET.match(body) and in_marked_section:
        return listed_item_clauses(BULLET.sub("", body))
    body = BULLET.sub("", body)
    return [clause for sentence in SENTENCE_STOP.split(body) if sentence.strip()
            for clause in sentence_clauses(sentence, heading, marks)]


def clauses_of(text: str, marks: Marks = RETIRING) -> list[Clause]:
    clauses, in_marked_section = [], False
    for line in (line.strip() for line in text.splitlines()):
        if not line:
            continue
        if is_heading(line):
            in_marked_section = bool(marks.lead.match(HEADING_MARK.sub("", line).rstrip(":")))
        clauses += line_clauses(line, in_marked_section, marks)
    return clauses


def places_of(text: str, name: str) -> list[int]:
    lowered, wanted = text.lower(), name.lower()
    places, start = [], lowered.find(wanted)
    while start >= 0:
        places.append(start)
        start = lowered.find(wanted, start + 1)
    return places


def object_of(clause: str, start: int) -> tuple[int, int]:
    end = OBJECT_END.search(clause, start)
    return start, end.start() if end else len(clause)


def marked_spans(clause: Clause, marks: Marks) -> list[tuple[int, int]]:
    text = clause.text
    if clause.marked_whole:
        return [(0, len(text))]
    verbs = [*marks.verbs.finditer(text), *(marks.heading_verbs.finditer(text) if clause.heading else [])]
    spans = []
    for verb in verbs:
        if AUXILIARY_BEFORE.search(text[:verb.start()]):
            spans.append((0, verb.start()))
        else:
            spans.append(object_of(text, verb.end()))
    spans += [(0, found.start()) for found in marks.gone_before.finditer(text)]
    spans += [object_of(text, found.end()) for found in marks.gone_after.finditer(text)]
    return spans


def marked_in_clause(clause: Clause, name: str, marks: Marks = RETIRING) -> bool:
    spans = marked_spans(clause, marks)
    return any(start <= place < end for place in places_of(clause.text, name) for start, end in spans)


def said_as_working(text: str, name: str) -> bool:
    return any(mentions(clause.text, name) and not marked_in_clause(clause, name) and not NEGATED.search(clause.text)
               for clause in clauses_of(text))


def applies_to(clause: Clause, asked: str) -> bool:
    tied = TIED_VERSION.findall(clause.sentence)
    return not asked or not tied or any(same_version(asked, version) for version in tied)


def back_by(text: str, name: str, asked: str) -> bool:
    for sentence in SENTENCE_STOP.split(text):
        found = READDED.search(sentence)
        if not found or not mentions(sentence, name):
            continue
        versions = [numbers_of(version) for version in TIED_VERSION.findall(sentence[found.start():])]
        if not asked or any(version <= numbers_of(asked) for version in versions):
            return True
    return False


def retired_in(text: str, name: str, asked: str = "") -> bool:
    retired = any(marked_in_clause(clause, name) and applies_to(clause, asked) for clause in clauses_of(text))
    return retired and not back_by(text, name, asked)


def deprecated_in(text: str, name: str) -> bool:
    return any(marked_in_clause(clause, name, DEPRECATING) for clause in clauses_of(text, DEPRECATING))


def covers(source: Source, version: str) -> bool:
    return source.read and (same_version(version, source.version) or mentions_version(source.text, version))


def newness(source: Source, version: str) -> tuple:
    return (same_version(version, source.version), numbers_of(source.version), source.day or date.min)


def key_words(text: str) -> list[str]:
    return [word for word in dict.fromkeys(KEY_WORD.findall(text.lower())) if word not in COMMON_WORDS]


def shortened(text: str, needle: str) -> str:
    text = " ".join(text.split())
    if len(text) <= PASSAGE_CHARS:
        return text
    at = max(text.lower().find(needle.lower()), 0) if needle else 0
    start = max(0, min(at - PASSAGE_CHARS // 3, len(text) - PASSAGE_CHARS))
    piece = text[start:start + PASSAGE_CHARS].strip()
    return ("..." if start else "") + piece + ("..." if start + PASSAGE_CHARS < len(text) else "")


def plain_text(text: str) -> str:
    text = MARKDOWN_IMAGE.sub(lambda image: image.group(1), text)
    text = MARKDOWN_LINK.sub(lambda link: link.group(1), text)
    return LIST_MARK.sub(SHOWN_LIST_MARK, LINE_MARKS.sub("", HTML_TAG.sub(" ", text)))


def passage_with(text: str, needles: list[str]) -> str:
    text = plain_text(text)
    blocks = [block for block in BLOCK_END.split(text) if block.strip()]
    for needle in needles:
        for block in blocks:
            if needle and mentions(block, needle):
                return shortened(block, needle)
    return shortened(blocks[0], "") if blocks else ""


def described(source: Source) -> str:
    parts = [f"version {source.version}"] if source.version else []
    parts += [source.dated] if source.dated else []
    return f" ({', '.join(parts)})" if parts else ""


def quoted(text: str) -> str:
    return "> " + " ".join(text.split())[:PASSAGE_CHARS + 6]


def normalised_url(url: str) -> str:
    parts = urlsplit(url.strip().rstrip(".,;:!?)]}>'\"").rstrip("/"))
    host = parts.netloc.lower().removeprefix("www.")
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme.lower()}://{host}{parts.path.rstrip('/')}{query}"


def unread_mentions(answer: str, unread: list[Source]) -> list[str]:
    dead = {normalised_url(source.url) for source in unread}
    claimed = []
    for sentence in sentences_of(answer):
        named = {normalised_url(url) for url in LINK.findall(sentence)}
        if named & dead and not NAMES_A_FAILURE.search(LINK.sub(" ", sentence)):
            claimed.append(sentence.strip())
    return claimed


def without_dead_link_claims(answer: str, unread: list[Source]) -> str:
    claimed = unread_mentions(answer, unread)
    if not claimed:
        return answer
    log.info("took out %d sentence(s) that drew on a page that couldn't be read", len(claimed))
    kept = answer
    for sentence in claimed:
        kept = kept.replace(sentence, "")
    kept = re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", kept)).strip()
    return kept if re.search(r"\w", kept) else DEAD_LINK_NOTE


def review(question: str, answer: str, sources: list[Source]) -> Review:
    sources = merged_by_page(sources)
    if not sources:
        return Review(NO_SOURCES, answer)
    unread = [source for source in sources if not source.read]
    answer = without_dead_link_claims(answer, unread)
    read = [source for source in sources if source.read]
    asked = asked_version(question, [source.text for source in read])
    if not asked:
        return Review(NOT_VERSIONED, answer, sources=sources)
    covering = sorted((source for source in read if covers(source, asked)), key=lambda source: newness(source, asked),
                      reverse=True)
    if not covering:
        return unconfirmed_review(asked, answer, read, sources)
    newest = covering[0]
    claims = sorted(name for name in claim_names(answer) - claim_names(question) if said_as_working(answer, name))
    asked_about = sorted(name for name in names_asked_about(question, answer) if said_as_working(answer, name))
    if contradicted := [name for name in claims + asked_about if retired_in(newest.text, name, asked)]:
        return out_of_date_review(asked, answer, newest, read, contradicted, sources)
    backing = [source for source in covering if any(said_as_working(source.text, name) for name in claims)]
    if claims and not backing:
        return unbacked_review(asked, answer, newest, read, question, claims, sources)
    support = backing[0] if backing else newest
    needles = [name for name in claims if mentions(support.text, name)] + sorted(claim_names(question)) + [asked]
    passage = passage_with(support.text, needles + key_words(question))
    verdict = UNCERTAIN if SAYS_UNCONFIRMED.search(answer) else SUPPORTED
    return Review(verdict, answer, asked, support, passage, sources,
                  deprecation_note(asked, answer, newest, claims + asked_about))


def names_asked_about(question: str, answer: str) -> set[str]:
    named = claim_names(question)
    if YES_NO_QUESTION.match(question or "") and AFFIRMATIVE.match(answer or ""):
        products = {name.lower() for _, name, _ in version_mentions(question)}
        named |= {word for word in key_words(question) if word not in products and mentions(answer, word)}
    return named


def as_written(name: str, texts: list[str]) -> str:
    for text in texts:
        if (place := text.lower().find(name.lower())) >= 0:
            return text[place:place + len(name)]
    return name


def shown_names(names: list[str], texts: list[str]) -> str:
    return " or ".join(f"`{as_written(name, texts)}`" for name in names)


def deprecation_note(asked: str, answer: str, newest: Source, names: list[str]) -> str:
    marked = [name for name in names if deprecated_in(newest.text, name)]
    if not marked or DEPRECATION_WORD.search(answer):
        return ""
    passage = passage_with(newest.text, marked)
    return DEPRECATED_NOTE.format(version=asked, url=newest.url, described=described(newest),
                                  names=shown_names(marked, [answer, newest.text]), passage=quoted(passage))


def unconfirmed_review(asked: str, answer: str, read: list[Source], sources: list[Source]) -> Review:
    if SAYS_UNCONFIRMED.search(answer):
        return Review(UNCERTAIN, answer, asked, sources=sources)
    nearest = max(read, key=lambda source: newness(source, asked)) if read else None
    nearest_part = ""
    if nearest is not None:
        passage = passage_with(nearest.text, sorted(claim_names(answer)) + key_words(answer))
        nearest_part = NEAREST_PAGE.format(url=nearest.url, described=described(nearest), passage=quoted(passage),
                                           version=asked)
    log.info("a researched answer named version %s but no page read covers it; noted under it", turn_limits.for_the_log(asked))
    return Review(UNCONFIRMED, answer, asked, sources=sources, note=UNCONFIRMED_NOTE.format(version=asked) + nearest_part)


def out_of_date_review(asked: str, answer: str, newest: Source, read: list[Source], names: list[str],
                       sources: list[Source]) -> Review:
    passage = passage_with(newest.text, names + [asked])
    note = OUT_OF_DATE_NOTE.format(version=asked, url=newest.url, described=described(newest),
                                   names=shown_names(names, [answer, newest.text]), passage=quoted(passage))
    older = next((source for source in read if source is not newest
                  and any(said_as_working(source.text, name) for name in names)), None)
    if older is not None:
        note += OLDER_PAGE_LINE.format(old_url=older.url, old_described=described(older),
                                       old_passage=quoted(passage_with(older.text, names)))
    log.info("a researched answer for version %s named %s, which %s lists as removed; noted under it",
             turn_limits.for_the_log(asked), turn_limits.for_the_log(names), newest.url)
    return Review(OUT_OF_DATE, answer, asked, newest, passage, sources, note)


def unbacked_review(asked: str, answer: str, newest: Source, read: list[Source], question: str, names: list[str],
                    sources: list[Source]) -> Review:
    passage = passage_with(newest.text, sorted(claim_names(question)) + [asked] + key_words(question))
    elsewhere = next((source for source in read if source is not newest
                      and any(mentions(source.text, name) for name in names)), None)
    if any(mentions(newest.text, name) for name in names):
        log.info("a researched answer for version %s named %s, which %s mentions without backing; noted under it",
                 turn_limits.for_the_log(asked), turn_limits.for_the_log(names), newest.url)
        passage = passage_with(newest.text, names + [asked])
        note = UNSAID_NOTE.format(version=asked, url=newest.url, described=described(newest),
                                  names=shown_names(names, [answer, newest.text]), passage=quoted(passage))
        return Review(NOT_BACKED, answer, asked, newest, passage, sources, note)
    if elsewhere is None:
        log.info("a researched answer for version %s named %s, which no page read mentions; noted under it",
                 turn_limits.for_the_log(asked), turn_limits.for_the_log(names))
        note = NO_BACKING_NOTE.format(names=shown_names(names, [answer]), version=asked, url=newest.url,
                                      described=described(newest), passage=quoted(passage))
        return Review(NOT_BACKED, answer, asked, newest, passage, sources, note)
    log.info("a researched answer for version %s named %s, which only another version's page backs; noted under it",
             turn_limits.for_the_log(asked), turn_limits.for_the_log(names))
    note = NOT_BACKED_NOTE.format(names=shown_names(names, [answer]), version=asked, old_url=elsewhere.url,
                                  old_described=described(elsewhere), url=newest.url, described=described(newest),
                                  passage=quoted(passage))
    return Review(NOT_BACKED, answer, asked, newest, passage, sources, note)


def listed_pages(sources: list[Source], answer: str) -> str:
    unlisted = [source for source in sources if source.url not in answer]
    return "; ".join(f"{source.url}{described(source)}" for source in unlisted)


def unread_pages(unread: list[Source]) -> str:
    return "; ".join(f"{source.url} ({source.problem})" for source in unread)


def newer_line(checked: Review) -> str:
    winner = checked.winner
    if winner is None or checked.verdict != SUPPORTED:
        return ""
    others = [source for source in checked.sources if source.read and source is not winner
              and source.version and not same_version(source.version, winner.version)
              and newness(source, checked.asked) < newness(winner, checked.asked)]
    if not others:
        return ""
    shown = "; ".join(f"{source.url}{described(source)}" for source in others)
    return NEWER_LINE.format(url=winner.url, described=described(winner), others=shown, version=checked.asked)


def footer(checked: Review, list_sources: bool = True, with_note: bool = True) -> str:
    read = [source for source in checked.sources if source.read]
    unread = [source for source in checked.sources if not source.read]
    lines = [checked.note] if checked.note and with_note else []
    if list_sources and (pages := listed_pages(read, checked.answer)):
        lines.append(SOURCES_LINE.format(pages=pages))
    if checked.winner and checked.passage and checked.verdict in (SUPPORTED, UNCERTAIN) and checked.passage not in checked.note:
        lines.append(PASSAGE_LINE.format(url=checked.winner.url, passage=quoted(checked.passage)))
    if line := newer_line(checked):
        lines.append(line)
    if unread:
        lines.append(UNREAD_LINE.format(pages=unread_pages(unread)))
    return "\n\n".join(lines)


def checked_reply(question: str, answer: str, sources: list[Source], list_sources: bool = True,
                  only_if_flagged: bool = False) -> str:
    checked = review(question, answer, sources)
    if checked.verdict == NO_SOURCES or (only_if_flagged and not checked.note):
        return answer
    lines = footer(checked, list_sources)
    return f"{checked.answer.rstrip()}\n\n{lines}" if lines else checked.answer


def has_read_pages(tool_log: list, looked_up_notes: str) -> bool:
    return any(name in PAGE_TOOLS for name in tool_log) or bool(DOCS_PAGE.search(looked_up_notes or ""))


def may_rewrite(question: str, tool_log: list, looked_up_notes: str = "") -> bool:
    return may_name_a_version(question) and has_read_pages(tool_log, looked_up_notes)
