[Arty](../../README.md) / Arty for Android

<div align="center">

# Arty for Android

**Arty in your pocket - chat by text or voice, get reminders and briefings in Updates, approve what it's waiting on, and see what it's working on, from anywhere.**

[![Kotlin](https://img.shields.io/badge/kotlin-2.0-7F52FF?style=flat-square&logo=kotlin&logoColor=white)](https://kotlinlang.org/)
[![Jetpack Compose](https://img.shields.io/badge/jetpack%20compose-ui-4285F4?style=flat-square&logo=jetpackcompose&logoColor=white)](https://developer.android.com/jetpack/compose)
[![Android](https://img.shields.io/badge/android-9%2B-3DDC84?style=flat-square&logo=android&logoColor=white)](https://developer.android.com/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

A native Android app (Kotlin + Jetpack Compose) for Arty, the self-hosted assistant at the root of this project. It
talks to Arty's brain over its API ([docs/API.md](../../docs/API.md)) - at home on the LAN, or from anywhere through
a Cloudflare tunnel locked down with Cloudflare Access ([docs/cloudflare.md](../../docs/cloudflare.md)). Every
request also carries the brain's API key.

It comes in two builds from the same code:

| APK | Package | Where it finds Arty |
|---|---|---|
| `release/Arty.apk` | `app.arty` | Built in from `~/.arty-android.properties` - the owner's own copy. **Keep it private**: anyone with the file can reach your Arty. |
| `release/Arty-<version>.apk` (e.g. `Arty-1.9.0.apk`) | `app.arty.shareable` | Nothing built in. It asks on first launch, so one APK works for anyone's Arty and is safe to share. |

Both can be installed side by side.

Each APK is for one type of processor. The ones above are for `arm64-v8a`, nearly every phone since about 2017. An older 32 bit phone refuses them and needs
the `armeabi-v7a` build of the same version, `release/Arty-<version>-armeabi-v7a.apk`.

---

## How It Works

```
Open the app
        |
Shareable build, first time  ->  "Connect to Arty": Scan QR code (from Arty Desktop's tray menu > Link a phone),
        |                        or Enter details manually: brain address, API key and the Cloudflare Access token
        |
Test request to the brain  ->  only saved once it works
        |
Chat / Updates / Tasks / Calendar / Lectures / Schedules / Memory
        |
Live connection  ->  new Updates arrive as notifications straight away
```

The shareable build keeps the connection details in the app's private storage, encrypted with a key held in
Android's Keystore that never leaves the phone. Backups are off, so they don't go to the cloud either. Change them
later from the chat screen's speaker menu > **Brain connection**. The personal build starts with its built-in details
and has the same menu: a connection saved there replaces the built-in one. Where each detail comes from, and how the QR code
works: [docs/connecting-a-phone.md](../../docs/connecting-a-phone.md).

Plain `http://` is only accepted for home-network addresses (`192.168.x.x`, `10.x.x.x`, `.local` and the like), so
the API key never crosses the internet unencrypted. Anything else needs `https://`.
Before the key goes to a plain `http://` address, the brain there has to prove it knows the key by answering a random
challenge at `/v1/identity`; neither the key nor the Cloudflare Access id and secret are sent with that challenge. A proof
counts for five minutes at most and only while the phone has exactly the same networks, the ones under a VPN and mobile
data included; when Android doesn't tell which they are, nothing is sent. That holds for ArtyBox and for the test while
connecting too. The live camera asks for a new proof before it starts. Every request to such an address, uploads included, gets
a connection of its own: the app connects, looks at the networks again and only then sends the key. No connection is kept for
the next request, because the phone would silently send that one again, with the key, if the kept connection broke.
Android would send the start of very long headers while it still connects, so a request to such an address whose address and
headers come to more than 7 KB is refused, and a file name is cut to 1024 encoded characters, keeping its ending. A connection of
ArtyBox belongs to the proof it was made under: when a new proof came in between, it is closed unused.

What stays: the proof and the request use two connections, so what Android itself takes for the same network isn't noticed.
Another access point with the same Wi-Fi name and password, or another computer that takes over the brain's address, can get
the key until the five minutes are over. If the address is a name that stands for several IP addresses, Android may also try the
next one by itself after a failure. The
check assumes `/v1/identity` is only reachable on your home network or behind Cloudflare Access: if it were open to the
internet, a fake server on another Wi-Fi could pass the challenge on to the real brain.

---

## Features

- **Chat** - type or tap the mic, with replies read aloud if you like. Past chats are in the drawer, and the
  paperclip attaches photos and files. The model picker at the top lists **Arty Auto** first (the default: it picks
  the model for each message and each reply says which model and role it used), then every model Arty offers, once
  each; a chat keeps the model it was set to. The picker also says how the model in use did in its check-up, and marks the models that
  can only chat. Beside or under the Instant and Thinking choice, inside the message box, are turns, steps, speed, tokens,
  cache hit and how full the context window is.
- **Steps of a reply** - while Arty works, one line says what it is doing and for how long, such as "Searching the web 4s". Tap
  it and the steps open under it in the chat; tap a step to see what was asked and, below it, what came back. Afterwards the line sums up the
  reply, such as "Read 2 files, ran a command", and opens the same way. It needs a brain that sends steps
  ([docs/steps.md](../../docs/steps.md)); one that sends no details shows the list without arrows, apart from a search with pages.
  The list is kept on the phone with the reply, which then drops its "used ..." line. The details are never kept on the phone: the brain has them for an hour.
- **Outbox** - a message that never left the phone (no connection when the app tried to connect), or one a proxy
  refused before the brain took it, stays in the chat as **Waiting to send** and is tried again after 2, 5, 15, 30 and then every 60 seconds, and at once when the phone gets
  a connection back (not one you said while the live camera was on: it shows **May not have sent** at once); **Send now** and **Delete** are under it. If the message was sent but no reply ever came (the
  request timed out or dropped after it was sent, Arty restarted, or 20 minutes passed) it shows **May not have sent**
  with **Retry** and **Delete**, and is never sent again by itself. Each message carries a `turn_id`, so if you tap
  Retry on one that did arrive the brain follows the earlier turn instead of answering twice. The brain knows turn ids for seven days,
  also after a restart. Retry still says "If it did arrive, Arty may answer twice" and
  warns again when the message is over an hour old. A gateway error that can come after the brain took the
  message (502, 504, 520, 527) is retried by itself for 50 minutes at most, then the message shows **May not have sent**. Retry on a failed reply uses a new turn id. Waiting messages are
  dropped, with a notice, when you change Arty's address. The chat can't send another message while one
  is held. Only the open chat is retried; a waiting message in another chat goes when you open it.
- **Snooze** (More menu in a chat) - mutes the "Arty has replied" notification for that chat for 1 hour, until
  tomorrow 8:00, 1 week or a time you pick. It shows under the top bar with a Clear button and is cleared when you open
  the chat after it has passed. Snoozes are kept on the phone: chat settings aren't synced to Arty.
- **Calls** - a hands-free voice call with Arty, from the app or the home-screen widget. In a call, and when a reply is
  read aloud, the brain's quick first words are spoken at once. If nothing has come yet, a short busy line is spoken
  instead; it is never kept in the chat.
- **Check-ins** (under More) - the chats Arty starts at a time you picked: see them, switch them on and off, delete
  them, and start or skip one that is waiting. **Let Arty ring this phone** is off by default. With it on, a check-in
  that comes as a voice call rings with Answer and Decline, but never in your quiet hours, during another call or while
  the phone is on silent. Of two that are due together one rings and the other rings a few minutes later, without
  counting as missed. A phone call that starts during the ring stops it, and it rings again later in the same way. It
  needs instant notifications. The lock screen doesn't show what it is about.
- **Updates** - everything Arty sends you: reminders, the morning and evening briefings, task results and homelab
  alerts, with Approve / Deny on anything waiting for you. New ones also arrive as notifications. On the lock screen
  an approval notice only says Arty needs your answer; Approve and Deny buttons on the notice itself appear on
  Android 12 and later, which asks for the unlock first. On older Android, tap the notice and decide in the app.
  A question too long for a notice says it is cut there and can only be approved in the app, which always shows all of it.
  A new question in the app shows a short **New question** label and its buttons stay off until it has been on
  screen for one second; a button on a notice is ignored in the first second after the notice appears.
- **Tasks**, **Schedules** and **Memory** - what Arty's working on, what's planned, and what it remembers about you.
  Memory can be searched, added to, edited and deleted; changes reach every chat on every app.
  Memory also has **Recently learned** (what Arty picked up lately, with when and how, editable and deletable, paged)
  and **Forget the last minutes** (1 to 1440, with a confirm). Under each fact it says where it came from, the day and how
  sure Arty is, when the brain knows.
- **Undo bar** - when Arty holds a send or a delete for a few seconds, a bar above the message box says what will
  happen, counts down and has **Undo**. The app asks the brain every 5 seconds during a long reply and every second
  while something is held, and stops when the app is in the background. A failed check keeps the bar and the
  countdown going and tries again. If the thing has already gone through, it says so; a stopped one says "Undone".
- **Answer later** (under More) - questions Arty is saving for when its computer is free, and the answers (shown as formatted text), with **Cancel** for
  the ones still waiting and **Answer next** for one that isn't first in line. Below them are Arty's background **Jobs**, with **Cancel**.
- **Undo** (under More) - what Arty added for you in the last two hours and what it is still holding, each with the time
  it can be undone until and one **Undo** that asks first.
- **Chat ids** - every chat is sent with its own id (`chat_id`), so typing "undo" in one chat only stops what that chat held.
- **Wait note** - above the message box when Arty's computer is busy and replies are slow, in the brain's own words, with the estimate when it has one.
- **Thumbs** - under each reply from one of Arty's own models (not failed replies, private models or remote models).
  Tap again to take a rating back. After a thumb you can say why (**Send**) or **Skip** it. The brain keeps rated replies for training Arty's own model, and refuses ones it can't
  find or that are private; the thumbs then go quietly. They stay hidden until the model list has loaded. A lapsed
  Cloudflare sign-in is reported as that, not as a refusal.
- **Calendar** - your events, and adding new ones.
- **Computers** (under More) - follow Arty CLI on a computer that ran `/remote`: read what it's doing, answer its
  permission questions with Allow or Deny, send it a message, or Stop the current turn. Steps between two texts share one line
  that opens like the steps of a reply; a question always stays in sight below it. At the end of a session a new question comes on screen by itself; anywhere else a
  red button names it and goes to it, also with large text and the keyboard open. The chat has the same button for an answer that waits for your OK. A message of more than
  8,000 characters stays whole in the box, which says how much is too many. Characters nobody sees, such as terminal codes, are shown as marks like `^[` and named in a line. A phone with its own device key
  needs **Arty CLI** switched on for it on starfire's Arty devices page first.
- **Arty's PC** (under More) - watch the screen of Arty's own PC, take the mouse and keyboard and hand them back. It is
  off until it is switched on at the server ([API](../../docs/API.md#take-over-artys-own-pc)). Leaving the page stops it.
- **Arty's settings** (under More) - models, rules, connections, the devices at home Arty may use, which online models you trust, the models on the engine's disk, the engine's extra runtimes, and undoing earlier changes
  ([docs/settings-in-apps.md](../../docs/settings-in-apps.md)). It needs Arty's own key: a phone with a device key asks
  for it and forgets it, with everything not saved yet, when you leave the page, when Arty leaves the front, when the
  screen locks and after two minutes without a touch. That page and **Brain connection** stay out of screenshots.
  **Download and remove models** lists each model's size and whether it fits, and what the engine offers. A download or a removal
  asks first; a running download shows its progress every 2 seconds and can be cancelled. A model of unknown size, or one that
  Arty or the engine says doesn't fit, has the reason in place of a button. It needs a brain that has `/v1/engine/models`.
- **Lectures** - record a lesson (or pick a recording) and read the notes Arty writes from it.
- **Notifications** (under More) - a switch for each kind of notification: email, server and homelab, background
  tasks, approvals, reminders and deadlines, calendar, lectures, Arty's own notices and other. A switched-off kind makes
  no phone notification and no sound but still appears in Updates. Each kind is also its own Android notification
  channel, so Android's own settings (sound, pop-up, off) work per kind; a kind turned off there is flagged in the app,
  and if Arty's notifications are off altogether (or the permission is denied) the page warns at the top.
- **Phone actions** - ask Arty to text someone, set an alarm or a timer, or open an app. The phone shows its own Allow
  card with exactly what will happen, and nothing happens until you press it. A text's recipient is picked on the
  card from your own contacts; Arty never supplies a number. Only replies to messages you sent can ask, never
  background tasks ([docs/connecting-a-phone.md](../../docs/connecting-a-phone.md#asking-the-phone-to-do-things)).
- **Work other apps** (under More) - off by default, never tried on a real phone. Arty can read, tap, type, scroll and
  go back in the apps you tick on that page (none at first), after you allow a card on the phone with every step and the
  exact words. A card works only the screen it was made from, once and for five minutes. Screens with an amount of money are
  only read; screens about paying, ordering, sending money, passwords or codes are always refused
  ([docs/connecting-a-phone.md](../../docs/connecting-a-phone.md#letting-arty-work-other-apps-android)).
- **Hey Arty** (under More) - off by default, never tried on a real phone. The phone listens by itself for "Hey Arty" and then starts the same
  voice request as the microphone button. See [Hey Arty](#hey-arty).
- **Take a photo** - in the paperclip menu, or the **Take a photo** button Arty shows when you ask it to use the
  camera. The phone's own camera app opens. Android asks once whether Arty may use the camera, because the live camera
  needs that permission and Android then wants it for this too; the photo comes back into the message
  box with your question filled in, and nothing is sent until you press send.
- **Live camera** - off by default on the server ([docs/live-camera.md](../../docs/live-camera.md)). **Live** by the message box asks one question, then Arty watches
  through the back or front camera, with a red sign, the time left and **Stop** above every tab. The microphone button, spoken answers, Allow cards and menus keep it on and
  stay below the sign. It ends by itself after a while, and at once when you leave the app, lock the phone, get a call, lose the network, open another chat or
  something outside Arty comes over the page. Pictures stay in memory.
- **Share to Arty** - send text or files to Arty from any other app.
- **Widget and quick tile** - talk to or call Arty without opening the app.

---

## Hey Arty

With the switch on, a microphone service listens for the name. All of that happens on the phone, and no sound is stored or logged.

- **What it hears with** - the room assistant's own model ([voice/models/hey-arty](../../voice/README.md#the-hey-arty-spotter)), copied into the app
  when it is built, with the same sums in Kotlin (`WakeSpotter` in `core/`). A cheap check of loudness and voice (`SpeechGate`) runs all the time, the
  model only while somebody speaks. The room assistant checks the words again with whisper; the phone can't, so the name counts only when two
  windows in a row agree. It can still wake by mistake, for example at "Hey Archie".
- **What happens then** - with Arty on the screen the voice window opens. Otherwise Android doesn't let an app open itself, so a notification with a
  sound comes, and a tap on it opens the voice window. Help in danger and stop words work as after a tap on the microphone, as it is the same request.
- **When it pauses** - during calls, while another app records, while Arty speaks or is in a call with you, while ArtyBox is open, and on battery saver.
- **Never without a visible sign** - it listens only while Android lets Arty show the notification for it. With Arty's notifications or its kind for listening
  off, it doesn't start, says why and has a button to the setting. Turned off while it listens, it stops within seconds. Android 14 and later let you swipe the
  notification away; Arty then posts it again at once. To end the listening, use **Stop listening** or the switch.
- **When it doesn't listen** - Android 14 and later let a microphone service start only while the app is open. After a restart of the phone, an update of the app or when
  Android ended the service, a notification says that it doesn't listen until you open Arty once.
- **Only my voice** - optional, off until you taught it five sentences, the same check and limits as in [Arty Desktop](../desktop/README.md). The name alone is too short
  to tell a voice, so say it in a sentence of two seconds or more. If it isn't sure or can't check, it says so and doesn't start. The microphone
  button isn't checked. The phone can't check that you read the right words while you teach it.
- **The voice model** (29 MB) isn't in the app. A tap on the page fetches it from your own Arty, if the brain has one ([setting and route](../../docs/API.md#voice-model-for-the-phone)).
  The page shows the size and whether the phone is on Wi-Fi first. The app keeps the file only if size and SHA-256 are right, goes on where a broken
  download stopped, and can delete it again. You can also pick the file by hand: `bash voice/fetch-models.sh --voice-id <folder>` fetches it on a computer.
- **What it costs** - battery on a phone hasn't been measured; the microphone stays open and keeps the phone from sleeping deeply. On a laptop an hour of
  quiet takes about 0.1 seconds of processor time and an hour of unbroken talk about 40 seconds. A phone needs more: an estimate, not a measurement.
- **Size** - each app holds the library for one type of processor. For `arm64-v8a` the download is 21.2 MB (5.3 MB without this feature) and takes 57.6 MB on the
  phone, because Android unpacks the library; about 52 MB of that is for "Hey Arty". Storing the library unpacked in the app would make both 43.8 MB, which is more in
  sum. For `armeabi-v7a` it is 19.9 and 45.8 MB. Measured on the built files, not on a phone. Android adds some of its own for every app.
- **The library** - ONNX Runtime for Android. As delivered it loads itself at every start of an app and reports usage to its maker. The app's manifest takes that
  part out and the code switches it off as well, so the library is loaded only once the switch is on and sends nothing.
- **Licences** - [NOTICE](NOTICE) and the [notices of the library's parts](licences/onnxruntime-1.32.0-ThirdPartyNotices.txt), both also at the end of the page in the app.

---

## Download

Download `Arty-<version>.apk` (e.g. `Arty-1.9.0.apk`) from the [Releases](../../../../releases) page, or build it into `release/` from source:

- Over USB: `adb install -r Arty-1.9.0.apk` (or `release/Arty.apk` for your own copy, which has your keys built in:
  never share that one).
- Or copy it to the phone, open it and allow installing from that app when Android asks.

Android 9 (API 28) or newer.

## Build

```bash
./gradlew :core:test                      # API client tests against a local fake server
./gradlew :app:testPersonalDebugUnitTest  # theme colours, list arrivals and reduced motion
./gradlew :app:assembleShareableRelease   # app.arty.shareable: asks on first launch
./gradlew :app:assemblePersonalRelease    # app.arty: details built in (see below)
./gradlew :app:assemblePersonalDebug      # app.arty.debug, installs alongside the release build
```

Each release build makes two APKs in `app/build/outputs/apk/<build>/release/`: `app-<build>-release.apk` for `arm64-v8a`, and
`app-<build>-armeabi-v7a-release.apk` for older 32 bit phones. Copy them to `release/` (which isn't committed), naming the
shareable ones after their version, e.g. `Arty-1.9.0.apk` and `Arty-1.9.0-armeabi-v7a.apk`. A debug build is one APK for every processor.

The personal build reads its details from `~/.arty-android.properties` (mode 600), never from this repo:

```
arty.baseUrl=https://arty.example.com
arty.apiKey=...
cf.accessClientId=....access
cf.accessClientSecret=...
```

Release builds are signed with `~/.arty-release.jks` (password in `~/.arty-release.pass`).

---

## Tech

- `core/` - `ArtyClient`, a plain-Kotlin client for the brain API (no Android dependencies), with its tests.
- `app/` - the Jetpack Compose UI. `ArtyViewModel` holds state and actions; chats are JSON files in the app's
  private storage (`ConversationStore`), and a reply still being written survives the app closing.
- `LiveCamera` and `LivePicture` in `core/` - every rule of the live camera and its picture sums, tested without a phone. `LiveCamera` alone holds the camera, the
  microphone and the sending, so they end together. `PhoneCamera`, `PhoneEar`, `PhoneSenses` and `LiveFront` in `app/` only pass Android's own calls on; there is no
  camera library. The app's tests replace a few Android classes with small stand-ins (`app/src/test/kotlin/android`). `InPageWindows` draws the app's dialogs, sheets and menus inside the page while the camera is on, so
  losing the window's focus always means something outside Arty; a new dialog has to go through it.
- `Connection.kt` - where the app finds Arty: the Keystore-encrypted details saved by `SetupActivity` when there are
  any, otherwise the personal build's built-in ones.
- Chat turns run as brain jobs that the app polls, because Cloudflare ends any request that waits more than 100
  seconds. The wait rides out a dropped connection, 429, 500, 502 to 504 and Cloudflare's 520 to 530 (`ChatWait`).
  On another Wi-Fi, where the server can't prove it's your Arty, or while the access page refuses the phone, the
  reason shows and the wait goes on, for up to the hour the brain keeps an answer.
- `ui/Theme.kt` and `ui/Controls.kt` - the look shared with starfire.ai: colour, shape and motion tokens, and the buttons, fields, cards
  and list arrivals every screen shares. Motion stops when the phone's animations are turned off.
- `design/` - the Arty logo source and icon previews. Fonts are IBM Plex Sans and Mono (SIL Open Font License).
- Toolchain: Gradle 8.10.2, AGP 8.7.3, Kotlin 2.0.21, JDK 21, compileSdk and targetSdk 35, minSdk 28.

## New Versions

The app checks for a newer version shortly after it starts and then once a day. The shareable build asks GitHub for the latest Arty release and compares its tag; the personal build reads the list of builds at `/download/manifest.json` on the Arty site it was built for (`arty.baseUrl` in `~/.arty-android.properties`). When a newer version is out, a notice above the tabs says so with a button that opens the release or download page in your browser; nothing is downloaded for you. Dismiss it and it stays away until the next version. Turn it off with **Tell me about new versions** in the chat screen's speaker menu.

**Only answer when sure**, in the same menu, is off by default. Switch it on and tap the line under it to pick how sure Arty must be, from 50% to 95% in steps of 5 (80% to start with). Each message then carries that percentage, and when Arty is less sure of a factual answer it says so and offers to look it up instead. Answers from a search or another tool carry their source and are never held back. The choice is kept on the phone.

## Tested On

- Realme RMX5085 on Android 16 - the personal release build, through the Cloudflare tunnel.
- The shareable build's first-launch setup on the Android emulator (Android 15, API 35).
- Built on Debian 13 (trixie) with JDK 21.

## Revoking Access

If a phone with the app is lost: delete its service token in Cloudflare Zero Trust > Access controls > Service credentials,
and/or rotate `ARTY_API_KEY` in `/srv/ai/secrets/brain.env` on the brain. A shareable install then just asks for the
new details; the personal build needs rebuilding with them, or a new code scanned under **Brain connection**.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.

The IBM Plex fonts are under the SIL Open Font License.
