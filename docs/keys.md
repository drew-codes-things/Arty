[Arty](../README.md) / [Docs](README.md)

# Which Program Holds Which Key

The first part lists who holds what today. The second part is the [key proxy](#the-key-proxy), which takes five of the
keys out of the tools' reach once you switch it on.

This page lists the keys Arty's programs hold, and what each program could do with them if it were tricked or broken
into. It was made by reading the code, the unit files and the installers, never a real key.

## Today

On the brain's container the brain, the tool hub and every tool server run as root. A root program can read every file
in `/srv/ai/secrets`, so the table says what each one loads by itself, and the real reach of any of them is all of it.

| Program | Keys it loads | What it could do with them |
|---|---|---|
| The brain (`brain.service`, root) | `BRAIN_API_KEY`, `ARTY_API_KEY`, `ROOM_API_KEY`, `ALERT_TOKEN` | Accept callers as the owner; send alerts |
| | `MCPO_API_KEY` | Run any tool on the hub |
| | `CODE_RUNNER_TOKEN` | Run code in the sandbox container |
| | `MAIL_PASSWORD` | Read, send and delete the owner's mail |
| | `OWN_CALENDAR_PASSWORD`, `OWN_DRIVE_PROXY_SECRET`, `OWN_TASKS_KEY`, `OWN_READ_LATER_KEY`, `OWN_KEEP_KEY`, `OWN_HOME_ASSISTANT_KEY` | Act as the owner in those apps. The Home Assistant token can do all its user can there, not only with the devices picked for Arty. The Drive secret names the user in a header, so it opens Drive as any user |
| | The private links in `calendar.env` | Read the Google calendars |
| | The keys in `online-models.json` | Spend money at the online model services |
| The tool hub (`tool-hub.service`, root) | `MCPO_API_KEY` | Accept callers; it starts all the tool servers |
| The homelab tool server (started by the hub, root) | `PVE_TOKEN` | See every guest on Proxmox, start and restart the `HEAL_GUESTS` (and shut them down with `HOMELAB_PLANS=on`), snapshot Arty's desktop |
| | `UPTIME_KUMA_API_KEY` | Read the state of every monitor |
| | `NEXTCLOUD_APP_PASSWORD` | Read, change and delete everything shared with the `arty` account |
| | `MEDIA_SERVER_KEY` | Anything on the media server: its keys have no limits |
| | `MEDIA_REQUEST_KEY` | Anything in the request app, as its owner: the app may approve what this key asks for at once |
| | `PUFFERPANEL_CLIENT_SECRET` | See, start and stop the game servers |
| | [The desktop SSH key](#the-desktop-ssh-key) (`mcp/workspace_key`) | Do anything as `ai` on Arty's desktop |
| The workspace tool server (started by the hub, root) | The desktop SSH key | The same. The browser agent's token stays on the desktop and is used there |
| The research, memory, time, fetch and thinking servers (root) | None | Nothing of their own |
| `arty-backup` (root) | Its own backup key, `ALERT_TOKEN`, and a copy of every file in `secrets/` | Open every backup |
| `arty-remote-access` (own account) | The Cloudflare tunnel's sign-in | Receive the requests meant for the brain |
| `homelab-security` (on the Proxmox host, root) | `ALERT_TOKEN` | Send alerts |
| The Telegram and Discord bots (their own containers) | The bot's token and `ARTY_API_KEY` | Speak as the bot; act as the owner at the brain |
| The WhatsApp bot (its own container) | `WHATSAPP_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` and `ARTY_API_KEY` | Speak as the bot; make up messages from anyone, the owner included; act as the owner at the brain |
| | Only with a linked number: the folder `linked` beside the bot | Read what comes to that number and write as it |
| The voice assistant (on the voice server) | `ARTY_API_KEY`, `HUB_TOKEN`, `HEADSET_TOKEN` | Act as the owner at the brain; use the room microphones and speakers |
| The code runner (its own container) | `RUNNER_TOKEN` | Accept code to run |
| The docs library (own account) | None | Nothing |

The homelab tool server also sends its keys, except the two for media, wherever the service sends it: Python's web client follows a redirect to
another host and takes the `Authorization` header along.

### The Desktop SSH Key

`/srv/ai/mcp/workspace_key` is the private key the tool servers sign in to Arty's PC with, as `ai`
([arty-pc](../arty-pc/README.md)). It has no passphrase, because no one is there to type one.

- **What makes it:** `provision.sh`, when the brain's container has none. It makes an ed25519 key there, adds the public
  half (`workspace_key.pub`) to `~/.ssh/authorized_keys` on the PC, and never prints or copies the private half. A key that is
  already there is left alone, and so is the PC's list, so running it again never gives back access you took away.
- **Who reads it:** `mcp/remote.py`, for the workspace, research and homelab tool servers; `arty-backup`, which puts it in the
  encrypted backup; and `arty-key-proxy on`, which gives the homelab tools a copy of their own.
- **Rights:** root only (600). With [its own account](setup.md#its-own-account) the `arty` group may read it too (640); the
  copy for the homelab tools can be read by `arty-homelab` only.
- **What it opens:** everything `ai` can do on the PC, sudo included if `ai` has it. The other direction is
  `mcp/workspace_known_hosts`, the PC's pinned host key, which is not a secret.
- **To take the access away:** delete the line ending in `arty-workspace` from `~/.ssh/authorized_keys` on the PC. For a new
  key, also delete `workspace_key` and `workspace_key.pub` on the container and run `./provision.sh` again (then
  `arty-own-account --apply` or `arty-key-proxy on` if you use them).

## The Key Proxy

`arty-key-proxy` is a small program of its own (`hub/key_proxy.py`). It is **off** until you switch it on, and then:

- The homelab tool server runs as the account `arty-homelab` instead of root, so it can't open `/srv/ai/secrets`. Where
  its Proxmox, Uptime Kuma, Nextcloud, media server and request app keys used to be it has placeholders, which are worth nothing anywhere else.
- The proxy runs under an account systemd makes up for it, listens only on the socket
  `/run/arty-key-proxy/requests.sock`, and gets the keys from systemd. They stay in `homelab.env` and are not copied.
- The tool sends its request to the proxy. The kernel says which account is asking, so a placeholder only works for the
  tool that owns it. The proxy puts the real key in and sends the request on, only for:

| Key | Host and port | Exactly these calls |
|---|---|---|
| `PVE_TOKEN` | the one in `PVE_URL` | Under `/api2/json`: GET the resources list, a host's network and tasks, and a guest's config; POST `status/start` and `status/reboot` of a guest (`status/shutdown` too, only with `HOMELAB_PLANS=on`), never with options such as `forceStop`, and not of Arty's own container (`ARTY_VMID`); GET and POST the snapshots of Arty's desktop (`DESKTOP_VMID`), and DELETE one whose name starts with `arty_` |
| `UPTIME_KUMA_API_KEY` | the one in `UPTIME_KUMA_URL` | GET `/metrics` |
| `NEXTCLOUD_APP_PASSWORD` | the one in `NEXTCLOUD_URL` | GET and PROPFIND under the `arty` account's files; MKCOL its `Arty` folder and PUT a file straight into it; SEARCH at `/remote.php/dav/` |
| `MEDIA_SERVER_KEY` | the one in `MEDIA_SERVER_URL` | GET `/Items`, `/Sessions`, `/Shows/Upcoming` and `/ScheduledTasks`; POST `/Library/Refresh` |
| `MEDIA_REQUEST_KEY` | the one in `MEDIA_REQUEST_URL` | GET `/api/v1/search`; POST `/api/v1/request` |

- It checks certificates. Plain http is refused unless you name the address yourself (below).
- It never follows a redirect. If the tool follows one to another host, the proxy refuses it.
- A service has 2 minutes to begin its answer, and a whole request at most 15 minutes.
- Keys are blanked out of the answer, also in base64 (padded or not, URL-safe or not), in base32, in hex (also with spaces
  or colons), in UTF-16, percent-encoded, written for JSON or HTML, in other upper and lower case or backwards. The proxy
  asks for plain answers and refuses one that is compressed on the way. Cookies are dropped, because a sign-in cookie would
  work without the key.
- `/var/log/arty-key-proxy/requests.log` has the time, tool, method, host, path without the query, status and sizes of
  each request. It is at most 1 MB with 3 older files. Paths can hold the names of your Nextcloud files, so only root
  and the proxy can read it.

### Switching It On and Off

On the brain's container, as root, after a deploy:

```bash
arty-key-proxy on
arty-key-proxy status
arty-key-proxy off
```

`on` checks the settings before it changes anything, and puts everything back if a step fails. If a service is only on
plain http, its key crosses your network readable, so `on` stops and shows the line to add to
`/srv/ai/secrets/homelab.env` if you accept that, such as `KEY_PROXY_PLAIN_HTTP=http://192.0.2.5:3001` (separate several
with commas). After any change to `homelab.env`, or to `WORKSPACE_HOST` in `workspace.env`, run
`arty-key-proxy on` again; `status` says when that is needed. `off` goes back to how it was before. Only one `on` or `off`
runs at a time, and never beside `arty-own-account`: a second one says so and changes nothing. If one is killed halfway, `status` names the files it left and
the command that removes them.

If the proxy isn't running, the homelab tools say so and send nothing. They never fall back to a real key.

It works the same when the brain and the hub run in [their own account](setup.md#its-own-account), and it doesn't matter which of the
two you switch on or off first. A hub that isn't root can't start a program as another account, so it asks systemd for the homelab
tools at `/run/arty-homelab-tools.sock`, which only root and the `arty` group may open, and systemd starts them as `arty-homelab`.
While the proxy is on, only root can read `homelab.env`; `off` lets the `arty` group read it again. While a change of the account is
unfinished, `on` and `off` stop and say so.

### What It Does Not Do

- **A tool can still use a key for what it is meant for.** One that is tricked can still read the `arty` account's
  files, overwrite one in its `Arty` folder, start or restart a guest (or shut one down with
  `HOMELAB_PLANS=on`) and delete a snapshot Arty took. It can't delete a
  Nextcloud file or a guest, and it can't take the key away and use it elsewhere.
- **Root can still read the keys.** Without [an account of their own](setup.md#its-own-account) the brain, the hub and the other tool
  servers run as root. While the proxy is on,
  the hub and its servers see `/srv/ai/secrets` as an empty folder with only `workspace.env` in it, also
  after `homelab.env` is replaced by a new file. A root program that is broken into has other ways, such as undoing that.
- **A service that answers with its key in another disguise** (encrypted, inside a zip file, in pieces) is not caught.
- **A file whose name holds `%2e`, `%2f` or `%5c` as plain text** can't be fetched from Nextcloud while it is on.
- It is not a firewall: a tool can still open its own connections, only without a key.

### Keys Left as They Are

| Key | Why |
|---|---|
| `PUFFERPANEL_CLIENT_SECRET` | It goes in the body, and the answer is a fresh sign-in token, which would have to be held back too. The homelab tool server still holds it |
| The desktop SSH key | It isn't sent over HTTP. `on` gives `arty-homelab` a copy of its own, `off` deletes it |
| `MAIL_PASSWORD` | IMAP and SMTP, not HTTP |
| Calendar, Drive, Tasks, Read Later, Notes, `CODE_RUNNER_TOKEN` and online model keys | The brain itself uses them, so a program that breaks into the brain can use them too, with or without a proxy |
| `BRAIN_API_KEY`, `ARTY_API_KEY`, `ROOM_API_KEY`, `MCPO_API_KEY`, `RUNNER_TOKEN` and the brain's `ALERT_TOKEN` | The program that holds them uses them to check callers, so it has to know them |
| Bot tokens, `HUB_TOKEN`, `HEADSET_TOKEN` and the bots' and voice assistant's `ARTY_API_KEY` | They are on other machines or containers, which would each need a proxy. Telegram's token is also part of the address |
| The Google calendar links | The whole address is the secret |
| The backup key, the tunnel's sign-in and `ALERT_TOKEN` in `arty-backup` and `homelab-security` | No tool the model can call reaches these programs |
