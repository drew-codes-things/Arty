[Arty](../README.md) / [Docs](README.md)

# Who Can Run Arty's Tools

This page says who the brain trusts, what a caller can make it do, and what it checks anyway. It describes the code in
`brain/` (`brain.py`, `api_keys.py`, `agent_loop.py` and `policy.py`) as it is now.

## The Short Version

**Anyone holding an API key is the owner.** The brain has two shared keys, `BRAIN_API_KEY` and the optional app key
`ARTY_API_KEY`, plus one key for each computer approved through the device flow. They all have exactly the same
power. There are no per-app permissions. Only give a key to software you would trust with your desktop, your Gmail
window and your homelab.

Device keys start with `arty_dev_`. The brain keeps only a SHA-256 hash of each one, with the name the computer gave,
the address it asked from and when it was last used. `GET /v1/devices` lists them and `DELETE /v1/devices/{id}` turns
one off at once; the shared keys keep working.

Home voice keys are the exception to "the same power". They start with `arty_home_`, are made with the shared key for the
[Home Assistant component](../extensions/home-assistant/README.md), and open only a chat without tools, memories or
anything of the owner's ([Home voice](API.md#home-voice)). They are listed and turned off with the device keys.

## Routes That Need No Key

| Route | What it gives | What protects it |
|---|---|---|
| `GET /health` | that the brain is up | nothing to protect |
| `GET /v1/identity?nonce=` | HMAC proofs that this brain holds the keys (for a device key, the proof is keyed with the SHA-256 hex of that key) | the keys never leave; a bad nonce is a 400 |
| `POST /v1/device/start`, `/v1/device/token` | the "approve this computer" flow | a key is only handed over after the owner types the code shown on that computer into a signed-in app; 3 waiting requests per address, 20 new requests a minute and 50 waiting in all, 10 minutes each |
| `/hooks/tasks/...` | the Approve, Deny, Done and Cancel buttons in notifications | a random token per task, in the link |
| `POST /hooks/alert`, `/hooks/notify` | the homelab's own watchers alerting you | `ALERT_TOKEN`; refused if it isn't set |
| `/arty-files/{id}/{token}/{name}` | a converted file Arty made | the token in the link; files go after 24 hours |
| `/ios/...` | the iPhone web app's files | static files only; the app asks for a key before it talks to Arty |
| `GET /shared/{token}`, `/shared/{token}/files/{n}` | one finished result the owner chose to share, read only | a random 256-bit token per link (only its hash is kept), an expiry of at most 30 days, revoke; same 404 for unknown, run-out and revoked links; 60 views a minute per address |

Everything else answers 401 without a key.

## Running a Tool Directly: `POST /v1/tools/{name}`

- **Arty's own tools** (reminders, calendar, lists, models and the rest) can only be run this way if they are in
  `API_CALLABLE_NATIVE`. Others answer 400 ("only works inside a conversation").
- **Hub tools** (`research__`, `workspace__`, `homelab__` and so on) run when the name is known to the tool hub.
- **Every tool's sandbox rules** ([What each tool may touch](tool-sandbox.md)) are checked first: a path or web
  address in the arguments that the tool's policy doesn't allow answers 403.
- Before a hub tool runs, the brain still:
  - refuses to upload a private file (keys, passwords, a browser profile) with `workspace__browser_upload` (403);
  - reads the current browser page first for the click, type, key press and upload tools, so it knows which site it is acting on;
  - works out whether the action needs approval under `approval` in `brain.json`. If it does, it answers 409 with
    `type: needs_approval` and a `reason`.
- **`"approved": true` is trusted as the owner's answer.** The brain cannot tell whether a person really saw the
  reason, so any key holder can approve their own request. That is fine for the owner's own apps, which show the
  reason and only send `approved` after a tap. It is the reason a key must never go to anything you don't control.

## Chatting: `POST /v1/chat/completions` and `/v1/chat/jobs`

What the brain takes from the caller as given:

- **The messages.** A `system` message is added to Arty's instructions as extra notes. From the desktop and phone
  apps, `<context>` and `<screen>` blocks at the end of a message are used for that turn but kept out of memory and
  the archive. From any other caller they are left in the message as the user's own words, so the safety check reads them.
- **The caller's own tools**, only when it sends `X-Arty-Client-Tools: 1` (or `"arty_client_tools": true`). The model
  may ask the caller to run them; the brain never runs them itself. The caller is responsible for asking its user first
  (the desktop app and Arty CLI both do).
- **`X-Arty-Skip-Groups`**, so the brain doesn't also offer its own browser or screen tools. This only removes
  tools; it can't add any.
