[Arty](../README.md) / [Docs](README.md)

# Where Arty Stands

What Arty is as a product today, who it suits and what is missing. Facts about Arty come from the linked pages.

## Who it is for

Someone who wants an assistant whose chats, files and voice stay at home, and who has a computer that can stay on and a
model for it to use. [The easy way](easy-install.md) takes one command and a few pages in the browser; everything else, such as Arty's own
computer, takes a small server, a graphics card and some comfort with a terminal.

It isn't for:

- someone who wants to install one app and start talking: the brain has to be installed first, and it needs a model
- a family or a team: it is built for [one owner](limitations.md)
- anyone who needs answers they can use unchecked: [it can be wrong and sound certain](limitations.md)
- a computer that can only run a small model, which is [easier to trick](limitations.md) into a wrong action; what any
  model may do on its own follows from its [check-up](limitations.md), not its size

## What is different from a paid cloud assistant

This compares kinds of assistant in general terms. Nothing here was measured.

What Arty does that a cloud assistant usually doesn't:

- **It runs at home.** The models, memory and chats are on your own hardware. Some things still go out, such as web
  searches, mail you send, chats in Telegram or Discord, dictation if your phone's keyboard sends it to its maker, and
  what an [online model](online-models.md) may see, if you add one.
- **It looks after your own servers** in the full setup. It reads their status and can act on them [after your yes](features.md).
- **It has a computer of its own** in the full setup, with a browser and a terminal you can watch.
- **Code checks some of what the model says.** Dates, sums and server status are worked out in code, and a reply that
  claims an action no tool did is [replaced](features.md).
- **You can read and change its code**, though not [its engine's](how-it-works.md), and choose the model.

What a cloud assistant usually does that Arty doesn't:

- It works after signing in, with no server to buy, update or back up.
- It can run larger models than one home card holds, and serve many people at once.
- It works anywhere without extra setup. Arty needs [a tunnel you set up](cloudflare.md) for that, and stops when your
  server is off.
- It has a company behind it to run it and answer for it. With Arty, that is you.

## What it needs

There are two ways. The easy way is Arty's brain on a computer you already have. The full setup adds
[what the easy way leaves out](easy-install.md#what-you-dont-get-yet), such as long-term memory, voice and Arty's own computer.

**The easy way** ([what you need](easy-install.md#what-you-need)):

| | |
|---|---|
| Computer | A Linux machine with Debian 13, Ubuntu 24.04, Fedora or newer, a Mac, a Windows computer, or anything that runs Docker. No Proxmox, and no graphics card in this computer. The Mac and Windows parts have not been tried on a real one yet |
| Room | About 2 GB of memory and 1 GB of free disk for the brain. The model needs far more, wherever it runs |
| Model | An engine with a model: on this computer, on another one at home, or an online service |
| Time | Not measured. One command, then four setup pages. The engine and its model are a download of their own |

**The full setup** ([requirements](setup.md#requirements)):

| | |
|---|---|
| Server | A Proxmox VE 9 host with a Debian 13 container for the brain and a Debian 13 virtual machine for Arty's own PC ([requirements](setup.md#requirements)) |
| Card | Built and tested on one NVIDIA card with 12 GB. A smaller card means a smaller model; a 27B to 32B model at 4-bit needs about 24 GB ([requirements](setup.md#requirements)) |
| Memory | About 6 GB for the brain's container, plus what the virtual machine and the host use ([requirements](setup.md#requirements)) |
| Time | Not measured. There are seven steps and an optional eighth, most of them in a terminal ([setup](setup.md#setup)), and the models have to be downloaded |

On the tested card the main model writes about 76 to 85 tokens a second. Replies usually start within a few seconds,
but some take 20 to 50 ([limitations](limitations.md)).

## What is missing today

In order of how much it hurts a new user, which is a judgement.

1. **A simple way in.** There is an [installer](easy-install.md), but it is new, its Mac and Windows parts were
   only tested against made-up systems, and what it leaves out still takes the steps in [setup](setup.md), which expect Proxmox.
2. **Proof on other hardware.** The AMD path has [never run on a real card](setup.md#4-provision).
3. **Apps that install without a warning.** The Windows installer is not code-signed and the Mac app is not notarised
   ([desktop](../apps/desktop/README.md)). The iPhone app
   [has not been compiled yet](../apps/ios-native/README.md), so for now an iPhone uses starfire in its browser.
4. **Safe settings from the start.** The easy way gives the brain an account of its own. In the full setup it runs as root in
   its container until you [move it to its own account](setup.md#its-own-account), and nightly backups wait until you
   [make a key](setup.md#backups).
5. **Published scores.** The [benchmark](scores.md) exists, but no score of a real model is published.
6. **More than one person.** The apps and bots [don't do multiple users](limitations.md).
7. **Other languages.** Some guards, such as the one for [questions nobody can answer](features.md), read English only.
8. **Finished edges.** Meeting notes work on the server, but the apps [have no button for them](features.md).

## What "done" means for the next version

A proposal drawn from the list above, without a date. The next version is done when:

- someone who didn't build it gets from an empty server to a first answer with [setup](setup.md) alone, and the time
  it took is written there
- setup itself leads through the brain's own account and the backup key
- the [benchmark](scores.md) has been run on that version and its table is in the release notes
- the native iPhone app has passed [its own list of checks](../apps/ios-native/README.md#status), or is still marked as
  unverified
- these pages agree with each other and with the code

## Licence

Arty is free to use, change and share, also commercially, under the [Apache License 2.0](../LICENSE), as long as you
keep its licence and notices and say what you changed. Its model engine is a separate project. Since its release 1.0.0 it is under the
Apache License 2.0 as well ([how it works](how-it-works.md)).
