[Arty](../README.md) / [Docs](README.md)

# Linking Arty Desktop to starfire Desktop

Part of [Arty Desktop](../apps/desktop/README.md). starfire Desktop on the same PC can pair with Arty and ask for computer steps.
**Link starfire…** in the tray menu shows a 6 digit code (one use, two minutes, five tries and it is gone). The code
is never sent: both apps prove they know it with SPAKE2 (`/link/pair/start`, `/link/pair/finish`) and each works out
the same token, which only opens `/link/*` on 127.0.0.1, is kept as a hash here, and is refused from any web page
(Origin, Fetch Metadata and Host are checked). `/link/proof` answers a challenge with an HMAC keyed by that hash, so
starfire Desktop can check it is talking to this Arty before it sends the token. Each step a linked app asks for
shows an Allow / Not now card first, whatever Arty would have done on its own, and needs **HANDS** on. The card shows
the whole step, every argument in full; a step that cannot be shown exactly (more than one line, over 1,000
characters, control, direction, invisible or blank-looking characters such as fillers and combining marks, a run of
more than three spaces, or arguments the tool does not take) is refused before anything is asked. After three
refusals, unanswered cards or cards the app stopped waiting for in a row, new steps are turned away for a minute. If
the app stops waiting, the card is withdrawn and a late Allow does nothing (the card says it was too late).
**Unlink** in the same screen, or in starfire Desktop, ends it. A linked app can also ask for a picture
(`/link/screenshot`, with an app name when it wants one app): where Arty can find the window (X11, or X11 windows
under Wayland, with `xprop`, `xwininfo` and `xwd` installed) it finds it before asking, and the card names that
window's real title and app; only that window is captured, by itself, so nothing on top of it is sent. The name has
to match the app, the whole title, or the title up to a " - " or " | "; when more than one window matches, nothing
is asked and the app is told to use the full title. If the window closes or changes its title before the Allow,
nothing is captured. On plain X11 a window with anything over it, a menu or tooltip included, is not captured (the
cover could show through). Otherwise the card says plainly that the whole screen would be sent. An app with no
window is reported as not found and nothing is captured, and a password manager is never looked at.

## Linking by itself

From Arty Desktop 1.6.0 and starfire Desktop 1.1.0 there is usually no code to type. While nothing is linked, Arty
Desktop leaves a one-use secret (32 hex characters) in `.arty_link_offer` in its data folder, readable only by you.
starfire Desktop, running as the same user on the same computer, reads it and pairs with exactly the same SPAKE2
exchange as the code (marked `local`), so the secret itself is never sent and both sides still prove they know it.
The secret is used up when the link is made, five wrong tries replace it, and Arty says in its window that starfire
Desktop linked by itself; the link screen shows "Linked with starfire Desktop. It linked by itself". Unlinking makes
a fresh secret. **Stop linking by itself** in the same screen removes the file and leaves only the code.
A web page cannot read the file, and other users on the computer cannot either. Any program running as you could
already read Arty's own token, so this gives such a program nothing it did not have.

## Capabilities and opening a page in your browser

From Arty Desktop 1.6.0, `/link/status` also lists what the linked app may ask for, so starfire Desktop can show it
and offer only what works right now: `screen.look` (a picture of the screen or one window, above), `browser.open`
(open a page in one of your browsers, with the names of the browsers whose Arty extension is connected) and Arty
Desktop's version. Each entry says whether it is available; with computer control off, nothing is.

`/link/browser` opens a page in one of your connected browsers. It takes exactly an action (`open`), an address and a
browser name, and refuses anything else. Only `http` and `https` addresses with a site in them are taken; an address
with a name and @ before the site, a backslash, an encoded site name, spaces, control or invisible characters, or more
than 2,000 characters is refused before anything is asked, never cut. The browser has to be connected (with one
connected, the name can be left out). The card names the browser and shows the whole address, and the page opens in a
new tab only after **Allow**. Nothing from the page goes back to the linked app: only which browser and which tab.
The same busy rule and one-minute pause after three refusals in a row apply as for the other steps.

## Arty inside starfire Desktop

starfire Desktop is becoming the only window. With its Arty switch on, it downloads Arty's voice parts as one archive and
starts `apps/desktop/server/parts.py` from it. That program opens no port: it reads and writes lines of JSON over standard
input and output, as starfire Desktop's page "One desktop app" says. Arty Desktop itself still works as before.

| File | What it does |
|---|---|
| `server/parts.py` | Takes the line for itself, starts and ends everything |
| `server/process/parts_session.py` | The messages: what is right, what is answered |
| `server/process/parts_setup.py` | Checks Arty's address, the key, the voice and the data folder |
| `server/process/starfire_model.py` | Picks a model from starfire's list and asks it for a word |
| `server/process/parts_questions.py` | The Allow card: one question, one answer |
| `server/process/parts_told.py` | What is written in the small window |
| `server/process/parts_models.py` | Which models are missing |
| `server/process/parts_uses.py` | Which use is open, who holds it, when it has really ended |
| `server/process/parts_voice.py` | Listening, looking, pressing and speaking, with Arty Desktop's own code |
| `server/process/allowed.py` | The check at the microphone, the picture, the mouse and the keyboard. Arty Desktop sets none |
| `build-voice-parts.py` | Packs the archive and prints its entry |

