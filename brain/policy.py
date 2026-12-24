import fnmatch
import functools
import hashlib
import json
import logging
import re
from urllib.parse import urlparse, urlsplit

import home_assistant
import homelab_plan_store
import installs
import outside_commands
import page_grading
import prices
import wake_pc
import web_app_tools
import web_host

log = logging.getLogger("brain")

URL_LINE = re.compile(r"^(?P<title>.*) \| (?P<url>https?://\S+)$", re.MULTILINE)
ELEMENT_LINE = re.compile(r'^\[(\d+)\] \S+ "(.*)"$', re.MULTILINE)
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
PLAIN_APPROVAL = re.compile(rf"\s*(?:{APPROVAL_START})(?:[\s,]+(?:{APPROVAL_MORE}))*[\s.!]*", re.IGNORECASE)
COMMAND_TOOLS = {"workspace__run_command": "command", "workspace__open_app": "command", "workspace__type_text": "text"}
PAGE_ACTIONS = {"workspace__browser_click", "workspace__browser_type", "workspace__browser_press", "workspace__browser_upload",
                "workspace__browser_download"}
SHOWN_ON_A_USUAL_CARD = {"workspace__browser_click": ("target",), "workspace__browser_type": ("text", "target", "submit"),
                         "workspace__browser_press": ("keys",), "workspace__browser_upload": ("path",),
                         "workspace__browser_download": ("target",), "workspace__press_keys": ("keys",),
                         "workspace__click": ("x", "y")}
DESKTOP_INPUT = {"workspace__press_keys", "workspace__click"}
ACTIVATING_KEYS = re.compile(r"\b(enter|return|space|kp_enter)\b", re.IGNORECASE)
SHOWN_COMMAND_CHARS = 200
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
WEB_READS = {"read_web_page": "url", "check_price": "url", "fetch__fetch": "url", "read_later_add": "url",
             "research__read_document": "path_or_url", "workspace__browser_open": "url", page_grading.TOOL: "url", "workspace__youtube_info": "video",
             "research__git": "repo"}
ADDRESS_OR_SOMETHING_ELSE = frozenset({"research__read_document", "workspace__youtube_info", "research__git"})
REMOTE_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://|[^\s/@:]+@[^\s/:]+:", re.IGNORECASE)
WEB_LINK = re.compile(r"https?://[^\s<>\"'`\])]+")
LINK_END = ".,;:!?"
NAMED_HOST = re.compile(r"[a-z0-9][a-z0-9.-]*")
FILE_NAME_ENDINGS = frozenset({
    "md", "txt", "py", "js", "mjs", "ts", "tsx", "jsx", "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "csv", "tsv",
    "log", "html", "htm", "css", "xml", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "png", "jpg", "jpeg",
    "gif", "svg", "webp", "zip", "gz", "tgz", "tar", "7z", "rar", "c", "h", "cpp", "hpp", "java", "kt", "kts", "php",
    "sql", "lock", "env", "bak", "tmp", "exe", "dll", "apk", "deb", "mp3", "mp4", "wav", "mov", "mkv", "ipynb", "bat",
    "ps1"})
MOST_NAMED_SITE_PATH_CHARS = 40
MOST_REQUEST_CHARS_SCANNED = 4000
MAX_SEEN_LINKS = 600
SHOWN_LINK_CHARS = 200
UNSEEN_LINK_NOTE = ("reading {url}, a web address that didn't come from you or from a page read for this reply (after "
                    "reading outside content, a made-up address could carry what was read to another site)")


def is_plain_approval(text: str) -> bool:
    return bool(PLAIN_APPROVAL.fullmatch(text or ""))


def shown_command(command: str) -> str:
    if len(command) <= SHOWN_COMMAND_CHARS:
        return command
    fingerprint = hashlib.sha256(command.encode("utf-8", "surrogateescape")).hexdigest()[:12]
    return f"{command[:SHOWN_COMMAND_CHARS]}... (full command {fingerprint})"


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


def remember_tool_result(context: dict, tool_name: str, result: str, rules: dict | None = None):
    """Track guest names from Proxmox status, and the browser's current page and numbered items."""
    if matches(tool_name, PLUGIN_TOOLS):
        context["untrusted"] = True
    elif matches(tool_name, configured_names(rules, "untrusted_reads", UNTRUSTED_READS)):
        context["untrusted"] = True
        remember_links(context, result)
    if tool_name == "homelab__proxmox_status":
        context["guests"] = {match["vmid"]: f'{match["kind"]} {match["vmid"]} ({match["name"]})' if match["name"]
                             else f'{match["kind"]} {match["vmid"]}' for match in GUEST_LINE.finditer(result)}
        return
    if not tool_name.startswith("workspace__browser_"):
        return
    page = URL_LINE.search(result)
    if page:
        context["url"] = page.group("url")
    # Remember an unresolved login wall / bot check, so a background task can't just give up on it.
    if result.startswith("BLOCKED:"):
        context["blocked"] = urlparse(context.get("url", "")).hostname or "the website"
    else:
        context.pop("blocked", None)
    elements = dict(ELEMENT_LINE.findall(result))
    if elements:
        context["elements"] = elements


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
    for token in NAMED_HOST.findall(said):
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
    if link_key(url) in known or site_named_in(url, request_text):
        return None
    return UNSEEN_LINK_NOTE.format(url=url[:SHOWN_LINK_CHARS])


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def untrusted_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    if not context.get("untrusted") or not matches(name, rules.get("after_untrusted", AFTER_UNTRUSTED)):
        return None
    if name in COMMAND_TOOLS:
        verb = "typing" if name == "workspace__type_text" else "running"
        action = f"{verb} `{shown_command(str(arguments.get(COMMAND_TOOLS[name], '')))}`"
    else:
        action = shown_command(describe_action(name, arguments, context))
    return f"{action}, {UNTRUSTED_NOTE}"


