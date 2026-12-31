import logging
import re
import sqlite3
import urllib.error
from datetime import datetime
from typing import NamedTuple

import app_actions
import archive
import busy_voice
import calendar_feed
import connections
import docs_reading
import gpu_queue
import held_actions
import homelab_plans
import helper_jobs
import job_tools
import leak_guard
import media
import media_tools
import models
import notify
import pc_takeover
import personal
import private_saves
import queue_tools
import quick_first
import reading_tools
import reckon
import reply_steps
import research
import revision_plan
import safety
import security_reference
import sharing
import secret_scrub
import shopping
import store
import tool_arguments
import tool_names
import tool_sandbox
import tryout_tools
import turn_limits
import turn_trace
import voice_notes
import wake_pc
import weather
import weekly_recap
import working

from api_support import optional_int
from archive import recall
from native_tools import NATIVE_TOOLS
from reply_rules import DO_REQUEST
from schedules import cancel_active, create_schedule
from steering import (LOOKUP_TOOLS, MESSAGE_PLACEHOLDER, WHOLE_MESSAGE_PLACEHOLDER, QUERY_PADDING, MAX_LOOKUPS, LOOKUP_MAX_MESSAGE_CHARS,
    LOOKED_UP_LEAD, LOOKUP_CHARS, LOOKUP_FAILED, rule_applies, sign_in_help)
from connections import TOOL_RESULT_CHARS
from prompting import local_zone
from model_choice import session_keep_alive

log = logging.getLogger("brain")
WEB_SEARCH_TOOL = "research__web_search"
UNREACHABLE_REASON = "it couldn't be reached; the server it runs on may be down"
LOOKUP_FAILURE_REASONS = {
    "isn't running": "it isn't running; it starts with my desktop session, so it may need a restart",
    "is paused": "it is paused while a website sign-in window is open on my desktop; finish or close that sign-in and ask again",
    "not reachable": UNREACHABLE_REASON,
    "connection refused": UNREACHABLE_REASON,
    "timed out": "it timed out; asking again in a minute may work",
    "isn't set up": "it isn't set up yet; it needs its address and key in my settings"}
LOOKUP_ERROR_REASON = "it reported an error"
NOTHING_FOUND_REASON = "the search found nothing about this"
LOOKUP_LABELS = {"homelab__proxmox_status": "the Proxmox server status", "homelab__service_status": "the service status",
                 "weather": "the weather", "calendar_events": "your calendar", "deadlines_show": "your deadlines",
                 "list_show": "your lists", "quiz_progress": "your revision progress", "week_recap": "the weekly recap",
                 WEB_SEARCH_TOOL: "the web search", "workspace__gmail_unread": "your email", "date_facts": "the date facts",
                 "place_time": "the time there", "currency_facts": "the currency rates",
                 "workspace__look_at_desktop": "the look at my desktop", "homelab__pufferpanel_servers": "the game servers",
                 "list_scheduled": "the scheduled jobs", security_reference.TOOL: security_reference.LABEL, "work_out": "the working out",
                 "note_search": "your notes"}
NOTHING_FOUND_LEAD = "no results"
FAILURE_HEAD_CHARS = 200


class LookedUp(NamedTuple):
    used: list
    notes: str
    blocked: str | None
    failed: tuple = ()


NO_LOOKUP = LookedUp([], "", None)


WAITS_ON_ANOTHER_COMPUTER = frozenset({
    "analyse_sound", "ask_other_model", "calendar_app_events", "calendar_events", "convert_currency", "currency_facts", "email_inbox",
    "email_read", "home_devices", "identify_song", "list_models", "look_at_attachment", "read_attached_file", "read_image_text", "security_reference", "spreadsheet", "weather",
    "work_out"})
NATIVE_TOOL_ERRORS = (ValueError, TypeError, KeyError, AttributeError, OSError, sqlite3.Error, urllib.error.URLError)


def with_home_zone(name: str, arguments: dict, config) -> dict:
    if name != "place_time" or arguments.get("home"):
        return arguments
    return {**arguments, "home": local_zone(config).key}


def found_no_place(name: str, result) -> bool:
    return name == "place_time" and reckon.NO_PLACE_FOUND in str(result)


def lookup_label(name: str) -> str:
    return LOOKUP_LABELS.get(name, name)


def lookup_failure_reason(name: str, result) -> str:
    if name == security_reference.TOOL:
        return f"{result}{security_reference.SAY_SO}"
    head = str(result)[:FAILURE_HEAD_CHARS].lower()
    if reason := next((reason for phrase, reason in LOOKUP_FAILURE_REASONS.items() if phrase in head), None):
        return reason
    if name == WEB_SEARCH_TOOL and head.startswith(NOTHING_FOUND_LEAD):
        return NOTHING_FOUND_REASON
    return LOOKUP_ERROR_REASON


