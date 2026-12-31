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
ArtyEngine is a separate repository. Since its release 1.0.0 it is under the
[Apache License 2.0](https://github.com/drew-codes-things/ArtyEngine/blob/main/LICENSE), like Arty.

## The Fixed Start of a Prompt

Every request starts with the same long set-up text, and after a restart the engine has to read it again. ArtyEngine can keep
that start on disk, already read, and put it back when it loads the model. It does so only for text a program marks as fixed.
With `"mark_fixed_prompt": true` in `brain.json` the brain adds that mark (`fixed_prompt`). With a persona file it also moves the persona
behind the marked text; without one nothing else in the request changes. Switched off, the request stays as it was.

It is off by default. What is marked is written to the engine's disk, and the start of a request without tools is shared by
every program that uses the engine. The gain is only a faster first answer after a restart, so it is yours to choose.

The brain asks the engine for its state (`/api/status`) once, before the first mark, and leaves the field out for an engine that
doesn't list `saved_prompts` there. Only one request at a time asks, for at most 3 seconds without a word from the engine,
and the others go on without the mark. An engine that answers with an error is asked again at the next request, one that doesn't
answer after a minute. After changing or updating the engine, restart the brain so that it asks again.

**What is marked**: with a persona file, `system-prompt.md`, then `safety-prompt.md`, then the guide of the fixed core tools (the
`always_tools` as shipped, and `use_tools`). If a turn doesn't show all of those tools, the mark ends before the guide. Without a persona
file, and in the room: no persona or Arty's one-line stand-in, then the same two files. The persona, an imported style, other tools, the
app's instructions, memory, the time, files and the chat come after the mark. Don't write anything private in those two files, or in the
descriptions of `tool_groups`, if you switch this on.

| Kind of turn | Text | Tools |
|---|---|---|
| Room for other people | marked | marked when the turn has the room's whole list |
| Your chats and background tasks, also with a phone's key, private or in a test, without a persona file | marked | never |
| The same with a persona file | marked, the persona comes after the mark | marked when the turn shows only the fixed core tools, each exactly as Arty's own server defines it, and no plugin is installed |
| Any turn while `assistant_name` is set to another name than Arty | no mark | never |
| A coding agent that brings its own instructions | no mark | never |
| A group chat or a home voice device | no mark, the set-up is too short to be kept | none |
| An online model or a model on another server | no mark | never |

A persona file can hold your name and facts about you, and a mark always covers the beginning. So with the mark on the persona stands
after the marked text, between two fixed lines: the first says what it may set (name, character, way of talking), the last that every
rule before it still holds. A question about Arty's own instructions gets the stand-in in the same place. In the room the stand-in comes
first and holds the name in `assistant_name`, so with a character's own name nothing is marked at all and the order stays as it was. Other
tools in your chats follow the words of your message and can name your plugins, so a list with any of them is never marked.

**To use it**: set `mark_fixed_prompt` in the repository's `brain/brain.json`, since a deploy takes that file's value, and switch
on `prompt_on_disk` for the model in the engine's own settings. The engine keeps nothing under 1,024 tokens. For a model whose
template puts the tools before the text it keeps something only when the tools are marked too: in the room, and in your chats that show
only the fixed core tools.

**To see whether it is used**: `ai-models` on the brain's container says whether the brain marks it, for which loaded models the
engine keeps it, what is saved, when it was last put back and why something wasn't saved.
