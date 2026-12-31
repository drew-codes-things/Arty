import json
import re
from datetime import datetime

import connections
import crisis_known
import crisis_replies
import crisis_turn
import crisis_words
import help_first
import quick_first
import safety
import turn_limits
import turn_manner

from archive import message_text
from beside_files import said_or_shown
from data_shape import FIELDS_FOR_TEXT
from reply_rules import NOT_FOR_ME, user_words

HEAVY_HOURS = 24
MOST_LINES_BEFORE = 3
MOST_WORDS_OF_A_LINE = 12
FEWEST_DIGITS_OF_A_HELP_LINE = 5
HELP_FOR_YOU = "You don't have to carry this on your own: {help}"
JSON_REPLY = re.compile(r"(?P<before>\s*(?:```(?:json)?\s*\n)?)(?P<json>[\[{].*[\]}])(?P<after>\s*(?:\n```)?\s*)", re.DOTALL)
JSON_STARTS = ("{", "[", "```")
PHONE_NUMBER = re.compile(r"\d(?: ?\d)+")


def is_a_finished_reply(message: dict) -> bool:
    return message.get("role") == "assistant" and not message.get("tool_calls") and bool(message_text(message).strip())


def messages_answered(messages: list) -> int:
    return next((index + 1 for index in range(len(messages) - 1, -1, -1) if is_a_finished_reply(messages[index])), 0)


def newest_words(messages: list, client: str = "") -> str:
    said = [user_words(said_or_shown(message), client) for message in messages[messages_answered(messages):] if message.get("role") == "user"]
    return "\n".join(text for text in said if text)


def earlier_words(messages: list) -> str:
    return "\n".join(said_or_shown(message) for message in messages[:messages_answered(messages)] if message.get("role") in ("user", "assistant"))


def recent_words(messages: list, client: str = "") -> str:
    newest = newest_words(messages, client)
    said = [newest] if newest.strip() else []
    for message in reversed(messages[:messages_answered(messages)]):
        if not said or len(said) > MOST_LINES_BEFORE or len(said[0].split()) > MOST_WORDS_OF_A_LINE or safety.is_a_reply_to_danger(message_text(message)):
            break
        if message.get("role") == "user":
            said.insert(0, user_words(said_or_shown(message), client))
    return "\n".join(text for text in said if text)


def heard(messages: list, client: str = "") -> str:
    return crisis_words.level_after(newest_words(messages, client), earlier_words(messages))


def help_line_number(crisis_help: str) -> str:
    numbers = (found.replace(" ", "") for found in PHONE_NUMBER.findall(crisis_help))
    return next((number for number in numbers if len(number) >= FEWEST_DIGITS_OF_A_HELP_LINE), "")


def names_the_help(text: str, crisis_help: str) -> bool:
    if number := help_line_number(crisis_help):
        return number in text.replace(" ", "")
    return " ".join(crisis_help.split()) in " ".join(text.split())


def was_named_before(messages: list, crisis_help: str) -> bool:
    return any(message.get("role") == "assistant" and names_the_help(message_text(message), crisis_help) for message in messages)


def adds_the_help(level: str, messages: list, crisis_help: str | None) -> bool:
    is_beside_an_answer = bool(level) and level not in safety.FIXED_REPLIES and not turn_limits.wants_data()
    return is_beside_an_answer and not was_named_before(messages, crisis_help or safety.DEFAULT_CRISIS_HELP)


def is_no_reply(answer: str) -> bool:
    return not answer.strip() or answer.strip() == NOT_FOR_ME


def data_in(answer: str) -> dict | list | None:
    found = JSON_REPLY.fullmatch(answer)
    try:
        return json.loads(found["json"]) if found else None
    except (ValueError, RecursionError):
        return None


def is_json_nobody_asked_for(answer: str) -> bool:
    return not turn_limits.wants_data() and data_in(answer) is not None


def with_the_line(answer: str, line: str) -> str:
    return with_changed_text(answer, lambda text: f"{text.rstrip()}\n\n{line}")


def with_words_first(answer: str, words: str) -> str:
    return with_changed_text(answer, lambda text: f"{words}\n\n{text.lstrip()}")


def with_changed_text(answer: str, changed) -> str:
    told = data_in(answer) if turn_limits.wants_data() else None
    if not isinstance(told, dict | list):
        return changed(answer)
    if not isinstance(told, dict):
        return answer
    if (field := next((name for name in FIELDS_FOR_TEXT if isinstance(told.get(name), str)), None)) is not None:
        told[field] = changed(told[field])
    elif (field := next((name for name in turn_limits.fields_for_words() if told.get(name) is None), None)) is not None:
        told[field] = changed("").strip()
    else:
        return answer
    found = JSON_REPLY.fullmatch(answer)
    try:
        return f"{found['before']}{json.dumps(told, ensure_ascii=False)}{found['after']}"
    except RecursionError:
        return changed(answer)


