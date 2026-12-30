[Arty](../../README.md) / Arty on Telegram

<div align="center">

# Arty on Telegram

**Chat with Arty from Telegram - text, photos, voice notes and files - for its owner only, with nothing but the Python standard library.**

[![Python](https://img.shields.io/badge/python-3.13-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Telegram](https://img.shields.io/badge/telegram-bot%20api-26A5E4?style=flat-square&logo=telegram&logoColor=white)](https://core.telegram.org/bots/api)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

A Telegram bot that passes your messages to Arty's brain and sends back its replies. The Bot API is plain HTTPS,
read with long polling, so there are no dependencies to install. It talks to the brain over the home network, so it
only answers while the brain is on. Notifications don't come here - they go to Updates in the phone and desktop apps -
except Allow cards (below).

---

## Features

- **Private chat** - every message goes to Arty.
- **Groups** - `/arty <text>`, an @mention, or a reply to one of Arty's messages. Everyone in the group can read the
  reply, so Arty leaves out what it remembers about you there and doesn't use its memory tools.
- **Group memory** - off by default. `/groupmemory on` in a group (from you, or from the group's owner while you are in
  it) lets everyone there talk to Arty, and Arty remembers simple things about each person, only for that person
  and only in that group. The bot says so once in the group.
  Without being asked it keeps only what to call someone, how they like replies, and likes, dislikes and games made of
  words on its own list. A job, a town, studies, pets or a hobby is kept only when the person says "remember that I
  ...", and Arty then says what it kept. Health, religion, sexuality, politics, crime, money, addresses, phone numbers,
  passwords, other people and anything about a child are not kept, though the name of a place can still reveal
  something, and nothing at all about someone who says they are under 18 ([the exact
  rule](../../docs/API.md#memory-and-history)).
  Anyone can ask "what do you know about me here", "forget what I said" or "don't remember me". You are one more person
  there: no tools and none of your memory.
  `/groupmemory off`, or removing the bot, deletes it all. If a group becomes a supergroup, switch it on again.
  It works only while you are in the group: when you leave, the bot stops answering there and deletes it all, at once
  when Telegram tells it (for certain when the bot is an administrator), otherwise within 5 minutes or so. While it
  can't check that you are there it answers nobody else and deletes nothing. After 7 days without any answer it switches
  itself off; you writing in the group starts those days again. They are kept in `group-checks.json` beside the bot.
  In your private chat, `/groupmemory` lists the groups where it is on and `/groupmemory off <number>` switches one off.
- **Forwards** - a message you forward to Arty is someone else's words: Arty can explain or answer it, but never
  saves it as something you said and can't change its memory on its say-so. A command, a code or a yes in it does nothing.
  The same goes for a message sent through another bot ("via @...") and for one that is only a quote.
- **Your own photos and voice notes** - words you write under a photo or file count as yours, and so does what you say in a voice
  note or video message you record. What is in a picture, a file or a music file doesn't, and neither does anything forwarded.
- **Attachments** - photos, voice notes, audio, video and files go to Arty; files it makes come back as Telegram
  files.
  An album counts as one message.
- **Stop** - send `stop` or `/stop` while Arty is answering. In a group it has to be meant for Arty, such as `/arty stop`.
- **After a restart** - Arty says which of your messages it didn't finish, and runs none of them again by itself. Only their numbers are
  kept, in `unanswered.json` beside the bot.
- **Not read** - changes to a message you already sent, and locations, contacts and polls.
- **Fresh start** - `/new` forgets the current conversation in that chat.
- **Owner only** - after pairing, everyone else is ignored and their messages never reach Arty, except in groups where
  group memory is on.
- **Allow cards** - each Allow card a background job raises arrives with Allow and Deny buttons. Answer it here or
  anywhere else and the message changes to "Allowed by ...", "Denied by ...", "Withdrawn" or "Expired" and loses its
  buttons. Characters that turn or hide words are written out, such as `[U+202E]`. Which cards were sent is kept in `sent-cards.json` beside the bot.

---

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Make a PufferPanel server on your home server from Docker's `python:3.13-slim` image that runs `python -u arty_telegram.py`.
3. In its folder, create `config.env` (PufferPanel > Files):

   ```
   TELEGRAM_BOT_TOKEN=...
   TELEGRAM_PAIR_CODE=<any long random code>
   BRAIN_URL=http://192.0.2.13:8081/v1/chat/completions
   ARTY_API_KEY=...
   ```

   `BRAIN_URL` is optional (that's the default). `ARTY_API_KEY` is the brain's Arty API key.

4. Set `ARTY_TELEGRAM_ID` in `deploy.sh` to the server's id and run `./deploy.sh`, which copies `arty_telegram.py` and the shared `arty_bot.py`
   there. Start the server.
5. Pair it: send the bot `/pair <code>` with the code from `config.env`. Your user id is saved to `owner.txt`.
   After 5 wrong codes in an hour (from anyone) pairing is locked for a while, and a private `/pair` gets "Too many
   wrong pairing codes. Try again later." once; groups get no reply.

After a deploy, restart the server in PufferPanel to run the new code.

---

## Tested On

PufferPanel on the home server (a container, Debian 12 bookworm), in Docker's `python:3.13-slim` image, with the brain on the
homelab. Used from the Telegram app on Android 16 (Realme RMX5085).

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.
