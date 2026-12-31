"""Arty on Discord, for its owner only.

- /arty works anywhere once the app is added to the owner's account (User Install): any server,
  group chat or DM, even ones the bot isn't in. A "private" option makes the reply visible only to him.
- Right-click a message > Apps > "Ask Arty" to have Arty reply to or explain it (private).
- DMs to the bot, and @mentions in servers where the bot itself was added.
Each channel keeps a short rolling history so follow-ups,
including saying "yes" to an approval, work.

Runs as a PufferPanel server on the home server: settings (bot token, owner, Arty API key) come from
config.env in its folder, edited in PufferPanel's file manager, and discord.py lives in ./deps.
"""
import asyncio
import concurrent.futures
import contextlib
import hashlib
import http.client
import io
import json
import logging
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "deps"))
sys.path.append(str(HERE.parent / "shared"))

import arty_bot  # noqa: E402
from arty_bot import (BRAIN_TIMEOUT_SECONDS, CARD_BUTTON, CARD_BUTTONS, CARD_BUTTONS_WHEN_CUT, CARD_CUT_MARK, CARD_ID,  # noqa: E402
                      CARD_OPEN_THE_APP, DOWNLOAD_LINK, FENCE, FENCE_LINE, GROUPS_PATH, NETWORK_ERRORS, NOT_SHOWN_YET,
                      OTHER_PERSON_NOTE, PENDING, TASK_CARD_KIND, YES_TOO_EARLY, as_asked, as_history, load_config, new_cards, trimmed,
                      trouble_line, with_unseen_shown)


load_config(HERE / "config.env")

import aiohttp  # noqa: E402
import discord  # noqa: E402  (after the deps path and config are set up)
from discord import app_commands  # noqa: E402

REQUIRED_SETTINGS = ("DISCORD_BOT_TOKEN", "DISCORD_OWNER_ID", "ARTY_API_KEY")


def unusable_settings():
    missing = [name for name in REQUIRED_SETTINGS if not os.environ.get(name, "").strip()]
    if not missing and not os.environ["DISCORD_OWNER_ID"].strip().isdecimal():
        return ["DISCORD_OWNER_ID (it must be the owner's numeric Discord ID)"]
    return missing


if unusable_settings():
    # Exit cleanly (code 0) so PufferPanel's crash recovery doesn't restart it in a loop.
    print("Put these in config.env using PufferPanel's Files tab, then start again: " + ", ".join(unusable_settings()))
    sys.exit(0)

TOKEN = os.environ["DISCORD_BOT_TOKEN"]
OWNER_ID = int(os.environ["DISCORD_OWNER_ID"])
API_KEY = os.environ["ARTY_API_KEY"]
BRAIN_URL = os.environ.get("BRAIN_URL", "http://127.0.0.1:8081/v1/chat/completions")
BRAIN_BASE = BRAIN_URL.split("/v1/", 1)[0]
CLIENT_NAME = "discord"
DISCORD_FILE_BYTES = 10 * 1024 * 1024
DISCORD_FILES_PER_MESSAGE = 10
AVATAR_FILE = HERE / "avatar.png"
AVATAR_STAMP = HERE / ".avatar.sha256"
CARDS_FILE = HERE / "sent-cards.json"
GROUP_CHECKS_FILE = HERE / "group-checks.json"
UNANSWERED_FILE = HERE / "unanswered.json"
OWED_FILE = HERE / "answers-to-send.json"
CARD_RETRY_SECONDS = 5
CARD_TEXT_CHARS = 1800
CARD_LINES = 20
LONG_GAP = re.compile(r"\n(?:[ \t]*\n){3,}|[ \t]{40,}|\t{8,}")
CARD_GIVEN_UP = "I couldn't show an Allow card (task #{task}) here. Open the Arty app to read and answer it."
VIA = "discord"
DISCORD_LIMIT = 2000
MARKUP_SIGNS = re.compile(r"[*_~`|\[\]<>#\\]")
NOT_YOURS = "Arty is a personal assistant and only works for its owner."
TOKEN_REFUSED = ("Discord doesn't know this bot token. Copy it again from the Developer Portal (your application > Bot) into DISCORD_BOT_TOKEN "
                 "in config.env, using PufferPanel's Files tab, then start again.")
INTENTS_REFUSED = ("Discord didn't let the bot connect. In the Developer Portal (your application > Bot) turn on the Message Content intent, and "
                   "the Server Members intent if config.env has DISCORD_MEMBERS_INTENT=on, then start again.")
DISCORD_NOTE = (
    "You are replying on Discord. Keep replies short (under 1800 characters unless asked for more), "
    "use Discord markdown, and no tables."
)
GROUP_MEMORY_ON = ("Group memory is on: from now on I remember simple things each person here tells me about themselves, only for them and only in "
                   "this group, and anyone can say \"what do you know about me here\", \"forget what I said\" or \"don't remember me\".")
GROUP_MEMORY_OFF = "Group memory is off, and I've deleted everything I kept about people in this group."
GROUP_MEMORY_SAME = "Group memory was already {state} here."
GROUP_MEMORY_NOT_YOURS = "Only this group's owner or the person who runs me can switch group memory."
GROUP_MEMORY_FAILED = "I couldn't switch group memory just now. Try again in a moment."
GROUP_ANSWER_FAILED = "I couldn't answer just now. Try again in a moment."
RESTARTED = ("I was restarted before I finished with this message. I may have done part of what you asked for, so check before you "
             "send it again.")
ANSWER_GIVEN_UP = "Discord didn't take my answer for an hour, so all or part of it is missing here. Ask me again if you still need it."
ANSWER_LOST = "My answer to this got lost while I was off, so all or part of it is missing here. Ask me again if you still need it."
NOT_ANSWERED_THERE = ("What you asked in a group isn't answered there, or not in full, because the group or its group memory was closed "
                      "before I finished. Ask me here if you still need it.")
NO_GROUP = ""
NO_SERVER = 0
FILE_FAILED = "I couldn't get that file from Discord to my brain, so this isn't answered. Send it again in a moment."
FILE_TOO_BIG = "I can only take files up to 20 MB from Discord. Send it through the Arty app instead."
MOST_ATTACHED_BYTES = 20 * 1024 * 1024
ANSWER_BELOW = "Here is my answer:"
UNSEEN_QUESTION = ""
STOPPED_TOO_LATE = "That answer is nearly finished, so I can't stop it any more."
STOP_FAILED = "I couldn't reach my brain to stop it. Send stop again in a moment."
STOPPED = "Stopped."
STOP_WORD = re.compile(r"/?stop[.!]*", re.IGNORECASE)
OWNER_CHECK_SECONDS = 300
OWNER_UNKNOWN_SECONDS = 7 * 24 * 3600
MOST_ASKED_BY_A_MEMBER, MOST_ASKED_IN_A_GROUP = 3, 20
THREADS_FOR_OTHERS = 4
TOO_MANY_WAITING = "Too many questions are waiting here already, so I left this one out. Send it again later."
NO_GROUPS_ON = "Group memory is off everywhere."
GROUPS_ON_HEADING = "Group memory is on in:"
GROUP_CHECK_SECONDS = 2
UNKNOWN_CHANNEL, UNKNOWN_MEMBER = 10003, 10007
SWITCHED = "Done."
GROUPS_HELP = "Use on:True or on:False in a channel."
GROUPS_IN_PRIVATE_HELP = "Use /groupmemory on:False with a group from this list to switch it off there."
LINE_ERRORS = (OSError, aiohttp.ClientError)
GROUP_ERRORS = (aiohttp.ClientError, *NETWORK_ERRORS)
SEND_AGAIN_SECONDS = (2, 5, 15)
ANSWER_WAIT_SECONDS = 3600
LAST_TRY_SECONDS = 30
FIRST_PAUSE_SECONDS, LONGEST_PAUSE_SECONDS = 5, 300
BAD_REQUEST, TOO_MANY_REQUESTS, FIRST_SERVER_ERROR = 400, 429, 500
HIDDEN_TOKEN = "[token]"
BETWEEN_TOKEN_PARTS = r"(?:\.|%(?:25)*2[Ee])"
LEAST_HIDDEN_CHARS = 6
TOKEN_IN_AN_ADDRESS = re.compile(r"(/(?:webhooks|interactions)/\d+/)[^/?\s'\"]+")


