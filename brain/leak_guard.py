import contextlib
import contextvars
import fnmatch
import functools
import logging
import re
import time
from collections.abc import Callable
from functools import cached_property
from itertools import islice

import archive
import coach
import group_memory
import outbound_watch
import person_memory
import private_text
import secret_scrub
from archive import message_text

log = logging.getLogger("brain")

LEFT_OUT = "[left out]"
REPLY_NOTE = "(I left out something private: look in your notes, its file or Arty's settings.)"
CALL_NOT_RUN = ("Not run: this call held a key or password, and those are never sent on or written down. Nothing was done. "
                "Make the call again without it, or tell the user to enter it themselves.")
ASK_FIRST = ("Not run: this call would send a password or key the user wrote down to something outside Arty, and they haven't said yes to that. "
             "Nothing was sent. Ask them first.")
WHY_IT_ASKS = " (I ask first because this sends a password or key you wrote down to something outside Arty)"
WHY_IT_ASKS_OF_OTHERS_WORDS = WHY_IT_ASKS.replace(" you wrote down", "")
WHAT_WOULD_LEAVE = " (what would leave: {values})"
NAMED_ON_A_CARD = re.compile(rf"(?:(?P<written>{re.escape(WHY_IT_ASKS)})|{re.escape(WHY_IT_ASKS_OF_OTHERS_WORDS)}) \(what would leave: \"(?P<values>.+?)\"\)", re.DOTALL)
BETWEEN_NAMED_VALUES = '", "'
NOT_WATCHED = "Not run: this call would send something out and nothing was set to look over what it sends, so nothing was sent."
STAYS_AT_HOME = frozenset("""
memory__add_observations memory__create_entities memory__create_relations memory__delete_entities memory__delete_observations
memory__delete_relations memory__open_nodes memory__read_graph memory__search_nodes time__convert_time time__get_current_time
sequential_thinking__sequentialthinking homelab__diagnose homelab__list_desktop_snapshots homelab__media_coming_up homelab__media_new
homelab__media_playing homelab__media_scan homelab__media_scan_status homelab__media_search homelab__nextcloud_get homelab__nextcloud_list
homelab__nextcloud_search homelab__nextcloud_upload homelab__plan_state homelab__proxmox_status homelab__pufferpanel_power
homelab__pufferpanel_servers homelab__restart_guest homelab__service_status homelab__snapshot_desktop homelab__start_guest homelab__stop_guest
homelab__weekly_report
ask_user calculate calendar_add calendar_change calendar_events calendar_remove cancel_scheduled cancel_task card_add clock_maths convert_file
convert_units date_facts date_maths deadline_add deadline_done deadlines_show delete_job homelab_plan_make homelab_plan_run list_add list_clear
list_done list_jobs list_models list_scheduled list_show list_tasks look_at_attachment move_task_first note_delete note_save note_search
pause_job place_time quiz_mark quiz_next quiz_progress read_attached_file read_image_text recall_conversations resume_job schedule_task
security_reference spreadsheet start_background_task wake_pc week_recap work_out
""".split())
REACHES_OUT = frozenset("""
add_watcher always_allow_inbox_change analyse_sound ask_other_model calendar_app_add calendar_app_cancel calendar_app_events calendar_app_move
check_price convert_currency currency_facts drive_save drive_share email_draft email_inbox email_read email_reply email_send fetch__fetch
home_control home_devices homelab__media_request identify_song keep_add keep_search make_document notify_user read_later_add read_later_list read_web_page send_file
send_picture send_screen_recording send_screenshot set_daily_briefing set_inbox_tidy start_screen_recording stop_screen_recording switch_model
tasks_add tasks_done tasks_today undo_app_action voice_note weather
research__git research__read_document research__reindex_library research__search_library research__web_search
workspace__active_window workspace__browser_back workspace__browser_click workspace__browser_download workspace__browser_grade
workspace__browser_listed workspace__browser_open
workspace__browser_play workspace__browser_press workspace__browser_read workspace__browser_scroll workspace__browser_sight_click
workspace__browser_sight_look workspace__browser_sight_point workspace__browser_type workspace__browser_upload workspace__click
workspace__drive_upload workspace__edit_file workspace__email_draft_link workspace__find_on_screen workspace__get_clipboard
workspace__gmail_account workspace__gmail_message workspace__gmail_read workspace__gmail_search workspace__gmail_send workspace__gmail_unread workspace__linkedin_posts
workspace__list_files workspace__list_windows workspace__look_at_desktop workspace__move_mouse workspace__open_app workspace__own_app_request
workspace__press_keys workspace__read_file workspace__read_screen_text workspace__read_terminal workspace__run_command workspace__screen_size
workspace__scroll workspace__set_clipboard workspace__type_text workspace__window_action workspace__write_file workspace__youtube_info
workspace__youtube_play
""".split())
READS_THE_OWNERS_NOTES = ("note_*", "list_show", "deadlines_show", "keep_search", "tasks_today", "memory__*")
WRITES_THE_OWNERS_FILES = ("workspace__write_file", "workspace__edit_file", "computer_write_file", "computer_edit_file")
OPENS_AN_ADDRESS = ("fetch__fetch", "read_web_page", "workspace__browser_open")
WRITTEN_AROUND_A_LINK = "<>\"'`()[]{},;:!?."
MOST_TEXTS_KEPT_IN_MIND = 60
RUN_WORDS = 8
FEWEST_WORDS_OF_A_FACT = 4
OTHER_TURNS_READ = 300
CONTEXT_CHARS = 200
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
KEY_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-+/=:.,!?\"'()[]*`~\\\u00ad\u200b\u200c\u200d\u2060\ufeff")
MOST_HELD_CHARS = 300
PLAIN_WORD = re.compile(r"[a-z]+|I")
KEY_BEGINNINGS = ("sk", "pk", "rk", "gho", "ghp", "ghr", "ghs", "ghu", "github", "glpat", "xoxa", "xoxb", "xoxo", "xoxp", "xoxr", "xoxs", "hf",
                  "arty", "npm", "cfast", "ya", "pypi", "tskey", "ey")
