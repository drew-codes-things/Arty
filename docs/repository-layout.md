[Arty](../README.md) / [Docs](README.md)

# What's In the Repository

| Folder | What it is |
|---|---|
| `brain/`, `mcp/`, `hub/`, `bin/`, `services/` (`own-account/` holds the locks for a brain that isn't root, `optional/` what no deploy installs), `tests/` | The brain - persona, memory, the model and tool loop, tasks, schedules, briefings, the Arty API, its MCP tool servers, the tool hub that runs them and the [key proxy](keys.md#the-key-proxy) (the [README](../README.md) and these docs) |
| `install/` | [The easy way](easy-install.md) to install the brain: the installer for Debian, Ubuntu and Fedora, its parts for macOS and Windows, and the Docker files |
| `imagegen/` | The picture service: draws beside the main model and checks every wish and every finished picture ([making pictures](image-making.md)) |
| [`arty-pc/`](../arty-pc/) | Scripts for Arty's own computer - its browser agent, terminal, document reader and desktop look |
| [`apps/desktop/`](../apps/desktop/) | Arty Desktop - voice, a small window and hands on your Linux PC, with the AppImage in `release/` |
| [`apps/android/`](../apps/android/) | Arty for Android - chat, Updates, tasks, schedules and memory, with the APKs in `release/` |
| [`apps/ios-native/`](../apps/ios-native/) | Arty for iPhone - the app itself, built on a Mac |
| [`apps/ios/`](../apps/ios/) | The pages the iPhone app carries inside it. Arty Desktop's settings pages are made from some of them |
| [`apps/start/`](../apps/start/) | The start page the brain serves at `/start`, and the page that replaces the earlier web app at `/ios/` |
| `apps/authorise/` | The page that approves a new computer's sign-in, served by the brain at `/authorise` |
| [`apps/artybox/`](../apps/artybox/) | Build script for [ArtyBox](https://github.com/drew-codes-things/ArtyBox), the animated-character web client the brain serves at `/artybox/` (its own repository) |
| [`apps/beta/quest/`](../apps/beta/quest/) | **Beta.** Arty for Quest 3 and 3S, your own virtual reality AI - an orb and panels in passthrough, talking through the voice server |
| [**Arty CLI**](https://github.com/drew-codes-things/ArtyCode) | Arty in your terminal on Linux and Windows, its own repository (ArtyCode): reads, edits and runs code in your project, asking first. Runs on your Arty; `arty` starts it |
| [`voice/`](../voice/) | The room mic and speakers hub, and the "Hey Arty" voice assistant |
| [`extensions/gmail/`](../extensions/gmail/) | Chrome extension that lets Arty's PC read your Gmail |
| [`extensions/home-assistant/`](../extensions/home-assistant/) | Home Assistant custom component that lets its voice devices talk to Arty |
| [`extensions/browser/`](../extensions/browser/) | Browser extension (Chrome, Edge, Brave, Chromium, Firefox; Opera and Vivaldi from the unreleased 1.6) that lets Arty Desktop use your own browser |
| [`chat-bots/telegram/`](../chat-bots/telegram/), [`chat-bots/discord/`](../chat-bots/discord/) | Arty on Telegram and Discord, owner-only unless group memory is on in a group |
| `tools/` | Tools you run by hand: the [private test room](private-room.md), which checks Arty's part in a shared chat room on this machine only |
| [`chat-bots/whatsapp/`](../chat-bots/whatsapp/) | Arty on WhatsApp, off until set up; other people only after you allow their pairing code |
| `chat-bots/shared/` | What the chat bots have in common; `deploy.sh` copies it beside each bot |
| `doclib/` | The docs library: official documentation (Python, MDN, Node.js, Rust, Go, Java, C# from Microsoft's .NET docs, PostgreSQL, Docker, Git, Linux man pages, Proxmox, Debian and more) downloaded into a local search index that coding answers read first, and public security reference text (OWASP, MITRE ATT&CK and CWE, NVD, CISA) for security questions |
| `code-runner/` | The code runner: a small container that runs the code in Arty's coding answers in a fresh sandbox (no network, capped time and memory) so Arty can fix real errors before it answers |
| [`docs/`](README.md) | [The Arty API](API.md), [linking everything through Cloudflare](cloudflare.md), [connecting a phone](connecting-a-phone.md) and [connecting a Quest headset](connecting-a-headset.md), plus the guides listed in the [index](README.md) |

The beta apps are built and unit-tested. Arty for Quest has run on a real headset (it connects and shows its panels) but not every feature has been tried.
Arty CLI's Windows installer has been run on Windows 10 (PowerShell 5.1).
