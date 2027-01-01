import fnmatch
import functools
import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Sequence
from urllib.parse import urlparse, urlsplit

import click_rules
import home_assistant
import homelab_plan_store
import installs
import known_tools
import outside_commands
import page_grading
import page_keys
import page_problems
import page_target
import prices
import short_yes
import switch_commands
import wake_pc
import web_app_tools
import web_host

log = logging.getLogger("brain")

URL_LINE = re.compile(r"^(?P<title>.*) \| (?P<url>https?://\S+)$", re.MULTILINE)
OPEN_PAGE = re.compile(rf"(?:{page_problems.BROWSER_START})?[^\n]* \| (?P<url>\S+)(?=\n|\Z)")
WEB_START = ("http://", "https://")
BROWSER_ERROR = "browser error:"
GUEST_LINE = re.compile(r"^(?P<kind>VM|CT) (?P<vmid>\d+) (?P<name>[^\s(:]*)", re.MULTILINE)
ACTION_WORDS = {
    "homelab__start_guest": "start",
    "homelab__restart_guest": "restart",
    "homelab__stop_guest": "stop",
    "homelab__pufferpanel_power": "{action}",
    "homelab__media_scan": "start a scan of your media library",
    "homelab__media_request": "ask your request app, which may approve it at once because its key acts as the app's owner, for",
}
NAMES_EVERY_DETAIL = frozenset({"homelab__media_request"})
APPROVAL_START = (r"yes|yep|yeah|yup|ok|okay|sure|go ahead|go for it|do it|approved?|confirm(?:ed)?|send it|post it|"
                  r"publish it|please do")
APPROVAL_MORE = APPROVAL_START + r"|please|thanks|thank you|and|now|fine|sounds good|absolutely|definitely"
PLAIN_APPROVAL = re.compile(rf"\W*(?:{APPROVAL_START})(?:\W+(?:{APPROVAL_MORE}))*\W*", re.IGNORECASE)
GERMAN_APPROVAL = re.compile(r"\W*(?:ja|mache? das)(?:\W+(?:ja|mache? das|bitte|danke))*\W*", re.IGNORECASE)
HALF_READ_REMINDER = "setting a reminder from a sentence I may not have understood in full: "
REMINDER_CARDS = (HALF_READ_REMINDER, "using schedule task with ")
COMMAND_TOOLS = {"workspace__run_command": "command", "workspace__open_app": "command", "workspace__type_text": "text"}
PAGE_ACTIONS = {"workspace__browser_click", "workspace__browser_type", "workspace__browser_press", "workspace__browser_upload",
                "workspace__browser_download"}
PRESSING, TYPING_IN, UPLOADING = "workspace__browser_press", "workspace__browser_type", "workspace__browser_upload"
CLICKING = "workspace__browser_click"
FOCUS, AIMED = "focus", "aimed"
TOO_OLD_TO_TIE = " (the browser helper on the computer or the tool server is too old to tie your yes to what is on the page, so please update it)"
NOT_DONE_TOO_OLD = ("nothing was done: the browser helper on the computer or the tool server is older than Arty and can't tie a yes to what is on the page, and a press "
                    "that may pay, send or delete is refused then, not asked about. Tell the owner to update it; until then they can do it by hand in the browser")
UNKNOWN_TO_AN_OLD_HELPER = "unknown action"
BOUND_TO = " (mark {mark} of this address, this thing and the words beside it)"
UNREAD_PAGE = "a page I haven't read this turn"
LOOK_SAID = ". The look came back with {said}"
SHOWN_LOOK_CHARS = 200
CLICKING_ACTIONS = frozenset({"workspace__browser_click", "workspace__browser_upload"})
SHOWN_ON_A_USUAL_CARD = {"workspace__browser_click": ("target",), "workspace__browser_type": ("text", "target", "submit"),
                         "workspace__browser_press": ("keys",), "workspace__browser_upload": ("path",),
                         "workspace__browser_download": ("target",), "workspace__press_keys": ("keys",),
                         "workspace__click": ("x", "y")}
DESKTOP_INPUT = {"workspace__press_keys", "workspace__click"}
ACTIVATING_KEYS = re.compile(r"\b(enter|return|space|kp_enter)\b", re.IGNORECASE)
SHOWN_COMMAND_CHARS = 200
SWITCH_NOTE = ("which could change whether the apps may change my settings. That is yours to decide, so I ask each time, whatever your own rules say. "
               "I go by the words of a command and ask when I can't tell")
SHELL_OPERATORS = re.compile(r"&&|\|\||[|;`]|\$\(|>")
LOWERCASE_START = re.compile(r"^(?:sudo\s+)?(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*[a-z0-9_./~-]")
UNTRUSTED_READS = ["fetch__*", "research__web_search", "research__read_document", "research__search_library", "workspace__browser_*",
                   "workspace__gmail_*", "workspace__read_file", "workspace__read_screen_text", "workspace__get_clipboard",
                   "homelab__nextcloud_get", "homelab__nextcloud_search", "read_attached_file", "spreadsheet",
                   "identify_song", "read_image_text", "look_at_attachment", "analyse_sound", "chrome_*", "computer_read_file",
                   "computer_look", "computer_camera",
                   "computer_search", "computer_find_files", "computer_list_files", "read_clipboard", "desktop_notifications",
                   "desktop_windows", "email_inbox", "email_read", "calendar_app_events", "arty_browser_*",
                   "read_web_page", "check_price", "security_reference", "workspace__look_at_desktop", "workspace__youtube_info", "workspace__youtube_play",
                   "workspace__read_terminal", "workspace__find_on_screen", "workspace__linkedin_posts", "workspace__list_windows",
                   "workspace__active_window", "research__git", "homelab__nextcloud_list", "homelab__pufferpanel_servers",
                   "homelab__media_new", "homelab__media_playing", "homelab__media_search", "homelab__media_coming_up", "homelab__media_request",
                   "calendar_events", "note_search", "quiz_next", "quiz_progress", "list_show", "list_add", "list_done",
                   "deadlines_show", "deadline_done", "recall_conversations", "list_tasks", "list_scheduled",
                   "week_recap", "plugin__*", *web_app_tools.READS, *home_assistant.TOOLS]
PLUGIN_TOOLS = ["plugin__*"]
AFTER_UNTRUSTED = ["memory__create_*", "memory__add_*", "memory__delete_*", "workspace__run_command", "workspace__type_text",
                   "workspace__open_app", "workspace__press_keys", "workspace__click", "workspace__write_file", "workspace__edit_file",
                   "workspace__set_clipboard", "workspace__email_draft_link", "email_draft", "homelab__nextcloud_upload",
                   "start_background_task", "schedule_task", "add_watcher", "set_daily_briefing", "set_inbox_tidy",
                   "always_allow_inbox_change", "pause_job", "resume_job", "delete_job", "cancel_task", "move_task_first", "workspace__own_app_request",
                   "workspace__drive_upload", "workspace__gmail_send", "voice_note", *web_app_tools.WRITES]
SCREEN_NOTE = re.compile(r"<\s*screen\b", re.IGNORECASE)
LOCAL_CLIENT_TOOLS = ["read_file", "list_files", "glob", "grep", "search", "write_file", "edit_file", "multi_edit",
                      "notebook_edit", "run_command", "command_output", "stop_command", "todo_write", "undo_edits"]
