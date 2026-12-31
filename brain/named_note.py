import logging
import re
import sqlite3

import auto_ask
import kept_origin
import message_source
import personal
import private_saves
import prompting
import risky_plan
import turn_sources
import who_typed

log = logging.getLogger("brain")

TOOL, FINDS_NOTES, SAVES_A_NOTE = "note_delete", "note_search", "note_save"
KEEPS_ENTRIES = frozenset({"list_add", "calendar_add", "calendar_change"})
KEEPS_WORDS = KEEPS_ENTRIES | {SAVES_A_NOTE}
SHOWN_NOTE_CHARS = 80
SHOWN_NUMBER = re.compile(r"^#(\d+) \(", re.MULTILINE)
DELETION = re.compile(r"\b(?:delete|remove|bin|erase|scrap|get rid of|throw away)\b(?P<what>(?=[^.!?;\n]*\bnotes?\b)[^.!?;\n]*)", re.IGNORECASE)
ONLY_ASKS = re.compile(r"\b(?:if|unless|whether|what|how|why|who|which|happens?|should|would(?! you\b)|did|does|do (?:i|you|we)|"
                       r"(?:can|could|may|might|must|shall) (?:i|we)|(?:when(?:ever)?|before) (?:i|you|we)|(?:is|are|was|were) (?:it|i|you|we))\b",
                       re.IGNORECASE)
WONDERS = re.compile(r"\b(?:if|whether|happens?|should)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?;\n]")
NUMBERS = re.compile(r"(?:#|\bnotes?\b|\bnumbers?\b)[\s#]*(?:numbers?\s*)?(?P<listed>\d+(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)#?\d+)*)", re.IGNORECASE)
WHAT_ENDS = re.compile(r",|\b(?:and|then|but)\b", re.IGNORECASE)
SAYS_NOTHING_OF_A_NOTE = frozenset("a an the my our your that this one i me it about on of for with from in to at is was note notes please".split())


def deletions_in(request: str) -> list[str]:
    said = risky_plan.said_by_the_owner(request)
    return [found["what"] for found in DELETION.finditer(said) if not is_only_asked_about(said, found)]


def is_only_asked_about(said: str, deletion: re.Match) -> bool:
    before = SENTENCE_END.split(said[:deletion.start()])[-1]
    is_a_question = said[deletion.end():deletion.end() + 1] == "?"
    return bool(ONLY_ASKS.search(WHAT_ENDS.split(before)[-1]) or is_a_question and WONDERS.search(before))


def numbers_in(what: str) -> set[int]:
    found = NUMBERS.search(what)
    return {int(number) for number in re.findall(r"\d+", found["listed"])} if found else set()


def best_fits(what: str, notes: dict[int, str]) -> set[int]:
    wanted = auto_ask.words_in(WHAT_ENDS.split(what, maxsplit=1)[0]) - SAYS_NOTHING_OF_A_NOTE
    shared = {number: len(wanted & auto_ask.words_in(text)) for number, text in notes.items()}
    most = max(shared.values(), default=0)
    fitting = {number for number, count in shared.items() if count == most}
    return fitting if most and len(fitting) == 1 else set()


def named_in(request: str, notes: dict[int, str]) -> set[int]:
    return set().union(*(numbers_in(what) or best_fits(what, notes) for what in deletions_in(request)))


def has_read_more_than_notes(now: auto_ask.Situation) -> bool:
    return bool(turn_sources.outside_kinds([name for name in now.names() if name != FINDS_NOTES], now.rules))


def holds_a_quote(now: auto_ask.Situation) -> bool:
    return now.holds_a_quote or any(who_typed.split(message).quotes for message in now.messages if message.get("role") == "user")


def takes_words_from_recent_chats(given: str, now: auto_ask.Situation) -> bool:
    recent = now.remembered.partition(prompting.RECENT_HEADING)[2]
    return bool(kept_origin.telling_words(given) & kept_origin.telling_words(recent) - auto_ask.typed_words(now))


def saves_outside_text(name: str, arguments: dict, now: auto_ask.Situation) -> bool:
    if name in KEEPS_ENTRIES:
        given = " ".join(str(part.value) for part in message_source.arguments_fields(arguments))
        may_be_steered = now.is_passed_on or now.is_a_job or bool(auto_ask.looking_at(arguments, now).outside()) or holds_a_quote(now) \
            or takes_words_from_recent_chats(given, now)
        return may_be_steered and auto_ask.says_more_than_the_user(given, now)
    return name == SAVES_A_NOTE and has_read_more_than_notes(now) and auto_ask.says_more_than_the_user(arguments.get("text"), now)


def holds_outside_text(numbers: set[int]) -> bool:
    try:
        return bool(numbers & personal.notes_from_outside())
    except sqlite3.Error:
        log.exception("could not read where the notes came from, so they count as outside text")
        return bool(numbers)


def note_what_was_shown(context: dict, shown: str) -> None:
    if holds_outside_text({int(number) for number in SHOWN_NUMBER.findall(shown)}):
        turn_sources.note_outside_note(context)


def shown_note(text: str) -> str:
    words = " ".join(text.split())
    return words if len(words) <= SHOWN_NOTE_CHARS else f"{words[:SHOWN_NOTE_CHARS]}..."


def question_about(number: int, request: str) -> str | None:
    try:
        notes = personal.notes_by_number()
    except sqlite3.Error:
        log.exception("could not read the notes, so deleting note %s asks", number)
        return f"deleting note #{number}"
    if number not in notes or number in named_in(request, notes):
        return None
    return f'deleting note #{number} ("{shown_note(notes[number])}")'


def reason(arguments: dict, now: auto_ask.Situation) -> str | None:
    number = personal.note_number(arguments.get("note_id"))
    if not number or not has_read_more_than_notes(now):
        return None
    asked = question_about(number, private_saves.request_behind(list(now.own_words)))
    return auto_ask.inert(asked) + auto_ask.AFTER_READING if asked else None
