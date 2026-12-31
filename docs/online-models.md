[Arty](../README.md) · [Documentation](README.md)

# Online Models

Arty can also answer with a model that runs on an online service, if you add one by its address, key and model name.
Nothing goes online until you do. A model you already reach through starfire keeps working as before.

**Where to find it:**

- **Adding, testing or removing one:** in the [iPhone app](../apps/ios-native/README.md) and the Android app, **More > Arty's settings >
  Connections**; in Arty Desktop, **Arty's settings... > Connections**, from the tray menu.
- **Using one:** pick it in the list of models of a chat.
- **[Trusting](#trusting-a-model) one:** in the same three apps, **Trusted online models** under Arty's settings, or by the [API](API.md#online-models).

## Adding One

In the iPhone app, the Android app or Arty Desktop: **Arty's settings > Connections**, once [changing settings in the apps](settings-in-apps.md) is on.
Or use the [API](API.md#online-models) with Arty's own key:

```sh
curl -X PUT "http://<AI_ADDRESS>:8081/v1/online-models/example" \
  -H "Authorization: Bearer $ARTY_API_KEY" -H "Content-Type: application/json" -d @provider.json
```

```json
{"name": "Example", "address": "https://api.example.com/v1", "style": "chat", "key": "<your key>",
 "models": [{"model": "big-model", "label": "Example Big", "input_price": 2.0, "output_price": 8.0}],
 "monthly_cap": 10}
```

Later changes that carry a risk ask first, the same way as [in the apps](settings-in-apps.md#how-a-change-is-saved):
another address, key or extra header, more possible costs, removing a connection, and letting Arty choose the model by
itself. Nothing is changed until you send the request again with the sentences you agree to and Arty's own key.

`style` is `chat` for the common chat-completions format and `messages` for the format with a separate system field and
content blocks. The service's own documentation says which it speaks. If it asks for an extra header, such as a
version, put it in `headers`; without it the service refuses every request.

The model then shows in the model list with the other remote models, to be picked per chat.

The key is stored in `/srv/ai/secrets/online-models.json` (`ONLINE_MODELS_FILE` to move it), readable only by the brain's
user. It is never shown again, is masked in the logs, and is only sent to the address you gave: a redirect is refused.

## What an Online Model May See and Do

This is for every model you have not [trusted](#trusting-a-model). Every request to an online or other [remote model](API.md) passes one filter, however it came about: a model you picked,
Arty Auto, taking over, a corrected message, a retry or a job. Only this may leave:

- The words you typed in the chat, in every message of it. See below for what counts as typed.
- Replies that same model wrote earlier in the chat, unless a private tool or a link to a file of yours had a part in
  one.
- A reply of the home model, only if its turn used nothing private: no memories, earlier conversations, files, app notes
  or private tools. If you have saved memories, that is hardly ever the case.
- What this turn's own steps found with the tools a remote model may use: web search and reading, sums, dates and times,
  units and currencies. The weather is not one of them, as its forecast names your town. That includes the search Arty
  does first for a question about public facts. If a private lookup or a file conversion ran before the answer, none of
  the results found before it go.
- Arty's name, its own instructions, the few of those tools that fit the question (at most 4, none for small talk) and the
  date and time. The persona stays home, as it can hold facts about you.

Anything else stays home, also when Arty can't tell where it came from: memories, tool results from earlier turns, what
a corrected message had already set off, attached files and pictures, screen and app notes, an app's own instructions,
and words passed on from somebody else.

**What counts as typed.** Apps put other things in your messages too: the output of a command you ran, a summary of an
older chat, hook text, files you mentioned, selected text. An app can mark those with
[`not_typed`](API.md#chat-openai-compatible), and Arty knows the wordings its own apps use today, so an older app is
safe too. A message without a mark that looks put together by a program stays home whole: one with a heading or label
above other text ("Output:", "Summary:"), tags, code fences, tabs, lists, quoted text, more than 12 lines or more than
2,000 characters. So a long text or a block of code you paste stays home as well, unless the app marks it as typed. A
short text in plain words can't be told from typing: a custom command in the coding app that is written as plain
sentences goes as typed, also when it runs over several lines (up to 12).

When something of yours is left out (messages, replies, files, results), the reply ends with one line saying that model
didn't see all of the chat. An app's own instructions and notes are left out without that line. A file, picture,
recording or video sent with the message is named by its kind: "Big model wasn't sent the picture, as private things
stay at home." The model is told that something was left out, and which kind of attachment was kept back, but not its
name or what is in it. A message with nothing typed in it is answered by the home model. If the model is reached through
another server there is no fallback, so it only hears that something was left out.

What you type yourself is sent as it is, private or not, to a model you picked. An online model can't write to memory or
use any other tool: if it tries, nothing is done, and the reply ends with a line saying what it wanted and which own model
can do it. A page or search result that tells it to do something doesn't change that. A service that refuses a request with
tools (400 or 422) is asked again without them, and gets none for the next hour. If you asked for a web search, Arty does it
first and sends the results along. The safety, privacy and honesty checks run on the home model.

## Trusting a Model

You can let one online model work with the same tools, memory, computer and approval cards as the home model. This is off
until you switch it on, one model at a time. Only Arty's own key can: a device key, a guest, a message in a chat and the
model itself can't.

In the iPhone app, the Android app or Arty Desktop: **Arty's settings > Trusted online models**. Tap the switch, read who
gets what, and type Arty's own key again. Tap it once more to take the trust back. Or use the API:

```sh
curl -X PUT "http://<AI_ADDRESS>:8081/v1/online-models/example/trust" \
  -H "Authorization: Bearer $ARTY_API_KEY" -H "Content-Type: application/json" -d '{"model": "big-model", "trusted": true}'
```

The first answer is a `409` with a note that names who gets your data, and a code in `error.agree`. Read the note, then send
the same request again with `"agreed": "<that code>"` and Arty's own key typed again as `"owner_key"`. `"trusted": false` switches it off at once, also half way through a reply.

**What a trusted model can see.** Everything the home model would be shown for that reply goes to the provider, who may keep it:

- the whole chat, with earlier replies, tool results and the text Arty made of files, pictures and recordings
- the persona with what it says about you, your writing style, saved memories, recent conversations and check-in notes
- screen and app notes, and an app's own instructions
- whatever its tools bring back: mail, calendar, lists, files, documents, pages in your browser, command output, server status
- the names and descriptions of the tools

The keys in Arty's settings aren't sent. A picture or recording goes as text, never as the file itself.

**What stays the same:**

- **You are told.** A reply it was asked for ends with a line saying that this chat, and what was remembered or looked up for
  it, was sent to that provider. So does a safety reply, and the message you get when neither that model nor the home model
  could answer, and a reply you stop after it was sent. When Arty asks for your OK, the line comes before the question. A
  reply that is JSON, or was asked for as JSON, stays as it is: the line is then in the steps of the reply and in
  `online_notes` of the `arty` report, and the Telegram and Discord bots show it under the reply. A list with only texts in
  it counts as words unless JSON was asked for. The report also says it as `online_trust`, also for a step that only calls
  an app's tools.
- **The checks run at home.** The home model judges honesty, privacy and safety, never the trusted one.
- **It asks first.** An action that needs your OK with the home model needs it here, with the same card, also when the model
  is on the `unrestricted_models` list. A result or a "yes" that the provider makes up counts for nothing.
- **Your marks hold.** When one of your ["never online" rules](using-arty.md#which-rules-send-something-online) is about a
  message in the chat, or keeps everything home, the model has only the usual few rights in that turn. Otherwise each line
  about that topic is left out of everything else that goes: the persona, your writing style, an app's own instructions,
  memories, notes, earlier replies, results, files and the names of files and pictures. A tool of an app that is about the
  topic isn't offered. Arty's own fixed instructions and tools go whole, and so do the model's own words from this turn. The
  rules go by words, so a line that says it in other words still goes. The word is also found
  [when it sticks to others](using-arty.md#which-rules-send-something-online), as in `ChessClub.pdf`, but not in `mychess`.
  Each text part of a message is looked at on its own, so a word cut over two parts isn't found, and a service that joins
  the parts gets the whole word.
- **Very deep data is left out.** What an earlier tool call was asked, and an app's tool, stay home when they are nested more
  than 50 levels deep, also when you have no "never online" rule. The model then sees the call without what it was asked.

**When it has only the usual few rights:** private chats, chats with others in them, a message that passes on somebody
else's words, groups, the room, test mode, a question answered later, and whenever you didn't pick the model by hand (Arty
Auto, the request router, taking over).

**When the home model isn't there** to check it, a trusted model loses the extra rights for that turn and the reply says so.
Arty looks before each step and again before a tool runs. What was sent earlier in the turn can't be taken back.

**What ends the trust.** Another address, key, header, style or model name, or removing the provider. Putting the old value
back doesn't bring it back, and neither does putting back an older `online-models.json`: the brain keeps its own mark of each
trust you gave, apart from that file, and asks again when the two don't match. A trust given before the brain kept that mark
has to be given once more. It also ends when the service says that another model answered: the extra tools that reply asks
for don't run, and Arty says the trust is gone. A date after the name (`big-model-2026-05-01`) is the same model until the
date changes. Arty only knows what the service reports: one that names no model, or a wrong one, isn't noticed.

The brain's log says which model asked for which tool, also when the tool was refused.

## Letting Arty Choose

Neither of these is used when the chat has a file, picture, screen or app note in it (the phone's battery note is fine),
when the app sends its own instructions or tools with the message, for a corrected message, or for coding agents,
background jobs and the room. The desktop app, voice and phone calls always send instructions, so they stay on the home
model.

Both also stay home when in doubt. A chat only goes if Arty recognises every message you typed in it as a general
question in ordinary English: short, opening like a question or request, made only of words on a list of about 1,500
everyday and general knowledge words, and naming a subject from the shorter list of about 280 of them, such as chess,
Python or volcano (`brain/online_words.py`). A short follow-up like "Now compare the costs" may do without a subject
once another message has one. One unknown or misspelt word, another language, a first name (also one that is a word,
such as "will" or "rose"), "you" (except in "can you explain" and the like), "I" or "we", words about a situation
somebody is in ("alone", "safe", "home", "what to do"), a long number, an amount of money, or anything about health,
money, work, family, the law or beliefs keeps it home. This turns away many harmless questions: of 60 ordinary general
questions tried, 35 may go. A private question that names a subject and uses none of those words can still pass, so
leave both off if that matters to you.

- `auto_model`: **Arty Auto** sends hard questions (comparing, planning, puzzles, bigger code jobs) to this model. The
  home model is also asked whether the question is about a real person, and the question only goes if it clearly says
  no. If it doesn't, any chat with that question in it stays home from then on, for taking over too. It also stays home
  when an earlier reply in the chat may not leave, and in a private chat, which only uses an online model you pick
  yourself (it never takes over there either).
- `takeover_model`: when the home model isn't answering, this model may answer instead. Off unless you set it. The home
  model can't be asked then, so only the rules above and what it said earlier decide. Earlier replies that may not leave
  are left out. It never takes over once a tool has run in that turn or text has been shown.

The [request router](using-arty.md#your-own-rules-for-the-model), if you turn it on, can also send a message to
`auto_model`, for plain `Arty` as well as Arty Auto. The message then doesn't have to be a hard question, but every other
check above still has to pass, whatever your rules or the router say. Your
["never online" rules](using-arty.md#which-rules-send-something-online) hold for both settings here too, also while the
router is off.

## When the Online Model Can't Answer

If it is down, slow, rate limited, refuses the key or would go over its limit, the home model finishes the reply and the
last line says so. A reply that stops half way is carried on from where it stopped. The rest of that turn stays home. A
reply that had ended before its connection hung or broke counts as finished.

## The Monthly Limit

Set `monthly_cap` and both prices. Before each call Arty sets aside the most it could cost: every byte sent counted as a
token, plus the longest reply allowed. If that would pass the limit, the call isn't made. Afterwards the amount is
corrected to the tokens the service reports, or to Arty's own count (one token for every four bytes) if that is higher. A
reported number that can't be true is ignored and the whole estimate stays counted. This means calls can stop a little
before the limit is reached.

- With a limit but a missing price, the model is never called online, and the reply says why.
- A call the service refuses costs nothing. One that breaks off, times out at the service, or reports no usage keeps the
  whole estimate, as it may still be billed.
- The month is the calendar month in Arty's `time_zone`. The total is kept in Arty's database, so a restart doesn't clear
  it, and removing a provider and adding it again under the same id doesn't either.
- The limit covers only what Arty spends. The service's bill is the real figure, so set a limit there too.
