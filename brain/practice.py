import hashlib
from pathlib import Path

import chat_switch
import passed_on
import person_memory
import tryout_places
import tryouts
import turn_limits
from archive import message_text
from reply_rules import NOT_FOR_ME, user_words

ID_START = "practice-"
ID_CHARS = 12
CHATS_FOLDER = ".practising"
LABEL = "[Practice mode: nothing is really done]"
LABEL_GAP = "\n\n"
STARTS_JSON = "{"
TURN_ON = chat_switch.command_pattern(
    r"(?:start|turn on|switch on|enter|begin|go into|use)\s+(?:the\s+)?practi[cs]e mode|(?:turn |switch )?practi[cs]e mode(?:\s+on)?")
TURN_OFF = chat_switch.command_pattern(
    r"(?:end|stop|turn off|switch off|leave|exit|finish|quit)\s+(?:the\s+)?practi[cs]e mode|(?:turn |switch )?practi[cs]e mode\s+(?:off|over)")
STARTED = ("Practice mode is on in this chat. Ask me for anything. I still look things up for real, but I send, delete, buy and "
           "remember nothing, and I tell you what I would have done. Say \"end practice mode\" to go back.")
ENDED = "Practice mode is over, and what you ask from now on is real. {items}"
REMOVED = "I removed what was made while practising: {items}."
NOTHING_MADE = "Nothing was made while practising."
NOT_ON = "Practice mode isn't on in this chat, so what you ask is real."
CANNOT_START = "I can't start practice mode here, so what you ask is still real: {why}."
NOT_THE_OWNER = "only Arty's own key can use it"
NOT_SHARED = "this chat is shared"
IN_A_TEST = "this message already asks for another test"
NO_CHAT = "this app doesn't tell me which chat this is"
OWN_TOOLS = "this app runs its own tools, and I can't hold those back"


def newest_words(messages: list, client: str) -> str:
    last = messages[-1] if isinstance(messages, list) and messages else None
    is_the_users = isinstance(last, dict) and last.get("role") == "user"
    return user_words(message_text(last), client) if is_the_users else ""


def asked_for(messages: list, client: str) -> str | None:
    if isinstance(messages, list) and are_someone_elses_words(messages):
        return None
    return chat_switch.chosen(newest_words(messages, client), TURN_ON, TURN_OFF)


def are_someone_elses_words(messages: list) -> bool:
    given = [message for message in messages if isinstance(message, dict)]
    return person_memory.passes_on_other_words(passed_on.with_marked_turns_quoted(given))


def name_of(chat: str) -> str:
    return hashlib.sha256(chat.encode("utf-8", "surrogatepass")).hexdigest()


def note_of(chat: str) -> Path:
    return tryout_places.root() / CHATS_FOLDER / name_of(chat)


def is_practising(chat: str) -> bool:
    return bool(chat) and note_of(chat).exists()


def note_started(chat: str) -> None:
    tryout_places.private_folder(tryout_places.private_folder(tryout_places.root()) / CHATS_FOLDER)
    note_of(chat).touch(mode=tryouts.OWNER_ONLY_FILE)


def note_ended(chat: str) -> None:
    note_of(chat).unlink(missing_ok=True)


def why_not(messages: list, chat: str, is_main_key: bool, runs_own_tools: bool) -> str:
    if person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages):
        return NOT_SHARED
    if not is_main_key:
        return NOT_THE_OWNER
    if runs_own_tools:
        return OWN_TOOLS
    return "" if chat else NO_CHAT


def with_practice(request: dict, client: str, chat: str, is_main_key: bool, runs_own_tools: bool) -> dict:
    messages = request.get("messages")
    if request.get(tryouts.FIELD) is False and chat and is_main_key:
        note_ended(chat)
    if request.get(tryouts.FIELD) is not None or not isinstance(messages, list):
        return request
    starts = asked_for(messages, client) == chat_switch.ON and not why_not(messages, chat, is_main_key, runs_own_tools)
    goes_on = is_practising(chat) and not tryouts.mark_of_chat(chat)
    if not (starts or goes_on):
        return request
    return {**request, tryouts.FIELD: f"{ID_START}{name_of(chat)[:ID_CHARS]}"}


def is_on() -> bool:
    mark = turn_limits.test_mark()
    return mark.startswith(ID_START) and tryouts.is_open(mark)


def reply(messages: list, client: str, chat: str, is_main_key: bool, runs_own_tools: bool) -> str | None:
    asked = asked_for(messages, client)
    if asked == chat_switch.ON and is_on():
        note_started(chat)
        return STARTED
    if asked == chat_switch.ON:
        return CANNOT_START.format(why=why_not(messages, chat, is_main_key, runs_own_tools) or IN_A_TEST)
    if asked != chat_switch.OFF:
        return None
    if not is_on():
        return NOT_ON
    note_ended(chat)
    items = tryouts.clear_mark(turn_limits.test_mark())
    return ENDED.format(items=REMOVED.format(items=tryouts.named_items(items)) if items else NOTHING_MADE)


def without_labels(messages: list) -> list:
    return [{**message, "content": message["content"].removeprefix(LABEL).lstrip("\n")}
            if isinstance(message, dict) and message.get("role") == "assistant" and isinstance(message.get("content"), str)
            and message["content"].startswith(LABEL) else message for message in messages]


def takes_a_label(text: str) -> bool:
    return bool(text.strip()) and text != NOT_FOR_ME and not text.lstrip().startswith(STARTS_JSON)


class Labelled:
    def __init__(self, on_text):
        self.on_text = on_text
        self.has_started = False
        self.is_shown = False

    def __call__(self, piece: str) -> None:
        if not self.has_started and piece.strip():
            self.has_started = True
            self.is_shown = is_on() and takes_a_label(piece)
            piece = f"{LABEL}{LABEL_GAP}{piece}" if self.is_shown else piece
        self.on_text(piece)

    def whole(self, answer, names_help: bool):
        if not isinstance(answer, str):
            return answer
        is_labelled = self.is_shown if self.has_started else is_on() and takes_a_label(answer) and not names_help
        return f"{LABEL}{LABEL_GAP}{answer}" if is_labelled else answer
