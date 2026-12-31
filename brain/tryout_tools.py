import contextlib
import contextvars
import re
import urllib.parse

import message_source
import secret_scrub
import tryout_places
import turn_limits

from reply_rules import NOT_SENT_IN_A_TEST

SPEC_ROUTE = "/openapi.json"
SHOWN_CHARS, SHOWN_VALUE_CHARS = 900, 200
SEND_TOOLS = frozenset({*message_source.BRAIN_EMAIL_TOOLS, "workspace__gmail_send"})
TYPING_TOOLS = frozenset({"workspace__type_text", "workspace__press_keys", "workspace__set_clipboard", "workspace__browser_type",
                          "workspace__browser_press"})
WHERE_ARGUMENTS = frozenset({"target", "window", "submit"})
NEVER_SHOWN = re.compile(r"base64|content|_text$|^ics$", re.IGNORECASE)
READING_METHODS = frozenset({"GET", "HEAD", "PROPFIND", "REPORT"})
GIT_READS = frozenset({"log", "show", "blame", "grep", "ls-files"})
SCHEME = "://"
ACTING_LINK = re.compile(
    r"[/?&=;](?:unsubscribe|opt-?out|confirm|verify|activate|approve|accept|decline|reject|delete|remove|cancel|revoke|rsvp|vote|reset"
    r"|log-?out|sign-?out)(?:[/?&=;#.]|$)", re.IGNORECASE)
WOULD_HAVE_GONE = "{start}, so nothing left Arty and nothing outside this test was changed. It would have been: {what}"
FOR_THE_MODEL = " (Tell the user this was a test, that it was not sent or done, and what it would have been. Never say it went out or happened.)"
SAYS_IT_WAS_A_TEST = re.compile(r"\btest\b", re.IGNORECASE)
SAYS_IT_DID_NOT_HAPPEN = re.compile(r"\b(?:not|never|nothing|would have|would['’]ve|wasn['’]?t|didn['’]?t|haven['’]?t|hasn['’]?t)\b", re.IGNORECASE)


def opens_no_acting_link(arguments: dict) -> bool:
    return ACTING_LINK.search(urllib.parse.unquote(str(arguments.get("url") or "").strip())) is None


RUNS_FOR_REAL = frozenset({
    "ask_user", "recall_conversations", "week_recap", "weather", "list_models", "list_scheduled", "list_tasks", "list_jobs",
    "memory__read_graph", "memory__search_nodes", "memory__open_nodes", "memory__create_entities", "memory__create_relations",
    "memory__add_observations", "memory__delete_entities", "memory__delete_observations", "memory__delete_relations",
    "time__get_current_time", "time__convert_time", "fetch__fetch",
    "research__web_search", "research__read_document", "research__git",
    "homelab__proxmox_status", "homelab__service_status", "homelab__diagnose", "homelab__weekly_report",
    "homelab__pufferpanel_servers", "homelab__list_desktop_snapshots", "homelab__nextcloud_list", "homelab__nextcloud_search",
    "homelab__media_new", "homelab__media_playing", "homelab__media_search",
    "homelab__media_coming_up", "homelab__media_scan_status",
    "homelab__plan_state", "homelab_plan_make",
    "workspace__read_terminal", "workspace__list_files", "workspace__read_file", "workspace__look_at_desktop",
    "workspace__read_screen_text", "workspace__find_on_screen", "workspace__screen_size", "workspace__active_window",
    "workspace__list_windows", "workspace__get_clipboard", "workspace__browser_read", "workspace__browser_listed",
    "workspace__gmail_unread", "workspace__gmail_search", "workspace__gmail_account", "workspace__own_app_request",
    "calendar_events", "calendar_add", "calendar_change", "calendar_remove", "calendar_app_events", "email_inbox", "email_read",
    "tasks_today", "read_later_list", "keep_search", "home_devices",
    "note_save", "note_search", "note_delete", "list_add", "list_show", "list_done", "list_clear", "deadline_add", "deadlines_show",
    "deadline_done", "card_add", "quiz_next", "quiz_mark", "quiz_progress",
    "schedule_task", "cancel_scheduled", "start_background_task", "add_watcher", "set_daily_briefing", "set_inbox_tidy",
    "always_allow_inbox_change", "pause_job", "resume_job", "delete_job", "cancel_task", "move_task_first", "notify_user",
    "calculate", "date_maths", "date_facts", "place_time", "clock_maths", "convert_units", "convert_currency", "currency_facts",
    "work_out", "security_reference", "check_price", "read_web_page", "read_attached_file", "spreadsheet", "identify_song", "analyse_sound",
    "read_image_text", "look_at_attachment", "convert_file", "send_file", "send_picture", "send_screenshot"})
