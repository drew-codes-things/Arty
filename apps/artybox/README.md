[Arty](../../README.md) / ArtyBox

# ArtyBox in Arty's apps

ArtyBox is a separate web client (Vite, TypeScript, three.js) that shows an animated VRM character and talks to the
brain's chat API. The brain serves a built copy of it at `/artybox/`, the same way it serves the iPhone app at
`/ios/`, so the page and the API share one origin and no CORS setup is needed. The built files are not committed.

## Build

```
ARTYBOX_SRC=/path/to/artybox apps/artybox/build.sh
```

`ARTYBOX_SRC` defaults to an `artybox` folder next to this repository. The script needs ArtyBox's `node_modules`
already installed, runs `npm run build` there with base `/artybox/` and `VITE_ARTYBOX_HOSTED=1`, refuses output that
holds a `.vrm`, `.vrma` or `config.local.json`, and copies `dist` to `apps/artybox/site/` (ignored by git).
`ARTY_ARTYBOX_DIR` moves the folder the brain serves from.

## The character

The owner's characters are bought assets and are never committed or bundled. Set `ARTYBOX_VRM_FILE` in the brain's
environment to the path of one `.vrm` file (at most 64 MB). The brain serves exactly that file at
`/artybox/avatar.vrm`, only with the API key, and nothing else from disk. With the variable empty, that route answers
404 and ArtyBox shows "No character is set up on this Arty" with captions and chat still working.

`deploy.sh` ships `apps/artybox/site` to the server when it is built and leaves the server copy alone when it is
not; it refuses a site holding a link, a `.vrm`, a `.vrma` or `config.local.json`. With `ARTYBOX_VRM_FILE` in
`hosts.env` set to the `.vrm` on the deploying computer, it copies that file to `/srv/ai/artybox/character.vrm`
(root only, outside the served folder) and points the brain at it with the drop-in
`/etc/systemd/system/brain.service.d/artybox.conf`. Left empty, the character on the server is not changed.

## How each app opens it

| App | What it does |
|---|---|
| Desktop | Tray menu > **ArtyBox** opens `/artybox/?native=1` of the brain the app is using in its own window |
| Android | More > **ArtyBox** opens `/artybox/?native=1` in a WebView inside the app (text chat; the microphone button needs the browser speech API, which a WebView does not have) |
| iPhone | More > **ArtyBox** is a plain link to `/artybox/` on the same address as the web app |

No key or Cloudflare token is ever put in an ArtyBox address, fragment included. Browsers keep visited addresses in
their history even after a page rewrites them, and follow redirects with the fragment attached.

- **Desktop and Android** add the headers themselves. `?native=1` (which carries nothing secret) tells the page that the
  app does this, so it sends no key of its own and never asks for one. The app adds `Authorization` only to
  `/v1/chat/completions` and `/artybox/avatar.vrm` on the brain's exact origin, and the Cloudflare Access headers to
  every request on that origin. The desktop window stops any redirect or navigation to another origin, denies every
  permission except microphone audio from an https or loopback brain, and the Android WebView turns redirects and
  impossible statuses into an error page. Android cannot see a POST body in its request hook, so the page hands the
  chat body to the app (`ArtyBoxNative.holdBody`) and sends only the returned id in `X-ArtyBox-Body`.
- **iPhone**: the page reads the key the web app saved in the same origin's storage (`arty.connection`) and keeps it for
  the session. An old `#arty=` fragment is removed from the address and ignored.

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
