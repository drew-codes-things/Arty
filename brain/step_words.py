import html
import re
import unicodedata
import urllib.parse
from pathlib import PurePosixPath
from typing import NamedTuple

import secret_scrub
from reply_rules import TOOL_FAILED

THINKING, SEARCH, READ, CALENDAR, MAIL, MEMORY, FILE, COMPUTER, CODE, HOME, JOB, CHECK, WRITING, OTHER = KINDS = (
    "thinking", "search", "read", "calendar", "mail", "memory", "file", "computer", "code", "home", "job", "check", "writing",
    "other")
DETAIL_CHARS = 100
TITLE_CHARS = 80
URL_CHARS = 500
MAX_PAGES = 8
WEB_SCHEMES = ("http", "https")
FAILED_LABEL = "{doing} didn't work"
WAITING_LABEL = "Waiting for your OK"
HELD_LABEL = "Holding it for a moment, so you can undo it"
MORE_LABEL = "{count} more steps"
TAG = re.compile(r"<[^<>]*>")
MARKUP_CHARACTERS = re.compile(r"[<>\[\]`*|\\]")
NOT_A_WORD = re.compile(r"[\W_]+")
UNSEEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs", "Zl", "Zp"})
RESULT = re.compile(r"^\s*\d+\.\s+(.*)\n\s+(https?://\S+)", re.M)
DID_NOT_WORK = re.compile(TOOL_FAILED.pattern + r"|^\W*(?:refused:|search is unavailable|that tool isn't available)"
                          r"|^\W*(?:the [\w ]{0,40}?)?(?:isn't running|is paused|not reachable|timed out|isn't set up)", re.I)


class Words(NamedTuple):
    kind: str
    doing: str
    done: str
    many: str = ""
    is_own: bool = False
    joins: bool = True


