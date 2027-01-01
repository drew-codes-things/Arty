"""Arty Desktop's local service: the voice pipeline and hands on this computer.

    python server/arty_server.py

The desktop app talks to this on 127.0.0.1. Thinking, persona and memory are Arty's
brain on the homelab (process.brain); this service turns speech into text (Whisper),
replies into speech (Kokoro), and runs the brain's requests on this computer.
Replies stream as NDJSON, one spoken sentence per event, so speech starts early.
"""
import base64
import hashlib
import hmac
import itertools
import json
import math
import os
import re
import secrets
import queue
import signal
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "server"))

import anyio
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr
from starlette.background import BackgroundTask

from process import artybox
from process import brain
from process import browser
from process import browser_connection
from process import capabilities
from process import call as phone_call
from process import config as cfg
from process import confirm
from process import connection
from process import link
from process import link_browser
from process import screen_control
from process import spake2
from process.notice import Noticer
from process import notifications
from process import phone_setup
from process import route
from process import stoppable
from process import reply_steps
from process.asr_func.primer import HearingPrimer
from process.asr_func.asr_push_to_talk import build_model, transcribe_audio, transcribe_file
from process.asr_func.finished_speaking import CHOICES as FINISHED_CHOICES, FinishedSpeaking
from process.asr_func.listen import Ear, request_in, wake_match
from process.asr_func.recorder import Recorder, SAMPLERATE, sound_of
from process.asr_func.vad import VAD
from process.asr_func.voice_check import STOPPED_TEACHING, WISHES as VOICE_WISHES, VoiceCheck
from process.asr_func.voice_teaching import NOT_THAT_SENTENCE, SENTENCES, has_read
from process.config import load_config
from process.text_func.speech import TOOLS_NOTE_ECHO, SentenceSplitter, WrittenText, short_opening, split_reply, without_tools_note
from process.wake_words import SharedWakeWords, WakeWordsRefused
from process.tools import computer
from process.tools import context
from process.tools import idle
from process.tools import registry as tools
from process.tools import trusted_projects
from process.tts_func import server_voice
from process.tts_func.engine import TTSError, describe as describe_tts, synthesize
from process.tts_func.engine import warmup as warmup_tts
from process.vision import look_times
from process.vision.look_words import LOOK_DEFAULT, LOOK_NOTE

config = load_config()
app = FastAPI(title="Arty Desktop")

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
TOKEN = secrets.token_urlsafe(32)
TOKEN_FILE = cfg.DATA_ROOT / ".arty_token"
EXTENSION_ID = "lepggpdmafbgbgfgacpglpjelmiofkli"
EXTENSION_ORIGIN = f"chrome-extension://{EXTENSION_ID}"
FIREFOX_EXTENSION_ORIGIN = r"moz-extension://[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
EXTENSION_ORIGINS = re.compile(rf"{re.escape(EXTENSION_ORIGIN)}|{FIREFOX_EXTENSION_ORIGIN}")
OWNER_KEY_HEADER = "X-Arty-Owner-Key"
EXTENSION_ROUTES = {("POST", "/browser/next"), ("POST", "/browser/result")}
EXTENSION_HELLO_ROUTE = ("POST", "/browser/hello")
OPEN_ROUTES = {("GET", "/whoami"), ("GET", "/link/proof"), ("POST", "/link/pair/start"), ("POST", "/link/pair/finish")}
MAX_OPEN_BODY_BYTES = 4096
LINK_ROUTES = {("GET", "/link/status"), ("POST", "/link/computer"), ("POST", "/link/screenshot"), ("POST", "/link/browser"),
               ("POST", "/link/unlink")}
LINK_TOKEN_HEADER = "x-arty-link"
LINK_ASK_SECONDS = confirm.TIMEOUT
CALLER_CHECK_SECONDS = 1.0
CALLER_POLL_SECONDS = 0.05
MAX_LINK_ARGUMENT_CHARS = link.MAX_ARGUMENT_CHARS
starfire_link = link.Link(link.LINK_FILE, offer_path=link.LOCAL_OFFER_FILE)
link_refusals = link.RefusalPause()
_link_computer_busy = threading.Lock()
PAIRING_FILE = cfg.DATA_ROOT / ".arty_browser_pairing"
PAIRING_CODE = re.compile(r"[0-9a-f]{32}")
PAIRING_BYTES = 16
_pairing = {}
_pairing_lock = threading.Lock()
SERVICE_PROOF_CONTEXT = "arty-service:"
BROWSER_PROOF_CONTEXT = "arty-browser-service:"
NONCE = re.compile(r"[0-9a-f]{32}")
PROOF_HEX_CHARS = 64


def _write_token():
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_private(TOKEN_FILE, TOKEN)


def _has_token(request):
    return hmac.compare_digest(request.headers.get("x-arty-token", "").encode(), TOKEN.encode())


def pairing_code():
    with _pairing_lock:
        if "code" not in _pairing:
            _pairing["code"] = _stored_pairing_code() or _new_pairing_code()
        return _pairing["code"]


def _stored_pairing_code():
    try:
        stored = PAIRING_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    return stored if PAIRING_CODE.fullmatch(stored) else ""


def _new_pairing_code():
    code = secrets.token_hex(PAIRING_BYTES)
    PAIRING_FILE.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_private(PAIRING_FILE, code)
    return code


def _route(request):
    return request.method, request.scope["path"]


def _is_arty_extension(request):
    is_extension_route = _route(request) in EXTENSION_ROUTES
    if not is_extension_route or not EXTENSION_ORIGINS.fullmatch(request.headers.get("origin") or ""):
        return False
    return hmac.compare_digest(request.headers.get("x-arty-pairing", "").encode(), pairing_code().encode())


def _is_extension_saying_hello(request):
    return _route(request) == EXTENSION_HELLO_ROUTE and bool(EXTENSION_ORIGINS.fullmatch(request.headers.get("origin") or ""))


def _is_from_a_web_page(request):
    return "origin" in request.headers or "sec-fetch-site" in request.headers


def _is_linked_app(request):
    return not _is_from_a_web_page(request) and starfire_link.verify(request.headers.get(LINK_TOKEN_HEADER, ""))


def _open_body_problem(request):
    if request.method != "POST":
        return None
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        return JSONResponse({"error": "A request to this route must say how long it is."}, status_code=411)
    if int(length) > MAX_OPEN_BODY_BYTES:
        return JSONResponse({"error": "That request is too large."}, status_code=413)
    return None


