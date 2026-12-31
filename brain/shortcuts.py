import json
import logging
import re
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import abilities
import app_actions
import auto_ask
import calendar_feed
import chat_search
import connections
import content_rules
import content_screen
import desktop_look
import email_watch
import greetings
import memory_tidy
import models
import own_web_apps
import thinking_choice
import personal
import phone
import pointed_text
import policy
import quick
import recall_left_out
import reminder_replies
import research
import safety
import screen_review
import shopping
import said_to_them
import skill_requests
import style
import tryout_places
import turn_limits
import turns_taken
import undo
import weather
import web_app_tools
import writing_voice

from archive import MADE_IN, message_text, archive_records, current_chat, is_from_a_remote_model
from settings import ARTY_ENGINE_URL
from shortcut_prompts import QUIZ_JUDGE_PROMPT, RECAP_PROMPT
from native_tools import NATIVE_TOOLS
from reply_rules import (REMIND_REQUEST, CHAT_APP, reminder_ask, DO_REQUEST, ADDRESSED_PROMPT, APP_NOTES,
    without_app_notes, user_words, VOICE_MODE, ON_A_PHONE_CALL)
from schedules import CANCEL_REMINDER, NOT_SET_AS_ASKED, cancel_by_name, set_reminder
from memory_facts import REMEMBER_REQUEST, FORGET_REQUEST
from connections import complete_text, complete_without_thinking, classify_text

log = logging.getLogger("brain")


ASKED_TO_DO = re.compile(r"^\W*(?:(?:hey |hi )?arty,?\s*)?(?:please|can you|could you|would you|will you|i want you to|i need you to)\b",
                         re.IGNORECASE)


LOCAL_MODEL_NEEDED = "That needs your own things on this server, which a remote model can't reach: pick a local model for that, such as {home}."
KEPT_HOME_BY_A_RULE = "One of your rules keeps that at home, and this would have gone to a remote model: pick a local model for that."


def judging_config(config: dict) -> dict:
    return connections.load_config() if models.is_remote(config.get("model", "")) else config


def needs_owner_data(said: str, client: str = "") -> bool:
    asks = (personal.QUIZ_START.search, TALKED_ABOUT.search, lambda text: phone_action(text, client), camera_action,
            REMIND_REQUEST.search, CANCEL_REMINDER.match, undo.is_request, quick.asks_for_ips, quick.calendar_add, quick.list_add,
            email_watch.is_request, email_watch.is_unread_request, REMEMBER_REQUEST.match, FORGET_REQUEST.match,
            memory_tidy.is_restore_request, desktop_look.GRANT.search, desktop_look.REVOKE.search, desktop_look.is_request,
            style.is_learn_request, style.is_new_draft, chat_search.is_request, skill_requests.is_request,
            writing_voice.is_request)
    return any(ask(said) for ask in asks)


def addressed_to_arty(config, heard: str, conversation: list[dict]) -> bool:
    previous = next((message_text(m) for m in reversed(conversation) if m.get("role") == "assistant"), "") or "(nothing yet)"
    config = judging_config(config)
    try:
        reply = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", timeout=60, body=models.for_runner(config, {
            "model": config["model"], "stream": False, "format": "json", "think": False,
            "options": {"temperature": 0, "num_predict": 20},
            "messages": [{"role": "user", "content": ADDRESSED_PROMPT % (previous[-400:], heard[:400])}]}))
        return json.loads(reply["message"]["content"]).get("for_arty") is not False
    except Exception as error:
        log.warning("couldn't tell whether a voice message was for Arty: %s", error)
        return True


# "What did we talk about earlier / today / yesterday?"
TALKED_ABOUT = re.compile(r"\bwhat (did|have) (we|i) (talk|chat|ask|say)(ed)?( you)?( about)?\b|\bwhat were we (talking|chatting) about\b"
                          r"|\bwhat (did|have) (we|i) (get|got|been) up to\b|\bwhat (did|have) we (do|done|get done)\b", re.IGNORECASE)
THIS_WEEK = re.compile(r"\b(this|the past|the last) week\b", re.IGNORECASE)
RECAP_TURN_CHARS = 200
RECAP_MAX_TURNS = 30
RECAP_MAX_BULLETS = 5


