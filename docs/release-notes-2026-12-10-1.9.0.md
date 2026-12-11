# Arty 1.9.0 release notes

Arty 1.9.0 adds a 10 second undo for sends and deletes, tells you when the GPU is busy and offers to answer later, lets you rate replies and look through what Arty remembers, and opens ArtyBox from the apps. It also makes reminders and the late "yes" check read the day a message was written, keeps follow-ups straighter, and makes the safety checks on messages and replies stricter. Builds for Linux, Windows and Android are attached.

## Changes you'll notice

- **Undo for sends and deletes.** Outward sends (email, Gmail) and deletes (calendar events, notes, lists, jobs, memories) wait 10 seconds after the message check and any approval before they run. The reply ends with "Sending in 10 s, say undo to stop." and an undo bar shows in Arty Desktop, Arty for Android and the iPhone app. Undo in a chat only touches that conversation's pending actions, and a send cut off by a restart is reported as maybe done.
- **Busy GPU, and answering later.** Arty says when a reply will be slow, why, and roughly for how long. While the GPU is busy a question that needs the model gets an offer to answer later: "yes" queues it, "now" or "no" answers it straight away. Queued answers use look-up tools only, and requests that would change something are never queued. The apps show a wait note and a Later list.
- **Rate replies.** Thumbs up or down on a reply. The good ones can be exported as training data; replies from remote models stay out of the export.
- **Memory pages.** A paged list of what Arty remembers, a "forget the last few minutes" control, and a recent memory page in Arty Desktop, Arty for Android and the iPhone app. Facts learned in a window you forget are forgotten too.
- **ArtyBox.** The brain serves ArtyBox at /artybox/, the desktop tray menu opens it in its own window, and the iPhone and Android More screens link to it. The key goes in request headers, never in the address. ArtyBox ships two freely licensed default characters, pinned by path and sha256; with no character of your own set up, the brain serves the default (avatars/default.vrm) at /v1/artybox/character. Your own characters are never bundled, and every character is served only under /v1/ with your key.
- **ArtyBox characters.** Point ARTYBOX_VRM_DIR at a folder of .vrm files and the brain lists them at /v1/artybox/characters and serves each one by an id it makes itself. When the folder holds more than one, ArtyBox shows a Character picker and remembers the choice on the device. Arty Desktop's ArtyBox window loads characters up to 256 MB; phones, the iPhone app and browsers load up to 64 MB and list bigger ones as too big for this device.
- **Talk to ArtyBox on Android.** Hold the talk button to speak. Arty for Android listens with its own speech recogniser and asks for the microphone only when you first press talk; the microphone is granted to the ArtyBox page and nothing else.
- **Warmer chat on Android.** The chat screen is restyled: each reply's head shows the avatar, model and time in one row, the message box is one raised card, and messages have more room.
- **Follow, resend or stop a turn from another device.** A turn sent with a turn id can be followed, sent again or stopped from any of your devices (GET /v1/chat/turns/{id} and POST /v1/chat/turns/{id}/stop). Sending a turn again never repeats an action that already ran; the model is told what ran instead. A stopped turn stays stopped and hands back only the text before the stop, and the Undo button on a held send works from any of your devices.
- **Times and reminders.** The apps send when each message was written, and reminders and the late-"yes" check read "tomorrow" from the day the message was sent. A late "yes" to something whose time has passed is stopped rather than acted on. A reminder that falls due mid-answer waits for the answer, and a missed one-off notice is kept until you can be told.
- **Follow-ups and study.** Arty asks how an exam or interview went once it is over, offers spaced study sessions when you give an exam date (once, and only after a real offer and a yes), offers a revision plan for your own exam, and has a weekly recap that says what failed and what was learned.
- **Server alerts are off until asked for.** They are kept and shown when you ask, not pushed.
- **Tone.** Typed phone chats read like texting and spoken ones like talking. Answers get shorter and gentler after "I'm tired" or "stressed". The first chat after a long gap starts fresh.
- **Models.** The shipped main is the Bonsai 2.5 27B PTQ1 build. Short model names come from a list in the settings, "the main one", "the default" and "the remote one" each name that model, and a misspelt answer to "Which one did you mean" is accepted when it is one or two edits away. Unfiltered and private models always need their exact name.
- **Instant or Thinking.** A switch beside the message box in Arty Desktop, Arty for Android and the iPhone app picks quick answers or step-by-step thinking. It starts on Instant and is remembered on the device. Thinking still turns off once a reply reads anything from outside: the web, email, your calendar, a look at your screen, a command's output, or any tool other than a short trusted list (the clock, the calculators, and saving a note, deadline or revision card). On the desktop, Look, Explain what I copied, calls, the wake word and the come-back greetings always answer as Instant, and so do calls in Arty for Android, so speech stays quick.
- **Wake the PC.** The server can wake your PC with wake-on-LAN.
- **Voice.** Hearing words help speech recognition (names only, never a digit), speech gets a soft acknowledgement while Arty thinks (none on headset sessions), and Arty's speed and pitch follow punctuation and wording. The command speech model loads when needed and unloads when idle, and a command model that can't load stops start-up.
- **Arty Desktop.** A restore point is made before Arty changes a file, with an undo card in the chat. Window listing and activation work on KDE Wayland without kdotool, a locked or dark screen is said plainly and typing and keys are refused there, and the front-window check fails closed.

