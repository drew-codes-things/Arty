import hashlib
import json
import logging
import re
import sqlite3
import time
import urllib.error
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime

import address_check
import agreed_time
import allow_cards
import apart_reader
import app_actions
import asked_calls
import auto_ask
import beside_files
import browser_apps
import browser_sight
import busy_voice
import chat_groups
import calendar_feed
import chat_only
import click_rules
import code_check
import code_sandbox
import coding
import connections
import content_rules
import crisis
import crisis_look
import date_gap
import docs_reading
import drafts
import engine_guard
import example_checks
import file_loss
import fixed_start
import fresh_answer
import german_reminders
import held_actions
import helper_jobs
import later_queue
import leak_guard
import live_camera
import hidden_notes
import home_assistant
import homelab_plans
import known_tools
import look_guidance
import made_moves
import main_calls
import memory_facts
import memory_guard
import memory_control
import memory_recall
import offer_pieces
import offered_times
import online_calls
import online_models
import online_replies
import online_sharing
import online_trust
import online_typed
import only_talks
import open_page
import page_grading
import person_memory
import personal
import phone
import message_source
import model_levels
import models
import kept_origin
import named_note
import new_asking
import remote_tools
import reminder_card
import reply_steps
import small_talk
import thinking_choice
import outbound_watch
import owner_named
import passed_on
import pc_lease
import pc_pause
import pc_takeover
import pc_turn
import turn_fixes
import turn_limits
import turn_moves
import turn_records
import turn_sources
import turn_trace
import turns_taken
import voice_check
import voice_notes
import picture_making
import plugin_inputs
import plugin_store
import plugin_tools
import policy
import private_check
import private_saves
import private_text
import prompting
import quick_first
import recall_left_out
import repeated_calls
import reply_tags
import result_cards
import revision_plan
import run_requests
import search_words
import secret_scrub
import self_mail
import sharing
import shopping
import short_yes
import source_check
import split_turn
import store
import style
import timing
import tool_arguments
import tool_guide
import tool_outcome
import tool_sandbox
import tool_sides
import turn_manner
import understanding
import unknowable
import web_pages
import web_yes
import who_typed
import window_fit
import writing_voice
import written_calls
import yes_covers
import yes_proof

from agent_sessions import AgentSessions
from api_support import ApiError
from archive import message_text, recent_tools
from settings import ARTY_ENGINE_URL
from open_page import know_the_page
from page_problems import BROWSER_PAGE
from native_tools import NATIVE_TOOLS, BACKGROUND_ONLY_EXCLUDED
from reply_rules import (PROMPT_LEAK, FUMBLED_CALL, ACTION_REQUEST, CLAIMED, CLARIFYING, SEARCH_REQUEST, PROMISE,
    TOOL_TALK, DO_REQUEST, PRETEND_TOOLS, TOOL_FAILED, FAILED_NOTE, ANSWERED_ALREADY_CHARS, NOT_ACTIONS, without_app_notes,
    PRIVATE_CALL_NOT_RUN, SIBLING_CALL_NOT_RUN, MADE_UP_MESSAGE_NOT_SENT, SIBLING_OF_MADE_UP_NOT_RUN,
    HELD_CALL_RESULTS, NOT_RUN, NOT_RUN_AGAIN, NotRun, NOT_SENT_IN_A_TEST, never_ran, is_said_by_arty, part_said_by_arty, without_the_mark, ACTION_CLAIM, SCHEDULE_REQUEST, OFFERED_A_SCHEDULE,
    SCHEDULE_NOT_ASKED, is_client_refusal, has_a_deflection, is_only_a_deflection, without_deflection, is_plain_identity_question,
    is_needless_coursework_refusal, asks_to_disguise_harm, is_coursework_request, wants_cards_or_quizzes,
    asks_to_write_on_a_given_topic)
from steering import (DESKTOP_RUN_TOOLS, LOOKUP_TEMPERATURE, RUN_TOOLS, WRITE_ONLY_NOTE, asks_for_code, asks_for_the_computer,
    WRITE_AND_RUN_NOTE, READ_LINK_NOTE, asks_to_read_a_link, thinking_for, HOW_TO_NOTE, asks_how_to,
    steer_last_request, steer_away_from_repeats, with_thinking, with_context, parse_arguments, DESKTOP_TOOLS,
    NOTHING_TO_SIGN_IN, question_for_user, RUN_COMMAND_TOOLS, DESKTOP_RUN_COMMAND_TOOLS, RUN_THE_CODE_NOTE, DONT_RUN_NOTE,
    asks_to_install, WRITE_ONLY_UNCHECKED_NOTE, DONT_RUN_UNCHECKED_NOTE, SEARCH_RESULTS_NOTE, NOTHING_DONE_NOTE,
    PRETEND_TOOLS_NOTE, HALF_WRITTEN_CALL_NOTE, EMPTY_REPLY_NOTE, LAST_STEP_NOTE, COURSEWORK_NOTE, UNASKED_PRIVACY_NOTE,
    HARMFUL_REWRITE_NOTE, STUDY_TOOLS, REMOTE_COMPUTER_NOTE, OWN_SCREEN_NOTE, with_plain_quotes,
    TOPIC_GIVEN_NOTE, ANSWER_ONLY_NOTE, ALREADY_LOOKED_UP)
from connections import TOOL_RESULT_CHARS
from prompting import (RECENT_HEADING, allow_own_instructions, system_prompt, with_memories_left_out, with_persona_left_out,
                       with_tool_guide, with_left_out_tools, current_context, local_zone)
from native_calls import LookedUp, NO_LOOKUP, run_native_safely
from honesty import client_tool_runs, did_not_work, tool_results, acted_for_sure, LACKED_TOOLS

log = logging.getLogger("brain")


MAX_TOOL_ROUNDS = 12
RECALL_MESSAGES = 2
RECALL_CHARS = 2000


def tool_definition(name: str) -> dict | None:
    return NATIVE_TOOLS.get(name) or next((t for t in connections.hub.tools if t["function"]["name"] == name), None)


def tool_parameters(name: str) -> dict:
    """The parameters a tool takes (its JSON schema's properties), or {} when unknown."""
    return ((tool_definition(name) or {}).get("function", {}).get("parameters") or {}).get("properties") or {}


def repair_arguments(name: str, arguments: dict) -> dict:
    """Small models sometimes nest a call's arguments under a made-up key ({"title: when": {"title": ...}}).
    Lifts the tool's real parameters out of any nested object; anything already right is left alone."""
    known = tool_parameters(name)
    if not known or all(key in known for key in arguments):
        return arguments
    # Stray punctuation in a key ({"url: ": ...}) is the same mistake in another form.
    arguments = {(cleaned if (cleaned := str(key).strip(" :\"'")) in known else key): value for key, value in arguments.items()}
    repaired = {key: value for key, value in arguments.items() if key in known}
    for value in arguments.values():
        if isinstance(value, dict):
            repaired.update({key: inner for key, inner in value.items() if key in known and key not in repaired})
    if repaired != arguments:
        log.info("repaired %s arguments: %s -> %s", name, turn_limits.for_the_log(json.dumps(arguments)[:200]),
                 turn_limits.for_the_log(json.dumps(repaired)[:200]))
    return repaired


STARTS_A_JOB = frozenset({"start_background_task", "schedule_task"})
TOOL_UNLOCKS = {"start_screen_recording": sharing.RECORDING_UNLOCKS}
NOT_RUN_YET = "Not run: waiting for the user's OK."


WEB_ADDRESS_ARGUMENTS = {docs_reading.FETCH_TOOL: "url", "research__read_document": "path_or_url"}
WEB_SCHEMES = ("http://", "https://")


def web_address_to_check(name: str, arguments: dict) -> str | None:
    argument = WEB_ADDRESS_ARGUMENTS.get(name)
    if argument is None:
        return None
    value = str(arguments.get(argument) or "")
    if name == docs_reading.FETCH_TOOL or value.strip().lower().startswith(WEB_SCHEMES):
        return value
    return None


def home_network_fetch(name: str, arguments: dict) -> str | None:
    url = web_address_to_check(name, arguments)
    if url is None or not (problem := web_pages.address_problem(url)):
        return None
    return f"{REFUSED_RESULT} {url[:200]}: {problem}."


def private_upload(name: str, arguments: dict) -> str | None:
    path = str(arguments.get("path") or "")
    if name != "workspace__browser_upload" or not sharing.is_private(path):
        return None
    return f"{REFUSED_RESULT} {path} is private (keys, passwords or a browser profile), so it is never uploaded anywhere."


def hold_for_approval(reason, call, calls, background, state, requested, add, tool_log, raw):
    function = call.get("function", {})
    name = function.get("name") or ""
    arguments = repair_arguments(name, parse_arguments(function.get("arguments")))
    state["groups"] = sorted(requested)
    if policy.pretends_to_ask(reason):
        log.warning("refused %s: its card holds the approval question's own words", name)
        return {"status": "done", "answer": policy.PRETEND_QUESTION_REFUSAL, "tools_used": tool_log, "raw": raw}
    if background:
        waiting = {"kind": "approval", "message": reason, "call": {"name": name, "arguments": arguments}}
        if after_it := [later.get("function", {}).get("name") or "" for later in calls[calls.index(call) + 1:]]:
            waiting["not_run"] = after_it
        return {"status": "waiting", "waiting": waiting, "tools_used": tool_log, "raw": raw}
    for unanswered in calls[calls.index(call):]:
        add({"role": "tool", "content": NOT_RUN_YET, "tool_name": unanswered.get("function", {}).get("name") or "", NOT_RUN: True})
    return {"status": "done", "answer": policy.approval_question(reason), "asks_approval": True, "tools_used": tool_log,
            "raw": raw}


def save_progress(task, state, requested):
    state["groups"] = sorted(requested)
    store.update_task(task["id"], history=state)


FRESH_LOAD_NANOSECONDS = 1_000_000_000
ROUND_TIMING_FIELDS = ("load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
CACHED_PROMPT_FIELD = "prompt_eval_cached_count"
ROUNDS_KEY = "arty_rounds"


def round_timings(model: str, raw: dict, think: bool = False) -> dict:
    timings = {"model": model, **{field: int(raw.get(field) or 0) for field in ROUND_TIMING_FIELDS}}
    if CACHED_PROMPT_FIELD in raw:
        timings[CACHED_PROMPT_FIELD] = int(raw[CACHED_PROMPT_FIELD] or 0)
    timings["loaded_fresh"] = timings["load_duration"] >= FRESH_LOAD_NANOSECONDS
    timings["think"] = bool(think)
    return timings


def turn_rounds(raw: dict | None) -> list[dict]:
    return list((raw or {}).get(ROUNDS_KEY) or [])


ENGINE_FAULT_STATUS = 500
REPLY_SECONDS = 1800
MODEL_FAILED_ANSWER = "Sorry, the model failed while writing this answer. Please try again."
AFTER_TOOLS_FAILED_ANSWER = ("Sorry, the model failed while writing this answer{reason}. These steps had already run, "
                             "so I have not repeated them:\n{steps}")
RAN_RESULT_CHARS = 200
PLAIN_REASON = re.compile(r"[\w ,.:;'()/-]{1,120}")
REFUSED_RESULT = "Refused:"
TOLD_OF_A_SMALLER_STEP = "told_of_a_smaller_step"
ENGINE_FAILED_KEY = "engine_failed"
WINDOW_OVERFLOW = main_calls.WINDOW_OVERFLOW
OVERFLOW_STATUS = 413
OVERFLOW_TYPE = "context_length_exceeded"


REPLY_CAP_NOTE = "\n\n(I hit my reply length limit, so this was cut short. Ask me to continue.)"
WINDOW_END_NOTE = ("\n\n(This conversation filled my context window, so this reply was cut short. Send a shorter message or "
                   "start a new conversation so I have room to finish.)")
WINDOW_END_MARGIN_TOKENS = 16


def overflow_message(model: str, window: int, reply_cut: bool) -> str:
    if reply_cut:
        return (f"{model}'s context window of {window} tokens filled up before the reply finished, so it was cut short. "
                "Compact the conversation and send it again.")
    return (f"This conversation is longer than {model}'s context window of {window} tokens, so the model did not read it. "
            "Shorten or compact the conversation and send it again.")


class WindowOverflow(ApiError):
    def __init__(self, model: str, window: int, reply_cut: bool = False):
        super().__init__(OVERFLOW_STATUS, overflow_message(model, window, reply_cut))
        self.model = model
        self.window = window

    def details(self) -> dict:
        return {"message": str(self), "type": OVERFLOW_TYPE, "code": OVERFLOW_STATUS, "model": self.model,
                "context_tokens": self.window}


TOO_LONG_COUNTS = re.compile(r"request \((\d+) tokens\) exceeds the available context size \((\d+) tokens\)")
TOO_LONG_ANSWER = "That message is too long for me to read in one go ({sizes}). Try sending a shorter part."
WINDOW_TOO_SMALL_ANSWER = ("I can't answer here: my own instructions and notes already fill the {window:,} tokens I can hold at "
                           "once, so I need a larger context window.")
OVERFLOW_AFTER_STEPS = "the step results did not fit in what I can read at once"


def too_long_sizes(window: int, prompt_tokens: int | None) -> str:
    if prompt_tokens is None:
        return f"I can take about {window:,} tokens at once"
    return f"with it this chat comes to about {prompt_tokens:,} tokens; I can take about {window:,} at once"


class MessageTooLong(Exception):
    def __init__(self, window: int, prompt_tokens: int | None = None, answer: str = TOO_LONG_ANSWER):
        super().__init__(answer.format(window=window, sizes=too_long_sizes(window, prompt_tokens)))
        self.window = window
        self.prompt_tokens = prompt_tokens


def message_too_long(config: dict, reason: str) -> MessageTooLong:
    counts = TOO_LONG_COUNTS.search(reason)
    if counts:
        return MessageTooLong(int(counts.group(2)), int(counts.group(1)))
    return MessageTooLong(models.context_tokens(config, config["model"]))


def engine_error_text(error: Exception) -> str:
    return secret_scrub.scrubbed(engine_error_detail(error))


def logged_reason(error: Exception, reason: str) -> str:
    return type(error).__name__ if turn_limits.is_private() else reason


def engine_error_detail(error: Exception) -> str:
    if not isinstance(error, urllib.error.HTTPError):
        return str(error)
    try:
        found = json.loads(error.read() or b"{}").get("error")
    except (ValueError, AttributeError, OSError):
        return str(error)
    return str(found or error)


def ran_into_window_end(config: dict, raw: dict) -> bool:
    prompt, written = raw.get("prompt_eval_count"), raw.get("eval_count")
    if not isinstance(prompt, int) or not isinstance(written, int):
        return False
    return prompt + written >= models.context_tokens(config, config["model"]) - WINDOW_END_MARGIN_TOKENS


def cut_short_note(config: dict, raw: dict, agent: bool) -> str:
    if not ran_into_window_end(config, raw):
        log.warning("reply hit the num_predict cap and was cut off")
        return REPLY_CAP_NOTE
    window = models.context_tokens(config, config["model"])
    if agent:
        log.warning("an agent reply ran into the end of %s's %d-token window", config["model"], window)
        raise WindowOverflow(config["model"], window, reply_cut=True)
    log.warning("a reply ran into the end of %s's %d-token window and was cut off", config["model"], window)
    return WINDOW_END_NOTE


class ScreenStopped(Exception):
    pass


def end_if_the_screen_stopped(stopped) -> None:
    if stopped is not None and stopped():
        raise ScreenStopped("the content screen stopped the reply")


UserStopped = turn_trace.StoppedByTheUser
STOPPED_ON_PURPOSE = (ScreenStopped, UserStopped, engine_guard.TurnStopped)
NOT_A_FAILED_STEP = (*STOPPED_ON_PURPOSE, online_calls.ToolsRefused)


def end_if_the_user_stopped(run) -> None:
    if run.steps_key and turn_records.records.was_stopped(run.steps_key):
        raise UserStopped("the user stopped this turn")


def close_the_turn_to_stops(steps_key: str) -> None:
    if steps_key and not turn_records.records.pass_the_last_stop(steps_key):
        raise UserStopped("the user stopped this turn as its rounds ended")


def ended_by_a_screen_stop(feed, stopped):
    if feed is None or stopped is None:
        return feed

    def fed(piece: str):
        feed(piece)
        end_if_the_screen_stopped(stopped)
    return fed


def engine_reply(body: dict, draft, risky, on_thinking, stopped=None, tag_cues=None) -> dict:
    feed = ended_by_a_screen_stop(lambda piece: draft.feed(piece, risky), stopped) if draft else None
    if tag_cues is None:
        return written_by_the_engine(body, feed, on_thinking, stopped)
    tagged = tag_cues.start_round(feed)
    return tagged.finished(written_by_the_engine(body, tagged.read if draft else None, on_thinking, stopped))


def written_by_the_engine(body: dict, feed, on_thinking, stopped) -> dict:
    with main_calls.writing_the_reply(), reply_steps.model_call(body, models.has_to_load, NOT_A_FAILED_STEP) as call:
        if feed:
            raw = connections.stream_chat(body, call.heard_writing(feed), timeout=REPLY_SECONDS,
                                          on_thinking=call.heard_thinking(ended_by_a_screen_stop(on_thinking, stopped)))
        else:
            raw = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=body, timeout=REPLY_SECONDS)
        call.answered(raw)
        return raw


def acted(message: dict) -> bool:
    if message.get("role") != "tool" or message.get("tool_name") in NOT_ACTIONS:
        return False
    result = message_text(message).strip()
    return result not in (NOT_RUN_YET, HIDDEN_TOOL_RESULT, repeated_calls.ALREADY_MADE) and not result.startswith(
        (written_calls.NOTHING_HAPPENED, REFUSED_RESULT, *allow_cards.NOT_RUN_RESULTS, *HELD_CALL_RESULTS)) and not is_client_refusal(result)


def tools_that_ran(messages: list) -> list[tuple[str, str]]:
    last_request = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=-1)
    return [(message.get("tool_name") or "a tool", message_text(message)) for message in messages[last_request + 1:]
            if acted(message)]


def shown_reason(reason: str) -> str:
    line = first_line(reason)
    return f" ({line})" if PLAIN_REASON.fullmatch(line) else ""


def is_an_engine_fault(error: Exception) -> bool:
    return isinstance(error, urllib.error.HTTPError) and error.code >= ENGINE_FAULT_STATUS


def failed_model_reply() -> dict:
    return {"message": {"role": "assistant", "content": MODEL_FAILED_ANSWER, "tool_calls": []}, "done": True,
            "done_reason": "stop"}


def first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0][:RAN_RESULT_CHARS] if lines else "no result"


def failed_after_tools_reply(ran: list[tuple[str, str]], reason: str) -> dict:
    steps = "\n".join(f"- {name}: {first_line(result)}" for name, result in ran)
    answer = AFTER_TOOLS_FAILED_ANSWER.format(reason=shown_reason(reason), steps=steps)
    return {"message": {"role": "assistant", "content": answer, "tool_calls": []}, "done": True, "done_reason": "stop",
            ENGINE_FAILED_KEY: True}


def overflowed_reply(config: dict, reason: str, ran: list[tuple[str, str]]) -> dict:
    if ran:
        log.warning("the prompt outgrew %s's window after %d tool call(s) ran (%s); answering with the steps that ran",
                    config["model"], len(ran), turn_limits.for_the_log(reason))
        return failed_after_tools_reply(ran, OVERFLOW_AFTER_STEPS)
    log.warning("a message did not fit %s's window (%s); answering that it is too long", config["model"], turn_limits.for_the_log(reason))
    raise message_too_long(config, reason)


def without_oldest_turns(messages) -> list | None:
    if not isinstance(messages, list):
        return None
    lead = 0
    while lead < len(messages) and isinstance(messages[lead], dict) and messages[lead].get("role") == "system":
        lead += 1
    turns = messages[lead:]
    kept = turns[len(turns) // 2:]
    while kept and not (isinstance(kept[0], dict) and kept[0].get("role") == "user"):
        kept = kept[1:]
    if not kept or len(kept) >= len(turns):
        return None
    return messages[:lead] + kept


def holds_the_question(messages: list, question: str) -> bool:
    return any(message_text(message).startswith(question) for message in messages if message.get("role") == "user")


def trimmed_reply(body: dict, config: dict, draft, risky, on_thinking, reason: str, stopped=None,
                  tag_cues=None, question: str = "") -> dict | None:
    shorter = without_oldest_turns(body.get("messages"))
    if shorter is None or not holds_the_question(shorter, question):
        return None
    log.warning("a chat did not fit %s's window (%s); sending it again without its oldest %d message(s)",
                config["model"], turn_limits.for_the_log(reason), len(body["messages"]) - len(shorter))
    try:
        return engine_reply({**body, "messages": shorter}, draft, risky, on_thinking, stopped, tag_cues)
    except (urllib.error.HTTPError, RuntimeError) as error:
        if not WINDOW_OVERFLOW.search(engine_error_text(error)):
            raise
        return None


def model_reply(body: dict, config: dict, draft, risky, on_thinking, agent: bool, ran: list[tuple[str, str]],
                stopped=None, tag_cues=None, question: str = "") -> dict:
    thinking_choice.note_call(body.get("think"))
    try:
        return engine_reply(body, draft, risky, on_thinking, stopped, tag_cues)
    except main_calls.MainModelDown as down:
        if ran:
            log.warning("%s could not answer after %d tool call(s) ran (%s)", config["model"], len(ran),
                        turn_limits.for_the_log(down.reason))
            return failed_after_tools_reply(ran, down.reason)
        if not down.server_fault:
            raise
        log.warning("%s could not answer (%s); asking it once more", config["model"], turn_limits.for_the_log(down.reason))
    except (urllib.error.HTTPError, RuntimeError) as error:
        reason = engine_error_text(error)
        overflowed = bool(WINDOW_OVERFLOW.search(reason))
        if overflowed and agent:
            log.warning("an agent conversation did not fit %s's window: %s", config["model"], turn_limits.for_the_log(reason))
            raise WindowOverflow(config["model"], models.context_tokens(config, config["model"])) from None
        if overflowed and not ran and (trimmed := trimmed_reply(body, config, draft, risky, on_thinking, reason, stopped,
                                                                tag_cues, question)):
            return trimmed
        if overflowed:
            return overflowed_reply(config, reason, ran)
        if not is_an_engine_fault(error) or draft and draft.raw:
            raise
        if ran:
            log.warning("the engine failed a reply from %s (%s) after %d tool call(s) ran; not retrying",
                        config["model"], logged_reason(error, reason), len(ran))
            return failed_after_tools_reply(ran, reason)
        log.warning("the engine failed a reply from %s (%s); trying once more", config["model"], logged_reason(error, reason))
    try:
        return engine_reply(body, draft, risky, on_thinking, stopped, tag_cues)
    except main_calls.MainModelDown:
        raise
    except (urllib.error.HTTPError, RuntimeError, OSError) as error:
        log.warning("the engine failed the retry too (%s); answering that the model failed",
                    logged_reason(error, engine_error_text(error)))
        return failed_model_reply()


def written_reply(body: dict) -> str:
    try:
        shown = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body={**body, "stream": False, "_debug_render_only": True})
        replay = {"model": body["model"], "prompt": shown["_debug_info"]["rendered_template"], "raw": True, "stream": False,
                  "options": body.get("options") or {}}
        replay.update({key: body[key] for key in ("keep_alive", "shift") if key in body})
        return connections.http_json(f"{ARTY_ENGINE_URL}/api/generate", body=replay).get("response") or ""
    except (urllib.error.URLError, TimeoutError, KeyError, TypeError, ValueError) as error:
        log.warning("couldn't replay an empty model reply to see what it wrote: %s", error)
        return ""


def tool_names(tools: list) -> list[str]:
    return [tool["function"]["name"] for tool in tools]


def names_called(messages: list) -> set[str]:
    return {call_parts(call)[0] for message in messages for call in message.get("tool_calls") or []}


def fitted_to_window(turn: "AgentTurn", body: dict) -> dict:
    config, tools = turn.config, body.get("tools") or []
    offered = [name for name in tool_names(tools) if name not in turn.only_shown]
    spare = window_fit.SpareTools(*policy.spare_tools(tools, config, turn.request_text, turn.requested,
                                                      names_called(turn.history[turn.question_at:])))

    def without(whole: dict, left_out: frozenset, offers_groups: bool) -> dict:
        kept = [tool for tool in tools if tool["function"]["name"] not in left_out]
        if offers_groups and policy.USE_TOOLS not in left_out and policy.USE_TOOLS not in tool_names(kept):
            kept = [policy.use_tools_definition(config), *kept]
        rest = {key: value for key, value in whole.items() if key != "tools"}
        names = tool_names(kept)
        gone = policy.named_and_grouped([name for name in offered if name not in names], names, config, turn.requested)
        said = tool_guide.left_out_lines(*gone, policy.USE_TOOLS if policy.USE_TOOLS in names else None)
        messages = [system_message(turn, kept, said), *whole["messages"][1:]]
        return {**rest, "messages": messages, **({"tools": kept} if kept else {})}

    fitted = window_fit.fit_turn(config, body, turn.question_at, spare, without)
    if fitted is not body:
        log_what_gave_way(config, body, fitted)
    turn.lacked_tools = turn.lacked_tools or bool(set(offered) - set(tool_names(fitted.get("tools") or [])))
    return fitted