ALWAYS_OUTSIDE_CLIENT_TOOLS = ["web_*", "*browser_*"]
CLIENT_COMMAND_TOOLS = ["run_command"]
THINKING_SAFE_TOOLS = frozenset({
    "use_tools", "time__get_current_time", "time__convert_time", "calculate", "date_maths", "date_facts", "clock_maths",
    "place_time", "convert_units", "list_clear", "note_save", "note_delete", "deadline_add", "card_add", "quiz_mark"})
UNTRUSTED_NOTE = "asked for after reading outside content (a web page, email or file)"
UNPROVEN_NOTE = ("asked because the model in use hasn't passed its check-up (say \"run the model check-up\" to start it; "
                 "these questions end when it passes)")
ELSEWHERE_NOTE = ("asked because the model in use runs on another server, where Arty can't check it (these questions end with a "
                  "model on this server that passes its check-up)")
MOST_UNPROVEN_TOOLS = 24
UNPROVEN_SHOWN_CHARS = 600
LEAST_SHOWN_CHARS = 40
MOST_OTHER_DETAILS = 15
LONGEST_TOUCHED_CHARS = 4096
LONG_TEXT_LABELS = frozenset({"text", "content", "contents", "body", "data"})
LABEL_WORD = re.compile(r"[a-z]+")
TOUCHED_FIRST = tuple(map(frozenset, (
    ("path", "paths", "file", "files", "filename", "folder", "directory", "dir", "target", "source", "destination", "dest", "dst", "src", "output"),
    ("command", "commands", "cmd", "script", "sql", "query"),
    ("url", "urls", "uri", "link", "address", "host", "domain", "repo", "repository"),
    ("to", "recipient", "recipients", "cc", "bcc", "email", "emails", "phone", "contact", "from", "account", "user"),
    ("name", "names", "title", "subject", "id", "vmid", "event", "list", "server", "device"),
    ("amount", "price", "total", "cost", "sum", "currency", "quantity"))))
LOOKS_LIKE_A_PLACE = re.compile(r'(?:^|")(?:~?/|\.{1,2}/|[a-z]:\\|[a-z][a-z0-9+.-]*://)|^[^\s@]+@[^\s@]+$', re.IGNORECASE)
SEEN_AS_SPACE = "\t\n\r"
UNSEEN_MARK = "[U+{code:04X}]"
MARK_OF_AN_UNSEEN = re.compile(r"\[U\+[0-9A-F]{4,6}\]", re.IGNORECASE)
WEB_READS = {"read_web_page": "url", "check_price": "url", "fetch__fetch": "url", "read_later_add": "url",
             "research__read_document": "path_or_url", "workspace__browser_open": "url", page_grading.TOOL: "url", "workspace__youtube_info": "video",
             "research__git": "repo"}
ADDRESS_OR_SOMETHING_ELSE = frozenset({"research__read_document", "workspace__youtube_info", "research__git"})
REMOTE_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://|[^\s/@:]+@[^\s/:]+:", re.IGNORECASE)
WEB_LINK = re.compile(r"https?://[^\s<>\"'`\])]+")
LINK_END = ".,;:!?"
WWW_BEFORE_A_SITE = re.compile(r"\Ahttps://www\.(?=[^/?#:]+\.)")
AROUND_AN_ADDRESS = "<>\"'`()[]{},;:!?."
PIECE_WITH_A_HOST = re.compile(r"(?:[^\W_]|[.%\u00ad\u0300-\u036f\u200b-\u200d\u2060\ufeff-])+")
MAY_NAME_AN_ADDRESS = re.compile(r"://|\w[.\u3002\uff0e\uff61]\w")
PLAIN_HOST = re.compile(r"[a-z0-9.-]+")
FILE_NAME_ENDINGS = frozenset({
    "md", "txt", "py", "js", "mjs", "ts", "tsx", "jsx", "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "csv", "tsv",
    "log", "html", "htm", "css", "xml", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "png", "jpg", "jpeg",
    "gif", "svg", "webp", "zip", "gz", "tgz", "tar", "7z", "rar", "c", "h", "cpp", "hpp", "java", "kt", "kts", "php",
    "sql", "lock", "env", "bak", "tmp", "exe", "dll", "apk", "deb", "mp3", "mp4", "wav", "mov", "mkv", "ipynb", "bat",
    "ps1"})
MOST_NAMED_SITE_PATH_CHARS = 40
MOST_REQUEST_CHARS_SCANNED = 4000
MOST_TYPED_CHARS_SCANNED = 100_000
MOST_ADDRESS_CHARS = 2048
MAX_SEEN_LINKS = 600
SHOWN_LINK_CHARS = 200
UNSEEN_LINK_NOTE = ("reading {url}, a web address that didn't come from you or from a page read for this reply (after "
                    "reading outside content, a made-up address could carry what was read to another site)")

PHONE_APPS_NEVER_WORKED = re.compile(
    r"^android$|^com\.android\.(?:systemui|vending|providers|keyguard)|^com\.google\.android\.gms|^app\.arty(?:\.|$)|^arty$|settings|"
    r"permission|installer|securitycenter|safecenter|devicepolicy|accessibility|samsungapps|fdroid|appmarket|appstore|play store|"
    r"bank(?!sy)|wallet|paypal|pay(?:\.|$)|\.pay|\bpay\b|payment|revolut|monzo|starling|n26|transferwise|\bwise\b|venmo|squareup\.cash|"
    r"cash app|klarna|clearpay|coinbase|binance|kraken|metamask|crypto|bitcoin|trading ?212|robinhood|etoro|barclay|hsbc|lloyds|natwest|"
    r"santander|halifax|nationwide|\bchase\b|amex|american ?express|mastercard|\bvisa\b|sparkasse|credit|finance|money|keepass|bitwarden|"
    r"1password|onepassword|agilebits|lastpass|dashlane|enpass|nordpass|proton ?pass|proton\.android\.pass|passwords?|passkey|authenticator|"
    r"authy|\botp|\b2fa|yubi|duosecurity|twofas|aegis", re.IGNORECASE)
PHONE_APP_REFUSED = ("I never work {app} through the screen: banks, payment, password and code apps, Android's settings, permission and "
                     "install screens and my own app are always refused.")
PHONE_APP_NOT_TICKED = ("{app} isn't ticked on the phone, so I can't see or press anything in it. Only the owner can tick it, on the phone itself, "
                        "under More, Work other apps.")


def phone_app_refusal(names: list[str], is_ticked: bool) -> str | None:
    if any(PHONE_APPS_NEVER_WORKED.search(name.strip()) for name in names):
        return PHONE_APP_REFUSED.format(app=names[0])
    return None if is_ticked else PHONE_APP_NOT_TICKED.format(app=names[0])


def is_a_go_ahead(text: str) -> bool:
    return bool(PLAIN_APPROVAL.fullmatch(short_yes.plain_words(text))) or short_yes.says_to_send_now(text)


def is_a_german_go_ahead(text: str) -> bool:
    return GERMAN_APPROVAL.fullmatch(short_yes.plain_words(text)) is not None


