import contextlib
import contextvars
import fnmatch
import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import digest_spec
import home_assistant
import hub_policies
import kept_origin
import memory_evidence
import memory_versions
import passed_on
import persona_state
import plugin_store
import policy
import tryout_places
import turn_limits

from native_tools import NATIVE_TOOLS
from reply_rules import without_app_notes
from steering import parse_arguments

log = logging.getLogger("brain")

FILE_SETTING = "TURN_SOURCES_FILE"
LIVE_FILE = "/srv/ai/brain/state/turn-sources.json"
TOUCHED = "touched"
WEB_PAGE = "read_web_page"
ATTACHED = "attached_file"
PASSED_ON = "passed_on_words"
SHOWN_SCREEN = "shown_screen"
PHONE_SCREEN = "phone_screen"
SIGNED_IN_PAGE = "signed_in_page"
OUTSIDE_COMMAND = "outside_command"
OTHER_WORDS = "other_words"
NO_RECORD = "no_record"
SHOWN_DIGEST = digest_spec.SHOWN_DIGEST
SAVED_SKILL = "saved_skill"
OUTSIDE_NOTE = "outside_note"
LIVE_CAMERA = "live_camera"
IMPORTED_WORDS = persona_state.IMPORTED_WORDS
MEMORY_READS = "memory__*"
INCOMPLETE = "incomplete"
SERVER_MARK = "__"
HOME_NAMES = "names from your home's devices"
HOME_TOOLS = tuple(home_assistant.TOOLS)
REPLIES, JOBS, LINKS, SITES = "replies", "jobs", "links", "sites"
WHOLE_SITE, CUT_SITE = "site", "cut"
STARTS_WORK_FOR_LATER = ("start_background_task", "schedule_task")
INHERITED = "inherited"
STARTED_UNCLEARLY = "started_unclearly"
LATER_TEXTS = ("instructions", "reminder_text", "message")
REMINDER_JOB = "Remind the user: {}"
MOST_KEPT = {REPLIES: 10000, JOBS: 2000, LINKS: 5000, SITES: 40000}
OPENING_CHARS = 60
KEY_CHARS = 24
MOST_HOST_CHARS = 253
COMMAND_TOOLS = ("workspace__run_command", "run_command", "computer_run_command")
OWN_SERVERS = (*hub_policies.ON_DEFAULT, *hub_policies.SERVER_POLICIES)
PRIVATE_KINDS = (
    ("your email", ("workspace__gmail_unread", "workspace__gmail_search", "workspace__gmail_read", "workspace__gmail_message",
                    "email_inbox", "email_read")),
    ("your memory", ("memory__search_nodes", "memory__read_graph", "memory__open_nodes")),
    ("your past chats", ("recall_conversations", "week_recap", "list_tasks", "list_scheduled")),
    ("your files", ("workspace__read_file", "workspace__run_command", "workspace__list_files", "read_attached_file",
                    "spreadsheet", "read_image_text", "look_at_attachment", "analyse_sound", "identify_song",
                    "homelab__nextcloud_get", "homelab__nextcloud_search", "homelab__nextcloud_list",
                    "research__search_library", "research__read_document", "research__git", "computer_read_file",
                    "computer_search", "computer_find_files", "computer_list_files", "computer_run_command", "read_file",
                    "list_files", "glob", "grep", "search", "run_command", "command_output", ATTACHED)),
    ("your calendar", ("calendar_events", "calendar_app_events", kept_origin.OWN_CALENDAR)),
    ("your notes and lists", ("note_search", "keep_search", "list_show", "list_add", "list_done", "deadlines_show",
                              "deadline_done", "tasks_today", "tasks_done", "read_later_list", kept_origin.OWN_LISTS)),
    ("what is on a screen", ("workspace__look_at_desktop", "workspace__read_screen_text", "workspace__find_on_screen",
                             "workspace__read_terminal", "workspace__get_clipboard", "workspace__list_windows",
                             "workspace__active_window", "computer_look", "computer_camera", "read_clipboard",
                             "desktop_notifications", "desktop_windows", SHOWN_SCREEN, PHONE_SCREEN)),
    ("what your camera showed", (LIVE_CAMERA,)),
    ("a page you are signed in to", (SIGNED_IN_PAGE, "chrome_*")),
    ("your digests", (SHOWN_DIGEST,)),
    ("what your home's devices read", HOME_TOOLS),
    ("whatever they showed me", (NO_RECORD,)),
)
OUTSIDE_KINDS = (
    ("an email", ("workspace__gmail_*", "email_inbox", "email_read")),
    (HOME_NAMES, HOME_TOOLS),
    ("a file or document", (ATTACHED, "workspace__read_file", "research__read_document", "research__search_library",
                            "read_attached_file", "spreadsheet", "read_image_text", "look_at_attachment",
                            "homelab__nextcloud_*", "computer_read_file", "computer_search")),
    ("words passed on from someone else", (PASSED_ON, OTHER_WORDS)),
    ("a persona file from someone else", (IMPORTED_WORDS,)),
    ("a skill saved after reading someone else's words", (SAVED_SKILL,)),
    ("a note with someone else's words", (OUTSIDE_NOTE,)),
    ("what the live camera showed", (LIVE_CAMERA,)),
    ("earlier messages I have no record of", (NO_RECORD,)),
    ("text on a screen", (SHOWN_SCREEN, PHONE_SCREEN, "workspace__look_at_desktop", "workspace__read_screen_text", "computer_look",
                          "workspace__get_clipboard", "read_clipboard", "workspace__read_terminal")),
    ("the web", (WEB_PAGE, OUTSIDE_COMMAND, SHOWN_DIGEST, "fetch__*", "research__web_search", "check_price", "security_reference",
                 "workspace__browser_*",
                 "workspace__youtube_*", "workspace__linkedin_posts", "chrome_*", "arty_browser_*", "web_*", "identify_song")),
    ("saved text that may hold someone else's words", (
        "note_search", "keep_search", "list_*", "deadline*", "tasks_*", "read_later_list", "calendar_*",
        "recall_conversations", "week_recap", "quiz_*")),
)
ANOTHER_TOOL = "what another tool returned"
NEVER_OUTSIDE = (SIGNED_IN_PAGE, *policy.LOCAL_CLIENT_TOOLS)
APP_TOOLS = ("computer_*", "desktop_*", "arty_*", "chrome_*", "quiz_*", "open_url", "system_status")
MARKERS = (ATTACHED, PASSED_ON, SHOWN_SCREEN, PHONE_SCREEN, OUTSIDE_COMMAND, OTHER_WORDS, NO_RECORD, IMPORTED_WORDS,
           SHOWN_DIGEST, SAVED_SKILL, OUTSIDE_NOTE, LIVE_CAMERA)