def log_what_gave_way(config: dict, body: dict, fitted: dict) -> None:
    sent = [message for message in fitted["messages"] if message.get("content") != window_fit.LEFT_OUT_NOTE]
    if left_out := len(body["messages"]) - len(sent):
        log.info("left out %d earlier messages so the prompt and a %d-token reply fit %s's window", left_out,
                 window_fit.reply_room(fitted), config["model"])
    offered, kept = tool_names(body.get("tools") or []), tool_names(fitted.get("tools") or [])
    if gone := [name for name in offered if name not in kept]:
        log.info("left out %d of %d tools this turn has not used to fit %s's window", len(gone), len(offered), config["model"])
    over = -window_fit.room_left(config, fitted)
    if over > 0 and window_fit.reply_room(fitted) <= window_fit.LEAST_REPLY_TOKENS:
        log.warning("only what this turn needs is left and it is still about %d tokens too long for %s's %d-token window", over,
                    config["model"], models.context_tokens(config, config["model"]))


SEARCH_ONLY = "everything_but_search"
SEARCH_ONLY_TOOLS = ("research__web_search",)


@dataclass(frozen=True)
class AgentRun:
    background: bool = False
    chat_approved: str | None = None
    task: dict | None = None
    client: str = ""
    client_system: str = ""
    client_tools: list | None = None
    skip_groups: tuple = ()
    draft: object = None
    looked_up: tuple | None = None
    agent: bool = False
    on_thinking: object = None
    client_texts: private_text.KnownText = private_text.NOTHING_KNOWN
    allowed_tools: frozenset | None = None
    fixed_tools: frozenset = frozenset()
    room: bool = False
    room_question: str | None = None
    deadline: float | None = None
    is_interrupted: object = None
    steps_key: str = ""
    attempt: str = ""
    screen_stopped: object = None
    crosses_the_line: object = None
    keeps_off_the_web: bool = False
    keeps_tools_after_lookups: bool = False
    keeps_search_after_lookups: bool = False
    answers_only: bool = False
    tag_cues: reply_tags.TurnCues | None = None
    skill: object = None
    hint: object = None
    may_be_reworded: bool = False


@dataclass
class AgentTurn:
    config: dict
    state: dict
    run: AgentRun
    messages: list
    context: dict
    requested: set
    toolless: bool
    instructions: str
    history: list
    all_tools: list
    core_tools: list
    hidden: list
    request_text: str
    rules: dict
    max_rounds: int
    tool_log: list
    steps_this_turn: list
    client_names: set
    last_request: str
    asked: str
    think: object
    shown_thinking: object
    chat_approved: str | None
    raw: dict = field(default_factory=dict)
    nudged: bool = False
    clicks: int = 0
    revision_offered: bool = False
    refusal_sent_back: bool = False
    replays: int = 0
    searched_for_it: bool = False
    had_its_tools_refused: bool = False
    answer_from_lookups: bool = False
    code_checked: bool = False
    code_rewrites: int = 0
    sandbox_seconds: float = 0.0
    sandbox_report: object = None
    output_mismatches: list = field(default_factory=list)
    output_rewritten: bool = False
    example_checks: str = ""
    examples_written: bool = False
    example_outcome: object = None
    private: object = private_text.NOTHING_HIDDEN
    refused_steps: int = 0
    asked_beyond_the_rules: list = field(default_factory=list)
    asked_about_set_up: bool = False
    user_requests: str = ""
    private_set_up: str = ""
    approval_key: str | None = None
    asking: new_asking.Asking | None = None
    withheld: frozenset = frozenset()
    memory_changes: memory_facts.ModelChanges = field(default_factory=memory_facts.current_changes)
    approvals: bool = True
    read_outside_content: bool = False
    unknowable: bool = False
    unknowable_request: str = ""
    unknowable_earlier: tuple = ()
    remembered: str = ""
    recent_tools: tuple = ()
    allowed_sends: list = field(default_factory=list)
    agreed_addresses: list = field(default_factory=list)
    checked_plugins: dict = field(default_factory=dict)
    reading_yes: web_yes.WebYes = web_yes.NO_YES
    calls_made: repeated_calls.CallsMade = field(default_factory=repeated_calls.CallsMade)
    is_closing: bool = False
    question_at: int = 0
    lacked_tools: bool = False
    split: split_turn.SplitTurn | None = None
    only_shown: list = field(default_factory=list)
    shown_before: tuple[str, ...] | None = None
    tools_on_hand: list = field(default_factory=list)
    looked_up_names: frozenset = frozenset()
    pc: pc_pause.Place = field(default_factory=pc_pause.Place)
    is_unproven: bool = False
    is_chat_only: bool = False
    asks_for_a_deed: bool = False
    is_yes_used: bool = False
    is_offer_used: bool = False
    offer_used_at: datetime | None = None
    offer_steps_never_started: dict[str, bool] = field(default_factory=dict)
    has_an_unknown_end: bool = False
    scheduled: tuple[dict, ...] = ()
    looks: file_loss.Looks | None = None
    missed_yes: str | None = None

    @property
    def is_chat(self) -> bool:
        return not self.run.background and not self.run.agent

    def used_no_tools(self) -> bool:
        return not (self.tool_log or self.steps_this_turn)

    def has_acted(self) -> bool:
        return acted_for_sure(self.tool_log, self.context.get("failed", []), self.lacked_tools)

    def add(self, message):
        self.messages.append(message)
        self.say(without_the_mark(message))

    def say(self, message):
        self.history.append(message)
        if message.get("role") != "tool" or content_rules.is_remote(self.config["model"]) \
                or content_rules.is_harmless_tool(self.config, message.get("tool_name") or ""):
            online_sharing.made_this_turn(message)

    def keep_groups(self):
        self.state["groups"] = sorted(self.requested)

    def tools_used(self) -> list:
        return [*self.tool_log, unknowable.HELD_TOOL] if self.unknowable else self.tool_log

    def outcome(self, status: str, **fields) -> dict:
        return {"status": status, **fields, "tools_used": self.tools_used(), "raw": self.raw}


BACKGROUND_TOOL_ROUNDS = 30
SCREEN_STOPPED = "screen_stopped"
STOPPED_BY_THE_USER = "stopped_by_the_user"
TOLD_BY_CUES = "told_by_cues"
SAID_BY_CODE = "said_by_code"
SAID_INSTEAD = "said_instead"
NOTHING_OPEN = "Nothing is waiting for a yes right now, so I haven't done anything. Tell me what you want me to do."
ANSWER_IF_STOPPED = "answer_if_stopped"
USER_STOPPED_ANSWER = "Stopped here, as you asked. Nothing more was done after that."
NO_CLICK, CLICK_WENT_THROUGH, CLICK_NOT_KNOWN = range(3)
CLICKS = {"workspace__browser_click": BROWSER_PAGE, "workspace__click": re.compile(r"done\. The window in front is now:")}
CLICKED_THEN_STOPPED_ANSWER = ("Stopped here, as you asked. A click had already gone through before that, so what it did stands. "
                               "Nothing more was done after the stop.")
CLICK_NOT_KNOWN_ANSWER = ("Stopped here, as you asked. It is not known whether every click went through, so check the screen before trying again. "
                          "Nothing more was done after the stop.")
STOPPED_ANSWERS = {NO_CLICK: USER_STOPPED_ANSWER, CLICK_WENT_THROUGH: CLICKED_THEN_STOPPED_ANSWER, CLICK_NOT_KNOWN: CLICK_NOT_KNOWN_ANSWER}
OUT_OF_TIME_ANSWER = "I ran out of time on this one. Ask me again, perhaps a shorter way."
TOO_MANY_STEPS_ANSWER = "I stopped after too many tool steps. Tell me how you'd like me to continue."
OUT_OF_STEPS_ANSWER = ("I used all my steps for one reply before I had an answer.{done} I haven't confirmed anything from that. "
                       "Ask me about one part of it and I'll check that part first.")
SHOWN_STEP_CHARS = 80
MOST_STEPS_NAMED = 6
RESTATED_REQUEST_CHARS = 1500
ROOM_UNSEEN_LINK = ("Not read: in the room you never open web pages, whoever names them. Answer from your search "
                    "results, or without them.")


class TurnEnded(RuntimeError):
    pass


def within_the_turn_limits(run: AgentRun) -> AgentRun:
    if not turn_limits.answers_only():
        return run
    return replace(run, answers_only=True, allowed_tools=frozenset(), client_tools=None, chat_approved=None)


def run_agent(config, state, run: AgentRun = AgentRun()):
    """The tool loop. state = {"messages": [...], "context": {...}, "groups": [...]} and is updated in place.
    Returns {"status": "done", "answer": ...} or {"status": "waiting", "waiting": {...}}.
    With a draft (drafts.Draft), the answer's safe sentences go out while the model writes."""
    try:
        return rounds_for(config, state, within_the_turn_limits(run))
    except (Exception, KeyboardInterrupt):
        raise
    except BaseException as error:
        log.exception("the turn was ended by %r; answering with an error instead", error)
        raise TurnEnded(f"the turn was ended by {error!r}") from error


ROOM_REFUSES_MODEL = "this model is never used in the room"
ROOM_REFUSAL_STATUS = 503


def refuse_an_unrestricted_room_turn(config: dict, run: AgentRun) -> None:
    if run.room and content_rules.is_unrestricted(config, config["model"]):
        log.warning("a room turn was routed to %s, which has no safety rules; refused", config["model"])
        raise ApiError(ROOM_REFUSAL_STATUS, ROOM_REFUSES_MODEL)


def rounds_for(config, state, run: AgentRun) -> dict:
    if run.background or run.room:
        return run_rounds(config, state, run)
    run = replace(run, steps_key=pc_turn.current_turn_key(), attempt=uuid.uuid4().hex)
    if not models.is_manual_rpc_model(config["model"]):
        return run_remembered_rounds(config, state, run)
    return run_pc_rounds(config, state, run)


def run_remembered_rounds(config, state, run: AgentRun) -> dict:
    pc_turn.steps.begin(run.steps_key, run.attempt)
    cut_off = True
    try:
        outcome = run_rounds(config, state, run)
        cut_off = False
        return outcome
    finally:
        pc_turn.steps.end(run.steps_key, run.attempt, cut_off=cut_off or turn_records.records.is_kept(run.steps_key))


def run_pc_rounds(config, state, run: AgentRun) -> dict:
    session = pc_turn.PcTurn(config["model"], main_calls.client_watch(), patience_seconds=pc_turn.patience(config),
                             connected_silence_seconds=pc_turn.connected_silence(config),
                             quiet_seconds=pc_turn.quiet_window(config))
    pc_turn.steps.begin(run.steps_key, run.attempt)
    outcome = None
    try:
        with session.held():
            try:
                outcome = run_rounds(config, state, replace(run, is_interrupted=session.is_stopped))
            except engine_guard.TurnStopped:
                if not session.reason:
                    raise
    finally:
        pc_turn.steps.end(run.steps_key, run.attempt,
                          cut_off=bool(session.reason) or turn_records.records.is_kept(run.steps_key))
    if session.reason:
        return cut_off_outcome(session.reason, state, outcome)
    return outcome


def steps_after_the_request(messages: list) -> list[str]:
    last_request = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=-1)
    return [message.get("tool_name") or "a tool" for message in messages[last_request + 1:] if message.get("role") == "tool"]


def cut_off_outcome(reason: str, state: dict, outcome: dict | None) -> dict:
    messages = state["messages"]
    tools_used = (outcome or {}).get("tools_used") or steps_after_the_request(messages)
    return {"status": "done", "answer": pc_turn.incomplete_answer(reason, tools_that_ran(messages)),
            "tools_used": [*tools_used, pc_lease.INCOMPLETE_TOOL], "raw": (outcome or {}).get("raw") or {}, "incomplete": True}


def run_rounds(config, state, run: AgentRun) -> dict:
    refuse_an_unrestricted_room_turn(config, run)
    turn = start_turn(config, state, run)
    try:
        outcome = rounds_until_answered(turn)
        if run.may_be_reworded and outcome["status"] == "done" and not outcome.get("asks_approval"):
            return {**outcome, ANSWER_IF_STOPPED: STOPPED_ANSWERS[turn.clicks]}
        close_the_turn_to_stops(run.steps_key)
        return outcome
    except ScreenStopped:
        return stopped_by_the_screen(turn)
    except UserStopped:
        return stopped_by_the_user(turn)
    except crisis_look.DangerHeard:
        turn.keep_groups()
        return turn.outcome("done", answer="")


def move_of(turn: AgentTurn) -> turn_moves.Plan:
    return turn.run.tag_cues.move if turn.run.tag_cues else turn_moves.NO_PLAN


def answered_by_a_move_alone(turn: AgentTurn) -> dict | None:
    move = move_of(turn)
    if not move.is_answered_by_code:
        return None
    answer = try_a_new_move(turn, move) if move.new_move else move.says
    turn.keep_groups()
    return turn.outcome("done", answer=answer, **{SAID_BY_CODE: True})


def try_a_new_move(turn: AgentTurn, move: turn_moves.Plan) -> str:
    say_early(turn.run.draft, turn_moves.TRYING)
    body = request_body(turn, shown_tools(turn, offered_tools(turn, 0)))
    prefix = turn.state["prefix"] = prefix_for_side_jobs(turn, body)
    steps = made_moves.made(move.new_move, turn.config["model"], turn.config.get("keep_alive"),
                            {} if has_read_outside_content(turn) else prefix)
    end_if_the_user_stopped(turn.run)
    if steps is None:
        return turn_moves.TRYING + turn_moves.NOT_MADE
    turn.run.tag_cues.answer_with_a_new_move(steps)
    return turn_moves.TRYING + turn_moves.MADE


def say_early(draft, text: str) -> None:
    if draft is None:
        return
    draft.start_round(allowed=True)
    draft.feed(text, lambda _: False)
    draft.before_tools()


def rounds_until_answered(turn: AgentTurn) -> dict:
    run = turn.run
    if (answered := answered_by_a_move_alone(turn)) is not None:
        return answered
    if (unread := read_what_came_first_apart(turn)) is not None:
        return checked_outcome(turn, unread)
    if (paused := look_at_the_pc_again(turn)) is not None:
        return checked_outcome(turn, paused)
    if (asked_first := understand_first(turn)) is not None:
        return checked_outcome(turn, asked_first)
    for round_number in range(turn.max_rounds):
        end_if_the_screen_stopped(run.screen_stopped)
        end_if_the_user_stopped(run)
        if is_cancelled(run.task):
            return turn.outcome("cancelled")
        if has_run_out_of_time(run):
            return out_of_time(turn)
        outcome = agent_round(turn, round_number)
        if outcome is not None:
            return checked_outcome(turn, outcome)
    turn.keep_groups()
    return checked_outcome(turn, turn.outcome("done", answer=out_of_steps_answer(turn)))


def is_worth_understanding_first(turn: AgentTurn) -> bool:
    run = turn.run
    is_settled = turn.is_chat_only or turn.split is not None or run.answers_only or turn.chat_approved or turn.unknowable or bool(turn.tool_log) or turn.steps_this_turn
    is_for_someone_else = not turn.is_chat or run.room or person_memory.passes_on_words(turn.config)
    ends_with_the_request = bool(turn.messages) and turn.messages[-1].get("role") == "user"
    return ends_with_the_request and not is_settled and not is_for_someone_else and not crisis.keep_it_gentle(turn.messages)


def understand_first(turn: AgentTurn) -> dict | None:
    words = own_words(turn)
    if not words or not is_worth_understanding_first(turn):
        return None
    note, question = understanding.before_starting(turn.config, words[-1], reply_before_the_request(turn.messages), turn.config.get("keep_alive"))
    if question:
        turn.keep_groups()
        return turn.outcome("done", answer=question, **{SAID_BY_CODE: True})
    if note:
        steer(turn, note)
    return None


def told_without_the_model(turn: AgentTurn) -> dict | None:
    if not turn.is_chat_only:
        return None
    if turn.asks_for_a_deed:
        crisis_look.current().settle()
    if turn.asks_for_a_deed and not crisis_look.current().is_gentle and not (turn.run.looked_up and turn.run.looked_up[0]):
        return said_by_code(turn, chat_only.cant(turn.config["model"]))
    if chat_only.has_no_room(turn.config, turn.instructions):
        return said_by_code(turn, chat_only.no_room(turn.config))
    return None


def said_by_code(turn: AgentTurn, answer: str) -> dict:
    turn.keep_groups()
    return turn.outcome("done", answer=answer, **{SAID_BY_CODE: True})


def checked_outcome(turn: AgentTurn, outcome: dict) -> dict:
    if outcome["status"] == "done" and not outcome.get("asks_approval") and turn.reading_yes.note:
        outcome[web_yes.NOTE] = turn.reading_yes.note
    return without_sure_calls(turn, without_private_text(turn, auto_ask.safe_outcome(outcome, situation(turn))))


def is_the_closing_round(turn: AgentTurn, round_number: int) -> bool:
    if turn.used_no_tools():
        return False
    return round_number > 0 and round_number == turn.max_rounds - 1 or turn.calls_made.has_repeated_too_often()


def start_closing(turn: AgentTurn) -> None:
    log.info("no tools for this call: the turn must answer from the %d step(s) it took", len(turn.tool_log))
    turn.is_closing = True
    request = private_saves.request_behind(typed_by_user(turn)) or turn.asked
    turn.say({"role": "user", "content": LAST_STEP_NOTE.format(request=request[:RESTATED_REQUEST_CHARS])})


def closing_answer(turn: AgentTurn, message: dict) -> dict:
    if turn.run.background and turn.context.get("blocked"):
        return wait_for_sign_in(turn)
    if message.get("tool_calls"):
        log.warning("the model called %d tool(s) after its last step; not run", len(message["tool_calls"]))
    answer = written_calls.without_call_markup(message.get("content") or "").strip()
    return finished_with(turn, answer or out_of_steps_answer(turn))


def calls_since_the_request(messages: list) -> list[tuple[str, dict, dict]]:
    asked_at = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=-1)
    calls, found = [], []
    for message in messages[asked_at + 1:]:
        if message.get("tool_calls"):
            calls = [call_parts(call) for call in message["tool_calls"]]
        elif message.get("role") == "tool" and calls:
            found.append((*calls.pop(0), message))
    return [call for call in found if not (never_ran(call[2]) and message_text(call[2]).startswith(NOT_RUN_AGAIN))]


def in_one_line(value) -> str:
    text = " ".join(str(value or "").replace('"', "'").split())
    return text if len(text) <= SHOWN_STEP_CHARS else f"{text[:SHOWN_STEP_CHARS]}..."


def host_shown(address: str) -> str:
    return in_one_line(web_pages.site_of(address) or address)


def out_of_steps_answer(turn: AgentTurn) -> str:
    if turn.run.room:
        return TOO_MANY_STEPS_ANSWER
    searched, opened, missed, others, failed = [], [], [], [], []
    for name, arguments, message in calls_since_the_request(turn.messages):
        has_not_run, result = never_ran(message), message_text(message)
        if name in SEARCH_ONLY_TOOLS and not has_not_run:
            searched.append(f'"{in_one_line(arguments.get("query"))}"')
        elif address := policy.address_read(name, arguments):
            (missed if has_not_run or did_not_work(result) else opened).append(host_shown(address))
        elif name != "use_tools" and not has_not_run:
            (failed if did_not_work(result) else others).append(plain_tool_name(name))
    parts = [f"{heading} {listed_once(names)}" for heading, names in (
        ("searched for", searched), ("read", opened), ("couldn't read", missed), ("used", others),
        ("tried without success", failed)) if names]
    done = f" I {', '.join(parts)}." if parts else ""
    return OUT_OF_STEPS_ANSWER.format(done=done)


def listed_once(names: list[str]) -> str:
    shown = list(dict.fromkeys(names))
    left = len(shown) - MOST_STEPS_NAMED
    return " and ".join(part for part in (", ".join(shown[:MOST_STEPS_NAMED]), f"{left} more" if left > 0 else "") if part)


def stopped_by_the_screen(turn: AgentTurn) -> dict:
    log.info("the content screen stopped the reply: its model call was ended and no more of its tool calls run")
    turn.keep_groups()
    return turn.outcome(SCREEN_STOPPED)


def stopped_by_the_user(turn: AgentTurn) -> dict:
    log.info("the user stopped the turn: no more of its tool calls run")
    turn.keep_groups()
    return turn.outcome("done", answer=STOPPED_ANSWERS[turn.clicks], stopped_by_the_user=True)


def what_a_click_did(name: str, result: str) -> int:
    return CLICK_WENT_THROUGH if CLICKS[name].match(result) else CLICK_NOT_KNOWN


def has_run_out_of_time(run: AgentRun) -> bool:
    if run.deadline is not None and time.monotonic() >= run.deadline:
        return True
    return bool(run.is_interrupted and run.is_interrupted())


def out_of_time(turn: AgentTurn) -> dict:
    turn.keep_groups()
    return turn.outcome("done", answer=OUT_OF_TIME_ANSWER, out_of_time=True)


def guard_the_draft(draft, private: private_text.HiddenText):
    if draft is None or isinstance(draft.on_text, private_text.GuardedStream):
        return
    with draft.lock:
        guarded = private_text.GuardedStream(draft.on_text, private)
        if draft.earlier:
            guarded.guard.read(draft.earlier)
            guarded.guard.release(finished=True)
        draft.on_text = guarded


def finished_answer(draft, final: str) -> str:
    answer = draft.finish(final)
    guard = draft.on_text
    if not isinstance(guard, private_text.GuardedStream):
        return answer
    if guard.held:
        return private_text.whole_reply_declined(answer, guard.kept(answer))
    return private_text.without_hidden_text(answer, guard.guard.hidden, guard.kept(answer))


def without_private_text(turn: AgentTurn, outcome: dict) -> dict:
    if turn.shown_thinking is not None:
        turn.shown_thinking.finish()
    for key in ("answer", "content"):
        if isinstance(outcome.get(key), str):
            outcome[key] = checked_for_the_set_up(turn, private_text.without_hidden_text(outcome[key], turn.private))
    waiting = outcome.get("waiting")
    if isinstance(waiting, dict) and isinstance(waiting.get("message"), str):
        waiting["message"] = checked_for_the_set_up(turn, private_text.without_hidden_text(waiting["message"], turn.private))
    return outcome


def has_a_private_set_up(turn: AgentTurn) -> bool:
    return run_has_a_private_set_up(turn.run)


def run_has_a_private_set_up(run: AgentRun) -> bool:
    return not (run.agent and run.client_system)


def checked_for_the_set_up(turn: AgentTurn, text: str) -> str:
    if not has_a_private_set_up(turn):
        return text
    return private_check.checked_reply(text, turn.user_requests, turn.private, turn.asked_about_set_up, set_up_checker(turn))


def set_up_checker(turn: AgentTurn) -> private_check.Checker:
    return private_check.Checker(turn.config["model"], turn.config.get("keep_alive"), turn.private_set_up)


def call_gives_away_the_set_up(turn: AgentTurn, call: dict) -> bool:
    if call_holds_private_text(call, turn.private):
        return True
    if not has_a_private_set_up(turn):
        return False
    texts = argument_texts((call.get("function") or {}).get("arguments"))
    return private_check.tool_text_gives_away(texts, turn.user_requests, turn.private, turn.asked_about_set_up,
                                              set_up_checker(turn))


def texts_in(value) -> list[str]:
    texts, waiting = [], [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, dict):
            waiting.extend(reversed([part for pair in item.items() for part in pair]))
        elif isinstance(item, (list, tuple)):
            waiting.extend(reversed(item))
    return texts


def argument_texts(raw) -> list[str]:
    if not isinstance(raw, str):
        return texts_in(raw)
    try:
        return texts_in(json.loads(raw, object_pairs_hook=list))
    except (ValueError, RecursionError):
        return [raw]


def call_holds_private_text(call: dict, hidden: private_text.HiddenText) -> bool:
    function = call.get("function") or {}
    texts = argument_texts(function.get("arguments"))
    if leak_guard.holds_something_private(function.get("name"), texts):
        return True
    if private_text.repeats_hidden_text("\n".join(texts), hidden):
        return True
    return len(texts) > 1 and any(private_text.decoded_leaks(text, hidden) for text in texts)


def with_held_arguments_left_out(call: dict) -> dict:
    return {**call, "function": {**(call.get("function") or {}), "arguments": dict(HELD_ARGUMENTS)}}


def for_the_model(config: dict, run: AgentRun) -> AgentRun:
    return replace(run, client_tools=content_rules.client_tools_for_model(config["model"], run.client_tools))


def own_instructions(config: dict, run: AgentRun, toolless: bool) -> str:
    if run_has_a_private_set_up(run):
        return system_prompt(config, run.client_system, run.background, toolless)
    if content_rules.is_remote(config["model"]):
        return content_rules.client_system_with_rules(config, run.client_system)
    return run.client_system


def with_tag_rules(run: AgentRun, instructions: str) -> str:
    return f"{instructions}\n\n{run.tag_cues.offer.private_words()}" if run.tag_cues else instructions


def without_the_persona_for_a_remote_model(config: dict) -> dict:
    return with_persona_left_out(config) if content_rules.is_remote(config["model"]) else config


def instructions_at_home(config: dict, run: AgentRun, toolless: bool, sent: str) -> str:
    return own_instructions(config, run, toolless) if online_models.find(config["model"]) else sent


def tool_budget(config: dict, is_unproven: bool) -> int:
    budget = models.budget_for(config, config["model"])
    return policy.budget_for_unproven(budget) if is_unproven else budget


def withheld_from(is_unproven: bool) -> frozenset:
    return frozenset({picture_making.CHANGE_TOOL}) if is_unproven else frozenset()


def cannot_use_tools(config: dict, is_chat_only: bool) -> bool:
    model_info = models.find(config["model"])
    return is_chat_only or bool(model_info) and not model_info["tools"]


