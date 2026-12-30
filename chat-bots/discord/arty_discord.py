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
import hashlib
import http.client
import io
import json
import logging
import os
import re
import sys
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
from arty_bot import (BRAIN_TIMEOUT_SECONDS, CARD_BUTTON, CARD_BUTTONS, CARD_BUTTONS_WHEN_CUT, CARD_CUT_MARK, CARD_ID, CARD_OPEN_THE_APP,  # noqa: E402
                      DOWNLOAD_LINK, FENCE, FENCE_LINE, GROUPS_PATH, NETWORK_ERRORS, OTHER_PERSON_NOTE, PENDING, SHARED_PLACE_NOTE, TASK_CARD_KIND,
                      as_asked, as_history, load_config, new_cards, save_json, trimmed, trouble_line, with_unseen_shown)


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
CARD_RETRY_SECONDS = 5
CARD_TEXT_CHARS = 1800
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
FILE_FAILED = "I couldn't get that file from Discord to my brain, so this isn't answered. Send it again in a moment."
FILE_TOO_BIG = "I can only take files up to 20 MB from Discord. Send it through the Arty app instead."
MOST_ATTACHED_BYTES = 20 * 1024 * 1024
STOPPED_TOO_LATE = "That answer is nearly finished, so I can't stop it any more."
STOP_FAILED = "I couldn't reach my brain to stop it. Send stop again in a moment."
STOPPED = "Stopped."
STOP_WORD = re.compile(r"/?stop[.!]*", re.IGNORECASE)
OWNER_CHECK_SECONDS = 300
OWNER_UNKNOWN_SECONDS = 7 * 24 * 3600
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
BAD_REQUEST = 400

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("arty-discord")
histories: dict[str, list] = defaultdict(list)
running_turns: dict[str, list[str]] = defaultdict(list)
unheard: dict[str, str] = {}
group_histories: dict[tuple[str, int], list] = defaultdict(list)
groups_with_memory: set[str] = set()
groups_lock = asyncio.Lock()
owner_seen: dict[int, float] = {}


def ask_brain(messages: list[dict], channel_key: str) -> str:
    turn_id = uuid.uuid4().hex
    running_turns[channel_key].append(turn_id)
    try:
        return arty_bot.ask_brain(BRAIN_URL, API_KEY, CLIENT_NAME, messages, channel_key, turn_id)
    finally:
        running_turns[channel_key].remove(turn_id)


def stop_turns(channel_key: str) -> str:
    stopped = []
    for turn_id in list(running_turns[channel_key]):
        try:
            status, body = brain_call("POST", f"/v1/chat/turns/{turn_id}/stop", {"chat_id": f"{CLIENT_NAME}-{channel_key}"})
        except GROUP_ERRORS as error:
            log.warning("couldn't stop an answer: %s", error)
            return STOP_FAILED
        if status != 200:
            log.warning("the brain answered %s when stopping an answer", status)
            return STOP_FAILED
        stopped.append(bool(body.get("stopped")))
    return STOPPED if any(stopped) else STOPPED_TOO_LATE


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


def system_note(shared: bool = False, passes_on: bool = False) -> str:
    return "\n\n".join([DISCORD_NOTE, *([SHARED_PLACE_NOTE] if shared else []), *([OTHER_PERSON_NOTE] if passes_on else [])])


async def file_part(attached) -> dict:
    mime = attached.content_type or "application/octet-stream"
    file_id = await asyncio.to_thread(arty_bot.upload_to_brain, BRAIN_BASE, API_KEY, await attached.read(), attached.filename, mime)
    return {"type": "file", "file": {"file_id": file_id, "filename": attached.filename}}


async def answer_with_files(channel_key: str, prompt: str, attachments: list, **place) -> str:
    if any(attached.size > MOST_ATTACHED_BYTES for attached in attachments):
        return FILE_TOO_BIG
    try:
        files = [await file_part(attached) for attached in attachments]
    except (*GROUP_ERRORS, discord.HTTPException, KeyError) as error:
        log.error("couldn't pass a file on to Arty: %s", error)
        unheard.setdefault(channel_key, prompt)
        return FILE_FAILED
    return await answer(channel_key, prompt or arty_bot.NO_WORDS, files=files, **place)


