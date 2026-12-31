import re

import passed_on

NOT_TYPED = "not_typed"
VOUCHED_FOR = "own_words"
NOT_THEIR_OWN_MARKS = (NOT_TYPED, passed_on.PASSED_ON_FIELD, "pasted", "attached", "quoted")
CONTEXT_START = re.compile("<context>", re.IGNORECASE)
CONTEXT_END = re.compile("</context>", re.IGNORECASE)
CARRIED_TAGS = [(re.compile(rf"<{tag}\b", re.IGNORECASE), re.compile(rf"</{tag}>", re.IGNORECASE)) for tag in ("file", "context", "screen")]
CARRIED_MARKS = ("<file", "</file", "<context", "</context", "<screen", "</screen", "(the user attached")
BATTERY_NOTE = re.compile(r"\n\n<context>the phone is at \d{1,3}% battery(?: and charging| and plugged in|, not charging)</context>\Z")
LEADS_BEFORE_TYPED_WORDS = (
    "(Mid-job correction from me, sent while you were working. Act on it now, in this same job, then carry on:)",
    "(I sent this while you were working; take it into account from here:)")
PROGRAM_OPENINGS = (
    "(I ran `", "(I added this note", "(I undid your last", "(I put back the change", "(I brought the copy's", "(I threw away the copy's",
    "(Added by a", "(You are now working in", "(ArtyCode", "(The model did not write", "[Program notice", "[ArtyCode",
    "[The user stopped", "[Search results", "[What the picture shows", "Carry on from this summary", "Summary of our conversation",
    "Carry on with", "Carry on. Program notice", "The conversation got too long", "The conversation is long",
    "The request you are working on", "Your checklist", "Changes and commands that already ran", "The end of the last command's output",
    "The file you changed last", "The full conversation up to here", "The whole of ", "The part of ", "Records from this session",
    "Files changed:", "Latest tool results", "Before you finish (", "Rule check:", "You changed files but ran nothing",
    "Your last test run", "Your last reply was", "Your edits", "ArtyCode check", "Done contract", "The saved plan still",
    "You are building from a saved plan", "Build from saved plan", "Original request:", "A Stop hook asked", "A SubagentStop hook asked",
    "Result of ", "Contents of ", "Write a handoff note for yourself", "You have made the same tool calls",
    "You haven't changed anything since", "Error: ", "This project's review checklist follows", "Project map (",
    "Learned about this repo", "The user approved the plan", "The user didn't allow", "A Discord message from",
    "(Look at my browser with", passed_on.HEADING, passed_on.FOR_THE_OWNER)
PROGRAM_OPENING = re.compile(rf"^[ \t]*(?:{'|'.join(map(re.escape, PROGRAM_OPENINGS))})", re.MULTILINE | re.IGNORECASE)
APP_CUE = re.compile(r"\((?:back at the computer|calling you|been in [^\n]{1,200} a while)\)")
MOST_TYPED_CHARS = 2000
MOST_TYPED_LINES = 12
TAG = re.compile(r"</?[a-z][\w:-]*(?:\s[^<>]*)?/?>", re.IGNORECASE)
UNTYPED_CHARACTER = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]")
LINE_A_PROGRAM_STARTS = re.compile(r"\s*(?:[\"#%()*+\-<=>\[\]^_`{|}~\u2013\u2014\u201c\u2022\u2026\u2500-\u25ff]|\$\s|\d+\s*[.):|]\s|\d+\s{2,})")
WHOLLY_QUOTED = re.compile(r"\s*([\"'`\u201c\u2018]).*[\"'`\u201d\u2019]\s*", re.DOTALL)
HEADING_WITH_A_BODY = re.compile(r":[)\]*_`]*[ \t]*\n\s*\S")
LABEL = re.compile(r"^[^:\n]{1,100}:(?=\s|$)", re.MULTILINE)
MOST_LABELS = 1
PROGRAM_WORD = re.compile(
    r"\b(?:output|stdout|stderr|results?|returned|printed|contents?|files?|filename|folder|path|summary|summar(?:ised|ized)|recap|transcript\w*|"
    r"transcribed|select(?:ed|ion)|clipboard|copied|pasted|page|url|screen|screenshot|window|tab|context|notes?|"
    r"memory|memories|quot(?:e|ed|ing)|forwarded|repl(?:y|ied|ying)|messages?|hook|system|assistant|user|attached|attachments?|logs?|command|"
    r"terminal|exit code|ran|says?|said|wrote|subject|document|email|e-mail|voice|audio|recording|caption|"
    r"history|conversation|chat|calendar|events?|reminders?|data|info|information|details|instructions?|notice|"
    r"added|background|earlier|previous(?:ly)?|so far)\b", re.IGNORECASE)
FIELD_NAME = re.compile(r"\W*(?:from|to|sent|date|title|website|tool|function|re)\W*", re.IGNORECASE)
ABOUT_THE_USER = re.compile(
    r"(?:^|(?<=[.!?]\s))\s*(?:the |this |your )?(?:user|person|owner|human)(?:'s)?\s+\w"
    r"|\b(?:clipboard|selected text|command output|tool result|conversation so far|previous conversation|earlier conversation|"
    r"voice note|transcript)\b", re.IGNORECASE | re.MULTILINE)