### What each use does

- **Listen once** hears one request, answers it aloud and ends. **Until stopped** waits for a wake word. While Arty answers,
  only "stop" or "be quiet" at the end of what is heard counts ("Arty, stop" too). It cuts the answer, takes an open card away and
  lets go of the mouse and keyboard. With loud speakers the word can be missed, so the Stop button is the sure way.
- **Talking over Arty** cuts the answer too, and what you say is the next request. This works only when the sound output says it
  is headphones or a headset, as loud speakers would let Arty cut itself off. `barge_in: enabled: false` in the settings switches
  it off. Arty Desktop has the same rule in its service, but its window doesn't use it today.
- **Look once**, with listening off, takes a picture and says what is there. With listening on it is kept for the next
  question that needs one. Every picture and every search for a button uses up one look.
- **Press** lets the next request click, scroll or move with the keys. Finding a button by its name needs a look as well.
- A use ends after its one step or after 60 seconds. `stopped` is sent only once the microphone is closed, the voice is
  silent and no picture or key press is under way. If that takes over two seconds, starfire Desktop ends the program.

Only looking, clicking, typing, keys and scrolling are offered. Commands, files, browsers, the camera and messages aren't.
Arty Desktop's rules hold: nothing is pressed while a password window or the lock screen is in front, nothing is typed into
password, code, card or bank fields, and using the mouse or keyboard yourself stops Arty.

### The Allow card

Every typed text, Enter and shortcuts, clicks on words like Send or Pay, clicks on a bare spot, and any click after a look in the
same reply ask first. Scrolling, moving with the keys and a click on a plainly named button don't.

- The card has the same words as in Arty Desktop. If the reply has read a web page, a picture or the screen, the card says so.
- A yes is for that one step. Just before it, the window in front, its title, the target and the text are looked at again. If the
  window or its title changed, or the target is over 24 pixels away, the step isn't done.
- If starfire Desktop's own window came to the front for the card, the window on the card is brought back first. That works for
  windows whose program is called `starfire` or `starfire-desktop`. On Linux every window of the app says `starfire`; on Windows
  and macOS that is the product name in the app's `package.json`, and a test there keeps it so.
- No, no answer, a stop, or "stop" said aloud: the step isn't done and Arty is told so. A question uses up **Press once**.
- A step is refused without a card if it can't be shown in full: over 1,000 characters, with characters that can't be seen, or
  where Arty can't tell which window is in front. What starfire Desktop would refuse to show is refused here too, four accents in a
  row included. For the length and the characters a note tells you why. Hidden characters in a window's title are left out of the card.
- Arty never presses anything while starfire Desktop's own window is in front, so it can't press Allow for itself there.
- Just before a click or a scroll, the window under the pointer has to be the one in front, or a menu of it. If another window
  lies over it, or the desktop doesn't say which window is there, nothing is pressed and Arty is told so. Arty Desktop itself
  doesn't have this check.

### When it leaves

When its input closes, a press under way gets 0.2 seconds to finish. After that the tool that presses is ended, and on X11 every
key and mouse button it still held is let go. starfire Desktop ends what is left after 0.4 seconds when it is gone itself.

On Linux the system writes no crash file of the program or of what it starts, as the key could be in it.

### Wrong lines

The first line has to be `hello`, or the program leaves without an answer. After that an unknown, late, doubled or wrong line
changes nothing and gets no answer. A line is wrong if it has a missing, extra or doubled name. An `id` has to be higher than
the last one of that use. `stop` for a use that is already over gets `stopped`; for an `id` that was never allowed it gets
nothing. An allowed use that can't start ends at once, with `used` for once and `stopped` for until stopped.

The agreement is version 2. A `hello` of another version ends the program like any other wrong first line.

`tests/desktop_app_lines.json` holds an example of every message, right and wrong. starfire Desktop has the same file, and each
side pins its checksum for the version of the agreement, so a copy that was changed alone fails the tests there.

### The messages of version 2

| From | Message | Meaning |
|---|---|---|
| program | `{"type":"ready","version":2,"proof":"..."}` | The answer to `hello`, before anything slow is loaded |
| app | `{"type":"setup","address":"https://...","key":"...","voice":"bm_george","data":"/absolute/folder"}` | Which Arty, which voice, and where to keep things |
| program | `{"type":"set"}` or `{"type":"unset","why":"address"}` | Taken, or what was wrong: `address`, `key`, `voice`, `data`, `unreachable`, `nomodel` or `noanswer` |
| program | `{"type":"ask","ask":7,"use":"press","id":3,"title":"Type into Notes","words":"...","until":45,"read":["screen"]}` | A card. `until` is in seconds, `read` is what was read before |
| app | `{"type":"answer","ask":7,"allowed":true}` | The answer, counted once |
| app | `{"type":"wait","ask":7,"seconds":1}` | The question came too soon. It is asked again, with a new number, after that time |
| program | `{"type":"withdraw","ask":7}` | The card goes. Also sent when the time is up |
| program | `{"type":"told","kind":"heard","words":"..."}` | For the small window: `heard`, `answer` or `note` |

