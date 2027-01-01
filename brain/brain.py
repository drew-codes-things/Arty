"""The assistant's brain: an OpenAI-compatible endpoint that adds memory, instructions and tools.

Clients (Open WebUI, or your own apps with the Arty API key) send ordinary chat
completions. Each request gets the system prompt and the user's saved memories, and the
model's tool calls are executed through the MCP hub until it produces a final answer.

It also runs background tasks (one at a time, pausing for approval or help when
needed), a scheduler that turns schedules into tasks, and a small REST API over all of it.
See docs/API.md.
"""
import contextlib
import errno
import hashlib
import importlib
import json
import logging
import os
import re
import selectors
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import uuid
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import NamedTuple

import allow_cards
import app_actions
import app_api
import artybox_addons
import artybox_app
import artybox_memory
import asked_calls
import caller_origin
import attachments
import authorise_page
import auto_choice
import bad_time
import beside_files
import named_model
import browser_apps
import browser_sight
import busy_voice
import calendar_feed
import chat_groups
import chat_only
import chat_search
import check_in_chat
import check_in_turn
import check_ins
import coach
import coach_chat
import code_sandbox
import confidence_check
import connections
import conversation_delete
import content_rules
import content_screen
import crisis
import crisis_look
import crisis_meaning
import crisis_own_help
import crisis_turn
import crisis_words
import date_gap
import day_meant
import desktop_look
import device_presence
import devices
import digest_chat
import drafts
import email_watch
import engine_guard
import engine_key
import extra_runtimes
import fact_check
import fact_question
import follow_ups
import revision_plan
import given_writing
import gpu_queue
import gpu_wait
import greetings
import hard_times
import hearing_words
import later_queue
import leak_guard
import held_actions
import help_first
import help_lines
import helper_jobs
import group_chat
import group_memory
import guest_pairing
import hidden_notes
import home_reach
import home_voice
import inbox_tidy
import keepalive
import kept_origin
import lectures
import live_camera
import mail_box
import request_target
import made_things
import main_calls
import media
import meetings
import memory_control
import memory_edits
import memory_facts
import memory_questions
import memory_text
import message_source
import model_check_up
import model_choice
import model_levels
import model_shelf
import models
import mood_notes
import moved_page
import notify
import online_choice
import online_replies
import online_settings
import online_sharing
import online_typed
import only_talks
import open_page
import opener_chat
import openers
import outbound_hosts
import outbound_watch
import owner_corrections
import owner_watchers
import passed_on
import pc_job_chat
import pc_jobs
import pc_lease
import pc_turn
import pc_watch
import person_memory
import persona_share
import personal
import phone
import phone_link
import picture_making
import picture_routes
import picture_service
import picture_store
import plugins
import pointed_text
import policy
import practice
import private_check
import private_log
import private_saves
import private_text
import prompting
import quick
import quick_first
import quick_kinds
import ratings
import fail_cases
import recall_left_out
import remote_host
import remote_sessions
import result_cards
import quiet_days
import quiet_hours
import reminder_replies
import reply_steps
import reply_tags
import reply_wait
import request_router
import research
import room
import safety
import said_to_them
import screen_review
import server_alerts
import secret_scrub
import security_reference
import sending_words
import settings_routes
import setup_state
import share_links
import signed_out
import skill_offers
import skill_requests
import skill_store
import skill_use
import sharing
import speaking_voice
import speaker_model
import spoken_answer
import start_page
import starfire_rules
import step_details
import store
import style
import task_link_tokens
import thinking_choice
import timetable_task
import told_words
import tool_arguments
import tool_names
import tool_sandbox
import tryout_places
import tryout_tools
import tryouts
import turn_compare
import turn_fixes
import turn_follow
import turn_limits
import turn_manner
import turn_moves
import turn_records
import turn_sources
import turn_trace
import turns_taken
import voice_check
import voice_choice
import voice_help
import voice_notes
import unknowable
import unread_time
import unseen
import wake_words
import web_yes
import weekly_recap
import who_typed
import writing_voice
import yes_covers
import yes_proof

from announcements import record_announcement, wait_for_announcements, wait_seconds
from api_support import (IDENTITY_NONCE, optional_int, ApiError, same_secret, identity_proofs, text_field, list_limit,
    valid_messages, client_name)
import archive
import arty_code_jobs
from archive import is_overheard, message_text, archive_records, recall_records, archive_turn
from environment import BRAIN_KEY, APP_KEY, HUB_KEY
from settings import LISTEN_HOST, LISTEN_PORT, HUB_URL, ARTY_ENGINE_URL, TRUSTED_PROXIES, STARFIRE_URL
from native_tools import NATIVE_TOOLS, API_CALLABLE_NATIVE
from reply_rules import (OFFER_SENTENCE, trim_offers, ACTION_REQUEST, REMIND_REQUEST, DO_REQUEST, NOT_FOR_ME,
    VOICE_MODE, asks_for_more_than_a_reminder, user_words, without_app_notes)
from schedules import NOT_SET_AFTER_A_FIX, NOT_SET_FROM_OTHERS, NOT_SET_WITHOUT_TOOLS, change_to_the_last_reminder, create_schedule, ensure_reminder
from steering import parse_arguments
from connections import complete_text, complete_without_thinking, http_json, load_config
from replies import tidy_answer, as_written, never_an_offer
from memory_facts import (remember_reply, forget_reply, restore_memory_reply, extract_memories, memory_hub, SECRET_PATTERN,
    NOT_A_FACT, REMEMBER_REQUEST, as_fact, draft_facts, memory_graph)
from model_choice import (MODEL_ID, ENGINE_DOWN, VISION_KEEP_ALIVE, VISION_MAIN_RETURN_SECONDS, chosen_model,
    session_keep_alive, use_requested_model, arty_description, chat_model, main_model_return)
from native_calls import NATIVE_TOOL_ERRORS, NO_LOOKUP, LookedUp, look_up_first, declined_reply, run_native, convert_attachment
from prompting import local_zone
from attachments import vision_model, expand_attachments, has_new_picture, to_engine_messages, typed_texts
from agent_loop import (private_upload, prompt_before_the_reply, tool_definition, turn_rounds, WindowOverflow, MessageTooLong, AgentRun, is_long_form_ask, run_agent,
                        ROUNDS_KEY, SAID_BY_CODE, SCREEN_STOPPED, STOPPED_BY_THE_USER, TOLD_BY_CUES, USER_STOPPED_ANSWER, finished_answer,
                        ENGINE_FAILED_KEY, OUT_OF_TIME_ANSWER, TOO_MANY_STEPS_ANSWER, ANSWER_IF_STOPPED, close_the_turn_to_stops)
from honesty import acted_for_sure, client_tool_runs, empty_reply, be_honest
from open_page import know_the_page
from shortcuts import (addressed_to_arty, TALKED_ABOUT, recap_conversations, phone_action, camera_action, asks_for_something_else,
    quick_action, judge_answer, researched_answer, solo_turn, said_aloud, needs_owner_data, LOCAL_MODEL_NEEDED)
from agent_turns import agent_turn, unanswered_user_words
from scheduler import gather_writing, scheduler_loop
from background_tasks import FRONT, decide_task, public_tasks, report_after_a_restart, turn_takers, worker_loop
from alerts import record_alert
from api_keys import (issue_device_key, make_device_key, is_main_key, is_device_key, is_owners_app, is_room_key, remote_caller, add_phone,
                      refuse_a_shared_room_key, MAIN_CALLER, device_caller, device_key_hash, home_voice_device)


__all__ = ["AgentRun", "NOT_A_FACT", "OFFER_SENTENCE", "ARTY_ENGINE_URL", "REMEMBER_REQUEST", "ROUNDS_KEY",
           "SECRET_PATTERN", "archive_turn", "as_fact", "as_written", "expand_attachments", "extract_memories", "finished_answer",
           "http_json", "load_config", "log", "main_model_return", "message_text", "models", "never_an_offer",
           "personal", "policy", "run_agent", "tidy_answer", "to_engine_messages"]

ALERT_TOKEN = os.environ.get("ALERT_TOKEN", "")  # Uptime Kuma's webhook puts this in its URL
PHOTO_REACHES_MESSAGES = 6
MAX_BODY_BYTES = 64 * 1024 * 1024  # chat requests can carry full-size photos as base64
PLUGINS_ROUTE = ["v1", "plugins"]
TAKES_PUT = (["v1", "digests"], ["v1", "check-ins"], ["v1", "openers"], ["v1", "skills"], PLUGINS_ROUTE)
MEMORY_TEXT_ROUTE = ["v1", "memory", "text"]
MEMORY_PANEL_ROUTE = artybox_memory.ROUTE
PERSONA_ROUTE = persona_share.ROUTE
IN_USE_ROUTE = device_presence.ROUTE
PC_JOBS_ROUTE = ["v1", "pc-jobs"]
REMOTE_ROUTE = ["v1", "remote"]
MOST_BYTES_FOR = ((PERSONA_ROUTE, persona_share.MAX_BODY_BYTES), (live_camera.ROUTE, live_camera.MOST_BODY_BYTES),
                  (REMOTE_ROUTE, remote_sessions.MAX_BODY_BYTES), (PC_JOBS_ROUTE, pc_jobs.MAX_BODY_BYTES),
                  (MEMORY_PANEL_ROUTE, artybox_memory.MAX_BODY_BYTES), (pc_watch.ROUTE, pc_watch.MAX_BODY_BYTES))
SPEECH_ROUTE = speaking_voice.SEGMENTS
UNKEYED_BODY_BYTES = 4096
SMALL_BODY_BYTES = 64 * 1024
TASK_ACTIONS = ("done", "approve", "deny", "cancel")
CARD_ANSWERS = {"allow": "approve", "deny": "deny"}
REQUEST_IDLE_SECONDS = 60
STREAM_WORKING_EVERY_SECONDS = 15
MAX_RUNNING_CHAT_JOBS = 4
PRUNED_JOBS_KEPT = 1000
SECRET_QUERY_VALUE = re.compile(r"((?:token|key|pc_id)=)[^&\s\"]*", re.IGNORECASE)
DOWNLOAD_TOKEN = re.compile(r"(/arty-files/[^/\s\"?]+/)[^/\s\"?]+(?=/)")
SHARE_TOKEN = re.compile(rf"(/{share_links.PREFIX}/)[^/\s\"?]+")
MAX_DIRECT_CHATS = 6
TASK_LINK_TROUBLE = "Arty couldn't open that task just now: try again in a minute."
MISDIRECTED = 421
ERROR_STATUS = 400
INVALID_KEY = "invalid API key"
UNAUTHORISED = 401
OWN_BROWSER_CLICK = "arty_browser_click"
GENERIC_ERROR = "Arty's brain hit an error; the details are in its log."
MEMORY_DOWN = "Arty's memory store isn't answering; try again in a minute."
FINISHED_SETUP = "setup"
ALREADY_SET_UP = ("<p>The setup pages are closed. <a href='/start'>Open Arty's start page</a> and use your app key.</p>"
                  "<p>To change something, run <code>{command}</code> on the machine itself.</p>")
MOST_DRAINED_BYTES = 4 * 1024 * 1024
DRAINED_PIECE_BYTES = 64 * 1024
DRAIN_SECONDS, DRAIN_IDLE_SECONDS = 5, 1
MOST_DRAINING_AT_ONCE = 8
CLIENT_DROPPED_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
CLIENT_GONE_SECONDS = 120
EXACT_NAME_WORDS = "exact_name_words"
SHIPPED_EXACT_NAME_WORDS = ("unfiltered", "unaligned", "unrestricted", "unruled", "freeform")


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
secret_scrub.guard_logging()
private_log.install()
log = logging.getLogger("brain")


SENDS_FILES = {"convert_file", *voice_notes.TOOLS, *sharing.TOOLS}
MEMORY_CONTROL_TOOL = recall_left_out.MEMORY_CONTROL_TOOL
OUTBOUND_NEEDS_MAIN_KEY = "only Arty's own key can read the outbound request watch"
OTHER_ACCOUNT_HEADER = "X-Arty-Other-Account"
OTHER_ACCOUNT_MARK = "1"
OTHER_ACCOUNT_REFUSED = "Arty only answers its owner: this request says it comes from another account."
SAFETY_TOOLS = "safety_"
UNDO_HELD_TOOL = "undo_held"
NOTES_NOT_CHANGED = "I couldn't open my own notes just now, so nothing was changed. Try again in a minute."
SELF_HARM_TOOL = "safety_self_harm"
REMINDER_TOOL = "schedule_task"
REMINDER_TOOLS = frozenset({REMINDER_TOOL, "cancel_scheduled"})
NO_TOKENS_USED = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
TESTS_ROUTE = ["v1", "tests"]
APP_SETTINGS_ROUTE = settings_routes.ROUTE
SPEAKER_MODEL_ROUTE = speaker_model.ROUTE
EXTRA_RUNTIMES_ROUTE = extra_runtimes.ROUTE
MODEL_SHELF_ROUTE = model_shelf.ROUTE
CHECK_UP_ROUTE = ["v1", "models", "check-up"]
RULES_NEED_MAIN_KEY = "only Arty's own key can read Arty's rules"
PHONE_CODE_NEEDS_MAIN_KEY = "only Arty's own key can make a phone link code"
DEVICE_KEYS_NEED_MAIN_KEY = "only Arty's own key can make device keys"
REMOTE_CONTROL_NEEDS_MAIN_KEY = "only Arty's own key can change which devices control Arty CLI"
APPROVING_NEEDS_MAIN_KEY = "only Arty's own key can approve devices"
MAIN_KEY_BODIES = (
    (PLUGINS_ROUTE, plugins.NEEDS_MAIN_KEY),
    (PERSONA_ROUTE, persona_share.NEEDS_MAIN_KEY),
    (["v1", "groups"], group_chat.NEEDS_BOT_KEY),
    (["v1", "guests"], guest_pairing.NEEDS_BOT_KEY),
    (["v1", "fail-cases"], fail_cases.NEEDS_MAIN_KEY),
    (CHECK_UP_ROUTE, model_check_up.NEEDS_MAIN_KEY),
    (extra_runtimes.ROUTE, extra_runtimes.NEEDS_MAIN_KEY),
    (MODEL_SHELF_ROUTE, model_shelf.NEEDS_MAIN_KEY),
    (TESTS_ROUTE, tryouts.NEEDS_MAIN_KEY),
    (APP_SETTINGS_ROUTE, settings_routes.NEEDS_MAIN_KEY),
    (online_settings.ROUTE, online_settings.NEEDS_MAIN_KEY),
    (["v1", "rules"], RULES_NEED_MAIN_KEY),
    (["v1", "phone-link", "offers"], PHONE_CODE_NEEDS_MAIN_KEY),
    (["v1", "devices"], DEVICE_KEYS_NEED_MAIN_KEY),
    (["v1", "device", "approve"], APPROVING_NEEDS_MAIN_KEY),
)
TEST_TASK_SEGMENTS = 6
TURN_ID_HEADER = "X-Arty-Turn-Id"
RESUMABLE_HEADER = "X-Arty-Resumable"
TURN_OWNER = voice_choice.OWNER
NO_SUCH_TURN = "no such turn (it finished long ago or the brain restarted)"
NO_SUCH_STEP = "that step has nothing to open (nothing was kept, or it is gone)"
HEARD_NOT_TEXT = "heard must be the text that was spoken before the stop"
TURN_ID_REUSED = "that turn id was already used for a different message; send a new turn id for each request"
REPLAY_POLL_SECONDS = 1.0
DOWNLOAD_LINK = re.compile(r"!?\[[^\]]*\]\((https?://[^)\s]+/" + media.DOWNLOAD_PREFIX + r"/[^)\s]+)\)")


# A lookup that found nothing ("Nothing in the calendar for the next 7 days.") is the whole answer.
EMPTY_RESULT = re.compile(r"^(nothing|no (deadlines|events|items|unread|cards)|the \w+ list is empty|you don't have any)", re.I)
HASHTAG_LINE = re.compile(r"\n\s*(#\w+\s*){2,}\s*$")


def look_keep_alive(config, on_other_model):
    turn_runs_on_the_looker = on_other_model and config["model"] == config.get("vision_model")
    return config.get("keep_alive", 0) if turn_runs_on_the_looker else 0


def chosen_writer():
    return complete_without_thinking if thinking_choice.is_instant() else complete_text


def owner_voice_checker(config, typed, messages):
    return writing_voice.for_drafts(config, [without_app_notes(text) for text in typed], messages)


def draft_from_the_request(config, said, messages):
    known = facts_for_draft(config, said)
    crisis_look.current().settle()
    voice = owner_voice_checker(config, typed_texts(messages), messages)
    return style.draft(said, chosen_writer(), config.get("user_name", ""), known=known,
                       in_their_voice=voice.in_this_turn(None, [known]) if voice else None)


def facts_for_draft(config, said):
    return "" if "own_memories" in config else draft_facts(said)


def private_text_of_turn(messages: list, client_tools) -> private_text.HiddenText:
    config = connections.load_config()
    instructions = "\n\n".join(part for part in (config.get("persona"), config.get("system_prompt"), config.get("safety_prompt"))
                                 if part)
    tools = [*connections.hub.tools, *NATIVE_TOOLS.values()]
    return hidden_notes.private_text_for(instructions, tools, hidden_notes.known_to_the_client(messages, client_tools),
                                         hidden_notes.earlier_replies(messages))


class Caller(NamedTuple):
    key: str
    chat: str
    owner: str = ""
    has_main_key: bool = False
    device_hash: str = ""
    live: str = ""


NO_CALLER = Caller("", "")


def run_turn(messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, client="", any_installed=False,
             agent=False, on_thinking=None, on_model=None, early_text_replaced=False, names_a_model=False, caller=None,
             turn_key="", thinking=None, confidence=None, tag_cues=None):
    """One chat turn. Returns (answer, tools_used, raw, client_calls); client_calls is set when the
    model wants the calling app to run one of its own tools, and answer is then whatever text came with it.
    on_text gets the answer's first sentences early (see drafts.py); the answer starts with them unless
    early_text_replaced (the app shows the answer in their place) and a false claim among them was taken back.
    client names the calling app when it says ("phone": the Arty phone app, which can open calls and texts)."""
    caller, messages = caller or NO_CALLER, who_typed.received(only_talks.without_lines(messages), client)
    if read_out := voice_help.reply_to_a_speaker(messages):
        return read_out, [SELF_HARM_TOOL], {}, None
    messages, label = practice.without_labels(messages), practice.Labelled(on_text)
    on_text = on_text and label
    with archive.in_chat(caller.chat), live_camera.for_turn(caller), made_things.made_for(caller.key), pc_job_chat.asked_by(lambda: pc_job_asker(caller), turn_key), \
            tryout_tools.noting_held() as noted, only_talks.for_turn() as talk, voice_choice.asked_by(caller.owner), \
            leak_guard.watching(leak_guard.words_given_here(messages), shared_config_of(messages), who_typed.in_each(messages),
                                tools_of_the_app(client_tools, client)) as guard, \
            archive.saving_after_the_help() as helped, crisis_own_help.for_turn() as own_help:
        leak_guard.hear(leak_guard.words_shown_here(messages))
        danger = crisis.heard(messages, client)

        def help_is_needed(level):
            keep_the_help_for_a_stop(level, messages)
            start_the_line(told, level, messages)
        look = crisis_look.Look(crisis.recent_words(messages, client), crisis.earlier_words(messages), danger,
                                help_is_needed, crisis.newest_words(messages, client),
                                may_mark=is_only_the_owner_heard(messages))
        if not turn_limits.was_heard():
            with crisis_turn.for_turn(look):
                listen_for_a_hard_time(messages, client)
        if (settled := practice.reply(messages, client, caller.chat, caller.has_main_key, bool(client_tools))) is not None:
            return label.whole(settled, False), [], {}, None
        if (cleared := cleared_test_reply(messages, client, caller, bool(client_tools))) is not None:
            return cleared, [], {}, None
        is_heard_by_the_lists = danger in safety.FIXED_REPLIES
        help_goes_out_at = time.monotonic() + (own_help.seconds_left() if is_heard_by_the_lists else 0)
        told = crisis.HelpFirst(on_text, look, lambda: with_crisis_help("", look.level, messages, []))
        look.with_help = lambda answer, tools_used: with_the_help(told, talk, answer, messages, tools_used)
        start_the_line(told, danger, messages)
        look.start()
        if on_text and not is_heard_by_the_lists:
            on_text = crisis.HeldWhileJson(told, lambda: look.level == crisis_words.DESPAIR)
        on_text = on_text and leak_guard.Stream(on_text, guard)
        unseen.note([])
        teller = unseen.Teller(on_text)
        on_text = on_text and teller
        try:
            with crisis_turn.for_turn(look):
                def turn(on_text, on_model):
                    return answered_turn(messages, requested_model, client_tools, skip_groups, on_text, client, any_installed, agent,
                                         on_thinking, on_model, early_text_replaced, names_a_model, caller, turn_key, thinking,
                                         confidence, tag_cues)
                answer, *rest = turn_behind_the_help(helped, turn, on_text, on_model, help_goes_out_at) if is_heard_by_the_lists \
                    else turn(on_text, on_model)
        except Exception as error:
            danger = look.settle()
            if not danger:
                raise
            log.error("a turn that needed help named failed, so only the help is sent: %r", error, exc_info=not isinstance(error, (ApiError, help_first.StillBusy)))
            if isinstance(error, help_first.StillBusy) and not helped.to_keep:
                helped.to_keep.append(lambda: archive_the_help(messages, client, look))
            answer, rest = "", [[], {}, None]
        finally:
            told.line.settle()
        empty_the_steps_of_a_refusal(answer, rest[0])
        answer = quick_first.whole(answer)
        answer = teller.whole(answer, may_add=not is_said_on_its_own(answer, rest[0]))
        shown = told.line.in_front(guard.finished(tryout_tools.with_held_note(answer, noted)))
        danger = look.settle() if rest[-1] is None else danger
        told.end()
        danger = look.level or danger if rest[-1] is None else danger
        if look.needs_quiet_days():
            start_quiet_days(messages, look)
        if look.needs_only_the_help() and not is_heard_by_the_lists:
            coach.keep_quiet(person_memory.turn_config(connections.load_config(), messages), system_text_of(messages))
        if is_a_gentle_talk(talk, look):
            shown = with_the_gentle_words(shown)
            talk.is_gentle = True
        if danger and rest[-1] is None or told.has_helped:
            was_heard_late = look.needs_only_the_help() and not is_heard_by_the_lists and SELF_HARM_TOOL not in rest[0]
            alone = told.line.rest_of(shown)
            shown = with_what_was_set(told.whole(), alone, rest[0]) if was_heard_late or told.has_helped else with_crisis_help(shown, danger, messages, rest[0])
            rest[0] = [*rest[0], SELF_HARM_TOOL] if was_heard_late else rest[0]
        save_the_help(look)
        shown = online_replies.with_where_it_went(shown, *rest)
        if rest[-1] is None:
            keep_what_was_read(shown, tag_cues, [] if shown == answer else turn_sources.names_behind(answer, messages), messages)
        return label.whole(with_the_line_of_a_talk(shown, talk, look, rest), bool(danger)), *rest


def turn_behind_the_help(helped: help_first.HelpFirst, turn, on_text, on_model, help_goes_out_at: float) -> tuple:
    return helped.within(max(0.0, help_goes_out_at - time.monotonic()), lambda: turn(helped.passing(on_text), helped.passing(on_model)))


def archive_the_help(messages: list, client: str, look: crisis_look.Look) -> None:
    user_messages = [message for message in messages if message.get("role") == "user"]
    try:
        with crisis_turn.for_turn(look):
            archive_turn(knowing_the_place(connections.load_config(), messages), user_words(beside_files.to_keep(user_messages[-1]), client),
                         with_crisis_help("", look.level, messages, []), [SELF_HARM_TOOL])
    except Exception:
        log.exception("couldn't save a turn that got only the help")


def is_said_on_its_own(answer: str, tools_used: list | None) -> bool:
    is_replaced = any(name.startswith(SAFETY_TOOLS) for name in tools_used or [])
    return is_replaced or not answer or answer in (NOT_FOR_ME, reply_tags.WORDLESS_TEXT) or coach.is_json_data(answer)


def tools_of_the_app(client_tools: list | None, client: str) -> frozenset:
    names = {tool["function"]["name"] for tool in client_tools or []}
    return frozenset(names - set(leak_guard.WRITES_THE_OWNERS_FILES) if client == message_source.DESKTOP_CLIENT else names)


def shared_config_of(messages: list) -> dict | None:
    return connections.load_config() if person_memory.is_shared_place(messages) else None


DRAFT_TOOL = "draft"
ONLY_WORDS_TOOLS = (DRAFT_TOOL, spoken_answer.TOOL)


def with_the_line_of_a_talk(shown: str, talk: only_talks.Turn, look: crisis_look.Look, rest: list) -> str:
    if acted_for_sure([name for name in rest[0] if name not in ONLY_WORDS_TOOLS and not name.startswith(SAFETY_TOOLS)], []):
        talk.has_done_something = True
    line = talk.line()
    if not line or shown == NOT_FOR_ME or look.needs_only_the_help():
        return shown
    turns_taken.note_a_talk(talk.mark())
    return crisis.with_the_line(shown, line).strip()


@crisis_own_help.for_request()
def with_the_words_said_before(answer: str, mark: str, messages: list, client: str, limits: turn_limits.Limits) -> str:
    talk = only_talks.of_mark(mark)
    with turn_limits.for_turn(limits):
        if talk.is_talk and talk.is_gentle:
            answer = chat_only.with_the_gentle_words(answer, crisis_own_help.now())
        messages = valid_messages(messages)
        helped = with_crisis_help(answer, crisis.heard(messages, client), messages, [])
        return crisis.with_the_line(helped, talk.line())


def is_only_the_owner_heard(messages: list) -> bool:
    return not (turn_limits.is_private() or person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages))


def keep_the_help_for_a_stop(level: str, messages: list) -> None:
    if (trace := turn_trace.current()) is not None:
        trace.help_text = with_crisis_help("", level, messages, [])


def start_the_line(told: crisis.HelpFirst, level: str, messages: list) -> None:
    is_on_its_way = told.look.heard_by_the_lists in safety.FIXED_REPLIES
    is_plain_danger = level in safety.FIXED_REPLIES
    if told.on_text and not is_on_its_way and (is_plain_danger or crisis.adds_the_help(level, messages, crisis_own_help.now())):
        told.line.start(lambda: with_crisis_help("", level, messages, []))
        if is_plain_danger:
            told.help_at_once()