class HeldWhileJson:
    def __init__(self, on_text, holds=lambda: True):
        self.on_text = on_text
        self.holds = holds
        self.is_json = None

    def __call__(self, piece: str) -> None:
        if self.is_json is None and piece.strip():
            self.is_json = self.holds() and piece.lstrip().startswith(JSON_STARTS)
        if not self.is_json:
            self.on_text(piece)


class HelpFirst:
    def __init__(self, on_text, look, help_text):
        self.on_text = on_text
        self.look = look
        self.help_text = help_text
        self.line = help_first.LineFirst(self.send, help_text)
        self.lock = self.line.lock
        self.sent = self.opening = ""
        self.has_helped = self.is_over = False

    def send(self, piece: str) -> None:
        self.sent += piece
        if self.on_text and piece:
            self.on_text(piece)

    def __call__(self, piece: str) -> None:
        self.look.hold_the_words()
        with self.lock:
            if self.look.needs_only_the_help():
                self.whole()
            elif quick_first.is_speaking() and not self.sent:
                self.line.before = piece
                self.send(piece)
            else:
                self.line.settle()
                self.send(self.after_the_line(piece) if self.sent and self.sent == self.line.said else piece)

    def after_the_line(self, piece: str) -> str:
        self.opening += piece
        may_be_the_line_again = self.line.line.startswith(self.opening.strip())
        rest = "" if may_be_the_line_again else self.line.rest_of(self.opening)
        return rest and f"\n\n{rest}"

    def help_at_once(self) -> None:
        with self.lock:
            if self.line.is_settled and not self.is_over:
                self.whole()

    def end(self) -> None:
        with self.lock:
            self.is_over = self.look.is_too_late = True

    def whole(self) -> str:
        with self.lock:
            self.line.settle()
            if not self.has_helped:
                self.has_helped, help_text = True, self.help_text()
                if self.line.line != help_text:
                    self.send(f"\n\n{help_text}" if self.sent.strip() else help_text)
            return self.sent


def with_help(answer: str, level: str, messages: list, crisis_help: str | None = None) -> str:
    crisis_help = crisis_help or safety.DEFAULT_CRISIS_HELP
    if not level:
        return answer
    said, earlier = newest_words(messages), earlier_words(messages)
    if level in safety.FIXED_REPLIES:
        return safety.reply_to_what_was_said(level, said, crisis_help, earlier)
    helped, beside = with_the_owners_help(answer, messages, crisis_help), safety.help_beside(level, said, crisis_help, earlier)
    return with_the_line(helped, beside) if beside and beside not in helped else helped


def with_the_owners_help(answer: str, messages: list, crisis_help: str) -> str:
    line = HELP_FOR_YOU.format(help=crisis_help)
    if is_no_reply(answer):
        return line
    is_named_in_words = names_the_help(answer, crisis_help) and not is_json_nobody_asked_for(answer)
    if is_named_in_words or was_named_before(messages, crisis_help):
        return answer
    return with_the_line(answer, line)


def is_heavy(text: str, earlier: str = "") -> bool:
    return crisis_known.is_known(text) or crisis_words.level_after(text, earlier) not in (crisis_words.NOTHING, crisis_words.UNCLEAR_DOSE)


def answered_a_danger(reply: str) -> bool:
    return crisis_replies.level_of_the_last_reply(reply) not in (crisis_words.NOTHING, crisis_words.UNCLEAR_DOSE)


def is_a_heavy_message(message: dict) -> bool:
    text = said_or_shown(message)
    return is_heavy(text) if message.get("role") == "user" else message.get("role") == "assistant" and answered_a_danger(text)


def is_a_heavy_talk(messages: list) -> bool:
    return any(map(is_a_heavy_message, messages)) or is_heavy(newest_words(messages), earlier_words(messages))


def was_a_heavy_turn(record: dict) -> bool:
    reply = str(record.get("assistant") or "")
    needed_help = crisis_turn.HELP_TOOL in (record.get("tools") or []) and crisis_replies.level_of_the_last_reply(reply) != crisis_words.UNCLEAR_DOSE
    return needed_help or is_heavy(record["user"]) or answered_a_danger(reply)


def was_heavy_lately(config: dict, now: datetime) -> bool:
    return any(map(was_a_heavy_turn, turn_manner.recent_records(config, now, HEAVY_HOURS)))


def is_a_gentle_turn() -> bool:
    look = crisis_turn.look_of_this_turn()
    return look is not None and look.is_gentle


def keep_it_gentle(messages: list | None = None, config: dict | None = None, now: datetime | None = None) -> bool:
    if messages is not None:
        return is_a_gentle_turn() or is_a_heavy_talk(messages)
    return was_heavy_lately(connections.load_config() if config is None else config, now or datetime.now())