def look_up_first(config, said: str) -> LookedUp:
    """Runs the read-only tools a message plainly needs ("what are the IPs", "will it rain") before the
    model answers, so a small model only has to put the result into words instead of picking among dozens
    of tools (which it often gets wrong). Rules: "lookups" in brain.json. Returns (tool names, notes text,
    and a reply to give instead when a lookup hit a sign-in wall)."""
    used, results, blocked, failed, failed_names = [], [], None, [], []
    if len(said) > LOOKUP_MAX_MESSAGE_CHARS:
        return NO_LOOKUP
    for rule in config.get("lookups", []):
        name = rule.get("tool", "")
        if len(used) >= MAX_LOOKUPS or name in used or name not in LOOKUP_TOOLS:
            continue
        if rule.get("skip_for_changes") and DO_REQUEST.search(said):
            continue
        if name == "weather" and weather.not_a_home_forecast(said, config.get("weather")):
            continue

        if not rule_applies(rule, said):
            continue
        turn_trace.end_if_stopped(turn_trace.current())
        query = QUERY_PADDING.sub("", said).strip(" ?.!")[:200]
        arguments = {key: filled_in(value, query, said) for key, value in (rule.get("arguments") or {}).items()}
        if leak_guard.needs_a_yes(name, arguments):
            log.info("lookup %s would send a password or key the user wrote, so it is left to the model, which asks first", name)
            continue
        if not tool_sandbox.refusal(name, arguments):
            quick_first.about_to_use(name)
        try:
            with busy_voice.tool(name) as looking:
                result = run_native(name, arguments, config, False, None)[0] if name in NATIVE_TOOLS else connections.hub.call(name, arguments)
                looking.came_back(result)
        except turn_trace.StoppedByTheUser:
            raise
        except Exception as error:  # a failed lookup just leaves the model to use its tools
            log.warning("lookup %s failed: %s", name, error)
            continue
        if str(result).startswith("BLOCKED:"):
            # Small models turn this into vague advice; say exactly what's wrong and what to do.
            blocked = sign_in_help(config) if name.startswith("workspace__gmail") else str(result).split(". Do not")[0]
            continue
        if found_no_place(name, result):
            log.info("lookup %s found no place in the message, so it is left to the model", name)
            continue
        if working.found_nothing_to_work_out(name, result):
            log.info("lookup %s had nothing to work out exactly, so it is left to the model", name)
            continue
        if name == "note_search" and str(result) == personal.NO_NOTES_MATCH:
            log.info("lookup %s found no meeting to answer from, so it is left to the model", name)
            continue
        if security_reference.has_no_entry(name, result):
            log.info("lookup %s has no entry about the message, so it is left to the model", name)
            continue
        if name == WEB_SEARCH_TOOL:
            result = research.relevant_results(str(result), said)
        if LOOKUP_FAILED.search(str(result)) or (name == WEB_SEARCH_TOOL and research.found_nothing(result)):
            # Left to the model, a failed check becomes "nothing new": say it couldn't be checked, and why.
            log.warning("lookup %s didn't work: %s", name, turn_limits.for_the_log(str(result)[:200]))
            if name == WEB_SEARCH_TOOL and reads_found_pages(config) and (page := top_page_for("", said)):
                used.append(docs_reading.FETCH_TOOL)
                results.append(page)
                continue
            failed.append(f"{lookup_label(name)}: {lookup_failure_reason(name, result)}")
            failed_names.append(name)
            continue
        used.append(name)
        results.append(f"[{name}]\n{str(result)[:LOOKUP_CHARS]}")
        log.info("looked up %s before answering", name)
        if name == WEB_SEARCH_TOOL and reads_found_pages(config) and (page := top_page_for(str(result), said)):
            used.append(docs_reading.FETCH_TOOL)
            results.append(page)
    if blocked and not results:
        return LookedUp([], "", blocked, tuple(failed_names))
    if not results and not failed:
        return NO_LOOKUP
    results += [f"[couldn't be checked; if the user asked about this, tell them it didn't work and why]\n{reason}" for reason in failed]
    return LookedUp(used, LOOKED_UP_LEAD + "\n\n".join(results), blocked, tuple(failed_names))


def filled_in(value, query: str, said: str):
    if value == MESSAGE_PLACEHOLDER:
        return query
    if value == WHOLE_MESSAGE_PLACEHOLDER:
        return said
    return value


def reads_found_pages(config: dict) -> bool:
    return config.get("reads_found_pages", True) is not False


