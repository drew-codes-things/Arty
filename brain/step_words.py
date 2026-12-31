import html
import re
import unicodedata
import urllib.parse
from pathlib import PurePosixPath
from typing import NamedTuple

import content_screen
import secret_scrub
import web_host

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
ADDRESS_IN_TEXT = re.compile(r"(?<![\w@./-])(?:https?://\S+|(?:(?:[\w-]+\.)+[a-z]{2,}|localhost)\.?(?::\d+)?[/?;#]\S*"
                             r"|[a-z][\w-]*:\d{3,5}[/?;#]\S*"
                             r"|(?:\d{1,3}\.){3}\d{1,3}(?!/\d{1,2}(?!\S))\.?(?::\d+)?[/?;#]\S*)", re.I)
WHITE_SPACE = re.compile(r"\s+")
SPACE_IN_AN_ADDRESS = "+"
MOST_ENCODED_LAYERS = 3
WORD_WITH_AN_AT = re.compile(r"(?<!\S)[^\s@]++@\S+")
NAME_AND_PASSWORD = re.compile(r"(?!\W*mailto:[^@:]+@)[^@:]+:[^@]+@", re.I)
SCHEME = re.compile(r"https?://", re.I)
NAMES_THE_PAGE = re.compile(
    r"v|p|list|page|item|article|story|product|sku|doc|document|title|video|viewkey|clip|thread|topic|post|entry|node|isbn"
    r"|(?!.*(?:clid|session|utm_|client|track|user|^sid$)).*id", re.I)
SECRET_FOLLOWS = re.compile(
    r"/(?:[^/]*(?:token|secret|password|passwd|api[-_]?key)s?|[^/]*password[-_]?reset|reset|invite|magic[-_]?(?:link|log-?in)"
    r"|(?:log-?in|sign-?in|auth|sso)/magic)/", re.I)
HOSTS_OF_HOOKS = re.compile(r"(?:web)?hooks?\.", re.I)
CALENDAR_FILE = ".ics"
UNIQUE_KEY = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
BETWEEN_PIECES = re.compile(r"[\W_]+")
CASELESS = "~"
CASELESS_WORD = re.compile(CASELESS + "{2,}")
LETTERS_OF_A_DATE = "\u5e74\u6708\u65e5"
SHORT_PIECE_CHARS = 5
MOST_UNREADABLE_CHARS = 7
READABLE_PIECE = re.compile(r"\d{1,20}|\d{0,4}[A-Z]?[a-z]{1,20}\d{0,8}|[A-Z]{1,12}\d{0,8}|[A-Z0-9]{1,10}"
                            r"|(?=.{1,40}$)[a-z]?(?:[A-Z]{0,3}[a-z]{2,}){1,4}[A-Z]{0,3}\d{0,6}|(.)\1*")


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
CHOOSES_MODEL = Words(OTHER, "Choosing the model", "Chose the model")
NOTES_FOR_YOU = Words(OTHER, "Leaving you a note", "Left you a note", is_own=True, joins=False)
WAITS_FOR_ENGINE = Words(OTHER, "Waiting for the engine", "Waited for the engine")
LOOKS_IN_MEMORY = Words(MEMORY, "Looking in my memory", "Looked in my memory", is_own=True)
SEARCHES = Words(SEARCH, "Searching the web", "Searched the web", joins=False)
LOOKS_IN_SECURITY_LIBRARY = Words(SEARCH, "Looking in the security library", "Looked in the security library")
GRADES_WEBSITE = Words(READ, "Checking a website", "Checked a website", "Checked {count} websites")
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
LOOKS_AT_HOME = Words(HOME, "Checking your home devices", "Checked your home devices", is_own=True)
WORKS_ON_HOME = Words(HOME, "Working on a home device", "Worked on a home device", "Worked on {count} home devices", is_own=True)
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
    LOOKS_IN_SECURITY_LIBRARY: ("security_reference",),
    READS_PAGE: ("fetch__fetch", "read_web_page", "workspace__browser_open", "workspace__browser_read", "workspace__browser_listed", "workspace__youtube_info",
                 "workspace__linkedin_posts"),
    GRADES_WEBSITE: ("workspace__browser_grade",),
    CHECKS_PRICE: ("check_price",),
    READS_FILE: ("workspace__read_file", "research__read_document", "read_attached_file", "homelab__nextcloud_get"),
    SEARCHES_FILES: ("workspace__list_files", "research__search_library", "homelab__nextcloud_list", "homelab__nextcloud_search"),
    WORKS_ON_FILE: ("workspace__write_file", "workspace__edit_file", "convert_file", "make_document", "send_file", "send_picture",
                    "spreadsheet", "drive_save", "drive_share", "workspace__drive_upload", "homelab__nextcloud_upload",
                    "research__reindex_library", "workspace__browser_download", "workspace__browser_upload"),
    LOOKS_AT_PICTURE: ("look_at_attachment", "read_image_text", "workspace__browser_sight_look", "workspace__browser_sight_point"),
    LISTENS: ("identify_song", "analyse_sound"),
    LOOKS_IN_MEMORY: ("memory__read_graph", "memory__search_nodes", "memory__open_nodes"),
    WORKS_ON_MEMORY: ("memory__create_entities", "memory__create_relations", "memory__add_observations", "memory__delete_entities",
                      "memory__delete_observations", "memory__delete_relations"),
    LOOKS_AT_CHATS: ("recall_conversations", "week_recap"),
    LOOKS_AT_CALENDAR: ("calendar_events", "calendar_app_events"),
    WORKS_ON_CALENDAR: ("calendar_add", "calendar_change", "calendar_remove", "calendar_app_add", "calendar_app_move",
                        "calendar_app_cancel"),
    LOOKS_AT_MAIL: ("email_inbox", "email_read", "workspace__gmail_unread", "workspace__gmail_search", "workspace__gmail_read",
                    "workspace__gmail_message", "workspace__gmail_account"),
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
                    "undo_app_action", "workspace__browser_sight_click"),
    RUNS_COMMAND: ("workspace__run_command",),
    LOOKS_AT_CODE: ("research__git",),
    CHECKS_SERVER: ("homelab__proxmox_status", "homelab__weekly_report", "homelab__diagnose", "homelab__service_status",
                    "homelab__pufferpanel_servers", "homelab__list_desktop_snapshots", "homelab__media_new", "homelab__media_playing",
                    "homelab__media_search", "homelab__media_coming_up", "homelab__media_scan_status", "homelab__plan_state"),
    WORKS_ON_SERVER: ("homelab__start_guest", "homelab__restart_guest", "homelab__stop_guest", "homelab__pufferpanel_power",
                      "homelab__snapshot_desktop", "homelab__media_scan", "homelab__media_request", "homelab_plan_make", "homelab_plan_run"),
    LOOKS_AT_HOME: ("home_devices",),
    WORKS_ON_HOME: ("home_control",),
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
FILE_ARGUMENTS = ("path", "path_or_url", "file")