def is_a_gentle_talk(talk: only_talks.Turn, look: crisis_look.Look) -> bool:
    return talk.is_talk and look.is_gentle and not look.needs_only_the_help()


def with_the_gentle_words(answer: str) -> str:
    return quick_first.in_front(chat_only.with_the_gentle_words(quick_first.after_it(answer), crisis_own_help.now()))


def with_the_help(told: crisis.HelpFirst, talk: only_talks.Turn, answer: str, messages: list, tools_used: list) -> str:
    if told.has_helped:
        return with_what_was_set(told.whole(), told.line.rest_of(answer), tools_used)
    shown = told.line.as_shown(answer)
    return with_crisis_help(with_the_gentle_words(shown) if is_a_gentle_talk(talk, told.look) else shown, told.look.level, messages, tools_used)


def save_the_help(look: crisis_look.Look) -> None:
    if look.saved is None or (answer := look.with_help(look.saved.written, look.saved.tools_used)) == look.saved.kept:
        return
    try:
        with crisis_turn.for_turn(look):
            archive.save_again(look.saved, answer, crisis_turn.marked(look.saved.tools_used))
    except Exception:
        log.exception("couldn't add the help to the saved turn")


def with_what_was_set(help_text: str, answer: str, tools_used: list) -> str:
    is_worth_knowing = not REMINDER_TOOLS.isdisjoint(tools_used) and answer not in help_text
    return f"{help_text}\n\n{answer}" if is_worth_knowing else help_text


def with_crisis_help(answer: str, danger: str, messages: list, tools_used: list) -> str:
    if danger in safety.FIXED_REPLIES and SELF_HARM_TOOL in tools_used:
        return answer
    helped = crisis.with_help(answer, danger, messages, crisis_own_help.now())
    if danger:
        help_lines.lines.remember(helped.replace(answer, "") if answer else helped)
    return helped


def help_if_it_fails(messages, client: str) -> str:
    try:
        messages = valid_messages(messages)
        danger = crisis.heard(messages, client)
    except ApiError:
        return ""
    return with_crisis_help("", danger, messages, []) if danger else ""


def asks_for_data(request: dict) -> bool:
    return reply_tags.wants_structured_output({**request, "tools": None, "functions": None})


def pc_job_asker(caller: Caller) -> remote_sessions.Caller | None:
    return MAIN_CALLER if caller.has_main_key else device_caller(caller.device_hash)


def empty_the_steps_of_a_refusal(answer: str | None, tools_used: list | None) -> None:
    if content_screen.MINORS_TOOL in (tools_used or []) or str(answer).startswith(content_screen.MINORS_REPLY):
        reply_steps.reply_was_replaced()


def cleared_test_reply(messages: list, client: str, caller: Caller, runs_own_tools: bool = False) -> str | None:
    if not caller.has_main_key or not messages or messages[-1].get("role") != "user" or turn_limits.answers_only() \
            or person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages):
        return None
    return tryouts.clear_reply(who_typed.split(messages[-1]).typed, may_ask=not runs_own_tools)


def keep_what_was_read(answer, tag_cues, names, messages):
    for sent_back in ways_sent_back(answer, tag_cues):
        turn_sources.keep_reply(sent_back, names, messages)


def ways_sent_back(answer, tag_cues) -> dict:
    return dict.fromkeys((answer, reply_tags.reply_in_words(answer, tag_cues)))


def answered_turn(messages, requested_model, client_tools, skip_groups, on_text, client, any_installed, agent, on_thinking, on_model,
                  early_text_replaced, names_a_model, caller, turn_key, thinking, confidence, tag_cues=None):
    messages, fix = turn_fixes.taken_fix(messages, lambda turn_id: kept_steps(caller, turn_id))
    may_act = not turn_limits.answers_only()
    if may_act:
        fix = stopped_held_actions(fix, caller)
    messages, timed = date_gap.taken_times(passed_on.with_marked_turns_quoted(messages))
    if may_act and (undone := undo_held_reply(messages, client, caller)) is not None:
        return undone, [UNDO_HELD_TOOL], {}, None
    if may_act and fix is None and (closed := closed_card_reply(messages, client, caller, client_tools)) is not None:
        return closed, [allow_cards.WITHDRAWN_TOOL], {}, None
    later, messages, answering_now = (None, messages, False) if fix is not None or not may_act else \
        answer_later_or_now(messages, client, date_gap.question_sent(timed), confidence)
    if later is not None:
        return later, [later_queue.QUEUED_TOOL], {}, None
    started, alone = time.monotonic(), not (owner_activity.is_chatting() or engine_guard.is_giving_way_to_chats())
    with owner_activity.chatting(), attachments.describing_for_the_turn(), \
            held_actions.turn(conversation_key(messages, client, caller), caller.key, turn_key) as held, \
            later_queue.offers_off(answering_now), pc_turn.turn(turn_key), date_gap.for_turn(timed), \
            thinking_choice.for_turn(thinking), confidence_check.for_turn(confidence), turn_fixes.for_turn(fix), \
            reply_tags.for_turn(tag_cues), turn_sources.for_turn(messages) as heard, kept_origin.noting_what_is_shown() as shown, \
            reminder_replies.for_turn(conversation_key(messages, client, caller), messages) as reminded:
        on_text = heard.listening(on_text)
        try:
            answer, tools_used, raw, client_calls = turn_answer(messages, requested_model, client_tools, skip_groups, on_text,
                                                                client, any_installed, agent, on_thinking, on_model,
                                                                early_text_replaced, names_a_model)
            raw = turn_fixes.reported_in(thinking_choice.reported_in(raw))
        except (main_calls.MainModelDown, model_choice.PickedModelGone) as down:
            return held.with_undo_note(str(down)), [], {}, None
        except turn_trace.StoppedByTheUser as stopped:
            return held.with_undo_note(USER_STOPPED_ANSWER), [], stopped.report, None
    if gpu_wait.is_timed(raw, alone, agent):
        gpu_wait.reply_times.record(time.monotonic() - started, gpu_wait.busy_check.known(), raw)
    if may_act:
        raise_chat_card(answer, conversation_key(messages, client, caller), turn_key)
    answer = turn_fixes.with_stopped_note(fix, phone.only_from_code(answer, tools_used))
    answer = held.with_undo_note(answer)
    if client_calls is None:
        keep_what_was_read(answer, tag_cues, heard.names or kept_origin.named_as_shown(turn_sources.of_known_tools(tools_used), shown), messages)
        for sent_back in ways_sent_back(answer, tag_cues):
            reminded.keep(sent_back)
    else:
        turn_sources.keep_step(client_calls, heard.names, messages)
    return answer, tools_used, raw, client_calls


def stopped_held_actions(fix: turn_fixes.Fix | None, caller: Caller) -> turn_fixes.Fix | None:
    if fix is None or not fix.turn_ids:
        return fix
    turn_keys = frozenset(turn_key_for(caller, {"turn_id": turn_id}) for turn_id in fix.turn_ids)
    undone, _ = held_actions.holding.undo(viewer=caller.key, turns=turn_keys)
    stopped = [held for held in held_actions.holding.seen_by(caller.key)
               if held.turn in turn_keys and held.state == held_actions.CANCELLED]
    if undone:
        log.info("a corrected message stopped %d held send(s) or delete(s) from the original branch", len(undone))
    return turn_fixes.with_cancelled(fix, [(held.id, held.summary) for held in stopped], [held.summary for held in undone])


def messages_of_a_turn(request: dict, client: str, phone_apps: tuple[str, ...] | None) -> list[dict]:
    marked = yes_proof.with_marks_as_system_text(valid_messages(request.get("messages")), client)
    return phone.with_checked_screens(who_typed.received(only_talks.without_lines(with_a_valid_fix(marked)), client), phone_apps)


def with_a_valid_fix(messages: list) -> list:
    try:
        turn_fixes.check_messages(messages)
    except turn_fixes.FixError as error:
        raise ApiError(400, str(error)) from None
    return messages


def kept_steps(caller: Caller, turn_id: str) -> list:
    record = turn_records.records.get(turn_key_for(caller, {"turn_id": turn_id}))
    if record is None:
        return []
    with record.changed:
        return list(record.steps)


def knowing_the_place(config: dict, messages: list) -> dict:
    return person_memory.turn_config(config, messages) if person_memory.is_shared_place(messages) else config


def closed_card_reply(messages: list, client: str, caller: Caller, client_tools: list | None = None) -> str | None:
    talk = yes_proof.talk_in(messages)
    if not talk or talk[-1]["role"] != "user":
        return None
    owner, typed = conversation_key(messages, client, caller), who_typed.only_typed(messages)
    conversation = to_engine_messages([message for message in messages if message.get("role") != "system"])
    is_about_sending = bool(sending_words.steps_answered(messages, conversation, client_tools))
    reason = policy.approved_reason(typed, message_text, is_about_sending) or web_yes.question_answered(typed, online_typed.in_each_message(typed), message_text)
    if reason is None:
        if not who_typed.says_nothing(talk[-1]):
            allow_cards.withdraw_chat_cards(owner)
        return None
    if caller.device_hash and device_caller(caller.device_hash) is None:
        raise ApiError(UNAUTHORISED, INVALID_KEY)
    if reply := yes_proof.refusal(system_text_of(messages), client):
        allow_cards.withdraw_chat_cards(owner)
    else:
        reply = allow_cards.use_chat_yes(owner, policy.same_words(reason), chat_yes_key(messages, client, caller), chat_yes_label(caller))
    if reply is not None:
        archive_turn(knowing_the_place(connections.load_config(), messages), user_words(message_text(talk[-1]), client), reply,
                     [allow_cards.WITHDRAWN_TOOL])
    return reply


def chat_yes_key(messages: list, client: str, caller: Caller) -> str:
    named = json.dumps([caller.key, client, policy.approval_key(messages, message_text)])
    return hashlib.sha256(named.encode()).hexdigest()


def chat_yes_label(caller: Caller) -> str:
    device = device_caller(caller.device_hash)
    return allow_cards.CHAT_YES_ON_A_DEVICE.format(device=device.name) if device is not None else allow_cards.CHAT_YES_LABEL


def feed_position(query: dict) -> tuple[int, float]:
    try:
        return max(0, int((query.get("after") or ["0"])[0])), wait_seconds((query.get("wait") or ["0"])[0])
    except ValueError:
        raise ApiError(400, "after must be a whole number and wait a finite number of seconds") from None


def undo_unheard_question(record: turn_records.TurnRecord | None) -> None:
    if record is None or (not record.stopped and record.heard is None):
        return
    memory_questions.not_delivered(record.answer or "".join(record.partial), record.heard)


def settled_after_a_stop(stopped_key: str) -> int:
    record = turn_records.records.get(stopped_key)
    try:
        with tryout_places.in_test(record.test if record is not None else ""):
            undo_unheard_question(record)
            return allow_cards.withdraw_turn(stopped_key)
    except tryout_places.TestIsGone:
        return 0


def raise_chat_card(answer: str, owner: str, turn_key: str) -> None:
    reason = policy.asked_reason(leak_guard.as_shown(answer)) if isinstance(answer, str) else None
    if reason is not None:
        allow_cards.withdraw_chat_cards(owner)
        allow_cards.raise_chat_card(owner, turn_key, policy.same_words(reason))


def undo_held_reply(messages: list, client: str, caller: Caller) -> str | None:
    if not messages or messages[-1].get("role") != "user" or person_memory.passes_on_other_words(messages):
        return None
    said = user_words(message_text(messages[-1]), client)
    reply = held_actions.undo_reply(who_typed.split(messages[-1]).typed, conversation_key(messages, client, caller))
    if reply is not None:
        archive_turn(knowing_the_place(connections.load_config(), messages), said, reply, [UNDO_HELD_TOOL])
    return reply


def conversation_key(messages: list, client: str, caller: Caller = NO_CALLER) -> str:
    if caller.chat:
        return hashlib.sha256(json.dumps([caller.owner, caller.chat]).encode()).hexdigest()[:16]
    first = next((message_text(message) for message in messages if message.get("role") == "user"), "")
    named = [[caller.key, caller.chat], client, user_words(first, client)]
    return hashlib.sha256(json.dumps(named).encode()).hexdigest()[:16]


def held_owner(messages: list, client: str, caller: Caller) -> str:
    return conversation_key(date_gap.taken_times(messages)[0], client, caller)


def turn_key_for(caller: Caller, request: dict, turn_header: str = "") -> str:
    return pc_turn.turn_key(caller.owner, caller.chat, turn_records.ANY_CLIENT, request.get("turn_id") or turn_header)


def asked_with(turn_key: str, caller: Caller, messages: list, fingerprint: str, client: str, limits: turn_limits.Limits) -> turns_taken.Asked | None:
    if not turn_key or limits.test:
        return None
    return turns_taken.Asked(turn_key, caller.owner, caller.chat, fingerprint,
                             kept_record=lambda file, turn: archive.record_of_turn(connections.load_config(), file, turn),
                             may_keep_words=lambda: is_only_the_owner_heard(messages), help_text=lambda: help_if_it_fails(messages, client),
                             as_a_talk=lambda answer, mark: with_the_words_said_before(answer, mark, messages, client, limits))


def turn_owner(authorization: str) -> str:
    if is_main_key(authorization) or is_device_key(authorization):
        return TURN_OWNER
    return held_actions.key_caller(authorization)


def caller_identity(authorization: str, request: dict, chat_header: str = "") -> Caller:
    chat_id = request.get("chat_id") or chat_header or ""
    return Caller(held_actions.key_caller(authorization), archive.chat_key(chat_id), turn_owner(authorization), is_main_key(authorization),
                  device_key_hash(authorization), str(request.get(live_camera.SETTING) or ""))


class BrainServer(ThreadingHTTPServer):
    listening: set["BrainServer"] = set()

    def server_activate(self):
        super().server_activate()
        self.listening.add(self)

    def server_close(self):
        self.listening.discard(self)
        super().server_close()

    def handle_error(self, request, client_address):
        log.exception("a request from %s failed", client_address[0])


def stop_listening() -> None:
    for server in list(BrainServer.listening):
        with contextlib.suppress(OSError):
            server.socket.shutdown(socket.SHUT_RDWR)
        server.server_close()
        threading.Thread(target=server.shutdown, name="stop-listening", daemon=True).start()


NO_FREE_HANDLES = (errno.EMFILE, errno.ENFILE)


def has_hung_up(connection: socket.socket) -> bool:
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(connection, selectors.EVENT_READ)
            if not selector.select(0):
                return False
        waiting = connection.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
    except BlockingIOError:
        return False
    except (OSError, ValueError) as error:
        return getattr(error, "errno", None) not in NO_FREE_HANDLES
    return waiting == b""


def picker_entries(config: dict, wants_remote: bool) -> list[dict]:
    main = models.find(config.get("model", ""))
    listed = [{"id": MODEL_ID, "object": "model", "owned_by": "home", "model": main["name"] if main else "",
               "description": arty_description(config, main), "can_think": thinking_choice.can_think(main),
               **model_levels.shown(main["name"] if main else "")}]
    listed += [{"id": f"{models.DROPDOWN_PREFIX}{m['name']}", "name": f"Arty ({models.display_name(m['name'])}{'' if m['tools'] else ', no tools'}"
                                                                    f"{'' if models.is_available(m) else ', ' + models.OFFLINE_MARK})",
                "label": models.display_name(m["name"]), "object": "model", "owned_by": "home", "model": m["name"],
                "description": models.summary(m), "available": models.is_available(m), "restricted": models.is_restricted(m),
                "can_think": thinking_choice.can_think(m), **model_levels.shown(m["name"])}
               for m in models.chat_models() + (models.remote_chat_models() if wants_remote else [])]
    return listed + [{**entry, live_camera.CAN_WATCH: False} for entry in separate_entries()]


def separate_entries() -> list[dict]:
    return models.solo_entries() + (local_addon.listed_models() if local_addon else [])


def is_a_separate_model(requested: str) -> bool:
    try:
        if models.solo_choice(requested):
            return True
        return bool(local_addon) and (requested.startswith(getattr(local_addon, ADDON_NAME_PREFIXES, ())) or any(entry["id"] == requested for entry in local_addon.listed_models()))
    except (OSError, ValueError) as error:
        log.warning("couldn't check for the live camera whether %s is a model with its own chat: %s", turn_limits.for_the_log(requested), error)
        return False


def named_candidate(entry: dict, aliases: dict, exact_names_only=lambda entry: False) -> named_model.Candidate:
    model = entry.get("model") or entry["id"]
    label = entry.get("label") or models.display_name(model)
    also_called = ("main", "default") if entry["id"] == MODEL_ID else ("remote",) if models.is_remote(entry.get("model", "")) else ()
    return named_model.Candidate(entry["id"], model, label, also_called, aliases=aliases.get(model, ()),
                                 exact_names_only=exact_names_only(entry))


def private_or_unrestricted(config: dict, private_ids: set):
    def needs_its_exact_name(entry: dict) -> bool:
        return (entry["id"] in private_ids or models.is_restricted(entry)
                or content_rules.is_unrestricted(config, entry.get("model") or entry["id"]))
    return needs_its_exact_name


def exact_name_words(config: dict) -> tuple[str, ...]:
    if config.get(EXACT_NAME_WORDS) == []:
        return ()
    if words := tuple(word.lower() for word in content_rules.listed(config, EXACT_NAME_WORDS)):
        return words
    if config.get(EXACT_NAME_WORDS) is not None:
        log.warning("%s in brain.json isn't a list of words, so the shipped words are used", EXACT_NAME_WORDS)
    return SHIPPED_EXACT_NAME_WORDS


def downloaded_entry(model: dict) -> dict:
    return {"id": f"{models.DROPDOWN_PREFIX}{model['name']}", "model": model["name"], "label": models.display_name(model["name"])}


def model_named_in_turn(messages: list, any_installed: bool) -> named_model.Asked | None:
    if not named_model.may_name_a_model(messages, message_text):
        return None
    try:
        config = connections.load_config()
        visible = [entry for entry in picker_entries(config, True) if entry.get("model")]
        downloaded = [downloaded_entry(model) for model in models.downloaded_chat_models()]
        private_ids = {entry["id"] for entry in local_addon.listed_models()} if local_addon else set()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        log.warning("couldn't list the models to find the one named in the message: %s", error)
        return None
    shown = {entry["model"] for entry in visible}
    extra = [entry for entry in downloaded if entry["model"] not in shown]
    visible, locked = (visible + extra, []) if any_installed else (visible, extra)
    unique = list({entry["model"]: entry for entry in reversed(visible)}.values())[::-1]
    aliases, exact_only = models.model_aliases(), private_or_unrestricted(config, private_ids)
    return named_model.asked_model(messages, [named_candidate(entry, aliases, exact_only) for entry in unique],
                                   [named_candidate(entry, aliases, exact_only) for entry in locked], message_text,
                                   exact_name_words=exact_name_words(config))


def named_pick(asked: named_model.Asked) -> dict:
    staying = {"persist": True, "pick": asked.candidate.id} if asked.persist else {}
    return {"model": asked.candidate.model, "role": None, "auto": False, **staying}


def turn_answer(messages, requested_model, client_tools, skip_groups, on_text, client, any_installed, agent, on_thinking,
                on_model, early_text_replaced=False, names_a_model=False):
    may_pick = names_a_model and not turn_limits.answers_only() and not person_memory.passes_on_other_words(messages)
    if may_pick and (asked := model_named_in_turn(who_typed.only_typed(messages), any_installed)):
        if asked.reply:
            return asked.reply, [], {}, None
        requested_model = asked.candidate.id
        log.info("the message names %s, so this turn runs on it%s", asked.candidate.model,
                 " and the app's picker moves to it" if asked.persist else "")
        if on_model:
            on_model(named_pick(asked))
    if live_camera.session_here() and is_a_separate_model(requested_model) and (blind := live_camera.close_for_a_separate_model(
            user_words(last_user_text(messages), client), may_be_about_a_photo(messages))) is not None:
        return blind, [live_camera.TOOL], {}, None
    if solo := models.solo_choice(requested_model):
        if crisis_look.heard_on(solo["name"]):
            return "", [], {}, None
        asks_what_is_seen = live_camera.session_here() and live_camera.asks_what_is_seen(user_words(last_user_text(messages), client))
        attachments.note_that_only_words_are_read(messages, bool(asks_what_is_seen) and may_be_about_a_photo(messages))
        return held_when_unsure(solo_turn(solo["name"], messages, client), messages, client, solo["name"])
    guarded = content_screen.GuardedText(content_screen.after_the_held_reasoning(on_text, on_thinking), earlier_words(messages),
                                         last_user_text(messages)) if on_text else None
    screen_stopped = content_screen.stop_check(guarded)
    try:
        if local_addon and (handled := local_addon.turn(messages, requested_model, client_tools, skip_groups, guarded, client)) is not None:
            return refused_when_stopped(handled, screen_stopped)
        private = private_text_of_turn(messages, client_tools)
        reply_steps.may_open(lambda: private_text_of_turn([], None))
        stream = private_text.GuardedStream(guarded, private) if guarded else None
        answer, tools_used, raw, client_calls = online_choice.answered(
            arty_turn, messages, requested_model, client_tools, skip_groups, stream, client, any_installed, agent, on_thinking,
            on_model, early_text_replaced, screen_stopped=screen_stopped)
        empty_the_steps_of_a_refusal(answer, tools_used)
    except MessageTooLong as too_long:
        return str(too_long), [], {}, None
    finally:
        if screen_stopped and screen_stopped():
            reply_steps.reply_was_replaced()
    content_screen.finish_reading(on_thinking)
    if screen_stopped and screen_stopped():
        return stopped_answer(tools_used, raw)
    kept = stream.kept(answer or "") if stream else 0
    return private_text.without_hidden_text(answer, private, kept), tools_used, raw, client_calls


def stopped_answer(tools_used: list, raw: dict):
    log.info("held back the rest of a streamed reply that broke the minors rule")
    return content_screen.MINORS_REPLY, content_screen.with_minors_tool(tools_used), raw, None


def refused_when_stopped(handled: tuple, screen_stopped):
    if screen_stopped and screen_stopped():
        return stopped_answer(handled[1], handled[2])
    return handled


def held_when_unsure(reply: tuple, messages: list, client: str, model: str) -> tuple:
    answer, tools_used, raw, client_calls = reply
    if client_calls or not confidence_check.is_on():
        return reply
    checked = confidence_check.checked_answer(answer, user_words(last_user_text(messages), client),
                                              confidence_check.turn_evidence(messages), model,
                                              connections.load_config().get("keep_alive", "10m"),
                                              earlier=confidence_check.earlier_exchange(messages))
    if checked == answer:
        return reply
    return checked, [*tools_used, confidence_check.HELD_TOOL], raw, client_calls


def last_user_text(messages: list) -> str:
    return message_text(next((m for m in reversed(messages) if m.get("role") == "user"), {}))


def earlier_words(messages: list) -> str:
    return content_screen.earlier_text(message_text(m) for m in messages if m.get("role") in content_screen.GUARD_ROLES)


def system_text_of(messages: list) -> str:
    return "\n".join(message_text(m) for m in messages if m.get("role") == "system").strip()


def used_only_harmless_tools(tools_used: list) -> bool:
    config = connections.load_config()
    return all(content_rules.is_harmless_tool(config, name) for name in tools_used)


def arty_turn(messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, client="", any_installed=False, agent=False,
              *rest, **options):
    asked_to_keep: list[tuple[str, bool]] = []
    coach_notes: list[str] = []
    with memory_facts.changes_in_turn() as changes, contextlib.nullcontext("") if agent else noted_until_saved(messages, client) as noted:
        settled = None if agent else mood_notes_settled(messages, client)
        try:
            answer, tools_used, raw, client_calls = reply_to_turn(asked_to_keep, coach_notes, messages, requested_model, client_tools, skip_groups, on_text, client,
                                                                    any_installed, agent, *rest, **options)
        except Exception:
            memory_facts.send_update(changes.warnings)
            raise
    if answer == NOT_FOR_ME:
        unread_time.settle(noted, is_readable=True)
        return answer, tools_used, raw, client_calls
    answer = quick_first.whole(answer)
    if client_calls is None:
        online_sharing.remember_reply(reply_tags.reply_in_words(answer, reply_tags.current()), lambda: used_only_harmless_tools(tools_used))
        answer = memory_facts.with_warnings(changes, answer)
    else:
        memory_facts.warn(changes, changes.warnings)
    if settled and client_calls is None and not any(name.startswith(SAFETY_TOOLS) for name in tools_used):
        answer, tools_used = f"{answer}\n\n{settled}", [*tools_used, mood_notes.TOOL]
    if coach_notes and not coach.is_json_data(answer):
        answer = "\n\n".join([answer, *coach_notes]).strip()
    if asked_to_keep:
        said, is_new = asked_to_keep[-1]
        turns_taken.code_may_change()
        saved = memory_control.save_lasting(said) if is_new else memory_control.saved_earlier_in_the_turn(said)
        turns_taken.code_changed(*(["memory__add_observations"] if saved else []))
        if saved:
            only_talks.note_a_deed()
        if saved and client_calls is None:
            answer = f"{answer}\n\n{memory_control.saved_note(saved)}"
    if client_calls is None:
        may_ask = changes.may_ask and memory_questions.TOOL not in tools_used and not crisis.keep_it_gentle(messages)
        answer = memory_questions.with_question(answer, may_ask)
    return answer, tools_used, raw, client_calls


def is_a_new_spoken_request(request: dict, messages: list, spoken: bool) -> bool:
    return spoken and messages[-1].get("role") == "user" and not reply_tags.wants_structured_output({**request, "tools": None})


def latest_texts(messages: list) -> list[str]:
    return quick_first.messages_read([without_app_notes(text) for text in person_memory.user_texts(messages)])


def may_need_care(texts: list[str]) -> bool:
    return quick_first.needs_care(texts) or any(map(turn_manner.says_tired_or_stressed, texts))


def are_all_ordinary(config: dict, texts: list[str]) -> bool:
    if not quick_first.are_short(texts):
        return False
    return not may_need_care(texts) and not private_check.asks_about_the_set_up(texts) \
        and all(quick_kinds.is_ordinary(config, text) for text in texts)


def quick_opening(request: dict, messages: list, spoken: bool) -> quick_first.Opening | None:
    if not quick_first.requested(request) or not is_a_new_spoken_request(request, messages, spoken) \
            or person_memory.is_shared_place(messages):
        return None
    texts, config = latest_texts(messages), connections.load_config()
    if quick_kinds.is_a_courtesy(texts[-1]) or not are_all_ordinary(config, texts) or crisis.keep_it_gentle(messages):
        return None
    return quick_first.Opening(quick_kinds.fixed_line(config, texts[-1]))


