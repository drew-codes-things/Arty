"""Arty on Discord, for its owner only.

- /arty works anywhere once the app is added to the owner's account (User Install): any server,
  group chat or DM, even ones the bot isn't in. A "private" option makes the reply visible only to him.
- Right-click a message > Apps > "Ask Arty" to have Arty reply to or explain it (private).
- DMs to the bot, and @mentions in servers where the bot itself was added.
Anyone else gets a short private refusal (slash command and menu) or is ignored (messages);
their text never reaches Arty. Each channel keeps a short rolling history so follow-ups,
including saying "yes" to an approval, work.

Runs as a PufferPanel server on the home server: settings (bot token, owner, Arty API key) come from
config.env in its folder, edited in PufferPanel's file manager, and discord.py lives in ./deps.
"""
import asyncio
import hashlib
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
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "deps"))


def load_config(path: Path):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_config(HERE / "config.env")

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
DOWNLOAD_LINK = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+?(/arty-files/[^)\s]+))\)")
DISCORD_FILE_BYTES = 10 * 1024 * 1024
DISCORD_FILES_PER_MESSAGE = 10
AVATAR_FILE = HERE / "avatar.png"
AVATAR_STAMP = HERE / ".avatar.sha256"
CARDS_FILE = HERE / "sent-cards.json"
CARD_ID = re.compile(r"[0-9a-f]{16}")
CARD_BUTTON = re.compile(rf"c:({CARD_ID.pattern}):(allow|deny)")
CARD_WAIT_SECONDS = 50
CARD_RETRY_SECONDS = 5
CARD_TEXT_CHARS = 1800
CARD_HEADING = "Arty wants your OK (task #{task}):"
TASK_CARD_KIND = "task"
PENDING = "pending"
VIA = "discord"
HISTORY_MESSAGES = 8  # sent with each message: 8 to 12 (see trimmed)
HISTORY_STEP_MESSAGES = 4
DISCORD_LIMIT = 2000
BRAIN_TIMEOUT_SECONDS = 900
NOT_YOURS = "Arty is a personal assistant and only works for its owner."
DISCORD_NOTE = (
    "You are replying on Discord. Keep replies short (under 1800 characters unless asked for more), "
    "use Discord markdown, and no tables."
)
SHARED_PLACE_NOTE = "This chat is shared: other people can read Arty's replies here."
OTHER_PERSON_NOTE = "This message passes on words written by someone other than the owner."
PASSED_ON_FIELD = "passed_on"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("arty-discord")
histories: dict[str, list] = defaultdict(list)


def as_history(asked: dict, passes_on: bool) -> dict:
    return {**asked, PASSED_ON_FIELD: True} if passes_on else asked


def trimmed(history: list) -> list:
    """Cuts the conversation back to HISTORY_MESSAGES in one go once it's grown by HISTORY_STEP_MESSAGES.
    Its start then stays put for a few messages, so the brain's cached prompt stays valid; dropping the
    oldest message every time would make the model re-read the whole conversation on every message."""
    return history[-HISTORY_MESSAGES:] if len(history) > HISTORY_MESSAGES + HISTORY_STEP_MESSAGES else history