def token_forms() -> str:
    parts = TOKEN.split(".")
    cut = [form for form in (parts[1:], parts[:-1]) if len("".join(form)) >= LEAST_HIDDEN_CHARS]
    return "|".join(BETWEEN_TOKEN_PARTS.join(map(re.escape, form)) for form in (parts, *cut))


def without_token(text: str) -> str:
    return TOKEN_IN_AN_ADDRESS.sub(rf"\1{HIDDEN_TOKEN}", re.sub(token_forms(), HIDDEN_TOKEN, text))


def message_of(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except (TypeError, ValueError, KeyError):
        return str(record.msg)


def record_without_token(*details, **more) -> logging.LogRecord:
    record = logging.LogRecord(*details, **more)
    record.msg, record.args = without_token(message_of(record)), ()
    if record.exc_info:
        record.exc_text = without_token(logging.Formatter().formatException(record.exc_info))
    return record


logging.setLogRecordFactory(record_without_token)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("arty-discord")
histories: dict[str, list] = defaultdict(list)
running_turns: dict[str, list[str]] = defaultdict(list)
uploads: dict[str, list[asyncio.Task]] = defaultdict(list)
going_out: dict[str, list[asyncio.Task]] = defaultdict(list)
unheard: dict[str, str] = {}
last_shown: dict[str, tuple[int | None, float]] = {}
group_histories: dict[tuple[str, int], list] = defaultdict(list)
asked_by_others: list[tuple[str, int]] = []
told_too_many: set[tuple[str, int]] = set()
threads_for_others = concurrent.futures.ThreadPoolExecutor(THREADS_FOR_OTHERS, thread_name_prefix="others")
groups_with_memory: set[str] = set()
groups_lock = asyncio.Lock()
closings: list = []
told_closings: set[int] = set()
owner_seen: dict[int, float] = {}
unwritten: dict[Path, str] = {}
outdated: set[Path] = set()


def text_of(path: Path) -> str:
    text = unwritten.get(path)
    return path.read_text() if text is None else text


def write_whole(path: Path, text: str) -> None:
    descriptor, pending = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with open(descriptor, "w") as file:
            file.write(text)
        os.replace(pending, path)
    except OSError:
        os.unlink(pending)
        raise


def keep_note(path: Path, text: str, is_shorter: bool = False) -> None:
    if is_shorter:
        outdated.add(path)
    try:
        write_whole(path, text)
    except OSError as error:
        if path not in unwritten:
            log.warning("couldn't write %s, so it is kept in memory and written later: %s", path.name, error)
        unwritten[path] = text
        remove_outdated(path)
    else:
        unwritten.pop(path, None)
        outdated.discard(path)


def remove_outdated(path: Path) -> None:
    if path not in outdated:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
    outdated.discard(path)


def write_notes_again() -> None:
    for path, text in list(unwritten.items()):
        keep_note(path, text)


def forget_note(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
        unwritten.pop(path, None)
    except OSError:
        keep_note(path, "[]")


def remove_unfinished_notes() -> None:
    for path in (CARDS_FILE, GROUP_CHECKS_FILE, UNANSWERED_FILE, OWED_FILE):
        for pending in path.parent.glob(f"{path.name}*.tmp"):
            try:
                pending.unlink()
            except OSError as error:
                log.warning("couldn't remove %s: %s", pending.name, error)


def write_json(path: Path, content, is_shorter: bool = False) -> None:
    keep_note(path, json.dumps(content), is_shorter)


def saved_json(path: Path):
    try:
        return json.loads(text_of(path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        log.warning("%s is damaged, so it is dropped: %s", path.name, error)
        return None


def ask_brain(messages: list[dict], channel_key: str) -> str:
    turn_id = uuid.uuid4().hex
    running_turns[channel_key].append(turn_id)
    try:
        return arty_bot.ask_brain(BRAIN_URL, API_KEY, CLIENT_NAME, messages, channel_key, turn_id)
    finally:
        running_turns[channel_key].remove(turn_id)


def stop_turn(channel_key: str, turn_id: str) -> str:
    try:
        status, body = brain_call("POST", f"/v1/chat/turns/{turn_id}/stop", {"chat_id": f"{CLIENT_NAME}-{channel_key}"})
    except GROUP_ERRORS as error:
        log.warning("couldn't stop an answer: %s", error)
        return STOP_FAILED
    if status != 200:
        log.warning("the brain answered %s when stopping an answer", status)
        return STOP_FAILED
    return STOPPED if body.get("stopped") else STOPPED_TOO_LATE


def stop_turns(channel_key: str) -> str:
    lines = [stop_turn(channel_key, turn_id) for turn_id in list(running_turns[channel_key])]
    return next((line for line in (STOP_FAILED, STOPPED) if line in lines), STOPPED_TOO_LATE)


FORWARD_REFERENCE = "forward"
TYPED_KINDS = ("default", "reply")


def kind_of(found) -> str:
    return str(getattr(found, "type", "")).rsplit(".", 1)[-1]


def passes_on_words(message) -> bool:
    is_forward = kind_of(getattr(message, "reference", None)) == FORWARD_REFERENCE
    return bool(getattr(message, "message_snapshots", None)) or is_forward


def is_vouched_for(message) -> bool:
    return kind_of(message) in TYPED_KINDS and not passes_on_words(message)


def answers_another(message, history: list) -> bool:
    if (reference := getattr(message, "reference", None)) is None:
        return False
    replied = getattr(reference, "resolved", None)
    is_from_arty = getattr(getattr(replied, "author", None), "id", None) == client.user.id
    return not is_from_arty or not arty_bot.is_from_the_last_answer(getattr(replied, "content", "") or "", history)


def system_note(passes_on: bool = False) -> str:
    return "\n\n".join([DISCORD_NOTE, *([OTHER_PERSON_NOTE] if passes_on else [])])


async def file_part(attached) -> dict:
    mime = attached.content_type or "application/octet-stream"
    file_id = await asyncio.to_thread(arty_bot.upload_to_brain, BRAIN_BASE, API_KEY, await attached.read(), attached.filename, mime)
    return {"type": "file", "file": {"file_id": file_id, "filename": attached.filename}}


async def file_parts(attachments: list) -> list[dict]:
    return [await file_part(attached) for attached in attachments]


async def answer_with_files(channel_key: str, prompt: str, attachments: list, **place) -> str:
    if any(attached.size > MOST_ATTACHED_BYTES for attached in attachments):
        return FILE_TOO_BIG
    upload = asyncio.ensure_future(file_parts(attachments))
    uploads[channel_key].append(upload)
    try:
        await asyncio.wait([upload])
        if upload.cancelled():
            unheard.setdefault(channel_key, prompt)
            return STOPPED
        files = upload.result()
    except (*GROUP_ERRORS, discord.HTTPException, KeyError) as error:
        log.error("couldn't pass a file on to Arty: %s", error)
        unheard.setdefault(channel_key, prompt)
        return FILE_FAILED
    finally:
        uploads[channel_key].remove(upload)
    return await answer(channel_key, prompt or arty_bot.NO_WORDS, files=files, **place)


async def stop_everything(channel_key: str) -> str:
    has_stopped_a_transfer = any([transfer.cancel() for transfer in (*uploads[channel_key], *going_out[channel_key])])
    line = await asyncio.to_thread(stop_turns, channel_key)
    return STOPPED if has_stopped_a_transfer and line == STOPPED_TOO_LATE else line


async def until_stopped(channel_key: str, work) -> asyncio.Task:
    transfer = asyncio.ensure_future(work)
    going_out[channel_key].append(transfer)
    try:
        await asyncio.wait([transfer])
        return transfer
    finally:
        going_out[channel_key].remove(transfer)


async def send_unless_stopped(channel_key: str, sending) -> bool:
    transfer = await until_stopped(channel_key, sending)
    if not transfer.cancelled():
        transfer.result()
    return not transfer.cancelled()


def is_a_stop(channel_key: str, prompt: str, is_vouched_for: bool) -> bool:
    is_working = running_turns[channel_key] or uploads[channel_key] or going_out[channel_key]
    return bool(is_working) and is_vouched_for and STOP_WORD.fullmatch(prompt) is not None


def note_shown(channel_key: str, question: int, sent) -> None:
    if last_shown.get(channel_key) == (question, NOT_SHOWN_YET):
        last_shown[channel_key] = question, getattr(sent, "id", NOT_SHOWN_YET)


def is_before_the_last_answer(channel_key: str, number: int | None) -> bool:
    if number is None or not histories[channel_key] or channel_key not in last_shown:
        return False
    return number < last_shown[channel_key][1]


def refuse_the_early_yes(channel_key: str) -> str:
    if last_shown[channel_key][1] == NOT_SHOWN_YET and not going_out[channel_key]:
        del last_shown[channel_key]
        unheard[channel_key] = UNSEEN_QUESTION
    return YES_TOO_EARLY


async def answer(channel_key: str, prompt: str, passes_on: bool = False, is_vouched_for: bool = False, answers_another: bool = False,
                 files: list = (), number: int | None = None) -> str:
    if is_a_stop(channel_key, prompt, is_vouched_for):
        return await stop_everything(channel_key)
    history = histories[channel_key]
    is_early = is_before_the_last_answer(channel_key, number)
    if is_early and is_vouched_for and not files and arty_bot.is_only_a_yes(prompt):
        return refuse_the_early_yes(channel_key)
    content = [{"type": "text", "text": prompt}, *files] if files else prompt
    asked = as_asked(content, int(time.time()), is_vouched_for, is_early or answers_another or unheard.get(channel_key, prompt) != prompt)
    messages = [{"role": "system", "content": system_note(passes_on)}, *history, asked]
    try:
        reply = await asyncio.to_thread(ask_brain, messages, channel_key)
    except (OSError, http.client.HTTPException, LookupError, ValueError) as error:
        log.error("brain request failed: %s", error)
        unheard.setdefault(channel_key, prompt)
        return trouble_line(error)
    unheard.pop(channel_key, None)
    answered = {"role": "assistant", "content": reply, "time": int(time.time())}
    histories[channel_key] = trimmed(histories[channel_key] + [as_history(asked, passes_on), answered])
    last_shown[channel_key] = number, NOT_SHOWN_YET
    return reply


def fetch_made_files(reply: str) -> tuple[str, list[tuple[str, bytes]]]:
    files = []
    for link in DOWNLOAD_LINK.finditer(reply):
        name = urllib.parse.unquote(link.group(1) or "file")
        try:
            with urllib.request.urlopen(arty_bot.made_file_address(BRAIN_BASE, link.group(3)), timeout=120) as response:
                data = response.read(DISCORD_FILE_BYTES + 1)
        except NETWORK_ERRORS as error:
            log.error("couldn't fetch %s: %s", name, error)
            continue
        if len(data) > DISCORD_FILE_BYTES or len(files) >= DISCORD_FILES_PER_MESSAGE:
            reply = reply.replace(link.group(0), f"{name} (too big to send on Discord)")
            continue
        files.append((name, data))
        reply = reply.replace(link.group(0), f"{name} (attached)")
    return reply, files


async def reply_parts(reply: str) -> tuple[list[str], list[discord.File]]:
    text, files = await asyncio.to_thread(fetch_made_files, reply)
    return chunks(text) or ["(attached)"], [discord.File(io.BytesIO(data), filename=name) for name, data in files]


async def until_sent(send, content: str, files: list, **options):
    for wait in SEND_AGAIN_SECONDS:
        try:
            return await send(content, **options, **({"files": files} if files else {}))
        except LINE_ERRORS as error:
            log.warning("sending again after a dropped line: %s", error)
            await asyncio.sleep(wait)
            rewind(files)
    return await send(content, **options, **({"files": files} if files else {}))


def rewind(files: list) -> None:
    for file in files:
        file.reset()


async def send_reply(message, content: str, files: list):
    try:
        return await until_sent(message.reply, content, files, mention_author=False)
    except discord.HTTPException as error:
        if error.status != BAD_REQUEST:
            raise
        log.warning("couldn't answer under the message, so it goes without it: %s", error)
        rewind(files)
        return await until_sent(message.channel.send, content, files)


def open_fence(text: str) -> str:
    opening = ""
    for line in text.split("\n"):
        if FENCE_LINE.fullmatch(line):
            opening = "" if opening else line
    return opening


def has_words(text: str) -> bool:
    return bool(text.replace(FENCE, "").strip())


def next_piece(ahead: str, room: int) -> str:
    line_end = ahead.rfind("\n", 0, room)
    return ahead[:line_end if line_end > room // 2 else room]


def chunks(text: str) -> list[str]:
    if len(text) <= DISCORD_LIMIT:
        return [text] if text.strip() else []
    parts, start, opening = [], 0, ""
    while start < len(text):
        carried = f"{opening}\n" if opening else ""
        ahead = text[start:start + DISCORD_LIMIT + 1]
        is_last = len(carried + ahead) <= DISCORD_LIMIT
        piece = ahead if is_last else next_piece(ahead, DISCORD_LIMIT - len(f"{carried}\n{FENCE}"))
        part = carried + piece
        opening = open_fence(part).strip()
        if has_words(piece):
            parts.append(f"{part}\n{FENCE}" if opening and not is_last else part)
        start += len(piece)
        while text.startswith("\n", start):
            start += 1
    return parts


def brain_call(method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
    return arty_bot.brain_call(BRAIN_BASE, API_KEY, method, path, body, http_timeout)


class GroupMemoryIsOff(RuntimeError):
    pass


def groups_on() -> list[str]:
    status, body = brain_call("GET", GROUPS_PATH)
    if status == 404:
        return []
    if status != 200:
        raise RuntimeError(f"the brain answered {status} for the list of groups")
    return [group for group in body.get("groups") or [] if group.startswith(f"{CLIENT_NAME}:")]


def switch_group(group: str, on: bool) -> bool:
    status, body = brain_call("POST", f"{GROUPS_PATH}/switch", {"client": CLIENT_NAME, "group": group, "on": on})
    if status != 200:
        raise RuntimeError(f"the brain answered {status} when switching group memory")
    return bool(body.get("changed"))


def ask_in_group(group: str, person: int, name: str, messages: list[dict], own_words: bool, private: bool = False) -> dict:
    status, body = brain_call("POST", f"{GROUPS_PATH}/chat", {
        "client": CLIENT_NAME, "group": group, "speaker": {"id": f"{CLIENT_NAME}:{person}", "name": name},
        "from_owner": person == OWNER_ID, "own_words": own_words, "private": private, "messages": messages}, BRAIN_TIMEOUT_SECONDS)
    if status == 409:
        raise GroupMemoryIsOff(group)
    if status != 200:
        raise RuntimeError(f"the brain answered {status} in a group")
    return body


def switched_line(on: bool, changed: bool) -> str:
    if not changed:
        return GROUP_MEMORY_SAME.format(state="on" if on else "off")
    return GROUP_MEMORY_ON if on else GROUP_MEMORY_OFF


def group_of(guild_id: int, channel_id: int | str) -> str:
    return f"{CLIENT_NAME}:{guild_id}.{channel_id}"


def server_of(group: str) -> int:
    return int(group.partition(":")[2].partition(".")[0])


def group_asked_in(guild, channel_id: int, is_private: bool) -> str:
    return NO_GROUP if is_private else group_of(guild.id if guild else NO_SERVER, channel_id)


def is_with_the_bot_alone(interaction) -> bool:
    return getattr(getattr(interaction, "context", None), "dm_channel", None) is True


def key_of(group: str, channel_id: int) -> str:
    return group or f"channel-{channel_id}"


def closing_of(group: str, closings_before: int) -> int | None:
    return next((number for number in range(closings_before, len(closings)) if closings[number](group)), None)


def has_group_memory(guild, channel_id: int) -> bool:
    return guild is not None and client.get_guild(guild.id) is not None and group_of(guild.id, channel_id) in groups_with_memory


def groups_without_an_answer() -> dict[str, float]:
    saved = saved_json(GROUP_CHECKS_FILE)
    return {key: since for key, since in saved.items() if isinstance(since, (int, float))} if isinstance(saved, dict) else {}


def save_groups_without_an_answer(waiting: dict[str, float]) -> None:
    write_json(GROUP_CHECKS_FILE, waiting)


def seconds_without_an_answer(place: int, has_answer: bool) -> float:
    now = time.time()
    waiting = groups_without_an_answer()
    since = min(waiting.get(str(place), now), now)
    kept = {key: value for key, value in waiting.items() if key != str(place)} | ({} if has_answer else {str(place): since})
    if kept != waiting:
        save_groups_without_an_answer(kept)
    return 0 if has_answer else now - since


def note_owner_here(guild_id: int) -> None:
    owner_seen[guild_id] = time.monotonic()
    seconds_without_an_answer(guild_id, has_answer=True)


async def owner_is_here(guild) -> bool:
    if guild.id in owner_seen and time.monotonic() - owner_seen[guild.id] < OWNER_CHECK_SECONDS:
        return True
    try:
        await asyncio.wait_for(guild.fetch_member(OWNER_ID), GROUP_CHECK_SECONDS)
    except (discord.HTTPException, *GROUP_ERRORS) as error:
        log.warning("couldn't see the owner in a server: %s", error)
        is_gone = getattr(error, "code", None) == UNKNOWN_MEMBER
        if is_gone or seconds_without_an_answer(guild.id, has_answer=False) >= OWNER_UNKNOWN_SECONDS:
            close_groups(is_in_server(guild.id))
        return False
    note_owner_here(guild.id)
    return True


def is_in_server(guild_id: int):
    return lambda group: group.startswith(group_of(guild_id, ""))


def note_the_owner(guild, user) -> None:
    if user.id == OWNER_ID:
        note_owner_here(guild.id)


closing: set = set()


def close_groups(is_gone) -> None:
    shut(is_gone)
    for guild_id in [guild_id for guild_id in owner_seen if is_gone(group_of(guild_id, ""))]:
        del owner_seen[guild_id]
    task = asyncio.ensure_future(forget_groups(is_gone))
    closing.add(task)
    task.add_done_callback(closing.discard)


def shut(is_gone) -> None:
    closings.append(is_gone)
    groups_with_memory.difference_update({group for group in groups_with_memory if is_gone(group)})
    drop_group_histories(is_gone)
    drop_waiting(is_gone, len(closings) - 1)


def drop_waiting(is_gone, number: int) -> None:
    for transfer in [transfer for key in list(going_out) if is_gone(key) for transfer in going_out[key]]:
        transfer.cancel()
    dropped = [answered for answered in list(owed) if is_gone(answered["group"]) and change_owed(answered, parts=[])]
    questions = [*cut_off_questions(), *unanswered]
    left = [question for question in questions if not is_gone(question[2])]
    if left != questions:
        unanswered[:] = [question for question in unanswered if question in left]
        keep_questions(left)
    if left != questions or any(answered["from_owner"] for answered in dropped):
        tell_the_owner_it_is_not_answered(number)


def has_no_place_left(group: str, user) -> bool:
    if user.id == OWNER_ID:
        return False
    in_this_group = [person for asked_in, person in asked_by_others if asked_in == group]
    return in_this_group.count(user.id) >= MOST_ASKED_BY_A_MEMBER or len(in_this_group) >= MOST_ASKED_IN_A_GROUP


@contextlib.contextmanager
def place_for(group: str, user):
    if user.id == OWNER_ID:
        yield
        return
    place = (group, user.id)
    if place not in asked_by_others:
        told_too_many.discard(place)
    asked_by_others.append(place)
    try:
        yield
    finally:
        asked_by_others.remove(place)


async def tell_once_that_too_many_wait(message, group: str) -> None:
    place = (group, message.author.id)
    if place not in told_too_many:
        told_too_many.add(place)
        await send_reply(message, TOO_MANY_WAITING, [])


async def in_a_thread_for(user, function, *given):
    if user.id == OWNER_ID:
        return await asyncio.to_thread(function, *given)
    return await asyncio.get_running_loop().run_in_executor(threads_for_others, function, *given)


async def answer_in_group(group: str, user, prompt: str, own_words: bool, private: bool = False, kinds: tuple = ()) -> str:
    key = (group, user.id)
    history = group_histories[key]
    asked = {"role": "user", "content": prompt}
    shown = arty_bot.with_a_picture_named(asked, kinds)
    messages = [{"role": "system", "content": DISCORD_NOTE}, *history, shown]
    try:
        answered = await in_a_thread_for(user, ask_in_group, group, user.id, user.display_name, messages, own_words, private)
        reply = answered["reply"]
    except GroupMemoryIsOff:
        shut(lambda known: known == group)
        return GROUP_ANSWER_FAILED
    except (*GROUP_ERRORS, KeyError) as error:
        log.error("group request failed: %s", error)
        return GROUP_ANSWER_FAILED
    if not answered.get("keep_history"):
        group_histories.pop(key, None)
    elif group_histories.get(key) is history and not private:
        group_histories[key] = trimmed([*history, asked, {"role": "assistant", "content": reply}])
    return reply


async def answer_while_open(group: str, closings_before: int, user, prompt: str, own_words: bool, private: bool = False, kinds: tuple = ()) -> str | None:
    if user.id == OWNER_ID and is_a_stop(group, prompt, own_words):
        return await stop_everything(group)
    if closing_of(group, closings_before) is not None:
        return None
    asking = await until_stopped(group, answer_in_group(group, user, prompt, own_words, private, kinds))
    if closing_of(group, closings_before) is not None:
        return None
    return STOPPED if asking.cancelled() else asking.result()


async def may_switch(guild, user) -> bool:
    if user.id == OWNER_ID:
        return True
    if user.id != guild.owner_id:
        return False
    try:
        await asyncio.wait_for(guild.fetch_member(OWNER_ID), GROUP_CHECK_SECONDS)
    except (discord.HTTPException, *GROUP_ERRORS):
        return False
    return True


def drop_group_histories(is_gone) -> None:
    for key in [key for key in list(group_histories) if is_gone(key[0])]:
        group_histories.pop(key, None)


async def set_group(group: str, on: bool) -> bool:
    async with groups_lock:
        changed = await asyncio.to_thread(switch_group, group, on)
        has_changed_here = (group in groups_with_memory) != on
        if on:
            groups_with_memory.add(group)
    if not on and (changed or has_changed_here):
        shut(lambda known: known == group)
    guild_id = server_of(group)
    if on or not any(map(is_in_server(guild_id), groups_with_memory)):
        seconds_without_an_answer(guild_id, has_answer=True)
    drop_group_histories(lambda known: known == group)
    return changed


async def switch_group_memory(guild, channel_id: int, user, on: bool | None) -> tuple[str, bool]:
    if guild is None or client.get_guild(guild.id) is None or not await may_switch(guild, user):
        return GROUP_MEMORY_NOT_YOURS, False
    if on is None:
        return GROUPS_HELP, False
    try:
        changed = await set_group(group_of(guild.id, channel_id), on)
    except GROUP_ERRORS as error:
        log.warning("couldn't switch group memory: %s", error)
        return GROUP_MEMORY_FAILED, False
    return switched_line(on, changed), changed


def group_title(group: str) -> str:
    guild_id, channel_id = map(int, group.partition(":")[2].split("."))
    guild = client.get_guild(guild_id)
    channel = guild and guild.get_channel_or_thread(channel_id)
    return f"{guild.name if guild else 'a server I left'} / {channel.name if channel else 'a channel I cannot see'}"


async def manage_groups(on: bool | None, group: str) -> str:
    try:
        known = await asyncio.to_thread(groups_on)
        if on is False and f"{CLIENT_NAME}:{group}" in known:
            return switched_line(False, await set_group(f"{CLIENT_NAME}:{group}", False))
    except GROUP_ERRORS as error:
        log.warning("couldn't manage group memory: %s", error)
        return GROUP_MEMORY_FAILED
    if not known:
        return NO_GROUPS_ON
    lines = [f"{group_title(name)}: {name.partition(':')[2]}" for name in known]
    return "\n".join([GROUPS_ON_HEADING, *lines, GROUPS_IN_PRIVATE_HELP])


async def forget_groups(is_gone) -> None:
    while True:
        try:
            for group in filter(is_gone, await asyncio.to_thread(groups_on)):
                await set_group(group, False)
            return
        except GROUP_ERRORS as error:
            log.warning("couldn't delete what was kept about people in a left group yet: %s", error)
            await asyncio.sleep(CARD_RETRY_SECONDS)


async def is_deleted(guild, channel_id: int) -> bool:
    if guild.get_channel_or_thread(channel_id) is not None:
        return False
    try:
        await client.fetch_channel(channel_id)
    except discord.HTTPException as error:
        if error.code == UNKNOWN_CHANNEL:
            return True
        raise
    return False


async def check_groups() -> None:
    if not client.is_ready():
        return
    async with groups_lock:
        on = await asyncio.to_thread(groups_on)
        gone = groups_with_memory - set(on)
        groups_with_memory.update(on)
    if gone:
        shut(lambda known: known in gone)
    for group in on:
        guild_id, channel_id = map(int, group.partition(":")[2].split("."))
        guild = client.get_guild(guild_id)
        try:
            if guild is None or (await owner_is_here(guild) and await is_deleted(guild, channel_id)):
                close_groups(lambda known, gone=group: known == gone)
        except (discord.HTTPException, *GROUP_ERRORS) as error:
            log.warning("couldn't check a group with group memory: %s", error)
    await go_on_in_the_groups(on)


async def follow_groups() -> None:
    while True:
        try:
            await check_groups()
            await asyncio.sleep(OWNER_CHECK_SECONDS)
        except GROUP_ERRORS as error:
            log.warning("couldn't ask where group memory is on: %s", error)
            await asyncio.sleep(CARD_RETRY_SECONDS)


def answer_card(card_id: str, answer: str) -> tuple[str, dict | None]:
    return arty_bot.answer_card(brain_call, VIA, card_id, answer)


def as_written(words: str) -> str:
    return re.sub("`(?=`)", "`\u200b", with_unseen_shown(words))


def without_markup(words: str) -> str:
    return f"{FENCE}\n{words}\n{FENCE}" if MARKUP_SIGNS.search(words) else words


def is_too_long_to_show(card: dict) -> bool:
    words = as_written(str(card.get("text", "")))
    return len(words) > CARD_TEXT_CHARS or words.count("\n") >= CARD_LINES or LONG_GAP.search(words) is not None


def shortened(words: str, room: int) -> str:
    lines = LONG_GAP.sub(f"\n{CARD_CUT_MARK}\n", words).split("\n")
    kept = "\n".join(lines[:CARD_LINES])
    if len(lines) <= CARD_LINES and len(kept) <= room:
        return kept
    return kept[:room - len(CARD_CUT_MARK)] + CARD_CUT_MARK


def shown_words(card: dict) -> str:
    if not is_too_long_to_show(card):
        return without_markup(as_written(str(card.get("text", ""))))
    words, room = as_written(str(card.get("short") or card["text"])), CARD_TEXT_CHARS - len(CARD_OPEN_THE_APP) - len("\n\n")
    return f"{without_markup(shortened(words, room))}\n\n{CARD_OPEN_THE_APP}"


def card_text(card: dict) -> str:
    return arty_bot.card_text(card, shown_words(card), closed="**{line}**")


def card_view(card_id: str, buttons=CARD_BUTTONS):
    view = discord.ui.View(timeout=None)
    for label, answer in buttons:
        style = discord.ButtonStyle.success if answer == "allow" else discord.ButtonStyle.secondary
        view.add_item(discord.ui.Button(label=label, style=style, custom_id=f"c:{card_id}:{answer}"))
    return view


def load_sent_cards() -> dict:
    saved = saved_json(CARDS_FILE)
    if not isinstance(saved, dict) or not isinstance(saved.get("sent"), dict) or not isinstance(saved.get("last"), int):
        return {"last": 0, "sent": {}}
    return {**saved, "sent": {card_id: place for card_id, place in saved["sent"].items() if is_a_sent_card(card_id, place)}}


def is_a_sent_card(card_id: str, place) -> bool:
    is_whole = is_a_place(place)
    if not is_whole:
        log.warning("the entry of card %.40s in %s is damaged, so it is dropped", card_id, CARDS_FILE.name)
    return is_whole


def save_sent_cards(state: dict) -> None:
    write_json(CARDS_FILE, state)


async def close_card_message(channel_id: int, message_id: int, card: dict) -> None:
    channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
    message = await channel.fetch_message(message_id)
    await message.edit(content=card_text(card), view=None)


async def show_card(card: dict, sent: dict, owner) -> None:
    card_id = card.get("id")
    if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
        return
    if card.get("state") == PENDING and card.get("kind") == TASK_CARD_KIND and card_id not in sent:
        buttons = CARD_BUTTONS_WHEN_CUT if is_too_long_to_show(card) else CARD_BUTTONS
        message = await owner.send(card_text(card), view=card_view(card_id, buttons))
        sent[card_id] = [message.channel.id, message.id]
    elif card.get("state") != PENDING and card_id in sent:
        await close_card_message(*sent[card_id], card)
        del sent[card_id]


async def tell_about_a_missing_card(card: dict, owner) -> None:
    try:
        await owner.send(CARD_GIVEN_UP.format(task=card.get("task_id")))
    except discord.HTTPException as error:
        log.warning("couldn't say that an Allow card is missing: %s", error)


async def follow_cards_once(state: dict) -> None:
    cards, last = await asyncio.to_thread(new_cards, brain_call, state["last"])
    owner = await client.fetch_user(OWNER_ID)
    for card in cards:
        try:
            await show_card(card, state["sent"], owner)
        except discord.HTTPException as error:
            log.warning("couldn't send or update an Allow card: %s", error)
            if state["sent"].pop(card["id"], None) is None:
                await tell_about_a_missing_card(card, owner)
        save_sent_cards(state)
    state["last"] = last
    save_sent_cards(state)


async def follow_cards() -> None:
    state = load_sent_cards()
    while True:
        write_notes_again()
        try:
            await follow_cards_once(state)
        except (*GROUP_ERRORS, discord.HTTPException) as error:
            log.warning("following Allow cards failed: %s", error)
            await asyncio.sleep(CARD_RETRY_SECONDS)


async def handle_card_button(interaction) -> bool:
    custom_id = (interaction.data or {}).get("custom_id") if isinstance(interaction.data, dict) else None
    pressed = CARD_BUTTON.fullmatch(custom_id) if isinstance(custom_id, str) else None
    if pressed is None:
        return False
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message(NOT_YOURS, ephemeral=True)
        return True
    await interaction.response.defer()
    result, card = await asyncio.to_thread(answer_card, pressed.group(1), pressed.group(2))
    if card is not None and card.get("state") != PENDING:
        await interaction.edit_original_response(content=card_text(card), view=None)
    await interaction.followup.send(result[:DISCORD_LIMIT], ephemeral=True)
    return True


intents = discord.Intents.default()
intents.message_content = True
intents.members = os.environ.get("DISCORD_MEMBERS_INTENT", "").strip().lower() == "on"
client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())
tree = app_commands.CommandTree(client)


@tree.command(name="arty", description="Ask Arty")
@app_commands.describe(prompt="What you want Arty to do", private="Only you can see the reply")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def arty(interaction: discord.Interaction, prompt: str, private: bool = False):
    closings_before = len(closings)
    is_owner = interaction.user.id == OWNER_ID
    group = group_asked_in(interaction.guild, interaction.channel_id, is_with_the_bot_alone(interaction))
    has_memory = bool(group) and has_group_memory(interaction.guild, interaction.channel_id)
    if has_memory:
        note_the_owner(interaction.guild, interaction.user)
    if not is_owner and not (has_memory and await owner_is_here(interaction.guild)):
        await interaction.response.send_message(NOT_YOURS, ephemeral=True)
        return
    if has_no_place_left(group, interaction.user):
        await interaction.response.send_message(TOO_MANY_WAITING, ephemeral=True)
        return
    with place_for(group, interaction.user):
        await interaction.response.defer(ephemeral=private, thinking=True)
        if group:
            return await answer_the_command_in_group(interaction, group, closings_before, prompt, private)
    channel_key = f"channel-{interaction.channel_id}"
    reply = await answer(channel_key, prompt, is_vouched_for=True, number=interaction.id)
    await send_unless_stopped(channel_key, send_to_the_command(interaction, *await reply_parts(reply), private))


async def answer_the_command_in_group(interaction, group: str, closings_before: int, prompt: str, private: bool, own_words: bool = True) -> None:
    is_owner = interaction.user.id == OWNER_ID
    reply = await answer_while_open(group, closings_before, interaction.user, prompt, own_words, private)
    if reply is None and not is_owner:
        return await until_sent(interaction.followup.send, NOT_YOURS, [], ephemeral=private)
    left = [] if reply is None else chunks(reply)
    has_begun = await send_what_is_left(interaction, group, left, private)
    if is_owner and (reply is None or left) and (number := closing_of(group, closings_before)) is not None:
        tell_the_owner_it_is_not_answered(number)
        if not has_begun:
            await take_back(interaction)


async def send_what_is_left(interaction, group: str, left: list[str], private: bool) -> bool:
    count = len(left)

    async def send() -> None:
        while left:
            await until_sent(interaction.followup.send, left[0], [], ephemeral=private)
            left.pop(0)

    await send_unless_stopped(group, send())
    return len(left) < count


async def take_back(interaction) -> None:
    try:
        await interaction.delete_original_response()
    except (*LINE_ERRORS, discord.HTTPException) as error:
        log.warning("couldn't take back a command in a closed group: %s", error)


async def send_to_the_command(interaction, parts: list[str], files: list, private: bool) -> None:
    channel_key = f"channel-{interaction.channel_id}"
    would_fill_the_older_message = len(parts) == 1 and last_shown.get(channel_key) == (interaction.id, NOT_SHOWN_YET)
    if would_fill_the_older_message:
        await until_sent(interaction.followup.send, ANSWER_BELOW, [], ephemeral=private)
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        sent = await until_sent(interaction.followup.send, part, files if last else [], ephemeral=private)
    note_shown(channel_key, interaction.id, sent)


@tree.command(name="groupmemory", description="Remember what each person here says about themselves (server owner only)")
@app_commands.describe(on="True to switch it on in this channel, False to switch it off and delete what was kept",
                       group="In a direct message to Arty: the group to switch off, as listed")
@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=False)
async def groupmemory(interaction: discord.Interaction, on: bool | None = None, group: str = ""):
    if interaction.guild is None and interaction.user.id == OWNER_ID:
        await interaction.response.defer(ephemeral=True, thinking=True)
        for part in chunks(await manage_groups(on, group.strip())):
            await interaction.followup.send(part, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    line, changed = await switch_group_memory(interaction.guild, interaction.channel_id, interaction.user, on)
    await interaction.followup.send(SWITCHED if changed else line, ephemeral=True)
    if changed:
        await interaction.followup.send(line, ephemeral=False)


@tree.context_menu(name="Ask Arty")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def ask_about_message(interaction: discord.Interaction, message: discord.Message):
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message(NOT_YOURS, ephemeral=True)
        return
    closings_before = len(closings)
    group = group_asked_in(interaction.guild, interaction.channel_id, is_with_the_bot_alone(interaction))
    await interaction.response.defer(ephemeral=True, thinking=True)
    prompt = (f'A Discord message from {message.author.display_name}:\n"{message.content[:3000]}"\n\n'
              "Explain it or draft a reply to it, whichever is more useful.")
    if group:
        return await answer_the_command_in_group(interaction, group, closings_before, prompt, private=True, own_words=False)
    reply = await answer(f"menu-{interaction.channel_id}", prompt, passes_on=True)
    for part in chunks(reply):
        await until_sent(interaction.followup.send, part, [], ephemeral=True)


unanswered: list[list] = []


def is_a_place(place) -> bool:
    return isinstance(place, list) and [type(number) for number in place] == [int, int]


def is_its_group(group, channel_id: int) -> bool:
    return group == NO_GROUP or (isinstance(group, str) and re.fullmatch(rf"{CLIENT_NAME}:\d+\.{channel_id}", group) is not None)


def is_a_question(noted) -> bool:
    if not isinstance(noted, list) or len(noted) != 4 or not is_a_place(noted[:2]):
        return False
    return is_its_group(noted[2], noted[0]) and type(noted[3]) is bool


def saved_questions() -> list[list]:
    questions = saved_json(UNANSWERED_FILE)
    if questions is None:
        return []
    if not isinstance(questions, list) or not all(map(is_a_question, questions)):
        log.warning("%s is damaged, so it is dropped", UNANSWERED_FILE.name)
        return []
    return questions


def cut_off_questions() -> list[list]:
    return [question for question in saved_questions() if question not in unanswered]


def keep_questions(questions: list[list]) -> None:
    write_json(UNANSWERED_FILE, questions)


def note_unanswered(message, is_waiting: bool, group: str = NO_GROUP, had_memory: bool = False) -> None:
    if not is_waiting:
        return forget_question(message.channel.id, message.id)
    if [message.channel.id, message.id] not in [question[:2] for question in unanswered]:
        cut_off = cut_off_questions()
        unanswered.append([message.channel.id, message.id, group, had_memory])
        keep_questions([*cut_off, *unanswered])


def forget_question(channel_id: int, message_id: int) -> None:
    left = [question for question in unanswered if question[:2] != [channel_id, message_id]]
    if left != unanswered:
        cut_off = cut_off_questions()
        unanswered[:] = left
        keep_questions([*cut_off, *unanswered])


def take_unanswered() -> list[list]:
    owed_places = [[answered["channel"], answered["message"]] for answered in cut_off_answers]
    cut_off = [question for question in cut_off_questions() if question[:2] not in owed_places]
    in_groups = [line_to_send({"channel": channel_id, "message": message_id, "is_begun": False}, RESTARTED, group, had_memory)
                 for channel_id, message_id, group, had_memory in cut_off if group]
    if in_groups:
        cut_off_answers.extend(in_groups)
        save_owed()
    forget_note(UNANSWERED_FILE)
    if unanswered:
        keep_questions(unanswered)
    return [question for question in cut_off if not question[2]]


async def tell_about_the_restart(questions: list[list]) -> None:
    for channel_id, message_id, *_ in questions:
        try:
            channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
            question = discord.MessageReference(message_id=message_id, channel_id=channel_id, fail_if_not_exists=False)
            await until_sent(channel.send, RESTARTED, [], reference=question)
        except (*LINE_ERRORS, discord.HTTPException) as error:
            log.warning("couldn't say that a message went unanswered: %s", error)


@client.event
async def on_message(message: discord.Message):
    closings_before = len(closings)
    is_owner = message.author.id == OWNER_ID
    is_dm = isinstance(message.channel, discord.DMChannel)
    if message.author.bot or message.webhook_id or (is_dm and not is_owner):
        return
    group = group_asked_in(message.guild, message.channel.id, is_dm)
    has_memory = bool(group) and has_group_memory(message.guild, message.channel.id)
    if has_memory:
        note_the_owner(message.guild, message.author)
    if not is_dm and client.user not in message.mentions:
        return
    prompt = re.sub(rf"<@!?{client.user.id}>", "", message.content).strip()
    attachments = [] if group else message.attachments
    if not prompt and not attachments:
        return
    if not is_owner and not (has_memory and await owner_is_here(message.guild)):
        return
    if has_no_place_left(group, message.author):
        return await tell_once_that_too_many_wait(message, group)
    if is_owner:
        note_unanswered(message, is_waiting=True, group=group, had_memory=has_memory)
    is_shut_down = False
    try:
        with place_for(group, message.author):
            await reply_to_message(message, prompt, attachments, group, closings_before)
    except asyncio.CancelledError:
        is_shut_down = True
        raise
    finally:
        if is_owner and not is_shut_down:
            note_unanswered(message, is_waiting=False)


async def reply_to_message(message, prompt: str, attachments: list, group: str, closings_before: int) -> None:
    channel_key = key_of(group, message.channel.id)
    async with message.channel.typing():
        if group:
            reply = await answer_while_open(group, closings_before, message.author, prompt, is_vouched_for(message),
                                            kinds=tuple(attached.content_type or "" for attached in message.attachments))
        else:
            reply = await answer_with_files(channel_key, prompt, attachments, passes_on=passes_on_words(message), is_vouched_for=is_vouched_for(message),
                                            answers_another=answers_another(message, histories[channel_key]), number=message.id)
    if reply is None:
        return
    if not await send_unless_stopped(channel_key, deliver(message, reply, group, closings_before)):
        for answered in [answered for answered in owed if answered["message"] == message.id]:
            change_owed(answered, parts=[])


owed: list[dict] = []
cut_off_answers: list[dict] = []
going_on: set = set()


async def deliver(message, reply: str, group: str, closings_before: int) -> None:
    parts, files = (chunks(reply), []) if group else await reply_parts(reply)
    answered = {"channel": message.channel.id, "message": message.id, "parts": parts, "files_from": reply if files else None,
                "is_begun": False, "is_note": False, "group": group, "had_memory": group in groups_with_memory,
                "from_owner": message.author.id == OWNER_ID, "closings": closings_before, "finished": time.time()}
    if not parts:
        return
    owed.append(answered)
    save_owed()
    await send_the_rest(answered, files, message)


def line_to_send(place: dict, line: str, group: str = NO_GROUP, had_memory: bool = False) -> dict:
    return {**place, "parts": [line], "files_from": None, "is_note": True, "group": group, "had_memory": had_memory, "from_owner": True,
            "closings": len(closings), "finished": time.time()}


def tell_the_owner_it_is_not_answered(number: int) -> None:
    if number in told_closings:
        return
    told_closings.add(number)
    owed.append(line_to_send({"channel": OWNER_ID, "message": 0, "is_begun": True}, NOT_ANSWERED_THERE))
    save_owed()
    go_on_later(owed[-1])


def change_owed(answered: dict, **changes) -> bool:
    if answered not in owed:
        return False
    answered.update(changes)
    if not answered["parts"]:
        forget_question(answered["channel"], answered["message"])
        owed.remove(answered)
    save_owed(is_shorter=True)
    return True


def save_owed(is_shorter: bool = False) -> None:
    write_json(OWED_FILE, [*cut_off_answers, *owed], is_shorter)


def may_pass(error: Exception) -> bool:
    status = getattr(error, "status", 0)
    return not isinstance(error, discord.HTTPException) or status == TOO_MANY_REQUESTS or status >= FIRST_SERVER_ERROR


async def question_of(answered: dict):
    if answered["channel"] == OWNER_ID:
        owner = await client.fetch_user(OWNER_ID)
        return (await owner.create_dm()).get_partial_message(answered["message"])
    channel = client.get_channel(answered["channel"]) or await client.fetch_channel(answered["channel"])
    return channel.get_partial_message(answered["message"])


async def send_first_part(message, answered: dict, files: list):
    part, files = answered["parts"][0], files if len(answered["parts"]) == 1 else []
    if answered["is_begun"]:
        return await until_sent(message.channel.send, part, files)
    return await send_reply(message, part, files)


def seconds_since(answered: dict) -> float:
    return max(0, time.time() - answered["finished"])


async def send_the_rest(answered: dict, files: list, message=None) -> None:
    began, pause = time.monotonic() - seconds_since(answered), FIRST_PAUSE_SECONDS
    while answered["parts"]:
        if (number := closing_of(answered["group"], answered["closings"])) is not None:
            change_owed(answered, parts=[])
            if answered["from_owner"]:
                tell_the_owner_it_is_not_answered(number)
            return
        write_notes_again()
        seconds_left = began + ANSWER_WAIT_SECONDS - time.monotonic()
        try:
            message = message or await question_of(answered)
            sent = await asyncio.wait_for(send_first_part(message, answered, files), max(seconds_left, LAST_TRY_SECONDS))
        except (*LINE_ERRORS, discord.HTTPException) as error:
            if not may_pass(error):
                change_owed(answered, parts=[])
                raise
            seconds_left = began + ANSWER_WAIT_SECONDS - time.monotonic()
            if seconds_left <= 0 and not answered["is_note"]:
                log.warning("gave up on sending an answer: %s", error)
                change_owed(answered, parts=[ANSWER_GIVEN_UP], files_from=None, is_begun=False, is_note=True)
                return go_on_later(answered)
            log.warning("an answer waits after a failure: %s", error)
            await asyncio.sleep(pause if answered["is_note"] else min(pause, seconds_left))
            pause = min(pause * 2, LONGEST_PAUSE_SECONDS)
            rewind(files)
        else:
            change_owed(answered, parts=answered["parts"][1:], is_begun=True)
            if not answered["parts"] and not answered["is_note"]:
                note_shown(key_of(answered["group"], answered["channel"]), answered["message"], sent)
            began, pause = time.monotonic(), FIRST_PAUSE_SECONDS


def go_on_later(answered: dict) -> None:
    task = asyncio.ensure_future(go_on_with(answered))
    going_on.add(task)
    task.add_done_callback(going_on.discard)


async def go_on_with(answered: dict) -> None:
    try:
        if answered["is_note"]:
            return await send_the_rest(answered, [])
        files = (await reply_parts(answered["files_from"]))[1] if answered["files_from"] else []
        if not await send_unless_stopped(key_of(answered["group"], answered["channel"]), send_the_rest(answered, files)):
            change_owed(answered, parts=[])
    except discord.HTTPException as error:
        log.warning("Discord refused an answer: %s", error)


def is_owed(answered) -> bool:
    if not isinstance(answered, dict) or not is_a_place([answered.get("channel"), answered.get("message")]):
        return False
    parts, files_from = answered.get("parts"), answered.get("files_from")
    has_words_left = isinstance(parts, list) and bool(parts) and all(isinstance(part, str) for part in parts)
    if type(answered.get("finished")) is not float or not is_its_group(answered.get("group"), answered["channel"]):
        return False
    are_flags = all(type(answered.get(flag)) is bool for flag in ("is_begun", "is_note", "had_memory", "from_owner"))
    return has_words_left and are_flags and (files_from is None or isinstance(files_from, str))


def told_if_lost(answered: dict) -> dict:
    if answered["is_note"] or seconds_since(answered) < ANSWER_WAIT_SECONDS:
        return answered
    return {**answered, "parts": [ANSWER_LOST], "files_from": None, "is_begun": False, "is_note": True}


def saved_answers() -> list[dict]:
    saved = saved_json(OWED_FILE)
    if saved is None:
        return []
    answers = list(filter(is_owed, saved)) if isinstance(saved, list) else []
    if answers != saved:
        log.warning("%s is damaged, so what can't be read of it is dropped", OWED_FILE.name)
    return [{**answered, "closings": len(closings)} for answered in answers]


def go_on_with_the_last_run(answered: dict) -> None:
    cut_off_answers.remove(answered)
    owed.append(told_if_lost(answered))
    go_on_later(owed[-1])


async def is_known_to_be_open_or_closed(answered: dict, on: list[str]) -> bool:
    group, guild = answered["group"], client.get_guild(server_of(answered["group"]))
    if guild is None or (answered["had_memory"] and group not in on):
        shut(lambda known: known == group)
    if closing_of(group, answered["closings"]) is not None:
        return True
    return await owner_is_here(guild) or closing_of(group, answered["closings"]) is not None


async def go_on_in_the_groups(on: list[str]) -> None:
    for answered in list(cut_off_answers):
        if await is_known_to_be_open_or_closed(answered, on):
            go_on_with_the_last_run(answered)


async def go_on_after_the_restart() -> None:
    questions = take_unanswered()
    for answered in [answered for answered in cut_off_answers if not answered["group"]]:
        go_on_with_the_last_run(answered)
    await tell_about_the_restart(questions)


async def update_avatar():
    """Upload the avatar only when the file changes; Discord rate-limits avatar edits."""
    if not AVATAR_FILE.exists():
        return
    image = AVATAR_FILE.read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    if (AVATAR_STAMP in unwritten or AVATAR_STAMP.exists()) and text_of(AVATAR_STAMP).strip() == digest:
        return
    try:
        await client.user.edit(avatar=image)
        keep_note(AVATAR_STAMP, digest)
        log.info("avatar updated from %s", AVATAR_FILE)
    except discord.HTTPException as error:
        log.error("avatar update failed: %s", error)


following_cards: list = []


@client.event
async def on_interaction(interaction: discord.Interaction):
    if interaction.type == discord.InteractionType.component:
        await handle_card_button(interaction)


@client.event
async def on_guild_remove(guild: discord.Guild):
    close_groups(is_in_server(guild.id))


@client.event
async def on_raw_member_remove(payload):
    if payload.user.id == OWNER_ID:
        close_groups(is_in_server(payload.guild_id))


@client.event
async def on_guild_channel_delete(channel):
    close_groups(lambda group: group == group_of(channel.guild.id, channel.id))


@client.event
async def on_raw_thread_delete(payload):
    close_groups(lambda group: group == group_of(payload.guild_id, payload.thread_id))


@client.event
async def on_ready():
    synced = await tree.sync()
    log.info("logged in as %s; %d commands synced; owner %s", client.user, len(synced), OWNER_ID)
    await update_avatar()
    if not following_cards:
        following_cards.append(asyncio.create_task(follow_cards()))
        following_cards.append(asyncio.create_task(follow_groups()))
        await go_on_after_the_restart()


def main() -> None:
    remove_unfinished_notes()
    cut_off_answers[:] = saved_answers()
    save_owed()
    try:
        client.run(TOKEN, log_handler=None)
    except discord.LoginFailure:
        print(TOKEN_REFUSED)
    except discord.PrivilegedIntentsRequired:
        print(INTENTS_REFUSED)


if __name__ == "__main__":
    main()