@app.middleware("http")
async def only_local_callers(request, call_next):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    origin = request.headers.get("origin") or ""
    is_open_route = _route(request) in OPEN_ROUTES and not _is_from_a_web_page(request)
    is_link_route = _route(request) in LINK_ROUTES and _is_linked_app(request)
    known_caller = (is_open_route or _has_token(request) or is_link_route or _is_arty_extension(request)
                    or _is_extension_saying_hello(request))
    if request.method == "OPTIONS" or (host in ALLOWED_HOSTS and known_caller):
        body_problem = _open_body_problem(request) if is_open_route else None
        return body_problem or await call_next(request)
    fetch_from = "/".join(request.headers.get(h, "-") for h in ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest"))
    print(f"[security] refused {request.method} {request.scope['path']} (origin {origin or 'none'}, host {host or 'none'}, fetch {fetch_from})", flush=True)
    return JSONResponse({"error": "not allowed"}, status_code=403)


app.add_middleware(CORSMiddleware, allow_origin_regex=rf"^(null|{EXTENSION_ORIGINS.pattern})$", allow_methods=["*"],
                   allow_headers=["Content-Type", "X-Arty-Token", "X-Arty-Pairing", brain.OWN_PC_SESSION_HEADER, OWNER_KEY_HEADER],
                   expose_headers=[brain.OWN_PC_PICTURE_HEADER])

_listen_cfg = config.get("listen") or {}
LISTEN_SECONDS = float(_listen_cfg.get("max_seconds", 15))
PAUSE_MS = int(_listen_cfg.get("pause_ms", 900))
_wake_cfg = config.get("wake") or {}
WAKE_LIST = SharedWakeWords(brain.wake_words, brain.save_wake_words, cfg.DATA_ROOT / "wake_words.json",
                            legacy_words=_wake_cfg.get("words"))
WAKE_WAIT = float(_wake_cfg.get("listen_seconds", LISTEN_SECONDS))
_hearing_cfg = config.get("hearing") or {}
HEARING = HearingPrimer(brain.hearing_words if _hearing_cfg.get("words", True) else None)
_barge_cfg = config.get("barge_in") or {}
FINISHED = FinishedSpeaking()
VOICE_CHECK = VoiceCheck()

INSTANT = False
MEDIA_CHUNK_BYTES = 64 * 1024
REPLY_FAILED = "Something went wrong on this computer partway through that reply. Try again, and check service.log if it keeps happening."

_whisper = None
_whisper_lock = threading.Lock()
recorder = Recorder()
call = phone_call.Call()
_ears = {"button": None}
_stream = {"id": 0, "stop_at": None, "share": 0.0}
_stream_lock = threading.Lock()


def whisper():
    """Loads Whisper on first use (a few seconds)."""
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            print("Loading Faster-Whisper...", flush=True)
            _whisper = build_model()
            print("Faster-Whisper ready.", flush=True)
    return _whisper


def _ndjson(event):
    return json.dumps(event, ensure_ascii=False) + "\n"


# ---------- replies ----------

class ChatIn(BaseModel):
    text: str
    speak: bool = True
    thinking: StrictBool | None = None
    look: bool = False  # answer about what's on the screen
    copied: StrictBool = False


VOICE_KEPT_SECONDS = 60
_voice_asked = {"at": -math.inf}


def _ask_which_voice():
    try:
        status, state = brain.speaking_voice()
        if status == 200:
            server_voice.wish_for(state)
    except brain.BrainError as error:
        print(f"[tts] couldn't ask which voice is wanted: {error}", flush=True)


def _keep_the_voice_fresh():
    if server_voice.configured() and time.monotonic() - _voice_asked["at"] >= VOICE_KEPT_SECONDS:
        _voice_asked["at"] = time.monotonic()
        threading.Thread(target=_ask_which_voice, name="which-voice", daemon=True).start()


def _speak_segment(segment, index, speak):
    parts = split_reply(segment)
    event = {"type": "chunk", "index": index, "reply": parts["display"], "speech": parts["speech"], "audio": None,
             "quoted": parts["quoted"]}
    if speak and parts["speech"]:
        try:
            wav, _visemes = synthesize(parts["speech"])
            event["audio"] = base64.b64encode(wav).decode("ascii")
        except TTSError as error:
            event["error"] = str(error)
            print(f"[tts] {error}", flush=True)
    return event


def _pieces_after_a_look(user_text, look, note, **options):
    if look:
        seen = computer.computer_look(user_text)
        yield brain.STOP_POINT
        tools.screen_read_before_the_reply()
        print(f"[look] {len(seen)} chars" if not seen.startswith("Looking failed") else f"[look] {seen[:200]}", flush=True)
        note = LOOK_NOTE.format(seen=brain._with_typed_tags_escaped(seen)) + note
    yield from brain.llm_stream(user_text, note=call.note_for(note), **options)


OUTCOME_WAIT_SECONDS = 3
OUTCOME_CHARS = 300
FILE_LINE = "- "


def _with_whole_files(first_line, lines):
    told = f"{first_line} {lines[0]}"
    for count, line in enumerate(lines[1:], start=1):
        if len(told) + len(line) > OUTCOME_CHARS:
            return f"{told}; and {len(lines) - count} more"
        told = f"{told}; {line}"
    return told


def _outcome_of(step):
    if not step.has_begun:
        return stoppable.NOT_DONE
    if not step.is_over.is_set():
        return "it had begun when you pressed Stop, and it isn't known how far it got. Check before trying again."
    first_line, *lines = str(step.result).split("\n")
    files = [line.removeprefix(FILE_LINE) for line in itertools.takewhile(lambda line: line.startswith(FILE_LINE), lines)]
    return _with_whole_files(first_line, files) if first_line.endswith(":") and files else first_line[:OUTCOME_CHARS]


def _what_became_of(steps):
    if not steps:
        return ""
    if steps[-1].has_begun:
        steps[-1].is_over.wait(OUTCOME_WAIT_SECONDS)
    return "\n".join(["Stopped. What you had allowed:", "", *(f"- {step.label}: {_outcome_of(step)}" for step in steps)])


_open_replies = set()
_is_leaving = threading.Event()
SAVE_WAIT_SECONDS = 10
SAVE_CHECK_SECONDS = 0.05


def _stream_reply(*args, **options):
    reply = _reply_events(*args, **options)
    _open_replies.add(reply)
    try:
        yield from reply
    finally:
        _open_replies.discard(reply)


def _is_saved(reply):
    try:
        reply.close()
    except ValueError:
        return False
    return True


def _save_open_replies():
    for reply in list(_open_replies):
        while not _is_saved(reply):
            time.sleep(SAVE_CHECK_SECONDS)


def _leave_after_the_saves(signal_number, _frame):
    _is_leaving.set()
    letting_go = threading.Thread(target=computer.let_go_for_good, name="last-let-go", daemon=True)
    letting_go.start()
    letting_go.join(SAVE_WAIT_SECONDS)
    saving = threading.Thread(target=_save_open_replies, name="last-saves", daemon=True)
    saving.start()
    saving.join(SAVE_WAIT_SECONDS)
    signal.signal(signal_number, signal.SIG_DFL)
    signal.raise_signal(signal_number)


def _busy_event(line):
    try:
        wav, _visemes = synthesize(line)
    except TTSError as error:
        print(f"[tts] {error}", flush=True)
        return None
    return {"type": "busy", "audio": base64.b64encode(wav).decode("ascii")}


def _reply_events(user_text, speak=True, look=False, note="", arty_started=False, thinking=None, **system):
    """Streams the reply a sentence at a time, synthesising as it goes. An /interrupt
    stops it, and only what was actually heard is kept in the history."""
    with _stream_lock:
        _stream["id"] += 1
        _stream["stop_at"] = None
        _stream["share"] = 0.0
        stream_id = _stream["id"]
    asked_at = int(time.time())
    look_times.forget()
    steps = reply_steps.ReplySteps()
    if speak:
        _keep_the_voice_fresh()

    def stop_at():
        with _stream_lock:
            return index if _stream["id"] != stream_id else _stream["stop_at"]

    def share_heard():
        with _stream_lock:
            return 0.0 if _stream["id"] != stream_id else _stream["share"]

    splitter = SentenceSplitter()
    written = WrittenText()
    spoken = []
    voice = server_voice.AnswerVoice()
    shown = []  # everything shown, spoken or not (a draft to copy is only shown)
    actions = []
    numbers = None
    last_round = ""
    index = 0
    interrupted = False
    generator = _pieces_after_a_look(user_text, look, note, arty_started=arty_started,
                                     **brain.thinking_option(INSTANT if look else thinking), **brain.spoken_option(speak), **system)
    work = stoppable.StoppableWork(lambda: _is_leaving.is_set() or stop_at() is not None)
    has_begun = False
    split = splitter.feed_whole_sentence if speak else splitter.feed

    def in_one_voice(make):
        def made():
            with server_voice.one_voice(voice):
                return make()
        try:
            return work.do(made)
        except stoppable.Stopped:
            voice.hang_up()
            raise

    def cut_short(segments):
        return [*short_opening(segments[0]), *segments[1:]] if voice.wanted and speak and segments and not index else segments

    def emit(segment):
        nonlocal index
        event = in_one_voice(lambda: _speak_segment(TOOLS_NOTE_ECHO.sub("", without_tools_note(segment)), index, speak))
        written.reach(segment)
        if not event["reply"]:
            return None
        event["text"] = written.take()
        shown.append(event["text"])
        if not event["speech"]:
            return _ndjson(event)  # text only: not a spoken chunk, so not counted for interruptions
        spoken.append(event["text"])
        voice.has_begun = True
        index += 1
        return _ndjson(event)

    try:
        try:
            yield _ndjson({"type": "start", "id": stream_id, "transcript": user_text})
            if look:
                yield _ndjson({"type": "activity", "id": None, "where": "computer", "text": "looking at your screen"})
            for delta in work.each(generator):
                if stop_at() is not None:
                    interrupted = True
                    break
                if isinstance(delta, brain.LastRound):
                    last_round = delta.text
                    continue
                if isinstance(delta, brain.ResultCard):
                    yield _ndjson({"type": "result_card", "card": delta.card})
                    continue
                if isinstance(delta, brain.BusyLine):
                    if speak and not has_begun and (event := in_one_voice(lambda line=delta.text: _busy_event(line))) and stop_at() is None:
                        yield _ndjson(event)
                    continue
                if isinstance(delta, brain.PlainVoice):
                    voice.give_help()
                    continue
                if isinstance(delta, brain.StepNews):
                    if step := steps.take(delta.step):
                        yield _ndjson({"type": "step", "step": step})
                    continue
                if isinstance(delta, brain.RoundSteps):
                    for step in steps.end_round(delta.timeline):
                        yield _ndjson({"type": "step", "step": step})
                    continue
                if isinstance(delta, brain.TurnNumbers):
                    numbers = delta.report
                    _follow_a_staying_switch(numbers)
                    yield _ndjson({"type": "numbers", "arty": numbers})
                    continue
                if isinstance(delta, brain.Activity):
                    if not delta.confirm and delta.label:
                        actions.append(delta.label)
                    yield _ndjson({"type": "confirm" if delta.confirm else "activity", "id": delta.confirm,
                                   "where": delta.where, "text": delta.label})
                    continue
                has_begun = has_begun or bool(delta.strip())
                written.feed(delta)
                for segment in cut_short(split(delta)):
                    if event := emit(segment):
                        yield event
            if not interrupted:
                tail = splitter.flush()
                for segment in cut_short([tail] if tail else []):
                    if event := emit(segment):
                        yield event
                if rest := written.take():
                    shown.append(rest)
                    yield _ndjson({**_speak_segment("", index, speak), "reply": rest, "text": rest})
        except stoppable.Stopped:
            interrupted = True
        finally:
            work.finish(generator.close)
    except GeneratorExit:
        brain.save_turn(user_text, _cut_off("".join(shown)), actions=actions, asked_at=asked_at, **_kept_steps(steps.finished()))
        raise
    except brain.BrainError as error:
        print(f"[brain] {error}", flush=True)
        timeline = steps.finished()
        brain.save_turn(user_text, "".join(shown).strip(), actions=actions, asked_at=asked_at, **_kept_steps(timeline))
        yield from _timeline_events(timeline)
        yield _ndjson({"type": "error", "message": str(error)})
        return
    except Exception as error:
        print(f"[reply] {type(error).__name__}: {error}", flush=True)
        timeline = steps.finished()
        brain.save_turn(user_text, "".join(shown).strip(), actions=actions, asked_at=asked_at, **_kept_steps(timeline))
        yield from _timeline_events(timeline)
        yield _ndjson({"type": "error", "message": REPLY_FAILED})
        return

    limit = stop_at()
    if limit is not None:
        interrupted = True
        heard = _heard_before_the_stop(spoken, max(0, limit), share_heard())
    elif interrupted:
        heard = _cut_off("".join(shown))
    else:
        heard = "".join(shown).strip()
    if interrupted and (told := _what_became_of(work.allowed)):
        text = f"\n\n{told}" if shown else told
        heard = f"{heard}\n\n{told}".strip()
        yield _ndjson({**_speak_segment("", index, speak), "reply": told, "text": text})
    kept = {"rate_text": last_round} if last_round and not interrupted else {}
    timeline = steps.finished()
    brain.save_turn(user_text, heard, actions=actions, numbers=numbers, asked_at=asked_at, **kept, **_kept_steps(timeline))
    yield from _timeline_events(timeline)
    yield _ndjson({"type": "interrupted" if interrupted else "done", "chunks": index, "reply": heard, "rate_text": last_round})


def _kept_steps(timeline):
    return {"timeline": timeline} if timeline else {}


def _timeline_events(timeline):
    if timeline:
        yield _ndjson({"type": "timeline", "timeline": timeline})


def _cut_off(text):
    return f"{text.strip()}..." if text.strip() else ""


_WORD = re.compile(r"\s*\S+")


def _heard_before_the_stop(spoken, chunks, share):
    partial = _WORD.findall(spoken[chunks]) if chunks < len(spoken) else []
    return _cut_off("".join((*spoken[:chunks], *partial[:int(len(partial) * share)])))


@app.post("/chat/stream")
def chat_stream(body: ChatIn):
    text = body.text.strip()
    if not text:
        return StreamingResponse(iter([_ndjson({"type": "error", "message": "Empty message."})]), media_type="application/x-ndjson")
    thinking = INSTANT if body.copied else body.thinking
    return StreamingResponse(_stream_reply(text, body.speak, body.look, thinking=thinking), media_type="application/x-ndjson")


class CallIn(BaseModel):
    speak: bool = True


@app.post("/call/start")
def call_start(body: CallIn):
    call.start()
    print("[call] picked up", flush=True)
    greeting = _stream_reply(phone_call.PICK_UP_SAID, body.speak, note=phone_call.PICK_UP)
    return StreamingResponse(greeting, media_type="application/x-ndjson")


@app.post("/call/end")
def call_end():
    ended = call.end()
    print(f"[call] hung up after {ended['seconds']}s", flush=True)
    return ended


@app.get("/call")
def call_status():
    return call.status()


NOTICE_CHECK_SECONDS = 30
MAX_FAILED_READINGS_IN_A_ROW = 10
NOTICE_SLOW_CHECK_SECONDS = 300
_notices = {"id": 0, "pending": None}
_notices_lock = threading.Lock()


def offer_notice(notice):
    with _notices_lock:
        _notices["id"] += 1
        _notices["pending"] = (_notices["id"], notice)
        notice_id = _notices["id"]
    try:
        notifications.record_notice(notice.said(), notice_id)
    except Exception:
        with _notices_lock:
            if _notices["pending"] and _notices["pending"][0] == notice_id:
                _notices["pending"] = None
        raise
    return notice_id


def take_notice(notice_id):
    with _notices_lock:
        pending = _notices["pending"]
        if not pending or pending[0] != notice_id:
            return None
        _notices["pending"] = None
        return pending[1]


def watch_for_notices(watcher, read_idle=idle.seconds_idle, read_app=context.frontmost_app, sleep=time.sleep):
    failed_in_a_row = 0
    while True:
        try:
            seconds = read_idle()
            if seconds is None:
                print("[notice] this desktop doesn't say how long it has been idle, so Arty won't notice comings and goings", flush=True)
                return
            notice = watcher.observe(seconds, read_app(), holding_back=call.is_on())
            if notice:
                try:
                    offer_notice(notice)
                except Exception:
                    watcher.retract(notice)
                    raise
            failed_in_a_row = 0
        except Exception as error:
            failed_in_a_row += 1
            if failed_in_a_row == MAX_FAILED_READINGS_IN_A_ROW:
                print(f"[notice] the notice check failed {failed_in_a_row} times in a row "
                      f"({type(error).__name__}: {error}); slowing down to one check every "
                      f"{NOTICE_SLOW_CHECK_SECONDS // 60} minutes", flush=True)
            elif failed_in_a_row < MAX_FAILED_READINGS_IN_A_ROW:
                print(f"[notice] the notice check failed ({type(error).__name__}: {error}); trying again", flush=True)
        is_struggling = failed_in_a_row >= MAX_FAILED_READINGS_IN_A_ROW
        sleep(NOTICE_SLOW_CHECK_SECONDS if is_struggling else NOTICE_CHECK_SECONDS)


def start_noticing():
    if not bool(cfg.setting("notice", "enabled", False)):
        return
    watcher = Noticer(away_minutes=float(cfg.setting("notice", "away_minutes", 20)),
                      focus_minutes=float(cfg.setting("notice", "focus_minutes", 120)))
    threading.Thread(target=watch_for_notices, args=(watcher,), name="notice", daemon=True).start()
    print("[notice] noticing when you come back or spend hours in one app", flush=True)


class NoticeReplyIn(BaseModel):
    id: int
    speak: bool = True


@app.post("/notice/reply")
def notice_reply(body: NoticeReplyIn):
    notice = take_notice(body.id)
    if notice is None:
        return StreamingResponse(iter([_ndjson({"type": "cancelled"})]), media_type="application/x-ndjson")
    return StreamingResponse(_stream_reply(notice.said(), body.speak, note=notice.prompt(), arty_started=True, thinking=INSTANT),
                             media_type="application/x-ndjson")


class InterruptIn(BaseModel):
    chunks: int = 0
    share: float = Field(default=0.0, ge=0.0, le=1.0)


@app.post("/interrupt")
def interrupt(body: InterruptIn):
    with _stream_lock:
        _stream["stop_at"] = max(0, body.chunks)
        _stream["share"] = body.share
    return {"ok": True, "withdrawn": _end_the_open_turns()}


def _end_the_open_turns():
    screen_control.control.stop(screen_control.STOPPED_BY_BUTTON)
    brain.stop_open_turns()
    return confirm.withdraw_all()


class ConfirmIn(BaseModel):
    id: str
    ok: bool


@app.post("/confirm")
def confirm_answer(body: ConfirmIn):
    """The user's answer to something Arty asked before doing it on this computer."""
    print(f"[computer] they {'allowed' if body.ok else 'refused'} it", flush=True)
    if confirm.answer(body.id, body.ok):
        return {"ok": True}
    if confirm.is_withdrawn_id(body.id):
        return {"ok": False, "withdrawn": True, "message": confirm.WITHDRAWN_MESSAGE}
    return {"ok": False}


# ---------- listening ----------

def _reply_to(transcript, look=False, thinking=None):
    yield _ndjson({"type": "transcript", "text": transcript})
    yield from _stream_reply(transcript, True, look, thinking=thinking, **VOICE_CHECK.reply_option())


def _say_without_a_reply(line):
    if line:
        yield _ndjson({**_speak_segment(line, 0, True), "text": line})
    yield _ndjson({"type": "cancelled"})


def _stop_for_anyone():
    _end_the_open_turns()
    yield _ndjson({"type": "cancelled", "message": "Stopped."})


def _auto_stream(max_seconds, look=False, thinking=None):
    try:
        ear = Ear(max_seconds=max_seconds, pause_ms=PAUSE_MS, new_watch=FINISHED.watch_maker()).open()
    except Exception as error:
        yield _ndjson({"type": "error", "message": f"Can't open the microphone: {error}"})
        return
    _ears["button"] = ear
    audio = None
    try:
        yield _ndjson({"type": "armed", "max_seconds": max_seconds})
        while audio is None:
            try:
                event = ear.events.get(timeout=0.25)
            except queue.Empty:
                yield _ndjson({"type": "waiting"})
                continue
            if event[0] == "start":
                yield _ndjson({"type": "speech"})
            elif event[0] == "silence":
                if look:  # nothing said: just explain what's on the screen
                    yield from _reply_to(LOOK_DEFAULT, look=True, thinking=thinking)
                else:
                    yield _ndjson({"type": "cancelled", "message": "Didn't hear anything."})
                return
            elif event[0] == "phrase":
                audio = event[1]
    finally:
        ear.close()
        if _ears["button"] is ear:
            _ears["button"] = None
    yield _ndjson({"type": "transcribing"})
    transcript = transcribe_audio(whisper(), audio, prompt=HEARING.prompt())
    if transcript and VOICE_CHECK.hears_a_stop(transcript, WAKE_LIST.words()):
        yield from _stop_for_anyone()
        return
    if transcript and (instead := VOICE_CHECK.words_instead(audio, transcript)) is not None:
        yield from _say_without_a_reply(instead)
        return
    if not transcript and look:
        transcript = LOOK_DEFAULT
    if not transcript:
        yield _ndjson({"type": "cancelled", "message": "Didn't catch that."})
        return
    yield from _reply_to(transcript, look, thinking)


@app.get("/listen/auto")
def listen_auto(max_seconds: float = 0, look: bool = False, thinking: Literal["true", "false"] | None = None):
    """Listens until you pause (or /listen/finish), then replies. For the mic button; with look,
    the answer is about what's on the screen (and silence asks what's there)."""
    threading.Thread(target=whisper, daemon=True).start()
    chosen = None if thinking is None else thinking == "true"
    return StreamingResponse(_auto_stream(min(max_seconds or LISTEN_SECONDS, 60.0), look, chosen), media_type="application/x-ndjson")


@app.post("/listen/finish")
def listen_finish():
    ear = _ears["button"]
    if ear is not None:
        ear.finish()
    return {"ok": True, "listening": ear is not None}


def _wake_prompt(words):
    return ", ".join(w.capitalize() for w in words[:1]) + "."


def _phrase_prompt(after_wake, words=None):
    prompt = _wake_prompt(words or WAKE_LIST.words())
    return HEARING.prompt(prompt) if after_wake else prompt


def _wake_stream(timeout):
    vad = VAD(SAMPLERATE, margin_db=float(_wake_cfg.get("margin_db", 10.0)),
              speech_ms=int(_wake_cfg.get("speech_ms", 200)), silence_ms=int(_wake_cfg.get("silence_ms", 600)))
    try:
        ear = Ear(vad, max_seconds=max(WAKE_WAIT, 6.0), new_watch=FINISHED.watch_maker()).open()
    except Exception as error:
        yield _ndjson({"type": "error", "message": f"Can't open the microphone: {error}"})
        return
    request = None
    instead = None
    is_a_stop = False
    woke_at = None
    deadline = time.time() + timeout
    try:
        yield _ndjson({"type": "armed"})
        while request is None:
            now = time.time()
            if woke_at is None and now > deadline:
                yield _ndjson({"type": "idle"})
                return
            if woke_at is not None and now > woke_at + WAKE_WAIT:
                yield _ndjson({"type": "cancelled"})
                return
            try:
                event = ear.events.get(timeout=0.25)
            except queue.Empty:
                yield _ndjson({"type": "waiting"})
                continue
            if event[0] == "start":
                if woke_at is not None:
                    yield _ndjson({"type": "speech"})
                continue
            if event[0] != "phrase":
                continue
            # Only the wake word and what follows it is kept; everything else the mic
            # hears is transcribed and thrown away.
            words = WAKE_LIST.words()
            is_awake = woke_at is not None

            def read(audio):
                text = transcribe_audio(whisper(), audio, prompt=_phrase_prompt(is_awake, words))
                return text if is_awake else wake_match(text, words)

            rest = request_in(read, *event[1:])
            if rest:
                request = rest
                is_a_stop = VOICE_CHECK.hears_a_stop(request, words)
                instead = None if is_a_stop else VOICE_CHECK.words_instead(event[1], request)
            elif rest is not None and not is_awake:
                woke_at = time.time()
                yield _ndjson({"type": "wake", "listen_seconds": WAKE_WAIT})
    finally:
        ear.close()
    if is_a_stop:
        yield from _stop_for_anyone()
        return
    if instead is not None:
        yield from _say_without_a_reply(instead)
        return
    yield from _reply_to(request, thinking=INSTANT)


WAKE_WORDS_MOST = 100


class WakeWordsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: list[StrictStr] = Field(min_length=1, max_length=WAKE_WORDS_MOST)
    version: StrictInt | None = None


@app.get("/wake/words")
def wake_words():
    return WAKE_LIST.checked_state()


class SpeakingVoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice: str


def _voice_answer(status, state):
    if status == 404:
        return {"voice": "", "default": "", "choices": []}
    if status != 200:
        return JSONResponse({"error": f"Arty's server answered {status}"}, status_code=502)
    server_voice.wish_for(state)
    return state if server_voice.configured() else {**state, "choices": []}


@app.get("/speaking-voice")
def speaking_voice():
    try:
        return _voice_answer(*brain.speaking_voice())
    except brain.BrainError as error:
        return JSONResponse({"error": str(error)}, status_code=502)


@app.put("/speaking-voice")
def save_speaking_voice(body: SpeakingVoiceIn):
    try:
        return _voice_answer(*brain.save_speaking_voice(body.voice))
    except brain.BrainError as error:
        return JSONResponse({"error": str(error)}, status_code=502)


@app.put("/wake/words")
def save_wake_words(body: WakeWordsIn):
    try:
        return WAKE_LIST.save(body.words, body.version)
    except WakeWordsRefused as refused:
        answer = refused.answer if isinstance(refused.answer, dict) else {"error": {"message": str(refused)}}
        return JSONResponse(answer, status_code=refused.status if refused.status >= 400 else 502)
    except brain.BrainError as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=502)


class FinishedSpeakingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: Literal[FINISHED_CHOICES]


@app.get("/listen/finished-speaking")
def finished_speaking():
    return FINISHED.state()


@app.put("/listen/finished-speaking")
def save_finished_speaking(body: FinishedSpeakingIn):
    return FINISHED.choose(body.choice)


class VoiceWishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wish: Literal[VOICE_WISHES]


@app.get("/listen/my-voice")
def my_voice():
    return VOICE_CHECK.state()


@app.post("/listen/my-voice")
def change_my_voice(body: VoiceWishIn):
    return VOICE_CHECK.follow(body.wish)


def _teaching_stream():
    lesson, problem = VOICE_CHECK.lesson()
    if problem:
        yield _ndjson({"type": "lesson_over", "note": problem})
        return
    note = ""
    lesson.ask()
    while not lesson.is_done:
        sentence = lesson.sentence
        yield _ndjson({"type": "lesson", "sentence": sentence, "number": len(lesson.samples) + 1, "of": len(SENTENCES), "note": note})
        try:
            audio = yield from _one_phrase(Ear(max_seconds=LISTEN_SECONDS, pause_ms=PAUSE_MS, new_watch=FINISHED.watch_maker()),
                                           lambda: VOICE_CHECK.is_teaching(lesson))
        except Exception as error:
            yield _ndjson({"type": "lesson_over", "note": f"Can't use the microphone: {error}"})
            return
        if audio is not None:
            lesson.tries += 1
            said = transcribe_audio(whisper(), audio)
            is_read = has_read(said, sentence)
            note = VOICE_CHECK.take(lesson, audio) if is_read else NOT_THAT_SENTENCE
            if said and not is_read and (help_text := VOICE_CHECK.help_for(said)):
                yield _ndjson({"type": "lesson_over", "note": STOPPED_TEACHING})
                yield from _say_without_a_reply(help_text)
                return
        if not VOICE_CHECK.is_teaching(lesson):
            yield _ndjson({"type": "lesson_over", "note": VOICE_CHECK.why_the_last_lesson_ended})
            return
        if lesson.is_over and not lesson.is_done:
            yield _ndjson({"type": "lesson_over", "note": STOPPED_TEACHING})
            return
        if audio is not None and not lesson.is_done:
            lesson.ask()
    yield _ndjson({"type": "lesson_over", "note": VOICE_CHECK.learn(lesson)})


