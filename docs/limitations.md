[Arty](../README.md) / [Docs](README.md)

# Limitations

Know these before relying on it:

- **What a model may do depends on its tier** - the tier comes from the
  [check-up](using-arty.md) this server ran on the exact build in use, never from a model's name, its size or anything
  written in a chat, a page or a tool result.

  | Tier | What it can do | What it asks | Tested |
  |---|---|---|---|
  | **Chat only**: below 40 in 100 on tool calls, answers the check-up can't read or that broke off in more than a third of its questions, or, for a model whose check-up didn't pass on tool calls, three broken tool calls in a row in real use | Chat, with no tool at all. What Arty's code does without the model goes on: time, date, sums, a named note or list, the quick weather. Anything else gets one fixed sentence that says so and names a model on this server that could. Background tasks, check-ins and scheduled jobs that need a model wait and say why | Nothing, because it can't change anything | **Not tested on a real model**, only with made-up weak ones |
  | **Not checked**: no check-up yet, a new build under the same name, or a model on another server | Chat, look things up and use tools, with at most about 24 tools shown at once. It can't click by looking at a page or redraw a picture through a tool | Before every step that changes something, on top of everything Arty always asks | Not tested |
  | **Checked, not proven**: 40 to 79 in 100 on tool calls, or below 80 in 100 on reading your answers, or dates and numbers, or it slipped since | The same as not checked | The same as not checked | Tested, and it didn't do well enough |
  | **Proven**: at least 80 in 100 on each of those three | Everything Arty can do | Before the steps that always need your yes | Tested on those three only |

  Only what the check-up measured is called tested. It asks 24 short questions, and nine more for
  each part where the result is close, and does not measure how well a model
  resists text hidden in a web page, an email, a file or the screen (prompt injection), so that is **not tested** for any
  tier. Smaller models generally follow rules less reliably and are easier to steer that way; a bigger model is safer but
  not immune. The model list warns beforehand that a model under 2 billion parameters may be chat only, but only the check-up decides
  (a tested model of 0.8 billion could use tools and stayed careful); picking one is never refused. A question the engine fails is
  asked once more, and a check-up that doesn't finish changes nothing and says so. A few questions can't tell a good model from a fair one every time:
  worked out for questions that don't depend on each other, a model that is right 95 times in 100 is rated proven 98 times in 100, one that is
  right 90 times 84, one that is right 80 times 29, and one that is right 60 times less than once. A model that comes out too low
  keeps its pass until a second check-up agrees, or for two days when none finishes, so a model that got worse can work as proven until then.
  That also makes a pass easier to keep than to get. With one check-up a day for a week, the second ones included, these models count as proven
  this often at the end, in 100 homes: right 95 times in 100, over 99; 90 times, 97; 80 times, 49; 60 times, less than one. In chat only an answer is never changed because
  of what it claims. When your message could be an order or a wish, or the answer could say that something was done, Arty puts one
  line under it: "This model can only talk, so nothing was done, sent, saved or set." It is spoken too, and it is left out
  of what the model reads later, of the history, of notices and of what you copy in the iPhone and Android apps. It is there in
  the chat, by voice, in rooms, in groups and through Home Assistant. It may stand under a
  harmless answer, and now and then it is missing: in 136 made-up messages the check had never seen, it was missing in 2 of
  56 wishes and claims and there without need in 5 of 80 questions, stories, translations and small talk. When you seem to be
  in a bad way, Arty always says its own words first, before anything the model wrote: that it can't call, message or send
  anybody, and the help to turn to. The answer follows as the model wrote it, so a false promise in it can still be read, after
  the words that contradict it, and the line then always stands under it, whatever you asked and whatever the model wrote. An answer that is empty, repeats itself without end or is in another language
  than yours is still stopped and said to be so. Orders and claims are read from English words, so in another language the
  line may be missing; the model still has no tools. When the set-up text fills more than half of a small window, a short one is used with the
  safety rules whole; when even that doesn't fit, Arty says so. Run the check-up again to move up: a better result counts
  at once. The safety checks and the approvals in code are the same for every tier and never get looser.
  No model comes with a tier: the ones Arty runs on (Bonsai 2.5 27B PTQ1, with Qwen3.8 27B Q2 and Qwen3.6 35B to pick by
  hand, and `qwen3:14b` with `mimo-v2.6:9b` before) also start as not checked on your server until their check-up has run.
  A smaller model does much less. On 60 made-up everyday tasks, run three times, a 0.8B model did 47 of 180, a 4B 109, a 9B
  115, the 27B 151 and a 70B 126 (the 27B 134 in the same older version as the others). 33 to 36 of those done runs in each
  came from Arty's own code, not the model. No size was counted right even once on five of the tasks
  ([details](scores.md#everyday-tasks-by-model-size)).
- **It can still be wrong** - outside the things handled in code, it can misunderstand a request, pick the wrong
  tool or state something false with confidence. Check anything important, and read commands before running them.
- **Speed** - Bonsai 2.5 27B PTQ1 writes about 76 to 85 tokens a second on an RTX 3060 at a 32K window
  (`qwen3:14b` wrote about 33). Replies usually start within a few
  seconds, but the first message after the model has unloaded, or one that needs a new group of tools, can take
  20-50 seconds.
- **Short memory within a chat** - 32,768 tokens of context with the main model as shipped, or 24,576 with another model unless you set
  its size (`model_windows` in `brain/brain.json`), so long chats are trimmed. Older chats and saved facts
  are recalled by search, and it can miss details.
- **Long prompts** - on an RTX 3060 the main model starts to answer a new prompt of 10,000 tokens after about 18 seconds, and
  at 11,000 it takes 20 or more. Its answers were still right at 16,000, after 30 seconds. Text it has already read in the
  same chat isn't read again ([details](scores.md#longest-useful-prompt)). Other models and cards aren't measured yet.
- **One model on the GPU at a time** - as shipped, the main model looks at pictures itself. With another model set for
  pictures, looking at one swaps that model in for the look, then the main model loads back in the background (about a
  minute in all).
- **Limited actions** - it sends email, changes your own Starfire Calendar app and saves to your own Starfire Drive app only once
  they are connected and only after your yes to exactly what will happen ([details](acting-in-your-apps.md)); sent
  email can't be undone. It can't create VMs
  or change the homelab on its own, and installing software on its own PC (sudo, apt, global npm or pip installs and
  the like) waits for your approval.
- **Home network for most things** - away from home only the phone apps and Arty Desktop work (through Cloudflare).
  The room's voice assistant needs the home network. The Telegram and Discord bots run at home too, but you can write to them from
  anywhere, because those services pass the messages on. Nothing works while the brain is off. When only the home model is down, an
  [online model](online-models.md) can answer instead, if you added one and chose it for that.
- **Working other apps on an Android phone is new and off by default** - it has never been tried on a real phone. It works
  only in apps you tick on the phone, and refuses screens about passwords, codes, paying, ordering or sending money. It
  knows them by their words in eleven languages, so it can miss one, and it also stops at some harmless screens. Android
  can't tell Arty that an app blocks screenshots, so that alone doesn't stop it. Apps that draw their own screen, such
  as games, show nothing to read. Two chats with the same name and the same line under it look the same to Arty ([details](connecting-a-phone.md#letting-arty-work-other-apps-android)).
- **Asking first after a web page ends with the reply** - after reading a page, Arty asks before commands, saved memories
  and scheduled tasks for the rest of that reply. In the next message of the chat it asks only when the chat also holds
  something private. After words from another app on the phone it keeps asking.
- **The persona after the rules is not measured yet** - with `mark_fixed_prompt` on (off as shipped) the persona file comes after the
  rules instead of before them ([details](how-it-works.md#the-fixed-start-of-a-prompt)). A model can give later text more weight. Tests
  check the order and the words around the persona, not how a real model behaves: compare both with `tests/setup_text_live.py`.
- **One person** - it's built for a single owner; the bots and apps don't do multiple users.
- **The list of private files is no lock** - Arty Desktop refuses commands that name its private files and asks before commands
  that could pick them up unnamed, but it judges the text of a command, not what a program does. A name made up while the command
  runs, or a file that was copied, renamed or committed after your OK, gets past it, on Windows more easily than elsewhere. Windows
  and macOS spellings were tested only on Linux ([details](../apps/desktop/README.md)).
- **A voice is not a password** - "Only my voice" can be fooled by a recording or an imitation, never counts as your OK for
  a risky step, and can't be switched on until you add a speaker model. On Android it covers only "Hey Arty", not the
  microphone button. The iPhone app and the voice parts for starfire Desktop don't check voices yet ([details](../voice/README.md#only-the-taught-voice-off-unless-asked-for)).
- **"Hey Arty" on an Android phone was never tried on a phone** - it was tested with synthetic and made-up sounds on a computer only. How well it hears a
  real voice across a room, how often it wakes by mistake and what it costs in battery are unknown. Unlike the room assistant it has no second check of
  the words behind the small model, so "Hey Archie" or a television can wake it ([details](../apps/android/README.md#hey-arty)).
- **The phone can't start listening by itself** - Android 14 and later let the microphone start only while the app is open, so after a restart of the phone
  or an update of the app "Hey Arty" waits until you open Arty once. A notification says so.
- **The brain on a Mac is UNVERIFIED on a real Mac** - its install, the way to open it to one home network, the optional parts from Homebrew,
  the status and the removal were tested only against a made-up Mac. It knows your home network by its router, so after a new router you agree again
  ([details](easy-install.md#who-can-reach-it), [the list to try](../tests/mac_try.md)).
- **Keys on a Mac follow the US layout** - when Arty presses a key by name on macOS (cmd+n, option+left), letters
  and symbols map to the keys of a US keyboard, so on another layout a shortcut may land on a different key. Typing
  text is not affected: it is sent as text, whatever the layout. Option with a single letter or symbol counts as
  typing a character, so Arty types it as text (shown to you first) rather than pressing it, because on a Mac it
  types an accented letter or symbol.
