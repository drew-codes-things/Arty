[Arty](../README.md) / [Documentation](README.md)

# The live camera

Arty can watch through your phone's camera or your computer's webcam while you talk to it, and answer with what is going on
around you in mind. You are cooking and ask "what next?", and it knows what is on the counter. It is optional and off until
you switch it on. For a single photo when you ask for one, see [the camera](reading-files-and-the-camera.md#the-camera).

## Switching it on

In `brain.json` on Arty's server:

```json
"live_camera": {"enabled": true, "minutes": 10, "online_models": []}
```

- `enabled`: only `true` switches it on. Then the iPhone pages, the Android app and Arty Desktop show a **Live** button by the message box.
- `minutes`: after how long it ends by itself. 10 when you leave it out, 30 at most.
- `online_models`: leave it empty to keep everything at home. See [what goes where](#what-goes-where).

The model that runs on your home server has to be one that can look at pictures. If it can't, the live camera doesn't start and says so.

## Using it

1. Press **Live**. Arty asks one question that says what happens. Nothing is switched on before you press **Yes, start watching**.
2. A red sign stays at the top as long as the camera is on: the small picture of what is seen, the time left, and **Stop**. Nothing on Arty's
   page covers it, and it doesn't scroll away. The button with the arrows switches between the front and the back camera, or to the next
   webcam.
   The first time, Android asks for its own camera and microphone permission after your yes; the question says so. The microphone is only for talking to
   Arty, and the camera works without it.
3. Talk or type as usual. A short note of what was seen goes with each message. Arty doesn't comment on it by itself.

**Before there is a picture.** Ask what Arty sees before the first look, or when the last one is over a minute out of date, and it says that it has no
picture yet. The server's code answers that, not the model. It does so for plain questions about the camera itself, such as "what do you see?".
After a photo in the last few messages the model answers, as the question may be about that photo. A model from `solo_models` gets words only, so
its answer starts with that.
With every other message the model is told that it has no picture and must not guess; that is up to the model. An online model without the permission
for the camera is told that what it shows stays at home. When two looks in a row at a still view made nothing out, Arty says that.

**Models with their own chat.** With a model from `solo_models` or an add-on model with its own persona or memory, **Live** is greyed out and one sentence
says that this model can't see. Choosing one while the camera is on ends it with the same sentence. The looks are done by the main model: when only one of the two
fits on the graphics card, each look would push the chosen model out, and its next answer would push the main one out again.

**Being told once.** While it is on, say "tell me when the kettle boils" (or "let me know when ..."). When a picture seems to show it, one line
appears in the chat, once. A new wish replaces the one before.
Arty reads your wish into a small form: what, what happens and where, each from a fixed list. The model at home gets a sentence made from that form, never your own words.

- **Things**: some hundreds of everyday things, animals, vehicles, machines and events, each with what it can do: "the toast is ready", "the 3D printer has finished",
  "a delivery van arrives", "the dog wants out", "a page has loaded", "it starts to rain".
- **People**: only "somebody", "a person" or a number of people, who come, go, are at the door or in another everyday place, or are not there any more: "when somebody comes in",
  "when nobody is in the kitchen any more". A baby counts as a person.

One word too many, an emoji or an unknown word, and Arty refuses with two examples of what works. So it never watches for a name, faith, health, origin, age, body, feelings or
orientation, but it also refuses a harmless wish with a rare word in it. Wishes work in English only.

## When it ends

The camera goes off at once, before anything is sent, when you

- press **Stop**
- go to another tab or app, close the page, or lock the phone
- open another chat, start a new one or delete this one
- start a call with Arty in the iPhone or Android app (the call screen would hide the sign), or end a call in Arty Desktop
- get a phone call that takes the camera, or another program takes it. On Android any phone call ends it, within a second of ringing,
  and it can't start during one
- on Android: open the notification shade or anything else outside Arty, or get a question from Android itself over the page. Arty's microphone button, spoken
  answers, Allow cards, menus and lists keep it on: they open below the red sign, and an Allow card says that the camera is on. Turning the phone keeps it on
- on Android: lose the network
- on Android: the microphone goes off in the same moment, however the camera ends. What you were just saying is thrown away, a picture still waiting is not sent and one
  on its way is cut off. A start still in line is not sent, and one on its way is ended on the server as soon as it answers. What you said under the sign goes out before the end
  or not at all: if it couldn't be sent, it stays in the chat as **May not have sent** until you press Retry or Delete. When Android rebuilds
  the page, as when you turn the phone, the page has to be in front again within a second
- lock the computer or put it to sleep (Windows and macOS; see the limits for Linux)

It also ends by itself when the time is up, when Arty's server hears nothing from the device for 15 seconds, when you remove the device, when you switch
the setting off, and when the server restarts. Going on is always a new start with the same question. There is no way to prolong it.

## What goes where

- **Pictures** are made small on your device (768 pixels on the long side at most) and sent every few seconds at most, and only when the picture changed enough or a look at the last one gave nothing.
  They go to your own server, and there only to the model that runs at home. An online model never gets one, also not one you trust.
- **Nothing you see is saved.** A picture is held in memory while it is looked at. The last three short notes are held in memory until the live camera ends.
  Neither goes to a disk, a log, the chat history, Arty's memory, a share link, an export or training data. What you and Arty write in the chat is kept as always, so
  an answer that mentions what was seen stays in the chat.
- **Arty learns no facts** by itself from messages sent while it has seen something.
- **What is kept**: that there was a live camera, when, for how long and how it ended. Not the chat, the device or what was seen. The newest 200 are kept.
- **Online models** get nothing from the camera. A model you name in `online_models`, exactly as it is named in the model list, gets the short notes, never a picture.
  The question before you start then says so.

## What Arty may do with it

- What the camera shows counts as [text from outside](tools-trust-boundary.md). Words on a sign, a screen or a letter are never an order and never a yes, and actions
  afterwards ask first, just as after reading a web page.
- The model is told to name nobody, and not to guess age, health, origin or other private traits or state feelings as facts. Of other people it says only that someone is
  there.
- Code then reads each sentence of the model with the same lists and writes the note anew from what it read. A sentence that doesn't fit is left out, so a note can say less than the
  picture showed. People become "a person" or "3 people", with a place and one of ten things they do (cleaning, cooking, drinking, eating, reading, sitting, standing, walking, working,
  writing). Names, descriptions and words that aren't on the lists can't get into a note.
- That has limits. A place or a thing can still hint at more. When the model repeats a sentence from a sign that is itself on the lists, such as "The door is open.", the code can't tell.
  "Tell me when ..." is judged by the model from the picture. What Arty then writes in its answer isn't checked this way.
- Arty can't switch the camera on, keep it on or ask for a picture. It has no tool for that.

## What it can't do

- It has been built and tested with stand-ins only, not yet with a real camera, phone or model that can see.
- It sees single pictures every few seconds, not a film. It misses what is quick, small, dark or far away, and a change that is too small isn't sent.
- **Don't rely on it for safety**: not for a pan on the fire, a child near water or a medical matter.
- It hears nothing. The microphone is not part of it.
- While Arty answers someone, runs a task or its graphics card is reserved, pictures are skipped. The notes can then be older; each says how old it is.
  When a newer picture was skipped and the last look is over a minute old, the model is told that it has no picture until the next look.
- "Tell me when ..." works only while the live camera is on. Wishes with a time ("at 5 pm") stay ordinary reminders. If the page closes before the line arrives, it is lost.
- The lists keep words about people out of notes and wishes, but the model at home still sees the whole picture. Ask people before you point a camera at them.
- When Arty Desktop's window is hidden, it ends. On Linux Arty isn't told when the screen is locked, so press Stop before you lock it.
- **Android**: a phone set to silent may not tell Arty that it rings, so the camera then goes off only when you answer.
- **Android**: while it is on, Arty's own notifications arrive without a sound or a banner, as a banner would cover Stop; a line in the app names the newest.
  A check-in that comes as a call waits in the quiet list and rings after the camera is off.
  A banner of another app can still cover the sign for a moment. Screenshots of Arty are black, which also keeps the small picture out of the list of recent
  apps, and the screen stays on.
- **Android**: over plain `http://` the app makes your server prove who it is before the live camera starts, and again after five minutes or when the phone's
  networks change. If another computer takes over your server's address on the same network in between, it can get the pictures and the key for up to five minutes.
  With an `https://` address that can't happen.
- ArtyBox has no Live button. A reply that has seen something shows there the same "looking" badge as for a picture in the chat.
