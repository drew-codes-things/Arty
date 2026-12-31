<div align="center">

<img src="docs/arty-banner.png" alt="Arty Desktop and Arty for iPhone" width="100%">

# Arty

**A self-hosted AI assistant that lives on your own homelab - talk to it from your PC, your phone, Telegram or Discord, and let it work on a computer of its own.**

[![Release](https://img.shields.io/github/v/release/drew-codes-things/Arty?style=flat-square&label=release)](https://github.com/drew-codes-things/Arty/releases/latest)
[![Python](https://img.shields.io/badge/python-3.13-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![ArtyEngine](https://img.shields.io/badge/ArtyEngine-local%20models-000000?style=flat-square)](https://github.com/drew-codes-things/ArtyEngine)
[![Kotlin](https://img.shields.io/badge/kotlin-android-7F52FF?style=flat-square&logo=kotlin&logoColor=white)](https://kotlinlang.org/)
[![Electron](https://img.shields.io/badge/electron-desktop-47848F?style=flat-square&logo=electron&logoColor=white)](https://www.electronjs.org/)
[![Proxmox](https://img.shields.io/badge/proxmox-VE%209-E57000?style=flat-square&logo=proxmox&logoColor=white)](https://www.proxmox.com/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](LICENSE)

</div>

---

## Contents

- [What Arty is](#what-arty-is)
- [The parts](#the-parts)
- [Download](#download)
- [Quick start](#quick-start)
- [What it can do](#what-it-can-do)
- [Limitations](#limitations)
- [Documentation](#documentation)
- [License](#license)

---

## What Arty is

Arty is a personal assistant that runs on your own hardware - the models, its memory, your chats and its tools are at
home, and an [online model](docs/online-models.md) only answers if you add one. It's calm, practical and a bit dry, and it
actually does things rather than explaining how you could: it checks your servers, reads your email and sends one after your
yes, keeps reminders and deadlines, sends a morning or evening briefing if you ask for one, and with the full
setup searches the web through your own search server and has its own virtual machine to browse and work on.

The brain runs one main model (the `model` setting in `brain.json`) on ArtyEngine, Arty's own model server, or on another
engine with an OpenAI-style address. Any model
that supports tool calling works, so you pick one that fits your GPU: it was built and tested on a 12 GB card, and
[Requirements](docs/setup.md#requirements) covers smaller and bigger ones. Everything else - the desktop app, the phone apps, the
voice assistant, the chat bots - talks to it through one API. Every app asks for your own server's address on first
start, so nothing is tied to anyone else's homelab.

This repository is the brain, with everything that connects to it in its own folder. Each part has its own README
covering how to install it, how to use it, and what it's been run and tested on. How the parts fit together:
[how Arty works](docs/how-it-works.md).

---

## The parts

| Part | What it is | Status |
|---|---|---|
| [Brain](docs/setup.md) (`brain/`, `mcp/`, `bin/`, `services/`) | Persona, memory, the model and tool loop, tasks, schedules, briefings, the Arty API and its MCP tool servers | Installed from this repository |
| [Arty Desktop](apps/desktop/README.md) for Linux | Voice, a small window and hands on your Linux PC | Released: AppImage |
| [Arty Desktop](apps/desktop/README.md) for Windows | The same app for Windows 10 and 11 | Released: installer |
| [Arty Desktop](apps/desktop/README.md#macos) for Mac | The same app for Intel Macs and Apple Silicon, tried on an Intel Mac only | Built from source, on a Mac |
| [Arty for Android](apps/android/README.md) | Chat, Updates, tasks, schedules and memory | Released: APK |
| [Arty for iPhone](apps/ios-native/README.md) | Chat, calls, Updates, tasks, schedules and memory, for iOS 16 and later. Not compiled or tried on an iPhone yet | Built from source, on a Mac |
| [Arty for your browser](extensions/browser/README.md) | Lets Arty Desktop use your own browser (Chrome, Edge, Brave, Chromium, Firefox) | Released: 1.8 |
| [Arty for Quest](apps/beta/quest/README.md) | **Beta.** Your own virtual reality AI, an orb and panels in passthrough | Built from source |
| [Arty CLI](https://github.com/drew-codes-things/ArtyCode) | Arty in your terminal on Linux and Windows, its own repository (ArtyCode) | Own repository |
| [ArtyBox](https://github.com/drew-codes-things/ArtyBox) | Talk with Arty through an animated character in your browser, served by the brain at `/artybox/`; its own repository (ArtyBox), built with [`apps/artybox/`](apps/artybox/README.md) | Own repository |
| [Voice](voice/README.md) | The room mic and speakers hub, and the "Hey Arty" voice assistant | Installed from this repository |
| [Telegram](chat-bots/telegram/README.md) and [Discord](chat-bots/discord/README.md) bots | Arty in chat apps, owner-only unless group memory is on in a group | Installed from this repository |
| [WhatsApp](chat-bots/whatsapp/README.md) bot | Off until you set it up; other people only after you allow their pairing code | Installed from this repository, not yet tried with a real account |
| [Arty's PC](arty-pc/README.md) | Scripts for Arty's own computer: its browser agent, terminal, document reader and desktop look | Installed from this repository |
| [Gmail Reader](extensions/gmail/README.md) | Chrome extension that lets Arty's PC read your Gmail | Installed from this repository |
| [Arty for Home Assistant](extensions/home-assistant/README.md) | Custom component that lets Home Assistant voice devices talk to Arty | Installed from this repository |
| `doclib/` and `code-runner/` | The docs library and the sandboxed code runner behind checked coding answers | Installed from this repository |

The beta apps are built and unit-tested. Arty for Quest has run on a real headset (it connects and shows its panels) but not every feature has been tried.
Arty CLI's Windows installer has been run on Windows 10 (PowerShell 5.1).

Every folder, with what it holds: [what is in the repository](docs/repository-layout.md). Arty, Arty CLI and starfire.ai work
together: [how to link them](docs/arty-cli-and-starfire.md).

---

## Download

Everything to install is on the [Releases](../../releases) page. The latest release is **Arty 1.9.1**, a server update
([release notes](docs/release-notes-2026-12-12-1.9.1.md)); the apps are still the 1.9.0 builds
([1.9.0 notes](docs/release-notes-2026-12-10-1.9.0.md)):

| Download | What it is |
|---|---|
| `Arty-1.9.0-x86_64.AppImage` | [Arty Desktop](apps/desktop/README.md) for Linux |
| `Arty-Setup-1.9.0.exe` | [Arty Desktop](apps/desktop/README.md) for Windows 10 and 11 |
| `Arty-1.9.0.apk` | [Arty for Android](apps/android/README.md), which asks for your server on first start |
| `Arty-Browser-Extension-1.8.zip` | [Arty for your browser](extensions/browser/README.md) for Chrome, Edge, Brave and Chromium: unzip it, then **Load unpacked** |
| `Arty-Browser-Extension-1.8.xpi` | The same extension for Firefox, not signed by Mozilla (see its README) |

> **On Linux, Arty Desktop works properly on Debian 13 with KDE Plasma. On Windows it targets Windows 10 and 11, and the installer is not code-signed, so SmartScreen asks you to confirm.**

There is no Mac file in this release. `apps/desktop/build-app-mac.sh` builds `Arty-<version>-x64.dmg` on an Intel Mac and
`Arty-<version>-arm64.dmg` on an Apple Silicon one, and the download pages offer them once they are in
the release folder. The app was tried on an Intel Mac, not on Apple Silicon, and it isn't notarised:
[how to open it](apps/desktop/README.md#macos).

The [iPhone app](apps/ios-native/README.md) is built from source on a Mac. The Quest app is built from source while it's
in beta. Your own brain serves a [start page](docs/easy-install.md#the-start-page) at `/start`: ask a test question there and see how to connect each app. The brain itself is installed from this repository (see the quick start).

**New in 1.6.0:** Arty Desktop 1.6.0 and the browser extension 1.7 let Arty use a named browser ("open the BBC in
Firefox"), add Opera and Vivaldi, connect browsers and starfire Desktop without a code, give Arty a browser of its own,
let it control the screen when you turn that on (asking before every message it sends), and help with general
quizzes. The pages that describe them:
[Arty's own browser, screen control and quizzes](docs/desktop-control.md) and
[Linking Arty Desktop to starfire Desktop](docs/desktop-starfire-link.md).

Earlier release notes: [all releases](docs/README.md#release-notes).

---

## Quick start

**Only the brain, on an ordinary Linux machine, a Mac or Windows, or in Docker:** one command, `sudo ./install/install.sh` on Linux and
macOS, then a few setup pages in your browser. See [installing Arty the easy way](docs/easy-install.md).

**Everything, on your own homelab:** you need a Proxmox VE 9 host, a Debian 13 container for the brain with a GPU passed through (built and tested on an
NVIDIA RTX 3060 with 12 GB) and a Debian 13 VM with XFCE for Arty's own PC. The full list is in
[requirements](docs/setup.md#requirements). Then, in this order:

1. [Install the software](docs/setup.md#1-install-the-software-in-the-brains-container) in the brain's container: Python, Node, Docker, [ArtyEngine](https://github.com/drew-codes-things/ArtyEngine), the models and the tool hub.
2. [Make the folders and keys](docs/setup.md#2-folders-and-keys) the brain reads its secrets from.
3. [Make it yours](docs/setup.md#3-make-it-yours): your name, town, time zone and GPU size in `brain/brain.json`, `brain/persona.md` and `mcp/tool-hub.json`.
4. [Provision](docs/setup.md#4-provision): copy `hosts.env.example` to `hosts.env`, put your own addresses in it, run `./provision.sh`.
5. [Deploy](docs/setup.md#5-deploy): `CT=104 ./deploy.sh`, again after every change.
6. [Arty's PC](docs/setup.md#6-artys-pc): sign its browser in to the sites it should use.
7. [Your devices](docs/setup.md#7-your-devices): install the desktop, Android or iPhone app and connect it ([phone setup](docs/connecting-a-phone.md); away from home, [Cloudflare](docs/cloudflare.md)).
8. [Optional](docs/setup.md#8-optional): voice, the chat bots, the code runner and the homelab tools.

Every address is a setting and none is built in: [your own servers](docs/setup.md#your-own-servers).
Once it runs, [using Arty](docs/using-arty.md) covers models, pictures, approvals, documents and memory.

---

## What it can do

- **Local models** - runs on ArtyEngine on your own GPU; switch models with one command or by asking.
- **Real actions, checked in code** - email, calendar, reminders, deadlines, dates, sums, units, currency and server
  status are handled by code before the model sees them, so the model answers from real results.
- **Honesty check** - a reply that claims it did something when no tool ran (or every tool failed) is replaced with
  what really happened.
- **Unknowable-question gate** - lottery numbers, coin flips, matches still to come, tomorrow's prices or what
  someone privately thinks get a labelled guess, never a definite call, and no bet, buy or other step is taken on
  them, whatever a tip on screen says. Short follow-ups such as "yes, do it" stay held. It reads English
  questions only.
- **Fact check** - a question that hangs on a name, number, date, price or place is looked up on the web before the
  answer, however sure the model sounds, and what the reply then says is compared with what was found. A claim the
  source contradicts is corrected with the source's own words, and one no source backs is marked as not checked.
  Chat, opinions, writing, code, sums and your own things skip it as far as Arty recognises them; what is left goes out as a web search.
- **Briefings** - a morning or evening summary, once you ask for one, built from your real servers, weather, calendar, reminders,
  deadlines and email.
- **Your home** - reads and changes the [Home Assistant](docs/acting-in-your-apps.md#home-assistant) devices you tick in the
  app, after your yes; a lock, garage door, alarm or oven needs a second tick and still asks every time. Home Assistant's own voice
  devices can [talk to Arty](extensions/home-assistant/README.md) too.
- **Digests** - a regular newsletter on topics you pick, each point with its link. Needs web search (full setup); none
  comes until you [ask for one](docs/background-jobs.md#digests).
- **Check-ins** - Arty starts a chat with one question at a time you pick; none until you
  [ask](docs/background-jobs.md#check-ins).
- **Voice notes** - a bedtime story, guided breathing or memo recorded in Arty's voice. Does nothing until a
  [speaking voice](docs/API.md#voice-notes) is set up.
- **Live camera** - Arty sees through your phone camera or webcam while you talk, with a Stop button. Needs a model that
  can see; off until you switch it on, and [not yet tried with a real camera](docs/live-camera.md).
- **Take over Arty's PC** - use its mouse and keyboard from the phone apps or Arty Desktop. Full setup only; off until
  [switched on](docs/using-arty.md#taking-over-artys-own-pc), and not yet tried on a real PC.
- **Plugins** - tools and skills somebody else made, added from a file after you see what they may do. Off until switched
  on; their tools need the code runner, and only the iPhone has [the page](docs/plugins.md).
- **Its own PC** (full setup only) - a Debian + XFCE virtual machine with a visible browser, a shared terminal you can watch and a
  searchable document library.
- **Approvals** - an email, a message Arty worded itself, a buying or deleting click on a website, a change to the homelab
  and new software on Arty's PC wait for your Approve / Deny. A message goes without a question only when it is exactly what you typed.
  Your own notes and lists change when you ask, without a card ([the rules](docs/using-arty.md)).
- **Everywhere** - desktop app, Android, iPhone and Quest (beta), voice, Telegram and Discord, all sharing one memory.

The whole list, including checked coding answers, safe browsing and starfire.ai: [features](docs/features.md).

---

## Limitations

It can still be wrong outside the things handled in code, so check anything important. It writes about 76 to 85 tokens a
second with the Bonsai 2.5 27B main on an RTX 3060, keeps 32,768 tokens of context in a chat, runs one model on the GPU at a time, needs the home
network for most things, and is built for a single owner. It sends an email only after your yes, and a sent one can't be
taken back. The details: [limitations](docs/limitations.md).

**Model tiers:** a model that hasn't passed Arty's check-up on your server asks before every step that changes something and gets
fewer tools, whatever its size; one that does very badly only chats ([the tiers](docs/limitations.md)). Arty now runs on
Bonsai 2.5 27B PTQ1 (`bonsai2.5-27b-ptq1:latest`, a ternary build and the main model for chat, code and pictures),
with the Qwen3.8 27B Q2 (`qwen3.8-27b-q2:latest`) and the Qwen3.6 35B (`qwen3.6-35b-moe-a3b-iq4xs:latest`) run only
when you pick them. It was first tested with `qwen3:14b` as the main model and `mimo-v2.6:9b` for code and pictures. No model is immune
to a cleverly worded page or email, which is why Arty's approval checks stay on whichever model you use.

---

## Documentation

| | |
|---|---|
| [Setting up Arty](docs/setup.md) | Requirements, installing, provisioning, deploying, your own servers |
| [Using Arty](docs/using-arty.md) | Models, pictures, approvals, documents, memory, safety |
| [The Arty API](docs/API.md) | Every route for your own apps and code |
| [Connecting a phone](docs/connecting-a-phone.md), [a Quest headset](docs/connecting-a-headset.md) and [Cloudflare](docs/cloudflare.md) | Reaching Arty from your devices, and from away from home |
| [Where Arty stands](docs/product.md) | Who it is for, what it needs and what is missing today |
| [Everything else](docs/README.md) | How it works, features, limitations, tested on, trust boundary, release notes |

---

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](LICENSE) and [NOTICE](NOTICE). You
can use, change and share Arty, including commercially; if you share it or anything built from it, keep the LICENSE and
NOTICE files, which credit Arty's author, and say what you changed.

The parts of Arty Desktop adapted from MIT-licensed projects stay under MIT, see
[apps/desktop/NOTICE](apps/desktop/NOTICE).

Made by [drew-codes-things](https://github.com/drew-codes-things)