def recap_conversations(config, said: str) -> str:
    """What was talked about today, yesterday or this week (as asked), from the archive, summarised."""
    yesterday = "yesterday" in said.lower()
    week = bool(THIS_WEEK.search(said))
    day = (datetime.now() - timedelta(days=1 if yesterday else 0)).date().isoformat()
    week_start = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
    turns, left = [], recall_left_out.left_out()
    folders = reversed(tryout_places.chat_folders(Path(config["conversations_dir"])))
    for path in [path for folder in folders for path in sorted(folder.glob("*.jsonl"))[-2:]]:
        for line in path.read_text().splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            in_range = record.get("time", "") >= week_start if week else record.get("time", "").startswith(day)
            if in_range and not is_from_a_remote_model(record) and record.get("user") and not record["user"].startswith("[background task") \
                    and not recall_left_out.is_forgotten(record, left):
                turns.append(f"USER: {APP_NOTES.sub('', record['user'])[:RECAP_TURN_CHARS]}\nARTY: {str(record.get('assistant'))[:RECAP_TURN_CHARS]}")
    if not turns:
        return "We haven't talked this week." if week else "We didn't talk yesterday." if yesterday else "We haven't talked yet today."
    when = "this week" if week else "yesterday" if yesterday else "today"
    summary = complete_text(RECAP_PROMPT.format(when=when, turns="\n\n".join(turns[-RECAP_MAX_TURNS:]))).strip()
    # Only the bullet points: small models sometimes echo the instructions or add a lead-in first.
    bullets = []
    for line in summary.splitlines():
        if line.lstrip().startswith(("-", "*", "•")) and line.strip().lower() not in {b.strip().lower() for b in bullets}:
            bullets.append(line)
    bullets = [re.sub(r"^(\s*[-*•]\s*)(the )?user\b", r"\1You", line, flags=re.I) for line in bullets]
    return "\n".join(bullets[:RECAP_MAX_BULLETS]) if bullets else summary


WEATHER_QUESTION = re.compile(r"\b(weather|forecast|rain(ing|y)?|snow(ing)?|temperature|umbrella|sunny|windy)\b", re.I)
MAKING_TOOLS = {"schedule_task", "calendar_add", "list_add", "note_save", "deadline_add", "card_add"}
CHANGING_TOOLS = {"list_done", "list_clear", "calendar_change", "calendar_remove", "cancel_scheduled", "note_delete", "deadline_done"}
TURN_SECONDS = 15 * 60
TURN_SLACK_SECONDS = 5
UNDO_TOOL = "undo"
SAVED_WITHIN_SECONDS = 1
STAYS_UNDONE = "I hadn't done that yet, I had only asked: {asked}. I won't do it, and nothing else was changed."
STAYS_UNDONE_BESIDE_MORE = ("I hadn't done that yet, I had only asked: {asked}. I won't do it. What I did before I asked is still done: "
                            "say \"undo that\" again to take it back.")
STAYS_UNDONE_LONG_AGO = ("I hadn't done that yet, I had only asked: {asked}. I won't do it. If I did something before I asked, "
                         "I can't undo that any more.")
CANT_TELL_WHAT_TO_UNDO = ("I can't tell any more what the last thing I did here was, so I haven't undone anything. "
                          "Tell me what to change back and I'll do that.")
NOTHING_TO_UNDO = ("The last thing I did wasn't setting, adding or changing something (a reminder, event, list item, note, deadline or "
                   "card), so there's nothing for me to undo.")


def stays_undone(asked: str, turn: str, at: float) -> str:
    did_more = bool(turn) and (app_actions.was_last_used_in(turn) or undo.did_something_in(turn))
    if did_more:
        reminder_replies.speaks_of(turn)
    is_all_known = bool(turn) and undo.is_within_reach(at)
    return (STAYS_UNDONE_BESIDE_MORE if did_more else STAYS_UNDONE if is_all_known else STAYS_UNDONE_LONG_AGO).format(asked=auto_ask.without_why(asked))


def is_a_later_turn_kept(config, noted: reminder_replies.Asked) -> bool:
    chat, has_seen_another = current_chat.get(), False
    for record in archive_records(config):
        finished = datetime.fromisoformat(record["time"]).timestamp()
        if finished < int(noted.at):
            return False
        is_this_chat = record.get("chat", "") == chat and (chat or reminder_replies.question_key(record["user"]) == noted.question)
        if not is_this_chat:
            continue
        if record.get(MADE_IN) == noted.turn:
            return has_seen_another
        speaks_of_the_noted_one = UNDO_TOOL in (record.get("tools") or []) and finished <= noted.at + SAVED_WITHIN_SECONDS
        if speaks_of_the_noted_one:
            return False
        if finished > noted.at:
            return True
        has_seen_another = True
    return False


def was_followed_by_another(config, noted: reminder_replies.Asked) -> bool:
    try:
        return turns_taken.has_begun_another_since(current_chat.get(), noted.at) or is_a_later_turn_kept(config, noted)
    except (KeyError, ValueError, OSError, sqlite3.Error) as error:
        log.warning("couldn't check whether a noted turn was the last one, so undo leaves it as it is: %s", error)
        return True


