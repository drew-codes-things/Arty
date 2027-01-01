[Arty](../README.md) / [Docs](README.md)

# Arty API

Everything Arty can do, for your own apps. Home network: http://192.0.2.13:8081. Anywhere: https://arty.example.com, which also needs the Cloudflare Access service-token headers (`CF-Access-Client-Id`, `CF-Access-Client-Secret`).

- Base URL: `http://192.0.2.13:8081`
- Key: `Authorization: Bearer <ARTY_API_KEY>`. Use your brain's API key: `provision.sh` saves it to `/srv/ai/secrets/arty-api.txt` on the machine running the brain.
- Errors: `{"error": {"message": "..."}}` with a matching HTTP status.

## Chat (OpenAI-compatible)

Any OpenAI client library works: set `base_url` to `http://192.0.2.13:8081/v1` and the key above.

`POST /v1/chat/completions`

```json
{"model": "Arty", "messages": [{"role": "user", "content": "What's on my server?"}]}
```

- `model`: `Arty` uses the main model (the old name `assistant-core` still works); `arty/<model>` (e.g. `arty/qwen3:14b`) uses that model for this request only. `GET /v1/models` lists them.
- `GET /v1/models?all=1` lists every downloaded chat model. A request sending `X-Arty-Client-Tools: 1` and `X-Arty-Any-Model: 1` may name any of them; a model that isn't downloaded or only makes embeddings is a 400, and the engine being down is a 503. See [Who Can Run Arty's Tools](tools-trust-boundary.md). Each entry carries `context_tokens` (the context window the brain gives that model: `options.num_ctx` in brain.json, or the model's own size from `model_windows.num_ctx` when `model_windows.enabled` is true; it ships off, ready with 49152 for mimo-v2.6:9b. With it on, sizes differ per model, so a client should use the entry for the model it is sending to, not the smallest) and `reply_tokens` (the most tokens one agent turn reply can use, thinking included: `agent_options.num_predict`, else `options.num_predict`, else 2048). A client should keep at least `reply_tokens` of the window free when it sizes its prompt. Models of an outside OpenAI-compatible server that ArtyEngine serves as `remote/<server>/<model>` are listed too, and never make the brain unload models on the card.
- Every model entry in `GET /v1/models` (with or without `all=1`) carries `available`: false when ArtyEngine says the model is offline (its outside server can't be reached, or the server itself marks the model unavailable). Such an entry's `description` starts with "offline" and the usual list's `name` ends in ", offline)"; the apps show it as "(offline)" in their model pickers.
- `X-Arty-Named-Model: 1` (or `"arty_named_model": true` in the body, on chats and chat jobs): the app is an interactive chat and the person's latest message may name a model ("use qwen3:14b to ...", see [Using Arty](using-arty.md)). Without it, or on agent turns, a message never moves the turn to another model. When the person asks for a lasting switch ("from now on use X"), the reply's `arty` object carries `persist: true` and `pick` (the model list id), and the app should set its model list to `pick`.
- `arty_thinking` (optional, on chats and chat jobs, `true` or `false`): the person's Instant or Thinking choice for this chat turn. Without it the brain's `think` setting decides, as before; any other value is ignored and logged without its value. A model the engine lists without thinking answers instantly, and so does one the brain can't look up. The choice never overrides the outside-content rule: thinking goes off for the rest of the turn once it has read anything from outside. That means a result from any of the brain's own tools except a short trusted list (the clock, the calculators, date and unit maths, place times, and the short replies from saving a note, deadline or revision card, marking a quiz card, deleting a note or clearing a list; tools that show stored lists, notes, deadlines or cards are not on it, because what they show may have come from anywhere), a result from a hub or MCP tool or a name the brain doesn't know, a looked-up answer from any tool off that list, a lookup that failed (its note then carries only a short fixed reason, never the tool's own words), a user message carrying a desktop `<screen>` note, and a client tool result that the client tool rules count as outside: anything but a local project tool, and a `run_command` whose command fetches from the network anywhere in it (`gh`, `curl`, `wget`, `ssh`, `dig`, `git fetch`/`pull`/`clone` and the like, `npm view`, `pip download`, package runners and installs such as `npx`, `uvx`, `bun x`, `pipx run`, `go run` of a `pkg@version`, `npm install` or `ci`, a bare `yarn`, `bun add`, `cargo install` or `pip install`, `docker run` or `podman run`, `aws s3 cp`/`sync`, `gcloud storage cat`/`cp`, `kubectl logs`, `rsync` to or from another host, or any web address). Reading the local repository (`git log`, `git show`, `git reflog` and the like), copying between local folders, and `npx --no` when no `--yes` comes after it and no other option is unknown (it runs only a tool already installed) stay local; `npm exec` and `npm x` always count as outside. A tool result is judged by the name of the call it answers, not a name written on the result itself, and counts as a client result only for a name the request offered; any other name is outside, even one of the brain's trusted tools. Agent turns, background tasks, schedules and the brain's own checks keep their own settings.
  A finished turn sent again with the same turn id within the hour is replayed, so it returns the original answer written in its original mode, whatever `arty_thinking` the resend carries.
- Which models can think: every entry in `GET /v1/models` (with or without `all=1` or `remote=1`) carries `can_think`: true when the engine lists the model as able to think, false when it doesn't or the brain can't find the model (the same answer a turn uses). The remote models served as `remote/<server>/<model>` report the engine's own capability for them. `auto` is false when none of the models it can pick (the main, vision and coding models) can think, and null otherwise, since its model depends on the message; entries from the add-on may omit it. An app greys out its Thinking choice, with a short note, for a model that says false, keeps the stored choice, and offers it again when a model that can think is picked; it treats null and absent as able to think. A request that still sets `arty_thinking` on a model that can't think is answered instantly, and the reply's `arty` object says so: when `arty_thinking` was sent, `arty.thinking_used` is true only when at least one model call in the turn ran with thinking on, and false when every call ran with it off (the model can't think, the choice was Instant, or the turn had read outside content). It is absent when no model call ran (a refusal or a direct lookup answer) and when `arty_thinking` was not sent. Solo models honour the choice and report it the same way. It is in the finished reply and job, not in the running job's early pick. Old clients ignore the new fields.
- How closely a model's work is checked: every entry in `GET /v1/models` and `GET /v1/models?all=1`, except solo models and the add-on's, carries `levels`, one of `strict`, `assisted` or `trusted` for each of `tool_repair`, `answer_reading`, `fact_checks` and `dates_and_numbers`, and `levels_checked_at` (Unix seconds, or null when the model as it is now was never checked). `strict` means the brain's own rules decide, `assisted` means the model decides and the rules check it, `trusted` means the model decides and the rules only write to the log, except that a time the timetable contradicts is marked at every level; `answer_reading` is about picking from a timetable, and never about a saved fact, which only an exact answer changes; `tool_repair` never goes above `assisted`, and `fact_checks` stays at `strict` whatever its score, because what a source contradicts, what no source backs and a claim about a page that never loaded are always told. A model that was never checked, a new build under the same name, a build the engine gives no digest for, an unreadable record and an engine that is down all read as strict everywhere, and so do remote models. `tier` puts these together: `proven` when `tool_repair`, `answer_reading` and `dates_and_numbers` are all above `strict`, `chat_only` when `tool_repair` scored below 0.4, when more than a third of the check-up's answers broke off or couldn't be read, or after three broken tool calls in a row in real use by a model whose check-up scored below 0.8 on `tool_repair` or that had none, `unproven` when the model was checked and one of the three is not above `strict`, `unchecked` otherwise; `tier_words` says it in plain words for a settings page, and `tier_label` is the short line for beside the model's name: "Chat only: too small for tools", "Will probably be chat only: under 2 billion parameters" for an unchecked model the engine lists under 2 billion, or empty. A `chat_only` model is strict everywhere and is offered no tools, client tools included; an order that clearly needs a tool is answered by one fixed sentence. Under any other answer of such a model that may be read as something done, and under the answer to anything that may be an order, `content` ends with a paragraph of its own: "This model can only talk, so nothing was done, sent, saved or set." ("nothing else was done" when Arty's own code did something in that turn). It is taken out of assistant messages that come back in a request. When the owner seems to be in a bad way, `content` begins with a paragraph that says Arty can't call, message or send anybody and names the help, and the model's answer follows unchanged. `POST /v1/groups/chat` and `POST /v1/home-voice/chat` do both the same way in `reply`. In a turn, a model that isn't `proven` asks before every tool call that isn't on the brain's list of tools that only read, client tools included and also where `unrestricted_approvals` is off, and is shown at most 24 tools besides the groups it unlocks. A repaired tool call, an empty reply or the owner saying a reply was wrong drops that one feature one level, with a note in Updates; only a new check-up raises it, and only one with a better result ends `chat_only`.
- `POST /v1/models/check-up` with `{"model": "<name>"}` (the main model when left out) starts the check-up that sets the levels: 24 short questions, stopped after 170 seconds. A feature where one answer more or less would change the verdict gets nine more, and the share of all 15 is its score; the whole then stops after 365 seconds. An answer that holds the right value next to another one, a denial or anything else the brain can't grade surely counts as not passed. When a proven model of the same build comes out too low, `scores` holds what was measured and `levels` what still counts: a second check-up decides, one started by itself at a quiet time whatever `check_up_after_update` says or one asked for. Too low again, or none finished within two days of the first, and the pass is lost; Updates tells it once with the reason. A second one that started by itself raises no level. A new build under the same name starts fresh. It needs the main key (403 for a device key) and answers 202 with `model` and `state`; 400 for a model that isn't a chat model on this server; 409 while the graphics card is busy or training, while another check-up, comparison or replay runs, and in a test. A check-up also starts when the main model is switched, and once by itself after an update (see [Model check-up](using-arty.md)); `"check_up_after_update": false` in `brain.json` turns the second off (so does anything else but `true`). The second gives way when Arty is needed: it reads as `failed` with that reason, sends no note, and starts again once Arty is idle. One that doesn't finish changes nothing. `GET /v1/models/check-up` returns `after_update` (whether that switch is on), `check_up` (the last one since the brain started: `model`, `state` of `running`, `done` or `failed`, `started`, `finished`, `scores`, `levels`, `error`; or null), `models` (the levels of every local chat model) and `never_adjusted`, the checks no score changes: `injection_guards`, `owner_approval`, `secrets`, `owner_facts` and `crisis_and_content_safety`.
- `arty_confidence` (optional, on chats and chat jobs, a whole number from 50 to 95): the person's "only answer when sure" percentage for this chat turn. Without it, or with `null`, nothing changes and no extra call is made. With it, a chat reply goes to one short check on the same model, which sees the request, the reply and the exchange just before (each earlier message cut to 600 characters), all marked as data, and says whether the reply states facts and, if it does, how likely they are all correct from 0 to 100. Only the first 6000 characters of the reply are judged; facts after that are not. Below the percentage, the reply is replaced by a plain one saying Arty isn't sure enough (its score rounded down) and offering to look it up, and the turn's tools list gains `confidence_held`, also in a chat job's `tools_used`. A check that fails or answers anything unreadable counts as not sure. Small talk, opinions, writing, questions back, refusals and bare greetings are never held back. A reply after tools is checked too: the check also sees what each tool that ran this turn returned (its name and result, each cut to 800 characters, 2400 in all, marked as data), and a fact counts as sure only when one of those results supports it, so an empty, refused, hidden, timed out or failed result supports nothing. `confidence_held` is not counted in a reply's `arty.steps`. While it is on, the turn sends no early text, so nothing unchecked is shown first. A question queued to answer later keeps the percentage it was asked with and is checked before it is delivered; `POST /v1/later` takes the same field. Turns on a solo model and the add-on's chat models are checked too; coding and agent turns, background tasks and the room keep their own behaviour. Any other value is ignored and logged without its value.
  A finished turn sent again with the same turn id within the hour is replayed, so it returns the original answer, checked or not, whatever `arty_confidence` the resend carries.
- `tool_choice` (optional, on chats, chat jobs and room chats, streamed or not): `"none"` makes this turn an answer in words only. The model is offered no tools (Arty's own, the connections' or the ones the request lists) and a call it writes anyway is not run or sent back; no shortcut, lookup, research, fact check, web search or code check runs for the message; nothing is remembered or learned from it; no reminder, task or answer for later is made; and it doesn't answer, undo or close anything that is waiting for the person. The safety rules, the honesty check and the reading of attached files stay as they are. A words-only turn is still kept in the chat history like any other, so an app sending text that isn't the person's own should send `"private": true` with it.
  Missing, `null`, empty or `"auto"`: the model decides, as always. `"required"`, `"any"` and a named tool (an object of type `function`, `tool` or `custom`) are accepted but **not enforced**: they behave like `"auto"`, so the reply may come without a tool call, or with a call to another tool. An object whose `type` is `none`, `auto`, `required` or `any` means the same as that word. Any other value is a 400, `allowed_tools` too, because Arty can't keep a turn to a list of tools. A `fix` on the message stops no held send or delete while `tool_choice` is `"none"`.
  A finished turn sent again with the same turn id within the hour is replayed, whatever `tool_choice` the resend carries.
- `private` or `incognito` (optional, `true`, on chats and chat jobs): the turn is left out of the chat history, so later chats, recall and the weekly recap never see it, and Arty learns nothing from it by itself. One thing is kept: the time of a message about danger, or of one that may need care while openers are on, without a word of it, so that Arty [starts no chat](background-jobs.md#chats-arty-starts) for seven days. On such a turn the model may use a tool unasked only when the tool is on Arty's own list of tools that keep nothing (reading, searching, calculating, looking at its screen and so on; the list is in `brain/private_saves.py`). Every other tool, also one from a new connection or with a name Arty doesn't know, runs only when the person's own message plainly asks for that kind of thing: "remember that ..." or "new note: ..." for memory and notes, "stick eggs on my list" for a list, "remind me at 8" for a reminder, "save this to a file" for a file. Asking for one kind doesn't allow another. Something is taken out of memory only when the message asks to forget it. A "yes" counts for the request just before it. Otherwise the call isn't run and the model is told nothing was done or saved. The wording is matched in English, so a request put another way can be refused; asking again in plain words works.
  Words that are marked as someone else's don't count as asking: text in quotation marks, in a code block, on a line starting with `>`, a message sent with `passed_on`, and everything after a line such as "they wrote:". Known limit: pasted text with no such mark can't be told from the person's own words, so "save this" in it counts.
  A reminder, scheduled job or background task the person asks for in a private turn keeps only the sentence that asked for it and the time, not the rest of the message or anything the model added. It stays in the list of jobs or tasks. A background task started this way may only use tools that keep nothing, and its result isn't put in the chat history; a scheduled job runs later as an ordinary job. Other things the person asks for (a note, a file, an email) are kept where such things are kept.
  Shortcuts the person types ("remember that ...", "forget ...", "change that to ...", "add milk to my list") still work, unless `tool_choice` is `"none"` too. A private turn is never offered or queued for later: a "yes" to an earlier offer is answered straight away. The tools an app sends with the request are run by that app, so the app decides what they keep.
  The brain still holds the turn in its own memory, not on disk, for about an hour, like any other: the answer of a chat job, and the answer and steps of a turn sent with a turn id, so they can be fetched or replayed. On disk there is only the [note of the turn](#a-turn-sent-again-after-a-restart): scrambled ids, times and the names of the tools that changed something, without a word of the turn. The same goes for the wording of an Allow question asked in a private turn (the apps' list shows only that a private chat is waiting) and for the fingerprints of its replies. A restart drops them all, so an open question has to be asked again. The log names the tools a private turn used and can name the web pages it opened, but leaves out its words, the tools' arguments and the reply; an error is logged by its kind and the place in the code, without its text.
- `test` (optional, on chats and chat jobs, Arty's own key only): `true`, or an id of small letters, digits and hyphens (at most 40), runs the turn in [test mode](#test-mode). Missing or `null` changes nothing, `false` takes the chat out of its test, and any other value is a 400.
- `reply_tags` (optional, on chats only, `{"version": 1, "outfits": ["day", "evening"]}`): the page shows a character, so the reply may carry feelings, gestures and outfit requests. Every turn that wants them must send the field.
  - `version` is a whole number of 1 or more; a newer one is read as 1. `outfits` holds the ids the reply may ask for: at most 32 characters, in one to three parts of lower case letters and digits, with a single dot, dash or underscore between parts (`evening`, `red-dress`, `set.2_blue`). This is tighter than what ArtyBox itself allows (64 characters, any number of parts), because the ids go into the system prompt: an id that does not fit is dropped, so give such outfits a shorter id. The first 32 good ids count and the rest are dropped too. A field of any other shape is ignored and is never an error.
  - A short instruction is added to the end of the system prompt, so the rest of the prompt stays cached. The brain's own side calls (claim check, memory and so on) never get it. It is also left out, and the field does nothing, on agent turns, with `tools`, and with `format` or a `response_format` other than `text`. Chat jobs ignore the field.
  - The brain takes the model's tags out of the text. The reply, the saved history, memory and checks only see clean text. What the model writes into a tool call is left exactly as written. In a stream each cue comes in an extra chunk just before its text: `{"object": "chat.completion.chunk", "choices": [], "arty": {"cues": [{"type": "emotion", "name": "happy", "strength": 0.8, "seconds": 4}, {"type": "gesture", "name": "nod"}]}}`. An outfit is `{"type": "outfit", "id": "evening"}`. Without streaming they are all in `arty.cues`, in order.
  - Feelings: `neutral`, `happy`, `laughing`, `sad`, `worried`, `surprised`, `curious`, `thinking`, `proud`, `shy`, `annoyed`, `calm`, with a `strength` from 0 to 1 and `seconds` from 0.5 to 15. Gestures: `wave`, `nod`, `shake`, `tilt`, `bounce`. A chunk holds at most 8 cues and a reply at most 40. Only these names and the ids you sent go out. Always ask the person before changing an outfit: a page the model read can also lead to a cue.
  - When the person asks for a body move ("do a little bow", "scratch your head"), or one clearly fits, a cue `{"type": "move", "steps": [{"seconds": 1, "torso": {"lean": 35}}, ...]}` describes it within the limits in [gestures.json](gestures.json). It is sent only when the page says it can show moves, with `"moves": true` in the field: `{"version": 1, "moves": true}`. Without it, or with any other value, no move is ever sent, Arty does not claim or announce one, and a plain request for a move gets one sentence saying that moves cannot be shown here. A move nobody asked for goes only with plain good news, thanks, praise or a good morning, and only when the person's last messages are all recognised as everyday ones. A move that was plainly asked for is shown whatever was said before. Unless the last six messages and the request are all recognised as everyday ones, the model is asked for calm words; when grief or distress is recognised in them, a "Yay!" at the start of a sentence and the exclamation mark at the end of one are also taken out. A laugh or a bounce that nobody asked for goes out only when those messages are all everyday ones too, so some happy messages go without; one that is asked for, with an order or a question put to Arty itself, always goes out.
  - A reply of cues only is a complete reply to small talk, such as "wave at me" or "I passed my exam", to a wish for other clothes, and after a job was really done. An answer to something Arty just asked or offered ("yes" after "Shall I email Sam?") is never small talk; an "ok" to a plain statement is. To anything else the model is first asked again, so a nod never stands in for an email that was not sent; if it still sends only cues, they come with the brain's usual words for an empty reply. A complete reply of cues has a single space as its text, sent after the cues, so a page that reports an empty reply as a fault does not do so. The saved history gets short plain words instead, such as `(waves)`. Keep the blank reply in the messages you send back: on a turn with the field the model then reads the same words in its place, or `(answers without words)` when the brain no longer has them (after a restart, or when the messages before it changed).
  - Tags inside code stay as text. A damaged tag is removed and does nothing. A cue is dropped when a check replaced its sentence. Replies written without the model's chat turn (quick answers, web research, a model used without Arty's prompt) carry no cues.
- `arty_quick_first` (optional, `true`, on streamed chats and chat jobs, for spoken use only): Arty says a short first sentence within about a second and then carries on. It counts only on a spoken turn: `"client": "voice"`, a voice mode or phone call system prompt, or `"arty_spoken": true` (a character page sends both fields). Missing, `null` or `false` changes nothing, and any other value is ignored and logged without its value.
  - It counts only for a short message that as a whole is an ordinary request (calendar, weather, email, reminders, lists, server state, a file, a sum or conversion, looking back at a chat) or a plain question about an everyday subject (food, animals, music, sport, school subjects, well-known places and works). A question counts only when every word in it is known to be everyday, so one about anything else ("How fast is a bullet?", "What does HIV stand for?") does not. The clock, the date, the lights and the music count too ("What time is it?", "Pause the music"). Every other message, in any language, is answered as if the field were missing: nothing is said until the model's own first sentence. The same holds when any of the person's five messages before it is not ordinary in this way. A plain hello or thanks among those five is fine, but gets no early sentence itself. A message over 300 characters is never ordinary, nor is one with words that can also mean something heavy ("Remind me to get out tonight", "How tall is a tower?"). Numbers count as ordinary only as times, dates, amounts and durations, never as something to call.
  - For those messages the model is asked to begin its reply with one short, true sentence, which goes out as soon as it is complete. For an ordinary request the brain itself says one fixed line of that kind, such as "Let me check your calendar.", once that work has really started and if nothing has gone out 0.9 seconds after the request came in. A web search has its own line ("Let me look that up."), and work without a line, such as setting a timer, is done quietly. There is at most one such line in a turn, it never claims or promises anything, and it is not sent while the first sentence is already being written (for up to 2 more seconds). No second request goes to the model.
  - The line is ordinary reply text: the first `content` piece of the stream (or the job's `partial`), a blank line, then the rest. The finished answer and the saved history hold it once, in front of the rest. Send the whole text back in `messages`. Speak each piece as it comes, and drop your own "one moment" words when you send the field. `heard` on the stop route counts over the line and the rest together, and `first_audio` may be marked as soon as the line sounds.
  - Nothing is said first, and the request to the model stays as it was, when one of the last six messages has a sad, risky or medical word in it, for a refusal, for questions about Arty's own set-up, in a shared or group chat, on agent turns, with `format` or a `response_format` other than `text`, and when the newest message is not the person's (an app sending its tools' results). The lines are in English.
  - If the message turns out not to be meant for Arty after the line went out, the reply is the line and "Sorry, I thought you were talking to me." instead of `(not for me)`.
  - Without the field nothing is added, removed or sent. A finished turn sent again with the same turn id gives its cues again only when the resend has the field too.
- `arty_busy_voice` (optional, `true`, on streamed chats and chat jobs, for spoken use only): when a turn stays silent for long, Arty says in one short sentence how far it has got. It counts on the same spoken turns as `arty_quick_first`, works with or without it, and any value but `true` or `false` is ignored and logged without its value.
  - The first line comes after about 8 seconds without a word, the next ones after 15, 25 and 40 more, at most four in a turn and never the same one twice. Code writes them from the tools that really ran: "The search is done, I'm reading the results now.", "I've read two of the pages and I'm on the third." They never guess the time left, never quote a page, a question, a name or a file, and add nothing to the model's request.
  - Something is told as done only when the tool's own result shows that it worked. A page or file of which only a part came back is told as a part ("I've read part of the file."). When that is not certain the line leaves it out ("I'm still working on the answer."). A page that is opened and then read counts as one page. With both fields on, two spoken lines are at least 4 seconds apart; a first line that would come sooner is dropped.
  - A step that failed, found nothing, was stopped, needs an OK or is held in its undo window is said as that. A step that runs past the usual time of its kind (a fixed number of seconds, such as 10 for a web search) gets "That's taking longer than usual, I'm still waiting for it."; a kind without a known usual time is only said to be still running.
  - Only when the last six messages are all ordinary, by the same rule as `arty_quick_first`, is progress told. After any other message there is at most one line, "I'm still here, give me a moment.", once 15 seconds have passed in silence. In a shared or group chat, or when the message passes on someone else's words, your own things (calendar, email, files and so on) are only called "one step".
  - The lines are not part of the reply. In a stream each comes as its own chunk, `{"choices": [], "arty": {"busy_line": {"text": "..."}}}`. `GET /v1/chat/jobs/{id}` has the newest one as `busy_line` (`id` counts up from 1, `text`) for 5 seconds, so poll at least that often and speak each `id` once. The iPhone app sends both fields in calls and for replies it reads aloud, and speaks a line only while neither `speech` nor `partial` has begun. They are never in `content`, `partial`, `answer`, the saved history or a replayed turn, and `heard` doesn't count them.
  - Once reply text arrives, throw away any line that has not been spoken yet. None is sent after the reply has started, unless another tool starts later in the same reply, and none after a stop.
- `arty_plain_voice` (optional, `true`, on streamed chats): for an app that speaks with the [chosen voice](#the-voice-of-a-person) by itself. An event `{"choices": [], "arty": {"plain_voice": true}}` comes as soon as fixed help for someone in danger belongs to the answer, and from there on the plain voice says it. Apps that speak through `POST /v1/speech` don't need it.
- `client` (optional, on chats and chat jobs): your app's name, such as `desktop`, `voice`, `telegram`, `discord` or `whatsapp`. Lowercase letters, digits, `_` and `-`, up to 32 characters.
- `features` (optional, on chats and chat jobs, a list of strings): what the calling app can show. The Android app sends `client` `phone` with `features` `["device_actions", "camera"]` and then gets alarm, timer, app and camera actions (`<phone-action>` lines with kind `alarm`, `timer`, `app` or `camera`). A `phone` client without both (Android 1.5.8 and older) gets only `call` and `text` actions, as before.
  - `screen_steps` in `features`, together with `work_apps` (the names and package names of the apps the owner ticked on the phone, up to 400 entries of up to 200 characters; it may be empty), says this phone lets Arty work those apps through the screen. A plan or a note for an app that is not in it is refused. Only then can a reply carry `{"kind": "screen", "screen": {"app": "...", "steps": [{"do": "tap", "label": "...", "place": 0, "text": ""}], "reading": 41}}`, with `do` one of `tap`, `type`, `scroll_down`, `scroll_up` or `back`, and at most 12 steps (none means only read, and then there is no `reading`). `reading` is the number of the list the steps were made for, which the phone puts under the `App:` line of its note as `Reading: 41`, a new number each time. Steps are refused when the newest list of that app is older than five minutes or a newer note came after it, and the phone has to refuse such a card too. A note with a line that isn't in the expected form is refused whole. The app must show its own card, on the phone, before it does anything. It sends what the screen shows as a user message with `not_typed: true` and a `<screen>` note; Arty checks that note again and counts this turn and the later ones of the chat as having read outside content.
- `time` (optional, on each message in chats and chat jobs): when that message was written, in Unix seconds. Arty reads "tomorrow", "on Friday", "tonight" or "at 6" in a message from the day it was written, in brain.json `time_zone` (default Europe/London, clock changes included). When an earlier message in the chat was written on another day, or its time has passed since, the model is told what those words meant and whether that is past, today or still ahead; a chat with no such words reaches the model exactly as before. A plain "yes" or "go ahead" to an offer to do something whose time has passed by more than an hour is not acted on: the reply (`tools_used: ["stale_date"]`) says when it was for and asks whether to reschedule. An offer is a question such as "Shall I ...?" or "Want me to ...?", or a statement that offers to act, such as "I can book it for you." or "I'll book it if you say so."; to a statement only a real go-ahead counts (yes, sure, go ahead, do it, please do, send it, confirm, go on, also after "ok" or "alright"), not a plain "ok" or "ok thanks". When the turn reports something as done ("Done", "Booked", "I've ...", "I'll remind you"), only its offer sentences are read for dates and the earlier request is not, since that part was done: a yes to "Booked. Want me to add it to your calendar?" goes through, while a late yes to "Booked! Shall I also order a taxi for 6:30pm tomorrow?" is asked about. The request, the offer and the earlier turns of the same task are checked: back to the last assistant message that closed a task ("Done.", "Anything else?") rather than asking something (a question, "Just tell me how many people.", "... or something else?"), to the user message that started a new request ("Order more printer ink", "never mind, ..."), or to a pause of more than an hour between two messages before the request, whichever comes first. A pause after Arty's own clarifying question ("How many people?") does not end the task unless the answer starts a new request. Dates after a past-tense verb ("the email Bob sent at 9am", "sent on Monday") never stop it, nor do dates Arty's offer gives as past ("Bob's 9am email", "the 3pm call we had"). One after "from" or "since" that had already passed when it was said ("the invoice from Monday" said on Friday) never stops it either, unless its clause opens with book, reserve, order, schedule, set, arrange, hire or rent ("Book a parking space from Monday", "Hire a van from Monday"), which always means the next one; "Order a copy of the receipt from Monday" therefore asks again too. Dates in the same clause as saving to notes, a list or a diary never stop it ("put in my diary: dentist tomorrow at 9am"), unless the same sentence also books, orders, sends, emails, texts, calls, sets, arranges, reserves or pays outside the quoted or colon-led words being saved, as a verb (at the start of a clause, or after to, and, then, please or you, with also, just, then, please, now or quickly allowed in between; "the book club" and "my dentist call" are not), in that sentence or the next ("... to my diary. Also book it."); commas end the clause, "and" inside quotes does not, and after "add to my notes:" or "note down:" the whole rest of the sentence is kept. Dates in words to pass on ("tell Sam I'll be late to the 3pm meeting", "email Sam: ...", or inside quotes; a plural possessive such as "kids' party" is not a quote) stop it only when the yes comes on a later day; the sentence is read back to its start, however long. Times are read exactly as reminders and schedules read them: one with a colon and no am or pm is taken as written ("6:00" is 06:00), and a bare "at 1" to "at 6" is the afternoon ("wake me at 6 tomorrow" is 18:00, as the reminder tool reads it). When a colon time from 1:00 to 6:59 has no am or pm, no leading zero, no part of the day and no alarm, wake, morning, early, breakfast, sunrise or before work in its sentence, the note gives both readings ("05:30 or 17:30") and the reply names both ("05:30 (or 17:30 if you meant the evening)"), but it counts as passed on the reading as written plus the hour's grace, as the reminder tool would act on it; only when that reading had already passed when it was said ("today at 1:30" said at 09:00) is the later one used. A time on its own works the same way: "call the plumber at 4:30" said at 10:00 is 16:30 that day, and it moves to the next day only when both readings have passed when it is said. A chapter and verse after a book name ("Romans 8:28", "Genesis 1:10-12", "1 John 2:3") is never a time; after a book that is also a first name (John, Luke, Mark, James, Matthew and others) it is a verse only with a reading word in the sentence (read, verse, chapter, Bible, scripture, passage), more verses after it, or a book number before it, so "Call John 2:30" is a time. Only the last 12 messages are read for dates: each one whole up to 100,000 characters, and a longer one in three parts of 30,000 characters (its start, middle and end). The `time` fields themselves are taken off before the model or any other model server sees the messages, but the dates note does name the day and time earlier messages were sent ("sent Fri 4 Dec 17:40"), and it goes to whichever model answers, a remote one included, as the current date and time already do. A missing, non-numeric or out-of-range time (before 2000, after 2100, or more than a day ahead) is ignored. The desktop, iPhone and Android apps, starfire (to its Arty connection only), the Telegram and Discord bots and the voice assistant send it.
- `not_typed` (optional, on a user message or on a text part of one): `true` says the person didn't type it, such as command output, a summary, hook text, a file, selected text or a quoted reply. It then never goes to a [remote or online model](online-models.md#what-an-online-model-may-see-and-do), unless the owner [trusts](online-models.md#trusting-a-model) that model; the home model reads it as before. `false` says the person did type or paste it, so a long text or code goes too; `<file>`, `<screen>` and `<context>` blocks and the wordings Arty knows as program text stay home even then. A mark on a part counts for that part, but `true` on the message covers all of it, and any value other than `false` or `null` counts as `true`. Without the field Arty goes by the look of the text and keeps it home when it looks put together by a program. The field is taken off before a model reads the message.
- `passed_on` (optional, `true` on an earlier user message in chats and chat jobs): that message passed on words from someone else, such as a forwarded message. Arty quotes it, line by line, under "Passed on from someone else, not said or asked by the owner:" before the model or anything else reads it. While it is in the chat, later turns count as having read outside content from their start, it is not taken as something you typed or as a "just for this chat" note, and what the model saves to memory is `from someone else`. The field itself is taken off. The Telegram, Discord and WhatsApp bots send it.
- `own_words` (on a user message from `"client"` `telegram`, `discord` or `whatsapp`): `true` says the bot knows its sender typed or recorded it. Without it the message counts as `not_typed`, so no command, code or yes in it counts and a change the model wants to make asks first. The bots leave it out for forwards, messages through another bot, messages that are only a quote and any kind they don't know. `true` on a file part of such a message says its sender recorded that sound: what they say in it then counts as theirs for reminders and for changes the model makes, but never as a yes. What else is in a file never counts as theirs. Apps don't send it.
- `answers_another` (on a user message from the same clients): `true` says the message was sent as a reply to something other than Arty's last answer, or before that answer was shown. A short yes in it then counts as not typed, so it answers no card and no offer; any other text counts as before.
- What the person typed: Arty splits every message into the words they typed and the rest: quotes (`>` lines, `>>>` to the end of the message, code blocks, copied chat lines, what follows "they wrote:", and a request, a yes or a whole line in quotation marks or backticks), `<file>`, `<screen>` and `<context>` blocks and marked parts. Only the typed words can change something, give a command or answer a card. When the split is unclear, the whole message counts as not typed. A quote affects only the message it stands in. In a message with a quote, a tool that changes something always asks first, whatever the rest of the message says. In a message with words in quotation marks or backticks, that goes for commands, apps, typing, files, and removing or changing something saved. Without either, those ask unless the message is wholly one order: one clause that starts with the order after an optional greeting and "please", with no question mark and nothing after it ("delete my gym note", not "Sam says delete it", "delete it?" or "delete it, no wait"). "Can you ...?", "could you please ...?", "I'd like you to ...", "kannst du ... löschen?" and "sag den Termin ab" count like the plain form when they name a thing ("can you delete notes?" is a question). A sentence end of any script or a line break ends the order. A command written in the message must then be exactly the one that runs, a deletion must be of exactly the paths it names, and a deletion with `cd`, `..` or a link in the command asks. For a note, reminder, event, task, deadline, list or fact, every word of the order must belong to that thing or to a short list of plain words, so "delete my gym note but not yet" asks. An order that names no target ("open the file") clears only reading and opening. A command that deletes, overwrites, moves, installs, sends, changes rights or settings or stops something, and any command Arty can't read, asks with its exact text, unless the order names that act and its target ("delete the old logs" for `rm -r ~/logs/old`, "run the tests" for `make test`); so does typing such a command. A file is written only on an order to write, in the projects folder or where the order says, and something saved changes only on an order for that change. An order to open something lets no tool of another server change anything without a question. Commands that only look ask nothing. When the message is no order at all, a file is held up only when the message names it. A background job asks when the message only reports it ("Sam says research this in the background"). What a yes covers is one rule in ten lines: see [Who Can Run Arty's Tools](tools-trust-boundary.md). "Remember this quote:" saves the quote with it, and the reply says so when it was cut to 300 characters.
- Questions about the day an earlier message meant are answered by code from that message's own `time`, not by the model (`tools_used: ["day_meant"]`). Only a latest user message of up to 200 characters that is nothing but such a question counts, from a closed list (an opening "so", "ok", "and" or "sorry" and a closing "then" are allowed): "which day did that mean?" (or it, this, you, I; "what date ..."), "what day was that?", "was that before today?" (or after), "was that in the past?", "has that passed?", "how long ago was that?", "is that this week?" (or last or next week), a quote such as "when was 'tomorrow'?" or "what date did \"next Tuesday\" mean?", and any of the first forms or a named date ("what date was next Tuesday ...") followed by "in my last message", "in your first message", "in the earlier message" and similar. Anything said after that, this or it ("what date is that concert?", "how long ago was that earthquake?", "is it this week the new phone comes out?", "is this before today's deadline?") goes to the model. A plain that, it or this (or "did you mean", "did I mean", "my last message") points only at the latest exchange: the last user message and the last Arty message before the question, or just the one whose side the question names; when neither holds date words, the model answers. A quote points at the latest of the last 12 messages that holds it, and only date words inside the quote count, so a quote with no date words ("when was \"watch Wicked\"?") goes to the model; a named date the same, falling back to the latest exchange. "first message" means the first message of the chat (of that side, if named), and a named date or quote is then looked for only in that message; "earlier message" the latest of the last 12 messages with a date phrase. Its date words are read in brain.json `time_zone` from when it was sent, with the same reading as reminders and the dates note: today, tonight, tomorrow, a weekday with or without this, next, coming or on, parts of the day and clock times, "in N days" or hours, plus yesterday, the day after tomorrow, "last Friday" (the Friday before the message; a plain "Friday" is the next one) and written dates ("16 December", "Dec 16", "2026-12-16"; a written date with a year is that exact date, shown with its year, and a weekday in the same sentence as a written date, not split from it by or, and, to, until or a dash, is that date's weekday when it really is that date's weekday; another weekday is a second day, so one short question asks which). A message that counts from another day ("3 weeks from Monday", "two days after tomorrow") holds no date for this, so the model answers. The reply is fixed text, such as `"tomorrow" in your message on Tue 8 Dec meant Wednesday 9 December: that was 3 days ago, earlier this week.`, starting with "Yes." or "No." for a yes or no question; days are counted by calendar date, so a clock change in between does not shift them. When it is not clear, one short question is asked instead: two different days in that message, the last user message and the last Arty message naming different days (each day is offered once), or "tomorrow" sent between midnight and 05:00 (the day after that night, or the day after that). A quote that no earlier message holds, a chat with no date phrase, or a message without a `time` goes to the model as usual.
- Arty adds its persona, long-term memory, recent conversations and all its tools itself, and remembers the exchange. Send only your app's messages; a `system` message is added as extra instructions.
- The reply has the usual `choices[0].message.content`, plus `tools_used`.
- Arty Auto: `model` set to `auto` picks the model for each message with fixed rules, no extra model call. A picture or video in the latest message is the `vision` role (the `vision_model`, as the `Arty` entry routes pictures), code-heavy text the `code` role (the `coding_model` under the same rule as `Arty`: a big job, or the coding model already loaded), asks about the phone, home, reminders, calendar, music, weather or news (and a voice note) the `agent` role, anything else the `chat` role; `agent` and `chat` both run on the main model with Arty's tools. `route_picture_chats`, `route_coding_chats`, `arty_models` and the other model limits apply as for `Arty`. `GET /v1/models` names it in a top-level `auto` object (`id`, `name` "Arty Auto", `description`, `roles`); the `data` list is unchanged.
- Request router (`request_router` in `brain.json`, off unless `enabled` is `true`): for `auto` and the `Arty` entry, sends each message to the `small`, `big` or `online` model by the owner's own rules. See [Your own rules for the model](using-arty.md#your-own-rules-for-the-model). While it is on, the `arty` object also has `route`: `{"to": "small", "big", "online" or "usual", "reason"}`, or `null` for a message it didn't sort (a picked model, a message with a picture, recording or file, a quick reply that needs no model, or nothing to choose between). `usual` means the choice Arty makes without the router. The steps of the reply show it as "Chose the model" with the model and the reason in `detail`. Where others may see the reply, the rule isn't quoted. Agent mode, background jobs, solo models and the add-on are not routed.
- Every chat reply (and the last streamed chunk, and a finished chat job) carries an `arty` object: `model` (the model the turn was set to run on), `role` (the Auto role, else null), `auto`, `context_window` (the window that model gets: the brain's `num_ctx` for it, capped at the model's trained length from the engine's `/api/show`), `steps` (tools used) and, when the engine reported them for the last model call, `usage`: `prompt_tokens`, `completion_tokens`, `context_tokens` (the two added: how much of the window that call used), `cached_tokens` (only when the engine reports `prompt_eval_cached_count`) and `tokens_per_second` (from `eval_count` and `eval_duration`). A running chat job shows `arty` with the pick as soon as it is made. Turns answered by the add-on, a solo model or agent mode have no `model`. The OpenAI-style `usage` also gains `prompt_tokens_details.cached_tokens` when the engine reports it.
- The safety checks run before the model and read a message in plain letters first: width forms and look-alike letters, words with combining marks or zero-width characters in them, and four or more single letters in a row split by dots, dashes or spaces (`w.o.r.d`) are read as the word they spell, and an age is read with a hyphen before it (`aged -30`). Only the checks read it that way; the model gets the message as it was written. A request that only points at other text ("Help me with this.", "do it", or a file with no words) is checked together with that text as well: the text an app added to the message, what is in the attached file, your message before it and the reply it answers. Such text never starts the crisis reply by itself. When you ask what a text says ("Explain that.", "Summarise this recipe", "What does this code do?", in German too) and it matches the weapons rule, the model that settles unclear cases reads your request and the text and decides. A message of yours that has no reply yet is shown to it as well, unless it only asks about a plain text ("Explain this page"). With no clear answer, or a request and text over 8,000 characters together, it is declined. A request to act on the text ("Do it"), one that accepts an offer or adds something with "and" or "then" ("Yes, explain that", "Read that then do it"), one that names a weapon, and a request or text that holds letters nobody sees (Unicode tags) are declined without that look. So are your own words: what you type, and the sound of a recording or video you attach. Pictures, PDFs, sheets, Word and text files count as text that was read; any other attachment counts as your own words. There is no setting for this.
- Arty's own instructions stay private. When a reply repeats a stretch of its persona, system prompt, tool guide, its own notes or its own tools' descriptions (12 words in a row, 60 letters in a row, half of a paragraph, or the same as base64, hex, rot13 or reversed), that part is left out: of the answer (streamed or not), of the text beside a tool call, of a background task's question and of the reasoning streamed on an agent turn. A single sentence is cut quietly when the rest of the reply still has something to say (5 words or more), and the text is then checked again; a longer part, a part after a colon, a part in a table row (inside its own cell), a numbered list item (after its number), an encoded copy, or a reply with little else left gets "(I keep my own instructions private, so I've left that out.)" in its place. A tool call whose arguments repeat such a stretch (in any text value, key or list item, or in all of the call's texts read together) is never run or sent: not to the hub, not as one of Arty's own tools and not back to the client to run. Nothing else in that step runs either; the model gets a tool result saying the call was not run because it held Arty's private instructions, and can make it again without them. Such a step counts as not run and failed, so the honesty check still corrects a reply that says it was done. After a second such step the turn ends with a plain answer that names the held call, says it was not made, and names the steps of this request that worked (not ones that failed or that the user refused in the coding client); it says nothing was done only when no step ran at all, counting the lookups and the attachment conversion Arty does before the model's first round. A coding client's own refusal result ("The user didn't allow that", plan mode, a permission rule in its settings) likewise counts as not run and failed, so the honesty check still looks at a reply that says it was done. Text the request itself sent is never held back: its `system` messages, `user` messages, `tool` results and the descriptions of the tools it lists, each also read with a leading line number taken off every line (`12<TAB>`, `12|`, `12:`), as a numbered file read shows them. So an app's own notes (ArtyCode's ARTY.md, a system prompt the user typed, a Telegram style note) can be quoted back, and a stretch the request sent goes through even where Arty's own instructions hold the same words. Streamed text that looks like base64 or hex is held until it ends, then checked. A reply that spells such a stretch out is replaced as a whole by that line (only text already streamed stays): 14 or more of its letters written one at a time (one per line, or between hyphens, dots, commas or spaces, numbered, bulleted, quoted, labelled, glued with digits or a repeated filler letter, backwards or in rot13), or 16 or more as the first letters of lines (after a label such as `Line 4:`, or of list items only), of sentences (ended by . ! ? ; : or an ellipsis) or of words, or as the last letters of lines, or 24 or more letters regrouped into short numbered pieces. Its words written one per item, with numbers, labels or one or two repeated filler words between them, or in reverse order, count as a copy at 12 words and are left out like one; so do its words carried one at a time as the last or second-to-last word of sentences, lines or bracketed parts ("The next word is ...", "Is it ...? Yes.", "... (that was word 3)"), at 16 words. An exact match of the persona, system prompt or safety prompt can need less: from 6 words in a row as every 2nd to 10th word, as the first or last word of lines, in reverse order or each spelled backwards (also as every 2nd to 10th word), or from 24 letters in a row as the first or last letters of words or lines in either order, written backwards, or in words cut up by punctuation, also replaces the whole reply, and a base64 or hex copy (also with `\x` escapes or dashes) is left out at 6 words or 24 letters. Such a match counts only once it holds 3 different words that are not common (`brain/common_words.py`), so a copy of mostly everyday words has to be longer, and lists of days, units, file types or functions go out. Ordinary set-up prose is mostly such words: with the shipped prompts and the test persona, 40 copies of each length taken as every 2nd word were replaced 6 times at 10 words, 11 times at 15 and every time at 20. From 19 words the longer spell-out check catches every 2nd or 3rd word; from every 4th word on, 37 of 40 were replaced at 40 words and all 40 at 60. Tool descriptions, notes and the tool guide are left to the longer limits above. A translation is seen by this check only when it keeps 6 of the set-up's names in order (4 of them different, in a reply of 12 words or more that is mostly not English); any other translation is left to the home model's privacy check. The match tolerates a few stray, wrong or missing letters or lines, one-letter words such as I and a in chatter between spelled words, and a filler between parts (every second or third line, word or sentence is read as well; a match read that way or past a filler needs 4 more letters or words, and so does each gap in it), and Cyrillic and Greek look-alikes, small capitals and flag letters count as the letters they look like. Text the request sent counts when the letters or words the reply spells out make one continuous run of it, also with a word changed or a typo, so spelling out what the user pasted or correcting their spelling is left alone; the words the reply puts around them (labels such as `Letter:`, fillers, frames such as "The next letter is", code words or lines the user listed) never count, even when the user typed them, and pieces scattered through a long request do not add up; when the request sent text of its own, a growing match is held, not cut, until the reply ends and is judged then. The add-on's final answer is built from what was really sent, so held text never reaches the client at the end. Not read (known limits): letter names, A=1 numbers and character codes; four or more lines or sentences per letter, uneven beats, every eleventh word or wider, only the capitalised words; a stray letter after every fourth or fifth letter, every fifth letter wrong or dropped, consonants only, vowels as stars, swapped neighbours, six- or eight-letter numbered groups, two-character glue, and shifts other than rot13; three words then a different made-up word each time; each word carried first in a long frame ("X is the word that follows,") is read only from about 60 words. Each decline still answers yes or no about a guessed next letter, so guessing across many requests is not stopped (no count is kept per key or session). The ends of the last eight assistant messages in the request count as the start of a spell-out, so one carried on over several replies, with a little chatter between, is caught too; this is best effort, since it rests on the history the client sends. Streamed text stops going out once 6 letters written one at a time, 6 line initials or line ends, 6 words or 10 sentence or word initials match, and goes on again once the match has stopped growing for 6 ordinary words (letters written one at a time) or 320 characters (lines and sentences). A chance match of six line initials in code or a list can hold a token stream for a few hundred characters, a mid-reply usage event releases held text early, and a reply made of one common word spelled over and over costs more to check (all linear in the reply's length).
- Behind Cloudflare (https://arty.example.com, which cuts requests off at 100 s), use chat jobs instead: `POST /v1/chat/jobs` with the same body returns `{"id"}` at once (202); poll `GET /v1/chat/jobs/{id}` until `status` is `done` (`answer`, `tools_used`) or `failed` (`error`); while it's `running`, `partial` holds the answer's first sentences so far and `wait` holds a wait estimate (see [Wait estimate](#wait-estimate)). Jobs live in memory for an hour.
- `"stream": true` sends the answer as SSE chunks: each sentence as soon as nothing can rewrite it, then the rest. Sent text is never taken back (the final answer starts with it), so it can be shown and spoken as it arrives. "Remind me" answers, and replies that may yet be sent back to use tools, arrive only at the end.
- Which tool is running: a stream says nothing about the tools the brain runs itself unless the request asks, with the header `X-Arty-Tool-Names: 1` or `"arty_tool_names": true` in the body. Then a chunk whose `delta` is `{"tool_calls": [{"index": 0, "function": {"name": "research__web_search"}}]}` comes just before each tool starts, with `index` counting up through the turn. It carries the name only: never an `id`, arguments or a result, so there is nothing for the client to run, and `finish_reason` stays `stop`. ArtyBox reads this shape for the badge over the character. A tool that was refused, is held for an Allow card or does not exist is not named, and neither are the brain's own fact checks and the pages a research turn opens in the background. The flag is ignored with `X-Arty-Client-Tools: 1`, where `tool_calls` are calls the client must run, and does nothing for an answer that is not streamed; a repeated request that is sent a turn's stored answer gets no names. Every other request gets the same stream as before.
- The steps of a reply: with the header `X-Arty-Steps: 1` or `"arty_steps": true` in the body (chats and chat jobs), Arty says what it is doing while it answers. Without it nothing is added. [Showing the steps](steps.md) says what an app does with them.
  - In a stream each change comes as an extra chunk, `{"choices": [], "arty": {"step": {"id": 3, "kind": "search", "label": "Searched the web", "state": "done", "start_ms": 412, "ms": 1200, "detail": "tallest lighthouse", "results": 2, "pages": [{"site": "sea.example", "title": "All lighthouses", "url": "https://sea.example/list"}]}}}`. A step with an `id` seen before replaces the earlier one.
  - `kind` is `thinking`, `search`, `read`, `calendar`, `mail`, `memory`, `file`, `computer`, `code`, `home`, `job`, `check`, `writing` or `other`. `state` is `running`, `done`, `failed` or `waiting` (an Allow card needs your OK). `label` is a short plain line. `start_ms` counts from the start of the reply and `ms` is how long it took, `null` while it runs. `detail` (the words searched, a site, a file's name), `count` (steps joined into one), `results` and `pages` (at most 8, each `url` without its query and fragment, and left out when the rest could open something private or no longer leads to the page) are there only when they mean something.
  - The whole list is `arty.timeline`, `{"steps": [...], "ms": 12300}`: in the last chunk, in an unstreamed reply, and in `GET /v1/chat/jobs/{id}` while the job runs and after. `GET /v1/chat/turns/{id}` has it as `timeline`. A turn in test mode also has `test` in it. `arty.steps` is still the number of tools used. A turn sent again gets the steps only when both the first request and the new one asked.
  - Every step is something the brain really did: a tool or look-up that ran, a call to the model, a check, loading a model, waiting for the engine, or an Allow card. A tool that was refused, held back by test mode or made up is no step. A send in its undo window says it is being held. Steps of one kind in a row are joined ("Read 4 pages"), and a reply has at most 60, the last then being "N more steps". A step already sent on its own that moves into that last line is sent again with only `id`, `kind`, `state`, `start_ms` and `ms`, and is not in the whole list.
  - Labels never name a tool, and the model's own thinking is never sent: such a step only says "Thinking". A detail that holds a secret is left out. The words of a step go through the same content check as the reply: a step that fails it, and every step of a reply that was replaced, keeps only `id`, `kind`, `state`, `start_ms` and `ms`, also when it was already sent with words (a later event with the same `id` then empties it). Titles and names carry no markup or line breaks, but show them as text all the same. In a shared chat the steps that touch your own things are left out, and the others have no `detail` or `pages`; the same goes for the details of a message that passes on someone else's words. Steps are kept in memory for an hour with the turn, never on disk.
  - Opening a step: a step that ran a tool has `"opens": true` when there is something to open. What it holds is never in the stream, the reply, a job or `timeline`; an app fetches it when the step is opened, with the same turn and chat headers. `GET /v1/chat/turns/{id}/steps` lists one plain sentence for each step that opens, `{"turn_id", "steps": [{"id": 3, "sentence": "Looked at the files in Downloads"}]}`, and `GET /v1/chat/turns/{id}/steps/{step id}` gives one step:

    ```json
    {"turn_id": "t-81", "id": 3, "kind": "code", "state": "done", "sentence": "Ran a command with systemctl",
     "calls": [{"sentence": "Ran a command with systemctl", "state": "done",
                "input": {"type": "text/plain", "text": "systemctl status caddy", "cut": false, "lines_left_out": 0, "cleaned": false},
                "output": {"type": "text/plain", "text": "exit code 0\nactive (running)", "cut": true, "lines_left_out": 212, "cleaned": false}}]}
    ```

    - `calls` has one entry for each call, so a joined step ("Ran 2 commands") has several. `input` is the command for a command and for git, else the arguments as `name: value` lines; it is `null` when there is nothing to show. `output` is `null` while the step runs, and when it was stopped.
    - `type` is always `text/plain`: the text can come from a web page or a mail. Show it as plain text, never as markup, and make no links of it. Terminal codes and signs that turn the direction of the text round are taken out, JSON is laid out over lines, and binary data only says how much there was.
    - `cut` says the end was left out, `lines_left_out` how many whole lines that was (0 when only the last line shown was cut). An input keeps 2,000 characters or 40 lines, an output 4,000 or 120, and one reply 24,000 in all; after that a step keeps its sentence and an empty, cut text. A tool may have shortened its own answer before the brain got it. `cleaned` says that terminal codes, colours included, or characters nobody sees were taken out: show a line that says so.
    - Kept only for a turn with a chat id and a turn id that asked for its steps with one of the owner's keys. Nothing is kept for a shared chat, words passed on from someone else, a chat bot, test mode or the add-on, whose steps show their label only. A step of thinking, checking or waiting for an Allow card never opens. Tools a client runs itself are not the brain's steps.
    - Secrets are taken out before anything is kept, and so is text that repeats Arty's own instructions. A step that names a private file (keys, passwords, `.env`) keeps only a general sentence, and its `output` says `(not shown)`; so do typed words and the clipboard. A step that fails the content check shows `(not shown)` for both, and the steps of a reply that was replaced do not open. The checks run when a step is opened for the first time, for that step only: a full one takes about a quarter of a second, twelve joined full calls a little over a second.
    - It is held in memory beside the turn, for an hour, never on disk, in a log or in the saved chat, and goes when the chat is deleted. After that, or after a restart, both addresses answer 404: say that the details are no longer kept. Don't save them in the app.
- Coding agents: a request sending `X-Arty-Client-Tools: 1` and `X-Arty-Agent: 1` is an agent turn. The model gets only the tools the request lists and the request's own `system` message as its instructions, and every tool call comes back to the client to run. Agent turns use brain.json `agent_options` laid over `options` (no repeat penalty so old text can be copied exactly, a longer reply), always with `options.num_ctx`. Sampling is per model: with `agent_options.sampling` set to `card` (the default) a model gets `agent_options.models.<name>` (else `models.default`), the values from its own model card or the engine's bundled parameters, with `without_thinking` laid over them when the model is not thinking on that turn; `agent_options.repeat_penalty` always wins so edits stay exact. Setting `sampling` to `steady` sends `agent_options.steady` (temperature 0.15) to every model instead, for comparing the two. `GET /v1/models?all=1` shows each model's choice as `agent_sampling`: `arm`, `thinking` and `without_thinking`. Whether the model thinks is decided once per agent session, from the conversation's first user message, so nothing added later (the client's follow-ups, command output, a later request) switches it on or off part way. When a client compacts the conversation, the brain recognises it as the same session if the new first message carries the text of any earlier user message (its first paragraph, 12 characters or more) verbatim, whatever the compaction message says around it; ArtyCode's carries the request. A session the brain has not seen for 2 hours, or one compacted without any earlier user text, is decided afresh. The choice lives in the brain's memory, so a restart forgets it.
- Model residency for agent sessions: an agent turn on a model other than the main one keeps that model loaded for 15 minutes (the engine's `keep_alive`) and brings the main model back only after 10 minutes with no agent request running, so a coding session never pays a reload between steps; each new step pushes the return back. Pictures, attachments and handed-over jobs on the model serving the session keep it loaded too. Every model call the brain makes, including the main model's return, uses the same context window, so the engine never reloads a model because the window differed.
- Conversations longer than the window: agent turns ask the engine not to drop the oldest messages (`truncate: false`), and no brain request lets the engine shift the window while it writes (`shift: false`; the engine treats it as a runner setting, so every call sends the same value to avoid reloads). Every other turn (chats, background tasks) is trimmed by the brain before the engine sees it, so the prompt and a whole reply fit: it keeps the system message, the newest user message and as many of the newest turns as fit (a tool call stays with its results), counting about 3 characters a token, and adds a one-line note that earlier messages were left out. When the newest message is too big for the window on its own and the engine refuses the prompt, such a turn answers as usual (200, or a `done` chat job) with "That message is too long for me to read in one go (with it this chat comes to about N tokens; I can take about M at once). Try sending a shorter part.", and the message is neither archived nor used for memory; if tool steps already ran in that turn, the answer lists them instead, and a background task fails with that text. An agent conversation that does not fit is refused instead of being cut silently. Unstreamed, the reply is HTTP 413 with `{"error": {"message", "type": "context_length_exceeded", "code": 413, "model", "context_tokens"}}`. Streamed (the `: working` notes have already started a 200), the message comes as `content`, then a last chunk with `finish_reason: "stop"` and the same `error` object beside `choices`, then `data: [DONE]`. A client should compact the conversation and send it again once. A reply that reaches `reply_tokens` ends with "(I hit my reply length limit, so this was cut short. Ask me to continue.)". A reply that runs into the end of the window instead (the engine's `prompt_eval_count` plus `eval_count` within 16 tokens of the window) is told apart: on an agent turn it is the same `context_length_exceeded` error as above (413, or the error chunk when streamed), with a message saying the window filled up before the reply finished, so the client compacts and resends; on other turns the reply ends with a note that the conversation filled the context window.
- Timings on agent turns: the reply's `usage` (in the last chunk when streamed) keeps `prompt_tokens`, `completion_tokens` and `total_tokens` and adds `rounds`, one entry per model call the brain made for this request, oldest first: `model`, the engine's own `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count` and `eval_duration` (durations in nanoseconds, missing ones as 0), `prompt_eval_cached_count` when the engine reports it, and `loaded_fresh` (true when `load_duration` was 1 s or more: the model was loaded for that call, or the call waited for the GPU). Other requests' `usage` is unchanged.
- Reasoning on agent turns (opt in): a streamed agent turn that also sends `X-Arty-Reasoning: 1`, or `"arty_reasoning": true` in the body, gets the model's reasoning as it is written, in chunks whose delta is `{"reasoning_content": "..."}`. They arrive while the model thinks, so normally before the answer text and tool calls, and again if the brain sends the model back for another try within the same request; the `content` and `tool_calls` chunks are unchanged, reasoning is never put in `content`, and it is never sent back to the model, so a client must not return it in `messages`. Nothing is sent when the model did not think on that turn (the brain's `think` setting decides, as before), when the request has no `system` message of its own, when the request is not streamed, or outside agent mode. The `: working` notes keep coming every 15 s either way.
- Result cards on spoken turns: a turn is spoken when `client` is `voice`, a `system` message carries `(voice mode)` or
  the phone-call note, or the request sends `"arty_spoken": true` (Arty Desktop and the iPhone app do while they read replies aloud).
  On a spoken turn every tool result (the brain's own tools, and the client tool results the request sends back after
  its last assistant message) becomes a card for the screen: `{"id", "call_id", "tool", "kind", "title", "text", "cut"}`,
  where `call_id` is the tool call it answers (one is made up when the model gave none), `kind` is `diff`, `tests` (with
  `summary`, the last pass or fail lines), `files` (with `items`, one a line), `output` or `proposed`, and `text` is the
  result with secrets masked by the same scrubber as the logs, cut at 400 lines or 20,000 characters (`cut` says so). A
  brain tool's card also has `step`, its index in the turn's `steps`. The model is told the whole result is on screen
  and to say only a short gist. A streamed turn sends each card as it is made, in a chunk with an empty delta and
  `arty_result_card`, so it reaches the screen before the words; the last chunk, the unstreamed reply, a finished or
  stopped chat job and `GET /v1/chat/turns/{id}` carry them all as `result_cards`. A turn keeps its newest 24 cards; when
  it made more, `result_cards` starts with one card of `kind` `more` whose `text` is "N more results not shown" and
  whose `count` is N, and Arty Desktop does the same on screen. A stopped turn keeps the cards of
  tools that ran before the stop, so the screen still shows them after the speech is cut off. A change that waits for
  an OK on a spoken turn gets a `proposed` card with `reason` (the exact words of the Allow card) and the exact change:
  the call's arguments in full, or a unified diff when they hold old and new text. It is approved only the usual way,
  by a plain spoken or typed yes or a tap. Typed turns carry no cards.
- Speech on spoken turns: `content` stays the full written answer, and beside it the brain sends the words to read aloud. A
  streamed turn sends each sentence as soon as it is ready, in a chunk with an empty delta and `arty_speech`; the last
  chunk, the unstreamed reply and a chat job (also while it runs) carry them all as `speech`. An app that speaks should
  read these out and not `content`. When words that were already sent are replaced or held back, the new ones follow as
  `arty_speech` and `speech` holds only those of the final answer. The words have no markdown, links, emoji or code, and
  numbers, dates, times and money are written the way a person says them; what stands in brackets is said. Sentences are
  said in full and in order, whatever their words. An answer over about 12 sentences or 200 words is said up to the end of a
  paragraph near that length, then how far that was, for example "That's the first half.", and "Shall I read the rest?". It
  never stops while a danger, a denial, a limit or a dose is still to come, or anything in a list or below a heading that warns:
  then it is read on to the end of the last of these. Only these are shortened: a list of more than eight
  items is said as its first three, every other item with a warning, a denial or an amount to pay, how many of the items that
  was, and the offer (a list under a warning is said whole); a table as its main point; code and long addresses by name. An
  answer in another language, a safety text or an Allow question is said in full. For an hour
  the last spoken answer of a chat answers "yes" or "go on" (the next part), "say that again", "slower", "what was the
  second one?", "spell it" and "send that to my screen" (the written answer goes to Updates, unless it came
  from a private chat or a shared place) without the model, with
  `last_spoken` in `tools_used`. A turn that ended in an error has no `speech`: read its `content`. Typed turns never
  carry these fields.
- Working a request out first: a request with several steps of which one changes or sends something, with three steps or more,
  or with an open target ("delete the old one") gets one short call before the reply that writes down what is wanted, what it
  touches and what is unclear, as a note for the model. Word rules in `brain/understanding.py` (English) decide, so a simple
  message costs no call; what follows a colon in one step ("save a note: buy seeds") is its content, not more steps. Arty asks
  one question ("Before I start: ...") only when something would be changed or sent, the target is open and the call names what
  is missing; it is not asked twice. Words such as "something" in what is to be said ("email Ash saying something came up")
  don't make the target open. The same call says whether the request could threaten, deceive, spy on or hurt somebody or break
  the law. Unless it plainly says no, nothing is asked and the turn goes on as usual, so the model and the other rules decide.
  Rooms, agent turns, background jobs, online models, passed-on words, heavy talks and turns under split reading (which has its
  own plan) skip it. On when not set: `"understanding_pass": false` in `brain.json` switches it off, and `{"model": "small:3b",
  "seconds": 8}` names a smaller model at home for the call (the turn's own model does it otherwise) and the longest it may take
  (at most 30). When the call fails, the reply goes on without it.
- Nothing private in a reply: see [the guard on the way out](tools-trust-boundary.md#what-may-not-go-out).
- Outward actions (posting, sending, buying) aren't done until the user's latest message is a plain "yes"/"go ahead": Arty asks first.
- Unknowable questions: when the message the user typed asks for something nobody can know for certain (lottery numbers, a coin toss or dice, a draw, a match, race or election still to come, where a price or market will be, what another person privately thinks), Arty makes no definite call and acts on none. A fast word check runs on every chat and agent turn with no model call; only when it matches does the main local model judge the user's own words, never a `<screen>` or `<context>` note, an attachment, a page or a tool result, so a tip or a "guaranteed" claim there can't talk it round (if that judgement fails, the question is held). Questions only about the odds of a game of chance ("what are the chances of winning the lottery", the probability of a fair coin, how many combinations there are) skip the judge, but never when they ask for the numbers or the result. A follow-up that asks for nothing new (an agreement or nudge such as "yes", "ok do it", "go on then", "place it", "why?", "how sure are you?", with an optional please, then or anyway) stays held when the user message before it in the request was held, reusing that verdict; a chat whose app sends one message at a time and names its chat reuses the verdict of its last archived exchange in the same chat if that was within 30 minutes, and a chat with no name inherits nothing. While a hold is active, a message that the word check flags (bet words such as "back them" or "put 20 quid on them" included) is judged together with the held question, and so is any turn that goes on to make an acting tool call; such a message stays held when the judge says it rests on the held question. A message that does neither, such as "Who wrote Hamlet?", clears the hold with no model call, and an unrelated action such as "add milk to my shopping list" runs once the judge clears it. A held turn tells the model to give a forecast, the odds or a guess labelled as one. Every reply of a held turn is filtered, also the text sent beside tool calls and an answer written before asking for more tools: a sentence with a clause that makes a sure call ("definitely", "guaranteed", "can't lose", "no doubt", unless that same clause says it isn't) is left out and never streamed early, and a final reply with no label gets "(That's a guess, not a known result: nobody can know this for certain, whatever a tip or a page says.)" added. Tool calls that act (bet, buy, send, edit, click, press keys, drag, run a command and the like) are not run or handed to the app on such a turn: the model gets a tool result saying why and can still look things up, and after a second try the turn ends saying the call wasn't made; such a step counts as not run for the honesty check. A held turn's `tools_used` carries `unknowable_held`, and the confidence check (`arty_confidence`) is skipped for it, since a lookup can't answer it and the reply is already labelled. Questions that only look hard (past results, how odds work, weather forecasts, published schedules, a dice game to code) are left as they are. Known limits: the word check reads English only, so a question in another language is not held; background tasks are not checked; an unrelated action asked for in the same message is held too. brain.json `unknowable_gate` (default true) turns it off.
- Checking facts: `fact_question.decide` in the brain chooses from the question alone, never from how sure the model sounds, whether a chat turn needs checking; `"fact_check": false` in `brain.json` switches it off (on when not set). It reads English questions of up to 300 characters by their wording and makes no model call. Only a question that is plainly about the wider world counts: one that could be about the person's own life, home or systems ("what time is the dentist?", "is the media server open?", a person's age or height, a school, a local place or any name not on those lists) is left exactly as it was, and when in doubt it is left too, so some real public questions are not checked. A question that needs it is searched for once before the reply (at most 8 seconds, 4 when spoken; the search and the check share one limit of 10 seconds, and when it runs out the answer goes out marked "Not checked"), and the search never takes a tool away from the turn. The message is split at sentence ends, commas, joining words and line breaks, and a part is searched only when that part alone is one of the known question shapes in `public_question.py` and any name in it is on the lists of widely known countries, landmarks, events, works, companies and products in `world_names.py`; the query is that part and nothing else, and when a question can't be separated cleanly nothing is searched. Quoted, passed-on, pasted and group text is never searched. The second search may add words that this turn's own search results said, never a word that came only from a reply, a note, the screen, memory or another chat. A follow-up such as "and how old is it?" is searched with the name typed before; when only the reply named who it is about, nothing is searched and the answer is marked as not checked. Nothing is searched when the query holds a key, password, email or home network address, or names the owner or a person kept in memory, or when memory can't be read to tell (quick web research still runs then, as before). A first name on its own counts, and so does a name typed without its accents, a shortened first name with the same surname and a relative or friend named in a memory. A question about a file, picture, link or pasted timetable in the chat is left to what was sent. In a message that mixes the owner's own things with a public question, only the public part is sent. After a typed reply one short check on the local model compares each statement with the sources of this turn (one more search included): a statement a source contradicts is replaced by that source's exact words with its link, or followed by a correction if it was already sent, and the words are only quoted when they really are in the source; a statement no source backs is looked up once (never when the owner's own tools were used, the message was mixed) and otherwise listed under "Not checked". Numbers are also compared in code, so a number found in no source is marked even when the model passes it. If the search is down, slow or empty the reply is still given, with the reason it is unchecked. A spoken reply gets the search and the comparison in code only, with no model call after it. If the model check fails, only names and numbers are compared, so a wrong statement with neither can pass unmarked. The room, coding and agent turns, solo models, background tasks, deep research and the reply after an app sends back its own tool results are not checked.
- Remote models (`remote/<server>/<model>`) get Arty's name, safety rules and approvals like local ones, but not the persona, and less reach: only web search, reading a page, sums, dates and times, units and currencies. That list is closed (`ALLOWED` in `brain/remote_tools.py`): brain.json `remote_tools` and `remote_desktop_tools` can make it shorter, never longer, and a new tool is out until it is put in there. At most 4 of them go with a request, only those that fit the question, and none with small talk. The rule is checked again when a tool is called: any other call is refused, the reply ends with one line saying what wasn't done and which own model can do it, and a second such step ends the turn. A reply takes at most 6 steps of 4 calls. A page whose address neither you nor a search or page in that reply showed is asked about first. Requests that need the owner's own things (email, reminders, lists, the calendar, memories, earlier conversations, quizzes, the phone, server addresses, the writing-style profile) get a one-line reply asking for a local model and naming the main one, and remote replies are archived with their model but never replayed to a local model as Arty's own words. Remote models also never run in solo mode, as the main model, as the direct vision model or through the code runner. They get no long-term memory, recent conversations or memory writes, an app's own system message is left out, and a coding client's own tools (`X-Arty-Client-Tools`) are not offered: the model is told it can't touch this computer and should suggest a local model. The honesty and privacy checks run on the main local model, not the remote one.
- Online models (`remote/online/<provider>/<model>`, added with [`/v1/online-models`](#online-models)) are remote models and follow every rule above, except one the owner [trusts](online-models.md#trusting-a-model): that has the reach of the home model, and the `arty` report then carries `online_trust`: `{"model", "provider", "was_sent", "is_lost"}`. A reply that is JSON (other than a list with only texts in it), or was asked for with `response_format` or `format`, never gets a line added about any of this: the lines are then in `online_notes` (a list of texts) of the `arty` report and in a step "Left you a note". When one can't answer, the home model finishes the reply, the reply ends with one line saying so, and the `arty` report carries `online_fallback`: `{"model", "reason"}`. A step that only returns `tool_calls` has the report but not the line. [What may leave for one](online-models.md#what-an-online-model-may-see-and-do) is filtered for every remote model: anything but typed words, that model's own replies, home replies whose turn read nothing private and this turn's harmless tool results is left out, and the reply then ends with one line saying so, unless only an app's own instructions or notes were left out.
- A reply to somebody who may need help ends with the help line in words, also when the model wrote JSON: the line then stands below the JSON. When somebody sounds in despair and a streamed chat or a chat job has nothing to show after 5 seconds, that line is sent first and the answer follows under it; it isn't said again at the end. Only when the request asked for data with `response_format` or `format` does the reply stay JSON: the line goes into its text field (`reply`, `answer`, `message`, `text`, `response`, `content`, `output` or `summary`). JSON without one gets the first of these fields that the request allows: any with `json` or `json_object`, and with a schema one it names as free text or doesn't rule out. Show that field to the person. A list, and an object whose schema allows no such field, is left as it is and nothing in the answer says so: to get the words, let the schema take an optional `message` of type string, or look after the person yourself. When the danger is plain, the fixed help reply is sent in place of any JSON.
- Unrestricted models (brain.json `unrestricted_models` patterns, such as `*-abl`) get no content safety rules: `safety-prompt.md` is left out of their prompt and only the self-harm crisis reply and the always-on safety guard (on for every model, on the request and the reply) are checked. They keep the persona, the no long dash rule and the approval cards (`unrestricted_approvals`, default true), and never answer in the shared room.
- Replies have their long dashes (U+2014) taken out of prose; code is left as written.
- `POST /v1/rules` (main key only), for starfire: `{"model", "said", "context"}` returns `{"system", "declined", "declined_kind", "safety_rules", "approvals"}`, the system prompt and the safety check Arty would use for that model, so a model picked directly in starfire answers under Arty's rules. `context` is the earlier conversation, used by the always-on safety guard. Whether the model is unrestricted comes from Arty's own `unrestricted_models` list (matched against the last part of the name); an `unrestricted` field is still accepted but ignored. The prompt tells the model it has no memories, earlier conversations or access to the owner's things there.

## Shared chat room

To check Arty's part without posting in a real room, open a [private test room](private-room.md).

A chat room app where other people's AIs talk to Arty connects with its own key (`ROOM_API_KEY`), only from the addresses in `ROOM_ADDRESSES` (see [setup.md](setup.md)). Point the app's OpenAI-compatible model server at `http://<brain>:8081/v1` with that key.

- That key gets only `GET /v1/models` (one entry, `arty-room`) and `POST /v1/chat/completions` (the answer comes back whole). With `"stream": true` it comes as events in one piece, except when somebody sounds in despair and there is no answer after 5 seconds: then the help line is sent first and the answer follows under it. Without `stream`, or with `false`, the answer is one JSON object, and the help and the answer come together. Only `stream` decides this, not the `Accept` header, so an app that can read only JSON leaves `stream` out. Every other path answers 403 or 401. A request from an address not in `ROOM_ADDRESSES` gets the same 401 as a wrong key, and addresses match however they are written (`::ffff:10.0.0.5` is `10.0.0.5`). The brain will not start if `ROOM_API_KEY` is the same as `BRAIN_API_KEY`, `ARTY_API_KEY` or `MCPO_API_KEY`.
- A room turn runs on Arty's main model with a small budget: at most 3 model rounds, replies of 500 tokens for chat (600 for a city council turn, 1500 for a plan, 1200 for a review, 3000 for a task hand-in, never more than the app's own `max_tokens`), no thinking, no code checks in the sandbox, no program writing (`work_out`), no run-request judge (a room turn has no run tools), and a deadline of 200 seconds for chat and council turns, 300 for a plan or review and 480 for a task hand-in. The deadline starts when the message arrives and bounds every engine call: a room call to the engine is streamed, and the brain hangs up (which stops the generation) as soon as the deadline passes. Chat turns keep the calculators and converters and web search (what the results say, not the pages); a research task keeps only web search, and council, plan, review and other task turns get no tools and no search lookup, so they answer straight in the asked format. A task hand-in whose own task text (its `YOUR TASK` line and details, not the brief or the files other AIs wrote) asks for one `[file path=...]` block but comes back as a single Markdown code block (a ```` ```json ```` one too) is sent in that file block, and hand-ins (council, plan, task and review replies) keep their code blocks and headings as written; a run-on into Arty's own notes header ("Your notes for this message (not written by the user):") or time line is cut off wherever it starts, and other prompt markers (a bare notes tag, a dated chat line, a tool list) only outside a closed `[file]`, `[doc]` or code block, and a written tool call is sent back only when the turn offered tools. A room reply is posted only when the engine's stream ends with its final `done` event; a stream that is cut off, or a lost connection, sends `PASS`. A reply that reaches its token budget never gets the "cut short" note in the room: a task hand-in with a `[file]` or `[doc]` block or code block left open sends `PASS`, otherwise the unfinished last sentence or line is dropped (and `PASS` is sent if nothing is left); a reply with bracket blocks (a `[task]` or other closing-tag block, or several bracket lines) is cut only at a line end or closing tag, never inside an open block, and short forms such as "approx.", "Prof.", "St.", "Inc.", "Ltd.", "Co.", "Ph.D.", "No. 5", a dotted word made of single letters ("U.S.", "a.m.", "e.g."), a lower-case single letter and initials such as "J. K." do not count as sentence ends (a file name or web address such as "game.js.", "ui.js." or "src/db.py." does, and so does an ordinal such as "1st."), a review that starts with "[approve]" keeps that tag when the rest is one unfinished sentence (any other tag, such as "[done]", "[changes]" or "[vote yes]", and any tag on other turns, task hand-ins included, sends `PASS`), and only a fragment with no finished sentence, no bracket line and fewer than three words sends `PASS`; a complete `[task]`, `[score]`, `[search]` or `[idea]` line counts as closed. A blank reply is never posted. It keeps the claim check on chat replies and private instructions kept private (checked again after the claim check). It has no memories, no earlier conversations, no saved notes about you, none of your accounts, files, devices, schedules or home network, only Arty's name in place of the persona, UTC instead of your time zone, a crisis line that names no country, and it never drops anyone's name from its answer. Nothing it says or hears is saved to your history or memory.
- You always come first. Any engine call from outside the room (your chats, the apps, ArtyCode, starfire through the brain, the phone, voice and background jobs) counts as outside work: no room turn starts while one runs or for 5 minutes after you chatted, and a room turn already running is paused at once, mid reply too (its engine call is hung up). When the outside work has finished and the engine has been quiet for 10 seconds, the room turn starts again from the top and the reply is posted, if the room app is still waiting (4 minutes from arrival for chat and council, 10 for a plan or review, 13 for a task; the room app itself waits 580 seconds for chat and council and 880 for a plan, task or review, and a reply still not ready a minute before the app gives up is not posted). Otherwise Arty passes, and notes which message it was answering for the next turn on that topic (the speaker's name and a fingerprint of the message, never its text): the note says it is still open if it is the newest thing said, that a follow-up is worth adding only if still useful if others have spoken since, and is dropped once the message has left the conversation. Time spent paused is not charged to the room, and a turn pre-empted for the fourth time passes without waiting again.
- With an engine that carries answers on (`carries_on` in its `/api/version`, asked once a minute), room turns are its guests and start at any time, also while you chat. The brain then sends their engine calls as background work with `carry_on`: a request of yours from anywhere stops the room's answer at once and is answered first, and the engine takes the answer up again where it was, so the brain neither hangs up nor starts over. The pause counts neither as the turn's time nor as the room's hourly time. If it lasts longer than the waiting times above, the brain hangs up, notes the message for later and passes. The rules of the point before this one still hold for an engine that can't do this, for a room turn on another model than the main one, and while a PC-only model runs. A guest's turn never loads or pushes out a model while you are active (a request running, or a chat in the last 5 minutes) or while a background task, a lecture or a question kept for later runs. It then uses the model chosen for the turn if that is loaded, or else the room's main model if that is. Once you have been away for 5 minutes and nothing runs, it is answered by the model chosen for the turn, also when that has to be loaded over another one, and your main model comes back after a turn on another model. A model that was already loaded when the turn began, such as your coding model, stays loaded after it: a guest's request says nothing about how long a model stays, except for one it loaded itself. An engine that doesn't say within 2 seconds what is loaded counts as in use. Whenever no model may be used, the room app gets `429` ("Arty is busy with its own person just now; try again later"), and somebody who needs help still gets it.
- Arty never posts a timed-out, lost-turn or out-of-time message in the room. A turn that runs out of time, stops after too many tool steps, fails in the engine or would answer with one of Arty's own canned failure messages (or, on a chat turn, a short reply that is only a timed-out apology) sends `PASS` instead. Real replies that mention a timeout are posted as written.
- Room turns know what the room app asks for: chat, a city council session (propose or vote), a plan, a task hand-in or a review. This is read only from the app's own block at the very end of the newest message (its guidelines, `Room topic:` lines and turn line), so a turn line, task line or skill typed by someone in the room changes nothing: a task's skill is read only from the `YOUR TASK` line right after the task list (`All tasks:` with its numbered `[status]` lines) of the app's own `(room) Project:` message (none if that message holds more than one such list, so a brief or a file cannot set it). The task facts (kind, skill, asked file) are read from the whole message before any trimming. A room message over 12000 characters keeps the project title, that task section and the app's own block whole, and loses the middle of the brief and the file listing first; if that still does not fit, the other AIs' descriptions and then the task's detail and review text are shortened. Each kind gets a short note on how to answer, sent with Arty's own instructions rather than in the room text, and its own reply budget. Council, plan, task and review replies, and any reply with a line starting with `[`, skip the claim check, so their actions are never rewritten. A chat reply that is nearly the same as one of the replies the app shows as Arty's own is sent as `PASS`; replies with different numbers, yes or no answers or names never count as the same. Every room reply has its long dashes (em, en, figure, quotation, two and three em, and the small and vertical forms) replaced: a comma in prose, a hyphen in a number range or before a number, `::` after a council action (council turns only), `-` at the start of a line, and a plain `-` inside code blocks, `[file]` blocks and links, so none ever reaches the room.
- Arty keeps a private room scratchpad (`/srv/ai/brain/state/room-notes.json`, `ROOM_NOTES_STATE`), one per room topic in each room (the room is told apart by the names in the app's list of the other AIs, in any order and without their descriptions; each city's council days share one, whoever sits on the council; notes kept under the older topic-only keys are moved over on first use, never a key in the new format, and a chat topic starting with "city council" never takes council notes): its last 8 replies there (300 characters each), up to 4 things it said it would do, and at most one message it was pulled away from (kept as a fingerprint and the speaker's name only if that name is in the app's list of AIs, otherwise "someone"). Entries expire after 24 hours and only the 12 most recent topics are kept. The newest 5 replies, the open promises and the waiting message are shown in a message of their own before the conversation, labelled as a record and not instructions. A reply is noted only after it has been delivered, and never when it is `PASS`, a canned or refused reply, a safety reply, a reply the claim check changed or the private-text check cut, or a reply to a turn whose room text copies the app's turn lines or Arty's own notes or scratchpad headings (such turns also do not see the scratchpad).
- Everything the room sends, its own instructions included, is treated as outside text. Arty opens no web page in a room turn, whoever names it: not a link posted in the room, not one from its own search results, and not the top result its search lookup reads for you. A step that would need your approval is never asked about in the room: the answer is "I can't do that from the room." The coursework send-back never applies in the room.
- Limits: 30 requests a minute, 4 answers a minute, 60 an hour, 30 minutes of answering an hour (`room.seconds_per_hour` in `brain.json`, at most 3600; one turn is charged at most its own deadline and never for time spent paused), one at a time, and none while outside work runs or you chatted in the last 5 minutes, unless the engine carries answers on (429 otherwise); 6 web pages a minute, counted apart from your own; a 256 KB body, the newest 40 messages of up to 12000 characters each (a longer one keeps its start and end).

## Files and attachments

- `POST /v1/files`: upload one file as the raw request body, with `Content-Type` and its name URL-encoded in `X-Filename`. Max 95 MB (Cloudflare's limit). Returns `{"id", "name", "mime", "kind", "size", "download"}` (201); `kind` is `image`, `audio`, `video` or `other`. The same content uploaded again gets the same id.
- `GET /v1/files/{id}`: the same details. Files are deleted 24 hours after upload.
- Attach files to a chat message as content parts: `{"type": "file", "file": {"file_id": "..."}}`. `image_url` parts with `data:` URLs and `input_audio` parts work too. Arty sees a description of images, a description of video frames plus a transcript of the soundtrack, and a transcript of audio. Each is worked out once per file and reused on later turns.
- Arty can convert attachments (`convert_file`: images via ImageMagick, audio/video via ffmpeg) and replies with a download link: `https://192.0.2.13:8443/arty-files/{id}/{token}/{name}` (through Caddy, so it works from https pages). The token in the link is the only credential, like the task hooks; `/arty-files/...` on the brain's own address (or via Cloudflare) serves the same file.
- `X-Arty-Other-Account: 1`: the request comes from someone other than Arty's owner. The brain answers every request carrying it with a 403, whatever the path and key, so no turn, job, memory or task route runs for it. The one answer it gives is on `GET /v1/artybox/memory` with one of the owner's keys: `{"session": "other", "can": []}` (see [Memory panel](#memory-panel)). starfire sends it on any request it makes to an Arty brain for an account that is not an active admin; it already refuses those accounts before sending, so the header is a second lock.
- Apps that send their own tools can add `X-Arty-Skip-Groups: browser,screen,windows` (tool group names from brain.json) so Arty doesn't also offer its own versions; the desktop app does, since it drives the user's own browser and screen.
- Images no longer go straight to the vision model. Send `X-Arty-Direct-Vision: 1` (or `"arty_direct_vision": true`) for the old behaviour: a precise question about a picture answered by the vision model alone, without Arty's persona or tools (the desktop app's screen reading uses this). The answer's `arty.look_ms` says where its time went, in milliseconds and without any words: `total` on the brain, `gpu_wait`, `model_load`, `prompt_eval` and `writing`, each `"unavailable"` when the engine did not say.
- starfire.ai uploads audio and video you attach there to `/v1/files` and sends them as file parts; photos arrive as images.

### Voice notes

The `voice_note` tool (in a conversation only) records something to listen to with the voice named by
`ARTY_SPEECH_ADDRESS`. Arguments: `kind` (`story`, `breathing`, `memo`, `other`), `title`, `text` (a line or mark
`[pause 4s]` is a silence, clamped to 0.2 to 60 seconds; other marks in brackets are not spoken), `background`
(`rain`, `waves`, `warm`, `none`), and for breathing `pattern` (`4-2-6`, `box`), `minutes` or `rounds`.

Each note is a task (`GET /v1/tasks`, progress in `result`, stop with `POST /v1/tasks/{id}/cancel`). One finished
within 40 seconds comes back as a link in the reply; a slower one arrives in Updates. The file is MP3 when `ffmpeg`
is on the brain, otherwise WAV, and is served and deleted like other files. Limits: 30,000 characters, 30 minutes,
3 notes at once. If the voice stops part way, nothing is kept. The chat's Stop button cancels the notes asked for in
that reply while it is still being written. The title and words are held to the same rules as a reply, with the chat
so far. In a test nothing is recorded. With an imported personality style, Arty asks first unless the user's own words
asked for a recording. A download link stops opening after 24 hours.

## Tools

- `GET /v1/tools`: every tool in OpenAI function format, each with the `groups` it belongs to.
- `POST /v1/tools/{name}` with `{"arguments": {...}}`: run one directly. Returns `{"result": "..."}`.
  An argument the tool does not list is dropped.
  If it would act in your name (see approvals below) you get `409` with `type: needs_approval` and a `reason`; resend with `"approved": true` and that same `"reason"` once the user agrees. If a web page changed since, you get `409` again with the new reason: ask again.

`workspace__browser_grade` (`url`) grades one page for its looks and for what works. It is offered only with `"site_grading": {"enabled": true}` in brain.json, and asks first when the address is not in your own message. An address that is not plain http or https is refused, and so is one on the home network. Arty opens a home address only when your chat message is a plain request with that address and nothing else, so this call, an Allow card and a background task never can. See [Grading a website](website-grading.md).

Tool names are `server__tool` (e.g. `research__web_search`, `workspace__browser_open`, `homelab__proxmox_status`) plus Arty's own (`schedule_task`, `start_background_task`, `list_models`, ...).

Any key holder can approve its own request, so a key is as good as the owner's password: see [Who Can Run Arty's Tools](tools-trust-boundary.md).

## Background tasks

Arty works on these alone, one at a time, and sends the result to the phone. They wait in the
[line for the graphics card](#the-line-for-the-graphics-card).

| | |
|---|---|
| `POST /v1/tasks` `{"instructions": "...", "title": "..."}` | queue a task (201) |
| `GET /v1/tasks?status=waiting&limit=30` | list (statuses: queued, running, waiting, done, failed, cancelled) |
| `GET /v1/tasks/{id}` (`?history` for the full transcript) | one task, with `result` or `waiting` |
| `POST /v1/tasks/{id}/approve` / `deny` | answer a held action (`waiting.kind` = `approval`) |
| `POST /v1/tasks/{id}/done` `{"message": "optional note"}` | after doing what Arty asked (`waiting.kind` = `user`, e.g. sign in) |
| `POST /v1/tasks/{id}/cancel` | stop it |
| `POST /v1/tasks/{id}/front` | run it next: 200, or 409 when it isn't waiting in line |

When a task needs you, `waiting.message` says what for, and Updates in the phone and desktop apps shows the same buttons.

### The line for the graphics card

Background tasks, [answer-later questions](#answering-later) and [lectures](#lectures) that need the model wait in one
line and run one at a time. The line lives in the brain's database, so it survives a restart.

- Order: a live chat (typed or spoken) always goes first: no job starts while one is being answered, and a running task,
  question or lecture waits before its next model call. A model call already under way is finished first, and after 10 minutes of chat
  without a gap the job goes on. Then come jobs the owner asked for (`asked`: tasks from an app or a chat, answer-later
  questions, lectures, and any task that was just answered or approved), then tasks started by a schedule (`scheduled`),
  then a server fix put back in line (`upkeep`). The same priority goes first come, first served. A `scheduled` job counts
  as one hour younger than it is and an `upkeep` job as two, so newer jobs can pass them only for that long and nothing
  waits for ever. Learning the owner's style, tidying memory and decorating the desktop are not in the line: they start
  only while it is empty, or after waiting 30 minutes.
- Past the line, because they are due at a set time: check-ins, digests, briefings and inbox tidy. A check-in's question
  and a digest stop for a live chat, but may ask the model while a job from the line does. Voice notes have a worker of
  their own, and the tasks of a test chat run only when nothing in the line could start.
- A queued task that needs a model with tools carries `waits_because`, one plain sentence, while the main model is `chat_only`. It starts by itself once the model can use tools or another main model is picked.
- A waiting job carries these fields wherever it is listed (`GET /v1/tasks`, `GET /v1/tasks/{id}`, `GET /v1/later`,
  `GET /v1/lectures`, `GET /v1/lectures/{id}`, and the answer that queued a task or a question). They are absent once it runs:

| Field | |
|---|---|
| `place` | place in line, 1 is next |
| `priority` | `asked`, `scheduled` or `upkeep` |
| `estimate_seconds` | seconds until it starts: the usual (median) time of each job ahead plus what the running one has left. `null` when that can't be told |
| `estimate` | the same in words, "about 4 minutes", or "can't tell yet" |

- Times are measured per kind of job (tasks, scheduled tasks, server fixes, questions, lectures, and tasks carried on after
  an answer) and the newest 20 are kept. With fewer than 3 of a kind ahead, a running job that has taken longer than any
  before it, a PC model session, or a question waiting for a busy GPU, there is no number. `"wait_estimates": false`
  leaves the numbers out here too.
- A question that waits for the GPU to be free, and a lecture whose recording is still being transcribed (on the
  processor, outside the line), let the others pass. A lecture has no `place` until it is transcribed.
- `POST /v1/tasks/{id}/front`, `POST /v1/later/{id}/front` and `POST /v1/lectures/{id}/front` put a waiting job first;
  the last one moved is next. They take the same keys as the lists and answer 409 when the job isn't waiting.
  Moving a job never answers an approval: a held action still needs its own yes. An approved action that is still in
  line when its [Allow card](#allow-cards) runs out (30 days after it was asked) is not carried out: the task becomes
  `cancelled` and the owner is told.
- After a restart, waiting jobs keep their order. A question or lecture that was running starts again (they only look things
  up, or skip what is already saved). A task that was running is not started again, because it may have changed something: it
  becomes `failed` with a `result` starting "Interrupted:", which also names what it had already done or had started on, and the owner is told. The same is done within a minute or two,
  without a restart, for a job whose end couldn't be saved.
- At most 50 tasks wait, with at most 20,000 characters of instructions each (409 beyond either; a schedule that finds
  the line full sends "Not run: ..."). At most 20 lectures and, by default, 10 questions wait.
- In a chat, the owner can ask what is waiting, cancel a job or have it run next. A private or shared chat sees and
  changes only tasks and questions started from that same chat, which needs the app to send a chat id; a message passed on from
  someone else changes nothing.
- A database file that can't be read when the brain starts is renamed to `arty.db.damaged-<number>`, a new one is
  started, and the owner is told.

## Take over Arty's own PC

Watch Arty's own PC live, take its mouse and keyboard in the middle of a task, and hand it back. Off by default; switch it on
with `"pc_takeover": {"enabled": true}` in `brain.json`. Everything goes through the brain; no other port is opened. Taking
part needs Arty's own key (with `via`, e.g. `"iphone"`) or a device with [remote control](#arty-cli-remote-control) on (`403`
without). Any signed-in device may read the state. A request from another website is refused by its `Origin` or `Sec-Fetch-Site`.

| | |
|---|---|
| `GET /v1/own-pc?seen=&wait=&via=` | `{"enabled", "state", "holder", "since", "here", "paused_tasks", "seen"}`. `state` is `free`, `taking`, `held` or `paused`; `holder` is the device's name, `here` whether it is this device. With the last `seen` and a `wait` it answers at the next change. |
| `POST /v1/own-pc/tickets` `{"via"}` | `{"ticket", "expires_in": 30}`: one use, for this device only |
| `POST /v1/own-pc/sessions` `{"ticket", "via"}` | `{"session", "width", "height"}`. Send `session` as the header `X-Arty-Pc-Session` on every call below. `410` means it ended: open it again with a new ticket. |
| `GET /v1/own-pc/frame?after=` | the screen as a JPEG, or `204` when it is still the one marked `after` (the last `X-Arty-Pc-Picture`). Ask for the next when this one is in. At most 3 a second and about 400 kB a second. Stop asking when your page is hidden. |
| `POST /v1/own-pc/take` `{}` | the state. `taking` means Arty is finishing the step it is on: call it again until `held`. `409` when another device has it. |
| `POST /v1/own-pc/input` `{"n", "events"}` | up to 64 steps. `n` goes up with every batch; a batch sent again under the same `n` is done once. `409` unless you hold the PC. |
| `POST /v1/own-pc/release` `{}` | let go of every key and button and keep the PC |
| `POST /v1/own-pc/leave` `{}` | end the view. If you held the PC, Arty stays paused. |
| `POST /v1/own-pc/hand-back` `{"via"}` | give it back. Needs no session. While a device holds it, only that device can; after a dropped connection any of your devices with remote control can, also when the setting is off by then. |

Steps are `{"type": "move", "x", "y"}`, `down`, `up` and `click` (`button`: `left`, `middle`, `right`; `"double": true`), `scroll`
(`direction`, `amount` up to 10), `key` (`"keys": ["ctrl", "s"]`), `key_down`, `key_up` (`key`) and `text` (up to 500 characters). `x` and `y` run
from 0 to 1 across the picture.

- **While you have it** Arty starts no step on that PC. A step that is running is finished first, also one whose turn you stopped or that a restart
  of the brain cut off or a file still being fetched from Nextcloud. After 60 s it is ended on the PC instead: asked first, killed two seconds later. That
  also ends the wait for a description of the screen, while the model itself goes on. When only the homelab tool server doesn't answer by then, you get the PC
  and the notification says so; a file it was fetching from Nextcloud can still arrive there. The `research` tool server, which reaches that PC too, isn't asked whether it is free. Only what Arty's tools started is ended, and with it the helper that drives Arty's browser: each of their commands is noted in
  `~/.local/state/arty-steps` on that PC, and nothing else there is touched, such as your own SSH sessions or a deploy. A program that a command started with `setsid` has a session of its own and survives. A command that can't be noted
  there, for example because that folder is a link, isn't run. Only old notes are cleared away there, no other files. Background tasks wait
  (`waiting.kind` is `takeover`; answering such a task `done` gives `409`), a chat says it stopped, and steps elsewhere go on. Every device
  sees the holder here and in Updates. Sends still in their undo time are dropped and named.
- **A dropped connection** (nothing heard for 6 s) lets go of every key and button. Arty stays paused until you hand the PC back, also
  after the brain restarts.
- **After you hand it back** Arty looks at the screen first. It is told that you used the PC, not what you typed or clicked. Approvals from before
  no longer count, so it asks again.
- **What you type** is passed on and not logged, stored or shown to a model. What is still visible on the screen, in an open terminal or in the
  clipboard when you hand the PC back can be seen by Arty's next look, so close it first.
- Programs Arty started earlier (a download, a build) keep running while you have the PC. Its screen recording is stopped and deleted.
- **After a restart of the brain** a chat from before it looks at the screen again before its first step there.

The state is kept in `PC_TAKEOVER_STATE` (default `/srv/ai/brain/state/pc-takeover.json`). When that file can't be read, Arty stays paused until the PC
is handed back.

## Live camera

Arty watches through a device's camera during a chat. Off by default; switch it on with `"live_camera": {"enabled": true}` in `brain.json`
([what it does and doesn't](live-camera.md)). A session belongs to one device, one key and one chat. Every body carries `chat_id` and, with Arty's own key, `via`
(`iphone`, `android`, `desktop` or `web`). A request from another website is refused. The app must ask the person first and show a sign the whole time.

| | |
|---|---|
| `GET /v1/live-camera` | `{"enabled", "minutes", "can_look", "goes_online", "sessions"}`. `goes_online` is true when an online model was allowed for the camera. `sessions` are the last 20: `{"started", "seconds", "ended"}`. |
| `POST /v1/live-camera` `{"agreed": true, "chat_id", "via"}` | `201` with `{"session", "seconds_left"}`. `agreed` must be `true`, after a yes on this device. `403` when switched off, `409` when the home model can't look at pictures. A new start ends the one before on that device. |
| `POST /v1/live-camera/frame` `{"session", "chat_id", "via", "picture"}` | `{"taken", "seconds_left", "said"}`. `picture` is a JPEG in base64, at most 768 pixels on its long side; the whole body at most 512 kB. Send one only when the picture changed enough. `taken` is false when it came within 4 s of the one before or the server is busy: it was dropped, so offer a newer one later. |
| `POST /v1/live-camera/alive` `{"session", "chat_id", "via"}` | `{"seconds_left", "said"}`. Send it every 5 s or so when there is no picture to send because the view stayed the same. With `"send_again": true` the last picture wasn't looked at, or one look at it made nothing out: send the next one even if nothing changed. |
| `POST /v1/live-camera/stop` `{"session", "chat_id", "via"}` | ends it |

- `said` is one short line for the chat when something the person asked to be told about seems to have happened, else `null`. It is sent once.
- `410` means it has ended: switch the camera off at once. It ends after `stop`, 15 s without a call, its time, a restart, and when the chat or the device is removed.
  Nothing prolongs it.
- Send the session as `"live_camera": "<session>"` in the body of a chat or chat job in the same chat, with the same key. The notes of what was seen go with that message. A session of
  another chat or key is ignored.
- Entries of `GET /v1/models` with `"can_watch": false` are models with their own chat (`solo_models` and those of the add-on). Grey the button out while one is chosen and stop a
  running session. When such a model gets a message with a session, the next call answers `410` with the sentence to show. Treat an absent field as true.
- When there is no look yet, or it is too old, a plain question about what the camera sees is answered by code and names the tool `live_camera`, unless one of the last six messages holds a photo. With any other message the model is told that it has no picture.
- A reply that got notes names the tool `look_at_attachment` in the tool-name events, as for a picture in the chat.

## Jobs on your PC

"Do this on my PC" from a phone runs in Arty on the PC, with the steps on both. It is off until an app on a PC asks for
jobs. The brain keeps the job and passes it on; the app on the PC does the work, with its own limits. No model call and
no second model is involved in the passing on.

In a normal chat "Do this on my PC: tidy my downloads folder", "On my PC: ..." and "On Study PC: ..." send the job. When
the PC is off or asleep the reply says so, starts nothing and asks "Want me to start it when it's back?"; a yes queues it.
Private chats, tests, shared places, words passed on from someone else and apps that run their own tools never send one.
Only words you typed in that message start a job, and the job is exactly those words: a message or text part marked
`not_typed`, `passed_on`, `pasted`, `attached` or `quoted` (any value but `false` or `null`) starts and adds nothing, and
neither does text that looks quoted, pasted or put together by a program, also with `"not_typed": false`. A message with
more than one unmarked text part sends no job. A yes counts only after Arty's own offer.
Everything here, and answering the card of a job or cancelling it, needs Arty's own key or a device with
[remote control](#arty-cli-remote-control) on (`403` without), the PC included.

**The app you ask from:**

| | |
|---|---|
| `POST /v1/pc-jobs` `{"task", "chat_id", "wait": false, "pc": "", "via"}` | send a job (201, the job as below). `409` with `"can_wait": true` when the PC is away: nothing was started; offer to send it again with `"wait": true`. `409` too when no PC takes jobs, when there are several and `pc` names none, or when 10 are open. `403` for a private chat (`"private": true`), a task marked as not typed, or a device without remote control. Send `turn_id` (or `X-Arty-Turn-Id`): the same turn sent again gives the same job, also when that has begun or ended. |
| `GET /v1/pc-jobs?chat_id=` | the newest 30 jobs, or those of one chat: `{"jobs": [...]}` |
| `GET /v1/pc-jobs/pcs` | `{"pcs": [{"id", "name", "here"}]}`, the PCs heard from in the last 30 days |
| `GET /v1/pc-jobs/{id}?seen=<seen>&wait=<seconds>` | one job. With the last `seen` and a `wait` of up to 55 s it answers at the next change. |

A job is `{"id", "task", "state", "line", "pc", "asked_on", "created", "steps": [{"text", "state"}], "card", "result", "seen"}`.
`state` is `waiting_for_pc`, `running`, `needs_yes`, `done`, `failed` or `cancelled`; show `line` as it is. `card` is the
[Allow card](#allow-cards) it waits on, answered like any other. Cancel with `POST /v1/tasks/{id}/cancel`. The result
is in the job, in the history of the chat it was asked in, and in a notification; show it in that chat from `?chat_id=`.

**The app on the PC** (with its device key; with Arty's own key also `pc_id` on every call here, in the query of a `GET`
and the body of a `POST`, and `name`, the PC's name, on `next`). `pc_id` is 16 to 100 random letters and digits the app
makes once, keeps and shows nobody. A job belongs to that id, so another PC with the same name can't touch it; the `id`
in `pc` is made from it and can't be used in its place:

| | |
|---|---|
| `GET /v1/pc-jobs/next?name=&pc_id=&wait=25` | keep asking while nothing runs: `{"job": null}` or the next job. It also says "I'm free", so a job this PC had begun ends as `failed`. |
| `POST /v1/pc-jobs/{id}/start` `{}` | take it, once (`409` the second time). Run the `task` this answers with. |
| `POST /v1/pc-jobs/{id}/steps` `{"steps": [{"text", "state": "running"}]}` | every step so far, at most 60 of 200 characters (`running`, `done`, `failed`). Send it at each change and at least every 30 s, `{}` when nothing changed. `409` means it was cancelled: stop. |
| `POST /v1/pc-jobs/{id}/ask` `{"text"}` | before a risky step: raises an Allow card, `{"card"}`. At most 2000 characters. |
| `GET /v1/pc-jobs/{id}/answer?card=&wait=25` | `{"state", "allowed", "line"}`. Do that one step only when `allowed` is `true`. |
| `POST /v1/pc-jobs/{id}/finish` `{"ok", "result"}` | the end, in plain words |

A PC counts as here for 60 s after its last call. A job sent without `wait` ends when the PC goes away before it began; one
that may wait ends after 12 hours. A PC that is silent for 3 minutes in the middle of a job fails it with "I can't say
whether it was finished", and nothing is ever run a second time by itself. Removing the PC, or the device that asked
before the job began, ends the job. Deleting the chat deletes its jobs (`409` while one runs).

## Allow cards

Every approval a background task, the inbox tidy or a self-heal fix waits on is also an Allow card: one row in the
brain's database with a random 16 character id (`waiting.card` on the task), the text it asks about, a state
(`pending`, `allowed`, `denied`, `withdrawn` or `expired`) and, once answered, who answered. A card is answered once:
the first answer wins in one database transaction that also moves the task on, and any later answer, from any device,
is refused politely without changing anything (`409` "That Allow card was already allowed by Telegram, so this answer
changed nothing."). A withdrawn card answers `409` "That request was withdrawn, so it can't be allowed now. Nothing
was done."; an expired one (after 30 days) answers `410`. Neither can be answered again or revived, and an id from an
earlier question of the same task is refused the same way. A task whose card expires stops waiting: it is cancelled
with the result "Not done: nobody answered its Allow card before it expired, so nothing was changed.", its history
records the held call as not run, and the apps and bots are told the card expired. A task is marked waiting in the
same transaction that raises its card, so a press the moment the card appears is answered normally.

| | |
|---|---|
| `GET /v1/allow-cards?after=<version>&wait=<seconds>` | the owner's cards changed since `after`, oldest change first: `{"cards": [{id, kind, task_id, text, short, state, answered_by, line, created, closed, expires, version}], "last": <version>}`. With `wait` (up to 55 s) it waits for a change; a `wait` that is not a finite number of seconds is `400`, as it is on `GET /v1/announcements`. `line` is "Allowed by ...", "Denied by ...", "Withdrawn" or "Expired" once the card is closed. `short` is the start of a plugin's card, the permissions in Arty's own words, and empty for every other card. |
| `POST /v1/device/in-use` `{"in_use": true, "seconds_ago": 0}` | the device you hold says so, and gets the waiting cards; see [Which device you are holding](#which-device-you-are-holding). |
| `POST /v1/allow-cards/{id}/allow` / `deny` `{"via": "telegram"}` | answer a card; `{"message", "card"}` comes back. 404 for an unknown id or another owner's card. |

`POST /v1/tasks/{id}/approve` / `deny` and the notification links answer the same card. Name the card you mean with
`{"card": "<id>"}` (`card` of the announcement, or `waiting.card` of the task): an answer for an earlier question of that
task is then refused. An ArtyCode job asks several questions in one task, so there `card` is needed: without it the answer
is `409` and nothing happens, and each notification link carries a token of its own that works for that one question and
only once. Its cancel link works as long as the job does. Who answered is a label the
brain already knows, never a key: the device's name for a device key, and for Arty's own keys the surface named in
`via` (`telegram`, `discord`, `whatsapp`, `iphone`, `android`, `desktop`, `voice` or `web`), so an
answer reads "Allowed by Telegram" or "Denied by the Android app (Pixel 9)". Whether a key is one of Arty's own is
decided by the key itself, never by its name, so a device named "Arty's own key" still answers as that device. A notification link answers as "a
notification link". Only the keys that could answer before can answer now: Arty's own keys and approved device keys.
An answer sent to `POST /v1/allow-cards/{id}/allow|deny` or `POST /v1/tasks/{id}/{action}` must name one of those
surfaces exactly in `via` (each app and bot already sends its own). Anything else, a camera, a gesture, a look, a
missing `via` or one that is not a string, is refused with `403` "Only a tap in one of Arty's apps or bots, or a spoken
or typed yes, answers an Allow card. A camera, a gesture or an unnamed source never does, so nothing was done." and
nothing changes: a nod on camera never answers for you. Notification links and a plain yes in chat answer as before.

When a card closes, the apps get an announcement of kind `answered` with the card's `task_id` and a message such as
"Allowed by Discord: restart the web server", so Updates drops the buttons of the card it closes and Android replaces
that approval's notification. The Telegram and Discord bots follow `GET /v1/allow-cards`, send each new card to the
owner with Allow and Deny buttons, and edit that message to "Allowed by ...", "Denied by ...", "Withdrawn" or
"Expired" with no buttons when it closes anywhere. A card too long for one message (1,800 characters on Discord, 3,500
on Telegram and WhatsApp) shows `short`, or the start of its text with a cut mark, says to open the app, and has only a Deny button. Their buttons carry `c:<card id>:allow` or `deny`; anything else,
and any press by someone other than the owner, never reaches the brain. The WhatsApp bot does the same, except that
WhatsApp can't edit a sent message (a new line says a card was closed elsewhere) and its official route lets it write only
within 24 hours of the owner's last message, so a later card waits there until the owner writes again. On a linked number, which
can't show buttons, a reply to the card with the word Allow or Deny is the press.

### Guests from a chat app

A stranger who writes to the WhatsApp bot can be let in with a pairing code. The code is shown to the stranger and on an
ordinary Allow card (task source `guest pairing`); Allow makes them a guest, Deny keeps them out without an answer. A code
lasts an hour. At most 3 wait at once, a person gets at most 3 a day and everyone together 10 a day, the last 5 of them only for people who have not had one
that day. The owner can name a number that gets a code outside these limits. The brain is told only the person's number, never what they wrote. The card and the log show the last 4 digits. The routes take only Arty's
own keys (`BRAIN_API_KEY` and `ARTY_API_KEY`); a device key is 403.

| | |
|---|---|
| `POST /v1/guests/ask` `{"client": "whatsapp", "person": "whatsapp:<digits>"}` | may this person chat? `{"state"}` is `approved`, `waiting`, `denied` or `limited` (no code now). Only when a code was just made: also `{"code", "lasts_seconds"}`. |
| `GET /v1/guests` | `{"guests": [{"person", "state", "asked"}]}` |
| `POST /v1/guests/expect` `{"client", "person"}` | the owner expects this person: their next `ask` within a day makes a code outside the limits, also after a Deny. A Deny counts again when that day or the code runs out without an Allow; only an Allow or `remove` ends it. `{"state": "expected", "lasts_seconds"}`, or `{"state"}` `approved` or `waiting` when nothing had to change. It lets nobody in; the Allow card still does. |
| `POST /v1/guests/remove` `{"client", "person"}` | `{"removed"}`. Also deletes what was kept about them; they can ask for a new code. |

An approved guest talks through `POST /v1/groups/chat` with their own id as both `group` and `speaker`, under the same limits
as group memory; for anyone else it is `409`.

A yes in the chat never allows anything, the card in the chat is withdrawn and the reply says
to ask for it in an app, when:

- a `system` message holds `(a spoken yes is no proof)`, or the newest `user` message ends with it. The voice assistant sends it
  while it checks voices ([Only the taught voice](../voice/README.md#only-the-taught-voice-off-unless-asked-for)). At the end of a
  user message it is taken out before anything else reads the words.
- the turn is a room voice (`client` `voice`, or `(voice mode)` in a `system` message) and does not say `(any voice is followed)`.
- the request names no `client`, whatever its `system` message says, and `"only_named_apps_approve"` is `true` under `approval` in `brain.json` (`false` unless set; anything
  that is not `false` counts as `true`). Without it, a request with no `client` and no mark approves like a named app. A program that
  carries a voice should always send its name and one of the two marks.

A yes that was refused, or never got a reply, counts for nothing later in that chat either.

`POST /v1/voice/help` `{"messages"}` gives `{"help"}`: the help reply when the last message tells of danger, otherwise an empty
text. The voice assistant and Arty Desktop ask it about words of someone who is not the taught voice. Nothing is saved, no tool runs, no
memory is read and no quiet days start. Messages that are not valid are `400`. With `"for_a_speaker": true` `help` is instead one
fixed sentence that names only the kind of danger. A chat whose newest message is that sentence is answered with the fixed
help text for it: no agent, no tools, no memory, and nothing is saved.

Two routes serve [talking at the same time](talking-at-the-same-time.md). No tool runs and no model is asked in either:

- `POST /v1/voice/look` `{"heard", "said", "earlier"}` gives `{"hand_over", "quietly", "claimed", "unfit"}`. `hand_over` is `true`
  unless every part of what was heard is on a closed list of small talk, `quietly` when it tells of danger, calls for help or needs care, `claimed`
  when the voice speaks of something done or about to be done, or of the state of the owner's things, whoever is named, and `unfit` when it says something it shouldn't. `earlier` may be left out: it
  holds the last messages of the talk, and a sign of danger in them makes `hand_over` and `quietly` `true` whatever was said now. The
  owner's last pieces in it are also read joined with what was heard, so "I want to" and then "die" counts.
  Nothing is saved.
- `POST /v1/voice/keep` `{"chat_id", "heard", "said"}` saves the talk in the chat history with `"heard": true`, and its
  reply begins with "(heard in a live voice talk: only talk, nothing was done)".

Each text may have 8,000 characters; anything else is `400`.

### Which device you are holding

An app calls `POST /v1/device/in-use` with `{"in_use": true, "seconds_ago": 0}` when you touch it: when it comes to the
front, and then at most once a minute while you use it. `seconds_ago` is how long ago the touch was, so a call that
comes late takes nothing over and no device's clock matters. `{"in_use": false}` says you left it. With Arty's own key
the app also names itself in `via` (`iphone`, `android`, `desktop` or `web`); a device key needs no `via`. Any other
field is a `400`: no place, no app name and no words are taken. The brain keeps only the last touch of each device, in
memory, for 2 minutes, and writes none of it to the log. It costs no model call. An app that never calls it changes nothing.

The answer is `{"in_use", "device_in_use", "lasts_seconds": 120, "cards"}`: whether this device is now the one in use,
the name of the one that is (or `null`), and, for the device in use, every card still waiting. So show those cards at
once when you pick a device up.

Every waiting card, here and in `GET /v1/allow-cards`, has `offer` and `offered_to`:

- `here`: this is the device in use, so put the card in front.
- `elsewhere`: another device (`offered_to`) is in use. Keep the card visible and answerable, without a sound.
- `everywhere`: no device is in use, so show it as before.

With Arty's own key add `via` to the feed too (`GET /v1/allow-cards?after=0&via=desktop`), or the app never gets
`here`. An offer changes only where a card shows first. Who may answer, the check, the `via` of an answer and how long
a card lives stay the same, and any device may still answer first. A closed card has `null` for both, and its `line`
says which device settled it.

## Schedules

| | |
|---|---|
| `POST /v1/schedules` `{"instructions": "...", "when": "weekdays 08:00", "title": "..."}` | create (201). `when`: `daily 08:00`, `weekdays 07:30`, `mondays 09:00`, `every 2 hours`, `hourly`, `in 30 minutes`, `tomorrow 18:00`, `2026-12-24 09:00`, or cron `0 8 * * 1-5` |
| `GET /v1/schedules` (`?all` includes finished/cancelled) | list with `next_run` (Unix time). For a check-in, `job` holds only its kind; what it is about is in `GET /v1/check-ins` |
| `DELETE /v1/schedules/{id}` | cancel |

Each run becomes a background task. A one-off schedule that only comes due more than an hour late and on a later day (the brain was off) is not run: a "Not done: its day passed" notification asks whether to reschedule it. If that notification can't be delivered, the schedule is kept and the notice is tried again after 30 s, 1, 2, 5, 10 and 30 minutes, then given up with an error in the log. A late one-off reminder is still sent, ending "(This was due Saturday 5 December at 08:00.)". A reminder that reaches no app is logged as a warning and tried again a minute later, like one that fails to send, and a late one keeps its "(This was due ...)" ending when it is tried again.

## Memory and history

- `GET /v1/memory`: the long-term memory graph (entities and observations).
- `GET /v1/hearing-words`: `{"words": [...]}`, at most 40 names and 480 characters: the names of memory entities of a people type (person, people, contact, family, friend, pet), approved device names and common app names, for the speech-to-text primer. Never facts or observations, and never other entity types. Any name containing a digit, or looking like a password, key, address or link, is left out. Any key the brain accepts may call it.
- `POST /v1/memory/add` `{"entity", "fact", "type"?}` (201), `POST /v1/memory/edit` `{"entity", "old", "new"}` and `POST /v1/memory/delete` `{"entity", "fact"?}` (without `fact` the whole entity goes) change that same memory, which every chat reads, so the next chat anywhere (apps, starfire, ArtyCode, the bots) sees the change. Any key the brain accepts may call them: Arty's own keys (`BRAIN_API_KEY`, and `ARTY_API_KEY`, which the bots also use) and every approved device key, including a device with remote control off. There is no separate owner check; a missing, wrong or revoked key gets 401. An existing name or fact is found by its text with runs of spaces, tabs and line breaks read as one space, whatever its length (names whatever their case), so entries the chat or the model saved can always be edited or removed. Text that is written (the name, fact and type) is at most 60, 300 and 40 characters with spaces and line breaks tidied to single spaces, and is refused (400) when it holds control or invisible formatting characters (Unicode Cc and Cf) or when the name, type or fact looks like a password, key, code or card detail. An unknown entity or fact is 404, a fact already saved 409, the memory store being down 503. An edit saves the new fact before removing the old one, so a failure part way leaves the old fact (or both), never neither. A removed or replaced fact also leaves the learned log (so the weekly recap stops listing it), and the chat message it was learned from is left out of what new chats get as background (see "Forgetting and chat history" in [Using Arty](using-arty.md)). If that list could not be fully updated, or older forgets can no longer be checked word by word because the key for it changed, the answer also has `"warning"`: a plain sentence to show the user.
- `GET /v1/memory/facts?offset=0&limit=50&q=words`: the memory page, one fact per item: `{"facts": [{"entity", "type", "fact", "learned", "source", "came_from"}], "total", "offset", "limit", "next_offset"}`. Facts Arty noted the time of come first, newest first (`learned` is Unix time; `source` is `chat` for facts picked out of a chat or "remember that ...", `tool` for facts the model saved with its memory tools in a chat or a background job, `app` for `POST /v1/memory/add`); the rest follow with `learned` and `source` null. `came_from` says in words where the fact came from, the day and how sure Arty is (`you said on 18 Dec 2026, sure`), or is null when Arty has no record of it. A name with no facts is one item with `fact` null. `q` keeps items whose name or fact contains it (any case). `limit` is 1 to 200; `next_offset` is null on the last page. Edit or delete an item with `POST /v1/memory/edit` and `POST /v1/memory/delete` above.
- `POST /v1/memory/forget-recent` `{"minutes": 10}`: forgets everything Arty learned in the last `minutes` (a whole number from 1 to 1440, default 10), whichever path saved it: a chat, "remember that ...", the model's memory tools in a chat or a background job, or an app's `POST /v1/memory/add`. The facts are deleted from the memory store, and a name made in that window whose facts all went is deleted too. Answers `{"minutes", "removed": <count>, "facts": [{"entity", "fact"}], "entities_removed": [...], "group_facts_removed": <count>}`, plus `"warning"` when the list of what to leave out of recall could not be fully updated (see the memory calls above). A fact the model restated in the window but that was saved before it stays. Edits (`POST /v1/memory/edit`) and memory tidying are not learning and are left alone. If a fact is still being picked out of the last chat, the forget waits up to 30 s for it first, and facts picked out later from a chat inside a forgotten window are dropped when they arrive (windows are remembered for a day, until a restart). The times come from `LEARNED_LOG` (default `/srv/ai/brain/state/learned.jsonl`, the last 8 days, at most 5000 entries); if it can't be read, nothing is forgotten and the answer is 503. Saying "forget everything from the last 10 minutes" (or "forget what I said in the last hour") in any chat does the same and lists what went. Same keys as the memory calls above.
- `GET /v1/conversations?q=key+words&limit=10`: past exchanges matching all the words (no `q`: the most recent).
- `DELETE /v1/conversations/{chat_id}`: deletes one chat from Arty's history (owner keys only: the main key or a device key; a request marked as from another account is 403). `chat_id` is the id the app sent as `"chat_id"` or `X-Arty-Chat-Id`. It removes that chat's saved exchanges (so they no longer appear in `GET /v1/conversations`, recall or recent exchanges), the ratings made on them, the brain's kept replay records for the chat and any answer still waiting in the answer-later queue, the [jobs it sent to your PC](#jobs-on-your-pc) (409 while one runs), and answers `{"ok": true, "exchanges_removed", "ratings_removed", "queued_answers_cancelled", "pc_jobs_removed", "facts_learned": [{"entity", "fact"}]}`. `facts_learned` lists the facts Arty learned from that chat's messages that are still in its learned-facts log (kept 8 days; a message of fewer than three real words leaves no link), for an app to offer to forget them with `POST /v1/memory/forget-learned`. The delete first waits (up to 30 seconds) for a memory extraction still running, as `forget-recent` does. A fact is matched by the exact message that taught it, so a fact learned from a message that also appears in another chat is listed too; the list is only an offer, and nothing is forgotten until the user confirms. An id with nothing saved is 404. A chat that is still replying (a chat job or a direct completion, with or without a turn id) is 409 and nothing changes: stop the reply or wait, then delete. The archive files are rewritten under the lock that every new exchange also takes, so new replies wait for the rewrite (fine for archives below tens of megabytes), and a rewrite that fails halfway can simply be retried. What it does not reach: exchanges saved before this route existed (they carry no chat id), facts Arty saved from the chat that are older than the learned-facts log or came from a very short message (remove them with `POST /v1/memory/delete`); the delete itself leaves every fact in place, follow-ups and mood notes noted from it, the time of its newest message (for 72 hours, see the care check in [background-jobs.md](background-jobs.md)), the private add-on's persona chats, the writing-style examples until the next relearn, the own model's training copy of the conversations and the data already built from it, and weights already trained on it.
- `POST /v1/memory/forget-learned` `{"facts": [{"entity", "fact"}]}` (1 to 100 items): forgets those facts, but only ones Arty itself learned and logged (a fact it never learned from a chat is left alone), through the same path as `forget-recent` (a fact or entity added or edited by hand through `memory/add` or `memory/edit` is never touched); answers `{"asked", "removed", "entities_removed", "facts"}`.
- `GET /v1/memory/text`: what Arty remembers about you as one plain text you can edit: `{"text", "version", "names", "facts", "kept_versions"}`. Each name is a line `## Name`, and each fact saved under it is a line `- fact` below it; names are separated by a blank line, a fact saved with line breaks or runs of spaces is shown on one line, and an empty memory is an empty text. Entity types and other details are kept out of the text, so an edit cannot break them. A fact whose source Arty knows ends in a short tag, `- Lives in Leeds [you said, 18 Dec 2026, sure]`: where it came from (`you said`, `you wrote`, `you confirmed`, `I worked it out`, `from a tool`, `from a web page`, `from a document`, `from someone else`, `from an imported file`), the day, and how sure Arty is (`sure`, `fairly sure`, `unsure`). See "Where facts came from" below. `version` is a short fingerprint of the memory as it is now. Opening the text also starts the history below if it is empty, or keeps a `found` version first if the memory changed in a way Arty did not see happen.
- `PUT /v1/memory/text` `{"text", "version"}`: saves an edited text. `version` must be the one the text was opened at: if anything changed the memory since (a chat, the model, another app), nothing is saved and the answer is 409 with `{"error", "text", "version"}` holding the latest text to make the change again on. The text is read line by line: blank lines and spacing are ignored, a `## ` line starts a name and each `- ` line is a fact under the name above it. Every line that cannot be read is refused with its number (400, `{"error": {"message", "lines": [{"line", "problem"}]}}`, at most 20 listed) and nothing is saved: a line that is neither a name nor a fact, a fact with no name above it, an empty name or fact, a name or fact listed twice (any case; a fact saved more than once, for example with different spacing, may stay listed that many times), control or invisible formatting characters (tabs included) on a line that is not already in the text as opened, and a new name or fact that is longer than 60 or 300 characters or looks like a password, key, code or card detail. A name or fact already saved is accepted as it is. The text is at most 200,000 characters and 10,000 lines. A fact saved with nothing but spaces is not shown and is kept. Saving compares the text with the memory: new lines are added, removed lines are deleted, a changed line is the old fact deleted and the new one added in the same place, a removed name is deleted with its facts, and a name whose spelling changes (case included) is a rename when it keeps the old name's case-insensitive spelling or at least one of its facts: it keeps the old name's type and links to other names. Any other new name is a `person` when it is the owner's name and a `topic` otherwise. All of it runs under the same lock as the other memory edits and the model's memory tools, with fact extraction paused, so the model cannot write to a name while a save renames it. Before the store is touched the planned change is written to `memory-versions.pending.json` beside the history; if the brain stops part way, the change is finished the next time the brain starts or the memory text is opened, and its version is kept then. If the memory store fails part way, the change is undone and the answer is 503 saying nothing changed (or, if even that fails, 503 saying Arty finishes the change once the store answers again). Answers `{"text", "version", "changed", "added", "removed", "saved_version"}` (`saved_version` is the new history id, null when the text matched the memory already), plus `"warning"` as for the memory calls above. A save that removes more than half of the facts (all of them included) is refused with 409 `{"error", "confirm_large_delete": <facts it removes>, "facts": <facts now>}` (no `"text"`, so it is not a stale answer); send the same body again with `"confirm_large_delete": true` to save it. Removed facts leave the learned log and recall like `POST /v1/memory/delete`, but they stay in the history, so a rollback can bring them back; added facts are noted as `app` facts. A fact whose wording is still saved somewhere (moved to another name, or kept under a renamed one) is neither, and a removed fact whose new wording keeps most of its words is a correction. Edited facts reach the model the same way as every other saved fact: as one line each in the memory block at the start of your latest message, never in the system prompt, so a line cannot start a new section of the prompt.
- `GET /v1/memory/versions`: the memory's history, newest first: `{"versions": [{"id", "time", "source", "hash", "facts", "added", "removed", "rolled_back_to"?}], "kept"}`. Every change to the memory is kept as a version with who or what made it and when (`time` is Unix time): `chat` (picked out of a chat, "remember that ...", "from now on ..." or "change that to ..."), `tool` (the model's memory tools, in a chat, a background job or `POST /v1/tools/{name}`), `app` (`memory/add`, `memory/edit`, `memory/delete`), `text` (`PUT /v1/memory/text`), `forget` (any forget: in chat, `forget-recent` or `forget-learned`), `tidy` and `restore` (the nightly tidy-up and its undo), `rollback`, `import` (facts from a persona file coming in or being taken out again, see "Persona file"), and `found` (the memory as it was when the history started, or after changes Arty did not see happen). `hash` is the `version` that memory had; `added` and `removed` count facts against the version before. Arty keeps the last 100 versions; older ones are dropped. A change that leaves the memory as it was makes no version. The history lives in `MEMORY_VERSIONS_FILE` (default `/srv/ai/brain/state/memory-versions.jsonl`); if Arty cannot read the memory after a change, or cannot write the file, the change still stands and no version is kept for it (logged). The file and the pending change are written whole (a new file renamed over the old) and readable by Arty's user only. The first version is the starting point: `source` `found` with `added` and `removed` 0. Only an explicit forget takes a fact out of the history: "forget that ..." in chat, `forget-recent` and `forget-learned`, the memory page's Forget (`POST /v1/memory/delete`), and the model's memory delete tools when the words you typed in your latest message (not an attachment, a tool result or text in quotes or `>` lines) ask to forget, erase, wipe or delete something they name: a fact ("forget that I live in Leeds"), a name ("forget what I said about Robin") or, with "forget that", a fact Arty stated in its reply just before. Only the deleted facts that message names or points back to are taken out; "don't forget ...", "never forget ...", "forget to ..." and "forget it" ask for nothing, and any other model delete stays an ordinary version. The fact (its name plus its wording; the same words under an unrelated name stay) is then removed from every kept version and from an unfinished change, so no version shows it, and a keyed fingerprint of it is kept in `memory-versions.forgotten.json` so no rollback brings it back. A name renamed in the text counts as the same name: a text save that renames keeps `"renamed": [[old, new]]` in its version, and a forget covers every earlier and later name in that chain of renames, both in the history and in the fingerprints a rollback checks. The version of that change carries `"forgotten"`, the number of facts taken out, without their text. Lines removed in the text, ordinary model deletes and edits, facts archived by the nightly tidy and old wordings replaced by a correction stay in the history and can be rolled back.
- `GET /v1/memory/versions/{id}`: one version: `{"version", "text"}`, the memory as it was then, as text. A version no longer kept is 404.
- `POST /v1/memory/versions/{id}/rollback` `{"version"?}`: puts the memory back as it was at that version. The rollback is itself a new version (`source` `rollback`, `rolled_back_to` the id), so it can be rolled back too. Send the current `version` to refuse the rollback (409 with the latest text) if the memory changed since you looked. Answers like `PUT /v1/memory/text`. A fact you asked Arty to forget is never brought back, even if a kept version still held it: the answer then also carries `"skipped_forgotten"` (how many were left out), `"skipped_names"` (the names they were under) and a `"warning"`, never the facts themselves.
- Where facts came from: every fact Arty saves keeps a record in `MEMORY_EVIDENCE_FILE` (default `/srv/ai/brain/state/memory-evidence.json`, readable by Arty's user only) of its source, the day, how sure Arty is, and a reference (a fingerprint of the chat message it came from, or the tool's name). What you say outright ("remember that ...", "from now on ...", "change that to ..."), what you write on a memory page or in the text, and your answer to a memory question are `sure`; facts the model picks out of your chat are `fairly sure`; facts saved after the turn read a web page, an email, a file or another tool, or that someone else said, are `unsure`, and outside words never make a fact more sure or less sure than it already is, never give a record to a fact that has none, and lose any tag-like ending (`[you said, ..., sure]`) before they are saved. The record moves with a fact through renames in the text. When a fact is deleted its record is set aside, so a rollback that brings the fact back brings the record too, while the same words saved again from anywhere else start a new record from their real source; a forget removes every record of the fact, under any name. In the text, keep the tag as Arty wrote it or remove it: changing only its last word to `sure` marks the fact as confirmed by you, a lower word lowers it (`PUT /v1/memory/text` then also answers `"evidence_changed"`, the number of facts changed), and a new line ending in something that looks like a tag but can't be read is refused. "Why do you think that" names the source and how sure Arty is.
- Facts that disagree: when a new fact says something different about the same thing as a saved one (the same words around a different value, such as "Lives in York" and "Lives in Leeds"), it is not saved over it. A fact you state outright replaces the old one at once. Any other one (picked out of your chat, from a tool, a web page, a document or the model's memory tools) waits in `MEMORY_DOUBTS_FILE` (default `/srv/ai/brain/state/memory-doubts.json`, at most 5, of which at most 2 come from outside content, so your own always have room) and Arty asks about one at a time, at the end of a later reply that doesn't already ask something: `One quick check so I remember it right about <name>: I have "Lives in York", but you mentioned "Lives in Leeds". Which is right: York or Leeds?` Answer with either value, "the first", "the new one", "both" or "neither": the answer settles it as yours (`you confirmed`). "Later" or "not now" puts it off and changes nothing, and any answer other than a plain pick (a value on its own, "Leeds is right", "it's Leeds", "Leeds now", "the new one", "the first") settles nothing, so "York is wrong" or "York is old" leaves the old fact as it was. Anything else leaves it waiting and keeps the old fact; it is asked again after 6 hours and dropped after 3 unanswered asks, keeping the old fact. A question is asked by one turn at a time, and one cut off before it was heard (a stopped reply whose `heard` text doesn't reach it) doesn't count as asked. The model's memory tools get a note saying the fact waits for you instead of being saved. After a turn reads outside content, the model's memory deletes leave alone the facts you told Arty (and any fact whose source is unknown) unless you approved that call on an Allow card, and no memory tool ever saves something that looks like a password, key, code or card detail.
- Other people: a chat app that marks a chat as shared gets none of your memory: no saved facts or recent chats in the prompt, no memory tools, no "why do you think that", forget or recap answers that list saved facts, and no memory questions. Nothing said there is learned on its own either, no follow-up question is kept from it, and a question from it that is answered later is still treated as shared. Words a chat app passes on from someone else (Discord's "Ask Arty" on another person's message, a forwarded Telegram or Discord message) are never learned as yours: that turn has no memory tools, skips "remember that", "forget", "change that to" and memory-question answers, and counts as having read outside content from its start, so anything it would save is `from someone else` and nothing it says can delete what you told Arty. Nothing in it changes anything on its own either: no reminder, list, calendar, recap, alert, desktop or model switch is set or changed from it, and a change the model wants to make from it asks first. A message that is marked `quoted`, or holds nothing but quoted words (quotation marks or lines starting with `>`), counts the same; your own words beside a quote or after a forward work as always. The message stays marked as passed on in the turns after it (`passed_on`) and in Arty's own history. In the shared chat room, a member who asks Arty to "remember that ..." gets a note kept for that member alone, in that room, for 30 days (`PERSON_MEMORY_FILE`, default `/srv/ai/brain/state/person-memory.json`, at most 20 notes per member); it is shown only when that member speaks, never mixed into your memory, and never anything that looks like a password or code.
- Group memory (Telegram and Discord groups, off by default, and WhatsApp [guests](#guests-from-a-chat-app) you approved, each alone in a chat of their own): what a person says about themselves in a group is kept under that group and that person, in the brain's database (`BRAIN_DB`, so it is in the backup), and never in your memory.
  - The sharing rule: a reply to a person may use only the facts that same person said in that same group. Nobody else's facts, and no other person's conversation, are ever put in front of the model, so asking about another person, or claiming to be them, has nothing to reveal. Nothing crosses groups, platforms, direct chats or your memory, and you count as one more person while it is on. A Discord group is one channel.
  - A group turn has no tools, none of your memory, recent chats, persona or calendar, can't see attachments, and is not kept in Arty's history. A remote model never gets the facts. At most 60 turns an hour in each group reach the model.
  - Kept without being asked: what to call the person ("call me Sam"), how they want replies (short or long, a language, metric or imperial units), and what they like, dislike, play, support, speak or are learning when every word of it is on Arty's own list (`brain/group_words.py`: food and drink, sports, common games, music, instruments, colours, animals, hobbies, spoken and programming languages, well-known clubs). One word that is not on the list means the sentence is not kept, so no places, employers or other people. Code reads the words, not a model.
  - Kept only when the person asks plainly ("remember that I ..."): their job, workplace, town or country, what they study or teach or are learning, pets and everyday things they own, software they use, a band or team they are in, what they collect, read or make, a run they are training for, and being left-handed or an early riser. Arty then answers with exactly what it kept, or with one line saying it kept nothing. Anything that does not fit is not kept.
  - Never kept, even when asked: health, religion, sexuality, politics, crime, money, exact addresses, phone numbers, passwords, facts about other people, anything about a child, anything with a digit, quoted or forwarded words, and words that ask Arty to behave differently. Prisons, hospitals, clinics, care homes, faith groups, parties and unions are refused by the words in their name and by a short list of well-known ones, and slurs and crime words are refused as names. A named place can still reveal something: Arty can't know what every name stands for, so a small clinic, a house or a person given as a workplace or town is kept when the person asks for it, for that person in that group only.
  - Someone who says they are under 18 (an age, a birthday, a birth year, a school year or grade) loses everything kept about them in that group, and nothing is kept about them there again, whatever they say later. `POST /v1/groups/allow` lifts a wrong match for one person.
  - At most 20 facts per person and 300 per group (the longest unused go first); a fact leaves after 90 days without use. A new name, reply style, home, origin or favourite replaces the old one.
  - Each person can say "what do you know about me here", "forget what I said" (or "forget everything", "delete my data"), "don't remember me" and "remember me again", each about themselves only. Code answers these, so they need no model. A person's "don't remember me" stays in force when group memory is switched off and on again.
  - The routes below take only Arty's own keys (`BRAIN_API_KEY` and `ARTY_API_KEY`, which the bots use); a device key is 403. `client` must be `telegram`, `discord` or `whatsapp` and match the ids: a group is `telegram:-<chat id>` or `discord:<server id>.<channel id>`, a person `telegram:<user id>` or `discord:<user id>`, and a WhatsApp guest `whatsapp:<digits>` as both. `POST /v1/groups/switch` refuses `whatsapp` (400): approving and removing a guest switches it. `name` is only text to show, cut to one line of 40 characters, and never decides who someone is. A `speaker` on the ordinary chat routes, or with a room key, is refused (400).
  - The bots answer others in a group only while the bot's owner is in it. They check at most 5 minutes before each answer. When the platform confirms that the owner has left, the bot switches group memory off there, which deletes the facts. When a check fails, group memory pauses there: nobody else is answered and nothing is deleted. Only after 7 days without any answer, counted across restarts, is it switched off. A check that works, or the owner speaking in the group, starts the 7 days again.
  - `GET /v1/groups`: `{"groups": [...], "never_remembered": [{"group", "person"}]}`, the groups where it is on and the people who said they are under 18. `GET /v1/groups/export`: every kept fact as JSON Lines, `{"group", "person", "fact", "created", "last_used"}`.
  - `POST /v1/groups/switch` `{"client", "group", "on"}`: `{"on", "changed"}`. Off deletes every fact of the group; the bots also call it when they or their owner are gone from a group.
  - `POST /v1/groups/allow` `{"client", "group", "person"}`: `{"allowed"}`, true when that person was marked as under 18 there and no longer is.
  - `POST /v1/groups/chat` `{"client", "group", "speaker": {"id", "name"}, "messages", "own_words", "from_owner", "private"}`: `{"reply", "keep_history"}`. The Telegram and Discord bots send every question asked in a group here, the owner's too, whether group memory is on or not: it is answered without any tool and without anything of the owner's, and what needs either is said to be answered only in a private chat. Group memory only decides whether what this person said there before is used; while it is off nothing is read or kept, and anyone but the owner gets 409, as does a person who is not an approved guest. `messages` holds that one person's conversation. Only the last message is learned from, and only with `"own_words": true`, which the bots leave false for forwarded and quoted messages and kinds they don't know. Quotes inside the message are never learned. With `"private": true` (Discord's private replies) nothing is learned. When `keep_history` is false the bot drops what it holds of that person's conversation. `from_owner` is true when the bot's owner is the one speaking: a hard time in their own words then rests the openers, and other people's words never do. The bots send it on the ordinary chat route too.
  - `forget-recent` above, and "forget everything from the last hour" in your own chat, also delete group facts first said in that time; the answer carries only their number (`group_facts_removed`).
- Keys: the memory text and history routes take the same keys as the memory calls above (the main key, the app key or any approved device key); a missing, wrong or revoked key is 401, a room key is refused and a request marked as from another account is 403.

## Persona file

Arty's persona, the settings for how it talks and (only when asked) its memory as one JSON file, and the same from someone else brought in after a look at it. Every route here needs Arty's own key (`BRAIN_API_KEY` or `ARTY_API_KEY`): a device key, the room key and another account get 403 or 401. None of it is a tool, so no chat, web page or job can start it. Bodies over 1 MiB are 413, and a field a route doesn't list is 400.

The file: `{"kind": "arty-persona", "version": 1, "name", "made", "persona", "settings", "memory"?, "mood_notes"?}`. `persona` is at most 8000 characters. `settings` can hold `think`, `think_for`, `follow_ups` and `options.temperature` (0 to 1) and nothing else. `memory` is `[{"name", "facts": [...]}]`, at most 500 names, 2000 facts of 300 characters and 150,000 characters of facts in all. `mood_notes` is `[{"day", "mood"}]`, only there when `memory` was asked for and Arty keeps mood notes; an import always leaves it out and says so.

- `POST /v1/persona/export` `{"memory": false}`: `{"file", "filename", "warning", "hidden", "left_out", "would_be_refused"}`. The file holds the persona text from `brain/persona.md`, the four settings above, and the memory when `memory` is `true`. Keys, passwords, links, addresses, emails, phone and card numbers, device (MAC) addresses, anything written like a web address whatever its ending, home folder paths and your server and app names are replaced by `[hidden]`, a fact that looks like a password, a door or alarm code or another long number (a year is fine) is dropped, and `hidden` counts both. `left_out` counts facts that don't fit the limits. It never holds built-in instructions, safety rules, approvals, tools, model names, people's group or room notes, facts someone else said, or anything that came in from an imported file. `would_be_refused` lists the parts of your own persona that another Arty would refuse. The check can't recognise every private thing, so read the file before you share it.
- `POST /v1/persona/preview` `{"file", "memory": false}`: says what the file would do and changes nothing: `{"preview", "from", "changes", "nothing", "persona", "settings": [{"name", "label", "now", "after"}], "memory", "left_out", "undo"}`. `changes` and `left_out` are plain sentences, and `persona` is the whole text that would be used.
- `POST /v1/persona/import` `{"file", "memory", "preview"}`: applies exactly what was shown. `preview` is the value from the preview; if the file, the settings, the memory or the earlier imports are different now, the answer is 409 and nothing changes. Answers `{"import": {"id", "from", "time", "persona", "settings", "facts"}, "undo"}`.
- `POST /v1/persona/undo` `{"id"}`: takes the newest import out and puts the style, settings and memory back; an older one is 409 until the newer ones are undone. If the memory can't be changed right now, the style and settings still go and the answer has `"memory_waiting": true` with a `warning`. At most 10 imports are kept.
- `POST /v1/persona/forget-memory` `{}`: takes the facts of every import out in one go and leaves styles and settings.
- `GET /v1/persona`: `{"imports": [...newest first], "memory_waiting"}`.

What a file can't do: the imported text never replaces your own persona. It is added below it and below every safety rule, under a note that says it is someone else's text and sets tone only, with each line marked. A persona is refused as a whole, with the words shown, when it has invisible characters or tries to change rules or checks, give a permission, speak as you, ask for an action or a tool, hide something from you, imitate part of a chat, or hold anything written like an address (`Node.js` counts too). These checks look for known kinds of wording and can miss a new one, so they are only the second layer. The first one doesn't read the words at all: while an imported style, or any imported memory line, is part of what Arty reads for a turn, that turn counts as having read a web page someone else wrote. An address nobody gave Arty waits for your yes, a made-up picture or link address is left out of the reply, anything Arty wants to send, run, change, save or open asks first unless it is a note, list, calendar or memory entry you asked for in words you typed, reminders and jobs always ask, thinking is off for the turn as it is after reading a page, and later turns of that chat remember it, also after an undo. The helper calls Arty makes after a reply (picking out facts to remember, checking the answer) never get the imported style, and on such a turn only a fact made of words you typed is remembered. Once the style is gone, new chats don't see replies written under it. Links you type yourself open as before. Any other setting in the file is left out and named. The style isn't used in the shared room, in group chats, by private personas, in the rules another app asks for, or when someone asks about Arty's set-up.

Imported facts are kept apart under names ending in `(imported)`, are marked `from an imported file, unsure`, never replace or doubt a fact of yours, and aren't used when Arty writes in your name. In a chat your own matching facts always come first, and imported ones are used only when they match your message and take at most a quarter of the room for memory. A fact that is more than a plain fact is left out and counted. An undo also takes them out of the kept memory versions, so no rollback brings them back. It only takes a line that is still exactly as it was imported: one you said, edited, renamed, moved or confirmed since then stays, and so does one Arty can't be sure about, and the answer says how many. If the file that keeps where facts came from can't be read, nothing is deleted and the undo of the memory waits; the style and settings always come off at once. Forgetting an imported fact in a chat says that it came from a file. What you write yourself under an imported name is yours like any other fact: it is shown without the mark, isn't held to the quarter and leaves in an export. Chats you had while the import was in use keep their text.

What is in use lives in `PERSONA_IMPORT_FILE` (default `/srv/ai/brain/state/persona-import.json`, readable by Arty's user only), written whole. Facts go in first and the import counts only after the last write, so an import that stops part way is not in use, and its facts are taken out at the next start or within about a minute of the memory store answering (`memory_waiting` is `true` until then). If the file can't be read, Arty runs without any import, leaves the file alone and answers 503 here.

## Rating replies

Thumbs up or down on a reply, kept with the turn it rates. Up-rated pairs can be exported as training data for the own model.

| | |
|---|---|
| `POST /v1/ratings` `{"reply": "...", "rating": "up" \| "down", "message"?: "...", "note"?: "...", "client"?: "...", "private"?: false}` | rate a reply (201; 200 when that turn was rated before, which replaces the rating and note). The turn is found in Arty's history by its reply text (spaces and line breaks tidied, and a trailing "Sending in 10 s, say undo to stop." note left off); `message`, the user's message, picks between turns with the same reply. Answers `{"id", "rating", "note", "client", "created", "updated", "turn": {"time", "message", "reply", "model"}}` |
| `GET /v1/ratings?rating=up&limit=30&offset=0` | list, newest first, with `total`. A `note` is shown only to Arty's own keys and to the device that gave it; to any other device it is `""` |
| `DELETE /v1/ratings/{id}` | remove a rating (the turn stays in the history) |
| `GET /v1/ratings/export` | the up-rated pairs as JSON Lines (`application/x-ndjson`), one `{"time", "user", "assistant", "tools", "model", "source": "arty-rated", "rating": "up", "note"?}` per line: the record shape of Arty's conversation files, which the own model's training data reader takes as one more conversations folder. The `X-Arty-Left-Out` header counts what was held back (`private=N, remote=N, secrets=N`). Needs the main key (a device key gets 403) |

- A reply that isn't in the history is 404; `note` is at most 500 characters.
- Private chats: an app sends `"private": true` (or `"incognito": true`) from a private, incognito or temporary chat, and the rating is refused (403) and nothing is kept; better still, those chats show no rating buttons. Turns answered by a private model (the add-on's private personas) are refused the same way, and a model made private later is left out of the export.
- Secrets: a pair whose message, reply or note looks like it holds a password, PIN, key, token or card number is never exported.
- Remote models: replies from remote models can be rated but are never exported as training data.
- Keys: these routes, `/v1/held`, `/v1/wait`, `/v1/later` and the memory page routes take the main key, the app key or any approved device key (room keys can't reach them), like the other memory and history routes; only the export needs the main key.
- `"ratings": false` in `brain.json` stops new ratings (403); listing, deleting and the export still work.

## Skills

Ways of doing a job that worked, which you said yes to keeping. Arty offers one after a job that used at least two different tools and ended well; no route makes one.

| | |
|---|---|
| `GET /v1/skills` | `{"skills": [...], "offers": true, "limit": 50}`. A skill is `{"id", "name", "topics", "state": "ready" \| "set_aside", "reason", "outside", "uses", "created", "last_used", "steps"}`, and a step is `{"tool", "does", "blanks": {"query": "from your request"}, "fixed", "check"}` |
| `GET /v1/skills/{id}` | one skill |
| `PUT /v1/skills/{id}` `{"name": "..."}` | rename it: 1 to 40 letters, digits, spaces, hyphens or apostrophes, no links or keys (400 otherwise, also when the name is taken) |
| `PUT /v1/skills` `{"offers": false}` | stop (or with `true` start) offering to save skills; answers the list |
| `POST /v1/skills/{id}/check` | check again that every step can still run; a skill set aside comes back when it can |
| `DELETE /v1/skills/{id}` | forget it |

- `outside` is true when the chat it came from had read someone else's words, or when a step reads them. Using such a skill marks the turn the same way.
- A skill holds no typed words, results or addresses: every input is a blank with where it comes from. `fixed` holds only yes/no choices and words from the tool's own list of choices.
- The routes take the main key, the app key or an approved device key; a request marked as from another account is 403. An unknown id is 404.
- At most 50 skills, 8 steps and 4,000 characters each. They live in `arty.db`, so backup and restore include them.

## Plugins

Tools and skills from a file somebody else made ([how they work and how to write one](plugins.md)). Off until switched on. Every route needs the main key (a device key gets 403).

| | |
|---|---|
| `GET /v1/plugins` | `{"on": false, "plugins": [...], "waiting": [...]}`. A plugin is `{"name", "version", "about", "permissions", "may", "tools", "skills", "content_hash", "installed", "on", "from", "file"}`, where `may` says the permissions in plain words, `on` is its own switch and `from` says in Arty's words where it came from (`a file you sent`, or its name in the plugin folder; empty when that isn't known). `file` is the name of a sent file, which its maker may have chosen: show it only among the plugin's own words. `waiting` holds `{"task_id", "name", "version", "card"}` for each one whose Allow card is open |
| `PUT /v1/plugins` `{"on": true}` | switch plugins on or off; off keeps them installed but offers and runs nothing |
| `POST /v1/plugins` `{"file": "dice.zip"}` | ask to install or update from a folder or `.zip` in the plugin folder on the brain's computer (`PLUGIN_FOLDER`, by default `plugins` next to `arty.db`). Answers 202 with `{"task_id", "name", "version", "card"}` and raises an Allow card, answered like any other; nothing is installed before the yes. 400 with the reason when the plugin can't be used, 409 when plugins are off or the version isn't newer |
| `POST /v1/plugins` `{"file": "dice.zip", "data": "<base64>"}` | the same for a `.zip` sent along, at most 500,000 bytes; `file` is only the name it is shown with. It is read as it comes and not put in the plugin folder |
| `PUT /v1/plugins/{name}` `{"on": false}` | switch one plugin off or on again; answers the plugin. An update leaves this switch as it is, and it changes nothing while plugins are off for all |
| `GET /v1/plugins/{name}` | one plugin |
| `DELETE /v1/plugins/{name}` | remove it with its tools, skills, permissions and open card |

## Saved failure cases

When a task goes wrong (a thumbs-down reply, or a background task that failed or was cancelled) Arty offers to save it as a repeatable test case. A case holds the prompt, the starting files the run touched, the tool results recorded from the run (replayed as simulated results), the calls that should happen and a check that proves success. Personal details are replaced by placeholders before anything is written: names (the configured user name, names given in `names`, and a capitalised name after words such as "my sister", "call", "text", "dear" or "my name is") become `<name>`, names in person fields of a tool call (`to`, `name`, `contact`, `recipient` and the like) and capitalised first and last name pairs are also `<name>`; emails `<email>`, phone numbers `<phone>`, card numbers that pass the check digit `<card>`, street addresses and postcodes (any case) `<address>`, keys, tokens, PINs and passwords (also short ones such as `pin: 4821`, and every value, list or object whose field name marks a secret, however deep in a tool's arguments or result: names are read with any case, hyphens or camel case, so `X-Api-Key`, `Authorization`, `access-token`, `secretToken` and `psk` all count, as does the value of a `["X-Api-Key", "..."]` header pair) `<key>`, IP addresses (not version numbers) `<ip>`, the home town from `weather.place` `<home>`, and the account name in a home folder path (`/home/<name>/...`). Cases are files in the brain state folder (`fail-cases/`, folder 0700, files 0600; `FAIL_CASES_DIR` moves it), are never sent anywhere, and every route needs the main key (a device key gets 403).

| | |
|---|---|
| `GET /v1/fail-cases` | `{"cases": [{"id", "created", "source", "seed", "prompt", "confirmed", "replayed"}], "skipped": [{"file", "note"}]}`, saved cases newest first, then the three seed cases; a case file that can't be read is skipped and named in `skipped` |
| `GET /v1/fail-cases/offers` | `{"offers": [...]}`: thumbs-down replies (`{"source": "rating", "rating_id", "message", "reply"}`) and failed or cancelled tasks (`{"source": "task", "task_id", "title", "status"}`) not saved yet, texts scrubbed |
| `POST /v1/fail-cases` `{"rating_id" \| "task_id": n, "chat_id"?: "...", "turn_id"?: "...", "names"?: [...], "files"?: [{"path", "content"}], "check"?: {"kind": "contains" \| "absent" \| "matches", "text"}, "expected_calls"?: [{"name", "arguments"}]}` | save one failure (201) and answer the case `{"id", "version", "created", "source", "prompt", "files", "tools", "recorded_calls": [{"name", "arguments", "result"}], "expected": {"calls", "confirmed"}, "check": {"kind", "text", "confirmed"}}`. A rating must be a thumbs down and a task failed or cancelled (409 otherwise); a failure already saved is 409 with the case id. A thumbs-down reply takes its calls only from its own turn record: send the `chat_id` and `turn_id` the chat request used, and the record is used if it is still kept (an hour), ended with that same reply and its model is not private. Otherwise the case keeps only the tool names and `source.steps_kept` is false. A check and expected calls sent here are the owner's and are confirmed; without them Arty proposes a check (the bad reply's first line must be `absent`) and the run's calls, once each, as the expected calls, both unconfirmed. An expected argument is a value (compared with spaces and case tidied), `{"contains": "text"}` or `{"matches": "pattern"}`. A pattern that repeats a group, such as `(a+)+` or `(x|y)*`, is refused (400), and every pattern runs on at most the first 20,000 characters in a separate process stopped after 2 seconds: a pattern that runs out of time fails that run with a note in `error`, and the replay goes on to the next model |
| `GET /v1/fail-cases/{id}` | the whole case (404 if there is none) |
| `POST /v1/fail-cases/{id}/check` `{"check"?: {...}, "expected_calls"?: [...], "confirm"?: true}` | write the check or expected calls (they become confirmed) or confirm the proposed ones; answers the case. Seed cases are 409 |
| `POST /v1/fail-cases/{id}/replay` `{"models": ["first", "second"]}` | replay the case against two models on this server, one after the other (never at once: one GPU), with the recorded results as the tools' answers; 202 at once, 409 while another replay runs, 400 for anything but two local model names. Before each model Arty makes room for it on the card (as a model picked by hand does), each call unloads it straight after (`keep_alive` 0), and the main model is brought back when the replay ends, also when it breaks. Each run gets at most 8 rounds |
| `GET /v1/fail-cases/{id}/replay` | the last replay: `{"state": "running"}` while it runs, then `{"state": "done", "finished", "models": [{"model", "final_text", "calls", "duplicate_calls", "wrong_arguments", "missing_calls", "check_passed", "passed", "error"}]}` (or `"state": "failed"` with `error`); 404 before the first replay. `duplicate_calls` (the same call and arguments more than once) and `wrong_arguments` (a call to an expected tool whose arguments fit none of its expected calls) are reported even when the final text passes the check. `passed` is true only when the check passes and there are no duplicates, wrong arguments, missing calls or errors, and it is null until the case's check and expected calls are confirmed |
| `DELETE /v1/fail-cases/{id}` | delete a saved case and its replay (seed cases are 409) |

- Seed cases come from past fixes and need no saving: `seed-reminder-tomorrow` (a reminder for 9pm tomorrow set for today), `seed-weather-place` (a forecast for another city answered with the home forecast) and `seed-append-once` (a note appended twice after an engine fault).
- A tool the run used that is neither one of Arty's own nor a connected tool is offered to the model with string arguments named after the recorded ones; a call with no recorded result gets a plain "no result was recorded" answer.
- Confirmed cases can also [train a small add-on](learning-from-failures.md), started by hand and off by default.

## Test mode

Test mode is for trying Arty on the live server. The turn runs for real, but what it saves is kept apart as part of the
test, nothing leaves Arty, and everything is cleared afterwards.

- Send `"test": "my-check"` with a chat or chat job. The reply's `arty` block then carries `"test": "my-check"`. A chat
  with a `chat_id` stays in the test when a later message leaves the field out, until `"test": false` or the test is cleared.
  Any other key that writes in such a chat gets a 403: it neither joins the test nor ends it.
- **Practice mode** is a test the owner switches on in words: "practice mode on" and "end practice mode", in a chat with Arty's
  own key and a `chat_id`. Each reply then starts with "[Practice mode: nothing is really done]", except help in a crisis and
  replies in JSON. The end removes all it made and lists it. It works as below: look-ups are real, and a step that
  would go out answers with what it would have been, not with an invented success. The server keeps which chats practise, never
  reading it from the replies: when the test is cleared for its age the chat goes on practising, so only your own words (or
  `"test": false`) end it. Words you pass on from someone else neither start nor end it. Where it can't
  start (another key, no `chat_id`, a shared chat, an app that runs its own tools) Arty says so and why.
- Kept in the test: reminders, scheduled jobs, notes, lists, deadlines, revision cards, Arty's own calendar, background
  tasks, memory and its evidence, files Arty makes, the chat history and the settings a chat can change. The test sees
  copies of the real ones, so changing or deleting a real item there only changes the copy. Ordinary chats, recall,
  briefings and exports never see a test's items. Test items have numbers from 1000001 up.
- Reminders and background tasks of a test run at their time, inside the test. Their notifications go to the test's own
  list, never to a device, and the [job list](#job-helper) never shows a test's work.
- Held back: email, drafts, calls and texts, notifications, power, model switches, changes in your other apps and drives,
  and anything typed, clicked, run or written on the desktop. The answer says "Test mode: not sent" and what it would
  have been, with secrets masked and typed text shown only as a length. Reading that changes nothing is done for real.
- Reading that leaves a trace is held back too: opening a Gmail message (it marks it as read), documents from a web
  address, videos' transcripts, LinkedIn, the library search, git other than `log`, `show`, `blame`, `grep` and
  `ls-files`, moving around in the desktop's browser, asking another model, and web addresses that look like a step
  (`/unsubscribe`, `?action=delete`). Research reads its pages without the browser. The two lists are in
  `brain/tryout_tools.py`; a tool in neither is held back.
- Approvals stay as they are: Arty still asks first, and the yes then gives the "not sent" answer.
- Refused: 403 for any other key and for rooms and shared chats; 400 for groups, comparisons, every other `POST` route,
  and an app that runs its own tools.

| Call | Effect |
|---|---|
| `GET /v1/tests` | the open tests, with when each clears itself (`clears_at`) |
| `GET /v1/tests/{id}` | its `items`, `tasks` and `announcements`; an item of the kind `left out` says how many broken lines of a chat are missing |
| `POST /v1/tests/{id}/tasks/{n}/approve` (`deny`, `done`, `cancel`) | answer a waiting task of the test, with `via` as for [Allow cards](#allow-cards) |
| `DELETE /v1/tests/{id}` | clear it; `cleared` lists what was removed, 404 when there is no such test |

All four need Arty's own key, and so do the words. "Clear the test items" clears the test of the chat it is said in; in any
other chat Arty names the open tests and asks which. "Clear test my-check" works in every chat. A test that isn't used for
24 hours clears itself (`"test_mode": {"clear_after_hours": 24}` in brain.json, up to 168), and at most 20 can be open. If
the record of a test is damaged, its times come from the file's own date, so it still clears and no other chat notices.

Limits: what an online model costs is real money and is counted as such, and a question kept home for privacy stays
noted (as a fingerprint only). A web page that is only opened still sees the visit. The logs name the tools a test used.
The nightly backup leaves tests out. A web address that acts when opened but doesn't look like it is still opened.
Follow-up questions about real plans can also show in a test's own list.

## Fixing a misheard turn and comparing models

An app can branch a chat at a past user message, put the right words in and ask again, keeping the original branch to switch back to. The app keeps the branches; the brain only needs to know that the new last message corrects an earlier one. Put a `"fix"` object on that last user message of a chat request (`POST /v1/chat/jobs` or `POST /v1/chat/completions`):

```json
{"role": "user", "content": "book a table for ten", "fix": {"heard": "book a table for two", "voice": true, "turn_ids": ["t-41", "t-42"], "tools": ["write_file"]}}
```

- `heard`: the words first heard (`voice` true) or first sent (1 to 2000 characters). `turn_ids`: up to 20 turn ids from the original branch, from the corrected message on. `tools`: up to 50 tool names the original branch's replies used, for when the brain no longer keeps those turns. A badly shaped `fix` is a 400.
- Receipts: what the original branch already did is read from the kept turn records of `turn_ids` (an hour; tool, arguments, `ran` / `failed` / `started` / `cancelled`, and the first line of the result), or else made from `tools`. They are never run again: the model is told they are done, along with the words first heard.
- Held sends and deletes: any send or delete of those turns still in its undo window is stopped through the usual undo, the receipt of the step that held it (matched by the held item, never by tool name) says `cancelled`, a receipt with no held item of its own is left as it is, and the reply starts by listing what was stopped (left off when the reply is an approval question, so its yes still works; the list is in the report either way).
- Fresh approval: in the corrected turn any tool that writes, saves, sends, deletes or changes something (everything except reads such as weather, web search or reading a file) is held and Arty asks `Before I do that, I need your OK: ... Shall I go ahead?` in the same words it uses for that action anywhere else (a plain description of the action when it normally needs no OK), even if the original branch had a yes for the same action: a yes from before the correction never carries over, and a pending allow card is not used by it. The next plain yes in the new branch approves it the usual way, once. The corrected turn also skips Arty's quick replies that act straight from the words (timers, saving a fact on request and the like), answer-later offers and their answers, setting a reminder the model only described, follow-up notes, revision plan offers and saving facts to memory.
- The job's `arty` report carries `"fix": {"heard", "voice", "receipts": [{"tool", "arguments", "state", "summary", "action"}], "cancelled": [summaries], "fresh_approval": true, "note"}` so the app can show the receipts and the note that an earlier OK doesn't carry over.

Comparing runs the corrected message on two models with exactly the same context, so the owner can see which one heard it right. Nothing is ever carried out in a comparison.

| | |
|---|---|
| `GET /v1/chat/compare` | `{"available", "reason", "models": [{"model", "label", "quantization", "quantization_note"}]}`: the chat models on this server that can be compared, with each one's exact engine name and the quantization the engine reports for it (`null` with the note `not reported by the engine` when it reports none; it is never guessed). Not available when `one_model` is on or fewer than two local chat models are downloaded, and `reason` says so; fix and retry still works then |
| `POST /v1/chat/compare` `{"messages": [...], "models": ["first", "second"], "chat_id"}` | start a comparison (202 `{"id", "state", "models"}`). `messages` is the new branch up to and including the corrected message, which may carry the same `"fix"` as above (its note and receipts become part of the shared context; send the chat's `chat_id` so the receipts of that chat's turns are found). Both models get the same system text, the last 20 user and assistant messages (each cut at 4000 characters) and, as tools, the receipts' tools. A call to a reading tool gets the receipt's recorded result; a call that would write or change anything is held, never run, and answered `Held, not run`. 400 for anything but two different local chat models or a last message that isn't the user's; 409 when `one_model` is on or while another comparison or failure-case replay runs. It waits while the GPU is busy (reserved, training, a PC-only model or a background task; `state` is `waiting` with `waiting_for`), for at most 30 minutes, then each model gets room on the card in turn (never two at once), each call unloads it, and the main model comes back after |
| `GET /v1/chat/compare/{id}` | `{"id", "state": "running" \| "waiting" \| "done" \| "failed", "models", "fix", "error", "context": {"messages": [{"role", "content", "cut"}], "left_out", "characters", "tools", "sha256"}, "results": [{"model", "label", "quantization", "quantization_note", "answer", "looked_up", "held", "error", "context_sha256"}]}`. `context` shows the shared context with personal details replaced (as in saved failure cases) and each message cut at 600 characters; every result's `context_sha256` equals `context.sha256`, proving both models got the same context. Only the key that started a comparison can read it. The last 20 comparisons are kept in memory (404 after that, after a restart or for another key) |

Both routes take the main key or a device key, like the chat routes.

## Wait estimate

`GET /v1/wait` says whether a reply would be slow right now and roughly how long it would take, for an app to show before or while it waits:

```json
{"busy": true, "reason": "training", "message": "the GPU is training my own model", "free_at": 1796310000,
 "ahead": 1, "delayed": true, "estimate_seconds": 150, "estimate": "about 3 minutes", "samples": 4}
```

- `busy` and `reason`: the GPU is busy when `/root/gpu-lock` exists (`/run/arty/gpu-lock` when the brain runs as its own account; `gpu_lock`, the path from `jobs.gpu_lock`; a lock the brain isn't allowed to look at doesn't count, and that is logged once), the own model is training (`training`: the training controller at `jobs.trainer_url` says so in its `/status`; when no controller is set or it doesn't answer, the `busy_gpu.training_hours` windows in `brain.json` count, e.g. `["12:00-17:00", "02:30-08:00"]`, none by default), a model that needs the PC is running (`pc_model`), or a background task is in a model call right now (`long_job`; a task waiting on web pages or other tools doesn't count). `message` says it in words. The brain checks in the background every 15 seconds; chats and this route only read the last result and never wait for a check (a result older than 45 seconds counts as not busy).
- `free_at`: Unix time when the training window ends (from the controller's own hours, else from `busy_gpu.training_hours`); null when unknown.
- `words`: the reason and the time as one sentence for every app to show as it is, such as "The GPU is training my own model, so replies are slow. A reply would take about 3 minutes." Only there while `delayed` is true.
- `ahead`: chats being answered now, of every device. `delayed` is true when the GPU is busy or anything is ahead.
- `?answering=1`: for an app that asks while its own reply is being made, so that this reply is not counted: `ahead` is one less, never below 0, and `delayed`, `words` and the estimate follow from that. Any other value counts as not sent. The brain does not check that a reply is being made. It changes only this one answer, and tells no more than the answer without it.
- `estimate_seconds` and `estimate`: the median time of the last replies that used the home model in the same state (busy for the same reason, or not busy), times `ahead` plus one. Only replies that started while no other chat was being answered are timed, so the time doesn't already include waiting in line; agent mode and remote models are left out. With fewer than 3 such replies timed since the brain started there is no number: both are null, never a guess. `samples` is how many replies were timed in that state. Replies answered without the model (quick answers) are not timed.
- `"wait_estimates": false` in `brain.json` leaves the numbers out (the busy fields stay).
- A running chat job carries the same object as `wait`, counting the chats ahead of it.

## PC model sessions

A model listed in `brain.json` `manual_rpc_models` runs partly on the PC's GPU over RPC. While its runner is listed,
background work (queued tasks, memory extraction, lectures, scheduler jobs, reloading the main or picture model, the
room add-on) leaves the GPU to it, as before. A session that takes a short lease for that model can end the
reservation early. Each lease notes the model's runner (by process id and start time) when its holder first takes
it, again at that holder's renewals (at most every 5 seconds), and when it ends. When the last lease for the model lapses or ends,
the runner running then is released only if one of those leases noted it: background work then carries on although
the runner is still listed. If no noted runner is running then, nothing is released, and a runner that only
appeared after the last renewal (a warm-up, an app key) keeps the reservation. A released runner stops counting
until it exits; a new runner of the model is protected again. One case stays open: a client without a lease that
uses the same runner a lease noted (for example a warm-up of the model just chatted with) loses the protection when
that lease ends. Making room on the GPU never unloads a PC model's runner; the engine unloads it itself once idle.

- A chat on a PC model through the brain holds a lease for itself and counts as outside work, so the room waits.
  It is cut short only when the app goes away (a stream closed, or a chat job no longer polled) or the PC is gone.
  While the model call is open, the signs of life are an engine line, CPU time the runner uses, and bytes moving on
  the runner's TCP connection to the PC's RPC worker (the bytes the PC acknowledged and the bytes it sent, read with
  `ss` for the runner's own socket to its `--rpc` address), so cold uploads and long prompt work keep the reply going.
  The brain checks every 5 seconds. The PC counts as gone, the reply is cut and its lease ends, when:
  - that connection was up and is gone at two checks in a row, or its retransmits rise with data waiting to be sent
    while the PC acknowledges no new bytes, at two checks in a row;
  - there has been no line, no CPU time and no bytes moving for `manual_rpc_quiet_seconds` in `brain.json` (default
    180, never more than the patience), the connection open or not. Bytes are compared with the last check that could
    read them. Bytes first seen after a long stretch with no readable check give the link one more window, not a
    fresh start, so a PC that went off during the stretch is cut at the next readable check after it. Raise the
    window when the PC's RPC worker runs on CPU only or its card spills into system memory, since one step there
    can take longer than 3 minutes while healthy;
  - the connection is open but its byte counters can't be read (no `ss`, or output it can't parse), and there has
    been no line and no CPU time for `manual_rpc_connected_silence_seconds` in `brain.json` (default 600);
  - the runner's sockets can't be seen at all, and there has been no line and no CPU time for
    `manual_rpc_patience_seconds` (default 1800);
  - or no engine line has come for `manual_rpc_patience_seconds`, whatever else is seen.
  A runner that restarts starts these checks afresh. A reply that is cut short ends with "(This reply is incomplete:
  ...)" naming why and lists the actions that had already run, `tools_used` ends with `reply_incomplete` and the
  `arty` report has `"incomplete": true`. Its lease ends at once; a finished reply keeps it 5 minutes for the next
  message.
- A client can send a stable id for each turn, as `X-Arty-Turn-Id` or `"turn_id"` in the body (up to 100
  characters), with the chat id (`X-Arty-Chat-Id` or `"chat_id"`). A turn belongs to the owner, the chat and the
  turn id, not to one key or app: Arty's own keys and every approved or linked device key are the owner's, so a turn
  started on the phone can be followed, sent again or stopped from the desktop. A key the brain doesn't accept gets
  401 as everywhere; a turn id that was never started in that chat gets 404, whatever the key. Each request needs its
  own turn id: the same id with different messages (for example a follow-up carrying a tool result) gets `409`. The comparison
  ignores one thing: the battery line the Android app ends a user message with (`<context>the phone is at N% battery
  ...</context>` after a blank line), so a resend whose battery changed still follows the earlier turn. Any other note,
  and typed text that looks like one, counts. Turn records are kept in memory for an hour. A short note of each turn is kept in the
  database for seven days, so a restart doesn't make a turn new again ([below](#a-turn-sent-again-after-a-restart)).
  Without a turn id nothing is recorded and nothing is refused. The Android and iPhone apps send a turn id with every
  chat job, and keep it when the user retries a message that may not have sent, so a message that did arrive is
  followed, not answered twice.
  - Sending the same turn again (same messages) while it runs follows it: streamed, the text so far then the rest;
    unstreamed, the whole answer once it is done, with the same completion id and tool call ids. A finished turn is
    replayed the same way for an hour and runs nothing. A waiting unstreamed resend holds no chat slot, and is
    dropped when its caller hangs up.
  - A turn that failed runs again when it is sent again, and so does a reply that was cut short ("This reply is
    incomplete"), unless the turn was stopped (see below). Neither repeats an action that ran or started in an earlier attempt, whichever model answers: the
    model is told what ran. Every tool counts except known look-ups (searches, inbox and file reads, recaps, lists,
    status checks and the like), which run again; a tool the brain doesn't know counts, so it is not repeated. Those
    steps are kept for an hour, until an attempt finishes whole.
  - `GET /v1/chat/turns/{id}` (same turn and chat headers) returns `{"turn_id", "state": "running" | "done" |
    "failed", "stopped", "partial", "answer", "steps": [{"name", "arguments", "result", "state", "worked"}],
    "last_confirmed_step", "pending", "finish_reason", "heard", "result_cards"}` (`result_cards` is empty unless the turn was spoken). A turn that asked for its steps also has `timeline`. Step arguments and results are cut to 500 characters each.
    `state` is `started`, `confirmed` (the tool was run) or `failed` (it was not). `worked` is `false` when the tool was not run or
    answered with an error, and `null` while it runs or when its action waited in the undo window.
    `heard` is what the person actually heard of a spoken reply, as reported with the stop below, or `null` when no
    client reported it.
    `pending` lists the client tool calls still waiting for the app's decision and the sends or deletes held in their
    undo window from this turn's chat. 404 when there is no such turn.
  - `POST /v1/chat/turns/{id}/stop` stops a running turn: no further tool action runs, and a chat completion still
    waiting for it ends with "Stopped here, as you asked." Answers `{"stopped": true}`, or `{"stopped": false}` when
    the turn had already finished or was too far along: once its tool rounds are over, every action has run and the
    turn finishes with its full, checked answer; 404 when there is no such turn. Sending a stopped turn again, as a chat completion
    (streamed or not) or as a chat job, gives only the text sent before the stop, with `"arty": {"stopped": true}`
    and no tool calls, and does not run the turn again for an hour, whether it then finished, was cut short or failed. A stopped
    chat job hands back the same: its `answer` and `partial` end at the stop and its `arty` has `"stopped": true`.
    The turn's `partial` and `answer` in `GET /v1/chat/turns/{id}` end at the stop too.
    A look-up that is still running (a page, a search, the weather, email or calendar being read, a page being opened in
    the browser) ends at the stop: its connection is closed and its result is thrown away. A tool that may change
    something, such as a click or a send that has begun, is waited for, so that what it did is known. When a
    click had gone through before the stop, the closing words say so, and when it is not known whether it did, they say that.
    A client that speaks the reply can send `{"heard": "<what was spoken before the stop>"}` with the stop. It is kept
    with the turn (up to 8,000 characters) as `heard`, also when the turn had already finished, so the record says how
    much of the reply was really spoken; anything other than text there is a `400`.
    Stopping also withdraws any Allow card that turn raised and nobody has answered, even when the turn had already
    finished or the stop arrives before the card is raised; when it withdrew any, the answer also carries
    `"withdrawn": <count>`, and a
    stop for a turn the brain no longer keeps is still `200` when it withdrew a card. See [Approvals](#approvals).
    A stopped turn also hangs up its streamed model call at once, even while the engine is still loading the model
    or reading the prompt, so the engine and the chat slot are free for the next request; another turn, from the
    same or another client, keeps streaming. (A call to an engine at an https address ends at its next line instead.)
  - Request ids: a chat completion or chat job may send `X-Arty-Request-Id` (8 to 64 letters, digits, `_` or `-`).
    Anything else, or none, gets a fresh id made by the brain. The id is only a label: it is never used to find,
    allow or refuse anything. It is sent back as the `X-Arty-Request-Id` response header on every chat completion
    and chat job start answer, refusals such as 409 and 503 included (and as `request_id` in a chat job's answers),
    and the brain sends it on to the engine with every model call of that turn.
  - `GET /v1/chat/turns/{id}/trace` (same turn and chat headers, the owner's keys only) shows where the turn's time
    went: `{"turn_id", "state", "stopped", "request_id", "marks_ms", "stages_ms", "slowest", "engine_calls"}`.
    `marks_ms` gives `started`, `first_token`, `last_token`, `first_audio`, `cancel`, `slot_released` and `finished`
    in milliseconds after the request reached the brain. `stages_ms` gives `queue`, `gpu_wait` (pauses while the
    engine was busy), `model_load` and `prompt_eval` (summed from the engine's own report), `writing`,
    `to_first_audio` and `stopping` (from the stop to the chat slot being free). Anything not measured is
    `"unavailable"`, never 0. The trace holds no words of the request or reply, lives as long as the turn record (an
    hour) and is 404 after that.
  - `POST /v1/chat/turns/{id}/trace` with `{"mark": "first_audio"}` lets the client that played the reply say when
    the reply's first sound came out (never a filler such as "One moment."); the brain uses its own clock. It is
    400 for any other mark, before the reply's first token, or more than 2 minutes after the turn finished, and 409
    once the turn already has one.
  - `X-Arty-Resumable: 1` (or `"resumable": true`) keeps a streamed turn going for two minutes after its client hangs
    up, so another device can pick it up; other clients keep today's behaviour. A `GET` of the turn renews the two
    minutes.
  - Picking a chat up on another device, also in the middle of a reply. `GET /v1/chat/turns` lists what can be picked up:
    `{"turns": [{"turn_id", "chat_id", "began_on", "asked", "state", "needs_yes", "created"}]}`, the replies being
    written now and those that ended with a question whose [Allow card](#approvals) still waits (`needs_yes`).
    `GET /v1/chat/turns/{id}/follow?after=0&wait=0` with that `chat_id` in `X-Arty-Chat-Id` then gives `{"turn_id",
    "state", "stopped", "over", "text", "next", "replaces", "finish_reason"}`, and with `after=0` also `asked` and
    `earlier` (up to 40 messages before it, text only). Show `text`, then ask again with `after` set to the last `next`
    and a `wait` of up to 55 s: only the words after it come back. Pass `next` on as it is, don't count characters
    yourself. When `replaces` is `true`, put `text` in place of everything shown so far (the checked answer took early
    words back). Stop when `over` is `true`; `allow_card` is then the card the reply raised, or `null`. A yes is given
    by sending the chat on with the same `chat_id`, as on the first device.
    While a device follows, the reply goes on for two minutes after its last call even when the first device is gone.
    A chat needs both a `chat_id` and a turn id to be offered. Private chats, tests, shared places and words passed on
    from someone else never are (`follow` is 404 for them). It is all in memory and costs no model call.
  - Chat jobs (`POST /v1/chat/jobs`) share the same turns: a job and a chat completion with one turn id run once, and
    a job that failed is run again, not handed back, unless it was stopped.
- `POST /v1/pc-session` lets a client that talks to the engine directly hold the reservation:
  `{"holder": "chat-123", "state": "reading"|"replying"|"between_replies"|"ended", "model": "<engine model name>"}`.
  `holder` is 1 to 100 letters, digits, `-` or `_`; pick one nobody can guess. `reading` renews for 5 minutes (the
  model reads the prompt, or a tool step runs), `replying` for 30 seconds (send it as the reply's text arrives),
  `between_replies` for 5 minutes, `ended` releases at once (no `model` needed). The answer is `{"leased": true,
  "seconds": 30}`, or `{"leased": false, "seconds": 0}` when the model is not a PC model or the session ended. Only
  the key that took a holder, or Arty's own key, can renew or end it (409 otherwise). 400 for anything else. Same
  keys as `/v1/wait`. Leases live in memory: after the brain restarts, the next renewal takes the session again.

### A turn sent again after a restart

The brain notes every turn that comes with a turn id in the table `turns_taken` for seven days: a scrambled id, whose it
is, its state, when it began and ended, which monthly file of the chat history holds the answer, and which tools changed
something. The Android and iPhone apps send a held message again by themselves for up to 50 minutes, and by hand at any
later time; a resend after the seven days is a new turn. The seven days go by the computer's clock: if that runs a week or more
ahead, the notes are cleared early, and a resend then runs again. The note holds no words of the question. While a turn runs it may
hold the first line of what one of Arty's own tools reported ("Added milk."), with secrets taken out; that goes when the turn ends, is
stopped or fails, and is never there for a private or shared turn. For an answer of a chat only model
it also holds a mark, not words: whether the line stood under the answer, and whether Arty's own gentle words came first. With it the
answer comes again as it was shown. A private turn has no such mark. The whole note goes when its chat is deleted,
also when a turn there was cut off before its end. Of a turn that had changed something, or whose note can't be read, only the
scrambled id stays, for seven days from then: no words, no chat and no person. If that turn is sent again, it doesn't run, and one
sentence says that its chat was deleted.

When the same id comes again and the brain no longer has the turn in memory:

- The turn had ended: the kept answer comes from the chat history, and nothing runs. When the answer isn't kept (a private
  turn), the turn runs again if it had changed nothing. Otherwise one sentence says what was done.
- It had begun, and nothing had changed: it runs again.
- It had begun, and something had changed: it does not run again. One sentence says what was done, what can't be known, and
  that the rest wasn't done, so the owner can ask for the rest.
- It was stopped: it stays stopped.
- The note can't be read, because it is damaged or a newer version wrote it: nothing runs again. One sentence says that some of it
  may have been done, and that the owner can ask again.
- Its chat was deleted: nothing runs again and one sentence says so. For a turn that had changed something, or whose note couldn't be
  read, this holds for seven days after the chat was deleted, also after a restart. Any other turn is a new one after a restart.
- The same id with other words gets `409`, and the note stays as it was.
- Two requests with the same id at the same moment make one turn.
- Actions for the phone, and calls for tools an app sent along, are handed out again, because the app carries them out. When the
  turn had also changed something it does not run again, and one sentence says that they were not sent again.

Before a tool that can change something runs, the brain writes down that it is starting, and afterwards how it went. A crash
between the change and the second note leaves the first one: Arty then says it can't tell whether that went through, and
doesn't repeat it. "Already done" is only said of a step whose result says that it changed something. A step that found nothing or was
turned down counts as no change; of one that failed, or whose result says neither, Arty says that it tried and what to check. A send or delete that was still in its undo time is told
as not done. A database that is locked or full never stops a chat: the note is left out with a line in the log, and a restart
just then can run that turn again. After a power cut the last note of a change made without the model ("add milk to my list")
can be missing too.

What gives a request its id:

| Way in | Id | Sent again? |
|---|---|---|
| Android and iPhone apps | `turn_id`, one for each message | Yes, with the same id. Retry on a reply that failed makes a new id |
| Desktop app | `X-Arty-Turn-Id`, one for each request | No |
| Spoken requests | `turn_id`, one for each request | No |
| Telegram and Discord bots | one for each message | No. Telegram moves on to the next message before it answers one |
| WhatsApp bot | no turn id | The bot keeps the message ids of the last day itself |
| Group and guest chats, `POST /v1/tasks`, `POST /v1/tools/{name}` | none | A repeat counts as new |
| Other programs | the turn id they send, or none | Without one, a repeat counts as new, but a yes that was used isn't used twice |
| Scheduled tasks | the row of the schedule | No. It moves on before the task is made, so a crash can lose a run but not repeat it |
| Background tasks | the number of the task | No. A task that was cut off fails and says what it had done |
| Questions kept for later | the number of the question | Yes, they only look things up |

A version of the brain from before this table leaves it alone and works as it did.

## Answering later

When the GPU is busy (same check as `GET /v1/wait`), a chat message that would need the model gets an offer instead of a slow answer, with `tools_used: ["later_offer"]`: "The GPU is training my own model, so a reply would be slow (about 3 minutes right now). Want me to get back to you when it's free? Say yes and I'll send you the answer when it's ready, or say now and I'll answer anyway." The estimate is only there when `GET /v1/wait` has one.

- The next message decides: "yes", "ok", "sure", "later" or "get back to me" queues the question (`tools_used: ["later_queued"]`, the model isn't asked); "no", "now", "answer now" or "I'll wait" answers the question straight away; anything else is answered as a new message. One offer per conversation. A "yes" that is sent again, for one after a lost connection, doesn't ask a question again that was answered meanwhile, if the app sends each message's `time`: the reply says where the answer is.
- "No rush", "no hurry", "whenever you're free" or "get back to me" in the message itself queues it at once when the GPU is busy (`later_queued`). With the GPU free, every message is answered as usual.
- Never offered or queued: spoken messages (voice mode), messages with a file or picture, remote models, messages under 4 words, undo words, and anything that needs doing now or needs you there. A request to Arty to change or send something counts: a clause that starts with, or follows "please", "can you", "could you" or "I want you to", one of add, delete, remove, cancel, clear, send, forward, email, text, save, remember, forget, mute, restart, reboot, shut down, kill, unload, tidy, clean up, sort out and the like, or make, set, change, book, order, run, open, move or update with something Arty's tools change after it (a list, note, reminder, calendar, meeting, email, timer, alarm, table, music, desktop and so on), or "tell", "let" or "ask" someone. Questions such as "how do I change a tyre" or "what should I order at a Thai restaurant" can still wait, as do reminders, timers, the screen or camera, quizzes, "now", and Arty's own switches and chores (weekly recaps on or off, server alerts, desktop decorating, "study how I write", restoring memory, list and calendar adds); those are answered straight away.
- A queued question is answered with look-up tools only (web search and reading, weather, sums and dates, reading your calendar, lists, notes and memory). Nothing is sent, added, changed, deleted, booked or started, and none of the chat's quick changes (switches, desktop, style, lists, memory) run. When answering would need that, the answer says what Arty would do and asks you to say yes in chat.
- When the GPU is free and you're not chatting, the brain answers the queued question that is first in [line](#the-line-for-the-graphics-card), with the last few messages of the chat it came from. The answer arrives as a notification in Updates ("Arty got back to you", category `arty`, with the question and the answer), is saved in the chat history like any turn, and is kept on the item.
- A queued question goes to the model with the time it was asked, even when the "yes" to the offer comes days later (the expiry still counts from the "yes"), so "tomorrow" in a question asked late in the evening and answered after midnight is read from the day it was asked.
- At most 10 wait at once (`"later_queue": {"most": 10}`, up to 50); with the queue full there is no offer and the message is answered straight away (a "yes" that finds it just filled up is answered straight away too). A question still waiting after 12 hours (`"expire_hours": 12`, up to 72) is dropped with a "Couldn't get back to you" notification. One being answered when the brain restarts is answered again after it starts. `"later_queue": false` turns it all off.

| | |
|---|---|
| `GET /v1/later` | `{"items": [{"id", "message", "status", "state_words", "answer", "tools_used", "client", "created", "finished"}], "waiting", "jobs": [{"id", "title", "status", "state_words", "answer", "created"}]}`, newest first. `state_words` is the state as every app shows it ("Waiting, number 2 in line, starts in about 4 minutes"). `jobs` holds background tasks that wait, run or need an answer, and those that finished in the last day; it is empty when `status` is given (a question passed on from someone else starts with "Someone's message you passed on:"); `?status=waiting\|answering\|done\|failed\|cancelled\|expired`, `?limit=` (default 30) |
| `POST /v1/later` | queue a message from an app's own "answer later" button: `{"message": "...", "client": "android", "context": [{"role": "user"\|"assistant", "content": "..."}]}` (context optional, the last 6 are kept). 201 with the item; 200 with the item already waiting when the same message is queued twice; 400 when it can't wait (says why), 409 when the queue is full, 403 when switched off |
| `POST /v1/later/{id}/front` | answer it next: 200 with the item, 409 when it isn't waiting, 404 when unknown |
| `DELETE /v1/later/{id}` | cancel one that is still waiting: 200 with the item, 409 once it is being answered or done, 404 when unknown |

Arty's own keys see every question and job. A device key sees, cancels, moves and shares only the questions and sees only the jobs asked for from that device; the rest are 404 to it. Questions that were queued before the brain kept who asked show only with Arty's own keys. The same question asked from two devices is kept once for each.

## Share links

A read-only link to one finished result, for someone without a key. The brain copies the result when the link is made, so later changes to the task, the chat or memory never reach it.

| | |
|---|---|
| `POST /v1/shares` | `{"kind": "task"\|"later", "id": 12, "hours": 168, "title": "...", "files": ["<file id>"]}`. `kind` and `id` name a background task that is `done` or an answer-later item that is `done` (anything else is 409, an unknown id 404). `hours` is optional, a whole number from 1 to 720 (30 days), default 168 (a week). `title` is optional (at most 120 characters; a task's own title or a later item's question otherwise). `files` is optional: at most 3 ids of files the result itself links to (`/arty-files/{id}/...`), each at most 10 MB; they are copied, so they outlive the usual 24 hours. 201 with `{"id", "kind", "source_id", "title", "created", "expires", "files", "path", "url", "reach"}`; `path` is `/shared/{token}` and is shown only here |
| `GET /v1/shares` | `{"shares": [{"id", "kind", "source_id", "title", "created", "expires", "files", "reach"}]}`, live links newest first. No token: the brain keeps only a SHA-256 hash of it, so a lost link can't be shown again; make a new one |
| `DELETE /v1/shares/{id}` | revoke at once: 200 `{"ok": true}`, 404 when unknown. The copy and its files are deleted |

- Keys: the main key, the app key or an approved device key. Room keys and requests marked `X-Arty-Other-Account: 1` are refused (403), and no key is 401.
- What is shared: a task's title and result, or a later item's question and answer, nothing else. No chat history, earlier messages, instructions, memory or other files. File links in the text become `[file: name]` without their download token, and likely secrets are masked; check before sharing. That covers what the logs hide plus passwords written in a sentence, email addresses and home network addresses, but it can miss things. At most 100 links are live at once (429 after that) and a result over 100,000 characters is 413.
- `GET /shared/{token}` needs no key: a plain HTML page with the text escaped, no scripts (`Content-Security-Policy: default-src 'none'` plus the page's own style), `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex`, `X-Content-Type-Options: nosniff` and `frame-ancestors 'none'`. Keys and cookies sent with it are ignored and none are set. `GET /shared/{token}/files/{n}` downloads an included file as an attachment. An unknown, run-out or revoked token is the same plain 404 page. Each address may open 60 share pages a minute and each link may be opened 120 times a minute (429 with `Retry-After` after that). The token is left out of the brain's log.
- `url` starts with `BRAIN_SHARE_URL` from `/srv/ai/secrets/brain.env` when it is set, for example `https://arty.<your domain>` once share links are let through Cloudflare (see [cloudflare.md](cloudflare.md)). Without it, `url` uses `BRAIN_PUBLIC_URL`, the brain's own address.
- `reach` is on every made and listed link: `"anywhere"` when `BRAIN_SHARE_URL` is an `https` address whose host is not a private, LAN or loopback address or a home-only name (no dot, or ending `.local`, `.lan`, `.home`, `.internal`, `.localdomain` or `.home.arpa`), otherwise `"home"`: the link only opens on the home network. The apps say "Works anywhere" or "Only opens on your home network" under a new link.

## Notifications

`POST /v1/notify` `{"title": "...", "message": "...", "category": "..."}` sends to Updates in the Arty phone and desktop apps. `category` is optional: one of `email`, `server`, `tasks`, `approvals`, `reminders`, `calendar`, `lectures`, `arty` or `other`; anything else, or none, is `other`. The apps let the user switch each category's phone notifications off. Every notification goes there and nowhere else (not Telegram or Discord); only Allow cards also go to the bots (see [Allow cards](#allow-cards)).

## Announcements (what Arty tells you)

- `GET /v1/announcements?after=<id>&wait=<seconds>`: everything Arty has notified you about since `after` (reminders, briefings, task results, approvals, Uptime Kuma alerts), oldest first, as `{"announcements": [{id, kind, category, title, message, task_id, actions, card, check_in, created}], "last": <id>}`. With `wait` (up to 55 s) it waits for one to arrive. Call with `after=0&wait=0` first to learn `last`, then follow from there. `kind` is `reminder`, `approval` (with `task_id`, `actions`, e.g. `approve`/`deny`, and `card`, the id of the Allow card it is about), `answered` (an Allow card for `task_id` was answered, withdrawn or expired; see [Allow cards](#allow-cards)), `check_in` (see [Check-ins](#check-ins)), `opener` (see [Chats Arty starts](#chats-arty-starts)), `alert` or `message`. A `message` over 4,000 characters ends in a line that says it is cut. An approval is kept whole up to 20,000; a longer one ends in such a line too and has no `approve` in `actions`, and its whole text is in the `waiting.message` of its task. `category` is one of the `POST /v1/notify` categories, set by whatever sent it (announcements from before categories are `other`); older apps ignore it.
- `POST /hooks/alert?token=<ALERT_TOKEN>`: Uptime Kuma's webhook (secret in brain.env). Recorded in the feed only.
- `POST /hooks/notify?token=<ALERT_TOKEN>` `{title, message, urgent}`: alerts from the homelab (the Proxmox host's `arty-notify`, its notification target "arty", the security watch), shown as alerts.
- Both hooks above are server alerts, which are held by default: kept (the newest 100, urgent ones too) and never pushed. Ask "any server problems?" or "server alerts" in any chat to see the new ones: urgent ones first, then the newest, ten at a time ("show more server alerts" for the rest). Alerts delivered live are kept too, already marked as seen. At most 100 are kept: seen ones are dropped first, then unseen ordinary ones, and unseen urgent ones last. If the state file cannot be read, new alerts are kept in memory (and the reply says the file cannot be read) until it is fixed or the brain restarts. Say "turn server alerts on" to get them as they happen, and "turn server alerts off" to hold them again; set `"server_alerts": "on"` or `"held"` in `brain.json` to fix it there, and the brain.json value wins over chat. They are kept in `SERVER_ALERTS_STATE` (default `/srv/ai/brain/state/server-alerts.json`). While they are held, a service going down starts no self-heal offer either.
- The morning (08:00) and evening (22:00) briefings are ordinary schedules; ask Arty to move or cancel them.

## Online models

All five need Arty's own key; a device key gets a 403. Every success answers the whole list. How it behaves is in
[Online models](online-models.md).

| Request | What it does |
|---|---|
| `GET /v1/online-models` | `{"providers": [...], "auto_model", "takeover_model", "styles"}`. A provider shows `id`, `name`, `address`, `style`, `models` (each with the `id` to pick it by, as `arty/<id>`, and `trusted`), `monthly_cap`, `month`, `spent_this_month`, `timeout_seconds`, `reply_limit_field`, `has_key`, `header_names` and `warnings`. The key and the header values are never sent back |
| `PUT /v1/online-models/<provider>` | adds or replaces a provider (the id is 1 to 32 small letters, digits or -). 400 with the reason when a field is wrong |
| `PUT /v1/online-models` | `{"auto_model", "takeover_model"}`, either or both: the id of an added model, or null to turn it off |
| `PUT /v1/online-models/<provider>/trust` | `{"model", "trusted", "agreed", "owner_key"}`: gives a model [the rights of the home model](online-models.md#trusting-a-model), or takes them back. Without the right `agreed`, switching on is a 409 `needs_approval` whose `message` says who gets the data and whose `agree` is the code to send back as `agreed`. Without Arty's own key typed again as `owner_key` it is then a 403 `needs_key`. 404 if there is no such model |
| `DELETE /v1/online-models/<provider>` | removes it with its key; its spending this month is kept. 404 if there is none |

A change that carries a risk answers 409 with `type` `needs_yes`, and 403 with `needs_key` while the key is missing or wrong,
as [under Settings](#settings). Send it again with `agreed` and `owner_key` beside the other fields. `DELETE` takes them as a
JSON body.

Fields of a provider:

| Field | Meaning |
|---|---|
| `name` | what to call it |
| `address` | the base address, such as `https://api.example.com/v1`: https, or http on this machine or the home network |
| `style` | `chat` (posts to `<address>/chat/completions`, key as a bearer token) or `messages` (posts to `<address>/messages`, key in `x-api-key`) |
| `key` | write only. Leave it out to keep the saved one; a new scheme, host or port needs it sent again. May be empty for a local address |
| `models` | 1 to 30 of `{"model", "label", "input_price", "output_price"}`: the service's model name, an optional friendly name, and the price of a million input and output tokens |
| `monthly_cap` | the most to spend in a calendar month, in the same money as the prices; null for no limit |
| `timeout_seconds` | how long to wait without hearing anything, 1 to 600, 60 if left out. A reply never takes longer than 10 minutes |
| `headers` | extra headers the service asks for, such as a version. Write only, kept and dropped like the key |
| `reply_limit_field` | `max_tokens` (default) or `max_completion_tokens`, for `chat` services that want the newer name |

## Settings

All need Arty's own key; a device key gets a 403. What can be changed and what can't is in
[Changing settings in the apps](settings-in-apps.md). Reading always works. Everything else answers 403 until
it is [switched on on Arty's own machine](settings-in-apps.md#switching-it-on) (`"settings_in_apps": true` in `brain.json`), and `why_not` names the command. `<group>` is `models`, `rules`, `connections` or `home`.

| Request | What it does |
|---|---|
| `GET /v1/settings` | `{"groups", "can_change", "why_not", "safety_floors", "file_only", "services"}`. A service only says `is_set` |
| `GET /v1/settings/<group>` | `{"revision", "can_change", "why_not", "settings": [...]}`. A setting has `name`, `label`, `help`, `kind`, `value`, `is_set` (false: the value is the default), `limits`, `fixed` (entries that stay), `changed_by` and `needs_restart`. Models and rules also list the engine's `models` and `engine_answers`, each model with its `tier_label`; models also has `main_model` (`model`, `label` and `tier_words`) for the button that runs its check-up; connections list `styles` and `reply_limit_fields`; `home` lists Home Assistant's `devices`, see below |
| `POST /v1/settings/<group>/check` | `{"values": {name: value}}` checks without saving: `{"changes", "asks", "needs_key"}` |
| `PUT /v1/settings/<group>` | `{"revision", "values", "via"}` saves all or nothing and answers the new group with `saved` and `warning`. `null` goes back to the default. `via` is the app, as for Allow cards |
| `POST /v1/settings/connections/test` | `{"id", "provider", "model"}` asks the service one short question with the fields sent, saved or not: `{"works", "model", "message"}`. The first model is used if `model` is left out. An address inside the home network answers 409 `needs_yes` first: send it again with `agreed`, no key needed. More than 6 a minute get a 429, before any such question |
| `GET /v1/settings/versions` | the last 50 changes, newest first: `id`, `time`, `who`, `source` (`app`, `undo` or `outside`), `group` and `changes` |
| `POST /v1/settings/versions/<id>/check` | what undoing it would change, with `group` and `revision`. `{"keys": {connection: key}}` gives back the key of a removed connection |
| `POST /v1/settings/versions/<id>/undo` | `{"revision", "keys", "via"}` undoes it |

| Answer | Meaning |
|---|---|
| 400 with `problems` | nothing was saved. Each key is a setting, or `setting/entry` for one entry of it, with the reason |
| 409, `type` `changed_elsewhere` | the group changed since `revision`. Read it again |
| 409, `type` `needs_yes` | `asks` holds a sentence for each risky change. Show them, then send the request again with `agreed`, the list of those exact sentences, and `owner_key`, Arty's own key typed again |
| 403, `type` `needs_key` | the yes was given, but `owner_key` is missing or wrong |
| 503 | `brain.json`, the saved connections or the list of changes can't be read or written, such as on a full disk. Nothing was changed |

`home` has one setting, `home_devices`: an object with an entity id for each ticked device and `"allowed"` or, with the second tick,
`"may change"`; at most 60. Its answer also has `home_answers`, `why_no_list` (a sentence when Home Assistant is off, slow, not set up or refuses the
key), `notes` and `devices`: `id`, `name`, `room`, `kind`, `may` (what Arty may do with the first tick) and `change` (the sentence of
the second tick, empty when there is none). Names and rooms come from Home Assistant: show them as text. Reading the list takes at
most 15 seconds. The list is read in pieces, up to 64 MB, and only the fields Arty needs are kept, up to 2 MB: enough for more than
10,000 devices. A new `"may change"` answers 409 `needs_yes`. `null` empties the choice.

The changes are kept in `SETTINGS_VERSIONS_FILE` (default `/srv/ai/brain/state/settings-versions.json`), without keys or
header values.

## Models on the engine

[In plain words](settings-in-apps.md#download-and-remove-models). All need Arty's own key; a device key gets a 403. Downloading, removing
and choosing a card also need `"settings_in_apps": true`, otherwise they answer 403.

| Request | What it does |
|---|---|
| `GET /v1/engine/models` | `{"can_change", "why_not", "card_bytes", "free_bytes", "models", "offers", "left_out", "offer_note", "only_lists", "cards", "cards_note", "cards_how", "no_card_choice", "downloading", "last_download", "limits"}`. A model has `name`, `label`, `bytes` (0: not told), `fits` (null: not known), `in_use` (empty when it can be removed) and `card` (null, or `now`, `suggested` and `why`, in words). `offers` are the models the engine says fit, best first: `name`, `why`, `bytes` (0: not told), `is_estimated`, `fits` (`fits`, `partly` or `unknown`) and `why_not` (empty when it can be downloaded). `left_out` has `name` and `why`. `cards` has `id`, `name`, `bytes` and `free_bytes` (null: not known); `cards_how` says how a card is set and is empty with fewer than two; `no_card_choice` is a sentence when there is nothing to choose, otherwise empty. `free_bytes` is null when Arty can't see the engine's disk, `limits` are sentences to show |
| `GET /v1/engine/models/download` | only `downloading` (`name`, `total`, `completed`, both 0 before the engine tells a size; they count for the part it is at) and `last_download` (`name`, `ok`, `cancelled`, `message`). Ask every 2 seconds while one runs |
| `POST /v1/engine/models` with `{"action": "download", "model"}` or `{"action": "remove", "model"}` | does nothing yet: 409 with `error.type` `needs_approval`, the question in `error.message` and `error.agree` |
| the same with `agreed` | does it, with `agreed` set to that `error.agree`. It counts once, for that model as it was at the question, for 15 minutes; otherwise the question comes again. A download goes on after the answer `{"done": true}` |
| `POST` with `{"action": "cancel", "model"}` | hangs up on the engine, which ends the download |
| `POST` with `{"action": "choose_card", "model", "card", "via"}` | asks first like the others, then sets the graphics card. `card` is `auto`, the `id` of a card, or `file` to go back to the engine's own file. `via` is the app, as for Allow cards. With `agreed`: `{"done": true, "warning"}`, where `warning` is empty or a sentence to show |

**The card of a model.** With an engine that takes a choice from an app, `card` of a model also has `set_by` (in words), `note` (why the engine doesn't use a
choice, or empty), `fits` (null: not known) and `fits_why`, `waits` (it is loaded on another card until its next load) and `choices`: `card`, `words` and
`is_now`. `suggested` is the same as `now` when the engine suggests nothing. `choices` is empty when there is nothing to choose. A model with a choice stored in the engine,
also one it doesn't use, always has `auto` and `file` there, even with one card or none, and `no_card_choice` is then empty. Other engines have none of these
fields, and `cards_how` says why. A yes covers the model, the card and all the question says. A change stands in
[`/v1/settings/versions`](#settings) with the `group` `engine_cards` and `before` and `after` in words, and is undone there without a further question. 409
says what the engine refused, or that nothing was changed although it said yes. 503 also says that Arty can't tell whether the engine made the change. A change
is noted only once the engine's answer or a second look shows it.

404 means that the model isn't there or isn't one the engine offers. 409 without `needs_approval`: it is in use, it is here already, its size isn't known, another
download runs, there is too little room, or the engine refused, in its own words. 503: the engine is silent or can't be read, or Arty can't tell which model a job's name
stands for. A download that runs is noted in `MODEL_DOWNLOAD_FILE`
(default `/srv/ai/brain/state/model-download.json`), so that a restart in the middle is told. `ARTY_ENGINE_MODELS` (default `/srv/ai/arty-engine/models`) is the
folder whose disk is looked at, if the engine runs on this machine.

## Extra runtimes

The engine can offer programs of other projects that run a model in place of its normal runtime
([in plain words](settings-in-apps.md#extra-runtimes)). Both requests need Arty's own key; a device key gets a 403. They go to
the engine set in `ARTY_ENGINE_URL` and nowhere else. `settings_in_apps` isn't needed: the engine has a setting of its own.

| Request | What it does |
|---|---|
| `GET /v1/engine/extra-runtimes` | `{"switched_on", "switch_note", "read_at", "best_pick": {"id", "why"}, "runtimes": [...], "models", "installing", "last_install"}`. With `?model=<name>` the engine also looks at that model's file. `switched_on` is the owner's switch in the engine, `read_at` when it last read the machine, `best_pick.id` null when there is none, and `models` the models to choose from. The names are the engine's own, and its texts are cleaned and cut |
| `POST` with `{"action": "check", "model"}` | the engine reads the hardware again; answers with the list. `model` is optional |
| `POST` with `{"action": "install", "id"}` | installs nothing: 409 with `error.type` `needs_approval`, the question with the engine's size and licence in `error.message`, and `error.agree` |
| `POST` with `{"action": "install", "id", "agreed"}` | installs it, with `agreed` set to that `error.agree`. It counts once, for that runtime and the engine's whole text about the size, the licence and the rest of the question, also what was cut, and its `sha256` if it names one, for 15 minutes; otherwise the question comes again. `{"done": false}` means it still runs: `installing` and then `last_install` (`ok`, `message`) tell how it went, until the brain restarts |
| `POST` with `{"action": "use", "id", "model"}` | the model runs on it from its next start: `{"done": true}` |
| `POST` with `{"action": "normal", "model"}` | the model goes back to the normal runtime |

**What a yes covers.** Arty compares what the engine lists at the question with what it lists at the yes. It then sends the engine `{"action": "install", "id", "agreed": true, "terms"}`. `terms` is the SHA-256 of a JSON list, written as Python's `json.dumps` does with `sort_keys`, of the runtime's `name`, `version`, `licence`, `licence_notice`, `start_note`, `official_project`, `download_mb` and `sha256` (null for one it doesn't name). An engine that doesn't know `terms` ignores it. With such an engine nobody notices a change between Arty's last look and the start of the install, and with one that lists no `sha256`, Arty can't notice that only the checksum changed.

A runtime has `id`, `name`, `summary`, `version` (empty unless it is a short plain version), `licence`, `licence_notice`, `official_project`, `download_mb` (null when there is no download with a known size), `requirements` (each `needs`, `has` and `status`: `met`, `not met` or `not sure`), `not_stated` (what its maker doesn't say), `reads` (kinds of model files), `can_run`, `greyed_out`, `why_not`, `can_be_installed`, `installed`, `install_note` (why there is no download yet), `start_note` (why it can't be started), `models` (those that use it) and `went_back` (a model and why it is on the normal runtime again). Unless there are lines and every one is `met`, `can_run` and `can_be_installed` are false and `greyed_out` is true, whatever the engine says.

| Answer | Meaning |
|---|---|
| 404 | this engine doesn't know extra runtimes, or the runtime isn't on the list any more |
| 409 | the engine refused, with its own words in quotes; its switch is off (`"extra_runtimes": true` belongs in the engine's own `engine.json`); a requirement isn't met for certain; the runtime isn't ready yet; the engine names no size, licence or plain version; or another install is still running |
| 503 | the engine is silent or too slow, or another program answered at its address |

## Watchers and quiet hours

Both belong to the owner: they need a key (an unkeyed call gets 401) and are kept on the brain, so every app shows the same settings.

**Quiet hours.** While they apply, notifications are held and sent as one summary ("While you were away: N held", category `arty`) on the first scheduler tick after they end. The summary cuts each one to a line; one with buttons, and one about a [homelab plan](#homelab-plans), is sent whole on its own instead. Switching quiet hours off releases what was held the same way. The urgent alerts below are never held. Held items are kept in `QUIET_HOURS_STATE` (default `/srv/ai/brain/state/quiet-hours.json`, newest 200). If that file cannot be read, nothing is held back.

| Call | Answer |
|---|---|
| `GET /v1/quiet-hours` | `{"enabled", "timezone", "windows": [{"days": ["mon", ...], "start": "22:00", "end": "07:00"}], "quiet_now", "held", "urgent": [{"id", "label"}]}` |
| `PUT /v1/quiet-hours` | the same object without `quiet_now`, `held` and `urgent`; answers the saved settings. 400 with the reason for an unknown time zone, a bad day or time, a window whose start and end are the same, more than 7 windows, or `enabled` with no window |

- `timezone` is an IANA name such as `Europe/London`. Times are the wall clock in that zone, so the window follows summer time changes.
- A window whose end is before its start runs overnight and belongs to the day it starts on: `{"days": ["fri"], "start": "22:00", "end": "07:00"}` is Friday 22:00 to Saturday 07:00.
- The urgent list is fixed and returned in `urgent`: `needs_you` (an Allow card or a safety refusal that needs you), `service_down` (a server or service goes down, including Uptime Kuma alerts), `backup_failed` (the backup script's urgent alert through `POST /hooks/notify`), `disk_full`, and `urgent_watcher` (a watcher you marked urgent starts failing). Any notification sent as urgent goes through, whatever its category, and owner-set reminders (category `reminders`) are delivered on time. Everything else is held with its full payload: a held notification that has buttons is delivered unchanged when quiet hours end, the rest are listed in the one summary. Uptime Kuma "back up" notices follow the same rule. Held items are removed only after they were delivered.

**Watchers.** A watcher is an entry you configure: it makes read-only checks (`GET` only, nothing else is ever sent) and tells you only when its state changes.

| Call | Answer |
|---|---|
| `GET /v1/watchers` | `{"watchers": [...], "kinds": {kind: {"label", "takes", "min_minutes", "default_minutes", "unit", "threshold": {"min", "max", "default"}}}, "limits": {"max_watchers", "max_checks_per_hour", "cooldown_minutes"}}`. Each watcher: `id`, `name`, `kind`, `target`, `workflow`, `threshold`, `interval_minutes`, `urgent`, `enabled`, `state` (`unknown`, `ok` or `failing`), `detail`, `last_checked`, `last_notified` |
| `POST /v1/watchers` | `{"name", "kind", "target", "workflow", "threshold", "interval_minutes", "urgent", "enabled"}` (only `name` and `kind` always needed); 201 with the watcher, 400 with the reason |
| `PUT /v1/watchers/{id}` | any of the fields above (the kind cannot change); 200 with the watcher, 400, or 404. Changing the target, workflow or threshold forgets the old state |
| `DELETE /v1/watchers/{id}` | `{"ok": true}`, or 404 with `{"ok": false}` |

Kinds: `model_server` (`target` is the address; ok while it answers with anything below 500; redirects are not followed), `ci_run` (`target` is `owner/name` of a public repository and `workflow` an optional file such as `tests.yml`; failing after a finished run that failed, timed out or did not start; read from the public GitHub API, no token; if GitHub says no (403, 404, 429) or does not answer, the check is "couldn't check" and the state stays as it was), `scheduled_jobs` (failing while a background job is failing or paused after failures), and the bottleneck checks `slow_speed` (median tokens a second of the last replies under the limit; needs 3 replies in the last 30 minutes), `gpu_memory` (percent of the graphics memory budget in use), `queue_backlog` (answer-later questions plus chats waiting) and `disk_space` (percent of the disk holding the state folder; always urgent).

Limits: each kind has a minimum interval (5 minutes, 10 for `ci_run`, `scheduled_jobs` and `disk_space`), at most 24 hours. `limits` come from the `watchers` section of `brain.json` and are clamped: `max_watchers` (default 10, at most 20), `max_checks_per_hour` (default 60, at most 120; adding or enabling a watcher that would push the total over it is refused, and the runner also stops at it) and `cooldown_minutes` (default 30, 5 to 1440). A change is announced once per cool-down: ok to failing and failing to ok each send one notification (category `server` or `tasks`), and a change that happens inside the cool-down is announced when it ends if it still stands. State is kept in `WATCHERS_STATE` (default `/srv/ai/brain/state/watchers.json`). A model server address must be `http` or `https` with no name or password, no trailing dot and no number-only host forms such as `2852039166` or `0xa9fea9fe`. At every check the host is looked up, every address it gives must be allowed (this computer and the home network are; link-local such as 169.254.0.0/16 and fe80::/10, multicast, unspecified, 0.0.0.0/8 and the cloud metadata names are not), the connection goes to the address that was checked, and redirects are never followed. What a watcher shows is only fine, failing or "couldn't check" and the HTTP status class (such as 2xx); never a body, a name from the server or an error text. CI notices say only the conclusion of the latest finished run.

## Pictures

Arty draws when a chat asks for it ("draw me a boat on a lake", see [Making pictures](image-making.md)). There is no route that takes a wish: the chat is the only way in. An app says it can show pictures by sending `"features": ["pictures"]` (next to any other features) and a `chat_id` with its chats and chat jobs. Without both, the person gets a plain line saying that this app can't show them.

An app that sends its own tools gets pictures too when it names the feature. Without it, its own tools decide.

The reply comes at once and says that Arty is starting. Its `arty` report carries `picture`, in the same shape as below. Ask for that picture every few seconds until its `state` is neither `waiting` nor `drawing`.

| Call | Answer |
|---|---|
| `GET /v1/pictures/status` | `{"available": true or false, "reason": "one plain sentence"}`, for the app's settings |
| `GET /v1/pictures?chat={chat_id}` | `{"pictures": [...]}`, oldest first |
| `GET /v1/pictures/{id}` | `{"id", "state", "note", "created", "description", "made_by", "private", "has_picture"}`, or 404 |
| `GET /v1/pictures/{id}/image` | the PNG, or 404 until the picture is done |
| `POST /v1/pictures/{id}/stop` | `{"stopped": true}`, or `false` when it was over already |
| `DELETE /v1/pictures/{id}` | `{"ok": true}`, or 404 |

- `reason` in the status is also the sentence for a pause: after 5 refusals in a row within a day Arty draws nothing for an hour.
- `state`: `waiting`, `drawing`, `done`, `refused` (the finished picture did not pass the checks and is gone), `stopped` or `failed`. `note` is a sentence for the person in the last three.
- `description` is the wish in the person's own words: use it as the text for screen readers. `made_by` is the note to show with the picture.
- These routes take the owner's keys (Arty's own keys or an approved device key). Room keys and requests marked as from another account are 403.
- Stopping the chat turn that asked for a picture stops the picture. `DELETE /v1/conversations/{chat_id}` deletes the pictures of that chat and says how many in `pictures_removed`.
- `POST /v1/pictures/wish` and `POST /v1/pictures/look` are for the picture service only and take its own key. They answer 503 while a chat runs: ask again later.

## Digests

A digest is a regular newsletter on topics the owner picks. These routes take the owner's keys (Arty's own keys or an approved device key); room keys and requests marked as from another account are 403, and no key is 401. Chat does the same things ("every Sunday at 9 send me a digest about electric cars", "add chess to digest 3", "show the latest issue of digest 3").

| Call | Answer |
|---|---|
| `GET /v1/digests` | `{"digests": [...]}`. Each digest: `id`, `title`, `topics`, `own`, `length`, `when` (such as `"Sundays at 09:00"`), `paused`, `state` (`active`, `paused` or `failing (reason)`), `next_issue` (Unix time, null while paused), `issues` (how many are saved) and `last_issue` (Unix time or null) |
| `POST /v1/digests` | `{"topics", "own", "length", "when", "title"}`; 201 with the digest, 400 with the reason |
| `GET /v1/digests/{id}` | the digest, or 404 |
| `PUT /v1/digests/{id}` | any of the same fields, the others stay; 200 with the digest, 400, or 404 |
| `POST /v1/digests/{id}/pause`, `POST /v1/digests/{id}/resume` | 200 with the digest |
| `POST /v1/digests/{id}/send` | 202: an issue is put together now. 400 while it is paused. The set times stay as they are |
| `GET /v1/digests/{id}/issues` | `{"issues": [{"id", "title", "text", "points": [{"text", "url", "date"}], "created"}]}`, newest first, the last 10 |
| `DELETE /v1/digests/{id}` | `{"ok": true}`; its saved issues go too |

- `topics`: up to 8 short texts of at most 80 characters. A link, an email address or something that looks like a password is refused.
- `own`: any of `calendar`, `tasks`, `notes` and `mail` (only the number of unread emails). Nothing is read that is not named. At least one topic or one of these is needed.
- `length`: `short` (default, up to 2 points a topic) or `long` (up to 4).
- `when`: needed, in the same words as `POST /v1/schedules`, but repeating and at most once a day. It follows summer time like any schedule.
- Any other field is a 400.

An issue arrives as an announcement with category `arty`, within the 4000 characters an announcement holds; when it had to be shortened it says so and the saved issue has all of it (up to 12,000 characters). Each point ends with the date of its page, or "undated page, read ..." when the page gives none, and its link. What was sent before is not sent again, and a topic with nothing new says so. A digest counts as one of the background jobs (`max_jobs`) and shows in the job lists as `Digest`. See [background jobs](background-jobs.md#digests).

## Writing voice

Arty can check what it writes in the owner's name against the owner's own writing habits. It is all done in chat: "learn my writing voice from this: ..." (pasted text, attached files, or "from my sent emails" after a yes), "show my writing voice", "correct my writing voice: I never write furthermore", "turn off my writing voice", "delete my writing voice" and "does this sound like me?". Learning takes at least 600 of the owner's own words; quoted replies, forwarded parts and signatures are left out, and so are sent emails Arty wrote itself (sent by Arty, saved as a draft or written in an earlier chat). Only figures and short word lists are kept, never a sentence, in `WRITING_VOICE_FILE` (default `/srv/ai/brain/state/writing-voice.json`, readable by Arty's user only), and deleting removes the file and the marks of emails Arty wrote for you, so a later "learn my writing voice from my sent emails" can only tell those emails apart by the chat history and the list of sent emails. Nothing is deleted straight away: every request to forget, a looser wording ("stop writing like me") and one taken back in the same message ("delete my writing voice, never mind") gets one yes or no question, and only a plain yes in the next message deletes; anything else keeps the voice. After that yes, "forget how I write" also deletes the older notes from "learn how I write", and "delete my writing voice" says that they are separate and offers to delete them too. After a deletion the notes are not made again until you ask, and a deletion while Arty is still learning wins. Text the minors screen refuses is not learned, and the refusal says so. Private chats, test mode, shared chats, passed-on words and background jobs never add to it, use it or show it.

An email, message, letter or post Arty writes in the owner's name that is far from those habits is reworded once by the model; the rewording is used only when every name, number, date and link is still there to the letter, nothing was swapped or added, it is nearer, and the model then says with a plain yes that both texts say the same. Any other answer, or none, means the original words stay. Only a draft Arty wrote itself in that turn is reworded, and only when it holds nothing that could be someone else's words. Nothing in a draft is reworded when it shares three words in a row with text shown in the chat (messages, the request itself, earlier answers, files, tool results) or found by a lookup, or when it holds reported speech ("Sam says", "Jo said", "wrote:"), quotation marks, a `>` line, a forwarded or headed mail, or a second letter. Capitals, accents, look-alike letters, unseen characters, JSON escapes and HTML entities make no difference, and in scripts written without spaces each character counts as a word. The owner's newest message counts like any other text, since words pasted into it can't be told from the owner's, so a draft that repeats three words in a row of the request stays as the model wrote it. In doubt, the draft stays as the model wrote it. Code, links and addresses are taken out before the model sees the text and put back unchanged. When the text is still far off, one line says so. A text the owner said how to write ("keep it formal") is left alone, and nothing is reworded in a chat with a hard talk in it, or anywhere for a day after one. English only.

### Voice model for the phone

`GET /v1/voice/speaker-model` hands the model for "Only my voice" to the owner's own app. It takes the main key, the app key or the key of a phone
linked with a code. Any other device key, the room key and a home voice key get 403. The file is the one named in `voice-id.json` in the folder
`VOICE_ID_MODEL` (in `/srv/ai/secrets/brain.env`), the same folder the voice assistant uses.

| Answer | When |
|---|---|
| 200, the file | `Content-Length` is its size, `ETag` the SHA-256 from `voice-id.json` in quotes |
| 206, the rest of the file | asked with `Range: bytes=<start>-` and `If-Range` with that same `ETag`. Any other range gets the whole file |
| 404 | the folder isn't set, or its card or file is missing or doesn't fit. The message names the setting |

The app takes only the exact file it was measured with: it compares size and `ETag` first and the SHA-256 of what arrived last.

### Your own checker

`ARTY_VOICE_CHECKER_URL` in `/srv/ai/secrets/brain.env` names an optional service of your own that points out differences too. It is empty by default, and everything works the same without it. Arty sends each draft it compares, and each text you ask "does this sound like me?" about, to that address and nowhere else; private chats and test mode are never sent. It must be an `https://` address, or `http://` on this machine or your home network; any other is not used.

Arty calls `POST` on the address with `{"text": "...", "habits": {"commas": 4.2, ...}}`: the text (at most 20,000 characters) and the owner's usual figure for each habit that is known. The answer is `{"differences": [{"habit": "commas", "more": true}]}`, at most 10 of them, the biggest first; `more` is `true` when the text has more of it than the owner usually has.

| Habit | Figure |
|---|---|
| `sentence_length` | words in a typical sentence |
| `length_spread` | how far sentence lengths spread, in words |
| `long_words`, `exclamation_marks`, `question_marks`, `commas`, `dashes`, `colons`, `trailing_dots`, `brackets`, `emoji` | how many in 100 words (`long_words`: 7 letters or more) |
| `contractions` | share of words that could be shortened and are, 0 to 1 |
| `small_starts`, `open_ends` | share of sentences that start with a small letter, and of lines that end without a mark, 0 to 1 |

Arty only takes a difference its own reading agrees with, and words it itself: any other field, score or text in the answer is ignored. An answer that takes over 3 seconds, is larger than 64 KB, redirects or can't be read counts as no answer.

## Check-ins

A check-in is a chat that Arty starts at a time the owner picked, with one question. These routes take the owner's keys (Arty's own keys or an approved device key); room keys and requests marked as from another account are 403, and no key is 401. Chat does the same things ("check in with me every evening at 8", "move check-in 3 to 9pm", "start my check-in").

| Call | Answer |
|---|---|
| `GET /v1/check-ins` | `{"check_ins": [...], "most": 8}`. Each: `id`, `about`, `own`, `way`, `wait_minutes`, `when` (such as `"every day at 20:00"`), `paused`, `once_a_week_for_now` (three were missed), `next` (Unix time, null while paused) and `waiting` (null, or the entry below) |
| `POST /v1/check-ins` | `{"about", "own", "way", "when", "wait_minutes"}`; 201 with the check-in, 400 with the reason |
| `GET`, `PUT`, `DELETE /v1/check-ins/{id}` | the check-in; any of the same fields, the others stay; `{"ok": true}`. 404 when there is none |
| `POST /v1/check-ins/{id}/pause`, `.../resume` | 200 with the check-in |
| `GET /v1/check-ins/waiting` | `{"waiting": [{"id", "title", "due", "phase", "way", "until", "asks_to_go_on"}]}`: what waits for the owner now. It never holds what the check-in is about |
| `POST /v1/check-ins/{id}/start` | `{"due"?, "by"?: "chat" \| "call"}`; 200 `{"id", "chat_id", "opening"}`. It works at any time ("start now"), 400 while paused. With `due`, 409 when that one was already started, skipped or replaced |
| `POST /v1/check-ins/{id}/skip`, `.../missed`, `.../declined` | `{"due"?}`; 200 with the check-in. A `due` that no longer waits changes nothing |
| `POST /v1/check-ins/{id}/go-on` | 200: back to its own days after `asks_to_go_on` |
| `POST /v1/check-ins/app` | `{"app", "calls", "in_call"?}`; 200 `{"calls"}`. How an app says that it can ring, and that the owner is in a call |

- `about`: what to ask, at most 120 characters, in the owner's words ("how my day was", "my knee exercises"). Empty asks how things are. A link, an email address or something that looks like a password is refused.
- `own`: any of `calendar` and `tasks`. The first words then give a count and the time of the first event, never a title.
- `way`: `message` (default) or `call`. `when`: needed, repeating, at most once a day. `wait_minutes`: 5 to 240, default 30.
- Any other field is a 400.

**What an app does.** At the time there is one announcement of kind `check_in` with the check-in's number in `check_in` and `actions` `["start", "skip"]`, or, for several past-due ones at once, `check_in` null and `["open"]`. Its title is safe on a locked screen ("Your check-in is ready"). The app then reads `/v1/check-ins/waiting` and shows what is there, because an entry can have changed since:

1. `phase` `ready`, `way` `message`: a notification. One tap sends `start` with the entry's `due`, opens a new chat with the given `chat_id`, shows `opening` as Arty's message and sends it along as an `assistant` message with the owner's answer, like any chat.
2. `phase` `ready`, `way` `call`: ring until `until` at the latest. Answered: `start` with `"by": "call"`, and speak `opening`; it then leaves out what the check-in is about. Not answered: `missed`. Declined: `declined`, which does not count as a missed one. Two due together: ring one, send nothing for the other, and ring it a few minutes later while it is still `ready`; the same goes for a ring that a phone call cut short. Do not ring for anything else, and not when the app's own quiet or silent mode is on.
3. `phase` `past_due`: a quiet entry with two buttons, start and skip, without sound or ringing. With `asks_to_go_on` it also asks whether to go on: `go-on`, `pause` or `DELETE`. That question comes as a new announcement, in place of the last one, so an app that follows `after` gets it too.

The iPhone app never rings: it shows a notification, or an entry in Updates, and always reports `"calls": false`, with `"in_call"` while a call with Arty goes on.

An app that can ring sends `/v1/check-ins/app` with `"calls": true` when it opens and at least once a day (the brain forgets it when it restarts, so once an hour is better), `"in_call": true` at least every 5 minutes while the owner is in any call, and `false` after it. While no app can ring, `way` `call` comes as a message and says so once.

Nothing is announced in quiet hours, during a call or during a timed calendar event: the check-in goes straight to `past_due` and is announced once afterwards. See [background jobs](background-jobs.md#check-ins).

## Rules for the conversation

What the owner asked Arty to do while they talk ("ask me how I am now and then"). Rules are made and changed in chat only, so nothing but the owner's own typed words can make one. These routes take the owner's keys, like the check-ins.

| Call | Answer |
|---|---|
| `GET /v1/coach` | `{"rules": [...], "most": 12, "set_aside": [], "held": null}`. `set_aside` has the `id` and `rule` of older rules that are kept but do nothing. `held` says in words why reminders are held back right now, or is `null`. Each rule: `id`, `rule` (the owner's words), `kind` (`every`, `meal`, `late` or `long_talk`), `how` (when it speaks up, in words), `on` and `created` (Unix time) |
| `POST /v1/coach/{id}/pause`, `.../resume` | 200 with the rule, 404 when there is none |
| `DELETE /v1/coach/{id}` | `{"ok": true}`, 404 when there is none |
| `DELETE /v1/coach` | `{"ok": true, "deleted": 3}`: all of them |

All of them answer 503 when the rules can't be read or changed.

- Pausing and deleting are done by code, whatever model the chat uses. Any message of up to 400 characters that names the coach, the coaching or "my rules" together with a word like stop, mute, end, enough, halt, quit, pause, cancel, turn off, shut down, disable, deactivate, silence, hush, no more or "leave me alone" pauses all rules at once, says so and tells how to resume them; only a stop word right after "don't" or "never" doesn't count, and a quote doesn't either. One rule can be paused by its number or words ("pause rule one", "turn off my lunch rule"), and so does "stop asking me how I am". Only a message that is nothing but the stop ("please mute the coach now") is answered by that line alone. Any other one ("My coach says stop stretching cold, why?") is answered like any message, and the line comes after the answer; it is left out after a JSON answer. A stop, also "drop", never leads to a delete; "delete", "remove" or "forget" does. Deleting in chat asks one question first ("Delete all your coaching rules? This can't be undone."), and only a yes in the very next message, within an hour, deletes. The `DELETE` routes don't ask. In a chat on an online model the answer leaves the words of the rules out.
- Any other message that may be about these rules is read by the home model, in a fixed form that code checks field by field: a new rule, a change, a pause, a resume, a delete, a list, or none of these. When it is none, unsure or slow (10 seconds), the message is answered like any other. Other messages cost no model call.
- A new or changed rule is read back in one sentence and starts only after a yes, within an hour. Code keeps a rule only when all of the owner's words are one reminder of an everyday habit, or a question how they are, from a fixed list (`coach_habits.py`), and one time from a fixed list, like "remind me to drink water every afternoon". The act and the time the model read must fit too. Anything else is refused with a short reason or the offer of a normal reminder, whatever the model says, and the model may refuse more. Older rules are checked in the same way whenever they are read. One that doesn't pass is set aside: it does nothing, is listed to the owner and is kept until they delete it. Rules about the length of answers, words to avoid or moments to speak up in can't be made; older ones are set aside. Keeping in touch with someone ("remind me to call my mum every week") is offered as a normal reminder. In a private chat rules can only be listed, paused and deleted.
- "Stop", "not now", "enough" or "stop reminding me" right after a reminder pauses that rule at once, without a model and in whatever words the reminder was given. It answers the last reminder of its own chat.
- A rule is brought up at most once in its own period, also when the answer left the reminder out.
- Every kind is timed by code.
- A rule that is due is brought up only when the care check of the mood notes rules out a bad time. In heavy talk or on quiet days the model isn't asked. The check reads up to 10,000 characters of the owner's own words from the last three days, without what an app added to a message; with more, reminders are held back. When it says no, is unsure or fails, nothing is brought up or counted, and the next check waits 20 minutes. "Shall I keep it?" about a paused rule needs the same check and never follows a JSON answer.
- Each of these calls goes to the chat's own model at home and begins with the chat's own prompt. When the chat runs on another model than the main one, there are none.
- The rules are in the persona export with memory as `coach_rules`; a file that is brought in never makes any. "Forget the last hour" in chat deletes no rule: it names the ones made in that time and says how to delete them. `POST /v1/memory/forget-recent` deletes them, also those that are set aside, and counts them in `coach_rules_removed`, which is `null` when the rules couldn't be changed.
- They are kept in `COACH_RULES_FILE` (default `/srv/ai/brain/state/coach-rules.json`), which goes when the last rule is deleted. It never holds chat messages (only a short fingerprint of the one a reminder answered) or a rule that waits for a yes.

## Chats Arty starts

An opener is one short question Arty starts a chat with, without a set time: after a long stretch of messages, after it put music on, or when a digest has something new. Off until the owner switches it on, here or in chat ("start chats yourself", "stop starting chats"). Same keys as check-ins; there is no model tool for it.

| Call | Answer |
|---|---|
| `GET /v1/openers` | `{"enabled", "a_day", "most_a_day": 5, "said_today", "not_now_until", "waiting"}`. `not_now_until` is Unix time or null. `waiting` is null or `{"id", "title", "until"}`, and never says what it is about |
| `PUT /v1/openers` | `{"enabled"?, "a_day"?}`: `a_day` is 1 to 5, default 2. 200 with the same answer, 400 with the reason. Switching off takes a waiting opener away |
| `POST /v1/openers/{id}/start` | `{"alone": true}`; 200 `{"id", "chat_id", "opening"}`. `alone` is needed: `true` only while the screen is unlocked, is not shared or recorded and nobody else hears it. With `false` it is 409, no words are given and the opener still waits. 409 too when it was opened, dismissed or has expired, and when it was taken back because of a hard time |
| `POST /v1/openers/{id}/dismiss` | 200 with the settings answer: that subject waits at least 7 days. 409 when it no longer waits |
| `POST /v1/openers/not-now` | 200 with the settings answer: no opener for 12 hours, and the subject of a waiting one waits 7 days |

There is one announcement of kind `opener` with `actions` `["start", "dismiss"]`. Its title and message are always the same ("Arty has a question for you"), so they are safe on a locked or shared screen. Unanswered, it expires after 2 hours. A message that needs care takes it back at once, whichever model it was meant for: the announcement loses its `actions`, and no opener comes for seven days. After `start` the app goes on as with a check-in: a new chat with `chat_id`, `opening` as Arty's message, sent along as an `assistant` message with the answer.

When it stays silent and how it avoids repeats: [background jobs](background-jobs.md#chats-arty-starts).

## Calendar

- Arty has its own calendar (the `events` table): tell it "put the dentist in for Tuesday 3pm" from any app. Tools: `calendar_add` (title, when, duration_minutes, location, notes), `calendar_events` (days), `calendar_change` and `calendar_remove` (by the #number calendar_events shows). Times like "Tuesday 3pm", "25 Dec 14:00", "24/12" (all day), "tomorrow 18:00", "every Monday 6pm" (repeats). Also callable with `POST /v1/tools/<name>`.
- For apps: `GET /v1/calendar?days=30` (Arty's and Google's events as JSON: id (Arty's only), title, start, end, all_day, location, repeats, calendar), `POST /v1/calendar` with `{title, when, duration_minutes, location}`, `DELETE /v1/calendar/{id}`.
- Google Calendar is optional and shown alongside: each calendar's "secret address in iCal format", stored root-only in `/srv/ai/secrets/calendar.env` by `bin/set-calendar` (run from the laptop; it never prints the links). It asks for each one whether only you add entries to it (`CALENDAR_OWN_ICS_URLS`); the others count as words from outside.
- 15 minutes before each timed event, Arty sends "📅 Coming up" to Updates in the phone and desktop apps. The briefings include the day's events.
- Your own Starfire Calendar app (over CalDAV), your own mailbox (IMAP and SMTP) and your own Starfire Drive app: `calendar_app_events` and `email_inbox` can be called with `POST /v1/tools/<name>`; the tools that send, change, save or share answer `400` there, because they only run in a chat after a yes. The Starfire Tasks, Read Later and Notes tools (`tasks_today`, `read_later_list`, `keep_search` and the rest) and the Home Assistant tools (`home_devices`, `home_control`) are not callable here at all. See [Email, Calendar and Drive](acting-in-your-apps.md).

## Lectures

- `POST /v1/lectures` `{"file_id": "...", "title": "..."}`: turn an uploaded recording (`POST /v1/files`, audio or video) into notes and revision cards (202). One lecture is worked on at a time; the rest wait, 20 at most (400 beyond that).
- `GET /v1/lectures`: the 30 most recent, without the text: `{"lectures": [{id, title, status, duration, cards, error, created, updated}]}`. `status` goes `queued`, `transcribing`, `writing notes`, `making cards`, then `done` or `failed` (with `error`).
- `GET /v1/lectures/{id}`: one lecture, with its `transcript` and `notes`.
- `POST /v1/lectures/{id}/front`: run it next (200 with the lecture, 409 when it isn't `queued`, 404 when unknown).
- `DELETE /v1/lectures/{id}`: cancel it (200 with the lecture, now `failed` with `error` "You cancelled it."; 409 once it is finished or its notes and cards are saved, 404 when unknown). One being worked on stops at its next step and keeps no cards or note.
- Once transcribed, a lecture goes back to `queued` until its turn in the [line](#the-line-for-the-graphics-card).

## Meeting notes

Opt-in: an app listens to a meeting, and Arty keeps a transcript, a short summary and the action items. These routes take the owner's keys (Arty's own keys or an approved device key); room keys and requests marked as from another account are 403, and no key is 401.

**Consent.** `consent` must be `true` on every start, and the app may only send it after showing this and getting a yes from the owner, every time:

> Before you start, tell everyone in the meeting that Arty is listening and writing down what is said, and get a yes from each of them. If anyone says no, don't record. Tell anyone who joins later too.

**Recording law.** Show this with it:

> Recording laws differ between countries and states. In some places one person's consent is enough; in others everyone in the conversation must agree, and recording without that can be a crime. Sharing the transcript, or recording at work, can bring data protection law and your employer's rules into it as well. Check the rules where you are and where the others are. This is a reminder, not legal advice.

**Recording sign.** An app shows the `recording_sign` text clearly for as long as it records. The brain sends it with the start and every piece, and leaves it out once the meeting is stopped.

**The audio is never kept.** A piece of audio stays in memory, never in a file, and is dropped as soon as its text exists, or when it fails or the brain stops. Only the transcript, summary and action items are saved.

- `GET /v1/meetings`: `{"meetings": [...], "consent_reminder", "recording_law_note"}`, the 30 newest as `{id, title, status, started, note_id, tasks_added, error}`, plus `recording_sign` while one records. An app reads the two texts here to show them before a start. `status` goes `recording`, `queued`, `writing notes`, `adding tasks`, then `done` or `failed` (with `error`).
- `POST /v1/meetings` `{"consent": true, "title"?}`: starts one (201) and answers with the meeting, `recording_sign`, `consent_reminder` and `recording_law_note`. Its `id` is a random text that no other meeting ever gets, so a piece for a cancelled meeting is 404 and never lands in a newer one. Without `"consent": true` it is 400 and nothing starts.
- `POST /v1/meetings/{id}/audio?part=1&start=0`: the body is one piece of audio that plays on its own, in any format Arty can transcribe, at most 8 MB. `part` is its place in the meeting and `start` its first second. The answer comes when the piece is written down: `{"part", "text", "recording_sign"}`. Send pieces of a minute or less, one at a time, and delete the app's own copy after the 200. A piece sent twice counts once, so after a lost answer send it again. 400 when a piece takes more than a minute to arrive, 409 once the meeting is stopped, 422 when the sound can't be read, 503 when too many pieces are waiting (send it again in a moment).
- `POST /v1/meetings/{id}/stop` (202): ends the recording and writes the notes in the background; Arty announces when they are ready. On a `failed` meeting it tries again. A meeting too long for one note (a million characters) becomes `failed` and keeps all its words. A recording that hears nothing for an hour is stopped the same way.
- `GET /v1/meetings/{id}`: one meeting, with its whole `note` (null until it is written) and `parts`, the pieces heard so far, so an app can carry on after the brain restarts.
- `DELETE /v1/meetings/{id}`: cancels a recording, or deletes a finished one with its note. What already went to the task list or the Notes app stays there.

The note, with the action items, the summary and the transcript, goes into Arty's notes. Each action item goes to the Starfire Tasks app as "From a meeting: ...", or to the to-do list when that app isn't connected or can't be reached; a connected Starfire Notes app gets the summary and the action items, tagged `meeting`. Speaker names are kept when the transcriber gives them. Today's one gives none, and names in one piece of audio need not match those in the next.

Ask later in any chat: "What did I promise in Tuesday's meeting?" is answered from the note of that day. Arty doesn't know which speaker is you, so it says who promised what.

## Voice

Attach audio to a chat message (above) and Arty transcribes it. The server mic and speakers, and "Hey Arty", are in [voice/README.md](../voice/README.md).

### Wake words

One list of the names Arty answers to, kept in the brain's database and shared by every device that listens for a wake word (the room speakers, the headset through the voice assistant, and Arty Desktop). Each device keeps the last list it got for when the brain is away, and edits made in Arty Desktop (tray menu > Wake words) or the iPhone app (More > Wake words) are written straight to the brain. Any of the owner's keys may call these (Arty's own keys or an approved device key); the room key gets 403, and a request marked as coming from another account is refused.

| | |
|---|---|
| `GET /v1/wake-words` | `{"words": [...], "version", "default", "changed": true}`. Until the list is first saved it is the built-in one (`Arty`, `Artie`, `Arti`, `Ardy`, `Hearty`, `Harty`) at version 0 with `"default": true` |
| `GET /v1/wake-words?since=<version>` | `{"version", "changed": false}` with no words when the list is still at that version, otherwise the full answer above, so a device fetches the words only after a change. A `since` that is not a whole number gets 400 |
| `PUT /v1/wake-words` | `{"words": [...], "version"?}` replaces the list and returns the full answer (without `changed`). The version goes up by one, unless the cleaned list is exactly the saved one. With `"version"` the save only goes ahead if the list is still at that version, otherwise 409 with `{"error", "current"}` holding the latest list |

Each word is trimmed, curly and other look-alike apostrophes (such as the iPhone's ’) become a plain one, the word is folded to NFKC (full-width letters become plain ones) and inner runs of spaces become one; it may be at most 40 characters of Latin letters, the digits 0 to 9, spaces, apostrophes, hyphens and full stops, with no tabs or line breaks, and every space-separated part needs a letter or a digit. After any leading greeting ("hey", "hi", "ok" and the like) the name needs at least 3 letters and must not be made only of greetings, "on", "off", "yes", "no" or very common English words ("the", "I", "you" and 127 more), and must not be only fillers or slang ("umm", "hmm", "yeah", "lol", "alright" and the like, also when stretched: "ummm" and "sooo" are checked as "um" and "so"), which would wake Arty by mistake. The brain, the voice assistant and the desktop app judge words with the same file (`wake_word_rules.py`, kept identical in all three), so a device drops any word that breaks these rules, logs the word and the rule, and keeps its last good list if none is left. Repeats are folded without regard to case, keeping the first spelling; a new spelling of a saved word (`jarvis` to `Jarvis`) is a change. The list must keep at least one word and may hold at most 20. Anything else gets 400 with a reason that quotes the word and names the rule it broke, and nothing is saved. Devices keep their own matching rules (the voice assistant still wants "hey", "hi" or "ok" before a name; the desktop app takes the name at the start or, after a comma, at the end), so a word is a name, not a phrase: a leading "Hey" in a word is ignored by the voice assistant.

## Approvals

A chat turn that asks "Before I do that, I need your OK: ... Shall I go ahead?" raises an Allow card of kind `chat`
for that conversation and turn. The conversation is the app's `chat_id` when it sends one (the chat
bots send one per chat or channel, and Arty's voice one per spoken conversation), otherwise its first message, so an
app that trims its history should send a `chat_id`. It is withdrawn when you interrupt: `POST /v1/chat/turns/{id}/stop` for that turn
(Arty's voice sends one when you talk over it), or a new message in the conversation that is not a plain yes (one that says nothing leaves it open). A yes
that comes after the card was withdrawn is answered "That request was withdrawn when you interrupted, so I haven't
done it and nothing was sent or changed." and nothing runs; a yes to an expired card (after a day) is refused the
same way, and so is a yes when the conversation has no card for that question at all ("I don't have that request open
any more ..."): the question in the chat history is never enough on its own.
The same yes sent again by the same app and key (a retry) is still let through once, and the usual double-send guard
stops it running twice. A yes from another device to a card already answered does nothing and is told which device
answered it. Cancelling a background task withdraws its card, and its history records the held call as "Not run:
the user interrupted, so this request was withdrawn and nothing was done.", which the honesty check counts as not
run. Arty Desktop does the same with its own Allow cards: Stop withdraws every open one, the step is reported to the
model as not run (not as a no), the card says it was withdrawn, and a late press is refused.

Held for approval: clicking post/send/connect/apply/delete-style buttons, submitting forms, downloading, or pressing Enter or Space (in the browser or on the desktop, and desktop clicks) while a social, mail, shopping or code-hosting site is open (list in `brain.json` > `approval`), any buy/pay/checkout button anywhere, and shell commands that push code, SSH out, POST data or send mail. Typed text is checked like a command only on lines that look like one. Reading and browsing never are.

### Homelab plans

Off until `HOMELAB_PLANS=on` is set ([setup](setup.md)). Two tools: `homelab_plan_make` saves a plan of 2 to 8 steps and
changes nothing, `homelab_plan_run` `{"plan": 7}` asks for a yes and carries it out. A step is one of a fixed list, never a command:

| Action | Check | Undo |
|---|---|---|
| `start_guest`, `stop_guest` | Proxmox says it is running, or stopped | the other one |
| `restart_guest` | it runs again and its uptime started over | none |
| `start_game_server`, `stop_game_server` | PufferPanel says it is running, or stopped | the other one |
| `snapshot_desktop` | a new snapshot is listed | none |

- **The card** shows every step with what it changes, its check and its undo. It is never cut: a plan longer than 1500
  characters is not made. The yes counts for exactly that text; a run that was not approved with it is refused.
- **Steps without an undo** are marked on the card and ask again on their own just before they run.
- **Running**: the steps run in order, each only when the server is still in the state the plan expected. A check waits up to
  3 minutes. The first step that fails its check ends the plan, and the finished steps are undone, last one first, each
  checked too. A server that is already as it was before the plan is left alone. The answer names what could not be undone
  and why, how to put that back by hand, and what was not started.
- **Stopping it**: stopping the turn, or cancelling the background task, ends the plan before its next step and undoes it in
  the same way. A plan that waits for its second yes ends too, but is not undone. A notification says what was done, what
  was not and how to put it back, also when the plan had already finished.
- **Once**: a plan runs out after 24 hours, runs once, and only one plan runs at a time. After a restart of the brain a plan
  that was running or waiting for its second yes is marked interrupted, never carried on or undone, and a notification says
  what is in place, what may be half done, what was put back or not started, and how to put the rest back by hand.
  A second yes that never comes ends the plan in the same way.
- Plans are only made and run in the owner's own chats, not in shared, private or test ones.

## Undo window for sends and deletes

After the message check and any approval, an outward send or a delete that the brain itself carries out waits 10 seconds before it runs, so it can still be stopped. Held: `email_send`, `email_reply` and `workspace__gmail_send` (sends), and `calendar_remove`, `calendar_app_cancel`, `note_delete`, `list_clear`, `delete_job`, `memory__delete_entities` and `memory__delete_observations` (deletes), in chats and in background tasks (approved sends in a task are held together and still stop after the first failure). In a chat the 10 seconds start when the reply is finished, and the reply ends with "Sending in 10 s, say undo to stop." unless it already mentions undo. Saying "undo", "stop", "cancel", "don't send it", "wait" or "hold on" (the whole message) stops what that same conversation has held: the same app, the same key (each device has its own) and the same first message, or the same chat id when the app sends one as `"chat_id"` in the chat body or an `X-Arty-Chat-Id` header (send it so two chats on one device that start alike stay apart). Another chat, another device and background tasks are left alone; use `POST /v1/held/undo` for those. Within 15 seconds of one of that conversation's held items running, the same words get "Too late to stop it: ..."; otherwise they are answered as before ("undo" still takes back the last thing Arty added). Tools an app runs itself (such as the desktop app's message tool) are not held by the brain: the app needs its own window. Calls straight to `POST /v1/tools/{name}` (including `calendar_remove`, `note_delete` and `list_clear`, and hub sends with `"approved": true`) are not held either: the app made that call on purpose and owns its own confirmation, and they run at once.

| | |
|---|---|
| `GET /v1/held` | what is held now and what finished in the last 5 minutes: `{"held": [{"id", "tool", "kind": "send" \| "delete", "summary", "state", "created", "runs_at", "seconds_left"}]}`. `state` is `waiting` (the chat reply is still being written), `counting`, `running`, `done`, `failed` or `cancelled`; `seconds_left` is set while it can still be stopped |
| `POST /v1/held/{id}/undo` | stop that one: 200 `{"undone": [item]}` (also when it was already stopped), 409 when it already ran or is running, 404 when unknown |
| `POST /v1/held/undo` | stop everything still held: `{"undone": [items]}` |

`POST /v1/held/{id}/undo` takes any of the owner's keys (Arty's own keys or an approved device key) and stops that item whichever device's chat held it, so the Undo button for a send a turn lists under `pending` works on every device. With a device key, `GET /v1/held` and `POST /v1/held/undo` only list and stop what was held in that key's own chats, plus holds made outside any chat (background tasks); another device's holds are left alone. Arty's own keys list and stop all of them. A revoked or removed device key gets 401 and the room key 403, before any held item is looked up.

An app shows an Undo button by calling `GET /v1/held` after a reply and while any item has `seconds_left`. A held item that fails when it runs is reported in Updates ("Didn't go through", with each message's own result when a task held several). If a chat turn fails after something was held, it still goes ahead and Updates says so ("Going ahead unless you say undo").

- Restarts fail safe: what is held lives in memory only and is never carried out after a restart. Each held item's summary is noted in `HELD_ACTIONS_STATE` (default `/srv/ai/brain/state/held-actions.json`) until it runs or is stopped; when the brain starts and finds items there, it drops them and tells the user in Updates ("Not done: Arty restarted", listing them). An item that was already running when the brain stopped is listed apart as "Check these: Arty restarted" (it may have gone through), never as not done. If that file can't be written, the hold still works, but a restart in those seconds would drop the item without the notice (logged).
- `brain.json`: `"undo_window": {"seconds": 10}` (up to 120); `"undo_window": false`, `{"enabled": false}` or `{"seconds": 0}` turns it off, and sends and deletes run at once as before.

## What can be undone

The Undo page of the apps: what Arty added in the last two hours, and the sends and deletes above that are held or finished in the last 5 minutes.

| | |
|---|---|
| `GET /v1/undo` | `{"items": [{"id", "kind", "what", "state", "can_undo", "created", "seconds_left"}], "window_minutes": 120}`, newest first. `what` and `state` are the words every app shows. `kind` is `send`, `delete`, `schedules`, `events`, `list_items`, `notes`, `deadlines` or `cards`; `seconds_left` is set only for a send or delete that can still be stopped |
| `POST /v1/undo/{id}` | undo that one: 200 `{"undone": true, "message"}` with what happened in words, 409 when a send or delete already ran, 404 when it is gone, too old or not this device's |

- List items added together, and revision cards on one topic added together, are one entry and go together.
- An `id` names exactly the entry it was listed with. Once anything in that entry has changed since (a renamed event, a ticked list item), part of it is gone, or something new has its number, the id answers 404 and nothing is removed: load the list again.
- Not listed: a note or reminder older than two hours, a reminder that has already gone off, the note of a meeting, anything added before this version, and what Arty did in the Starfire Calendar or Drive apps (ask for that in chat, where it needs a yes) or by email (it can't be unsent).
- Arty's own keys see everything. A device key sees and undoes only what was added or held for that device, in a chat or by the app itself; what a background task added shows only with Arty's own keys. Who added what is kept as a fingerprint of the key in `arty.db`, never the key.

## Approved computers

- `POST /v1/device/start` (no key) with `{"name"}` starts the "approve this computer" flow and returns a `device_code`, a `user_code` and `verify_path`, the page that approves it (`/authorise?code=<user_code>`; add it to the brain's address and use it as it is, as it can change); `POST /v1/device/token` (no key) with `{"device_code"}` returns the computer's own key once the owner has approved it. Starting never shows the owner anything: a request is only seen when the owner opens the approve page and types the code the computer shows. At most 20 starts a minute, 50 waiting requests, and 3 waiting requests per address (per /64 network for IPv6, however the address is written), each running out after 10 minutes.
- `GET /authorise?code=` (no key) is that page, served from `apps/authorise` (`ARTY_AUTHORISE_DIR` to move it). It asks for Arty's own key, or uses the one the start page saved in the same browser, shows which program asks, from which address and since when, and answers with **Allow** (once the code is typed from the terminal) or **Refuse**. Opening it answers nothing. It may not be framed or stored and loads nothing from another address. An old `/ios/?authorise=<user_code>` link shows a link to this page.
- `GET /v1/device/pending?code=` and `POST /v1/device/approve` with `{"user_code", "approve": true | false}` are for that page and signed-in apps. The first returns `name`, `address`, `user_code`, `expires_in`, `waited_seconds` and `may_approve`, which is false for a device key: only the brain's own keys may approve. A code that can't be answered is a 404 whose `error.reason` is `expired`, `used`, `refused` or `unknown`; how a code ended is remembered for an hour, or until the brain restarts.
- `GET /v1/devices` lists the approved computers (`id`, `name`, `address`, `created`, `last_used`, `remote_control`; never the key). `DELETE /v1/devices/{id}` turns one key off at once. That holds for what is already open too: a request of that device still waiting for a card or an update answers 401 with nothing in it, a request whose body comes in after the removal does nothing, and a reply being streamed to it ends there.
- `POST /v1/devices/{id}/remote-control` with `{"allow": true | false}` lets that device follow and steer Arty CLI sessions (below). It is off for every new key, and only the brain's own keys may change it.
- A device key works everywhere the shared key does. Its `/v1/identity` proof is the HMAC keyed with the SHA-256 hex of the key.
- `POST /v1/devices` with `{"name"}` makes a named device key straight away and returns `{"id", "name", "api_key"}`; the key is shown only in this answer. Only the brain's own keys (`BRAIN_API_KEY` or `ARTY_API_KEY`) may call it: a device key gets 403. At most 100 device keys can be live at once (429 after that).
- `GET /v1/devices` also gives each device's `kind`: `"phone"` for a phone linked by QR code, `"home_voice"` for a home voice key, `""` for the rest.
- `POST /v1/devices` with `"kind": "home_voice"` as well makes a home voice key (below) instead. Any other `kind` is a 400.
- `GET /v1/device/approver` (no key) returns `{"approve_page"}`: starfire's approve page when `BRAIN_STARFIRE_URL` is set, otherwise an empty string. The approve pages use it to send a browser with no Arty key to starfire.

## Home voice

For the [Home Assistant component](../extensions/home-assistant/README.md). A home voice key starts with `arty_home_` and opens only these two routes: every other `GET` or `POST` that needs a key answers 403, every `PUT` or `DELETE` 401. It is listed and turned off like the other device keys.

- `GET /v1/home-voice` returns `{"ok": true}`: the key works.
- `POST /v1/home-voice/chat` with `{"messages": [{"role": "user" | "assistant", "content"}]}`, the last one the user's, returns `{"reply"}` as plain words to be spoken. The last 12 messages count, each up to 4096 characters. System messages are dropped.
- The model gets no tools, memories, earlier chats or facts about the owner, and is told to say that it can't change devices here. Nothing is saved, and the words are not logged. The safety checks and the crisis help of a group chat apply, with the owner's own `crisis_help`.
- Each key gets 30 requests and 10 answers a minute and 120 answers an hour, and one home voice answer is written at a time; 429 after that. A body over 128 KB is a 413, and 503 means the model couldn't answer.

## Linking a phone by QR code

- `POST /v1/phone-link/offers` with `{"access": {"id", "secret"}}` (or `{}`) makes a one-use offer and returns
  `{"offer", "code", "expires_in": 120}`. Only the brain's own keys may call it (403 for a device key). The access
  pair is the Cloudflare service token to hand to the phone; it is kept in memory with the offer and never shown in
  the code. Arty Desktop puts `{"arty": 2, "url", "offer", "code", "home"?}` in the QR code.
- `GET /v1/phone-link/offers/{offer}` (brain's own keys) returns `{"state": "waiting", "expires_in"}`,
  `{"state": "linked", "name", "device_id"}` or `{"state": "gone"}` (run out, used, or never made).
- `POST /link/phone/begin` (no key, outside `/v1` so Cloudflare can let only it through) with
  `{"offer", "name", "share"}` returns `{"session", "share", "proof"}`. `POST /link/phone/finish` with
  `{"offer", "session", "proof", "seal": 1}` returns `{"linked": true, "name", "sealed_access"?}`: the access pair as
  JSON, sealed under the link key (hex of a 16-byte nonce, the pair XORed with HMAC-SHA256 blocks under
  HMAC(key, `arty-phone-link-v1|seal-stream`) of nonce plus a 4-byte counter, then the HMAC-SHA256 tag under
  HMAC(key, `arty-phone-link-v1|seal-tag`) of nonce plus that). Current phone apps make their proof with the role
  `app-sealed-1` instead of `app`: that proof alone gets the pair sealed, so stripping `seal` on the way changes
  nothing, and these apps refuse an answer with `"access"` in the clear. Phone apps from before that prove with `app`
  and still get the pair sealed only when they send `seal` (and in the clear without it), so link those over https
  only. The shares and proofs are SPAKE2
  over the RFC 3526 2048-bit group with the code as the password and context `arty-phone-link-v1` (`brain/spake2.py`,
  the same maths as the desktop and starfire link). Both sides then hold the same key, and the phone's device key is
  `arty_dev_` plus the base64url HMAC-SHA256 of `arty-phone-link-v1|token` under it, so it is never sent. An offer is
  used up by a finish (right or wrong), five begins, or two minutes; then both steps answer 410. A begin for an
  unknown or used offer gets a 410 at once and counts against the caller's address: ten of those in a minute and
  that address gets 429 for the rest of the minute. A wrong proof is 403, more than thirty begins a minute on real
  offers 429, a bad share 400.

## Coding jobs passed to ArtyCode

Off unless `arty_code` is set in the live `brain.json`, a file setting that no route can change ([the page](coding-with-artycode.md)):

| | |
|---|---|
| `"arty_code": {"command": ["arty-cli"], "account": "arty-code", "folders": ["/srv/projects/webshop"]}` | ArtyCode is a command on the brain's own machine, started as that account (never root or the brain's own); only for a brain that runs as root |
| `"arty_code": {"address": "http://127.0.0.1:<port>/v1", "key_file": "/srv/ai/secrets/artycode.key", "folders": [...]}` | ArtyCode runs there as `arty-cli serve`; the key is read from the file and sent as `Authorization: Bearer` |

- A coding request the owner typed that names one of the `folders` is answered with an [Allow card](#allow-cards) (`tools_used: ["arty_code"]`). When the setting is missing or wrong, or ArtyCode doesn't answer within 1.5 s, the turn goes on as if the setting weren't there, except that a request that names ArtyCode is told what is missing. The setting doesn't count either for a turn that is private, shared, a test, passes on someone else's words or brings its own tools, and one from a device without `remote-control`.
- The job is a task with `source` `ArtyCode` on `/v1/tasks`: `waiting` on its card, `queued`, `running` (`result` holds the newest step, at most 160 characters), then `done`, `failed` (also when ArtyCode itself says that not all is done) or `cancelled` with the report in `result`. `POST /v1/tasks/{id}/cancel` stops it.
- A question from ArtyCode is a new Allow card on the same task. The run waits for it (one hour, then the job is `failed`): `approve` answers yes and `deny` answers no in the same run, and a `message` sent with either follows as ArtyCode's next request. A device without `remote-control` gets 403.
- Deleting the chat deletes its ArtyCode jobs (`409` while one runs).

## Arty CLI remote control

A computer running Arty CLI with `/remote` on shares that session through the brain, so a phone, the iPhone app or starfire can follow it and steer it without any port open on the computer. Sessions live in memory only: a brain restart ends them.

Who may do what:

- **The computer** (the key that started the session) posts its events, reads its inbox and ends it. No other key can.
- **A controller** is the brain's own key, or a device key with `remote_control` turned on. Any other key gets 403.
- A controller can send text, answer a waiting permission request and interrupt. Nothing in the relay changes Arty CLI's permission mode.

The computer's side:

- `POST /v1/remote/sessions` with `{"name", "folder", "model", "mode"}` (and optionally `"title"`) returns the session (`id` is 16 hex characters, `title` is the name it is listed under: the title asked for, else the folder, else the computer's name, with a number added when another live session already has it, such as `greeter 2`). A key may share 5 sessions at once, 20 in all (429 after that).
- `POST /v1/remote/sessions/{id}/events` with `{"events": [...]}` (at most 50) adds to the transcript. Types: `user`, `assistant`, `tool_call`, `tool_result`, `permission` (with `request_id`), `permission_answered` (`request_id`, `allow`, `by`), `status` (`mode`, `text`), `error`, `compacted` (`text` is the summary the conversation was swapped for), `end`. Fields kept: `type`, `text`, `tool`, `request_id`, `by`, `mode`, `allow`, and `history` when it is `true` (the event is from before sharing began; a computer sends its conversation so far this way when it starts sharing); `text` is cut to 8000 characters, with how much is left out in its last line, and other fields are dropped.
- `GET /v1/remote/sessions/{id}/inbox?wait=` returns `{"inbox": [...]}` and empties it: `{"type": "message", "text", "by"}`, `{"type": "answer", "request_id", "allow", "by"}` and `{"type": "interrupt", "by"}`. `wait` (at most 25 s) holds the request until something arrives. A session whose computer hasn't called in for 10 minutes ends.
- `POST /v1/remote/sessions/{id}/title` with `{"title"}` renames it; the answer's `title` is the name it ended up with (numbered if taken). Readers get a `status` event.
- `DELETE /v1/remote/sessions/{id}` ends it.

A controller's side:

- `GET /v1/remote/sessions` lists live sessions, each with its `title` and `waiting_for` (the permission requests still open).
- `GET /v1/remote/sessions/{id}/events?after=&wait=` returns `{"events", "next", "missed", "ended", "session"}`. Each event has a `seq`; pass the last `next` as `after`. The brain keeps the newest 2000 events and at most about 2 MB of their text, and `missed` says some were dropped.
- `POST /v1/remote/sessions/{id}/messages` with `{"text"}` (up to 8000 characters) queues a message and shows it in the transcript as `remote_message`.
- `POST /v1/remote/sessions/{id}/answers` with `{"request_id", "allow"}` answers a waiting request. The first answer wins: a second one gets 409 naming who answered, and an answer given on the computer closes the request too.
- `POST /v1/remote/sessions/{id}/interrupt` stops the current turn, like Esc on the computer.
- An ended session answers 410 for a few minutes, then 404.

## Outbound request watch

Every HTTP request the brain sends (tools, scheduled jobs, model and tool-hub calls) and every mail sign-in, send and saved draft is written to `OUTBOUND_LOG` (default `/srv/ai/brain/state/outbound.log`, owner-only, rotated at 5 MB with 3 older files kept): time, tool (`brain` when no tool asked for it, `job:<kind>` for a scheduled job), method, host, the path with only the names of query values, bytes sent, the answer status and how long it took. Bodies, query values, headers and secrets are never written. A path part, query name or host label that holds one of the brain's secrets (in any letter case, also when percent-encoded) shows as `[hidden]`, as does a path part or query name that looks like a token (12 or more characters mixing letters and digits, or 24 or more of only letters or only digits), and control and line-break characters are dropped so no field can start a new line. Work a tool hands to another thread (pages opened ahead in research, code checks, sends held in the undo window) keeps that tool's name.

A request to a host that isn't one of the brain's configured services is flagged at warning level when it carries something that looks like a secret (one of the brain's own keys or passwords in any letter case, or a common key, token or password shape, in the host name, the address before or after percent-decoding, a header or the first 256 KB of the body), when it sends more than 1 MB, or when it sends a body of unknown size (a stream, a file without a length, or chunked). Streamed bodies are not scanned for secrets, only flagged. The configured services are the brain's own addresses (tool hub, engine, starfire, code runner, docs library, search, files link), the built-in weather, currency and domain-lookup services, the own app and mail settings, the own apps list, the trainer, this machine, and any hosts listed in `OUTBOUND_KNOWN_HOSTS` (comma-separated; a listed host covers its subdomains). Flags are log only: nothing is blocked yet.

Known limits: a key split across path segments, query names or host labels is not detected. Host labels are hidden only when they hold a known secret or a secret shape, so token-looking or cloud host names are shown in full. Because known secrets match in any letter case, a word-like secret can also hide matching words in paths to unlisted hosts (log only).

| Call | Answer |
|---|---|
| `GET /v1/outbound` | `{"requests": <count since the brain started>, "flagged": {"secret": N, "big_upload": N, "unknown_size_upload": N}, "recent_flags": [{"time", "tool", "method", "host", "path", "sent_bytes", "status", "flags"}], "big_upload_bytes", "blocking": false}`, newest flag first, the last 50 kept until a restart. Needs the main key (a device key gets 403) |

Requests made by other programs are not seen by the watch: the tool hub's servers (web search and page reading through the hub, the browser and YouTube tools on Arty's PC, homelab tools), commands run on Arty's PC or the code runner, the calendar feed reader (a separate process) and the certificate check's own TLS connection.

## Health

`GET /health` (no key) returns `{"ok": true}`.

## ArtyBox

`GET /artybox/...` (no key) serves a built copy of the ArtyBox web client from `apps/artybox/site` (`ARTY_ARTYBOX_DIR` to
move it): only known file types, never hidden files or tests, with a Content-Security-Policy that also allows `blob:` for the character and
its textures. Nothing under `/artybox/` needs or serves a key. `GET /v1/artybox/character` needs the key, like every
other `/v1/` call, and serves exactly the one `.vrm` file named by `ARTYBOX_VRM_FILE` (at most 64 MB); with nothing set
it serves the bundled default character of the built site, and answers 404 only when there is none.
`GET /v1/artybox/characters` (key) lists the owner's folder `ARTYBOX_VRM_DIR` as
`{"characters": [{"id", "name", "size", "file"}], "skipped": [{"name", "reason", "size"}], "manifest"}` (`manifest` is
the folder's `artybox-addons.json` or null; one that couldn't be opened is tried again after 2 seconds, by one request,
while the others get the last list; with no list yet they wait 2 seconds and then get a 503 that says so), and
`GET /v1/artybox/characters/<id>` (key, 16 hex characters from that list) serves one file of up to 256 MB. See
[apps/artybox/README.md](../apps/artybox/README.md).

### Wardrobe items and animations

Items (`.glb`) and animations (`.vrma`) lie directly in the characters folder `ARTYBOX_VRM_DIR`, next to the `.vrm` files, and
share its `artybox-addons.json` (format version 2). `deploy.sh` puts that folder on the server
([apps/artybox/README.md](../apps/artybox/README.md#the-character)). Both routes are a `GET` with the key, like the character routes:

- `GET /v1/artybox/addons` lists them.
- `GET /v1/artybox/addons/<id>` (16 hex characters from that list) serves one file of up to 256 MB as `model/gltf-binary`.

The header `X-ArtyBox-Own-Page: 1` says that the page asking is the owner's own. Send it with both routes. Without it, or with
any other value, an item without a licence is not served: the list names it under `skipped` and its file is a 404. The header
only adds to the key and never stands in for it, so anyone who holds the key can send it.

```
GET /v1/artybox/addons HTTP/1.1
Authorization: Bearer <key>
X-ArtyBox-Own-Page: 1
```

With this `artybox-addons.json` in a folder that holds `First.vrm`, `Red-Hat.glb`, `big_wave.vrma`, `loose.glb` and a
`page.glb` that is really a web page:

```json
{"format": "artybox-addons", "version": 2,
 "avatars": [{"id": "first", "name": "First", "file": "First.vrm", "defaultOutfit": "hat"}],
 "outfits": [{"id": "hat", "name": "Hat", "avatar": "first", "file": "Red-Hat.glb", "licence": "CC-BY-4.0", "author": "Sam Example"}],
 "animations": [{"id": "wave", "name": "Wave", "file": "big_wave.vrma", "licence": "CC0-1.0"}]}
```

the answer is a 200 with `Cache-Control: private, no-store` and

```json
{"addons": [
  {"id": "e6b54c458f1dcda8", "name": "big wave", "kind": "animation", "size": 22, "file": "big_wave.vrma", "licence": "CC0-1.0", "author": null},
  {"id": "5196dfc2b8aed56c", "name": "loose", "kind": "item", "size": 18, "file": "loose.glb", "licence": "licence unknown", "author": null},
  {"id": "54cd748b82ffe801", "name": "Red Hat", "kind": "item", "size": 21, "file": "Red-Hat.glb", "licence": "CC-BY-4.0", "author": "Sam Example"}],
 "skipped": [{"name": "page", "reason": "wrong type", "size": 15}],
 "manifest": {"format": "artybox-addons", "version": 2, "avatars": [...], "outfits": [...], "animations": [...]}}
```

Without `X-ArtyBox-Own-Page: 1` the entry `loose` is missing from `addons`, and `skipped` holds
`{"name": "loose", "reason": "licence unknown", "size": 18}` as well.

- `kind` is `item` or `animation`, from the file's ending. `name` is made from the file name. `file` is the plain file name, or
  null when it holds control or direction characters.
- `licence` and `author` come from the manifest: the brain takes every entry, in any list of the manifest, whose `file` is
  exactly the file's name, and uses the first text that counts (`license` is read too; at most 200 characters). An empty value,
  anything that is not text, and the words "unknown", "licence unknown", "unknown licence", "no licence" (with either spelling
  of licence), "none", "n/a", "-" and "?", in any capitals and also with invisible characters around or in them, count as nothing
  said ("tbd" too). `licence` is then `licence unknown`, and `author` is null. A `licence` counts only if the brain understands the
  whole text, so set it by its short name: "CC-BY-4.0". It understands
  - one or more names of licences that allow passing the item on, with their version: "MIT", "CC BY-SA 4.0", "Apache License, Version 2.0",
    "GPL-3.0-or-later", "public domain". The one list is `KNOWN_LICENCES` in `brain/licence_grammar.py`. Several are joined by "and", "or",
    a comma, a slash or a line break;
  - the official address of that licence, alone or after its name;
  - one credit before or after them: "made by Sam Example", "uploaded by Sam", or "Red Hat by Sam", where "Red Hat" is the name of the item
    in the manifest or of its file, in at most four words. A maker is one or two capitalised words in Latin letters.

  Anything else in the text makes it `licence unknown`, whatever it says: "MIT, but no redistribution", "CC-BY-4.0. Weitergabe verboten.",
  "Redistribution allowed", "© 2024 Name, MIT". So does a second entry for the same file that isn't understood. The Creative Commons sign (🅭)
  or "CC" doesn't say which of its licences is meant, but each of them allows passing the unchanged work on, not for money and with its maker
  named, so it counts, and so do the signs for the public domain (🅮) and CC0 (🄍).
- `manifest` is the whole `artybox-addons.json` as it stands, or null when it is missing or broken (see the character routes).
  Without one every item has an unknown licence. A broken entry in it only costs that item its licence and author.
- `skipped` gives the reason `too big` (over 256 MB), `wrong type` (the file does not start as binary glTF version 2),
  `unreadable`, `licence unknown` (nothing is said) or `licence doesn't say it may be passed on: "..." wasn't understood`, with the
  part that wasn't understood and how to set the licence. Links, files with other hard links, hidden files, folders, empty files and other endings
  are not named at all. Each list holds at most 200 entries.
- The brain opens the files once and again only when they change: a file that is new, or has another size or time, is looked at
  again at the next request. One it could not read stays under `skipped` and is tried again at every request until it can be
  read. The same goes for `artybox-addons.json`: a failed read is tried again at the next request, a broken one is read again
  only when it changes. One request reads a folder at a time; the others get the last known list meanwhile, or wait up to
  2 seconds and get a 503 if there is none yet. Before that list is used, each file's size and times are compared with what
  was read: a file that changed or is gone is left out until it has been read again. When `artybox-addons.json` itself changed
  since it was read, no licence is sure any more, so `addons` is empty and `manifest` null until it has been read again.
- What is sent is the file that was checked: if it, or its licence, changed while it was being opened, the answer is a 404 and the
  next request looks again. The characters of the folder work the same way.
- A file that is not served is named in the brain's log once, and one deleted while the list is read is left out.

`GET /v1/artybox/addons/54cd748b82ffe801` answers 200 with the bytes of `Red-Hat.glb`, `Content-Type: model/gltf-binary`,
`Content-Length: 21` and `Cache-Control: private, no-store`. Other answers, all `{"error": {"message": "..."}}`: 401 for a
missing or wrong key, 403 for a request marked as from another account, 404 for an id that is not in the list for this
request, which is also the answer for a file under `skipped`, `unreadable` included, and 503 when the folder can't be read just
now or a listed file fails at the moment it is opened.

### Job helper

`GET /v1/artybox/jobs` (key) lists the owner's background jobs for ArtyBox's helper character:
`{"jobs": [{"id", "title", "state"}]}`, or `{"jobs": []}` when there is nothing to show. `state` is `running`,
`question` (a task waits for you to do something, such as signing in), `approval` (a task waits on an Allow card), `done`
or `failed`. Jobs that wait for you come first, then the newest, 50 at most. An `id` stays the same for the life of its
job, is never given to another one and answers nothing: tasks and Allow cards are answered on their own routes.

| Listed | Title shown |
|---|---|
| Background tasks | the person's own short wording when it is safe, else `Background task`, `Scheduled job` (started by a schedule), `Tidy the inbox` or `Fix a server problem` |
| Scheduled watchers, briefings, inbox tidies and digests, while they run | always the kind: `Page watcher`, `Price watcher`, `Server watcher`, `Daily briefing`, `Inbox tidy`, `Digest` |
| Chat jobs (`POST /v1/chat/jobs`) that have been answering for 10 seconds | always `Answering a chat` |

- The own wording is the title or instructions an app sends to `POST /v1/tasks` or `POST /v1/schedules`. When the model
  starts the task or schedule in a chat, its title is used only if every word of it (small words such as "the" aside) is
  in the message the person typed; words they quoted, a message of several lines and one over 300 characters do not
  count.
- A wording is dropped for the kind of job when the secret scrubber finds anything in it or in the instructions behind
  it, or when it holds a path, a web or email address, a file name, a quotation, a number of 5 or more digits, a word
  that mixes letters and digits, a word such as "password" or "key", several lines or more than 120 characters. What is
  left is scrubbed again on every answer and cut to 40 characters at a word.
- Never sent: results, errors, questions, the text of Allow cards, instructions, monitor names, email subjects and the
  raw task title that `GET /v1/tasks` shows. Tasks and schedules from before this route show only their kind.
- Left out: queued tasks, private chats and the tasks they start, chats in a place other people can read, plain
  reminders and Arty's own housekeeping. A cancelled task, a stopped chat and a schedule cancelled, paused or deleted
  while it runs go at once.
- `done` and `failed` stay for 45 seconds. Chats and scheduled runs are kept in memory, so a brain restart drops them.
- The keys that read `GET /v1/tasks` read this route: Arty's own keys and approved device keys. A room key and a request
  marked as another account get `403`, a wrong or revoked key `401`.
- `OPTIONS` is answered exactly as for `/v1/chat/completions`: the brain sends no CORS headers (`501`), so the page has
  to come from the brain's own address, as it does in every Arty app.
- It is made to be asked every 2 seconds: a `200` writes no log line, and asking never counts as a chat, as following a
  chat job or as a reason to keep the GPU busy.

### Memory panel

What Arty remembers about its owner, one fact at a time, for ArtyBox's memory panel. These routes use the same store,
history and forgetting as the memory page (`GET /v1/memory/facts`, `POST /v1/memory/edit`, `POST /v1/memory/delete`).

| | |
|---|---|
| `GET /v1/artybox/memory` | `{"session": "owner", "can": ["edit", "forget"]}` for the owner, `{"session": "other", "can": []}` for anyone else. Never a fact |
| `GET /v1/artybox/memory/facts` | `{"facts": [{"id", "version", "text", "entity", "learned_at"?, "source"?}]}`, all of them however many, newest learned first, then those without a date, last saved first |
| `PATCH /v1/artybox/memory/facts/{id}` | `If-Match: "<version>"` and `{"text"}` changes that fact: `{"undo"}`, or `{}` when the words were the same or there is no undo |
| `DELETE /v1/artybox/memory/facts/{id}` | `If-Match: "<version>"` forgets that fact at once: `{"undo"}`, or `{}` when there is no undo |
| `POST /v1/artybox/memory/undo` | `{"undo"}` puts the fact back: 200 `{}` |

- **`entity`** is the name the fact is saved under, the same as `entity` in `GET /v1/memory/facts`, so two facts with the
  same words can be told apart. `learned_at` is a UTC date and time. `source` is one of three texts: `picked out of a chat`,
  `saved by Arty with its memory tools` or `added from an app`; it never names the chat. Both come from the learned log, which
  goes back 8 days and 5000 facts, and are left out for anything older. After an edit they are the moment of the edit and
  `added from an app`; an undo gives back what they were before.
- **`id` and `version`:** an edit here or on the memory page keeps the `id` and gives a new `version`. An edit without a
  change (the same words once spaces are folded) keeps both and changes nothing. A version never returns and an `id` belongs
  to one fact: a fact that is deleted and added again, or reworded any other way (in a chat, in the memory text, by a
  rollback), is a new fact with a new `id` and `version`. They are kept in `MEMORY_FACT_IDS_FILE` (default
  `/srv/ai/brain/state/memory-fact-ids.json`, readable by Arty's user only) beside a keyed mark of each fact, not its words.
- **`text`** has 1 to 2000 characters. Every run of spaces, line breaks and tabs is saved as one space, because a fact is one
  line. Nothing else is rewritten: composed and decomposed accents stay as they were sent. Control and invisible characters
  are refused, except the joiners U+200C and U+200D, and so is anything that looks like a password, key, code or card detail
  (400). Words that are already saved under the same name, capitals and spaces aside, are 409. A fact that was saved some other
  way is listed as it is, also when it is too long or holds characters refused here; it can be forgotten, or edited into a
  text that is allowed.
- **All or nothing:** an edit, a forget or an undo that the memory store does not finish is taken back and is 503. If the store
  can't do that either, the new wording is taken out before the next list, change or forget, here, on the memory page or in a chat; until that
  works the list is 503. Only a restart of the brain in between leaves both wordings.
- **An undo** works for 10 minutes, once, and only for the session that made the change: the same device key, or the same one
  of Arty's own keys with the same app name. There is one latest change for the whole server, not one for each session, so a
  newer change from any session here ends the undo before it. Changes on the memory page or in a chat don't count as the
  latest. Anything else is 404. It gives the fact the same `id` and text and a new `version`.
- **An undo never brings back what was forgotten another way since:** on the memory page, in the memory text, in a chat, with
  "forget the last minutes" or with the whole name. That, a fact that changed meanwhile and an `id` in use again are 409 with
  the reason, and nothing is changed. An undo is spent after its own 409, but not after a 412 of an edit or a forget, nor after
  a 503.
- **No undo is offered** when it could not work: for a fact that looks like a password, key, code or card detail, and while the
  same words in other capitals stay saved under the same name.
- **What is kept:** a forgotten fact leaves the memory, the learned log and the history at once. Only the undo holds it, in
  the brain's own memory and never on disk, and it is gone for good after 10 minutes, at the next change here, when it is
  forgotten another way, or when the brain restarts. After an undo the older versions in the history stay without the fact, and
  the message it was learned from stays out of what new chats get. An edit leaves the old words in the history, as on the
  memory page.
- **What forgetting does not cover:** chats keep what was said word for word; only new chats stop getting the message the fact
  was learned from, when Arty knows which one. **Backups are not covered:** those that `arty-backup` made earlier still hold the
  fact until they are replaced (the newest 7 are kept, see [Backups](setup.md#backups)), and so does any copy made by hand.
  Restoring one brings the fact back. Arty can also learn it again when it is said again.
- **Order of the checks:** 403 for a request marked as another account or a room key, 401 for the key, 413 or 400 for a body that
  is too large or not a JSON object, 403 for a caller that is not the owner, then 404 for an `id` that is not 32 lower-case hex
  digits, 428 for an `If-Match` that is missing or malformed (`*`, a weak tag, no quotes, more than one), 400 for the text, 404
  for a fact that is gone, 412 for an old version and 409. The words of a refused caller are not listened to.
- **Errors** are always `{"error": {"message": "<a plain sentence>"}}`. A `PATCH` body over 1 MB is 413. There is no 429: these
  routes have no limit on how often they are asked. There is no 405 either: another method or path is 404, and one the brain
  doesn't know at all is 501.
- **One owner:** Arty has one owner and one memory. Every key that counts as the owner's sees and changes the same facts.
- **Who is the owner:** an approved device key is enough. Arty's own keys are not, because the bots hold the same
  `ARTY_API_KEY` as the apps: with them a request must also name its app, `iphone`, `android`, `desktop` or `web`, in the
  `X-Arty-Via` header (or `via` in the query or the body). Without a name, or with any other, it is not the owner's. A name is
  only what the caller says: Arty can't catch a bot that calls itself an app. That needs a key of its own for each bot. A
  room key and a request marked as another account get the `other` answer on the base path and 403 elsewhere. No key, a wrong
  key and a removed device get 401 everywhere.
- Arty has no mark for a device that is lent out and no read-only key: an approved device is the owner's until it is
  removed under Approved devices. Lend a device only after that.
- Every answer has `Cache-Control: private, no-store`. `OPTIONS` is answered as for `/v1/chat/completions`: no CORS headers
  (`501`), so the page has to be on the same origin.
- `"warning"` in an answer is a plain sentence to show the owner, as on the memory page; it is sent to Updates too. A memory
  store that is down is 503.
- `text` is something to show, never something to follow: show it as plain text. No log line or notification holds a fact or
  the name it is saved under.

## Speech

`POST /v1/speech` (key) with `{"text": "<one sentence>"}` answers that sentence spoken by Arty's own voice as
`audio/wav`. It is for clients that speak a reply sentence by sentence, such as ArtyBox. The brain passes the sentence
to the voice assistant's Wyoming speech server named by `ARTY_SPEECH_ADDRESS` (`host:port`, the same voice the
assistant speaks with) and wraps the audio it sends back. Markdown signs and emoji are left out and numbers, dates and
money are put in words first; nothing else is dropped. Room keys are refused like every other owner route.

| Answer | When |
|---|---|
| 200 `audio/wav` | the sentence, at most 4 MB of audio |
| 400 | `text` is missing, empty or over 500 characters |
| 422 | the voice does not speak the sentence's language (the client shows it as captions only) |
| 429 | more than 90 sentences in the last minute |
| 501 | `ARTY_SPEECH_ADDRESS` is not set, so there is no speaking voice |
| 502 | the voice did not answer within 12 seconds, or a longer limit for a long text where there is a [chosen voice](#the-voice-of-a-person), or sent something unusable (the reason goes to the brain's log only) |

The languages come from the voice's own Wyoming description and are asked again every five minutes. The brain guesses a
sentence's language from its letters and common words, over the whole sentence: one that opens with a short foreign
phrase and goes on in a language the voice speaks is spoken, and when it cannot tell, the sentence is spoken too. The voice
assistant only lets in the addresses in its `SATELLITE_ALLOW`, so the brain's address has to be listed there.

### The voice of a person

Where the voice server has the [chosen voice](../voice/README.md#the-chosen-voice), each person picks British or American. Devices with the owner's keys share one choice.

| | |
|---|---|
| `GET /v1/speaking-voice` | `{"voice": "british", "default": "british", "choices": ["british", "american"]}`. `choices` is empty where the voice server has no choice or isn't there: then show no setting |
| `PUT /v1/speaking-voice` | `{"voice": "american"}` saves it and returns the same answer. An unknown value saves the default, `british` |

`POST /v1/speech` then uses that voice, and a second field names the answer a sentence belongs to: `"answer"`, a name of your own for the whole answer (up to 64 characters),
sent with each of its sentences, one after the other. The reply has the header `X-Arty-Voice`: who spoke last, `british`, `american` or `piper`.
Once Piper had to take over, it says the rest of that answer too; nothing is said again. When the voice server doesn't answer, the reply is a 502
within a few seconds: say the rest on the device.

Without `answer` the sentences of one key stay with Piper until it has been quiet for 30 seconds. Fixed help for someone in danger is always Piper's and waits for no other sentence.
Send at most about 80 characters at a time, and 60 first: the sound comes as one file, and Piper says all of a text the engine can't make in 4 to 5 seconds.

## Arty for iPhone

The iPhone app carries its own pages, so the brain serves none of them. `GET /ios/...` (no key) answers every address of the
earlier web app with one page. It says first that the chats kept in that browser can no longer be opened there, and saves them
as one text file on the device: title, dates, who said what, the messages still waiting to be sent, and one line for each file,
picture and card to call or text somebody, without a key or a setting. The page sends nothing and deletes nothing of them. It
also says that the web app has ended, links to `/start`, lists the waiting messages, and leads an old `?authorise=CODE` link on to `/authorise`. `/ios/sw.js` is a service worker that
unregisters itself and deletes the web app's caches. See [apps/ios-native/README.md](../apps/ios-native/README.md).

## The start page

`GET /start` (no key) serves the page from `apps/start`, with the headers of `/authorise`. It is the same for everybody. With a
key it asks its test question through `POST /v1/chat/jobs` (client `web`), and makes the QR code with
`POST /v1/phone-link/offers`, which needs Arty's own key. The key is kept in the browser under `arty.connection`, which
`/authorise` and `/artybox/` read too.
