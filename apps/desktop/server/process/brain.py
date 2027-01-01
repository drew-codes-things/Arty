"""Talks to Arty's brain (on the homelab; the root of this project) and runs its requests for this computer.

The brain does the thinking, holds the persona and long-term memory, and has its own
tools (web, homelab, its own desktop). This app adds the user's computer: the
computer_* tools in process.tools are offered as client tools (header
X-Arty-Client-Tools: 1), and when the brain calls one it runs here, after asking
the user first for anything risky, and the result goes back for the next step.
"""
import json
import re
import secrets
import threading
import time
from collections import Counter

import requests

from process import confirm
from process import reply_steps
from process import route
from process import stoppable
from process.config import load_config, resolve_data, write_private
from process.streamed_calls import CUT_OFF_REASONS, StreamedCalls, is_an_object, may_leave_out_arguments
from process.text_func.speech import TOOLS_NOTE_ECHO
from process.tools import context
from process.tools import registry as tools
from process.vision import look_times

_config = load_config()
_brain = _config.get("brain") or {}
API_KEY = str(_brain.get("api_key") or "")
MAIN_MODEL = "Arty"
RETIRED_MAIN_MODEL = "assistant-core"
AUTO_MODEL = "auto"
AUTO_NAME = "Arty Auto"
ANSWERED_VIA = "desktop"
AUTO_HINT = "Picks the best model for each message"
NOW_MAIN = {RETIRED_MAIN_MODEL, ""}
NAMED_BY_MODEL = ("arty/", "solo/")
OFFLINE_SUFFIX = " (offline)"
PICKER_TABS = ("Arty", "Choose a model")
REMOTE_SECTION = "Remote"
REMOTE_PREFIXES = ("remote/", "arty/remote/")
HELPER_MODELS = ("qwen2.5vl",)
MEMORY_ACTIONS = {"add", "edit", "delete", "forget-recent"}


def as_current_name(model_id):
    return MAIN_MODEL if model_id in NOW_MAIN else model_id