def top_page_for(search_text: str, said: str) -> str:
    turn_trace.end_if_stopped(turn_trace.current())
    try:
        return docs_reading.read_top_page(search_text, said)
    except turn_trace.StoppedByTheUser:
        raise
    except Exception as error:
        log.warning("couldn't read the top page for %r: %r", turn_limits.for_the_log(said[:80]), error)
        return ""


def declined_reply(config: dict, *texts: str) -> str | None:
    declined = safety.check_each(texts, config.get("crisis_help"))
    if declined is None:
        return None
    log.info("declined a %s request in a task or handoff", declined[0])
    return declined[1]


def weather_for(arguments: dict, home: dict | None) -> str:
    asked = str(arguments.get("place") or "").strip()
    place = home if not asked or weather.is_home(asked, home) else weather.find_place(asked)
    if place is None:
        return f"Couldn't find a place called {asked}, so there's no forecast for it."
    return weather.forecast(arguments.get("days", 1), place)


def run_native(name, arguments, config, background, task):
    arguments = tool_arguments.in_the_schema(arguments, NATIVE_TOOLS.get(name))
    if refused := tool_sandbox.refusal(name, arguments) or leak_guard.refusal(name, arguments):
        return refused, None
    if kept_inside := tryout_tools.held(name, arguments):
        return kept_inside, None
    tool_names.tell(name)
    def confined():
        try:
            return tool_sandbox.run_confined(name, lambda: native_tool_result(name, arguments, config, background, task),
                                             lambda refused: (reply_steps.failed(refused), None))
        except pc_takeover.PcNotFree as held:
            return reply_steps.failed(str(held)), None
    with reply_steps.tool(name, arguments) as ran, pc_takeover.scope():
        result, waiting = turn_trace.ended_by_a_stop(confined) if name in WAITS_ON_ANOTHER_COMPUTER else confined()
        ran.came_back(result)
    leak_guard.hear_from(name, result)
    return held_actions.scrubbed_result(result), waiting


def native_tool_result(name, arguments, config, background, task):
    if missing := tool_arguments.told_what_is_missing(name, arguments, NATIVE_TOOLS.get(name)):
        return missing, None
    return carried_out_by_the_brain(name, arguments, config, background, task)