THINKS = Words(THINKING, "Thinking", "Thought it through")
DECIDES = Words(THINKING, "Working out what to do next", "Worked out what to do next")
ANSWERS = Words(WRITING, "Working on the answer", "Worked on the answer")
WRITES = Words(WRITING, "Writing the answer", "Wrote the answer")
CHECKS_REQUEST = Words(CHECK, "Checking the request", "Checked the request")
CHECKS_NEXT_STEP = Words(CHECK, "Checking the next step", "Checked the next step")
CHECKS_ANSWER = Words(CHECK, "Checking the answer", "Checked the answer")
CHECKS_FOR_A_SEARCH = Words(CHECK, "Checking whether a search is needed", "Checked whether a search is needed")
TRIES_CODE = Words(CODE, "Trying out the code", "Tried out the code")
LOADS_MODEL = Words(OTHER, "Loading the model", "Loaded the model")
WAITS_FOR_ENGINE = Words(OTHER, "Waiting for the engine", "Waited for the engine")
LOOKS_IN_MEMORY = Words(MEMORY, "Looking in my memory", "Looked in my memory", is_own=True)
SEARCHES = Words(SEARCH, "Searching the web", "Searched the web", joins=False)
READS_PAGE = Words(READ, "Reading a page", "Read a page", "Read {count} pages")
READS_FILE = Words(FILE, "Reading a file", "Read a file", "Read {count} files", is_own=True)
LOOKS_AT_PICTURE = Words(FILE, "Looking at the picture", "Looked at the picture", is_own=True)
LISTENS = Words(FILE, "Listening to the recording", "Listened to the recording", is_own=True)
SEARCHES_FILES = Words(FILE, "Looking through your files", "Looked through your files", is_own=True)
WORKS_ON_FILE = Words(FILE, "Working on a file", "Worked on a file", "Worked on files", is_own=True)
WORKS_ON_MEMORY = Words(MEMORY, "Working on what I remember", "Worked on what I remember", is_own=True)
LOOKS_AT_CHATS = Words(MEMORY, "Looking through earlier chats", "Looked through earlier chats", is_own=True)
LOOKS_AT_CALENDAR = Words(CALENDAR, "Looking at your calendar", "Looked at your calendar", is_own=True)
WORKS_ON_CALENDAR = Words(CALENDAR, "Working on your calendar", "Worked on your calendar", is_own=True)
LOOKS_AT_MAIL = Words(MAIL, "Looking through your mail", "Looked through your mail", is_own=True)
WORKS_ON_MAIL = Words(MAIL, "Working on an email", "Worked on an email", "Worked on {count} emails", is_own=True)
LOOKS_AT_JOBS = Words(JOB, "Looking at your reminders and jobs", "Looked at your reminders and jobs", is_own=True)
WORKS_ON_JOBS = Words(JOB, "Working on your reminders and jobs", "Worked on your reminders and jobs", is_own=True)
LOOKS_AT_LISTS = Words(OTHER, "Looking at your lists and notes", "Looked at your lists and notes", is_own=True)
WORKS_ON_LISTS = Words(OTHER, "Working on your lists and notes", "Worked on your lists and notes", is_own=True)
REVISES = Words(OTHER, "Working on your revision cards", "Worked on your revision cards", is_own=True)
LOOKS_AT_SCREEN = Words(COMPUTER, "Looking at the computer", "Looked at the computer", is_own=True)
USES_COMPUTER = Words(COMPUTER, "Using the computer", "Used the computer", is_own=True)
RUNS_COMMAND = Words(CODE, "Running a command", "Ran a command", "Ran {count} commands", is_own=True)
LOOKS_AT_CODE = Words(CODE, "Looking at the project's history", "Looked at the project's history", is_own=True)
CHECKS_SERVER = Words(HOME, "Checking the home server", "Checked the home server", is_own=True)
WORKS_ON_SERVER = Words(HOME, "Working on the home server", "Worked on the home server", is_own=True)
WORKS_IT_OUT = Words(OTHER, "Working it out", "Worked it out")
CHECKS_WEATHER = Words(OTHER, "Checking the weather", "Checked the weather")
CHECKS_TIME = Words(OTHER, "Checking the date and time", "Checked the date and time")
CHECKS_RATES = Words(OTHER, "Checking exchange rates", "Checked exchange rates")
CHECKS_PRICE = Words(READ, "Checking a price", "Checked a price", "Checked {count} prices")
LOOKS_AT_MODELS = Words(OTHER, "Looking at the models", "Looked at the models")
CHANGES_MODEL = Words(OTHER, "Working on the model choice", "Worked on the model choice")
ASKS_MODEL = Words(OTHER, "Asking another model", "Asked another model")
SENDS_NOTIFICATION = Words(OTHER, "Working on a notification", "Worked on a notification", is_own=True)
ASKS_PERSON = Words(OTHER, "Asking you something", "Asked you something", is_own=True)
USES_TOOL = Words(OTHER, "Using a tool", "Used a tool", "Used {count} tools", is_own=True)