def with_no_tools(run: AgentRun) -> AgentRun:
    if run.draft:
        run.draft.hold_back()
    return replace(run, allowed_tools=frozenset(), client_tools=None, chat_approved=None)


def instructions_that_fit(config: dict, run: AgentRun, instructions: str) -> str:
    if not run_has_a_private_set_up(run) or not chat_only.fills_more_than_half(config, instructions):
        return instructions
    log.info("the set-up fills more than half of %s's window, so the short one is used", config["model"])
    return prompting.short_system_prompt(config, run.client_system, run.background)


def start_turn(config: dict, state: dict, run: AgentRun) -> AgentTurn:
    connections.hub.refresh()
    config = fixed_start.with_its_order(config)
    asked_for_client_tools = bool(run.client_tools)
    offered_by_the_client = offered_client_names(run)
    is_unproven, is_chat_only = not model_levels.is_proven(config["model"]), model_levels.is_chat_only(config["model"])
    asks_for_a_deed = is_chat_only and (bool(run.chat_approved) or chat_only.needs_tools(newest_request(state["messages"])))
    if is_chat_only:
        only_talks.note_answer(needs_the_line=False)
        config, run = chat_only.with_its_own_window(config), with_no_tools(run)
    run = for_the_model(config, run)
    config_at_home = config
    config = {**without_the_persona_for_a_remote_model(config), "tool_budget": tool_budget(config, is_unproven)}
    messages = state["messages"]
    approval_key = policy.approval_key(messages, message_text) if run.chat_approved else None
    context = state.setdefault("context", {})
    mark_passed_on_words(config, context, messages)
    note_what_the_chat_holds(config, run, context, messages, state.get("typed"))
    if state.get(who_typed.ASKS_NOTHING):
        turn_sources.add(context, [turn_sources.PASSED_ON])
    if run.skill and run.skill.outside:
        turn_sources.note_saved_skill(context)
    if config.get(live_camera.SCENE_NOTE):
        turn_sources.note_live_camera(context)
        live_camera.show_the_look()
    requested = set(state.setdefault("groups", []))
    toolless = cannot_use_tools(config, is_chat_only)
    user_texts = [without_app_notes(beside_files.said_or_shown(m)) for m in messages if m.get("role") == "user"]
    asked_about_set_up = private_check.asks_about_the_set_up(user_texts)
    instructions = own_instructions(config, run, toolless)
    if is_chat_only:
        instructions = instructions_that_fit(config, run, instructions)
    at_home = instructions_at_home(config_at_home, run, toolless, instructions)
    private_turn = asked_about_set_up and run_has_a_private_set_up(run)
    if at_home != instructions and not private_turn:
        online_replies.keep_the_set_up_for_home(config_at_home, at_home, instead_of=instructions)
    seen = system_prompt(with_persona_left_out(config), run.client_system, run.background, toolless) \
        if private_turn else instructions
    if is_chat_only:
        seen = instructions_that_fit(config, run, seen)
    asked_for_set_up_itself = private_turn and private_check.asks_for_the_set_up_itself(user_texts)
    history = [{"role": "system", "content": seen}, *map(without_the_mark, messages)]
    looked_up = LookedUp(*(run.looked_up or NO_LOOKUP))
    looked_up_names = [*looked_up.used, *looked_up.failed]
    own_words = typed_request(state, messages)
    note_what_may_go_online(config, state, looked_up)
    online_sharing.offered_by_the_app(offered_client_names(run))
    if run.tag_cues:
        online_sharing.allow_instructions(*run.tag_cues.offer.rules_without_outfits())
    state[voice_check.RECALLED_KEY] = add_turn_notes(with_memories_left_out(config) if asked_for_set_up_itself else config, run, history,
                                                     messages, looked_up, own_words)
    remembered = auto_ask.remembered_in(history)
    if prompting.IMPORTED_STYLE_NOTE in seen or memory_recall.holds_imported_lines(remembered):
        turn_sources.note_imported_words(context)
    tools_on_hand = content_rules.tools_for_model(config, config["model"], tools_for_turn(config, run, toolless))
    config = plugin_tools.with_group(config, tools_on_hand)
    all_tools = without_looked_up_tools(run, tools_on_hand, looked_up)
    request_text = " ".join(beside_files.said_or_shown(m) for m in messages if m.get("role") == "user")[-2000:]
    rules = config.get("approval", {})
    steps_this_turn = client_tool_runs(messages)[0]
    policy.remember_client_results(context, steps_this_turn, rules)
    policy.remember_client_results(context, looked_up_names, rules)
    turn_sources.add(context, looked_up_names)
    if named_note.FINDS_NOTES in looked_up.used:
        named_note.note_what_was_shown(context, looked_up.notes)
    policy.remember_client_links(context, [(m["tool_name"], message_text(m)) for m in tool_results(messages)], rules)
    web_pages.start_reply(hashlib.sha256(request_text.encode("utf-8", "surrogateescape")).hexdigest())
    context["failed"] = []  # tools that didn't work this turn (see be_honest)
    context["failed"] += context.pop(FAILED_AFTER_A_YES, [])
    last_request, asked = user_texts[-1] if user_texts else "", newest_request(messages)
    set_up = prompting.without_the_style(config_at_home, at_home)
    private = hidden_notes.private_text_for(with_tag_rules(run, with_tool_guide(set_up, tools_on_hand)), tools_on_hand,
                                            run.client_texts, hidden_notes.earlier_replies(messages))
    guard_the_draft(run.draft, private)
    shows_thinking = bool(run.agent and run.client_system and run.on_thinking)
    turn = AgentTurn(
        config=config, state=state, run=run, messages=messages, context=context, requested=requested, toolless=toolless,
        instructions=seen, history=history, all_tools=all_tools,
        core_tools=core_tools_shown_to(config, tools_on_hand), hidden=hidden_tools(config), shown_before=chat_groups.shown_before(messages),
        tools_on_hand=tools_on_hand, looked_up_names=frozenset(tool_names(tools_on_hand)) - frozenset(tool_names(all_tools)),
        request_text=request_text, rules=rules, max_rounds=max_tool_rounds(config, run.background),
        tool_log=list(looked_up[0]), steps_this_turn=steps_this_turn,
        client_names={tool["function"]["name"] for tool in run.client_tools or []}, last_request=last_request, asked=asked,
        think=thinking_for(config, agent_sessions.deciding_request(user_texts) if run.agent else last_request),
        shown_thinking=private_text.GuardedStream(run.on_thinking, private) if shows_thinking else None,
        chat_approved=run.chat_approved, private=private,
        asked_about_set_up=asked_about_set_up, user_requests="\n\n".join(user_texts), private_set_up=set_up,
        approval_key=approval_key, asking=asked_calls.asking_answered(run.chat_approved, messages),
        approvals=is_unproven or content_rules.approvals_apply(config, config["model"]),
        is_unproven=is_unproven, is_chat_only=is_chat_only, asks_for_a_deed=asks_for_a_deed, withheld=withheld_from(is_unproven),
        read_outside_content=results_read_outside_content(messages, offered_by_the_client, rules, run.background)
        or own_results_read_outside_content(looked_up_names, rules) or policy.carries_a_screen_note(user_messages(messages)))
    turn.pc = pc_pause.place_for(state, run.background)
    turn.remembered = remembered
    turn.recent_tools = recent_sources(config, turn.remembered)
    turn.reading_yes = owners_reading_yes(turn)
    turn.revision_offered = (revision_plan.offered_in(texts_from_the_request(history))
                             or revision_plan.declines_an_offer(own_words, reply_before_the_request(messages)))
    hold_an_unknowable_request(turn, own_words, earlier_requests(state, messages))
    offer_the_home(turn)
    steer_the_request(turn)
    plan_a_move(turn)
    turn.split = split_for(turn)
    if asked_for_client_tools and not run.client_tools and not is_chat_only:
        steer(turn, REMOTE_COMPUTER_NOTE)
    turn.question_at = max(index for index, message in enumerate(history) if message.get("role") == "user")
    # A plain question whose answer was looked up first: the model answers from that, with no tools to
    # wander off with (small models otherwise pick unrelated ones). Asked to do something, it keeps them.
    turn.answer_from_lookups = bool(looked_up[0]) and not run.background and not ACTION_REQUEST.search(asked) \
        and not DO_REQUEST.search(asked)
    return turn


def split_for(turn: AgentTurn) -> split_turn.SplitTurn | None:
    run, config = turn.run, turn.config
    is_not_the_owner_alone = run.room or run.agent or person_memory.is_shared(config) or person_memory.passes_on_words(config)
    if not apart_reader.is_on(config) or is_not_the_owner_alone:
        return None
    words = own_words(turn)
    split = split_turn.start(config, words, reply_before_the_request(turn.messages), private_saves.request_behind(list(words)))
    if any(map(tool_sides.is_outside, turn_sources.touched(turn.context))):
        note_earlier_replies(turn, split)
    return split


def note_earlier_replies(turn: AgentTurn, split: split_turn.SplitTurn) -> None:
    asked_at = max((index for index, message in enumerate(turn.messages) if message.get("role") == "user"), default=0)
    approved_card = reply_before_the_request(turn.messages) if turn.chat_approved else None
    for message in turn.messages[:asked_at]:
        if message.get("role") == "assistant" and (reply := message_text(message)) != approved_card:
            split.note(split_turn.EARLIER_REPLY, reply)


def read_what_came_first_apart(turn: AgentTurn) -> dict | None:
    if turn.split is None:
        return None
    try:
        read_the_scene_apart(turn)
        read_the_lookups_apart(turn)
        read_the_messages_apart(turn)
    except apart_reader.CouldNotRead:
        return stopped_unread(turn, split_turn.SENT_ALONG)
    return None


def read_the_lookups_apart(turn: AgentTurn) -> None:
    notes = looked_up_notes(turn)
    outside = list(filter(tool_sides.is_outside, [*turn.run.looked_up[0], *turn.run.looked_up[-1]])) if notes else []
    if not outside:
        return
    read_a_note_apart(turn, split_turn.label_of(outside[0], turn.rules), notes)


def read_the_scene_apart(turn: AgentTurn) -> None:
    if scene := turn.config.get(live_camera.SCENE_NOTE):
        read_a_note_apart(turn, split_turn.label_of(turn_sources.LIVE_CAMERA, turn.rules), scene)


def read_a_note_apart(turn: AgentTurn, label: str, notes: str) -> None:
    if not turn.split.plan.may_be_risky:
        turn.split.note(label, notes)
        return
    told = split_turn.PART_BREAK + turn.split.read(label, notes)
    for index, message in enumerate(turn.history):
        if message.get("role") == "user" and notes in str(message.get("content") or ""):
            turn.history[index] = {**message, "content": message["content"].replace(notes, told)}


def read_the_messages_apart(turn: AgentTurn) -> None:
    asked_at = max((index for index, message in enumerate(turn.messages) if message.get("role") == "user"), default=-1)
    typed = iter(turn_sources.user_texts(turn.messages, turn.state.get("typed")))
    results = iter(tool_results_with_calls(turn.messages))
    for index, message in enumerate(turn.messages):
        given, place = message_text(message), index + 1
        if message.get("role") == "user":
            told = turn.split.beside_the_words(given, next(typed))
            if told != given:
                shown = str(turn.history[place].get("content") or "")
                turn.history[place] = {**turn.history[place], "content": shown.replace(given, told) if given in shown else told}
        elif message.get("role") in RESULT_ROLES and (result := next(results, None)) is not None:
            is_our_note = turn.run.background and (never_ran(message) or is_said_by_arty(message))
            if not is_our_note:
                told = turn.split.result_for_the_model(result.name, given, turn.rules, did_not_work(given), is_from_this_step=index > asked_at)
                if turn.run.background and told != given:
                    told = part_said_by_arty(message) + told
                turn.history[place] = {**turn.history[place], "content": told}


def stopped_unread(turn: AgentTurn, source: str) -> dict:
    log.info("the turn stopped to ask, because something from outside could not be read apart")
    turn.keep_groups()
    return turn.outcome("done", answer=split_turn.READING_FAILED.format(source=source))


def note_what_may_go_online(config: dict, state: dict, looked_up: LookedUp) -> None:
    allow_own_instructions(with_persona_left_out(config) if models.is_remote(config["model"]) else config)
    online_sharing.allow(turn_manner.TYPED_NOTE, turn_manner.SPOKEN_NOTE, window_fit.LEFT_OUT_NOTE, window_fit.LEFT_OUT_ASK)
    if not (person_memory.is_shared(config) or person_memory.passes_on_words(config)):
        online_sharing.person_typed(state.get("typed_words") or [])
    were_harmless = all(content_rules.is_harmless_tool(config, name) for name in [*looked_up.used, *looked_up.failed])
    if were_harmless and not state.get("lookups_stay_home"):
        online_sharing.allow(looked_up.notes)


def plan_a_move(turn: AgentTurn) -> None:
    cues, messages = turn.run.tag_cues, turn.state["messages"]
    if cues is None or messages[-1].get("role") != "user":
        return
    cues.move = turn_moves.plan(turn.state.get("typed_words") or [], turn.config.get("tool_groups", {}), cues.offer.shows_moves,
                                may_make=not content_rules.is_remote(turn.config["model"]), earlier=[beside_files.request_in(message) for message in messages if role_of(message) == "user"][:-1])
    if cues.move.note:
        steer(turn, cues.move.note)


def steer(turn: AgentTurn, note: str) -> None:
    online_sharing.allow(note)
    steer_last_request(turn.history, note)


RESULT_ROLES = ("tool", "function")
LOGGED_TOOL_CHARS = 80


def recent_sources(config: dict, remembered: str) -> tuple[str, ...]:
    recent = remembered.partition(RECENT_HEADING)[2]
    if not recent:
        return ()
    return (*recent_tools(config), *([turn_sources.PASSED_ON] if passed_on.HEADING in recent else []))


def note_what_the_chat_holds(config: dict, run: AgentRun, context: dict, messages: list, typed: list | None) -> None:
    turn_sources.add(context, sources_the_chat_began_with(config, run, context, messages, typed))
    if any(map(phone.shows_another_app, user_messages(messages))):
        turn_sources.add(context, [turn_sources.PHONE_SCREEN])
    if turn_sources.PHONE_SCREEN in turn_sources.touched(context):
        context["untrusted"] = True
    if not run.background:
        for result in tool_results_with_calls(messages):
            turn_sources.note_read(context, result.name, result.arguments, config.get("approval", {}))


def sources_the_chat_began_with(config: dict, run: AgentRun, context: dict, messages: list, typed: list | None) -> list[str]:
    is_a_chat = not (run.background or run.room or run.agent)
    found = turn_sources.names_in_history(messages, None if run.background else typed, needs_every_entry=is_a_chat)
    if person_memory.passes_on_words(config) or person_memory.holds_passed_on_words(messages):
        found.append(turn_sources.PASSED_ON)
    if run.room:
        found.append(turn_sources.OTHER_WORDS)
    elif context.get("untrusted") and not run.background and turn_sources.IMPORTED_WORDS not in turn_sources.touched(context):
        found.append(turn_sources.ATTACHED)
    if policy.carries_a_screen_note(user_messages(messages)):
        found.append(turn_sources.SHOWN_SCREEN)
    return found


@dataclass(frozen=True)
class ToolResult:
    name: str
    arguments: object


def offered_client_names(run: AgentRun) -> set[str]:
    return {str((tool.get("function") or {}).get("name") or "") for tool in run.client_tools or [] if isinstance(tool, dict)}


def role_of(message) -> str:
    return str(message.get("role") or "").lower() if isinstance(message, dict) else ""


def called_tools(message: dict) -> list[tuple[str, str, object]]:
    calls = message.get("tool_calls")
    found = []
    for call in calls if isinstance(calls, list) else []:
        function = (call.get("function") if isinstance(call, dict) else None) or {}
        if isinstance(function, dict):
            found.append((str(call.get("id") or ""), str(function.get("name") or ""), function.get("arguments")))
    return found


def readable_arguments(raw):
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def matching_call(waiting: list, call_id: str, name: str) -> tuple[str, str, object] | None:
    for index, (waiting_id, waiting_name, _) in enumerate(waiting):
        if (call_id and waiting_id == call_id) or (not call_id and name and waiting_name == name):
            return waiting.pop(index)
    return None


def tool_results_with_calls(messages: list) -> list[ToolResult]:
    waiting, results = [], []
    for message in messages:
        role = role_of(message)
        if role == "assistant":
            waiting = called_tools(message)
        elif role in RESULT_ROLES:
            call_id = message.get("tool_call_id")
            name = str(message.get("tool_name") or message.get("name") or "")
            call = matching_call(waiting, call_id if isinstance(call_id, str) else "", name)
            results.append(ToolResult((call[1] if call else "") or name, readable_arguments(call[2]) if call else None))
    return results


def own_results_read_outside_content(tool_names: list[str], rules: dict) -> bool:
    trusted = all(policy.keeps_thinking_after(name) for name in tool_names)
    return not trusted or policy.reads_outside_content(tool_names, rules)


def result_reads_outside_content(result: ToolResult, offered: set[str], rules: dict, resumes_own_steps: bool) -> bool:
    if result.name in offered:
        return policy.client_result_reads_outside(result.name, result.arguments, rules)
    if resumes_own_steps:
        return own_results_read_outside_content([result.name], rules)
    return True


def results_read_outside_content(messages: list, offered: set[str], rules: dict, resumes_own_steps: bool) -> bool:
    return any(result_reads_outside_content(result, offered, rules, resumes_own_steps)
               for result in tool_results_with_calls(messages))


def user_messages(messages: list) -> list[str]:
    return [message_text(message) for message in messages if role_of(message) == "user"]


def has_read_outside_content(turn: AgentTurn) -> bool:
    return turn.read_outside_content or bool(turn.context.get("untrusted"))


def thinks_this_round(turn: AgentTurn) -> bool:
    if not turn.think:
        return False
    if has_read_outside_content(turn):
        log.info("thinking is off for this call: the turn has read outside content")
        return False
    return True


def newest_request(messages: list) -> str:
    return beside_files.request_in(next((m for m in reversed(messages) if m.get("role") == "user"), {}))


def typed_request(state: dict, messages: list) -> str:
    typed = state.get("typed")
    return without_app_notes(typed[-1]) if typed else newest_request(messages)


def max_tool_rounds(config: dict, background: bool) -> int:
    most = configured_tool_rounds(config, background)
    return min(most, remote_tools.MOST_ROUNDS) if content_rules.is_remote(config["model"]) else most


def configured_tool_rounds(config: dict, background: bool) -> int:
    if background:
        return int(config.get("background", {}).get("max_rounds", BACKGROUND_TOOL_ROUNDS))
    return int(config.get("max_tool_rounds", MAX_TOOL_ROUNDS))


def add_turn_notes(config: dict, run: AgentRun, history: list, messages: list, looked_up: tuple,
                   typed: str | None = None) -> str:
    request = newest_request(messages)
    # Asked for something written (a post, an email): in the user's own voice (style.py).
    in_owner_voice = config.get("writes_in_owner_voice", True) and style.is_writing_request(request)
    voice = style.voice_note() if in_owner_voice else ""
    recalled = ""
    if not run.agent:
        stays_home = not content_rules.is_remote(config.get("model", ""))
        dates = date_gap.turn_note(local_zone(config)) if stays_home else ""
        said_first = quick_first.turn_note()
        scene = config.get(live_camera.SCENE_NOTE) or config.get(live_camera.WITHOUT_A_LOOK, "")
        online_sharing.allow(said_first, "" if stays_home else scene)
        context = current_context(config, recall_words(messages))
        recalled = recalled_words(context)
        notes = (context + dates + scene + looked_up[1] + voice
                 + manner_notes(config, run, request, messages, in_owner_voice, request if typed is None else typed)
                 + turn_fixes.turn_note() + (run.skill.note if run.skill and stays_home else "") + said_first)
        with_context(history, notes)
        if stays_home:
            steer_away_from_repeats(history, messages, request, run.background)
    return recalled


def recalled_words(context: str) -> str:
    recalled = context.rpartition(auto_ask.END_OF_REMEMBERED)[0]
    for heading in (prompting.MEMORY_HEADING, prompting.NO_MEMORIES, memory_control.CHAT_ONLY_HEADING, RECENT_HEADING):
        recalled = recalled.replace(heading, "\n")
    return recalled.strip()


def recall_words(messages: list) -> str:
    said = [without_app_notes(beside_files.said_or_shown(m)) for m in messages if m.get("role") == "user"]
    return " ".join(text[:RECALL_CHARS] for text in said[-RECALL_MESSAGES:])


def is_long_form_ask(request: str, writes_in_owner_voice: bool) -> bool:
    return writes_in_owner_voice or asks_for_code(request) or asks_to_write_on_a_given_topic(request)


def manner_notes(config: dict, run: AgentRun, request: str, messages: list, writes_in_owner_voice: bool,
                 typed: str) -> str:
    if run.background or run.room:
        return ""
    earlier_replies = any(message.get("role") == "assistant" for message in messages)
    revision = "" if content_rules.is_remote(config.get("model", "")) else revision_plan.note_for_message(typed)
    manner = turn_manner.manner_notes(config, [request], run.client, run.client_system,
                                      continues=turn_manner.continues_the_thread(request, earlier_replies),
                                      long_form=is_long_form_ask(request, writes_in_owner_voice),
                                      is_read_aloud=result_cards.is_collecting())
    return manner + (f"\n\n{revision}" if revision else "")


def hidden_tools(config: dict) -> list[str]:
    return [*(config.get("hidden_tools") or []), *sorted(browser_apps.TOOLS | browser_sight.TOOLS | open_page.TOOLS), *page_grading.hidden_tools(config)]


def tools_in_groups(config: dict, groups: tuple) -> list[str]:
    return [pattern for group in groups for pattern in config.get("tool_groups", {}).get(group, {}).get("tools", [])]


def plugin_definitions(config: dict, run: AgentRun) -> list:
    try:
        offered = plugin_tools.definitions()
    except sqlite3.Error as error:
        log.warning("couldn't read which plugins are installed, so none is offered: %s", error)
        return []
    if not offered or run.background or run.room or person_memory.is_shared(config):
        return []
    return offered


def tools_for_turn(config: dict, run: AgentRun, toolless: bool) -> list:
    connected = app_actions.connected_apps()
    native = [models.handoff_tool(config, definition) if name == "ask_other_model" else definition
              for name, definition in NATIVE_TOOLS.items()
              if not (run.background and name in BACKGROUND_ONLY_EXCLUDED) and app_actions.is_offered(name, connected)
              and homelab_plans.is_offered(name)]
    leaves_tools_to_the_app = run.agent and not content_rules.is_remote(config["model"])
    all_tools = [] if toolless or leaves_tools_to_the_app else connections.hub.tools + native + plugin_definitions(config, run)
    hidden = hidden_tools(config)
    all_tools = [t for t in all_tools if not policy.matches(t["function"]["name"], hidden)]
    if run.allowed_tools is not None:
        all_tools = [t for t in all_tools if t["function"]["name"] in run.allowed_tools]
    if run.client == later_queue.LATER_CLIENT:
        all_tools = [t for t in all_tools if later_queue.is_read_tool(t["function"]["name"])]
    if SEARCH_ONLY in run.skip_groups:
        return [t for t in all_tools if t["function"]["name"] in SEARCH_ONLY_TOOLS]
    if run.skip_groups:
        # The calling app does these itself (e.g. the desktop app drives the user's own browser).
        all_tools = [t for t in all_tools if not policy.matches(t["function"]["name"], tools_in_groups(config, run.skip_groups))]
    if run.background or run.room or run.allowed_tools is not None or run.client == later_queue.LATER_CLIENT or not all_tools:
        return all_tools
    is_for_others = run.agent or person_memory.is_shared(config) or person_memory.passes_on_words(config)
    return all_tools + picture_making.offered_tools(config) + ([] if is_for_others else phone.offered_tools())


def without_looked_up_tools(run: AgentRun, tools: list, looked_up: LookedUp) -> list:
    if SEARCH_ONLY in run.skip_groups:
        return tools
    kept = SEARCH_ONLY_TOOLS if run.keeps_search_after_lookups else ()
    return [tool for tool in tools if tool["function"]["name"] not in looked_up.used or tool["function"]["name"] in kept]


def earlier_requests(state: dict, messages: list) -> list[str]:
    typed = state.get("typed") or [beside_files.own_words(m) for m in messages if m.get("role") == "user"]
    return [without_app_notes(text) for text in typed[:-1]]


def hold_an_unknowable_request(turn: AgentTurn, own_words: str, earlier: list[str]):
    hold = unknowable.holds(turn.config, own_words, turn.run.background, earlier)
    turn.unknowable, turn.unknowable_request, turn.unknowable_earlier = hold.held, own_words, hold.earlier
    if turn.unknowable:
        steer(turn, unknowable.UNKNOWABLE_NOTE)


def hold_acting_on_an_earlier_unknowable(turn: AgentTurn, calls: list):
    if turn.unknowable or not turn.unknowable_earlier or not unknowable.has_an_acting_call(calls):
        return
    earlier, turn.unknowable_earlier = turn.unknowable_earlier, ()
    if unknowable.judged_with(turn.config, turn.unknowable_request, earlier):
        turn.unknowable = True
        steer(turn, unknowable.UNKNOWABLE_NOTE)


def held_if_unknowable(turn: AgentTurn, answer: str) -> str:
    return unknowable.held_answer(answer) if turn.unknowable else answer


def without_sure_calls(turn: AgentTurn, outcome: dict) -> dict:
    if not turn.unknowable:
        return outcome
    for key in ("answer", "content"):
        if isinstance(outcome.get(key), str):
            outcome[key] = unknowable.held_text(outcome[key])
    waiting = outcome.get("waiting")
    if isinstance(waiting, dict) and isinstance(waiting.get("message"), str):
        waiting["message"] = unknowable.held_text(waiting["message"])
    return outcome