- **`X-Arty-Any-Model: 1`** together with client tools lets the request name any model downloaded on the AI server,
  not only the ones in `arty_models`. A model that isn't downloaded, can only make embeddings, or is listed in
  `solo_models` (and not in `arty_models`) is a 400. A model other than the main one stays loaded for 3 minutes after
  its last answer, and the main model is loaded again a little after that.
- **`"client": "phone"`** on a chat job lets the reply carry a call or text action for the phone app to offer. The
  brain never calls or texts anyone itself.
- **`X-Arty-Direct-Vision: 1`** sends a picture question straight to the vision model, without Arty's tools.

What the brain checks whatever the caller says:

- The safety check runs before the model and the web see anything.
- Outward actions in a chat (posting, sending, buying, running commands) wait for a plain "yes" as the user's latest
  message, under the same `approval` rules as above. Background tasks wait for the Approve button instead.
- Private files are never uploaded, in a chat or a background task.
- **Outside content taints the turn.** Once a turn (or a background task) has read something from outside, a web page,
  a search result, an email, a fetched or library document, a file, the screen, a terminal, window titles, a YouTube
  page, a git repository, the game server list, calendar invites, or stored text that could have come from any of those (notes, lists,
  deadlines, revision cards, past conversations, the task and schedule lists, the weekly recap) (`untrusted_reads` under
  `approval`),
  the actions in `after_untrusted` wait for a yes or the Approve button even when the rules above would let them
  through: memory writes, commands, typing, key presses and clicks on the desktop, writing files, the clipboard, email
  drafts, Nextcloud uploads, and starting or scheduling background work. The reason ends "asked for after reading
  outside content", so text in a page or an email can't quietly make Arty act. Reading more is never held back. Both
  lists can be changed in `brain.json`; the defaults are in `brain/policy.py`.