NOT_READS = ("", "use_tools", "code_sandbox", "ask_user")
_lock = threading.Lock()
_unsaved: dict = {}
_of_private_turns: dict = {}
_unsaved_in_tests = tryout_places.KeptInMemory(dict)
_of_private_turns_in_tests = tryout_places.KeptInMemory(dict)


@dataclass(frozen=True)
class Record:
    sections: dict
    is_lost: bool = False
    is_incomplete: bool = False


class Heard:
    def __init__(self):
        self.names: list[str] = []
        self.pieces: list[str] = []

    def listening(self, on_text):
        if on_text is None:
            return None

        def heard(piece):
            self.pieces.append(str(piece))
            return on_text(piece)
        return heard


_turn: contextvars.ContextVar[Heard | None] = contextvars.ContextVar("turn_sources", default=None)


@contextlib.contextmanager
def for_turn(messages: list):
    heard = Heard()
    token = _turn.set(heard)
    try:
        yield heard
    finally:
        _turn.reset(token)
        if heard.pieces:
            keep_reply("".join(heard.pieces), heard.names, messages)


def matches(name: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def is_own_tool(name: str) -> bool:
    return name in NATIVE_TOOLS or matches(name, OWN_SERVERS)


def is_known(name: str) -> bool:
    return (is_own_tool(name) or name in NEVER_OUTSIDE or name in MARKERS or matches(name, APP_TOOLS)
            or any(matches(name, patterns) for _, patterns in (*PRIVATE_KINDS, *OUTSIDE_KINDS)))


def kinds_in(names: list[str], kinds: tuple) -> list[str]:
    return [words for words, patterns in kinds if any(matches(name, patterns) for name in names)]


def outside_names(names: list[str], rules: dict | None) -> list[str]:
    reads = (*policy.UNTRUSTED_READS, *policy.configured_names(rules, "untrusted_reads", policy.UNTRUSTED_READS), "web_*")
    return [name for name in names if name not in NEVER_OUTSIDE
            and (name in MARKERS or matches(name, reads) or not is_known(name))]


def outside_kinds(names: list[str], rules: dict | None = None) -> list[str]:
    outside = outside_names(names, rules)
    found = kinds_in(outside, OUTSIDE_KINDS)
    return found or ([ANOTHER_TOOL] if outside else [])


def private_kinds(names: list[str]) -> list[str]:
    found = kinds_in(names, PRIVATE_KINDS)
    return found or ([ANOTHER_TOOL] if any(not is_known(name) for name in names) else [])


def holds_words(name: str) -> bool:
    return name not in NOT_READS and bool(outside_names([name], None) or private_kinds([name]))


def of_known_tools(names: list[str]) -> list[str]:
    return [name for name in names if is_known(name) and holds_words(name)]


def of_tools_used(names) -> list[str]:
    return [name for name in names if is_known(name) or SERVER_MARK in name]


def touched(context: dict) -> list[str]:
    return list(context.get(TOUCHED) or [])


def add(context: dict, names) -> None:
    held = context.setdefault(TOUCHED, [])
    held.extend(name for name in dict.fromkeys(names) if name not in held and holds_words(name))
    if (heard := _turn.get()) is not None:
        heard.names.extend(name for name in held if name not in heard.names)


def names_for_read(name: str, arguments, context: dict | None = None, rules: dict | None = None) -> list[str]:
    given = arguments if isinstance(arguments, dict) else {}
    if plugin_store.is_plugin_tool(name):
        return [name, *plugin_store.private_reads(name)]
    if name != "workspace__browser_open" and policy.address_read(name, given):
        return [WEB_PAGE]
    if name in COMMAND_TOOLS and policy.command_reads_outside(given):
        return [name, OUTSIDE_COMMAND]
    if name.startswith("workspace__browser_") and policy.is_sensitive_host(context or {}, rules or {}):
        return [name, SIGNED_IN_PAGE]
    return [name]


def note_read(context: dict, name: str, arguments, rules: dict | None = None, is_the_owners: bool = False) -> None:
    add(context, [kept_origin.SHOWS_WHAT_IS_KEPT[name]] if is_the_owners else names_for_read(name, arguments, context, rules))
    if matches(name, (MEMORY_READS,)) and persona_state.memory_may_hold_imports():
        note_imported_words(context)


def imported_in(context: dict) -> list[str]:
    return [IMPORTED_WORDS] if IMPORTED_WORDS in touched(context) else []


def note_imported_words(context: dict) -> None:
    add(context, [IMPORTED_WORDS])
    context["untrusted"] = True


def note_saved_skill(context: dict) -> None:
    add(context, [SAVED_SKILL])
    context["untrusted"] = True


def note_outside_note(context: dict) -> None:
    add(context, [OUTSIDE_NOTE])
    context["untrusted"] = True


def note_live_camera(context: dict) -> None:
    add(context, [LIVE_CAMERA])
    context["untrusted"] = True


def plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", str(text or "").casefold()))


def key_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:KEY_CHARS]


