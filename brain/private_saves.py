import german_reminders
import memory_control
import memory_facts
import passed_on
import plain_requests
import policy
import turn_limits
from archive import message_text
from reply_rules import reminder_from

KEEPS_NOTHING = frozenset({
    "use_tools", "ask_user",
    "memory__read_graph", "memory__search_nodes", "memory__open_nodes",
    "time__get_current_time", "time__convert_time", "sequential_thinking__sequentialthinking", "fetch__fetch",
    "research__web_search", "research__search_library",
    "homelab__proxmox_status", "homelab__service_status", "homelab__diagnose", "homelab__weekly_report",
    "homelab__pufferpanel_servers", "homelab__list_desktop_snapshots", "homelab__nextcloud_list", "homelab__nextcloud_search",
    "homelab__media_new", "homelab__media_playing", "homelab__media_search",
    "homelab__media_coming_up", "homelab__media_scan_status",
    "homelab__plan_state",
    "workspace__read_terminal", "workspace__list_files", "workspace__read_file", "workspace__look_at_desktop",
    "workspace__read_screen_text", "workspace__find_on_screen", "workspace__screen_size", "workspace__active_window",
    "workspace__list_windows", "workspace__get_clipboard", "workspace__scroll", "workspace__move_mouse",
    "workspace__browser_read", "workspace__browser_back", "workspace__browser_scroll", "workspace__browser_listed", "workspace__browser_sight_look", "workspace__browser_sight_point",
    "workspace__gmail_unread", "workspace__gmail_account",
    "recall_conversations", "list_scheduled", "list_tasks", "list_models", "list_jobs", "calendar_events", "calendar_app_events",
    "weather", "week_recap", "list_show", "note_search", "deadlines_show", "quiz_next", "quiz_progress", "calculate", "date_maths",
    "date_facts", "place_time", "clock_maths", "convert_units", "convert_currency", "currency_facts", "work_out", "security_reference",
    "read_web_page", "check_price", "read_attached_file", "spreadsheet", "identify_song", "analyse_sound", "read_image_text", "look_at_attachment",
    "email_inbox", "email_read", "tasks_today", "read_later_list", "keep_search", "home_devices"})
RUNS_WHEN_ASKED = {
    "memory__create_entities": ("keep",), "memory__add_observations": ("keep",), "memory__create_relations": ("keep",),
    "memory__delete_observations": ("forget",), "memory__delete_entities": ("forget",), "memory__delete_relations": ("forget",),
    "note_save": ("keep",), "keep_add": ("keep",), "note_delete": ("remove note",),
    "list_add": ("add to list",), "list_done": ("tick off list",), "list_clear": ("clear list",),
    "tasks_add": ("add task",), "tasks_done": ("end task",), "read_later_add": ("add reading",),
    "deadline_add": ("add deadline",), "deadline_done": ("end deadline",), "card_add": ("add card",), "quiz_mark": ("mark card",),
    "calendar_add": ("add event",), "calendar_app_add": ("add event",), "calendar_change": ("move event",),
    "calendar_app_move": ("move event",), "calendar_remove": ("cancel event",), "calendar_app_cancel": ("cancel event",),
    "schedule_task": ("remind",), "cancel_scheduled": ("cancel",), "start_background_task": ("in background",),
    "add_watcher": ("watch",), "set_daily_briefing": ("briefing",), "set_inbox_tidy": ("tidy inbox",),
    "always_allow_inbox_change": ("tidy inbox",), "pause_job": ("pause job",), "resume_job": ("resume job",), "delete_job": ("drop job",),
    "cancel_task": ("drop task",), "move_task_first": ("task first",),
    "notify_user": ("notify",),
    "email_draft": ("email",), "email_send": ("email",), "email_reply": ("email",), "workspace__email_draft_link": ("email",),
    "workspace__gmail_send": ("email",), "workspace__gmail_search": ("check email", "email"), "workspace__gmail_read": ("check email", "email"),
    "workspace__gmail_message": ("check email", "email"),
    "make_document": ("make file",), "voice_note": ("voice note",), "convert_file": ("convert",), "drive_save": ("to the drive",), "drive_share": ("share",),
    "workspace__drive_upload": ("to the drive",), "homelab__nextcloud_upload": ("to the drive",), "homelab__nextcloud_get": ("get file",),
    "workspace__own_app_request": ("add event", "move event", "cancel event", "to the drive", "share"),
    "research__read_document": ("read document",), "send_file": ("send file",), "send_picture": ("send picture",),
    "send_screenshot": ("screenshot",), "send_screen_recording": ("recording",), "start_screen_recording": ("recording",),
    "stop_screen_recording": ("recording",), "undo_app_action": ("undo",), "wake_pc": ("wake pc",),
    "home_control": ("home device",),
    "switch_model": ("switch model",), "ask_other_model": ("ask model",),
    "workspace__write_file": ("write file",), "workspace__edit_file": ("write file",), "workspace__run_command": ("computer",),
    "workspace__open_app": ("computer",), "workspace__window_action": ("computer",), "workspace__set_clipboard": ("clipboard",),
    "workspace__click": ("computer", "browser"), "workspace__type_text": ("computer", "browser"),
    "workspace__press_keys": ("computer", "browser"), "workspace__browser_open": ("browser",), "workspace__browser_click": ("browser",),
    "workspace__browser_sight_click": ("browser",),
    "workspace__browser_grade": ("browser",),
    "workspace__browser_type": ("browser",), "workspace__browser_press": ("browser",), "workspace__browser_upload": ("browser",),
    "workspace__browser_download": ("browser",), "workspace__browser_play": ("play",), "workspace__youtube_play": ("play",),
    "workspace__youtube_info": ("video",), "workspace__linkedin_posts": ("linkedin",), "research__git": ("repo",), "research__reindex_library": ("reindex",),
    "homelab__start_guest": ("server power",), "homelab__restart_guest": ("server power",), "homelab__stop_guest": ("server power",),
    "homelab__pufferpanel_power": ("server power",),
    "homelab__snapshot_desktop": ("snapshot",), "homelab_plan_make": ("server power",), "homelab_plan_run": ("server power",),
    "homelab__media_scan": ("scan library",), "homelab__media_request": ("request title",)}