- **Outside words, private things and an outside change together always ask.** The brain notes each source a turn
  touches: outside words (a page, an email, a document, a passed-on message) and private things (memory, mail, files,
  notes, the calendar). Once a chat holds both, every tool asks first unless `brain/known_tools.py` lists it, even when
  approvals are turned off, the words were typed by you or a list above was emptied. `ONLY_READS` holds the tools that
  only look things up, `STAYS_AT_HOME` the ones that only touch your own lists, notes, calendar, memory, reminders and
  downloads; a tool that is new or unknown is in neither, so it asks. A listed tool still asks when it is given a web
  address nobody gave, a search only when it carries a private number or code, and typing, clicking and key presses on a
  page when they go beyond your own words or would submit something. The card shows every argument, with a fingerprint
  for long ones, and ends by saying what was read and what is held. One yes covers exactly that action, once. Code
  decides this, not the model. It carries over to later messages in the same chat, to background tasks and schedules the
  turn starts, and through retries; a background step you said no to stays refused.
  - **An address is read the way the tool that gets it reads it**: without `https://`, starting with `//`, in capitals,
    with a user name, a port, a number for a host or wide characters, and `javascript:`, `data:` and `file:` too. It opens
    without a card when you typed exactly that address or named the bare site, or when it is a known address.
  - **What makes an address known.** Your own words, a page, search or status result, and an address opened before
    anything private was in the chat. Text from a place the model can write to (lists, notes, memory, the calendar, tasks,
    mail and drafts, files, documents, recent chats) only counts for sites the model did not write itself while both kinds
    were in the chat, so a link that a list cut short or stuck to other text stays unknown. A file edited or built by a
    command in the same chat gives no addresses at all, and neither does any tool not named in `GIVES_ADDRESSES`,
    `SHOWS_FILES` or `KEEPS_WHAT_WAS_WRITTEN` in `brain/known_tools.py`.
  - **A yes to reading sites.** The brain works out from the chat itself which addresses, which site and whether every site
    was allowed (`brain/web_yes.py`). Code decides this, never the model, and nothing is stored. "Every site" is given only by
    a reply from a closed list, typed by the owner right after Arty's own reading question while its card is open. There is no
    such yes in a room, a shared chat, a background job, a corrected message, or for a caller that doesn't say what was typed.
    It covers `read_web_page` and `fetch__fetch` only, and only two kinds of address: one that a page, a search result or the
    owner showed exactly as it is, before the model wrote it itself, and the bare front page of a registered site name that holds
    nothing private. No made-up address is judged by its words, because a page can list the words to spell a secret with. A link
    on a page counts as shown even when it starts with an address the model wrote, if the owner approved that address or it is
    a front page that opens without a question; under any other address the model wrote it does not, and neither does a link the
    model itself wrote before. An address that gives an order in its path or query (`brain/address_check.py`) always asks.
  - **Keys pressed on a page count as typed text**, one at a time or several in one press (`p+r+e`), read the way the
    browser reads them (`brain/page_keys.py`). One letter passes as a shortcut; from the second on they must spell your own
    words, Enter and Space ask after anything else, and pasting in any spelling and a key the browser does not know always
    ask. Text with more than three signs you did not type asks as well.
  - **Prices at a site you did not name** ask, because the shop's name goes out in a search.
  - The last few exchanges shown to the model count too, when one of them read something outside and the action uses an
    address, number or code from them that you did not type.
  - Pictures in a reply are left out unless their address came from you, a result or the brain, and so are links that
    carry a private number, name or code. Cards show such text with its picture and link marks broken, so nothing loads.
  - Which replies and tasks used outside words is kept as hashes and tool names in `turn-sources.json`
    (`TURN_SOURCES_FILE`), never as text. A chat with a reply or an app's step that has no entry there (the file is
    missing or full, the history was edited or cut) counts as holding both kinds, so a risky action in it asks.
  - **A message you passed on from someone else** counts as outside words for as long as it is in the chat, and nothing in
    it counts as typed by you, whichever way the bot marked it.
  - **Arty Desktop** (`"client": "desktop"`) asks on the computer itself before it runs a risky command, types, presses
    keys, sends a message, or clicks or submits something outward, so the brain leaves those steps to it
    (`ASKED_BY_THE_DESKTOP_APP`). Everything else it is handed, such as opening a new address, asks here first. A
    command asks here too when it holds a host name or an address, whatever the program is
    (`brain/command_addresses.py`), or looks up a package with a private word in it. Programs that run another program
    (`flock`, `watch`, `xargs`, `sudo`), commands inside `$(...)` and joined lines are looked through, and a command
    that cannot be read for certain asks: a program named by a variable or a pattern, or orders and hosts that come from
    a pipe. For a program that looks names up (`dig`, `host`, `ping`, `ss dst`) every word that is not one of its own
    switches counts as a name, also one written like a path. A program or command given in an option or a setting
    (`sort --compress-program`, `rg --pre`, `git -c alias.x='!...'`, `GIT_PAGER`) is judged like any other command, and
    a program that only reads files asks when it is given a long option nobody has reviewed
    (`brain/command_options.py`). So does what the shell would spell out in a way the brain does not read: `$'...'`,
    `$"..."`, a brace list that is part of the program's name, nested or unbalanced braces, `env -S`, and a git setting
    with an address or a path in it. `brain/shell_text.py` reads the text the way bash does, and asks about anything it
    cannot follow. `$'...'` passes only as plain text for `echo`, `printf`, `grep`, `tr`, `cut -d`, `sort -t`, `IFS=` and
    `git commit -m`, and only when the rest of the command just prints, reads files or uses git. A command over 50,000
    characters asks, and so does a check that fails for any reason or needs too many steps. A program with risky options
    (`git`, `man`, `rg`, `sort`, `find`, `tar`) also asks when a variable, a `$(...)`, a file pattern or input from `xargs`
    stands where an option could. An address you typed, with nothing private beside it, and ordinary local commands are left to the app.
  - **Agent turns** (`X-Arty-Agent: 1`) are the one exception: the model gets only the client's own tools, the client did
    all the reading, and it asks its user under its own permission rules, so the brain hands its calls over. A client
    that sends this header without asking anyone has no card at all.
  - **What this does not stop.** A choice between things that are all allowed can still say a little: which of a page's
    own links or which site's front page is opened, which of your own words are typed, a click on "Next" or "Continue", or a single letter. The app
    asks once per task before it uses the mouse and keyboard, not for each key, and not at all if you turned that
    question off. A file name that is also a host name, such as `notes.sh`, counts as a file unless the program is one
    that goes out. What a script, a build file or a line of program code does is not looked into. Sites the model wrote
    are kept as hashes, 40,000 entries at most; when that list is full the oldest go.
  `brain/tests/test_attack_pack.py` tries planted orders against all of this, and a release is not built if it fails.
- **Email, Starfire Calendar and Starfire Drive actions always ask.** `email_send`, `email_reply`, the `calendar_app_` changes,
  `drive_save`, `drive_share` and `undo_app_action` show the exact recipients, text, time or file and wait for a plain
  yes in the chat, whatever the rules above say. They are refused in background and scheduled jobs, can't be called
  through `/v1/tools`, and only send to addresses the user typed in the chat or saved as contacts
  ([details](acting-in-your-apps.md)).