def opening(reply: str) -> str:
    return plain(reply)[:OPENING_CHARS]


def plain_request(asked: str) -> str:
    return plain(without_app_notes(passed_on.quoted_words(asked) if passed_on.is_quoted(asked) else asked))


def reply_key(reply: str, asked: str) -> str:
    return key_of(f"{plain_request(asked)}\n{opening(reply)}")


def keys_to_keep(reply: str, asked: str) -> list[str]:
    is_telling = len(opening(reply)) == OPENING_CHARS
    return [reply_key(reply, asked), *([key_of(opening(reply))] if is_telling else [])]


def said_between_steps(messages: list) -> str:
    asked_at = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=len(messages))
    return " ".join(text_of(message) for message in messages[asked_at:] if message.get("role") == "assistant")


def key_to_find(reply: str, asked: str) -> str:
    return reply_key(reply, asked) if plain(asked) else key_of(opening(reply))


def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return str(content or "")


def asked_last(messages: list) -> str:
    return next((text_of(message) for message in reversed(messages) if message.get("role") == "user"), "")


def file_path() -> Path:
    return tryout_places.place(Path(os.environ.get(FILE_SETTING) or LIVE_FILE))


def saved_file() -> dict | None:
    path = None
    try:
        path = file_path()
        found = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        log.error("couldn't read which earlier replies used outside content (%s): %s", path, error)
        return None
    is_whole = isinstance(found, dict) and all(isinstance(found.get(section, {}), dict) for section in MOST_KEPT)
    return found if is_whole else None


