[Arty](../../README.md) / Arty Desktop

<div align="center">

# Arty Desktop

**Arty on your Linux, Windows or Mac - talk to it or type, hear it answer, and let it use your computer for you, from a small always-on-top window.**

[![Electron](https://img.shields.io/badge/electron-44-47848F?style=flat-square&logo=electron&logoColor=white)](https://www.electronjs.org/)
[![Python](https://img.shields.io/badge/python-3.12+-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Linux](https://img.shields.io/badge/linux-KDE%20Plasma-1D99F3?style=flat-square&logo=kde&logoColor=white)](https://kde.org/plasma-desktop/)
[![Windows](https://img.shields.io/badge/windows-10%20and%2011-0078D4?style=flat-square&logo=windows&logoColor=white)](https://www.microsoft.com/windows)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../../LICENSE)

</div>

---

## Overview

Arty's brain (the root of this project, on the homelab) does the thinking and holds the persona, long-term memory
and its own tools. This app gives it a voice, ears and hands on your own PC: speech recognition and Arty's voice
both run locally, and with your say-so it can look at the screen, open apps, click, type and run commands.

---

## How It Works

```
app/ (Electron window)  ──HTTP──▶  server/arty_server.py (127.0.0.1:8765)  ──▶  Arty's brain (192.0.2.13:8081)
                                     voice in/out, runs the brain's            persona, memory, models,
                                     computer_* tool calls here                web, homelab, its own VM
```

The brain gets this PC's tools as OpenAI "client tools" (header `X-Arty-Client-Tools: 1`); when it calls one,
`server/process/brain.py` runs it locally and sends back the result. Screen reading asks the brain's vision model
directly (`X-Arty-Direct-Vision: 1`). The local service only listens on this computer, and only answers the app
itself and [Arty for your browser](../../extensions/browser/README.md).

---

## Features

- **Voice** - speech recognition (Faster-Whisper) on this PC. Arty's voice comes from your voice server when
  `tts.server.host` in `arty_config.yaml` is set and the server answers (it speaks to this PC through the Wyoming speech
  port, 10300, so `SATELLITE_ALLOW` on the voice server must list this PC; see [voice](../../voice/README.md)), and from
  Kokoro on this PC when it doesn't. Kokoro loads the first time it has to speak and is let go after 10 minutes without
  speaking (`tts.kokoro.idle_unload_seconds`), which gives about 600 MB back. If `models/kokoro/kokoro-v1.0.int8.onnx`
  (about 90 MB, fetched with `./download-kokoro.sh light`) is there it is used instead of the 325 MB model. Click the
  orb or press **Ctrl+Shift+Space** to talk; tap the orb or press Esc to stop it. **WAKE** listens for
  "Arty, ..." hands-free. The names it answers to are the one wake word list kept on the brain
  (`GET`/`PUT /v1/wake-words`), shared with the room speakers and the headset: **Wake words...** in the tray menu edits
  it, and the change reaches every device within a minute. This computer keeps the last list it was sent in
  `wake_words.json` beside its config, so the wake word still works while the brain is away; with no list ever sent it
  uses the built-in names (Arty, Artie, Arti, Ardy, Hearty, Harty). On the first start with no saved list, a `wake.words`
  entry in an older `arty_config.yaml` is copied to the shared list once, but only while the brain still has the
  built-in list (the log says which happened); after that it is no longer read.
- **Voice: British / American** - shown in the window where the brain's voice server has Kokoro
  ([the chosen voice](../../voice/README.md#the-chosen-voice)): replies are then spoken by the server in your voice, and by this
  computer when the server can't.
- **Only my voice** (off unless asked for) - under **Wake words...** in the tray menu you can teach Arty Desktop your voice with five
  sentences read from the window. With **Follow only my voice** on, the wake word, the microphone button, calls and talking over
  Arty then count only in that voice. Another voice gets "Sorry, I only follow the voice I was taught.", at most once every 10
  minutes; if Arty isn't sure, or hears under 2 seconds of speech, it asks you to say it again. A plain stop ("stop", "Arty, stop",
  "be quiet") works at once in every voice, and nothing else gets through with it. What was said is not shown, kept or
  sent on, except to the brain's `POST /v1/voice/help`, so someone in danger still gets the fixed help text. A voice is never proof:
  a recording can fool it, so a spoken yes allows nothing while the switch is on. The name alone only makes Arty listen on; what
  follows is checked. Typed messages are not checked.
  It needs the optional sound model: `bash voice/fetch-models.sh --voice-id <folder>/models`, where `<folder>` holds
  `arty_config.yaml`; without it the switch can't be turned on, and if it goes missing while the switch is on, nobody is followed. The
  taught voice is one list of numbers in `voice_print.json` in that folder, readable only by you, and **Forget my voice** deletes it,
  also during a lesson, which then ends. Arty's own tools can't read, copy, search or send it, nor the model's folder. If the file is
  damaged, the check stays on, also if it was off before, and nobody is followed by voice: Arty says once that it has to learn your voice
  again. Until you teach it again or press **Forget my voice**, ask by typing.
  A voice taught on the server is not shared. The voice parts for starfire Desktop don't check voices yet.
  The rules, the limits and what was measured are in
  [Only the taught voice](../../voice/README.md#only-the-taught-voice-off-unless-asked-for). Not tried with a real microphone.
- **Noticing when you've finished speaking** - a clear drop in loudness ends what you say, for the microphone button
  (after `listen.pause_ms`), the wake word and talking over Arty. With `silero_vad.onnx` and `smart-turn-v3.2-cpu.onnx`
  in `models/turn/` (beside `arty_config.yaml`), a small model also listens to how your words end. If they sound
  unfinished, Arty waits up to 0.9 s longer, once per request, so a few more words still fit in, and no sound in
  the room makes that longer. A request that starts after a pause behind the wake word is always kept whole. Without the files, or with **Simple** chosen under **Wake words...** in the tray
  menu (`listen.finished_speaking`), there is no extra wait. The panel and the log say which way is in use and why. Arty
  does not offer these files for download yet, and it refuses a file whose SHA-256 is not the one in
  `voice/fetch-models.sh`. The models only run once a sound is loud enough to be speech, not in silence. Not tried with a
  real voice.
- **Thinking steps** - while Arty works, a line in the chat names the step it is on; click it (or press Enter or
  Space) for a **Summary** of every step, with search words and pages, which open in your browser. The finished reply
  keeps it as **Thought for 12s**, stored with the chat history on this computer and cleared with it. It needs a brain
  that [sends steps](../../docs/steps.md).
- **Quiet hours and watchers** - **Quiet hours and watchers...** in the tray menu edits the brain's quiet hours (days, times,
  time zone; held notifications arrive as one summary, with the always-allowed alerts listed) and its watchers (model
  servers, CI runs, jobs, speed, graphics memory, queue and disk), through the local service's `/quiet-hours` and
  `/watchers` routes, which pass on to `/v1/quiet-hours` and `/v1/watchers`.
- **Check-ins** - a [check-in](../../docs/background-jobs.md#check-ins) that waits shows above the message box with
  **Start** and **Skip**; starting it opens a new conversation. **Check-ins...** in the tray menu lists them, pauses and
  resumes them, and has the switch **Let Arty ring on this computer** (off by default) for those you asked for as a voice
  call. It never rings while you present, are in a call with Arty or get an answer.
- **Live camera** - off until it is switched on in Arty's settings file. The camera button by the message box asks once, then Arty watches through the webcam
  while you talk, with a red sign and Stop at the top of the window. See [the live camera](../../docs/live-camera.md).
- **Arty's PC and Arty's settings** - in the tray menu, the same pages as on the iPhone: watch Arty's own PC and take it
  over, and [change Arty's settings](../../docs/settings-in-apps.md). A key you type there is used while the page is open
  and not kept. `node tools/copy-iphone-pages.js` in `app/` writes them anew after a change to the iPhone's.
- **Presentation mode** - for showing Arty to other people. The screen chip beside the orb, or **Ctrl+Shift+P** while
  the window is in front, hides the Memory, Updates, Later and Undo views, the chat history on screen, the read-aloud chip, desktop
  notifications and spoken updates, models from the private add-on, addresses in error messages and tooltips, and the
  tray's connect, phone code and Chrome sites screens; the text is bigger and a **Presenting** badge shows. Arty answers
  as normal. It is remembered between runs and off by default.
- **Hands** - off until you turn **HANDS** on. Then Arty can look at the screen, open apps, click, type, press keys,
  scroll, run commands and read or write files. The first click or key press in each reply, programs that aren't
  installed apps, changes to startup files (`~/.bashrc`, autostart, `~/.local/bin`) and anything risky - deleting,
  sending, installing, overwriting - show an Allow / Not now card first. A command runs without a card only when
  every program in the line is on a short list of everyday tools used in ways that only read or report: listing and
  reading files, searching, `git status`, `log`, `diff` and the like, package and service listings, and network
  lookups such as `curl -s` of a web address or `ping`.
  The line must also be plainly readable: one line of letters, digits, spaces and `. _ - / : = , + @ % ^`, `~/` at the
  start of a word, whole words or whole parts of a path in one pair of quotes, `*` and `?` in unquoted words, joined
  by `|`, `&&`, `||` or `;`, and `2>&1` or `2>/dev/null`. On Linux and macOS `echo $HOME`, `$PATH`, `$USER` and
  `$SHELL` as whole words, `My\ Files` and `[ -f x ]` (or `-d`, `-e`) are plain too. On Windows `\` separates
  folders, and `%`, `^`, `$`, `[ ]` and .NET calls aren't plain. A line shows the card if it isn't plain, reads a
  whole folder with a private file in it (`grep -r`, `rg`, `diff a b`, `gci | gc`), or runs something that may print
  variables or keys (`npm run` with an unusual script name, `systemctl show`, `gci env:`). `npm`, `yarn` and `pnpm`
  run alone only as the name, a verb and flags from a short list (`npm run build`, `npm ls --depth=0`); `npx`, `bun`,
  `corepack` and every other flag ask. `npm run build`, `npm test` and the like also need every step in `package.json`,
  `pre` and `post` steps included, to be a line that would run alone when typed. A project's own tools (`npm test`,
  `vite`, `jest`, `eslint`, `tsc`, `pytest`, `make`, `cargo test`, `go test`, `dotnet build` and a few more, the list is in `project_tools.py`)
  run code out of the project, so the first such line in a project asks **Run this project's own tools?** Only a yes to that very question is
  remembered; every other yes, also one on a linked app's card, covers its one line. It counts for that project (the folder with `.git`, or else the nearest one with a `package.json`, `pyproject.toml`, `Makefile` or the like, never the home
  folder itself). After it they run alone, but only when every word of the line is known: the tool, words and flags from its short list,
  numbers, and plainly written names inside the project. A wildcard, a link that leads out, a flag that names a settings file (except `tsc -p`), a plugin, a
  reporter or a place to write, or any other word asks. Once Arty has written a file in the project, or in a folder above it where
  such tools look (`~/prettier.config.js`, `~/node_modules`), or undone a change there, it asks again. The same goes for the folders the tools themselves are in:
  `~/.pyenv`, `~/.nvm`, `~/.local/share/pnpm`, `~/.local/bin` and `~/.local/lib`, those of uv, pipx, mise, asdf, Volta, cargo and rustup, every folder on the `PATH`, and the Python behind a
  virtual environment at the top of the project. Arty compares those in the home folder, and that Python, before and after each command you allowed, and asks again if anything in
  them changed, whatever folder the command ran in. What a command leaves running and changes later goes unnoticed, as does what a line that needed no question changes there. With the yes Arty keeps where git
  stood and which folder it was. It asks again once a pull, switch, merge, rebase, reset, stash or `npm install` brought other
  files, also one you typed yourself, or once another folder lies in its place. A commit changes no file and keeps the yes. So do a line
  that only lists or reads and a `git push` that starts no hook. Some changes of your own go unnoticed, and the yes stays: files you edit, add or
  delete yourself, `git checkout` or `git restore` of single files, `git clean`, a `git merge --squash` you commit before Arty looks again, a pull or
  switch in a repository inside the project, an install by anything but `npm`, `yarn` or `pnpm` (such as `pip`), and any change to files outside that
  a link in the project leads to (`npm link`), Arty's included. If such files aren't yours, take the yes back first. A folder inside the project with
  a `package.json` or the like of its own is another project. So is one outside the folder that a project file points to: a path dependency, `replace`
  in `go.mod`, `use` in `go.work`, `file:` and `link:` in `package.json`, or a workspace, also one that lies in a folder above. A project file that can't be read or
  understood counts as if it did. The card lists up to five of those the project holds, each name in quotes and cut at 80 characters. The yes for the outer project
  then covers only lines that name nothing: `pytest`, `cargo test`, `npm test`, `go test ./...`, also with options that take no value or whose value is a
  number or one of the tool's own words (`pytest --tb=short`, `make -j 8`). A file or folder in the project runs alone too (`pytest tests`, `python -m unittest mypkg` with
  the package there or under `src`, a link by where it leads); one inside another project needs that project's yes as well, and a folder around one
  is covered. Any other name, filter or value asks each time (`cargo test -p x`, `pytest -k x`). Tools don't always read a name as a
  path: `cargo test -p x` runs alone when a folder `x` lies there, also if another project is called `x`, so `cargo test -p tests` runs alone in most projects.
  A script in `package.json` may name what it likes. What a build tool wrote is no other project: a folder called `.next`, `target`, `build`, `dist`, `out`, `node_modules`,
  `.tox`, `.nox`, `.venv`, `venv`, `env`, `__pycache__` or `coverage` that git ignores, with no `.git` in it and no link in it to a folder of another
  repository, and that isn't part of a clone inside the project. `~/.pyenv`, `~/.nvm` and `~/.local/share/pnpm` are no other repository, but a clone in them is, and so is
  a folder link to a place in them with a clone below it.
  Elsewhere in the project a folder link into another repository counts as another project too, unless the link itself has one of those names. The Python of a
  virtual environment in the project (`.venv/bin/python -m pytest`) may lie outside it, but not in another project and not if Arty wrote it. It must be in one of the folders of tools above or in one Arty can't change. The line also asks when
  the environment holds an editable install of anything outside the project, other than from those folders. A `.gitignore`
  below the top counts only if git tracks it. Git commands ask once Arty wrote one of your git settings files: your own, one that `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM` or
  `XDG_CONFIG_HOME` names, or one they include. Your own git settings count, also those `GIT_CONFIG_GLOBAL` named before Arty started, if that is a file of yours
  outside the project. Without git, or when git fails or the search takes too long, no folder is output. Output counts too once git
  tracks something in it or a project file points into it, and a line that names one with a project file in it asks. A workspace pattern that crosses a link
  counts as leading outside. Without another project inside, names and
  filters run alone. `python -m unittest` with a module that isn't in the folder or its `src` always asks, as it comes from elsewhere. You can take a yes back
  under **Chrome sites…** in the tray menu. Package commands also ask when an `.npmrc`, `.yarnrc`,
  `.yarnrc.yml`, `pnpm-workspace.yaml`, `bunfig.toml` or `package.json` of the project holds anything but ordinary settings
  (`script-shell`, `yarnPath` or a `packageManager` from an address starts a program), or when there is a `.pnpmfile.cjs`,
  `package.yaml` or `package.json5`; the person's own files in the home folder don't count. In a line with several commands, whatever shows content or runs a script asks
  once something before it can change files or the branch (`git pull && git show`, `git pull && pytest`),
  but `npm run build && npm test` runs alone when each half would. `cd` to one plainly written folder
  inside the home folder changes nothing: what follows is judged as if typed there (`cd app && cat x`). After a
  folder that can't be told for certain (`cd $X`, `cd a*`, `cd -`) it asks, and so does a line that goes through a folder that
  doesn't exist or can't be read (`cd nowhere/..`), or by a bare name while `CDPATH` is set. A line is looked at again right
  before it runs, and asked about if `package.json` or the branch changed. Git asks when the repository's own settings
  hold anything but ordinary ones, as `diff.external`, a textconv or a pager starts a program. `git show`, `git diff`,
  `git log -p` and `git grep` without a file ask in a repository that holds a private file, for older versions also one
  that was removed since, or when that can't be looked up within the second. Private files are known by their name in any folder and any case (`.env`,
  `.npmrc`, `.netrc`, `*.key`, `*.pem`, `id_rsa`, `id_work`, `credentials`, `secrets.yml`, `service-account*.json`, everything in `.ssh`
  or `.aws` and the like, the list is in `private_names.py`; `id_map.py`, `secrets.ts` or a Keynote file such as `slides.key` is none): reading, copying or searching one asks. Names are judged first
  and without a time limit; if looking up wildcards and folders then takes over a second, the card is shown.
  Everything else asks first, and so does any line Arty can't follow: a `$(...)` or backtick, arithmetic, a variable
  or wildcard in a command's name, a quoted or escaped command name, a here-document, `xargs`, `shopt` or `set -o`,
  setting or exporting a variable (`printf -v` included) other
  than a few language, time zone, terminal and display ones, an invisible or control character, or a line over 8 KB.
  Lines that list every variable (`env` or `export` on their own, `printenv`, `set` with nothing after it, `jq`
  reading `env` or using escapes in its program, `ps e`), print a variable other than a short harmless list (home,
  user, folder, path, shell, language, terminal, display, host name and the line's own loop names), list `git config`
  or `pip config`, read credential keys, remote addresses or `core.sshCommand` from git settings or `git remote -v`,
  read a repository's `.git/config`, `gsettings` password or login keys or `~/.gitconfig`, or reach another program's
  `/proc` files, even after a `cd`, through a wildcard or through a link, ask first too. `python -m` modules such as
  `json.tool` ask like a project's tools when the folder holds a file Python would take instead (`json.py`). After an allowed line Arty notes the
  files and folders it added or changed in the folders it ran in or named, and after lines that unpack, copy, sync or update from git (`tar`,
  `unzip`, `rsync`, `cp`, `patch`, `git pull` and the like, or a script piped into a shell) it also looks four levels
  down and counts a whole top folder as changed when anything inside it changed, or when it has too many entries to
  check. `git` asks inside a folder Arty recorded that way and inside a repository whose git folder isn't a `.git`
  folder (a bare repository, or a `.git` file or worktree pointing at one), since its settings can run programs. Arty
  follows git's own search for the repository, skipping a `.git` folder that isn't a real one as git does, but does
  not apply `GIT_CEILING_DIRECTORIES` or `safe.directory`; both only make git stop earlier, and neither has been
  tested with this check. `go` aimed at a package from the internet asks first. After Arty writes your global git
  settings or the `less` key file, `git`, `less` and `man` ask first. Arty keeps that list and the projects with a yes in private files
  next to its restore points; if one can't be read or goes missing, they ask. Commands that read or change these files or
  the restore points ask first, and Arty's own file tools refuse them. On Windows, PowerShell commands are checked
  against a list of risky patterns, must be plainly readable too, and run without a card only when every program is a known reader, a
  plain listing by `gh`, `kubectl` or `terraform` (never of secrets) or one of a project's own tools, with the same yes. A program typed with its path counts as known only in the system's program folders, never in
  a temp folder. A place on another machine (`\\server\share`), a device such as `CON`, a stream behind a file's name
  (`notes.txt:hidden`, `-Stream`), a drive that holds no files (`HKCU:`) and any drive letter but the system's, your home's and those of projects you said yes to ask first, and Arty doesn't look at the other machine before your yes. The card shows the whole command, keeps its line breaks and
  spells out invisible characters. A new card flashes **New question** and ignores clicks, Enter and Space for its
  first second on screen, so keys or a click meant for something else cannot answer it. Commands that name a known
  mouse or keyboard tool (`xdotool`, `ydotool`, `wtype` and the like) or an input device are refused, so typing goes
  through the checked tools; a tool missing from that list gets the card like any other unknown program. A known list
  of places is off limits: password managers, keys, browser profiles, chat apps, `.env` files, shell, editor and
  console history, `pip` settings, cloud and package-registry logins and Arty's own settings. The list can't name
  every app, so the card is still the last check. A command that holds the name of one of Arty's own private files
  (the taught voice, the settings, tokens and pairing files) is refused wherever the file lies, also when the name is
  quoted, split, escaped or a wildcard that could match it: classes such as `[[:lower:]]`, `[^a]`, ranges, braces, `@(...)`,
  `**` and the wildcards of PowerShell and `cmd` are matched as those shells match them, and what can't be worked out counts as a
  match. When a private name is only the text a search looks for or a commit message, the card is shown instead.
  Folder options
  such as `git -C`, `--work-tree`, `env -C`, `make -C` and `tar -C` are followed like `cd`, and so are paths inside
  a git version (`HEAD:folder/.env`). In Arty's own data folder, or a git checkout that holds it, commands that can
  pick up files nobody named always show the card: `git add -A` or a folder, `git show`, `git diff` and `git log -p`
  without a file, content searches, copies and archives; on Windows too, where the same goes for a line that lists files there
  and hands them on to anything but sorting, counting or showing the list (`gci -Recurse | Select-String`, `| % { gc $_ }`,
  `| Copy-Item`), and for .NET calls such as `[IO.Directory]::GetFiles` on that folder. **What a list like this can't promise:** it
  reads the text of a command, not what a program does. A name put together while the command runs (by a script,
  `printf`, a decoder, PowerShell's `-f` or `[char]`) isn't recognised: on Linux and macOS such a line gets the card,
  on Windows it may run without one. Files you let Arty copy, pack, rename or commit are ordinary files afterwards;
  in a folder that was moved or copied only the names above are still known, and a search through that folder isn't
  stopped. Read a card before you allow it, and keep secrets you can't lose out of reach of the account Arty runs in. Searches such as `grep -r`, `rg` or `find`, and copies or archives
  of whole folders, run inside ordinary folders and are refused when they would walk through those places, also
  through a link inside the folder; a folder with too many entries to check for such links asks first. Known gaps:
  listings that only show names (`ls -lR`, `tree -l`, `du -L`) still follow links, so a name inside an off-limits
  place can show; network lookups such as `ping` and `host` run without a card and can carry a short name out; files
  under `/sys` read without a card; a `GIT_DIR` set in your own environment before Arty starts is not followed,
  though `git show`, `git diff` and the like without a file then ask;
  `XDG_*` variables count as harmless; `grep -r` or `rg --hidden` inside a repository can read its `.git/config`;
  folders more than four levels down can change unnoticed, and so can files written by a script whose contents Arty
  can't follow; and an allowed line can delete Arty's list of written files and its mark together, after which the
  list starts again empty.
  Before clicking, typing, pressing keys or scrolling, Arty checks that a password manager isn't the window in
  front. That check needs to know which window is in front: Windows, X11 and KDE on Wayland say, GNOME on Wayland only with
  accessibility on ([how](../../docs/desktop-control.md#which-window-is-in-front-by-desktop)), and other Wayland desktops
  don't say at all. Without it, input goes to
  whichever window has focus, so keep password managers closed while Arty is using the computer.
- **Models** - the menu next to Arty's name lists **Arty Auto** first (the default: it picks the model for each
  message, and each reply says which model and role it used), then every model Arty offers, once each. The bar
  above the message box shows turns, steps, speed, tokens, cache hit and how full the context window is.
- **Memory** - the **MEM** chip lists what Arty remembers, with search, add, edit and forget; changes reach every
  chat on every app. Each fact says where it came from, and forgetting asks once and names what goes. A **Recently learned** box on top shows what Arty picked up lately, when and from where, with
  **Forget the last 10 minutes** to take back everything it learned in that time.
- **Updates** - the **UPD** chip shows reminders, briefings, task results and approvals with a count of new ones.
  New ones are read out, and pop up as a desktop notification while the window isn't focused.
  The **Later** tab beside Updates lists this device's questions and jobs, their place in line and when they
  start, with **Answer next**, Cancel and **Open the answer**. Say yes when Arty offers to answer later. The desktop
  notification for an answer leaves the question and the answer out.
- **Undo** - when Arty sends an email or deletes something for you, a bar above the message box says what will
  happen, counts down the seconds and has an **Undo** button. It only checks while Arty is answering or something is
  held. If the GPU is busy, a line under the orb says why and how long a reply would take. The **Undo** tab
  beside Later lists what Arty added in the last two hours or is still holding, each with one **Undo** button.
- **Thumbs** - a thumbs up and thumbs down under each of Arty's replies, with a box for the reason you can skip. They are left off replies from private
  models, and Arty keeps nothing from a rating it refuses.
- **Screen and clipboard** - "Ask about my screen" (**Ctrl+Alt+Space**) and "Explain what I copied"
  (**Ctrl+Alt+E**) from the tray.
- **Always there** - a small window in Arty's own style that lives in the tray. **Ctrl+Shift+A** shows or hides it,
  with transparency, keep-on-top and start-with-the-PC in the tray menu.
- **Calls** - the phone button calls Arty: it picks up with a greeting, then listens and answers in turns, talking
  the way people do on the phone. The call bar has a timer, **Mute** and **Hang up**; notifications aren't read out
  during a call.
- **Noticing** (off by default) - with `notice: enabled: true` in `arty_config.yaml`, Arty says something when you
  come back after `away_minutes` (20) away, or after `focus_minutes` (120) in one app, at most once every 30 minutes.
  Windows reads the time since your last key press or mouse move. On Linux it uses the desktop's idle time, or
  where the desktop won't give that (KDE on Wayland), how long the screen has been locked. Spotting long stretches
  in one app needs the app in front, which KDE on Wayland only gives with `kdotool` installed. Nothing is stored.
- **Link to starfire Desktop** - starfire Desktop on the same PC can pair with Arty and ask for computer steps.
  **Link starfire…** in the tray menu shows a 6 digit code (one use, two minutes, five tries and it is gone). Each step
  a linked app asks for shows an Allow / Not now card first, whatever Arty would have done on its own, and needs
  **HANDS** on. From 1.6.0, when both apps run as you on the same computer, starfire Desktop links by itself and
  the code is only needed as a fallback. **Unlink** in the same screen, or in starfire Desktop, ends it. From 1.6.0 starfire Desktop is told
  what it may ask for (look at the screen, open a page in one of your connected browsers) and can ask Arty to open a
  page, with a card naming the browser and the whole address. How the pairing, the cards, window screenshots and
  opening pages work: [Linking Arty Desktop to starfire Desktop](../../docs/desktop-starfire-link.md).
- **Your browser** - add [Arty for your browser](../../extensions/browser/README.md) (Chrome, Edge, Brave, Chromium
  and Firefox) and it can open, read, scroll, look at, click and type in your own tabs too. Not released yet, coming
  in Arty Desktop 1.6.0 with extension 1.6 or newer: Opera and Vivaldi, and choosing a browser by name. With it paired in
  several browsers, ask for one by name ("open the BBC in Firefox"); Arty is told which are connected, and asking for
  one that isn't gets an answer naming those that are, never another browser instead. Choosing by name needs
  extension 1.6 or newer.
  Pair it once with the code under **Chrome sites…** in the tray menu, or, from Arty Desktop 1.6.0 with extension
  1.7, not at all: Arty finds browsers that have the extension and connects them by itself through native
  messaging ([how](../../extensions/browser/README.md#pairing-by-itself)). The **Browsers** section of that screen
  shows each one with one line saying whether it is connected, and a **Connect** button that sets up what Arty can
  by itself; it also switches this off, and on Linux switch it off before deleting the AppImage. The same screen lists
  the sites Arty may use, each with a **Forget** button. Once Arty has read a page in your browser, any command, file change or link it
  opens in that same reply asks first.
- **Arty's own browser** - from 1.6.0 Arty can also run a separate browser of its own, not signed in to anything of
  yours, to look things up: [Arty's own browser, screen control and quizzes](../../docs/desktop-control.md).
- **Screen control** - from 1.6.0, off until you tick **Let Arty control the screen** in the tray menu: Arty can
  click, drag, type and send a Discord or Slack message on your screen, asking every time with the exact name and text, with
  a red bar and Stop button while it works, stopping the moment you touch the mouse or keyboard
  ([how](../../docs/desktop-control.md#screen-control)).

---

## Download

Download the file for your system from the [Releases](../../../../releases) page (it's also built into
`release/` from source). Each is one file with its own Python, the voice and speech models and a starter config, so it
runs on a PC that has never seen this project.

> **On Linux, Arty Desktop works properly on Debian 13 with KDE Plasma. On Windows it targets Windows 10 and 11.**

### Linux

```bash
sudo apt install libfuse2t64   # FUSE, to run AppImages
chmod +x Arty-1.9.0-x86_64.AppImage
./Arty-1.9.0-x86_64.AppImage
```

On start, Arty checks for the system packages it needs (PortAudio for the microphone, a clipboard tool, a screenshot
tool for your desktop, `xdg-open`, `xprop` on KDE, `xdotool` on X11). If any are missing it lists them and offers to
install them through your desktop's password prompt (pkexec with apt, dnf, pacman or zypper), then restarts its local
service to use them. "Don't ask again" remembers the choice in `~/.config/Arty/skipped-dependencies.json`. A run from
source also reinstalls the Python packages whenever `server/requirements-linux.txt` changes.

### Windows

Run `Arty-Setup-1.9.0.exe`. It installs for your own account (no administrator needed), carries its own Python and
the Microsoft Visual C++ runtime the speech engine uses, and adds a Start menu and desktop shortcut. The installer is
not code-signed, so Windows SmartScreen shows "Windows protected your PC" the first time: choose **More info**, then
**Run anyway**.

On Windows Arty looks at the screen with Pillow and clicks, types and scrolls with the Win32 `SendInput` call, so there
is nothing extra to install. Commands run in Windows PowerShell, and anything destructive (deleting, killing
processes, registry and firewall changes, downloads, installs) asks you first. Windows blocks input into programs
running as administrator, so Arty cannot click or type in those. Reading other apps' notifications aloud is not
possible on Windows (it needs a packaged-app listener), so that one tool is Linux only; Arty's own notifications work.
"Start with the PC" in the tray menu uses Windows' own login items.

### macOS

Open `Arty-1.9.0-x64.dmg` (Intel Macs) or `Arty-1.9.0-arm64.dmg` (Apple Silicon) and drag Arty to Applications. A
`-mac.zip` of the same app is there too. The app is not notarised, because that needs a paid Apple developer account,
so macOS blocks it the first time:

1. Open Arty from Applications and choose **Done** (not the button that moves it to the Trash).
2. Open **System Settings > Privacy & Security**, scroll down to **Security**, choose **Open Anyway** beside the message
   about Arty, then **Open Anyway** again, and confirm with your password or Touch ID. The button goes away about an hour
   after a try: open Arty again to bring it back.
3. On macOS 14 or older, right-click **Arty** and choose **Open**, then **Open** again, does the same.
4. Or, in Terminal: `xattr -dr com.apple.quarantine /Applications/Arty.app`.

Never turn Gatekeeper off for this. Arty asks for the microphone the first time you talk to it, the camera when it first uses it, and
**System Settings > Privacy & Security** is where **Screen Recording** and **Accessibility** are allowed so it can
look at the screen and click and type. The app carries an ad hoc signature that changes with every build, so macOS may
ask for these again after an update. Arty does not update itself on a Mac: the new-version notice opens the release
page, and a newly downloaded copy needs the steps above once more. The tray icon is in the menu bar.

The first run opens a **Connect to Arty** screen: enter your brain's address (`http://<brain address>:8081/v1`) and
the Arty API key, and, for use away from home, the Cloudflare address and Access token. Arty checks them against your
brain before saving them to `~/.config/Arty/arty_config.yaml` on Linux, `~/Library/Application Support/Arty/arty_config.yaml` on a Mac or `%APPDATA%\Arty\arty_config.yaml` on Windows (readable by you only), then restarts its local service
to use them. **Connect to another Arty…** in the tray menu changes them later. **Link a phone…** in the tray menu
shows a one-use QR code for the Android and iPhone apps to scan (two minutes, no keys in it) and lists the linked
phones, each with **Remove** ([docs/connecting-a-phone.md](../../docs/connecting-a-phone.md)).

## Setup From Source

```bash
./setup-linux.sh        # Python venv, Kokoro voice model, Electron
cd app && npm start     # starts the local service too
```

On Windows, from PowerShell:

```powershell
.\setup-windows.ps1     # Python venv, Kokoro voice model, Electron
cd app; npm start       # starts the local service too
```

On a Mac:

```bash
./setup-macos.sh        # Python venv, Kokoro voice model, Electron
cd app && npm start     # starts the local service too
```

Settings are in `arty_config.yaml` (created from `arty_config.example.yaml` on first run, and not in git).
`brain.api_key` is the Arty API key. If you move the folder, `./fix-venv.sh` repairs the venv's paths.

Building the installer: `./build-app.sh` (needs rsync and network access; it downloads a standalone Python 3.12),
then copy `app/dist/Arty-*.AppImage` to `release/`. On Windows, `.\build-installer.ps1` (needs Node.js and the
Microsoft Visual C++ runtime on the build machine; it downloads Python 3.12 and the models) writes
`app\dist\Arty-Setup-*.exe`. On a Mac, `PY_SHA256=<sha256 of the Python archive> ./build-app-mac.sh` builds the disk image and zip for the Mac it runs on
(needs rsync, Node.js and network access; it downloads a standalone Python 3.12 for that processor) and writes
`app/dist/Arty-*.dmg` and `app/dist/Arty-*-mac.zip`; run it on an Apple Silicon Mac for arm64 and on an Intel Mac for x64.

## New Versions

Arty Desktop asks GitHub for the latest Arty release (drew-codes-things/Arty) a minute after it starts and then once a day, and compares its tag with its own version. When a newer version is out, a small notice says so with a button that opens the release page in your browser; nothing is downloaded for you. Dismiss it and it stays away until the next version. Turn it off with **Tell me about new versions** in the tray menu.

## Tests

```bash
.venv/bin/pip install -r server/requirements-dev.txt
.venv/bin/python -m pytest server/tests
cd app && npm test      # the desktop app's dependency checks
```

On Windows use `.venv\Scripts\python.exe` in place of `.venv/bin/python`; the suite skips the Linux-only tests there
and runs the real PowerShell ones.

---

## Tested On

Debian 13 (trixie), KDE Plasma 6.3.6 in a Wayland session (the window runs through XWayland,
`--ozone-platform=x11`), Linux 6.12, on an Intel Core i5-7300U laptop. Electron 44, Node 20.19.2, Python 3.13.5 for
the source setup and the AppImage's bundled Python 3.12.14, with the brain on the homelab over the LAN.

Windows 10 Pro 22H2 (build 19041) in a virtual machine, with the installer's bundled Python 3.12.10 and Electron 44.
Typing, clicking, screenshots, window moves and the command tool were run on its real desktop. A machine with a
microphone, speakers, Wi-Fi, Bluetooth, a screen with brightness control and a Windows 11 install have not been tried.

macOS: tried on an Intel Mac. Not tried on Apple Silicon.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.

The voice and computer-control plumbing is adapted from MIT-licensed projects and stays under MIT; see
[NOTICE](NOTICE).