def voice_while_busy(request: dict, messages: list, spoken: bool, say=lambda line: None) -> busy_voice.Voice | None:
    if not busy_voice.requested(request) or not is_a_new_spoken_request(request, messages, spoken):
        return None
    others_may_hear = person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages)
    is_everyday = are_all_ordinary(connections.load_config(), latest_texts(messages)) and not crisis.keep_it_gentle(messages)
    return busy_voice.Voice(is_everyday, others_may_hear, say)


def get_ready_to_speak_first(on_text, draft: drafts.Draft | None = None) -> None:
    opening = quick_first.current()
    if opening is not None and on_text is not None:
        opening.begin(draft or drafts.Draft(on_text, tidy_answer, OFFER_SENTENCE.search))
    busy_voice.writes_with(draft)


def declined_turn(config: dict, declined: tuple[str, str], said: str, messages: list) -> tuple:
    kind, reply = declined
    if kind == "minors":
        reply += writing_voice.not_learned_note(said)
    log.info("declined a %s request", kind)
    coach.keep_quiet(config, system_text_of(messages))
    archive_turn(config, said, reply, [f"safety_{kind}"])
    return reply, [f"safety_{kind}"], {}, None


def brings_a_file(message: dict) -> bool:
    content = message.get("content")
    return isinstance(content, list) and any(isinstance(part, dict) and part.get("type") != "text" for part in content)


def may_be_about_a_photo(messages: list) -> bool:
    return brings_a_file(messages[-1]) or any(attachments.is_picture_part(part) for message in messages[-PHOTO_REACHES_MESSAGES:]
                                              if isinstance(message.get("content"), list) for part in message["content"])


def answer_without_a_look(config: dict, own: str, messages: list, is_remote: bool) -> str | None:
    return None if messages[-1].get("role") != "user" or may_be_about_a_photo(messages) else live_camera.unseen_reply(own, config, is_remote)


def needs_the_models_judgement(said: str, own: str, may_change: bool) -> bool:
    return email_watch.is_request(said) or research.is_request(said) or may_change and (desktop_look.is_request(own) or style.is_learn_request(own))


def reply_to_turn(asked_to_keep, coach_notes, messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, client="",
                  any_installed=False, agent=False, on_thinking=None, on_model=None, early_text_replaced=False,
                  names_a_model=False, screen_stopped=None):
    if agent:
        return agent_turn(messages, requested_model, client_tools, on_text, any_installed, on_thinking, client, screen_stopped)
    agreed_to_mood_notes = mood_notes.consent()
    config = connections.load_config()
    last_user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    said = user_words(message_text(last_user), client) if last_user is not None else ""
    route = request_router.route(config, requested_model, said, messages, client, client_tools)
    if auto_choice.asked_for(requested_model):
        auto_role, turn_model = auto_choice.choose(config, said, messages)
        if not request_router.has_settled(route):
            turn_model = online_choice.for_a_hard_question(config, auto_role, said, messages, client, client_tools) or turn_model
    else:
        auto_role, turn_model = "", chat_model(config, requested_model, said, has_new_picture(messages))
    turn_model = request_router.model_or(route, turn_model, requested_model, config["model"])
    use_requested_model(config, turn_model, any_installed, by_hand=not auto_role and turn_model == requested_model)
    online_choice.give_the_trust(config, messages, requested_model, client)
    attachments.turn_runs_on(config["model"])
    config = memory_control.turn_config(person_memory.turn_config(content_rules.turn_config(config), messages), messages)
    may_change, own_messages = not person_memory.passes_on_words(config), who_typed.only_typed(messages)
    typed_now = who_typed.split(last_user) if last_user is not None else who_typed.Split("")
    own, is_beside_a_quote = typed_now.typed if may_change else said, may_change and bool(typed_now.quotes)
    log.info("this turn runs on %s%s", config["model"], f" (Arty Auto: {auto_role})" if auto_role else "")
    routed = request_router.report(route, config, messages)
    if on_model:
        on_model({**auto_choice.picked(config, auto_role), **routed})
    on_routed_model = turn_model != (MODEL_ID if auto_role else requested_model)
    remote_turn = content_rules.is_remote(config["model"])
    only_chats = model_levels.is_chat_only(config["model"])
    if only_chats:
        config = {**config, "auto_memory": False}
        model_levels.tell_about_chat_only(config["model"])
    if last_user is not None:
        desktop_look.user_active()
        config = check_in_turn.with_note(config, said, messages, system_text_of(messages), remote_turn)
        config = live_camera.with_note(config, remote_turn)
        earlier = earlier_words([m for m in messages if m is not last_user])
        asked = unanswered_user_words(messages, client)
        kinds = content_rules.safety_checks(config, config["model"])
        if declined := crisis_look.checked(asked, config.get("crisis_help"), kinds, earlier) \
                or screen_review.declined(config, config["model"], asked, earlier) \
                or pointed_text.declined(config, asked, earlier, messages, kinds):
            return declined_turn(config, declined, said, messages)
        if messages[-1].get("role") == "user" and (noted := own_notes_reply(config, own, messages, client)) is not None:
            return noted
        if messages[-1].get("role") == "user" and (watching := live_camera.watch_reply(own)) is not None:
            archive_turn(config, said, watching, [live_camera.TOOL])
            return watching, [live_camera.TOOL], {}, None
        if (unseen_now := answer_without_a_look(config, own, messages, remote_turn)) is not None:
            archive_turn(config, said, unseen_now, [live_camera.TOOL])
            return unseen_now, [live_camera.TOOL], {}, None
        if remote_turn and messages[-1].get("role") == "user" and (stopped := coach_stopped(config, own, messages, client)) is not None:
            return stopped
        if messages[-1].get("role") == "user" and (told := coach_stopped_beside(config, own, messages, client)) is not None:
            coach_notes.append(told)
        if not turn_fixes.is_fixed_turn() and (again := spoken_answer.follow_up(
                own, messages, may_send=not turn_limits.answers_only() and not turn_limits.is_private() and is_the_owner_talking(config))):
            log.info("a follow-up on the last spoken answer was answered from it, with no model call")
            if not spoken_answer.repeats_private_words():
                archive_turn(config, said, again, [spoken_answer.TOOL])
            if only_chats:
                chat_only.repeated_by_code(again, spoken_answer.repeated_line())
            return again, [spoken_answer.TOOL], {}, None
        if remote_turn and needs_owner_data(said, client):
            log.info("a remote model was asked for something that needs the owner's own things")
            return local_model_needed(), [], {}, None
        if online_choice.must_stay_home(config, messages, requested_model):
            return online_choice.kept_home_reply(config), [], {}, None
        if messages[-1].get("role") == "user" and (stale := date_gap.turn_stale_go_ahead(local_zone(config))) is not None:
            log.info("a go-ahead came after the day it was for; asked about rescheduling instead")
            archive_turn(config, said, stale, [date_gap.STALE_TOOL])
            return stale, [date_gap.STALE_TOOL], {}, None
        if messages[-1].get("role") == "user" and (meant := day_meant.turn_answer(local_zone(config))) is not None:
            log.info("a question about the day an earlier message meant was answered from when it was sent")
            archive_turn(config, said, meant, [day_meant.TOOL])
            return meant, [day_meant.TOOL], {}, None
        if messages[-1].get("role") == "user" and (picked := timetable_task.turn_reply(messages, said, config["model"])) is not None:
            log.info("a timetable task was answered from the tables the user gave")
            archive_turn(config, said, picked, [timetable_task.TOOL])
            return picked, [timetable_task.TOOL], {}, None
    may_act = not turn_limits.answers_only()
    checking = config if may_act else {**config, fact_question.SETTING: False}
    facts = fact_check.for_turn(checking, said, messages, lambda text: user_words(text, client),
                                spoken=fact_check.is_spoken_turn(client, system_text_of(messages)))
    may_answer_by_code = (may_act and last_user is not None and not remote_turn and client != later_queue.LATER_CLIENT
                          and not turn_fixes.is_fixed_turn())
    if may_answer_by_code:
        turns_taken.code_may_change()
        shared = person_memory.is_shared(config)
        keeps_memory = not shared and may_change
        memory_facts.current_changes().may_ask = not shared and not turn_limits.is_private()
        if keeps_memory and not turn_limits.is_private() and messages[-1].get("role") == "user":
            owner_corrections.note(own, memory_questions.last_reply(messages), config["model"])
    if may_answer_by_code and may_change and not coach_chat.answers_its_question(own, messages) \
            and (change := change_to_the_last_reminder(own_messages, only_if_all_that_was_said=True)):
        archive_turn(config, said, change.reply, [change.tool])
        return change.reply, [change.tool], {}, None
    if may_answer_by_code and may_change and REMIND_REQUEST.search(own) and writing_voice.is_request(own):
        archive_turn(config, writing_voice.KEPT_WITH_A_REMINDER, writing_voice.A_REMINDER_TOO, [writing_voice.TOOL])
        return writing_voice.A_REMINDER_TOO, [writing_voice.TOOL], {}, None
    if may_answer_by_code and not asks_for_more_than_a_reminder(own):
        if keeps_memory and not turn_limits.is_private() and not crisis.keep_it_gentle(messages) \
                and (settled := memory_questions.answer_reply(own, messages)) is not None:
            archive_turn(config, said, settled, [memory_questions.TOOL])
            return settled, [memory_questions.TOOL], {}, None
        if (voiced := writing_voice.reply_to(said if writing_voice.is_request(own) else own, messages, config, lambda: given_writing.in_files(last_user),
                                             lambda: given_writing.in_sent_mail(archive_records(config)),
                                             app_actions.forget_written)) is not None:
            archive_turn(config, voiced.kept_request, writing_voice.KEPT_REPLY, [writing_voice.TOOL])
            return voiced.text, [writing_voice.TOOL], {}, None
        if keeps_memory and (digest := digest_chat.reply_to(own, messages, config)) is not None:
            archive_turn(config, said, digest.kept or digest.text, [digest.tool])
            return digest.text, [digest.tool], {}, None
        if keeps_memory and (check_in := check_in_chat.reply_to(own, messages, config)) is not None:
            archive_turn(config, said, check_in.kept or check_in.text, [check_in.tool])
            return check_in.text, [check_in.tool], {}, None
        if keeps_memory and not client_tools and (from_pc := pc_job_chat.reply_to(messages, config)) is not None:
            archive_turn(config, said, from_pc, [pc_job_chat.TOOL])
            return from_pc, [pc_job_chat.TOOL], {}, None
        if keeps_memory and not client_tools and (passed := arty_code_jobs.reply_to(messages, config)) is not None:
            archive_turn(config, said, passed, [arty_code_jobs.TOOL])
            return passed, [arty_code_jobs.TOOL], {}, None
        if keeps_memory and not coach_notes and VOICE_MODE not in system_text_of(messages) and (ruled := coach_chat.reply_to(
                own, messages, lambda: chat_prefix(config, messages, client, client_tools, skip_groups))) is not None:
            archive_turn(config, said, ruled, [coach_chat.TOOL])
            return ruled, [coach_chat.TOOL], {}, None
        if keeps_memory and not turn_limits.is_private() and (settled := skill_reply(own, messages)) is not None:
            archive_turn(config, said, *settled)
            return *settled, {}, None
        if may_change and not crisis.is_heavy(said) and (quizzing := personal.quiz_turn(
                own, lambda q, e, g: judge_answer(config, q, e, g), client, asks_for_something_else(own))):
            archive_turn(config, said, quizzing, ["quiz"])
            return quizzing, ["quiz"], {}, None
        if may_change and (not client_tools or turn_limits.current().shows_pictures) and (picture := picture_making.reply_to(own, messages, config, pc_turn.current_turn_key())) is not None:
            reply, report = picture
            archive_turn(config, said, reply, [picture_making.TOOL])
            return reply, [picture_making.TOOL], report, None
        if keeps_memory and (asked_about := chat_search.wanted(said)):
            turns_taken.code_changed()
            reply, tools_used = screened_search(chat_search.reply(config, asked_about), messages, said)
            archive_turn(config, said, reply, tools_used)
            return reply, tools_used, {}, None
        if not shared and TALKED_ABOUT.search(said):
            turns_taken.code_changed()
            get_ready_to_speak_first(on_text)
            quick_first.about_to_use("recall_conversations")
            with busy_voice.tool("recall_conversations"):
                reply = tidy_answer(recap_conversations(config, said))
            if only_chats:
                only_talks.note_answer(needs_the_line=False)
            archive_turn(config, said, reply, ["recall_conversations"])
            return reply, ["recall_conversations"], {}, None
        if may_change and (action := phone_action(own, client)):
            reply = phone.in_a_test(phone.reply(action, client), action)
            archive_turn(config, said, phone.without_action(reply), [f"phone_{action['kind']}"])
            return reply, [f"phone_{action['kind']}"], {}, None
        if told := said_to_them.tell_request(said):
            reply = said_aloud(told, client, system_text_of(messages), config.get("user_name", "").strip())
            archive_turn(config, said, reply, [])
            return reply, [], {}, None
        if may_change and client in phone.PHONE_CLIENTS and (shot := camera_action(own)):
            reply = phone.in_a_test(phone.camera_reply(shot, client), shot)
            archive_turn(config, said, phone.without_action(reply), ["phone_camera"])
            return reply, ["phone_camera"], {}, None
        if asked := quick.unclear_request(said):
            archive_turn(config, said, asked, [])
            return asked, [], {}, None
        asked_at = time.monotonic()
        if not quick.refers_back(own) and (done := quick_action(own, after_a_question=greetings.answers_a_question(messages), may_change=may_change)):
            reply, tool = done
            reply_steps.shortcut_ran(tool, reply, asked_at)
            if question := policy.asked_reason(reply):
                asked_calls.note(question, [app_actions.undo_call()], messages, {})
            archive_turn(config, said, reply, [tool])
            return reply, [tool], {}, None
        if only_chats and needs_the_models_judgement(said, own, may_change):
            only_talks.note_answer(needs_the_line=False)
            reply = chat_only.cant(config["model"])
            archive_turn(config, said, reply, [])
            return reply, [], {}, None
        if email_watch.is_request(said):
            # Code reads the list and the model only sorts and sums up: a failed check is reported, never "nothing".
            turns_taken.code_changed()
            get_ready_to_speak_first(on_text)
            quick_first.about_to_use("workspace__gmail_search")
            connections.hub.refresh()
            with busy_voice.tool("workspace__gmail_search"):
                reply = email_watch.answer(connections.hub.call, complete_without_thinking)
            archive_turn(config, said, reply, ["workspace__gmail_search"])
            return reply, ["workspace__gmail_search"], {}, None
        if email_watch.is_unread_request(said):
            turns_taken.code_changed()
            get_ready_to_speak_first(on_text)
            quick_first.about_to_use("workspace__gmail_search")
            connections.hub.refresh()
            with busy_voice.tool("workspace__gmail_search"):
                reply = email_watch.unread(connections.hub.call)
            archive_turn(config, said, reply, ["workspace__gmail_search"])
            return reply, ["workspace__gmail_search"], {}, None
        if keeps_memory and (reply := memory_control.memory_reply(config, own, messages)) is not None:
            archive_turn(config, said, reply, [MEMORY_CONTROL_TOOL, *turn_sources.note_marked_facts(reply)])
            return reply, [MEMORY_CONTROL_TOOL], {}, None
        if keeps_memory and private_saves.may_keep(own) and memory_control.lasting_to_save(own):
            if (last_role := messages[-1].get("role")) in ("user", "tool"):
                asked_to_keep.append((own, last_role == "user"))
            config = {**config, "auto_memory": False}
        if keeps_memory and (reply := remember_reply(own, who_typed.words_in(typed_now.quotes) if is_beside_a_quote else "")) is not None:
            archive_turn(config, said, reply, ["memory__add_observations"])
            return reply, ["memory__add_observations"], {}, None
        if keeps_memory and (reply := forget_reply(own)) is not None:
            archive_turn(config, said, reply, ["memory__delete_observations", *turn_sources.note_marked_facts(reply)])
            return reply, ["memory__delete_observations"], {}, None
        if keeps_memory and (reply := restore_memory_reply(own)) is not None:
            archive_turn(config, said, reply, ["memory__add_observations"])
            return reply, ["memory__add_observations"], {}, None
        if may_change and (reply := weekly_recap.switch_reply(own)) is not None:
            archive_turn(config, said, reply, ["weekly_recap"])
            return reply, ["weekly_recap"], {}, None
        if may_change and (reply := server_alerts.switch_reply(own, config)) is not None:
            archive_turn(config, said, reply, ["server_alerts"])
            return reply, ["server_alerts"], {}, None
        if may_change and not shared and (reply := model_check_up.asked_reply(own, config)) is not None:
            archive_turn(config, said, reply, ["model_check_up"])
            return reply, ["model_check_up"], {}, None
        if may_change and (reply := desktop_look.permission_reply(own, config.get("desktop_look"))) is not None:
            archive_turn(config, said, reply, ["self_start"])
            return reply, ["self_start"], {}, None
        if may_change and desktop_look.is_request(own):
            # The model wrote how-to guides for this instead of doing it: code does it, the model only chooses.
            connections.hub.refresh()
            reply = desktop_look.customise(connections.hub.call, complete_text, desktop_look.persona_of(config.get("desktop_look")))
            archive_turn(config, said, reply, ["workspace__run_command"])
            return reply, ["workspace__run_command"], {}, None
        if may_change and style.is_learn_request(own):
            reply = style.refresh(gather_writing, complete_text)
            archive_turn(config, said, reply, ["learn_style"])
            return reply, ["learn_style"], {}, None
        turns_taken.code_changed()
        if not on_routed_model and style.is_new_draft(said) and \
                (reply := draft_from_the_request(config, said, messages)) is not None:
            if only_chats:
                chat_only.written_by_the_model(said, reply)
            archive_turn(config, said, voice_check.without_note(reply), [DRAFT_TOOL])
            return reply, [DRAFT_TOOL], {}, None
        if not on_routed_model and not research.is_request(said) and facts.researches:
            # Recent facts, "best ...", "how do I make ...": read the top pages (no browser) and answer with sources.
            get_ready_to_speak_first(on_text)
            quick_first.about_to_use(quick_first.SEARCH_TOOL)
            connections.hub.refresh()
            answer, used = researched_answer(said, quick=True, noting=facts.noting)
            if not facts.gave_up_researching(answer):
                answer = facts.checked(tidy_answer(answer), used)
                if only_chats:
                    chat_only.written_by_the_model(said, answer)
                archive_turn(config, said, answer, used)
                return answer, used, {}, None
        if research.is_request(said):
            # "Use your desktop to find out ...": fixed steps (search, read pages, note, write), see research.py.
            get_ready_to_speak_first(on_text)
            quick_first.about_to_use(quick_first.SEARCH_TOOL)
            connections.hub.refresh()
            answer, used = researched_answer(said, quick=False)
            answer = tidy_answer(answer)
            archive_turn(config, said, answer, used)
            return answer, used, {}, None
    if may_act and not turn_limits.is_private() and not turn_limits.test_mark() and last_user is not None and not models.is_remote(config["model"]) \
            and not turn_fixes.is_fixed_turn() and not crisis.keep_it_gentle(messages) and (offered := later_offer(config, said, messages, client)):
        return offered
    turns_taken.code_changed()
    typed, typed_words = typed_texts(messages), online_typed.in_each_message(messages)
    chat_tables = timetable_task.chat_tables(said, messages)
    sent = messages
    messages, attached = expand_attachments(messages, look_keep_alive(config, on_routed_model))
    if attached and last_user is not None and (declined := pointed_text.declined(
            config, unanswered_user_words(sent, client), earlier, messages, content_rules.safety_checks(config, config["model"]), sent)):
        return declined_turn(config, declined, said, messages)
    conversation = to_engine_messages([m for m in messages if m.get("role") != "system"])
    answered_steps = sending_words.steps_answered(sent, conversation, client_tools)
    names_an_action = unseen.ends_the_turn(said) and bool(sending_words.kinds_named(said))
    may_send = names_an_action and is_the_owner_talking(config) and not turn_fixes.is_fixed_turn()
    steps = answered_steps if may_send else frozenset()
    if names_an_action:
        client_tools = [tool for tool in client_tools or [] if tool["function"]["name"] in steps] or None
    if unseen.ends_the_turn(said) and not steps and not crisis.keep_it_gentle(messages):
        reply = unseen.NOTHING_DONE
        if unseen.is_for_a_place_of_help(said):
            reply = with_crisis_help(reply, crisis_words.DESPAIR, messages[-1:], [])
        archive_turn(config, said, f"{unseen.told()}\n\n{reply}", [])
        return reply, [], {}, None
    words = yes_covers.words_of_the_turn(sent, may_change, attachments.recorded_words)
    is_beside_a_quote = words[who_typed.HOLDS_A_QUOTE]
    client_system = system_text_of(messages)
    # With an attachment in the chat, the conversion tool is always on offer, however few tools the model gets.
    state = {"messages": conversation, "context": policy.starting_context(attached), "groups": ["files"] if attached else [],
             "typed": typed, "typed_words": typed_words, **words}
    # A "remind me" answer may be replaced whole by ensure_reminder, so it isn't sent early.
    users = [m for m in conversation if m.get("role") == "user"]
    may_check_the_voice = may_act and not remote_turn and client != later_queue.LATER_CLIENT and voice_check.is_for_someone(said)
    voice_checker = owner_voice_checker(config, typed, messages) if may_check_the_voice else None
    sends_early = on_text and not confidence_check.is_on() and not chat_tables
    draft = drafts.Draft(on_text, tidy_answer, OFFER_SENTENCE.search) \
        if sends_early and not (users and REMIND_REQUEST.search(beside_files.own_words(users[-1]))) else None
    if draft and voice_checker is not None:
        draft.hold_back()
    connections.hub.refresh()
    # Only for a new message: not when an app sends its tools' results back to finish the same turn.
    new_message = bool(conversation) and conversation[-1].get("role") == "user"
    may_be_overheard = new_message and last_user is not None and VOICE_MODE in client_system and crisis_words.level(said) != crisis_words.DESPAIR
    if may_be_overheard and not addressed_to_arty(config, said, conversation):
        log.info("voice heard something not meant for Arty; not answering or saving it")
        return NOT_FOR_ME, [], {}, None
    asked_now = new_message and last_user is not None
    if asked_now:
        get_ready_to_speak_first(on_text, draft)
    looked_up = LookedUp(*look_up_first(config, said)) if may_act and asked_now else NO_LOOKUP
    if asked_now:
        looked_up = facts.with_search(looked_up)
    converted = convert_attachment(said, message_text(users[-1])) if may_act and attached and users and asked_now else None
    if looked_up[2]:
        archive_turn(config, said, looked_up[2], [])
        return looked_up[2], [], {}, None
    if len(looked_up[0]) == 1 and not facts.searched and "[couldn't be checked" not in looked_up[1] and not DO_REQUEST.search(said) \
            and not ACTION_REQUEST.search(said) and security_reference.TOOL not in looked_up.used:
        result = looked_up[1].rsplit("]\n", 1)[-1].strip()  # the one result, without the notes' heading and "[tool]" label
        if EMPTY_RESULT.search(result) and len(result) < 200:
            archive_turn(config, said, result, looked_up[0])
            return result, looked_up[0], {}, None
    if converted:
        done = ["convert_file"] if converted.startswith("Converted") else []
        notes = (looked_up.notes or "\n\nAlready done for this message:") + f"\n\n[convert_file]\n{converted}"
        looked_up = looked_up._replace(used=[*looked_up.used, *done], notes=notes, blocked=None)
        state["lookups_stay_home"] = True
    config = thinking_choice.with_user_choice(config)
    is_not_the_owners_yes = turn_fixes.is_fixed_turn() or person_memory.passes_on_words(config)
    chat_approved = None if is_not_the_owners_yes else policy.approved_reason(own_messages, message_text, bool(answered_steps))
    uses_skills = asked_now and may_act and not remote_turn and not only_chats and may_use_skills(config, client)
    known = known_skill(config, said, state, bool(attached)) if uses_skills else skill_use.Found()
    coached = coach.heard(config, said, messages, client_system, is_long_form_ask(said, style.is_writing_request(said))) \
        if asked_now and client != later_queue.LATER_CLIENT and not turn_fixes.is_fixed_turn() else coach.NOBODY
    care = CareCheck(config, said, messages, [user_words(beside_files.own_words(m), client) for m in messages if m.get("role") == "user"][:-1], noted=unread_time.of_this_turn.get())
    outcome = run_agent(config, state, run=AgentRun(chat_approved=chat_approved, skill=known.suggestion, allowed_tools=steps if names_an_action else None,
                                                    client=client, client_system=client_system, client_tools=client_tools,
                                                    skip_groups=skip_groups, draft=draft, looked_up=looked_up,
                                                    client_texts=hidden_notes.known_to_the_client(messages, client_tools),
                                                    screen_stopped=screen_stopped, keeps_off_the_web=facts.keeps_off_the_web,
                                                    crosses_the_line=lambda calls: content_screen.calls_cross_the_line(
                                                        "", calls, earlier_words(messages), said),
                                                    keeps_tools_after_lookups=facts.keeps_tools,
                                                    keeps_search_after_lookups=facts.keeps_search,
                                                    tag_cues=reply_tags.current(), may_be_reworded=voice_checker is not None,
                                                    hint=lambda prefix: coach.hint(coached, lambda: is_a_fine_time(care, prefix))))
    if outcome["status"] == SCREEN_STOPPED:
        return stopped_chat_reply(config, conversation, client, outcome)
    if crisis_look.current().needs_only_the_help():
        return only_the_help(config, said, messages, outcome)
    if outcome.get(STOPPED_BY_THE_USER):
        return stopped_reply(draft, outcome, outcome["answer"])
    if outcome["status"] == "client_tools":
        if content_screen.calls_cross_the_line(outcome["content"], outcome["calls"], earlier_words(messages), said):
            log.info("held back tool calls that broke the minors rule")
            return content_screen.MINORS_REPLY, outcome["tools_used"] + ["safety_minors"], outcome["raw"], None
        content = finished_answer(draft, outcome["content"]) if draft else outcome["content"]
        return content, outcome["tools_used"], outcome["raw"], outcome["calls"]
    if outcome["status"] == "waiting":  # can't happen in chat mode, but never lose the turn
        outcome = {"answer": outcome["waiting"]["message"], "tools_used": outcome["tools_used"], "raw": outcome["raw"]}
    voice_note = state.get(voice_check.NOTE_KEY, "")
    if outcome.get("asks_approval"):
        outcome["answer"] = "\n\n".join(part for part in (voice_note, outcome["answer"]) if part)
        return approval_reply(config, conversation, client, draft, outcome)
    if phone.CARD_KEY in outcome:
        return phone_card_reply(config, conversation, client, draft, outcome)
    answer = tidy_answer(trim_offers(outcome["answer"]))
    fallback = answer if outcome.get(SAID_BY_CODE) else ""
    tag_cues = reply_tags.current()
    move = tag_cues.move if tag_cues else turn_moves.NO_PLAN
    is_told_by_cues = bool(outcome.get(TOLD_BY_CUES)) and not answer
    if not answer and not is_told_by_cues:
        log.warning("reply was empty after tidying; the model wrote: %r",
                    turn_limits.for_the_log((outcome["answer"] or "")[:300]))
        answer = fallback = turn_moves.HERE if tag_cues and tag_cues.has_dropped_a_cue and not outcome["tools_used"] else empty_reply(conversation)
    turns_taken.code_may_change()
    reminded = ensure_reminder(who_typed.only_typed(sent, attachments.recorded_words) if may_change else conversation, outcome["tools_used"], answer, may_set=may_act and not is_not_the_owners_yes,
                               not_set=NOT_SET_WITHOUT_TOOLS if not may_act else
                               NOT_SET_FROM_OTHERS if person_memory.passes_on_words(config) else NOT_SET_AFTER_A_FIX)
    if reminded != answer and re.search(r"Reminder (?:set|changed): ", reminded.removeprefix(answer)):
        outcome["tools_used"].append("schedule_task")  # set here from the user's words
        turns_taken.code_changed("schedule_task")
    turns_taken.code_changed()
    answer = reminded
    answer = HASHTAG_LINE.sub("", answer)  # hashtags belong in drafted posts, not in answers
    answer = timetable_task.checked_model_reply(answer, messages, chat_tables, config["model"])
    client_used, client_failed = client_tool_runs(conversation)
    honest = answer
    if answer != fallback:
        honest = answer if only_chats else be_honest(answer, client_used + outcome["tools_used"], client_failed + state.get("context", {}).get("failed", []),
                           draft.everything() if draft and not early_text_replaced else "", said if last_user is not None else "",
                           config["model"], config.get("keep_alive"), state.get("prefix"), outcome.get("sandbox_line", ""),
                           **move.for_the_claim_check())
        evidence = confidence_check.turn_evidence(state["messages"], looked_up.notes) if confidence_check.is_on() else ""
        checked = honest if unknowable.HELD_TOOL in outcome["tools_used"] else confidence_check.checked_answer(
            honest, said if last_user is not None else "", evidence, config["model"], config.get("keep_alive"),
            state.get("prefix"), confidence_check.earlier_exchange(messages))
        if checked != honest:
            outcome["tools_used"].append(confidence_check.HELD_TOOL)
            honest = checked
        elif new_message:
            honest = facts.checked(honest, outcome["tools_used"], state["messages"], looked_up.notes,
                                   draft.everything() if draft and not early_text_replaced else "", state.get("prefix"))
    claimed_nothing_false = honest == answer
    if ANSWER_IF_STOPPED in outcome:
        try:
            if answer != fallback and not crisis.is_a_gentle_turn() and not voice_check.has_written_with_a_tool(outcome["tools_used"], voice_check.definitions_in(state.get("prefix"))):
                seen = [*voice_check.shown_in_the_chat(state["messages"]), looked_up.notes, state.get(voice_check.RECALLED_KEY, "")]
                honest, voice_note = voice_checker.in_this_turn(state.get("prefix"), seen).reply(honest)
            close_the_turn_to_stops(pc_turn.current_turn_key())
        except turn_trace.StoppedByTheUser:
            return stopped_reply(draft, outcome, outcome[ANSWER_IF_STOPPED])
    took_back_early_text = early_text_replaced and honest != answer
    answer = finished_answer(draft, honest) if draft and not took_back_early_text else quick_first.in_front(honest)
    # Small models sometimes describe the conversion but drop the link; never lose a file the user asked for.
    conversions = [message_text(m) for m in conversation if m.get("role") == "tool" and m.get("tool_name") in SENDS_FILES]
    for result in conversions + ([converted] if converted else []):
        for link in DOWNLOAD_LINK.finditer(result):
            if link.group(1) not in answer:
                answer += f"\n\n{link.group(0)}"
    if honest != fallback:
        answer = security_reference.with_sources(answer, looked_up.notes, facts.spoken)
    answer = f"{answer}\n\n{voice_note}" if voice_note else answer
    user_messages = [m for m in conversation if m.get("role") == "user"]
    user_text = user_words(beside_files.to_keep(user_messages[-1]), client) if user_messages else ""
    screened_context = earlier_words(content_screen.system_messages(messages) + conversation)
    if declined_answer := content_screen.declined_final_reply(answer, screened_context, user_text):
        log.info("held back a reply that broke the minors rule")
        answer = declined_answer
        outcome["tools_used"].append("safety_minors")
        reply_steps.reply_was_replaced()
    if is_overheard(quick_first.after_it(answer)):
        log.info("voice heard something not meant for Arty; not saving it")
        return NOT_FOR_ME, outcome["tools_used"], outcome["raw"], None
    is_wordless = is_told_by_cues and not answer.strip()
    kept_answer = tag_cues.in_words() if is_wordless else voice_check.without_note(answer)
    learns = bool(user_text) and not turn_fixes.is_fixed_turn() and not turn_limits.learns_nothing() and not crisis.is_a_gentle_turn()
    came_up_empty = quick_first.after_it(kept_answer) == fallback
    may_check_in = learns and draft and asked_now and client != later_queue.LATER_CLIENT \
        and not (remote_turn or client_tools or is_wordless or declined_answer or came_up_empty or took_back_early_text)
    check_in = ""
    if learns:
        care = care._replace(prefix=state.get("prefix"))
        note_follow_ups(config, said)
        check_in = check_in_question(care, answer, draft) if may_check_in else ""
        note_what_is_new(care, agreed_to_mood_notes if client != later_queue.LATER_CLIENT else None)
    if check_in:
        answer, kept_answer = (f"{text.rstrip()}\n\n{check_in}" for text in (answer, kept_answer))
        outcome["tools_used"].append(follow_ups.TOOL)
    if user_text:
        archive_turn(config, user_text, kept_answer, [*outcome["tools_used"], *turn_sources.imported_in(state["context"])])
        if learns and not crisis_look.current().is_gentle and not is_about_reading_sites(outcome, said):
            keep_what_the_turn_taught(config, state, own, own if is_beside_a_quote else user_text, kept_answer, was_hinted=coached.rule is not None)
    if is_wordless:
        return reply_tags.WORDLESS_TEXT, outcome["tools_used"], outcome["raw"], None
    answer = web_yes.with_the_note(answer, outcome.get(web_yes.NOTE, ""))
    if only_chats and is_the_owner_talking(config) and not crisis.keep_it_gentle(messages) \
            and model_levels.is_first_time(config["model"], model_levels.TOLD_IN_THE_CHAT):
        answer = f"{answer}\n\n{model_levels.CHAT_ONLY_TOLD.format(model=models.display_name(config['model']))}"
    if known.set_aside:
        answer = f"{answer}\n\n{known.set_aside}"
    prefix = state.get("prefix") if is_for_the_main_model(state.get("prefix")) else None
    rule_question = "" if declined_answer or check_in else coach.answered(coached, kept_answer, lambda: is_a_fine_time(care, prefix))
    if rule_question:
        answer = f"{answer}\n\n{rule_question}"
    said_plainly = claimed_nothing_false and not declined_answer and not asked_to_keep and not check_in and not rule_question
    may_offer_a_skill = uses_skills and said_plainly and finished_well(outcome, state) and not crisis.keep_it_gentle(messages)
    if may_offer_a_skill and (question := skill_question(config, said, state, answer)):
        answer = f"{answer}\n\n{question}"
    return answer, outcome["tools_used"], outcome["raw"], None