def agrees_to_a_reminder(said: str, reason: str | None) -> bool:
    return reason is not None and reason.startswith(REMINDER_CARDS) and is_a_german_go_ahead(said)


def is_plain_approval(text: str) -> bool:
    return is_a_go_ahead(text) and not short_yes.only_says_to_send(text)


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def shown_command(command: str) -> str:
    if len(command) <= SHOWN_COMMAND_CHARS:
        return command
    return f"{command[:SHOWN_COMMAND_CHARS]}... (full command {fingerprint(command)})"


def looks_like_a_command(line: str) -> bool:
    line = line.strip()
    return bool(LOWERCASE_START.match(line) or SHELL_OPERATORS.search(line))


def checked_text(name: str, text: str) -> str:
    if name != "workspace__type_text":
        return text
    return "\n".join(line for line in text.splitlines() if looks_like_a_command(line))


def install_checked_text(name: str, checked: str) -> str:
    if name != "workspace__type_text":
        return checked
    return "\n".join(line for line in checked.splitlines() if installs.names_a_known_program(line))


def is_sensitive_host(context: dict, rules: dict) -> bool:
    host = (urlparse(context.get("url", "")).hostname or "").lower()
    return any(host == domain or host.endswith("." + domain) for domain in rules.get("domains", []))


def desktop_input_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    if not is_sensitive_host(context, rules):
        return None
    host = urlparse(context.get("url", "")).hostname
    if name == "workspace__click":
        return f"clicking at {arguments.get('x')}, {arguments.get('y')} while {host} is open"
    keys = str(arguments.get("keys", ""))
    return f"pressing {keys} while {host} is open" if ACTIVATING_KEYS.search(keys) else None


def page_unknown(name: str, context: dict) -> bool:
    return name in PAGE_ACTIONS and not context.get("url")


def remember_tool_result(context: dict, tool_name: str, result: str, rules: dict | None = None, is_the_owners: bool = False):
    """Track guest names from Proxmox status, and the browser's current page and numbered items."""
    if matches(tool_name, PLUGIN_TOOLS):
        context["untrusted"] = True
    elif matches(tool_name, configured_names(rules, "untrusted_reads", UNTRUSTED_READS)):
        if not is_the_owners:
            context["untrusted"] = True
        remember_links(context, result)
    if tool_name == "homelab__proxmox_status":
        context["guests"] = {match["vmid"]: f'{match["kind"]} {match["vmid"]} ({match["name"]})' if match["name"]
                             else f'{match["kind"]} {match["vmid"]}' for match in GUEST_LINE.finditer(result)}
        return
    if not tool_name.startswith("workspace__browser_"):
        return
    if tool_name != page_grading.TOOL and not result.startswith(BROWSER_ERROR) and (page := OPEN_PAGE.match(result)):
        remember_address(context, page["url"])
    # Remember an unresolved login wall / bot check, so a background task can't just give up on it.
    if result.startswith("BLOCKED:"):
        context["blocked"] = urlparse(context.get("url", "")).hostname or "the website"
    else:
        context.pop("blocked", None)


def remember_address(context: dict, url: str) -> None:
    context["url"] = url if url.startswith(WEB_START) else ""


def remember_listing(context: dict, listing: str) -> None:
    context["elements"], context["element_kinds"], context["has_no_items"], context["focus"], context["looks"] = {}, {}, False, {}, {}
    context["hears_keys"] = True
    context["sends"], context["details"], context["cannot_tie"], context["unseen"] = {}, {}, not listing or UNKNOWN_TO_AN_OLD_HELPER in listing, []
    context["look_failed"] = "" if context["cannot_tie"] else click_rules.quoted(listing, SHOWN_LOOK_CHARS)
    try:
        page = json.loads(listing)
    except ValueError:
        return
    if not isinstance(page, dict) or not isinstance(page.get("url"), str):
        return
    names, kinds = page.get("names"), page.get("kinds")
    if not isinstance(names, dict) or not isinstance(kinds, dict):
        return
    context["look_failed"] = ""
    remember_address(context, page["url"])
    context["cannot_tie"] = page.get("ties") != click_rules.TIES
    context["sends"] = {what: sent for what, sent in page["sends"].items() if isinstance(sent, dict)} if isinstance(page.get("sends"), dict) else {}
    context["details"] = {what: detail for what, detail in page["details"].items() if isinstance(detail, dict)} if isinstance(page.get("details"), dict) else {}
    listed = [number for number, name in names.items() if isinstance(name, str) and isinstance(kinds.get(number), str)]
    context["elements"] = {number: names[number] for number in listed}
    context["element_kinds"] = {number: kinds[number] for number in listed}
    context["has_no_items"] = not names and not page.get("moved")
    context["focus"] = page["focus"] if isinstance(page.get("focus"), dict) else {}
    context["hears_keys"] = page.get("hears_keys") is not False
    looks = page["looks"] if isinstance(page.get("looks"), dict) else {}
    context["looks"] = {what: look for what, look in looks.items() if isinstance(look, list) and len(look) == 2 and all(isinstance(part, str) for part in look)}
    context["unseen"] = [str(what) for what in page["unseen"]] if isinstance(page.get("unseen"), list) else []
    if context["looks"]:
        context["unseen"] += [number for number in listed if number not in context["looks"]]


def named_target(target, context: dict) -> tuple[str, bool]:
    try:
        read = page_target.read(target)
    except page_target.UnclearTarget:
        return str(target), False
    names = context.get("elements") or {}
    if read.is_item:
        return names.get(read.text, read.text), read.text in names
    named = called_the_same(read.text, names)
    return names[named[0]] if len(named) == 1 else read.text, True


def called_the_same(label: str, elements: dict) -> list[str]:
    wanted = click_rules.same_name(label)
    return [number for number, name in elements.items() if wanted and click_rules.same_name(name) == wanted]


def shown_target(target, context: dict) -> str:
    label = named_target(target, context)[0]
    elements = context.get("elements") or {}
    is_from_the_page = isinstance(target, str) and (target in elements or len(called_the_same(label, elements)) == 1)
    return click_rules.quoted(label) if is_from_the_page else f'"{label}"'


def starting_context(has_attachment: bool) -> dict:
    return {"untrusted": True} if has_attachment else {}


def remember_client_results(context: dict, tool_names: list[str], rules: dict | None = None):
    reads = configured_names(rules, "untrusted_reads", UNTRUSTED_READS)
    if any(matches(name, reads) for name in tool_names):
        context["untrusted"] = True


@functools.cache
def warn_about_bad_names(key: str, shown: str) -> None:
    log.warning("brain.json approval.%s must be a list of tool names, not %s; using the built-in list", key, shown)


def configured_names(rules: dict | None, key: str, built_in: list[str]) -> list[str]:
    names = (rules or {}).get(key, built_in)
    if isinstance(names, list) and all(isinstance(name, str) for name in names):
        return names
    warn_about_bad_names(key, repr(names))
    return built_in


def keeps_thinking_after(tool_name: str) -> bool:
    return tool_name in THINKING_SAFE_TOOLS


def carries_a_screen_note(texts: list[str]) -> bool:
    return any(SCREEN_NOTE.search(text) for text in texts)