TOOLS_BY_WORDS = {
    THINKS: ("sequential_thinking__sequentialthinking",),
    SEARCHES: ("research__web_search",),
    READS_PAGE: ("fetch__fetch", "read_web_page", "workspace__browser_open", "workspace__browser_read", "workspace__youtube_info",
                 "workspace__linkedin_posts"),
    CHECKS_PRICE: ("check_price",),
    READS_FILE: ("workspace__read_file", "research__read_document", "read_attached_file", "homelab__nextcloud_get"),
    SEARCHES_FILES: ("workspace__list_files", "research__search_library", "homelab__nextcloud_list", "homelab__nextcloud_search"),
    WORKS_ON_FILE: ("workspace__write_file", "workspace__edit_file", "convert_file", "make_document", "send_file", "send_picture",
                    "spreadsheet", "drive_save", "drive_share", "workspace__drive_upload", "homelab__nextcloud_upload",
                    "research__reindex_library", "workspace__browser_download", "workspace__browser_upload"),
    LOOKS_AT_PICTURE: ("look_at_attachment", "read_image_text"),
    LISTENS: ("identify_song", "analyse_sound"),
    LOOKS_IN_MEMORY: ("memory__read_graph", "memory__search_nodes", "memory__open_nodes"),
    WORKS_ON_MEMORY: ("memory__create_entities", "memory__create_relations", "memory__add_observations", "memory__delete_entities",
                      "memory__delete_observations", "memory__delete_relations"),
    LOOKS_AT_CHATS: ("recall_conversations", "week_recap"),
    LOOKS_AT_CALENDAR: ("calendar_events", "calendar_app_events"),
    WORKS_ON_CALENDAR: ("calendar_add", "calendar_change", "calendar_remove", "calendar_app_add", "calendar_app_move",
                        "calendar_app_cancel"),
    LOOKS_AT_MAIL: ("email_inbox", "email_read", "workspace__gmail_unread", "workspace__gmail_search", "workspace__gmail_read",
                    "workspace__gmail_message"),
    WORKS_ON_MAIL: ("email_draft", "email_send", "email_reply", "workspace__email_draft_link", "workspace__gmail_send"),
    LOOKS_AT_JOBS: ("list_jobs", "list_scheduled", "list_tasks"),
    WORKS_ON_JOBS: ("schedule_task", "cancel_scheduled", "start_background_task", "add_watcher", "set_daily_briefing",
                    "set_inbox_tidy", "always_allow_inbox_change", "pause_job", "resume_job", "delete_job", "cancel_task",
                    "move_task_first"),
    LOOKS_AT_LISTS: ("list_show", "note_search", "deadlines_show", "tasks_today", "read_later_list", "keep_search"),
    WORKS_ON_LISTS: ("list_add", "list_done", "list_clear", "note_save", "note_delete", "deadline_add", "deadline_done", "tasks_add",
                     "tasks_done", "read_later_add", "keep_add", "voice_note"),
    REVISES: ("card_add", "quiz_next", "quiz_mark", "quiz_progress"),
    LOOKS_AT_SCREEN: ("workspace__look_at_desktop", "workspace__read_screen_text", "workspace__find_on_screen",
                      "workspace__screen_size", "workspace__active_window", "workspace__list_windows", "workspace__get_clipboard",
                      "workspace__read_terminal"),
    USES_COMPUTER: ("workspace__window_action", "workspace__set_clipboard", "workspace__click", "workspace__move_mouse",
                    "workspace__type_text", "workspace__press_keys", "workspace__scroll", "workspace__open_app",
                    "workspace__browser_click", "workspace__browser_type", "workspace__browser_press", "workspace__browser_scroll",
                    "workspace__browser_play", "workspace__youtube_play", "workspace__browser_back", "workspace__own_app_request",
                    "send_screenshot", "send_screen_recording", "start_screen_recording", "stop_screen_recording", "wake_pc",
                    "undo_app_action"),
    RUNS_COMMAND: ("workspace__run_command",),
    LOOKS_AT_CODE: ("research__git",),
    CHECKS_SERVER: ("homelab__proxmox_status", "homelab__weekly_report", "homelab__diagnose", "homelab__service_status",
                    "homelab__pufferpanel_servers", "homelab__list_desktop_snapshots"),
    WORKS_ON_SERVER: ("homelab__start_guest", "homelab__restart_guest", "homelab__pufferpanel_power", "homelab__snapshot_desktop"),
    WORKS_IT_OUT: ("calculate", "calculator", "date_maths", "clock_maths", "convert_units", "work_out"),
    CHECKS_WEATHER: ("weather",),
    CHECKS_TIME: ("date_facts", "place_time", "time__get_current_time", "time__convert_time"),
    CHECKS_RATES: ("convert_currency", "currency_facts"),
    LOOKS_AT_MODELS: ("list_models",),
    CHANGES_MODEL: ("switch_model",),
    ASKS_MODEL: ("ask_other_model",),
    SENDS_NOTIFICATION: ("notify_user",),
    ASKS_PERSON: ("ask_user",),
}
WORDS_OF_TOOL = {name: words for words, names in TOOLS_BY_WORDS.items() for name in names}
PAGE_WORDS = (READS_PAGE, CHECKS_PRICE)
SPEAK_FOR_THEMSELVES = (SEARCHES, CHECKS_PRICE, WORKS_ON_FILE, WORKS_ON_MEMORY, WORKS_ON_CALENDAR, WORKS_ON_MAIL, WORKS_ON_JOBS, WORKS_ON_LISTS,
                        WORKS_ON_SERVER, WORKS_IT_OUT, CHECKS_WEATHER, CHECKS_TIME, CHECKS_RATES, CHANGES_MODEL, SENDS_NOTIFICATION)
