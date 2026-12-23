import re

from online_typed import CARRIED_MARKS

MOST_QUERY_CHARS = 200
WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
NAMES_THE_WEB = re.compile(r"\b(?:web|online|internet)\b", re.IGNORECASE)
ASKS_OUTRIGHT = re.compile(r"\b(?:search|research|google|find out|look (?:\w+ ){0,3}up)\b", re.IGNORECASE)
POINTING_WORDS = frozenset("this that these those it its it's them they here attached".split())
ATTACHMENT_WORDS = frozenset("""attachment attachments file files document documents doc docs pdf pdfs picture pictures photo photos image images
    screenshot screenshots recording recordings audio video videos clip spreadsheet spreadsheets sheet slides presentation text page pages
    letter report""".split())
ASKING_WORDS = frozenset("""a an the of in on at to up from for with about into and or if is are was were be do does did can could would will
    should you please me my i i'm we us our what what's whats who who's whos which how why when where there say says said saying mean means
    meaning meant tell give get show read look search research google find out web online internet net sum summarise summarize summary explain
    describe translate check review see go through over help understand know want need contents content inside details result results answer
    main key point points thing things one quick quickly short shortly briefly some any more info information anything something everything
    all just now then also so arty hey hi hello ok okay thanks thank""".split())
WORDS_WITHOUT_A_SUBJECT = POINTING_WORDS | ATTACHMENT_WORDS | ASKING_WORDS
CARRIED_BLOCK_START = re.compile(r"<(file|context|screen)\b", re.IGNORECASE)
ATTACHMENT_NOTE = re.compile(r"^(?:\(The user attached|\[An attachment)\b[^\n]*\n?", re.IGNORECASE | re.MULTILINE)


def words_in(typed: str) -> set[str]:
    return {word.lower().replace("\u2019", "'") for word in WORD.findall(typed)}


def is_only_about_the_attachment(typed: str) -> bool:
    words = words_in(typed)
    if words <= WORDS_WITHOUT_A_SUBJECT:
        return True
    if NAMES_THE_WEB.search(typed):
        return False
    return not ASKS_OUTRIGHT.search(typed) or not words.isdisjoint(POINTING_WORDS | ATTACHMENT_WORDS)


def query_from(typed: str, has_attachment: bool) -> str:
    if has_attachment and is_only_about_the_attachment(typed):
        return ""
    return typed.strip()[:MOST_QUERY_CHARS]


def without_carried_blocks(text: str) -> str:
    kept, at = [], 0
    while start := CARRIED_BLOCK_START.search(text, at):
        end = re.compile(f"</{start.group(1)}>", re.IGNORECASE).search(text, start.end())
        if end is None:
            break
        kept.append(text[at:start.start()])
        at = end.end()
    return "".join([*kept, text[at:]])


def without_carried_text(text: str) -> str:
    return ATTACHMENT_NOTE.sub("", without_carried_blocks(text))


def unless_it_carries_text(point: str) -> str:
    return "" if any(mark in point.lower() for mark in CARRIED_MARKS) else point.strip()
