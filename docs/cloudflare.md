[Arty](../README.md) / [Docs](README.md)

<div align="center">

# Linking Arty Through Cloudflare

**Reach Arty's brain from your phone anywhere, through a Cloudflare Tunnel locked down with Cloudflare Access - no open ports, and two keys on every request.**

[![Cloudflare](https://img.shields.io/badge/cloudflare-zero%20trust-F38020?style=flat-square&logo=cloudflare&logoColor=white)](https://www.cloudflare.com/zero-trust/)

</div>

---

## Overview

At home, everything reaches the brain on its LAN address (`http://192.0.2.13:8081`): Arty Desktop, the Telegram
and Discord bots and Open WebUI. The phone also needs it from anywhere, so the brain is published through a
Cloudflare Tunnel and locked down twice:

```
Arty for Android ──HTTPS──▶ Cloudflare ──▶ Access: "Arty API" ──tunnel──▶ cloudflared on your LAN ──LAN──▶ brain :8081
                           (arty.<your domain>)  service token only        (outbound only, no open ports)   API key checked
```

1. **Cloudflare Access** only lets through requests carrying the app's service token. Everything else is turned
   away at Cloudflare and never reaches your network.
2. **The brain** then requires its Arty API key (`Authorization: Bearer ...`), the same as on the LAN.

The tunnel only connects outwards from the machine running `cloudflared`, so no ports are opened on the router.

---

## One Command

On the machine the brain runs on, as root, with a domain on Cloudflare and
[`cloudflared` from its maker](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)
installed (the command never downloads it):

```sh
arty-remote-access arty.<your domain>   # open it
arty-remote-access --check              # show the state, change nothing
arty-remote-access --undo               # close it
```

It has you sign in to Cloudflare in your own browser, makes a tunnel (or uses the one it made before), publishes only
the brain's own port, adds the name to `BRAIN_REMOTE_HOSTS` in `/srv/ai/secrets/remote-access.env`, starts
`arty-remote-access.service`, then checks that the public address is your brain and refuses a request without a key.
Without systemd it prints the line that starts the tunnel instead.

- **It opens nothing without a login.** A missing, short (under 32 characters), example or default key, or a brain that
  answers any checked route without a key, stops it with a sentence saying what to do. If a later step fails, what was
  set up is closed again. Until the public address has passed its check, the service runs as a trial that ends by itself
  after 10 minutes and doesn't start at boot, so nothing stays open if the command is killed. If the key turns weak later, `--check` says so and the next run closes the tunnel.
- **A request through the tunnel is never treated as this machine.** Once the list holds a name, the brain turns away
  a tunnel on the same machine that asks for any other name, whether it connects to `127.0.0.1` or to the machine's own
  LAN address. If you already run one there, add its name to the list too (separate names with commas). A tunnel on
  another machine or in a container with its own address is not held to the list: for that one set
  `BRAIN_TRUSTED_PROXIES`, or its visitors show up with that machine's address.
- **Visitors share one view limit and one limit for linking devices** (after three tries linking through the tunnel waits
  ten minutes; at home it goes on working) and show up as "unknown, came through a proxy", because any program on this machine
  could make up their address. If only the tunnel can connect from here, set `BRAIN_TRUSTED_PROXIES=127.0.0.1` in
  `/srv/ai/secrets/brain.env` and restart the brain to tell them apart.
- **Undo** removes the config, the service and the list entry it made. Your Cloudflare sign-in, the tunnel and the DNS
  record stay, so opening it again is quick; delete those in the Cloudflare dashboard.
- **Cloudflare Access is not set up by this command.** The brain's key is then the only lock, and the few routes that
  work without Arty's key can be reached by anyone: `/health`, `/v1/identity`, linking a phone or device (`/link/phone/`,
  `/v1/device/start`, `/v1/device/token`, `/v1/device/approver`), the static files in `/ios/`, `/authorise` and `/artybox/`, and those that
  ask for their own token: share, file and task links (`/shared/`, `/arty-files/`, `/hooks/tasks/`) and alerts
  (`/hooks/alert`, `/hooks/notify`). Add Access with steps 3 to 10 below for the second lock.

---

## The WhatsApp Bot

Only for the official route of the [WhatsApp bot](../chat-bots/whatsapp/README.md), whose messages come in as calls from
WhatsApp. Give it a hostname of its own on the tunnel, with the path `^/whatsapp$` and the bot's address and port (`8092`) as the
service, and nothing else on that hostname. WhatsApp can't send an Access service token, so an Access application on that hostname
needs a Bypass policy for this path. The bot itself then turns away every call that isn't signed with your app secret.

---

## Setup

To do it by hand instead, or to run `cloudflared` on another machine: you need a domain on Cloudflare and a Zero Trust account (the free plan is enough).

1. **Tunnel.** Zero Trust > Networks > Tunnels > Create a tunnel (Cloudflared). Install `cloudflared` on an always-on
   machine on the LAN and run the command it shows. That installs a `cloudflared` service with the
   tunnel's token, and the tunnel is managed from the dashboard, with no local config file.
2. **Route.** In the tunnel's Public Hostnames, add `arty.<your domain>` with service `http://192.0.2.13:8081` (the
   brain).