def _one_phrase(ear, is_wanted):
    ear.open()
    try:
        while is_wanted():
            try:
                event = ear.events.get(timeout=0.25)
            except queue.Empty:
                yield _ndjson({"type": "waiting"})
                continue
            if event[0] in ("silence", "phrase"):
                return event[1] if event[0] == "phrase" else None
        return None
    finally:
        ear.close()


@app.get("/listen/my-voice/teach")
def teach_my_voice():
    threading.Thread(target=whisper, daemon=True).start()
    return StreamingResponse(_teaching_stream(), media_type="application/x-ndjson")


@app.get("/quiet-hours")
def quiet_hours():
    return _brain_answer(brain.quiet_hours)


@app.put("/quiet-hours")
def save_quiet_hours(body: dict):
    return _brain_answer(brain.save_quiet_hours, body)


@app.get("/watchers")
def watchers():
    return _brain_answer(brain.watchers)


@app.post("/watchers")
def add_watcher(body: dict):
    return _brain_answer(brain.add_watcher, body)


@app.put("/watchers/{watcher_id}")
def change_watcher(watcher_id: int, body: dict):
    return _brain_answer(brain.change_watcher, watcher_id, body)


@app.delete("/watchers/{watcher_id}")
def delete_watcher(watcher_id: int):
    return _brain_answer(brain.delete_watcher, watcher_id)


@app.get("/wake/listen")
def wake_listen(timeout: float = 120.0):
    """Long poll for "Arty, ...". Said alone, it waits `wake.listen_seconds` for the rest."""
    threading.Thread(target=whisper, daemon=True).start()
    return StreamingResponse(_wake_stream(min(timeout, 600.0)), media_type="application/x-ndjson")


def _barge_stream(timeout):
    """Listens while Arty talks; if the user cuts in, transcribes it and replies on the same stream."""
    if recorder.is_monitoring:
        recorder.cancel()
    vad = VAD(SAMPLERATE, margin_db=float(_barge_cfg.get("margin_db", 12.0)),
              speech_ms=int(_barge_cfg.get("speech_ms", 220)), silence_ms=int(_barge_cfg.get("silence_ms", 800)))
    if not recorder.start(vad, FINISHED.watch_maker()):
        yield _ndjson({"type": "error", "message": "Microphone already in use."})
        return
    yield _ndjson({"type": "armed"})
    deadline = time.time() + timeout
    heard = False
    try:
        while True:
            if time.time() > deadline or not recorder.is_monitoring:
                return
            try:
                event = recorder.events.get(timeout=0.25)
            except queue.Empty:
                yield _ndjson({"type": "waiting"})
                continue
            if event == "start" and not heard:
                heard = True
                if not VOICE_CHECK.is_on:
                    yield _ndjson({"type": "speech"})
                deadline = time.time() + 60
            elif event == "end" and heard:
                break
        path = recorder.stop(from_onset=True)
        if path is None:
            yield _ndjson({"type": "cancelled"})
            return
        try:
            transcript = transcribe_file(whisper(), path)
            is_a_stop = bool(transcript) and VOICE_CHECK.hears_a_stop(transcript, WAKE_LIST.words(), is_over_arty=True)
            is_checked = bool(transcript) and VOICE_CHECK.is_on and not is_a_stop
            instead = VOICE_CHECK.words_instead(sound_of(path), transcript) if is_checked else None
        finally:
            path.unlink(missing_ok=True)
        if not transcript:
            yield _ndjson({"type": "cancelled"})
            return
        if is_a_stop:
            yield _ndjson({"type": "speech"})
            yield from _stop_for_anyone()
            return
        if instead is not None:
            yield from _say_without_a_reply(instead)
            return
        if VOICE_CHECK.is_on:
            yield _ndjson({"type": "speech"})
        yield from _reply_to(transcript)
    finally:
        if recorder.is_monitoring:
            recorder.cancel()