def carried_out_by_the_brain(name, arguments, config, background, task):
    """Run one of the brain's own tools. Returns (result text, waiting dict or None)."""
    if name == "recall_conversations":
        return recall(config, arguments.get("query", ""), arguments.get("limit", 5)), None
    if name == "ask_user":
        message = str(arguments.get("message", "")).strip() or "Arty needs your help"
        # Chat ends the turn and shows the question itself; background pauses the task.
        return "", {"kind": "user" if background else "chat_question", "message": message}
    if name == "notify_user":
        return notify.send(str(arguments.get("title") or "Arty"), str(arguments.get("message", "")), category=notify.OTHER), None
    if name == "start_background_task":
        instructions = str(arguments.get("instructions", "")).strip()
        if not instructions:
            return "Give the task's instructions.", None
        title = str(arguments.get("title") or instructions[:60])
        if declined := declined_reply(config, title, instructions):
            return declined, None
        try:
            created = gpu_queue.add_task(title, instructions, private_saves.task_source(), chat=archive.current_chat.get(),
                                         shown_title=helper_jobs.title_from_the_request(arguments.get("title"), instructions))
        except gpu_queue.NotQueued as refused:
            return f"Not started: {refused}", None
        return f"Started background task #{created['id']}. You'll get a notification when it's done.", None
    if name == "schedule_task":
        wording = helper_jobs.title_from_the_request(arguments.get("title"), str(arguments.get("instructions", "")))
        return create_schedule(arguments, config.get("crisis_help"), wording, local_zone(config), config.get("model", ""))[1], None
    if name == "list_scheduled":
        rows = store.list_schedules()
        if not rows:
            return "Nothing is scheduled.", None
        return "\n".join(f"#{s['id']} {s['title']}: {s['description']}, next {datetime.fromtimestamp(s['next_run'], local_zone(config)):%a %d %b %H:%M}" for s in rows if s["next_run"]), None
    if name == "cancel_scheduled":
        schedule_id = optional_int(arguments.get("schedule_id")) or 0
        return job_tools.owner_only_refusal(schedule_id, "pause") or cancel_active(schedule_id), None
    if name == "list_tasks":
        return queue_tools.listing(config), None
    if name == "list_models":
        return models.list_text(config["model"]), None
    if name == "ask_other_model":
        prompt = str(arguments.get("prompt", ""))
        if declined := declined_reply(config, prompt):
            return declined, None
        wanted = str(arguments.get("model", ""))
        return models.ask(wanted, prompt, config, session_keep_alive(wanted, 0)), None
    if name in personal.TOOLS:
        return personal.TOOLS[name][0](arguments), None
    if name in reckon.TOOLS:
        return reckon.TOOLS[name][0](with_home_zone(name, arguments, config)), None
    if name in app_actions.TOOLS:
        return app_actions.run(name, arguments, config), None
    if name in sharing.TOOLS:
        if name in sharing.DESKTOP_TOOLS:
            pc_takeover.touch()
        return sharing.TOOLS[name][0](arguments), None
    if name in working.TOOLS:
        return working.TOOLS[name][0](arguments), None
    if name in queue_tools.TOOLS:
        return queue_tools.TOOLS[name][0](arguments, config), None
    if name in job_tools.TOOLS:
        return job_tools.TOOLS[name][0](arguments, config), None
    if name in reading_tools.TOOLS:
        return reading_tools.TOOLS[name][0](arguments), None
    if name in media_tools.TOOLS:
        return media_tools.TOOLS[name][0](arguments), None
    if name in security_reference.TOOLS:
        return security_reference.TOOLS[name][0](arguments), None
    if name in shopping.TOOLS:
        return shopping.TOOLS[name][0](arguments, zone=local_zone(config)), None
    if name in voice_notes.TOOLS:
        return voice_notes.TOOLS[name][0](arguments, config), None
    if name in homelab_plans.TOOLS:
        return homelab_plans.TOOLS[name][0](arguments, config), None
    if name in wake_pc.TOOLS:
        return wake_pc.TOOLS[name][0](arguments, config), None
    if name == "weather":
        return weather_for(arguments, config.get("weather")), None
    if name == "week_recap":
        return week_recap(config), None
    if name == "calendar_events":
        return calendar_feed.events(arguments.get("days", 1)), None
    if name == "calendar_add":
        added = calendar_feed.add(arguments.get("title"), arguments.get("when"), arguments.get("duration_minutes"),
                                  arguments.get("location", ""), arguments.get("notes", ""))
        offer = revision_plan.note_after_adding(arguments.get("title"), arguments.get("when"), added, background=background)
        return (f"{added}\n\n{offer}" if offer else added), None
    if name == "calendar_change":
        return calendar_feed.change(arguments.get("event_id"), arguments.get("title"), arguments.get("when"),
                                    arguments.get("duration_minutes"), arguments.get("location")), None
    if name == "calendar_remove":
        return calendar_feed.remove(arguments.get("event_id")), None
    if name == "convert_file":
        try:
            made = media.convert(str(arguments.get("file_id", "")), str(arguments.get("format", "")),
                                 optional_int(arguments.get("width")), optional_int(arguments.get("height")), optional_int(arguments.get("quality")))
        except media.MediaError as error:
            return f"Couldn't convert it: {error}.", None
        return (f"Converted. Give the user this download link exactly as written (it works for 24 hours): "
                f"{media.link(made)}\nIf the user's message also asked something else (e.g. what's in the file), answer that too."), None
    if name == "switch_model":
        return models.switch(str(arguments.get("model", "")), config["model"], notify.send), None
    return f"unknown tool {name}", None


def capped_tool_result(result):
    if not isinstance(result, str) or len(result) <= TOOL_RESULT_CHARS:
        return result
    return result[:TOOL_RESULT_CHARS] + f"\n(cut: the result was {len(result)} characters; ask for less to see the rest)"


def run_native_safely(name, arguments, config, background, task):
    try:
        result, waiting = run_native(name, arguments, config, background, task)
        return capped_tool_result(result), waiting
    except NATIVE_TOOL_ERRORS as error:
        log.warning("native tool %s failed: %r", name, error)
        return f"tool error: {name} didn't work ({type(error).__name__}: {secret_scrub.error_text(error)}). Check what you gave it and try again.", None


def week_recap(config) -> str:
    return weekly_recap.recap_text(config)


CONVERT_REQUEST = re.compile(r"\bconvert (?:it|this|that|them|the (?:file|image|picture|photo|video|audio|recording) )?\s*(?:in)?to (?:an? )?\.?(?P<format>[a-z0-9]{2,5})\b",
                             re.I)
ATTACHED_FILE_ID = re.compile(r"\bfile id (?P<id>[\w-]+)\.\)")


def convert_attachment(said: str, expanded_text: str) -> str | None:
    request = CONVERT_REQUEST.search(said)
    attached = ATTACHED_FILE_ID.findall(expanded_text)
    if not request or len(attached) != 1:
        return None
    return run_native("convert_file", {"file_id": attached[0], "format": request.group("format")}, connections.load_config(), False, None)[0]