def reads_outside_content(tool_names: list[str], rules: dict | None = None) -> bool:
    reads = configured_names(rules, "untrusted_reads", UNTRUSTED_READS)
    return any(matches(name, reads) for name in tool_names)


def client_results_read_outside_content(tool_names: list[str], rules: dict | None = None) -> bool:
    if not tool_names:
        return False
    outside = ALWAYS_OUTSIDE_CLIENT_TOOLS + UNTRUSTED_READS + configured_names(rules, "untrusted_reads", UNTRUSTED_READS)
    local = configured_names(rules, "local_client_tools", LOCAL_CLIENT_TOOLS)
    return any(matches(name, outside) or not matches(name, local) for name in tool_names)


def command_reads_outside(arguments) -> bool:
    command = arguments.get("command") if isinstance(arguments, dict) else None
    if not isinstance(command, str):
        return True
    try:
        return outside_commands.reads_outside(command)
    except Exception:
        log.exception("could not tell whether a command reads outside, so it counts as if it does")
        return True


def client_result_reads_outside(name: str, arguments, rules: dict | None = None) -> bool:
    if client_results_read_outside_content([name], rules):
        return True
    return matches(name, CLIENT_COMMAND_TOOLS) and command_reads_outside(arguments)


def remember_client_links(context: dict, results: list[tuple[str, str]], rules: dict | None = None):
    reads = configured_names(rules, "untrusted_reads", UNTRUSTED_READS)
    for name, text in results:
        if matches(name, reads) and not matches(name, PLUGIN_TOOLS):
            remember_links(context, text)


def link_key(url: str) -> str:
    base, hashmark, fragment = str(url or "").strip().partition("#")
    return (base if "?" in base else base.rstrip("/")) + hashmark + fragment


def same_link(url: str) -> str:
    return link_key(str(url or "").strip().rstrip(LINK_END))


def link_keys_in(text) -> list[str]:
    keys = []
    for link in WEB_LINK.findall(str(text or "")):
        key = same_link(link)
        keys += [key, key.partition("#")[0]] if "#" in key else [key]
    return [key for key in keys if key]


def remember_links(context: dict, text) -> None:
    seen = context.setdefault("seen_links", [])
    for key in link_keys_in(text):
        if key not in seen:
            seen.append(key)
    del seen[:-MAX_SEEN_LINKS]


def without_www(host: str) -> str:
    return host[len("www."):] if host.startswith("www.") else host


def named_hosts(request_text: str) -> set[str]:
    said = str(request_text or "")[:MOST_REQUEST_CHARS_SCANNED].lower()
    hosts = set()
    for token in filter(PLAIN_HOST.fullmatch, PIECE_WITH_A_HOST.findall(said)):
        typed = without_www(token.strip(".-"))
        if "." in typed and (token.startswith("www.") or not is_file_name(typed)):
            hosts |= {typed, prices.registrable_name(f"https://{typed}")}
    return hosts


def is_file_name(typed: str) -> bool:
    return typed.rsplit(".", 1)[-1] in FILE_NAME_ENDINGS


def site_named_in(url: str, request_text: str) -> bool:
    try:
        parts = urlsplit(url)
        host = without_www((parts.hostname or "").lower().rstrip("."))
    except ValueError:
        return False
    is_short_plain_address = not parts.query and not parts.fragment and len(parts.path) <= MOST_NAMED_SITE_PATH_CHARS
    return bool(host) and is_short_plain_address and host in named_hosts(request_text)


def typed_address_key(url: str) -> str:
    try:
        page = web_host.page_address(url)
    except web_host.UnclearAddress:
        return ""
    return WWW_BEFORE_A_SITE.sub("https://", link_key(page.url)) if page.scheme == "https" else ""


def reads_as_an_address(word: str) -> bool:
    if "://" in word:
        return True
    host = web_host.written_host(re.split(r"[/?#:]", word, maxsplit=1)[0])
    if "." not in host or (is_file_name(host) and not host.startswith("www.")):
        return False
    return not host[-1:].isdigit() or web_host.older_ipv4_form(host) == host


def is_typed_address(url: str, typed: str) -> bool:
    if len(str(url)) > MOST_ADDRESS_CHARS:
        return False
    key = typed_address_key(url) if str(url).lower().startswith("https://") else ""
    if not key:
        return False
    host = web_host.host_of(key)
    text = str(typed or "")
    said = text.split() if len(text) <= MOST_TYPED_CHARS_SCANNED else text[:MOST_TYPED_CHARS_SCANNED].split()[:-1]
    words = {word.strip(AROUND_AN_ADDRESS) for word in said if not word.isascii() or host in word.lower()}
    return any(len(word) <= MOST_ADDRESS_CHARS and reads_as_an_address(word) and typed_address_key(word) == key for word in words)


def address_read(name: str, arguments: dict) -> str:
    field = WEB_READS.get(name)
    value = str(arguments.get(field) or "").strip() if field else ""
    if name in ADDRESS_OR_SOMETHING_ELSE and not REMOTE_ADDRESS.match(value):
        return ""
    return value


def grading_reason(arguments: dict, request_text: str) -> str | None:
    if refused := page_grading.refusal(arguments, request_text):
        return refused
    page = web_host.page_address(arguments["url"])
    if page_grading.is_typed(page, request_text) or link_key(page.url) in link_keys_in(request_text) or site_named_in(page.url, request_text):
        return None
    return page_grading.UNNAMED_ADDRESS_NOTE.format(url=page_grading.shown(page.url))


def web_read_reason(name: str, arguments: dict, context: dict, request_text: str) -> str | None:
    if name == page_grading.TOOL:
        return grading_reason(arguments, request_text)
    url = address_read(name, arguments)
    if not url or not context.get("untrusted"):
        return None
    known = set(context.get("seen_links", [])) | set(link_keys_in(request_text))
    if link_key(url) in known or site_named_in(url, request_text) or is_typed_address(url, request_text):
        return None
    return UNSEEN_LINK_NOTE.format(url=url[:SHOWN_LINK_CHARS])


def same_named(target: str, elements: dict) -> list[str]:
    wanted = click_rules.same_name(target)
    names = {number: click_rules.same_name(name) for number, name in elements.items()}
    exact = [number for number, name in names.items() if name == wanted]
    return exact or [number for number, name in names.items() if wanted and wanted in name]


def button_words(rules: dict) -> list[str]:
    return [*rules.get("commit_words", []), *rules.get("money_words", [])]


def meant_items(target, context: dict) -> list[str]:
    elements = context.get("elements") or {}
    if not named_target(target, context)[1]:
        return []
    return [target] if target in elements else same_named(target, elements)


def what_it_is(target, context: dict) -> tuple[str, bool, list[str]]:
    kinds = context.get("element_kinds") or {}
    return *named_target(target, context), sorted(kinds.get(number, "") for number in meant_items(target, context))


def only_item(name: str, arguments: dict, context: dict) -> str:
    label, is_known = named_target(arguments.get("target"), context)
    named = called_the_same(label, context.get("elements") or {}) if is_known else []
    if len(named) != 1:
        return ""
    is_typed_into = name == "workspace__browser_type" and click_rules.is_field((context.get("element_kinds") or {}).get(named[0], ""))
    return named[0] if name in CLICKING_ACTIONS or is_typed_into else ""


