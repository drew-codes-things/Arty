[Arty](../README.md) / [Docs](README.md)

# Limitations

Know these before relying on it:

- **What a model may do depends on its tier** - the tier comes from the
  [check-up](using-arty.md) this server ran on the exact build in use, never from a model's name, its size or anything
  written in a chat, a page or a tool result.

  | Tier | What it can do | What it asks | Tested |
  |---|---|---|---|
  | **Not checked**: no check-up yet, a new build under the same name, or a model on another server | Chat, look things up and use tools, with at most about 24 tools shown at once. It can't click by looking at a page or redraw a picture through a tool | Before every step that changes something, on top of everything Arty always asks | Not tested |
  | **Checked, not proven**: below 80 in 100 on tool calls, reading your answers, or dates and numbers, or it slipped since | The same as not checked | The same as not checked | Tested, and it didn't do well enough |
  | **Proven**: at least 80 in 100 on each of those three | Everything Arty can do | Before the steps that always need your yes | Tested on those three only |

  Only what the check-up measured is called tested. It asks 24 short questions and does not measure how well a model
  resists text hidden in a web page, an email, a file or the screen (prompt injection), so that is **not tested** for any
  tier. Smaller models generally follow rules less reliably and are easier to steer that way; a bigger model is safer but
  not immune. The safety checks and the approvals in code are the same for every tier and never get looser.
  No model comes with a tier: the ones Arty runs on (Bonsai 2.5 27B PTQ1, with Qwen3.8 27B Q2 and Qwen3.6 35B to pick by
  hand, and `qwen3:14b` with `mimo-v2.6:9b` before) also start as not checked on your server until their check-up has run.
- **It can still be wrong** - outside the things handled in code, it can misunderstand a request, pick the wrong
  tool or state something false with confidence. Check anything important, and read commands before running them.
- **Speed** - Bonsai 2.5 27B PTQ1 writes about 76 to 85 tokens a second on an RTX 3060 at a 32K window
  (`qwen3:14b` wrote about 33). Replies usually start within a few
  seconds, but the first message after the model has unloaded, or one that needs a new group of tools, can take
  20-50 seconds.
- **Short memory within a chat** - 32,768 tokens of context with the main model as shipped, or 24,576 with another model unless you set
  its size (`model_windows` in `brain/brain.json`), so long chats are trimmed. Older chats and saved facts
  are recalled by search, and it can miss details.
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
- **One person** - it's built for a single owner; the bots and apps don't do multiple users.
- **A voice is not a password** - "Only my voice" can be fooled by a recording or an imitation, never counts as your OK for
  a risky step, and can't be switched on until you add a speaker model. The phone and desktop apps don't check voices yet
  ([details](../voice/README.md#only-the-taught-voice-off-unless-asked-for)).
- **Keys on a Mac follow the US layout** - when Arty presses a key by name on macOS (cmd+n, option+left), letters
  and symbols map to the keys of a US keyboard, so on another layout a shortcut may land on a different key. Typing
  text is not affected: it is sent as text, whatever the layout. Option with a single letter or symbol counts as
  typing a character, so Arty types it as text (shown to you first) rather than pressing it, because on a Mac it
  types an accented letter or symbol.