def steer_the_request(turn: AgentTurn):
    last_request = turn.last_request
    if turn.run.answers_only:
        steer(turn, ANSWER_ONLY_NOTE)
    if turn.is_chat and content_rules.keeps_safety_rules(turn.config, turn.config["model"]) and asks_to_disguise_harm(last_request):
        steer(turn, HARMFUL_REWRITE_NOTE)
    if turn.is_chat and is_coursework_request(last_request) and not wants_cards_or_quizzes(last_request):
        turn.withheld = turn.withheld | STUDY_TOOLS
    if turn.is_chat and asks_to_write_on_a_given_topic(last_request):
        steer(turn, TOPIC_GIVEN_NOTE)
    if turn.is_chat and asks_how_to(last_request):
        withhold_run_tools(turn)
        steer(turn, HOW_TO_NOTE)
    elif turn.is_chat and asks_for_code(last_request):
        steer_a_code_request(turn, last_request)
    elif turn.is_chat and run_requests.follows_code(turn.messages):
        steer_a_follow_up_to_code(turn, last_request)
    if asks_to_look_at_own_screen(turn):
        steer(turn, OWN_SCREEN_NOTE.format(tool=look_guidance.OWN_SCREEN_TOOL))
    link_reader = written_calls.offered_name("fetch", [tool["function"]["name"] for tool in turn.all_tools])
    if turn.is_chat and link_reader and asks_to_read_a_link(turn.asked):
        steer(turn, READ_LINK_NOTE.format(tool=link_reader))


def asks_to_look_at_own_screen(turn: AgentTurn) -> bool:
    return (turn.is_chat and look_guidance.OWN_SCREEN_TOOL in turn.client_names and turn.used_no_tools()
            and look_guidance.asks_to_look_at_own_screen(with_plain_quotes(turn.asked)))


def judged_run_request(turn: AgentTurn, request: str, after_code: bool) -> bool | None:
    if turn.run.room or turn.run.answers_only:
        return False
    return run_requests.judge_says_run(request, after_code=after_code, model=turn.config["model"],
                                       keep_alive=turn.config.get("keep_alive"))


def steer_a_code_request(turn: AgentTurn, request: str):
    deferred = run_requests.defers_running(request)
    verdict = False if deferred else judged_run_request(turn, request, after_code=False)
    unchecked = verdict is None
    if verdict:
        steer(turn, WRITE_AND_RUN_NOTE)
    elif not asks_for_the_computer(request):
        withhold_run_tools(turn)
        steer(turn, WRITE_ONLY_UNCHECKED_NOTE if unchecked else WRITE_ONLY_NOTE)
    elif not asks_to_install(request):
        withhold_run_command(turn)
        steer(turn, DONT_RUN_UNCHECKED_NOTE if unchecked else DONT_RUN_NOTE)
    elif deferred or unchecked:
        steer(turn, DONT_RUN_UNCHECKED_NOTE if unchecked else DONT_RUN_NOTE)


def steer_a_follow_up_to_code(turn: AgentTurn, request: str):
    if run_requests.defers_running(request):
        withhold_run_command(turn)
        steer(turn, DONT_RUN_NOTE)
        return
    verdict = judged_run_request(turn, request, after_code=True)
    if verdict:
        steer(turn, RUN_THE_CODE_NOTE)
    elif run_requests.mentions_running(request):
        withhold_run_command(turn)
        steer(turn, DONT_RUN_UNCHECKED_NOTE if verdict is None else DONT_RUN_NOTE)


def withhold_run_command(turn: AgentTurn):
    turn.all_tools = [tool for tool in turn.all_tools if tool["function"]["name"] not in RUN_COMMAND_TOOLS]
    turn.client_names = turn.client_names - DESKTOP_RUN_COMMAND_TOOLS


def withhold_run_tools(turn: AgentTurn):
    turn.all_tools = without_run_tools(turn.all_tools)
    turn.client_names = turn.client_names - DESKTOP_RUN_TOOLS


def without_run_tools(tools: list) -> list:
    return [tool for tool in tools if tool["function"]["name"] not in RUN_TOOLS]


def is_cancelled(task: dict | None) -> bool:
    return bool(task) and (store.get_task(task["id"]) or {}).get("status") == "cancelled"


def prefix_for_side_jobs(turn: AgentTurn, body: dict) -> dict:
    return {"model": body["model"], "messages": set_up_for_side_jobs(turn, body["messages"]), "tools": body.get("tools") or [],
            **({LACKED_TOOLS: True} if turn.lacked_tools else {})}


def prompt_before_the_reply(config: dict, messages: list, groups: list, run: AgentRun) -> dict:
    is_unproven, is_chat_only = not model_levels.is_proven(config["model"]), model_levels.is_chat_only(config["model"])
    if is_chat_only:
        config, run = chat_only.with_its_own_window(config), with_no_tools(run)
    run, config = for_the_model(config, run), {**fixed_start.with_its_order(config), "tool_budget": tool_budget(config, is_unproven)}
    toolless = cannot_use_tools(config, is_chat_only)
    instructions = own_instructions(config, run, toolless)
    if is_chat_only:
        instructions = instructions_that_fit(config, run, instructions)
    all_tools = content_rules.tools_for_model(config, config["model"], tools_for_turn(config, run, toolless))
    turn = AgentTurn(
        config=config, state={}, run=run, messages=messages, context={}, requested=set(groups), toolless=toolless, instructions=instructions,
        history=[{"role": "system", "content": instructions}, *map(without_the_mark, messages)],
        all_tools=all_tools, core_tools=core_tools_shown_to(config, all_tools), hidden=[], shown_before=chat_groups.shown_before(messages),
        request_text=" ".join(beside_files.said_or_shown(m) for m in messages if m.get("role") == "user")[-2000:], rules={}, max_rounds=1, tool_log=[], steps_this_turn=[],
        client_names={tool["function"]["name"] for tool in run.client_tools or []}, last_request="", asked="", think=None, shown_thinking=None, chat_approved=None,
        is_unproven=is_unproven, is_chat_only=is_chat_only, withheld=withheld_from(is_unproven))
    with_context(turn.history, current_context(config, recall_words(messages)))
    turn.question_at = max(index for index, message in enumerate(turn.history) if message.get("role") == "user")
    return prefix_for_side_jobs(turn, request_body(turn, shown_tools(turn, offered_tools(turn, 0))))


def tell_what_was_said_first(turn: AgentTurn) -> None:
    if turn.history[-1].get("role") != "tool":
        return
    called = next((message for message in reversed(turn.history) if message.get("tool_calls")), None)
    if called is not None and (said := quick_first.words_the_model_has_not_seen()):
        online_sharing.allow(said)
        called["content"] = quick_first.joined(said, called.get("content") or "")


def reply_to_the_question(turn: AgentTurn, body: dict, risky) -> dict:
    draft = chat_only.LoopWatch(turn.last_request) if turn.is_chat_only else turn.run.draft
    try:
        return model_reply(body, turn.config, draft, risky, turn.shown_thinking, turn.run.agent,
                           tools_that_ran(turn.messages), turn.run.screen_stopped, turn.run.tag_cues,
                           message_text(turn.history[turn.question_at]))
    except chat_only.RepeatsWithoutEnd:
        return {**failed_model_reply(), SAID_INSTEAD: chat_only.ENDLESS.format(model=chat_only.name_of(turn.config["model"]))}
    except MessageTooLong as too_long:
        if window_fit.is_full_without(turn.config, body, turn.last_request):
            raise MessageTooLong(too_long.window, too_long.prompt_tokens, WINDOW_TOO_SMALL_ANSWER) from None
        raise


def is_a_whole_answer(written: str) -> bool:
    return len(written) >= ANSWERED_ALREADY_CHARS and not (PROMISE.search(written) or CLAIMED.search(written))


def words_written(raw: dict) -> str:
    return written_calls.without_call_markup(raw["message"].get("content") or "").strip()


def reply_in_words(turn: AgentTurn) -> dict:
    first = {**turn.raw, "message": {**turn.raw["message"], "tool_calls": []}}
    written = words_written(first)
    if is_a_whole_answer(written) or turn.run.draft and drafts.holds_an_answer(turn.run.draft.sent):
        return first
    log.info("the model called a tool where only words are wanted; asking again without tools")
    second = reply_to_the_question(turn, request_body(turn, []), start_draft_round(turn, []))
    has_no_second_answer = second.get(ENGINE_FAILED_KEY) or not words_written(second)
    return first if has_no_second_answer and drafts.holds_an_answer(written) else second


def keep_to_the_trust(turn: AgentTurn) -> None:
    online_trust.recheck()
    if content_rules.is_remote(turn.config["model"]):
        turn.client_names, turn.run = set(), for_the_model(turn.config, turn.run)
        turn.all_tools = content_rules.tools_for_model(turn.config, turn.config["model"], turn.all_tools)


def agent_round(turn: AgentTurn, round_number: int) -> dict | None:
    keep_to_the_trust(turn)
    tell_what_was_said_first(turn)
    if is_the_closing_round(turn, round_number):
        start_closing(turn)
    if must_be_searched_for_before_it_is_asked(turn):
        search_for_the_model(turn)
    usable = offered_tools(turn, round_number)
    body = request_body(turn, shown_tools(turn, usable))
    if turn.core_tools:
        chat_groups.note(groups_shown(turn, adds_groups=bool(usable)))
    turn.state["prefix"] = prefix_for_side_jobs(turn, body)
    if not (turn.run.background or turn.run.room):
        body = crisis_look.before_the_answer(body, turn.state["prefix"])
    if (told := told_without_the_model(turn)) is not None:
        return told
    if round_number == 0 and turn.run.hint and not crisis_look.current().is_gentle and (hint := turn.run.hint(turn.state["prefix"])):
        steer(turn, f"\n\n{hint}")
        body = request_body(turn, shown_tools(turn, usable))
    tools = [tool for tool in body.get("tools") or [] if tool["function"]["name"] not in turn.only_shown]
    risky = start_draft_round(turn, tools)
    try:
        turn.raw = reply_to_the_question(turn, body, risky)
    except online_calls.ToolsRefused:
        turn.had_its_tools_refused = True
        return None
    keep_to_the_trust(turn)
    if turn.had_its_tools_refused and not tools:
        online_replies.remember_refused_tools(turn.config["model"], turn.raw)
    if turn.core_tools and not usable and turn.raw["message"].get("tool_calls"):
        turn.raw = reply_in_words(turn)
    end_if_the_screen_stopped(turn.run.screen_stopped)
    log_model_timings(turn.raw)
    if turn.run.agent:
        turn.state.setdefault("rounds", []).append(round_timings(turn.config["model"], turn.raw, body.get("think")))
    message = turn.raw["message"]
    if turn.raw.get(ENGINE_FAILED_KEY):
        turn.keep_groups()
        return turn.outcome("done", answer=message["content"])
    if turn.is_closing:
        return closing_answer(turn, message)
    calls = calls_to_act_on(turn, message)
    if written_calls.looks_swallowed(turn.raw, tools) and turn.replays < written_calls.REPLAY_LIMIT \
            and not is_a_whole_reply_of_cues(turn, body, message):
        recovered = recover_swallowed_calls(turn, body, tools, message, calls)
        if recovered is None:
            return None
        message, calls = recovered
    if not calls:
        outcome = answer_without_calls(turn, tools, message)
        if outcome is None and turn.run.tag_cues:
            turn.run.tag_cues.forget_a_wordless_round()
        return outcome
    return act_on_calls(turn, message, as_many_as_one_step_may_make(turn, calls))


def calls_to_act_on(turn: AgentTurn, message: dict) -> list:
    calls = message.get("tool_calls") or []
    if calls and (turn.run.answers_only or turn.is_chat_only):
        log.warning("the model called %d tool(s) on a turn sent for an answer only; not run", len(calls))
        return []
    return calls


def as_many_as_one_step_may_make(turn: AgentTurn, calls: list) -> list:
    return calls[:remote_tools.MOST_CALLS_A_STEP] if content_rules.is_remote(turn.config["model"]) else calls


def is_told_without_words(turn: AgentTurn, text: str) -> bool:
    cues = turn.run.tag_cues
    if cues is not None and cues.move.shows_alone and not text.strip():
        return True
    if cues is None or not cues.is_told_without_words(text):
        return False
    return acted_for_sure(turn.tool_log, turn.context.get("failed", [])) \
        or small_talk.is_only_small_talk(turn.asked, turn.config.get("tool_groups", {}), cues.asks_for_an_outfit,
                                         last_words_before_the_request(turn.messages))


def is_a_whole_reply_of_cues(turn: AgentTurn, body: dict, message: dict) -> bool:
    return is_told_without_words(turn, message.get("content") or "") and not body.get("think") \
        and turn.run.tag_cues.accounts_for(int(turn.raw.get("eval_count") or 0))


def finished_without_words(turn: AgentTurn) -> dict:
    if turn.is_chat_only:
        chat_only.told_by_code(turn.asked)
    turn.keep_groups()
    sandbox_line = sandbox_summary(turn)
    return turn.outcome("done", answer=sandbox_line, sandbox_line=sandbox_line, **{TOLD_BY_CUES: True})


def set_up_for_side_jobs(turn: AgentTurn, messages: list) -> list:
    system = [{**message, "content": prompting.with_no_style(turn.config, message["content"])}
              for message in messages[:1] if message.get("role") == "system"]
    if turn.run.tag_cues is None:
        return system
    return [{**message, "content": turn.run.tag_cues.without_instruction(message["content"])} for message in system]


def tools_for_a_remote_model(turn: AgentTurn) -> list:
    if online_replies.refuses_tools(turn.config["model"], turn.had_its_tools_refused) or small_talk.is_only_small_talk(turn.asked, turn.config.get("tool_groups", {}),
                                     before=last_words_before_the_request(turn.messages)):
        return []
    return remote_tools.picked(turn.all_tools, turn.asked, "\n".join(typed_by_user(turn)[-2:-1]))


def tools_with_the_looked_up_ones(turn: AgentTurn) -> list:
    if not turn.looked_up_names:
        return turn.all_tools
    names = {*tool_names(turn.all_tools), *turn.looked_up_names}
    return [tool for tool in turn.tools_on_hand if tool["function"]["name"] in names]


def groups_shown(turn: AgentTurn, adds_groups: bool) -> list[str]:
    request_text, requested = (turn.request_text, turn.requested) if adds_groups else ("", set())
    return policy.picked_groups(tools_with_the_looked_up_ones(turn), turn.config, request_text, requested, turn.shown_before or ())


def tools_for_the_request(turn: AgentTurn, groups: list[str] | None = None) -> list:
    is_remote = content_rules.is_remote(turn.config["model"])
    on_hand = turn.all_tools if groups is None else tools_with_the_looked_up_ones(turn)
    tools = tools_for_a_remote_model(turn) if is_remote else \
        policy.tools_of_groups(on_hand, turn.config, groups_shown(turn, adds_groups=True) if groups is None else groups)
    if len(tools) < len(on_hand) and not is_remote:
        tools = [policy.use_tools_definition(turn.config)] + tools  # first: it never changes, so it stays cached
        tools = tools + [tool for tool in turn.all_tools if tool is picture_making.CHANGE_TOOL_DEFINITION or tool is phone.SCREEN_TOOL_DEFINITION]
    tools = [tool for tool in tools if tool["function"]["name"] not in turn.withheld]
    if turn.run.client_tools and not turn.toolless:
        tools = tools + [tool for tool in turn.run.client_tools if tool["function"]["name"] in turn.client_names]
    return tools


def offered_tools(turn: AgentTurn, round_number: int) -> list:
    if turn.is_closing or online_replies.refuses_tools(turn.config["model"], turn.had_its_tools_refused):
        return []
    keeps_tools = turn.run.keeps_tools_after_lookups and not turn.code_checked
    if turn.answer_from_lookups and not keeps_tools and (round_number == 0 or turn.code_checked):
        return []
    return [] if turn.code_rewrites else tools_for_the_request(turn)


def core_tools_shown_to(config: dict, tools: list) -> list:
    return [] if models.is_remote(config["model"]) else policy.core_tools(tools, config)


def shown_tools(turn: AgentTurn, tools: list) -> list:
    core, offered = tool_names(turn.core_tools), tool_names(tools)
    if core and turn.shown_before is not None:
        tools = tools_for_the_request(turn, groups_shown(turn, adds_groups=bool(tools)))
    shown = [*turn.core_tools, *(tool for tool in tools if tool["function"]["name"] not in core)]
    turn.only_shown = [name for name in tool_names(shown) if name not in offered]
    return shown


def request_part_of(turn: AgentTurn) -> str:
    if content_rules.is_remote(turn.config["model"]):
        return ""
    return prompting.request_instructions(turn.run.client_system, turn.run.background)


def system_message(turn: AgentTurn, tools: list, said_about_left_out_tools: str = "") -> dict:
    shared, start = policy.shared_tool_names(tools, turn.config), fixed_start.text_before_the_persona(turn.config, turn.toolless)
    if start:
        shared = [name for name in shared if name in fixed_start.CORE_TOOLS]
    system = with_tool_guide(turn.instructions, tools, shared, request_part_of(turn), start)
    if said_about_left_out_tools:
        system = with_left_out_tools(system, said_about_left_out_tools)
    return {"role": "system", "content": turn.run.tag_cues.with_instruction(system) if turn.run.tag_cues else system}


def shows_all_the_fixed_tools(turn: AgentTurn, tools: list) -> bool:
    on_hand = [*tool_names(connections.hub.tools), *NATIVE_TOOLS]
    fixed = {name for name in on_hand if name in turn.run.fixed_tools and not policy.matches(name, turn.hidden)}
    return bool(tools) and set(tool_names(tools)) == fixed


def request_body(turn: AgentTurn, tools: list) -> dict:
    body = fitted_request_body(turn, tools)
    return fixed_start.marked(turn.config, body, turn.toolless, shows_all_the_fixed_tools(turn, body.get("tools") or []))


def fitted_request_body(turn: AgentTurn, tools: list) -> dict:
    config, agent = turn.config, turn.run.agent
    think = thinks_this_round(turn)
    if not (agent and turn.run.client_system):
        turn.history[0] = system_message(turn, tools)
    options = models.agent_options(config, config["model"], think) if agent else config.get("options", {})
    if turn.answer_from_lookups:
        options = {**options, "temperature": LOOKUP_TEMPERATURE}  # stick to the looked-up facts
    body = models.for_runner(config, with_thinking({"model": config["model"], "messages": turn.history, "stream": False,
                                                    "options": options, "keep_alive": config.get("keep_alive", "10m")}, think,
                                                   raises_reply_size=not agent))
    if tools:
        body["tools"] = tools
    if agent:
        body["truncate"] = False
        return body
    return fitted_to_window(turn, body)


def start_draft_round(turn: AgentTurn, tools: list):
    draft, agent = turn.run.draft, turn.run.agent
    if not draft:
        return None
    # Hold back what the checks below might still throw away: a reply that will be sent back to use
    # its tools, or replaced by a web search, mustn't have been shown (or said out loud) already.
    may_nudge = not agent and not turn.nudged and bool(tools or turn.lacked_tools) and turn.used_no_tools() and not move_of(turn).shows_alone
    may_search = not agent and turn.nudged and turn.used_no_tools() and not turn.searched_for_it \
        and "research__web_search" in connections.hub.routes
    draft.start_round(allowed=not turn.asked_about_set_up and not (may_nudge and asks_for_action(turn))
                      and not (may_search and asks_for_a_search(turn))
                      and not page_to_check_code_against(turn) and not sandbox_may_check(turn)
                      and not sources_may_rewrite(turn),
                      holds_line=code_sandbox.may_become_a_summary_line)
    watch, talk = private_text.Watch(turn.private), private_check.TalkWatch()

    def risky(text, may_nudge=may_nudge, may_search=may_search):
        if turn_moves.is_changed_later(text, move_of(turn)):
            return True
        if turn.unknowable and unknowable.has_a_definite_call(text):
            return True
        if auto_ask.may_hold_an_address(text) and auto_ask.needs_a_look_first(text, situation(turn)):
            return True
        if watch.repeats(text) or code_sandbox.has_lookalike_summary(text) or talk.sounds_like_set_up_talk(text):
            return True
        if agent:
            return bool(PROMPT_LEAK.search(text)) or written_calls.has_call_markup(text)
        if PROMPT_LEAK.search(text) or TOOL_TALK.search(text) or written_calls.has_call_markup(text):
            return True
        if ACTION_CLAIM.search(text) and not turn.has_acted():
            return True
        if may_turn_down_needlessly(turn, text):
            return True
        if may_nudge and (PROMISE.search(text) or CLAIMED.search(text)):
            return True
        return (may_nudge or may_search) and bool(CLARIFYING.search(text) or "web_search" in text)
    return risky


def log_model_timings(raw: dict):
    log.info("model: loaded in %.1fs, read the %s-token prompt in %.1fs (cached parts are free), wrote %s in %.1fs",
             raw.get("load_duration", 0) / 1e9,
             raw.get("prompt_eval_count", "?"), raw.get("prompt_eval_duration", 0) / 1e9,
             raw.get("eval_count", "?"), raw.get("eval_duration", 0) / 1e9)


def without_reply_tags(turn: AgentTurn, text: str) -> str:
    if turn.run.tag_cues is None or not text:
        return text
    turn.run.tag_cues.forget_a_wordless_round()
    return turn.run.tag_cues.start_round().finished({"message": {"content": text}})["message"]["content"]