def unsaved() -> dict:
    return _unsaved_in_tests.here(_unsaved)


def of_private_turns() -> dict:
    return _of_private_turns_in_tests.here(_of_private_turns)


def stored() -> Record:
    found, waiting = saved_file(), unsaved()
    sections = {section: {**(found or {}).get(section, {}), **waiting.get(section, {})} for section in MOST_KEPT}
    return Record(sections, found is None, found is None or found.get(INCOMPLETE) is True)


def newest(entries: dict, section: str) -> dict:
    return dict([*entries.items()][-MOST_KEPT[section]:])


def with_more(record: Record, more: dict) -> Record:
    sections = {section: dict(entries) for section, entries in record.sections.items()}
    for section, entries in more.items():
        for key, names in entries.items():
            sections[section][key] = sorted({*sections[section].get(key, []), *names})
    return Record(sections, record.is_lost, record.is_incomplete)


def known() -> Record:
    record = with_more(stored(), of_private_turns())
    if not turn_limits.test_mark():
        return record
    with tryout_places.outside_the_test():
        live = known()
    return Record(with_more(record, live.sections).sections, record.is_lost or live.is_lost, record.is_incomplete or live.is_incomplete)


def keep_until_a_restart(section: str, entries: dict[str, list[str]]) -> None:
    kept = of_private_turns()
    held = kept.get(section, {})
    merged = {key: sorted({*held.get(key, []), *names}) for key, names in entries.items()}
    kept[section] = newest({**{key: names for key, names in held.items() if key not in merged}, **merged}, section)


def keep(section: str, entries: dict[str, list[str]]) -> None:
    if not entries:
        return
    if turn_limits.is_private() and section != JOBS:
        with _lock:
            return keep_until_a_restart(section, entries)
    with _lock:
        record = stored()
        kept = record.sections
        merged = {key: sorted({*kept[section].get(key, []), *names}) for key, names in entries.items()}
        if not record.is_lost and all(kept[section].get(key) == names for key, names in merged.items()):
            return
        everything = {**{key: names for key, names in kept[section].items() if key not in merged}, **merged}
        kept[section] = newest(everything, section)
        has_dropped_some = len(everything) > MOST_KEPT[section]
        try:
            memory_versions.write_privately(file_path(), json.dumps(
                {**kept, INCOMPLETE: record.is_incomplete or has_dropped_some}))
            unsaved().clear()
        except OSError as error:
            waiting = unsaved()
            waiting[section] = newest({**waiting.get(section, {}), **merged}, section)
            log.warning("couldn't save which replies used outside content, so it lasts only until a restart: %s", error)


def note_marked_facts(reply: str) -> list[str]:
    context = {}
    if memory_evidence.SOURCE_WORDS[memory_evidence.IMPORTED] in reply:
        note_imported_words(context)
    return imported_in(context)


def keep_reply(reply: str, names: list[str], messages: list) -> None:
    asked, before = asked_last(messages), said_between_steps(messages)
    texts = dict.fromkeys((reply, f"{before} {reply}"))
    keep(REPLIES, {key: list(names) for text in texts for key in keys_to_keep(text, asked)})


def step_key(calls: list, asked: str) -> str:
    made = [[(call.get("function") or {}).get("name"), parse_arguments((call.get("function") or {}).get("arguments"))] for call in calls]
    return key_of(json.dumps([plain_request(asked), made], sort_keys=True, default=str))


