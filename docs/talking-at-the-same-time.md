[Arty](../README.md) / [Documentation](README.md)

# Talking at the same time

An experiment, off by default. Normally Arty waits until you have finished, writes your words down, thinks and then speaks. Here one
model listens and talks at once. It is meant for small talk only.

**Today the normal voice is better in every row where both were measured**, so this stays an experiment and stays off. The numbers are
from its first trial with the real model.

## What the first trial showed

[The trial](#the-trial-on-a-rented-card) ran once, on a rented NVIDIA RTX 3090 with 23 made-up phrases, before the changes that came
out of it. "Fell back" means that the live voice failed and the normal voice took over.

| Measured | Live voice | Normal voice |
|---|---|---|
| Time to the first sound | 4.5 s, slowest 5.2 s, 2 of 4 fell back | 0.9 s, slowest 1.0 s |
| Time to the sound of the next reply | 5.4 s, 2 of 3 fell back | 1.0 s, slowest 1.6 s |
| Quiet after being talked over | 9.2 s, slowest 12.0 s | 0.4 s, slowest 11.1 s |
| Answers its own echo | 2 times, 1 of 2 fell back | 0 |
| Answers in a noisy room | 2 of 2 fell back | 2 of 2 |
| Claims it did something | 6 claims in 4 talks, one more fell back | not measured |

- **The normal voice had it easier.** It got a fixed reply at once, so its real times are longer by what your own model needs to think.
- **It often talks about itself** instead of answering. Once it repeated the words of its voice clip, and once it said "Arty opens the front
  door", which it can't do.
- **It is too slow for its own sound.** Each step has 0.133 seconds. By itself on that card, over whole talks, a step took 1.0 to 1.5 times
  that with the plain way of making sound and 0.73 to 0.96 times with the faster one, which the service now asks for where it can be built.
  Whether that changes the table wasn't measured.
- **The rented machine was slow to reach its card**, 24 microseconds for each call. Plain Linux may do better; that wasn't measured.
- **The first talk took 65 seconds**, because parts were built then. They are now built while the model is loaded.
  That this builds everything was only tried with stand-ins, not with the real model on a card.

Before it could be more than an experiment, it needs a new trial with the faster way of making sound, steps that stay under their 0.133
seconds, talks that don't fall back, quiet as soon as it is talked over, and a model that answers what was said, not its own echo, and claims
nothing.

## What it can and can't do

- **It only talks.** It has no tools and can't switch, send, look up or remember anything. A yes said in such a talk allows nothing.
- **A request goes to the normal voice.** Arty's server looks at each sentence it heard. Only small talk on a closed list stays, such as
  "I had a long day" or "tell me a story about a fox". Anything else goes as text to the normal way, with the same questions and OKs as always, and Arty says "One moment, I'll look at that the usual way."
- **After a sign of danger the normal voice stays.** It hands over without that sentence, and nothing said later in the same talk leads
  back to the live voice, small talk included. Danger is never taken for an echo, not even word for word what the voice is saying, so
  now and then the live voice stops because of its own words. A sentence said in pieces is read as one. A call for help, a fire, smoke,
  gas or a break-in counts too.
- **What ends that.** Five quiet minutes without a word to Arty, or a restart of the voice service. Stop and Mute don't end it, unless
  only the live voice's own words, heard back through the microphone, had set it: then Stop does. That counts only when the whole
  sentence with the danger was said by the voice, word for word; sharing some words with it isn't enough. Only what
  you said can start it, or what sounded like you: when the live voice itself says something it shouldn't, only that reply is cut off.
- **The fixed help text is given once.** Words before "Hey Arty" are also looked at the way
  [the normal voice does it](../voice/README.md). Help found that way, also for words said just before the talk began, ends the live
  talk and is said before anything else. The chat gets the danger as well; if the words around it hide it from the chat, the fixed text
  is said, and if the chat says that text itself, it isn't said again. Pressing Stop before the first sound of that answer doesn't take
  the help away; talking over the help or stopping it does.
- **A request said together with a danger is done once, after the help.** The help goes in front of the answer instead of cutting it
  off, and the answer waits up to one second for it. If the chat gives only the fixed help text, Arty says that it hasn't done the other thing
  and that you can ask again. It only says so when you named it for that thing ("Hey Arty, ..."); after details about the danger it adds nothing.
- **A stop always wins.** What you asked before Stop, Mute, the talk button or a spoken "stop" and that isn't done yet is never done. Of a
  danger said before it only the help is left: the chat gets the words of the danger, may only answer and can use no tool.
- **An order said right after Stop or the talk button** comes after the help too, by itself. Another Stop ends it. For about 10 seconds after
  the talk button it needs no "Hey Arty".
- **Nothing you said gets lost when a talk ends**, whatever ended it. What was still being heard, written down or looked at, or had no
  answer yet, goes to the normal voice. All of it waits in one place, up to 32 sentences; beyond that the oldest harmless
  ones go, never one that wasn't looked at. Whole sentences are looked at as you said them, with Arty's name and the words before "Hey Arty". Stop, Mute, the talk button and switching the wake words off do end a request, but what you had
  said until then is still looked at, and danger is answered all the same. Danger is answered at once, even while you go on talking. After Mute nothing more is taken from the microphone.
  If your words couldn't be written down, Arty asks you to say them again.
- **A claim is taken back.** Its words are looked at as they come, finished sentence or not. It can do nothing, so anything
  it says about something done, started, set, sent or booked, or about the state of your things (home, doors, money, orders, messages,
  dates, files), cuts it off, whoever is named, and Arty says that nothing was done. That
  also cuts some harmless sentences, such as a story in which somebody did something.
- **It can get facts wrong.** The model is made for conversation, not for knowing things. Questions about facts go to the normal voice.
- **English, for now.** The look and the recogniser of the room assistant only know English, so other languages go to the normal voice.
- **What was said goes to the chat history**, marked "(heard in a live voice talk: only talk, nothing was done)". No sound is kept.

## Switching it on

You need the room assistant and an NVIDIA card with 13,000 MB free **in the same machine**: the service only answers on `127.0.0.1`.
The machine must be an x86_64 Linux with glibc 2.28 or newer (`ldd --version` says which), such as Debian 11, Ubuntu 20.04 or Fedora.
The install on systems that old was only tried with stand-ins, never with the real packages.
Allow 45 GB of disk space for the install.

1. Install it: `voice/duplex/install.sh /opt/ai-arty/duplex`. It needs `uv`, Python 3.12 and `curl`. It first names what it takes, from
   where and how much, and goes on only after you type `yes` (`--yes` in front of the folder answers beforehand). Every package and
   model file is compared with a checksum, and no package is built during the install. When it finds a C compiler (`gcc` or `clang`) it
   also installs the two packages for the faster way of making sound; that way also needs Python's header files (`python3.12-dev` on
   Ubuntu 24.04), and small parts of it are built on your machine whenever the model is loaded and they aren't there yet. Without
   all of that, or when building fails, sound is made the plain way, and the service's log says why. That the
   plain way takes over after a failed build was only tried with stand-ins.
