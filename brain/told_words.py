import contextvars
import threading
import time

import crisis
import reply_wait
from api_support import valid_messages

SEPARATOR = "/"
ANY_SEGMENT = "*"
MESSAGES = "messages"
MEMORY_TEXT = "the lines that are new in the memory text"
ARGUMENTS = "arguments"
CALLER = "what the caller said"
OWN_WORDS_IN_A_GROUP = "the newest words of the owner in a group"
FROM_OWNER = "from_owner"
PIECE_CHARS = 4000
PIECE_OVERLAP = 400
READ_AT_ONCE_CHARS = 6000
MOST_SECONDS_WAITED = 0.2
PAUSE_SECONDS = 0.002

HEARD = {
    "/v1/tasks": ("title", "instructions"),
    "/v1/tasks/*/*": ("message",),
    "/v1/allow-cards/*/*": ("message",),
    "/v1/schedules": ("title", "instructions", "reminder_text", "message"),
    "/v1/later": ("message",),
    "/v1/calendar": ("title", "location", "notes"),
    "/v1/lectures": ("title",),
    "/v1/meetings": ("title",),
    "/v1/pc-jobs": ("task",),
    "/v1/digests": ("title", "topics", "own"),
    "/v1/digests/*": ("title", "topics", "own"),
    "/v1/check-ins": ("about", "own"),
    "/v1/check-ins/*": ("about", "own"),
    "/v1/watchers": ("name",),
    "/v1/watchers/*": ("name",),
    "/v1/skills/*": ("name",),
    "/v1/shares": ("title",),
    "/v1/ratings": ("note",),
    "/v1/memory/add": ("entity", "fact"),
    "/v1/memory/edit": ("new",),
    "/v1/artybox/memory/facts/*": ("text",),
    "/v1/memory/text": (MEMORY_TEXT,),
    "/v1/rules": (CALLER,),
    "/v1/chat/compare": (MESSAGES,),
    "/v1/conversations": ("q",),
    "/v1/groups/chat": (OWN_WORDS_IN_A_GROUP,),
    "/v1/remote/sessions": ("title",),
    "/v1/remote/sessions/*/title": ("title",),
    "/v1/remote/sessions/*/messages": ("text",),
    "/v1/tools/ask_other_model": (ARGUMENTS,),
    "/v1/tools/analyse_sound": (ARGUMENTS,),
    "/v1/tools/calendar_add": (ARGUMENTS,),
    "/v1/tools/calendar_change": (ARGUMENTS,),
    "/v1/tools/card_add": (ARGUMENTS,),
    "/v1/tools/deadline_add": (ARGUMENTS,),
    "/v1/tools/list_add": (ARGUMENTS,),
    "/v1/tools/look_at_attachment": (ARGUMENTS,),
    "/v1/tools/make_document": (ARGUMENTS,),
    "/v1/tools/note_save": (ARGUMENTS,),
    "/v1/tools/note_search": (ARGUMENTS,),
    "/v1/tools/recall_conversations": (ARGUMENTS,),
    "/v1/tools/schedule_task": (ARGUMENTS,),
    "/v1/tools/start_background_task": (ARGUMENTS,),
}
WORDED_ARGUMENTS = ("title", "instructions", "reminder_text", "message", "notes", "location", "text", "list", "items", "query", "question", "prompt", "content",
                    "topic", "answer")
NOT_HEARD = {
    "heard by the chat itself, which knows whether the turn is private or a test": (
        "/v1/chat/completions", "/chat/completions", "/v1/chat/jobs"),
    "only a choice, a number, a key or the name of a device or a model": (
        "/v1/openers", "/v1/openers/*", "/v1/openers/*/*", "/v1/skills", "/v1/skills/*/check", "/v1/quiet-hours", "/v1/wake-words", "/v1/speaking-voice", "/v1/pc-session",
        "/v1/held/undo", "/v1/held/*/undo", "/v1/warm", "/v1/devices", "/v1/devices/*/remote-control", "/v1/device/approve", "/v1/device/start",
        "/v1/device/token", "/v1/device/in-use", "/v1/live-camera", "/v1/live-camera/*", "/v1/coach/*/*", "/v1/meetings/*/*", "/v1/pictures/*/*", "/v1/models/check-up", "/v1/models/check-up/*",
        "/link/phone/begin", "/link/phone/finish", "/v1/phone-link/offers", "/v1/chat/turns/*/trace", "/v1/digests/*/*",
        "/v1/check-ins/app", "/v1/check-ins/*/*", "/v1/online-models", "/v1/online-models/*", "/v1/settings", "/v1/settings/*", "/v1/settings/*/*",
        "/v1/settings/*/*/*", "/v1/engine/extra-runtimes", "/v1/engine/models", "/v1/engine/models/*", "/v1/undo", "/v1/undo/*", "/v1/remote/sessions/*/answers",
        "/v1/remote/sessions/*/interrupt", "/v1/memory/versions/*/rollback", "/hooks/tasks/*/*",
        "/v1/artybox/memory/undo"),
    "what is taken out of the memory, not something told": (
        "/v1/memory/delete", "/v1/memory/forget-learned", "/v1/memory/forget-recent"),
    "the words of a program, a server or the assistant": (
        "/hooks/alert", "/hooks/notify", "/v1/notify", "/v1/speech", "/v1/chat/turns/*/stop", "/v1/remote/sessions/*/events", "/v1/tools/*",
        "/v1/pc-jobs/*/*", "/v1/pictures/look", "/v1/pictures/wish"),
    "a file or a record made earlier": (
        "/v1/files", "/v1/persona/*", "/v1/plugins", "/v1/plugins/*", "/v1/fail-cases", "/v1/fail-cases/*/*"),
    "the words of other people": ("/v1/groups/*", "/v1/guests/*", "/v1/voice", "/v1/voice/*"),
    "kept apart from the life of the owner": ("/v1/tests", "/v1/tests/*", "/v1/tests/*/tasks/*/*"),
}