def names_around_a_twin(target, elements: dict) -> list[str]:
    if not isinstance(target, str) or target not in elements:
        return []
    twins = [number for number, name in elements.items() if click_rules.same_name(name) == click_rules.same_name(elements[target])]
    if len(twins) < 2:
        return []
    listed, place = list(elements), twins.index(target)
    start = listed.index(twins[place - 1]) if place else 0
    end = listed.index(twins[place + 1]) if place + 1 < len(twins) else len(listed)
    return [elements[number] for number in listed[start:end]]


def what_a_call_is_about(name: str, arguments: dict, context: dict) -> list:
    if name not in PAGE_ACTIONS:
        return []
    if "target" not in arguments:
        return [context.get("url"), context.get("focus") or {}]
    target = arguments["target"]
    return [context.get("url"), *what_it_is(target, context), names_around_a_twin(target, context.get("elements") or {})]


def looked_at_as(name: str, arguments: dict, context: dict) -> str:
    target = arguments.get("target")
    if name == PRESSING:
        return FOCUS
    kinds, meant = context.get("element_kinds") or {}, meant_items(target, context)
    if name == TYPING_IN:
        meant = [number for number in meant if click_rules.is_field(kinds.get(number, ""))]
    return meant[0] if meant else AIMED


def look_at(name: str, arguments: dict, context: dict) -> tuple[str, str]:
    looks = context.get("looks") or {}
    return tuple(looks.get(looked_at_as(name, arguments, context), ("", ""))) if name in PAGE_ACTIONS else ("", "")


def is_unseen_press(name: str, arguments: dict, context: dict) -> bool:
    if name not in PAGE_ACTIONS:
        return False
    what = str(arguments.get("target")) if arguments.get("target") in (context.get("unseen") or []) else looked_at_as(name, arguments, context)
    return bool(context.get("look_failed")) or what in (context.get("unseen") or [])


def sent_along(name: str, arguments: dict, context: dict) -> dict:
    return (context.get("sends") or {}).get(looked_at_as(name, arguments, context), {}) if name in PAGE_ACTIONS else {}


def detail_at(name: str, arguments: dict, context: dict) -> dict:
    details = context.get("details") or {}
    detail = (details.get(looked_at_as(name, arguments, context)) or details.get(AIMED)) if name in PAGE_ACTIONS else None
    return {**detail, "page": context.get("url") or ""} if detail else {}


def told_first(name: str, arguments: dict, context: dict) -> str:
    is_unseen = is_unseen_press(name, arguments, context)
    if not is_unseen and not look_at(name, arguments, context)[0]:
        return ""
    page = click_rules.shown_place(context.get("url", "")) or UNREAD_PAGE
    return f"{click_rules.what_counts_first(page, sent_along(name, arguments, context), is_unseen)}: "


def seen_as(name: str, arguments: dict, context: dict) -> str:
    mark, around = look_at(name, arguments, context)
    too_old = TOO_OLD_TO_TIE if name in PAGE_ACTIONS and context.get("cannot_tie") else ""
    if not mark:
        return too_old
    beside, sent = click_rules.one_line(around), click_rules.what_else_goes(sent_along(name, arguments, context))
    return (f", in {click_rules.quoted(beside)}" if beside else "") + (f", with {sent}" if sent else "") + BOUND_TO.format(mark=mark) + too_old


def refused_unseen(name: str, arguments: dict, context: dict, rules: dict) -> str:
    is_too_old = name in PAGE_ACTIONS and bool(context.get("cannot_tie"))
    if not (is_too_old or is_unseen_press(name, arguments, context)) or not may_do_harm(name, arguments, context, rules):
        return ""
    if is_too_old:
        return NOT_DONE_TOO_OLD
    return click_rules.NOT_DONE_UNSEEN + (LOOK_SAID.format(said=context["look_failed"]) if context.get("look_failed") else "")


def may_do_harm(name: str, arguments: dict, context: dict, rules: dict) -> bool:
    if name == PRESSING:
        keys = str(arguments.get("keys", ""))
        return page_keys.read(keys).sends or bool(ACTIVATING_KEYS.search(keys)) or is_a_page_key(keys, context)
    if name == TYPING_IN:
        return click_rules.submits(arguments.get("text"), arguments.get("submit"))
    if name == UPLOADING:
        return True
    names, kinds, meant = context.get("elements") or {}, context.get("element_kinds") or {}, meant_items(arguments.get("target"), context)
    label, is_known = named_target(arguments.get("target"), context)
    is_unlisted = not meant and bool(context.get("cannot_tie")) and not context.get("has_no_items")
    return not is_known or is_unlisted or any(click_rules.may_do_harm(names[number], kinds.get(number, ""), button_words(rules)) for number in meant) \
        or click_rules.may_do_harm(label, "", button_words(rules))


def click_reason(target, context: dict, rules: dict, where: str) -> str | None:
    label, is_known = named_target(target, context)
    if not is_known:
        return f'clicking "{label}" on {where}'
    elements, kinds = context.get("elements") or {}, context.get("element_kinds") or {}
    is_numbered, meant = target in elements, meant_items(target, context)
    words = button_words(rules)
    asks = any(click_rules.click_asks(elements[number], kinds.get(number, ""), words) for number in meant) if meant else click_rules.words_ask(label, words)
    twins = [number for number in same_named(label, elements) if click_rules.same_name(elements[number]) == click_rules.same_name(label)]
    is_one_of_many = len(twins) > 1 and not all(click_rules.is_plain_link(kinds.get(number, "")) for number in twins)
    is_not_listed = not meant and not context.get("has_no_items")
    if not asks and not is_not_listed and not (is_one_of_many and not is_numbered) and not is_unseen_press(CLICKING, {"target": target}, context):
        return None
    if not click_rules.one_line(label):
        return f"clicking item {target}, which has no name to say what it does, on {where}"
    which = f"item {target}, one of {len(twins)} with that name" if is_numbered else f"{len(twins)} things have that name"
    return f'clicking {shown_target(target, context)}{f" ({which})" if is_one_of_many else ""} on {where}'


def field_kind(target, context: dict) -> str:
    kinds = context.get("element_kinds") or {}
    found = [kinds[number] for number in meant_items(target, context) if click_rules.is_field(kinds.get(number, ""))]
    return max(found, key=lambda kind: bool(click_rules.enter_presses(kind)), default="")


def typing_reason(arguments: dict, context: dict, sensitive: bool, where: str) -> str | None:
    target, text, submit = (arguments.get(part) for part in ("target", "text", "submit"))
    label, is_known = named_target(target, context)
    kind = field_kind(target, context)
    is_a_search = click_rules.SEARCHES in click_rules.marks_of(kind)
    is_not_listed = not kind
    submits = click_rules.submits(text, submit)
    enter_acts = click_rules.presses_enter(text, submit, kind) and (
        is_not_listed or click_rules.enter_asks(kind))
    if is_known and not enter_acts and not (sensitive and submits and not is_a_search):
        return None
    does = click_rules.what_enter_does(kind)
    told = f", where {does}," if does and submits else ""
    return f'typing{" and submitting" if submits else ""} "{str(text or "")[:300]}" into {shown_target(target, context)}{told} on {where}'