MEMORY_DELETES = frozenset(name for name, kinds in RUNS_WHEN_ASKED.items() if "forget" in kinds)
TASK_SOURCE = "private chat"
TITLE_CHARS = 60
NOT_ASKED = ("Not done and nothing was saved: this is a private chat, and the user didn't plainly ask for this in their own message. "
             "Don't say it was done or saved. Carry on with what they said, and only if they want it, they can ask for it.")


def request_behind(typed: list[str]) -> str:
    if len(typed) > 1 and policy.is_plain_approval(typed[-1]):
        return typed[-2]
    return typed[-1] if typed else ""


def request_behind_every_yes(typed: list[str]) -> str:
    return next((text for text in reversed(typed) if not (policy.is_a_go_ahead(text) or policy.is_a_german_go_ahead(text))), request_behind(typed))


def says_yes_to_the_brain(said: str, messages: list[dict], asked_at: int) -> bool:
    before = [message for message in messages[:asked_at] if message.get("role") in ("user", "assistant")]
    reason = policy.asked_reason(message_text(before[-1])) if before and before[-1]["role"] == "assistant" else None
    return reason is not None and policy.is_a_go_ahead(said) or policy.agrees_to_a_reminder(said, reason)


def since_the_request(typed: list[str], messages: list[dict]) -> list[str]:
    asked_at = [at for at, message in enumerate(messages) if message.get("role") == "user"]
    first = len(typed) - 1
    while first > 0 and says_yes_to_the_brain(typed[first], messages, asked_at[first]):
        first -= 1
    return typed[max(first, 0):]


def asking_words(name: str, said: str) -> str:
    if name in MEMORY_DELETES and memory_facts.forget_ask(plain_requests.own_words(plain_requests.tidied(said)), "") is not None:
        return said
    if name == "schedule_task" and german_reminders.names_an_order(said):
        return "" if passed_on.is_quoted(said) else said
    kinds = RUNS_WHEN_ASKED.get(name, ())
    words = plain_requests.request_words(said, kinds, name)
    only_for_this_chat = bool(words) and "keep" in kinds and memory_control.is_chat_only(plain_requests.tidied(said))
    return "" if only_for_this_chat else words


def is_private_task(task: dict | None) -> bool:
    return bool(task) and task.get("source") == TASK_SOURCE


def needs_a_request(name: str, task: dict | None = None) -> bool:
    return name not in KEEPS_NOTHING and (turn_limits.is_private() or is_private_task(task))


def refusal(name: str, typed: list[str], task: dict | None = None) -> str | None:
    if not needs_a_request(name, task):
        return None
    return None if not is_private_task(task) and asking_words(name, request_behind_every_yes(typed)) else NOT_ASKED


def reminder_of_the_request(words: str, when) -> dict:
    what, asked_for = reminder_from(words) or (words, "")
    return {"reminder_text": what, "when": when or asked_for, "title": what[:TITLE_CHARS]}


def only_the_request(name: str, arguments: dict, typed: list[str]) -> dict:
    if name not in ("schedule_task", "start_background_task") or not turn_limits.is_private():
        return arguments
    words = asking_words(name, request_behind_every_yes(typed))
    if name == "schedule_task" and not arguments.get("instructions"):
        return reminder_of_the_request(words, arguments.get("when"))
    kept = {"instructions": words, "title": words[:TITLE_CHARS]}
    return {**kept, "when": arguments.get("when")} if name == "schedule_task" else kept


def may_keep(said: str) -> bool:
    return not turn_limits.is_private() or bool(asking_words("note_save", said))


def task_source() -> str:
    return TASK_SOURCE if turn_limits.is_private() else "chat"
