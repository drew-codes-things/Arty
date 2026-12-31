[Arty](../../README.md) / Arty for iPhone, the pages

<div align="center">

# Arty for iPhone, the pages

**The pages the [iPhone app](../ios-native/README.md) carries inside it - chat with any of Arty's models, Updates, tasks, calendar, schedules, lectures and memory, from home or anywhere.**

[![JavaScript](https://img.shields.io/badge/javascript-no%20build-F7DF1E?style=flat-square&logo=javascript&logoColor=black)](https://developer.mozilla.org/en-US/docs/Web/JavaScript)
![iOS](https://img.shields.io/badge/iOS-16%2B-000000?style=flat-square&logo=apple&logoColor=white)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

Plain HTML, CSS and JavaScript with no build step. `apps/ios-native` puts these files in the app's bundle and shows them
from there; Swift holds the key and makes every request. The brain does not serve them:
`/ios/` only says that the earlier web page has ended. Arty Desktop's settings pages are made from some of these files.

| Screen | What it does |
|---|---|
| Chat | Chats kept on the phone, a model picker (Arty Auto first, then each model once; a chat keeps its model), the model and role under each reply, a status line inside the message area, by the Instant and Thinking choice (turns, steps, speed, tokens, cache hit, context), attachments, Arty's files and pictures, tables that scroll in their own box (one that isn't clean or is very large stays text), read aloud. While an answer is made, **Stop** stands where Send was: it ends the answer at the brain too, keeps what was written and says which steps had already run, didn't work, may be half done or still go ahead. A message sent meanwhile waits and goes out after the answer, or at once with **Stop and send now**; after a stop or a failed answer it stays, unsent, until you send or edit it. It belongs to the window it was written in; another one shows it as **Waiting in another window** and takes it over once that window is closed. A **wait note** above the box when Arty is busy and its replies are slow (with the estimate, or that it can't tell yet). An **Undo bar** while Arty holds a send or a delete for a few seconds: what will happen, a countdown that keeps running if the network blips, and **Undo**. **Thumbs** under each Arty reply, with a box for the reason you can skip (not on failed replies or private models; the brain keeps them for training Arty's own model) |
| Updates | Reminders, briefings, task results and alerts as they happen, with Approve / Deny, and Start / Skip on a check-in that waits |
| Tasks | Background tasks: start one, approve, deny, mark done or cancel |
| Calendar | The next 30 days from Arty and Google; add events in plain words, remove Arty's own |
| Chat, **Live** | Shown when the live camera is switched on: one question, then Arty watches through the camera while you talk, with a red sign, the time left and Stop. See [the live camera](../../docs/live-camera.md) |
| More | Schedules, **Check-ins** (the chats Arty starts by itself: a switch, Start, Skip and Delete; it never rings), lectures (record or add a recording; read the notes), memory (search, add, edit and forget what Arty remembers, for every app; under each fact where it came from; forgetting asks once and names what goes; **Recently learned** with when and how each fact was learned; **Forget what Arty learned in the last N minutes**), **Answer later** (this device's questions and jobs Arty is saving for when it is free, their place and start time, **Open the answer**, **Answer next** and Cancel), **Undo** (what Arty added in the last two hours or is still holding, each with one **Undo** button), read-aloud, **Notifications** (a switch per kind: email, server, tasks, approvals, reminders, calendar, lectures, Arty's own notices, other; a switched-off kind doesn't pop up or count on the badge but stays in Updates), the keys, **Approved devices** (every computer you approved, with a two-tap **Turn off** and a **Can control Arty CLI** switch), **Computers** (follow Arty CLI on a computer that ran `/remote`: its transcript, Allow / Deny for its questions, a message box and Stop), **Arty's PC** (off until switched on in `brain.json`: watch Arty's own PC live, take over its mouse and keyboard, hand it back; it stops when the app is hidden, and a line at the top shows which device has the PC), **Quiet hours** (days, times and time zone; Arty holds notifications and sends one summary, with the always-allowed alerts listed), **Arty's settings** (models, rules, connections and the devices at home Arty may use, with a test of a connection, a yes for risky changes and Undo, and a switch to trust an online model, which shows what that model may then see; [off until you allow it](../../docs/settings-in-apps.md)), **Plugins** (what is installed, what each may do and where it came from; a switch for all and one for each; install from a file after reading the whole card, remove after a question; [off until switched on](../../docs/plugins.md)), **Home Assistant** (make the key for a voice device that may only chat, shown once with **Copy the key**; when each was last used; take one back), **Watchers** (model servers, CI runs, jobs and bottleneck checks, with Pause and a two-tap Delete), and **Wake words** (the one list of names Arty answers to, kept on the brain and shared by the room speakers, the headset and Arty Desktop; Save writes it straight to the brain, and if another device changed it first the latest list is shown to edit again) |
| Approve a computer | Under More: type the code a computer shows when it asks to join, then Approve or Deny. A failed approve has **Try again** |

A new question (an approval in Updates or Tasks, or a computer's Allow / Deny) shows a short **New question** flash, and
its buttons ignore taps, clicks, Enter and Space until it has been on screen for one second, so a tap aimed at
something that just moved cannot answer it.

Every chat is sent with its own id (`chat_id`), so "undo" typed in one chat only stops what that chat held. Text from the brain (what is held, what Arty learned, saved questions and their answers) is shown as plain text, never as HTML. The Undo bar, the wait note and the thumbs need a brain with the held, wait, later and ratings routes; on an older brain the Undo bar, the wait note and the thumbs stay quiet, while the Answer later page and the Recently learned list on the Memory page show the brain's error.

Several pages can share one storage, some of them older than this one. One rule decides what a chat holds, and every read and every save goes through it (`js/jobanswers.js`): a question is known by its own id, each time it is sent counts as a try, and the newest try wins. Within a try the order is: on its way, held, being answered, lost, failed, answered. An answer also replaces the error of a newer try. A question keeps a note of what a new page last wrote about it (`written`). An older page copies that note without knowing it, so a difference shows what the older page did. A message that was never sent stays waiting, and every answer that is still being made is fetched by a page that is open.

What this page deletes, a message or a whole chat, leaves a mark in `arty.deleted`: its id and the time, no words. It stays deleted in every page of this version, also when an older page writes it again, and an answer that still comes for it isn't saved. A mark is dropped after 90 days, or when the storage is full and there are no old steps left to drop. An older page leaves no mark. If a message that still has to go out is missing after another page wrote, this page can't tell whether it was deleted, so it keeps it as **May not have sent**, with **Retry** and **Delete**, and never sends it by itself.

It talks to the brain with the same API as the Android app ([docs/API.md](../../docs/API.md)), as client `ios`.

## Install on the iPhone

Build and install the app as [apps/ios-native/README.md](../ios-native/README.md) says. Chats saved in the earlier web page
(the Home Screen icon) stay in that page's own storage and do not move to the app. The page that replaced it lists only the
messages that were still waiting to be sent.

## How It Differs From Android

The full comparison is the table in [apps/ios-native/README.md](../ios-native/README.md). What these pages do:

- **Talking:** tap the microphone on the iPhone keyboard to dictate. Replies can be read aloud (More > Read Arty's
  replies aloud), using the iPhone's own voices. Such a reply is asked for as a spoken one: its first words sound at
  once, then each sentence as it is written. A line about how far Arty is breaks a long silence, only before the answer
  has begun, and isn't kept. What the tools found is folded under the reply until the app is closed.
- **Outbox:** a message that never left the phone (the browser said it was offline before sending), or that a proxy
  refused before the brain took it, stays in the chat as **Waiting
  to send** and is tried again after 2, 5, 15, 30 and then every 60 seconds, at once when the phone is back online, and
  when the app is opened. A reply being waited for survives another Wi-Fi: the reason shows, and the app goes on asking
  for up to the hour the brain keeps an answer. A message that was sent but got no reply (timeout, Arty restarted,
  20 minutes) shows **May not have sent** with **Retry** and **Delete** and is never sent again by itself, and neither is a send that failed
  after the request started even while online; the retry carries the same `turn_id`, so a message that did arrive is not
  answered twice. The brain knows turn ids for seven days, also after a restart. Retry still says "If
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
  model picker and is cleared when you open the chat after it has passed. It is kept on the phone. It is only a
  mark on the chat: no notification comes when it ends.
- **Calls and texts:** the app does not read contacts. Asking Arty to text someone shows an Allow card with the exact
  words; **Open Messages** opens them and you pick who in Messages (Arty never fills in a number). A call opens only
  for a number. Alarms, timers and opening other apps aren't possible from the iPhone app, and Arty says so.

## Files

| Path | What it is |
|---|---|
| `index.html`, `app.css` | The page and its look (Arty's colours, IBM Plex fonts from the Android app) |
| `js/api.js` | The brain API: keys on every request, chat jobs with polling, uploads, downloads, announcements |
| `js/chat.js`, `js/conversations.js`, `js/jobanswers.js` | Chat screen, the chats saved on the phone (same history window as Android) and the rule that joins what several pages write |
| `js/branches.js` | Fix and retry branches, the receipts kept from the original branch and the model comparison wording |
| `js/turnstatus.js` | The model list (Arty Auto first, then each model once), the model and role under each reply, and the status line under the chat box |
| `js/manage.js`, `js/updates.js`, `js/tasks.js` | Tasks, calendar, schedules, lectures, memory, approved devices and Updates |
| `js/memory.js`, `js/memoryedit.js`, `js/memorylive.js` | Search and the default "About" for the Memory page, where facts Arty remembers can be added, edited and deleted; the shared edit box; Recently learned and Forget the last N minutes |
| `js/checkins.js` | The Check-ins page, and Start and Skip for Updates |
| `js/spokenreply.js` | What to say next while a spoken reply is written: new words, or one busy line before they begin |
| `js/undopage.js`, `js/forgetask.js`, `js/memoryorigin.js`, `js/ratingreason.js` | The Undo page; the question before something is forgotten; where each fact came from; the box for the reason behind a thumb |
| `js/live.js`, `js/heldwatch.js`, `js/laterpage.js` | The wording and checks for the wait note, Undo bar, thumbs and Answer later; the poller that asks `GET /v1/held` only while a turn runs or something is held; the Answer later page |
| `js/plugins.js`, `js/pluginspage.js`, `js/homevoicepage.js`, `js/homedevices.js`, `js/ownkey.js` | The Plugins page and its calls; the Home Assistant page; the devices at home Arty may use; asking for Arty's own key where the server wants it |
| `js/answerguard.js` | The one-second hold and "New question" flash on approval cards |
| `js/cardpager.js` | Pages several waiting Allow cards with < and > buttons, a "2 of 3" count and the arrow keys |
| `js/hiddentext.js` | Marks for characters nobody sees, such as `^[`, in every text somebody says yes to |
| `js/seentext.js` | Keeps "There is more to read" above Allow until every laid out line of a request was in sight |
| `js/authorise.js` | The "approve this computer" sheet, and the starfire link and QR code when this browser has no key |
| `js/qr.js`, `js/vendor/qrcode-generator.js` | Draws QR codes as SVG (qrcode-generator 2.0.4, MIT, see `js/vendor/LICENSE-qrcode-generator.txt`) |
| `js/setup.js`, `js/setupcode.js`, `js/scanner.js` | First start: scan the link QR code or type the keys |
| `js/phonelink.js` | Linking by QR code: the one-use offer, the SPAKE2 sums (same test values as the brain) and the two link steps |
| `js/markdown.js`, `js/links.js` | Safe markdown (everything escaped first) and Arty file links |
| `sw.js`, `manifest.webmanifest` | From the earlier web page; the app does not carry them |
| `icons/` | Arty's icon |
| `tests/` | Unit tests and `fake_brain.py`, a stand-in brain for trying the app on a laptop |

## New Versions

When the app is opened over https, it checks the download page's list of builds on the same site shortly after it starts and then once a day. When a newer version is out, a notice says so with a link to the download page; dismiss it and it stays away until the next version. Turn it off with **Tell me about new versions** in More.

## Only Answer When Sure

**Only answer when sure** in More is off by default. Switch it on and pick how sure Arty must be, from 50% to 95% (80% to start with): each message then carries that percentage, and when Arty is less sure of a factual answer it says so and offers to look it up instead. Answers from a search or another tool carry their source and are never held back. The choice is kept on this iPhone.

## Tests

```
cd apps/ios
node --test tests/*.test.js
```

To click through it on a laptop, run `python3 tests/fake_brain.py 8099`, open `http://127.0.0.1:8099/ios/` and
enter the test key `fake-brain-test-key` (it is in `fake_brain.py`). The brain's side is tested with
`cd brain && python3 -m unittest tests.test_start_page`.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.
