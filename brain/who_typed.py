import re
from typing import Callable, NamedTuple

import online_typed
import passed_on
import plain_requests
import policy
import short_yes
from archive import message_text
from reply_rules import ACTION_REQUEST, DO_REQUEST, REMIND_REQUEST, without_app_notes

ASKS_NOTHING = "asks_nothing_beside_a_quote"
HOLDS_A_QUOTE = "holds_a_quote"
ASKED_ALONE = "asked_alone"
SAID_YES_TO = "said_yes_to"
OTHER_PERSON_NOTE = "This message passes on words written by someone other than the owner."
NO_WORDS = "(no message, just this)"
BOT_CLIENTS = frozenset({"telegram", "discord", "whatsapp"})
BLANK = r" \t\r\f\v\xa0\u2000-\u200f\u2028\u2029\u202f\u205f\u2060\u3000\ufeff"
QUOTE_SIGN = r">\uff1e\ufe65"
QUOTE_LINE = re.compile(rf"[{BLANK}]*[{QUOTE_SIGN}]")
QUOTES_THE_REST = re.compile(rf"^[{BLANK}{QUOTE_SIGN}]*[{QUOTE_SIGN}]{{3}}", re.MULTILINE)
QUOTE_START = re.compile(rf"^[{BLANK}{QUOTE_SIGN}]+", re.MULTILINE)
COPIED_CHAT_LINE = re.compile(rf"[{BLANK}]*\[\d{{1,2}}[:/.]\d{{2}}[^\]\n]*\][^:\n]{{1,60}}:")
UNCLEAR_MARK = re.compile(r"</?(?:context|screen|file|blockquote)\b", re.IGNORECASE)
ASKS = (ACTION_REQUEST, DO_REQUEST, REMIND_REQUEST)
EVERY_REQUEST = tuple(plain_requests.WORDINGS)
SPEECH_STARTS = re.compile(r"[\u00ab\"\u201c]|(?<![A-Za-z])['\u2018]")
ANGLED, DOUBLE, SINGLE = re.compile(r"\u00bb"), re.compile(r"[\"\u201d]"), re.compile(r"['\u2019\n]")
EVERY_SPEECH_START = re.compile(
    SPEECH_STARTS.pattern + r"|`+|[\u201d\u201e\u201f\u00bb\u2039\u203a\u3008\u300a\u300c\u300e\u301d\uff02\uff62\u275d\u275b\ufe41\ufe43]"
    r"|(?<![A-Za-z])[\u2019\u201a\u201b\uff07]")
LOW_DOUBLE, BACKTICKS = re.compile(r"[\u201c\u201d\u201f]"), re.compile(r"`+|[\u00b4\n]")
SPEECH_ENDS = {"\u00ab": ANGLED, '"': DOUBLE, "\u201c": DOUBLE, "'": SINGLE, "\u2018": SINGLE,
               "\u201d": DOUBLE, "\u201e": LOW_DOUBLE, "\u201f": LOW_DOUBLE, "\u2019": SINGLE, "\u201a": re.compile(r"['\u2018\u2019\n]"),
               "\u201b": SINGLE, "\uff07": re.compile(r"[\uff07\n]"), "`": BACKTICKS, "\u00bb": re.compile(r"[\u00ab\u00bb]"),
               "\u2039": re.compile(r"\u203a"), "\u203a": re.compile(r"[\u2039\u203a]"), "\u3008": re.compile(r"\u3009"),
               "\u300a": re.compile(r"\u300b"), "\u300c": re.compile(r"\u300d"), "\u300e": re.compile(r"\u300f"),
               "\u301d": re.compile(r"[\u301e\u301f]"), "\uff02": re.compile(r"\uff02"), "\uff62": re.compile(r"\uff63"),
               "\u275d": re.compile(r"\u275e"), "\u275b": re.compile(r"\u275c"), "\ufe41": re.compile(r"\ufe42"),
               "\ufe43": re.compile(r"\ufe44")}
INSIDE_A_WORD = re.compile(r"['\u2019][A-Za-z]")
MOST_SPEECH_PARTS = 50
CHARS_LOOKED_AT_BESIDE = 200
GAP = " "


class Split(NamedTuple):
    typed: str
    quotes: str = ""


def asks_for_something(text: str) -> bool:
    return any(wording.search(line) for line in text.split("\n") for wording in ASKS) \
        or bool(plain_requests.request_words(text, EVERY_REQUEST))


def without_spans(text: str, spans: list[tuple[int, int]]) -> str:
    kept, at = [], 0
    for start, end in spans:
        kept.append(text[at:start])
        at = end
    return GAP.join([*kept, text[at:]])


def rest_from(at: int | None, text: str) -> list[tuple[int, int]]:
    return [] if at is None else [(at, len(text))]


def code_blocks(text: str) -> list[tuple[int, int]]:
    return [found.span() for found in plain_requests.CODE_BLOCK.finditer(text)]


def rest_of_a_long_quote(text: str) -> list[tuple[int, int]]:
    found = QUOTES_THE_REST.search(text)
    return rest_from(found and found.start(), text)


def quoted_lines(text: str) -> list[tuple[int, int]]:
    spans, at = [], 0
    for line in text.split("\n"):
        if QUOTE_LINE.match(line) or COPIED_CHAT_LINE.match(line):
            spans.append((at, at + len(line)))
        at += len(line) + 1
    return spans


