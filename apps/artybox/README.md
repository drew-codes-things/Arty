[Arty](../../README.md) / ArtyBox

# ArtyBox in Arty's apps

ArtyBox is a separate web client in [its own repository](https://github.com/drew-codes-things/ArtyBox) (Vite, TypeScript, three.js) that shows an animated VRM character and talks to the
brain's chat API. The brain serves a built copy of it at `/artybox/`, the same way it serves the iPhone app at
`/ios/`, so the page and the API share one origin and no CORS setup is needed. The built files are not committed.
ArtyBox sends no `arty_thinking`, so its chats follow the `think` setting in `brain.json`, not the apps' Instant or
Thinking switch.

## Build

```
git clone https://github.com/drew-codes-things/ArtyBox.git ../artybox
(cd ../artybox && npm ci)
ARTYBOX_SRC=../artybox apps/artybox/build.sh
```

`ARTYBOX_SRC` defaults to an `artybox` folder next to this repository. The script needs ArtyBox's `node_modules`
already installed, runs `npm run build` there with base `/artybox/` and `VITE_ARTYBOX_HOSTED=1`, refuses output that
holds a `config.local.json` or any `.vrm` or `.vrma` other than ArtyBox's two bundled default characters and its own
starter animations (pinned by path and sha256 in `apps/artybox/default-avatars.sha256`), and copies `dist` to `apps/artybox/site/` (ignored by git).
`ARTY_ARTYBOX_DIR` moves the folder the brain serves from.

## The character

The owner's characters are bought assets and are never committed or bundled. A published build only ships ArtyBox's
two freely licensed defaults (see ArtyBox's NOTICE). The brain picks the character like this:

- `ARTYBOX_VRM_DIR`, a folder: every plain `.vrm` file directly in it is a character. `GET /v1/artybox/characters`
  lists them as an id, a name made from the file name, the size and the plain file name, and
  `GET /v1/artybox/characters/<id>` serves one.
  Ids are made by the server from the file names; nothing the client sends is used as a path. Links, hidden files,
  folders and other files are skipped, files over 256 MB are not served and are listed under `skipped` with the reason
  `too big` and named in the brain's log. The folder is read again only when it changes.
  A file that holds several outfits at once needs `artybox-addons.json` (format version 2, see ArtyBox's
  `docs/addons.md`) directly in the folder, with the avatar's `file` set to the `.vrm` file name and a `defaultOutfit`.
  The brain sends it with the listing (a plain file of at most 1 MB holding a JSON object; anything else is left out
  and logged), and ArtyBox checks it with its add-on rules and shows the character in its default outfit instead of
  every outfit stacked.
  The brain also serves the wardrobe items (`.glb`) and animations (`.vrma`) in this folder at `/v1/artybox/addons`, each with
  the licence and author from that file ([docs/API.md](../../docs/API.md#wardrobe-items-and-animations)). `deploy.sh`
  puts them on the server together with the characters (below).
- `ARTYBOX_VRM_FILE`, one `.vrm` file (at most 64 MB), served at `/v1/artybox/character`.
- Neither: `/v1/artybox/character` serves the bundled default from the built site (`avatars/default.vrm`). Only with no
  built site does it answer 404, and ArtyBox shows "No character is set up on this Arty" with captions and chat still
  working.

All three routes need the API key, like every other `/v1/` call. When the folder holds more than one character,
ArtyBox shows a Character picker and remembers the choice on the device. The Arty desktop app's ArtyBox window loads
characters up to 256 MB from the folder or from disk; phones, the iPhone web app and browsers load up to 64 MB and
list bigger ones as too big for this device. Add-ons stay at 64 MB everywhere.

The character lives under `/v1/`, not under `/artybox/`, so it has the same login as chat: away from home it needs the
Cloudflare service token as well as the key. Only the page's static files sit under `/artybox/`, so an Access
**Bypass** for that path ([docs/cloudflare.md](../../docs/cloudflare.md) step 9) lets the page itself load and opens
nothing else. Nothing under `/artybox/` serves the character, `/artybox/avatar.vrm` included. The starter animations are
ArtyBox's own and public, so `/artybox/animations/<name>.vrma` is served with the page.

`deploy.sh` ships `apps/artybox/site` to the server when it is built and leaves the server copy alone when it is
not; it refuses a site holding a link, a `config.local.json` or any `.vrm` or `.vrma` other than the pinned ones
(the same check as the build, against `apps/artybox/default-avatars.sha256`). With `ARTYBOX_VRM_FILE` in
`hosts.env` set to the `.vrm` on the deploying computer, it copies that file to `/srv/ai/artybox/character.vrm`
(root only, outside the served folder) and points the brain at it with the drop-in
`/etc/systemd/system/brain.service.d/artybox.conf`. With `ARTYBOX_VRM_DIR` set to a folder on the deploying computer,
it copies the plain `.vrm`, `.glb` and `.vrma` files directly in it (names of letters, digits, spaces and `. _ -`, at most 200
characters and 200 items and animations, 4 GiB together) and its `artybox-addons.json` if there is one (a plain file of at most
1 MB) to `/srv/ai/artybox/characters` (root only) and adds the drop-in `artybox-characters.conf`; a file over 256 MB is named and
left out, and a link stops the deploy.

- Every deploy with `ARTYBOX_VRM_DIR` set replaces that folder on the server, so add and remove items in the folder on the
  deploying computer, never on the server, and deploy again. Left empty, the folder on the server is not changed.
- Nothing else in the folder is sent: hidden files, subfolders, previews, receipts and the files an item was made from stay on the
  deploying computer. The folder is not part of the repository or of a published build; keep it outside both.
- An item without a licence in `artybox-addons.json` is sent too, but the brain gives it only to the owner's own page.

## Speaking

ArtyBox speaks Arty's replies with Arty's own voice, one sentence at a time, through `POST /v1/speech` (see
[docs/API.md](../../docs/API.md#speech)). The brain needs `ARTY_SPEECH_ADDRESS` pointing at the voice assistant's
Wyoming port, and the voice assistant needs the brain's address in `SATELLITE_ALLOW`. Without them the route answers
501 and ArtyBox shows replies as captions only, as before.

## How each app opens it

| App | What it does |
|---|---|
| Desktop | Tray menu > **ArtyBox** opens `/artybox/?native=1` of the brain the app is using in its own window |
| Android | More > **ArtyBox** opens `/artybox/?native=1` in a WebView inside the app (text chat and hold-to-talk; when the WebView has no browser speech API, the app's own speech recogniser listens through a bridge, see below) |
| iPhone | More > **ArtyBox** is a plain link to `/artybox/` on the same address as the web app |
| iPhone app | More > **ArtyBox** opens `/artybox/?native=1` in a view of its own; Swift fetches every file and adds the key by the same path list as Android but without the memory panel (see below), and the phone's speech recogniser answers as `ArtyBoxVoice` |

No key or Cloudflare token is ever put in an ArtyBox address, fragment included. Browsers keep visited addresses in
their history even after a page rewrites them, and follow redirects with the fragment attached.

- **Desktop and Android** add the headers themselves. `?native=1` (which carries nothing secret) tells the page that the
  app does this, so it sends no key of its own and never asks for one. The app adds `Authorization` only to
  `/v1/chat/completions`, `/v1/artybox/character`, `/v1/artybox/characters` and `/v1/artybox/characters/<id>`, to a
  `GET` of exactly `/v1/artybox/jobs` (the job helper's list: nothing under it, no query), `/v1/artybox/addons`,
  `/v1/artybox/addons/<id>` (16 lower-case hex digits, no query), `/v1/artybox/memory` or `/v1/artybox/memory/facts`, to a `PATCH` or `DELETE` of `/v1/artybox/memory/facts/<id>` (32 lower-case hex digits, no
  query), and to a `POST` of `/v1/speech`, `/v1/artybox/memory/undo` or `/v1/chat/turns/<id>/stop` (a lower-case UUID id,
  no query), on the brain's exact origin, never to a
  redirected request, and the Cloudflare Access headers to every request on that origin. The desktop
  window stops any redirect or navigation to another origin, denies every
  permission except microphone audio from an https or loopback brain. The Android WebView grants only microphone audio,
  only to the ArtyBox origin and only once the app holds the microphone permission, and turns redirects and impossible
  statuses into an error page. Android cannot see a POST or PATCH body in its request hook, so the page hands each such body to
  the app (`ArtyBoxNative.holdBody`) and sends only the returned id in `X-ArtyBox-Body`.
- **Talking on Android**: when the WebView offers no `SpeechRecognition`, the page uses the app's `ArtyBoxVoice` bridge,
  an androidx.webkit message listener allowed only on the brain's exact origin (scheme, host and port), not a
  JavaScript interface. The page posts `start` when talk is pressed and `stop` when it is let go. The app asks for the
  microphone permission on the first press, listens with the phone's speech recogniser and replies with JSON
  `partial`, `final` and `error` messages; a final or an error ends that turn. The phone's recogniser can end a turn
  by itself after a pause, even while talk is still held.
- **iPhone app**: it passes on `X-ArtyBox-Own-Page: 1` with the add-ons, but no address of the memory panel. Only Arty's owner may
  use that panel ([docs/API.md](../../docs/API.md#memory-panel)): with Arty's own key a request has to name its app in `X-Arty-Via`,
  and a change needs `If-Match`. This app passes neither on, and it can be set up with Arty's own key.
- **iPhone**: the page reads the key and the Cloudflare service token the web app saved in the same origin's storage
  (`arty.connection`) and keeps them for the session. It sends them as headers on the character, chat and job list requests, the
  same way the web app does. An old `#arty=` fragment is removed from the address and ignored.

### Keeping to the brain that proved itself

On a plain-http home address the key is only sent after the brain proves it holds the key (`/v1/identity`).

- **Desktop** asks the local service again every 10 seconds and after the computer wakes. The service proves the brain
  afresh each time. If the proof fails, or the route moves to another address, the window stops adding the key at once
  and closes with a message. A proof older than 25 seconds is never used.
- **Android** proves the brain again whenever the phone's network changes and before any keyed request once the last
  proof is as old as the app's own interval (5 minutes). If the proof fails, the key is withheld and the screen shows
  the error.

The proof rules out a wrong or passive host on the network, for example the same private address on another Wi-Fi.
It does not stop an active relay that forwards the proof to the real brain and then serves its own page: that is the
same limit the native apps have on plain http. Use Arty's https address on networks you do not trust.

### Away from home on the iPhone

Safari cannot add the Cloudflare service token to a page it opens, so `/artybox/` needs its own Access Bypass
application, like `/ios/`. See [docs/cloudflare.md](../../docs/cloudflare.md#artybox-on-the-iphone). The desktop and
Android apps do not need it.