def stopped_reply(draft, outcome: dict, answer: str) -> tuple:
    return finished_answer(draft, answer) if draft else answer, outcome["tools_used"], outcome["raw"], None


def only_the_help(config: dict, said: str, messages: list, outcome: dict) -> tuple:
    log.info("the second look heard danger, so only the help is sent")
    reply, tools_used = with_crisis_help("", crisis_look.current().level, messages, []), [*outcome["tools_used"], SELF_HARM_TOOL]
    archive_turn(config, said, reply, tools_used)
    return reply, tools_used, outcome["raw"], None


def is_about_reading_sites(outcome: dict, said: str) -> bool:
    return bool(outcome.get(web_yes.NOTE)) or web_yes.says_yes_to_reading(said)


ENDED_EARLY = (TOO_MANY_STEPS_ANSWER, OUT_OF_TIME_ANSWER)


def finished_well(outcome: dict, state: dict) -> bool:
    ran_to_the_end = outcome["status"] == "done" and outcome["answer"] not in ENDED_EARLY
    return ran_to_the_end and not outcome["raw"].get(ENGINE_FAILED_KEY) and not state["context"].get("failed")


def screened_search(reply: str, messages: list, said: str) -> tuple[str, list]:
    declined = content_screen.declined_final_reply(reply, earlier_words(messages), said)
    if declined:
        log.info("held back a chat search that broke the minors rule")
        return declined, content_screen.with_minors_tool([chat_search.TOOL])
    return reply, [chat_search.TOOL]


def may_use_skills(config: dict, client: str) -> bool:
    is_the_owners_own = not person_memory.is_shared(config) and not person_memory.passes_on_words(config)
    return is_the_owners_own and not turn_limits.is_private() and not turn_fixes.is_fixed_turn() and client != later_queue.LATER_CLIENT


def skill_reply(said: str, messages: list) -> tuple[str, list] | None:
    try:
        if (settled := skill_offers.answer_reply(said, messages, skill_use.offered_now)) is not None:
            return settled, [skill_offers.TOOL]
        reply = skill_requests.reply(said, skill_use.offered_now)
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't reach the saved skills: %s", error)
        return None
    return None if reply is None else (reply, [skill_requests.TOOL])


def known_skill(config: dict, said: str, state: dict, has_a_file: bool) -> skill_use.Found:
    try:
        found = skill_use.for_request(said, lambda: skill_use.offered_inputs(config), has_a_file)
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't look for a saved skill: %s", error)
        return skill_use.Found()
    if found.suggestion:
        groups = skill_use.groups_with(found.suggestion.tools, config.get("tool_groups", {}))
        state["groups"] = [*state["groups"], *(group for group in groups if group not in state["groups"])]
    return found


def read_outside_words(config: dict, state: dict) -> bool:
    return bool(turn_sources.outside_names(turn_sources.touched(state["context"]), config.get("approval", {})))


def skill_question(config: dict, said: str, state: dict, answer: str) -> str:
    if turn_limits.test_mark() or memory_facts.current_changes().warnings:
        return ""
    try:
        return skill_offers.offer_after(said, state["messages"], answer, lambda: skill_use.offered_inputs(config), read_outside_words(config, state))
    except (sqlite3.Error, OSError) as error:
        log.warning("couldn't offer to save a skill: %s", error)
        return ""


def keep_what_the_turn_taught(config: dict, state: dict, said: str, user_text: str, answer: str, was_hinted: bool = False):
    if not crisis.is_heavy(said):
        note_revision_offer(said, answer)
    if config.get("auto_memory", True) and not memory_control.is_for_now_only(user_text):
        typed = said if turn_sources.imported_in(state["context"]) or was_hinted else None
        threading.Thread(target=leak_guard.carrying(turn_limits.carrying(extract_memories)), args=(config, user_text, answer),
                         kwargs={"prefix": state.get("prefix"), "typed": typed}, daemon=True).start()


def note_revision_offer(user_text: str, answer: str = ""):
    try:
        revision_plan.after_reply(user_text, reply=answer)
    except OSError as error:
        log.warning("couldn't note the revision plan offer: %s", error)


def is_the_owner_talking(config: dict) -> bool:
    return not person_memory.is_shared(config) and not person_memory.passes_on_words(config)


def follows_up(config: dict) -> bool:
    return bool(config.get("follow_ups", True)) and is_the_owner_talking(config)


class CareCheck(NamedTuple):
    config: dict
    said: str
    messages: list
    earlier: list[str]
    prefix: dict | None = None
    noted: str = ""

    def rules_out_a_bad_time(self, **how) -> bool:
        return not follow_ups.is_a_quiet_time() and bad_time.is_ruled_out(*self, **how)


def is_for_the_main_model(prefix: dict | None) -> bool:
    return bool(prefix) and prefix.get("model") == connections.load_config()["model"]


def chat_prefix(config: dict, messages: list, client: str, client_tools: list | None, skip_groups: tuple) -> dict | None:
    connections.hub.refresh()
    groups = ["files"] if any(map(later_queue.has_attachment, messages)) else []
    run = AgentRun(client=client, client_system=system_text_of(messages), client_tools=client_tools, skip_groups=skip_groups, tag_cues=reply_tags.current())
    try:
        prefix = prompt_before_the_reply(config, to_engine_messages([m for m in messages if m.get("role") != "system"]), groups, run)
    except (urllib.error.URLError, TimeoutError) as error:
        log.warning("couldn't build the prompt for a coaching question: the engine failed: %s", type(error).__name__)
        return None
    return prefix if is_for_the_main_model(prefix) else None


def is_a_fine_time(care: CareCheck, prefix: dict | None) -> bool:
    return is_for_the_main_model(prefix) and care._replace(prefix=prefix).rules_out_a_bad_time(most_chars=bad_time.CHARS_READ_BEFORE_A_HINT)


def note_follow_ups(config: dict, user_text: str, said_at: datetime | None = None, may_add: bool = False):
    if not follows_up(config) or crisis.is_heavy(user_text) or crisis_words.level(user_text):
        return
    try:
        follow_ups.remember_events(user_text, now=said_at, may_add=may_add)
    except OSError as error:
        log.warning("couldn't save a follow-up for later: %s", error)


def note_what_is_new(care: CareCheck, agreed: int | None):
    has_an_event = follows_up(care.config) and follow_ups.says_something_new(care.said)
    has_a_mood = agreed is not None and is_the_owner_talking(care.config) and bool(mood_notes.said_moods(care.said))
    if has_an_event or has_a_mood:
        after_the_answer(note_if_all_is_well, care, datetime.now(), has_an_event, agreed if has_a_mood else None)


def after_the_answer(work, *args):
    threading.Thread(target=engine_guard.run_background, args=(turn_limits.carrying(work), *args), daemon=True).start()


def note_if_all_is_well(care: CareCheck, said_at: datetime, has_an_event: bool, agreed: int | None):
    if not care.rules_out_a_bad_time(seconds=bad_time.SECONDS_AFTER_A_REPLY, notes_moods=agreed is not None):
        return
    if has_an_event:
        note_follow_ups(care.config, care.said, said_at, may_add=True)
    if agreed is not None:
        note_mood(care.said, said_at, agreed)


def owners_words(messages: list, client: str) -> str:
    if turn_limits.is_private() or client == later_queue.LATER_CLIENT or not messages:
        return ""
    is_the_owners = is_the_owner_talking(person_memory.turn_config(connections.load_config(), messages))
    return user_words(last_user_text(messages), client) if is_the_owners else ""


def noted_time(messages: list) -> str:
    return unread_time.note() if messages[-1].get("role") == "user" else unread_time.left_by_an_earlier_step(archive.current_chat.get())


@contextlib.contextmanager
def noted_until_saved(messages: list, client: str):
    said = owners_words(messages, client)
    noted = noted_time(messages) if said else ""
    token = unread_time.of_this_turn.set(noted)
    try:
        yield noted
    finally:
        unread_time.of_this_turn.reset(token)
        if noted:
            help_first.keep_behind_the_help(lambda: settle_the_unread_time(said, noted), is_done_when_late=True)


def settle_the_unread_time(said: str, noted: str) -> None:
    unread_time.settle(noted, bad_time.can_be_read(connections.load_config(), said, noted), archive.current_chat.get())


def mood_notes_settled(messages: list, client: str) -> str | None:
    if turn_limits.answers_only() or client == later_queue.LATER_CLIENT or not messages or messages[-1].get("role") != "user":
        return None
    said = who_typed.split(messages[-1]).typed
    is_in_passing, may_be = mood_notes.is_settled_in_passing(said), mood_notes.may_be_about_them(said)
    if not (is_in_passing or may_be) or not is_the_owner_talking(person_memory.turn_config(connections.load_config(), messages)):
        return None
    if not is_in_passing and bad_time.is_not_about_the_notes(said):
        return None
    try:
        return mood_notes.settled_in_passing(said)
    except OSError as error:
        log.warning("couldn't stop the mood notes: %s", error)
        return NOTES_NOT_CHANGED


def note_mood(user_text: str, said_at: datetime, agreed: int):
    try:
        mood_notes.note(user_text, now=said_at, agreed=agreed)
    except OSError as error:
        log.warning("couldn't keep a mood note: %s", error)


def listen_at_the_door(request: dict, limits: turn_limits.Limits):
    try:
        readable = valid_messages(request.get("messages"))
    except ApiError:
        return
    with turn_limits.for_turn(limits):
        listen_for_a_hard_time(readable, calling_client(request), told_words.is_from_the_owner(request))


def listen_for_a_hard_time(messages: list, client: str, is_from_the_owner: bool = False):
    with going_on_without_ears():
        config = config_of_who_talks(messages, is_from_the_owner)
        messages = passed_on.with_marked_turns_quoted(messages)
        listen_to(config, crisis.newest_words(messages, client), crisis.earlier_words(messages))


def config_of_who_talks(messages: list, is_from_the_owner: bool) -> dict:
    config = person_memory.turn_config({}, passed_on.with_marked_turns_quoted(messages))
    return {**config, person_memory.SHARED_PLACE: False} if is_from_the_owner else config


def listen_to_a_form(segments: list[str], request: dict):
    def words(pace: told_words.Pace | None = None) -> str:
        return user_words(told_words.told(segments, request, lambda text: new_memory_lines(text, request.get("version"), pace)), calling_client(request))

    def fetch_and_listen(pace: told_words.Pace):
        with going_on_without_ears():
            listen_now({}, words(pace), "", pace)

    with going_on_without_ears(), turn_limits.for_turn(turn_limits.Limits(private=turn_limits.asks_for_privacy(request))):
        if told_words.waits_for_the_store(segments):
            told_words.read_in_time(fetch_and_listen)
        else:
            listen_to({}, words())


def new_memory_lines(text, opened_at, pace: told_words.Pace) -> list[str]:
    if not isinstance(text, str):
        return []
    _, saved = memory_text.answer("GET", ["text"], None, memory_hub)
    may_hold_the_new_lines = pace.is_left_behind and saved.get("version") != opened_at
    known = set() if may_hold_the_new_lines else set(str(saved.get("text") or "").splitlines())
    return [line for line in text.splitlines() if line not in known]


@contextlib.contextmanager
def going_on_without_ears():
    try:
        yield
    except Exception as error:
        log.error("couldn't listen for a hard time, so the turn goes on without it: %s", type(error).__name__)


def listen_to(config: dict, asked: str, earlier: str = ""):
    if told_words.is_short(asked):
        listen_now(config, asked, earlier, told_words.Pace())
    else:
        told_words.read_in_time(lambda pace: listen_now(config, asked, earlier, pace))


def listen_now(config: dict, asked: str, earlier: str, pace: told_words.Pace):
    with going_on_without_ears():
        if asked:
            note_a_hard_time(config, asked, earlier, pace)


def note_a_hard_time(config: dict, asked: str, earlier: str = "", pace: told_words.Pace | None = None):
    if not is_the_owner_talking(config):
        return
    is_danger = crisis.is_heavy(asked, earlier) or hard_times.sounds_like_danger(asked)
    is_new = crisis_look.current().is_first_to_start_quiet_days() if is_danger else needs_care_from_openers(asked, pace or told_words.Pace())
    if is_new:
        quiet_days.begin(is_danger)


def start_quiet_days(messages: list, look: crisis_look.Look):
    if is_the_owner_talking(config_of_who_talks(messages, turn_limits.current().from_owner)) and look.is_first_to_start_quiet_days():
        quiet_days.begin(is_danger=True)


def needs_care_from_openers(asked: str, pace: told_words.Pace) -> bool:
    try:
        return openers.is_on() and needs_care_anywhere(asked, pace)
    except OSError as error:
        log.warning("couldn't see whether openers are on: %s", error)
        return needs_care_anywhere(asked, pace)


def needs_care_anywhere(asked: str, pace: told_words.Pace) -> bool:
    pieces = told_words.pieces(asked)
    return any(map(quick_first.NEEDS_CARE.search, pace.through(pieces))) \
        or any(hard_times.sounds_like_danger(piece) or may_need_care([piece]) for piece in pace.through(pieces))


def is_a_heavy_time(care: CareCheck) -> bool:
    return crisis.keep_it_gentle(care.messages) or crisis.keep_it_gentle(config=care.config)


def check_in_question(care: CareCheck, answer: str, draft: drafts.Draft) -> str:
    if not follows_up(care.config) or not follow_ups.is_a_fitting_moment(care.said, answer) or is_a_heavy_time(care):
        return ""
    try:
        if not follow_ups.begin_todays_try():
            return ""
        draft.show_the_rest(answer)
        return follow_ups.take_question() if care.rules_out_a_bad_time() else ""
    except OSError as error:
        log.warning("couldn't read the follow-ups: %s", error)
        return ""


def local_model_needed() -> str:
    return LOCAL_MODEL_NEEDED.format(home=models.own_model_label(connections.load_config()))


def own_notes_reply(config: dict, said: str, messages: list, client: str) -> tuple | None:
    if turn_limits.answers_only() or client == later_queue.LATER_CLIENT or not is_the_owner_talking(config):
        return None
    reply_before = memory_questions.last_reply(messages)
    try:
        if content_rules.is_remote(config["model"]) and opener_chat.asks_what_it_was(said):
            return local_model_needed(), [], {}, None
        if (told := opener_chat.reply(said, reply_before)) is not None:
            archive_turn(config, said, told, [opener_chat.TOOL])
            return told, [opener_chat.TOOL], {}, None
        if (stopped := follow_ups.stop_asking_reply(said, reply_before)) is not None:
            archive_turn(config, said, stopped, [follow_ups.TOOL])
            return stopped, [follow_ups.TOOL], {}, None
        if content_rules.is_remote(config["model"]) and mood_notes.shows_or_starts_them(said, reply_before):
            return local_model_needed(), [], {}, None
        if (told := mood_notes.reply(said, reply_before)) is None:
            return None
    except OSError as error:
        log.warning("couldn't change or read the owner's own notes: %s", error)
        return NOTES_NOT_CHANGED, [], {}, None
    archive_turn(config, said, mood_notes.SHOWN if mood_notes.asks_how_it_was(said, reply_before) else told, [mood_notes.TOOL])
    return told, [mood_notes.TOOL], {}, None


def may_stop_the_coach(config: dict, messages: list, client: str) -> bool:
    is_left_out = turn_limits.answers_only() or client == later_queue.LATER_CLIENT or turn_fixes.is_fixed_turn() or VOICE_MODE in system_text_of(messages)
    return not is_left_out and is_the_owner_talking(config)


def coach_stopped(config: dict, said: str, messages: list, client: str) -> tuple | None:
    if not may_stop_the_coach(config, messages, client) or (told := coach_chat.stop_reply_away_from_home(said, messages)) is None:
        return None
    archive_turn(config, said, told, [coach_chat.TOOL])
    return told, [coach_chat.TOOL], {}, None


def coach_stopped_beside(config: dict, said: str, messages: list, client: str) -> str | None:
    if not may_stop_the_coach(config, messages, client):
        return None
    if content_rules.is_remote(config["model"]):
        return coach_chat.stop_reply_away_from_home(said, messages, coach_chat.stop_beside_the_answer)
    return coach_chat.stop_beside_the_answer(said, messages)


def stopped_chat_reply(config, conversation, client, outcome):
    tools_used = content_screen.with_minors_tool(outcome["tools_used"])
    user_messages = [m for m in conversation if m.get("role") == "user"]
    if user_messages and (user_text := user_words(beside_files.to_keep(user_messages[-1]), client)):
        archive_turn(config, user_text, content_screen.MINORS_REPLY, tools_used)
    return content_screen.MINORS_REPLY, tools_used, outcome["raw"], None


def approval_reply(config, conversation, client, draft, outcome):
    answer = finished_answer(draft, outcome["answer"]) if draft else outcome["answer"]
    user_messages = [m for m in conversation if m.get("role") == "user"]
    user_text = user_words(beside_files.to_keep(user_messages[-1]), client) if user_messages else ""
    if user_text:
        archive_turn(config, user_text, voice_check.without_note(answer), outcome["tools_used"])
    return answer, outcome["tools_used"], outcome["raw"], None


def phone_card_reply(config, conversation, client, draft, outcome):
    answer, tools_used, raw, _ = approval_reply(config, conversation, client, draft, outcome)
    return f"{answer}\n\n{phone.screen_action(outcome[phone.CARD_KEY])}", [*tools_used, phone.SCREEN_ACTION_TOOL], raw, None


# ---------- HTTP API ----------