@app.get("/barge/listen")
def barge_listen(timeout: float = 45.0):
    if not bool(cfg.setting("barge_in", "enabled", True)):
        return StreamingResponse(iter([_ndjson({"type": "disabled"})]), media_type="application/x-ndjson")
    threading.Thread(target=whisper, daemon=True).start()
    return StreamingResponse(_barge_stream(timeout), media_type="application/x-ndjson")


@app.post("/barge/stop")
def barge_stop():
    stopped = recorder.is_monitoring
    if stopped:
        recorder.cancel()
    return {"ok": True, "stopped": stopped}


# ---------- status and settings ----------

class ComputerIn(BaseModel):
    enabled: bool


@app.get("/computer")
def computer_get():
    return computer.status()


@app.post("/computer")
def computer_set(body: ComputerIn):
    """Lets Arty use this computer, or stops it. Saved to the config."""
    cfg.set_value("computer", "enabled", body.enabled)
    return computer.status()


MAX_CONTROL_WAIT_SECONDS = 55.0


class ScreenControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class ControlShownIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session: int


class ControlAsideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aside: int
    is_aside: StrictBool


def _control_state(state):
    return {**state, "enabled": screen_control.enabled()}


@app.get("/screen-control")
def screen_control_get():
    return _control_state(screen_control.control.state())


@app.post("/screen-control")
def screen_control_set(body: ScreenControlIn):
    screen_control.set_enabled(body.enabled)
    print(f"[screen control] turned {'on' if body.enabled else 'off'}", flush=True)
    return _control_state(screen_control.control.state())


@app.get("/control")
def control_follow(after: int = 0, timeout: float = 25.0):
    return _control_state(screen_control.control.wait_for_change(after, max(0.0, min(timeout, MAX_CONTROL_WAIT_SECONDS))))


@app.post("/control/stop")
def control_stop():
    return {"ok": screen_control.control.stop(screen_control.STOPPED_BY_BUTTON)}


@app.post("/control/shown")
def control_shown(body: ControlShownIn):
    return {"ok": screen_control.control.indicator_shown(body.session)}


@app.post("/control/aside")
def control_aside(body: ControlAsideIn):
    return {"ok": screen_control.control.stepped_aside(body.aside, body.is_aside)}


@app.get("/events")
def events(after: int = 0, timeout: float = 55.0):
    """Long poll for notifications from other apps since `after` (the app can read them aloud)."""
    fresh, last = notifications.since(after, min(timeout, 120.0))
    return {"notifications": fresh, "last": last}


@app.get("/updates")
def updates():
    """Everything Arty has sent (reminders, briefings, results, approvals, alerts) for the Updates view."""
    try:
        items, waiting = brain.updates()
    except brain.BrainError as error:
        return JSONResponse({"updates": [], "waiting": [], "error": str(error)}, status_code=502)
    return {"updates": items, "waiting": waiting}


TASK_ACTIONS = ("approve", "deny", "done", "cancel")


@app.post("/task/{task_id}/{action}")
def task_decide(task_id: int, action: str, card: str = ""):
    """Approve / Deny / Done / Cancel on one of Arty's paused background tasks."""
    if action not in TASK_ACTIONS:
        return JSONResponse({"error": f"action must be one of {', '.join(TASK_ACTIONS)}"}, status_code=400)
    try:
        return {"message": brain.decide_task(task_id, action, card)}
    except brain.BrainError as error:
        return JSONResponse({"error": str(error)}, status_code=502)


class SayIn(BaseModel):
    text: str


@app.post("/say")
def say(body: SayIn):
    """Speech for a line the app wants to say itself, e.g. a notification."""
    text = body.text.strip()[:300]
    if not text:
        return {"audio": None}
    try:
        return {"audio": _voiced(text)}
    except TTSError as error:
        return {"audio": None, "error": str(error)}


def _voiced(text):
    wav, _visemes = synthesize(text)
    return base64.b64encode(wav).decode("ascii")


CHECK_IN_REPORTS = ("skip", "missed", "declined")
CHECK_IN_SWITCHES = ("go-on", "pause", "resume")
RINGING_APP_CHARS = 40


class CheckInReport(BaseModel):
    due: float | None = None
    by: Literal["chat", "call"] = "chat"


class RingingIn(BaseModel):
    calls: StrictBool
    in_call: StrictBool = False


@app.get("/check-ins")
def check_ins():
    return _brain_answer(brain.check_ins)


@app.get("/check-ins/waiting")
def waiting_check_ins():
    return _brain_answer(brain.waiting_check_ins)


@app.post("/check-ins/app")
def report_ringing(body: RingingIn):
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"desktop-{socket.gethostname()}")[:RINGING_APP_CHARS]
    return _brain_answer(brain.report_ringing, name, body.calls, body.in_call)


@app.post("/check-ins/{check_in_id}/start")
def start_check_in(check_in_id: int, body: CheckInReport):
    is_rung = body.by == "call"
    try:
        status, answer = brain.check_in_step(check_in_id, "start", body.model_dump(exclude_none=True))
        if status != 200:
            return JSONResponse(answer, status_code=status)
        found = answer if isinstance(answer, dict) else {}
        brain.open_chat(found.get("chat_id"), found.get("opening"))
    except brain.BrainError as error:
        return _brain_trouble(error)
    if is_rung:
        call.start()
    return {"opening": found["opening"], "audio": _voiced_or_silent(found["opening"]) if is_rung else ""}


def _voiced_or_silent(text):
    try:
        return _voiced(text)
    except TTSError as error:
        print(f"[check-in] couldn't say the first words: {error}", flush=True)
        return ""


@app.post("/check-ins/{check_in_id}/{step}")
def check_in_step(check_in_id: int, step: str, body: CheckInReport):
    if step in CHECK_IN_REPORTS:
        return _brain_answer(brain.check_in_step, check_in_id, step, {} if body.due is None else {"due": body.due})
    return _brain_answer(brain.check_in_step, check_in_id, step) if step in CHECK_IN_SWITCHES else _not_there()


@app.delete("/check-ins/{check_in_id}")
def delete_check_in(check_in_id: int):
    return _brain_answer(brain.delete_check_in, check_in_id)


@app.post("/browser/next")
def browser_next(request: Request, timeout: float = 25.0, browser_id: str = browser.DEFAULT_BROWSER, browser_name: str = ""):
    """For the Chrome extension: the next thing to do in the browser, or {} after `timeout`."""
    from_firefox = bool(re.fullmatch(FIREFOX_EXTENSION_ORIGIN, request.headers.get("origin") or ""))
    browser.report_name(browser_id, browser_name, from_firefox)
    return browser.next_command(min(timeout, 55.0), browser_id) or {}


@app.post("/browser/hello")
def browser_hello(nonce: str = ""):
    if not NONCE.fullmatch(nonce):
        return JSONResponse({"error": "nonce must be 32 lowercase hex characters"}, status_code=400)
    return {"proof": hmac.new(pairing_code().encode(), f"{BROWSER_PROOF_CONTEXT}{nonce}".encode(), hashlib.sha256).hexdigest()}


class SiteIn(BaseModel):
    site: str


@app.get("/browser/pairing")
def browser_pairing():
    return {"code": pairing_code()}


class AutomaticIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@app.get("/browser/found")
def browser_found():
    return browser_connection.found_report()


@app.post("/browser/found/automatic")
def browser_found_automatic(body: AutomaticIn):
    return browser_connection.set_automatic(body.enabled)


@app.post("/browser/found/connect")
def browser_found_connect():
    return browser_connection.set_automatic(True)


@app.get("/browser/sites")
def browser_sites():
    return {"sites": browser.allowed_sites()}


@app.post("/browser/sites/forget")
def browser_forget_site(body: SiteIn):
    browser.forget_site(body.site)
    return {"sites": browser.allowed_sites()}


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str


def _projects_with_a_yes():
    return {"projects": sorted(trusted_projects.folders())}


@app.get("/projects/allowed")
def projects_allowed():
    return _projects_with_a_yes()


@app.post("/projects/allowed/forget")
def projects_forget(body: ProjectIn):
    trusted_projects.withdraw({body.folder})
    return _projects_with_a_yes()


class BrowserResultIn(BaseModel):
    id: int
    result: dict


@app.post("/browser/result")
def browser_result(body: BrowserResultIn):
    browser.put_result(body.id, body.result)
    return {"ok": True}


class EventIn(BaseModel):
    title: str
    when: str


@app.get("/calendar")
def calendar(days: int = 30):
    try:
        status, body = brain.calendar_call("GET", f"?days={max(1, min(days, 366))}")
    except brain.BrainError as error:
        return JSONResponse({"events": [], "error": str(error)}, status_code=502)
    return JSONResponse(body, status_code=status)