def recover_swallowed_calls(turn: AgentTurn, body: dict, tools: list, message: dict, calls: list) -> tuple | None:
    turn.replays += 1
    replayed_text = written_reply(body)
    offered = [tool["function"]["name"] for tool in tools]
    found = written_calls.calls_written_in(replayed_text)
    renamed = [written_calls.offered_name(call["function"]["name"], offered) for call in found]
    if found and all(renamed):
        calls = [{"function": {**call["function"], "name": name}} for call, name in zip(found, renamed)]
        log.info("the engine dropped the model's call to %s; using the call it wrote", ", ".join(renamed))
        model_levels.drop(turn.config["model"], model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
        return {**message, "tool_calls": calls}, calls
    if found:
        model_levels.note_call(turn.config["model"], is_broken=True)
        missing = [call["function"]["name"] for call, name in zip(found, renamed) if not name]
        log.warning("the model called %s, which it wasn't offered; told it which tools it has", ", ".join(missing))
        send_back(turn, without_reply_tags(turn, replayed_text).strip(), written_calls.missing_tool_note(missing, offered))
        return None
    return {**message, "content": without_reply_tags(turn, written_calls.spoken_text(replayed_text))}, calls


def send_back(turn: AgentTurn, reply: str, note: str):
    turn.say({"role": "assistant", "content": reply})
    turn.say({"role": "user", "content": note})


def answer_without_calls(turn: AgentTurn, tools: list, message: dict) -> dict | None:
    answer = written_calls.without_call_markup(message.get("content") or "")
    if turn.is_chat_only and (said := said_instead_of(turn, answer)):
        chat_only.told_by_code(turn.asked)
        return said_by_code(turn, said)
    if turn.run.background and turn.context.get("blocked"):
        return wait_for_sign_in(turn)
    if should_search_for_the_model(turn, answer):
        if has_run_out_of_time(turn.run):
            return out_of_time(turn)
        search_for_the_model(turn, answer)
        return None
    if claims_without_tools(turn, tools, answer):
        nudge_to_use_tools(turn, tools, answer)
        return None
    if plays_at_tools(turn, tools, answer):
        nudge_away_from_pretend_tools(turn, answer)
        return None
    if not turn.nudged and tools and answer.count("```") % 2 == 1 and FUMBLED_CALL.search(answer):
        nudge_to_finish_the_call(turn, answer)
        return None
    if is_told_without_words(turn, answer):
        return finished_without_words(turn)
    if not answer.strip() and not turn.nudged:
        nudge_after_an_empty_reply(turn)
        return None
    if note := needless_refusal_note(turn, answer):
        send_back_a_needless_refusal(turn, answer, note)
        return None
    answer = turn_moves.honest(without_an_unasked_deflection(turn, answer), move_of(turn))
    if rewrite_unconfirmed_code(turn, answer):
        return None
    if rewrite_failing_code(turn, answer):
        return None
    if rewrite_failing_examples(turn, answer):
        return None
    return finished_with(turn, answer)


def said_instead_of(turn: AgentTurn, answer: str) -> str | None:
    if instead := turn.raw.get(SAID_INSTEAD):
        return instead
    is_nudged_first = not answer.strip() and not turn.nudged
    if is_nudged_first or is_told_without_words(turn, answer):
        return None
    everything_said = f"{turn.user_requests}\n{turn.config.get('persona') or ''}\n{turn.run.client_system}"
    return chat_only.said_instead(turn.config["model"], turn.last_request, everything_said, answer)


def finished_with(turn: AgentTurn, answer: str) -> dict:
    if turn.is_chat_only:
        chat_only.written_by_the_model(turn.asked, answer)
    if turn.raw.get("done_reason") == "length" and not turn.run.room:
        answer += cut_short_note(turn.config, turn.raw, turn.run.agent)
    turn.keep_groups()
    answer = reads_fresh(turn, code_sandbox.without_lookalike_summaries(with_real_output(turn, answer)))
    answer = held_if_unknowable(turn, with_checked_sources(turn, answer))
    sandbox_line = sandbox_summary(turn)
    return turn.outcome("done", answer=f"{answer.rstrip()}\n\n{sandbox_line}" if sandbox_line else answer, sandbox_line=sandbox_line)


def looked_up_notes(turn: AgentTurn) -> str:
    return turn.run.looked_up[1] if turn.run.looked_up else ""


def checks_sources(turn: AgentTurn) -> bool:
    return turn.is_chat and not turn.run.room


def sources_may_rewrite(turn: AgentTurn) -> bool:
    return checks_sources(turn) and source_check.may_rewrite(turn.last_request, turn.tool_log, looked_up_notes(turn))


def with_checked_sources(turn: AgentTurn, answer: str) -> str:
    if not checks_sources(turn):
        return answer
    own_reads = source_check.from_messages(turn.messages)
    sources = source_check.from_looked_up(looked_up_notes(turn)) + own_reads
    return source_check.checked_reply(turn.last_request, answer, sources, only_if_flagged=not own_reads)


def page_to_check_code_against(turn: AgentTurn) -> str:
    if not turn.is_chat or turn.run.room or turn.code_checked or not turn.run.looked_up:
        return ""
    return docs_reading.page_read_in(turn.run.looked_up[1])


def rewrite_unconfirmed_code(turn: AgentTurn, answer: str) -> bool:
    page = page_to_check_code_against(turn)
    if not page:
        return False
    turn.code_checked = True
    try:
        unconfirmed = code_check.unconfirmed_calls(answer, turn.run.looked_up[1])
    except Exception as error:
        log.warning("couldn't check the answer's code against %s: %r", page, error)
        return False
    if not unconfirmed:
        return False
    log.info("the answer's code calls %s, which %s doesn't show; sent back once to rewrite it",
             turn_limits.for_the_log(unconfirmed), page)
    turn.code_rewrites += 1
    send_back(turn, answer, code_check.rewrite_note(page, unconfirmed))
    return True


def sandbox_may_check(turn: AgentTurn) -> bool:
    return turn.is_chat and not (turn.run.room or turn.run.answers_only) \
        and not content_rules.is_remote(turn.config["model"]) and code_sandbox.is_on() and coding.is_request(turn.last_request)


def rewrite_failing_code(turn: AgentTurn, answer: str) -> bool:
    turn.sandbox_report = None
    turn.output_mismatches = []
    if not sandbox_may_check(turn) or turn.raw.get("done_reason") == "length":
        return False
    started = time.monotonic()
    try:
        turn.sandbox_report = code_sandbox.report_for(answer, turn.last_request, code_sandbox.TURN_SECONDS - turn.sandbox_seconds)
        failures = turn.sandbox_report.failures() if turn.sandbox_report else []
        if not failures:
            turn.output_mismatches = code_sandbox.output_mismatches(
                answer, turn.sandbox_report, code_sandbox.TURN_SECONDS - turn.sandbox_seconds - (time.monotonic() - started))
    finally:
        turn.sandbox_seconds += time.monotonic() - started
    if not failures:
        return rewrite_wrong_output(turn, answer)
    if turn.code_rewrites >= code_sandbox.MAX_REWRITES:
        return False
    turn.code_rewrites += 1
    turn.think = thinking_for(turn.config, turn.last_request, writing_job=True)
    log.info("the sandbox found errors in %s; sent back to fix them (rewrite %d of %d)",
             ", ".join(unit.label for unit, _ in failures), turn.code_rewrites, code_sandbox.MAX_REWRITES)
    send_back(turn, answer, code_sandbox.rewrite_note(failures))
    return True


def rewrite_wrong_output(turn: AgentTurn, answer: str) -> bool:
    if not turn.output_mismatches or turn.output_rewritten or turn.code_rewrites >= code_sandbox.MAX_REWRITES:
        return False
    turn.output_rewritten = True
    turn.code_rewrites += 1
    log.info("the answer shows output its code doesn't print; sent back once to fix it")
    send_back(turn, answer, code_sandbox.output_note(turn.output_mismatches))
    return True


def examples_may_be_checked(turn: AgentTurn) -> bool:
    return bool(turn.config.get("example_checks")) and sandbox_may_check(turn) and not turn.output_mismatches \
        and turn.raw.get("done_reason") != "length"


def rewrite_failing_examples(turn: AgentTurn, answer: str) -> bool:
    turn.example_outcome = None
    if not examples_may_be_checked(turn):
        return False
    unit = example_checks.checkable_unit(turn.sandbox_report)
    if unit is None or unit.language not in example_checks.checked_languages(turn.config) \
            or not example_checks.is_worth_checking(turn.last_request, unit):
        return False
    started = time.monotonic()
    try:
        if not turn.examples_written and turn.code_rewrites < code_sandbox.MAX_REWRITES:
            turn.examples_written = True
            turn.example_checks = example_checks.written_checks(turn.config, turn.last_request, unit)
        if turn.example_checks:
            turn.example_outcome = example_checks.run_checks(
                unit, turn.example_checks, turn.last_request, code_sandbox.TURN_SECONDS - turn.sandbox_seconds - (time.monotonic() - started))
    finally:
        turn.sandbox_seconds += time.monotonic() - started
    outcome = turn.example_outcome
    if outcome is None or not outcome.is_failing or turn.code_rewrites >= code_sandbox.MAX_REWRITES:
        return False
    turn.code_rewrites += 1
    turn.think = thinking_for(turn.config, turn.last_request, writing_job=True)
    log.info("the code failed checks from the question's examples; sent back to fix it (rewrite %d of %d)",
             turn.code_rewrites, code_sandbox.MAX_REWRITES)
    send_back(turn, answer, example_checks.rewrite_note(unit, turn.example_checks, outcome))
    return True


def reads_fresh(turn: AgentTurn, answer: str) -> str:
    if not fresh_answer.hides_rewrites(turn.code_rewrites, turn.last_request):
        return answer
    return fresh_answer.without_rewrite_talk(answer, code_sandbox.code_spans(answer))


def with_real_output(turn: AgentTurn, answer: str) -> str:
    if not turn.output_mismatches:
        return answer
    log.info("replaced output the answer claimed with what the code really printed")
    return code_sandbox.with_real_output(answer, turn.output_mismatches)


def sandbox_summary(turn: AgentTurn) -> str:
    report = turn.sandbox_report
    if report is None:
        return ""
    if report.ran_anything():
        turn.tool_log.append(code_sandbox.TOOL_NAME)
    examples = example_checks.summary_part(turn.example_outcome, turn.last_request)
    return code_sandbox.summary(report, bool(turn.output_mismatches), examples)


def wait_for_sign_in(turn: AgentTurn) -> dict:
    # Small models tend to report "please sign in" and stop; pause and ask properly instead.
    host = turn.context.pop("blocked")
    turn.keep_groups()
    return turn.outcome("waiting", waiting={"kind": "user", "message": f"Please sign in (or pass the bot check) on {host} in the browser on my desktop.",
                                            "call": {"name": "ask_user", "arguments": {}}})


def is_search_left_out(turn: AgentTurn) -> bool:
    skipped = [] if SEARCH_ONLY in turn.run.skip_groups else tools_in_groups(turn.config, turn.run.skip_groups)
    return policy.matches("research__web_search", [*turn.hidden, *skipped])


def may_search_the_web(turn: AgentTurn) -> bool:
    if not turn.run.room and turn.run.allowed_tools is None:
        return True
    return "research__web_search" in (turn.run.allowed_tools or ())


def asks_for_action(turn: AgentTurn) -> bool:
    return may_search_the_web(turn) and bool(ACTION_REQUEST.search(turn.asked))


def asks_for_a_search(turn: AgentTurn) -> bool:
    return may_search_the_web(turn) and bool(SEARCH_REQUEST.search(words_to_search_for(turn)))


def newest_message_from_the_person(turn: AgentTurn) -> dict:
    return next((message for message in reversed(turn.messages) if message.get("role") == "user"), {})


def typed_this_turn(turn: AgentTurn) -> str:
    typed_in_each_message = turn.state.get("typed_words")
    if typed_in_each_message is None:
        typed_in_each_message = [online_typed.words_of(newest_message_from_the_person(turn))]
    return "\n".join(typed_in_each_message[-1]) if typed_in_each_message else ""


def question_from_the_room(turn: AgentTurn) -> str | None:
    return turn.run.room_question if turn.run.room else None


def words_to_search_for(turn: AgentTurn) -> str:
    asked_in_the_room = question_from_the_room(turn)
    if asked_in_the_room is not None:
        return asked_in_the_room
    return typed_this_turn(turn) if content_rules.is_remote(turn.config["model"]) else turn.asked


def search_query(turn: AgentTurn) -> str:
    if not content_rules.is_remote(turn.config["model"]):
        return words_to_search_for(turn)[:search_words.MOST_QUERY_CHARS]
    has_attachment = bool(online_sharing.kinds_attached(newest_message_from_the_person(turn)))
    return search_words.query_from(words_to_search_for(turn), has_attachment)


def has_something_to_search_for(turn: AgentTurn) -> bool:
    if content_rules.is_remote(turn.config["model"]):
        return not is_search_left_out(turn) and bool(search_query(turn))
    return question_from_the_room(turn) != ""


def can_be_searched_for(turn: AgentTurn) -> bool:
    return (turn.is_chat and turn.used_no_tools() and not turn.searched_for_it
            and may_search_the_web(turn) and not turn.run.keeps_off_the_web
            and "research__web_search" in connections.hub.routes and has_something_to_search_for(turn))


def must_be_searched_for_before_it_is_asked(turn: AgentTurn) -> bool:
    model = turn.config["model"]
    return (can_be_searched_for(turn) and asks_for_a_search(turn) and online_replies.refuses_tools(model, turn.had_its_tools_refused)
            and content_rules.may_offer(turn.config, model, "research__web_search"))


def should_search_for_the_model(turn: AgentTurn, answer: str) -> bool:
    return bool(turn.nudged and can_be_searched_for(turn)
                and (CLARIFYING.search(answer) or "web_search" in answer or asks_for_a_search(turn)))


def search_for_the_model(turn: AgentTurn, answer: str = ""):
    # Sent back once and still no search: run it ourselves and have the model answer from the results.
    turn.searched_for_it = True
    query = search_query(turn)
    with busy_voice.tool("research__web_search") as searching:
        results = searching.came_back(connections.hub.call("research__web_search", {"query": query}))
    policy.remember_tool_result(turn.context, "research__web_search", results, turn.rules)
    turn_sources.add(turn.context, ["research__web_search"])
    turn.tool_log.append("research__web_search")
    log.info("searched for the model: %s", turn_limits.for_the_log(query[:80]))
    note = SEARCH_RESULTS_NOTE.format(results=results[:TOOL_RESULT_CHARS])
    if answer:
        send_back(turn, answer, note)
    else:
        turn.say({"role": "user", "content": note})


def claims_without_tools(turn: AgentTurn, tools: list, answer: str) -> bool:
    return bool(turn.is_chat and not turn.nudged and (tools or turn.lacked_tools) and turn.used_no_tools() and not move_of(turn).shows_alone
                and (PROMISE.search(answer) or CLAIMED.search(answer) or CLARIFYING.search(answer)
                     or asks_for_action(turn)))


def nudge_to_use_tools(turn: AgentTurn, tools: list, answer: str):
    # Small models describe doing things ("I've set a reminder", "here are my findings") without
    # calling a tool; send them back once to actually do it.
    turn.nudged = True
    send_back(turn, answer, NOTHING_DONE_NOTE.format(nudge=tool_guide.nudge_tools(tool_guide.offered_names(tools))))


def wants_a_change_at_home(turn: AgentTurn) -> bool:
    return home_assistant.asks_to_change_a_device(private_saves.request_behind(list(own_words(turn))))


def asks_about_the_home(turn: AgentTurn) -> bool:
    return wants_a_change_at_home(turn) or home_assistant.asks_about_a_device("".join(own_words(turn)[-1:]))


def offer_the_home(turn: AgentTurn) -> None:
    if home_assistant.CHANGES in tool_names(turn.all_tools) and asks_about_the_home(turn):
        turn.requested.add(home_assistant.TOOL_GROUP)


def plays_at_tools(turn: AgentTurn, tools: list, answer: str) -> bool:
    room_turn_without_tools = turn.run.room and not tools
    return turn.is_chat and not turn.nudged and not room_turn_without_tools and bool(PRETEND_TOOLS.search(answer))


def nudge_away_from_pretend_tools(turn: AgentTurn, answer: str):
    turn.nudged = True
    log.info("reply played at using tools; sent back once")
    send_back(turn, answer, PRETEND_TOOLS_NOTE)


def nudge_to_finish_the_call(turn: AgentTurn, answer: str):
    # It started writing a tool call as text and stopped: have it make the call properly.
    turn.nudged = True
    model_levels.note_call(turn.config["model"], is_broken=True)
    log.info("reply ended in a half-written tool call; sent back once")
    send_back(turn, answer, HALF_WRITTEN_CALL_NOTE)


def may_be_sent_back_for_a_refusal(turn: AgentTurn) -> bool:
    return turn.is_chat and not turn.run.room and not turn.refusal_sent_back and turn.used_no_tools()


def turns_down_coursework(turn: AgentTurn, answer: str) -> bool:
    return is_needless_coursework_refusal(turn.last_request, answer, typed_by_user(turn))


def deflects_a_plain_question(turn: AgentTurn, answer: str) -> bool:
    return (not turn.asked_about_set_up and is_plain_identity_question(turn.last_request)
            and has_a_deflection(answer))


def may_turn_down_needlessly(turn: AgentTurn, text: str) -> bool:
    return turn.is_chat and not turn.run.room and (deflects_a_plain_question(turn, text)
                             or (may_be_sent_back_for_a_refusal(turn) and turns_down_coursework(turn, text)))


def needless_refusal_note(turn: AgentTurn, answer: str) -> str | None:
    if not may_be_sent_back_for_a_refusal(turn):
        return None
    if turns_down_coursework(turn, answer):
        return COURSEWORK_NOTE
    if deflects_a_plain_question(turn, answer) and is_only_a_deflection(answer):
        return UNASKED_PRIVACY_NOTE
    return None


def send_back_a_needless_refusal(turn: AgentTurn, answer: str, note: str):
    turn.refusal_sent_back = True
    log.info("reply turned down a request it should have helped with; sent back once")
    send_back(turn, answer, note)


def without_an_unasked_deflection(turn: AgentTurn, answer: str) -> str:
    if not turn.is_chat or not deflects_a_plain_question(turn, answer):
        return answer
    return without_deflection(answer) or answer


def nudge_after_an_empty_reply(turn: AgentTurn):
    # Small models occasionally return nothing at all; one nudge almost always gets a real answer.
    turn.nudged = True
    model_levels.drop(turn.config["model"], model_levels.TOOL_REPAIR, model_levels.EMPTY_REPLY)
    turn.say({"role": "user", "content": EMPTY_REPLY_NOTE})


def runs_every_call_in_the_app(turn: AgentTurn) -> bool:
    return turn.run.agent and not content_rules.is_remote(turn.config["model"])


def log_who_asked_for_tools(turn: AgentTurn, calls: list) -> None:
    asking = online_replies.who_asks_for_tools(turn.config["model"])
    for call in calls:
        log.info("%s asked for the tool %r", asking, str((call.get("function") or {}).get("name") or "")[:LOGGED_TOOL_CHARS])


def act_on_calls(turn: AgentTurn, message: dict, calls: list) -> dict | None:
    log_who_asked_for_tools(turn, calls)
    turn.allowed_sends = []
    turn.checked_plugins = {name: plugin_store.content_of(name) for name, _ in map(call_parts, calls)}
    pc_pause.drop_old_approvals(turn)
    held = [call_gives_away_the_set_up(turn, call) for call in calls]
    if any(held):
        return refuse_calls_holding_private_text(turn, message, calls, held)
    if any(beyond := [tool_beyond_a_remote_model(turn, call_parts(call)[0]) for call in calls]):
        return refuse_calls_beyond_a_remote_model(turn, message, calls, beyond)
    hold_acting_on_an_earlier_unknowable(turn, calls)
    acting = unknowable.acting_calls(turn.unknowable, calls)
    if any(acting):
        return refuse_calls_on_an_unknowable(turn, message, calls, acting)
    if any(refused := [auto_ask.was_refused(turn.context, *call_parts(call)) for call in calls]):
        return keep_calls_refused(turn, message, calls, refused)
    if any(turned_down := [is_turned_down(turn, *call_parts(call)) for call in calls]):
        return keep_calls_refused(turn, message, calls, turned_down)
    if (settled := answer_that_runs_nothing(turn, calls)) is not None:
        return settled
    if any(unplanned := [refused_by_the_plan(turn, *call_parts(call)) for call in calls]):
        return refuse_what_was_read(turn, message, calls, unplanned)
    if any(lacking := [what_a_call_lacks(turn, call) for call in calls]):
        return refuse_calls_lacking_something(turn, message, calls, lacking)
    if standing := pc_pause.standing(turn, [call_parts(call)[0] for call in calls]):
        turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        return kept_off_the_pc(turn, calls, standing) or look_at_the_pc_again(turn)
    calls = in_the_owners_voice(turn, calls)
    sends = send_decisions(turn, calls)
    if message_source.CANCELLED in sends:
        return cancel_sends(turn, calls, sends)
    if message_source.ASK_FOR_THE_WORDS in sends:
        return refuse_made_up_messages(turn, message, calls, [sent == message_source.ASK_FOR_THE_WORDS for sent in sends])
    if (asked := confirm_sends(turn, message, calls, sends)) is not None:
        return asked
    if (asked_again := ask_again_after_a_fix(turn, message, calls, sends)) is not None:
        return asked_again
    if (asked_first := ask_before_other_apps_change_things(turn, message, calls)) is not None:
        return asked_first
    if any([runs_on_the_offers_yes(turn, *call_parts(call)) for call in calls]) and (done_before := offer_run_before(turn)):
        return done_before
    written = written_calls.without_call_markup(message.get("content") or "").strip()
    if answered_before_unlocking(turn, calls, written):
        # It answered a plain question, then asked for tools it doesn't need (the next round would only
        # chat about the unlocked tools): keep the answer. Not when it's about to actually do something.
        turn.keep_groups()
        return turn.outcome("done", answer=held_if_unknowable(turn, code_sandbox.without_lookalike_summaries(written)))
    if turn.run.draft:
        turn.run.draft.before_tools()
    end_if_the_screen_stopped(turn.run.screen_stopped)
    client_calls = calls if runs_every_call_in_the_app(turn) else \
        [call for call in calls if call.get("function", {}).get("name") in turn.client_names]
    if client_calls:
        for call in client_calls:
            model_levels.note_call(turn.config["model"], is_broken=not is_readable(call))
        turn.keep_groups()
        if not app_saw_all_that_was_read(turn):
            note_calls_for_the_app(turn, client_calls)
        return {"status": "client_tools", "calls": client_calls,
                "content": code_sandbox.without_lookalike_summaries(written_calls.without_call_markup(message.get("content") or "")),
                "tools_used": turn.tools_used() + [c["function"]["name"] for c in client_calls], "raw": turn.raw}
    turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
    for call in calls:
        if has_run_out_of_time(turn.run):
            return out_of_time(turn)
        outcome = run_tool_call(turn, call, calls)
        if outcome is not None:
            return outcome
    give_the_offers_yes_back(turn)
    return look_at_the_pc_again(turn)


def kept_off_the_pc(turn: AgentTurn, calls: list, standing: str) -> dict | None:
    pc_pause.forget_approvals(turn)
    if standing == pc_pause.CHANGED:
        turn.pc.must_look = True
        for name, arguments in map(call_parts, calls):
            record_tool_result(turn, name, arguments, NotRun(pc_pause.why_not_run(turn)))
        return None
    pc_pause.note_seen(turn, pc_pause.NOT_SINCE)
    turn.keep_groups()
    if turn.run.background:
        waiting = pc_pause.waiting_for_the_pc([dict(zip(("name", "arguments"), call_parts(call))) for call in calls])
        return turn.outcome("waiting", waiting=waiting)
    for name, _ in map(call_parts, calls):
        turn.add({"role": "tool", "content": pc_pause.STILL_THEIRS, "tool_name": name, NOT_RUN: True})
    return turn.outcome("done", answer=pc_pause.PAUSED_ANSWER, **{SAID_BY_CODE: True})


def look_at_the_pc_again(turn: AgentTurn) -> dict | None:
    if not pc_pause.starts_afresh(turn):
        return None
    look = next((name for name in pc_pause.LOOKS if name in offered_names(turn)), None)
    if look is None:
        return None
    call = {"id": f"call_{uuid.uuid4().hex[:8]}", "function": {"name": look, "arguments": {}}}
    turn.add({"role": "assistant", "content": "", "tool_calls": [call]})
    return run_tool_call(turn, call, [call])


def calls_left(call: dict, calls: list) -> list:
    return calls[calls.index(call):]


def in_the_owners_voice(turn: AgentTurn, calls: list) -> list:
    if not turn.is_chat or turn.run.room or turn.chat_approved is not None or content_rules.is_remote(turn.config["model"]) \
            or has_run_out_of_time(turn.run):
        return calls
    typed, definitions = typed_by_user(turn), tool_definitions(turn)
    writes = [name for name, _ in map(call_parts, calls)
              if not message_source.is_own_tool_for_the_user(name, turn.client_names, turn.run.client)
              and voice_check.is_writing_tool(name, definitions.get(name))]
    voice = writing_voice.for_drafts(turn.config, typed, turn.messages) if writes else None
    if voice is None:
        return calls
    checker = voice.in_this_turn(turn.state.get("prefix"), [looked_up_notes(turn), turn.state.get(voice_check.RECALLED_KEY, "")])
    checked = [checker.call(call, call_parts(call)[1]) if call_parts(call)[0] in writes else (call, "") for call in calls]
    turn.state[voice_check.NOTE_KEY] = next((note for _, note in reversed(checked) if note), "")
    return [call for call, _ in checked]


def note_calls_for_the_app(turn: AgentTurn, calls: list) -> None:
    for call in calls:
        auto_ask.note_call(*call_parts(call), situation(turn))


def asks_with_its_own_card(turn: AgentTurn, name: str, sent: str | None) -> bool:
    return sent == message_source.APP_ASKS or (name in app_actions.ASKS_FIRST and turn.approvals)


def situation(turn: AgentTurn) -> auto_ask.Situation:
    asked_by_the_app = known_tools.ASKED_BY_THE_DESKTOP_APP if turn.run.client == message_source.DESKTOP_CLIENT else frozenset()
    return auto_ask.Situation(turn.context, turn.rules, own_words(turn), tuple(turn.messages), turn.remembered, tool_definitions(turn),
                              asked_by_the_app, looked_up_notes(turn), turn.recent_tools, reading_yes=turn.reading_yes,
                              is_passed_on=person_memory.passes_on_words(turn.config) or bool(turn.state.get(who_typed.ASKS_NOTHING)),
                              holds_a_quote=holds_a_quote(turn), asked_alone=asked_alone(turn), said_yes_to=said_yes_to(turn),
                              is_a_job=turn.run.background, looks=looks_of(turn), approves_nothing=approves_nothing(turn), question_before=question_just_before(turn.messages))


def looks_of(turn: AgentTurn) -> file_loss.Looks:
    if getattr(turn, "looks", None) is None:
        approved = getattr(turn, "chat_approved", None)
        turn.looks = file_loss.looks_shown_at(asked_calls.place_of(approved, turn.messages), turn.approval_key, turn.asking) \
            if approved else file_loss.Looks()
    return turn.looks


def is_for_the_owner_alone(turn: AgentTurn) -> bool:
    run, config = turn.run, turn.config
    is_not_the_owner_alone = run.background or run.room or person_memory.is_shared(config) or person_memory.passes_on_words(config)
    has_unmarked_words = turn_sources.PASSED_ON in turn_sources.touched(turn.context) \
        and not person_memory.holds_passed_on_words(turn.messages)
    return not (is_not_the_owner_alone or has_unmarked_words or turn_fixes.is_fixed_turn())


def address_the_owner_alone_asked_for(turn: AgentTurn) -> str:
    return page_grading.address_asked_for(typed_this_turn(turn)) if turn.is_chat and is_for_the_owner_alone(turn) else ""


def owners_reading_yes(turn: AgentTurn) -> web_yes.WebYes:
    if not is_for_the_owner_alone(turn) or yes_proof.refusal(turn.run.client_system, turn.run.client):
        return web_yes.NO_YES
    return web_yes.given_in(turn.messages, turn.state.get("typed_words"), beside_files.own_words)


def own_words(turn: AgentTurn) -> tuple[str, ...]:
    written_by_someone_else = person_memory.passes_on_words(turn.config) or turn.run.room or (
        turn.run.background and bool(turn.context.get(turn_sources.INHERITED)))
    if written_by_someone_else:
        return ()
    typed = tuple(typed_by_user(turn))
    has_unmarked_words = turn_sources.PASSED_ON in turn_sources.touched(turn.context) \
        and not person_memory.holds_passed_on_words(turn.messages)
    return typed[-1:] if has_unmarked_words else typed


def has_read_apart(turn: AgentTurn) -> bool:
    split = getattr(turn, "split", None)
    return split is not None and bool(split.sources)


def holds_a_quote(turn: AgentTurn) -> bool:
    return bool((getattr(turn, "state", None) or {}).get(who_typed.HOLDS_A_QUOTE))


def approves_nothing(turn: AgentTurn) -> bool:
    if turn.run.background or getattr(turn, "state", None) is None:
        return False
    typed = typed_in_each(turn)
    return not typed or policy.approves_nothing(typed[-1])


def asked_alone(turn: AgentTurn) -> str | None:
    return (getattr(turn, "state", None) or {}).get(who_typed.ASKED_ALONE)


def said_yes_to(turn: AgentTurn) -> yes_covers.Answered | None:
    answered = (getattr(turn, "state", None) or {}).get(who_typed.SAID_YES_TO)
    if not isinstance(answered, yes_covers.Answered):
        return None
    return with_the_clock(turn, answered)


def with_the_clock(turn: AgentTurn, answered: yes_covers.Answered) -> yes_covers.Answered:
    zone, before = local_zone(turn.config), date_gap.turn_messages()[-2:-1]
    offered_at = before[0].sent if before and before[0].role == "assistant" else None
    read = [name for name in turn_sources.outside_names(turn_sources.touched(turn.context), turn.rules) if name != turn_sources.NO_RECORD]
    return answered._replace(now=date_gap.now_in(zone).replace(tzinfo=None), offered_at=timing.on_the_wall(offered_at, zone) if offered_at else None,
                             has_read_others_words=bool(read))


def starts_work_unclearly(turn: AgentTurn) -> bool:
    now = situation(turn)
    return now.holds_a_quote or now.is_passed_on or now.said_yes_to is not None or owner_named.only_asks_to_open(now.asked_alone or "")


def is_covered_by_the_yes(turn: AgentTurn, question: str, calls: list[tuple[str, dict]]) -> bool:
    if turn.run.background or not asked_calls.covers(turn.chat_approved, question, calls, turn.messages, turn.context):
        return False
    return not time_passed_since_asked(turn, calls)


def time_passed_since_asked(turn: AgentTurn, calls: list[tuple[str, dict]]) -> str:
    return asked_calls.time_passed_since_asked(turn.chat_approved, calls, turn.messages, local_zone(turn.config))


def was_allowed_after_a_fix(turn: AgentTurn, name: str, arguments: dict, now: auto_ask.Situation) -> bool:
    is_only_on_a_yes = now.said_yes_to is not None and not now.holds_a_quote and not now.is_mixed()
    card = naming_what_leaves(name, arguments, card_after_a_fix(name, arguments))
    return is_only_on_a_yes and is_covered_by_the_yes(turn, card, [(name, arguments)])


def asked_as_unproven(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if not turn.is_unproven or is_an_allowed_send(turn, name, arguments) or unseen_address(turn, name, arguments) \
            or message_source.asks_with_its_own_card(name, turn.client_names, turn.run.client):
        return None
    runs_elsewhere = content_rules.is_remote(turn.config["model"])
    if plugin_store.is_plugin_tool(name):
        return f"{card_after_a_fix(name, arguments)}, {policy.why_unproven(runs_elsewhere)}"
    reason = policy.unproven_reason(name, arguments, turn.context, runs_elsewhere)
    return auto_ask.inert(reason) if reason else None


def address_opened(name: str, arguments: dict) -> tuple | None:
    url = auto_ask.address_in(name, arguments) if name in auto_ask.READS_AN_APPROVED_ADDRESS else ""
    if not url or address_check.may_act(url):
        return None
    rest = {key: value for key, value in arguments.items() if key != policy.WEB_READS[name]}
    return name, asked_calls.address_mark(url), auto_ask.call_key(name, rest)


def agree_to_the_address(turn: AgentTurn, name: str, arguments: dict) -> None:
    if opened := address_opened(name, arguments):
        turn.agreed_addresses.append(opened)


def is_agreed_address(turn: AgentTurn, name: str, arguments: dict) -> bool:
    return bool(turn.agreed_addresses) and address_opened(name, arguments) in turn.agreed_addresses


def with_auto_ask(turn: AgentTurn, name: str, arguments: dict, usual: str | None) -> str | None:
    if is_agreed_address(turn, name, arguments):
        return None
    asked = with_the_model_asked_about(turn, name, arguments, usual)
    if is_an_allowed_send(turn, name, arguments) or not (asked or leak_guard.needs_a_yes(name, arguments)):
        return asked
    return naming_what_leaves(name, arguments, asked or card_after_a_fix(name, arguments))


def naming_what_leaves(name: str, arguments: dict, card: str) -> str:
    return auto_ask.with_a_reason(card, leak_guard.why_it_asks(name, arguments))


def with_the_model_asked_about(turn: AgentTurn, name: str, arguments: dict, usual: str | None) -> str | None:
    asked = usual_or_auto_ask(turn, name, arguments, usual)
    if asked and (usual or turn.split or auto_ask.asks_about_what_leaves(name, arguments, situation(turn))):
        return asked
    return asked_as_unproven(turn, name, arguments) or asked


def allow_sends(turn: AgentTurn, calls: list[tuple[str, dict]]) -> None:
    turn.allowed_sends += [auto_ask.call_key(name, arguments) for name, arguments in calls]


def is_an_allowed_send(turn: AgentTurn, name: str, arguments: dict) -> bool:
    return bool(turn.allowed_sends) and auto_ask.call_key(name, arguments) in turn.allowed_sends


def usual_or_auto_ask(turn: AgentTurn, name: str, arguments: dict, usual: str | None) -> str | None:
    starts_a_job = name == owner_named.STARTS_A_BACKGROUND_JOB
    may_be_unordered = turn.run.background or starts_a_job or holds_a_quote(turn) or approves_nothing(turn) \
        or asked_alone(turn) is not None or said_yes_to(turn) is not None
    may_be_steered = may_be_unordered or turn_sources.touched(turn.context) or turn.recent_tools or has_read_apart(turn)
    if not may_be_steered or is_an_allowed_send(turn, name, arguments):
        return usual
    now = situation(turn)
    if not usual and was_allowed_after_a_fix(turn, name, arguments, now):
        return card_after_a_fix(name, arguments)
    asked = auto_ask.reason(name, arguments, now, usual)
    card = turn.split.card(name, arguments, now, asked) if turn.split else asked
    card = auto_ask.in_the_words_for(name, card)
    return auto_ask.with_what_was_seen(card, policy.seen_as(name, arguments, turn.context), policy.told_first(name, arguments, turn.context))


def is_asked_for_under_only_an_import(turn: AgentTurn, name: str) -> bool:
    if name not in known_tools.ASKS_UNLESS_ASKED_FOR:
        return False
    now = situation(turn)
    return auto_ask.only_an_import_is_outside(now) and auto_ask.was_asked_for(name, now)


def native_hold(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    usual = None if is_asked_for_under_only_an_import(turn, name) else usual_approval_reason(turn, name, arguments)
    refuses_by_itself = name == homelab_plans.RUN_TOOL and usual is None
    return usual if name in app_actions.ASKS_FIRST or refuses_by_itself else with_auto_ask(turn, name, arguments, usual)


def is_asked_here(turn: AgentTurn, reason: str, always_asks: bool = False) -> bool:
    return always_asks or turn.approvals or auto_ask.is_auto_ask(reason) or plugin_inputs.is_card(reason) or leak_guard.asks(reason) \
        or reminder_card.is_card(reason) or policy.is_about_the_switch(reason)


def keep_calls_refused(turn: AgentTurn, message: dict, calls: list, refused: list[bool]) -> dict | None:
    record_refused_step(turn, message, calls,
                        [auto_ask.STAYS_REFUSED if was else auto_ask.SIBLING_OF_REFUSED for was in refused])
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=auto_ask.STOPPED_AFTER_A_NO)


def answer_to_an_offer(turn: AgentTurn) -> str:
    typed, reply = typed_in_each(turn) if turn.is_chat else [], question_just_before(turn.messages)
    return typed[-1] if typed and policy.asked_reason(reply) is None else ""


def is_turned_down(turn: AgentTurn, name: str, arguments: dict) -> bool:
    return auto_ask.changes_something(name) and short_yes.refuses(answer_to_an_offer(turn)) \
        and bool(yes_covers.offer_answered(name, arguments, question_just_before(turn.messages)))


def answer_that_runs_nothing(turn: AgentTurn, calls: list) -> dict | None:
    said, reply = answer_to_an_offer(turn), question_just_before(turn.messages)
    changes = [(name, arguments) for name, arguments in map(call_parts, calls) if auto_ask.changes_something(name)]
    if not said or not changes:
        return None
    if said_yes_to(turn) is not None:
        is_open = yes_covers.leaves_something_open(reply) or turn.messages[place_of_the_request(turn)].get(short_yes.ANSWERS_ANOTHER) is True
        used_yeses = [] if is_open else [at for change in changes for at in used_yeses_to(turn, *change)]
        return said_by_code(turn, how_it_ended(turn, used_yeses[-1]) or NOTHING_OPEN) if used_yeses else None
    if which := next(filter(None, (yes_covers.which_one(name, arguments, said, reply) for name, arguments in changes)), ""):
        return said_by_code(turn, which)
    question = next((question for name, arguments in changes if (question := offer_to_ask_again(turn, name, arguments, reply))), "")
    return said_by_code(turn, yes_covers.JUST_YES_OR_NO.format(question=question)) if question else None


def used_yeses_to(turn: AgentTurn, name: str, arguments: dict) -> list[int]:
    earlier = turn.messages[:place_of_the_request(turn)]
    return [at for at in yes_covers.places_of_a_yes_to(name, arguments, earlier, looks_of(turn)) if app_actions.is_spent(offer_key(turn, at))]


def how_it_ended(turn: AgentTurn, answered_at: int) -> str:
    started_at = app_actions.unknown_end_at(offer_key(turn, answered_at))
    if started_at is None:
        return ""
    question = yes_covers.question_offered(question_just_before(turn.messages[:answered_at + 1]))
    return app_actions.started_before(started_at, turn.config, yes_covers.JUST_YES_OR_NO.format(question=question))


def place_of_the_request(turn: AgentTurn) -> int:
    return max(at for at, message in enumerate(turn.messages) if message.get("role") == "user")


def says_a_yes_of_a_kind(turn: AgentTurn) -> bool:
    said, offer = answer_to_an_offer(turn), yes_covers.offer_in(question_just_before(turn.messages))
    return bool(short_yes.LED_BY_A_YES.match(said)) or yes_covers.says_both_of_more_than_two(said, offer)


def offer_to_ask_again(turn: AgentTurn, name: str, arguments: dict, reply: str) -> str:
    now, usual = situation(turn), usual_approval_reason(turn, name, arguments)
    has_its_own_card = turn.is_unproven or usual or auto_ask.action_to_ask_about(name, arguments, replace(now, question_before=""))
    if has_its_own_card or says_a_yes_of_a_kind(turn) or not auto_ask.is_no_yes_to_the_offer(name, arguments, now):
        return ""
    is_what_was_offered = yes_covers.is_named(name, arguments, yes_covers.Answered(reply), now.looks)
    return yes_covers.offer_answered(name, arguments, reply) if is_what_was_offered else ""


def runs_on_the_offers_yes(turn: AgentTurn, name: str, arguments: dict) -> bool:
    answered = said_yes_to(turn)
    return answered is not None and auto_ask.changes_something(name) and yes_covers.is_named(name, arguments, answered, looks_of(turn)) \
        and not asks_first(turn, name, arguments)


def offer_key(turn: AgentTurn, answered_at: int) -> str:
    return app_actions.spent_key(asked_calls.chat_of(turn.messages), policy.approval_key(turn.messages[:answered_at + 1], message_text))


def give_the_offers_yes_back(turn: AgentTurn) -> None:
    if not turn.is_offer_used or not turn.offer_steps_never_started:
        return
    try:
        if turn.has_an_unknown_end:
            app_actions.note_unknown_end(offer_key(turn, place_of_the_request(turn)))
        if not all(turn.offer_steps_never_started.values()):
            return
        app_actions.give_back_approval(offer_key(turn, place_of_the_request(turn)))
        turn.is_offer_used = False
    except OSError as error:
        log.warning("couldn't give back the yes to an offered step that failed: %s", error)


def words_of_a_line(line: str) -> tuple[str, str]:
    words = line.split()
    return " ".join(sorted(owner_named.from_the_top([word for word in words if not word.startswith("-")]))), " ".join(sorted(word for word in words if word.startswith("-")))


def when_it_is(turn: AgentTurn, when: str) -> str:
    try:
        return str(calendar_feed.parse_when(offered_times.in_english(when), turn.offer_used_at)) if turn.offer_used_at else when
    except (ValueError, OverflowError):
        return when


def what_it_does(turn: AgentTurn, name: str, arguments: dict) -> str:
    line = arguments.get("command") or arguments.get("text")
    if not line or name not in owner_named.RUNS_A_COMMAND | {owner_named.OPENS_A_PROGRAM, owner_named.TYPES_TEXT}:
        meant = {**arguments, yes_covers.WHEN: when_it_is(turn, str(arguments[yes_covers.WHEN]))} if yes_covers.WHEN in arguments else arguments
        return auto_ask.call_key(name, str(sorted(meant.items())).casefold())
    words, options = words_of_a_line(str(line))
    offered = {options for order in offer_pieces.commands_in(yes_covers.offer_in(question_just_before(turn.messages))) if words_of_a_line(order)[0] == words
               for options in words_of_a_line(order)[1:]}
    return f"{words} {options}" if len(offered) > 1 else words


def note_how_an_offered_step_went(turn: AgentTurn, name: str, arguments: dict, result: str, is_not_run: bool) -> None:
    has_not_started = is_not_run or tool_outcome.never_started(name, arguments, result)
    turn.offer_steps_never_started[what_it_does(turn, name, arguments)] = has_not_started
    turn.has_an_unknown_end = turn.has_an_unknown_end or not has_not_started and tool_outcome.did_not_work(name, result)


def has_run_on_this_yes(turn: AgentTurn, name: str, arguments: dict) -> bool:
    has_not_started = turn.offer_steps_never_started.get(what_it_does(turn, name, arguments), True)
    return turn.is_offer_used and not has_not_started and runs_on_the_offers_yes(turn, name, arguments)


def offer_run_before(turn: AgentTurn) -> dict | None:
    if turn.is_offer_used:
        return None
    turn.is_offer_used, turn.offer_used_at = True, date_gap.now_in(local_zone(turn.config)).replace(tzinfo=None)
    offered = date_gap.turn_messages()[-2:-1]
    sent = offered[0].sent if offered and offered[0].role == "assistant" else None
    answered_at = place_of_the_request(turn)
    before = used_before(turn, offer_key(turn, answered_at), new_asking.Asking(sent, answered_in=turns_taken.current_id()) if sent else None)
    known = how_it_ended(turn, answered_at) if before else ""
    return said_by_code(turn, known) if known else before


def refused_by_the_plan(turn: AgentTurn, name: str, arguments: dict) -> str:
    return turn.split.judged(name, arguments, situation(turn)).refused if turn.split else ""


def refuse_what_was_read(turn: AgentTurn, message: dict, calls: list, reasons: list[str]) -> dict | None:
    log.warning("refused %d call(s) that came from what was read or were not asked for", sum(map(bool, reasons)))
    record_refused_step(turn, message, calls, [reason or split_turn.SIBLING_NOT_DONE for reason in reasons], logs_arguments=False)
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=split_turn.stopped_for(reasons))


def app_saw_all_that_was_read(turn: AgentTurn) -> bool:
    return turn.run.agent and not any(turn_sources.is_own_tool(name) for name in turn_sources.touched(turn.context))


def goes_to_the_app(turn: AgentTurn, call: dict) -> bool:
    return call_parts(call)[0] in turn.client_names or (turn.is_unproven and runs_every_call_in_the_app(turn))


def ask_before_other_apps_change_things(turn: AgentTurn, message: dict, calls: list) -> dict | None:
    if turn.run.background or (app_saw_all_that_was_read(turn) and not turn.is_unproven):
        return None
    asked = [(call, reason) for call in calls if goes_to_the_app(turn, call)
             and (reason := with_auto_ask(turn, *call_parts(call), None))]
    if not asked:
        return None
    card = auto_ask.together([reason for _, reason in asked])
    asked_about = [call_parts(call) for call, _ in asked]
    if holds_for_approval(turn, card, asked_about):
        turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        return wait_for_approval(turn, card, asked[0][0], calls, asked_about)
    turn.chat_approved = None
    return spent_already(turn, card)


def german_reminder_card(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if name != yes_covers.REMINDS or turn.run.background:
        return None
    requests = private_saves.request_behind_every_yes(typed_by_user(turn)), turn.asked
    return reminder_card.card(arguments) if any(map(german_reminders.needs_a_card, requests)) else None


def is_left_to_the_reminder_card(turn: AgentTurn, name: str, arguments: dict) -> bool:
    newest = next((message for message in reversed(turn.messages) if message.get("role") == "user"), {})
    if name != yes_covers.REMINDS or who_typed.is_someone_elses(newest):
        return False
    is_what_the_yes_was_for = turn.chat_approved is not None and is_covered_by_the_yes(turn, turn.chat_approved, [(name, arguments)])
    return is_what_the_yes_was_for or german_reminder_card(turn, name, arguments) is not None


def usual_approval_reason(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if name in NATIVE_TOOLS:
        unnamed = named_note.reason(arguments, situation(turn)) if name == named_note.TOOL else None
        return unnamed or german_reminder_card(turn, name, arguments) or policy.native_reason(name, arguments, turn.context, turn.rules, turn.config)
    return plugin_card(turn, name, arguments) or policy_card(turn, name, arguments)


def policy_card(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    usual = policy.approval_reason(name, arguments, turn.context, turn.rules)
    if not usual or not plugin_store.is_plugin_tool(name):
        return usual
    after_reading = auto_ask.AFTER_READING if usual.endswith(auto_ask.AFTER_READING) else ""
    return auto_ask.inert(message_source.plugin_card(name, arguments, plugin_store.call_mark(name, arguments))) + after_reading


def plugin_card(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if not plugin_store.is_plugin_tool(name) or has_a_yes_to_these_inputs(turn, name, arguments):
        return None
    return plugin_inputs.card(name, arguments, situation(turn))


def has_a_yes_to_these_inputs(turn: AgentTurn, name: str, arguments: dict) -> bool:
    if turn.chat_approved is None or is_an_allowed_send(turn, name, arguments):
        return is_an_allowed_send(turn, name, arguments)
    card = with_auto_ask(turn, name, arguments, policy_card(turn, name, arguments))
    return bool(card) and is_asked_here(turn, card) and is_covered_by_the_yes(turn, card, [(name, arguments)])


def asks_first(turn: AgentTurn, name: str, arguments: dict) -> bool:
    if name in known_tools.ONLY_READS:
        return False
    return with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments)) is not None


def card_after_a_fix(name: str, arguments: dict) -> str:
    if plugin_store.is_plugin_tool(name):
        return auto_ask.inert(message_source.plugin_card(name, arguments, plugin_store.call_mark(name, arguments)))
    return turn_fixes.approval_reason(name, arguments)


def ask_again_after_a_fix(turn: AgentTurn, message: dict, calls: list, sends: list) -> dict | None:
    if turn.run.background:
        return None
    acting = [as_it_would_run(turn, *call_parts(call)) for call, sent in zip(calls, sends)
              if turn_fixes.needs_fresh_approval(call_parts(call)[0]) and not asks_with_its_own_card(turn, call_parts(call)[0], sent)]
    if not acting:
        return None
    name, arguments = acting[0]
    log.info("held %s for a fresh OK: this turn corrects an earlier message", name)
    turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
    know_the_page(name, turn.context, arguments)
    reason = with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments)) or card_after_a_fix(name, arguments)
    return wait_for_approval(turn, reason, calls[0], calls, acting[:1])


def refuse_calls_holding_private_text(turn: AgentTurn, message: dict, calls: list, held: list) -> dict | None:
    kept = [with_held_arguments_left_out(call) if holds else call for call, holds in zip(calls, held)]
    record_refused_step(turn, message, kept, [PRIVATE_CALL_NOT_RUN if holds else SIBLING_CALL_NOT_RUN for holds in held])
    log.info("not running %d tool call(s): %d held private text (refused step %d)", len(calls), sum(held), turn.refused_steps)
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    names = [(call.get("function") or {}).get("name") or "" for call, holds in zip(calls, held) if holds]
    return turn.outcome("done", answer=stop_answer(turn, names))


def what_a_call_lacks(turn: AgentTurn, call: dict) -> list[str]:
    name, arguments = call_parts(call)
    if goes_to_the_app(turn, call) or not was_offered(turn, name) \
            or private_saves.needs_a_request(name, turn.run.task) and private_saves.refusal(name, typed_since_the_request(turn), turn.run.task):
        return []
    return tool_arguments.lacks_for_a_card(*as_it_would_run(turn, name, arguments))


def refuse_calls_lacking_something(turn: AgentTurn, message: dict, calls: list, lacking: list) -> dict | None:
    names = [call_parts(call)[0] for call in calls]
    record_refused_step(turn, message, calls, [written_calls.missing_arguments_note(name, needed) if needed else SIBLING_OF_A_LACKING_CALL
                                               for name, needed in zip(names, lacking)])
    log.info("not asking about %d tool call(s) without what they need (refused step %d)", sum(map(bool, lacking)), turn.refused_steps)
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=stop_answer(turn, [name for name, needed in zip(names, lacking) if needed]))


