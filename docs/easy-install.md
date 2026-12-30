[Arty](../README.md) / [Docs](README.md)

# Installing Arty the Easy Way

One command puts Arty's brain on an ordinary Linux machine, a Mac or a Windows computer, as a service under a locked-down account of
its own, and a few pages in your browser set it up. You don't need Proxmox, a second machine or a graphics card in this one. The full home setup, with Arty's own computer and the homelab
tools, is still [Setting up Arty](setup.md).

- [What you need](#what-you-need)
- [Linux: one command](#linux-one-command)
- [macOS](#macos)
- [Windows](#windows)
- [Proving that it can't read your home folder](#proving-that-it-cant-read-your-home-folder)
- [Docker](#docker)
- [The setup pages](#the-setup-pages)
- [Who can reach it](#who-can-reach-it)
- [Changing your answers](#changing-your-answers)
- [Updating](#updating)
- [Removing it](#removing-it)
- [From an earlier version](#from-an-earlier-version)
- [What you don't get yet](#what-you-dont-get-yet)

## What You Need

- **Debian 13, Ubuntu 24.04 or Fedora, or newer releases of them,** with Python 3.12 or newer. Anything else: the [Docker way](#docker).
  Or a [Mac](#macos) or [Windows](#windows).
- **About 2 GB of memory and 1 GB of free disk** for the brain. If `/opt` is a disk of its own, it needs 100 MB. The model needs far more, wherever it runs.
- **An engine with a model.** Any program with an OpenAI-style address (`/v1/chat/completions`) works, such as
  [ArtyEngine](https://github.com/drew-codes-things/ArtyEngine). It may run on this machine, on another one at home, or be an online service.
  Pick a model that can use tools, or Arty can chat but not act.

## Linux: One Command

Get a copy of this repository, look at what it would do, then run it:

```sh
git clone https://github.com/drew-codes-things/Arty.git
cd Arty
sudo ./install/install.sh --dry-run
sudo ./install/install.sh
```

It first checks the system, Python, memory, disk, graphics card and port, and stops with the reason if something is
missing. Then it shows what it will do and waits for your `yes`. It downloads nothing.

| What | Where |
|---|---|
| The program, owned by root | `/opt/arty`, with the version before kept for going back |
| Your chats, memory and settings | `/srv/ai/brain` and `/srv/ai/memory` |
| Your keys, made on your machine | `/srv/ai/secrets` |
| The service | `brain.service`, under the account `arty`, which can't log in, with the locks from [Its own account](setup.md#its-own-account) |
| The command for later | `sudo arty-install` |
| The list of all it made | `/opt/arty-install.json`, owned by root |

If a folder, file, service or account it needs is there already and isn't on that list, it stops, says which one and changes
nothing. So it also leaves an Arty that was set up another way alone, and a service file that you changed yourself: put your own
settings in an extra file with `sudo systemctl edit brain.service`.

| To | Run |
|---|---|
| Use another port | `sudo ./install/install.sh --port 9000` |
| See how it stands | `sudo arty-install status` |
| Get a new setup code | `sudo arty-install setup` |
| See the key for the apps | `sudo arty-install key` |
| Prove that Arty can't read your home folder | `sudo arty-install check` |
| See what a removal would do | `sudo arty-install remove --dry-run` |
| See the optional parts, their size and packages | `sudo arty-install parts` |
| Add one | `sudo arty-install parts documents` (or `pictures`, `sound`) |

Optional parts are packages of your own system, which checks their signatures. The size is looked up without the network, so it
can be unknown until you say yes.

## macOS

**This part was tested only against a made-up Mac so far, not on a real one.** Look at the steps first.

You need Python 3.12 or newer from [python.org](https://www.python.org/downloads/macos/), which installs it for everybody. The one
from Homebrew changes its place with every update, so it isn't used. That Python knows no certificates of websites until you run its own command once,
which downloads them, and without them Arty can't reach an online engine. The installer says so if they are missing. For Python 3.13 it is:

```sh
sudo "/Applications/Python 3.13/Install Certificates.command"
```

Then:

```sh
sudo ./install/install.sh --dry-run
sudo ./install/install.sh
```

The first command prints every step, with the exact commands, and changes nothing. The second prints the same list, asks and does it.

| What | Where |
|---|---|
| Everything of Arty | `/Library/Arty`, with your data in `/Library/Arty/data` and the log in `/Library/Arty/log` |
| The service | `/Library/LaunchDaemons/home.arty.brain.plist` |
| The account | `_arty`: hidden, without a shell, a home or a password |
| The rules | `/Library/Arty/sandbox.sb` closes `/Users`, `/Volumes` and root's home to the service, whatever the rights of a folder there are |
| The command for later | `sudo /Library/Arty/arty-install`, with `status`, `check`, `setup`, `key` or `remove` |

An update or a removal stops the service, then ends the helpers that macOS itself started for the account `_arty` (such as `cfprefsd`), with
`launchctl bootout user/<its number>`. If something of the account still runs a minute later, it stops there and changes nothing more.

macOS calls the program that applies the rules, `sandbox-exec`, outdated. If a later macOS drops it, the service doesn't start,
instead of starting without the rules. The log isn't shortened by itself.

## Windows

**This part was tested only against a made-up Windows so far, not on a real one.** Look at the steps first.

You need Python 3.13 or newer from [python.org](https://www.python.org/downloads/windows/), installed for all users, and its list of
time zones, which Windows doesn't have. Take the "Windows installer (64-bit)" of a release there and tick "Install Python for all users" under
"Customize installation". The newer Python install manager installs for one person only, and Arty's account can't read that one. In a command prompt (cmd) that you opened as administrator, with
[Git](https://git-scm.com) installed. It opens in the folder of Windows itself, so the first line goes to your own:

```bat
cd /d "%USERPROFILE%"
git clone https://github.com/drew-codes-things/Arty.git
cd Arty
py -m pip install tzdata
py install\arty_install.py --dry-run
py install\arty_install.py
```

| What | Where |
|---|---|
| Everything of Arty | `C:\Program Files\Arty`, with your data and the log in its folder `data` |
| The service | `ArtyBrain`, with one privilege left of all that Windows gives |
| The account | `NT SERVICE\ArtyBrain`, which Windows makes for this one service. It has no password and nobody can log in with it |
| Its rights | It may change its own folders in `data` and read the program. Nothing else on the disk gets new rights |
| The command for later | `cmd /c "C:\Program Files\Arty\arty-install.cmd"`, in PowerShell and in cmd, with `status`, `check`, `setup`, `key` or `remove` |

An install or an update stops the service first and looks for links after that. A link anywhere in Arty's folders stops it before any right is
changed, because Windows passes rights on to all that is in a folder. If one shows up while the service stops, the service stays stopped: move the link away and run it again.
It also waits until nothing of the account runs any more. A process whose owner Windows doesn't tell doesn't stop an install or an update.
`remove --data` is stricter: it looks before anything is stopped, deletes nothing beside such a process and names it, unless it is one of Windows' own (the numbers 0 and 4,
`Registry`, `Secure System`, `Memory Compression` and `vmmem`).

`setup`, `key` and `check` ask the running service, which makes the code or reads the key itself. The question is a file in `C:\Program Files\Arty`,
the answer one in `data`. Only administrators can change those two folders, and only they and Arty can read the answer, which is deleted right away.
If something keeps the answer open for more than ten seconds, the installer names the file for you to delete.
If the service doesn't run, run the installer again, which starts it.

Windows closes your home folder to other accounts by itself, so nothing is changed there. If you once opened it to everybody, Arty
can read it too, and `check` says so. Tools that open files are refused on Windows for now, because the
[tool rules](tool-sandbox.md) only know Linux paths. Chatting doesn't need them.

On both systems Arty can be reached from the machine itself only, and there are no optional parts yet. From any machine,
`python3 install/arty_install.py --system macos --dry-run` (or `windows`) shows the steps for that system.

## Proving That It Can't Read Your Home Folder

`arty-install check` doesn't look at settings. It becomes Arty's account, under the rules of the service, and tries to open the home folder
of every person on the machine, wherever it is, and up to 50 files and folders in it. The homes come from the system's own list of accounts:

- **Linux:** inside the running service. If a setting of yours gave the service more groups or capabilities than its account has, it says so
  and proves nothing.
- **macOS:** with the same account and the same rules, after it saw that the service runs under that account.
- **Windows:** the running service does it itself when it is asked.

It says how many homes it tried, and for each how many places of how many, and names a home that is not there. It never shows what is in a
file. It ends with an error when one opens, when there was no home to try, when the service
doesn't run or runs under another account, and when the same try can't open Arty's own folder, because then it proves nothing.

## Docker

You choose the exact Python image once, by its checksum (digest). Look it up, compare it with the one on the image's
page if you like, and write it in the file `.env` in the `install` folder:

```sh
git clone https://github.com/drew-codes-things/Arty.git
cd Arty/install
docker buildx imagetools inspect python:3.13-slim-trixie
echo "ARTY_PYTHON_DIGEST=sha256:<the digest it shows>" > .env
docker compose up -d --build
docker compose logs arty
```

The third command shows many codes. The one to copy is in the line `Digest:` near the top: put what stands after `sha256:` there in
the place of `<the digest it shows>`.

On Windows, don't use the line with `echo`: some of its terminals write the file in a way Docker can't read. Make the file `.env` with a text editor
instead, with `ARTY_PYTHON_DIGEST=sha256:<the digest it shows>` as its only line.

The log shows the setup code. If it shows nothing yet, Arty is still starting: wait a few seconds and run the last command again. The container isn't root, can't write to its own files, has no extra powers and keeps
everything of yours in the volume `arty_arty-data`. No key is in the image: they are made in the volume on the first start.

- **An engine on the same machine** is at `http://host.docker.internal:<port>/v1`. It has to listen on more than
  127.0.0.1 for a container to reach it, so give it a key.
- **Another port:** add `ARTY_PORT=9000` to `.env`.
- **Optional parts:** add `ARTY_PARTS=documents pictures sound` (or some of them) to `.env`, then
  `docker compose up -d --build`. In `.env` they are remembered for the next update.
- **The key for the apps:** `docker compose exec arty python3 brain/setup_code.py key`.

**How long it takes.** One run on 24 December 2026, on a busy computer with 12 processor threads and a fast line, with nothing of
it downloaded before. The model was a stand-in that answers at once, so the speed of your engine comes on top. Nobody has timed the
reading and typing, or the installers for Linux, macOS and Windows.

| Step | Time |
|---|---|
| Look up the digest | 1.1 seconds |
| `docker compose up -d --build`, with the download of Python | 12.3 seconds |
| From "Finish and start Arty" until the web app opens | 6.8 seconds |
| Remove everything | 1.8 seconds |

The copy of this repository came from the same computer in that run, so the time of `git clone` isn't in the list.

## The Setup Pages

Open the address the installer printed and type the code. It works once and for 24 hours. The pages answer only on the
machine itself and close for good when you finish. On a machine without a screen, forward the port from your computer
and open `http://127.0.0.1:8081/setup` there:

```sh
ssh -L 8081:127.0.0.1:8081 you@<your machine>
```

1. **You:** your name, time zone and the help line Arty names when someone may be in danger. The one filled in is
   for the United Kingdom, so change it for your country.
2. **The engine:** its address, and its key if it has one, on your network or online.
3. **The model:** the ones the engine offers, with an estimate of what suits this machine. Arty then really asks it
   something and checks whether it can use tools. If the engine offers [extra runtimes](settings-in-apps.md#extra-runtimes),
   one line links to their page.
4. **Optional parts:** what each gives, its size and what it needs. The pages install nothing: they show the command.

The last page shows the key for the apps, only once, and names the command that shows it again. The iPhone web app is at `/ios/`, and Arty Desktop takes the address and the key.

To ask your first question right away, open `http://127.0.0.1:8081/ios/` in the browser of the same computer: the web app works there too.
Choose "Enter details manually", paste the key under "App key", leave the two Cloudflare fields empty and choose "Connect".

An online service gets only what [Online models](online-models.md) lets out.

## Who Can Reach It

Only the machine itself. Opening it to your home network is your choice:

- **Linux:** `sudo arty-install reach home`, and `sudo arty-install reach machine` to close it again.
- **Docker:** change `127.0.0.1:` in front of the port in `install/compose.yaml` to your machine's own address.
  Finish the setup pages first. Then run `docker compose up -d`. From then on, open Arty at that address on the machine itself too.
- **macOS and Windows:** not yet.

On the phone, the address is then `http://<the machine's address>:8081`. Choose "Enter details manually" there: over plain http the
iPhone web app can't use the camera, so it can't scan the code.

Requests need a key, but plain http can be read by others on the network. Never forward the port from your router: for
use away from home see [Cloudflare](cloudflare.md).

## Changing Your Answers

`sudo arty-install setup` opens the pages again with a new code and your answers filled in. With Docker:

```sh
docker compose exec arty python3 brain/setup_code.py again
docker compose restart arty
```

If the new code can't be made, Arty goes on as before. On macOS and Windows it starts anew for the pages. If that fails, it says so: run the installer
again, which starts Arty and shows a new code. On Linux it names the command too: `sudo arty-install setup` once more.

Arty doesn't answer until you finish them. Everything else is in `/srv/ai/brain/live-settings/brain.json`, and how Arty
talks is in `persona.md` beside it. An update keeps what you changed in both.

## Updating

Get the new version and run the same command. Your data and settings stay.

- **Linux:** `git pull`, then `sudo ./install/install.sh`. If the new version doesn't answer within 90 seconds, the one before is put back.
  If it was cut off, run it again: it finishes, or puts the version before back. Arty is stopped before the rights of a folder change. If nothing is new, it keeps running.
- **macOS and Windows:** the same as on Linux, with the command you installed with. The account and the port stay too. Arty is always stopped and
  started again here, even if nothing is new.
- **Docker:** `git pull`, then `docker compose up -d --build` in `install`. Look up a new digest now and then for fixes to Python and Debian.

Arty has no backup of its own in this kind of install: copy `/srv/ai`, or the volume, while it is stopped.

## Removing It

- **Linux:** `sudo arty-install remove` takes the program and the service away and keeps your data, so a later install carries on
  with it. `sudo arty-install remove --data` also deletes your chats, memory, settings and keys, after you type
  `delete my data`. After a removal without `--data` the command is gone: use `sudo ./install/install.sh remove --data`. Only what is
  on the list goes, and only if it still is what the installer made. Anything else in those folders is named before the question,
  such as a file of another account, or a copy that root put in the data. It stays, unless you type `delete these too`.
  A mounted disk or folder always stays, with the folders above it, and so does what a link leads to. The service is always stopped.
  If you changed `brain.service` itself, it is kept as `brain.service.changed` beside it. While anything of Arty still runs, nothing
  is deleted: it names what runs. What stays also stays on the list, and the list goes when nothing
  on it is left. A removal that was cut off can be run again. After `--data` only the empty lock file `/run/arty-install.lock` is there until the next restart.
- **A link in your data:** when `/srv/ai/memory`, or anything in your data, is a link to another place, what is there stays. It belongs to the
  account `arty`, so the account stays too, or those files would have no owner. The removal names these places before it asks. Delete them or
  give them to yourself with `sudo chown -R`, then run the removal again, and the account goes as well.
- **macOS and Windows:** the same command with `remove`, `remove --data` and `remove --dry-run`. Without `--data` the data, the account and
  the list stay for a later install. With it, nothing is deleted if a mounted disk, a link in the place of a folder or, on a Mac, a
  file of another account is in the data, or if a link leads to files of the account: it names them, and you move them or give them
  to yourself first. Windows isn't asked whose files they are, so there every place where a link leads counts. It names the link: delete the link itself, never what it leads to.
  For a link to a folder that is, in PowerShell `cmd /c 'rmdir "<the link>"'`, in cmd `rmdir "<the link>"`, without `/s`. Keep the single quotes in PowerShell: between
  double quotes it would run a name such as `$(...)`. If the name itself holds a `'`, type that sign twice there.
  `remove --data --dry-run` names all of this too. On Windows it also deletes the profile folder that Windows itself makes for the account, usually
  `C:\Users\ArtyBrain`.
- **A removal that stops half way,** on any of the three, says that the service is stopped, or still stopping, and names the one command that starts Arty again.
- **On a Mac** the empty lock file `/private/var/run/arty-install.lock` is there until the next restart.
- **macOS lets only a program with full disk access delete an account,** so `remove --data` looks for that right before anything is deleted.
  In the Terminal app: System Settings, Privacy & Security, Full Disk Access, and switch on Terminal. Over ssh: System Settings, General,
  Sharing, the (i) beside Remote Login, and switch on "Allow full disk access for remote users". Sign in anew after that. You can switch it off again when Arty is gone.
- **Docker:** in the `install` folder, `docker compose down` keeps the volume. `docker compose down --volumes` deletes it with everything in it,
  and `--rmi all` takes the image away too. Docker keeps a cache of what it built, which it shares with your other images.

To remove everything, with your chats, memory, settings and keys, it is one command. On Linux, macOS, Windows and with Docker, in this order:

```sh
sudo arty-install remove --data
```

```sh
sudo /Library/Arty/arty-install remove --data
```

```bat
cmd /c "C:\Program Files\Arty\arty-install.cmd" remove --data
```

```sh
docker compose down --volumes --rmi all
```

The first three ask you to type `delete my data`. Docker doesn't ask. After that, delete the folder `Arty` that `git clone` made.

## From an Earlier Version

The first version of the installer kept no list of what it made. This one can't tell what is yours there, so it changes nothing.
That Arty keeps working, and its own `sudo arty-install` still changes and removes it. To move to this version, take the old program
away, set your data aside, install, and copy the data back:

```sh
sudo arty-install remove
sudo mkdir /srv/ai-before
sudo mv /srv/ai/brain /srv/ai/memory /srv/ai/secrets /srv/ai-before/
sudo rm -rf /var/cache/arty /run/arty
sudo userdel arty
sudo ./install/install.sh
sudo systemctl stop brain.service
for part in brain memory secrets; do sudo cp -a "/srv/ai-before/$part/." "/srv/ai/$part/"; done
sudo chown -R root:arty /srv/ai/secrets
sudo chown -R arty:arty /srv/ai/secrets/brain /srv/ai/memory /srv/ai/brain/state /srv/ai/brain/files /srv/ai/brain/shares /srv/ai/brain/live-settings
sudo systemctl start brain.service
```

Run them one at a time and stop if one fails. Look at your chats and settings before you delete `/srv/ai-before`.

## What You Don't Get Yet

These still need the steps of the full setup, so Arty says it can't do them:

- Long-term memory and the tool servers (the tool hub), and private web search: [steps 1 and 4](setup.md#setup).
- Voice, pictures Arty draws, code checking, the chat bots: [step 8](setup.md#8-optional).
- The 3D character's page, `/artybox/`. It isn't part of the installer or the Docker image, so that address answers 404. The page is
  [ArtyBox](https://github.com/drew-codes-things/ArtyBox), in a repository of its own. How to build it and where the brain
  looks for it is in [ArtyBox in Arty's apps](../apps/artybox/README.md#build).
- Arty's own computer and the homelab tools: [steps 4 to 6](setup.md#4-provision).