def without_context_blocks(text: str) -> str:
    kept, at = [], 0
    while (start := CONTEXT_START.search(text, at)) and (end := CONTEXT_END.search(text, start.end())):
        kept.append(text[at:start.start()].rstrip("\n"))
        at = end.end()
    return "".join([*kept, text[at:]])


def around_the_block(piece: str, opening: re.Pattern, closing: re.Pattern) -> list[str]:
    start = opening.search(piece)
    inside = piece.find(">", start.end()) + 1 if start else 0
    ends = [end.end() for end in closing.finditer(piece, inside)] if inside else []
    return [piece[:start.start()], piece[ends[-1]:]] if ends else [piece]


def outside_the_blocks(text: str) -> str:
    return "\n".join(pieces_outside_the_blocks(text or ""))


def pieces_outside_the_blocks(text: str) -> list[str]:
    pieces = [text]
    for opening, closing in CARRIED_TAGS:
        pieces = [part for piece in pieces for part in around_the_block(piece, opening, closing)]
    return pieces


def without_the_lead(text: str) -> str:
    text = text.lstrip()
    for lead in LEADS_BEFORE_TYPED_WORDS:
        text = text.removeprefix(lead)
    return text


def looks_put_together(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    if len(text) > MOST_TYPED_CHARS or len(lines) > MOST_TYPED_LINES or "```" in text:
        return True
    labels = LABEL.findall(text)
    return bool(UNTYPED_CHARACTER.search(text) or TAG.search(text) or HEADING_WITH_A_BODY.search(text) or ABOUT_THE_USER.search(text)
                or WHOLLY_QUOTED.fullmatch(text) or len(labels) > MOST_LABELS or any(map(PROGRAM_WORD.search, labels))
                or any(FIELD_NAME.fullmatch(label) for label in labels)
                or any(map(LINE_A_PROGRAM_STARTS.match, lines)))


def typed_words(text: str, is_vouched_for: bool = False) -> list[str]:
    pieces = pieces_outside_the_blocks(without_the_lead(BATTERY_NOTE.sub("", text or "")))
    if any(mark in piece.lower() for piece in pieces for mark in CARRIED_MARKS):
        return []
    typed = []
    for piece in pieces:
        carried = PROGRAM_OPENING.search(piece)
        typed.append(piece[:carried.start()] if carried else piece)
        if carried:
            break
    typed = [piece.strip() for piece in typed if piece.strip()]
    return [] if not is_vouched_for and any(map(looks_put_together, typed)) else typed


def typed_in_unmarked(texts: list[str]) -> list[str]:
    whole = "\n".join(texts)
    typed = typed_words(whole)
    if len(texts) < 2:
        return typed
    return [text.strip() for text in texts if text.strip()] if typed == [whole.strip()] else []


def typed_in_parts(parts: list, flag) -> list[str]:
    unmarked, marked = [], []
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get("text"), str):
            continue
        part_flag = flag if part.get(NOT_TYPED) is None else part[NOT_TYPED]
        if part_flag is None:
            unmarked.append(part["text"])
        elif part_flag is False:
            marked += typed_words(part["text"], is_vouched_for=True)
    return marked + typed_in_unmarked(unmarked)


def words_of(message: dict) -> list[str]:
    if message.get("role") != "user" or message.get(passed_on.PASSED_ON_FIELD):
        return []
    content, flag = message.get("content"), message.get(NOT_TYPED)
    if flag is not None and flag is not False:
        return []
    if isinstance(content, list):
        return typed_in_parts(content, flag)
    return typed_words(content, is_vouched_for=flag is False)


def is_marked_not_their_own(item: dict) -> bool:
    return any(item.get(mark) is not None and item[mark] is not False for mark in NOT_THEIR_OWN_MARKS)


def is_own_text_part(part) -> bool:
    return isinstance(part, dict) and part.get("type", "text") == "text" and bool(str(part.get("text") or "").strip()) \
        and not is_marked_not_their_own(part)


def only_typed_text(message: dict) -> str:
    if message.get("role") != "user" or is_marked_not_their_own(message):
        return ""
    content = message.get("content")
    parts = content if isinstance(content, list) else [{"text": content}]
    own = [part["text"] for part in parts if is_own_text_part(part)]
    typed = typed_words(own[0]) if len(own) == 1 else []
    return typed[0] if len(typed) == 1 else ""


def without_the_mark(message: dict) -> dict:
    return {key: value for key, value in message.items() if key not in (NOT_TYPED, VOUCHED_FOR)}


def in_each_message(messages: list[dict]) -> list[list[str]]:
    return [words_of(message) for message in messages if message.get("role") == "user"]


def is_an_app_cue(text: str) -> bool:
    return bool(APP_CUE.fullmatch(without_context_blocks(text).strip()))
