[Arty](../README.md) / [Docs](README.md)

# Using Arty

Day-to-day use of a running Arty: chatting, models, pictures, approvals, documents, memory and where things live.

- **Chat**: any of the apps, or your own code through [the Arty API](API.md).
- **In the browser**: [starfire.ai](https://github.com/drew-codes-things/starfire.ai) works with Arty. In starfire,
  Settings → Connections → "Add API provider" → "Other (OpenAI-compatible)", with the brain's address
  (`http://<AI_ADDRESS>:8081/v1`) and `ARTY_API_KEY`, then pick `Arty` (the main model; the old name `assistant-core` still works).
  A browser chat like this sends no app name. A "yes" there allows a risky step unless `only_named_apps_approve` is on
  ([Only the taught voice](../voice/README.md#only-the-taught-voice-off-unless-asked-for)).
- **Models**: on the brain's container, `ai-pull <model>` downloads one (no arguments: suggestions), `ai-models`
  lists them, says whether the [fixed start of a prompt](how-it-works.md#the-fixed-start-of-a-prompt) is used, and `ai-use <model>` switches Arty's main model. Or tell Arty "switch to <model>" in any app;
  any installed model that can use tools is accepted (list some in `arty_models` in `brain.json` to limit them). Only models that can use tools can run Arty, unless you run
  `ai-toolless on`. Hugging Face GGUFs work too: `ai-pull hf.co/<user>/<repo>:Q4_K_M` installs one under a short
  name read from the file (such as `qwen3-8b-q4km`), and `ai-pull bonsai2.5-27b-ptq1 --from hf.co/<user>/<repo>:<quant>`
  installs that repository and quant under the short name given (the same source again downloads nothing; another
  source replaces the model once its download is checked). A model whose names hold words beyond its base model
  (a finetune's name, for example) keeps them in its short name, and the engine lists it as restricted.
  A download shows its progress,
  Ctrl-C (or stopping the script with a signal) stops it in the engine too, and it gives up after
  `AI_PULL_MAX_SECONDS` (6 hours unless set) or when nothing arrives for `AI_PULL_STALL_SECONDS` (5 minutes unless set).
- **Naming a model in a message**: in Arty Desktop, the phone apps and starfire's chat, a message that starts a
  sentence with "use qwen3.8-27b-q2 to summarise this", "use the 27B for this", "with the 35B, write ..." or "ask the
  remote model to ..." runs that turn on the named model, with the same access as the model list (a model you
  can't pick gets "That model isn't available to you."). Only what you typed counts: quoted text, code, screen
  descriptions, attached or mentioned files and other API callers never switch the model. A name has to be the
  model's whole name, its friendly name (`model_labels`), one of its short names (`model_aliases`) or a short form
  of the friendly name: the size when it is a word of its own ("the 14B"), the size with the rest of the friendly
  name, or the rest of the friendly name with "model" or "one" ("the coder one"). "Main", "default" and "remote"
  need the word "model" or "one"; "the main one", "the default one" and "the remote one" count only as a plain order. It starts the message (or follows a short "Thanks." or "OK."), and what follows is nothing more; "please", "thanks", "now", "again", "instead", "for this" (question, one, chat), "for now" or "from now on"; "for this" and a colon with something after it ("for this: ..."), or another of those words and a colon followed by a job; one question sentence of any length ("use the remote one. What is DNS?"); or "to", "and" or a comma with a job: a writing verb ("write", "summarise", "explain", "translate"), "answer", "reply" or "respond" with this or me (or that or it at the end), "review" with this, my or the code, or "help", "fix", "check", "tell", "do", "read", "debug" or "continue" with this (or that or it at the end); "help me" counts at the end, before "with this", "with that" or "with it", or before one of these jobs ("help me fix this" does, "help me fix the TV" does not), and "tell me" not before "if", "when" or "whether". "use the remote one to pause the film", "use the main one to answer the phone", "use the remote one: the batteries are fine", "use the main one for dinner" and "The TV is too loud. Use the remote one" change nothing, and neither does an answer to a choice Arty just offered (a question whose last sentence holds "which", asks "What ... should I" or "Where ... should I", or holds the same main, default or remote word). `model_aliases` in `brain.json`
  maps a model id to its short names, such as `{"qwen3:14b": ["14b", "qwen3 14b"]}`, so friendly names can stay
  long. A short name is one or more whole words (a full stop or other mark at its end is dropped); one that starts
  with a word such as "the" or "my", ends with "model" or "one", is "main", "default" or "remote", or is an everyday
  word such as "it" or "okay" is left out with one warning in the log. Give a short name to two models (both 27B
  ones, say) and it asks which one you meant; "the main one" or "main" answers that question too. In a message longer
  than one short line, a one-word name below the whole id (a short name or a one-word label) only counts in the first
  sentence, so pasted text that ends "Switch to outlaw." changes nothing. A model's exact id or label answers "Which
  one did you mean?" even in quotes, brackets or bold, or with an attachment or app note after it. A close answer
  counts too: words that are all part of one offered model's id, label or short names ("the 27b one"), or a plain word
  spelled one letter wrong (two in a word of 10 or more letters) with the same first letter ("aggresive", not
  "filtered" or "unaltered"); words with numbers must match exactly, and "latest", "only" and "required" are not names.
  A misspelling never picks a private model, one that matches `unrestricted_models`, one the engine lists as
  restricted, or one whose id, label, place or short names hold a word from `exact_name_words` in `brain.json`
  (any case; the repo file lists "unfiltered", "unaligned", "unrestricted", "unruled" and "freeform"). When the setting
  is missing, null, not a list or holds no usable word, those five words are used; only an explicit empty list `[]`
  turns the word check off. The deploy keeps the live list's own words and adds any repo word it lacks, and replaces
  a live value that is not a list with the repo list. Those models need a word of their name spelled right, so
  "unfiltred" asks again. When it fits several of the offered models Arty asks again
  with only those, at most three times; an answer that fits none ("either", "you pick") never picks one.
  "From now on use X", "switch to X" or "go back to X" also moves the app's model list to X, so it stays until you
  pick another model. When two models match the reply asks "Which one did you mean: A or B?"; anything else is
  answered normally, and `helper_models` can't be named. The reply's model note names the model that answered.
- **A picked model that's gone**: if the model you picked is no longer in the list, the reply says so in one line
  instead of quietly answering on the main model.
- **One model**: with `one_model` on (the default), the main model also writes code, answers room code turns and
  takes picture chats once the engine reports that it can see, so nothing else is loaded on the card.
  No other model ever answers in its place: when the main model fails to load or errors, the reply says "The main
  model couldn't answer just now (reason). Try again in a moment, or pick ... in the model list", naming the other
  `arty_models`, and a room turn passes. Other models run only when someone picks them. A request for the main model
  that arrives while the main is still writing a long reply for something else waits for the engine, and after 10
  minutes ends with the engine's busy error. `helper_models` entries are never
  offered in a model list or picked by name (the old 7B picture model is listed there so it stays hidden).
- **Model check-up**: switching the main model, or saying "run the model check-up", gives the model 24 short questions
  (up to three minutes, or just over six when a result is close; never while the card is training). A result is close when
  one answer more or less would change what the model may do. Then Arty asks nine more questions of that kind and counts all 15. An answer that can't be read
  for sure counts as not passed. The result in Updates says how closely its work is checked:
  strict (Arty's rules decide, as for every model that was never checked), assisted (the model decides, the rules check it)
  or trusted (the rules only log). A repaired tool call, an empty reply or you saying a reply was wrong drops that part one
  level, and only a new check-up raises it. A model that was never checked, or is strict on tool calls, reading your answers
  or dates and numbers, asks before every step that changes something and is shown fewer tools
  ([the tiers](limitations.md)). One that does very badly is **chat only**: it gets no tools, and Arty says so in Updates
  and once in the chat. You can run the check-up again under Models in the settings. The More page of the iPhone app and the model picker of the Android app say which tier the model in use is in. Fact checks stay strict whatever the score. Safety checks, your approval,
  secrets and who may change facts about you never move.
  After an update Arty starts one check-up of the main model by itself when it has none for the new version: once, only
  when nobody has used Arty for five minutes and no job is waiting, and only for a model on your own engine, never an
  online one. When you start using Arty it stops between two questions and starts again once Arty is idle.
  If a model that had passed comes out too low, nothing changes yet: Updates says what was too low, and Arty runs a second
  check-up when nobody has used it for five minutes. When that one, or one you start yourself, is too low as well, the model
  loses its pass. It also loses it when no second check-up finished within two days of the low one; tries that fail or a
  restart don't make that longer. Updates says once that the pass is lost, and why. A new build under the same name starts fresh.
  A repaired tool call, an empty reply or your correction still counts at once. A good second check-up that Arty started by
  itself keeps the pass but raises nothing, so what such a slip took stays lower until you run the check-up again, or Arty
  runs one after an update. If the slip takes the pass, the low result counts from then on too.
  `"check_up_after_update": false` in `brain.json` turns this off, and an update keeps that choice. `0`, `null` and
  `"false"` turn it off too, and so does anything else that isn't `true`, with a line in the log.
- **Safety check time**: `safety_check_seconds` in `brain.json` (300 unless set, not scaled by
  `side_job_seconds_scale`) is how long the safety check may take, including the wait while background GPU work holds
  `jobs.gpu_lock` and loading the main model back onto the card. A request that needs the check and can't get it in
  that time is refused with "I can't check this request right now". With `jobs.trainer_url` set to the training
  controller (the same address as the engine's `trainer_url`), the controller hears that Arty is in use for the
  whole wait and the check, so background work that yields to Arty lets go of the card, and hears that the check is
  over once it has finished or given up.
- **Pictures**: `vision_model` in `brain.json` names the model that looks at pictures when the main model can't see.
  A picked model that can't see (such as `qwen3:14b`) has its pictures described by the main model when the main can
  see (`one_model` on and `vision_model` naming the main, as shipped); otherwise by the first `helper_models` entry
  that can see. A picked model that can see describes its own. If it isn't
  downloaded, the first downloaded Arty model that can see is used (never a solo model). The main model and the vision
  model don't fit on the 12 GB card together, so with `route_picture_chats` (on by default) a chat with plain `Arty`
  that brings a new picture is answered by the vision model too, when it can use tools, instead of swapping the main
  model back in for the answer. A picture uploaded through the apps starts the vision model loading while you type.
  Set it to `false` to keep picture answers on the main model.
- **Picking a model per job**: Arty CLI's agent mode runs on `coding_model` (the main model). For
  anything else the main model can hand a job to another model in `arty_models` with `ask_other_model`;
  `model_strengths` says what each one is best at. A model that isn't downloaded is never picked: Arty falls back to
  the coding model in agent mode, or the main model, and logs it.
- **Coding questions in chat**: `route_coding_chats` in `brain.json` (on by default when `coding_model` is set) sends a
  chat to `coding_model` when it picks plain `Arty` and is clearly about code: a fenced code block, a pasted traceback or
  compiler error, or asking to write, fix, debug, refactor, review or explain code, a script, a regex, a SQL query or a
  shell command. A short question only moves when the coding model is already loaded; a long paste, a whole app or a
  change across a project always does, so a quick question doesn't cost two model swaps. Every app gets it with no update, the reply still comes from Arty, and the main model is loaded again
  200 seconds later. A model picked by name, solo models and the private add-on are never moved; if the coding model
  isn't downloaded, the main model answers and the brain logs it. Set it to `false` to keep every chat on the main model.
  As shipped, `coding_model` is the main model, so coding chats stay on it; pictures still go to the vision model. A coding
  question gets its code in the reply: Arty doesn't write it to a file or run it, on its PC or yours, unless you ask it
  to run, test, save, install or build it.
- **Models on their own**: anything listed in `solo_models` in `brain.json` shows up in the apps' model pickers as a
  plain chat, with no Arty persona, tools or memory.
- **Approvals**: in chat Arty asks and acts when you say yes; for background tasks, Updates in the phone and desktop
  apps shows Approve and Deny. The rules are under `approval` in `brain.json`.
  After Arty has read a page, an email or a file, it also asks before it deletes a note you didn't name yourself, and the
  question shows which note it is. The same goes once it has looked at a note that holds text from a page, an email or a
  recording. A click on a website's button that deletes something or ends an account always asks first.
  Small things you typed yourself run without a question: "I got the soap, tick it off my shopping list", "move the vet to Wednesday", or
  "Actually I meant soya milk, not oat" right after. "Undo that" takes them back. Clearing a whole list still asks. The exact rule is in [tools-trust-boundary.md](tools-trust-boundary.md).
- **Picking a chat up days later**: the apps send when each message was written, so a reminder for "tomorrow" in Friday's message
  still lands on Saturday when you reply on Monday. If you say yes on Monday to something that was for Saturday, Arty
  doesn't do it: it says the day has passed and asks when you want it instead. A chat with no dates in it just carries
  on. A one-off scheduled job that missed its day while Arty was off isn't run late either; you get a notification
  asking whether to reschedule it.
- **Messages to other people**: a message goes out without a question only when it is exactly what you typed after
  the recipient in your latest message: "Tell Priya I'm running 10 minutes late", "Text mum where are you" or "Text mum
  👍" send as typed. The recipient has to come straight after the sending word, only "please", "thanks", "thank you"
  or "for me" may follow the message, and only a final full stop, question mark or exclamation mark may be left off.
  "seven" for "7" is fine; any other change, even one letter, a mark or an emoji, means a card. "Send a message to
  Priya" with nothing to say gets "What would you like the message to say?", and your answer to that question is sent
  as typed. Anything else (a message Arty wrote, a changed word, a forward, a translation, words from a page or file,
  words you said earlier in the chat, any value you didn't type such as a number or a reply-to-all flag) is shown
  first with its recipient and exact text, and goes only after a plain yes to that card; a changed text needs a new
  yes. Several such messages in one step share one card, and one yes sends them all. The brain's own email tools and
  the desktop app's message tool always ask with their own card. An app tool counts as a message send when its name
  has a sending word (send, text, message, email, post, reply, notify and the like) and no reading word (read, get,
  list, search, find, show, fetch, view, count, check and the like), when its description says it sends, or when its
  definition has `"sends_message": true`; `"sends_message": false` is the only way to say it doesn't.
- **Documents**: put files in `~/library` on Arty's PC (or ask Arty to) and `search_library` finds them by meaning.
- **Changing how it behaves**: personality in `brain/persona.md`, instructions in `brain/system-prompt.md`, settings
  in `brain/brain.json` (in `/srv/ai/brain` on the container). Changes apply on the next message.
- **Memory**: each message gets the saved facts that match its words first, then the newest facts, up to 4,000
  characters. Every night at 04:00 a tidy-up moves facts saved twice, and facts a later fact replaces (a new address,
  a new job), out of memory into `/srv/ai/memory/archived-facts.jsonl`, with the reason. Nothing is deleted: say "undo
  the memory tidy-up" to put the last night's facts back. `memory_tidy` in `brain.json` takes `"enabled": false` or
  another `"hour"`.
- **Seeing and correcting what Arty remembers**: after a reply, ask "why do you think that about me?" (or "how do
  you know that about me?", "is that from your memory?") and Arty lists the saved facts that reply matches, each
  with when and how it was saved (from a chat with the message you said it in, by its memory tool, or on a memory
  page; where a fact came from is kept for eight days). A plain "why do you think that?" is a question about the
  reasoning and goes to the model. Then say "forget that" to stop using them in every chat, "change that to ..." to
  correct a single fact for every future chat and device, or start a message with "just for this chat," to go by
  something else in that chat only (nothing is saved and other chats keep the saved fact). A "why" about a reply no
  saved fact matches is answered normally. "From now on, ..." is saved as a lasting preference and the reply ends
  by saying what was saved; "from now on" for one thing ("in this file", "in this thread", "for this document") is
  not saved and only holds in that chat, unless it adds "or any other" ("in this chat or any other"). The note
  saying what was saved comes on every kind of reply. A one-off ("just this once", "for now", "for this chat", "just
  for today", "this week", "at the moment") at the start or end of a message is never picked up on its own, though
  "This week I started ..." and other things that happened still are; "remember that ..."
  is always saved unless it says "just for this chat". The memory page in starfire and the apps can also edit or
  remove any fact.
- **Where a fact came from**: on the memory page of the iPhone and desktop apps each fact says what it was picked up
  from, the day and how sure Arty is, or that there is no record. Forget asks once and names what goes.
- **Undo page**: More, then Undo on the iPhone, or the Undo tab beside Later on the desktop. It lists the reminders,
  list items, cards and other things Arty added in the last two hours, and messages and deletes it is still holding. One
  tap takes one back and says what happened. A phone or computer sees only what was made from it. For Starfire Calendar
  and Drive say "undo that" in the chat.
- **Answer later page**: More, then Answer later on the iPhone, or the Later tab on the desktop. It lists the questions
  and jobs this device is waiting for, their place in line and when they start. Answer next moves a question to the
  front, and Open the answer shows a finished one.
- **Check-ins page**: More, then Check-ins on the iPhone lists the chats Arty starts by itself. Switch one off or on, tap
  Start for the one that waits, or Skip to leave it out. You make and change them by saying so in a chat
  ([background jobs](background-jobs.md#check-ins)).
- **Replies read aloud on the iPhone**: after a question by microphone, or always with More, then Read Arty's replies aloud.
  Arty then writes for the ear: a short first sentence at once for everyday questions, the rest sentence by sentence, and
  when it takes long one line about how far it is. Those lines aren't kept. What its tools found is folded under the
  reply until you close the app. A call works the same way.
- **Why a reply was good or bad**: after a thumbs up or down you can add a reason, or skip it.
- **Persona file**: More, then Persona file in the iPhone app saves Arty's persona, how it talks and, if you tick the
  box, its memory as one file, or loads one from someone else. You see everything the file would change before you use
  it, and Undo puts it back. While someone's style is in use Arty doesn't think first and asks you more often. It needs Arty's own key, not a phone's. Read a file before you share it. More in
  [API.md](API.md#persona-file).
- **Your writing voice**: say "learn my writing voice from this:" with at least 600 words you wrote (pasted, as files, or "from my sent emails"),
  and Arty checks emails, letters, posts and messages it writes in your name against your habits. "Does this sound like me?" compares any text.
  It keeps figures and short word lists, never your sentences; "show", "correct", "turn off" or "delete my writing voice" ("forget how I write", which asks first) any time. More in
  [Writing voice](API.md#writing-voice).
- **Memory as text**: on the memory page of the iPhone, desktop and Android apps, "Edit as text" opens everything
  Arty remembers about you as one plain text: a `## Name` line for each name, then one `- fact` line for each fact
  about it. Change, add or delete lines and press Save. A line Arty can't read is pointed out by its number and
  nothing is saved until it is fixed, and if Arty learned something while you were editing, Save says so and shows the
  latest text instead of overwriting it. Every change to the memory, whoever makes it (a chat, Arty's memory tool, a
  memory page, a text edit, a forget or the nightly tidy-up), is kept as a version with what made it and when. History
  lists them; open one to read the memory as it was and Roll back to put it back. A rollback is a new version too, so
  it can be undone the same way. Deleting lines is an ordinary change you can roll back, and a Save that would remove
  more than half of what Arty remembers asks you first. A fact you ask Arty to forget (Forget on the memory page, or
  "forget that ..." in a chat) is taken out of every kept version as well, so the history never shows it and a
  rollback never brings it back, also under any name you renamed it from or to in the text. Arty keeps the last 100
  versions, in
  `/srv/ai/brain/state/memory-versions.jsonl`, readable by Arty only.
  What you write is saved as facts like any other, so it reaches Arty as facts about you, never as its instructions.
- **What stays in chat history**: forgetting or changing a fact takes it out of Arty's memory, not out of your past
  chats: they still hold what you said, word for word. As background for new chats, in Arty's search of past chats,
  in "what did we talk about?" and in the weekly recap's list of what you asked, Arty leaves out the message the fact
  was learned from (when it has three or more real words) and the forget itself. When you forget (not correct) a
  fact, it also leaves out any later message or reply that repeats it: most of its words for a fact of three or more
  words besides the name, or both words in one sentence for a fact of two. Arty only knows the message a fact came
  from for eight days, and not at all for facts its memory tool saved, so when such a fact is forgotten, new chats
  also stop getting the conversations from before the forget as background: that costs some continuity but stops a
  reworded mention bringing the fact back. Search, "what did we talk about?" and the weekly recap still list an
  earlier message that says the fact in other words: only the fact's own words are matched there, because leaving
  out every earlier chat would empty those recaps. Correcting a fact, on the memory page, with "change that to"
  or by Arty's memory tool, does the same for the background, so the old wording does not ride along, but later
  chats about the corrected fact stay. The memory tool's delete only counts as a correction when, in the same turn
  (or within the undo window after the delete ran), it successfully adds a new version of that fact to the same name,
  keeping at least three quarters of its words and adding none that take it back ("no longer", "not", "cannot",
  "removed", "private", "forgotten": these count when they start the note or sit within three words of the old fact's
  own words, and "asked" or "mentioned" only at the start of the note; "No 5 Baker Street" is not a take-back);
  any other delete is a forget, whatever else is still saved. A correction that comes after its delete
  takes back only that delete's own words, never an earlier forget of the same fact. When the memory tool deletes a
  whole name, every fact saved under it is forgotten this way too. Arty keeps at most 2000 forgotten facts' words
  (the oldest forgets are never pushed out): if one forget would take the list past 2000, the facts that do not fit keep only
  their source messages and the cut-off, and the reply says so like any partly applied forget. If Arty cannot read
  its memory to check what a whole-name delete removed, the delete still happens, the cut-off is set and the reply says it is not
  fully forgotten. The words left out
  are kept only as hashes keyed with a secret made on the first forget (`/srv/ai/secrets/recall-left-out.key`,
  readable by Arty only), so the file cannot be read back with a word list. While earlier forgets' words exist, Arty
  never makes a new key: if the key is missing or replaced, it stops checking those words (their source messages and
  the cut-off still apply), keeps them for when the key is back, logs it once and says so on the next forget, which
  also starts a new cut-off. If a forget can't fully update the left-out list, the chat reply, the memory pages in
  starfire and the apps, and an update (when Arty's memory tool deleted the fact after the reply, or the turn failed
  after it) say so
  instead of "Done". If the left-out file can't be read, Arty leaves all past chats out of those places until it is
  fixed. The conversations list still shows everything. The nightly tidy-up's archive (below) keeps only facts it
  moved there itself.
- **Skills learned from experience**: when a job that took two or more different tools goes well, Arty asks once, in one
  sentence, whether to keep how it did it. Only a plain yes in that chat, within a day, saves it; after a no, or no
  answer, it doesn't ask about that kind of job again. It never asks in private chats, tests, groups, background jobs,
  answers queued for later, or after a job that failed, was stopped or had to stop for your OK. A skill is the list of steps
  with everything you typed and everything Arty read left out as blanks, plus a check for each step (the note is really
  there, the file exists, the search gave links). Jobs with a step code can't check (commands, clicking, sending,
  deleting) are not offered. Next time you ask for the same kind of thing, Arty gets the steps as a suggestion; each
  step asks for your OK exactly as it would without the skill. If a step can't run any more, Arty sets the skill aside, says so and
  does the job the normal way. If a tool is only away for now, the skill rests until the tool is back. Say "what skills do you know", "show the ... skill", "rename the ... skill to ...",
  "forget the ... skill", "try the ... skill again", or "stop offering to save skills".
- **Searching past chats**: "search our chats for roses" or "when did we talk about roses" lists up to five matches,
  newest first, each with its date, how that chat began and a short piece. It looks through the newest 20,000 exchanges and
  says so when there are older ones. Private chats are never kept, so they are never found;
  things you asked Arty to forget, words passed on from other people, what you said in a group or shared
  chat, tests and replies from online models are left out.
- **Other accounts**: Arty only answers its owner. starfire offers Arty models to its admin accounts only, and the
  brain refuses any request starfire marks as from another of its accounts.
- **Sharing a result**: **Share** on a finished background task (iPhone app) or an answered answer-later item
  (iPhone app, Android and Arty Desktop's Later list) makes a read-only link to a copy of that one result, with
  no chat, memory or other files. Pick how long it lasts (a week unless you choose, at most 30 days); the link shows
  once with its end date, so copy it then, and **Revoke** stops it at once. In the iPhone app, files the result
  links to are only included when you tick them. Live links are listed under **Shared links**, each with **Revoke**.
  Unless share links are set up for the internet ([cloudflare.md](cloudflare.md), "Share links"), a link only opens
  on your home network. Under a new link the app says "Works anywhere" or "Only opens on your home network". Likely
  secrets, passwords, email addresses and home network addresses are masked, but check before sharing.
- **Where things live**: memory in `/srv/ai/memory/memory.json`, past chats in `/srv/ai/memory/conversations/`,
  tasks and schedules in `/srv/ai/brain/state/arty.db`, what is left out of recall in
  `/srv/ai/brain/state/left-out-of-recall.json` with its key in `/srv/ai/secrets/recall-left-out.key` (back them up
  together).

## Your own rules for the model

Off by default. With `request_router` in `brain.json` on, each message in a chat with Arty Auto or plain `Arty` goes to a
model by rules you write in plain words:

```json
"request_router": {
  "enabled": true,
  "rules": ["coding goes to the big model", "quick questions use the small model", "hard questions go online",
            "never send anything about chess online"],
  "small_model": "", "big_model": "qwen3.8-27b-q2:latest", "router_model": ""
}
```

- **The models**: `small_model` is the main model unless you name another. `big_model` is only there if you name one, and
  like any model Arty runs on it has to be in `arty_models`. Online means the `auto_model` of your
  [online models](online-models.md). A remote model is never taken as small or big. With `one_model` on, as shipped, the
  main model is the only one at home, so `small_model`, `big_model` and `router_model` are ignored.
- **Who sorts**: the model that is already loaded, in a short second pass before the answer (15 seconds at most, times
  `side_job_seconds_scale`). A model of 4B or less doesn't sort: plain matching of the words in your rules does. Name a
  separate `router_model` only where there is room: it is used if it fits in `vram_budget_mb` together with the other
  models, and otherwise ignored. With only one model to choose from, nothing is asked.
- **Writing rules for plain matching**: one rule a line, with what it is about and where it goes ("the big model", "the
  small model", "online", "at home"). The words of the subject have to be in the message; coding, hard, quick, health
  and money are known as kinds. The first rule that fits wins. A message no rule fits stays on the main model.
- **Private things stay at home**, whatever the rules or the router say: a message only goes online if it also passes
  every check under [Letting Arty Choose](online-models.md#letting-arty-choose). So anything about health, money, people
  or your own things stays, and so do many harmless questions.

### Which rules send something online

Only a rule written in exactly one of these ways does. Capitals, spaces, quotes and `. , : ; !` don't matter. `chess`
stands for one word of your own, so write one rule for each topic:

- "chess can go online", "chess questions can go online", "chess questions go online"
- "questions about chess can go online", "questions about chess go online"
- "send chess online", "send chess questions online", "send questions about chess online"
- "everything can go online", "everything goes online", "send everything online"

**Every other rule is a "never online" rule**, also one with a spelling mistake, one that only names the small or big model,
and one Arty doesn't understand. It is about one topic only if the whole rule is written in one of these ways, where `chess`
stands for one to three words of your own ("gas boilers", "chess or poker"):

- "never send chess online", "don't send chess online", "never send anything about chess online"
- "chess never goes online", "chess stays home", "chess stays local"
- "keep chess at home", "keep chess local"
- "chess questions stay home", "chess questions never go online"
- "chess goes to the big model", "chess questions use the small model": also means chess never goes online by itself

Capitals, quotes, a full stop at the end and "please" don't matter. Any one of the topic's words keeps a message at home.

**A rule in any other words means nothing goes online automatically**, even if it names a topic: "never consult an online
model", "keep my diary at home", "boilers can't go online", "everything goes online except chess". So does one of the ways
above:

- with a word that is no real topic, or is spelled nearly like one: data, chats, information, everything, important, my. That
  can catch a real topic too, such as "history" or "mother" (nearly "other").
- with a word that ends in -ing right after "keep". Write "never send cooking online" instead of "keep cooking at home".

Arty then says so where the rule keeps a reply at home, and in the brain's log when it reads your rules: "I read that as:
nothing goes online automatically. To keep only one topic home, say: keep \<topic> at home."

- A "never online" rule wins over a rule that sends something online. It looks at every message you sent in the chat.
- It also finds the word in a file name or in data: "chess2024.pdf", "my_chess.pdf", "my%20chess.pdf", "ChessClub.pdf" and
  JSON inside JSON. A digit, an underscore and a capital after a small letter end a word, and look-alike letters and
  invisible characters don't hide one. Nor do colour codes, whether they start with a real escape character, a written one (such
  as \x1b, \33, \e, ^[ or &#27;) or none at all ("[31mchess[0m"), nor a trade mark sign or Chinese letters around it. It isn't
  found when small letters are stuck to it with nothing in between, as in "mychess", or in a pair of brackets that reads like a
  name: "[mchess]". A longer ordinary word doesn't count: "art" isn't found in "party". A single line of
  more than 100,000 characters, or one escaped more than 5 times over, counts as being about the topic.
- Arty can't see that a misspelt topic means another word: "never send boliers online" doesn't cover boilers. It reads
  rules in English only.

"Never online" rules are your rules, not the router's: they also hold while the router is off (`enabled` is `false`), for
every choice made for you: the router, Arty Auto, a takeover, agent mode, a main, coding or picture model that is itself
remote, background jobs and a job handed to another model. If no home model is left to answer, Arty says that a rule keeps it at
home. An online model you pick yourself still answers. The reply then says, once in a chat, that one of your rules keeps
this topic at home and that you picked an online model.

### When the router can't decide

- **When the router fails**, is too slow or answers badly, Arty picks the model as it does without it. Your "never
  online" rules still hold then.
- **For one message**: start or end it with "use the big model for this" (or small, or online). That also works in a chat
  with a picked model. Going online still has to pass the checks.
- The steps of a reply show the model and the reason. Coding agents, background jobs, messages
  with a picture, recording or file, and quick replies that need no model (a sum, a reminder, the weather) are not sorted.
  When an app runs its own tools, the later steps stay on the model chosen for the message.

## Taking over Arty's own PC

In the [full setup](setup.md#6-artys-pc) Arty has a computer of its own. You can watch its screen and use its mouse and keyboard from your
iPhone, your Android phone or Arty Desktop, for a step you'd rather do yourself: signing in to a website, solving a "are you human" check, or closing something
Arty got stuck on.

**Before the first time:** it is off until you add this to Arty's settings file on the server, `/srv/ai/brain/brain.json`
(`/srv/ai/brain/live-settings/brain.json` if the brain has [its own account](setup.md#its-own-account)):

```json
"pc_takeover": {"enabled": true}
```

The iPhone needs Arty's own key, or remote control switched on for it. The Android app has the same page under
**More > Arty's PC**, and Arty Desktop has it in the menu of its icon near the clock. It has not been tried on a real PC yet.

**How:**

1. Open **More > Arty's PC** and tap **Watch**. You see the screen as it is now. Watching changes nothing.
2. Tap **Take over**, then **Tap again to take over**. If Arty is in the middle of a step there, it finishes that first. After a
   minute the step is ended instead.
3. Touch the picture to use the mouse. Switch on **Tap is a right click** for the other mouse button. Write in the text box below to
   type.
4. Tap **Hand back** when you are done.

**What it means:**

- While you have the PC, Arty does nothing there. It can still chat with you and work elsewhere, and its tasks on that PC wait.
- Closing the page or losing the connection doesn't give the PC back. Arty waits until you open the page again and tap
  **Hand back**.
- After that Arty looks at the screen afresh, and asks again for anything you had said yes to before.
- What you type isn't kept or shown to Arty. What you leave on the screen is there for it to see, so close anything private
  first. A website you signed in to stays signed in, and Arty can use it.

## Waking your PC

Arty can switch on your own PC when it is off or asleep. Say "turn on my PC". Arty asks first, every time, and then sends the
PC a signal over your home network. It can't see whether the PC really came on, so give it a minute or so and look.

Arty only offers this once you have told it which PC to wake: [how to set it up](setup.md#waking-your-pc). It works in a
chat, not in a job Arty does by itself later.

## Safety

- The Proxmox token reads status everywhere and can only snapshot Arty's PC. Background tasks snapshot the PC before
  using it (the newest 3 are kept; roll back in Proxmox > the VM > Snapshots).
- Pages with logins, CAPTCHAs or bot checks are reported as blocked and Arty asks you instead of getting around them.
- Secrets live in `/srv/ai/secrets` (readable only by root and the brain) and are never printed by the scripts.