async def answer(channel_key: str, prompt: str, shared: bool = False, passes_on: bool = False, is_vouched_for: bool = False,
                 answers_another: bool = False, files: list = ()) -> str:
    if running_turns[channel_key] and is_vouched_for and STOP_WORD.fullmatch(prompt):
        return await asyncio.to_thread(stop_turns, channel_key)
    history = histories[channel_key]
    content = [{"type": "text", "text": prompt}, *files] if files else prompt
    asked = as_asked(content, int(time.time()), is_vouched_for, answers_another or unheard.get(channel_key, prompt) != prompt)
    messages = [{"role": "system", "content": system_note(shared, passes_on)}, *history, asked]
    try:
        reply = await asyncio.to_thread(ask_brain, messages, channel_key)
    except (OSError, http.client.HTTPException, LookupError, ValueError) as error:
        log.error("brain request failed: %s", error)
        unheard.setdefault(channel_key, prompt)
        return trouble_line(error)
    unheard.pop(channel_key, None)
    answered = {"role": "assistant", "content": reply, "time": int(time.time())}
    histories[channel_key] = trimmed(histories[channel_key] + [as_history(asked, passes_on), answered])
    return reply


def fetch_made_files(reply: str) -> tuple[str, list[tuple[str, bytes]]]:
    files = []
    for link in DOWNLOAD_LINK.finditer(reply):
        name = urllib.parse.unquote(link.group(1) or "file")
        try:
            with urllib.request.urlopen(f"{BRAIN_BASE}{link.group(3)}", timeout=120) as response:
                data = response.read(DISCORD_FILE_BYTES + 1)
        except OSError as error:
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


async def send_reply(message, content: str, files: list) -> None:
    try:
        await until_sent(message.reply, content, files, mention_author=False)
    except discord.HTTPException as error:
        if error.status != BAD_REQUEST:
            raise
        log.warning("couldn't answer under the message, so it goes without it: %s", error)
        rewind(files)
        await until_sent(message.channel.send, content, files)


def open_fence(text: str) -> str:
    opening = ""
    for line in text.split("\n"):
        if FENCE_LINE.fullmatch(line):
            opening = "" if opening else line
    return opening


def chunks(text: str) -> list[str]:
    parts, room = [], DISCORD_LIMIT - len(f"\n{FENCE}")
    while len(text) > DISCORD_LIMIT:
        line_end = text.rfind("\n", 0, room)
        cut = line_end if line_end > room // 2 else room
        part, text = text[:cut], text[cut:].lstrip("\n")
        opening = open_fence(part)
        parts.append(f"{part}\n{FENCE}" if opening else part)
        text = f"{opening}\n{text}" if opening else text
    return parts + [text] if text else parts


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


def has_group_memory(guild, channel_id: int) -> bool:
    return guild is not None and client.get_guild(guild.id) is not None and group_of(guild.id, channel_id) in groups_with_memory