@app.post("/calendar")
def calendar_add(event: EventIn):
    try:
        status, body = brain.calendar_call("POST", body={"title": event.title, "when": event.when})
    except brain.BrainError as error:
        return JSONResponse({"message": str(error)}, status_code=502)
    return JSONResponse(body, status_code=status)


@app.delete("/calendar/{event_id}")
def calendar_remove(event_id: int):
    try:
        status, body = brain.calendar_call("DELETE", f"/{event_id}")
    except brain.BrainError as error:
        return JSONResponse({"ok": False, "error": str(error)}, status_code=502)
    return JSONResponse(body, status_code=status)


@app.get("/models")
def models():
    try:
        picked = brain.list_models()
        return {"models": picked, "current": brain.usable_model(brain.current_model(), picked)}
    except brain.BrainError as error:
        return {"models": [], "current": brain.current_model(), "error": str(error)}


class ModelIn(BaseModel):
    id: str


def _remember_model(model_id):
    brain.set_model(model_id)
    cfg.set_value("brain", "model", brain.current_model())


def _follow_a_staying_switch(numbers):
    if numbers.get("persist") is True and isinstance(numbers.get("pick"), str) and numbers["pick"]:
        _remember_model(numbers["pick"])


@app.post("/model")
def model_set(body: ModelIn):
    """Switches the brain model this app uses, and remembers it in the config."""
    _remember_model(body.id)
    return {"current": brain.current_model()}


@app.get("/memory")
def memory_list():
    try:
        return {"entities": brain.memory()}
    except brain.BrainError as error:
        return JSONResponse({"entities": [], "error": str(error)}, status_code=502)


@app.post("/memory/{action}")
def memory_change(action: str, change: dict):
    if action not in brain.MEMORY_ACTIONS:
        return JSONResponse({"error": {"message": "not found"}}, status_code=404)
    try:
        status, answer = brain.change_memory(action, change)
    except brain.BrainTimeout as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=504)
    except brain.BrainError as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=502)
    return JSONResponse(answer, status_code=status)


def _brain_trouble(error):
    known = {"unreached": isinstance(error, brain.BrainUnreached), "unsent": getattr(error, "unsent", False),
             "refused": isinstance(error, brain.BrainKeyRefused)}
    return JSONResponse({"error": {"message": str(error)}, **{name: True for name, is_so in known.items() if is_so}}, status_code=502)


def _brain_answer(call, *args, **kwargs):
    try:
        status, answer = call(*args, **kwargs)
    except brain.BrainError as error:
        return _brain_trouble(error)
    return JSONResponse(answer, status_code=status)


MEMORY_FACTS_PAGE_MOST = 200
MEMORY_TEXT_MOST = 200_000
MEMORY_VERSION_MOST = 64
RATING_TEXT_MOST = 20000


class RatingIn(BaseModel):
    reply: str = Field(min_length=1, max_length=RATING_TEXT_MOST)
    rating: Literal["up", "down"]
    message: str | None = Field(default=None, max_length=RATING_TEXT_MOST)
    note: str | None = Field(default=None, max_length=RATING_TEXT_MOST)


@app.get("/memory/facts")
def memory_facts(limit: int = Query(8, ge=1, le=MEMORY_FACTS_PAGE_MOST), offset: int = Query(0, ge=0), q: str = ""):
    return _brain_answer(brain.memory_facts, limit=limit, offset=offset, query=q)


class MemoryTextIn(BaseModel):
    text: str = Field(max_length=MEMORY_TEXT_MOST)
    version: str = Field(min_length=1, max_length=MEMORY_VERSION_MOST)
    confirm_large_delete: bool = False


class RollbackIn(BaseModel):
    version: str | None = Field(default=None, max_length=MEMORY_VERSION_MOST)


@app.get("/memory/text")
def memory_text():
    return _brain_answer(brain.memory_text)


@app.put("/memory/text")
def memory_text_save(body: MemoryTextIn):
    return _brain_answer(brain.save_memory_text, body.model_dump())


@app.get("/memory/versions")
def memory_versions():
    return _brain_answer(brain.memory_versions)


@app.get("/memory/versions/{version_id}")
def memory_version(version_id: int):
    return _brain_answer(brain.memory_version, version_id)


@app.post("/memory/versions/{version_id}/rollback")
def memory_rollback(version_id: int, body: RollbackIn):
    return _brain_answer(brain.rollback_memory, version_id, body.model_dump(exclude_none=True))


@app.get("/held")
def held():
    return _brain_answer(brain.held)


@app.post("/held/{hold_id}/undo")
def undo_one_held(hold_id: str):
    if not brain.HOLD_ID_PATTERN.fullmatch(hold_id):
        return JSONResponse({"error": {"message": "not found"}}, status_code=404)
    return _brain_answer(brain.undo_held, hold_id)


@app.get("/wait")
def wait_estimate():
    return _brain_answer(brain.wait_estimate)


@app.get("/later")
def later_items():
    return _brain_answer(brain.later_items)


@app.delete("/later/{item_id}")
def cancel_later(item_id: int):
    return _brain_answer(brain.cancel_later, item_id)


@app.post("/later/{item_id}/front")
def answer_next(item_id: int):
    return _brain_answer(brain.answer_next, item_id)


@app.get("/undo")
def undo_list():
    return _brain_answer(brain.undo_list)


@app.post("/undo/{undo_id}")
def undo_one(undo_id: str):
    if not brain.UNDO_ID_PATTERN.fullmatch(undo_id):
        return JSONResponse({"error": {"message": "not found"}}, status_code=404)
    return _brain_answer(brain.undo_one, undo_id)


SHARE_HOURS_LEAST = 1
SHARE_HOURS_MOST = 720


class ShareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["later"]
    id: StrictInt = Field(ge=1)
    hours: StrictInt | None = Field(default=None, ge=SHARE_HOURS_LEAST, le=SHARE_HOURS_MOST)


@app.get("/pictures/status")
def picture_status():
    return _brain_answer(brain.picture_status)


def _picture_answer(call, picture_id):
    try:
        return _brain_answer(call, picture_id)
    except ValueError as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=400)


@app.get("/pictures/{picture_id}")
def picture(picture_id: str):
    return _picture_answer(brain.picture, picture_id)


@app.post("/pictures/{picture_id}/stop")
def stop_picture(picture_id: str):
    return _picture_answer(brain.stop_picture, picture_id)


@app.get("/pictures/{picture_id}/image")
def picture_image(picture_id: str):
    try:
        return Response(brain.picture_image(picture_id), media_type="image/png", headers={"Cache-Control": "no-store"})
    except ValueError as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=400)
    except brain.BrainError as error:
        return JSONResponse({"error": {"message": str(error)}}, status_code=502)


OWN_PC_WAIT_MOST = 25


@app.get("/own-pc")
def own_pc(seen: str = "", wait: int = Query(0, ge=0, le=OWN_PC_WAIT_MOST)):
    return _brain_answer(brain.own_pc_state, seen, wait)


@app.get("/own-pc/frame")
def own_pc_picture(request: Request, after: str = ""):
    try:
        status, content, mark = brain.own_pc_picture(after, request.headers.get(brain.OWN_PC_SESSION_HEADER, ""))
    except brain.BrainError as error:
        return _brain_trouble(error)
    if status == 204:
        return Response(status_code=status)
    if status != 200:
        return Response(content, status_code=status, media_type="application/json")
    return Response(content, media_type="image/jpeg", headers={"Cache-Control": "no-store", brain.OWN_PC_PICTURE_HEADER: mark})


@app.post("/own-pc/{step}")
def own_pc_step(step: str, body: dict, request: Request):
    if step not in brain.OWN_PC_STEPS:
        return _not_there()
    return _brain_answer(brain.own_pc_step, step, request.headers.get(brain.OWN_PC_SESSION_HEADER, ""), body)


@app.get("/live-camera")
def live_camera():
    return _brain_answer(brain.live_camera_state)


@app.post("/live-camera")
def start_live_camera(body: dict):
    return _brain_answer(brain.live_camera_step, "", body)


@app.post("/live-camera/{step}")
def live_camera_step(step: str, body: dict):
    return _brain_answer(brain.live_camera_step, step, body) if step in brain.LIVE_CAMERA_STEPS else _not_there()


def _not_there():
    return JSONResponse({"error": {"message": "There is nothing there."}}, status_code=404)


def _typed_key(request):
    return unquote(request.headers.get(OWNER_KEY_HEADER, ""))


@app.get("/settings")
def settings_overview(request: Request):
    return _brain_answer(brain.settings_overview, _typed_key(request))


@app.get("/settings/versions")
def settings_versions(request: Request):
    return _brain_answer(brain.settings_versions, _typed_key(request))


@app.post("/settings/versions/{version_id}/{step}")
def settings_version_step(version_id: str, step: Literal["check", "undo"], body: dict, request: Request):
    if not brain.SETTINGS_VERSION_PATTERN.fullmatch(version_id):
        return _not_there()
    return _brain_answer(brain.settings_version_step, version_id, step, _typed_key(request), body)


@app.post("/settings/connections/test")
def try_settings_connection(body: dict, request: Request):
    return _brain_answer(brain.try_settings_connection, _typed_key(request), body)


@app.get("/settings/{group}")
def settings_group(group: str, request: Request):
    if not brain.SETTINGS_NAME_PATTERN.fullmatch(group):
        return _not_there()
    return _brain_answer(brain.settings_group, group, _typed_key(request))


@app.put("/settings/{group}")
def save_settings(group: str, body: dict, request: Request):
    if not brain.SETTINGS_NAME_PATTERN.fullmatch(group):
        return _not_there()
    return _brain_answer(brain.save_settings, group, _typed_key(request), body)