def ask_brain(messages: list[dict], channel_key: str) -> str:
    body = json.dumps({"model": "Arty", "messages": messages, "client": CLIENT_NAME, "chat_id": f"{CLIENT_NAME}-{channel_key}"}).encode()
    request = urllib.request.Request(BRAIN_URL, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    with urllib.request.urlopen(request, timeout=BRAIN_TIMEOUT_SECONDS) as response:
        return json.loads(response.read())["choices"][0]["message"]["content"].strip() or "(no reply)"


FORWARD_REFERENCE = "forward"


def passes_on_words(message) -> bool:
    reference = getattr(message, "reference", None)
    is_forward = str(getattr(reference, "type", "")).rsplit(".", 1)[-1] == FORWARD_REFERENCE
    return bool(getattr(message, "message_snapshots", None)) or is_forward


def system_note(shared: bool = False, passes_on: bool = False) -> str:
    return "\n\n".join([DISCORD_NOTE, *([SHARED_PLACE_NOTE] if shared else []), *([OTHER_PERSON_NOTE] if passes_on else [])])


async def answer(channel_key: str, prompt: str, shared: bool = False, passes_on: bool = False) -> str:
    history = histories[channel_key]
    asked = {"role": "user", "content": prompt, "time": int(time.time())}
    messages = [{"role": "system", "content": system_note(shared, passes_on)}, *history, asked]
    try:
        reply = await asyncio.to_thread(ask_brain, messages, channel_key)
    except (OSError, KeyError, ValueError) as error:  # OSError covers URLError, timeouts and dropped connections
        log.error("brain request failed: %s", error)
        return f"I couldn't reach my brain just now ({error}). The AI server may be switched off."
    answered = {"role": "assistant", "content": reply, "time": int(time.time())}
    histories[channel_key] = trimmed(history + [as_history(asked, passes_on), answered])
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


def chunks(text: str) -> list[str]:
    """Split a reply into Discord-sized messages, preferring line breaks."""
    parts = []
    while len(text) > DISCORD_LIMIT:
        cut = text.rfind("\n", 0, DISCORD_LIMIT)
        cut = cut if cut > DISCORD_LIMIT // 2 else DISCORD_LIMIT
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + [text] if text else parts


def brain_call(method: str, path: str, body: dict | None = None, http_timeout: int = 30) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{BRAIN_BASE}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"})
    try:
        with urllib.request.urlopen(request, timeout=http_timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}


def answer_card(card_id: str, answer: str) -> tuple[str, dict | None]:
    try:
        status, body = brain_call("POST", f"/v1/allow-cards/{card_id}/{answer}", {"via": VIA})
    except (OSError, ValueError) as error:
        return f"Couldn't reach the AI server ({error}).", None
    card = body.get("card") if isinstance(body.get("card"), dict) else None
    message = body.get("message") if isinstance(body.get("message"), str) else ""
    if not message and isinstance(body.get("error"), dict):
        message = str(body["error"].get("message") or "")
    return message or (card or {}).get("line") or f"Error {status}", card


def card_text(card: dict) -> str:
    text = f"{CARD_HEADING.format(task=card.get('task_id'))}\n{str(card.get('text', ''))[:CARD_TEXT_CHARS]}"
    return text if card.get("state") == PENDING else f"{text}\n\n**{card.get('line', '')}**"


def card_view(card_id: str):
    view = discord.ui.View(timeout=None)
    for label, answer, style in (("Allow", "allow", discord.ButtonStyle.success), ("Deny", "deny", discord.ButtonStyle.secondary)):
        view.add_item(discord.ui.Button(label=label, style=style, custom_id=f"c:{card_id}:{answer}"))
    return view


def load_sent_cards() -> dict:
    try:
        saved = json.loads(CARDS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {"last": 0, "sent": {}}
    if not isinstance(saved, dict) or not isinstance(saved.get("sent"), dict) or not isinstance(saved.get("last"), int):
        return {"last": 0, "sent": {}}
    return saved


def save_sent_cards(state: dict) -> None:
    pending = CARDS_FILE.with_name(CARDS_FILE.name + ".tmp")
    pending.write_text(json.dumps(state))
    os.replace(pending, CARDS_FILE)


async def close_card_message(channel_id: int, message_id: int, card: dict) -> None:
    channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
    message = await channel.fetch_message(message_id)
    await message.edit(content=card_text(card), view=None)


async def show_card(card: dict, sent: dict, owner) -> None:
    card_id = card.get("id")
    if not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id):
        return
    if card.get("state") == PENDING and card.get("kind") == TASK_CARD_KIND and card_id not in sent:
        message = await owner.send(card_text(card), view=card_view(card_id))
        sent[card_id] = [message.channel.id, message.id]
    elif card.get("state") != PENDING and card_id in sent:
        channel_id, message_id = sent.pop(card_id)
        await close_card_message(channel_id, message_id, card)


async def follow_cards_once(state: dict) -> None:
    status, body = await asyncio.to_thread(brain_call, "GET", f"/v1/allow-cards?after={state['last']}&wait={CARD_WAIT_SECONDS}",
                                           None, CARD_WAIT_SECONDS + 30)
    if status != 200:
        raise RuntimeError(f"the brain answered {status} for Allow cards")
    owner = await client.fetch_user(OWNER_ID)
    for card in body.get("cards") or []:
        if not isinstance(card, dict):
            continue
        try:
            await show_card(card, state["sent"], owner)
        except discord.HTTPException as error:
            log.warning("couldn't send or update an Allow card: %s", error)
    state["last"] = max(state["last"], int(body.get("last") or 0))
    save_sent_cards(state)


async def follow_cards() -> None:
    state = load_sent_cards()
    while True:
        try:
            await follow_cards_once(state)
        except (OSError, ValueError, RuntimeError, discord.HTTPException) as error:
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
client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())
tree = app_commands.CommandTree(client)


@tree.command(name="arty", description="Ask Arty")
@app_commands.describe(prompt="What you want Arty to do", private="Only you can see the reply")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
async def arty(interaction: discord.Interaction, prompt: str, private: bool = False):
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message(NOT_YOURS, ephemeral=True)
        return
    await interaction.response.defer(ephemeral=private, thinking=True)
    reply = await answer(f"channel-{interaction.channel_id}", prompt, shared=not private)
    parts, files = await reply_parts(reply)
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        await interaction.followup.send(part, ephemeral=private, **({"files": files} if last and files else {}))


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
        await interaction.followup.send(part, ephemeral=True)


@client.event
async def on_message(message: discord.Message):
    if message.author.bot or message.author.id != OWNER_ID:
        return
    is_dm = isinstance(message.channel, discord.DMChannel)
    if not is_dm and client.user not in message.mentions:
        return
    prompt = re.sub(rf"<@!?{client.user.id}>", "", message.content).strip()
    if not prompt:
        return
    async with message.channel.typing():
        reply = await answer(f"channel-{message.channel.id}", prompt, shared=not is_dm, passes_on=passes_on_words(message))
    parts, files = await reply_parts(reply)
    await message.reply(parts[0], mention_author=False, **({"files": files} if len(parts) == 1 and files else {}))
    for index, part in enumerate(parts[1:], start=2):
        await message.channel.send(part, **({"files": files} if index == len(parts) and files else {}))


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
async def on_ready():
    synced = await tree.sync()
    log.info("logged in as %s; %d commands synced; owner %s", client.user, len(synced), OWNER_ID)
    await update_avatar()
    if not following_cards:
        following_cards.append(asyncio.create_task(follow_cards()))


if __name__ == "__main__":
    client.run(TOKEN, log_handler=None)