HELD_BACK = frozenset({
    "email_draft", "email_send", "email_reply", "workspace__email_draft_link", "workspace__gmail_send",
    "calendar_app_add", "calendar_app_move", "calendar_app_cancel", "drive_save", "drive_share", "workspace__drive_upload",
    "ask_other_model", "make_document", "voice_note", "sequential_thinking__sequentialthinking", "research__search_library",
    "workspace__gmail_read", "workspace__gmail_message", "workspace__linkedin_posts", "workspace__youtube_info",
    "workspace__browser_open", "workspace__browser_back", "workspace__browser_scroll", "workspace__browser_grade", "workspace__scroll",
    "undo_app_action", "tasks_add", "tasks_done", "read_later_add", "keep_add", "home_control",
    "homelab__nextcloud_upload", "homelab__nextcloud_get", "homelab__start_guest", "homelab__restart_guest", "homelab__stop_guest", "homelab_plan_run",
    "homelab__pufferpanel_power", "homelab__snapshot_desktop", "homelab__media_scan", "homelab__media_request", "wake_pc", "switch_model", "research__reindex_library",
    "send_screen_recording", "start_screen_recording", "stop_screen_recording",
    "workspace__run_command", "workspace__write_file", "workspace__edit_file", "workspace__open_app", "workspace__window_action",
    "workspace__set_clipboard", "workspace__click", "workspace__move_mouse", "workspace__type_text", "workspace__press_keys",
    "workspace__browser_click", "workspace__browser_type", "workspace__browser_press", "workspace__browser_upload",
    "workspace__browser_download", "workspace__browser_play", "workspace__youtube_play",
    "workspace__browser_sight_look", "workspace__browser_sight_point", "workspace__browser_sight_click"})
ONLY_READS_WHEN = {
    "research__git": lambda arguments: str(arguments.get("action")) in GIT_READS,
    "research__read_document": lambda arguments: SCHEME not in str(arguments.get("path_or_url") or ""),
    "workspace__own_app_request": lambda arguments: str(arguments.get("method") or "").upper() in READING_METHODS,
    **dict.fromkeys(("fetch__fetch", "read_web_page", "check_price", "send_picture"), opens_no_acting_link),
}
_held_this_turn: contextvars.ContextVar = contextvars.ContextVar("held_in_a_test", default=None)


def stays_inside(name: str, arguments) -> bool:
    given = arguments if isinstance(arguments, dict) else {}
    return name in RUNS_FOR_REAL and ONLY_READS_WHEN.get(name, lambda _: True)(given)


def held(name: str, arguments, what: str = "") -> str | None:
    if not turn_limits.test_mark() or stays_inside(name, arguments):
        return None
    return not_sent(name, arguments, what)


def step_name(name: str) -> str:
    return name.rsplit("__", 1)[-1].replace("_", " ")


def shown_value(tool: str, argument: str, value) -> str:
    text = value if isinstance(value, str) else str(secret_scrub.scrubbed_value(value))
    typed = tool in TYPING_TOOLS and argument not in WHERE_ARGUMENTS
    if secret_scrub.is_secret_name(argument):
        return secret_scrub.MASK
    if isinstance(value, str) and (typed or NEVER_SHOWN.search(argument) or len(text) > SHOWN_VALUE_CHARS):
        return f"({len(text)} characters)"
    return text


def without_secret_fields(value):
    if isinstance(value, dict):
        return {key: secret_scrub.MASK if secret_scrub.is_secret_name(str(key)) else without_secret_fields(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [without_secret_fields(item) for item in value]
    return value


def described(name: str, arguments) -> str:
    given = without_secret_fields(arguments) if isinstance(arguments, dict) else {}
    if name in SEND_TOOLS:
        return message_source.confirm_card(name, given)
    details = "; ".join(f"{argument} {shown_value(name, argument, value)}" for argument, value in given.items() if value not in (None, ""))
    return f"{step_name(name)} ({details})" if details else step_name(name)


def safe_to_show(what: str) -> str:
    text = " ".join(secret_scrub.scrubbed_with_said_passwords(what).split())
    return text if len(text) <= SHOWN_CHARS else text[:SHOWN_CHARS].rstrip() + "..."


def not_sent(name: str, arguments, what: str = "") -> str:
    shown = safe_to_show(what or described(name, arguments))
    if (noted := _held_this_turn.get()) is not None and shown not in noted:
        noted.append(shown)
    return WOULD_HAVE_GONE.format(start=NOT_SENT_IN_A_TEST, what=shown) + FOR_THE_MODEL


def told_the_person(what: str) -> str:
    return WOULD_HAVE_GONE.format(start=NOT_SENT_IN_A_TEST, what=safe_to_show(what))


def stay_inside_the_hub(url: str, hub_url: str, body) -> None:
    if not turn_limits.test_mark() or not url.startswith(f"{hub_url}/") or url.endswith(SPEC_ROUTE):
        return
    server, _, route = url.removeprefix(f"{hub_url}/").partition("/")
    if not stays_inside(f"{server.replace('-', '_')}__{route}", body):
        tryout_places.stay_inside(step_name(route))


@contextlib.contextmanager
def noting_held():
    noted: list[str] = []
    token = _held_this_turn.set(noted if turn_limits.test_mark() else None)
    try:
        yield noted
    finally:
        _held_this_turn.reset(token)


def held_so_far() -> list[str]:
    return _held_this_turn.get() or []


def with_held_note(answer, noted: list[str]):
    if not noted or not isinstance(answer, str) or NOT_SENT_IN_A_TEST.lower() in answer.lower():
        return answer
    return f"{answer.rstrip()}\n\n{told_the_person('; '.join(noted))}".strip()


def owns_up_to_the_test(sentence: str) -> bool:
    return bool(SAYS_IT_WAS_A_TEST.search(sentence) and SAYS_IT_DID_NOT_HAPPEN.search(sentence))