def words_for(tool: str) -> Words:
    return WORDS_OF_TOOL.get(tool, USES_TOOL)


def without_tags(text: str) -> str:
    while (shorter := TAG.sub(" ", text)) != text:
        text = shorter
    return text


def without_unseen_characters(text: str) -> str:
    return "".join(" " if unicodedata.category(letter) in UNSEEN_CATEGORIES else letter for letter in without_glue(text))


def without_glue(text: str) -> str:
    return text if text.isascii() else "".join(letter for letter in text if not content_screen.is_glue(letter))


def in_plain_characters(text: str) -> str:
    return unicodedata.normalize("NFKC", without_glue(text)).translate(web_host.DOT_LOOKALIKES)


def normalised(text: str) -> str:
    for _ in range(MOST_ENCODED_LAYERS):
        text = html.unescape(urllib.parse.unquote(in_plain_characters(text)))
    return WHITE_SPACE.sub(SPACE_IN_AN_ADDRESS, in_plain_characters(text))


def decoded(text: str) -> str:
    while (plainer := html.unescape(urllib.parse.unquote(text))) != text:
        text = plainer
    return text


def holds_a_secret(text: str) -> bool:
    return any(secret_scrub.scrubbed_with_said_passwords(form) != form for form in {text, decoded(text)})


def without_markup(text: str) -> str:
    shown = without_tags(html.unescape(html.unescape(text)))
    return " ".join(MARKUP_CHARACTERS.sub(" ", without_unseen_characters(shown)).split())


def holds_markup(text: str) -> bool:
    shown = html.unescape(html.unescape(text))
    return (shown != text or TAG.search(shown) is not None or MARKUP_CHARACTERS.search(shown) is not None
            or any(letter.isspace() and letter != " " for letter in shown) or without_unseen_characters(shown) != shown)


def fully_plain(text: str) -> str:
    for _ in range(MOST_ENCODED_LAYERS):
        if (plainer := in_plain_characters(decoded(text))) == text:
            break
        text = plainer
    return text


def holds_an_address(text: str) -> bool:
    forms = (joined_up(text), without_markup(text))
    plainer = [fully_plain(form) for form in forms]
    return any(ADDRESS_IN_TEXT.search(form) or WORD_WITH_AN_AT.search(form) for form in (*forms, *plainer))


def forms_a_secret_may_hide_in(text: str) -> set[str]:
    joined = joined_up(text)
    without_odd_spaces = "".join(letter for letter in html.unescape(html.unescape(joined)) if letter == " " or not letter.isspace())
    return {with_hosts_for_addresses(text), with_hosts_for_addresses(joined), with_hosts_for_addresses(without_odd_spaces)}