def rest_after_someone_wrote(text: str) -> list[tuple[int, int]]:
    found = plain_requests.SOMEONES_WORDS_FOLLOW.search(text)
    return rest_from(found and found.end(), text)


def in_speech_marks(text: str, starts: re.Pattern = SPEECH_STARTS) -> list[tuple[int, int]]:
    spans, next_end, at = [], {}, 0
    for start in starts.finditer(text):
        if start.start() < at:
            continue
        ends = SPEECH_ENDS[start.group()[0]]
        if next_end.get(ends, (-1, -1))[0] < start.end():
            found = ends.search(text, start.end())
            next_end[ends] = found.span() if found else (len(text), len(text))
        end, after = next_end[ends]
        if end < len(text) and text[end] != "\n" and not (ends is SINGLE and INSIDE_A_WORD.match(text, end)):
            at = after
            spans.append((start.start(), at))
    return spans


def is_all_on_its_lines(text: str, span: tuple[int, int]) -> bool:
    before = text[max(0, span[0] - CHARS_LOOKED_AT_BESIDE):span[0]].rpartition("\n")[2]
    after = text[span[1]:span[1] + CHARS_LOOKED_AT_BESIDE].partition("\n")[0]
    return not re.search(r"\w", before + after)


def is_a_name_in_backticks(marked: str) -> bool:
    named = marked.strip("`\u00b4")
    return marked[0] == "`" and not re.search(r"\s", named) and not (asks_for_something(named) or policy.is_plain_approval(named))


def someones_speech(text: str) -> list[tuple[int, int]]:
    spans = [(start, end) for start, end in in_speech_marks(text, EVERY_SPEECH_START) if not is_a_name_in_backticks(text[start:end])]
    if not spans or len(spans) > MOST_SPEECH_PARTS:
        return spans
    asks_beside_them = asks_for_something(without_spans(text, spans))
    return [(start, end) for start, end in spans
            if is_all_on_its_lines(text, (start, end)) or not asks_beside_them and asks_for_something(text[start + 1:end - 1])]


WAYS_TO_QUOTE = (code_blocks, rest_of_a_long_quote, quoted_lines, rest_after_someone_wrote, someones_speech)


def split_text(text: str) -> Split:
    whole = text or ""
    body = "\n".join(online_typed.pieces_outside_the_blocks(without_app_notes(whole)))
    if UNCLEAR_MARK.search(body):
        return Split("", whole)
    quotes = []
    for spans_in in WAYS_TO_QUOTE:
        spans = spans_in(body)
        quotes += [body[start:end] for start, end in spans]
        body = without_spans(body, spans)
    return Split(body.strip(), "\n".join(quotes).strip())


def is_someone_elses(message: dict) -> bool:
    return online_typed.is_marked_not_their_own(message) or passed_on.is_quoted(message_text(message))


def split(message: dict) -> Split:
    content = message.get("content")
    parts = [part for part in content if isinstance(part, dict) and part.get("text")] if isinstance(content, list) else [{"text": content}]
    if is_someone_elses(message):
        return Split("", message_text(message))
    own = split_text("\n".join(str(part["text"] or "") for part in parts if not online_typed.is_marked_not_their_own(part)))
    marked = [str(part["text"]) for part in parts if online_typed.is_marked_not_their_own(part)]
    return own._replace(quotes="\n".join([*marked, own.quotes]).strip())


def says_nothing(message: dict) -> bool:
    text = message_text(message)
    return text == NO_WORDS or policy.says_nothing(text)


def holds_only_others_words(message: dict) -> bool:
    if online_typed.is_marked_not_their_own(message):
        return True
    found = split(message)
    return bool(found.quotes) and not re.search(r"\w", found.typed)


def counts_as_not_typed(message: dict) -> bool:
    answers_another = message.get(short_yes.ANSWERS_ANOTHER) is True and short_yes.is_a_yes(message_text(message))
    return answers_another or message.get(online_typed.VOUCHED_FOR) is not True


def received(messages: list[dict], client: str) -> list[dict]:
    if client not in BOT_CLIENTS:
        return messages
    return [{**message, online_typed.NOT_TYPED: True} if message.get("role") == "user" and counts_as_not_typed(message)
            else message for message in messages]


def words_in(quotes: str) -> str:
    return " ".join(QUOTE_START.sub("", quotes).split())


def nothing_recorded(message: dict) -> str:
    return ""


def typed_or_said(message: dict, recorded_in: Callable[[dict], str]) -> str:
    said = "" if is_someone_elses(message) else split_text(recorded_in(message)).typed
    typed = split(message).typed
    return "\n".join(filter(None, [said, "" if typed == NO_WORDS else typed]))


def recording_holds_a_quote(message: dict, recorded_in: Callable[[dict], str]) -> bool:
    return not is_someone_elses(message) and bool(split_text(recorded_in(message)).quotes)


def in_each(messages: list[dict], recorded_in: Callable[[dict], str] = nothing_recorded) -> list[str]:
    typed = [typed_or_said(message, recorded_in) for message in messages if message.get("role") == "user"]
    is_noted = any(OTHER_PERSON_NOTE in message_text(message) for message in messages if message.get("role") == "system")
    return [*typed[:-1], ""] if typed and is_noted else typed


def only_typed(messages: list[dict], recorded_in: Callable[[dict], str] = nothing_recorded) -> list[dict]:
    typed = iter(in_each(messages, recorded_in))
    return [{**message, "content": next(typed)} if message.get("role") == "user" else message for message in messages]
