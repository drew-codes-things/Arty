import re
import sqlite3
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from itertools import islice

import archive
import auto_ask
import chat_switch
import content_screen
import memory_recall
import passed_on
import ratings
import recall_left_out

from reply_rules import APP_NOTES

TOOL = "recall_conversations"
SEARCH_TURNS = ([TOOL], [TOOL, content_screen.MINORS_TOOL])
MOST_FOUND = 5
PIECE_CHARS = 160
OPENING_CHARS = 60
MOST_READ = 20_000
READ_AT_ONCE = 500
MOST_CHECKED = 1000
OPENINGS_TRIED = 20
LONGEST_REQUEST_CHARS = 200
NOT_OURS = ("[background task", "[daily briefing", "[weekly recap")
CHATS = r"(?:our|my|your|the|all(?:\s+(?:our|my|the))?)\s+(?:past\s+|old\s+|earlier\s+|previous\s+|saved\s+)?(?:chats?|conversations?|chat\s+history)"
THIS = r"[\"“'‘]?(?P<{}>.+?)[\"”'’]?"
SEARCH = chat_switch.command_pattern("|".join((
    rf"(?:search|look\s+(?:through|in)|check|go\s+through)\s+{CHATS}\s+(?:for|about)\s+{THIS.format('a')}",
    rf"(?:find|show\s+me)\s+(?:the|our|any|that)\s+(?:chats?|conversations?)\s+(?:about|where\s+we\s+(?:talked|spoke)\s+about)\s+{THIS.format('b')}",
    rf"when\s+did\s+(?:we|i)\s+(?:last\s+|first\s+)?(?:talk|chat|speak|ask|tell)\s*(?:to\s+you\s+|you\s+|with\s+you\s+)?about\s+{THIS.format('c')}",
    rf"have\s+(?:we|i)\s+(?:ever\s+)?(?:talked|chatted|spoken|asked\s+you)\s+about\s+{THIS.format('d')}(?:\s+before)?")))
FOUND = "Here's what I found in our chats:\n{lines}"
NOTHING = "I couldn't find anything about that in our chats. I leave out private chats, and anything you asked me to forget."
ONLY_THE_NEWEST = "\nI only looked through our newest {count:,} exchanges, and there are older ones."
CANT_LOOK = "I can't search our chats just now."
INDEX = "CREATE VIRTUAL TABLE turns USING fts5(said, replied, tokenize = 'porter unicode61')"
STEMS = "CREATE VIRTUAL TABLE stems USING fts5vocab(turns, 'row')"
ACCENTS = re.compile(r"[\u0300-\u036f]")


def wanted(said: str) -> str | None:
    said = (said or "").strip()
    if len(said) > LONGEST_REQUEST_CHARS or "\n" in said:
        return None
    match = SEARCH.match(said.rstrip("?! ."))
    if match is None or match["negated"]:
        return None
    return next(filter(None, (match[name] for name in "abcd")), None)


def is_request(said: str) -> bool:
    return wanted(said) is not None


def was_said_elsewhere_with_others(record: dict) -> bool:
    here = archive.current_chat.get()
    return bool(record.get(archive.SHARED_PLACE)) and not (here and record.get("chat") == here)


def is_our_own(record: dict) -> bool:
    said = record["user"]
    return not (was_said_elsewhere_with_others(record) or said.startswith(NOT_OURS) or passed_on.is_quoted(said)
                or record.get("tools") in SEARCH_TURNS)


def may_be_shown(record: dict, left) -> bool:
    return not (ratings.is_private_record(record) or recall_left_out.is_forgotten(record, left))


def said_in(record: dict) -> str:
    return " ".join(APP_NOTES.sub("", record["user"]).split())


def as_shown(config: dict, record: dict) -> dict:
    return {**record, "user": said_in(record), "assistant": " ".join(archive.shown_reply(config, record).split())}


def words_in(asked: str) -> list[str]:
    words = re.findall(r"\w+", asked.casefold())
    return [word for word in words if word not in memory_recall.STOP_WORDS] or words


def roots_of(words: list[str]) -> list[str]:
    with sqlite3.connect(":memory:") as connection:
        try:
            connection.execute(INDEX)
            connection.execute(STEMS)
            connection.execute("INSERT INTO turns (said) VALUES (?)", (" ".join(words),))
            stems = [row[0] for row in connection.execute("SELECT term FROM stems")]
        except sqlite3.OperationalError:
            return []
    return [without_accents(stem[:-1] or stem) for stem in stems]


def without_accents(text: str) -> str:
    return text if text.isascii() else ACCENTS.sub("", unicodedata.normalize("NFD", text))