def groups_without_an_answer() -> dict[str, float]:
    try:
        saved = json.loads(GROUP_CHECKS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return {key: since for key, since in saved.items() if isinstance(since, (int, float))} if isinstance(saved, dict) else {}


def save_groups_without_an_answer(waiting: dict[str, float]) -> None:
    pending = GROUP_CHECKS_FILE.with_name(GROUP_CHECKS_FILE.name + ".tmp")
    try:
        pending.write_text(json.dumps(waiting))
        os.replace(pending, GROUP_CHECKS_FILE)
    except OSError as error:
        log.warning("couldn't keep how long the owner checks have gone unanswered: %s", error)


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
    gone = {group for group in groups_with_memory if is_gone(group)}
    groups_with_memory.difference_update(gone)
    drop_group_histories(is_gone)
    for guild_id in [guild_id for guild_id in owner_seen if is_gone(group_of(guild_id, ""))]:
        del owner_seen[guild_id]
    task = asyncio.ensure_future(forget_groups(is_gone))
    closing.add(task)
    task.add_done_callback(closing.discard)


async def answer_in_group(guild, channel_id: int, user, prompt: str, own_words: bool, private: bool = False) -> str | None:
    key = (group_of(guild.id, channel_id), user.id)
    history = group_histories[key]
    asked = {"role": "user", "content": prompt}
    messages = [{"role": "system", "content": DISCORD_NOTE}, *history, asked]
    try:
        answered = await asyncio.to_thread(ask_in_group, key[0], user.id, user.display_name, messages, own_words, private)
        reply = answered["reply"]
    except GroupMemoryIsOff:
        groups_with_memory.discard(key[0])
        drop_group_histories(lambda group: group == key[0])
        return None
    except (*GROUP_ERRORS, KeyError) as error:
        log.error("group request failed: %s", error)
        return GROUP_ANSWER_FAILED
    if not answered.get("keep_history"):
        group_histories.pop(key, None)
    elif group_histories.get(key) is history and not private:
        group_histories[key] = trimmed([*history, asked, {"role": "assistant", "content": reply}])
    return reply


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
        (groups_with_memory.add if on else groups_with_memory.discard)(group)
    guild_id = int(group.partition(":")[2].partition(".")[0])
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
        groups_with_memory.clear()
        groups_with_memory.update(on)
    for group in on:
        guild_id, channel_id = map(int, group.partition(":")[2].split("."))
        guild = client.get_guild(guild_id)
        try:
            if guild is None or (await owner_is_here(guild) and await is_deleted(guild, channel_id)):
                close_groups(lambda known, gone=group: known == gone)
        except (discord.HTTPException, *GROUP_ERRORS) as error:
            log.warning("couldn't check a group with group memory: %s", error)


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
    return len(as_written(str(card.get("text", "")))) > CARD_TEXT_CHARS


def shown_words(card: dict) -> str:
    if not is_too_long_to_show(card):
        return without_markup(as_written(str(card.get("text", ""))))
    words, room = as_written(str(card.get("short") or card["text"])), CARD_TEXT_CHARS - len(CARD_OPEN_THE_APP) - len("\n\n")
    kept = words if len(words) <= room else words[:room - len(CARD_CUT_MARK)] + CARD_CUT_MARK
    return f"{without_markup(kept)}\n\n{CARD_OPEN_THE_APP}"


def card_text(card: dict) -> str:
    return arty_bot.card_text(card, shown_words(card), closed="**{line}**")


def card_view(card_id: str, buttons=CARD_BUTTONS):
    view = discord.ui.View(timeout=None)
    for label, answer in buttons:
        style = discord.ButtonStyle.success if answer == "allow" else discord.ButtonStyle.secondary
        view.add_item(discord.ui.Button(label=label, style=style, custom_id=f"c:{card_id}:{answer}"))
    return view


def load_sent_cards() -> dict:
    return arty_bot.load_sent_cards(CARDS_FILE)


def save_sent_cards(state: dict) -> None:
    save_json(CARDS_FILE, state)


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
        channel_id, message_id = sent.pop(card_id)
        await close_card_message(channel_id, message_id, card)


async def follow_cards_once(state: dict) -> None:
    cards, last = await asyncio.to_thread(new_cards, brain_call, state["last"])
    owner = await client.fetch_user(OWNER_ID)
    for card in cards:
        try:
            await show_card(card, state["sent"], owner)
        except discord.HTTPException as error:
            log.warning("couldn't send or update an Allow card: %s", error)
    state["last"] = last
    save_sent_cards(state)


async def follow_cards() -> None:
    state = load_sent_cards()
    while True:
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
    is_owner = interaction.user.id == OWNER_ID
    in_group = not (is_owner and private) and has_group_memory(interaction.guild, interaction.channel_id)
    if in_group:
        note_the_owner(interaction.guild, interaction.user)
    if not is_owner and not (in_group and await owner_is_here(interaction.guild)):
        await interaction.response.send_message(NOT_YOURS, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=private, thinking=True)
    reply = None
    if in_group:
        reply = await answer_in_group(interaction.guild, interaction.channel_id, interaction.user, prompt, own_words=True, private=private)
    if reply is None:
        reply = await answer(f"channel-{interaction.channel_id}", prompt, shared=not private, is_vouched_for=True) if is_owner else NOT_YOURS
    parts, files = await reply_parts(reply)
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        await until_sent(interaction.followup.send, part, files if last else [], ephemeral=private)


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
    await interaction.response.defer(ephemeral=True, thinking=True)
    prompt = (f'A Discord message from {message.author.display_name}:\n"{message.content[:3000]}"\n\n'
              "Explain it or draft a reply to it, whichever is more useful.")
    reply = await answer(f"menu-{interaction.channel_id}", prompt, passes_on=True)
    for part in chunks(reply):
        await until_sent(interaction.followup.send, part, [], ephemeral=True)


unanswered: list[list[int]] = []


def note_unanswered(message, is_waiting: bool) -> None:
    (unanswered.append if is_waiting else unanswered.remove)([message.channel.id, message.id])
    try:
        save_json(UNANSWERED_FILE, unanswered)
    except OSError as error:
        log.warning("couldn't keep which messages are waiting for an answer: %s", error)


def take_unanswered() -> list[tuple[int, int]]:
    try:
        places = [(int(channel_id), int(message_id)) for channel_id, message_id in json.loads(UNANSWERED_FILE.read_text())]
    except (FileNotFoundError, ValueError, TypeError):
        return []
    UNANSWERED_FILE.unlink()
    return places


async def tell_about_the_restart(places: list[tuple[int, int]]) -> None:
    for channel_id, message_id in places:
        try:
            channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
            question = discord.MessageReference(message_id=message_id, channel_id=channel_id, fail_if_not_exists=False)
            await until_sent(channel.send, RESTARTED, [], reference=question)
        except (*LINE_ERRORS, discord.HTTPException) as error:
            log.warning("couldn't say that a message went unanswered: %s", error)


@client.event
async def on_message(message: discord.Message):
    is_owner = message.author.id == OWNER_ID
    is_dm = isinstance(message.channel, discord.DMChannel)
    if message.author.bot or message.webhook_id or (is_dm and not is_owner):
        return
    in_group = not is_dm and has_group_memory(message.guild, message.channel.id)
    if in_group:
        note_the_owner(message.guild, message.author)
    if not is_dm and client.user not in message.mentions:
        return
    prompt = re.sub(rf"<@!?{client.user.id}>", "", message.content).strip()
    attachments = [] if in_group else message.attachments
    if not prompt and not attachments:
        return
    if not is_owner and not (in_group and await owner_is_here(message.guild)):
        return
    if is_owner:
        note_unanswered(message, is_waiting=True)
    try:
        await reply_to_message(message, prompt, attachments, in_group, is_owner)
    finally:
        if is_owner:
            note_unanswered(message, is_waiting=False)


async def reply_to_message(message, prompt: str, attachments: list, in_group: bool, is_owner: bool) -> None:
    async with message.channel.typing():
        reply = None
        if in_group:
            reply = await answer_in_group(message.guild, message.channel.id, message.author, prompt, is_vouched_for(message))
        if reply is None and not is_owner:
            return
        if reply is None:
            channel_key, is_dm = f"channel-{message.channel.id}", isinstance(message.channel, discord.DMChannel)
            reply = await answer_with_files(channel_key, prompt, attachments, shared=not is_dm, passes_on=passes_on_words(message),
                                            is_vouched_for=is_vouched_for(message), answers_another=answers_another(message, histories[channel_key]))
    parts, files = await reply_parts(reply)
    await send_reply(message, parts[0], files if len(parts) == 1 else [])
    for index, part in enumerate(parts[1:], start=2):
        await until_sent(message.channel.send, part, files if index == len(parts) else [])


async def update_avatar():
    """Upload the avatar only when the file changes; Discord rate-limits avatar edits."""
    if not AVATAR_FILE.exists():
        return
    image = AVATAR_FILE.read_bytes()
    digest = hashlib.sha256(image).hexdigest()
    if AVATAR_STAMP.exists() and AVATAR_STAMP.read_text().strip() == digest:
        return
    try:
        await client.user.edit(avatar=image)
        AVATAR_STAMP.write_text(digest)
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
    cut_off = [] if following_cards else take_unanswered()
    synced = await tree.sync()
    log.info("logged in as %s; %d commands synced; owner %s", client.user, len(synced), OWNER_ID)
    await update_avatar()
    if not following_cards:
        following_cards.append(asyncio.create_task(follow_cards()))
        following_cards.append(asyncio.create_task(follow_groups()))
        await tell_about_the_restart(cut_off)


def main() -> None:
    try:
        client.run(TOKEN, log_handler=None)
    except discord.LoginFailure:
        print(TOKEN_REFUSED)
    except discord.PrivilegedIntentsRequired:
        print(INTENTS_REFUSED)


if __name__ == "__main__":
    main()