## Safety and honesty

- **Messages only in your words.** A message is sent without a card only when it is what you typed or asked for; otherwise Arty confirms the exact text first. The send check is stricter about tool names, repeated words and attached files.
- **Content screen.** The screen on requests and replies reads scrambled, spaced, hyphenated and flattened text, stays linear on long runs, and ends a stream that reaches a stop instead of sending the rest. Added in the same work: it reads replies in sentences, including the last one, and ends the whole turn on a stop, add-on turns included.
- **Claim receipts.** Replies that say something was done are checked against what the tools did, keyed by action and paired by call, including after a partial failure. Done reports that offer a dated follow-up are kept.
- **Private set-up text.** Spelled-out stretches of the private set-up are held back and the screen reads framed words and near copies of sent text.
- **PC model.** The PC model reservation is released when its session stops renewing, and a lossy but moving PC link is kept alive and judged by bytes moving, not by an open socket.
- **Own apps.** Self-hosted apps listed by address are refused in every spelling of it for the page reader.
- **Coursework.** An essay ask keeps card and quiz tools only when it names them.

## Versions

| App | Version |
|---|---|
| Arty Desktop | 1.9.0 |
| Arty for Android | 1.9.0 (build 17) |
| iPhone app | 1.9.0 |
| Browser extension | 1.8 (unchanged) |
| Gmail reader | 1.6 (unchanged) |
| Quest app | 1.2 (build 3, unchanged) |

## Upgrading

Install Arty Desktop 1.9.0 and Arty for Android 1.9.0. The iPhone app arrives with the brain. The browser extension, the Gmail reader and the Quest app have no new version. Older apps keep working with this brain, but the undo bar, the wait note, the Later list, the memory page, the thumbs and the ArtyBox link need the new apps.

## Downloads

These are the shareable builds: they hold no server address or key, so you enter your own on first start.

| File | sha256 |
|---|---|
| Arty-1.9.0-x86_64.AppImage | `a81c1f97b11c79e0e538d19050dd4992fb8e2e00040e7686d3cb741d1916c434` |
| Arty-Setup-1.9.0.exe | `4a536e3f87fc37cb32f994b886ad56ffdb9cedbafbd858275945ca3ad82a2647` |
| Arty-1.9.0.apk | `f6a1f5f04b8be9f6233617f4f52ed08b1a70653e4898a2c940c04f543423ea39` |
| Arty-Browser-Extension-1.8.zip (load unpacked after unzipping) | `8850af5efa96513e55d4641a508ca4c5c01a20cd4b63d464440da32bac15d1ad` |
| Arty-Browser-Extension-1.8.xpi (unsigned, Firefox ESR, Developer Edition or Nightly with `xpinstall.signatures.required` off) | `8850af5efa96513e55d4641a508ca4c5c01a20cd4b63d464440da32bac15d1ad` |

`SHA256SUMS.txt` is attached too.