def undo_last_turn(config) -> str:
    last_reply, before = reminder_replies.last_reply(), reminder_replies.last_asked()
    if before.is_from_the_disk and was_followed_by_another(config, before):
        before = reminder_replies.UNKNOWN
    if asked := policy.asked_reason(last_reply):
        return stays_undone(asked, before.turn, before.at)
    if turn_limits.is_private() or before.turn and undo.is_within_reach(before.at):
        return undo_what_was_done_in(before.turn, last_reply)
    if reminder_replies.was_asked_before():
        return CANT_TELL_WHAT_TO_UNDO
    try:
        last = next(archive_records(config), None)
        finished = datetime.fromisoformat(last["time"]).timestamp() if last else None
    except (KeyError, ValueError, OSError):
        last, finished = None, None
    if last is None or finished is None:
        return NOTHING_TO_UNDO
    if asked := policy.asked_reason(last.get("assistant") or ""):
        return stays_undone(asked, last.get(MADE_IN) or "", finished)
    if reminder_replies.is_newer_than(last.get(MADE_IN) or ""):
        return CANT_TELL_WHAT_TO_UNDO
    if not (MAKING_TOOLS | CHANGING_TOOLS | app_actions.ASKS_FIRST) & set(last.get("tools") or []):
        return NOTHING_TO_UNDO
    return undo_what_was_done_in(last.get(MADE_IN) or "", last_reply, (finished - TURN_SECONDS, finished + TURN_SLACK_SECONDS))


def undo_what_was_done_in(turn: str, last_reply: str, made_between: tuple[float, float] | None = None) -> str:
    if app_actions.was_last_used_in(turn):
        card, nothing = app_actions.undo_card()
        return policy.approval_question(auto_ask.in_sight(card)) if card else nothing
    undone = undo.undo_last(made_between=made_between, made_in=turn, agreed_to=last_reply)
    if undo.asks_in(undone):
        reminder_replies.speaks_of(turn)
    return undone or NOTHING_TO_UNDO


def text_for(told: dict) -> dict:
    action = {"kind": "text", "who": told["people"][0], "body": said_to_them.text_body(told)}
    return {**action, "others": told["people"][1:]} if len(told["people"]) > 1 else action


def phone_action(said: str, client: str = "") -> dict | None:
    if told := said_to_them.tell_request(said):
        return text_for(told) if told["by_text"] else None
    return None if quick.refers_back(said) else phone.from_request(said) or phone.device_request(said, client)


def is_spoken(client_system: str) -> bool:
    return VOICE_MODE in client_system or ON_A_PHONE_CALL in client_system


def said_aloud(told: dict, client: str, client_system: str, user_name: str) -> str:
    reply = said_to_them.addressed(told, user_name)
    if is_spoken(client_system) or client not in phone.PHONE_CLIENTS:
        return reply
    return f"{reply}\n\n{said_to_them.text_offer(told)}"


def camera_action(said: str) -> dict | None:
    return None if quick.refers_back(said) else phone.camera_request(said)


def asks_for_something_else(said: str) -> bool:
    return bool(ASKED_TO_DO.search(said) or REMIND_REQUEST.search(said) or phone.from_request(said) or said_to_them.tell_request(said)
                or undo.is_request(said) or quick.calendar_add(said) or quick.list_add(said) or TALKED_ABOUT.search(said))


def quick_action(said: str, after_a_question: bool = False, may_change: bool = True) -> tuple[str, str] | None:
    """(reply, what was done) for an everyday request done directly by code (reminders, calendar, lists), or None.
    A small model mangles these tool calls and then says they worked; code does them reliably."""
    if not after_a_question and greetings.is_bare_greeting(said):
        return greetings.reply(datetime.now()), "greeting"
    if REMIND_REQUEST.search(said):
        ask = reminder_ask(said)
        if ask.has_more or not may_change:
            return None
        if ask.question:
            reminder_replies.note_question(NOT_SET_AS_ASKED)
            return ask.question, "schedule_task"
        if ask.parts():
            return set_reminder(ask.parts(), bool(CHAT_APP.search(said))), "schedule_task"
    if may_change and (cancelled := cancel_by_name(said)) is not None:
        return cancelled, "cancel_scheduled"
    is_asked_about_edits = undo.asks_in(reminder_replies.last_reply())
    if may_change and is_asked_about_edits and undo.is_request(said):
        return undo.LEFT_AS_IT_IS, UNDO_TOOL
    if may_change and (undo.is_request(said) or is_asked_about_edits and policy.is_plain_approval(said)):
        return undo_last_turn(connections.load_config()), UNDO_TOOL
    if abilities.is_question(said):
        connections.hub.refresh()
        config = connections.load_config()
        return abilities.describe(config.get("tool_groups", {}), set(connections.hub.routes) | set(NATIVE_TOOLS), config), "abilities"
    if worked_out := quick.calculate(said):
        return worked_out, "calculator"
    if WEATHER_QUESTION.search(said) and not DO_REQUEST.search(said) and (forecast := weather.answer(said, connections.load_config().get("weather"))):
        return forecast, "weather"
    if quick.asks_for_ips(said):
        connections.hub.refresh()
        if listed := quick.ip_list(connections.hub.call("homelab__proxmox_status", {})):
            return "Your servers' IP addresses:\n\n" + listed, "homelab__proxmox_status"
    if may_change and (found := quick.calendar_add(said)):
        return calendar_feed.add(*found), "calendar_add"
    if may_change and (found := quick.list_add(said)):
        return personal.list_add(found[1], found[0]), "list_add"
    if not REMIND_REQUEST.search(said) and not quick.MORE_THAN_ONE_THING.search(said) and \
            (honest := quick.cant_do(said, web_app_tools.is_set_up(own_web_apps.HOME_ASSISTANT))):
        return honest, "cant_do"
    return None