class ChatJobs:
    """Chat turns run in the background for clients behind Cloudflare, which cuts off any request
    that waits over 100 seconds: POST starts a turn and returns an id, GET polls it.
    Kept in memory only (a brain restart forgets unfinished jobs) and pruned after an hour.
    While it runs, "partial" holds the answer's first sentences; the final answer starts with them unless a false claim
    among them was taken back, which the apps allow as they show the answer in place of "partial"."""
    KEEP_SECONDS = 3600

    class Busy(Exception):
        pass

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.pruned: dict[str, None] = {}
        self.polled: dict[str, float] = {}
        self.by_turn: dict[str, str] = {}
        self.voices: dict[str, busy_voice.Voice] = {}
        self.timelines: dict[str, reply_steps.Timeline] = {}
        self.lock = threading.Lock()

    def prune(self, now: float):
        for old in [k for k, j in self.jobs.items() if now - j["created"] > self.KEEP_SECONDS]:
            del self.jobs[old]
            self.polled.pop(old, None)
            self.timelines.pop(old, None)
            self.by_turn = {turn: job for turn, job in self.by_turn.items() if job != old}
            self.pruned[old] = None
        while len(self.pruned) > PRUNED_JOBS_KEPT:
            del self.pruned[next(iter(self.pruned))]

    def running(self) -> int:
        return sum(1 for job in self.jobs.values() if job["status"] == "running")

    @crisis_own_help.for_request()
    def start(self, messages, model, client="", names_a_model=False, caller=None, turn_key="", fingerprint="", thinking=None,
              confidence=None, request_id="", spoken=False, limits=turn_limits.UNLIMITED, opening=None, voice=None,
              shows_steps=False, pick_up=None) -> str:
        job_id = uuid.uuid4().hex
        with self.lock:
            now = time.time()
            self.prune(now)
            record, resumed = turn_records.records.claim(turn_key, fingerprint=fingerprint, request_id=request_id,
                                                         asked=asked_with(turn_key, caller or NO_CALLER, messages, fingerprint, client, limits))
            if resumed and (earlier := self.live_job_for(turn_key)):
                return earlier
            if not resumed:
                record.help_text = help_if_it_fails(messages, client)
            if not resumed and not record.help_text and self.running() >= MAX_RUNNING_CHAT_JOBS:
                turn_records.records.fail(record)
                raise ChatJobs.Busy()
            if shows_steps and not resumed:
                record.keep_steps(timeline_for(messages, limits, opens_its_steps(messages, client, caller or NO_CALLER, turn_key, limits)))
            if shows_steps and record.timeline is not None:
                self.timelines[job_id] = record.timeline
            self.jobs[job_id] = {"status": "running", "created": now, "request_id": record.trace.request_id}
            self.polled[job_id] = now
            if voice is not None and not resumed:
                self.voices[job_id] = voice
            if turn_key:
                self.by_turn[turn_key] = job_id
        if resumed:
            threading.Thread(target=self._follow, args=(job_id, record, messages, limits), daemon=True).start()
            return job_id
        record.conversation, record.test = held_owner(messages, client, caller or NO_CALLER), limits.test
        record.pick_up = pick_up
        record.completion_id, record.completed_at = f"chatcmpl-{uuid.uuid4().hex}", int(now)
        chat = (caller or NO_CALLER).chat
        archive.begin_chat(chat)
        try:
            threading.Thread(target=crisis_own_help.carrying(self._run), args=(job_id, messages, model, client, names_a_model, caller, record, thinking,
                                                      confidence, spoken, limits, opening),
                             daemon=True).start()
        except BaseException:
            archive.end_chat(chat)
            raise
        return job_id

    def request_id_of(self, job_id: str) -> str:
        with self.lock:
            return str((self.jobs.get(job_id) or {}).get("request_id") or "")

    def live_job_for(self, turn_key: str) -> str | None:
        job_id = self.by_turn.get(turn_key)
        if job_id in self.jobs and self.jobs[job_id]["status"] != "failed":
            return job_id
        return None

    def _run(self, job_id, messages, model, client, names_a_model=False, caller=None, record=None, thinking=None,
             confidence=None, spoken=False, limits=turn_limits.UNLIMITED, opening=None):
        try:
            with turn_limits.for_turn(limits), self._listed_while_running(messages, limits, record) as shown, \
                    quick_first.for_turn(opening):
                self._answer_job(job_id, messages, model, client, names_a_model, caller, record, thinking, confidence, spoken)
                shown.outcome = self._helper_outcome(job_id)
        finally:
            archive.end_chat((caller or NO_CALLER).chat)

    def _listed_while_running(self, messages, limits, record):
        return helper_jobs.running_chat(messages, limits.private, lambda: record is not None and record.stopped)

    def _helper_outcome(self, job_id):
        with self.lock:
            is_done = (self.jobs.get(job_id) or {}).get("status") == "done"
        return helper_jobs.DONE if is_done else helper_jobs.FAILED

    def _answer_job(self, job_id, messages, model, client, names_a_model, caller, record, thinking, confidence, spoken=False):
        record = record or turn_records.records.claim("")[0]
        with turn_trace.tracing(record.trace):
            record.trace.mark(turn_trace.STARTED)
            self._answer_traced_job(job_id, messages, model, client, names_a_model, caller, record, thinking, confidence,
                                    spoken)
        record.trace.mark(turn_trace.SLOT_RELEASED)

    def _answer_traced_job(self, job_id, messages, model, client, names_a_model, caller, record, thinking, confidence,
                           spoken=False):
        chosen = {}
        talk = spoken_turn(record, messages) if spoken else None
        with turn_records.records.running(record):
            try:
                with main_calls.answering_while(lambda: self.is_still_wanted(job_id, record)), \
                        result_cards.collecting(self.card_adder(job_id, record) if spoken else None), \
                        busy_voice.for_turn(self.voices.get(job_id)), reply_steps.recording(record.timeline), \
                        spoken_answer.speaking(talk):
                    messages = result_cards.with_client_results_shown(messages)
                    add_partial = busy_voice.hearing(lambda text: self._add_partial(job_id, record, text, talk))
                    answer, tools_used, raw, _ = run_turn(messages, model, on_text=add_partial,
                                                          client=client, on_model=lambda pick: self._set_model(job_id, chosen, pick),
                                                          early_text_replaced=True, names_a_model=names_a_model, caller=caller,
                                                          turn_key=record.key, thinking=thinking, confidence=confidence)
                report = auto_choice.turn_report(chosen, raw, tools_used)
                if talk:
                    talk.finish(answer, tools_used)
                outcome = {"status": "done", "answer": answer, "tools_used": tools_used, "arty": report,
                           **spoken_fields(record)}
                turn_records.records.finish(record, answer, tools_used, [], "stop", {}, report, record.completion_id,
                                            record.completed_at, replayable=pc_lease.INCOMPLETE_TOOL not in (tools_used or []))
                undo_unheard_question(record)
            except Exception:
                log.exception("chat job %s failed", job_id)
                outcome = {"status": "failed", "error": GENERIC_ERROR}
                if record.help_text:
                    outcome = {"status": "done", "answer": record.help_text, "tools_used": [SELF_HARM_TOOL], "arty": {}}
        self._settle(job_id, stopped_job_outcome(record) if record.stopped else outcome)

    def _follow(self, job_id, record, messages, limits):
        with self._listed_while_running(messages, limits, record) as shown:
            self._wait_for_the_turn(job_id, record)
            shown.outcome = self._helper_outcome(job_id)

    def _wait_for_the_turn(self, job_id, record):
        finished = record.wait_until_finished_or_stopped(turn_records.REPLAY_WAIT_SECONDS)
        if record.stopped:
            outcome = stopped_job_outcome(record)
        elif finished and record.state == turn_records.DONE:
            outcome = {"status": "done", "answer": record.answer, "tools_used": record.tools_used, "arty": record.report,
                       **spoken_fields(record)}
        else:
            outcome = {"status": "failed", "error": GENERIC_ERROR}
        self._settle(job_id, outcome)

    def _settle(self, job_id, outcome):
        with self.lock:
            self.voices.pop(job_id, None)
            if job_id in self.jobs:
                self.jobs[job_id].pop("speech", None)
                self.jobs[job_id].update(outcome)

    def _set_model(self, job_id, chosen, pick):
        chosen.update(pick)
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id]["arty"] = dict(pick)

    def card_adder(self, job_id, record):
        def add_card(card):
            record.add_result_card(card)
            with self.lock:
                if job_id in self.jobs:
                    self.jobs[job_id]["result_cards"] = record.shown_result_cards()
        return add_card

    def _add_partial(self, job_id, record, text, talk=None):
        record.add_text(text)
        if talk:
            talk.hear(text)
        shown, speech = record.shown_text(), record.shown_speech()
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id]["partial"] = shown
                if speech:
                    self.jobs[job_id]["speech"] = speech

    def get(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if job:
                self.polled[job_id] = time.time()
            voice = self.voices.get(job_id)
            shown = {**job, **self.shown_timeline(job_id, job)} if job else None
        return {**shown, **voice.shown()} if shown and voice is not None else shown

    def shown_timeline(self, job_id: str, job: dict) -> dict:
        timeline = self.timelines.get(job_id)
        return {"arty": {**job.get("arty", {}), reply_steps.TIMELINE_KEY: timeline.view()}} if timeline is not None else {}

    def is_watched(self, job_id) -> bool:
        with self.lock:
            job = self.jobs.get(job_id)
            return bool(job) and time.time() - self.polled.get(job_id, 0.0) < CLIENT_GONE_SECONDS

    def is_still_wanted(self, job_id, record) -> bool:
        return not record.stopped and (self.is_watched(job_id) or turn_records.records.is_followed_elsewhere(record))

    def expired(self, job_id) -> bool:
        with self.lock:
            self.prune(time.time())
            return job_id in self.pruned


def opens_its_steps(messages: list, client: str, caller: Caller, turn_key: str, limits: turn_limits.Limits) -> bool:
    others_can_read = person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages)
    return bool(turn_key and caller.chat) and caller.owner == TURN_OWNER and client not in who_typed.BOT_CLIENTS and not limits.test and not others_can_read


def details_for(screen: content_screen.RepeatedScreen) -> step_details.Rules:
    def crosses_the_line(text: str) -> bool:
        unread = screen.with_nothing_read()
        return bool(unread.texts_that_matter([text])) and unread.crosses_the_line_as_a_whole(text)
    return step_details.Rules(crosses_the_line)


def timeline_for(messages: list, limits: turn_limits.Limits, may_open: bool = False) -> reply_steps.Timeline:
    screen = content_screen.RepeatedScreen(earlier_words(messages), last_user_text(messages))
    return reply_steps.Timeline(person_memory.is_shared_place(messages), person_memory.passes_on_other_words(messages), limits.test,
                                crosses_the_line=screen.crosses_the_line, texts_that_matter=screen.texts_that_matter,
                                details=details_for(screen) if may_open else None)


def stopped_job_outcome(record) -> dict:
    return {"status": "done", "answer": record.stopped_text(), "tools_used": record.tools_used,
            "arty": {**record.report, "stopped": True}, **spoken_fields(record)}


def spoken_fields(record) -> dict:
    cards, speech = record.shown_result_cards(), record.shown_speech()
    return {**({"result_cards": cards} if cards else {}), **({"speech": speech} if speech else {})}


def spoken_turn(record, messages, send=lambda text: None) -> spoken_answer.SpokenTurn:
    return spoken_answer.SpokenTurn(record.conversation, lambda text: record.add_speech(text) and send(text), record.settle_speech,
                                    is_private=turn_limits.is_private() or person_memory.is_shared_place(messages))


chat_jobs = ChatJobs()
device_requests = devices.Requests()
phone_offers = phone_link.Offers()
remote = remote_sessions.Sessions()
direct_chat_slots = threading.BoundedSemaphore(MAX_DIRECT_CHATS)
owner_activity = room.OwnerActivity()
room_gate = room.Gate(owner=owner_activity)
live_camera.chat_checks.append(owner_activity.is_chatting)


def logged_request_line(line: str) -> str:
    return SHARE_TOKEN.sub(r"\1...", DOWNLOAD_TOKEN.sub(r"\1...", SECRET_QUERY_VALUE.sub(r"\1...", line)))


def bodies_of_the_addon() -> tuple:
    bodies = getattr(local_addon, ADDON_BODIES, ())
    return bodies if isinstance(bodies, tuple) else ()


def most_bytes_for(segments: list[str]) -> int:
    limits = (*MOST_BYTES_FOR, *((route, most) for route, _, most in bodies_of_the_addon()))
    return next((most for route, most in limits if segments[:len(route)] == route), MAX_BODY_BYTES)


def main_key_refusal(segments: list[str], authorization: str) -> str:
    owners = (*MAIN_KEY_BODIES, *((route, words) for route, words, _ in bodies_of_the_addon()))
    refusal = next((words for route, words in owners if segments[:len(route)] == route), "")
    return "" if is_main_key(authorization) else refusal


def device_started(request: devices.Request) -> dict:
    return {"device_code": request.device_code, "user_code": request.user_code,
            "verify_path": authorise_page.path_for(request.user_code),
            "interval": devices.POLL_SECONDS, "expires_in": device_requests.seconds_left(request)}


def remove_device(device_id: int) -> bool:
    found = store.revoke_device(device_id)
    if found:
        signed_out.note(store.device_key_hash(device_id))
        device_presence.presence.forget(f"device:{device_id}")
        pc_jobs.forget_device(f"device:{device_id}")
        pc_watch.watch.forget_device(f"device:{device_id}")
        live_camera.watch.forget_device(f"device:{device_id}")
        share_links.forget_device(device_id)
    return found


def keeps_changing_for_the_api(request: dict, name: str, arguments: dict, context: dict, reason: str) -> str:
    calls = [(name, arguments)]
    again = asked_calls.asked_again(str(request.get("reason") or ""), calls, [], "", context) if request.get("approved") else None
    if again and again.is_the_end:
        return again.why
    asked_calls.note(reason, calls, [], context, again.changes if again else 0)
    return ""