def may_match(record: dict, roots: list[str]) -> bool:
    text = without_accents(f"{record['user']} {record['assistant']}").lower()
    return all(root in text for root in roots)


def indexed(turns: list[dict], words: list[str]) -> list[int]:
    with sqlite3.connect(":memory:") as connection:
        connection.execute(INDEX)
        connection.executemany("INSERT INTO turns (rowid, said, replied) VALUES (?, ?, ?)",
                               [(number, turn["user"], turn["assistant"]) for number, turn in enumerate(turns)])
        rows = connection.execute("SELECT rowid FROM turns WHERE turns MATCH ? ORDER BY rowid",
                                  (" ".join(f'"{word}"' for word in words),)).fetchall()
    return [row[0] for row in rows]


def plainly_matched(turns: list[dict], words: list[str]) -> list[int]:
    return [number for number, turn in enumerate(turns) if all(word in f"{turn['user']} {turn['assistant']}".casefold() for word in words)]


def matching(turns: list[dict], words: list[str]) -> list[int]:
    try:
        return indexed(turns, words)
    except sqlite3.OperationalError:
        return plainly_matched(turns, words)


@dataclass
class Search:
    words: list[str]
    roots: list[str]
    left: object
    found: list[dict] = field(default_factory=list)
    checked: int = 0
    looked_through: int = 0

    def has_enough(self) -> bool:
        return len(self.found) >= MOST_FOUND

    def goes_on(self) -> bool:
        return not self.has_enough() and self.checked < MOST_CHECKED


def look_through(config: dict, search: Search, own: list[dict]) -> None:
    likely = [record for record in own if may_match(record, search.roots)]
    turns = [as_shown(config, record) for record in likely]
    for number in matching(turns, search.words) if turns else ():
        search.checked += 1
        if may_be_shown(likely[number], search.left):
            search.found.append(turns[number])
        if search.has_enough():
            return


def searched(config: dict, words: list[str]) -> tuple[list[dict], dict[str, str], int]:
    search, kept = Search(words, roots_of(words), recall_left_out.left_out()), archive.replayable_records(config)
    newest, all_read, oldest = islice(kept, MOST_READ), 0, {}
    while read := list(islice(newest, READ_AT_ONCE)):
        own = list(filter(is_our_own, read))
        all_read += len(read)
        if search.goes_on():
            look_through(config, search, own)
            search.looked_through = all_read
        chats = {turn["chat"] for turn in search.found if turn.get("chat")}
        for record in own:
            if record.get("chat") in chats:
                oldest.setdefault(record["chat"], deque(maxlen=OPENINGS_TRIED)).append(record)
    reached = all_read if search.has_enough() else search.looked_through
    has_older = reached < all_read or next(kept, None) is not None
    return search.found, openings(oldest, search.left), reached if has_older else 0


def piece(turn: dict, words: list[str]) -> str:
    stems = [word[:max(4, len(word) - 3)] for word in words]
    text = next((text for text in (turn["user"], turn["assistant"]) if any(stem in text.casefold() for stem in stems)), turn["user"])
    first = min((place for stem in stems if (place := text.casefold().find(stem)) >= 0), default=0)
    start = max(0, first - PIECE_CHARS // 3)
    cut = text[start:start + PIECE_CHARS]
    who = "You" if text is turn["user"] else "I"
    return f'{who} said: "{"..." if start else ""}{cut}{"..." if start + PIECE_CHARS < len(text) else ""}"'


def openings(oldest: dict[str, deque], left) -> dict[str, str]:
    first = {chat: next((record for record in reversed(records) if may_be_shown(record, left)), None) for chat, records in oldest.items()}
    return {chat: said_in(record)[:OPENING_CHARS] for chat, record in first.items() if record}


def day_of(turn: dict) -> str:
    try:
        return f"{datetime.fromisoformat(turn['time']):%-d %b %Y, %H:%M}"
    except ValueError:
        return "No date"


def line_for(turn: dict, words: list[str], began: dict[str, str]) -> str:
    opening = began.get(turn.get("chat"))
    chat = f', in the chat that began "{opening}"' if opening else ""
    return auto_ask.inert(f"- {day_of(turn)}{chat}. {piece(turn, words)}")


def reply(config: dict, asked: str) -> str:
    words = words_in(asked)
    if not words:
        return NOTHING
    try:
        found, began, only_newest = searched(config, words)
    except OSError:
        return CANT_LOOK
    answer = FOUND.format(lines="\n".join(line_for(turn, words, began) for turn in found)) if found else NOTHING
    return answer + (ONLY_THE_NEWEST.format(count=only_newest) if only_newest else "")