def joined_up(text: str) -> str:
    shown = html.unescape(html.unescape(text))
    while (shorter := TAG.sub("", shown)) != shown:
        shown = shorter
    unseen_gone = "".join(letter for letter in without_glue(shown) if unicodedata.category(letter) not in UNSEEN_CATEGORIES)
    return MARKUP_CHARACTERS.sub("", unseen_gone)


def plain(text, most: int = DETAIL_CHARS) -> str:
    if not isinstance(text, str):
        return ""
    if any(map(holds_a_secret, forms_a_secret_may_hide_in(text))):
        return ""
    if holds_markup(text) and holds_an_address(text):
        return ""
    shown = " ".join(" ".join(map(harmless_word, without_markup(with_harmless_addresses(text)).split())).split())
    if holds_a_secret(shown):
        return ""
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
    if parts is None or holds_a_secret(parts.netloc):
        return ""
    return plain(parts.hostname.removeprefix("www."))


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


def with_harmless_addresses(text: str) -> str:
    return WORD_WITH_AN_AT.sub(without_a_password, ADDRESS_IN_TEXT.sub(harmless_address, text))


def harmless_word(word: str) -> str:
    shown = with_harmless_addresses(word)
    plainer = normalised(shown)
    if with_harmless_addresses(plainer) == plainer:
        return shown
    return without_markup(with_harmless_addresses(normalised(word)))


def with_hosts_for_addresses(text: str) -> str:
    return ADDRESS_IN_TEXT.sub(host_as_written, text)


def host_as_written(found: re.Match) -> str:
    written = found[0] if SCHEME.match(found[0]) else f"https://{found[0]}"
    try:
        return urllib.parse.urlsplit(written).netloc.rpartition("@")[2]
    except ValueError:
        return ""


def harmless_address(found: re.Match) -> str:
    has_scheme = SCHEME.match(found[0]) is not None
    address = web_address(found[0] if has_scheme else f"https://{found[0]}")
    if address is None:
        return ""
    link = link_to(address)
    return (link if has_scheme else link.removeprefix("https://")) or address.hostname


def without_a_password(found: re.Match) -> str:
    if not NAME_AND_PASSWORD.match(found[0]):
        return found[0]
    address = web_address(f"https://{found[0]}")
    return address.hostname if address is not None and address.username is not None else ""


def is_at_home(host: str) -> bool:
    import web_pages

    return web_pages.is_home_address(f"http://{host}/")


def link_to(address: urllib.parse.SplitResult) -> str:
    path = "/".join(segment.partition(";")[0] for segment in address.path.split("/"))
    link = urllib.parse.urlunsplit((address.scheme, address.netloc, path, "", ""))
    host = normalised(address.netloc)
    if "@" in host or is_at_home(host) or holds_a_secret(link) or lost_its_page(address) \
            or may_open_a_door(host, path):
        return ""
    return link if without_markup(link) == link else ""


def lost_its_page(address: urllib.parse.SplitResult) -> bool:
    names = [name for name, _ in urllib.parse.parse_qsl(address.query.replace(";", "&"), keep_blank_values=True)]
    return address.fragment.startswith(("/", "!")) or any(NAMES_THE_PAGE.fullmatch(name) for name in names)


def may_open_a_door(host: str, path: str) -> bool:
    segments = [segment for segment in normalised(decoded(path)).split("/") if segment]
    if segments and (HOSTS_OF_HOOKS.match(host) or segments[-1].casefold().endswith(CALENDAR_FILE)):
        return True
    return SECRET_FOLLOWS.search(f"/{'/'.join(segments)}") is not None or any(map(is_unreadable, segments))


def in_latin_shape(letter: str) -> str:
    if letter.isascii():
        return letter
    if letter.isdecimal():
        return "0"
    if letter in LETTERS_OF_A_DATE:
        return " "
    return "A" if letter.isupper() else "a" if letter.islower() else CASELESS


def pieces_of(segment: str) -> list[str]:
    shape = "".join(map(in_latin_shape, BETWEEN_PIECES.sub(" ", segment)))
    return CASELESS_WORD.sub(" ", shape).replace(CASELESS, "a").split()


def is_unreadable(segment: str) -> bool:
    if secret_scrub.EMAIL_ADDRESS.search(segment) or UNIQUE_KEY.search(segment):
        return True
    unreadable = [piece for piece in pieces_of(segment) if not READABLE_PIECE.fullmatch(piece)]
    return any(len(piece) > SHORT_PIECE_CHARS for piece in unreadable) or sum(map(len, unreadable)) > MOST_UNREADABLE_CHARS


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
