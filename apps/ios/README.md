[Arty](../../README.md) / Arty for iPhone

<div align="center">

# Arty for iPhone

**Arty on your iPhone or iPad as a Home Screen app - chat with any of Arty's models, Updates, tasks, calendar, schedules, lectures and memory, from home or anywhere.**

[![JavaScript](https://img.shields.io/badge/javascript-no%20build-F7DF1E?style=flat-square&logo=javascript&logoColor=black)](https://developer.mozilla.org/en-US/docs/Web/JavaScript)
![iOS](https://img.shields.io/badge/iOS-15.4%2B-000000?style=flat-square&logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

Apple only lets iPhone apps be built and signed on a Mac, so Arty for iPhone is a web app you add to the Home Screen
instead. It opens full screen with its own icon, like any other app. The brain serves it at `/ios/` (the
`web_app.py` module), so it comes from the same place as the API and needs no other hosting, no Mac and no App
Store.

| Screen | What it does |
|---|---|
| Chat | Chats kept on the phone, a model picker (Arty Auto first, then each model once; a chat keeps its model), the model and role under each reply, a status line (turns, steps, speed, tokens, cache hit, context), attachments, Arty's files and pictures, read aloud. A **wait note** above the box when Arty is busy and its replies are slow (with the estimate, or that it can't tell yet). An **Undo bar** while Arty holds a send or a delete for a few seconds: what will happen, a countdown that keeps running if the network blips, and **Undo**. **Thumbs** under each Arty reply, with a box for the reason you can skip (not on failed replies or private models; the brain keeps them for training Arty's own model) |
| Updates | Reminders, briefings, task results and alerts as they happen, with Approve / Deny |
| Tasks | Background tasks: start one, approve, deny, mark done or cancel |
| Calendar | The next 30 days from Arty and Google; add events in plain words, remove Arty's own |
| More | Schedules, lectures (record or add a recording; read the notes), memory (search, add, edit and forget what Arty remembers, for every app; under each fact where it came from; forgetting asks once and names what goes; **Recently learned** with when and how each fact was learned; **Forget what Arty learned in the last N minutes**), **Answer later** (this device's questions and jobs Arty is saving for when it is free, their place and start time, **Open the answer**, **Answer next** and Cancel), **Undo** (what Arty added in the last two hours or is still holding, each with one **Undo** button), read-aloud, **Notifications** (a switch per kind: email, server, tasks, approvals, reminders, calendar, lectures, Arty's own notices, other; a switched-off kind doesn't pop up or count on the badge but stays in Updates), the keys, **Approved devices** (every computer you approved, with a two-tap **Turn off** and a **Can control Arty CLI** switch), **Computers** (follow Arty CLI on a computer that ran `/remote`: its transcript, Allow / Deny for its questions, a message box and Stop), **Quiet hours** (days, times and time zone; Arty holds notifications and sends one summary, with the always-allowed alerts listed), **Arty's settings** (models, rules and connections, with a test of a connection, a yes for risky changes and Undo; [off until you allow it](../../docs/settings-in-apps.md)), **Watchers** (model servers, CI runs, jobs and bottleneck checks, with Pause and a two-tap Delete), and **Wake words** (the one list of names Arty answers to, kept on the brain and shared by the room speakers, the headset and Arty Desktop; Save writes it straight to the brain, and if another device changed it first the latest list is shown to edit again) |
| Approve a computer | Opened by the link a computer shows when it asks to join (`/ios/?authorise=CODE`): type the code it shows, then Approve or Deny. A failed approve has **Try again**. In a browser with no Arty key it shows the code with a link and a QR code to starfire's Arty devices page (when the brain has `BRAIN_STARFIRE_URL`), or **Paste an API key instead** |

A new question (an approval in Updates or Tasks, or a computer's Allow / Deny) shows a short **New question** flash, and
its buttons ignore taps, clicks, Enter and Space until it has been on screen for one second, so a tap aimed at
something that just moved cannot answer it.

Every chat is sent with its own id (`chat_id`), so "undo" typed in one chat only stops what that chat held. Text from the brain (what is held, what Arty learned, saved questions and their answers) is shown as plain text, never as HTML. The Undo bar, the wait note and the thumbs need a brain with the held, wait, later and ratings routes; on an older brain the Undo bar, the wait note and the thumbs stay quiet, while the Answer later page and the Recently learned list on the Memory page show the brain's error.

It talks to the brain with the same API as the Android app ([docs/API.md](../../docs/API.md)), as client `ios`.

## Install on the iPhone

1. In **Safari**, open `https://arty.<your domain>/ios/`.
2. Tap **Share**, then **Add to Home Screen**, then **Add**.
3. Open **Arty** from the Home Screen and tap **Scan QR code**, then point it at the code from Arty Desktop (tray
   menu > **Link a phone…**). The iPhone links itself: it gets its own key (and the Cloudflare token, if Arty uses
   one) without anything typed, and Arty Desktop lists it under **Linked phones**. Linking through
   `https://arty.<your domain>` needs the "Arty phone link" Cloudflare rule once. Or tap **Enter details manually**
   and type the app key (`ARTY_API_KEY`) and, for use away from home, the Cloudflare Access id and secret. Arty
   checks them before saving. Where each one comes from: [docs/connecting-a-phone.md](../../docs/connecting-a-phone.md).

The keys are kept on the iPhone, in the Home Screen app's own storage, and are only sent to Arty. **More > Forget
the keys on this iPhone** removes them; the chats stay. The page itself holds no keys, which is why `/ios/` can be
open to anyone while every API call still needs both keys (see [docs/cloudflare.md](../../docs/cloudflare.md)).

## How It Differs From Android

- **Talking:** tap the microphone on the iPhone keyboard to dictate. Replies can be read aloud (More > Read Arty's
  replies aloud), using the iPhone's own voices.
- **Outbox:** a message that never left the phone (the browser said it was offline before sending), or that a proxy
  refused before the brain took it, stays in the chat as **Waiting
  to send** and is tried again after 2, 5, 15, 30 and then every 60 seconds, at once when the phone is back online, and
  when the app is opened. A reply being waited for survives another Wi-Fi: the reason shows, and the app goes on asking
  for up to the hour the brain keeps an answer. A message that was sent but got no reply (timeout, Arty restarted,
  20 minutes) shows **May not have sent** with **Retry** and **Delete** and is never sent again by itself, and neither is a send that failed
  after the request started even while online; the retry carries the same `turn_id`, so a message that did arrive is not
  answered twice. The brain keeps turn ids in memory for an hour and forgets them when it restarts, so Retry says "If
  it did arrive, Arty may answer twice" and warns again when the message is over an hour old. A gateway error that can come after the brain took the
  message (502, 504, 520, 527) is retried by itself for 50 minutes at most, then the message shows **May not have sent**. Retry on a failed reply
  uses a new turn id. Held messages are kept on the phone and survive closing the app.
- **Fix and retry:** under an answered message of yours, **Fix and retry** opens its words to correct. Sending the fix
  starts a new branch of the chat from just before that message; the original branch is kept on the phone and the
  **Branches** row above the chat switches between them (up to 10 per chat, not while Arty is answering). The fixed
  message shows the words first sent under it, and the brain is told it is a correction: what the original branch already
  did is shown under the new reply as receipts and is never run again, a send or delete still in its undo window is
  stopped, and anything that writes or changes something asks for a fresh OK first. **Compare from here** on a fixed message runs it on two models of your choice with exactly the
  same context and shows each answer with the model's exact name and quantisation, anything it would have done (held,
  never run) and the shared context with personal details hidden. It isn't offered when Arty runs on one model.
- **Snooze:** each chat can be snoozed for 1 hour, until tomorrow 8:00, 1 week or a time you pick; it shows under the
  model picker and is cleared when you open the chat after it has passed. It is kept on the phone. This web app sends
  no chat notifications, so for now it is only a mark on the chat.
- **Updates arrive while the app is open.** There are no notifications when it's closed: that needs Web Push, which
  the brain doesn't send yet.
- **Calls and texts:** a web app can't read contacts. Asking Arty to text someone shows an Allow card with the exact
  words; **Open Messages** opens them and you pick who in Messages (Arty never fills in a number). A call opens only
  for a number. Alarms, timers and opening other apps aren't possible from a Home Screen app, and Arty says so.
- **Lecture recording** only runs while Arty is open with the screen on. For long lessons, record in Voice Memos and
  use **Add a recording**.
- No widget, no call screen and no battery note.

## Files

| Path | What it is |
|---|---|
| `index.html`, `app.css` | The page and its look (Arty's colours, IBM Plex fonts from the Android app) |
| `js/api.js` | The brain API: keys on every request, chat jobs with polling, uploads, downloads, announcements |
| `js/chat.js`, `js/conversations.js` | Chat screen and the chats saved on the phone (same history window as Android) |
| `js/branches.js` | Fix and retry branches, the receipts kept from the original branch and the model comparison wording |
| `js/turnstatus.js` | The model list (Arty Auto first, then each model once), the model and role under each reply, and the status line under the chat box |
| `js/manage.js`, `js/updates.js`, `js/tasks.js` | Tasks, calendar, schedules, lectures, memory, approved devices and Updates |
| `js/memory.js`, `js/memoryedit.js`, `js/memorylive.js` | Search and the default "About" for the Memory page, where facts Arty remembers can be added, edited and deleted; the shared edit box; Recently learned and Forget the last N minutes |
| `js/undopage.js`, `js/forgetask.js`, `js/memoryorigin.js`, `js/ratingreason.js` | The Undo page; the question before something is forgotten; where each fact came from; the box for the reason behind a thumb |
| `js/live.js`, `js/heldwatch.js`, `js/laterpage.js` | The wording and checks for the wait note, Undo bar, thumbs and Answer later; the poller that asks `GET /v1/held` only while a turn runs or something is held; the Answer later page |
| `js/answerguard.js` | The one-second hold and "New question" flash on approval cards |
| `js/cardpager.js` | Pages several waiting Allow cards with < and > buttons, a "2 of 3" count and the arrow keys |
| `js/authorise.js` | The "approve this computer" sheet, and the starfire link and QR code when this browser has no key |
| `js/qr.js`, `js/vendor/qrcode-generator.js` | Draws QR codes as SVG (qrcode-generator 2.0.4, MIT, see `js/vendor/LICENSE-qrcode-generator.txt`) |
| `js/setup.js`, `js/setupcode.js`, `js/scanner.js` | First start: scan the link QR code or type the keys |
| `js/phonelink.js` | Linking by QR code: the one-use offer, the SPAKE2 sums (same test values as the brain) and the two link steps |
| `js/markdown.js`, `js/links.js` | Safe markdown (everything escaped first) and Arty file links |
| `sw.js`, `manifest.webmanifest`, `icons/` | Home Screen install and opening without a connection |
| `tests/` | Unit tests and `fake_brain.py`, a stand-in brain for trying the app on a laptop |

## New Versions

When the app is opened over https, it checks the download page's list of builds on the same site shortly after it starts and then once a day. When a newer version is out, a notice says so with a link to the download page; dismiss it and it stays away until the next version. Turn it off with **Tell me about new versions** in More.

## Only Answer When Sure

**Only answer when sure** in More is off by default. Switch it on and pick how sure Arty must be, from 50% to 95% (80% to start with): each message then carries that percentage, and when Arty is less sure of a factual answer it says so and offers to look it up instead. Answers from a search or another tool carry their source and are never held back. The choice is kept on this iPhone.

## Tests

```
cd apps/ios
node --test tests/
```

To click through it on a laptop, run `python3 tests/fake_brain.py 8099`, open `http://127.0.0.1:8099/ios/` and
enter the test key `fake-brain-test-key` (it is in `fake_brain.py`). The brain's side is tested with
`cd brain && python3 -m unittest tests.test_web_app`.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.