ENDS_A_SENTENCE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*[.!?…][\"')\]]*\Z")


def words_of(text: str) -> list[str]:
    return [word.casefold() for word in WORD.findall(text or "")]


def runs_of(text: str, fewest: int) -> set[tuple]:
    words = words_of(text)
    if len(words) < fewest:
        return set()
    return {tuple(words[start:start + RUN_WORDS]) for start in range(max(1, len(words) - RUN_WORDS + 1))}


def words_said_in_other_chats(config: dict) -> list[str]:
    if not config.get("conversations_dir"):
        return []
    here = archive.current_chat.get()
    records = islice(archive.archive_records(config), OTHER_TURNS_READ)
    return [str(record.get("user") or "") for record in records
            if (record.get("chat") != here if here else not record.get(archive.SHARED_PLACE))]


def facts_about_people() -> list[str]:
    in_rooms = [item["fact"] for facts in person_memory.stored(time.time()).values() for item in facts]
    return [*in_rooms, *(row["fact"] for row in group_memory.exported())]


def every_secret_in(text: str) -> list[tuple[int, int]]:
    return secret_scrub.real_secret_spans(text, and_said=True, and_inline=True)


def last_word_of(text: str) -> str:
    start = len(text)
    while start > max(0, len(text) - MOST_HELD_CHARS) and text[start - 1] in KEY_CHARACTERS:
        start -= 1
    return text[start:]


def may_go_on_as_a_key(word: str) -> bool:
    if ENDS_A_SENTENCE.fullmatch(word):
        return False
    word = secret_scrub.MARKS_INSIDE_A_KEY.sub("", word)
    is_part_of_a_beginning = any(beginning.startswith(word.casefold()) for beginning in KEY_BEGINNINGS)
    return not PLAIN_WORD.fullmatch(word) or is_part_of_a_beginning or secret_scrub.begins_a_known_value(word)


_what_was_read: contextvars.ContextVar = contextvars.ContextVar("what_was_read", default=None)


