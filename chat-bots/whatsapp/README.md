[Arty](../../README.md) / Arty on WhatsApp

<div align="center">

# Arty on WhatsApp

**Chat with Arty from WhatsApp, answer Allow cards there, and let in the people you approve - with nothing but the Python standard library.**

[![Python](https://img.shields.io/badge/python-3.13-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

A bot that passes your WhatsApp messages to Arty's brain and sends back its replies. It is off until you set it up: without
a chosen route it prints what to do and stops, and nothing listens or connects.

There are two ways to reach WhatsApp. You choose one with `python arty_whatsapp.py setup`.

| | Official business platform | Linking your own number |
|---|---|---|
| Allowed by WhatsApp | Yes, but its terms restrict general-purpose AI assistants (below) | **No. It is against WhatsApp's terms and your number can be banned, for good and without notice** |
| What you need | A business account and a number of its own | An add-on you write or bring yourself: Arty has none and never downloads one |
| Works out of the box | Yes, once set up | No |
| When Arty can write | Within 24 hours of the person's last message | Depends on the add-on |

**Read this before you choose the official route.** WhatsApp's business terms have, since January 2026, been reported to bar
AI providers whose main product on the platform is a general-purpose assistant. Whether that covers your own private
assistant is for WhatsApp to decide, so read the current terms first: your business account could be limited.

---

## Features

- **Your chat** - text, pictures, voice notes, videos and files you send go to Arty; files it makes come back as WhatsApp files.
- **Forwards** - a message you forward is someone else's words, as on the other bots: a command or a yes in it does nothing.
- **Your own pictures and voice notes** - words you write under a picture or file count as yours, and so does what you say in a
  voice note you record. What is in a picture, a file or a music file doesn't, and neither does anything forwarded.
- **Fresh start** - `/new` forgets the current conversation.
- **Allow cards** - each card a background job raises arrives with Allow and Deny buttons. Only presses from your own number
  count. WhatsApp can't change a sent message, so when a card is answered somewhere else a new line says so.
- **The 24 hour window** - on the official route WhatsApp lets Arty write to you only within 24 hours of your last message. A
  card raised later waits and comes when you write again, with a line that says why, unless it was closed meanwhile. The apps
  show it at once, so don't rely on WhatsApp alone for Allow cards. An answer that takes longer than that is not sent.
- **A card WhatsApp refuses** - after 3 refusals of that card Arty tells you once to answer it in an app and goes on with the
  next card. Times when WhatsApp can't be reached, and refusals about your account (payment, a number that isn't
  registered), don't count.
- **Guests** - everyone else has to be approved by you first (below).

### Guests and pairing codes

1. Someone who isn't you writes to the number. They get one short random code and nothing else: no name, nothing about you.
2. An Allow card with the same code comes up in your apps (and here). If the person gives you that code themselves, press Allow.
   If you don't know who it is, press Deny.
3. They write again and Arty answers.

- Until you allow it, what they write goes no further than the bot: no model reads it, and it isn't kept or logged. The brain
  gets only their number.
- A code runs out after an hour. At most 3 codes wait at once, one person gets at most 3 a day and all strangers together 10 a
  day. Once 5 are gone, the rest are only for numbers that have not had one that day. Past that, and after a Deny, they get no
  answer.
- `/guests code <number>` has a code made for someone you expect: the next message from that number within a day gets one, outside
  these limits and also after a Deny. You still decide on its Allow card, and until you allow it an earlier Deny stays. Write the number with its country code, such as
  `+49 155 50007777`; a `00` in front and a `(0)` are understood, and a number without a country code is refused, as is one with the zero that is only dialled inside the country (`+49 0155 ...`).
- A guest has the limits of group memory on the other bots: text only, no tools, none of your memory or chats, 60 turns an
  hour, and Arty keeps only simple things about them, for them alone
  ([the exact rule](../../docs/API.md#memory-and-history)).
- `/guests` lists them. `/guests remove <number>` removes one and deletes what Arty kept about them.

---

## Setup

### Official route

1. In WhatsApp's business developer settings make an app with WhatsApp, add a number, and note the phone number id, the app
   secret and a permanent access token that may send messages.
2. Make a PufferPanel server on your home server from Docker's `python:3.13-slim` image that runs `python -u arty_whatsapp.py`.
3. Set `ARTY_WHATSAPP_ID` in `hosts.env` to the server's id and run `./deploy.sh`, which copies `arty_whatsapp.py`,
   `whatsapp_routes.py`, `whatsapp_setup.py` and the shared `arty_bot.py` there.
4. Run `python arty_whatsapp.py setup` in that folder and choose 1. It adds the choice to `config.env`. Then add these there:

   ```
   WHATSAPP_OWNER_NUMBER=<your own number with country code, digits only>
   WHATSAPP_TOKEN=...
   WHATSAPP_PHONE_NUMBER_ID=...
   WHATSAPP_APP_SECRET=...
   WHATSAPP_VERIFY_TOKEN=<any long random text>
   BRAIN_URL=http://192.0.2.13:8081/v1/chat/completions
   ARTY_API_KEY=...
   ```

   Optional: `WHATSAPP_API_VERSION` (default `v24.0`; use the version your app's page shows), `WHATSAPP_LISTEN_HOST` (default
   `127.0.0.1`; in a container use `0.0.0.0` and publish the port only to the machine with the tunnel) and
   `WHATSAPP_LISTEN_PORT` (default `8092`).

5. WhatsApp has to reach the bot over HTTPS. Publish only the path `/whatsapp` to it
   ([cloudflare.md](../../docs/cloudflare.md#the-whatsapp-bot)).
6. Start the server. In the developer settings set the webhook to `https://<your address>/whatsapp` with the same verify token,
   and subscribe to `messages`.
7. Write to the number from your own phone. If you get a pairing code instead of an answer, WhatsApp writes your number
   differently from `WHATSAPP_OWNER_NUMBER` (some countries have an extra digit): correct it and restart, and press Deny on
   the card.

What the bot checks: every call's signature, over the exact bytes that came in, before anything in it is read. A message id is
handled once, also after a restart, and a message more than 24 hours old or more than 5 minutes in the future is dropped.
A call has 10 seconds in all to arrive, and at most 32 are taken at once; WhatsApp sends again what was turned away.
Files are only fetched from WhatsApp's own addresses, up to 20 MB, and redirects are not followed.

### Linking your own number

**Against WhatsApp's terms. WhatsApp can ban the number, and you lose its chats and groups.** The add-on can also read every
chat on that number. The setup makes you type `yes` to this, and the bot won't start on this route without it.

Arty has only the place where such an add-on plugs in. Put a `linked_route.py` beside the bot with a function
`make_route(folder)` that returns a `Route` (see `whatsapp_routes.py`):

| Method | What it does |
|---|---|
| `run(take)` | Receives messages for as long as the bot runs and calls `take` with a list of `Incoming`. If `take` raises `OSError`, hand the same messages over again. |
| `send_text(to, text)` | Sends up to 4096 characters. Returns the id of the sent message if you know it. |
| `send_buttons(to, text, buttons)` | Shows buttons, a list of `(id, title)`. A press comes back as an `Incoming` with that id in `pressed`. |
| `send_file(to, name, data)`, `download(attachment)` | Files out and in. |
| `show_typing(message_id)` | Optional. |

`sender` has to be the real number, digits only, because it decides who is the owner. Leave out group chats and the messages you
send yourself. Set `is_vouched_for=True` on an `Incoming` only when you know the sender typed or recorded it: not for a forward
or a kind you don't know. Without it a command, a yes or a press does nothing. Set `replies_to` to the id of the message it answers: a yes to anything but Arty's last answer does nothing. Set `is_recorded=True` on an `Attachment` only for a voice
note the sender recorded, not for a sound file. Raise `RouteError` when something can't be sent, and `MessageRefused` when WhatsApp turned down that very
message. The linked route needs only `WHATSAPP_OWNER_NUMBER` and `ARTY_API_KEY` (and `BRAIN_URL`) in `config.env`.

### After a deploy

`deploy.sh` restarts the bot when one of its files changed. Beside the bot, `seen-messages.json` holds the ids of the last day's
messages and `sent-cards.json` the Allow cards that are open here, with the text of those still waiting to be sent.

---

## Tested On

Automated tests with stand-ins only. It has not run with a real WhatsApp account, webhook or phone yet.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.