class Handler(BaseHTTPRequestHandler):
    timeout = REQUEST_IDLE_SECONDS
    has_unread_body = False
    drain_places = threading.BoundedSemaphore(MOST_DRAINING_AT_ONCE)
    answered_request_id = ""
    was_let_in = False

    def handle_one_request(self):
        self.answered_request_id, self.was_let_in = "", False
        with leak_guard.watching([]):
            super().handle_one_request()

    def end_headers(self):
        if self.answered_request_id:
            self.send_header(turn_trace.REQUEST_ID_HEADER, self.answered_request_id)
        super().end_headers()

    def parse_request(self):
        if not super().parse_request():
            return False
        if request_target.is_plain(self.path):
            return self.is_for_a_listed_host()
        self.close_connection = True
        self.send_error(400, "Use a plain address: no #, backslash, empty or dot segments")
        return False

    def nearest_peer(self) -> str:
        return remote_host.nearest_peer(self.client_address[0], self.connection.getsockname()[0])

    def is_for_a_listed_host(self) -> bool:
        if not remote_host.is_from_an_unlisted_tunnel(self.nearest_peer(), self.headers):
            return True
        self.close_connection = True
        self.send_error(MISDIRECTED, remote_host.NOT_THIS_HOST)
        return False

    def log_request(self, code="-", size="-"):
        is_answered_poll = code == 200 and self.command == "GET" and self.path.split("?")[0] == helper_jobs.PATH
        is_a_step_of_watching = str(code).startswith("2") and self.path.split("?")[0] in pc_watch.QUIET_PATHS | live_camera.QUIET_PATHS
        if not (is_answered_poll or is_a_step_of_watching):
            super().log_request(code, size)

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), logged_request_line(fmt % args))

    def is_removed_since(self) -> bool:
        return self.was_let_in and signed_out.is_key_gone(self.headers.get("Authorization", ""))

    def may_still_send(self) -> bool:
        return not self.is_removed_since()

    def send_json(self, status, body):
        if status < ERROR_STATUS and self.is_removed_since():
            status, body = UNAUTHORISED, {"error": {"message": INVALID_KEY}}
        if status >= ERROR_STATUS:
            body = secret_scrub.scrubbed_value(body)
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if self.route()[0][:3] == MEMORY_PANEL_ROUTE:
            self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_html(self, status, title, body_html):
        page = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<title>{escape(title)}</title><body style='font-family:sans-serif;max-width:32rem;margin:2rem auto;padding:0 1rem'>"
                f"<h2>{escape(title)}</h2>{body_html}</body>")
        data = page.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def refused_another_account(self) -> bool:
        if self.headers.get(OTHER_ACCOUNT_HEADER, "").strip() != OTHER_ACCOUNT_MARK:
            return False
        authorization = self.headers.get("Authorization", "")
        if artybox_memory.asks_whose_session(self.command, self.route()[0]) and (is_main_key(authorization) or is_device_key(authorization)):
            self.send_json(200, artybox_memory.OTHER_SESSION)
        else:
            self.send_json(403, {"error": {"message": OTHER_ACCOUNT_REFUSED}})
        return True

    def authorised(self):
        supplied = self.headers.get("Authorization", "")
        if is_main_key(supplied) or is_device_key(supplied):
            self.was_let_in = True
            return True
        if self.command == "GET" and self.route()[0][:1] == [FINISHED_SETUP]:
            self.send_html(UNAUTHORISED, "Arty is set up", ALREADY_SET_UP.format(command=escape(setup_state.own_command("setup"))))
        else:
            self.send_json(UNAUTHORISED, {"error": {"message": INVALID_KEY}})
        return False

    def finish(self):
        super().finish()
        if self.has_unread_body and self.drain_places.acquire(blocking=False):
            try:
                self.drain()
            finally:
                self.drain_places.release()

    def drain(self) -> None:
        left, until = MOST_DRAINED_BYTES, time.monotonic() + DRAIN_SECONDS
        with contextlib.suppress(OSError):
            self.connection.settimeout(DRAIN_IDLE_SECONDS)
            while left > 0 and time.monotonic() < until and (thrown_away := self.connection.recv(DRAINED_PIECE_BYTES)):
                left -= len(thrown_away)

    def body_length(self) -> int:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            raise ApiError(400, "Content-Length must be a number") from None
        if length < 0:
            raise ApiError(400, "Content-Length can't be negative")
        return length

    def refuse_a_wrong_key(self) -> None:
        segments, authorization = self.route()[0], self.headers.get("Authorization", "")
        if refusal := main_key_refusal(segments, authorization):
            raise ApiError(403, refusal)
        if segments[:3] == MEMORY_PANEL_ROUTE and (named := self.names_given({})) \
                and not artybox_memory.is_the_owners(is_main_key(authorization), named):
            raise ApiError(403, artybox_memory.OWNER_ONLY)
        if segments[:2] == PC_JOBS_ROUTE:
            pc_jobs.refuse_without_control(remote_caller(authorization))
        if segments[:2] == pc_watch.ROUTE:
            pc_watch.refuse_without_control(remote_caller(authorization))
        if segments[:2] == REMOTE_ROUTE:
            try:
                remote_sessions.refuse_a_wrong_key(remote, remote_caller(authorization), segments[2:])
            except remote_sessions.RemoteError as error:
                raise ApiError(error.status, str(error)) from None

    def refuse_before_the_body(self, length: int, limit: int) -> None:
        try:
            if length > SMALL_BODY_BYTES:
                self.refuse_a_wrong_key()
            if length > limit:
                raise ApiError(413, "request too large")
        except ApiError:
            self.has_unread_body = True
            raise

    def body(self, limit: int = MAX_BODY_BYTES) -> dict:
        length = self.body_length()
        self.refuse_before_the_body(length, limit)
        if not length:
            return {}
        try:
            sent = self.rfile.read(length)
            if self.is_removed_since():
                raise ApiError(UNAUTHORISED, INVALID_KEY)
            parsed = json.loads(sent)
        except RecursionError:
            raise ApiError(400, "body is nested too deeply") from None
        except ValueError:
            raise ApiError(400, "body must be JSON") from None
        if not isinstance(parsed, dict):
            raise ApiError(400, "body must be a JSON object")
        return parsed

    def route(self):
        parts = urllib.parse.urlsplit(self.path)
        return [segment for segment in parts.path.split("/") if segment], urllib.parse.parse_qs(parts.query)

    # -- hooks: tapped from phone notifications, authenticated by the task's own token --
    def hook(self, method):
        try:
            return self.task_link(method)
        except sqlite3.Error:
            log.exception("task link failed")
            return self.send_html(503, "Please try again", f"<p>{escape(TASK_LINK_TROUBLE)}</p>")

    def task_link(self, method):
        segments, query = self.route()
        if len(segments) != 4 or segments[1] != "tasks" or segments[3] not in TASK_ACTIONS or not segments[2].isdigit():
            return self.send_html(404, "Not found", "")
        task = store.get_task(int(segments[2]))
        token = (query.get("token") or [""])[0]
        if task is None or not same_secret(token, task_link_tokens.token_for(task, segments[3])):
            return self.send_html(403, "Link not valid", "<p>This link was used already, or is for a different question or a deleted task.</p>")
        action = segments[3]
        if method == "GET":
            waiting = task["waiting"] or {}
            form = (f"<p><b>{escape(task['title'])}</b></p><p>{escape(waiting.get('message', ''))}</p>"
                    f"<form method=post><button style='font-size:1.2rem;padding:.6rem 1.4rem'>{escape(action.title())}</button></form>")
            return self.send_html(200, f"Task #{task['id']}: {action}?", form)
        status, message = decide_task(task["id"], action, by=allow_cards.NOTIFICATION_LINK_LABEL, card_id=(task["waiting"] or {}).get("card"))
        return self.send_html(status, message, "")

    def do_GET(self):
        segments, query = self.route()
        if self.refused_another_account():
            return
        if segments[:1] == ["hooks"]:
            return self.hook("GET")
        if segments == ["health"]:
            return self.send_json(200, {"ok": True})
        if segments == ["v1", "device", "approver"]:
            return self.send_json(200, {"approve_page": devices.approve_page(STARFIRE_URL)})
        if segments == ["v1", "identity"]:
            nonce = (query.get("nonce") or [""])[0]
            if not IDENTITY_NONCE.fullmatch(nonce):
                return self.send_json(400, {"error": {"message": "nonce must be 16 to 128 hex characters"}})
            try:
                keys = [BRAIN_KEY, APP_KEY, *store.active_device_hashes()]
            except sqlite3.Error:
                log.exception("could not read the approved devices")
                return self.send_json(503, {"error": {"message": "try again in a minute"}})
            return self.send_json(200, {"proofs": identity_proofs(nonce, keys)})
        if segments[:1] == [media.DOWNLOAD_PREFIX]:
            return self.download(segments)
        if segments[:1] == [moved_page.PREFIX]:
            return self.send_app_file(segments, moved_page)
        if segments[:1] == [artybox_app.PREFIX]:
            return self.web_app_file(segments, artybox_app)
        if segments[:1] == [authorise_page.PREFIX]:
            return self.send_app_file(segments, authorise_page)
        if segments[:1] == [start_page.PREFIX]:
            return self.send_app_file(segments, start_page)
        if segments[:1] == [share_links.PREFIX]:
            return self.send_served(share_links.view(segments, self.caller_address()))
        if is_room_key(self.headers.get("Authorization", "")):
            return self.room_request("GET", segments)
        if self.is_answered_as_a_home_voice("GET", segments):
            return
        if not self.authorised():
            return
        try:
            self.dispatch_get(segments, query)
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
        except ValueError as error:  # a malformed number in the query string
            self.send_json(400, {"error": {"message": f"bad request: {error}"}})
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the answer (%s)", self.address_string(), self.path.split("?")[0])
        except Exception:
            log.exception("request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def room_request(self, method, segments):
        stream = None
        try:
            room.admit(room_gate, self.caller_address())
            if method == "GET" and segments in (["v1", "models"], ["models"]):
                return self.send_json(200, room.model_list())
            if artybox_memory.asks_whose_session(method, segments):
                return self.send_json(200, artybox_memory.OTHER_SESSION)
            if method != "POST" or segments not in (["v1", "chat", "completions"], ["chat", "completions"]):
                raise ApiError(403, room.NOT_A_ROOM_PATH)
            body = self.body(room.MAX_ROOM_BODY_BYTES)
            group_chat.refuse_a_speaker(body)
            tryouts.refuse_here(body)
            messages, limits = valid_messages(body.get("messages")), turn_limits.requested(body)._replace(wants_data=asks_for_data(body))
            stream = RoomStream(self) if body.get("stream") is True else None
            is_a_guest = engine_guard.engine_version.carries_on()
            with (room_gate.turn(room.turn_seconds(messages), room.hourly_allowance(), is_a_guest) as turn_time,
                  turn_limits.for_turn(limits)):
                reply = room.room_turn(messages, room_gate.owner, turn_time, body.get("max_tokens"), stream and stream.say)
            log.info("answered the room after %s", ", ".join(reply.tools_used) or "no steps")
            if stream:
                stream.finish(reply.answer)
            else:
                self.send_json(200, room.completion(reply.answer))
            if not stream or stream.is_delivered():
                room.after_delivery(reply)
            return None
        except ApiError as error:
            return self.end_the_room_answer(stream, error.status, str(error))
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the room answer", self.address_string())
        except Exception:
            log.exception("room request failed")
            return self.end_the_room_answer(stream, 500, GENERIC_ERROR)
        finally:
            if stream:
                stream.close()

    def end_the_room_answer(self, stream, status, message):
        if stream and stream.sent:
            return stream.finish("".join(stream.sent))
        return self.send_json(status, {"error": {"message": message}})

    def is_answered_as_a_home_voice(self, method, segments) -> bool:
        device_id = home_voice_device(self.headers.get("Authorization", ""))
        if device_id is None:
            return False
        self.was_let_in = True
        try:
            self.send_json(*home_voice.answer(method, segments, self.body, device_id))
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the home voice answer", self.address_string())
        except Exception:
            log.exception("home voice request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})
        return True

    def relay(self, method, segments, query, body):
        try:
            caller = remote_caller(self.headers.get("Authorization", ""))
            status, answer = remote_sessions.handle(remote, caller, method, segments[2:], query, body)
        except remote_sessions.RemoteError as error:
            status, answer = error.status, {"error": {"message": str(error)}}
        return self.send_json(status, answer)

    def pc_jobs_answer(self, method, segments, query, body):
        chat_id = body.get("chat_id") or (query.get("chat_id") or [""])[0] or self.headers.get("X-Arty-Chat-Id", "")
        caller = remote_caller(self.headers.get("Authorization", ""))
        turn = self.turn_key(body, self.caller({"chat_id": chat_id}))
        return self.send_json(*pc_jobs.answer(method, segments[2:], query, body, caller, chat_id, turn))

    def own_pc_answer(self, method, segments, query, body):
        caller = remote_caller(self.headers.get("Authorization", ""))
        status, answer = pc_watch.answer(method, segments[2:], query, body, self.headers, caller, connections.load_config())
        if self.is_removed_since():
            raise ApiError(UNAUTHORISED, INVALID_KEY)
        if isinstance(answer, dict):
            return self.send_json(status, answer)
        self.send_response(status)
        if answer is not None:
            for name, value in (("Content-Type", "image/jpeg"), ("Content-Length", str(len(answer.data))),
                                ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"),
                                (pc_watch.MARK_HEADER, answer.mark)):
                self.send_header(name, value)
        self.end_headers()
        if answer is not None:
            self.wfile.write(answer.data)

    def live_camera_answer(self, method, segments, body):
        authorization = self.headers.get("Authorization", "")
        return self.send_json(*live_camera.answer(method, segments[2:], body, self.headers, remote_caller(authorization), self.caller(body),
                                                  connections.load_config()))

    def send_answer(self, status, answer):
        if not isinstance(answer, app_api.Lines):
            return self.send_json(status, answer)
        data = answer.text.encode()
        self.send_response(status)
        self.send_header("Content-Type", answer.content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in answer.headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def picture_check(self, segments):
        if not picture_service.is_the_service(self.headers.get("Authorization", "")):
            return self.send_json(401, {"error": {"message": "invalid API key"}})
        try:
            body = self.body(picture_routes.MOST_LOOK_BODY_BYTES)
            return self.send_json(200, picture_routes.check(segments[2], body, owner_activity.is_chatting))
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})
        except CLIENT_DROPPED_ERRORS:
            log.info("the picture service hung up before its check was answered")
        except Exception as error:
            log.error("a picture check failed: %s", type(error).__name__)
            return self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def answer_pictures(self, method, segments, query):
        try:
            status, answer = picture_routes.answer(method, segments[2:], query, connections.load_config())
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})
        if not isinstance(answer, picture_routes.Png):
            return self.send_json(status, answer)
        self.send_response(status)
        for name, value in (("Content-Type", "image/png"), ("Content-Length", str(len(answer.data))), ("Cache-Control", "private, no-store"),
                            ("X-Content-Type-Options", "nosniff")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(answer.data)

    def names_given(self, request) -> list:
        return [*self.route()[1].get("via", []), *([request["via"]] if "via" in request else []),
                *(self.headers.get_all(artybox_memory.VIA_HEADER) or [])]

    def is_kept_from_the_memory_panel(self, segments, request) -> bool:
        has_main_key = is_main_key(self.headers.get("Authorization", ""))
        return segments[:3] == MEMORY_PANEL_ROUTE and not artybox_memory.is_the_owners(has_main_key, self.names_given(request))

    def answer_memory_panel(self, method, segments, request):
        authorization = self.headers.get("Authorization", "")
        has_main_key = is_main_key(authorization)
        named = self.names_given(request)
        if not artybox_memory.is_the_owners(has_main_key, named):
            return self.send_json(*artybox_memory.answer_to_others(method, segments))
        try:
            session = artybox_memory.session_of(has_main_key, held_actions.key_caller(authorization), named)
            answered = artybox_memory.answer(method, segments[len(MEMORY_PANEL_ROUTE):], request,
                                             ", ".join(self.headers.get_all("If-Match") or []), session, memory_hub)
        except ApiError as error:
            answered = error.status, {"error": {"message": str(error)}}
        except OSError as error:
            log.warning("the memory store failed a %s from the memory panel: %s", method, type(error).__name__)
            answered = 503, {"error": {"message": MEMORY_DOWN}}
        return self.send_json(*answered)

    def dispatch_get(self, segments, query):
        if segments[:2] == ["v1", "pictures"]:
            return self.answer_pictures("GET", segments, query)
        if segments == SPEAKER_MODEL_ROUTE:
            return self.send_speaker_model()
        if segments[:2] == TESTS_ROUTE:
            self.require_main_key(tryouts.NEEDS_MAIN_KEY)
            return self.answer_tests("GET", segments)
        if artybox_app.is_character_route(segments):
            return self.artybox_character()
        if artybox_app.is_characters_route(segments):
            return self.artybox_characters()
        if (wanted := artybox_app.character_route_id(segments)) is not None:
            return self.artybox_listed_character(wanted)
        if artybox_addons.is_addons_route(segments):
            return self.artybox_addon_list()
        if (wanted := artybox_addons.addon_route_id(segments)) is not None:
            return self.artybox_listed_addon(wanted)
        if segments[:2] == ["v1", "remote"]:
            return self.relay("GET", segments, query, {})
        if segments[:2] == PC_JOBS_ROUTE:
            return self.pc_jobs_answer("GET", segments, query, {})
        if segments[:2] == pc_watch.ROUTE:
            return self.own_pc_answer("GET", segments, query, {})
        if segments[:2] == live_camera.ROUTE:
            return self.live_camera_answer("GET", segments, {})
        if segments[:2] == ["v1", "groups"]:
            self.require_main_key(group_chat.NEEDS_BOT_KEY)
            return self.send_answer(*group_chat.answer("GET", segments[2:]))
        if segments[:2] == ["v1", "guests"]:
            self.require_main_key(guest_pairing.NEEDS_BOT_KEY)
            return self.send_answer(*guest_pairing.answer("GET", segments[2:]))
        if segments[:2] == PERSONA_ROUTE:
            self.require_main_key(persona_share.NEEDS_MAIN_KEY)
            return self.send_answer(*persona_share.answer("GET", segments[2:], None, memory_hub))
        if segments[:2] == PLUGINS_ROUTE:
            self.require_main_key(plugins.NEEDS_MAIN_KEY)
        if segments == ["v1", "ratings", "export"]:
            self.require_main_key(ratings.EXPORT_NEEDS_MAIN_KEY)
        if segments[:2] == ["v1", "fail-cases"]:
            self.require_main_key(fail_cases.NEEDS_MAIN_KEY)
            return self.send_json(*fail_cases.answer("GET", segments[2:], None))
        if segments[:3] == ["v1", "chat", "compare"]:
            return self.send_json(*turn_compare.answer("GET", segments[3:], None, viewer=self.caller({}).key))
        if segments[:3] == CHECK_UP_ROUTE:
            return self.send_json(*model_check_up.answer("GET", segments[3:], None))
        if segments == EXTRA_RUNTIMES_ROUTE:
            self.require_main_key(extra_runtimes.NEEDS_MAIN_KEY)
            return self.send_json(*extra_runtimes.answer("GET", query, None))
        if segments[:3] == MODEL_SHELF_ROUTE:
            self.require_main_key(model_shelf.NEEDS_MAIN_KEY)
            return self.send_json(*model_shelf.answer("GET", segments[3:], None, self.answer_label))
        if segments == ["v1", "outbound"]:
            self.require_main_key(OUTBOUND_NEEDS_MAIN_KEY)
            return self.send_json(200, outbound_watch.summary())
        if (answered := app_api.answer("GET", segments, query, None, self.held_viewer("GET", segments))) is not None:
            return self.send_answer(*answered)
        if segments == ["v1", "devices"]:
            return self.send_json(200, {"devices": store.list_devices()})
        if len(segments) == 4 and segments[:3] == ["v1", "phone-link", "offers"]:
            self.require_main_key("only Arty's own key can follow a phone link code")
            return self.send_json(200, phone_offers.status(segments[3]))
        if segments == ["v1", "device", "pending"]:
            waiting = device_requests.pending((query.get("code") or [""])[0])
            if waiting is None:
                return self.send_code_ended((query.get("code") or [""])[0], "that code has run out or was never made")
            return self.send_json(200, {"name": waiting.name, "address": waiting.address, "user_code": waiting.user_code,
                                        "expires_in": device_requests.seconds_left(waiting),
                                        "waited_seconds": device_requests.seconds_waited(waiting),
                                        "may_approve": is_main_key(self.headers.get("Authorization", ""))})
        if segments in (["v1", "models"], ["models"]) and (query.get("all") or [""])[0] == "1":
            try:
                downloaded = models.downloaded_chat_models()
            except (urllib.error.URLError, TimeoutError) as error:
                log.warning("could not list the engine's models: %s", error)
                raise ApiError(503, ENGINE_DOWN) from error
            config = connections.load_config()
            coding_name = config.get("coding_model", "")
            reply_size = models.reply_tokens(config)
            return self.send_json(200, {"object": "list", "data": [
                {"id": f"{models.DROPDOWN_PREFIX}{m['name']}", "object": "model", "owned_by": "home", "model": m["name"],
                 "label": models.display_name(m["name"]), "description": models.summary(m), "coding": models.is_for_coding(m["name"], coding_name),
                 "context_tokens": models.context_tokens(config, m["name"]), "reply_tokens": reply_size, "agent_sampling": models.agent_sampling(config, m["name"]),
                 "available": models.is_available(m), "restricted": models.is_restricted(m),
                 "can_think": thinking_choice.can_think(m), **model_levels.shown(m["name"])}
                for m in downloaded]})
        if segments in (["v1", "models"], ["models"]):
            listed = [{"id": MODEL_ID, "object": "model", "owned_by": "home"}]
            try:
                listed = picker_entries(connections.load_config(), (query.get("remote") or [""])[0] == "1")
            except (urllib.error.URLError, TimeoutError) as error:
                log.warning("could not list the engine's models: %s", error)
            return self.send_json(200, {"object": "list", "data": listed, "auto": auto_choice.listing(connections.load_config())})
        if self.answered_online_settings("GET", segments, None) or self.answered_app_settings("GET", segments, None):
            return
        if self.answered_by_addon("GET", segments, None):
            return
        if segments == ["v1", "tools"]:
            connections.hub.refresh()
            config = connections.load_config()
            groups = config.get("tool_groups", {})
            listed = []
            for tool in connections.hub.tools + [NATIVE_TOOLS[name] for name in sorted(API_CALLABLE_NATIVE)]:
                name = tool["function"]["name"]
                listed.append({**tool, "groups": [group for group, spec in groups.items() if policy.matches(name, spec.get("tools", []))]})
            return self.send_json(200, {"tools": listed})
        if segments == ["v1", "chat", "turns"]:
            return self.send_json(200, {"turns": turn_follow.listed(turn_records.records)})
        if len(segments) == 5 and segments[:3] == ["v1", "chat", "turns"] and segments[4] == turn_follow.FOLLOW:
            return self.send_json(200, self.followed_turn(segments[3], *feed_position(query), (query.get("via") or [""])[0]))
        if len(segments) == 4 and segments[:3] == ["v1", "chat", "turns"]:
            return self.send_json(200, self.turn_state(segments[3]))
        if len(segments) == 5 and segments[:3] == ["v1", "chat", "turns"] and segments[4] == "trace":
            return self.send_json(200, self.turn_trace_view(segments[3]))
        if len(segments) in (5, 6) and segments[:3] == ["v1", "chat", "turns"] and segments[4] == "steps":
            return self.send_json(200, self.opened_steps(segments[3], *segments[5:]))
        if len(segments) == 4 and segments[:3] == ["v1", "chat", "jobs"]:
            job = chat_jobs.get(segments[3])
            if job is None and chat_jobs.expired(segments[3]):
                return self.send_json(410, {"error": "expired"})
            if job is None:
                raise ApiError(404, "no such chat job (the brain restarted)")
            return self.send_json(200, {"id": segments[3], **job, **waiting_for(job)})
        if segments == ["v1", "artybox", "jobs"]:
            return self.send_json(200, helper_jobs.feed())
        if segments[:3] == MEMORY_PANEL_ROUTE:
            return self.answer_memory_panel("GET", segments, {})
        if segments == ["v1", "tasks"]:
            status = (query.get("status") or [""])[0]
            limit = list_limit(query, 30)
            return self.send_json(200, {"tasks": public_tasks(store.list_tasks(status, limit))})
        if len(segments) == 3 and segments[:2] == ["v1", "tasks"] and segments[2].isdigit():
            task = store.get_task(int(segments[2]))
            if task is None:
                raise ApiError(404, "no such task")
            return self.send_json(200, public_tasks([task], with_history="history" in query)[0])
        if segments == ["v1", "schedules"]:
            return self.send_json(200, {"schedules": [check_ins.without_what_is_private(row) for row in store.list_schedules("all" in query)]})
        if segments == ["v1", "wake-words"]:
            return self.send_json(*wake_words.answer_get(query))
        if segments == ["v1", "speaking-voice"]:
            return self.send_voice_choice()
        if segments == ["v1", "watchers"]:
            return self.send_json(200, owner_watchers.listing(connections.load_config()))
        if segments == ["v1", "quiet-hours"]:
            return self.send_json(200, quiet_hours.public())
        if segments == ["v1", "hearing-words"]:
            device_names = [device["name"] for device in store.list_devices()]
            return self.send_json(200, {"words": hearing_words.hearing_words(memory_graph(), device_names, phone.COMMON_APPS)})
        if segments == ["v1", "memory"]:
            return self.send_json(200, self.whole_memory())
        if segments == ["v1", "memory", "facts"]:
            return self.edit_memory("facts", query)
        if segments[:2] == ["v1", "memory"] and segments[2:3] in (["text"], ["versions"]):
            return self.send_answer(*memory_text.answer("GET", segments[2:], None, memory_hub))
        if len(segments) == 3 and segments[:2] == ["v1", "files"]:
            meta = media.get(segments[2])
            if meta is None:
                raise ApiError(404, "no such file (files are kept for 24 hours)")
            return self.send_json(200, media.public(meta))
        if segments == ["v1", "calendar"]:
            return self.send_json(200, calendar_feed.event_list(float((query.get("days") or ["30"])[0])))
        if segments == ["v1", "lectures"]:
            return self.send_json(200, {"lectures": gpu_queue.with_places(gpu_queue.LECTURE, lectures.recent())})
        if len(segments) == 3 and segments[:2] == ["v1", "lectures"] and segments[2].isdigit():
            lecture = lectures.get(int(segments[2]))
            if lecture is None:
                raise ApiError(404, "no such lecture")
            return self.send_json(200, gpu_queue.with_place(gpu_queue.LECTURE, lecture))
        if segments == ["v1", "allow-cards"]:
            return self.send_allow_cards(query)
        if segments == ["v1", "announcements"]:
            after, wait = feed_position(query)
            found = wait_for_announcements(after, wait)
            return self.send_json(200, {"announcements": found, "last": found[-1]["id"] if found else max(after, store.latest_announcement_id())})
        if segments == ["v1", "conversations"]:
            q = (query.get("q") or [""])[0]
            listen_to_a_form(segments, {"q": q})
            limit = min(list_limit(query, 10), 100)
            config = connections.load_config()
            records = recall_records(config, q, limit) if q else [r for _, r in zip(range(limit), archive_records(config))]
            return self.send_json(200, {"conversations": records})
        raise ApiError(404, "not found")

    def do_POST(self):
        segments, query = self.route()
        if self.refused_another_account():
            return
        if segments == ["hooks", "alert"]:
            token = (query.get("token") or [""])[0]
            if not ALERT_TOKEN or not same_secret(token, ALERT_TOKEN):
                return self.send_json(403, {"error": {"message": "bad alert token"}})
            try:
                return self.send_json(200, {"recorded": record_alert(self.body())})
            except ApiError as error:
                return self.send_json(error.status, {"error": {"message": str(error)}})
        if segments == ["hooks", "notify"]:
            # The homelab's own watchers (e.g. homelab-security on the host) alerting the user through Arty.
            token = (query.get("token") or [""])[0]
            if not ALERT_TOKEN or not same_secret(token, ALERT_TOKEN):
                return self.send_json(403, {"error": {"message": "bad alert token"}})
            try:
                body = self.body()
                result = server_alerts.send_if_wanted(str(body.get("title") or "Homelab")[:200], str(body.get("message") or "")[:3000],
                                                      urgent=bool(body.get("urgent")))
                return self.send_json(200, {"result": result})
            except ApiError as error:
                return self.send_json(error.status, {"error": {"message": str(error)}})
        if segments[:1] == ["hooks"]:
            return self.hook("POST")
        if segments[:2] == ["v1", "device"] and segments[2:] in (["start"], ["token"]):
            return self.unkeyed_device(segments[2])
        if segments[:2] == ["link", "phone"] and segments[2:] in (["begin"], ["finish"]):
            return self.phone_link_step(segments[2])
        if segments in (["v1", "pictures", "wish"], ["v1", "pictures", "look"]):
            return self.picture_check(segments)
        if is_room_key(self.headers.get("Authorization", "")):
            return self.room_request("POST", segments)
        if self.is_answered_as_a_home_voice("POST", segments):
            return
        if not self.authorised():
            return
        try:
            if segments == ["v1", "files"]:
                return self.upload()
            if len(segments) == 4 and segments[:2] == ["v1", "meetings"] and segments[3] == "audio":
                return self.hear_meeting(segments[2], query)
            request = self.body(most_bytes_for(segments))
            listen_to_a_form(segments, request)
            with made_things.made_for(held_actions.key_caller(self.headers.get("Authorization", ""))):
                self.dispatch_post(segments, request)
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
        except CLIENT_DROPPED_ERRORS:
            # The answer was still archived; the app just wasn't there to receive it.
            log.warning("%s hung up before the answer (%s)", self.address_string(), self.path.split("?")[0])
        except Exception:
            log.exception("request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def do_PUT(self):
        segments, _ = self.route()
        if self.refused_another_account():
            return
        if is_room_key(self.headers.get("Authorization", "")):
            return self.room_request("PUT", segments)
        if not self.authorised():
            return
        try:
            request = self.body(memory_text.MAX_BODY_BYTES if segments == MEMORY_TEXT_ROUTE else most_bytes_for(segments))
            listen_to_a_form(segments, request)
            self.dispatch_put(segments, request)
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the answer (%s)", self.address_string(), self.path.split("?")[0])
        except Exception:
            log.exception("request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def dispatch_put(self, segments, request):
        if self.answered_online_settings("PUT", segments, request) or self.answered_app_settings("PUT", segments, request):
            return None
        if segments == ["v1", "wake-words"]:
            return self.send_json(*wake_words.answer_put(request))
        if segments == ["v1", "speaking-voice"]:
            voice_choice.choose(self.person(), request.get("voice"))
            return self.send_voice_choice()
        if segments == MEMORY_TEXT_ROUTE:
            return self.send_answer(*memory_text.answer("PUT", segments[2:], request, memory_hub))
        if segments == ["v1", "quiet-hours"]:
            try:
                return self.send_json(200, quiet_hours.replace(request))
            except quiet_hours.QuietHoursError as error:
                raise ApiError(400, str(error)) from None
        if segments[:2] == PLUGINS_ROUTE:
            self.require_main_key(plugins.NEEDS_MAIN_KEY)
        if segments[:2] in TAKES_PUT and (answered := app_api.answer("PUT", segments, {}, request)) is not None:
            return self.send_answer(*answered)
        if len(segments) == 3 and segments[:2] == ["v1", "watchers"] and segments[2].isdigit():
            return self.send_json(200, self.changed_watcher(owner_watchers.update, int(segments[2]), request,
                                                            connections.load_config()))
        self.send_json(404, {"error": {"message": "not found"}})

    def do_PATCH(self):
        segments, _ = self.route()
        if self.refused_another_account():
            return
        if is_room_key(self.headers.get("Authorization", "")):
            return self.room_request("PATCH", segments)
        if not self.authorised():
            return
        try:
            request = self.body(min(memory_text.MAX_BODY_BYTES, most_bytes_for(segments)))
            if not self.is_kept_from_the_memory_panel(segments, request):
                listen_to_a_form(segments, request)
            self.dispatch_patch(segments, request)
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the answer (%s)", self.address_string(), self.path.split("?")[0])
        except Exception:
            log.exception("request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def dispatch_patch(self, segments, request):
        if segments[:3] == MEMORY_PANEL_ROUTE:
            return self.answer_memory_panel("PATCH", segments, request)
        return self.send_json(404, {"error": {"message": "not found"}})

    def do_DELETE(self):
        segments, _ = self.route()
        if self.refused_another_account():
            return
        if not self.authorised():
            return
        try:
            self.dispatch_delete(segments)
        except CLIENT_DROPPED_ERRORS:
            log.info("%s hung up before the answer (%s)", self.address_string(), self.path.split("?")[0])
        except Exception:
            log.exception("request failed")
            self.send_json(500, {"error": {"message": GENERIC_ERROR}})

    def answer_tests(self, method, segments, request=None):
        try:
            if len(segments) == TEST_TASK_SEGMENTS and segments[-1] not in TASK_ACTIONS:
                raise ApiError(404, "not found")
            by = self.answer_label(request) if method == "POST" else ""
            return self.send_json(*tryouts.answer(method, segments[2:], request, by))
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})

    def limits_of(self, request: dict, caller: Caller) -> turn_limits.Limits:
        own_tools = self.headers.get("X-Arty-Client-Tools", "") == "1" or request.get("arty_client_tools") is True
        has_main_key = is_main_key(self.headers.get("Authorization", ""))
        limits = tryouts.limits_for(practice.with_practice(request, calling_client(request), caller.chat, has_main_key, own_tools),
                                    turn_limits.requested(request), caller.chat, has_main_key, own_tools)
        features = request.get("features")
        return limits._replace(shows_pictures=isinstance(features, list) and picture_making.FEATURE in features,
                               wants_data=asks_for_data(request),
                               phone_apps=phone.ticked_apps(client_name(request), request))

    def limits_once_heard(self, request: dict, caller: Caller) -> turn_limits.Limits:
        try:
            limits = self.limits_of(request, caller)
        except ApiError:
            test = tryouts.mark_of_chat(caller.chat) if caller.has_main_key else ""
            refused = turn_limits.Limits(private=turn_limits.asks_for_privacy(request), test=test)
            listen_at_the_door(request, refused)
            raise
        listen_at_the_door(request, limits)
        return limits._replace(heard=True, from_owner=told_words.is_from_the_owner(request))

    def dispatch_delete(self, segments):
        if segments[:2] == ["v1", "pictures"]:
            return self.answer_pictures("DELETE", segments, {})
        if segments[:2] == TESTS_ROUTE:
            if not is_main_key(self.headers.get("Authorization", "")):
                return self.send_json(403, {"error": {"message": tryouts.NEEDS_MAIN_KEY}})
            return self.answer_tests("DELETE", segments)
        if segments[:2] == ["v1", "remote"]:
            return self.relay("DELETE", segments, {}, {})
        if segments[:2] == ["v1", "fail-cases"]:
            if not is_main_key(self.headers.get("Authorization", "")):
                return self.send_json(403, {"error": {"message": fail_cases.NEEDS_MAIN_KEY}})
            return self.fail_case_delete(segments[2:])
        if segments[:2] == PLUGINS_ROUTE and not is_main_key(self.headers.get("Authorization", "")):
            return self.send_json(403, {"error": {"message": plugins.NEEDS_MAIN_KEY}})
        if (answered := app_api.answer("DELETE", segments, {}, None, self.held_viewer("DELETE", segments))) is not None:
            return self.send_answer(*answered)
        if segments[:2] == online_settings.ROUTE:
            return self.delete_online_model(segments)
        if self.answered_by_addon("DELETE", segments, None):
            return
        if segments[:3] == MEMORY_PANEL_ROUTE:
            return self.answer_memory_panel("DELETE", segments, {})
        if len(segments) == 3 and segments[:2] == ["v1", "conversations"]:
            return self.delete_conversation(urllib.parse.unquote(segments[2]))
        if len(segments) == 3 and segments[:2] == ["v1", "devices"] and segments[2].isdigit():
            if not is_main_key(self.headers.get("Authorization", "")):
                return self.send_json(403, {"error": {"message": "only Arty's own key can revoke devices"}})
            found = remove_device(int(segments[2]))
            return self.send_json(200 if found else 404, {"ok": found})
        if len(segments) == 3 and segments[:2] == ["v1", "watchers"] and segments[2].isdigit():
            found = owner_watchers.delete(int(segments[2]))
            return self.send_json(200 if found else 404, {"ok": found})
        if len(segments) == 3 and segments[:2] == ["v1", "schedules"] and segments[2].isdigit():
            found = store.update_schedule(int(segments[2]), enabled=0, next_run=None)
            return self.send_json(200 if found else 404, {"ok": found})
        if len(segments) == 3 and segments[:2] == ["v1", "calendar"] and segments[2].isdigit():
            found = store.delete_event(int(segments[2]))
            return self.send_json(200 if found else 404, {"ok": found})
        self.send_json(404, {"error": {"message": "not found"}})

    def fail_case_turn_key(self, request) -> str:
        if not isinstance(request, dict):
            return ""
        return self.turn_key(request, self.caller(request))

    def fail_case_delete(self, rest: list[str]):
        try:
            return self.send_json(*fail_cases.answer("DELETE", rest, None))
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})

    def delete_conversation(self, chat_id: str):
        held = conversation_key([], "", Caller("", archive.chat_key(chat_id), TURN_OWNER))
        live_camera.watch.forget_chat(archive.chat_key(chat_id))
        chat_groups.forget(held)
        try:
            return self.send_json(200, conversation_delete.delete(connections.load_config(), chat_id, held))
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})

    def delete_online_model(self, segments):
        try:
            self.answered_online_settings("DELETE", segments, self.body())
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})

    def answered_online_settings(self, method, segments, request) -> bool:
        if segments[:2] != online_settings.ROUTE:
            return False
        is_owner = is_main_key(self.headers.get("Authorization", ""))
        self.send_json(*online_settings.answer(method, segments[2:], request, is_owner))
        return True

    def answered_app_settings(self, method, segments, request) -> bool:
        if segments[:2] != APP_SETTINGS_ROUTE:
            return False
        self.require_main_key(settings_routes.NEEDS_MAIN_KEY)
        self.send_json(*settings_routes.answer(method, segments[2:], request, self.answer_label))
        return True

    def answered_by_addon(self, method, segments, request) -> bool:
        answer = getattr(local_addon, ADDON_ROUTE, None)
        if answer is None:
            return False
        try:
            found = answer(method, segments, request, self.require_main_key)
        except ApiError as error:
            self.send_json(error.status, {"error": {"message": str(error)}})
            return True
        if found is None:
            return False
        self.send_json(*found)
        return True

    def switch_remote_control(self, device_id, request):
        if not is_main_key(self.headers.get("Authorization", "")):
            raise ApiError(403, REMOTE_CONTROL_NEEDS_MAIN_KEY)
        if not device_id.isdigit():
            raise ApiError(404, "no such device")
        if not isinstance(request.get("allow"), bool):
            raise ApiError(400, "allow must be true or false")
        if not store.set_device_remote_control(int(device_id), request["allow"]):
            raise ApiError(404, "no such device")
        return self.send_json(200, {"ok": True})

    def caller_address(self) -> str:
        if remote_host.is_through_remote_host(self.nearest_peer(), self.headers):
            return remote_host.visitor_address(self.client_address[0], self.headers, TRUSTED_PROXIES)
        return caller_origin.caller_address(self.client_address[0], self.headers, TRUSTED_PROXIES)

    def send_code_ended(self, user_code: str, message: str):
        return self.send_json(404, {"error": {"message": message, "reason": device_requests.how_it_ended(user_code)}})

    def unkeyed_device(self, step: str):
        try:
            body = self.body(UNKEYED_BODY_BYTES)
            if step == "start":
                started = device_requests.start(text_field(body, "name"), self.caller_address())
                return self.send_json(200, device_started(started))
            status, answer = device_requests.collect(text_field(body, "device_code"), issue_device_key)
            return self.send_json(status, answer)
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})
        except devices.DeviceError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})

    def caller(self, request: dict) -> Caller:
        return caller_identity(self.headers.get("Authorization", ""), request, self.headers.get("X-Arty-Chat-Id", ""))

    def answer_label(self, request: dict) -> str:
        if not allow_cards.is_answer_source(request.get("via")):
            raise ApiError(403, allow_cards.NOT_AN_ANSWER_SOURCE)
        return allow_cards.answer_label(remote_caller(self.headers.get("Authorization", "")), request.get("via"))

    def send_allow_cards(self, query: dict):
        after, wait = feed_position(query)
        asker = device_presence.device_of(remote_caller(self.headers.get("Authorization", "")), (query.get("via") or [""])[0])
        cards, last = allow_cards.feed(self.caller({}).owner, after, wait)
        return self.send_json(200, {"cards": device_presence.with_offers(cards, asker), "last": last})

    def note_in_use(self, request: dict):
        caller = remote_caller(self.headers.get("Authorization", ""))
        answer = device_presence.note_in_use(caller, request)
        if self.is_removed_since():
            device_presence.presence.forget(caller.key_id)
        return self.send_json(200, answer)

    def answer_allow_card(self, card_id: str, answer: str, request: dict):
        card = allow_cards.owned_card(card_id, self.caller(request).owner)
        if card is None or card["kind"] != allow_cards.TASK_KIND:
            raise ApiError(404, allow_cards.NO_SUCH_CARD)
        pc_jobs.refuse_to_decide(remote_caller(self.headers.get("Authorization", "")), card["task_id"])
        status, message = decide_task(card["task_id"], CARD_ANSWERS[answer], str(request.get("message", "")),
                                      by=self.answer_label(request), card_id=card["id"])
        return self.send_json(status, {"message": message, "card": allow_cards.public(store.get_allow_card(card["id"]))})

    def turn_key(self, request: dict, caller: Caller) -> str:
        return turn_key_for(caller, request, self.headers.get(TURN_ID_HEADER, ""))

    def turn_state(self, turn_id: str) -> dict:
        record = turn_records.records.get(self.turn_key({"turn_id": turn_id}, self.caller({})))
        if record is None:
            raise ApiError(404, NO_SUCH_TURN)
        turn_records.records.attach(record)
        now = held_actions.holding.clock()
        held = [{**item.public(now), "kind": "held", "action": item.kind} for item in held_actions.holding.listed()
                if record.conversation and item.owner == record.conversation and item.state in held_actions.CANCELLABLE
                and item.created >= record.created_wall]
        return {**turn_records.view(record, held), "turn_id": turn_id}

    def known_turn(self, turn_id: str, request: dict | None = None) -> turn_records.TurnRecord:
        record = turn_records.records.get(self.turn_key({"turn_id": turn_id}, self.caller(request or {})))
        if record is None:
            raise ApiError(404, NO_SUCH_TURN)
        return record

    def followed_turn(self, turn_id: str, after: int, wait: float, via: str) -> dict:
        record = self.known_turn(turn_id)
        if record.pick_up is None:
            raise ApiError(404, NO_SUCH_TURN)
        turn_records.records.follow(record)
        found = turn_follow.follow(record, after, wait)
        if card := found.get("allow_card"):
            asker = device_presence.device_of(remote_caller(self.headers.get("Authorization", "")), via)
            found["allow_card"], = device_presence.with_offers([card], asker)
        return found

    def pick_up_of(self, request: dict, messages: list, limits: turn_limits.Limits, client: str, caller: Caller):
        messages = passed_on.with_marked_turns_quoted(messages)
        others_can_read = person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages)
        if caller.owner != TURN_OWNER or limits.private or limits.test or others_can_read:
            return None
        turn_id = request.get("turn_id") or self.headers.get(TURN_ID_HEADER, "")
        chat_id = request.get("chat_id") or self.headers.get("X-Arty-Chat-Id", "")
        device = device_caller(caller.device_hash)
        return turn_follow.pick_up(str(turn_id), str(chat_id), device.name if device is not None else allow_cards.MAIN_KEY_LABEL,
                                   messages, lambda message: user_words(message_text(message), client))

    def turn_trace_view(self, turn_id: str) -> dict:
        record = self.known_turn(turn_id)
        return {"turn_id": turn_id, "state": record.state, "stopped": record.stopped, **record.trace.view()}

    def opened_steps(self, turn_id: str, step_id: str = "") -> dict:
        record = self.known_turn(turn_id)
        if self.caller({}).owner != TURN_OWNER:
            raise ApiError(404, NO_SUCH_TURN)
        timeline = record.timeline
        if not step_id:
            return {"turn_id": turn_id, "steps": timeline.sentences() if timeline is not None else []}
        found = timeline.opened(step_id) if timeline is not None else None
        if found is None:
            raise ApiError(404, NO_SUCH_STEP)
        return {"turn_id": turn_id, **found}

    def mark_turn_trace(self, turn_id: str, request: dict):
        mark = request.get("mark")
        if not isinstance(mark, str) or mark not in turn_trace.CLIENT_MARKS:
            raise ApiError(400, turn_trace.UNKNOWN_MARK)
        refusal = self.known_turn(turn_id, request).trace.client_mark(mark)
        if refusal is not None:
            raise ApiError(409 if refusal == turn_trace.ALREADY_MARKED else 400, refusal)
        return self.send_json(200, {"marked": mark})

    def answer_with_request_id(self) -> str:
        self.answered_request_id = turn_trace.accepted_request_id(self.headers.get(turn_trace.REQUEST_ID_HEADER))
        return self.answered_request_id

    def claimed_turn(self, request: dict, caller: Caller, client: str, limits: turn_limits.Limits) -> tuple[turn_records.TurnRecord, bool]:
        key, fingerprint = self.turn_key(request, caller), turn_records.fingerprint(request.get("messages"))
        try:
            return turn_records.records.claim(key, self.asks_to_resume(request), fingerprint, self.answer_with_request_id(),
                                              asked_with(key, caller, request.get("messages"), fingerprint, client, limits))
        except turn_records.TurnIdReused:
            raise ApiError(409, TURN_ID_REUSED) from None

    def asks_to_resume(self, request: dict) -> bool:
        return self.headers.get(RESUMABLE_HEADER, "") == "1" or request.get("resumable") is True

    def held_viewer(self, method: str, segments: list[str]) -> str | None:
        authorization = self.headers.get("Authorization", "")
        if is_main_key(authorization) or (app_api.undoes_one_held(method, segments) and is_device_key(authorization)):
            return held_actions.ANY_CALLER
        return held_actions.key_caller(authorization)

    def changed_watcher(self, change, *arguments) -> dict:
        try:
            return change(*arguments)
        except owner_watchers.WatcherError as error:
            raise ApiError(400, str(error)) from None
        except owner_watchers.NoSuchWatcher:
            raise ApiError(404, "no such watcher") from None

    def share_creator(self, segments: list[str]) -> str:
        if segments != ["v1", "shares"]:
            return share_links.MAIN_CREATOR
        return remote_caller(self.headers.get("Authorization", "")).key_id

    def require_main_key(self, refusal: str) -> None:
        if not is_main_key(self.headers.get("Authorization", "")):
            raise ApiError(403, refusal)

    def phone_link_step(self, step: str):
        try:
            body = self.body(UNKEYED_BODY_BYTES)
            address = self.caller_address()
            if step == "begin":
                return self.send_json(200, phone_offers.begin(body.get("offer"), text_field(body, "name"), body.get("share"), address))
            finished = phone_offers.finish(body.get("offer"), body.get("session"), body.get("proof"),
                                           lambda name, key: add_phone(name, address, key), body.get("seal"))
            return self.send_json(200, finished)
        except ApiError as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})
        except phone_link.LinkRefused as error:
            return self.send_json(error.status, {"error": {"message": str(error)}})

    def dispatch_post(self, segments, request):
        tryouts.refuse_elsewhere(segments, request)
        if segments[:2] == ["v1", "pictures"]:
            return self.answer_pictures("POST", segments, {})
        if segments[:2] == PERSONA_ROUTE:
            self.require_main_key(persona_share.NEEDS_MAIN_KEY)
            return self.send_answer(*persona_share.answer("POST", segments[2:], request, memory_hub))
        if segments[:2] == ["v1", "groups"]:
            self.require_main_key(group_chat.NEEDS_BOT_KEY)
            return self.send_answer(*group_chat.answer("POST", segments[2:], request))
        if segments[:2] == ["v1", "guests"]:
            self.require_main_key(guest_pairing.NEEDS_BOT_KEY)
            return self.send_answer(*guest_pairing.answer("POST", segments[2:], request))
        if "chat" in segments:
            group_chat.refuse_a_speaker(request)
        if segments[:2] == ["v1", "remote"]:
            return self.relay("POST", segments, {}, request)
        if segments[:2] == PC_JOBS_ROUTE:
            return self.pc_jobs_answer("POST", segments, {}, request)
        if segments[:2] == pc_watch.ROUTE:
            return self.own_pc_answer("POST", segments, {}, request)
        if segments[:2] == live_camera.ROUTE:
            return self.live_camera_answer("POST", segments, request)
        if segments[:2] == PLUGINS_ROUTE:
            self.require_main_key(plugins.NEEDS_MAIN_KEY)
        if (answered := app_api.answer("POST", segments, {}, request, self.held_viewer("POST", segments),
                                       self.share_creator(segments))) is not None:
            return self.send_answer(*answered)
        if segments[:2] == ["v1", "fail-cases"]:
            self.require_main_key(fail_cases.NEEDS_MAIN_KEY)
            return self.send_json(*fail_cases.answer("POST", segments[2:], request, self.fail_case_turn_key(request)))
        if segments[:3] == ["v1", "chat", "compare"]:
            caller = self.caller(request)
            return self.send_json(*turn_compare.answer("POST", segments[3:], request, lambda turn_id: kept_steps(caller, turn_id),
                                                       caller.key))
        if segments[:3] == CHECK_UP_ROUTE:
            self.require_main_key(model_check_up.NEEDS_MAIN_KEY)
            return self.send_json(*model_check_up.answer("POST", segments[3:], request))
        if segments[:2] == TESTS_ROUTE:
            self.require_main_key(tryouts.NEEDS_MAIN_KEY)
            return self.answer_tests("POST", segments, request)
        if segments == EXTRA_RUNTIMES_ROUTE:
            self.require_main_key(extra_runtimes.NEEDS_MAIN_KEY)
            return self.send_json(*extra_runtimes.answer("POST", {}, request))
        if segments[:3] == MODEL_SHELF_ROUTE:
            self.require_main_key(model_shelf.NEEDS_MAIN_KEY)
            return self.send_json(*model_shelf.answer("POST", segments[3:], request, self.answer_label))
        if self.answered_app_settings("POST", segments, request):
            return None
        if segments == SPEECH_ROUTE:
            return self.send_speech(request)
        if segments == ["v1", "watchers"]:
            return self.send_json(201, self.changed_watcher(owner_watchers.create, request, connections.load_config()))
        if segments == ["v1", "rules"]:
            self.require_main_key(RULES_NEED_MAIN_KEY)
            return self.send_json(200, starfire_rules.rules_for(connections.load_config(), request))
        if segments == ["v1", "phone-link", "offers"]:
            self.require_main_key(PHONE_CODE_NEEDS_MAIN_KEY)
            try:
                return self.send_json(201, phone_offers.create(request.get("access")))
            except phone_link.LinkRefused as error:
                raise ApiError(error.status, str(error)) from None
        if len(segments) == 4 and segments[:2] == ["v1", "devices"] and segments[3] == "remote-control":
            return self.switch_remote_control(segments[2], request)
        if segments == ["v1", "devices"]:
            if not is_main_key(self.headers.get("Authorization", "")):
                raise ApiError(403, DEVICE_KEYS_NEED_MAIN_KEY)
            return self.send_json(201, make_device_key(text_field(request, "name"), self.caller_address(), text_field(request, "kind")))
        if segments == IN_USE_ROUTE:
            return self.note_in_use(request)
        if segments == ["v1", "device", "approve"]:
            if not is_main_key(self.headers.get("Authorization", "")):
                raise ApiError(403, APPROVING_NEEDS_MAIN_KEY)
            if not isinstance(request.get("approve"), bool):
                raise ApiError(400, "approve must be true or false")
            if not device_requests.answer(text_field(request, "user_code"), request["approve"]):
                return self.send_code_ended(request["user_code"], "that code has run out or was already answered")
            return self.send_json(200, {"ok": True})
        if segments in (["v1", "chat", "completions"], ["chat", "completions"]):
            return self.limited_chat(request)
        if segments[:3] == MEMORY_PANEL_ROUTE:
            return self.answer_memory_panel("POST", segments, request)
        if len(segments) == 3 and segments[:2] == ["v1", "memory"] and segments[2] in memory_edits.EDITS:
            return self.edit_memory(segments[2], request)
        if len(segments) == 5 and segments[:3] == ["v1", "memory", "versions"] and segments[4] == "rollback":
            return self.send_answer(*memory_text.answer("POST", segments[2:], request, memory_hub))
        if self.answered_by_addon("POST", segments, request):
            return
        if segments == ["v1", "warm"]:
            warming = bool(local_addon) and local_addon.warm(text_field(request, "model"))
            return self.send_json(202 if warming else 200, {"warming": warming})
        if segments == ["v1", "tasks"]:
            instructions = str(request.get("instructions", "")).strip()
            if not instructions:
                raise ApiError(400, "instructions are required")
            title = str(request.get("title") or instructions[:60])
            if declined := declined_reply(connections.load_config(), title, instructions):
                raise ApiError(400, declined)
            try:
                created = gpu_queue.add_task(title, instructions, "api", shown_title=helper_jobs.own_title(request.get("title"), instructions))
            except gpu_queue.NotQueued as refused:
                raise ApiError(409, str(refused)) from None
            return self.send_json(201, public_tasks([created])[0])
        if len(segments) == 4 and segments[:2] == ["v1", "tasks"] and segments[2].isdigit() and segments[3] == FRONT:
            pc_jobs.refuse_to_decide(remote_caller(self.headers.get("Authorization", "")), int(segments[2]))
            status, message = decide_task(int(segments[2]), FRONT)
            return self.send_json(status, {"message": message})
        if len(segments) == 4 and segments[:2] == ["v1", "tasks"] and segments[2].isdigit() and segments[3] in TASK_ACTIONS:
            pc_jobs.refuse_to_decide(remote_caller(self.headers.get("Authorization", "")), int(segments[2]))
            status, message = decide_task(int(segments[2]), segments[3], str(request.get("message", "")),
                                          by=self.answer_label(request), card_id=request.get("card"))
            return self.send_json(status, {"message": message})
        if len(segments) == 4 and segments[:2] == ["v1", "allow-cards"] and segments[3] in CARD_ANSWERS:
            return self.answer_allow_card(segments[2], segments[3], request)
        if segments == ["v1", "schedules"]:
            wording = helper_jobs.own_title(request.get("title"), str(request.get("instructions") or ""))
            created, message = create_schedule(request, crisis_own_help.now(), wording)
            if created is None:
                raise ApiError(400, message)
            return self.send_json(201, {**created, "message": message})
        if len(segments) == 5 and segments[:3] == ["v1", "chat", "turns"] and segments[4] == "stop":
            heard = request.get("heard")
            if heard is not None and not isinstance(heard, str):
                raise ApiError(400, HEARD_NOT_TEXT)
            stopped_key = self.turn_key({"turn_id": segments[3]}, self.caller(request))
            stopped = turn_records.records.stop(stopped_key)
            if stopped is not None and stopped.stopped:
                voice_notes.stop_those_asked_in(stopped_key)
                picture_making.stop_those_asked_in(stopped_key)
            if heard is not None:
                turn_records.records.note_heard(stopped_key, heard)
            withdrawn = settled_after_a_stop(stopped_key)
            if stopped is None and not withdrawn:
                raise ApiError(404, NO_SUCH_TURN)
            withdrawn_cards = {"withdrawn": withdrawn} if withdrawn else {}
            return self.send_json(200, {"stopped": bool(stopped and stopped.stopped), **withdrawn_cards})
        if len(segments) == 5 and segments[:3] == ["v1", "chat", "turns"] and segments[4] == "trace":
            return self.mark_turn_trace(segments[3], request)
        if segments == ["v1", "chat", "jobs"]:
            request_id = self.answer_with_request_id()
            limits, client = self.limits_once_heard(request, self.caller(request)), calling_client(request)
            messages = messages_of_a_turn(request, client, limits.phone_apps)
            try:
                # "client": "phone" from the Arty phone app, which can open calls and texts (phone.py).
                caller = self.caller(request)
                spoken = result_cards.is_spoken_turn(client, system_text_of(messages), request)
                if spoken:
                    speaking_voice.get_ready()
                job_id = chat_jobs.start(messages, str(request.get("model") or ""), client,
                                         names_a_model=request.get("arty_named_model") is True, caller=caller,
                                         turn_key=self.turn_key(request, caller),
                                         fingerprint=turn_records.fingerprint(request.get("messages")),
                                         thinking=thinking_choice.requested(request),
                                         confidence=confidence_check.requested(request), request_id=request_id, limits=limits,
                                         spoken=spoken, opening=quick_opening(request, messages, spoken),
                                         voice=voice_while_busy(request, messages, spoken),
                                         shows_steps=reply_steps.are_requested(self.headers, request),
                                         pick_up=self.pick_up_of(request, messages, limits, client, caller))
            except ChatJobs.Busy:
                raise ApiError(503, "Arty is busy with other answers; try again in a moment") from None
            except turn_records.TurnIdReused:
                raise ApiError(409, TURN_ID_REUSED) from None
            self.answered_request_id = chat_jobs.request_id_of(job_id)
            return self.send_json(202, {"id": job_id, "status": "running", "request_id": self.answered_request_id})
        if segments == ["v1", "lectures"]:
            try:
                return self.send_json(202, lectures.add(request.get("file_id"), request.get("title")))
            except lectures.LectureError as error:
                raise ApiError(400, str(error)) from None
        if segments == ["v1", "calendar"]:
            message = calendar_feed.add(request.get("title"), request.get("when"), request.get("duration_minutes"),
                                        str(request.get("location") or ""), str(request.get("notes") or ""))
            return self.send_json(201 if message.startswith("Added") else 400, {"message": message})
        if segments == ["v1", "notify"]:
            return self.send_json(200, {"result": notify.send(str(request.get("title") or "Arty"), str(request.get("message", "")),
                                                              category=notify.known_category(request.get("category")))})
        if len(segments) == 3 and segments[:2] == ["v1", "tools"]:
            with outbound_watch.for_tool(segments[2]), leak_guard.agreed_call(segments[2], request.get("arguments")):
                return self.call_tool(segments[2], request)
        raise ApiError(404, "not found")

    def whole_memory(self):
        try:
            return memory_hub("read_graph", {}) or {}
        except OSError as error:
            log.warning("the memory store failed a full read from an app: %s", error)
            raise ApiError(503, MEMORY_DOWN) from error

    def edit_memory(self, action, request):
        try:
            done = (memory_edits.EDITS.get(action) or memory_edits.READS[action])(memory_hub, request)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            log.warning("the memory store failed a %s from an app: %s", action, error)
            raise ApiError(503, MEMORY_DOWN) from error
        return self.send_json(201 if action == "add" else 200, done)

    def call_tool(self, name, request):
        arguments = request.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise ApiError(400, "arguments must be an object")
        if refused := tool_sandbox.refusal(name, arguments):
            raise ApiError(403, refused)
        if name in NATIVE_TOOLS:
            if name not in API_CALLABLE_NATIVE:
                raise ApiError(400, f"{name} only works inside a conversation")
            try:
                result, _ = run_native(name, arguments, connections.load_config(), False, None)
            except NATIVE_TOOL_ERRORS as error:
                raise ApiError(400, f"{name} couldn't use those arguments ({type(error).__name__})") from None
            return self.send_json(200, {"result": result})
        if name in browser_apps.TOOLS | browser_sight.TOOLS | open_page.TOOLS:
            raise ApiError(400, f"{name} only works inside a conversation")
        connections.hub.refresh()
        if name not in connections.hub.routes:
            raise ApiError(404, f"unknown tool {name}")
        arguments = tool_arguments.in_the_schema(arguments, tool_definition(name))
        if refused := private_upload(name, arguments):
            raise ApiError(403, refused)
        context: dict = {}
        know_the_page(name, context, arguments)
        if refused := policy.refused_unseen(name, arguments, context, connections.load_config().get("approval", {})):
            raise ApiError(403, refused)
        reason = policy.approval_reason(name, arguments, context, connections.load_config().get("approval", {}))
        is_tied = bool(policy.look_at(name, arguments, context)[0])
        is_agreed = request.get("approved") and (not is_tied or policy.covers(str(request.get("reason") or ""), reason or ""))
        if reason and not is_agreed:
            if is_tied and (ended := keeps_changing_for_the_api(request, name, arguments, context, reason)):
                return self.send_json(409, {"error": {"message": ended, "type": "page_keeps_changing"}})
            return self.send_json(409, {"error": {"message": f"needs approval: {reason}", "type": "needs_approval", "reason": reason}})
        press = policy.approved_press(name, arguments, context, connections.load_config().get("approval", {})) if reason else ""
        return self.send_json(200, {"result": connections.hub.call(name, arguments, **({"approved_press": press} if press else {}))})

    def download(self, segments):
        """Serves a stored file to anyone with its link (the token in the path), like the task hooks."""
        meta = media.for_download(segments[1], segments[2]) if len(segments) >= 3 else None
        try:
            handle = open(meta["path"], "rb") if meta else None
        except OSError:
            handle = None
        if handle is None:
            return self.send_html(404, "Link expired", "<p>Files are kept for 24 hours. Ask Arty to make it again.</p>")
        with handle:
            self.send_file(handle, meta)

    def send_file(self, handle, meta):
        size = os.fstat(handle.fileno()).st_size
        self.send_response(200)
        self.send_header("Content-Type", media.safe_mime(meta["mime"]))
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(meta['name'])}")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.send_the_rest(handle)

    def send_the_rest(self, handle):
        while chunk := handle.read(1 << 20):
            self.wfile.write(chunk)

    def send_speaker_model(self):
        if not is_owners_app(self.headers.get("Authorization", "")):
            raise ApiError(403, speaker_model.NEEDS_OWN_KEY)
        sent = speaker_model.sending(self.headers.get("Range", ""), self.headers.get("If-Range", ""))
        with sent.handle:
            self.send_response(sent.status)
            for name, value in sent.headers:
                self.send_header(name, value)
            self.end_headers()
            self.send_the_rest(sent.handle)

    def person(self) -> str:
        return turn_owner(self.headers.get("Authorization", ""))

    def send_voice_choice(self):
        return self.send_json(200, voice_choice.state(self.person(), speaking_voice.choices_offered()))

    def send_speech(self, request):
        try:
            audio = speaking_voice.speak(request, worded=spoken_answer.for_the_voice, caller=held_actions.key_caller(self.headers.get("Authorization", "")),
                                         voice_wanted=lambda: voice_choice.of(self.person()), is_gone=lambda: has_hung_up(self.connection))
        except ApiError as error:
            if error.__cause__ is not None:
                log.warning("the speaking voice failed: %s", error.__cause__)
            raise
        self.send_response(200)
        self.send_header("Content-Type", speaking_voice.CONTENT_TYPE)
        self.send_header("Content-Length", str(len(audio)))
        if audio.has_a_choice:
            self.send_header(speaking_voice.VOICE_HEADER, audio.voice)
        for name, value in speaking_voice.AUDIO_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(audio)

    def artybox_character(self):
        found = artybox_app.avatar_file()
        if found is None:
            return self.send_json(404, {"error": {"message": "no character is set up on this Arty"}})
        try:
            handle = found.open("rb")
        except OSError:
            log.exception("the ArtyBox character could not be opened")
            return self.send_json(503, {"error": {"message": "the character file could not be read just now"}})
        self.send_character(handle)

    def send_folder_not_ready(self):
        self.send_json(503, {"error": {"message": artybox_app.NOT_READY}})

    def artybox_characters(self):
        try:
            scanned = artybox_app.current_scan()
        except artybox_app.StillBeingRead:
            return self.send_folder_not_ready()
        except OSError:
            log.exception("the ArtyBox characters folder could not be read")
            return self.send_json(503, {"error": {"message": "the characters folder could not be read just now"}})
        self.send_artybox_listing(artybox_app.public_listing(scanned))

    def send_artybox_listing(self, listing):
        data = json.dumps(listing, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        self.wfile.write(data)

    def artybox_listed_character(self, wanted):
        try:
            handle = artybox_app.open_the_checked_file(lambda: artybox_app.character_by_id(wanted))
        except artybox_app.StillBeingRead:
            return self.send_folder_not_ready()
        except OSError:
            log.exception("an ArtyBox character from the folder could not be opened")
            return self.send_json(503, {"error": {"message": "the character file could not be read just now"}})
        if handle is None:
            return self.send_json(404, {"error": {"message": "no such character on this Arty"}})
        self.send_character(handle)

    def artybox_addon_list(self):
        try:
            found = artybox_addons.current_addons(artybox_addons.is_own_page(self.headers))
        except artybox_app.StillBeingRead:
            return self.send_folder_not_ready()
        except OSError:
            log.exception("the ArtyBox add-ons could not be listed")
            return self.send_json(503, {"error": {"message": "the add-ons could not be read just now"}})
        self.send_artybox_listing(artybox_addons.public_listing(found))

    def artybox_listed_addon(self, wanted):
        try:
            handle = artybox_addons.open_listed_addon(wanted, artybox_addons.is_own_page(self.headers))
        except artybox_app.StillBeingRead:
            return self.send_folder_not_ready()
        except OSError:
            log.exception("an ArtyBox add-on could not be opened")
            return self.send_json(503, {"error": {"message": "the add-on file could not be read just now"}})
        if handle is None:
            return self.send_json(404, {"error": {"message": "no such add-on on this Arty"}})
        self.send_character(handle)

    def send_character(self, handle):
        with handle:
            size = os.fstat(handle.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            for name, value in artybox_app.AVATAR_HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.stream_after_headers(handle, "the ArtyBox character")

    def stream_after_headers(self, handle, what):
        try:
            while chunk := handle.read(1 << 20):
                self.wfile.write(chunk)
        except CLIENT_DROPPED_ERRORS:
            raise
        except OSError:
            self.close_connection = True
            log.exception("%s stopped part way, so the connection was closed", what)

    def send_served(self, served: share_links.Served):
        self.send_response(served.status)
        for name, value in served.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(served.data)))
        self.end_headers()
        self.wfile.write(served.data)

    def web_app_file(self, segments, served):
        if urllib.parse.urlsplit(self.path).path == f"/{served.PREFIX}":
            self.send_response(301)
            self.send_header("Location", f"/{served.PREFIX}/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        return self.send_app_file(segments, served)

    def send_app_file(self, segments, served):
        found = served.find(segments)
        if found is None:
            return self.send_html(404, "Not found", "")
        data = found.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", served.content_type(found))
        self.send_header("Content-Length", str(len(data)))
        for name, value in served.SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def upload(self):
        """POST /v1/files: the raw file is the body; its name comes from X-Filename (URL-encoded)."""
        name = urllib.parse.unquote_plus(self.headers.get("X-Filename", "")) or "upload"
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            meta = media.save_stream(self.rfile, length, name, self.headers.get("Content-Type", ""), "upload")
        except ValueError:
            raise ApiError(400, "Content-Length is required") from None
        except media.MediaError as error:
            raise ApiError(413 if "at most" in str(error) else 400, str(error)) from None
        except OSError:
            log.exception("upload could not be stored")
            raise ApiError(503, "the AI server couldn't store that file just now; try again in a minute") from None
        if meta.get("kind") == "image":
            model_choice.warm_picture_model(connections.load_config())
        self.send_json(201, media.public(meta))

    def hear_meeting(self, meeting, query):
        try:
            heard = meetings.hear(meeting, query, self.body_length(),
                                  lambda length: meetings.read_in_time(self.connection, self.rfile, length))
        finally:
            self.connection.settimeout(self.timeout)
        self.send_json(200, heard)

    def vision(self, request, messages):
        """Messages carrying images (e.g. a desktop screenshot) go straight to a vision model: no persona,
        tools or archive, since the caller asks a precise question about a picture."""
        max_tokens = optional_int(request.get("max_tokens")) if request.get("max_tokens") else None
        if request.get("max_tokens") and max_tokens is None:
            raise ApiError(400, "max_tokens must be a positive whole number")
        config = connections.load_config()
        model = vision_model(str(request.get("model") or "").removeprefix(models.DROPDOWN_PREFIX))
        converted = []
        for message in messages:
            content = message.get("content")
            images = []
            if isinstance(content, list):
                for part in content:
                    url = (part.get("image_url") or {}).get("url", "") if isinstance(part, dict) else ""
                    if url.startswith("data:") and "," in url:
                        images.append(url.split(",", 1)[1])
            converted.append({"role": message.get("role", "user"), "content": message_text(message), **({"images": images} if images else {})})
        options = {k: v for k, v in config.get("options", {}).items() if k == "num_predict"}
        if max_tokens:
            options["num_predict"] = max_tokens
        models.make_room(model["name"], models.vram_budget(config))
        is_the_main = model["name"] == config.get("model")
        kept = config.get("keep_alive", -1) if is_the_main else session_keep_alive(model["name"], VISION_KEEP_ALIVE)
        try:
            with main_calls.writing_the_reply():
                raw = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, {
                    "model": model["name"], "messages": converted, "stream": False, "options": options, "keep_alive": kept}))
            answer = (raw.get("message") or {}).get("content", "")
        except main_calls.MainModelDown as down:
            answer = str(down)
        finally:
            if not is_the_main:
                model_choice.main_model_return.schedule(config, VISION_MAIN_RETURN_SECONDS)
        self.send_json(200, {"id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()), "model": model["name"],
                             "choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
                             **turn_trace.look_report()})

    def limited_chat(self, request):
        client, caller = calling_client(request), self.caller(request)
        limits = self.limits_once_heard(request, caller)
        record, resumed = self.claimed_turn(request, caller, client, limits)
        self.answered_request_id = record.trace.request_id
        if resumed:
            return self.replay_turn(record, bool(request.get("stream")), reply_tags.offered(request) is not None,
                                    reply_steps.are_requested(self.headers, request), help_lines.are_marked(request))
        record.test = limits.test
        with turn_limits.for_turn(limits):
            return self.chat_in_a_slot(request, record, client, caller)

    def chat_in_a_slot(self, request, record, client, caller):
        with archive.in_chat(caller.chat), turn_records.records.running(record), turn_trace.tracing(record.trace), crisis_own_help.for_request():
            record.help_text = help_if_it_fails(request.get("messages"), client)
            try:
                return self.answer_in_the_slot(request, record, client, caller)
            except ApiError as error:
                if not record.help_text:
                    raise
                log.warning("a chat that needed help named was refused, so only the help is sent: %s", error)
                return self.send_only_the_help(record, bool(request.get("stream")), help_lines.are_marked(request))

    def answer_in_the_slot(self, request, record, client, caller):
        if not direct_chat_slots.acquire(blocking=False):
            raise ApiError(503, "Arty is busy with other chats; try again in a moment")
        record.trace.mark(turn_trace.STARTED)
        try:
            return self.answer_chat(request, record, client, caller)
        finally:
            direct_chat_slots.release()
            record.trace.mark(turn_trace.SLOT_RELEASED)

    def send_only_the_help(self, record, streaming, marks_help=False):
        turn_records.records.finish(record, record.help_text, [SELF_HARM_TOOL], [], "stop", dict(NO_TOKENS_USED), {},
                                    f"chatcmpl-{uuid.uuid4().hex}", int(time.time()))
        return self.replay_turn(record, True, marks_help=marks_help) if streaming else self.send_json(200, completion_body(record))

    def waited_for(self, record) -> bool | None:
        deadline = time.monotonic() + turn_records.REPLAY_WAIT_SECONDS
        while time.monotonic() < deadline:
            if record.stopped or record.wait_until_finished(REPLAY_POLL_SECONDS):
                return True
            if has_hung_up(self.connection):
                return None
        return False

    def replay_turn(self, record, streaming, shows_cues=False, shows_steps=False, marks_help=False):
        turn_records.records.attach(record)
        if not streaming:
            waited = self.waited_for(record)
            if waited is None:
                log.info("%s hung up while waiting for a turn it sent again", self.address_string())
                return None
            if record.stopped:
                return self.send_json(200, stopped_body(record, shows_steps))
            if not waited:
                raise ApiError(409, "that turn is still running; ask again in a moment")
            if record.state != turn_records.DONE:
                raise ApiError(500, GENERIC_ERROR)
            return self.send_json(200, completion_body(record, shows_cues, shows_steps))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        sent, stream = [], keepalive.Stream(self.wfile, STREAM_WORKING_EVERY_SECONDS, self.may_still_send)
        send_chunk = chunk_sender(stream, record.completion_id, record.completed_at)
        if marks_help:
            send_chunk = help_lines.marked(send_chunk, record.needs_help)
        steps = reply_steps.News(lambda: record.timeline if shows_steps and not record.stopped else None)
        with stream:
            finished = False
            while stream.open and not finished:
                texts, finished = record.wait_for_news(len(sent), STREAM_WORKING_EVERY_SECONDS, steps.are_there)
                for step in steps.take():
                    send_step(send_chunk, step)
                for text in texts:
                    send_text(send_chunk, sent, text, record.shown_cues() if shows_cues else [])
                    sent.append(text)
            if not stream.open:
                return
            if record.stopped:
                finish_stopped_stream(send_chunk, stream, sent, record, shows_steps)
                return
            if record.state != turn_records.DONE:
                after_early_text = "\n\n" if sent else ""
                send_chunk({"role": "assistant", "content": f"{after_early_text}({GENERIC_ERROR})"}, finish="stop",
                           **failed_report(record, shows_steps))
                stream.write(b"data: [DONE]\n\n")
                return
            finish_stream(send_chunk, stream, sent, record, shows_cues, shows_steps)

    def answer_chat(self, request, record, client, caller):
        messages = messages_of_a_turn(request, client, turn_limits.current().phone_apps)
        record.conversation = held_owner(messages, client, caller)
        record.pick_up = self.pick_up_of(request, messages, turn_limits.current(), client, caller)
        # Apps asking a precise question about a picture (e.g. a desktop screenshot) can skip Arty and ask the
        # vision model directly. Everything else, attachments included, goes through Arty with its tools.
        if self.headers.get("X-Arty-Direct-Vision", "") == "1" or request.get("arty_direct_vision") is True:
            return self.send_only_the_help(record, streaming=False) if record.help_text else self.vision(request, messages)
        # Only apps that opt in get their tools run by the model (the desktop app does). Open WebUI sends its
        # own built-in tools with every chat; those must not reach Arty's model.
        opted_in = self.headers.get("X-Arty-Client-Tools", "") == "1" or request.get("arty_client_tools") is True
        client_tools = [t for t in request.get("tools") or [] if isinstance(t, dict) and t.get("type") == "function"] if opted_in else []
        skip_groups = [g.strip() for g in self.headers.get("X-Arty-Skip-Groups", "").split(",") if g.strip()] if opted_in else []
        any_installed = opted_in and self.headers.get("X-Arty-Any-Model", "") == "1"
        agent = opted_in and self.headers.get("X-Arty-Agent", "") == "1"
        names_a_model = not agent and (self.headers.get("X-Arty-Named-Model", "") == "1" or request.get("arty_named_model") is True)
        asked_for_reasoning = self.headers.get("X-Arty-Reasoning", "") == "1" or request.get("arty_reasoning") is True
        requested_model = str(request.get("model") or "")
        thinking = thinking_choice.requested(request)
        confidence = confidence_check.requested(request)
        tag_offer = None if agent or client_tools or reply_tags.wants_structured_output(request) else reply_tags.offered(request)
        tag_cues = reply_tags.TurnCues(tag_offer) if tag_offer else None
        asked, chat_owner = messages, f"{caller.key} {caller.chat}"
        if tag_cues:
            messages = reply_tags.wordless_replies.told(chat_owner, asked)
        if any_installed and not record.help_text:
            chosen_model("", requested_model, any_installed)
        completion_id = f"chatcmpl-{uuid.uuid4().hex}"
        created = int(time.time())
        record.completion_id, record.completed_at = completion_id, created
        turn = (messages, requested_model, client_tools, skip_groups)
        turn_key = record.key
        chosen = {}
        spoken = result_cards.is_spoken_turn(client, system_text_of(messages), request)
        if spoken:
            speaking_voice.get_ready()
        shows_steps = reply_steps.are_requested(self.headers, request)
        if shows_steps:
            limits = turn_limits.current()
            record.keep_steps(timeline_for(messages, limits, opens_its_steps(messages, client, caller, record.key, limits)))
        talk = spoken_turn(record, messages) if spoken else None
        if not request.get("stream"):
            try:
                with result_cards.collecting(record.add_result_card if spoken else None), reply_steps.recording(record.timeline), \
                        spoken_answer.speaking(talk):
                    answer, tools_used, raw, client_calls = run_turn(*with_results_shown(turn), client=client,
                                                                     any_installed=any_installed, agent=agent,
                                                                     on_model=chosen.update, names_a_model=names_a_model,
                                                                     caller=caller, turn_key=turn_key, thinking=thinking,
                                                                     confidence=confidence, tag_cues=tag_cues)
            except WindowOverflow as overflow:
                return self.send_json(overflow.status, {"error": overflow.details()})
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            sent, stream = [], keepalive.Stream(self.wfile, STREAM_WORKING_EVERY_SECONDS, self.may_still_send)

            send_chunk = chunk_sender(stream, completion_id, created)
            if help_lines.are_marked(request):
                send_chunk = help_lines.marked(send_chunk, record.needs_help)

            def send_early(text):
                # The answer's first sentences, while the model writes the rest (drafts.py). An app that hangs
                # up mustn't stop the turn: the answer is still archived.
                if tag_cues and not quick_first.is_speaking():
                    record.add_cues(reply_tags.from_the_start(tag_cues.place(text), sent))
                record.add_text(text)
                if stream.open and not send_text(send_chunk, sent, text, record.shown_cues()):
                    log.warning("%s hung up during a streamed answer", self.address_string())
                sent.append(text)
                if talk:
                    talk.hear(text)

            def send_speech_text(text):
                if stream.open:
                    send_chunk({}, arty_speech=text)

            def send_reasoning(text):
                send_chunk({"reasoning_content": text})

            def send_card(card):
                record.add_result_card(card)
                if stream.open:
                    send_chunk({}, arty_result_card=card)
            talk = spoken_turn(record, messages, send_speech_text) if spoken else None

            def send_waiting_line(line):
                if stream.open:
                    send_chunk(None, arty={busy_voice.EVENT_KEY: {"text": line}})

            wants_names = tool_names.are_requested(self.headers, request) and not opted_in
            send_name = tool_names.as_stream_events(send_chunk, lambda: stream.open and not record.stopped)

            def send_live_step(step):
                if stream.open and not record.stopped:
                    send_step(send_chunk, step)
            try:
                with stream, quick_first.for_turn(None if agent else quick_opening(request, messages, spoken)), \
                        busy_voice.for_turn(None if agent else voice_while_busy(request, messages, spoken, send_waiting_line)), \
                        main_calls.answering_while(lambda: turn_records.records.keeps_going(record, stream.open)), \
                        result_cards.collecting(send_card if spoken else None), \
                        tool_names.told_to(send_name if wants_names else None), \
                        reply_steps.recording(record.timeline, send_live_step), spoken_answer.speaking(talk):
                    answer, tools_used, raw, client_calls = run_turn(
                        *with_results_shown(turn), on_text=busy_voice.hearing(send_early), client=client, any_installed=any_installed, agent=agent,
                        on_thinking=content_screen.SentenceGuardedText(leak_guard.Thoughts(send_reasoning), earlier_words(messages), last_user_text(messages))
                        if agent and asked_for_reasoning else None, on_model=chosen.update, names_a_model=names_a_model,
                        caller=caller, turn_key=turn_key, thinking=thinking, confidence=confidence, tag_cues=tag_cues)
            except WindowOverflow as overflow:
                if stream.open:
                    after_early_text = "\n\n" if sent else ""
                    send_chunk({"role": "assistant", "content": f"{after_early_text}{overflow}"})
                    send_chunk({}, finish="stop", error=overflow.details(), **failed_report(record, shows_steps))
                    stream.write(b"data: [DONE]\n\n")
                return
            except Exception:
                log.exception("streamed chat failed")
                if stream.open:
                    after_early_text = "\n\n" if sent else ""
                    send_chunk({"role": "assistant", "content": f"{after_early_text}({GENERIC_ERROR})"}, finish="stop",
                               **failed_report(record, shows_steps))
                    stream.write(b"data: [DONE]\n\n")
                return
        usage = {"prompt_tokens": raw.get("prompt_eval_count", 0), "completion_tokens": raw.get("eval_count", 0)}
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        if raw.get("prompt_eval_cached_count") is not None:
            usage["prompt_tokens_details"] = {"cached_tokens": int(raw["prompt_eval_cached_count"] or 0)}
        if agent:
            usage["rounds"] = turn_rounds(raw)
        report = {**auto_choice.turn_report(chosen, raw, tools_used), **own_browser_words(request.get("tools"))}
        openai_calls = [{"id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                         "function": {"name": c["function"]["name"], "arguments": json.dumps(parse_arguments(c["function"].get("arguments")))}}
                        for c in client_calls or []]
        finish = "tool_calls" if openai_calls else "stop"
        early = sent if request.get("stream") else []
        if tag_cues and answer == reply_tags.WORDLESS_TEXT:
            reply_tags.wordless_replies.remember(chat_owner, asked, tag_cues.in_words())
        if tag_cues and not record.stopped and content_screen.MINORS_TOOL not in (tools_used or []) and not is_overheard(answer):
            rest = rest_after("".join(early), answer)
            record.add_cues(reply_tags.from_the_start(tag_cues.place(rest, is_last=True), early))
        if talk:
            talk.finish(answer, tools_used, client_calls)
        turn_records.records.finish(record, answer, tools_used, openai_calls, finish, usage, report, completion_id, created,
                                    replayable=pc_lease.INCOMPLETE_TOOL not in (tools_used or []))
        undo_unheard_question(record)
        if not request.get("stream"):
            return self.send_json(200, completion_body(record, tag_cues is not None, shows_steps))
        if stream.open:
            finish_stream(send_chunk, stream, sent, record, tag_cues is not None, shows_steps)


class RoomStream:
    def __init__(self, handler):
        self.handler, self.sent, self.pipe, self.send_chunk = handler, [], None, None

    def is_delivered(self) -> bool:
        return self.pipe is not None and self.pipe.open

    def begin(self) -> None:
        self.handler.send_response(200)
        self.handler.send_header("Content-Type", "text/event-stream")
        self.handler.send_header("Cache-Control", "no-cache")
        self.handler.end_headers()
        self.pipe = keepalive.Stream(self.handler.wfile, STREAM_WORKING_EVERY_SECONDS)
        self.send_chunk = chunk_sender(self.pipe, f"chatcmpl-{uuid.uuid4().hex}", int(time.time()), room.ROOM_MODEL_ID)
        self.pipe.__enter__()

    def say(self, text: str) -> None:
        if self.pipe is None:
            self.begin()
        send_text(self.send_chunk, self.sent, text, [])
        self.sent.append(text)

    def finish(self, answer: str) -> None:
        rest = rest_after("".join(self.sent), answer)
        if rest or self.pipe is None:
            self.say(rest)
        self.send_chunk({}, finish="stop")
        self.pipe.write(b"data: [DONE]\n\n")

    def close(self) -> None:
        if self.pipe is not None:
            self.pipe.__exit__()


def own_browser_words(client_tools) -> dict:
    if OWN_BROWSER_CLICK not in {(tool.get("function") or {}).get("name") for tool in client_tools or [] if isinstance(tool, dict)}:
        return {}
    rules = connections.load_config().get("approval", {})
    return {"asking_words": sorted({*rules.get("commit_words", []), *rules.get("money_words", [])})}


def with_results_shown(turn: tuple) -> tuple:
    return (result_cards.with_client_results_shown(turn[0]), *turn[1:])


def chunk_sender(stream, completion_id, created, model=MODEL_ID):
    def send_chunk(delta, finish=None, **extra):
        chunk = {"id": completion_id, "object": "chat.completion.chunk", "created": created, "model": model,
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}] if delta is not None else [], **extra}
        return stream.write(f"data: {json.dumps(chunk)}\n\n".encode())
    return send_chunk