class Guard:
    def __init__(self, here: list[str], config: dict | None = None, may_repeat_a_key: bool = True, typed: list[str] | None = None,
                 app_tools: frozenset = frozenset()):
        self.here = here
        self.typed = here if typed is None else typed
        self.app_tools = app_tools
        self.config = config
        self.may_repeat_a_key = may_repeat_a_key
        self.has_left_something_out = False
        self.read: list[str] = []
        self.noted_elsewhere = _what_was_read.get()
        self.from_others: list[str] = []
        self.agreed: list[tuple[str, str]] = []

    @cached_property
    def here_text(self) -> str:
        return "\n".join(self.here)

    def hear(self, text: str) -> None:
        for kept in (self.read, self.noted_elsewhere):
            if kept is not None:
                kept.append(text)
                del kept[:-MOST_TEXTS_KEPT_IN_MIND]

    def is_in_the_owners_notes(self, value: str) -> bool:
        return self.config is None and any(value in text for text in self.read) and not secret_scrub.KEY_BLOCK_START.search(value)

    def is_the_owners(self, value: str) -> bool:
        return self.may_repeat_a_key and not secret_scrub.holds_a_stored_value(value) and (value in self.here_text or self.is_in_the_owners_notes(value))

    def owners_secrets(self) -> set[str]:
        written = [*self.here, *(self.read if self.config is None else ())]
        found = {text[start:end] for text in written for start, end in every_secret_in(text)}
        return {value for value in found | self.named_on_cards(is_written_down=True) | self.named_on_cards(is_written_down=False) if self.is_the_owners(value)}

    def named_on_cards(self, is_written_down: bool) -> set[str]:
        cards = [card for text in self.read for card in NAMED_ON_A_CARD.finditer(text) if bool(card["written"]) == is_written_down]
        return {value for card in cards for value in card["values"].split(BETWEEN_NAMED_VALUES)}

    def was_written_down(self, value: str) -> bool:
        if any(value in text for text in self.typed) or value in self.named_on_cards(is_written_down=True):
            return True
        came_from_others = value in self.named_on_cards(is_written_down=False) or any(value in text for text in self.from_others)
        return self.is_in_the_owners_notes(value) and not came_from_others

    def secrets_leaving(self, name: str, texts: list[str]) -> list[str]:
        if not self.may_repeat_a_key or name not in self.app_tools and (not sends_something_out(name) or is_one_of(name, WRITES_THE_OWNERS_FILES)):
            return []
        leaving = [value for value in sorted(self.owners_secrets()) if any(value in text for text in texts)]
        return [value for value in leaving if not (name in OPENS_AN_ADDRESS and self.is_known_only_from_its_link(value, texts))]

    def is_known_only_from_its_link(self, value: str, texts: list[str]) -> bool:
        links = {text for text in texts if value in text}
        pasted = {word.strip(WRITTEN_AROUND_A_LINK) for text in self.here for word in text.split()}
        others = [word for text in (*self.here, *self.read) for word in text.split() if word.strip(WRITTEN_AROUND_A_LINK) not in links]
        return links <= pasted and all(re.match(r"https?://", link) for link in links) and value not in " ".join(others)

    def needs_a_yes(self, name: str, texts: list[str]) -> bool:
        asked_as = {name, outbound_watch.current_tool.get()}
        agreed = [text for tool, text in self.agreed if tool in asked_as]
        return any(not any(value in text for text in agreed) for value in self.secrets_leaving(name, texts))

    def why_it_asks(self, name: str, texts: list[str]) -> str:
        if not (leaving := self.secrets_leaving(name, texts)):
            return ""
        why = WHY_IT_ASKS if all(map(self.was_written_down, leaving)) else WHY_IT_ASKS_OF_OTHERS_WORDS
        return why + WHAT_WOULD_LEAVE.format(values=f'"{BETWEEN_NAMED_VALUES.join(leaving)}"')

    @cached_property
    def private_runs(self) -> set[tuple]:
        if self.config is None:
            return set()
        runs = set()
        try:
            runs.update(*(runs_of(said, RUN_WORDS) for said in words_said_in_other_chats(self.config)))
            runs.update(*(runs_of(fact, FEWEST_WORDS_OF_A_FACT) for fact in facts_about_people()))
        except Exception as error:
            log.warning("couldn't read what was said elsewhere to keep it out of a shared chat: %s", type(error).__name__)
        words = words_of(self.here_text)
        sizes = {len(run) for run in runs}
        return runs - {tuple(words[start:start + size]) for size in sizes for start in range(len(words) - size + 1)}

    def key_spans(self, text: str) -> list[tuple[int, int]]:
        return self.not_the_owners(text, secret_scrub.real_secret_spans(text) if self.config is None else every_secret_in(text))

    def not_the_owners(self, text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
        return [(start, end) for start, end in spans if not self.is_the_owners(text[start:end])]

    def private_spans(self, text: str) -> list[tuple[int, int]]:
        if not self.private_runs:
            return []
        found = list(WORD.finditer(text))
        words = [word.group().casefold() for word in found]
        return [(found[start].start(), found[start + size - 1].end()) for size in {len(run) for run in self.private_runs}
                for start in range(len(words) - size + 1) if tuple(words[start:start + size]) in self.private_runs]

    def spans(self, text: str) -> list[tuple[int, int]]:
        return secret_scrub.merged([*self.key_spans(text), *self.private_spans(text)])

    def holds_what_may_not_go_to(self, name: str, text: str) -> bool:
        if self.may_repeat_a_key and name not in self.app_tools and is_one_of(name, WRITES_THE_OWNERS_FILES):
            return bool(self.not_the_owners(text, secret_scrub.spans_of_keys(text)) or self.private_spans(text))
        return bool(self.spans(text))

    def without_private_words(self, text: str) -> str:
        spans = self.spans(text)
        if not spans:
            return text
        self.has_left_something_out = True
        log.info("left %d private passage(s) out", len(spans))
        return secret_scrub.with_spans_replaced(text, spans, LEFT_OUT)

    def finished(self, answer):
        if not isinstance(answer, str):
            return answer
        kept = self.without_private_words(answer)
        if not self.has_left_something_out or coach.is_json_data(kept):
            return kept
        return f"{kept}\n\n{REPLY_NOTE}".strip()

    def open_end(self, text: str, already_sent: int = 0) -> int:
        last_word = last_word_of(text)
        ends = [len(text) - len(last_word) if last_word and may_go_on_as_a_key(last_word) else len(text)]
        if ends[0] <= already_sent:
            return already_sent
        ends += [secret_scrub.start_of_an_open_secret(text), secret_scrub.start_of_a_known_value_at_the_end(text)]
        if self.private_runs:
            words = [word.start() for word in islice(reversed(list(WORD.finditer(text))), RUN_WORDS - 1)]
            ends.append(min(words, default=len(text)))
        return min(ends)


class Stream:
    def __init__(self, send: Callable[[str], None], guard: Guard):
        self.send = send
        self.guard = guard
        self.waiting = ""
        self.before = ""

    def __call__(self, piece: str) -> None:
        self.waiting += piece
        self.let_go(max(0, self.guard.open_end(self.before + self.waiting, len(self.before)) - len(self.before)))

    def let_go(self, end: int) -> None:
        if not end:
            return
        text = self.before + self.waiting
        offset = len(self.before)
        spans = [(start - offset, stop - offset) for start, stop in self.guard.spans(text) if start >= offset]
        end = min([end, *(start for start, stop in spans if stop > end)])
        ready = secret_scrub.with_spans_replaced(self.waiting[:end], [(start, stop) for start, stop in spans if stop <= end], LEFT_OUT)
        self.before = (self.before + self.waiting[:end])[-CONTEXT_CHARS:]
        self.waiting = self.waiting[end:]
        if ready:
            self.send(ready)


_guard: contextvars.ContextVar = contextvars.ContextVar("leak_guard", default=None)


@contextlib.contextmanager
def noting_what_is_read():
    noted: list[str] = []
    token = _what_was_read.set(noted)
    try:
        yield noted
    finally:
        _what_was_read.reset(token)


def hear(value) -> None:
    if (guard := _guard.get()) is not None:
        guard.hear("\n".join(texts_in(value)))


def hear_from(name: str, result) -> None:
    if is_one_of(name, READS_THE_OWNERS_NOTES):
        hear(result)


def hear_words_of_others(value) -> None:
    if (guard := _guard.get()) is not None:
        guard.from_others += texts_in(value)
        del guard.from_others[:-MOST_TEXTS_KEPT_IN_MIND]


def words_shown_here(messages: list) -> list[str]:
    return [message_text(message) for message in messages or [] if isinstance(message, dict) and message.get("role") == "assistant"]


def words_given_here(messages: list) -> list[str]:
    return [message_text(message) for message in messages or [] if isinstance(message, dict) and message.get("role") != "assistant"]


@contextlib.contextmanager
def watching(here: list[str], shared_config: dict | None = None, typed: list[str] | None = None, app_tools: frozenset = frozenset()):
    with set_to(Guard(here, shared_config, typed=typed, app_tools=app_tools)) as guard:
        yield guard


@contextlib.contextmanager
def set_to(guard: Guard | None):
    token = _guard.set(guard)
    try:
        yield guard
    finally:
        _guard.reset(token)


def kept_or_new():
    return set_to(_guard.get() or Guard([]))


def carrying(work):
    guard = _guard.get()

    @functools.wraps(work)
    def watched(*arguments, **named):
        with set_to(guard):
            return work(*arguments, **named)
    return watched


def on_its_own(work):
    @functools.wraps(work)
    def watched(*arguments, **named):
        with watching([]):
            return work(*arguments, **named)
    return watched


def for_a_room(here: list[str], config: dict) -> Guard:
    return Guard(here, config, may_repeat_a_key=False)


class Thoughts:
    def __init__(self, send: Callable[[str], None]):
        self.send = send
        self.waiting = ""

    def __call__(self, sentence: str) -> None:
        text, guard = self.waiting + sentence, _guard.get()
        end = secret_scrub.start_of_an_open_key(text)
        self.waiting = text[end:]
        if end:
            self.send(text[:end] if guard is None else guard.without_private_words(text[:end]))


def shared_reply(answer: str, here: list[str], config: dict) -> str:
    return Guard(here, config).finished(answer)


def texts_in(value) -> list[str]:
    if isinstance(value, dict):
        return [text for pair in value.items() for part in pair for text in texts_in(part)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in texts_in(item)]
    return [value] if isinstance(value, str) else []


def is_one_of(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def sends_something_out(name: str) -> bool:
    return name not in STAYS_AT_HOME


def needs_a_yes(name: str, arguments) -> bool:
    guard = _guard.get()
    return guard is not None and guard.needs_a_yes(name, texts_in(arguments))


def why_it_asks(name: str, arguments) -> str:
    guard = _guard.get()
    return "" if guard is None else guard.why_it_asks(name, texts_in(arguments))


def asks(card: str) -> bool:
    return bool(NAMED_ON_A_CARD.search(card))


def as_shown(text: str) -> str:
    guard = _guard.get()
    return text if guard is None else secret_scrub.with_spans_replaced(text, guard.spans(text), LEFT_OUT)


def agree_to(calls: list[tuple[str, dict]]) -> None:
    if (guard := _guard.get()) is not None:
        guard.agreed += [(name, text) for name, arguments in calls for text in texts_in(arguments)]


def agreed_call(name: str, arguments):
    guard = Guard(texts_in(arguments))
    guard.agreed = [(name, text) for text in guard.here]
    return set_to(guard)


def saying_what_was_left_out(kept: str, answer: str) -> str:
    return kept if kept == answer or REPLY_NOTE in kept or coach.is_json_data(kept) else f"{kept}\n\n{REPLY_NOTE}"


def refusal(name: str, arguments) -> str | None:
    if _guard.get() is None and sends_something_out(name):
        log.error("not running %s: no guard was set", name)
        return NOT_WATCHED
    if holds_something_private(name, arguments):
        return CALL_NOT_RUN
    return ASK_FIRST if needs_a_yes(name, arguments) else None


def holds_something_private(name: str, arguments) -> bool:
    guard = _guard.get()
    if guard is None or not any(guard.holds_what_may_not_go_to(name, text) for text in texts_in(arguments)):
        return False
    guard.has_left_something_out = True
    log.warning("not running %s: its arguments held something private", name)
    return True


def notice(hidden: private_text.HiddenText, title: str, message: str) -> tuple[str, str]:
    kept = Guard([]).without_private_words(str(title))
    shown = LEFT_OUT if private_text.repeats_hidden_text(kept, hidden) else kept
    return shown, private_text.without_hidden_text(Guard([]).finished(str(message)), hidden)