def approval_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    """A sentence describing why this call needs approval, or None if it can go ahead."""
    return own_approval_reason(name, arguments, context, rules) or untrusted_reason(name, arguments, context, rules)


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


def own_approval_reason(name: str, arguments: dict, context: dict, rules: dict) -> str | None:
    if name in rules.get("always", []):
        return describe_action(name, arguments, context)
    if name in COMMAND_TOOLS:
        command = str(arguments.get(COMMAND_TOOLS[name], ""))
        checked = checked_text(name, command)
        if installs.installs_software(install_checked_text(name, checked)) or any(re.search(pattern, checked) for pattern in rules.get("command_patterns", [])):
            verb = "typing" if name == "workspace__type_text" else "running"
            return f"{verb} `{shown_command(command)}`"
        return None
    if name in DESKTOP_INPUT:
        return desktop_input_reason(name, arguments, context, rules)
    if not name.startswith("workspace__browser_"):
        return None

    host = (urlparse(context.get("url", "")).hostname or "").lower()
    sensitive = page_unknown(name, context) or is_sensitive_host(context, rules)
    commit_words = set(rules.get("commit_words", []))
    money_words = set(rules.get("money_words", []))
    target = str(arguments.get("target", ""))
    elements = context.get("elements", {})
    label = elements.get(target, target)
    label_known = target in elements or not target.isdigit()
    label_words = _words(label)
    where = host or "a page I haven't read this turn"

    if name == "workspace__browser_click":
        opens_editor = bool(label_words & set(rules.get("draft_words", [])))
        if label_words & money_words or (sensitive and (not label_known or label_words & commit_words and not opens_editor)):
            return f'clicking "{label}" on {where}'
    elif name == "workspace__browser_type":
        if sensitive and arguments.get("submit") and "search" not in label_words:
            return f'typing and submitting "{str(arguments.get("text", ""))[:300]}" into "{label}" on {where}'
    elif name == "workspace__browser_press":
        if sensitive and ACTIVATING_KEYS.search(str(arguments.get("keys", ""))):
            return f"pressing {arguments.get('keys')} on {where}"
    elif name == "workspace__browser_download":
        if sensitive:
            return f'downloading from "{label}" on {where}'
    elif name == "workspace__browser_upload":
        return f"uploading {arguments.get('path')} on {where}"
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
APPROVAL_ASKED = re.compile(r"^Before I do that, I need your OK: (?P<reason>.+)\. Shall I go ahead\?$", re.DOTALL)
PRETEND_QUESTION_REFUSAL = ("I haven't done that: its details contain the words I use to ask for your OK, so a yes could "
                            "end up approving something else. Nothing was sent or changed.")


def approval_question(reason: str) -> str:
    return APPROVAL_QUESTION.format(reason=reason)


def pretends_to_ask(reason: str) -> bool:
    return same_words(QUESTION_START).lower() in same_words(str(reason or "")).lower()


def approved_reason(messages: list[dict], text_of) -> str | None:
    chat = [m for m in messages if m.get("role") in ("user", "assistant")]
    if len(chat) < 2 or chat[-1].get("role") != "user" or chat[-2].get("role") != "assistant":
        return None
    if not is_plain_approval(text_of(chat[-1])):
        return None
    return asked_reason(text_of(chat[-2]))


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


def select_tools(all_tools: list[dict], config: dict, request_text: str, requested_groups: set[str]) -> list[dict]:
    budget = int(config.get("tool_budget", 0))
    if budget <= 0 or len(all_tools) <= budget:
        return all_tools
    groups = config.get("tool_groups", {})
    always = [tool for tool in all_tools if matches(tool["function"]["name"], config.get("always_tools", []))]
    chosen_names = {tool["function"]["name"] for tool in always}
    order = list(groups)
    picked = {}
    for group in wanted_groups(config, request_text, requested_groups):
        members = [tool for tool in all_tools if tool["function"]["name"] not in chosen_names and matches(tool["function"]["name"], groups[group].get("tools", []))]
        if group not in requested_groups and len(always) + sum(map(len, picked.values())) + len(members) > budget:
            continue
        picked[group] = members
        chosen_names.update(tool["function"]["name"] for tool in members)
    # Score decides which groups fit; the list itself keeps one fixed order, so the model's cached
    # prompt (the tools are near its start) stays valid up to the first group that differs.
    return always + [tool for group in order for tool in picked.get(group, [])]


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