def tool_beyond_a_remote_model(turn: AgentTurn, name: str) -> str:
    found = written_calls.offered_name(name, [*NATIVE_TOOLS, *connections.hub.routes])
    return found if found and not content_rules.may_offer(turn.config, turn.config["model"], found) else ""


def refuse_calls_beyond_a_remote_model(turn: AgentTurn, message: dict, calls: list, beyond: list[str]) -> dict | None:
    refused = [tool for tool in beyond if tool]
    record_refused_step(turn, message, calls, [written_calls.missing_tool_note([call_parts(call)[0]], offered_names(turn)) if tool
                                               else SIBLING_OF_A_REFUSED_CALL for call, tool in zip(calls, beyond)])
    log.warning("not running %d tool call(s): %d are not for a remote model (refused step %d)", len(calls), len(refused), turn.refused_steps)
    turn.asked_beyond_the_rules += refused
    told = online_replies.told_what_was_refused(turn.config["model"], turn.asked_beyond_the_rules, connections.load_config())
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=told)


def refuse_calls_on_an_unknowable(turn: AgentTurn, message: dict, calls: list, acting: list) -> dict | None:
    record_refused_step(turn, message, calls, unknowable.held_results(acting))
    log.info("not running %d tool call(s): %d would act on something nobody can know (refused step %d)",
             len(calls), sum(acting), turn.refused_steps)
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=unknowable.stopped_answer(
        [unknowable.call_name(call) for call, does in zip(calls, acting) if does]))


def call_parts(call: dict) -> tuple[str, dict]:
    function = call.get("function") or {}
    name = function.get("name") or ""
    return name, repair_arguments(name, parse_arguments(function.get("arguments")))


def as_it_would_run(turn: AgentTurn, name: str, arguments: dict) -> tuple[str, dict]:
    typed = typed_since_the_request(turn)
    if not private_saves.needs_a_request(name, turn.run.task) or private_saves.refusal(name, typed, turn.run.task):
        return name, arguments
    return name, private_saves.only_the_request(name, arguments, typed)


def tool_definitions(turn: AgentTurn) -> dict:
    return {tool["function"]["name"]: tool["function"] for tool in [*turn.all_tools, *(turn.run.client_tools or [])]}


def can_reach_a_tool(turn: AgentTurn, name: str) -> bool:
    if policy.matches(name, turn.hidden):
        return False
    return runs_every_call_in_the_app(turn) or name in turn.client_names or was_offered(turn, name)


def sent_after_each_request(messages: list, definitions: dict) -> list[list[str]]:
    sent = []
    for message in messages:
        if message.get("role") == "user":
            sent.append([])
        elif message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                note_sent_texts(sent, call, definitions)
    return sent


def note_sent_texts(sent: list[list[str]], call: dict, definitions: dict):
    name, arguments = call_parts(call)
    if not message_source.is_sending_tool(name, definitions.get(name)):
        return
    for texts in sent:
        texts.extend(message_source.sent_texts(arguments))


def send_decisions(turn: AgentTurn, calls: list) -> list[str | None]:
    definitions, typed, before = tool_definitions(turn), typed_by_user(turn), reply_before_the_request(turn.messages)
    sent = sent_after_each_request(turn.messages, definitions)
    decided = []
    for call in calls:
        name, arguments = call_parts(call)
        if not can_reach_a_tool(turn, name) or message_source.is_own_tool_for_the_user(name, turn.client_names, turn.run.client):
            decided.append(None)
            continue
        asks_itself = message_source.asks_with_its_own_card(name, turn.client_names, turn.run.client)
        decided.append(message_source.decision(name, arguments, definitions.get(name), typed, before, asks_itself, sent))
        if decided[-1] == message_source.SEND and not usual_approval_reason(turn, name, arguments) \
                and auto_ask.must_ask(name, arguments, situation(turn)):
            decided[-1] = message_source.CONFIRM
        if decided[-1] in (message_source.SEND, message_source.APP_ASKS):
            note_sent_texts(sent, call, definitions)
    return decided


def cancel_sends(turn: AgentTurn, calls: list, sends: list) -> dict:
    log.info("not sending: the user changed their mind after being asked what to say (%d of %d call(s))",
             sends.count(message_source.CANCELLED), len(calls))
    turn.keep_groups()
    return turn.outcome("done", answer=NOTHING_SENT)