@app.get("/online-models")
def online_models(request: Request):
    return _brain_answer(brain.online_models, _typed_key(request))


@app.put("/online-models/{provider}/trust")
def trust_online_model(provider: str, body: dict, request: Request):
    if not brain.ONLINE_PROVIDER_PATTERN.fullmatch(provider):
        return _not_there()
    return _brain_answer(brain.trust_online_model, provider, _typed_key(request), body)


@app.post("/models/check-up")
def start_check_up(body: dict, request: Request):
    return _brain_answer(brain.start_check_up, _typed_key(request), body)


@app.get("/engine/extra-runtimes")
def extra_runtimes(request: Request, model: str = ""):
    return _brain_answer(brain.extra_runtimes, _typed_key(request), model)


@app.post("/engine/extra-runtimes")
def change_extra_runtimes(body: dict, request: Request):
    return _brain_answer(brain.change_extra_runtimes, _typed_key(request), body)


@app.get("/engine/models")
def engine_models(request: Request):
    return _brain_answer(brain.engine_models, _typed_key(request))


@app.get("/engine/models/download")
def model_download(request: Request):
    return _brain_answer(brain.model_download, _typed_key(request))


@app.post("/engine/models")
def change_engine_models(body: dict, request: Request):
    return _brain_answer(brain.change_engine_models, _typed_key(request), body)


@app.get("/shares")
def share_links():
    return _brain_answer(brain.shares)


@app.post("/shares")
def make_share_link(body: ShareIn):
    return _brain_answer(brain.create_share, body.model_dump(exclude_none=True))


@app.delete("/shares/{share_id}")
def revoke_share_link(share_id: int):
    return _brain_answer(brain.revoke_share, share_id)


@app.delete("/rating/{rating_id}")
def take_back_rating(rating_id: int):
    return _brain_answer(brain.delete_rating, rating_id)


@app.post("/rating")
def rate_reply(body: RatingIn):
    return _brain_answer(brain.rate_reply, body.model_dump(exclude_none=True))


@app.get("/media")
def media(link: str):
    try:
        response = brain.media(link)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    except brain.BrainError as error:
        return JSONResponse({"error": str(error)}, status_code=502)
    return StreamingResponse(response.iter_content(MEDIA_CHUNK_BYTES), background=BackgroundTask(response.close),
                             media_type=response.headers.get("content-type", "application/octet-stream"))


class ConnectionIn(BaseModel):
    base_url: str
    api_key: str
    remote_url: str = ""
    access_client_id: str = ""
    access_client_secret: str = ""


def restart_service():
    signal.raise_signal(signal.SIGTERM)


def _from_arty_window(request):
    return _has_token(request)


@app.get("/connection")
def connection_get():
    return {"configured": connection.is_configured(), **connection.addresses()}