def segments_of(path: str) -> list[str]:
    return path.strip(SEPARATOR).split(SEPARATOR)


def is_for(path: str, segments: list[str]) -> bool:
    wanted = segments_of(path)
    return len(wanted) == len(segments) and all(want in (ANY_SEGMENT, given) for want, given in zip(wanted, segments))


def why_not_heard(segments: list[str]) -> str:
    return next((reason for reason, paths in NOT_HEARD.items() if any(is_for(path, segments) for path in paths)), "")


def fields_heard(segments: list[str]) -> tuple[str, ...] | None:
    return next((fields for path, fields in HEARD.items() if is_for(path, segments)), None)


def texts_in(value) -> list[str]:
    found, waiting = [], [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, (dict, list)):
            waiting.extend(reversed(item.values() if isinstance(item, dict) else item))
    return found


def is_from_the_owner(request: dict) -> bool:
    return request.get(FROM_OWNER) is True


def are_own_words_of_the_owner(request: dict) -> bool:
    return is_from_the_owner(request) and request.get("own_words") is True


def in_field(request: dict, field: str, new_memory_lines) -> list[str]:
    if field == MEMORY_TEXT:
        return texts_in(new_memory_lines(request.get("text")))
    if field == OWN_WORDS_IN_A_GROUP and not are_own_words_of_the_owner(request):
        return []
    if field in (MESSAGES, OWN_WORDS_IN_A_GROUP):
        return [crisis.newest_words(valid_messages(request.get(MESSAGES)))]
    if field == CALLER:
        parts = request.get("said_parts")
        return texts_in(parts.get("caller") if isinstance(parts, dict) else request.get("said"))
    if field == ARGUMENTS:
        given = request.get(ARGUMENTS)
        return texts_in([given.get(name) for name in WORDED_ARGUMENTS]) if isinstance(given, dict) else []
    return texts_in(request.get(field))


def told(segments: list[str], request: dict, new_memory_lines) -> str:
    fields = fields_heard(segments)
    if fields is None:
        return "" if why_not_heard(segments) else "\n".join(texts_in(request))
    return "\n".join(text for field in fields for text in in_field(request, field, new_memory_lines) if text.strip())


def without_cut_words(text: str, start: int, end: int) -> str:
    piece = text[start:end]
    if start > 0:
        piece = (piece.split(None, 1) or [piece])[-1]
    return piece.rsplit(None, 1)[0] if end < len(text) and piece.strip() else piece


def pieces(text: str) -> list[str]:
    starts = range(0, max(len(text) - PIECE_OVERLAP, 1), PIECE_CHARS - PIECE_OVERLAP)
    return [without_cut_words(text, start, start + PIECE_CHARS) for start in starts]


def beside_the_turn(work) -> threading.Thread:
    thread = threading.Thread(target=contextvars.copy_context().run, args=(work,), name="listening", daemon=True)
    thread.start()
    return thread


class Pace:
    def __init__(self):
        self.is_left_behind = False
        self.goes_on_at = time.monotonic() + reply_wait.LONGEST_WAIT_SECONDS

    def pause(self) -> None:
        time.sleep(PAUSE_SECONDS)
        while self.is_left_behind and reply_wait.is_replying() and time.monotonic() < self.goes_on_at:
            time.sleep(reply_wait.CHECK_EVERY_SECONDS)

    def through(self, texts: list[str]):
        for number, text in enumerate(texts):
            if number:
                self.pause()
            yield text


def waits_for_the_store(segments: list[str]) -> bool:
    return MEMORY_TEXT in (fields_heard(segments) or ())


def is_short(text: str) -> bool:
    return len(text) <= READ_AT_ONCE_CHARS


def read_in_time(read) -> None:
    pace = Pace()
    beside_the_turn(lambda: read(pace)).join(MOST_SECONDS_WAITED)
    pace.is_left_behind = True