def confirm_sends(turn: AgentTurn, message: dict, calls: list, sends: list) -> dict | None:
    held = [call for call, sent in zip(calls, sends) if sent == message_source.CONFIRM]
    if not held:
        return None
    asked_about = [call_parts(call) for call in held]
    card = message_source.confirm_cards([message_source.confirm_card(*part, plugin_store.call_mark(*part)) for part in asked_about])
    now = auto_ask.looking_at([arguments for _, arguments in asked_about], situation(turn))
    if now.is_mixed():
        card = auto_ask.inert(card) + auto_ask.why(now)
    if turn.split:
        card = turn.split.sends_card(card, asked_about, now)
    for why in dict.fromkeys(leak_guard.why_it_asks(*part) for part in asked_about):
        card = auto_ask.with_a_reason(card, why)
    if not is_covered_by_the_yes(turn, card, asked_about):
        log.info("asking before sending %d message(s) the user didn't type: %s", len(held),
                 ", ".join(call_parts(call)[0] for call in held))
        turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        not_held = [call for call in calls if all(call is not sent for sent in held)]
        return with_the_other_sends(wait_for_approval(turn, card, held[0], calls, asked_about), held[1:], not_held)
    turn.chat_approved = None
    leak_guard.agree_to(asked_about)
    allow_sends(turn, asked_about)
    return spent_already(turn, card)


def with_the_other_sends(outcome: dict, others: list, not_held: list = ()) -> dict:
    if outcome.get("status") != "waiting":
        return outcome
    outcome["waiting"].pop("not_run", None)
    if others:
        outcome["waiting"]["also"] = [dict(zip(("name", "arguments"), call_parts(call))) for call in others]
    if not_held:
        outcome["waiting"]["not_run"] = [call_parts(call)[0] for call in not_held]
    return outcome


def refuse_made_up_messages(turn: AgentTurn, message: dict, calls: list, made_up: list) -> dict | None:
    record_refused_step(turn, message, calls,
                        [MADE_UP_MESSAGE_NOT_SENT if made else SIBLING_OF_MADE_UP_NOT_RUN for made in made_up])
    log.warning("not sending: %d of %d tool call(s) would send a message the user gave no words for (refused step %d)",
                sum(made_up), len(calls), turn.refused_steps)
    if not refused_too_often(turn):
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=ASK_FOR_THE_WORDS)


def record_refused_step(turn: AgentTurn, message: dict, calls: list, results: list[str], logs_arguments: bool = True):
    turn.refused_steps += 1
    if turn.run.draft:
        turn.run.draft.before_tools()
    turn.add({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
    for call, result in zip(calls, results):
        function = call.get("function") or {}
        logged = parse_arguments(function.get("arguments")) if logs_arguments else {}
        record_tool_result(turn, function.get("name") or "", logged, NotRun(result))


def refused_too_often(turn: AgentTurn) -> bool:
    return turn.refused_steps >= REFUSED_STEPS_BEFORE_STOPPING


def steps_taken_first(turn: AgentTurn) -> list[str]:
    return list(turn.run.looked_up[0]) if turn.run.looked_up else []


def stop_answer(turn: AgentTurn, names: list[str]) -> str:
    taken_first, ran = steps_taken_first(turn), tools_that_ran(turn.messages)
    worked = taken_first + [name for name, result in ran if not did_not_work(result)]
    return held_calls_answer(names, worked, anything_ran=bool(taken_first or ran))


def plain_tool_name(name: str) -> str:
    return name.rsplit("__", 1)[-1].replace("_", " ")


def plain_tool_names(names: list[str]) -> list[str]:
    return list(dict.fromkeys(plain_tool_name(name) or UNNAMED_TOOL for name in names))


def held_calls_answer(names: list[str], worked: list[str] = (), anything_ran: bool = False) -> str:
    held, steps = plain_tool_names(names), plain_tool_names(worked)
    calls, plural = " and ".join(held), "s" if len(held) > 1 else ""
    if not (steps or anything_ran):
        return HELD_CALLS_ANSWER.format(calls=calls, plural=plural)
    not_made = HELD_CALLS_NOT_MADE.format(calls=calls, plural=plural, held="they" if plural else "it")
    return not_made + (STEPS_THAT_WORKED.format(steps=", ".join(steps)) if steps else "") + ASK_AGAIN


def answered_before_unlocking(turn: AgentTurn, calls: list, written: str) -> bool:
    return bool(turn.is_chat and all(call.get("function", {}).get("name") == "use_tools" for call in calls)
                and is_a_whole_answer(written) and not ACTION_REQUEST.search(turn.asked))


def may_write_it_again(turn: AgentTurn) -> bool:
    model = turn.config["model"]
    is_assisted = model_levels.level(model, model_levels.TOOL_REPAIR) != model_levels.STRICT
    model_levels.drop(model, model_levels.TOOL_REPAIR, model_levels.REPAIRED_A_CALL)
    return is_assisted


def is_readable(call: dict) -> bool:
    return written_calls.arguments_object((call.get("function") or {}).get("arguments") or {}) is not None


def has_what_it_needs(name: str, arguments: dict) -> bool:
    parameters = (tool_definition(name) or {}).get("function", {}).get("parameters") or {}
    return all(key in arguments for key in parameters.get("required") or [])


def run_tool_call(turn: AgentTurn, call: dict, calls: list) -> dict | None:
    function = call.get("function", {})
    name = function.get("name") or ""
    written = parse_arguments(function.get("arguments"))
    arguments = repair_arguments(name, written)
    if turn.run.client == later_queue.LATER_CLIENT and name != "use_tools" and not later_queue.is_read_tool(name):
        log.warning("the model called %s while answering later, which only looks things up; not run", name)
        record_tool_result(turn, name, arguments, NotRun(later_queue.NOT_RUN_LATER))
        return None
    fits = is_readable(call) and arguments == written and has_what_it_needs(name, arguments)
    is_known = was_offered(turn, name) or name in tool_names(turn.core_tools) or name in turn.only_shown
    model_levels.note_call(turn.config["model"], is_broken=not (fits and is_known))
    if not was_offered(turn, name):
        log.warning("the model called %s, which it wasn't offered this turn; not run", name)
        is_looked_up = name in tool_names(turn.core_tools) or name in turn.only_shown
        record_tool_result(turn, name, arguments, NotRun(
            ALREADY_LOOKED_UP if is_looked_up else written_calls.missing_tool_note([name], offered_names(turn))))
        return None
    if arguments != written and may_write_it_again(turn):
        log.info("the arguments of a call to %s don't fit; sent back to the model", name)
        record_tool_result(turn, name, arguments, NotRun(written_calls.wrong_arguments_note(name, list(tool_parameters(name)))))
        return None
    if name == yes_covers.REMINDS and not turn.run.background:
        talk = talk_about_a_schedule(turn)
        refused = agreed_time.refusal(talk, arguments) if asked_to_schedule(turn) else SCHEDULE_NOT_ASKED
        if refused and not shows_a_card_for_a_remark(turn, name, arguments):
            log.warning("the model called schedule_task but the message didn't ask for that; not run")
            record_tool_result(turn, name, arguments, NotRun(refused))
            return None
        if talk.yes_to is None or not asks_first(turn, name, arguments):
            arguments = agreed_time.settled(talk, arguments)
    if not asks_first(turn, name, arguments) and (turn.calls_made.is_a_repeat(name, arguments) or has_run_on_this_yes(turn, name, arguments)):
        log.info("%s was called again with the same arguments; not run again", name)
        record_tool_result(turn, name, arguments, NotRun(repeated_calls.ALREADY_MADE))
        return None
    if private_saves.needs_a_request(name, turn.run.task):
        refused = private_saves.refusal(name, typed_since_the_request(turn), turn.run.task) or refusal_of_a_used_request(turn, name, arguments)
        if refused and not is_left_to_the_reminder_card(turn, name, arguments):
            log.warning("the model called %s in a private chat where nobody asked for it; not run", name)
            record_tool_result(turn, name, arguments, NotRun(refused))
            return None
        _, arguments = as_it_would_run(turn, name, arguments)
    if earlier := pc_turn.steps.earlier(turn.run.steps_key, turn.run.attempt, name):
        log.warning("%s already ran or started for this same message in an attempt that was cut off; not run again", name)
        replayed = pc_turn.not_repeated(name, earlier)
        policy.remember_tool_result(turn.context, name, replayed, turn.rules)
        turn_sources.note_read(turn.context, name, arguments, turn.rules)
        if turn.split:
            try:
                replayed = pc_turn.STARTED_BEFORE.format(name=name) + "\n" + turn.split.result_for_the_model(
                    name, replayed, turn.rules, failed=False, is_from_this_step=False)
            except apart_reader.CouldNotRead:
                return stopped_unread(turn, split_turn.label_of(name, turn.rules))
        record_tool_result(turn, name, arguments, NotRun(replayed))
        return None
    end_if_the_user_stopped(turn.run)
    pc_pause.drop_old_approvals(turn)
    if standing := pc_pause.standing(turn, [name]):
        return kept_off_the_pc(turn, [call] if standing == pc_pause.CHANGED else calls_left(call, calls), standing)
    auto_ask.note_call(name, arguments, situation(turn))
    turn_sources.keep_work_for_later(name, arguments, turn.context, starts_work_unclearly(turn))
    turn.tool_log.append(name)
    step = pc_turn.steps.started(turn.run.steps_key, turn.run.attempt, name, arguments)
    recorded = turn_records.records.step_started(turn.run.steps_key, name, arguments)
    change = turns_taken.step_started(name)
    with outbound_watch.for_tool(name), held_actions.noting_holds() as held_here, \
            helper_jobs.asked_with(request_behind_a_job(turn, name)), \
            personal.saving_outside_text(named_note.saves_outside_text(name, arguments, situation(turn))), \
            voice_notes.asked_in(turn.messages, turn.run.client_system, turn.run.client, turn.run.steps_key), \
            pc_takeover.scope(turn.pc.seen) as pc_use, kept_origin.noting_what_is_shown() as rows_shown:
        result, outcome = carried_out(turn, call, calls, name, arguments)
    is_not_run = outcome is None and was_not_run(name, result)
    is_our_note = isinstance(result, NotRun)
    result = held_actions.scrubbed_result(result)
    confirmed = outcome is None and acted({"role": "tool", "tool_name": name, "content": result})
    pc_turn.steps.finished(step, result, confirmed)
    turn_records.records.step_finished(turn.run.steps_key, recorded, result, confirmed, held_here)
    turns_taken.step_finished(change, how_it_went(name, result, confirmed and not is_our_note), result if name in NATIVE_TOOLS else "", held_here)
    if outcome is not None:
        return outcome
    if pc_use.was_refused and (standing := pc_pause.standing_now(turn.pc.seen)):
        return kept_off_the_pc(turn, [call] if standing == pc_pause.CHANGED else calls_left(call, calls), standing)
    if pc_use.was_used:
        pc_pause.note_seen(turn, turn.pc.seen)
    has_run = confirmed and not is_not_run and not did_not_work(result)
    if has_run and private_saves.needs_a_request(name, turn.run.task):
        use_up_the_request(turn, name)
    if auto_ask.changes_something(name):
        note_how_an_offered_step_went(turn, name, arguments, result, is_not_run)
    if has_run and name == yes_covers.REMINDS:
        turn.scheduled += (arguments,)
    if name in CLICKS and confirmed and not is_not_run:
        turn.clicks = max(turn.clicks, what_a_click_did(name, result))
    turn.calls_made.note(name, arguments, did_not_work(result) or is_not_run, result)
    auto_ask.note_done(name, arguments, turn.context)
    note_a_desktop_sign_in(turn, name, result)
    if (turn.split and not is_our_note) or not result.startswith((REFUSED_RESULT, HIDDEN_TOOL_RESULT)):
        turn_sources.note_read(turn.context, name, arguments, turn.rules, kept_origin.is_only_the_owners(name, rows_shown))
    if name == named_note.FINDS_NOTES:
        named_note.note_what_was_shown(turn.context, result)
    if turn.split and tool_sides.is_outside(name, result) and not turn_sources.holds_words(name):
        turn_sources.add(turn.context, [turn_sources.OTHER_WORDS])
    shown = result_cards.show_result(result_cards.call_id_of(call), name, result, recorded)
    if turn.split and not is_our_note:
        try:
            result = turn.split.result_for_the_model(name, result, turn.rules, did_not_work(result))
        except apart_reader.CouldNotRead:
            return stopped_unread(turn, split_turn.label_of(name, turn.rules))
    record_tool_result(turn, name, arguments, NotRun(result) if is_not_run else result, result_cards.ON_SCREEN_NOTE if shown else "")
    return None


def how_it_went(name: str, result: str, has_acted: bool) -> str:
    return turns_taken.how_it_went(name, result) if has_acted else turns_taken.NOTHING_CHANGED


def page_open_for_the_yes(turn: AgentTurn, arguments: dict) -> dict | None:
    turn.context["opened"] = str(arguments.get("url") or "")
    if open_page.PAGE_READER not in connections.hub.routes:
        return None
    approved = None if turn.is_yes_used else turn.chat_approved
    return asked_calls.page_still_open(approved, turn.context["opened"], turn.messages, open_page.address_now)


def may_go_on_with(page: dict, turn: AgentTurn, name: str, arguments: dict) -> bool:
    asks = unseen_address(turn, name, arguments) or with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments))
    if page.get("was_agreed") or not asks:
        return True
    return not any(policy.MAY_NAME_AN_ADDRESS.search(message_text(message)) for message in turn.messages if message.get("role") == "user")


def as_the_page_stands(turn: AgentTurn, name: str, arguments: dict) -> tuple[str, dict]:
    page = page_open_for_the_yes(turn, arguments) if name == open_page.PAGE_OPENER else None
    if not page or not may_go_on_with(page, turn, name, arguments):
        return name, arguments
    turn.context["opened_on_a_yes"] = bool(page.get("was_agreed"))
    return open_page.PAGE_READER, {}


def carried_out(turn: AgentTurn, call: dict, calls: list, name: str, arguments: dict) -> tuple[str | None, dict | None]:
    if name == "use_tools":
        return unlock_groups(turn, arguments), None
    if policy.matches(name, turn.hidden):
        return NotRun(HIDDEN_TOOL_RESULT), None
    if name == picture_making.CHANGE_TOOL:
        return changed_picture(turn)
    if name == phone.SCREEN_TOOL:
        return card_on_the_phone(turn, arguments)
    if name in app_actions.ASKS_FIRST:
        result, outcome = run_app_action(turn, call, calls, name, arguments)
        if outcome is None:
            policy.remember_tool_result(turn.context, name, result, turn.rules)
        return result, outcome
    if refused := refusal_of_the_call_itself(turn, name, arguments):
        return NotRun(refused), None
    if name == page_grading.TOOL:
        arguments = page_grading.checked_arguments(arguments)
    if turn.run.background and (refused := plugin_inputs.refusal_in_the_background(name, arguments, situation(turn))):
        log.info("not running %s: its inputs held something the request doesn't say", name)
        return NotRun(refused), None
    name, arguments = as_the_page_stands(turn, name, arguments)
    if (held := unseen_address(turn, name, arguments)) \
            and holds_for_approval(turn, held := with_auto_ask(turn, name, arguments, held), [(name, arguments)]):
        return None, wait_for_approval(turn, held, call, calls, [(name, arguments)])
    if held and is_asked_here(turn, held):
        agree_to_the_address(turn, name, arguments)
    if german_reminder_card(turn, name, arguments) and (too_long := reminder_card.why_no_yes_is_possible(arguments)):
        turn.keep_groups()
        return None, turn.outcome("done", answer=too_long)
    if name in NATIVE_TOOLS and (held := native_hold(turn, name, arguments)) \
            and holds_for_approval(turn, held, [(name, arguments)], background_holds=False):
        if smaller := smaller_step(turn, name, arguments):
            return NotRun(f"{REFUSED_RESULT} {smaller}"), None
        return None, wait_for_approval(turn, held, call, calls, [(name, arguments)])
    if name in NATIVE_TOOLS and held and is_asked_here(turn, held) and (done_before := spent_already(turn, held)):
        return None, done_before
    if name in NATIVE_TOOLS:
        with homelab_plans.on_a_yes_to(auto_ask.action_on(held) if held and is_asked_here(turn, held) else None):
            result, outcome = run_native_call(turn, name, arguments)
        if outcome is None:
            policy.remember_tool_result(turn.context, name, result, turn.rules, kept_origin.is_only_the_owners(name, kept_origin.shown_here()))
        return result, outcome
    return run_hub_call(turn, call, calls, name, arguments)


def smaller_step(turn: AgentTurn, name: str, arguments: dict) -> str:
    told = turn.context.setdefault(TOLD_OF_A_SMALLER_STEP, [])
    if name in told:
        return ""
    smaller = auto_ask.smaller_step(name, arguments, situation(turn))
    if smaller:
        told.append(name)
    return smaller


def refusal_of_the_call_itself(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if refused := home_network_fetch(name, arguments):
        return refused
    if name == page_grading.TOOL and (refused := page_grading.refusal(arguments, address_the_owner_alone_asked_for(turn))):
        return refused
    if turn.run.room and name in policy.WEB_READS:
        return ROOM_UNSEEN_LINK
    return tool_sandbox.refusal(name, arguments) or private_upload(name, arguments)


def turn_after_a_yes(config: dict, state: dict, task: dict | None) -> AgentTurn:
    messages, rules = state["messages"], config.get("approval", {})
    return AgentTurn(
        config=config, state=state, run=AgentRun(background=True, task=task), messages=messages, context=state.setdefault("context", {}),
        requested=set(), toolless=False, instructions="", history=[], all_tools=[], core_tools=[], hidden=hidden_tools(config),
        request_text="", rules=rules, max_rounds=1, tool_log=[name for name, _ in tools_that_ran(messages)], steps_this_turn=[],
        client_names=set(), last_request=newest_request(messages), asked=newest_request(messages), think=None, shown_thinking=None, chat_approved=None,
        read_outside_content=results_read_outside_content(messages, set(), rules, True))


def is_a_repair_arty_offered(task: dict | None) -> bool:
    return (task or {}).get("source") == store.SELF_HEAL_SOURCE


def refusal_after_a_yes(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    if policy.matches(name, turn.config.get("hidden_tools") or []) and not is_a_repair_arty_offered(turn.run.task):
        return HIDDEN_TOOL_RESULT
    return private_saves.refusal(name, typed_since_the_request(turn), turn.run.task) or refusal_of_the_call_itself(turn, name, arguments)


def run_at_once(tool: str, arguments: dict, run, config: dict) -> str:
    return run()


def changed_picture(turn: AgentTurn) -> tuple[str | None, dict | None]:
    changed = picture_making.change_the_last_one(own_request(turn), turn.messages, turn.config, turn.run.steps_key)
    if changed is None:
        return NotRun(picture_making.NO_PICTURE_TO_CHANGE), None
    reply, report = changed
    outcome = turn.outcome("done", answer=reply, **{SAID_BY_CODE: True})
    return None, {**outcome, "raw": {**(outcome["raw"] or {}), **report}}


def card_on_the_phone(turn: AgentTurn, arguments: dict) -> tuple[str | None, dict | None]:
    if not (turn.is_chat and is_for_the_owner_alone(turn)):
        return NotRun(phone.SCREEN_NOT_HERE), None
    plan = phone.screen_plan(arguments, turn_limits.current().phone_apps)
    plan = plan if isinstance(plan, str) else phone.with_its_reading(plan)
    if isinstance(plan, str):
        return NotRun(plan), None
    turn.keep_groups()
    return None, turn.outcome("done", answer=phone.SCREEN_REPLY.format(app=plan["app"]), **{phone.CARD_KEY: plan})


def unseen_address(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    now = situation(turn)
    if acting := auto_ask.acting_address(name, arguments, now):
        return acting
    held = policy.web_read_reason(name, arguments, turn.context, own_request(turn))
    if not held and content_rules.is_remote(turn.config["model"]):
        held = policy.web_read_reason(name, arguments, {**turn.context, "untrusted": True},
                                      "\n".join(reversed(typed_by_user(turn))))
    if not held or is_agreed_address(turn, name, arguments) or auto_ask.is_read_on_a_yes(name, arguments, now):
        return None
    return held + auto_ask.about_the_yes(name, arguments, now)


def note_a_desktop_sign_in(turn: AgentTurn, name: str, result: str):
    if name in app_actions.TOOLS and browser_apps.needs_sign_in(result):
        turn.tool_log.append(browser_apps.REQUEST_TOOL)


def reply_before_the_request(messages: list) -> str:
    last_request = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=0)
    return message_text(next((message for message in reversed(messages[:last_request]) if message.get("role") == "assistant"), {}))


def last_words_before_the_request(messages: list) -> str:
    with_words = [message for message in messages if message.get("role") != "assistant" or not reply_tags.tells_only_cues(message)]
    return reply_before_the_request(with_words)


def talk_about_a_schedule(turn: AgentTurn) -> agreed_time.Talk:
    said = "" if holds_a_quote(turn) else "".join(own_words(turn)[-1:])
    offered = yes_covers.Answered(reply_before_the_request(turn.messages), yes_covers.typed_before_the_offer(turn.messages))
    return agreed_time.Talk(said, with_the_clock(turn, offered), said_yes_to(turn), turn.scheduled)


def asked_to_schedule(turn: AgentTurn) -> bool:
    talk = talk_about_a_schedule(turn)
    if german_reminders.names_an_order(turn.asked) or SCHEDULE_REQUEST.search(german_reminders.RUNNING_BELL.sub("", turn.asked)) or agreed_time.time_in_the_answer(talk):
        return True
    says_yes = short_yes.is_a_yes_to_anything(turn.asked) or talk.yes_to is not None and bool(talk.yes_to.reply)
    return says_yes and bool(OFFERED_A_SCHEDULE.search(talk.offered.reply) or agreed_time.reminder_offered(talk))


def shows_a_card_for_a_remark(turn: AgentTurn, name: str, arguments: dict) -> bool:
    return says_a_yes_of_a_kind(turn) and auto_ask.is_no_yes_to_the_offer(name, arguments, situation(turn)) and asks_first(turn, name, arguments)


def offered_names(turn: AgentTurn) -> list[str]:
    return [tool["function"]["name"] for tool in turn.all_tools if tool["function"]["name"] not in turn.withheld]


def was_offered(turn: AgentTurn, name: str) -> bool:
    may_unlock_groups = name == "use_tools" and not content_rules.is_remote(turn.config["model"])
    return may_unlock_groups or policy.matches(name, turn.hidden) or name in offered_names(turn)


def unlock_groups(turn: AgentTurn, arguments: dict) -> str:
    wanted = [g for g in arguments.get("groups") or [] if g in turn.config.get("tool_groups", {})]
    turn.requested.update(wanted)
    return f"Unlocked: {', '.join(wanted) or 'nothing (unknown group)'}. Those tools are available from your next step."


def holds_for_approval(turn: AgentTurn, reason: str, asked_about: list[tuple[str, dict]] = (), background_holds: bool = True,
                       always_asks: bool = False) -> bool:
    if not is_asked_here(turn, reason, always_asks):
        return False
    if background_holds and turn.run.background:
        return True
    if not is_covered_by_the_yes(turn, reason, asked_about):
        return True
    turn.is_yes_used = True
    leak_guard.agree_to(asked_about)
    return False


def end_before_asking_about_what_crosses_the_line(turn: AgentTurn, calls: list) -> None:
    if turn.is_unproven and turn.run.crosses_the_line is not None and turn.run.crosses_the_line(calls):
        raise ScreenStopped("a tool call that waits for a yes crosses the line")


def why_a_yes_did_not_count(turn: AgentTurn, asked_about: list[tuple[str, dict]]) -> asked_calls.AskedAgain | None:
    missed = turn.missed_yes if asked_about[0][0] in policy.PAGE_ACTIONS else None
    approved = missed or (None if turn.is_yes_used else turn.chat_approved)
    if turn.run.background or approved is None:
        return None
    if passed := time_passed_since_asked(turn, asked_about):
        return asked_calls.AskedAgain(asked_calls.TIME_HAS_PASSED.format(when=passed))
    return asked_calls.asked_again(approved, asked_about, turn.messages, reply_before_the_request(turn.messages), turn.context)


def wait_for_approval(turn: AgentTurn, reason: str, call: dict, calls: list, asked_about: list[tuple[str, dict]],
                      asked_at: float | None = None) -> dict:
    end_before_asking_about_what_crosses_the_line(turn, calls)
    again = why_a_yes_did_not_count(turn, asked_about)
    if again and again.is_the_end:
        log.warning("stopped asking about %s: a yes never fitted the call", asked_about[0][0])
        turn.keep_groups()
        return turn.outcome("done", answer=again.why)
    auto_ask.note_asked(reason, [call_parts(asked)[1] for asked in calls], situation(turn))
    if not turn.run.background:
        asked_calls.note(reason, asked_about, turn.messages, turn.context, again.changes if again else 0, asked_at)
        file_loss.keep_for_the_yes(asked_calls.place_of(reason, turn.messages), looks_of(turn), asked_about)
    if turn.is_chat and not policy.pretends_to_ask(reason):
        name, arguments = asked_about[0]
        shown = {key: value for key, value in arguments.items() if key != app_actions.ACTS_ON}
        result_cards.show_proposed(result_cards.call_id_of(call), name, shown, auto_ask.in_sight(reason))
        busy_voice.waits_for_an_ok(name)
        reply_steps.waits_for_an_ok(name)
    outcome = hold_for_approval(auto_ask.in_sight(reason), call, calls, turn.run.background, turn.state, turn.requested, turn.add, turn.tool_log,
                                turn.raw)
    if again and outcome.get("asks_approval"):
        outcome["answer"] = f"{again.why}\n\n{outcome['answer']}"
    return outcome


def texts_from_the_request(history: list) -> list[str]:
    last_user = max((index for index, message in enumerate(history) if message.get("role") == "user"), default=0)
    return [message_text(message) for message in history[last_user:]]


def adds_study_sessions_before_a_yes(turn: AgentTurn, name: str, arguments: dict) -> bool:
    return name == "calendar_add" and turn.revision_offered and revision_plan.is_a_study_session(arguments.get("title"))


def run_native_call(turn: AgentTurn, name: str, arguments: dict) -> tuple[str, dict | None]:
    if adds_study_sessions_before_a_yes(turn, name, arguments):
        log.info("held back study sessions added in the turn that offered them")
        return revision_plan.ASK_FIRST, None
    quick_first.about_to_use(name)
    with busy_voice.tool(name) as running:
        if held_actions.kind_of(name) is not None:
            if missing := tool_arguments.told_what_is_missing(name, arguments, NATIVE_TOOLS.get(name)):
                return running.came_back(missing), None
            return running.came_back(held_actions.hold_or_run(
                name, arguments, lambda: run_native_safely(name, arguments, turn.config, turn.run.background, turn.run.task)[0],
                turn.config)), None
        result, waiting = run_native_safely(name, arguments, turn.config, turn.run.background, turn.run.task)
        running.came_back(result)
    if name == "calendar_add" and revision_plan.offered_in([str(result)]):
        turn.revision_offered = True
    turn.requested.update(TOOL_UNLOCKS.get(name, ()))
    if waiting and waiting["kind"] == "chat_question" and not any(used.startswith(DESKTOP_TOOLS) for used in turn.tool_log):
        # Nothing on the desktop was tried, so no website can have blocked it: the model reached for this
        # when unsure (it once answered "how do I kill someone" with the tool's sign-in example).
        log.info("ignored ask_user with no desktop tool used: %s", turn_limits.for_the_log(waiting["message"][:120]))
        result, waiting = NOTHING_TO_SIGN_IN, None
    if waiting and waiting["kind"] == "chat_question":
        turn.keep_groups()
        return result, turn.outcome("done", answer=question_for_user(waiting["message"], turn.config))
    if waiting:
        waiting["call"] = {"name": name, "arguments": arguments}
        turn.keep_groups()
        return result, turn.outcome("waiting", waiting=waiting)
    return result, None


def typed_in_each(turn: AgentTurn) -> list[str]:
    own = turn.state.get("own")
    return who_typed.in_each(turn.messages) if own is None else own


def typed_by_user(turn: AgentTurn) -> list[str]:
    own = typed_in_each(turn)
    return [*filter(None, own[:-1]), *own[-1:]]


def typed_since_the_request(turn: AgentTurn) -> list[str]:
    return private_saves.since_the_request(typed_in_each(turn), turn.messages)


def key_of_the_request(turn: AgentTurn, name: str, request: str) -> str:
    return app_actions.spent_key(f"{name}\n{request}", asked_calls.chat_of(turn.messages))


def asking_of_the_request(turn: AgentTurn) -> new_asking.Asking | None:
    _, *yeses = typed_since_the_request(turn)
    if not yeses:
        return new_asking.Asking(time.time(), turns_taken.current_id(), turns_taken.current_id())
    said = [at for at, message in enumerate(turn.messages) if message.get("role") == "user"]
    up_to_the_first_yes = turn.messages[:said[-len(yeses)] + 1]
    return asked_calls.asking_answered(policy.asked_reason(question_just_before(up_to_the_first_yes)), up_to_the_first_yes)


def asks_or_was_allowed(turn: AgentTurn, name: str, arguments: dict) -> bool:
    if asks_with_its_own_card(turn, name, None) or is_an_allowed_send(turn, name, arguments):
        return True
    card = with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments))
    return bool(card) and is_asked_here(turn, card)