@app.post("/connection")
def connection_set(body: ConnectionIn, request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": "Only the Arty window can change which Arty this app talks to."}, status_code=403)
    try:
        entered = connection.cleaned(connection.Connection(**body.model_dump()))
        reached = connection.check(entered)
    except connection.ConnectionProblem as problem:
        return JSONResponse({"error": str(problem)}, status_code=400)
    connection.save(entered)
    return JSONResponse({"ok": True, "reached": reached}, background=BackgroundTask(restart_service))


ONLY_THE_WINDOW_LINKS_PHONES = "Only the Arty window can link phones."


class PhoneRemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int


@app.get("/phone-setup-code")
def phone_setup_code(request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": "Only the Arty window can show the phone setup code."}, status_code=403)
    try:
        return phone_setup.phone_code()
    except phone_setup.NothingToShare as problem:
        return JSONResponse({"error": str(problem)}, status_code=400)
    except phone_setup.BrainRefused as problem:
        return JSONResponse({"error": str(problem)}, status_code=502)


@app.get("/artybox-link")
def artybox_link(request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": "Only the Arty window can open ArtyBox."}, status_code=403)
    try:
        return artybox.page_link()
    except artybox.NothingToShare as problem:
        return JSONResponse({"error": str(problem)}, status_code=400)
    except route.UnprovenBrain as problem:
        return JSONResponse({"error": str(problem)}, status_code=502)


@app.get("/phone-link/{offer}")
def phone_link_state(offer: str, request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": ONLY_THE_WINDOW_LINKS_PHONES}, status_code=403)
    try:
        return phone_setup.offer_status(offer)
    except phone_setup.BrainRefused as problem:
        return JSONResponse({"error": str(problem)}, status_code=502)


@app.get("/linked-phones")
def linked_phones(request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": ONLY_THE_WINDOW_LINKS_PHONES}, status_code=403)
    try:
        return {"phones": phone_setup.linked_phones()}
    except phone_setup.BrainRefused as problem:
        return JSONResponse({"error": str(problem)}, status_code=502)


@app.post("/linked-phones/remove")
def remove_linked_phone(body: PhoneRemoveIn, request: Request):
    if not _from_arty_window(request):
        return JSONResponse({"error": ONLY_THE_WINDOW_LINKS_PHONES}, status_code=403)
    try:
        phone_setup.remove_phone(body.id)
        return {"phones": phone_setup.linked_phones()}
    except phone_setup.BrainRefused as problem:
        return JSONResponse({"error": str(problem)}, status_code=502)


class LinkPairStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=link.MAX_SENT_NAME_CHARS)
    share: str = Field(max_length=spake2.SHARE_HEX_CHARS)
    local: bool = False


class LinkPairFinishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session: str = Field(max_length=link.SESSION_BYTES * 2)
    proof: str = Field(max_length=PROOF_HEX_CHARS)
    local: bool = False


class LinkComputerIn(BaseModel):
    tool: str
    arguments: dict


class LinkScreenshotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app: str = ""


def _refused(message, status_code=403, **extra):
    return JSONResponse({"error": message, **extra}, status_code=status_code)


@app.post("/link/pairing/start")
def link_pairing_start(request: Request):
    if not _has_token(request):
        return _refused("Only the Arty window can make a pairing code.")
    print("[link] a pairing code is showing", flush=True)
    return starfire_link.start_pairing()


@app.post("/link/pair/start")
def link_pair_start(body: LinkPairStartIn):
    try:
        return starfire_link.begin_pair(body.name, body.share, local=body.local)
    except link.BadPairingShare as problem:
        print(f"[link] pairing refused: {problem}", flush=True)
        return _refused(str(problem), 400, reason="bad_request")
    except link.PairingRefused as problem:
        print(f"[link] pairing refused: {problem}", flush=True)
        return _refused(str(problem))


@app.post("/link/pair/finish")
def link_pair_finish(body: LinkPairFinishIn):
    try:
        starfire_link.finish_pair(body.session, body.proof, local=body.local)
    except link.PairingRefused as problem:
        print(f"[link] pairing refused: {problem}", flush=True)
        return _refused(str(problem))
    name = starfire_link.status()["name"]
    print(f"[link] paired with {name}{' by itself (same user)' if body.local else ''}", flush=True)
    if body.local:
        notifications.record_linked(name)
    return {"ok": True}


LINK_SETTING = ("link", "automatic")


def links_by_itself():
    return bool(cfg.setting(*LINK_SETTING, True))


def offer_link_if_wanted():
    if links_by_itself():
        starfire_link.offer_locally()
    else:
        starfire_link.withdraw_local_offer()


class LinkAutomaticIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@app.post("/link/automatic")
def link_automatic(body: LinkAutomaticIn, request: Request):
    if not _has_token(request):
        return _refused("Only the Arty window can change this.")
    cfg.set_value(*LINK_SETTING, body.enabled)
    offer_link_if_wanted()
    return {**starfire_link.status(), "links_by_itself": links_by_itself(), "automatic": links_by_itself()}


@app.get("/link/proof")
def link_proof(request: Request, nonce: str = ""):
    if not NONCE.fullmatch(nonce):
        return _refused("nonce must be 32 lowercase hex characters", 400)
    server = request.scope.get("server") or (None, None)
    proof = starfire_link.proof(server[1], nonce)
    if proof is None:
        return _refused("Nothing is linked to Arty Desktop.", 404, linked=False)
    return {"proof": proof}


@app.get("/link")
def link_state(request: Request):
    if not _has_token(request):
        return _refused("Only the Arty window can see who is linked.")
    return {**starfire_link.status(), "links_by_itself": links_by_itself()}


@app.get("/link/status")
def link_status(request: Request):
    if not _is_linked_app(request):
        return _refused("Only the linked app can ask this.")
    return capabilities.status()


@app.post("/link/unlink")
def link_unlink(request: Request):
    if not (_has_token(request) or _is_linked_app(request)):
        return _refused("Only the Arty window or the linked app can unlink.")
    starfire_link.unlink()
    offer_link_if_wanted()
    print("[link] unlinked", flush=True)
    return {"ok": True}


def _linked_name():
    return starfire_link.status().get("name", link.DEFAULT_NAME)


def _link_question(name, arguments):
    shown = link.shown_step(arguments, tools.parameter_names(name))
    title = f"{computer.STEP_TITLES.get(name, name)} ({name})"
    question = tools.needs_ok(name, arguments, set())
    change = computer.asked_change(name, question)
    card = link.step_card(_linked_name(), title, shown + link.shown_step(change, set(change)), bool(question))
    return computer.reworded_card(question, card)


def _is_caller_gone(request):
    async def hears_disconnect():
        with anyio.move_on_after(CALLER_POLL_SECONDS):
            return (await request.receive()).get("type") == "http.disconnect"
        return False
    try:
        return anyio.from_thread.run(hears_disconnect)
    except RuntimeError:
        return False


def _answer_while_caller_waits(ask, request):
    deadline = time.monotonic() + LINK_ASK_SECONDS
    gone = False
    while not confirm.answered_within(ask, max(0.0, min(CALLER_CHECK_SECONDS, deadline - time.monotonic()))):
        gone = _is_caller_gone(request)
        if gone or time.monotonic() >= deadline:
            break
    allowed = confirm.withdraw(ask)
    if confirm.was_withdrawn(ask):
        return "withdrawn"
    if allowed and (gone or _is_caller_gone(request)):
        return "abandoned"
    if allowed:
        return "allowed"
    if gone:
        return "abandoned"
    return "declined" if confirm.was_answered(ask) else "timed_out"


def _paused_refusal():
    seconds = link_refusals.seconds_left()
    if seconds <= 0:
        return None
    return _refused(f"Several steps in a row were refused or not answered, so Arty Desktop is not asking again for {round(seconds)} seconds.",
                    429, reason="busy")


def _ask_the_user(question, request, what):
    ask = confirm.request(question)
    notifications.record_link_ask(ask.text, ask.id)
    outcome = _answer_while_caller_waits(ask, request)
    print(f"[link] {what}: {LINK_OUTCOME_LOG[outcome]}", flush=True)
    link_refusals.note(outcome == "allowed")
    return outcome


LINK_OUTCOME_LOG = {"allowed": "allowed", "declined": "they said no", "timed_out": "no answer in time",
                    "abandoned": "the app stopped waiting, so nothing was done",
                    "withdrawn": "withdrawn when Arty was interrupted, so nothing was done"}


def _not_allowed(outcome):
    if outcome == "abandoned":
        return _refused("The app stopped waiting, so nothing was done.", declined=False, reason="abandoned")
    if outcome == "withdrawn":
        return _refused(confirm.WITHDRAWN_MESSAGE, declined=False, reason="withdrawn")
    declined = outcome == "declined"
    return _refused("You said no." if declined else "Nobody answered in time, which counts as no.",
                    declined=declined, reason="declined" if declined else "timed_out")


def _run_asked_step(name, arguments, question, request):
    outcome = _ask_the_user(question, request, name)
    if outcome != "allowed":
        return _not_allowed(outcome)
    return {"ok": True, "result": tools.run(name, json.dumps(arguments), card=question)}


def _ask_and_run_step(name, arguments, question, request):
    answer = _paused_refusal() or _run_asked_step(name, arguments, question, request)
    if not (isinstance(answer, dict) and answer.get("ok")):
        tools.consent_refused(name, json.dumps(arguments), card=question)
    return answer


@app.post("/link/computer")
def link_computer(body: LinkComputerIn, request: Request):
    if not _is_linked_app(request):
        return _refused("Only the linked app can ask this.")
    if not computer.available():
        return _refused("Computer control is turned off in Arty Desktop.")
    if not tools.is_computer_tool(body.tool):
        return _refused(f"{body.tool or 'That'} is not one of Arty's computer tools.", 400)
    if len(json.dumps(body.arguments)) > MAX_LINK_ARGUMENT_CHARS:
        return _refused("That is too much to send in one step.", 413)
    if not _link_computer_busy.acquire(blocking=False):
        return _refused("Arty Desktop is already waiting on another step.", 429, reason="busy")
    try:
        try:
            question = _link_question(body.tool, body.arguments)
        except link.StepNotShown as problem:
            return _refused(str(problem), 400, reason="bad_request")
        return _ask_and_run_step(body.tool, body.arguments, question, request)
    finally:
        _link_computer_busy.release()


class LinkBrowserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["open"]
    url: str
    browser: str


def _open_refused(refusal):
    print(f"[link] open in browser: {refusal.reason}", flush=True)
    return _refused(str(refusal), refusal.status_code, reason=refusal.reason)


def _open_after_asking(browser_name, url, request):
    outcome = _ask_the_user(link_browser.card(_linked_name(), browser_name, url), request, "open in browser")
    if outcome != "allowed":
        return _not_allowed(outcome)
    try:
        return link_browser.open_page(browser_name, url)
    except link_browser.OpenRefused as refusal:
        return _open_refused(refusal)


@app.post("/link/browser")
def link_open_in_browser(body: LinkBrowserIn, request: Request):
    if not _is_linked_app(request):
        return _refused("Only the linked app can ask this.")
    if not computer.available():
        return _refused("Computer control is turned off in Arty Desktop.", reason="unavailable")
    try:
        url = link_browser.checked_address(body.url)
        browser_name = link_browser.chosen_browser(body.browser, browser.connected_names())
    except link_browser.OpenRefused as refusal:
        return _open_refused(refusal)
    if not _link_computer_busy.acquire(blocking=False):
        return _refused("Arty Desktop is already waiting on another step.", 429, reason="busy")
    try:
        return _paused_refusal() or _open_after_asking(browser_name, url, request)
    finally:
        _link_computer_busy.release()


LOOK_REFUSAL_STATUS = {"not_found": 404, "cannot_see": 503, "off_limits": 403, "bad_request": 400, "failed": 500,
                       "ambiguous": 409, "changed": 409}


def _screenshot_question(app, window):
    name = _linked_name()
    if not app:
        return f"{name} wants a screenshot of your whole screen. Allow it?"
    if window is not None:
        lines = [f"{name} wants a picture of one window, captured by itself so nothing on top of it is sent.",
                 f"window: {window.title}"]
        lines += [f"app: {window.app}"] if window.app else []
        return "\n".join(lines + [link.ALLOW_LINE])
    return (f'{name} wants a screenshot of your whole screen, to look for the window "{app}". This desktop cannot show '
            "Arty where that window is, so the whole screen would be sent. Allow it?")


def _look_refused(refusal):
    print(f"[link] screenshot: {refusal.reason}", flush=True)
    return _refused(str(refusal), LOOK_REFUSAL_STATUS.get(refusal.reason, 500), reason=refusal.reason)


def _take_asked_picture(app, request):
    try:
        window = computer.window_for_card(app) if app and computer.can_picture_one_window() else None
    except computer.CannotLook as refusal:
        return _look_refused(refusal)
    outcome = _ask_the_user(_screenshot_question(app, window), request, "screenshot")
    if outcome != "allowed":
        return _not_allowed(outcome)
    try:
        picture = computer.window_picture(app, window=window)
    except computer.CannotLook as refusal:
        return _look_refused(refusal)
    return {"ok": True, **picture}


@app.post("/link/screenshot")
def link_screenshot(body: LinkScreenshotIn, request: Request):
    if not _is_linked_app(request):
        return _refused("Only the linked app can ask this.")
    if not computer.available():
        return _refused("Computer control is turned off in Arty Desktop.", reason="unavailable")
    if not computer.is_plain_app_name(body.app.strip()):
        return _refused("That app name is too long or has characters that cannot be shown on the card.", 400, reason="bad_request")
    if not _link_computer_busy.acquire(blocking=False):
        return _refused("Arty Desktop is already waiting on another step.", 429, reason="busy")
    try:
        return _paused_refusal() or _take_asked_picture(body.app.strip(), request)
    finally:
        _link_computer_busy.release()


@app.get("/whoami")
def whoami(nonce: str = ""):
    if not NONCE.fullmatch(nonce):
        return JSONResponse({"error": "nonce must be 32 lowercase hex characters"}, status_code=400)
    return {"proof": hmac.new(TOKEN.encode(), f"{SERVICE_PROOF_CONTEXT}{nonce}".encode(), hashlib.sha256).hexdigest()}


@app.get("/health")
def health():
    return {"ok": True, "brain": brain.describe_endpoint(), "tts": describe_tts(),
            "whisper_loaded": _whisper is not None, "computer": computer.status(), "chrome": browser.connected()}


@app.get("/history")
def history():
    return {"messages": [m for m in brain.load_history() if m.get("role") in ("user", "assistant")]}


@app.post("/reset")
def reset():
    brain.reset_history()
    return {"ok": True}


@app.post("/quit")
def quit_service():
    signal.raise_signal(signal.SIGTERM)
    return {"ok": True}


@app.post("/warmup")
def warmup():
    whisper()
    FINISHED.state()
    warmup_tts()
    return {"ok": True}


PORT_TAKEN_EXIT_CODE = 1
STOP_WAIT_SECONDS = 2


def bind_service_socket(host, port):
    service_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    exclusive_option = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
    if exclusive_option is not None:
        service_socket.setsockopt(socket.SOL_SOCKET, exclusive_option, 1)
    else:
        service_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        service_socket.bind((host, port))
        service_socket.listen()
    except OSError as error:
        service_socket.close()
        raise OSError(f"Arty's service could not take {host}:{port}: {error}") from error
    return service_socket


def write_the_log_in_utf8():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def serve():
    import uvicorn

    write_the_log_in_utf8()
    bridge = config.get("bridge") or {}
    host = bridge.get("host", "127.0.0.1")
    port = int(bridge.get("port", 8765))
    try:
        service_socket = bind_service_socket(host, port)
    except OSError as error:
        print(f"[service] {error}; leaving the saved key alone and exiting", file=sys.stderr, flush=True)
        sys.exit(PORT_TAKEN_EXIT_CODE)
    _write_token()
    pairing_code()
    offer_link_if_wanted()
    browser_connection.refresh_in_background()
    notifications.start()
    brain.watch_announcements(notifications.record_announcement)
    start_noticing()
    signal.signal(signal.SIGTERM, _leave_after_the_saves)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning",
                                           timeout_graceful_shutdown=STOP_WAIT_SECONDS))
    server.run(sockets=[service_socket])


if __name__ == "__main__":
    serve()
