[Arty](../README.md) / [Docs](README.md)

# Setting Up Arty

Everything to install the brain and connect your devices, in order. The short version is in the
[README](../README.md#quick-start). No Proxmox, or only the brain? Use [the easy way](easy-install.md).

- [Requirements](#requirements)
- [Setup](#setup): [1. Install the software](#1-install-the-software-in-the-brains-container), [2. Folders and keys](#2-folders-and-keys), [3. Make it yours](#3-make-it-yours), [4. Provision](#4-provision), [5. Deploy](#5-deploy), [6. Arty's PC](#6-artys-pc), [7. Your devices](#7-your-devices), [8. Optional](#8-optional)
- [Backups](#backups)
- [Its Own Account](#its-own-account)
- [The Engine's Key](#the-engines-key)
- [Your Own Servers](#your-own-servers)

## Requirements

- **A Proxmox VE 9 host.** `provision.sh` and `deploy.sh` drive it over SSH with `pct` and `qm`.
- **A Debian 13 LXC container for the brain** with nesting on (SearXNG runs in Docker inside it), about 6 GB of RAM
  and a GPU passed through. Built and tested on an NVIDIA RTX 3060 (12 GB), which now runs Bonsai 2.5 27B PTQ1
  (`bonsai2.5-27b-ptq1:latest`, on the engine's `ptq` runtime) as the main model. An AMD card is
  handed over too, but that path is untested (see [Provision](#4-provision)). A smaller card runs a
  smaller model with fewer tools per request; what a model may do without asking depends on its tier, not its size (see
  [Which model](#which-model)). A bigger card can run a bigger model: any model that supports tool
  calling works as the main model, and `tool_budget_by_size` in `brain/brain.json` sets how many tools each size is shown
  at once. A 27B to 32B model at 4-bit, such as `qwen3:32b`, needs roughly 20 GB of VRAM, so a 24 GB card.
  Tested as the main model on the 12 GB card: `qwen3:14b` first, then Qwen3.6 35B, now Bonsai 2.5 27B PTQ1. Set `vram_budget_mb` in `brain/brain.json` to a little under your card's memory
  (11500, the default, suits 12 GB; about 23000 suits 24 GB): before a picture or a handed-off job loads a second
  model, Arty unloads the others if together they would go over it.
- **A Debian 13 VM with XFCE for Arty's own PC** - its browser, Gmail window, terminal and document library.
- **SSH from the machine you deploy from** to the Proxmox host as root (the SSH host name in `PROXMOX`, `proxmox` by
  default) and to Arty's PC (`DESKTOP`, `ai@<its address>`).
- Optional: Uptime Kuma, Nextcloud, PufferPanel and a media server for the homelab tools, a Cloudflare tunnel for the phone apps away
  from home, and a USB mic and speakers on the host for the voice assistant.

---

## Setup

Set it up in this order. Steps 1 to 3 happen inside the brain's container (`pct enter <id>` on the host); the rest
run from the machine you cloned this repository to.

### 1. Install the software in the brain's container

```bash
apt update
apt install -y python3 python3-venv python3-requests pipx nodejs npm jq curl openssl docker.io
```

Install [ArtyEngine](https://github.com/drew-codes-things/ArtyEngine) as its README says, with its models in
`/srv/ai/arty-engine/models`, listening on `127.0.0.1:11438`. Then download the models through it (once `deploy.sh` has
run, `ai-pull <model> --from hf.co/<owner>/<repo>:<quant>` does the same). The shipped `brain.json` names
`bonsai2.5-27b-ptq1` as the main model for chat, code and pictures (a PTQ1_0 build, so it runs on the engine's `ptq`
runtime, which ArtyEngine's install guide adds), and the document library searches with
`nomic-embed-text`. Pick a GGUF build of each on Hugging Face and install it under that name by giving its download
name as `source`, or install the main model you prefer and put its name in `model`, `coding_model` and `vision_model`
in `brain.json`. A GGUF pulled by its `hf.co/<owner>/<repo>:<quant>` name alone is served under a short name read
from the file, such as `qwen3-8b-q4km`, and its download name keeps answering. `provision.sh` pulls the embedding model
for you when `EMBEDDING_SOURCE=hf.co/<owner>/<repo>:<quant>` is set.

```bash
engine=http://127.0.0.1:11438
curl -fsS $engine/api/pull -d '{"model": "bonsai2.5-27b-ptq1", "source": "hf.co/<owner>/<repo>:<quant>", "stream": false}'
curl -fsS $engine/api/pull -d '{"model": "nomic-embed-text", "source": "hf.co/<owner>/<repo>:<quant>", "stream": false}'
```

#### Which model

ArtyEngine can name a model that fits the card and memory it finds, with the reason. It downloads and changes nothing:

```bash
curl -fsS -X POST $engine/api/suggest -H 'Content-Type: application/json' -d '{}' | jq -r '.suggested.model, .why'
```

`provision.sh` asks the same question and prints the answer. Where the engine isn't there or is too old to answer, it goes
by the card's memory (or the container's, without a card) and says so. It never downloads the model it names.

Whatever you pick starts in the careful tier, where Arty asks before every step that changes something, until it passes the
check-up. A model too weak for tools, as some under 2 billion parameters are, becomes chat only. Say "run the model check-up" once Arty runs; switching the main model starts one by itself, and so does an update, once Arty is idle. What each tier can
do, what it asks and what was tested is in [one table](limitations.md).

The tool hub and its MCP servers:

```bash
export PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin
pipx install mcp-server-fetch
pipx install mcp-server-time
npm install -g @modelcontextprotocol/server-memory @modelcontextprotocol/server-sequential-thinking
python3 -m venv /opt/ai-mcp && /opt/ai-mcp/bin/pip install "mcp==1.30.0" cryptography
python3 -m venv /opt/ai-hub && /opt/ai-hub/bin/pip install "mcp==2.3.0"
```

The tool hub (`hub/tool_hub.py`, run from `/opt/ai-hub`) starts every server in `mcp/tool-hub.json` with the official
MCP Python SDK and serves each tool to the brain over HTTP on 127.0.0.1:8000, behind `MCPO_API_KEY`. A server that
dies is started again. Tool servers get only the settings in their `env` plus a basic environment (`PATH`, `HOME`,
`USER`), never the hub's key. The fetch server's page reader needs Node 20 or newer.

### 2. Folders and keys

```bash
mkdir -p /srv/ai/brain/state /srv/ai/mcp /srv/ai/memory/conversations
install -d -m 700 /srv/ai/secrets
( umask 077
  printf 'MCPO_API_KEY=%s\n' "$(openssl rand -hex 24)" > /srv/ai/secrets/mcpo.env
  printf 'BRAIN_API_KEY=%s\n' "$(openssl rand -hex 24)" > /srv/ai/secrets/brain.env )
```

Run this only once. Running it again writes `mcpo.env` and `brain.env` anew: `ARTY_API_KEY` and everything else added to
`brain.env` since is lost, the next `provision.sh` makes another key, and every app then has to be given that one.

`provision.sh` adds the Arty API key (the one the apps use) and the alert token to `brain.env`, and writes them to
`/srv/ai/secrets/arty-api.txt`. Nothing in `/srv/ai/secrets` is ever printed.

### 3. Make it yours

Before the first deploy, in this repository:

| File | Change |
|---|---|
| `brain/brain.json` | `user_name` (what Arty calls you in its notes; it always talks to you as "you"), `weather` (your town and its latitude and longitude), `expiry_watch` (your domains and the sites whose certificates to watch), `vram_budget_mb` (if your GPU isn't 12 GB: a little under its memory in MB) |
| `brain/persona.md` | Who Arty is and how it talks. Add a paragraph about yourself and one or two things you've written so it can match your style |
| `mcp/tool-hub.json` | The time zone in `--local-timezone` |

Then put your server addresses in the files listed in [Your Own Servers](#your-own-servers).

### 4. Provision

Both scripts log in to Arty's PC as the user `ai` over SSH and use `sudo` there without a password. Whoever has this SSH
key or the password of `ai`, and any command Arty runs there, controls the whole machine, so use a virtual machine that is
only for Arty. Make that user first, as
root on the virtual machine's console (skip `adduser` if the installer already made `ai`):

```bash
apt update
apt install -y sudo openssh-server python3-venv
adduser ai
echo 'ai ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/ai
chmod 440 /etc/sudoers.d/ai
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

The last line prints the machine's fingerprint. Then, on the machine you deploy from, copy your SSH key over (make one with
`ssh-keygen` if you have none). Answer yes only if the fingerprint it shows is the one from the console:

```bash
ssh-copy-id ai@192.0.2.14
```

The Proxmox host needs your key as well, for root. The scripts call it `proxmox`: give it that name in your `~/.ssh/config`, or
put `PROXMOX=root@<its address>` in `hosts.env`.

Nothing about your network is built in. Copy `hosts.env.example` to `hosts.env` and put your own addresses in it
(it is read by `provision.sh` and `deploy.sh` and is never committed). The addresses in this guide are examples from
the range reserved for documentation, 192.0.2.0/24: replace them with yours. Then, from this repository:

```bash
cp hosts.env.example hosts.env      # then edit it
CT=104 DESKTOP_VMID=105 TIMEZONE=Europe/London ./provision.sh
```

You can also pass `AI_ADDRESS`, `DESKTOP_ADDRESS`, `HOST_ADDRESS` and `NETWORK` on the command line instead. The
scripts stop and say which one is missing.

It's safe to re-run. It installs the tools on Arty's PC, makes a Proxmox user that can read status everywhere and
snapshot only Arty's PC, starts SearXNG and the HTTPS proxy, sets up the host's daily facts and security watch, picks
the GPU at every boot, suggests a main model that fits (it downloads none), installs the speech-to-text tools and makes the
Arty API key and, if there is none, the [SSH key](keys.md#the-desktop-ssh-key) the tool servers sign in to Arty's PC with.

**AMD cards: untested.** No real AMD card has run this path; it is written and tested against a fake host only.
At every boot `arty-gpu-select` gives the container an NVIDIA card when one is fitted, exactly as before. With no
NVIDIA card but an AMD one (a render node of the amdgpu driver), it passes that card's render node and card node, and
`/dev/kfd` when the host has it, with the container's `render` and `video` group ids (992 and 44 unless
`CT_RENDER_GID` and `CT_VIDEO_GID` say otherwise; `pct exec <ct> -- getent group render video` shows them). Set them
in `/etc/default/arty-gpu-select` on the host (lines such as `CT_RENDER_GID=993`), which the boot run, a run by hand
and provisioning's dry run all read; a value in the environment wins over the file, and a value that is not a number
stops the script. `arty-gpu-select --kind` prints `nvidia`, `amd-rocm`, `amd-vulkan` or `none`, and `--gfx-target`
prints the card's gfx target (such as `gfx1100`) from `/sys/class/kfd`. When the card is AMD, provisioning installs,
in the container, the Vulkan loader and Mesa's Vulkan driver (the fallback when ROCm can't use the card), and with
`/dev/kfd` also AMD's ROCm 10.0 libraries with the card's own kernel package (`rocm[libraries,device-<gfx target>]`,
never a default one; with no readable target it skips this and says so) into `/srv/ai/arty-engine/rocm-10.0`,
without keeping pip's cache, then prints the two library folders to list in ArtyEngine's
`runtimes.rocm.library_path`; a failure there is a warning and the rest goes on. ArtyEngine itself still needs its ROCm or Vulkan runtime build and its config
set by hand: its README, AMD GPUs (untested), covers both, and its `tools/amd-check.sh` checks a machine with an AMD
card.

| Setting | What it does | Leave unset to |
|---|---|---|
| `CT`, `DESKTOP_VMID` | The brain's container and Arty's PC | use 104 and 105 |
| `AI_ADDRESS`, `DESKTOP_ADDRESS` | Their LAN addresses (required) | stop and ask for them |
| `HOST_ADDRESS`, `NETWORK` | The Proxmox host and your LAN, for the security watch (required) | stop and ask for them |
| `HEAL_GUESTS` | Guests Arty may start or restart after you tap Fix (ids, space separated) | give it none |
| `NEXTCLOUD_CT` | The container running Nextcloud in Docker, for Arty's own account | skip it |
| `HOST_FACTS_FILE` | The file on the Proxmox host that the brain's container sees as `/srv/ai/state/host-facts.json` (updates waiting and last backups, for the weekly report) | skip the daily host facts |
| `BACKUP_JOB` | The id of a vzdump job in `/etc/pve/jobs.cfg` to add the brain and Arty's PC to. Nothing else in that job, and no other job, is changed | leave every backup job alone |
| `SET_BACKUP_JOBS` | `no` skips the backup step even when `BACKUP_JOB` is set | add them to `BACKUP_JOB` |
| `TIMEZONE` | The container's time zone | use Europe/London |

Any of these can also go in `hosts.env`.

### 5. Deploy

Before the first deploy, pin the SSH host key of Arty's PC, as `deploy.sh` stops without it, and make the folder it copies the
browser scripts into:

```bash
bin/pin-desktop-host-key
ssh ai@192.0.2.14 mkdir -p .local/browser-agent
```

The first command pins the key you accepted in [Provision](#4-provision) and prints its fingerprint. If it knows no earlier
record of the key, it says so and pins nothing: compare the fingerprint with the one on the console and run it again with
`--trust-fingerprint <fingerprint>`. Do the same after rebuilding the virtual machine. Then:

```bash
CT=104 ./deploy.sh
```

It copies the brain, the tool servers, the iPhone app and the services to the container, the scripts to Arty's PC,
and restarts everything. If your chat bots run in PufferPanel, set
`ARTY_DISCORD_ID`, `ARTY_TELEGRAM_ID` and `ARTY_WHATSAPP_ID` (their PufferPanel server ids) and `PUFFER_DIR` (PufferPanel's servers folder
on the Proxmox host) in `hosts.env`; left empty, the bots are skipped. Run it again after every change.

A local add-on in `brain/local_addon` is deployed on its own with `brain/local_addon/deploy.sh`. When both changed, deploy
the add-on first and the brain straight after it: a new brain with an old add-on fails every chat, while an old brain
with a new add-on only makes the add-on's own models wait. Both scripts say so before they change anything.

`brain/brain.json` is merged into the live one, not copied over it, so settings changed on the server survive:

- A setting the repo file doesn't have (at any depth, such as one model's window under `model_windows`) keeps its
  live value.
- These home-owned settings, which pick or tune models, keep their live value even when the repo file has them:
  `model`, `coding_model`, `vision_model`, `audio_model`, `allow_toolless_models`, `arty_models`, `helper_models`,
  `solo_models` and `manual_rpc_models`. `model_labels`, `model_aliases`, `model_strengths`, `model_windows.num_ctx`
  and `agent_options.models` keep each live entry and take only the repo's entries for models the live file doesn't
  name. `site_grading.enabled` and `check_up_after_update` keep the live value too, so both stay as you switched them.
  `unrestricted_models` is not one of them: the repo's list always wins. `exact_name_words` keeps the live
  list's words and gains every repo word it lacks; a live value that is not a list takes the repo list. An add-on can add its own home-owned
  model settings, one path per line such as `.name.models`, in `brain/local_addon/home-owned-settings.txt`. Each path
  must end in `models`, `model`, `roles` or `exclude` and must not name an approval, permission, safety, tool or
  secret setting; any other line stops the deploy, and the deploy prints the paths it kept. `.one_model` passes this
  check on purpose: it only decides whether coding, pictures and asks to other models stay on the main model, so it
  is a model routing switch, not a safety setting.
- Every other setting both files have takes the repo's value; lists are replaced, not joined.

A model you add to `arty_models` in the repo therefore has to be added to the live file by hand too, and a
setting removed from the repo stays live until you delete it there. The deploy keeps the old live file as
`brain.json.before-deploy` and lists every live value that now takes the repo value, so a reverted edit shows in
its output. If the live file is missing, the repo file is installed as it is; if it exists but isn't a JSON object
(a stray comma, a cut-off write), or `jq` is missing, the deploy stops before installing anything and says why. Keep
private model names in the live file only: the release build refuses a `brain.json` that names them.

It also installs the docs library (`doclib/` in `/srv/ai/doclib`, the `docs-library` service on port 8889, answering
only the container itself and its Docker network) and a timer that refreshes it every Sunday at 04:30. The library
starts empty: build it once with `pct exec 104 -- systemctl start docs-library-refresh`, which downloads the
documentation and builds the index in `/srv/ai/docs-library` (about 750 MB; it downloads nothing while less than 8 GB
is free). Until then coding questions read the web as before, and Arty says that its security library is empty. On a new
server `provision.sh` also adds the library to SearXNG as the `local docs` engine; it leaves an existing `/srv/ai/searxng/settings.yml` alone.

Check it's up:

```bash
pct exec 104 -- systemctl is-active arty-engine tool-hub brain docs-library
pct exec 104 -- cat /srv/ai/secrets/arty-api.txt
```

#### Website grading

Off by default. To let Arty grade a page you name ("grade example.com"), set `"site_grading": {"enabled": true}` in
`brain/brain.json` and deploy. Until then the tool is not offered and the tool hub refuses it. What it does, its limits and
what it never presses are in [Grading a website](website-grading.md).

#### The security sources in the docs library

The same download, index and service also hold the reference text for security questions. Each file is fetched only from
its official address over HTTPS (a redirect to anywhere else is refused), and nothing downloaded is ever run:

| Source | Fetched from | Largest download | Licence |
|---|---|---|---|
| `owasp-cheat-sheets` | `codeload.github.com/OWASP/CheatSheetSeries` | 150 MB | CC BY-SA 4.0, OWASP Foundation and contributors |
| `owasp-top-ten` | `codeload.github.com/OWASP/Top10` | 400 MB | CC BY-SA 4.0, OWASP Foundation and contributors |
| `mitre-attack` | `raw.githubusercontent.com/mitre-attack/attack-stix-data` (Enterprise, STIX) | 200 MB | MITRE ATT&CK terms of use, with their notice |
| `mitre-cwe` | `cwe.mitre.org/data` | 50 MB | MITRE CWE terms of use, with their notice |
| `nvd-<year>`, this year and the four before | `nvd.nist.gov/feeds/json/cve` | 100 MB each | Public domain (NIST) |
| `cisa-kev` | `www.cisa.gov/sites/default/files/feeds` | 30 MB | Public domain (CISA) |

A download that is cut off carries on where it stopped the next time, when the site allows it. A file that is too large or
not in the expected format is thrown away and the copy from before stays. A source that has never arrived is left out of the
index. To fetch only these, name them:

```bash
pct exec 104 -- python3 /srv/ai/doclib/refresh.py --root /srv/ai/docs-library \
  --only owasp-cheat-sheets owasp-top-ten mitre-attack mitre-cwe cisa-kev nvd-2026
```

Each refresh also records when a source was last checked, even when nothing on the site had changed. Arty calls CVE data old
when that check is over 30 days ago, not when the file is.

The library answers security questions at `/search?topic=security`; every other search leaves these entries out, so they
never turn up in coding answers. The licence of each source is stored with it (`/sources`) and shown under the answers.

### 6. Arty's PC

`deploy.sh` also sets up [Arty's browser](../arty-pc/README.md#artys-browser) there, and says what is missing if it can't.
Follow [arty-pc/README.md](../arty-pc/README.md) to sign Arty's browser in to the sites it should use, then install the
[Gmail extension](../extensions/gmail/README.md) in it.

### 7. Your devices

| App | First start |
|---|---|
| [Arty Desktop](../apps/desktop/README.md) | Asks for the brain's address (`http://<AI_ADDRESS>:8081/v1`) and the API key, and optionally the Cloudflare address and Access token. **Connect to another Arty…** in the tray menu changes them |
| [Arty for Android](../apps/android/README.md) | Install `Arty-1.9.0.apk`; it asks for the same details and keeps them encrypted on the phone |
| [Arty for iPhone](../apps/ios-native/README.md) | Build it on a Mac and put it on the iPhone, then scan the link code or type the details. It also approves new computers, and More > **Approved devices** lists and turns them off |
| [Arty for Quest](../apps/beta/quest/README.md) (beta) | Asks for the voice server's headset address and key |
| [Arty CLI](https://github.com/drew-codes-things/ArtyCode) | `./install.sh` (Debian) or `install.ps1` (Windows) from the ArtyCode repository, then `arty login`: an Arty API key, or approving the computer in your browser, on the brain's own page at `/authorise` |
| [Arty for your browser](../extensions/browser/README.md) | Lets Arty Desktop use your own browsers: Chrome, Edge, Brave, Chromium or Firefox. Choosing one by name, and Opera and Vivaldi, need extension 1.6 and Arty Desktop 1.5.9 or newer; pairing without a code needs extension 1.7 and Arty Desktop 1.6.0 |

Away from home, the phone apps need [the Cloudflare link](cloudflare.md). To set a phone up, scan the QR code
from Arty Desktop's tray menu > **Link a phone…**, or type the details in
([connecting-a-phone.md](connecting-a-phone.md)).

### 8. Optional

- The [benchmark](scores.md#benchmark-for-any-assistant) of everyday tasks, honesty and speed, for Arty or any other assistant. It runs only when you start
  it, needs nothing installed, and takes the assistant's address and `BENCHMARK_KEY` from you.
- [Voice](../voice/README.md): the room mic and speakers hub, "Hey Arty", and the Quest headset socket.
- The [Telegram](../chat-bots/telegram/README.md) and [Discord](../chat-bots/discord/README.md) bots.
- The [WhatsApp](../chat-bots/whatsapp/README.md) bot, off until you run `python arty_whatsapp.py setup` beside it. Choose
  the official business platform (Arty can write only within 24 hours of your last message, and WhatsApp's terms restrict
  AI assistants) or linking a spare number like a second screen of WhatsApp, which is **against WhatsApp's terms and can get the
  number banned**, and was never tested with a real number; it asks you to type `yes` first. Strangers get a pairing code and nothing else until you allow them.
- Code checking: make a small Debian container, put its id in `hosts.env` as `RUNNER_CT` (and the brain's as
  `BRAIN_CT` if it isn't 104), and run `code-runner/deploy.sh setup` while it still has internet. Setup ends by putting
  up the firewall (only `AI_ADDRESS` can reach it afterwards; take its gateway away too), and every deploy refuses to
  start the runner without that firewall. Each deploy also makes sure the brain has a `CODE_RUNNER_TOKEN` in
  `/srv/ai/secrets/brain.env` (it creates one the first time, and restarts a running brain whenever the brain runs
  without the saved token) and copies it to the runner's `/etc/code-runner/runner.env`; the runner refuses any check
  without it, and the brain logs a warning at start when `CODE_RUNNER_URL` is set without the token. Set
  `CODE_RUNNER_URL=http://<runner address>:8790` in `/srv/ai/secrets/brain.env` and run `systemctl restart brain`.
  Coding answers then end with a "Sandbox check:" line.
  When an answer shows what its code prints, Arty compares that with what the code really printed in the sandbox and
  fixes the answer if they differ (output that depends on time, randomness or input is left alone).
  A script that reads input or command-line arguments is only fully tested when the question gives an example of that
  input. Without one, the runner runs it with no input and then with a few made-up values, and a stop that only those
  values cause is reported as "couldn't be tested without input" rather than as a pass or a failure. A bug that only
  real input reaches can be missed that way, and now and then a correct script whose library rejects every made-up
  value is failed. Put an example input in the question when you want the whole script checked.
- Homelab tools: put the keys in `/srv/ai/secrets/homelab.env` (Uptime Kuma: `UPTIME_KUMA_API_KEY`, created under
  Settings > API Keys) and run `systemctl restart tool-hub brain`. To keep every key but PufferPanel's
  out of the tools' reach, run `arty-key-proxy on` on the brain's container ([how it works](keys.md#the-key-proxy)).
- Media library (off until you set it up): for a Jellyfin server on your home network, make an API key in its dashboard and
  put `MEDIA_SERVER_URL` and `MEDIA_SERVER_KEY` in `/srv/ai/secrets/homelab.env`. Arty can then say what is new, playing or
  coming up, search the library and say whether the last scan failed. It can also start a library scan, after your Allow. For an
  Overseerr or Jellyseerr request app, add `MEDIA_REQUEST_URL` and `MEDIA_REQUEST_KEY`: Arty can then ask it for one film or a
  whole series, after an Allow card with the title. The key acts as the app's owner, so the app may approve the request at once:
  your Allow can be the last question before it starts. What your request app does with a request, such as downloading it, is up to
  its own settings. Restart with `systemctl restart tool-hub brain`.
  - Such a key can do anything on its server. No tool of Arty's deletes, downloads or plays anything, and
    [`arty-key-proxy`](keys.md#the-key-proxy) holds the key to exactly the calls these tools make.
  - Each key goes only to its own address, and a redirect is refused. Arty never shows the address or the key. Prefer `https`:
    over plain `http` anyone on the way can read the key. A certificate your brain's container doesn't trust is refused.
  - One call to either server takes at most 20 seconds and reads at most 4 MB.
  - Titles and descriptions are cut, cleaned and treated as someone else's words. Who is watching is never shown.
- Waking your PC: Arty can switch it on over the network once you fill in its address. See [Waking your PC](#waking-your-pc) below.
- Homelab plans (off by default): for jobs of more than one step Arty can write a plan, show all of it on one Allow card,
  check every step and undo the finished ones when a check fails ([how it works](API.md#homelab-plans)). To switch them on,
  put `HOMELAB_PLANS=on` in `/srv/ai/secrets/homelab.env` and run `systemctl restart tool-hub brain`; with the key proxy on,
  run `arty-key-proxy on` again so it lets a clean shutdown through. This also gives Arty a tool to shut one guest down,
  which asks first every time. The Proxmox token must be allowed to start and stop the guests (`HEAL_GUESTS`); Proxmox
  refuses the others, and Arty's own container is never touched.
- Home Assistant, both ways (off until set up). Arty reads and changes the devices you tick in the app under
  **Arty's settings > Home devices**, once `OWN_HOME_ASSISTANT_URL` and `OWN_HOME_ASSISTANT_KEY` are set with
  `bin/set-own-apps`; locks, heaters and other devices that can do harm stay read only until you give each one its second tick
  ([steps and rules](acting-in-your-apps.md#home-assistant)). Home Assistant voice devices talk to Arty through a small
  custom component with its own key that may only chat ([steps](../extensions/home-assistant/README.md)).
- Backups: `arty-backup` makes an encrypted, timestamped copy of everything Arty remembers and proves it by restoring it.
  See [Backups](#backups) below.

---

## Waking Your PC

With this, "turn on my PC" works in a chat. The PC has to be on the same home network as Arty, best by cable. There are three things to do.

1. **Allow it on the PC.** There are two switches, and both have to be on:
   - In the BIOS, the menu you reach by pressing a key such as Del or F2 right after switching the PC on. Look for "Wake on LAN",
     "Power on by PCI-E" or a similar name, often under power settings, and switch it on. The names differ between makers, so
     the manual of the PC or its mainboard helps.
   - In Windows: open **Device Manager**, then **Network adapters**, and double-click the wired adapter. On the tab **Power
     Management**, tick the box that lets the device wake the computer. If the tab **Advanced** lists "Wake on Magic Packet", set it to
     Enabled.
2. **Find the address of the network card.** On the PC, open the Start menu, type `cmd`, press Enter, then type this and press Enter:

   ```bat
   ipconfig /all
   ```

   Find the part for the wired adapter ("Ethernet adapter") and copy the line **Physical Address**. It is six pairs of digits and
   letters, such as `AA-BB-CC-DD-EE-01`.
3. **Tell Arty.** In `/srv/ai/brain/brain.json` on the server, fill in `mac`. If Arty has [its own account](#its-own-account) or was installed
   [the easy way](easy-install.md), the file is `/srv/ai/brain/live-settings/brain.json`:

   ```json
   "wake_pc": {"name": "your PC", "mac": "AA-BB-CC-DD-EE-01", "broadcast": "255.255.255.255"}
   ```

| Setting | What to write |
|---|---|
| `"name"` | What Arty calls the PC when it asks you |
| `"mac"` | The Physical Address, with `-` or `:` between the pairs. While it is empty, Arty doesn't offer to wake anything |
| `"broadcast"` | Leave it as it is: the signal then goes to the whole home network. If it doesn't arrive, try your network's own broadcast address, often your router's address with 255 as the last number |

Put the same line in `brain/brain.json` of your copy of this repository too, or the next deploy takes it away again. No page in the apps can
change it. Then say "turn on my PC" and answer yes. If the PC stays off, look at the two switches in step 1 first. This was not tried with Arty in
Docker, where the signal may not leave Docker's own network.

## Backups

`arty-backup` is installed by `deploy.sh` into `/usr/local/bin` inside the brain's container. It covers, under `/srv/ai`:
the notes, tasks, schedules, read-later list and devices (`brain/state/arty.db`, copied with SQLite's own backup so a
running brain is fine), every other file in `brain/state` (learned facts, follow-ups, library database and so on),
the memory graph and conversations (`memory/`), the settings (`brain/brain.json` or `brain/live-settings/`, `brain/own-apps.json`), uploaded
files (`brain/files`), every file in `secrets/` (the API keys and sign-ins) and the workspace key and known hosts in
`mcp/`. Left out on purpose: the model files and media models (large and downloaded again), the docs library (rebuilt
by its weekly refresh), the ArtyBox characters (kept on your own computer and deployed from there) and the
`brain/*.py` code (it is in this repository).

One-off setup, as root in the brain's container. The key lives outside `/srv/ai`, so it is never inside a backup:

```bash
( umask 077; openssl rand -base64 48 > /etc/arty-backup.key )
```

Copy that file somewhere safe that is not this server (a password manager). A backup cannot be opened without it, and
losing the server loses the file. The command refuses to run if the key is missing, empty, shorter than 32 characters, a symbolic link, owned by
another user, readable by anyone else, or inside the backup set, and it never prints it.

```bash
umask 077
arty-backup                       # back up now
arty-backup verify FILE           # restore FILE into a scratch folder and check it again
arty-backup restore FILE FOLDER   # real restore into a new or empty folder
```

Run it by hand with `umask 077` (the command sets it for itself as well). A backup is written to `/srv/ai/backups`
(mode 700) as `arty-backup-<UTC time>.tar.gz.enc`: AES-256 through `openssl`, with an HMAC-SHA256 over the encrypted
bytes added at the end, made from a key derived from the key file. The HMAC is checked before anything is decrypted,
so a changed byte is refused without unpacking. The archive is streamed through `openssl`, and the unencrypted copy of
the state exists only in a private scratch folder under `/var/tmp` (never under `/srv/ai`, which is synced to a cloud
drive). The scratch folder is removed when the command ends or is stopped by `systemctl stop` or a shutdown; a run
killed outright leaves some behind, and the next run removes it: folders named `arty-backup-work-*` or
`arty-restore-*` in `/var/tmp`, `.arty-backup-*.partial` files, and old `.work-*` or `.restore-*` folders in
`/srv/ai/backups`. The nightly timer runs with its own private `/var/tmp` and never sees what a manual run left in the
real `/var/tmp`, so only a later manual run clears those; look there after a manual run was killed. Only one run happens at a
time.

Before a backup is kept, `arty-backup` decrypts and unpacks it into that scratch folder, checks that every file is
there and every SHA-256 equals the manifest, and has the brain's own store open the restored `arty.db` and read its
counts. The memory graph and every JSON file must parse; an unparseable line (for example one cut off mid-write) in a `.jsonl` file under `memory/` is skipped, because
the brain's own readers skip every such line; other files must parse completely. Symbolic links, files that disappear while being copied, and unfinished
temporary files (`.meta-*`, `.upload-*`, `*.tmp`) are left out. If the check fails, the new file is deleted, the old
backups stay, the command exits with an error, and the nightly run tells you through Arty's notifications. The newest 7
backups (named exactly like the file above) are kept; `ARTY_BACKUP_KEEP` changes that and must be a whole number of 1
or more.

`deploy.sh` installs `arty-backup.service` and `arty-backup.timer` (03:20 nightly), makes `/srv/ai/backups`, and turns
the timer on only when `/etc/arty-backup.key` exists; otherwise it says so. Check it with
`systemctl list-timers arty-backup.timer` and `journalctl -u arty-backup`.

To restore for real, as root in the brain's container:

```bash
systemctl stop brain tool-hub
( umask 077; arty-backup restore FILE /root/arty-restored )
ls -lR /root/arty-restored
cp -a --remove-destination /root/arty-restored/. /srv/ai/
chmod 755 /srv/ai /srv/ai/brain /srv/ai/mcp
[ ! -f /etc/systemd/system/brain.service.d/90-own-account.conf ] || arty-own-account --apply
systemctl start tool-hub brain
```

Keep `--remove-destination`. The brain may write in the folders you restore into, so a brain that was broken into can have left a
link there with the name of a file from the backup. A plain `cp -a` run by root writes through such a link, into any file on the
server. With the option the link itself is replaced. When `cp` says `cannot overwrite non-directory`, a link stands where a folder
belongs: look where it leads with `ls -l`, remove it with `rm` and run the same `cp` again.

Every restored folder is mode 700, and `cp -a` gives that mode to `/srv/ai`, `brain` and `mcp` too, which hold the code other
accounts must read. The `chmod` opens those three folders and nothing in them. Never use `chmod -R` here: the keys are below. On a
server where the brain runs as [its own account](#its-own-account) the restored files belong to root, and `arty-own-account --apply`
gives them back to that account before the brain starts.

The restored tree has the same layout as `/srv/ai`. Other paths can be set with `ARTY_ROOT`, `ARTY_BACKUP_DIR`, `ARTY_BACKUP_KEY`,
`ARTY_BACKUP_SCRATCH` and `ARTY_BRAIN_DIR`.

---

## Its Own Account

A fresh install runs the brain as root inside its container. `arty-own-account`, which `deploy.sh` installs in
`/usr/local/bin`, moves it to an account of its own that can't log in and has no home. Run `deploy.sh` first, then in the
brain's container, as root:

```bash
arty-own-account            # shows what it would change, and changes nothing
arty-own-account --apply    # does it
arty-own-account --undo     # goes back to root
```

`--apply` stops the brain, the tool hub and the docs library, makes the accounts, changes the owner and mode of the folders
below, installs a drop-in called `90-own-account.conf` for each unit and starts everything again. Then it waits up to two
minutes for the brain's `/health` and for every tool server that answered before. If that fails, or you stop the script with
Ctrl-C, it goes back by itself. A closed terminal or a lost connection does not stop it: it goes on to the same end, and what it
did is in `/var/backups/arty-own-account/log`, which only root can read. It never follows a link, and it stops before changing
anything when the disk has too little room for its record, when a file has a second name, another disk is mounted in a folder the
account may write, a path setting points elsewhere, the code can't be read by other accounts, the engine is on another machine
and there is no [key](#the-engines-key), or the brain isn't healthy to begin with. The record it needs to go back is in
`/var/backups/arty-own-account/now`; it holds owners and modes, never a key. Running it again is safe: with nothing to change it
leaves the services alone. Every later deploy keeps the drop-ins up to date.

**What the account could change is never trusted.** Once the account has run, `--undo` works like this:

- **Everything that could hold a file open is ended first**: the brain, the hub, the docs library, the backup, the homelab tools and the
  key proxy, with every process they started. If one is left, no file is changed and `--undo` ends with an error. A key proxy
  that ran is started again at the end.
- **Settings** come from copies that only root could change: `brain/brain.json.for-root`, which `--apply` makes and every
  deploy keeps up to date, and `secrets/online-models.json`, which stays where it is while the brain uses its own copy. The
  account's versions are set aside, and every difference is listed, so you can take one over by hand. A value is only shown
  when neither its name nor its form could be a key, a password or a private link. Every line, names included, also goes through
  `brain/secret_scrub.py`; when that file is missing, the lines are hidden.
- **Data** (memory, chats, tasks, files, models) comes back into fresh folders, one file at a time as a new copy, when it is a plain
  file with one name and an expected owner. So a program that still has the old file open can't change the new one. This needs free room
  for the largest file, and both commands say so before they stop anything when there is too little. Links that were there before the change come back too. Extra access rights (ACLs) that weren't there
  before are removed.
- **Everything else** (other links, pipes, second names, files of someone else, files it doesn't know in `brain/live-settings` and
  `secrets/brain`) goes to a folder beside the old one that only root can open, such as `brain/state.set-aside-20260101T120000.000000Z`,
  and is named. Nothing reads that folder. Look at it, then delete it. A model that was downloaded since then can use links and has to be
  downloaded again.
- What is written in the data is kept as it is, so if you go back because the brain was broken into, restore a backup from before
  that day too.

**A run that is cut short can't leave root's brain on unchecked files.** Before the first change both commands write
`/var/backups/arty-own-account/now/unfinished`, and while that file is there systemd refuses to start the brain, the tool hub, the docs
library and the backup as root. It goes away as the last step, after every check and once every change is on the disk. So after a power cut, a full disk or a reboot in
the middle the brain may be stopped, and a deploy refuses to start. `arty-own-account` says what is unfinished: run it with
`--undo` to go back to root, or with `--apply` for the locked-down account. When a check fails, `--undo` ends with the services
stopped, says why and what to do next. Never delete that file by hand.

| What | Runs as | May write |
|---|---|---|
| `brain` | `arty` | `brain/state`, `brain/files`, `brain/shares`, `brain/live-settings`, `memory`, `media/models`, `secrets/brain` |
| `tool-hub` and its tool servers | `arty` | `brain/state`, `memory`, `mcp/ssh-control` |
| `arty-homelab-tools`, only while the [key proxy](keys.md) is on | `arty-homelab` | nothing |
| `docs-library-refresh` | `arty-docs` | `docs-library` (it can't see the keys, the memory or the brain) |
| `docs-library` | a throwaway account, as before | nothing |
| `arty-remote-access` and its tunnel | root, and a throwaway account | its own folder in `secrets`, which the brain cannot read |
| `arty-backup` | root, with three capabilities left | `backups`, `brain/state` |

The code stays root's and the brain can't change it. The keys in `/srv/ai/secrets` belong to root and the `arty` group can read
them. The brain writes its online models and one key of its own in `secrets/brain`, and `brain.json` moves to
`brain/live-settings/brain.json` with a link in its old place, so edit it by either name. A change you want to keep after `--undo`
belongs in `brain/brain.json.for-root` as well.

An add-on may add folders of its own. It lists them in `brain/local_addon/own-account.json`, which its own deploy installs:

```json
{"folders": [{"path": "/srv/ai/example-models", "kind": "own"}], "settings": ["example_dir"]}
```

`own` is a folder the brain may write, `shown` one it may only read and `closed` one it can't see into. `settings` names keys in
`brain.json` that must point at a folder the account may write. An add-on's folders have two fixed places: `/srv/ai/<name>-models`, and
`/srv/ai/brain/local_addon/<name>-models` for one the brain only reads. No other path is accepted, so the list can never hand over code, keys
or caches, and no link may be in it. When the file breaks one of these rules, or someone other than root can change it,
`arty-own-account` says so and changes nothing. The folders the brain may write are also in a second drop-in of its unit,
`91-own-account-add-on.conf`. An add-on ships its text as `brain/local_addon/own-account-add-on.conf`, so both deploys keep it up to
date; the first `--apply` makes it from the list and `--undo` takes it out. On a converted server `--apply` waits until both deploys
have run and that file fits the list. `--undo` needs the list, so take an add-on away only after it. If the list is gone, deploy the
add-on again or restore the file from a backup first.

What can't run this way, and why:

- **`arty-backup`** reads everything, and its key and its backups must stay out of the brain's reach. It keeps only the
  capabilities to read any file and to hand a database's side files back to their owner.
- **ArtyEngine** has its own repository and its own unit.
- **`arty-gpu-select`, `arty-desktop-egress`, the host facts and the security watch** set up devices, the firewall and guests on
  the Proxmox host, not in this container.
- **The code runner** is a container of its own, with a sandbox for each run.

What changes for you:

- The brain can't see `/root`, so the file that says the GPU is taken is `/run/arty/gpu-lock` instead of `/root/gpu-lock`. Change
  it in every program that makes that file, at the same time. A program that runs as root must create it without following a link,
  such as with `set -o noclobber` in a shell.
- The brain can no longer see the engine's own connections, so for a model that runs on your PC it knows less about a call that
  went quiet, and waits the longer time before giving up.
- After restoring a backup run `arty-own-account --apply` again, as the steps under Backup say: restored files belong to root. It
  does not ask for a healthy brain first on a server that was converted before. If it says that a file is in both places, the backup
  is from before the conversion: keep the restored one by deleting the other, such as `rm /srv/ai/brain/live-settings/brain.json`. For
  the online models also run `rm /srv/ai/secrets/brain/online-models.json`, and it makes a new copy of the restored file.
- A backup made after the conversion and restored on a server that is not converted needs its moved files in the old places
  before the brain starts: `mv /srv/ai/brain/live-settings/brain.json /srv/ai/brain/`, and
  `mv /srv/ai/secrets/brain/online-models.json /srv/ai/secrets/brain/recall-left-out.key /srv/ai/secrets/` for those that exist.
- With the [key proxy](keys.md), either order works: switch it on before or after `--apply`, and off again at any time.

---

## The Engine's Key

ArtyEngine has no sign-in of its own: whoever reaches its port can use it. On the same machine as the brain, listening on
`127.0.0.1`, that is fine and no key is needed. With the engine on another machine, the brain and the tool hub refuse to start
until there is a key:

```bash
( umask 077
  printf 'ARTY_ENGINE_URL=https://engine.example.org\nARTY_ENGINE_KEY=%s\n' "$(openssl rand -hex 32)" > /srv/ai/secrets/engine.env )
systemctl restart tool-hub brain
```

Write the two values without quotes. The brain, the tool servers, `ai-pull`, `ai-models`, `ai-use` and `provision.sh` then send
`Authorization: Bearer <key>` with every request to that address, never to another one and never along a redirect.

**The engine does not check the key yet.** Until it does, keep it on `127.0.0.1` and put a proxy that checks the key in front
of it. With Caddy on the engine's machine, and the same key in Caddy's environment (this example is untested):

```
engine.example.org {
	@allowed header Authorization "Bearer {env.ARTY_ENGINE_KEY}"
	handle @allowed {
		reverse_proxy 127.0.0.1:11438 {
			header_up Host 127.0.0.1:11438
			flush_interval -1
		}
	}
	respond 401
}
```

The `Host` line is needed because the engine refuses a name it doesn't know. Use `https`: over plain `http` anyone on the way can
read the key.

---

## Your Own Servers

Every address is a setting and none is built in. The brain's own links, the chat bots and the voice assistant assume
everything runs on the same machine (127.0.0.1) until you tell them otherwise, and a homelab service whose address
is not set (Proxmox, Uptime Kuma, Nextcloud, PufferPanel, Arty's PC) simply says it is not set up. Set the ones you use:

| Setting | Where | Used for |
|---|---|---|
| `ARTY_ENGINE_URL`, `ARTY_ENGINE_KEY` | `/srv/ai/secrets/engine.env` | Optional: an engine on another machine and its key (see [The Engine's Key](#the-engines-key)) |
| `BRAIN_PUBLIC_URL` | `/srv/ai/secrets/brain.env` | The brain's own address in links it hands out |
| `BRAIN_FILES_URL` | `/srv/ai/secrets/brain.env` | The HTTPS address that serves files Arty makes for you |
| `BRAIN_SHARE_URL` | `/srv/ai/secrets/brain.env` | Optional: the public address share links start with; without it they use `BRAIN_PUBLIC_URL` and only open at home |
| `BRAIN_SHARES` | `/srv/ai/secrets/brain.env` | Optional: where copies of shared files are kept (default `/srv/ai/brain/shares`) |
| `WORKSPACE_HOST` | `/srv/ai/secrets/workspace.env` (its own file: tool servers start with a minimal environment) | Arty's PC |
| `PVE_URL` | `/srv/ai/secrets/homelab.env` | The Proxmox API |
| `UPTIME_KUMA_URL`, `UPTIME_KUMA_API_KEY` | `/srv/ai/secrets/homelab.env` | Server status |
| `NEXTCLOUD_URL` | `/srv/ai/secrets/homelab.env` | Nextcloud |
| `PUFFERPANEL_URL`, `PUFFERPANEL_CLIENT_ID`, `PUFFERPANEL_CLIENT_SECRET` | `/srv/ai/secrets/homelab.env` | Game servers |
| `MEDIA_SERVER_URL`, `MEDIA_SERVER_KEY` | `/srv/ai/secrets/homelab.env` | Optional: your media library (see [Optional](#8-optional)); its tools don't exist until this is set |
| `MEDIA_REQUEST_URL`, `MEDIA_REQUEST_KEY` | `/srv/ai/secrets/homelab.env` | Optional: your own request app for films and series |
| `HOMELAB_PLANS` | `/srv/ai/secrets/homelab.env` | Optional: `on` lets Arty make [homelab plans](API.md#homelab-plans) and shut guests down, always after your yes; off when empty |
| `KEY_PROXY_PLAIN_HTTP` | `/srv/ai/secrets/homelab.env` | Optional: comma-separated plain http addresses the [key proxy](keys.md#the-key-proxy) may send a key to |
| `CALENDAR_TIMEZONE` | `/srv/ai/secrets/brain.env` | Your calendar's time zone |
| `ARTY_VOICE_CHECKER_URL` | `/srv/ai/secrets/brain.env` | Optional: your own service that helps compare drafts with your writing voice (see [Writing voice](API.md#writing-voice)); off when empty |
| `VOICE_ID_MODEL` | `/srv/ai/secrets/brain.env` | Optional: the folder of the voice model that the [voice assistant](../voice/README.md#only-the-taught-voice-off-unless-asked-for) uses, or a copy of it on the brain's machine. The Android app can then fetch the model for "Only my voice"; without it the app says there is none |
| `HOMELAB_NAMES` | `/srv/ai/secrets/brain.env` | Comma-separated names of your Proxmox host and guests: a message naming one gets the server status looked up first |
| `OUTBOUND_KNOWN_HOSTS` | `/srv/ai/secrets/brain.env` | Comma-separated extra hosts the outbound request watch treats as known services, on top of the ones the brain is set up to use (see [API.md](API.md#outbound-request-watch)) |
| `OUTBOUND_LOG` | `/srv/ai/secrets/brain.env` | Where the outbound request watch writes its log (default `/srv/ai/brain/state/outbound.log`) |
| `BRAIN_TRUSTED_PROXIES` | `/srv/ai/secrets/brain.env` | Comma-separated addresses of the proxy in front of the brain (the Cloudflare tunnel's machine), the only ones whose `Cf-Connecting-Ip` is believed |
| `BRAIN_REMOTE_HOSTS` | `/srv/ai/secrets/remote-access.env` | Comma-separated public names a tunnel on the brain's own machine may ask for. `arty-remote-access` fills it in (see [cloudflare.md](cloudflare.md#one-command)); read on every request, so no restart is needed. Empty means no check |
| `BRAIN_STARFIRE_URL` | `/srv/ai/secrets/brain.env` | starfire's address (for example `https://<STARFIRE_ADDRESS>`). When a computer asks to be approved in a browser with no Arty key, the approve page links to starfire's Arty devices page with a QR code. Leave it out and the page only offers pasting a key |
| `ROOM_API_KEY`, `ROOM_ADDRESSES` | `/srv/ai/secrets/brain.env` | A separate key for a shared AI chat room app, and the comma-separated addresses it may come from. That key only gets the room chat (see [API.md](API.md#shared-chat-room)); it must differ from every other key or the brain won't start; leave both out to turn it off |
| `BRAIN_URL`, `HUB_URL` | the voice assistant's environment | The brain and the voice hub ([voice/](../voice/README.md)) |
| `HEADSET_TRUSTED_PROXIES` | the voice assistant's environment | Comma-separated addresses of a proxy in front of the headset server, the only ones whose `Cf-Connecting-Ip` is believed when counting wrong setup codes. List only a proxy that overwrites that header with the address it saw (a Cloudflare tunnel does; a Caddy or nginx passing the caller's own headers through does not) ([voice/](../voice/README.md)) |
| `HUB_TRUSTED_PROXIES` | the voice hub's environment | Comma-separated addresses of a proxy in front of the voice hub's website, the only ones whose `Cf-Connecting-Ip` is believed when counting wrong logins. List only a proxy that overwrites that header with the address it saw (a Cloudflare tunnel does; a Caddy or nginx passing the caller's own headers through does not) |
| `BRAIN_URL` | each chat bot's environment | The brain ([chat-bots/](../chat-bots/)) |

Restart with `systemctl restart tool-hub brain` after changing them.

### MailSorter and API Watchtower

Two of your own web apps Arty can read for its briefings and mail triage. Both are off until each has an address and a
key; run `bin/set-own-apps`, or add the lines to `/srv/ai/secrets/own-apps.env` (no restart needed):

| Setting | Meaning |
|---|---|
| `OWN_MAIL_SORTER_URL`, `OWN_MAIL_SORTER_KEY` | MailSorter's address and a key for Arty |
| `OWN_API_WATCHTOWER_URL`, `OWN_API_WATCHTOWER_KEY` | API Watchtower's address and a key for Arty |

The rules for the address and the key are those of [your other apps](acting-in-your-apps.md#setting-it-up). Arty sends one
`GET` with `Authorization: Bearer <key>` and nothing else, so it can't move, delete or answer mail through them. Give it a
key that can only read. Each app needs one address that answers in exactly this shape. A missing or extra field, another
type, a time without its time zone, more than 500 groups or APIs or a name over 200 characters refuses the whole answer.

MailSorter, `GET /api/v1/groups`. `from` is the bare email address, and `mails` lists what is in the group now. `checkedAt`
is when the mail was last sorted, at most 24 hours ago:

```json
{"checkedAt": "2026-12-23T07:25:00+00:00",
 "groups": [{"name": "Work", "needsAnswer": true, "mails": [{"from": "sam@example.org", "subject": "Rota for January"}]},
            {"name": "Offers", "needsAnswer": false, "mails": []}]}
```

API Watchtower, `GET /api/v1/status`. `status` is `up` or `down`, `changedAt` is when it last went from one to the other
(`null` if never), and `checkedAt` is the last round of checks, at most 3 hours ago:

```json
{"checkedAt": "2026-12-23T07:25:00+00:00",
 "apis": [{"name": "Payments", "status": "down", "changedAt": "2026-12-23T05:10:00+00:00"},
          {"name": "Weather", "status": "up", "changedAt": "2026-12-22T21:40:00+00:00"},
          {"name": "Maps", "status": "up", "changedAt": null}]}
```

The field names live in `brain/mail_sorter.py` and `brain/api_watchtower.py`, one small file per app. What Arty does with
the answers is in [Background jobs](background-jobs.md#mailsorter-and-api-watchtower).
