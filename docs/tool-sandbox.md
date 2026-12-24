[Arty](../README.md) / [Docs](README.md)

# What Each Tool May Touch

Every tool the brain runs has a small written policy: the folders it may read or write, the web addresses it may reach and the programs it may start. Anything not listed is refused. The policies sit next to the tools (`POLICIES` in the tool modules, `brain/hub_policies.py` for hub tools) and are checked in two places by `brain/tool_sandbox.py`, never by the tools themselves:

- **Before the call runs**, the paths and web addresses named in its arguments are checked. Desktop paths are worked out the way the desktop tools read them (`~` is the desktop account's home, a relative path is inside `~/projects`), `..` is folded away, and a path that names another account's home (`~name`), a variable or a command is refused.
- **While it runs**, the brain's own file, network and program use is watched through Python's audit hooks. Paths are compared after following links, so a link inside an allowed folder can't lead out of it. Name lookups are checked, so every library connection is covered; a raw socket connected straight to a numeric address is not.

The policies only narrow what the older checks allow: the private-folder, home-network and own-app checks still run as before. Python reading its own code, the system's time zone and certificate files, and the brain writing its own logs are always allowed. Desktop folders are checked by name in the brain; links on the desktop itself are followed by the desktop tools' own checks there.

A [plugin](plugins.md)'s tool gets its policy from the permissions you allowed when it was installed: the code runner, those web addresses, those folders and nothing else.

This page is made from the code (`python3 tool_sandbox.py` in `brain/`), and a test fails when it differs.

## The Policies

| Tool | May read | May write | May reach | May start | Arguments checked |
|---|---|---|---|---|---|
| `calculate` | none | none | none | none | none |
| `card_add` | none | the brain database | none | none | none |
| `check_price` | the own apps list | none | any public web address, the tool hub | none | `url` (address) |
| `clock_maths` | none | none | none | none | none |
| `convert_currency` | none | none | the currency rates service | none | none |
| `convert_units` | none | none | none | none | none |
| `currency_facts` | none | none | the currency rates service | none | none |
| `date_facts` | none | none | none | none | none |
| `date_maths` | none | none | none | none | none |
| `deadline_add` | none | the brain database | none | none | none |
| `deadline_done` | none | the brain database | none | none | none |
| `deadlines_show` | none | the brain database | none | none | none |
| `fetch__fetch` | the own apps list | none | any public web address | none | `url` (address) |
| `homelab_plan_make` | none | the brain database | the tool hub | none | none |
| `homelab_plan_run` | none | the brain database, the quiet hours file | the tool hub | none | none |
| `list_add` | none | the brain database | none | none | none |
| `list_clear` | none | the brain database | none | none | none |
| `list_done` | none | the brain database | none | none | none |
| `list_scheduled` | none | the brain database | none | none | none |
| `list_show` | none | the brain database | none | none | none |
| `list_tasks` | none | the brain database | none | none | none |
| `note_delete` | none | the brain database | none | none | none |
| `note_save` | none | the brain database | none | none | none |
| `note_search` | none | the brain database | none | none | none |
| `place_time` | none | none | none | none | none |
| `quiz_mark` | none | the brain database | none | none | none |
| `quiz_next` | none | the brain database | none | none | none |
| `quiz_progress` | none | the brain database | none | none | none |
| `read_web_page` | the own apps list | none | any public web address | none | `url` (address) |
| `security_reference` | none | none | the docs library | none | none |
| `sequential_thinking__*` | none | none | the tool hub | none | none |
| `time__*` | none | none | the tool hub | none | none |
| `weather` | none | none | the weather service | none | none |
| `workspace__browser_upload` | desktop ~, desktop /tmp | none | the tool hub | none | `path` (read) |
| `workspace__edit_file` | none | desktop ~, desktop /tmp | the tool hub | none | `path` (write) |
| `workspace__list_files` | desktop ~, desktop /tmp | none | the tool hub | none | `path` (read) |
| `workspace__read_file` | desktop ~, desktop /tmp | none | the tool hub | none | `path` (read) |
| `workspace__write_file` | none | desktop ~, desktop /tmp | the tool hub | none | `path` (write) |

## Tools Still on the Default

These keep exactly the checks they had before this page existed, until each gets its own policy:

- `add_watcher`
- `always_allow_inbox_change`
- `analyse_sound`
- `ask_other_model`
- `ask_user`
- `calendar_add`
- `calendar_app_add`
- `calendar_app_cancel`
- `calendar_app_events`
- `calendar_app_move`
- `calendar_change`
- `calendar_events`
- `calendar_remove`
- `cancel_scheduled`
- `cancel_task`
- `convert_file`
- `delete_job`
- `drive_save`
- `drive_share`
- `email_draft`
- `email_inbox`
- `email_read`
- `email_reply`
- `email_send`
- `fetch__*` (each one without its own policy above)
- `home_control`
- `home_devices`
- `homelab__*` (each one without its own policy above)
- `identify_song`
- `keep_add`
- `keep_search`
- `list_jobs`
- `list_models`
- `look_at_attachment`
- `make_document`
- `memory__*` (each one without its own policy above)
- `move_task_first`
- `notify_user`
- `pause_job`
- `read_attached_file`
- `read_image_text`
- `read_later_add`
- `read_later_list`
- `recall_conversations`
- `research__*` (each one without its own policy above)
- `resume_job`
- `schedule_task`
- `send_file`
- `send_picture`
- `send_screen_recording`
- `send_screenshot`
- `set_daily_briefing`
- `set_inbox_tidy`
- `spreadsheet`
- `start_background_task`
- `start_screen_recording`
- `stop_screen_recording`
- `switch_model`
- `tasks_add`
- `tasks_done`
- `tasks_today`
- `undo_app_action`
- `voice_note`
- `wake_pc`
- `week_recap`
- `work_out`
- `workspace__*` (each one without its own policy above)