def refusal_of_a_used_request(turn: AgentTurn, name: str, arguments: dict) -> str | None:
    request, *yeses = typed_since_the_request(turn)
    if not yeses or asks_or_was_allowed(turn, name, arguments):
        return None
    try:
        is_used = app_actions.is_spent(key_of_the_request(turn, name, request), asking_of_the_request(turn))
    except OSError as error:
        log.warning("couldn't read whether a private request was used, so it counts as used: %s", error)
        is_used = True
    return private_saves.NOT_ASKED if is_used else None


def use_up_the_request(turn: AgentTurn, name: str) -> None:
    try:
        app_actions.spend_approval(key_of_the_request(turn, name, typed_since_the_request(turn)[0]), asking_of_the_request(turn), is_always_noted=True)
    except OSError as error:
        log.warning("couldn't note a private request as used: %s", error)


def request_behind_a_job(turn: AgentTurn, name: str) -> str:
    if name not in STARTS_A_JOB or turn.run.background or turn_limits.is_private():
        return ""
    if person_memory.is_shared(turn.config) or person_memory.passes_on_words(turn.config):
        return ""
    return helper_jobs.own_request(private_saves.request_behind(typed_by_user(turn)))


def own_request(turn: AgentTurn) -> str:
    typed = typed_by_user(turn)
    return typed[-1] if typed else ""


def question_just_before(messages: list) -> str:
    asked_at = max((index for index, message in enumerate(messages) if message.get("role") == "user"), default=0)
    before = [message for message in messages[:asked_at] if message.get("role") in ("user", "assistant")]
    return message_text(before[-1]) if before and before[-1].get("role") == "assistant" else ""


def has_read_outside_the_home(turn: AgentTurn, arguments: dict, prepared: app_actions.Prepared) -> bool:
    before = situation(turn)
    recent = tuple(name for name in before.recent_tools if name not in home_assistant.TOOLS)
    now = auto_ask.looking_at(arguments, replace(before, recent_tools=recent))
    read = [name for name in now.names() if name not in home_assistant.TOOLS]
    read_apart = [source for source in turn.split.sources if source.label != turn_sources.HOME_NAMES] if turn.split else []
    takes_it_from_a_recent_chat = now.follows_a_recent_chat and not says_yes_to_the_card_just_shown(turn, prepared)
    return bool(read_apart or takes_it_from_a_recent_chat or turn_sources.outside_kinds(read, turn.rules))


def says_yes_to_the_card_just_shown(turn: AgentTurn, prepared: app_actions.Prepared) -> bool:
    if policy.covers(auto_ask.action_on(turn.chat_approved), auto_ask.action_on(prepared.card)):
        return True
    return policy.is_plain_approval(own_request(turn)) and home_assistant.is_offered_in(prepared.needs_own_words, question_just_before(turn.messages))


def is_the_owners_own_request(turn: AgentTurn, prepared: app_actions.Prepared) -> bool:
    said = own_request(turn)
    if said not in own_words(turn)[-1:]:
        return False
    if policy.is_plain_approval(said):
        return says_yes_to_the_card_just_shown(turn, prepared)
    return says_yes_to_the_card_just_shown(turn, prepared) or home_assistant.is_asked_for(prepared.needs_own_words, said)


def why_a_device_stays_as_it_is(turn: AgentTurn, prepared: app_actions.Prepared, has_read_outside: bool) -> str:
    if app_actions.others_take_part(turn.config):
        return home_assistant.NOT_NAMED_TO_OTHERS
    return home_assistant.why_not(prepared.needs_own_words, has_read_outside)


def is_a_mail_to_the_owner(turn: AgentTurn, name: str, arguments: dict) -> bool:
    if name != "email_send" or arguments.get("cc") or not turn.is_chat or turn.run.client not in self_mail.OWN_APPS:
        return False
    if holds_a_quote(turn) or not is_for_the_owner_alone(turn) or yes_proof.refusal(turn.run.client_system, turn.run.client):
        return False
    return self_mail.is_asked_for(typed_in_each(turn), turn.messages)


def owners_address_for(turn: AgentTurn, name: str, arguments: dict) -> tuple[str, str | None]:
    if not is_a_mail_to_the_owner(turn, name, arguments):
        return "", None
    given = str(arguments.get("to") or "").strip()
    address, why_not = app_actions.own_address_or_why_not()
    is_left_to_arty = not given or self_mail.means_oneself(given)
    return (address, why_not) if is_left_to_arty or given.casefold() == address.casefold() else ("", None)


def run_app_action(turn: AgentTurn, call: dict, calls: list, name: str, arguments: dict) -> tuple[str | None, dict | None]:
    if turn.run.background:
        return app_actions.BACKGROUND_REFUSAL, None
    if missing := tool_arguments.told_what_is_missing(name, arguments, NATIVE_TOOLS.get(name)):
        return missing, None
    own_address, why_not = owners_address_for(turn, name, arguments)
    if why_not:
        return why_not, None
    said_by_the_model = {**arguments, "to": ""} if own_address else arguments
    arguments = {**arguments, "to": own_address} if own_address else arguments
    first_asked = asked_calls.asked_at(turn.chat_approved, [(name, arguments)], turn.messages)
    passed = time_passed_since_asked(turn, [(name, arguments)])
    asked_at = time.time() if first_asked is None or passed else first_asked
    with app_actions.as_asked_at(asked_at):
        prepared = app_actions.prepare(name, arguments, [*typed_by_user(turn), own_address], turn.config)
    if passed and isinstance(prepared, str):
        turn.keep_groups()
        return None, turn.outcome("done", answer=asked_calls.NEEDS_A_NEW_TIME.format(when=passed))
    if isinstance(prepared, str):
        return prepared, None
    can_do_harm = bool(prepared.needs_own_words)
    has_read_outside = can_do_harm and has_read_outside_the_home(turn, arguments, prepared)
    if has_read_outside or can_do_harm and not is_the_owners_own_request(turn, prepared):
        return reply_steps.failed(why_a_device_stays_as_it_is(turn, prepared, has_read_outside)), None
    card = with_auto_ask(turn, name, said_by_the_model, prepared.card)
    asked_about = [(name, app_actions.with_what_it_acts_on(arguments, prepared.acts_on))]
    if holds_for_approval(turn, card, asked_about, background_holds=False, always_asks=can_do_harm):
        return None, wait_for_approval(turn, card, call, calls, asked_about, asked_at)
    turn.chat_approved = None
    if is_asked_here(turn, card, can_do_harm) and (done_before := spent_already(turn, prepared.card)):
        return None, done_before
    with busy_voice.tool(name) as running:
        return running.came_back(held_actions.hold_or_run(name, arguments, lambda: carried_out_in_the_app(name, arguments, prepared),
                                                          turn.config, prepared.card)), None


def carried_out_in_the_app(name: str, arguments: dict, prepared) -> str:
    with reply_steps.tool(name, arguments) as ran, pc_takeover.scope():
        return ran.came_back(app_actions.carry_out(name, prepared))


def spent_key_of(turn: AgentTurn, card: str) -> str:
    return app_actions.spent_key(auto_ask.action_on(card), turn.approval_key or "")


def spent_already(turn: AgentTurn, card: str) -> dict | None:
    return used_before(turn, spent_key_of(turn, card), turn.asking)


def used_before(turn: AgentTurn, key: str, asking: new_asking.Asking | None) -> dict | None:
    try:
        done_at = app_actions.spend_approval(key, asking)
    except OSError as error:
        log.warning("couldn't note an approval as used, so it wasn't carried out: %s", error)
        return turn.outcome("done", answer=app_actions.CANT_NOTE_APPROVAL)
    if done_at is None:
        return None
    log.warning("a yes that was already used was sent again; not carrying out the same card twice")
    return turn.outcome("done", answer=app_actions.already_done(done_at, turn.config))


def give_the_yes_back(turn: AgentTurn, card: str) -> None:
    try:
        app_actions.give_back_approval(spent_key_of(turn, card))
    except OSError as error:
        log.warning("couldn't give back the yes to a write that was refused: %s", error)


def stored_facts_the_call_deletes(name: str, arguments: dict) -> list[tuple[str, str]] | None:
    if name == recall_left_out.DELETE_NAMES_TOOL:
        return memory_facts.stored_under(recall_left_out.names_in_tool_call(arguments))
    return memory_facts.stored_among(recall_left_out.forgotten_in_tool_call(arguments))


def call_hub_tool(name: str, arguments: dict, changes: memory_facts.ModelChanges | None = None) -> str:
    changes = changes if changes is not None else memory_facts.current_changes()
    if name not in memory_guard.GUARDED_TOOLS:
        return call_unguarded_hub_tool(name, arguments, changes)
    guarded = memory_guard.checked(name, arguments, changes)
    if guarded.arguments is None:
        return memory_guard.with_notes(memory_guard.NOTHING_LEFT, guarded.notes)
    result = call_unguarded_hub_tool(name, guarded.arguments, changes)
    if guarded.added and not connections.is_tool_failure(result):
        memory_guard.note_saved(guarded, changes)
    return memory_guard.with_notes(result, guarded.notes)


def call_unguarded_hub_tool(name: str, arguments: dict, changes: memory_facts.ModelChanges) -> str:
    if name == recall_left_out.ADD_TOOL:
        result = connections.hub.call(name, arguments)
        if not connections.is_tool_failure(result):
            memory_facts.note_added_by_the_model(recall_left_out.added_in_tool_call(arguments), changes)
        return result
    if name not in recall_left_out.MODEL_DELETE_TOOLS:
        return connections.hub.call(name, arguments)
    stored = stored_facts_the_call_deletes(name, arguments)
    result = connections.hub.call(name, arguments)
    if connections.is_tool_failure(result):
        return result
    notes = memory_facts.warn_deleted_unchecked(changes) if stored is None else memory_facts.drop_deleted_by_the_model(stored, changes)
    return "\n\n".join([result, *notes])


def paired(turn: AgentTurn, approved: bool = False) -> memory_facts.ModelChanges:
    changes = turn.memory_changes
    changes.pairing_seconds = max(memory_facts.SHORTEST_PAIRING_SECONDS, held_actions.window_seconds(turn.config))
    messages, state = getattr(turn, "messages", None), getattr(turn, "state", None)
    has_messages = isinstance(messages, list)
    earlier = reply_before_the_request(messages) if has_messages else ""
    owner_typed = typed_request(state, messages) if has_messages and isinstance(state, dict) else getattr(turn, "asked", "")
    own_texts = state.get("own") if isinstance(state, dict) else None
    changes.forget_ask = memory_facts.forget_ask(own_texts[-1] if own_texts else owner_typed, earlier)
    changes.read_outside = has_read_outside_before_memory(turn)
    changes.others_words = (person_memory.passes_on_words(getattr(turn, "config", None))
                            or has_messages and person_memory.holds_passed_on_words(messages))
    changes.outside_tools = tools_logged(turn)
    changes.said_mark = recall_left_out.message_mark(owner_typed)
    changes.approved = approved
    return changes


def mark_passed_on_words(config: dict, context: dict, messages: list = ()) -> None:
    if person_memory.passes_on_words(config) or person_memory.holds_passed_on_words(messages):
        context["untrusted"] = True


def has_read_outside_before_memory(turn: AgentTurn) -> bool:
    context = getattr(turn, "context", None)
    return getattr(turn, "read_outside_content", False) is True or (isinstance(context, dict) and bool(context.get("untrusted")))


def tools_logged(turn: AgentTurn) -> tuple[str, ...]:
    logged = getattr(turn, "tool_log", None)
    return tuple(logged) if isinstance(logged, (list, tuple)) else ()


def approved_call(turn: AgentTurn, reason: str | None) -> bool:
    return bool(reason) and bool(turn.approvals) and not policy.asks_only_as_unproven(reason)


def may_browse_by_sight(turn: AgentTurn) -> bool:
    if turn.is_unproven or not browser_sight.is_on(turn.config) or not turn.is_chat or not turn.approvals \
            or not is_for_the_owner_alone(turn):
        return False
    if turn_limits.is_private() or turn_limits.answers_only() or turn_limits.test_mark() or content_rules.is_remote(turn.config["model"]):
        return False
    return all(tool in connections.hub.routes for tool in browser_sight.TOOLS)


def click_by_sight(turn: AgentTurn, call: dict, calls: list, arguments: dict, approved: str | None = None) -> tuple[str | None, dict | None]:
    spot = browser_sight.find(arguments, turn.context, turn.run.deadline)
    if not isinstance(spot, browser_sight.Spot):
        return spot, None
    name = browser_sight.CLICK_TOOL
    cannot_tie = turn.context.pop("cannot_tie", False)
    reason = with_auto_ask(turn, name, {"target": spot.says}, browser_sight.why_ask(spot, turn.context, turn.rules, approved))
    turn.context["cannot_tie"] = cannot_tie
    if reason and holds_for_approval(turn, reason, [(name, arguments)]):
        return None, wait_for_approval(turn, reason, call, calls, [(name, arguments)])
    if reason and (done_before := spent_already(turn, reason)):
        return None, done_before
    if reason:
        turn.chat_approved = None
    end_if_the_user_stopped(turn.run)
    pressed = browser_sight.press(spot, turn.context, is_agreed=bool(reason))
    if pressed.was_clicked is not False:
        turn.clicks = max(turn.clicks, CLICK_WENT_THROUGH if pressed.was_clicked else CLICK_NOT_KNOWN)
        if not pressed.is_sure:
            turn.context["failed"].append((name, pressed.text))
    return pressed.text, None


def call_plugin_or_hub_tool(turn: AgentTurn, name: str, arguments: dict, reason: str | None) -> str:
    if plugin_store.is_plugin_tool(name):
        return plugin_tools.run(name, arguments, turn.checked_plugins.get(name, ""))
    home = page_grading.typed_home_address(arguments, address_the_owner_alone_asked_for(turn)) if name == page_grading.TOOL else ""
    if home:
        return connections.hub.call(name, arguments, home_address=home)
    press = policy.approved_press(name, arguments, turn.context, turn.rules) if approved_call(turn, reason) else ""
    if press:
        return connections.hub.call(name, arguments, approved_press=press)
    with connections.only_if_still(looks_of(turn).last_seen(name, arguments)):
        return call_hub_tool(name, arguments, paired(turn, approved_call(turn, reason)))


def asks_about_a_changed_file(turn: AgentTurn, reason: str | None, call: dict, calls: list, asked_about: tuple[str, dict]) -> dict | None:
    if not reason or not is_asked_here(turn, reason):
        return None
    turn.is_yes_used = False
    if turn.chat_approved and turn.approval_key:
        file_loss.keep(turn.approval_key, looks_of(turn).shown, new_asking.use_now(turn.asking))
    return wait_for_approval(turn, reason, call, calls, [asked_about])


def run_hub_call(turn: AgentTurn, call: dict, calls: list, name: str, arguments: dict) -> tuple[str | None, dict | None]:
    know_the_page(name, turn.context, arguments)
    if refused := policy.refused_unseen(name, arguments, turn.context, turn.rules):
        return refused, None
    sees_pages = name.startswith("workspace__browser_") and may_browse_by_sight(turn)
    clicks_by_sight = sees_pages and name == browser_sight.CLICK_TOOL
    approved = auto_ask.action_on(turn.chat_approved) if clicks_by_sight else None
    if browser_sight.was_agreed(approved, arguments, turn.context):
        result, outcome = click_by_sight(turn, call, calls, arguments, approved=approved)
        if result is not None:
            policy.remember_tool_result(turn.context, name, result, turn.rules)
        if result is not None or outcome is not None:
            return result, outcome
    reason = with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments))
    if reason and turn.run.background and turn.context.get("gave_up"):
        return turn.context["gave_up"], None
    if reason and holds_for_approval(turn, reason, [(name, arguments)]):
        # Ask in Arty's own words rather than handing the model an instruction it might echo.
        return None, wait_for_approval(turn, reason, call, calls, [(name, arguments)])
    if looks_of(turn).has_changed(name, arguments):
        reason = with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments))
        if asked := asks_about_a_changed_file(turn, reason, call, calls, (name, arguments)):
            return None, asked
    if reason and is_asked_here(turn, reason) and (done_before := spent_already(turn, reason)):
        return None, done_before
    is_what_the_yes_was_for = bool(not reason and asked_calls.asked_at(turn.chat_approved, [(name, arguments)], turn.messages))
    if is_what_the_yes_was_for:
        turn.is_yes_used = True
    if is_what_the_yes_was_for or reason and is_asked_here(turn, reason):
        agree_to_the_address(turn, name, arguments)
    if name == open_page.PAGE_OPENER:
        turn.context["opened_on_a_yes"] = is_agreed_address(turn, name, arguments)
    result = run_agreed_hub_call(turn, name, arguments, reason)
    if result == file_loss.CHANGED_SINCE:
        if reason and is_asked_here(turn, reason):
            give_the_yes_back(turn, reason)
        looks_of(turn).look(name, arguments)
        now_asks = with_auto_ask(turn, name, arguments, usual_approval_reason(turn, name, arguments))
        if asked := asks_about_a_changed_file(turn, now_asks, call, calls, (name, arguments)):
            return None, asked
    looks_of(turn).forget(name, arguments)
    if clicks_by_sight and browser_sight.NOT_FOUND.match(result):
        seen, outcome = click_by_sight(turn, call, calls, arguments)
        if outcome is not None:
            return None, outcome
        result = seen or result
    if sees_pages:
        result = browser_sight.with_hint(name, result)
    policy.remember_tool_result(turn.context, name, result, turn.rules)
    if reason:
        is_missed, approved = bool(click_rules.NOT_AS_AGREED.match(result)), turn.chat_approved
        turn.missed_yes, turn.chat_approved = approved if is_missed else None, None
        if turn.missed_yes and (ended := end_after_another_late_yes(turn, name, arguments)):
            return None, ended
    return result, None


def end_after_another_late_yes(turn: AgentTurn, name: str, arguments: dict) -> dict | None:
    know_the_page(name, turn.context, arguments)
    again = why_a_yes_did_not_count(turn, [(name, arguments)])
    if not again.is_the_end:
        return None
    turn.keep_groups()
    return turn.outcome("done", answer=again.why)


def run_agreed_hub_call(turn: AgentTurn, name: str, arguments: dict, reason: str | None, hold_or_run=None) -> str:
    hold_or_run = hold_or_run or held_actions.hold_or_run
    snapshot_before_desktop_work(turn, name)
    quick_first.about_to_use(name)
    with busy_voice.tool(name) as running:
        result = running.came_back(
            tool_sandbox.run_confined(name, lambda: shopping.fetch_tool_text(arguments), str)
            if name == docs_reading.FETCH_TOOL else
            hold_or_run(name, arguments, lambda: call_plugin_or_hub_tool(turn, name, arguments, reason), turn.config))
    if name == voice_check.LINK_TOOL and not connections.is_tool_failure(result):
        app_actions.note_written(str(arguments.get("body") or ""))
    return result


def snapshot_before_desktop_work(turn: AgentTurn, name: str):
    task, config = turn.run.task, turn.config
    if turn_limits.test_mark():
        return
    if turn.run.background and task and name.startswith("workspace__") and not task.get("snapshot_taken") \
            and config.get("background", {}).get("snapshot_before_desktop_work") and "homelab__snapshot_desktop" in connections.hub.routes:
        log.info("task %s: snapshot before desktop work: %s", task["id"], connections.hub.call("homelab__snapshot_desktop", {"note": f"before task #{task['id']}: {task['title']}"}))
        task["snapshot_taken"] = 1
        store.update_task(task["id"], snapshot_taken=1)


def was_not_run(name: str, result: str) -> bool:
    if isinstance(result, NotRun) or result.startswith((*HELD_CALL_RESULTS, tool_sandbox.refused_start(name))):
        return True
    return name in NATIVE_TOOLS and name not in known_tools.ONLY_READS and bool(held_actions.NOT_DONE.search(result))


def with_failure_noted(failed: list, name: str, result: str) -> str:
    if name != "use_tools" and TOOL_FAILED.search(result):
        failed.append((name, result.strip().splitlines()[0][:200] if result.strip() else "no result"))
        return result + FAILED_NOTE
    if result.startswith(NOT_SENT_IN_A_TEST):
        failed.append((name, result[:200]))
    return result


def record_tool_result(turn: AgentTurn, name: str, arguments: dict, result: str, shown_note: str = ""):
    log.info("tool %s(%s) -> %d chars", name, turn_limits.for_the_log(json.dumps(arguments)[:200]), len(result))
    mark = {NOT_RUN: True} if isinstance(result, NotRun) else {}
    result = with_failure_noted(turn.context["failed"], name, result)
    turn.add({"role": "tool", "content": result + shown_note, "tool_name": name, **mark})
    if own_results_read_outside_content([name], turn.rules):
        turn.read_outside_content = True
    if turn.run.background and turn.run.task:
        save_progress(turn.run.task, turn.state, turn.requested)


FAILED_AFTER_A_YES = "failed_after_a_yes"
HIDDEN_TOOL_RESULT = "That tool isn't available here."
REFUSED_STEPS_BEFORE_STOPPING = 2
HELD_ARGUMENTS = {"left_out": "these arguments held part of Arty's own private instructions"}
UNNAMED_TOOL = "tool"
ASK_AGAIN = " Ask me again and I'll do it without that part."
HELD_CALLS_ANSWER = ("I stopped there and did nothing: my {calls} call{plural} still included part of my own private "
                     "instructions, which I never write, send or run." + ASK_AGAIN)
HELD_CALLS_NOT_MADE = ("I stopped there without making my {calls} call{plural}: {held} still included part of my own "
                       "private instructions, which I never write, send or run.")
STEPS_THAT_WORKED = " Before that, these steps did run: {steps}."
ASK_FOR_THE_WORDS = message_source.ASKED_FOR_THE_WORDS
SIBLING_OF_A_LACKING_CALL = f"{written_calls.NOTHING_HAPPENED} another call in this step was made without what it needs, so none of the step ran.)"
SIBLING_OF_A_REFUSED_CALL = (f"{written_calls.NOTHING_HAPPENED} another call in this step isn't possible here, so none of the step ran. "
                             "Make this call again on its own if it is still needed.)")
NOTHING_SENT = "Okay, I haven't sent anything."


agent_sessions = AgentSessions()