def send_step(send_chunk, step: dict):
    return send_chunk(None, arty={reply_steps.EVENT_KEY: step})


def with_timeline(report: dict, record, shows_steps: bool) -> dict:
    return {**report, **turn_records.timeline_field(record)} if shows_steps else report


def failed_report(record, shows_steps: bool) -> dict:
    timeline = with_timeline({}, record, shows_steps)
    return {"arty": timeline} if timeline else {}


def send_text(send_chunk, sent, text, cues, is_last=False):
    if not cues:
        return send_chunk({"content": text} if sent else {"role": "assistant", "content": text})
    delivered, starts_the_reply = True, not sent
    for due, piece in reply_tags.parts_with_cues(text, sum(map(len, sent)), cues, is_last):
        for event in reply_tags.events_of(due):
            delivered = send_chunk(None, arty={reply_tags.CUES_KEY: event})
        if piece:
            delivered = send_chunk({"role": "assistant", "content": piece} if starts_the_reply else {"content": piece})
            starts_the_reply = False
    return delivered


def rest_after(already, answer):
    return answer[len(already):] if answer.startswith(already) else "\n\n" + answer


def finish_stream(send_chunk, stream, sent, record, shows_cues=False, shows_steps=False):
    already = "".join(sent)
    rest = rest_after(already, record.answer)
    if not record.answer.startswith(already):
        log.warning("the answer didn't continue its early sentences; sending it whole after them")
    cues = record.shown_cues() if shows_cues else []
    if rest or cues or not sent:
        send_text(send_chunk, sent, rest, cues, is_last=True)
    if record.calls:
        send_chunk({"tool_calls": [{"index": i, **call} for i, call in enumerate(record.calls)]})
    send_chunk({}, finish=record.finish_reason, usage=record.usage, arty=with_timeline(record.report, record, shows_steps),
               **spoken_fields(record))
    stream.write(b"data: [DONE]\n\n")


