ONLY_READS = frozenset({
    "use_tools", "recall_conversations", "week_recap", "list_tasks", "list_scheduled", "list_jobs", "list_models", "calendar_events",
    "calendar_app_events", "note_search", "keep_search", "list_show", "deadlines_show", "quiz_next", "quiz_progress", "tasks_today",
    "read_later_list", "home_devices", "read_web_page", "read_attached_file", "read_image_text", "look_at_attachment", "analyse_sound",
    "identify_song", "spreadsheet", "email_inbox", "email_read", "check_price", "weather", "calculate", "work_out", "date_maths",
    "date_facts", "clock_maths", "place_time", "convert_units", "convert_currency", "currency_facts", "security_reference",
    "time__get_current_time", "time__convert_time", "sequential_thinking__sequentialthinking",
    "memory__search_nodes", "memory__read_graph", "memory__open_nodes", "fetch__fetch",
    "research__web_search", "research__read_document", "research__search_library", "research__reindex_library", "research__git",
    "homelab__proxmox_status", "homelab__service_status", "homelab__weekly_report", "homelab__pufferpanel_servers",
    "homelab__list_desktop_snapshots", "homelab__nextcloud_list", "homelab__nextcloud_search", "homelab__nextcloud_get",
    "homelab__media_new", "homelab__media_playing", "homelab__media_search",
    "homelab__media_coming_up", "homelab__media_scan_status", "homelab__plan_state",
    "workspace__read_file", "workspace__list_files", "workspace__read_terminal", "workspace__look_at_desktop",
    "workspace__read_screen_text", "workspace__find_on_screen", "workspace__screen_size", "workspace__active_window",
    "workspace__list_windows", "workspace__get_clipboard", "workspace__browser_open", "workspace__browser_read", "workspace__browser_listed",
    "workspace__browser_scroll", "workspace__browser_back", "workspace__browser_grade", "workspace__youtube_info", "workspace__youtube_play",
    "workspace__gmail_unread", "workspace__gmail_search", "workspace__gmail_read", "workspace__gmail_message", "workspace__gmail_account",
    "workspace__linkedin_posts",
    "read_file", "list_files", "glob", "grep", "search", "command_output", "web_search", "web_fetch",
    "computer_look", "computer_apps", "computer_read_file", "computer_list_files", "computer_search", "computer_find_files",
    "computer_camera", "desktop_windows", "desktop_notifications", "read_clipboard", "system_status", "quiz_answer",
    "chrome_tabs", "chrome_read", "chrome_find", "chrome_look", "chrome_scroll", "arty_browser_open", "arty_browser_read",
    "arty_browser_find", "arty_browser_look", "arty_browser_scroll",
})
ASKS_UNLESS_ASKED_FOR = frozenset({"voice_note"})
STAYS_AT_HOME = frozenset({
    "ask_user", "notify_user", "note_save", "note_delete", "keep_add", "list_add", "list_done", "list_clear", "deadline_add",
    "deadline_done", "card_add", "quiz_mark", "tasks_add", "read_later_add", "calendar_add", "calendar_change", "calendar_remove",
    "convert_file", "make_document", "voice_note", "send_file", "send_picture", "send_screenshot", "send_screen_recording",
    "start_screen_recording", "stop_screen_recording", "email_draft", "start_background_task", "schedule_task",
    "cancel_scheduled", "memory__create_entities", "memory__create_relations", "memory__add_observations",
    "homelab__snapshot_desktop", "homelab_plan_make", "workspace__email_draft_link", "workspace__window_action", "workspace__move_mouse",
    "workspace__scroll", "workspace__browser_play", "workspace__browser_download", "todo_write", "stop_command",
    "desktop_window", "desktop_switch", "desktop_notify", "system_volume", "system_media", "system_brightness", "system_wifi",
    "system_bluetooth", "system_lock", "system_do_not_disturb", "computer_open", "computer_scroll", "open_url", "chrome_open",
    "chrome_tab", "arty_browser_close",
})
CHANGES_NOTHING_KEPT = frozenset({
    "ask_user", "make_document", "convert_file", "quiz_mark", "send_file", "send_picture", "stop_screen_recording",
    "workspace__move_mouse", "workspace__scroll", "workspace__window_action", "workspace__browser_play", "todo_write", "stop_command",
    "desktop_window", "desktop_switch", "system_volume", "system_media", "system_brightness", "computer_scroll", "chrome_tab",
    "arty_browser_close",
})
TELLS_THE_OWNER = frozenset({"notify_user", "desktop_notify"})
CHANGES_NOTHING = ONLY_READS | TELLS_THE_OWNER | {"ask_user", "todo_write"}
GIVES_ADDRESSES = (
    "fetch__fetch", "read_web_page", "research__web_search", "web_search", "web_fetch", "check_price", "security_reference", "workspace__youtube_info",
    "workspace__youtube_play", "workspace__linkedin_posts", "identify_song", "homelab__proxmox_status", "homelab__service_status",
    "homelab__weekly_report", "homelab__pufferpanel_servers")
KEEPS_WHAT_WAS_WRITTEN = (
    "note_search", "keep_*", "list_[!f]*", "deadline*", "tasks_*", "read_later_*", "calendar_*", "email_*", "memory__*",
    "recall_conversations", "week_recap", "quiz_*", "read_attached_file", "read_image_text", "look_at_attachment", "spreadsheet",
    "research__search_library", "research__git", "homelab__nextcloud_*", "workspace__gmail_*",
    "workspace__browser_*", "workspace__look_at_desktop", "workspace__read_screen_text", "workspace__find_on_screen",
    "computer_look", "computer_camera", "desktop_notifications", "chrome_*", "arty_browser_*")
SHOWS_FILES = (
    "workspace__read_file", "workspace__list_files", "research__read_document", "read_file", "list_files", "glob", "grep", "search",
    "computer_read_file", "computer_list_files", "computer_search", "computer_find_files")
BUILDS_FILES = ("*edit_file", "*run_command")
ASKED_BY_THE_DESKTOP_APP = frozenset({
    "computer_run_command", "computer_write_file", "computer_edit_file", "computer_click", "computer_drag", "computer_type",
    "computer_key", "computer_send_message", "computer_undo_last_change", "computer_undo_task", "computer_retry_failed_step",
    "chrome_click", "chrome_forget_site", "arty_browser_click",
})