- **Reading apart from planning (off by default).** With `"split_reader": {"enabled": true}` in `brain.json`, a request
  that asks for something risky (sending, paying, deleting, running a command, changing a setting) is planned from your own
  words first, by plain code (`brain/risky_plan.py`). What the turn then reads from outside goes to a separate call of the
  same main model that has no tools, no memory and no earlier chat (`brain/apart_reader.py`). It may only answer with short
  fields: a date, time, amount, name, reference or quote. Code keeps a field only when the text really holds it and it is no
  order, command or address. The planning model sees the fields, never the text itself. When the code cannot tell from your
  words whether you ask for a risky step, the text is read apart as well and the step gets a card.
  - **What counts as outside** is decided by the tool that brought the text, never by what the text says of itself. Everything is
    outside except a short, closed list in `brain/tool_sides.py`: sums, dates, units and the clock (`calculate`, `date_maths`,
    `date_facts`, `clock_maths`, `convert_units`, the two `time__*` tools) and a few fixed confirmations (`use_tools`, `notify_user`,
    `start_background_task`, `cancel_scheduled`, `note_save`, `note_delete`). Even those count as Arty's own only when the whole
    result has the form Arty itself writes. With a title, a name or anything else in it, the result is outside too. So clicks,
    keys, window and media tools are outside, because they return window or song titles, and so is what Arty looks up in its
    memory. `brain/tests/test_tool_sides.py` feeds each tool on the list hostile titles and arguments.
  - **What came from outside stays marked.** A risky step that uses such a value shows a card with the value and where it
    comes from. A command or a new address taken from what was read is refused, not asked about, and so is a kind of risky
    step you did not ask for. Commands are compared by program and by what they work on, so another spelling is refused too.
    A command that destroys something is refused when its target, or any word for deleting, stands in what was read, or when
    its target can't be read. When you asked for the deletion yourself, a mere word for deleting in a text does not refuse an `rm`
    or `find` that names its target: it gets its card. "Commit my changes" covers `git add`, `git commit` and `git status`, whatever
    a file says about them, but only the plain `git`, not a program of that name in some folder.
    A number that also stands in outside text always gets a card, and an amount to pay is yours only when you gave it as one.
    Type the command or address yourself if you want it.
  - **What it costs.** Nothing extra for a request without a risky step: no model call. With one, a call for each
    12,000 characters of an outside text (four at most; the planning model is told when a text was longer), and none for the
    same text in the same request again. `seconds` (30, at most 120) is the longest one call
    may take. When it fails or runs out, Arty stops and asks you. `model` names another model at home for the reading; an
    online model is never used for it.
  - **Where it is not used**: rooms, shared chats, passed-on words and agent turns. In private chats and test mode it guards
    the turn, but keeps no reading for later.
  - **What it does not stop.** The reader can be tricked into a harmless-looking quote that is wrong. In a
    language the code does not know, a risky step gets a card instead of a refusal. Of the buttons and fields of an open page the
    planning model sees those the reader names, at most eight for each part that was read, each cut to 40 characters.
  `brain/tests/test_split_reader.py` tries 40 planted orders and 30 honest requests against it, with stand-ins for the models, and
  `brain/tests/test_split_findings.py` and `brain/tests/test_split_edges.py` the holes earlier reviews found.

- **A saved skill gives no rights.** Code builds a skill from the steps that really ran, never from what a page, an email or the
  model said. Every input is stored as a blank, and only tools from a fixed list, input names from the tool's own
  definition and subject words from a fixed list are kept, so nothing read can be stored in it and come back later as if you had
  said it. A step that changes something is only kept when your own message plainly asked for it. A stored skill that
  holds anything else is ignored. When one is used, the model gets the steps as a note that says it gives no
  permission, every call goes through the same rules, and an earlier yes counts for nothing. A skill made after
  reading outside text marks each turn that uses it as having read outside text.

- **A plugin gets only what its card said.** Its code runs in the code runner, which has no network, no home folder and no
  keys. What it may reach beyond that it has to ask the brain for, one web address, file or memory search at a time, and
  the brain checks each against the permissions you allowed. An action on the PC is never done by a plugin: the model has
  to call the normal tool, which asks you. What a plugin says counts as outside text, and a link in it is not
  one you have seen. A plugin that may not read memory gets only words from your newest message or its own answers: for
  anything else a card shows you the exact inputs first. Its skills are only suggested after the same check as [learned skills](using-arty.md). See
  [plugins](plugins.md).

## Limits of the Checks

- **Tool programs hold real keys unless you switch the key proxy on.** [Which program holds which key](keys.md) lists them
  and says what the proxy changes.
