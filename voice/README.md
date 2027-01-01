[Arty](../README.md) / Voice

<div align="center">

# Voice

**The room mic and speakers hub (my-voice) and the "Hey Arty" voice assistant.**

[![License](https://img.shields.io/badge/license-Apache%202.0-blue?style=flat-square)](../LICENSE)

</div>

---

## Overview

The USB mic and the speakers are plugged into the Proxmox host. Only one container can hold the mic, so:

- **my-voice (192.0.2.15)** owns the mic and the speakers. `hub/voice_hub.py` streams the mic over a
  WebSocket (48 kHz, 16-bit mono) and plays anything the assistant says on the server speakers and on every linked PC.
  Its website, http://192.0.2.15:8780, has its own account: the first visit asks for the one-time setup code in
  `/var/lib/my-voice/setup-code` on the server, then an email and password (`/var/lib/my-voice/accounts.json`,
  bcrypt), kept the same as your starfire.ai login. The login cookie is marked Secure when `HUB_PUBLIC_URL` is https,
  and `HUB_HOST` picks the listen address (default 0.0.0.0). Wrong logins are counted per caller address (an IPv6
  caller by its /64); behind a tunnel or proxy, list that proxy's address in `HUB_TRUSTED_PROXIES` (comma separated,
  single addresses only, empty by default) so the `Cf-Connecting-Ip` it sends is believed, the same rule as the
  brain's `BRAIN_TRUSTED_PROXIES`.
  Without it every caller through the proxy shares one count. Only list a proxy that overwrites `Cf-Connecting-Ip`
  with the address it really saw, as a Cloudflare tunnel does; a Caddy or nginx that passes the caller's own headers
  through would let each caller pick its own count. Whatever the addresses, 100 wrong logins from all callers
  together within 15 minutes pause every login for 15 minutes. It gives each PC a
  one-file setup script with its own key. Keys are stored hashed and can be removed from
  the page.
- **ai-arty (192.0.2.16)** runs `assistant/arty_voice.py`. It listens to the hub's mic stream, uses VAD to
  find speech and Smart Turn to tell when a request has ended, checks the start of each phrase for "Hey Arty" with whisper `tiny.en`, transcribes the request with
  `small.en`, streams the answer from Arty's brain (`ARTY_API_KEY`) and speaks it sentence by sentence with
  Piper (`en_GB-alan-medium`) through the hub's `/speak`. It ignores the mic while it is talking, and for 6 s after
  an answer it takes a follow-up without the wake word. Nothing it hears is logged unless the wake word was said.
- **Wake switch**: the "Hey Arty" switch on the my-voice page turns the wake word off and on (saved in
  `/var/lib/my-voice/wake.json`, pushed to the assistant over its mic stream). Saying "Arty off" / "Arty on" does the
  same by voice; while it's off the assistant only listens for "Arty on", and it says so when it goes quiet. While Arty
  speaks and for 5 seconds after, "Arty off" only stops it, as do "Arty of" and "Arty top", because in noise that is how
  "Arty, stop" is heard. Later than that it asks "Shall I stop listening?" and switches off after a clear "yes", alone or with
  "please", the name or "do it"; anything else, like "Okay, cool", leaves it on. A yes that began before the question's last
  word makes it ask once more. "Arty, turn off", "Arty, switch off" and "Arty, stop listening", with or without "please", switch
  it off at any time. It decides when the sentence is over, so "Hey Arty, switch off" and then "the lights" is a request. The wake check primes whisper `tiny.en`
  with "Hey Arty. Arty on. Arty off." because unprimed it mishears the name in two-word phrases.
- **Wake words**: the names the assistant answers to come from the one list kept on the brain (`GET /v1/wake-words`,
  see [docs/API.md](../docs/API.md#wake-words)), shared with Arty Desktop and edited there or in the iPhone app under
  More > Wake words. The assistant asks every minute, sending the version it has so the words only come back when they
  changed, and keeps the last good list in `WAKE_WORDS_CACHE` (default `/var/lib/arty-voice/wake-words.json`, so the
  unit needs `StateDirectory=arty-voice`) to use while the brain is away; with no list ever fetched it uses the built-in
  names Arty, Artie, Arti, Ardy, Hearty and Harty. Words that break the brain's rules (`wake_word_rules.py`, the same
  file as the brain's) are dropped, and the log names each dropped word and the rule it broke. If one fetch fails it tries again after 30 s, then 2 minutes, then every 5 minutes. The matching rules stay the assistant's own: a name needs "hey",
  "hi" or "ok" before it (a headset or a follow-up may use the bare name, except "Hearty", which is too common alone),
  "Arty" also matches a spelled-out "R T", and "<name> on" / "<name> off" switch the wake word. The wake check is
  primed with the list's first name. The "Hey Arty" spotter below only knows "Hey Arty": other names go through the
  whisper checks.

## When a request has ended

The assistant finds speech with Silero VAD and decides a request has ended with Smart Turn v3.2, which listens to how
the words end, not just to the silence after them (`assistant/turn_end.py`, with the models and the rule in `assistant/turn_models.py`,
which Arty Desktop has an identical copy of; licences in [NOTICE](NOTICE)). After 300 ms
of quiet it asks Smart Turn whether the speaker has finished, again every 300 ms while it stays quiet, and ends the
request anyway after 1.6 s. On the recorded test phrases this cut the wait after speaking from about 860 ms to about
400 ms on average; "Arty, skip this song" was judged unfinished and waited the full 1.6 s. Settings (in
`/etc/arty-voice/secrets.env` or the unit's environment):

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_TURN_END` | `smart` | `silence` goes back to the old rule: the request ends after 810 ms of quiet |
| `VOICE_VAD` | `silero` | `webrtc` goes back to webrtcvad for finding speech |
| `VOICE_TURN_WAIT_MS` | `1600` | longest quiet before a request ends when Smart Turn keeps saying it is unfinished |
| `VOICE_TURN_PAUSE_MS` | `300` | quiet before Smart Turn is first asked whether a request has ended. Raise it (600 to 900) if short pauses cut you off; every request then ends that much later |
| `WHISPER_FOLDER` | `/opt/ai-arty/models` | folder that holds `faster-whisper-tiny.en` and `faster-whisper-small.en` from `fetch-models.sh` |
| `SMART_TURN_MODEL` | `/opt/ai-arty/models/smart-turn-v3.2-cpu.onnx` | |
| `SILERO_VAD_MODEL` | `/opt/ai-arty/models/silero_vad.onnx` | |
| `EXPRESSIVE_VOICE` | `on` | `off` speaks every reply at one steady speed. On, each sentence gets a small speed change from its punctuation and wording (questions, exclamations, lists, long sentences, bad news); Piper has no pitch control, so only speed changes here |
| `WAKE_WORDS_CACHE` | `/var/lib/arty-voice/wake-words.json` | where the last good wake word list from the brain is kept for when the brain is away |
| `HEARING_WORDS` | `on` | `off` stops the assistant fetching names (people, devices, apps) from the brain's `GET /v1/hearing-words` every 15 minutes to prime speech recognition. The names are never logged |
| `THINKING_CUE` | `on` | `off` removes the soft two-note acknowledgement played once when the brain has not started answering after `THINKING_CUE_SECONDS` |
| `THINKING_CUE_SECONDS` | `1.8` | how long the brain may take before the acknowledgement plays (at least 0.5). The room speakers only: headset sessions never play it. If the brain decides an overheard remark was not for Arty and answers `(not for me)` after the delay, the hum has already played; that is a known limit |

`fetch-models.sh [folder]` downloads these models, Moonshine's (below), Whisper `tiny.en` and `small.en` and the Piper voice
at pinned versions, about 640 MB without Moonshine. It refuses a file whose SHA-256 differs. Started again, it goes on where
a download stopped, except for Moonshine's files: their size is not pinned, so one that was cut short starts from zero. `fetch-models.sh --list` only prints the name, size, SHA-256 and address of each file. Nothing is downloaded
unless you start the script: the assistant opens Whisper from `WHISPER_FOLDER` (default `/opt/ai-arty/models`) or, if it is not
there, from the download cache of an earlier installation, and otherwise, or when that copy is not whole, stops with a message that
says what to do. If another
model file is missing the assistant logs a warning and uses the old behaviour for that part. If Smart Turn fails
during a request, that request falls back to the 810 ms rule.

### Waiting on the words (off unless asked for)

`VOICE_TURN_WORDS=on` lets the words so far change the pause. It is plain code on the transcript: no other model, no
download and no call to the brain.

- A request that stops mid-way waits longer, the same way one ending in "and" or "um" already does
  (`VOICE_THOUGHT_WAIT_MS`): it ends on "I", "we", "is" or "going", a number is being read out ("my number is 07700"),
  or a list has no end yet ("I need eggs, milk"). A short sentence with its full stop ("It is.") and a clock time ("for
  seven forty five") are finished and do not wait. If you are still speaking when that wait runs out, it keeps listening
  until you pause, or until the microphone has sent nothing for a second.
- A whole question that the transcript marks with "?" ("What time is it?") is answered after
  `VOICE_TURN_QUESTION_MS` (default `300`, `0` turns this part off) of quiet instead of waiting for the usual pause.
  Moonshine also puts "?" on questions that are not finished, so "Can you ...?" and a question that ends on a word like
  "to", "the", "is" or "for" keep the usual pause. So does any question that Smart Turn calls unfinished. This needs Moonshine, and costs at most one extra Moonshine pass on
  each pause; a pass that is still waiting is skipped for a newer one or for the final text. One that is already running
  is finished first.

Without words (no Moonshine, a failed transcript) the pause is as above. `VOICE_TURN_WORDS=off`, the default, is the
old behaviour.

On 60 made-up transcripts with made-up timings (20 finished, 40 with a pause in the middle, fast to slow speakers;
`tests/turn_cases.py`, run `PYTHONPATH="../assistant:." python turn_sim.py` in `tests/`), with the transcript taken as
instant and exact:

| Pause rule | Cut in, before | Cut in, after | Mean wait, before | Mean wait, after |
|---|---|---|---|---|
| silence rule | 35 of 60 | 15 of 60 | 0.79 s | 0.76 s |
| a stand-in model that says finished after 300 ms | 38 of 60 | 16 of 60 | 0.28 s | 0.39 s |

Finished sentences wait 0.81 s before and 0.58 s after under the silence rule. The cases were written alongside the
rules, so real speech will do worse.

## Hearing the request while it is spoken

The request itself is transcribed by Moonshine (tiny streaming English, MIT, `assistant/live_text.py`) while it is
being spoken: as soon as the start of speech is found, each 30 ms of audio goes to a Moonshine stream on its own
thread, so when the request ends only the last moment is left to transcribe. "Arty" is given to Moonshine as a key
term. The wake word is still checked first with whisper `tiny.en` as before. On ai-arty with the recorded test phrases,
the time from the end of speech to the command text went from a median of 3.6 s (810 ms of silence, then `small.en`)
to 0.44 s (Smart Turn, then the rest of the Moonshine stream).

| Setting | Default | Meaning |
|---|---|---|
| `COMMAND_ENGINE` | `moonshine` | `whisper` goes back to transcribing the whole request with `small.en` after it ends |
| `MOONSHINE_MODEL` | `/opt/ai-arty/models/moonshine-tiny-streaming-en` | folder with the model files from `fetch-models.sh` |

If the Moonshine model folder is missing, commands use whisper. If a live transcript fails, times out (10 s) or comes
back empty, that request is transcribed with `small.en` instead. If the Moonshine text has no "Arty" in it after
the wake check heard one, `small.en` is asked as well before the request is ignored. A live transcript that is never collected (the
request had no wake word, or arrived while Arty was talking) is closed straight away, or after 30 s at the latest.

## The "Hey Arty" spotter

The room assistant first asks a small "Hey Arty" model (`assistant/wake_spotter.py`, files in `models/hey-arty`)
whether the start of a request is the wake phrase. It is Google's speech_embedding model (Apache 2.0) with a
classifier trained for Arty on top. If it hears "Hey Arty" and the Moonshine text also starts with the wake phrase,
the whisper `tiny.en` check is skipped. In every other case the request goes through the whisper checks as before,
so a false alarm costs a little CPU and never acts on its own. Headsets (which also wake on a bare "Arty") do not
use it. It takes about 26 ms per request.

It was trained only on synthetic speech: 1,214 clips from the 54 Kokoro voices plus 40 blends of them, with noise and
echo added, and near misses such as "Hey Marty", "Hey party" and a bare "Arty" as negatives. Tested on voices it
never saw in training it fired on 105 of 108 wake clips and 0 of 123 other clips; on a different voice engine
(Piper `en_GB-alan-medium`) it fired on 10 of 10 wake clips and 0 of 20 others, and on 0 of the 16 recorded
"Arty, ..." requests without "hey". It has not yet heard a real voice.

| Setting | Default | Meaning |
|---|---|---|
| `WAKE_ENGINE` | `spotter` | `whisper` turns the spotter off |
| `WAKE_SPOTTER_MODEL` | `/opt/ai-arty/models/hey-arty` | copy of `models/hey-arty` |

To retrain: `wake-training/make_clips.py clips.npz` (needs the desktop app's Kokoro files and kokoro-onnx), then
`wake-training/train_spotter.py clips.npz models/hey-arty/speech_embedding.onnx models/hey-arty/hey_arty.npz samples`
(needs numpy, scipy, scikit-learn, onnxruntime). `wake-training/convert_embedding.py` rebuilt
`speech_embedding.onnx` from the TensorFlow module (needs tensorflow, tf2onnx).

The Android app copies both model files from here when it is built and does the same sums in Kotlin. After a change to the model or to
`wake_spotter.py`, make its test samples again: `wake-training/phone_fixture.py clip.wav ...` (16 kHz, mono; needs numpy and onnxruntime).
`tests/test_phone_samples.py` fails when they no longer fit.

## Talking over Arty (barge-in)

You can talk while Arty is speaking. It stops within about a fifth of a second of you starting, keeps in its
memory only the part it had actually said (the words it got through, followed by "..."), and listens to you
without needing "Hey Arty" again for 10 s. Its answer is also spoken as it streams in: the first sentence starts as
soon as it is complete (a short opening sentence of 12 characters or more does not wait for a longer chunk or for the next
sentence to begin, the same rule as in Arty Desktop), a long run-on without a full stop is cut at a comma, and the next
sentence is turned into speech while the current one plays, so there is no gap between them.

The assistant asks the brain for its quick first words and its busy lines (`arty_quick_first` and `arty_busy_voice`, see
[docs/API.md](../docs/API.md)), so it uses the same words as the apps: "Let me check your calendar." at once, or "The search is
done, I'm reading the results now." after about 8 silent seconds. A busy line that has not been spoken yet is dropped when the
answer or a question begins, when the answer turns out not to be for you, and after a stop. It is never kept in the
conversation and does not count as something you heard.

Arty's own voice comes back into the room mic through the speakers, and that must not count as you. The assistant knows
exactly what it is playing, so it keeps a copy (the "reference") and takes it away from what the mic hears:

1. It works out how late the echo comes back (`echo_cancel.py`, `DelayTracker`: the echo of what Arty plays arrives a
   fraction of a second later, after the network, the sound card and the room).
2. A small adaptive filter learns the path from speaker to mic in that room and subtracts Arty's echo
   (`EchoCanceller`, a partitioned frequency-domain NLMS filter, about 0.6 ms of CPU per 30 ms of audio).
3. What is left is compared with how loud that leftover has recently been (`barge_in.py`, `BargeInDetector`). Only
   speech that stays at least 9 dB above it for 180 ms, and that the speech detector accepts as speech, counts as you.
   A cough or a knock shorter than that does not. A sound that never pauses, like a hum or a fan, is left out of both levels
   (`echo_cancel.py`, `SteadySound`: per tone, what was there in nine of ten looks of the last 8 seconds).

When it triggers, the assistant tells the hub to stop the speakers (`POST /assistant/stop`, assistant key only; the
hub ends `aplay` and tells linked PCs to stop with a `{"type": "stop"}` message), cancels the rest of the reply, and
hands the last half second before the trigger plus everything after it to the same end-of-request logic as always
(Smart Turn when it is installed). Because someone cutting in is likely to pause and carry on, the first "has the speaker
finished?" check for that one request waits for 900 ms of quiet instead of 300 ms, so a pause of up to about 0.7 s in
the middle of what you say does not cut you off (the table below); a longer one still ends the request.

The filter learns while Arty talks and keeps what it learned between answers, so:

- The first answer after the assistant starts (or after you change the room volume, which resets it) is learning the
  room. Barge-in then only reacts if you are clearly louder than Arty's echo, about 6 to 12 dB. From the second answer on it
  hears you even when you are quieter than its echo.
- It does not stop in the first 0.6 s of a sentence Arty speaks, or until it has found its echo in the mic. A sentence
  reaches the speakers a little earlier or later than the one before, so the filter is first moved to its new delay. From the
  second answer on, what you said meanwhile is kept and judged as soon as the delay is known, so Arty stops about 0.7 s into it.

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_BARGE_IN` | `on` | `off` goes back to ignoring the mic while Arty talks |
| `VOICE_BARGE_MARGIN_DB` | `9` | how far above Arty's leftover echo you must be. Raise it if Arty stops by itself, lower it if it does not stop |
| `VOICE_BARGE_SPEECH_MS` | `180` | how long you must keep talking before Arty stops |
| `VOICE_BARGE_WARMUP_MS` | `600` | how long Arty must have been talking before barge-in is armed; speech in that time is judged afterwards |
| `VOICE_BARGE_PAUSE_MS` | `900` | quiet needed before the first "has the speaker finished?" check, for the request after you cut in. Raise it if you get cut off mid-thought |

Quest headsets and Wyoming satellites are not changed: a headset has no echo and its player is on the headset.

Measured in the simulator (`voice/tests/barge_sim.py`, no mic and no sound: recorded phrases and a made-up room with
delay, reverb and distortion), from the first sound of speech to the trigger, then the hub's `aplay` is ended in under
a second more (a test measures that against a stand-in `aplay`):

Time from the first sound of your voice to the trigger (3 s into Arty's answer; recorded phrases, three made-up rooms,
3 runs of 2 phrases each; `+6 dB` means your voice is 6 dB louder than Arty's echo at the mic):

| Your voice against Arty's echo | Filter already learned (second answer onward) | First answer after a start |
|---|---|---|
| 6 dB quieter | 6 of 6 heard in every room, 179 ms | 0 of 6 |
| the same | 6 of 6, 179 ms | 0 of 6 |
| 6 dB louder | 6 of 6, 179 ms | 0 of 6 |
| 12 dB louder | 6 of 6, 179 ms | 6 of 6, 179 ms |

The table is for one unbroken reply. In answers of several sentences, each reaching the speakers a little later than the last,
a voice that began 0.1, 0.6 or 1.8 s into a sentence was heard in 72 of 72 tries when as loud as the echo and in 53 of 72 when
6 dB quieter. Arty's own echo stopped 5 of 252 answers in the hardest set (hiss, a large room), none of 360 with made-up hissy
voices and none of 180 with Piper and espeak voices that were not used while tuning. With sentences up to 0.4 s late it was 3
of 360. All of these voices are made by a computer and all rooms are calculated: they show how the filter works, not how well
it hears a person in your room.

"Arty, stop" said over the second or third sentence of an answer, by 32 espeak voices over five made-up voices for Arty, in the same
three rooms with sentences up to 0.3 s late (0.4 s in some of the answers that nobody talked over). Heard within 1.7 s, by where in the sentence it began:

| Your voice against Arty's echo | 0 s | 0.12 s | 0.25 s | 0.6 s | 1.5 s |
|---|---|---|---|---|---|
| the same | 42 of 48 | 45 of 48 | 45 of 48 | 48 of 48 | 47 of 48 |
| 6 dB quieter | 35 of 48 | 31 of 48 | 31 of 48 | 34 of 48 | 37 of 48 |
| 13 dB quieter | 4 of 48 | 3 of 48 | 3 of 48 | 1 of 48 | 4 of 48 |

Arty stopped itself in 9 of 1560 answers that nobody talked over, 8 of them in the big room or with the hissy voice. So at 13 dB
the place in the sentence hardly matters: the voice is too close to what is left of the echo in its loud moments. Three
changes were tried and not kept. Letting a voice be 16 instead of 14 dB below the expected echo in the first 1.5 s heard 10 of 120
instead of 11 on voices and answers not used to choose it. With `VOICE_BARGE_MARGIN_DB=8` on top it was 13 of 120, and 99 instead
of 85 of 120 at 6 dB, but Arty stopped itself in 10 instead of 8 of 1200 answers. Judging each band of tones by itself stopped far too many answers. A setting that hears you at 13 dB below the
echo also hears anyone who talks that softly further away. When "Arty, stop" is missed, say it again a little louder or turn the
speakers down.

Turning the speaker's own knob, which the assistant cannot see, changes the echo's level. What is left of the echo then still
follows what Arty plays, so it is taken for the new level and not for a person, and the filter is set to it at once. After changes
of 3 to 12 dB up or down, between, at the start of and in the middle of answers, Arty stopped itself in 15 of 720 answers by
made-up voices that were not used for tuning; without this it was 457 of 720. 13 of the 15 were one hissy voice turned up a lot.
With the level unchanged it was 0 of 105 either way, and other made-up voices were heard as often as before and as fast (27 tries
each, by their level against the echo: 27 at +6 dB, 26 at 0 dB, 23 at -6 dB, 0 at -12 dB; before 27, 25, 18 and 1). Right after the
speaker is turned down 6 dB, a voice 6 dB quieter than the echo is mostly missed (3 of 27).

With a hum or music in the room, a person over the third answer of made-up voices in calculated rooms was heard in this many
of 110 tries, by the voice's level against the echo (in brackets before steady sounds were left out):

| In the room | the same | 3 dB quieter | 6 dB quieter |
|---|---|---|---|
| quiet | 106 (106) | 96 (94) | 77 (74) |
| a hum 18 dB below the echo | 98 (89) | 83 (47) | 51 (3) |
| a hum 14 dB below the echo | 84 (32) | 47 (0) | 18 (0) |
| music 18 dB below the echo | 70 (58) | 26 (19) | 0 (0) |

With music on, speak louder than Arty or say its name. Hearing more over music was tried and not kept: a radio that goes from a
song to talk is the same to the detector as a person over music, and it then stopped Arty in 5 to 8 of 300 answers instead of none.
As it is now, a radio alone stopped it in 0 of 880 answers, as before, and changes of level of 3 to 12 dB in 5 of 880 (before 1).
In a room with a hum Arty stopped itself in 3 of 220 answers in which nothing changed (before 0).

Arty's own echo cutting it off: 0 of 3 first answers (after a 2.5 s quiet wait) and 0 of 9 later answers, in each of the
three rooms. Cost: about 1 ms of CPU per 30 ms of audio.

Requests heard when you pause in the middle of what you say (1 is right, 2 means you were cut off; Smart Turn and
Silero as deployed, the pause put at the quietest point of "play my workout playlist"):

| Pause | Old silence rule (810 ms) | Smart Turn, normal (first check at 300 ms) | After a barge-in, first check at 900 ms |
|---|---|---|---|
| 0.3 s | 1 | 2 | 1 |
| 0.5 s | 1 | 2 | 1 |
| 0.7 s | 1 | 2 | 1 |
| 1.0 s | 2 | 2 | 2 |
| 1.5 s | 2 | 2 | 2 |

Smart Turn at its normal first check already cuts this recorded phrase at a 0.3 s pause. That is how the assistant
behaved before this change and it is unchanged for ordinary requests; `VOICE_TURN_PAUSE_MS` moves it if it bothers
you.

Not measured: a real room. Settings and the table will change with real speakers and a real mic.

### Telling "mm-hm" from an interruption (off unless asked for)

`VOICE_BACKCHANNEL=on` makes the room assistant read what was said before it stops. It needs Moonshine; without it,
or in push to talk, any speech stops it as above.

- "mm-hm", "yeah", "right", "okay", "lovely" or a laugh: it carries on.
- "stop", "wait", "no", "uh uh", "hang on", its name, or three or more other words: it stops and takes the request,
  also when it has just used that word itself.
- Nothing recognised (a cough, a mumbled "wait"), other words, or no clear words within `VOICE_BACKCHANNEL_MS` (default
  `1500`): it stops and listens. When the recogniser has given no words at all it stops after 450 ms of listening, about
  0.6 s after you began. Until then it goes on speaking; the hub's player cannot lower its voice or pause.
- "yeah" while it is asking a question, or in the 0.6 s after it: it finishes, waits a moment for a clear answer, and
  otherwise asks once "Sorry, was that a yes?".

A real interruption now takes as long as one Moonshine pass to stop it, not about a fifth of a second. While you talk
over it there is a Moonshine pass about every quarter of a second; nothing is sent to the brain to decide this, and no
words are logged.

With this setting on or off, words said over it never approve anything: the brain gets its last question marked as cut
off, so it has to ask for an OK again. The same holds for words that begin in the 0.6 s after the question, and for a
yes that comes after the assistant has said or done something else since.

## Interrupting Arty like a person

One stop does everything at once. When you talk over Arty, press talk, or end the conversation, the assistant in the
same moment tells the hub to stop the speakers (which also drops any sentence still queued), sends an `interrupted`
state with the words you actually heard (for captions and for a face to close its mouth), and stops the brain turn.
What you heard is worked out from how long each sentence had been playing, and it goes three places: the
conversation history (the words, then "..."), the brain's turn record (`heard` in the stop, see `docs/API.md`), and
the `interrupted` state. So the next turn knows you heard "Sure, I can book a table for" and not the rest.

A thought left hanging gets more time. If what you said ends in "and", "um", "so", "because" and the like, or trails
off with a comma or "...", Arty waits up to 1.6 s for the rest before answering. A question that ends on a small word
("What is this for?", "who is it from") is finished and gets no wait. If your voice is still climbing steeply in the
last moment (at least 4 semitones above the lowest point of the last half second, still rising about a sixth of a
semitone every 20 ms at the very end, and ending at least a semitone above the top of your pitch in the 2 s before)
and the words are not a question or a tag like "right" or "okay", Arty waits up to 0.8 s. It needs at least 0.4 s of
voice before that last half second to know your range, so very short requests never wait for this. A slow or small
rise still counts (about 6 semitones over half a second); a rise that levels off or falls again before you stop, or
one that only climbs back into your usual range, does not. On 100 made-up speech clips each of 1, 1.2, 1.6, 2, 3 and
4 s it fires on none. When you carry on, both parts become one request; when you don't, it answers what you said. A finished request ("what time is it") is not held back. The headset assistant uses
the same waits and settings.

Saying "stop", "that's all", "never mind", "goodbye" or "be quiet" (with or without "Arty" and "thanks") ends the
conversation: the follow-up window closes, the voice history is cleared, a new chat starts, and Arty goes back to
waiting for "Hey Arty". Your words never go to the brain. If Arty's last reply asked you something ("What would you like
the message to say?", "Shall I go ahead?"), the assistant also stops that turn through the brain's stop route, which
withdraws any Allow card it raised, so nothing is left waiting for an answer. The hub's end button does the same.
"Stop the timer" is still a request.

The hub can send three more settings down the mic socket, next to `wake_enabled`: `{"listen_mode": "wake"}` (the
normal way), `"push_to_talk"` (Arty only takes what you say while talk is held, or up to 2 s after you let go, needs no
wake word, and talking over it does nothing; pressing talk stops it) or `"muted"` (the mic is ignored completely,
shown as the `muted` state); `{"talk": true}` and `{"talk": false}` for the talk button; and `{"end": true}` for an
end button that works like the exit words. The listening mode is kept by the hub in `listen_mode.json` in its data
folder, set with `POST /api/listen-mode` and `{"mode": "wake" | "push_to_talk" | "muted"}` (logged in, same site, like
`/api/wake`), shown in `/api/status`, and sent in the first message of every mic stream, so mute survives a restart of
the hub or the assistant. If the mic stream drops while talk is held, the assistant lets go of talk. The hub's own page
does not have these buttons yet.

States sent to a headset, which double as captions: `thinking` (with your words), `speaking` (with the sentence being
played), `interrupted` (with what you heard), `listening`, `idle`, `off` and `muted`.

Two timings are recorded for every turn, in memory (the last 200 of each) and, with `VOICE_TIMINGS_FILE` set, one JSON
line each (`{"at", "name", "ms"}`) in that file:

- `end_of_speech_to_first_word`: from the end of your speech (the last loud frame before the pause that ended it) to
  Arty's first sentence being handed to the speakers, plus the 0.15 s the speakers take to start.
- `interruption_to_silence`: from the moment Arty decides to stop to the hub confirming the speakers stopped. A stop the
  hub never confirms is not recorded.

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_THOUGHT_WAIT_MS` | `1600` | how long Arty waits for the rest of a request that ends in "and", "um" and the like. `0` turns it off |
| `VOICE_RISE_WAIT_MS` | `800` | how long Arty waits after a voice that rises at the end on words that are not a question. `0` turns it off |
| `VOICE_TIMINGS_FILE` | empty | file the timings are added to, one JSON line each; empty keeps them in memory only |

Tested with recorded and made-up audio and fakes, no mic and no speakers (`tests/test_interruptions.py`): a
correction in the middle of Arty's sentence, a pause on "and", its own echo, and two people chatting further away. Two
made-up voices taking turns 15 dB quieter than Arty's echo at the mic did not stop it in any of the three made-up rooms;
12 dB quieter stopped it in 1 of 3, 9 dB quieter in 2 of 3 and 6 dB quieter in all 3, so people talking close to
the speaker can still stop it. When that happens and what they said was not meant for Arty, it says nothing more.

## Only the taught voice (off unless asked for)

You can teach Arty your voice once and then switch on **Only my voice** on the hub page. From then on the wake word,
"Arty off" and "Arty on", a request, the rest of an unfinished thought and talking over Arty count only in that voice, for
the server mic, the headsets and the Wyoming speakers. **With the sound model that ships with Arty the switch cannot be
turned on**: that model was made for the wake phrase and does not tell people apart (numbers below), so it is refused by rule,
however well a lesson goes. You need to add the optional speaker model first.

`voice/fetch-models.sh --voice-id` fetches it (29 MB, checked against its size and SHA-256; who made it and its licence are in
[NOTICE](NOTICE)) into `/opt/ai-arty/models/voice-id` and writes the `voice-id.json` with the measured limits beside it. Without
`--voice-id` it is never fetched. Then set `VOICE_ID_MODEL` to that folder, restart the assistant, teach it your voice and switch on
**Only my voice**.

To let the Android app fetch the same file, give the brain the same setting: `VOICE_ID_MODEL` in `/srv/ai/secrets/brain.env`, with a copy of the folder
when the brain runs on another machine ([API](../docs/API.md#voice-model-for-the-phone)).

You can use another ONNX model made for telling people apart, if you check its licence. It takes 16 kHz samples shaped `[1, N]` or, with
`"features": "fbank-80"`, 80 Kaldi mel energies every 10 ms shaped `[1, frames, 80]`. Put it in its own folder with a `voice-id.json`
(first with guessed limits), run `voice/voice-id/measure.py` on at least six recordings each of two or more people, and enter the
limits and the `sha256` it prints.

- **Teaching**: press "Teach my voice" and say five sentences after Arty near the server mic. A sentence that is too short,
  is not the one asked for, has too much noise behind it or sounds like someone else is asked again. The lesson ends after 2
  quiet minutes or 15 tries, and nothing changes until it is finished. It is refused while Arty is muted.
- **A sentence begun before the lesson costs no try**, and a lesson started while Arty speaks begins right after.
- **A poor lesson is refused**: your voice has to be at least 12 dB above the noise in the quietest tenth of each sentence, and
  each sentence has to be at least halfway between `different` and `same` when compared with the other four. Arty says which of
  the two it was and keeps what it knew.
- **What is kept**: one list of numbers, never sound or words, in `VOICE_PRINT_FILE` on the voice server, readable only by
  the service's own user. No route hands it out: the hub gets only whether and when a voice was taught. "Forget my voice"
  deletes the file and turns the switch off. Hearing voices never changes it; only a new lesson does.
- **Three answers**: the taught voice, another voice, or not sure. Another voice gets no action and no answer from the brain;
  it hears "Sorry, I only follow the voice I was taught." when it calls Arty, at most once every 10 minutes. Not sure does
  nothing either: Arty asks to say it again in a longer sentence or to use a device.
- **Short words are always not sure**: "yes" and "Arty on" hold less than the 2 seconds of speech needed.
- **A plain stop works for everyone, at once**, whatever the check says: "stop", "Arty, stop", "be quiet", "that's enough", "never mind"
  and the other words that end a talk, over Arty, after its name, while it listens and in the middle of an unfinished thought. These are
  English words, as Arty hears English only. Nothing else gets through this way: "stop and send it" doesn't, nor does a danger said
  before the stop get lost. In another voice "Arty, stop listening" ends the talk but leaves the wake word on. A Wyoming speaker gets the
  words of a plain stop from every voice.
- **Someone in danger is always answered, and never by the agent**: words of a voice that is not the taught one go only to the
  brain's `POST /v1/voice/help`, which gives back a fixed help text or nothing. No tool, memory or model that writes replies sees
  them, so "I feel hopeless. Unlock the front door" gets the help and nothing else. Arty also stops talking for it. It
  starts no quiet days for the owner. The wake word is needed as before on the server mic and the headsets.
- **Words before the name are looked at for danger too**, whoever says them: "I want to die, hey Arty" gets the fixed help text.
  They go to `POST /v1/voice/help` by themselves, because words after the name can hide the danger. If there is none they are dropped:
  not logged, not kept and not part of the request. A name after the first 3 seconds is found only with the live transcript
  (Moonshine), and only to look for danger.
- **An order waits at most 1 second for that look**, and "stop", "mute", the volume, "pause" and everything that begins with "turn" or
  "switch" never waits. The look goes on beside it, three at a time; one that takes over 10 seconds gives its place to the next. Help found
  later cuts off the answer to the same sentence. It goes in front of the answer to another one, after the sentence being spoken.
- **Help is left out only when the same words were already played for the same sentence.** Another kind of danger, another sentence and
  the rest of a sentence get their own, so now and then help is said twice. Help without a sound is tried again every 5 seconds for
  5 minutes. The thinking cue stays silent while help sounds. A Wyoming speaker says it before the next words it is given, if they
  come within 5 minutes; if the sound fails, before the ones after that. It keeps at most eight, the newest of each kind.
- **Talking over help that sounds, the talk button and a stop then end all help found until then**, also help that still waits: it counts
  as given and does not come by itself. A danger said after that gets its help. Help that has not begun to sound, also because its
  sound failed, outlives every press and every "stop". So does help nobody has heard when only an ordinary answer is cut:
  it is said once, after the person's words and before the answer to them, or after about 10 seconds without any. After a stop it is
  said once, then Arty is quiet. Another press before it sounds doesn't take it away.
- **A stop also ends what was asked before it**: sentences that wait, one that is being read and one at the chat that has made no sound
  yet. They are only looked at for danger. Mute does the same, but an answer that already sounds goes on to its end, and a sentence that
  waits goes unread. Help that sounds in front of such an answer is said to its end. In the ordinary voice a spoken "stop" ends an answer that sounds; while Arty is still silent use the button.
- **Danger that someone else says over the help** also ends the help that waits; they get their own.
- **A look still running at the cut** gives its help when it ends, unless it is the help that was cut.
- **At most eight sentences wait.** From the fifth on they are read here: those without the name go first and never leave the voice
  server, then the oldest ones a look found harmless. One look runs at a time. If eight with the name wait unseen, the newest goes
  with a line in the log that holds no words. Mute, wake words off and a headset that leaves empty the queue; help already found is
  still said after the first two.
- **While the live voice talks** ([Talking at the same time](../docs/talking-at-the-same-time.md)) the same holds: help found then
  ends the live talk and is said once. Stop, Mute and the talk button end the live talk, and help nobody has heard is still said.
- **A Wyoming speaker** gets, in place of such words, one fixed sentence that names only the kind of danger ("Read out the
  fixed help text: ..."). The brain answers that sentence from the fixed help texts, without the agent, so the reply can be a
  little less fitted to what was said than on the server mic.
- **A missing model or a failed check trusts nobody** while the switch is on.
- **A damaged file lets nobody in**: if the taught voice can't be read, the check stays on, also if it was off before, and nobody is
  followed by voice, you neither. Only a plain stop and the help for someone in danger still work. Arty says once that your voice has to
  be taught again, and the hub page says it until you do; a Wyoming speaker stays silent. Until then ask for things in an app. The switch
  can't be turned off meanwhile: "Forget my voice" goes on without the check and works as long as there is a file, also when the sound
  model is refused.
- **Forgetting during a lesson ends the lesson**, and nothing is saved afterwards. What a crash left while saving is removed at the next
  start. `arty-backup` doesn't copy the taught voice.

**A voice is never proof.** A recording or an imitation of you can fool this. While the switch is on, a spoken yes on the
server mic, a headset or a Wyoming speaker never allows a step that needs an Allow card: the card is withdrawn and you ask for it in
an app. Every turn of the server mic and the headsets says in its system text whether a yes counts: `(a spoken yes is no
proof)` or, with the switch off, `(any voice is followed)`. A room voice that says neither is refused. A Wyoming speaker
talks to the brain by itself, so the words it gets end with `(a spoken yes is no proof)` while the switch is on, which the brain
takes out again. Words that only quiet or stop something ("Arty off", "stop", "pause", "mute", "quieter") stay as they were said, so
that a home system that matches exact words still knows them. With the switch off its yes counts like any other.

**Voice programs of other makers** do not send these marks, so the brain cannot tell their spoken yes from a typed one, also while the
switch is on. If you connect one, set `"only_named_apps_approve": true` under `approval` in `brain.json`: then only apps that say who
they are (`client`) can approve. It is off unless set. Arty's settings in the apps have it too, under Rules, and warn before it goes on. With it on, a yes
from a Wyoming speaker, from a browser chat that sends no name and from any plain OpenAI program no longer counts either. A program
that sends a made-up name still gets through.

It is not perfect in other ways too: two people in one breath are only partly caught, a voice taught at the server mic may
not be known through a headset, and the phone apps listen by themselves and do not check voices yet. A yes spoken in one of those
still counts as a yes from that app, whoever said it. Arty Desktop has the same check with a switch and a lesson of its own
([Only my voice](../apps/desktop/README.md)); its voice parts for starfire Desktop have none yet.

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_ID_MODEL` | empty | folder with a speaker model and its `voice-id.json`; empty uses the wake phrase model, which cannot tell voices apart |
| `VOICE_PRINT_FILE` | `/var/lib/arty-voice/voice-print.json` | where the taught voice and the switch are kept |

`voice-id.json` holds `name`, `file` (an ONNX model that gives one or more rows of numbers), `same`, `different`, `sha256` and, if
wanted, `speech_seconds` (2) and `features` (`fbank-80`; without it the model gets plain samples). `sha256` is the
fingerprint of the ONNX file the two limits were measured with, as `measure.py` prints it. With another file, or without it,
the model is refused; after a change the voice has to be taught again.

### What was measured

**The optional model**, with recordings of 26 people reading books aloud (open speech data, credited in [NOTICE](NOTICE)). Each was taught with five sentences of about 4 seconds and then tried with up to 20 others, cut after
2, 3 or 5 seconds of speech, clean and with even noise 15 dB below the voice. Another person was to pass at most once in 200 tries, also
for people the limits weren't chosen with. So they were chosen on 40 random halves of the people, and the strictest were kept:
`same` 0.57, `different` 0.26.

| Voice server | You are known | not sure | refused | Another person passes |
|---|---|---|---|---|
| 2 s, clean | 97.2% | 2.8% | 0 of 428 | 0.02% of 10,700 |
| 2 s, noise | 4.4% | 95.6% | 0 of 428 | none of 10,700 |
| 3 s, clean | 99.5% | 0.5% | 0 of 428 | 0.03% of 10,700 |
| 3 s, noise | 88.8% | 11.2% | 0 of 428 | 0.03% of 10,700 |
| 5 s, clean | 100% | 0% | 0 of 293 | 0.08% of 7,325 |
| 5 s, noise | 96.6% | 3.4% | 0 of 293 | 0.03% of 7,325 |

- **What it costs you**: in a quiet room Arty asks you to say it again about once in 35 short sentences and hardly ever in longer ones.
  With noise it is about once in 9 sentences of 3 seconds and once in 30 of 5 seconds. Two seconds in noise are almost never enough,
  as the speech detector then misses part of them: say a little more. You were never taken for someone else in these tries.
- **Some voices are alike.** The shares are over all pairs of people. For the unluckiest of the 26 owners 1.37% of the tries by others
  passed at 5 seconds, and 1.56% on the desktop: more than 1 in 200. A brother or sister, or someone who imitates you, was not tried and may well pass more often.
- **Arty Desktop** finds speech with another detector and was measured the same way: 90.4%, 62.9%, 99.5%, 91.5%, 100% and 96.5% known in
  the order of the table, never refused, and another person passed in at most 0.11%.
- **Teaching** worked for 25 of the 26 people; one recording had too much noise and was refused, as it should be.
- **Time** for each sentence on a busy laptop (Core i3-1115G4, four threads, load 15), one thread used: 0.12 s for 2 seconds of speech, 0.14 s for 3 and
  0.26 s for 5 (the middle of 39 to 52 tries), at most 0.6 s.
- People reading aloud near a good microphone are easier than you across a room. No microphone, headset, child or other language was
  tried.

To repeat it, or for another model: `VOICE_ID_MODEL=<folder> python voice/voice-id/measure.py <recordings> 200`.

**The wake phrase model**, with four computer voices, by `voice/voice-id/measure.py`. How close each sentence of 2 seconds or more
came to the taught voice (1 is the same):

| | Tries | Closeness |
|---|---|---|
| the taught voice | 28 | 0.62 to 0.84 |
| other voices | 84 | 0.51 to 0.81 |

The ranges lie on top of each other. In a wider try, with copies at another pitch and added noise, a level that is wrong
equally often both ways was wrong for about 33% of long sentences and 43% of short ones. So its levels are set to be not
sure every time, and it is refused by rule as well: noise makes all voices sound alike to it. With two computer voices at five
pitches and white noise as loud as the voice, it knew its own voice in 5 of 10 lessons and then took 7 of 100 sentences of
the other voice for it. All of those lessons measured below 0 dB, and lessons in noise 15 dB below the voice measured
12 dB or more. No real voice has been measured with it. To find the
levels of another model, put at least six recordings each of two or more people in a folder as
`PERSON_NUMBER.wav` and run `VOICE_ID_MODEL=<folder> python voice/voice-id/measure.py <recordings>`.

### The decision on its own, for a phone

`assistant/speaker_match.py` decides with plain sums: no server, no file, no sound, no other module. An app that checks a voice
offline can copy it and test the copy with `tests/voice_cases.json`.

- `decide(taught, heard, levels, model)` gives `same`, `different` or `not_sure`. `taught` is `{model, vector}`; `heard` is
  `{pieces, speech_seconds}` with one vector for about every 2 seconds; `levels` is `{same, different, speech_seconds}`.
- Not enough speech, no taught voice, another model or a broken number is `not_sure`. `same` needs the whole at or above
  `same` and every piece above `different`; `different` needs the whole and every piece at or below `different`.
- `print_from(samples, levels, model)` makes the taught voice from five or more sentences, and
  `knows_its_own(samples, levels, model)` says whether the model knows each sentence by the others (one may miss).

## Tried with the real Whisper and Piper

On 24 December 2026 the hub and the assistant ran on one busy computer (12 threads, load 28 to 39) with Piper as Arty's voice
and Whisper `tiny.en` for the wake check. The request itself was also transcribed by `tiny.en`, as no whole copy of `small.en`
and no Moonshine model was at hand, so the first four rows are lower than you should expect from the models Arty normally uses.
Eight computer voices (three Piper, five espeak) spoke in a calculated room, with noise 30, 15 and 5 dB below the voice.

| | 30 dB | 15 dB | 5 dB |
|---|---|---|---|
| "Hey Arty, what time is it?" understood word for word | 5 of 8 | 2 of 8 | 0 of 8 |
| a long request understood | 4 of 8 | 3 of 8 | 1 of 8 |
| "Hey Arty, stop" | 3 of 8 | 3 of 8 | 1 of 8 |
| "Arty, stop" within 10 s of an answer | 5 of 8 | 4 of 8 | 0 of 8 |
| talk without the wake word left alone | 8 of 8 | 8 of 8 | 7 of 8 |

- **A minute of silence or noise**, at four levels: no request.
- **"Arty, stop" in loud noise** was heard by `tiny.en` as "Arty off" by 4 of the 8 voices, which switched the wake word off
  until "Arty on". Since then it only stops Arty while it speaks and for 5 seconds after, and later Arty asks first.
- **A second person talking** at the same time: the short request was understood in 0 of 4 tries when they were 10 or 16 dB
  quieter than you, 1 of 4 at 20 dB, 2 of 4 at 23 dB, 4 of 4 at 26 dB and 3 of 4 at 32 dB. 26 dB quieter is the softer
  voice, so this is the expected order. At 20 dB and louder the speech detector takes the other person for speech too, so the
  request does not end when you do: it runs on for about 5 s instead of 2.4 s and their words are mixed into it.
- **100 questions in a row**: 99 answered, one lost. The first answer after a start came after 10.9 s, as the request model is
  loaded then. After that the first sound came 3.1 s after the end of speech (median of 30, worst 4.7 s), and 2.4 s over all.
- **Talking over a long answer**, with the echo 13 dB louder than the voice: a sentence stopped Arty 8 of 8 times and
  "Arty, stop" 6 of 8, after 0.2 to 0.6 s. The two misses began in the first quarter second of a sentence. In the simulator the
  short words were heard in 94 of 96 tries when as loud as the echo and 82 of 96 when 6 dB quieter. All 8 answers that nobody
  talked over went to the end.
- **Load**: at rest 2.0% of one core and 270 MB for the assistant, 0.4% and 41 MB for the hub. In use 58% of a core and
  547 to 596 MB, level from turn 50 to 100.

A computer voice says every sentence the same clean way. These numbers show that the parts work together and what they cost; they
prove nothing about how well Arty understands you, tells two people apart or ignores its echo in your room.

## Room speaker volume

Said to the room assistant, "louder", "quieter", "turn the volume down a bit", "volume to 40", "mute" and "unmute"
are handled straight after transcription without asking the brain: ai-arty calls `POST /assistant/volume` on the hub
(assistant device key only) with `{"change": "up"|"down"|"mute"|"unmute"}` or `{"level": 0-100}`, and the hub sets
the `Master` control of the onboard card with `amixer` in steps of 10 (`HUB_MIXER_CARD`, `HUB_MIXER_CONTROL`). An
empty body returns the current level. Master was found at 0% and muted on 2026-11-03, which silences the line-out.

## Quest headset

`assistant/headset.py` runs inside the same process on ai-arty, port 8790: `ws://192.0.2.16:8790/ws/headset`,
with `HEADSET_TOKEN` (in `/etc/arty-voice/secrets.env`) as a Bearer key. The headset streams its mic as 16 kHz
16-bit mono PCM and gets back Arty's voice (WAV), orb states (`idle`, `listening`, `thinking`, `speaking`, `off`) and
actions. Each headset has its own conversation and wake switch, and it also wakes on a bare "Arty ...". Commands for
the headset itself ("play ... on Spotify", pause, resume, next, previous, volume) are matched by
`headset_commands.py` straight after transcription and sent as actions, without asking the brain; the headset replies
with what to say ("Paused.", or "Please log in or install Spotify."). Everything else goes to the brain as usual.
Setup codes: `GET /pair/new` (with the headset key as the Bearer key) makes a one-time code and `POST /pair/redeem`
(`{"code": "K7Q9-XM3P"}`) trades it for the key; `voice/quest-code` is the command that makes a code on the server
(copy it to `/opt/ai-arty/quest-code`). Codes last 10 minutes and work once. Ten wrong tries from one address lock
that address out for 5 minutes, and 100 wrong tries from all addresses together lock redeeming for everyone for 5
minutes ([docs/connecting-a-headset.md](../docs/connecting-a-headset.md)).
`GET /identity?nonce=<16 to 128 hex characters>` answers `{"proof": HMAC-SHA256(headset key, "arty-identity:" + nonce)}`
in hex, with no key needed, so the headset can check it found the real server before it sends its key. It answers 30
times a minute per address. `HEADSET_TOKEN` must be at least 32 random characters or the headset server won't start.
Per-headset keys: a redeem body with a name (`{"code": "K7Q9-XM3P", "device_name": "Quest 3S"}`) gets that headset its
own key and id (`{"token": ..., "device": ...}`); only a SHA-256 of the key is kept, in `HEADSET_DEVICES_FILE`
(default `/var/lib/arty-voice/headset-devices.json`, so the unit needs `StateDirectory=arty-voice`). For such a
headset, `/identity?nonce=...&device=<id>` uses the hex SHA-256 of its key as the HMAC key. `HEADSET_TOKEN` stays the
owner key: only it makes codes, lists headsets (`GET /pair/devices`) and forgets one (`POST /pair/forget`,
`{"device": "<id>"}`). A redeem without a name is refused, because the shared key cannot be revoked; an old headset app that sends no name can be allowed again with `HEADSET_LEGACY_PAIRING=1`. Forgetting a headset also closes its open connection.
`HEADSET_HOST` picks the listen address (default 0.0.0.0).
"One address" for wrong codes and identity questions is the connection's own address, or the `Cf-Connecting-Ip` header
when the connection comes from an address listed in `HEADSET_TRUSTED_PROXIES` (comma separated, single addresses only,
empty by default, the same rule as the brain's `BRAIN_TRUSTED_PROXIES`); an IPv6 address counts by its /64. Set it when
headsets reach the server through a tunnel or proxy, otherwise they all count as one address there. Only list a proxy
that overwrites `Cf-Connecting-Ip` with the address it really saw, as a Cloudflare tunnel does; a Caddy or nginx that
passes the caller's own headers through would let each caller pick its own count.
`headset_panels.py` sends each headset a `panels` message on connect and every minute: servers (the brain's
`homelab__service_status` tool), weather (`weather` tool), the next 7 days of calendar events and the next reminders
(`/v1/calendar`, `/v1/schedules`), cached for a minute and shared between headsets.

## A speaker in another room (Wyoming)

`assistant/satellite.py` runs in the same process on ai-arty and speaks the Wyoming protocol (the one Home Assistant's
speech servers use), so a voice satellite such as an Echo running TECHO5 can use Arty's ears (whisper `small.en`) and
voice (Piper) on one port, and Arty's brain for the words in between. It is off until `SATELLITE_ALLOW` is set:
Wyoming has no keys, so only the addresses listed there may connect (comma separated, in
`/etc/arty-voice/secrets.env`). `SATELLITE_PORT` defaults to 10300 and `SATELLITE_HOST` to 0.0.0.0.

The brain uses the same port for `POST /v1/speech` (ArtyBox's spoken replies): set `ARTY_SPEECH_ADDRESS` to
`<ai-arty address>:10300` for the brain and add the brain's address to `SATELLITE_ALLOW`.

On the satellite: speech to text and text to speech are both `<ai-arty address>:10300` (leave the voice empty); the
chat model endpoint is the brain's `http://<brain address>:8081/v1` with model `Arty` and the brain's API key.

## The chosen voice

With Kokoro set up, Arty speaks every English answer with one of two voices, and each person picks British (the default) or
American. Piper speaks where Kokoro isn't set up, other languages, and the help lines in a crisis, which wait for nothing. When Kokoro
breaks or is late, Piper says the rest of the answer; nothing is said twice. The first sound comes within 5 s: how long Kokoro needs is measured
from its last pieces, and a text it can't make in time is Piper's from the start.

Setting it up on ai-arty:

1. `voice/fetch-models.sh --kokoro /opt/ai-arty/models` fetches both files (checked against size and SHA-256) into `kokoro/`.
2. `pip install -r requirements.txt -r requirements-kokoro.txt` in the venv.
3. Restart `arty-voice`.

| Setting | Default | |
|---|---|---|
| `VOICE_ENGINE` | (empty) | `piper` keeps Piper for everything |
| `KOKORO_MODEL` | `/opt/ai-arty/models/kokoro` | folder with the two files |

On the port for other speakers (above), `synthesize` takes the voice names `arty-british`, `arty-american` and `arty-piper`. The
brain keeps the choice and its clients use `GET`/`PUT /v1/speaking-voice` and `POST /v1/speech`
([API](../docs/API.md)).

## PCs

- Debian: run the downloaded `my-voice-setup.sh` as your normal user. It adds the input "Server mic (my-voice)"
  (a PipeWire/PulseAudio pipe source) and a user service. `--uninstall` removes it.
- Windows: install VB-CABLE first, then run `my-voice-setup.ps1`. The mic shows up as "CABLE Output". `-Uninstall`
  removes it.

## Talking at the same time (experiment, off unless asked for)

[`duplex/`](duplex/) is a separate service with one model that listens and talks at once. The hub shows its switch only when
`DUPLEX_SECRET` is set for both services, and hides it again when the graphics card has no room; the normal voice answers whenever it fails. What it may do, how to switch it on and how to try it
on a rented card: [Talking at the same time](../docs/talking-at-the-same-time.md).

## Deploy

| | my-voice | ai-arty |
|---|---|---|
| code | `/opt/my-voice/app` (copy of `hub/`) | `/opt/ai-arty/app` (copy of `assistant/`) |
| venv | `/opt/my-voice/venv` (aiohttp, bcrypt) | `/opt/ai-arty/venv` (`pip install -r requirements.txt`: the versions of Piper, faster-whisper, onnxruntime and Moonshine that the service is known to work with) |
| data | `/var/lib/my-voice` (user `myvoice`, 700): accounts, sessions, devices | models in `/opt/ai-arty/models`; keys in `/etc/arty-voice/secrets.env` (root, 600) |
| service | `my-voice.service` | `arty-voice.service` (user `arty`) |

The hub needs `/dev/snd` in the my-voice container (`lxc.cgroup2.devices.allow: c 116:* rwm` and a bind mount) and the host udev
rules that make the mic and the onboard sound card mode 0666.

## Tests

`python -m pytest voice/tests` (needs aiohttp, bcrypt, numpy, webrtcvad-wheels). The tests that run the real Smart Turn, Silero and
Moonshine models also need onnxruntime, faster-whisper and moonshine-voice, and the folder holding the models in `ARTY_TEST_MODELS` (recorded phrases in `ARTY_TEST_PHRASES`,
wake word samples in `ARTY_TEST_WAKE_SAMPLES`; each test skips while its folder is unset); run them on
their own (`python -m pytest voice/tests/test_turn_end.py`, then `voice/tests/test_live_text.py`), as other test files stand in a fake faster-whisper.

The barge-in simulator needs no mic and plays no sound: `ARTY_TEST_PHRASES=<folder of phrase WAVs> python voice/tests/barge_sim.py`
mixes recorded phrases into a made-up room (delay, reverb, speaker distortion, noise) and prints the false-trigger,
latency and pause tables above. The same recorded phrases switch on one extra test in `test_barge_in.py`.

## License

[Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) - see [LICENSE](../LICENSE) and [NOTICE](../NOTICE). You can use, change and share Arty,
including commercially; if you share it or anything built from it, keep the LICENSE and NOTICE files, which credit Arty's author, and say what you changed.

The models the voice assistant downloads have their own licences, listed in [NOTICE](NOTICE).