def is_answered_at_once(said: str, client: str = "", after_a_question: bool = False) -> bool:
    if quick.refers_back(said):
        return False
    reminder = reminder_ask(said) if REMIND_REQUEST.search(said) else None
    if reminder and reminder.has_more:
        return False
    is_greeting = not after_a_question and greetings.is_bare_greeting(said)
    is_reminder = reminder is not None and bool(reminder.question or reminder.parts())
    is_weather = bool(WEATHER_QUESTION.search(said)) and not DO_REQUEST.search(said) and not weather.is_about_elsewhere_or_climate(said)
    asks = (CANCEL_REMINDER.match, undo.is_request, abilities.is_question, quick.calculate, quick.asks_for_ips, quick.calendar_add,
            quick.list_add, quick.unclear_request, said_to_them.tell_request, camera_action, lambda text: phone_action(text, client))
    return is_greeting or is_reminder or is_weather or any(ask(said) for ask in asks)


def judge_answer(config, question: str, expected: str, given: str) -> tuple[bool, str]:
    config = judging_config(config)
    try:
        reply = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, {
            "model": config["model"], "stream": False, "format": "json", "think": False,
            "options": {"temperature": 0, "num_predict": 120},
            "messages": [{"role": "user", "content": QUIZ_JUDGE_PROMPT % (question, expected, given[:500])}]}))
        marked = json.loads(reply["message"]["content"])
        return bool(marked.get("correct")), str(marked.get("feedback") or "")[:200]
    except (OSError, ValueError, KeyError) as error:
        log.warning("quiz marking failed: %s", error)
        return False, "(I couldn't mark that one properly, so it'll come back soon.)"


def researched_answer(said: str, quick: bool, noting=lambda call_tool: call_tool) -> tuple[str, list[str]]:
    if quick:
        return research.run(said, noting(shopping.with_pinned_fetch(connections.hub.call)), complete_without_thinking,
                            pages=research.QUICK_PAGES, browser=False, classify=classify_text)
    return research.run(said, shopping.with_pinned_fetch(connections.hub.call), complete_without_thinking,
                        classify=classify_text)


def solo_conversation(messages):
    conversation = []
    for message in messages:
        if message.get("role") in ("user", "assistant"):
            conversation.append({"role": message["role"], "content": without_app_notes(message_text(message))})
    return conversation


REMOTE_SOLO_REFUSAL = "Remote models only answer through Arty: pick it as an Arty model, not as a model on its own."


def solo_turn(model_name, messages, client=""):
    if content_rules.is_remote(model_name):
        return REMOTE_SOLO_REFUSAL, [], {}, None
    config = connections.load_config()
    said = user_words(message_text(next((m for m in reversed(messages) if m.get("role") == "user"), {})), client)
    earlier = content_screen.earlier_text(message_text(m) for m in messages[:-1] if m.get("role") in content_screen.GUARD_ROLES)
    kinds = content_rules.safety_checks(config, model_name)
    if declined := safety.check(said, config.get("crisis_help"), kinds, earlier) \
            or screen_review.declined(config, model_name, said, earlier) \
            or pointed_text.declined({**config, "model": model_name}, said, earlier, messages, kinds):
        kind, reply = declined
        return reply, [f"safety_{kind}"], {}, None
    body = thinking_choice.for_solo_model(models.for_runner(config, {
        "model": model_name, "messages": solo_conversation(messages), "stream": False, "keep_alive": config.get("keep_alive", "10m")}))
    reply = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=body)
    answer = ((reply.get("message") or {}).get("content") or "").strip()
    if declined_answer := content_screen.declined_reply(answer, content_screen.earlier_text([earlier, said]), said):
        return declined_answer, ["safety_minors"], {}, None
    return answer, [], reply, None