FILE_ARGUMENTS = ("path", "path_or_url", "file")


def words_for(tool: str) -> Words:
    return WORDS_OF_TOOL.get(tool, USES_TOOL)


def says_it_did_not_work(words: Words, result) -> bool:
    if not isinstance(result, str) or words not in SPEAK_FOR_THEMSELVES or (words is SEARCHES and pages_found(result)):
        return False
    return bool(DID_NOT_WORK.search(result))


def without_tags(text: str) -> str:
    while (shorter := TAG.sub(" ", text)) != text:
        text = shorter
    return text


def without_unseen_characters(text: str) -> str:
    return "".join(" " if unicodedata.category(letter) in UNSEEN_CATEGORIES else letter for letter in text)


def decoded(text: str) -> str:
    while (plainer := html.unescape(urllib.parse.unquote(text))) != text:
        text = plainer
    return text


def holds_a_secret(text: str) -> bool:
    return any(secret_scrub.scrubbed_with_said_passwords(form) != form for form in {text, decoded(text)})


def plain(text, most: int = DETAIL_CHARS) -> str:
    if not isinstance(text, str):
        return ""
    if holds_a_secret(text):
        return ""
    shown = without_tags(html.unescape(html.unescape(text)))
    shown = " ".join(MARKUP_CHARACTERS.sub(" ", without_unseen_characters(shown)).split())
    return shown if len(shown) <= most else f"{shown[:most - 3].rstrip()}..."


def web_address(url) -> urllib.parse.SplitResult | None:
    if not isinstance(url, str) or len(url) > URL_CHARS:
        return None
    try:
        parts = urllib.parse.urlsplit(url.strip())
        has_a_host = bool(parts.hostname)
    except ValueError:
        return None
    return parts if parts.scheme in WEB_SCHEMES and has_a_host else None


def site_of(url) -> str:
    parts = web_address(url)
    return plain(parts.hostname.removeprefix("www.")) if parts else ""


def page(url, title="") -> dict | None:
    site = site_of(url)
    if not site:
        return None
    shown, named = {"site": site}, plain(title, TITLE_CHARS)
    if named:
        shown["title"] = named
    if link := link_to(web_address(url)):
        shown["url"] = link
    return shown


def link_to(address: urllib.parse.SplitResult) -> str:
    link = urllib.parse.urlunsplit((address.scheme, address.netloc, address.path, "", ""))
    return link if address.username is None and plain(link, URL_CHARS) == link else ""


def words_of_page(shown: dict) -> str:
    link = decoded(shown.get("url", ""))
    return "\n".join([shown.get("title", ""), shown["site"], NOT_A_WORD.sub(" ", link)])


def pages_found(result) -> list[dict]:
    found = [page(url, title) for title, url in RESULT.findall(result)] if isinstance(result, str) else []
    return [shown for shown in found if shown]


def file_name(arguments: dict) -> str:
    named = next((arguments[name] for name in FILE_ARGUMENTS if isinstance(arguments.get(name), str)), "")
    if web_address(named):
        return site_of(named)
    return plain(PurePosixPath(named.replace("\\", "/")).name, TITLE_CHARS)


def detail_of(words: Words, arguments) -> str:
    given = arguments if isinstance(arguments, dict) else {}
    if words is SEARCHES:
        return plain(given.get("query"))
    if words in PAGE_WORDS:
        return site_of(given.get("url"))
    return file_name(given) if words in (READS_FILE, WORKS_ON_FILE) else ""


def pages_of(words: Words, arguments) -> list[dict]:
    given = arguments if isinstance(arguments, dict) else {}
    opened = page(given.get("url")) if words in PAGE_WORDS else None
    return [opened] if opened else []