def is_a_page_key(keys: str, context: dict) -> bool:
    pressed = page_keys.read(keys)
    return bool(context.get("hears_keys")) and not pressed.sends and (bool(pressed.text.strip()) or not pressed.is_known)


def pressing_reason(keys: str, context: dict, where: str) -> str:
    focus = context.get("focus") or {}
    name, enter = (str(focus.get(part) or "") for part in ("name", "enter"))
    does = click_rules.what_enter_does(f"{click_rules.MARK}{click_rules.ENTER_PRESSES}{enter}") if enter else ""
    return f"pressing {keys}{f' in {click_rules.quoted(name)}' if name else ''}{f', where {does},' if does else ''} on {where}"


def approved_press(name: str, arguments: dict, context: dict, rules: dict) -> str:
    return click_rules.tied_to(press_agreed_to(name, arguments, context, rules), look_at(name, arguments, context)[0])


def press_agreed_to(name: str, arguments: dict, context: dict, rules: dict) -> str:
    if own_approval_reason(name, arguments, context, rules) is None:
        return ""
    if name in CLICKING_ACTIONS:
        return "" if meant_items(arguments.get("target"), context) else click_rules.ENTER_UNCLEAR
    if name == PRESSING:
        return click_rules.ENTER_UNCLEAR
    return click_rules.enter_presses(field_kind(arguments.get("target"), context)) if name == TYPING_IN else ""


def untrusted_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    if not context.get("untrusted") or not matches(name, rules.get("after_untrusted", AFTER_UNTRUSTED)):
        return None
    if name in COMMAND_TOOLS:
        verb = "typing" if name == "workspace__type_text" else "running"
        action = f"{verb} `{shown_command(str(arguments.get(COMMAND_TOOLS[name], '')))}`"
    else:
        action = told_first(name, arguments, context) + shown_command(describe_action(name, arguments, context)) + seen_as(name, arguments, context)
    return f"{action}, {UNTRUSTED_NOTE}"


def approval_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    """A sentence describing why this call needs approval, or None if it can go ahead."""
    return own_approval_reason(name, arguments, context, rules) or untrusted_reason(name, arguments, context, rules)


def with_its_target_named(arguments: dict, context: dict) -> dict:
    if "target" not in arguments:
        return arguments
    label, is_known = named_target(arguments["target"], context)
    return {**arguments, "target": label if is_known else arguments["target"]}


def is_unseen(letter: str) -> bool:
    return letter in click_rules.UNSEEN_LETTERS or (letter not in SEEN_AS_SPACE and unicodedata.category(letter) in click_rules.UNSEEN_CATEGORIES)


def with_marks(text: str) -> str:
    return "".join(UNSEEN_MARK.format(code=ord(letter)) if is_unseen(letter) else letter for letter in text)


def shown_value(value) -> str:
    if isinstance(value, str):
        return with_marks(value)
    seen = [with_marks(item) if isinstance(item, str) else item for item in value] if isinstance(value, list) else value
    return with_marks(json.dumps(seen, sort_keys=True, ensure_ascii=False, default=str))


def details_in(value, label: str = "") -> list[tuple[str, str]]:
    has_parts = isinstance(value, dict) or (isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value))
    if not value or not has_parts:
        return [(with_marks(label), shown_value(value))]
    parts = value.items() if isinstance(value, dict) else enumerate(value, 1)
    return [detail for key, part in parts for detail in details_in(part, f"{label} {key}".strip())]


def words_of(label: str) -> set[str]:
    return set(LABEL_WORD.findall(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label).lower()))


def rank_of(words: set[str]) -> int | None:
    return min((rank for rank, names in enumerate(TOUCHED_FIRST) if names.intersection(words)), default=None)


def looks_like_a_place(text: str) -> bool:
    is_one_word_with_a_slash = ("/" in text or "\\" in text) and len(text.split()) == 1
    return is_one_word_with_a_slash or bool(LOOKS_LIKE_A_PLACE.search(text))


def own_words_of(label: str) -> set[str]:
    return words_of(label.rstrip(" 0123456789").rpartition(" ")[2])


def is_a_text(label: str) -> bool:
    return bool(LONG_TEXT_LABELS.intersection(own_words_of(label)))


def touched_rank(label: str, text: str) -> int | None:
    if is_a_text(label):
        return None
    own_rank = rank_of(own_words_of(label))
    rank = rank_of(words_of(label)) if own_rank is None else own_rank
    return len(TOUCHED_FIRST) if rank is None and looks_like_a_place(text) else rank


def shortened(text: str, most_chars: int) -> str:
    left_out = len(text) - most_chars
    return f"{text[:most_chars]}... ({left_out:,} more characters)" if left_out > 0 else text