3. **Service token.** Zero Trust > Access controls > Service credentials > Service Tokens > Create Service Token,
   named e.g. "Arty Android app". Copy the Client ID and Client Secret now; the secret is only shown once (if it
   is lost, **Rotate secret** makes a new one).
4. **Access application.** Zero Trust > Access controls > Applications > Add > Self-hosted, named "Arty API", on
   `arty.<your domain>`. Give it one policy with action **Service Auth** that includes that service token. No other
   policies, so no one can log in with an email or a browser.
5. **The app.** Scan the setup code from Arty Desktop ([connecting-a-phone.md](connecting-a-phone.md)), or in the
   shareable Android app's **Connect to Arty** screen choose **Enter details manually** and enter `https://arty.<your domain>`, the API
   key, turn on **Behind Cloudflare Access** and paste both halves of the token. (For the personal build, put them
   in `~/.arty-android.properties` instead and rebuild - see [apps/android/README.md](../apps/android/README.md).)
   The app sends them as the `CF-Access-Client-Id` and `CF-Access-Client-Secret` headers on every request,
   alongside the API key.

Check it: a request without the token gets Cloudflare's 401/403, and one with the token but no API key gets the
brain's 401.

### Arty for iPhone

Safari can't add the service token to the page itself, only to the requests the page makes, so the iPhone app's
files need their own Access application that lets them through:

6. **Access application for the page.** Zero Trust > Access controls > Applications > Add > Self-hosted, named "Arty for
   iPhone", on `arty.<your domain>` with path `ios`. Give it one policy with action **Bypass** for Everyone. A more
   specific path wins, so only `/ios/...` is affected: those are static files with no keys in them, and the brain
   only serves known file types from `apps/ios` there. Everything else, including `/v1/...` and `/arty-files/...`,
   stays behind "Arty API" and the service token.
7. Open `https://arty.<your domain>/ios/` in Safari and follow [apps/ios/README.md](../apps/ios/README.md). Give the
   iPhone its own service token if you want to be able to revoke it separately.

Check it: `/ios/` loads without the token, and `/v1/models` still gets Cloudflare's 401/403 without it.

The page that approves a new computer (`/authorise`) needs the same to open away from home: one more application like
step 6, named "Arty sign-in", with path `authorise`. It holds no keys either, and asks for the Access id and secret beside
the app key.

### Linking phones by QR code

A phone that scans the link code from Arty Desktop has no token yet, so the two link steps need their own way in:

8. **Access application for linking.** Zero Trust > Access controls > Applications > Add > Self-hosted, named "Arty
   phone link", on `arty.<your domain>` with path `link/phone`. One policy, action **Bypass** for Everyone. Only
   `POST /link/phone/begin` and `/link/phone/finish` live there: they take a one-use offer that runs out after two
   minutes, refuse a phone that can't prove it scanned the code, and give out the service token only after that
   proof. See [connecting-a-phone.md](connecting-a-phone.md).

Check it: `curl -X POST https://arty.<your domain>/link/phone/begin -d '{}'` gets the brain's own 400 (not
Cloudflare's 403), and `/v1/models` still gets Cloudflare's 401/403 without the token.

### ArtyBox on the iPhone

The desktop and Android apps add the service token to every ArtyBox request themselves. Safari can't add it to the
page itself, so for More > ArtyBox to work away from home the page's files need the same kind of way in as `/ios/`:

9. **Access application for ArtyBox.** Zero Trust > Access controls > Applications > Add > Self-hosted, named
   "ArtyBox", on `arty.<your domain>` with path `artybox`. One policy, action **Bypass** for Everyone. Only `/artybox/...`
   is affected: the brain serves nothing there but known file types from `apps/artybox/site`, which hold no keys. The
   character is at `/v1/artybox/character`, outside that path, so like chat (`/v1/chat/completions`) it stays behind
   "Arty API": it needs the service token and the API key. The page sends both as headers, read from what the iPhone
   web app saved.

Check it: `/artybox/` loads without the token; `/v1/artybox/character` and `/v1/models` without the token get
Cloudflare's 401/403; `/v1/artybox/character` with the token and the API key is the character. Without this
application the iPhone link to ArtyBox only works at home.

### Share links

Share links (see [API.md](API.md#share-links)) need a way in for people with no token at all, so they only work away
from home after this step. Skip it and they open on the home network only:

10. **Public path for share links.** Zero Trust > Access controls > Applications, edit "Arty API", go to
    **Destinations** > **Public path overrides** > **Manage public paths**, add the pattern `/shared/*` for
    `arty.<your domain>`, select **Apply**, then **Save** the application. This is better than a separate application
    with a Bypass policy: the pattern is exact, so `/shared` itself and `/sharedx` stay behind Access. Only
    `GET /shared/{token}` and its files live there: a read-only copy of one result, a random token per link that
    the brain keeps only as a hash, an expiry, revoke and a view limit per address. Everything else stays behind
    "Arty API".
11. Add `BRAIN_SHARE_URL=https://arty.<your domain>` to `/srv/ai/secrets/brain.env` and restart the brain, so the
    apps show links that work outside.

Check it: `/shared/anything` gets the brain's own "Not found" page (not Cloudflare's 403), and `/v1/models` still
gets Cloudflare's 401/403 without the token. Both of these must be refused too (Cloudflare's 401/403, or the brain's
400, 401 or 404, never a model list or a page):

```sh
curl -i --path-as-is https://arty.<your domain>/shared/../v1/models
curl -i https://arty.<your domain>/sharedx
```

Set `BRAIN_TRUSTED_PROXIES` to the tunnel's address so the view limit counts each visitor's own address rather than
the tunnel's.

## Things to Know

- Cloudflare ends any request that waits more than 100 seconds, so the app starts chat turns as jobs and polls them
  (`/v1/chat/jobs`, see [API.md](API.md)). Anything else that goes through the tunnel should do the same.
- Updates use long-polling under that limit, so they arrive straight away through the tunnel too.
- Files Arty links to (`/arty-files/...`) are downloaded through the app's own connection, which carries the token.
  A browser can't open them from outside.

## Revoking Access

If a phone with the app is lost, delete its service token (Access controls > Service credentials): it stops working
immediately. Rotate `ARTY_API_KEY` in `/srv/ai/secrets/brain.env` on the brain too; the shareable app then asks
for the new key, and the personal build needs rebuilding with it, or a new code scanned under **Brain connection**.

---

## Tested On

`cloudflared` 2026.10.3 in a Debian 12 (bookworm) container. Used with Arty for Android on Android 16
(Realme RMX5085).