- **Commands are checked against a deny-list.** `command_patterns` in `brain.json` catches the common ways of sending
  data out (`git push`, `ssh`, `curl` with a body, mail, piping a download into a shell and a few more). It does not
  understand the shell: a script written to a file and then run, `gh`, `npm publish`, `docker push` or a here-document
  all pass without asking. Treat it as a guard against slips, not against a model trying to get round it.
- **Installs are read word by word.** `brain/installs.py` splits each command into its parts (quotes, backticks,
  `;`, `&&`, `|`, redirects, `if`/`for`/`while`, functions and `{ }`, wrappers such as `sudo`, `env`, `timeout`,
  `setsid`, `strace`, `flock` and `xargs`, `sh -c`, `su -c` and `eval`, here-strings and here-documents fed to a shell
  or `at`, and every `$(...)` or backtick, quoted or not, in any word) and asks first for pip and `python -m pip`,
  `ensurepip`, `easy_install`, `setup.py install`, apt, dpkg, dnf, yum, zypper, apk, pacman, brew, snap, flatpak,
  conda and mamba installs, global npm, pnpm, yarn and bun installs (also through `npm_config_global`), npx and the
  other package runners (npx of a common local tool such as `tsc` runs only after `npm install` or `npm ci` in the same
  command, or with `--no`), pipx, `uv tool` and `uv python`, cargo, `go install` and `go get` of a module, gem, deno,
  nvm, pyenv, asdf, volta, luarocks, `dotnet tool install`, `composer global require`, rustup, and a download or a
  cloned repository run by a shell or interpreter, whether piped, saved with `-o` or `>`, read back with `<` or `cat`,
  sourced, or run through `$(...)` or `<(...)`. Entering a clone with `cd` or `pushd`, or unpacking a downloaded
  archive with `tar x` or `unzip`, makes any later `./script`, shell script or `make install` in the command ask.
  When a known installer appears as a bare word after a program it doesn't know (`docker run img pip install x`), or
  in a quoted string given to `-c`, `-e`, `--command`, `--exec`, `-x`, `tmux`, `screen`, `watch`, `ssh` or
  `parallel`, it asks too; other quoted text (a title, a search, a here-document written to a file) does not, and
  typed text is only read on lines that start with a program it knows. A pip inside a folder that looks like a
  virtual environment (`.venv/bin/pip`) or that the same command made with `python -m venv`, a bare pip right after
  `source <dir>/bin/activate &&` (or `.`), or `poetry run`/`pipenv run` pip, runs without asking; the folder name is
  all it can see, not whether it really is one. A script written by the same command and then run, a command held
  in a variable and run as `$cmd`, `npm link`, `npm --prefix`, corepack, R and downloaders other than curl and wget
  are not read.
- **Private folders are a list too.** Uploads and file sends refuse the folders in `sharing.PRIVATE_FOLDERS` (SSH and
  GPG keys, browser profiles including the Gmail Chrome and the browser agent) and names that look like secrets. A
  secret kept anywhere else is not known to be private.
- **The identity proof is only as strong as the key.** `/v1/identity` answers anyone, so a short or made-up key could
  be guessed offline from a proof; keep keys long and random. On plain http the proof only shows the brain was there
  when the app connected: a machine in the middle at home could pass the nonce on to the real brain and then read the
  key from the next request. TLS on the home network side is the real fix.
- **Who is asking.** The device flow uses the `Cf-Connecting-Ip` header only when the request comes straight from an
  address in `BRAIN_TRUSTED_PROXIES` (the Cloudflare tunnel's machine), and only if it holds a real address; otherwise
  it uses the connection's own address. A request from this machine that carries any forwarding header
  (`X-Forwarded-For`, `Forwarded`, `X-Real-Ip`, `Cf-Connecting-Ip`, `Via` and the like) came through a tunnel or proxy,
  so its address is shown as "unknown, came through a proxy" and never matches `ROOM_ADDRESSES`. A request for a host in
  `BRAIN_REMOTE_HOSTS` that comes from this machine, over loopback or its own LAN address, counts as remote even when
  this machine is a trusted proxy: a public `Cf-Connecting-Ip` is believed only from a trusted proxy, and a home address
  or this machine never is. Being the owner never
  depends on the address or the Host header: only Arty's own key, an approved device key or a linked phone counts.

## What This Means in Practice

- Treat `ARTY_API_KEY` like the owner's password. Anything that holds it can read and act as the owner.
- Away from home, keep the brain behind Cloudflare Access, so a stolen key alone isn't enough to reach it.
- The device flow is the safe way to give a new computer a key: the key is never typed or pasted, it only goes out
  after you type the code shown on that computer into the app, and you can turn that one key off later without
  changing anything else.