MODEL = as_current_name(str(_brain.get("model") or MAIN_MODEL))
STANDARD_FIELDS_ONLY = bool(_brain.get("standard_fields_only"))
STANDARD_FIELDS = ("model", "messages", "stream", "tools")
STANDARD_MESSAGE_FIELDS = ("role", "content", "tool_calls", "tool_call_id")
CLIENT_NAME = "desktop"
CHAT_ID_HEADER = "X-Arty-Chat-Id"
TURN_ID_HEADER = "X-Arty-Turn-Id"
TURN_ID_BYTES = 12
STOP_TURN_TIMEOUT_SECONDS = 10
THINKING_FIELD = "arty_thinking"
SPOKEN_FIELD = "arty_spoken"
QUICK_FIRST_FIELD = "arty_quick_first"
BUSY_VOICE_FIELD = "arty_busy_voice"
BUSY_LINE = "busy_line"
BUSY_LINE_CHARS = 300
PLAIN_VOICE_FIELD = "arty_plain_voice"
PLAIN_VOICE = "plain_voice"
RESULT_CARD_FIELD = "arty_result_card"
PICTURES_FEATURE = "pictures"
PICTURE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
BRAIN_CALL_TIMEOUT_SECONDS = 30
FORGET_RECENT_TIMEOUT_SECONDS = 75
OWN_PC_TIMEOUT_SECONDS = 60
LIVE_CAMERA_PATH, LIVE_CAMERA_STOP, LIVE_CAMERA_STARTED = "/live-camera", "stop", 201
LIVE_CAMERA_STEPS = ("frame", "alive", LIVE_CAMERA_STOP)
LIVE_CAMERA_FIELDS = ("agreed", "session", "picture")
_live_camera = {"session": "", "chat": ""}
OWN_PC_STEPS = ("tickets", "sessions", "take", "input", "release", "leave", "hand-back")
OWN_PC_SESSION_HEADER = "X-Arty-Pc-Session"
OWN_PC_PICTURE_HEADER = "X-Arty-Pc-Picture"
SETTINGS_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,63}")
SETTINGS_VERSION_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
ONLINE_MODELS_PATH = "/online-models"
ONLINE_PROVIDER_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
EXTRA_RUNTIMES_PATH = "/engine/extra-runtimes"
ENGINE_MODELS_PATH = "/engine/models"
CHECK_UP_PATH = "/models/check-up"
OWNER_KEY_PATTERN = re.compile(r"[!-~]{1,512}")
NOT_THE_OWNER_KEY = "That isn't the key of Arty's server."
HOLD_ID_PATTERN = re.compile(r"[0-9a-f]{1,64}")
UNDO_ID_PATTERN = re.compile(r"held-[0-9a-f]{1,64}|[a-z_]{1,40}-[0-9]{1,18}(?:-[0-9a-f]{1,64})?")
SCREEN_NOTE_TAG = "<screen>"
TIMEOUT_SECONDS = float(_brain.get("timeout_seconds", 600))
# The conversation sent with each message: HISTORY_TURNS to HISTORY_TURNS + HISTORY_STEP_TURNS exchanges.
HISTORY_TURNS = int(_brain.get("history_turns", 8))
HISTORY_STEP_TURNS = max(1, HISTORY_TURNS // 2)
MAX_TOOL_ROUNDS = int(_brain.get("max_tool_rounds", 60))
TOOL_RESULT_CHARS = 6000
STUCK_REPEATS = 3
MAX_SAME_STEP = 2
MAX_CLICKS_PER_REPLY = 15
CLICK_TOOLS = {"chrome_click"}
MEDIA_PATH = re.compile(r"/arty-files/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[^/?#]+$")
MEDIA_TIMEOUT_SECONDS = 120
TOOLS_USED_NOTE = "For your reply above, you used or tried these tools on their computer: "
TOOLS_NOTE_END = " (a note for you, not something to repeat)"
REPEATED_STEP_NOTE = ("\n\n(You did exactly this step in your last turn too. Doing it a third time won't change anything: "
                      "try something different, or tell them plainly what happened.)")
STOPPED_REPEATING = "I stopped there: I was {doing} over and over and it wasn't getting anywhere. Tell me what you'd like me to try instead."
STOPPED_CLICKING = ("I stopped after {clicks} clicks in this one reply, which is more than a task like this should need. "
                    "Tell me if you want me to keep going.")
DECLINED_STEP = ("The user said no to this step when asked, so it was not done. "
                 "Tell the user they said no to it, in those plain words. It was their choice, not a restriction, "
                 "a setting or an error, so do not describe it as one, and do not try another way round it. "
                 "Ask what they would like instead.")
WITHDRAWN_STEP = ("Not run: the user interrupted, so this request was withdrawn and nothing was done. "
                  "Do not say it was done or that they said no; ask whether they still want it.")
UNANSWERED_STEP = ("The user did not answer the question about this step in time, so it was not done. "
                   "Tell the user it was not done because they did not answer, and ask whether they want it done.")
BROKE_OFF = "The answer broke off in the middle of a step, so I didn't do that step."
BROKEN_OFF_STEP = ("Not done: your answer broke off before this step was complete. Nothing was done. If the step is still needed, "
                   "send it again, whole and shorter.")
BROKEN_OFF_ROUND = "broken off"
NAMELESS_TOOL = "unknown"
CALL_ID_BYTES = 6
WITHHELD_STEPS = (DECLINED_STEP, WITHDRAWN_STEP, UNANSWERED_STEP)
TYPED_NOTE_TAG = re.compile(r"<(\s*/?\s*(?:context|screen)\b[^<>]*)>", re.I)
TYPED_NOTE_TAG_ESCAPED = "\u2039\\1\u203a"
ANGLE_BRACKETS = str.maketrans("", "", "<>")
MAX_SAVED_ACTIONS = 30
STOP_POINT = ""
MAX_SAVED_ACTION_CHARS = 80

DESKTOP_NOTE = """

You are talking through Arty Desktop, the app on the user's own Linux PC (KDE Plasma).
The computer_* tools act on THEIR computer, the one in front of them, not on your own
desktop VM: use them when they ask you to do something on "my computer", "my screen",
or in an app they have open. Look at the screen (computer_look) before clicking, and
check it again after acting. Your reply is read aloud: keep it short and spoken, with no
markdown, lists or links unless they ask to see them."""

_history_lock = threading.Lock()


class BrainError(RuntimeError):
    """The brain couldn't be reached or refused the request; the message is for the user."""


class BrainUnreached(BrainError):
    pass


class BrainKeyRefused(BrainError):
    pass


class BrainTimeout(BrainError):
    pass


class Activity(str):
    """Yielded by llm_stream around tool use. It is an empty string, so a caller that only
    joins the words is unaffected; one that wants to show progress reads `label` and
    `where`. With `confirm` set it is a question for the user, answered at POST /confirm."""

    def __new__(cls, label, where, confirm=None):
        piece = super().__new__(cls, "")
        piece.label, piece.where, piece.confirm = (label if confirm else _without_angle_brackets(label)), where, confirm
        return piece


class TurnNumbers(str):
    def __new__(cls, report):
        piece = super().__new__(cls, "")
        piece.report = report
        return piece


class ResultCard(str):
    def __new__(cls, card):
        piece = super().__new__(cls, "")
        piece.card = card
        return piece


class BusyLine(str):
    def __new__(cls, text):
        piece = super().__new__(cls, "")
        piece.text = text
        return piece


class PlainVoice(str):
    pass


class StepNews(str):
    def __new__(cls, step):
        piece = super().__new__(cls, "")
        piece.step = step
        return piece


class RoundSteps(str):
    def __new__(cls, timeline):
        piece = super().__new__(cls, "")
        piece.timeline = timeline
        return piece


class LastRound(str):
    def __new__(cls, text):
        piece = super().__new__(cls, "")
        piece.text = text
        return piece


def turn_numbers(reports, computer_steps):
    known = [report for report in reports if isinstance(report, dict)]
    if not known:
        return None
    combined = {key: known[0][key] for key in ("model", "role", "auto", "context_window", "persist", "pick") if key in known[0]}
    combined["steps"] = sum(int(report.get("steps") or 0) for report in known) + computer_steps
    if any("thinking_used" in report for report in known):
        combined["thinking_used"] = any(report.get("thinking_used") is True for report in known)
    if started := [report["picture"] for report in known if isinstance(report.get("picture"), dict)]:
        combined["picture"] = started[-1]
    measured = [report for report in known if isinstance(report.get("usage"), dict)]
    if measured:
        combined["usage"] = measured[-1]["usage"]
        combined["context_window"] = measured[-1].get("context_window", combined.get("context_window"))
    return combined


# ---------- history ----------

def _history_path():
    return resolve_data(_config.get("history_file") or "chat_history.json")


def load_history():
    with _history_lock:
        path = _history_path()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return data if isinstance(data, list) else []


def _save_history(messages):
    with _history_lock:
        path = _history_path()
        tmp = path.with_suffix(".tmp")
        write_private(tmp, json.dumps(messages, ensure_ascii=False))
        tmp.replace(path)


def _now_seconds():
    return int(time.time())


def save_turn(user_text, reply, actions=(), numbers=None, rate_text="", asked_at=None, timeline=None):
    """Keeps the exchange as the user heard it (a cut-off reply is saved cut off)."""
    if not user_text:
        return
    saved_at = _now_seconds()
    answer = {"role": "assistant", "content": reply or "(no reply)", "time": saved_at}
    if actions:
        answer["actions"] = [str(action)[:MAX_SAVED_ACTION_CHARS] for action in list(actions)[:MAX_SAVED_ACTIONS]]
    if numbers:
        answer["arty"] = dict(numbers)
    if rate_text:
        answer["rate_text"] = rate_text
    if timeline:
        answer["timeline"] = timeline
    history = load_history() + [{"role": "user", "content": user_text, "time": asked_at or saved_at}, answer]
    _save_history(trimmed(history))


def _without_angle_brackets(label):
    return label.translate(ANGLE_BRACKETS) if isinstance(label, str) else label


def _with_typed_tags_escaped(text):
    return TYPED_NOTE_TAG.sub(TYPED_NOTE_TAG_ESCAPED, text)


def _tools_note(actions):
    labels = "; ".join(_without_angle_brackets(str(action)) for action in actions or ())
    return f"\n\n<context>{TOOLS_USED_NOTE}{labels}{TOOLS_NOTE_END}</context>" if actions else ""


def _without_tools_note(text):
    cleaned = TOOLS_NOTE_ECHO.sub("", text)
    return cleaned.strip() if cleaned != text else text


def _with_time(sent, message):
    stamp = message.get("time")
    is_a_time = isinstance(stamp, (int, float)) and not isinstance(stamp, bool)
    return {**sent, "time": stamp} if is_a_time else sent


def _as_sent(history):
    sent, pending_note = [], ""
    for message in history:
        role, content = message.get("role"), message.get("content")
        if role == "assistant":
            sent.append(_with_time({"role": role, "content": _without_tools_note(str(content or ""))}, message))
            pending_note = _tools_note(message.get("actions"))
            continue
        if role == "user":
            content = f"{_with_typed_tags_escaped(str(content or ''))}{pending_note}"
        sent.append(_with_time({"role": role, "content": content}, message))
        if role == "user":
            pending_note = ""
    return sent, pending_note


def trimmed(history):
    """Cuts the conversation back to HISTORY_TURNS exchanges in one go once it's grown by HISTORY_STEP_TURNS.
    Its start then stays put for several messages, so the brain's cached prompt stays valid; dropping the
    oldest exchange every time would make the model re-read the whole conversation on every message."""
    if len(history) > (HISTORY_TURNS + HISTORY_STEP_TURNS) * 2:
        return history[-HISTORY_TURNS * 2:]
    return history


def reset_history():
    if left_behind := _saved_chat_id():
        threading.Thread(target=forget_pictures, args=(left_behind,), name="forget-pictures", daemon=True).start()
    _save_history([])
    with _history_lock:
        _new_chat_id()


CHAT_ID_BYTES = 12
CHAT_ID_PATTERN = re.compile(r"[0-9a-f]{%d}|check-in-[0-9]{1,18}-[0-9a-f]{16}" % (CHAT_ID_BYTES * 2))
_unsaved_chat = {"id": ""}


def _chat_id_path():
    return _history_path().with_suffix(".chat-id")


def _saved_chat_id():
    try:
        text = _chat_id_path().read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""
    return text if CHAT_ID_PATTERN.fullmatch(text) else ""


def _new_chat_id():
    return _keep_chat_id(secrets.token_hex(CHAT_ID_BYTES))


def _keep_chat_id(chat):
    try:
        write_private(_chat_id_path(), chat)
    except OSError as error:
        print(f"[chat-id] couldn't save this chat's id, keeping it in memory: {error}", flush=True)
        _unsaved_chat["id"] = chat
        return chat
    _unsaved_chat["id"] = ""
    return chat


def open_chat(chat, opening):
    if not isinstance(chat, str) or not CHAT_ID_PATTERN.fullmatch(chat) or not isinstance(opening, str) or not opening.strip():
        raise BrainError("Arty's brain sent a check-in this app can't read")
    _save_history([{"role": "assistant", "content": opening, "time": _now_seconds()}])
    with _history_lock:
        _keep_chat_id(chat)


def chat_id():
    with _history_lock:
        return _saved_chat_id() or _unsaved_chat["id"] or _new_chat_id()


# ---------- the brain ----------

def _base():
    return route.base()


def _headers(**extra):
    return {"Authorization": f"Bearer {API_KEY}", **extra, **route.access_headers()}


def _typed_key_header(typed_key):
    return {"Authorization": f"Bearer {typed_key}"} if typed_key else {}


def _is_a_screen_look(messages):
    latest = next((message for message in reversed(messages) if message.get("role") == "user"), {})
    return SCREEN_NOTE_TAG in str(latest.get("content") or "")


def _turn_headers(messages):
    named = {} if _is_a_screen_look(messages) else {"X-Arty-Named-Model": "1"}
    return {"X-Arty-Client-Tools": "1", "X-Arty-Skip-Groups": "browser,screen,windows", **named}


def thinking_option(thinking):
    return {} if thinking is None else {"thinking": thinking}


def spoken_option(spoken):
    return {"spoken": True} if spoken else {}


def _withheld_calls(messages):
    return {message.get("tool_call_id") for message in messages
            if message.get("role") == "tool" and str(message.get("content")).startswith(WITHHELD_STEPS)}


def _busy_words(busy):
    words = busy.get("text") if isinstance(busy, dict) else None
    return words.strip()[:BUSY_LINE_CHARS] if isinstance(words, str) else ""


_open_turns = {}


def _stop_turn(turn, chat):
    try:
        requests.post(f"{_base()}/chat/turns/{turn}/stop", json={}, timeout=STOP_TURN_TIMEOUT_SECONDS,
                      headers=_headers(**{TURN_ID_HEADER: turn, CHAT_ID_HEADER: chat}))
    except (route.UnprovenBrain, requests.RequestException) as error:
        print(f"[brain] couldn't tell Arty's brain to stop: {type(error).__name__}", flush=True)


def stop_open_turns():
    for turn, chat in list(_open_turns.items()):
        threading.Thread(target=_stop_turn, args=(turn, chat), name="stop-turn", daemon=True).start()


def _only(names, fields):
    return {name: fields[name] for name in names if name in fields}


def _with_standard_fields_only(body):
    return {**_only(STANDARD_FIELDS, body), "messages": [_only(STANDARD_MESSAGE_FIELDS, message) for message in body["messages"]]}


def _as_tool_calls(streamed):
    return [{"id": call.id or f"call_{secrets.token_hex(CALL_ID_BYTES)}", "type": "function",
             "function": {"name": call.name, "arguments": call.arguments}} for call in streamed]


def _undone_round(content, calls):
    shown = []
    for call in calls:
        name, arguments = call["function"]["name"], call["function"]["arguments"]
        shown.append({**call, "function": {"name": name or NAMELESS_TOOL, "arguments": arguments if is_an_object(arguments) else "{}"}})
    return [{"role": "assistant", "content": content or None, "tool_calls": shown},
            *({"role": "tool", "tool_call_id": call["id"], "content": BROKEN_OFF_STEP} for call in shown)]


def _stream(messages, offer_tools, lead="", thinking=None, spoken=False):
    turn, chat = secrets.token_hex(TURN_ID_BYTES), chat_id()
    _open_turns[turn] = chat
    try:
        return (yield from _stream_turn(turn, chat, messages, offer_tools, lead, thinking, spoken))
    finally:
        del _open_turns[turn]


def _stream_turn(turn, chat, messages, offer_tools, lead, thinking, spoken):
    """Asks the brain, yielding the reply's text as it arrives (the brain sends the first sentences while
    the model is still writing), with `lead` in front of the first piece. Returns the whole message."""
    withheld = _withheld_calls(messages)
    body = {"model": MODEL, "messages": messages, "stream": True, "client": CLIENT_NAME, "features": [PICTURES_FEATURE], "chat_id": chat,
            reply_steps.FIELD: True, **_live_camera_field(chat)}
    if offer_tools:
        body["tools"] = offer_tools
    if thinking is not None:
        body[THINKING_FIELD] = thinking
    if spoken:
        body.update({SPOKEN_FIELD: True, QUICK_FIRST_FIELD: True, BUSY_VOICE_FIELD: True, PLAIN_VOICE_FIELD: True})
    if STANDARD_FIELDS_ONLY:
        body = _with_standard_fields_only(body)
    try:
        response = requests.post(
            f"{_base()}/chat/completions", json=body, timeout=(10, TIMEOUT_SECONDS), stream=True,
            # This app drives the user's own browser, screen and windows; the brain's versions act on its VM.
            headers=_headers(**_turn_headers(messages), **{CHAT_ID_HEADER: chat, TURN_ID_HEADER: turn}),
        )
    except route.UnprovenBrain as error:
        raise BrainError(str(error)) from None
    except requests.ConnectionError:
        route.recheck()
        raise BrainError(f"Can't reach Arty's brain at {route.describe()}. Is Arty's server on, and is this PC online?") from None
    except requests.Timeout:
        route.recheck()
        raise BrainError("Arty's brain took too long to answer.") from None
    with response:
        if stoppable.is_stopped():
            _stop_turn(turn, chat)
        if route.refused_key(response):
            raise BrainError(route.KEY_REFUSED)
        if response.status_code >= 400:
            try:
                detail = response.json().get("error", {}).get("message", "")
            except ValueError:
                detail = response.text[:200]
            raise BrainError(f"Arty's brain hit an error: {detail or response.status_code}")
        content, streamed, report = [], StreamedCalls(), None
        timeline, showed_steps = None, False
        is_finished, is_cut, may_be_blank = False, False, True
        try:
            for line in response.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data: "):
                    continue
                if line == "data: [DONE]":
                    is_finished = True
                    break
                event = json.loads(line[len("data: "):])
                is_cut = is_cut or bool(event.get("error"))
                arty = event.get("arty")
                if isinstance(arty, dict) and "step" in arty:
                    showed_steps = True
                    yield StepNews(arty["step"])
                elif isinstance(arty, dict) and BUSY_LINE in arty:
                    if line := _busy_words(arty[BUSY_LINE]):
                        yield BusyLine(line)
                elif isinstance(arty, dict) and PLAIN_VOICE in arty:
                    yield PlainVoice()
                elif isinstance(arty, dict):
                    timeline = arty.get("timeline", timeline)
                    rest = {name: value for name, value in arty.items() if name != "timeline"}
                    report = rest if rest or "timeline" not in arty else None
                card = event.get(RESULT_CARD_FIELD)
                if isinstance(card, dict) and card.get("call_id") not in withheld:
                    yield ResultCard(card)
                choice = (event.get("choices") or [{}])[0]
                delta, reason = choice.get("delta") or {}, choice.get("finish_reason")
                is_finished = is_finished or bool(reason)
                is_cut = is_cut or reason in CUT_OFF_REASONS
                may_be_blank = may_be_blank and may_leave_out_arguments(reason)
                if delta.get("content"):
                    yield (lead if not content else "") + delta["content"]
                    content.append(delta["content"])
                streamed.add_event(delta.get("tool_calls") or [])
        except requests.RequestException:
            raise BrainError("Lost the connection to Arty's brain partway through the answer.") from None
        except ValueError as error:
            raise BrainError(f"Arty's brain sent something unreadable: {error}") from None
    if showed_steps or timeline is not None:
        yield RoundSteps(timeline)
    has_ended = is_finished and not is_cut
    calls = streamed.finished(has_ended and may_be_blank, tools.NEEDING_ARGUMENTS)
    is_broken_off = bool(calls) and (not has_ended or not all(call.is_whole() for call in calls))
    return {"role": "assistant", "content": "".join(content), "tool_calls": _as_tool_calls(calls), "arty": report,
            "broken_off": is_broken_off}


ANNOUNCEMENT_WAIT_SECONDS = 55
ANNOUNCEMENT_RETRY_SECONDS = 30


def watch_announcements(on_announcement):
    """Follows the brain's feed of what Arty tells the user (reminders, briefings, task results,
    homelab alerts), from now on, calling on_announcement(item) with each feed item."""
    def follow():
        last = None
        while True:
            try:
                wait = 0 if last is None else ANNOUNCEMENT_WAIT_SECONDS
                response = requests.get(f"{_base().removesuffix('/v1')}/v1/announcements", timeout=wait + 15,
                                        params={"after": last or 0, "wait": wait}, headers=_headers())
                response.raise_for_status()
                feed = response.json()
                if last is not None:  # the first call only learns where "now" is
                    for item in feed["announcements"]:
                        on_announcement(item)
                last = feed["last"]
            except (requests.RequestException, ValueError, KeyError) as error:
                route.recheck()
                print(f"[brain] announcements unavailable ({error}); retrying", flush=True)
                time.sleep(ANNOUNCEMENT_RETRY_SECONDS)
    threading.Thread(target=follow, name="announcements", daemon=True).start()


def decide_task(task_id, action, card=""):
    """Answers a paused background task (approve, deny, done or cancel); returns the brain's reply."""
    try:
        response = requests.post(f"{_base()}/tasks/{int(task_id)}/{action}", json={"via": ANSWERED_VIA, **({"card": card} if card else {})}, timeout=30, headers=_headers())
    except requests.RequestException as error:
        raise BrainError(route.trouble(error)) from None
    try:
        return response.json().get("message") or response.json().get("error", {}).get("message", "") or "Done."
    except ValueError:
        return f"Arty's brain answered {response.status_code}."


def media(link):
    found = MEDIA_PATH.search(link.split("?", 1)[0])
    if not found or ".." in found.group(0):
        raise ValueError("That isn't a file from Arty.")
    try:
        response = requests.get(f"{_base().removesuffix('/v1')}{found.group(0)}", headers=_headers(),
                                timeout=(10, MEDIA_TIMEOUT_SECONDS), stream=True)
    except requests.RequestException as error:
        raise BrainError(f"Couldn't fetch that file: {route.trouble(error)}") from None
    if response.status_code != 200:
        response.close()
        raise BrainError(f"Arty's brain answered {response.status_code} for that file; it may have expired.")
    return response


def updates():
    """(the latest things Arty has sent, oldest first, the ids of tasks still waiting for an answer), for the
    window's Updates view."""
    headers = _headers()
    try:
        feed = requests.get(f"{_base()}/announcements", params={"after": 0, "wait": 0}, timeout=15, headers=headers)
        feed.raise_for_status()
        waiting = requests.get(f"{_base()}/tasks", params={"status": "waiting", "limit": 30}, timeout=15, headers=headers)
        waiting.raise_for_status()
        return feed.json()["announcements"], [task["id"] for task in waiting.json().get("tasks", [])]
    except (requests.RequestException, ValueError, KeyError) as error:
        raise BrainError(f"Couldn't read Arty's updates: {route.trouble(error)}") from None


def hearing_words():
    try:
        response = requests.get(f"{_base()}/hearing-words", timeout=10, headers=_headers())
        response.raise_for_status()
        return response.json()["words"]
    except (requests.RequestException, ValueError, KeyError) as error:
        raise BrainError(f"Couldn't reach Arty's hearing words: {type(error).__name__}") from None


def voice_help(messages):
    _status, answer = _brain_call("POST", "/voice/help", "ask whether someone needs help", {"messages": messages})
    help_text = answer.get("help") if isinstance(answer, dict) else None
    if not isinstance(help_text, str):
        raise BrainError("the brain's answer had no help text")
    return help_text


def calendar_call(method, path="", body=None):
    """Arty's calendar on the brain (GET events, POST an event, DELETE /<id>), for the window's calendar view."""
    try:
        response = requests.request(method, f"{_base()}/calendar{path}", json=body, timeout=60, headers=_headers())
        if route.refused_key(response):
            raise BrainError(route.KEY_REFUSED)
        return response.status_code, response.json()
    except (requests.RequestException, ValueError) as error:
        raise BrainError(f"Couldn't use Arty's calendar: {route.trouble(error)}") from None


def describe_endpoint():
    try:
        return _base()
    except route.UnprovenBrain:
        return f"{route.LOCAL_URL} (not proven, nothing sent)"


def current_model():
    return MODEL


def set_model(model_id):
    global MODEL
    MODEL = as_current_name(model_id)


def _own_label(entry):
    model, name = str(entry.get("label") or entry.get("model") or ""), str(entry.get("name") or entry["id"])
    return (model or name) if entry["id"].startswith(NAMED_BY_MODEL) else name


def _picker_label(entry):
    label = _own_label(entry)
    return label if entry.get("available") is not False or label.endswith(OFFLINE_SUFFIX) else label + OFFLINE_SUFFIX


def _is_remote(entry):
    return str(entry["id"]).startswith(REMOTE_PREFIXES) or str(entry.get("model") or "").startswith(REMOTE_PREFIXES)


def _is_helper(entry):
    model = str(entry.get("model") or "")
    return any(model.startswith(helper) or f"/{helper}" in str(entry["id"]) for helper in HELPER_MODELS)


def _is_labelled(entry):
    label = entry.get("label")
    return str(entry["id"]).startswith("arty/") and bool(label) and label != entry.get("model")


def _picker_entry(entry, name, group):
    return {"id": entry["id"], "name": name, "model": str(entry.get("model") or ""), "description": entry.get("description", ""),
            "private": entry.get("private") is True, "group": group,
            "can_think": entry["can_think"] if isinstance(entry.get("can_think"), bool) else None,
            **({"can_watch": False} if entry.get("can_watch") is False else {}),
            **({"levels": entry["levels"]} if isinstance(entry.get("levels"), dict) else {}),
            **({"tier_label": entry["tier_label"]} if entry.get("tier_label") and isinstance(entry["tier_label"], str) else {})}


def _once_each(entries, group):
    picked, seen = [], set()
    for entry in entries:
        name, model = _picker_label(entry), str(entry.get("model") or "")
        if name in seen or model in seen:
            continue
        seen.update(label for label in (name, model) if label)
        picked.append(_picker_entry(entry, name, group))
    return picked


def picker_models(listed, auto=None):
    hint = (auto or {}).get("description") or AUTO_HINT
    main = [_picker_entry(entry, MAIN_MODEL, "arty") for entry in listed if entry.get("id") == MAIN_MODEL][:1]
    auto = {"id": AUTO_MODEL, "name": AUTO_NAME, "model": "", "description": hint, "private": False, "group": "arty",
            "can_think": (auto or {}).get("can_think") if isinstance((auto or {}).get("can_think"), bool) else None}
    singles = [entry for entry in listed if entry.get("id") not in (AUTO_MODEL, MAIN_MODEL, None) and not _is_helper(entry)]
    local = [entry for entry in singles if not _is_remote(entry)]
    arty = main + [auto] if main or local else []
    chosen = [entry for entry in local if _is_labelled(entry)] + [entry for entry in local if not _is_labelled(entry)]
    return arty + _once_each(chosen, "choose") + _once_each([entry for entry in singles if _is_remote(entry)], "remote")


def usable_model(current, picked):
    ids = [entry["id"] for entry in picked]
    if current not in (MAIN_MODEL, AUTO_MODEL) or not picked or current in ids:
        return current
    fallback = [entry for entry in picked if entry["group"] == "choose"] + [entry for entry in picked if entry["group"] == "remote"]
    return fallback[0]["id"] if fallback else AUTO_MODEL


def list_models():
    """The brain's models as [{id, name}], or raises BrainError."""
    try:
        response = requests.get(f"{_base()}/models?remote=1", timeout=10, headers=_headers())
        response.raise_for_status()
        reply = response.json()
    except (requests.RequestException, ValueError) as error:
        raise BrainError(f"Couldn't list Arty's models: {route.trouble(error)}") from None
    return picker_models(reply.get("data", []), reply.get("auto"))


def memory():
    try:
        response = requests.get(f"{_base()}/memory", timeout=30, headers=_headers())
        response.raise_for_status()
        return response.json().get("entities") or []
    except (requests.RequestException, ValueError) as error:
        raise BrainError(f"Couldn't read Arty's memory: {route.trouble(error)}") from None


def change_memory(action, change):
    if action not in MEMORY_ACTIONS:
        raise ValueError(f"unknown memory change: {action}")
    timeout = FORGET_RECENT_TIMEOUT_SECONDS if action == "forget-recent" else BRAIN_CALL_TIMEOUT_SECONDS
    try:
        response = requests.post(f"{_base()}/memory/{action}", json=change, timeout=timeout, headers=_headers())
        return response.status_code, response.json()
    except requests.Timeout:
        raise BrainTimeout("Arty didn't answer in time.") from None
    except (requests.RequestException, ValueError) as error:
        raise BrainError(f"Couldn't change Arty's memory: {route.trouble(error)}") from None


def _marked_unsent(failure, cause, answered=()):
    failure.unsent = not answered and route.never_reached(cause)
    return failure


def _brain_call(method, path, what, body=None, params=None, headers=None, timeout=BRAIN_CALL_TIMEOUT_SECONDS):
    answered = []
    try:
        response = requests.request(method, f"{_base()}{path}", json=body, params=params, timeout=timeout,
                                    headers=_headers(**(headers or {})),
                                    hooks={"response": lambda found, **_: answered.append(found)})
        if route.refused_key(response):
            raise BrainKeyRefused(route.KEY_REFUSED)
        return response.status_code, response.json()
    except route.UnprovenBrain as error:
        raise _marked_unsent(BrainError(str(error)), error) from None
    except (requests.ConnectionError, requests.Timeout) as error:
        raise _marked_unsent(BrainUnreached(f"Couldn't {what}: {route.trouble(error)}"), error, answered) from None
    except (requests.RequestException, ValueError) as error:
        raise BrainError(f"Couldn't {what}: {route.trouble(error)}") from None


def own_pc_state(seen, wait):
    return _brain_call("GET", "/own-pc", "ask who has Arty's PC", params={"via": ANSWERED_VIA, "seen": seen, "wait": wait})


def own_pc_step(step, session, body):
    return _brain_call("POST", f"/own-pc/{step}", "reach Arty's PC", body, headers={OWN_PC_SESSION_HEADER: session},
                       timeout=OWN_PC_TIMEOUT_SECONDS)


def live_camera_state():
    return _brain_call("GET", LIVE_CAMERA_PATH, "ask about the live camera")


def live_camera_step(step, body):
    chat = chat_id()
    named = {**{field: body[field] for field in LIVE_CAMERA_FIELDS if field in body}, "chat_id": chat, "via": ANSWERED_VIA}
    status, answer = _brain_call("POST", f"{LIVE_CAMERA_PATH}/{step}".rstrip("/"), "reach the live camera", named)
    if status == LIVE_CAMERA_STARTED:
        _live_camera.update(session=answer.get("session", ""), chat=chat)
    elif step == LIVE_CAMERA_STOP or status >= 400:
        _live_camera.update(session="", chat="")
    return status, answer


def _live_camera_field(chat):
    return {"live_camera": _live_camera["session"]} if _live_camera["session"] and _live_camera["chat"] == chat else {}


def own_pc_picture(after, session):
    try:
        response = requests.get(f"{_base()}/own-pc/frame", params={"after": after}, timeout=BRAIN_CALL_TIMEOUT_SECONDS,
                                headers=_headers(**{OWN_PC_SESSION_HEADER: session}))
    except route.UnprovenBrain as error:
        raise BrainError(str(error)) from None
    except requests.RequestException as error:
        raise BrainUnreached(f"Couldn't see Arty's PC: {route.trouble(error)}") from None
    if route.refused_key(response):
        raise BrainError(route.KEY_REFUSED)
    return response.status_code, response.content, response.headers.get(OWN_PC_PICTURE_HEADER, "")


def _settings_call(method, path, typed_key, body=None):
    return _call_with_a_typed_key(method, f"/settings{path}", typed_key, body)


def _call_with_a_typed_key(method, path, typed_key, body=None, params=None):
    if typed_key and not OWNER_KEY_PATTERN.fullmatch(typed_key):
        return 403, {"error": {"message": NOT_THE_OWNER_KEY}}
    try:
        return _brain_call(method, path, "reach Arty's settings", body, params, headers=_typed_key_header(typed_key))
    except BrainError as error:
        if typed_key and str(error) == route.KEY_REFUSED:
            return 403, {"error": {"message": NOT_THE_OWNER_KEY}}
        raise


def online_models(typed_key):
    return _call_with_a_typed_key("GET", ONLINE_MODELS_PATH, typed_key)


def trust_online_model(provider, typed_key, body):
    return _call_with_a_typed_key("PUT", f"{ONLINE_MODELS_PATH}/{provider}/trust", typed_key, body)


def start_check_up(typed_key, body):
    return _call_with_a_typed_key("POST", CHECK_UP_PATH, typed_key, body)


def extra_runtimes(typed_key, model):
    return _call_with_a_typed_key("GET", EXTRA_RUNTIMES_PATH, typed_key, params={"model": model} if model else None)


def change_extra_runtimes(typed_key, body):
    return _call_with_a_typed_key("POST", EXTRA_RUNTIMES_PATH, typed_key, body)


def engine_models(typed_key):
    return _call_with_a_typed_key("GET", ENGINE_MODELS_PATH, typed_key)


def model_download(typed_key):
    return _call_with_a_typed_key("GET", f"{ENGINE_MODELS_PATH}/download", typed_key)


def change_engine_models(typed_key, body):
    return _call_with_a_typed_key("POST", ENGINE_MODELS_PATH, typed_key, body)


def settings_overview(typed_key):
    return _settings_call("GET", "", typed_key)


def settings_group(group, typed_key):
    return _settings_call("GET", f"/{group}", typed_key)


def save_settings(group, typed_key, body):
    return _settings_call("PUT", f"/{group}", typed_key, body)


def try_settings_connection(typed_key, body):
    return _settings_call("POST", "/connections/test", typed_key, body)


def settings_versions(typed_key):
    return _settings_call("GET", "/versions", typed_key)


def settings_version_step(version_id, step, typed_key, body):
    return _settings_call("POST", f"/versions/{version_id}/{step}", typed_key, body)


def check_ins():
    return _brain_call("GET", "/check-ins", "read your check-ins")


def waiting_check_ins():
    return _brain_call("GET", "/check-ins/waiting", "see which check-ins wait")


def check_in_step(check_in_id, step, body=None):
    return _brain_call("POST", f"/check-ins/{int(check_in_id)}/{step}", "pass that on to Arty", body)


def delete_check_in(check_in_id):
    return _brain_call("DELETE", f"/check-ins/{int(check_in_id)}", "delete that check-in")


def report_ringing(app, calls, in_call):
    return _brain_call("POST", "/check-ins/app", "tell Arty whether this computer can ring", {"app": app, "calls": calls, "in_call": in_call})


def _picture_path(picture_id):
    if not PICTURE_ID_PATTERN.fullmatch(str(picture_id)):
        raise ValueError(f"not a picture id: {picture_id!r}")
    return f"/pictures/{picture_id}"


def picture_status():
    return _brain_call("GET", "/pictures/status", "check whether Arty can make pictures")


def picture(picture_id):
    return _brain_call("GET", _picture_path(picture_id), "look at that picture")


def stop_picture(picture_id):
    return _brain_call("POST", f"{_picture_path(picture_id)}/stop", "stop that picture")


def picture_image(picture_id):
    try:
        response = requests.get(f"{_base()}{_picture_path(picture_id)}/image", headers=_headers(),
                                timeout=(10, MEDIA_TIMEOUT_SECONDS))
    except route.UnprovenBrain as error:
        raise BrainError(str(error)) from None
    except requests.RequestException as error:
        raise BrainError(f"Couldn't fetch that picture: {route.trouble(error)}") from None
    if response.status_code != 200:
        raise BrainError(f"Arty's brain answered {response.status_code} for that picture.")
    return response.content


def forget_pictures(chat):
    try:
        _, listed = _brain_call("GET", "/pictures", "list the pictures of that chat", params={"chat": chat})
        for made in listed.get("pictures", []):
            _brain_call("DELETE", _picture_path(made["id"]), "delete that picture")
    except (BrainError, ValueError, KeyError) as error:
        print(f"[pictures] the pictures of the last conversation are still there: {type(error).__name__}", flush=True)


def held():
    return _brain_call("GET", "/held", "check what is held")


def undo_held(hold_id):
    if not HOLD_ID_PATTERN.fullmatch(str(hold_id)):
        raise ValueError(f"not a hold id: {hold_id!r}")
    return _brain_call("POST", f"/held/{hold_id}/undo", "stop what is held")


def wait_estimate():
    return _brain_call("GET", "/wait", "check how busy Arty is", params={"answering": 1})


def later_items():
    return _brain_call("GET", "/later", "read the answer-later list")


def cancel_later(item_id):
    return _brain_call("DELETE", f"/later/{int(item_id)}", "cancel that question")


def answer_next(item_id):
    return _brain_call("POST", f"/later/{int(item_id)}/front", "move that question to the front")


def undo_list():
    return _brain_call("GET", "/undo", "read what can be undone")


def undo_one(undo_id):
    if not UNDO_ID_PATTERN.fullmatch(str(undo_id)):
        raise ValueError(f"not an undo id: {undo_id!r}")
    return _brain_call("POST", f"/undo/{undo_id}", "undo that")


def shares():
    return _brain_call("GET", "/shares", "read the share links")


def create_share(body):
    return _brain_call("POST", "/shares", "make the share link", body=body)


def revoke_share(share_id):
    return _brain_call("DELETE", f"/shares/{int(share_id)}", "revoke the share link")


def memory_facts(limit, offset, query):
    return _brain_call("GET", "/memory/facts", "read what Arty learned recently",
                       params={"limit": limit, "offset": offset, **({"q": query} if query else {})})


def memory_text():
    return _brain_call("GET", "/memory/text", "read Arty's memory as text")


def save_memory_text(body):
    return _brain_call("PUT", "/memory/text", "save Arty's memory text", body=body)


def memory_versions():
    return _brain_call("GET", "/memory/versions", "read Arty's memory history")


def memory_version(version_id):
    return _brain_call("GET", f"/memory/versions/{int(version_id)}", "read that memory version")


def rollback_memory(version_id, body):
    return _brain_call("POST", f"/memory/versions/{int(version_id)}/rollback", "roll Arty's memory back", body=body)


def wake_words(since):
    return _brain_call("GET", "/wake-words", "read the wake words", params={} if since is None else {"since": since})


def save_wake_words(words, version):
    body = {"words": words, **({} if version is None else {"version": version})}
    return _brain_call("PUT", "/wake-words", "save the wake words", body=body)


def speaking_voice():
    return _brain_call("GET", "/speaking-voice", "read the choice of the voice")


def save_speaking_voice(voice):
    return _brain_call("PUT", "/speaking-voice", "save the choice of the voice", body={"voice": voice})


def quiet_hours():
    return _brain_call("GET", "/quiet-hours", "read the quiet hours")


def save_quiet_hours(settings):
    return _brain_call("PUT", "/quiet-hours", "save the quiet hours", body=settings)


def watchers():
    return _brain_call("GET", "/watchers", "read the watchers")


def add_watcher(watcher):
    return _brain_call("POST", "/watchers", "add that watcher", body=watcher)


def change_watcher(watcher_id, changes):
    return _brain_call("PUT", f"/watchers/{int(watcher_id)}", "change that watcher", body=changes)


def delete_watcher(watcher_id):
    return _brain_call("DELETE", f"/watchers/{int(watcher_id)}", "delete that watcher")


def rate_reply(rating):
    return _brain_call("POST", "/ratings", "send that rating", body={**rating, "client": CLIENT_NAME})


def delete_rating(rating_id):
    return _brain_call("DELETE", f"/ratings/{int(rating_id)}", "take that rating back")


def _clip(text):
    text = str(text)
    return text if len(text) <= TOOL_RESULT_CHARS else text[:TOOL_RESULT_CHARS] + "\n…(cut short)"


def llm_stream(user_input, extra_system=None, note="", arty_started=False, thinking=None, spoken=False):
    """Yields the reply text (and Activity markers while tools run). The caller saves the
    turn with save_turn, since only it knows how much was actually heard. `note` rides on
    this message only (small models heed it there far more than in the system prompt)."""
    tools.start_reply(user_input, arty_started)
    system = DESKTOP_NOTE + tools.prompt_addition() + context.NOTE_EXPLAINED + (extra_system or "")
    messages = [{"role": "system", "content": system.strip()}]
    remembered, tools_note = _as_sent(trimmed(load_history()))
    messages += remembered
    note = "\n\n".join(part for part in (note, tools.request_note(user_input)) if part)
    messages.append({"role": "user", "content": _with_typed_tags_escaped(user_input) + (f"\n\n{note}" if note else "") + tools_note
                     + context.as_note(), "time": _now_seconds()})
    offer = tools.definitions(user_input)
    consented = set()  # things they've said yes to during this reply
    recent_calls = []
    steps_taken = Counter()
    lead = ""  # sets a later step's words apart from what was said before its tools ran
    reports = []
    computer_steps = 0
    last_round_text = ""
    for _round in range(MAX_TOOL_ROUNDS + 1):
        reply = yield from _stream(messages, offer, lead, **thinking_option(thinking), **spoken_option(spoken))
        yield STOP_POINT
        last_round_text = reply.get("content") or ""
        reports.append(reply.get("arty"))
        tools.note_brain_report(reply.get("arty"))
        calls = reply.get("tool_calls") or []
        content = reply.get("content") or ""
        if content.strip():
            lead = "\n\n"
        if not calls:
            break
        if reply.get("broken_off"):
            if BROKEN_OFF_ROUND not in recent_calls:
                yield lead + BROKE_OFF
                lead = "\n\n"
            recent_calls = (recent_calls + [BROKEN_OFF_ROUND])[-STUCK_REPEATS:]
            if recent_calls == [BROKEN_OFF_ROUND] * STUCK_REPEATS:
                break
            messages += _undone_round(content, calls)
            yield STOP_POINT
            continue
        signature = _calls_signature(calls)
        if recent_calls[-(STUCK_REPEATS - 1):] == [signature] * (STUCK_REPEATS - 1):
            yield lead + _stopped_repeating(calls)
            break
        over_the_limit = _over_the_step_limits(calls, steps_taken)
        if over_the_limit:
            yield lead + over_the_limit
            break
        repeated = bool(recent_calls) and recent_calls[-1] == signature
        recent_calls = (recent_calls + [signature])[-STUCK_REPEATS:]
        messages.append({"role": "assistant", "content": content or None, "tool_calls": calls})
        for call in calls:
            function = call.get("function") or {}
            name, arguments = function.get("name", ""), function.get("arguments") or "{}"
            label, where = tools.describe(name, arguments)
            if label:
                yield Activity(label, where)
            question = tools.needs_ok(name, arguments, consented)
            if question:
                tools.let_go_of_the_screen_for_a_card()
                ask = confirm.request(question)
                yield Activity(question, where, confirm=ask.id)
                if confirm.wait(ask):
                    step = stoppable.allowed_step(label or question)
                    consented.add(tools.consent_key(name, question))
                    tools.consent_given(name, arguments)
                    result = step.run(lambda: tools.run(name, arguments, card=question))
                else:
                    tools.consent_refused(name, arguments, card=question)
                    result = withheld_step_result(ask)
            elif tools.runs_on_an_earlier_yes(name, arguments, consented):
                result = stoppable.allowed_step(label or name).run(lambda: tools.run(name, arguments))
            else:
                result = tools.run(name, arguments)
            computer_steps += 1
            print(f"[tool] {name} -> {len(str(result))} chars", flush=True)
            sent_result = _clip(result) + (REPEATED_STEP_NOTE if repeated else "")
            messages.append({"role": "tool", "tool_call_id": call.get("id") or name, "content": sent_result})
            yield STOP_POINT
    else:
        yield "I stopped after a lot of steps. Tell me if you want me to keep going."
    if last_round_text.strip():
        yield LastRound(last_round_text.strip())
    numbers = turn_numbers(reports, computer_steps)
    looks = look_times.taken()
    if numbers:
        yield TurnNumbers({**numbers, **({"looks_ms": looks} if looks else {})})


def withheld_step_result(ask):
    if confirm.was_withdrawn(ask):
        return WITHDRAWN_STEP
    return DECLINED_STEP if confirm.was_answered(ask) else UNANSWERED_STEP


def _calls_signature(calls):
    functions = [call.get("function") or {} for call in calls]
    return json.dumps([function.get("name") for function in functions] + [function.get("arguments") for function in functions])


def _over_the_step_limits(calls, steps_taken):
    for call in calls:
        function = call.get("function") or {}
        name, arguments = function.get("name", ""), function.get("arguments") or "{}"
        if name in CLICK_TOOLS:
            steps_taken["clicks"] += 1
            if steps_taken["clicks"] > MAX_CLICKS_PER_REPLY:
                return STOPPED_CLICKING.format(clicks=MAX_CLICKS_PER_REPLY)
        key = tools.step_key(name, arguments)
        if key is None:
            continue
        steps_taken[("step", key)] += 1
        if steps_taken[("step", key)] > MAX_SAME_STEP:
            return _stopped_repeating([call])
    return None


def _stopped_repeating(calls):
    function = calls[0].get("function") or {}
    doing, _where = tools.describe(function.get("name", ""), function.get("arguments") or "{}")
    return STOPPED_REPEATING.format(doing=doing or "doing the same step")