def finish_stopped_stream(send_chunk, stream, sent, record, shows_steps=False):
    rest = rest_after("".join(sent), record.stopped_text())
    send_chunk({"role": "assistant", "content": rest} if rest or not sent else {}, finish="stop", usage=record.usage,
               arty=with_timeline({**record.report, "stopped": True}, record, shows_steps), **spoken_fields(record))
    stream.write(b"data: [DONE]\n\n")


def stopped_body(record, shows_steps=False):
    message = {"role": "assistant", "content": record.stopped_text()}
    return {"id": record.completion_id, "object": "chat.completion", "created": record.completed_at, "model": MODEL_ID,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": record.usage, "tools_used": record.tools_used,
            "arty": with_timeline({**record.report, "stopped": True}, record, shows_steps),
            **spoken_fields(record)}


def report_with_cues(record, shows_cues):
    cues = [cue for _, cue in record.shown_cues()] if shows_cues else []
    return {**record.report, reply_tags.CUES_KEY: cues} if cues else record.report


def completion_body(record, shows_cues=False, shows_steps=False):
    message = {"role": "assistant", "content": record.answer, **({"tool_calls": record.calls} if record.calls else {})}
    return {"id": record.completion_id, "object": "chat.completion", "created": record.completed_at, "model": MODEL_ID,
            "choices": [{"index": 0, "message": message, "finish_reason": record.finish_reason}],
            "usage": record.usage, "tools_used": record.tools_used,
            "arty": with_timeline(report_with_cues(record, shows_cues), record, shows_steps),
            **spoken_fields(record)}


def init_storage(config):
    store.init()
    personal.init(config.get("starter_deck"))
    lectures.init()
    meetings.init()
    ratings.init()
    skill_store.init()
    later_queue.init()
    pc_jobs.init()
    pc_watch.watch.look_after_the_last_holder()
    live_camera.init()
    share_links.init()
    share_links.sweep()
    picture_store.init()
    group_memory.init()
    guest_pairing.init()
    media.init()
    wake_words.init()
    voice_choice.init()
    tryouts.at_start()


LOCAL_ADDON = "local_addon"
ADDON_NAME_PREFIXES = "name_prefixes"
ADDON_ROUTE = "answer_route"
ADDON_BODIES = "main_key_bodies"


def load_local_addon():
    try:
        addon = importlib.import_module(LOCAL_ADDON)
    except ModuleNotFoundError as error:
        if error.name != LOCAL_ADDON:
            raise
        return None
    if not hasattr(addon, "attach"):
        log.warning("%s has no add-on code in it, so the brain runs without it", LOCAL_ADDON)
        return None
    addon.attach(sys.modules[__name__])
    log.info("loaded the local add-on")
    return addon


local_addon = load_local_addon()


def answer_later_or_now(messages: list, client: str, asked: float | None = None,
                        confidence: int | None = None) -> tuple[str | None, list, bool]:
    if not later_queue.follows_an_offer(messages):
        return None, messages, False
    config = connections.load_config()
    said = user_words(message_text(messages[-1]), client)
    decided = later_queue.after_offer(config, messages, client, who_typed.split(messages[-1]).typed, asked, confidence)
    if decided is None:
        return None, messages, False
    kind, value = decided
    if kind == later_queue.ANSWER_NOW:
        return None, value, True
    archive_turn(knowing_the_place(config, messages), said, value, [later_queue.QUEUED_TOOL])
    return value, messages, False


def later_offer(config: dict, said: str, messages: list, client: str) -> tuple | None:
    offered = later_queue.offer_reply(config, said, messages, client, system_text_of(messages))
    if offered is None:
        return None
    tool = later_queue.OFFER_TOOL if later_queue.OFFER_QUESTION in offered else later_queue.QUEUED_TOOL
    archive_turn(config, said, offered, [tool])
    return offered, [tool], {}, None


def chats_in_progress() -> int:
    return owner_activity.chats


def waiting_for(job: dict) -> dict:
    if job.get("status") != "running":
        return {}
    return {"wait": gpu_wait.estimate(connections.load_config(), ahead=max(0, gpu_wait.ahead_now() - 1))}


def addon_private_models() -> set[str]:
    return {entry["model"] for entry in (local_addon.listed_models() if local_addon else []) if entry.get("private")}


def calling_client(request: dict) -> str:
    return phone.client_for(client_name(request), request.get("features"))


def connect_inbox_tidy():
    inbox_tidy.connect(mail_box.TidyMailbox())


if __name__ == "__main__":
    secret_scrub.guard_output()
    engine_key.refuse_an_open_engine()
    refuse_a_shared_room_key()
    outbound_watch.install(outbound_hosts.configured_service_addresses)
    init_storage(connections.load_config())
    code_sandbox.warn_about_a_missing_token()
    notify.listeners.append(record_announcement)
    notify.gate = quiet_hours.gate
    notify.looked_over = lambda title, message: leak_guard.notice(private_text_of_turn([], None), title, message)
    reply_wait.busy_checks.append(owner_activity.is_chatting_live)
    connections.call_listeners.append(memory_facts.note_tool_writes)
    connections.call_listeners.append(memory_facts.version_tool_change)
    threading.Thread(target=memory_text.finish_pending_at_start, args=(memory_hub,), name="memory-pending", daemon=True).start()
    threading.Thread(target=persona_share.finish_loop, args=(memory_hub,), name="persona-pending", daemon=True).start()
    held_actions.holding.report_dropped_after_restart()
    gpu_wait.queue_counters.append(chats_in_progress)
    threading.Thread(target=gpu_wait.refresh_loop, args=(connections.load_config,), name="gpu-busy", daemon=True).start()
    later_queue.put_back_unanswered()
    turn_takers[gpu_queue.LATER] = lambda: later_queue.take_turn(connections.load_config(), run_turn, owner_activity.is_chatting)
    gpu_queue.shared_turn.is_open = True
    report_after_a_restart()
    ratings.private_model_lists.append(addon_private_models)
    models.pick_listeners.append(model_check_up.start_for_a_pick)
    model_check_up.start_thread(lambda: model_check_up.check_after_an_update(owner_activity.quiet_for))
    model_check_up.start_thread(lambda: model_check_up.look_again_when_quiet(owner_activity.quiet_for))
    connect_inbox_tidy()
    threading.Thread(target=engine_guard.run_background, args=(lectures.worker, complete_text, notify.send), name="lectures",
                     daemon=True).start()
    threading.Thread(target=engine_guard.run_background, args=(meetings.worker, complete_text, notify.send), name="meetings",
                     daemon=True).start()
    crisis_meaning.get_ready_beside_the_rest()
    threading.Thread(target=voice_notes.worker, args=(notify.send,), name="voice-notes", daemon=True).start()
    threading.Thread(target=picture_making.worker, args=(owner_activity.is_chatting,), name="pictures", daemon=True).start()
    arty_code_jobs.stop_listeners.append(stop_listening)
    arty_code_jobs.start()
    threading.Thread(target=leak_guard.on_its_own(worker_loop), name="worker", daemon=True).start()
    threading.Thread(target=leak_guard.on_its_own(scheduler_loop), name="scheduler", daemon=True).start()
    log.info("brain listening on %s:%d", LISTEN_HOST, LISTEN_PORT)
    home_reach.open_beside(BrainServer, Handler, LISTEN_PORT)
    BrainServer((LISTEN_HOST, LISTEN_PORT), Handler).serve_forever()