def shown_details(arguments: dict, context: dict) -> str:
    details = sorted(details_in(with_its_target_named(arguments, context))) if arguments else []
    touched = sorted((detail for detail in details if touched_rank(*detail) is not None), key=lambda detail: touched_rank(*detail))
    others = sorted((detail for detail in details if touched_rank(*detail) is None), key=lambda detail: len(detail[1]))
    shown = [f"{label} {shortened(text, LONGEST_TOUCHED_CHARS)}" for label, text in touched]
    texts = [detail for detail in others if is_a_text(detail[0])]
    small = [detail for detail in others if not is_a_text(detail[0])]
    room_left, listed = UNPROVEN_SHOWN_CHARS, [*small[:MOST_OTHER_DETAILS], *texts]
    for index, (label, text) in enumerate(listed):
        room = max(LEAST_SHOWN_CHARS, room_left // (len(listed) - index))
        shown.append(f"{label} {shortened(text, room)}")
        room_left -= min(room, len(text))
    if len(small) > MOST_OTHER_DETAILS:
        shown.append(f"and {len(small) - MOST_OTHER_DETAILS:,} more details")
    whole = ", ".join(f"{label} {text}" for label, text in [*touched, *small, *texts])
    return ", ".join(shown) if ", ".join(shown) == whole else f"{', '.join(shown)}, full text {fingerprint(whole)}"


def why_unproven(runs_elsewhere: bool) -> str:
    return ELSEWHERE_NOTE if runs_elsewhere else UNPROVEN_NOTE


def unproven_reason(name: str, arguments: dict, context: dict, runs_elsewhere: bool = False) -> str | None:
    if name in known_tools.CHANGES_NOTHING:
        return None
    details = shown_details(arguments, context)
    server, _, tool = name.rpartition("__")
    verb = f"{server}: {tool.replace('_', ' ')}" if server else tool.replace("_", " ")
    return f"{f'{verb} ({details})' if details else verb}, {why_unproven(runs_elsewhere)}"


def asks_only_as_unproven(reason: str | None) -> bool:
    return bool(reason) and reason.endswith((UNPROVEN_NOTE, ELSEWHERE_NOTE))


def budget_for_unproven(budget: int) -> int:
    return min(budget, MOST_UNPROVEN_TOOLS) if budget > 0 else MOST_UNPROVEN_TOOLS


def inbox_rule_reason(arguments: dict) -> str | None:
    if arguments.get("remove") is True:
        return None
    action = str(arguments.get("action", "")).strip().lower()
    what = f'label as "{str(arguments.get("label", "")).strip()}"' if action == "label" else "archive"
    return f"always {what} mail from {str(arguments.get('sender', '')).strip()} without asking each time, from now on"


NATIVE_APPROVALS = {"always_allow_inbox_change": lambda arguments, config: inbox_rule_reason(arguments),
                    "wake_pc": wake_pc.approval_reason, homelab_plan_store.RUN_TOOL: homelab_plan_store.approval_reason}


def native_reason(name: str, arguments: dict, context: dict, rules: dict, config: dict | None = None) -> str | None:
    asked = NATIVE_APPROVALS.get(name)
    return (asked(arguments, config or {}) if asked else None) or untrusted_reason(name, arguments, context, rules)


def is_about_the_switch(reason: str) -> bool:
    return SWITCH_NOTE in reason


def own_approval_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    reason = reason_to_ask(name, arguments, context, rules)
    return reason and told_first(name, arguments, context) + reason + seen_as(name, arguments, context)


def reason_to_ask(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    if name in rules.get("always", []):
        return describe_action(name, arguments, context)
    if name in COMMAND_TOOLS:
        command = str(arguments.get(COMMAND_TOOLS[name], ""))
        checked = checked_text(name, command)
        action = f"{'typing' if name == 'workspace__type_text' else 'running'} `{shown_command(command)}`"
        if switch_commands.names_the_switch(command, str(arguments.get("cwd") or "")):
            return f"{action}, {SWITCH_NOTE}"
        if installs.installs_software(install_checked_text(name, checked)) or any(re.search(pattern, checked) for pattern in rules.get("command_patterns", [])):
            return action
        return None
    if name in DESKTOP_INPUT:
        return desktop_input_reason(name, arguments, context, rules)
    if not name.startswith("workspace__browser_"):
        return None

    sensitive = page_unknown(name, context) or is_sensitive_host(context, rules)
    target = arguments.get("target")
    label, label_known = named_target(target, context)
    where = click_rules.shown_place(context.get("url", "")) or UNREAD_PAGE

    if name == "workspace__browser_click":
        return click_reason(target, context, rules, where)
    if name == "workspace__browser_type":
        return typing_reason(arguments, context, sensitive, where)
    if name == "workspace__browser_press":
        keys = str(arguments.get("keys", ""))
        if is_a_page_key(keys, context) or sensitive and (page_keys.read(keys).sends or ACTIVATING_KEYS.search(keys)):
            return pressing_reason(keys, context, where)
    elif name == "workspace__browser_download":
        if not label_known or sensitive or is_unseen_press(name, arguments, context):
            return f'downloading from {shown_target(target, context)} on {where}'
    elif name == "workspace__browser_upload":
        return f'uploading {arguments.get("path")} with {shown_target(target, context)} on {where}'
    return None


def shown_fields(name: str) -> tuple[str, ...]:
    if name in COMMAND_TOOLS:
        return (COMMAND_TOOLS[name],)
    return SHOWN_ON_A_USUAL_CARD.get(name, ())


def describe_action(name: str, arguments: dict, context: dict) -> str:
    if name in NAMES_EVERY_DETAIL:
        target = ""
    elif "vmid" in arguments:
        vmid = str(arguments["vmid"])
        target = context.get("guests", {}).get(vmid, f"guest {vmid}")
    else:
        target = str(arguments.get("server") or arguments.get("name") or "")
    verb = ACTION_WORDS.get(name, name.split("__")[-1].replace("_", " ")).format(action=arguments.get("action", ""))
    if target:
        return f"{verb} {target}"
    details = ", ".join(f"{key} {value}" for key, value in arguments.items())
    return f"{verb} ({details})" if details else verb


APPROVAL_QUESTION = "Before I do that, I need your OK: {reason}. Shall I go ahead?"
QUESTION_START = "Before I do that, I need your OK: "
APPROVAL_ASKED = re.compile(r"^Before I do that, I need your OK: (?P<reason>.+)\. Shall I go ahead\?(?:\s+\(I left out something private: [^()\n]+\))?$", re.DOTALL)
PRETEND_QUESTION_REFUSAL = ("I haven't done that: its details contain the words I use to ask for your OK, so a yes could "
                            "end up approving something else. Nothing was sent or changed.")


def approval_question(reason: str) -> str:
    return APPROVAL_QUESTION.format(reason=reason)


def only_what_is_read(text: str) -> str:
    seen = "".join(letter for letter in MARK_OF_AN_UNSEEN.sub("", text) if not is_unseen(letter))
    return "".join(seen.split()).lower()


def says_nothing(typed: str) -> bool:
    return not only_what_is_read(typed)


def approves_nothing(typed: str) -> bool:
    return says_nothing(typed) or short_yes.has_only_signs(typed) or short_yes.turns_it_down(typed)


def pretends_to_ask(reason: str) -> bool:
    return only_what_is_read(QUESTION_START) in only_what_is_read(str(reason or ""))


def approved_reason(messages: list[dict], text_of, is_about_sending: bool = False) -> str | None:
    chat = [m for m in messages if m.get("role") in ("user", "assistant")]
    if len(chat) < 2 or chat[-1].get("role") != "user" or chat[-2].get("role") != "assistant":
        return None
    said = text_of(chat[-1])
    reason = asked_reason(text_of(chat[-2]))
    is_a_yes = is_a_go_ahead(said) if is_about_sending else is_plain_approval(said)
    return reason if is_a_yes or agrees_to_a_reminder(said, reason) else None


def asked_reason(said: str) -> str | None:
    said = said.strip()
    if said.count(QUESTION_START) != 1:
        return None
    asked = APPROVAL_ASKED.match(said[said.find(QUESTION_START):])
    return asked.group("reason") if asked else None


def approval_key(messages: list[dict], text_of) -> str:
    chat = [m for m in messages if m.get("role") in ("user", "assistant")]
    asked = [[m.get("role"), text_of(m)] for m in chat[:-1]]
    return hashlib.sha256(json.dumps([len(chat), asked]).encode("utf-8", "surrogateescape")).hexdigest()


def same_words(text: str) -> str:
    return " ".join(text.split())


def covers(approved: str | None, reason: str) -> bool:
    return approved is not None and same_words(approved) == same_words(reason)


def matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


USE_TOOLS = "use_tools"
KEYWORD_STEM_LENGTH = 6
KEYWORD_CACHE_SIZE = 4096
CJK_LETTERS = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff66-\uff9f]+")
NO_LETTER_BEFORE = r"(?<![^\W\d_])"
NO_LETTER_AFTER = r"(?![^\W\d_])"
SPACE_AFTER = r"(?=\s)"
SHORT_KEYWORD_ENDINGS = r"(?:e?s|e?d|ing|e?rs?|e?st)?"
DOUBLED_LETTER_ENDINGS = r"(?:ed|ing|ers?|est)"
Y_TO_I_ENDINGS = r"i(?:es|ed|ers?|est)"
VOWELS = "aeiou"
NEVER_DOUBLED = "wxy"
REQUESTED_GROUP_SCORE = 100


def doubles_its_last_letter(word: str) -> bool:
    if len(word) < 3 or not word[-3:].isalpha():
        return False
    before, vowel, last = word[-3:]
    return before not in VOWELS and vowel in VOWELS and last not in VOWELS + NEVER_DOUBLED


def short_word_forms(word: str) -> str:
    forms = [re.escape(word) + SHORT_KEYWORD_ENDINGS]
    if doubles_its_last_letter(word):
        forms.append(re.escape(word + word[-1]) + DOUBLED_LETTER_ENDINGS)
    if word.endswith("y"):
        forms.append(re.escape(word[:-1]) + Y_TO_I_ENDINGS)
    return "(?:" + "|".join(forms) + ")"


def keyword_pattern(keyword: str) -> str:
    word = keyword.strip()
    start = NO_LETTER_BEFORE if word[:1].isalpha() else ""
    if not word[-1:].isalpha():
        return start + re.escape(word)
    if keyword.endswith(" "):
        return start + re.escape(word) + SPACE_AFTER
    if len(word) < KEYWORD_STEM_LENGTH:
        return start + short_word_forms(word) + NO_LETTER_AFTER
    return start + re.escape(word)


@functools.lru_cache(maxsize=KEYWORD_CACHE_SIZE)
def compiled_keyword(keyword: str) -> re.Pattern:
    return re.compile(keyword_pattern(keyword))


def part_every_match_contains(keyword: str) -> str:
    word = keyword.strip()
    return word[:-1] if word.endswith("y") else word


def with_cjk_as_spaces(lowered_text: str) -> str:
    return CJK_LETTERS.sub(" ", lowered_text)


def mentioned(keyword: str, spaced_text: str) -> bool:
    return part_every_match_contains(keyword) in spaced_text and compiled_keyword(keyword).search(spaced_text) is not None


def mentions(keyword: str, lowered_text: str) -> bool:
    return mentioned(keyword, with_cjk_as_spaces(lowered_text))


def core_tools(all_tools: list[dict], config: dict) -> list[dict]:
    core = [tool for tool in all_tools if matches(tool["function"]["name"], config.get("always_tools", []))]
    budget = int(config.get("tool_budget", 0))
    return [use_tools_definition(config), *core] if 0 < budget < len(all_tools) else core


def shared_tool_names(tools: list[dict], config: dict) -> list[str]:
    names = [tool["function"]["name"] for tool in tools]
    return [name for name in names if name == USE_TOOLS or matches(name, config.get("always_tools", []))]


def wanted_groups(config: dict, request_text: str, requested_groups: set[str]) -> list[str]:
    groups = config.get("tool_groups", {})
    spaced = with_cjk_as_spaces(request_text.lower())
    scored = []
    for group, spec in groups.items():
        found = [keyword.strip() for keyword in spec.get("keywords", []) if mentioned(keyword, spaced)]
        hits = len(found) + (REQUESTED_GROUP_SCORE if group in requested_groups else 0)
        if hits:
            scored.append((hits, max(map(len, found), default=0), group))
    order = list(groups)
    return [group for _, _, group in sorted(scored, key=lambda item: (-item[0], -item[1], order.index(item[2])))]


def spare_tools(tools: list[dict], config: dict, request_text: str, requested_groups: set[str],
                used: set[str]) -> tuple[list[list[str]], list[str]]:
    groups, always = config.get("tool_groups", {}), config.get("always_tools", [])
    wanted = wanted_groups(config, request_text, requested_groups)
    ranked = wanted + [group for group in groups if group not in wanted]
    core, ungrouped, grouped = [], [], {group: [] for group in ranked}
    for name in (tool["function"]["name"] for tool in tools):
        if name in used or name == USE_TOOLS:
            continue
        group = next((group for group in ranked if matches(name, groups[group].get("tools", []))), None)
        (core if matches(name, always) else ungrouped if group is None else grouped[group]).append(name)
    unasked = [grouped[group] for group in reversed(ranked) if grouped[group] and group not in requested_groups]
    asked = [name for group in reversed(ranked) if group in requested_groups for name in reversed(grouped[group])]
    return unasked, [*reversed(core), *reversed(ungrouped), USE_TOOLS, *asked]


def named_and_grouped(gone: list[str], kept: list[str], config: dict, requested_groups: set[str]) -> tuple[list[str], list[str]]:
    patterns = {group: spec.get("tools", []) for group, spec in config.get("tool_groups", {}).items()}
    missed = [*config.get("always_tools", []), *(pattern for group in requested_groups for pattern in patterns.get(group, []))]
    whole_groups = [group for group in patterns if not any(matches(name, patterns[group]) for name in kept)]
    named, grouped = [], []
    for name in gone:
        group = None if matches(name, missed) else next((group for group in whole_groups if matches(name, patterns[group])), None)
        if group is None:
            named.append(name)
        elif group not in grouped:
            grouped.append(group)
    return named, grouped


def picked_groups(all_tools: list[dict], config: dict, request_text: str, requested_groups: set[str], shown_before: Sequence[str] = ()) -> list[str]:
    budget = int(config.get("tool_budget", 0))
    if budget <= 0 or len(all_tools) <= budget:
        return []
    groups = config.get("tool_groups", {})
    names = [tool["function"]["name"] for tool in all_tools]
    chosen = {name for name in names if matches(name, config.get("always_tools", []))}
    wanted, picked = wanted_groups(config, request_text, requested_groups), []
    for group in dict.fromkeys([*wanted, *(group for group in shown_before if group in groups)]):
        members = {name for name in names if matches(name, groups[group].get("tools", []))} - chosen
        if group not in requested_groups and len(chosen) + len(members) > budget:
            continue
        picked.append(group)
        chosen |= members
    # Score decides which groups fit; the list itself keeps one fixed order, so the model's cached
    # prompt (the tools are near its start) stays valid up to the first group that differs.
    return [group for group in shown_before if group in picked] + [group for group in groups if group in picked and group not in shown_before]


def tools_of_groups(all_tools: list[dict], config: dict, groups: list[str]) -> list[dict]:
    if not 0 < int(config.get("tool_budget", 0)) < len(all_tools):
        return all_tools
    patterns = [config.get("always_tools", []), *(config["tool_groups"][group].get("tools", []) for group in groups)]
    selected = {tool["function"]["name"]: tool for wanted in patterns for tool in all_tools if matches(tool["function"]["name"], wanted)}
    return list(selected.values())


def select_tools(all_tools: list[dict], config: dict, request_text: str, requested_groups: set[str]) -> list[dict]:
    return tools_of_groups(all_tools, config, picked_groups(all_tools, config, request_text, requested_groups))


def use_tools_definition(config: dict) -> dict:
    groups = {name: spec for name, spec in config.get("tool_groups", {}).items()
              if name != home_assistant.TOOL_GROUP or web_app_tools.is_set_up(home_assistant.HOME_ASSISTANT)}
    listing = "; ".join(f"{name}: {spec.get('description', '')}" for name, spec in groups.items())
    return {
        "type": "function",
        "function": {
            "name": USE_TOOLS,
            "description": f"ONLY if none of the tools you already have can do the job: unlock another group of tools. Groups: {listing}",
            "parameters": {
                "type": "object",
                "properties": {"groups": {"type": "array", "items": {"type": "string", "enum": list(groups)}, "description": "the groups you need"}},
                "required": ["groups"],
            },
        },
    }