def keep_step(calls: list, names: list[str], messages: list) -> None:
    keep(REPLIES, {step_key(calls, asked_last(messages)): list(names)})


def user_texts(messages: list, typed: list[str] | None) -> list[str]:
    sent = [text_of(message) for message in messages if message.get("role") == "user"]
    own = [index for index, text in enumerate(sent) if index == len(sent) - 1 or not passed_on.is_quoted(text)]
    if typed is None or len(typed) != len(own):
        return sent
    given = dict(zip(own, typed))
    return [given.get(index, text) for index, text in enumerate(sent)]


def names_in_history(messages: list, typed: list[str] | None = None, needs_every_entry: bool = False) -> list[str]:
    asked, keys, steps, texts = "", [], [], iter(user_texts(messages, typed))
    for message in messages:
        if message.get("role") == "user":
            asked = next(texts)
        elif message.get("role") == "assistant" and message.get("tool_calls"):
            steps.append(step_key(message["tool_calls"], asked))
        elif message.get("role") == "assistant":
            keys.append(key_to_find(text_of(message), asked))
    if not keys and not steps:
        return []
    with _lock:
        record = known()
    kept = record.sections[REPLIES]
    has_a_gap = any(key not in kept for key in (*keys, *steps)) if needs_every_entry else \
        record.is_incomplete and any(key not in kept for key in keys)
    unknown = [NO_RECORD] if has_a_gap else []
    return list(dict.fromkeys([*unknown, *(name for key in (*steps, *keys) for name in kept.get(key, []))]))


def names_behind(reply: str, messages: list) -> list[str]:
    return names_in_history([{"role": "user", "content": asked_last(messages)}, {"role": "assistant", "content": reply}])


def keep_job(texts, names: list[str]) -> None:
    keep(JOBS, {key_of(plain(text)): list(names) for text in texts if names and plain(text)})


def texts_for_later(arguments: dict) -> list[str]:
    given = [str(arguments.get(field) or "").strip() for field in LATER_TEXTS]
    return [text for text in (*given, *(REMINDER_JOB.format(text) for text in given[1:] if text)) if text]


def keep_work_for_later(name: str, arguments: dict, context: dict, is_unclear: bool = False) -> None:
    if name in STARTS_WORK_FOR_LATER:
        keep_job(texts_for_later(arguments), [*touched(context), *([STARTED_UNCLEARLY] if is_unclear else [])])


def job_context(instructions: str) -> dict:
    kept = names_for_job(instructions)
    names = [name for name in kept if name != STARTED_UNCLEARLY]
    return {**({TOUCHED: names, INHERITED: True} if names else {}), **({STARTED_UNCLEARLY: True} if STARTED_UNCLEARLY in kept else {})}


def names_for_job(text: str) -> list[str]:
    with _lock:
        record = known()
    return list(record.sections[JOBS].get(key_of(plain(text)), [NO_RECORD] if record.is_lost else []))


def site_key(kind: str, host: str) -> str:
    return key_of(f"{kind}:{host}")


def starts_of(host: str) -> list[str]:
    return [host[:length] for length in range(1, min(len(host), MOST_HOST_CHARS) + 1)]


def ends_of(host: str) -> list[str]:
    labels = host[-MOST_HOST_CHARS:].split(".")
    return [".".join(labels[index:]) for index in range(1, len(labels) - 1)]


def keep_made_links(links, hosts) -> None:
    keep(LINKS, {key_of(link): [] for link in links})
    keep(SITES, {key: [] for host in hosts for key in (
        site_key(WHOLE_SITE, host), *(site_key(CUT_SITE, start) for start in starts_of(host) if "." in start))})


def made_hosts(hosts) -> set[str]:
    with _lock:
        found = known().sections[SITES]
    return {host for host in hosts if site_key(CUT_SITE, host) in found
            or any(site_key(WHOLE_SITE, part) in found for part in (*starts_of(host), *ends_of(host)))}


def made_links(links) -> set[str]:
    with _lock:
        found = known().sections[LINKS]
    return {link for link in links if key_of(link) in found}