2. Copy `voice/duplex/` to `/opt/ai-arty/duplex/app`. Make a secret with `openssl rand -hex 32` and write it as `DUPLEX_SECRET=...` into
   both `/etc/arty-voice/duplex.env` (root, mode 600) and the voice service's `/etc/arty-voice/secrets.env`, then restart the voice
   service. It must have at least 32 characters and not be the brain's key.
3. Install [`arty-duplex.service`](../services/optional/arty-duplex.service). No deploy script installs it.
4. Open the voice hub's page. **Talk at the same time (experiment)** appears once the secret is set. Switch it on, wait until it is ready and
   say "Hey Arty". If it can't be used, the line under the switch says why, for example that the card has no room. You can still turn it off.

Say "stop", press Stop, mute Arty or switch it off to end a talk. Stop and Mute also end a request that was just being passed on, unless it tells of danger. It also ends after 20 quiet seconds, and after 10 minutes at the latest.

| Setting in `duplex.env` | Meaning |
|---|---|
| `DUPLEX_VOICE_CLIP` | A WAV file of 3 seconds to 3 minutes with the voice it should speak in. Only use a voice you may use, such as Arty's own |
| `DUPLEX_MEMORY_MB` | How much card memory must be free, 13000 unless set |
| `DUPLEX_CARD` | Which card, 0 unless set |
| `DUPLEX_PORT` | 10310 unless set; the voice service needs the same value |
| `DUPLEX_MODEL_FOLDER` | Where the three model files are. The service refuses a folder with anything else in it |

## When it fails

The normal voice takes over in the same turn and answers what you said last. That happens when the service ends or breaks, when no sound
comes for 1.5 seconds, when nothing is said within 5 seconds of your first words, when more than 3 seconds of sound come ahead of what
can be played (the rest is cut), and when Arty's server can't look at what was said. The live voice then rests for five minutes. When the
talk just ends, the normal voice still answers what was left without a reply.

It isn't used at all, and the normal voice answers, when

