[Arty](../README.md) / [Docs](README.md)

# How Arty Works

```
 Arty Desktop (your PC) ───────LAN─────────┐
 Arty for Android ───LAN or Cloudflare─────┤                       ┌─▶ ArtyEngine (models, GPU)
 Arty for iPhone ────LAN or Cloudflare─────┤                       │
 Arty for Quest (beta) ─▶ voice server ────┼─▶ Brain (:8081) ──────┼─▶ Tool hub: memory, web search, homelab, ...
 Voice assistant ("Hey Arty") ─────────────┤                       │
 Telegram / Discord / WhatsApp bots ───────┘                       └─▶ Arty's PC (VM): browser, Gmail window, terminal
```

Everything talks to the brain through one API ([API.md](API.md)) with the Arty API key. At home the apps
use the brain's LAN address; away from home the phone apps and Arty Desktop go through a Cloudflare tunnel behind Cloudflare Access
([cloudflare.md](cloudflare.md)). Notifications - reminders, briefings, task results, approvals, homelab
alerts - go to **Updates** in the phone and desktop apps. A chat bot you set up also gets the approvals of background
jobs.

The brain and its tool servers send their model requests to the API of [ArtyEngine](https://github.com/drew-codes-things/ArtyEngine)
at `ARTY_ENGINE_URL` (`http://127.0.0.1:11438` unless set). ArtyEngine is Arty's own model engine: it downloads models by name or
from Hugging Face, and its README covers installing it. It runs on an NVIDIA card; its AMD support is untested.
ArtyEngine is a separate repository with a different licence: [PolyForm Strict 1.0.0](https://github.com/drew-codes-things/ArtyEngine/blob/main/LICENSE)
(noncommercial use, no sharing or changed versions), not Arty's Apache 2.0.

## The Fixed Start of a Prompt

Every request starts with the same long set-up text, and after a restart the engine has to read it again. ArtyEngine can keep
that start on disk, already read, and put it back when it loads the model. It does so only for text a program marks as fixed.
With `"mark_fixed_prompt": true` in `brain.json` the brain adds that mark (`fixed_prompt`) and changes nothing else in the request.

It is off by default. What is marked is written to the engine's disk, and the start of a request without tools is shared by
every program that uses the engine. The gain is only a faster first answer after a restart, so it is yours to choose.

The brain asks the engine for its state (`/api/status`) once, before the first mark, and leaves the field out for an engine that
doesn't list `saved_prompts` there. Only one request at a time asks, for at most 3 seconds without a word from the engine,
and the others go on without the mark. An engine that answers with an error is asked again at the next request, one that doesn't
answer after a minute. After changing or updating the engine, restart the brain so that it asks again.

**What is marked**: Arty's one-line stand-in persona or no persona, then `system-prompt.md`, then `safety-prompt.md`. The mark
ends there. An imported style, the tool guide, the app's instructions, memory, the time, files and the chat come after it.
Don't write anything private in those two files if you switch this on.

| Kind of turn | Text | Tools |
|---|---|---|
| Room for other people | marked | marked when the turn has the room's whole list |
| Your chats and background tasks, also with a phone's key, private or in a test, without a persona file | marked | never |
| The same with a persona file | no mark | never |
| Any turn while `assistant_name` is set to another name than Arty | no mark | never |
| A coding agent that brings its own instructions | no mark | never |
| A group chat or a home voice device | no mark, the set-up is too short to be kept | none |
| An online model or a model on another server | no mark | never |

A persona file can hold your name and facts about you, and it is the first thing in the request. A mark always covers the
beginning, so it can't leave the persona out. The one exception is a question about Arty's own instructions: it is sent with the
stand-in persona, so it is marked. That stand-in holds the name in `assistant_name`, so with a character's own name nothing is
marked at all. The tools in your chats follow the words of your message and can name your plugins.

**To use it**: set `mark_fixed_prompt` in the repository's `brain/brain.json`, since a deploy takes that file's value, and switch
on `prompt_on_disk` for the model in the engine's own settings. The engine keeps nothing under 1,024 tokens. For a model whose
template puts the tools before the text it keeps something only when the tools are marked too, which is only in the room.

**To see whether it is used**: `ai-models` on the brain's container says whether the brain marks it, for which loaded models the
engine keeps it, what is saved, when it was last put back and why something wasn't saved.