**setup**

- It is taken once, after `hello` and before the first `allow`. After a wrong one a right one may follow. While one is being
  checked, or after the first `allow`, another gets no answer.
- Arty is asked whether it takes the key, which can take up to 16 seconds. An address that answers but isn't Arty gives `address`.
- Arty's own brain is known by the model `Arty` in its list, and nothing more is asked. From a starfire Arty takes one model of
  the list: the one you chose, else the one marked `"default": true`, else the first that answers. starfire marks none yet. You
  choose with `model` under `brain` in `arty_config.yaml` in the data folder, with the id from the list. The same model
  gets the pictures, unless `model` under `vision` names one of the list.
- That model is asked for one word, for at most 80 seconds. Without one the answer is `noanswer`, and `nomodel` when the key has no
  model that can chat. A note says it in plain words. A chosen or marked model that doesn't answer is not swapped for another.
- starfire gets only the usual fields of a chat request, as it may pass them on to servers that refuse others.
- `http` is taken for a home network only, and that Arty has to prove it holds the key before the key is sent.
- The key stays in memory. It is in no argument, environment, file or log.
- `data` has to exist, belong to this user, be closed to everybody else and lie outside the parts folder. The history, wake words,
  settings (`arty_config.yaml`) and pictures on their way to Arty are kept there. Nothing is written into the parts folder.

**ask**: `until` is 45 at most, and less when a use for once ends sooner. Lengths are counted as JavaScript counts them, so most
emoji count as two. `read` lists what this reply has read before the step, however many steps ago: `page`, `picture` or `screen`,
or nothing (`[]`). When Arty can't tell, for example because its server gave no report, it lists all three.

Between two cards at least a second passes, and at most 20 are asked in a minute. A stop during that pause ends the question
without a card.

**told**: an answer comes sentence by sentence, each just before it is spoken, and the window puts them together. Longer words come
in pieces of 2,000 characters, eight a second at most.

### The archive

`build-app.sh` fills `app/build/backend`. Then:

```bash
python3 build-voice-parts.py linux-x64 --out arty-parts-linux-x64.tar.gz --url https://...
```

It prints the entry for `voiceParts.json`. Links become plain files, names are sorted, times and owners are zero, so the same
folder gives the same bytes with the same Python. A name that leaves the folder, is too long or can't exist on Windows stops
it. The web server packages and `arty_server.py` are left out, and so is the second name of Python's own library, which would be
another 219 MB.

`programSha256` in the entry is the checksum of the program, which starfire Desktop checks at every start.

The models are left out. The entry names them, with a `path` that starts with `models/`. starfire Desktop puts them beside the
unpacked archive, so the program finds them in `../models`:

```json
"models": [{"url": "https://...", "bytes": 1, "sha256": "...", "path": "models/kokoro/voices-v1.0.bin"}]
```

starfire Desktop fetches them. The program downloads nothing: if one is missing or empty it says so in one note after `set`.
Without the listening model, listening ends at once. Without the voice, answers are only written. `--with-models` packs them into
the archive instead, and then the entry has no `models`.

The sizes below come from a stand-in folder with most of the libraries, for Python 3.13 instead of 3.12, and without
`openai`, `kokoro-onnx`, `soundfile`, `sounddevice`, `jeepney` and `segno`. It came to 429 MB unpacked and 143 MB to download.

| Part | MB unpacked |
|---|---|
| Speech to text (ctranslate2) | 88 |
| Sound files (av) | 105 |
| Running the voice model (onnxruntime) | 76 |
| numpy | 53 |
| Python itself | 21 |
| Pictures (Pillow) | 20 |
| Pronunciation (espeak-ng) | 20 |
| The rest | 47 |

The models come on top. The setup script puts the Kokoro voice at about 340 MB; the Whisper model wasn't here to measure.

**Windows and macOS** have a branch in the script that was never tried:

1. Fill `app\build\backend` with `build-installer.ps1`, or `app/build/backend` with `build-app-mac.sh`, on that system.
2. Run the script there with `win32-x64`, `darwin-x64` or `darwin-arm64`.
3. On a Mac, sign the program and libraries ad hoc before packing, and try the system's questions for the microphone, screen
   recording and accessibility: they may name starfire Desktop or Python.
4. On Windows, check that ending the program ends what it started. There the program relies on starfire Desktop for that.

### What was not tried

- A real microphone, speaker, headphones, voice, Whisper model or Arty server: stand-ins took their place.
- A real screen. Both programs ran together on a virtual X11 screen with a window manager: the download, the settings, a yes, a
  no, a card that was withdrawn and one that ran out, a click with and without a window over it, a stop, a lock, and either side
  killed. Wayland wasn't tried.
- Windows and macOS, the names of the windows there included.
- The real archive with all libraries and models. The one that was tried had stand-ins for the libraries that weren't here.

On a desktop that doesn't say which window is in front, no card can be shown, so those steps are never done there. Sentences are made and spoken one after the other, so there can be a short gap between them.