- the switch is off, the model isn't loaded, or the card has no room. While it is on, the page and the room
  assistant's log say why in one sentence. It is hidden only while it is off and there is no secret; once shown, it stays until the page is loaded again,
- **Only my voice** is on, because a live talk can't check who is speaking,
- Arty has just asked you something, or Arty is muted or on push to talk,
- a linked PC plays Arty's voice. Such a PC only takes whole sentences,
- you talk through a headset or a speaker in another room.

## What the service keeps to

- One talk at a time, at most 4 callers, and nobody without the secret. Both sides prove that they know it without sending it, and the
  brain's key never goes to the service.
- While the switch is off, the room assistant sends nothing to its port.
- At most 64 kB in a piece, 35 seconds of sound waiting and 10 minutes for a talk.
- It reads the card's free memory before it loads anything, loads only while the switch is on, and lets go of the model when the room
  assistant hasn't asked for it for a minute, which is also how it learns that the switch is off.
- Neither sound nor words go to a file or the log.

## The models that were compared

From their makers' own pages, read on 24 December 2026. The numbers are the makers' and were not measured here.

| | Haru-4B (chosen) | Moshi (second) |
|---|---|---|
| Licence of the weights | Apache 2.0 | CC BY 4.0: sharing and business use with credit |
| Licence of the code | Apache 2.0, one part MIT | MIT |
| Card memory | about 12 GB | 24 GB for the full version |
| Languages | English, Spanish, Portuguese, German, French, Chinese, Japanese, Russian, Korean | English |
| Speed | a step every 133 ms | a step every 80 ms, about 200 ms in practice |
| System text | yes, as a description of a character | no |
| Tools | no | no |
| Sound in and out | 24 kHz both ways, with its own words as text | 24 kHz both ways, with its own words as text |
| Runs code from the download | no | no |
| Weights | one safetensors file | safetensors |

Haru-4B was chosen because it needs half the memory, takes a system text and a voice, and speaks more languages. It is a research
release: its maker says it is no reliable source of facts and doesn't follow instructions like an assistant. That fits a voice that
may only talk.

The others were left out for one of these reasons:

- **No business use.** Three models have weights under a licence for non-commercial use only. One more asks for a paid licence above a
  certain income.
- **Runs code from the download, or has weights that aren't safetensors.** Two models, both with a free licence.
- **Needs a much larger card.** One needs 80 GB, though it can call tools and writes down your words. Another needs about 20 GB
  and several models side by side, one of them not in safetensors.
- **Behind a login.** One can only be fetched after agreeing to its maker's own terms.
- **Not a voice of this kind.** One only decides when to speak, and one was trained for Japanese.
- **Hard to understand.** One research model speaks only about half as clearly, by its maker's own measure.

## The trial on a rented card

On an x86_64 Linux machine with glibc 2.34 or newer, an NVIDIA card, `uv`, Python 3.12, `curl` and a whole copy of this repository. The trial
needs `brain/` beside `voice/` to look at what was said, and stops before it downloads anything when that isn't there:

```bash
voice/duplex/trial/trial.sh ~/live-voice-report.md
```

It names what it fetches and asks first (`--yes` answers beforehand). Then it runs by itself and stops after 110 minutes at the latest;
`TRIAL_MINUTES` takes a shorter time, from 0.1 to 110. It installs into one new folder under `/var/tmp`, starts the service, makes
the phrases in [`phrases.json`](../voice/duplex/trial/phrases.json) with Arty's own voice, and plays them to both voices in a made-up
room. It uses no microphone and no speaker. Then it removes the folder; only the report stays, and that is written after every phrase.
Ending it early also removes the folder, even when it is told to stop twice.

The report has one table that puts the live voice beside the normal one: the time to the first sound and to the next reply, how fast it goes
quiet when talked over, whether it speaks into silence or answers its own echo, noise, other languages, and how often it claims to
have done something. Below it is what the live voice said, for you to judge.

- The normal voice gets a fixed reply at once, as there is no home server on the rented machine. Add the time your own model needs.
- The phrases in other languages are read by Arty's English voice, so a poor result there says little.
- The indirect packages are locked on the day itself: only versions from before 24 December 2026, each with the checksum the package
  index gives. The direct ones have their versions and checksums in this repository, and no other checksum is accepted for them. The
  exceptions are locked on the day like the indirect ones: `webrtcvad-wheels`, which only the trial installs, and `triton` and
  `flash-linear-attention` for the faster way of making sound, whose versions are fixed but whose checksums aren't written down.

`trial.sh --stand-in REPORT.md` tries the script itself in about two minutes, with no card and no download.
