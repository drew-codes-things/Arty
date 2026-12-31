[Arty](../../README.md) / Arty on Discord

<div align="center">

# Arty on Discord

**Ask Arty anything from Discord - with `/arty` in any server, group chat or DM, or by right-clicking a message - for its owner only.**

[![Python](https://img.shields.io/badge/python-3.13-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![discord.py](https://img.shields.io/badge/discord.py-2.7-5865F2?style=flat-square&logo=discord&logoColor=white)](https://discordpy.readthedocs.io/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

A Discord bot that passes your messages to Arty's brain and sends back its replies. Anyone else gets a short
private refusal or is ignored, and their text never reaches Arty, except in channels where group memory is
on. It talks to the brain over the home network, so it only answers while the brain is on. Notifications don't come here - they go to Updates in the phone and desktop
apps.

---

## Features

- **`/arty` anywhere** - once the app is added to your account (User Install), it works in any server, group chat
  or DM, even ones the bot isn't in. The `private` option makes the reply visible only to you.
- **Heard by others** - whatever is asked anywhere but in a direct message with the bot, by you too and also with `private` or
  **Ask Arty**, is answered without any tools and without your memory, past chats, calendar, mail, notes, files or home, whether
  group memory is on or not. A finished answer is posted only where it was asked and only while that channel stayed open; otherwise
  a direct message says so, without the answer.
- **Ask Arty** - right-click a message > Apps > **Ask Arty** to have Arty reply to it or explain it, privately.
  The other person's words are never learned as facts about you.
- **DMs and mentions** - message the bot directly, or @mention it in servers it's been added to.
  Pictures and files up to 20 MB in a direct message go to Arty too, but not those in a server.
- **Stop** - send `stop` in the same chat (or `/arty stop`, or an @mention with `stop`) while Arty is answering, still taking in your files or sending the answer.
- **Long waits** - when Discord takes no messages for a while, a finished answer waits for up to an hour and goes on at the missing part,
  also after a restart. The hour starts anew with every part that goes out, but after a restart it counts from when the answer was finished.
  After that hour one line says that it is missing. Until it is out, the rest of the answer is kept in
  `answers-to-send.json` beside the bot, which only the bot's own account can read. This doesn't cover `/arty` and **Ask Arty**.
- **Many questions at once** - in a group each other person has at most 3 questions waiting and the whole group 20; the next one is told so once.
  Your own messages, stop and the Allow buttons never wait for theirs.
- **Full disk** - cards, answers and messages go on. What can't be written is kept in memory, named once in the log and written later.
- **After a restart** - Arty says which of your messages it didn't finish, and runs none of them again by itself. Only the numbers of those
  messages, the channel they were asked in and if group memory was on there are kept, in `unanswered.json` beside the bot. A `/arty` command that was cut off isn't named.
- **Not read** - changes to a message you already sent, and forwarded messages.
- **Group memory** - off by default. `/groupmemory on:True` in a channel of a server the bot is in (from you, or from the
  server's owner while you are in it) lets everyone there use `/arty` and @mentions, and Arty remembers simple
  things about each person, only for that person and only in that channel. The bot says so once in the channel.
  Without being asked it keeps only what to call someone, how they like replies, and likes, dislikes and games made of
  words on its own list. A job, a town, studies, pets or a hobby is kept only when the person says "remember that I
  ...", and Arty then says what it kept. Health, religion, sexuality, politics, crime, money, addresses, phone numbers,
  passwords, other people and anything about a child are not kept, though the name of a place can still reveal
  something, and nothing at all about someone who says they are under 18 ([the exact
  rule](../../docs/API.md#memory-and-history)).
  What someone says with the `private` option is never kept.
  Anyone can ask "what do you know about me here", "forget what I said" or "don't remember me". You are one more
  person there.
  `/groupmemory on:False`, removing the bot, or deleting the channel or thread deletes it all.
  It works only while you are in the server: when you leave, the bot stops answering others there and deletes it all
  within 5 minutes or so, or at once with `DISCORD_MEMBERS_INTENT=on` (below).
  Each of these closes the channel, also when it is opened again at once: answers that still wait for it are dropped. While it can't
  check that you are there it answers nobody else and deletes nothing. After 7 days without any answer it switches itself off; you writing in the
  channel starts those days again. They are kept in `group-checks.json` beside the bot.
  In a direct message, `/groupmemory` lists the channels where it is on, and `on:False` with `group` switches one off.
- **Follow-ups** - each channel keeps a short history, so follow-ups work, including saying "yes" to an approval. A yes you wrote before
  the last answer was shown gets a line that says so, and the question stays open. A short answer to `/arty` comes as a message of its own
  under the line "Here is my answer:", because Discord numbers the "thinking" message before the answer is there.
- **Allow cards** - each Allow card a background job raises arrives as a DM with Allow and Deny buttons. Answer it
  here or anywhere else and the DM changes to "Allowed by ...", "Denied by ...", "Withdrawn" or "Expired" and loses
  its buttons. Its words are shown exactly as they are, never as markup, and characters that nobody sees are written out, such as
  `[U+202E]`. A card of more than 20 lines
  or with a long gap is shortened, says so, and can only be denied here. Which cards
  were sent is kept in `sent-cards.json` beside the bot. A card that Discord doesn't take is named in a short message.

---

## Setup

1. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application with a
   bot, copy the bot token, turn on the **Message Content** intent, and allow User Install.
2. Make a PufferPanel server on your home server from Docker's `python:3.13-slim` image that runs `python -u arty_discord.py`.
   Install its one dependency into `./deps` in that folder: `pip install --target deps -r requirements.txt`.
3. In its folder, create `config.env` (PufferPanel > Files):

   ```
   DISCORD_BOT_TOKEN=...
   DISCORD_OWNER_ID=<your Discord user id>
   BRAIN_URL=http://192.0.2.13:8081/v1/chat/completions
   ARTY_API_KEY=...
   ```

   `BRAIN_URL` is optional (that's the default). `ARTY_API_KEY` is the brain's Arty API key. Put an `avatar.png` there
   to set the bot's picture. `DISCORD_MEMBERS_INTENT=on` is optional, for group memory: Discord then tells the bot at once
   when you leave a server. Turn on the **Server Members** intent in the portal first, or the bot can't connect.

4. Set `ARTY_DISCORD_ID` in `deploy.sh` to the server's id and run `./deploy.sh`, which copies `arty_discord.py` and the shared `arty_bot.py`
   there. Start the server, then add the app to your account from the portal's install link.

After a deploy, restart the server in PufferPanel to run the new code.

---

## Tested On

PufferPanel on the home server (a container, Debian 12 bookworm), in Docker's `python:3.13-slim` image with discord.py 2.7.1,
with the brain on the homelab.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.
