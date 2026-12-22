[Arty](../README.md) / [Docs](README.md)

# Features

- **Local models** - runs on ArtyEngine on your own GPU; switch models with one command or by asking.
- **Real actions, checked in code** - email, calendar, reminders, deadlines, dates, sums, units, currency and server
  status are handled by code before the model sees them, so the model can't make results up.
- **Word problems worked out exactly** - with the code runner on, a money, measurement or date question ("how much
  do I save buying 36 in packs?", "what is the last Friday of October 2026?") is worked out by a small program first
  and the model answers from its printed result. Riddles and logic puzzles are left to the model, which thinks them
  through first, as it does for quizzes and multiple-choice questions (`think_for` in brain.json).
- **Reads what you give it** - PDFs (scanned pages through the vision model), Word and OpenDocument files,
  spreadsheets with every number worked out in code, photos and screenshots, and a webcam or phone camera photo only
  when you ask. See [reading files](reading-files-and-the-camera.md).
- **Honesty check** - a reply that claims it did something when no tool ran (or every tool failed) is replaced with
  what really happened.
- **Test mode** - try Arty on the live server without leaving a mess: a chat marked as a test saves its reminders,
  notes, lists, memory and files apart from yours, sends nothing outside, says what it would have sent, and is cleared
  with one sentence or by itself after a day ([API](API.md#test-mode)).
- **Unknowable-question gate** - lottery numbers, coin flips, matches still to come, tomorrow's prices or what
  someone privately thinks get a labelled guess, never a definite call, and no bet, buy or other step is taken on
  them, whatever a tip on screen says. Short follow-ups such as "yes, do it" stay held. It reads English
  questions only.
- **Fact check** - a question that hangs on a name, number, date, price or place is looked up on the web before the
  answer, however sure the model sounds, and what the reply then says is compared with what was found. A claim the
  source contradicts is corrected with the source's own words, and one no source backs is marked as not checked.
  Chat, opinions, writing, code, sums and your own things skip it, and nothing private is sent out as a search.
- **Briefings** - a morning and evening summary built from your real servers, weather, calendar, reminders,
  deadlines and email, with empty sections left out. Ask for one at a time you pick, with unread counts and news
  headlines ([background jobs](background-jobs.md)).
- **Watchers and inbox tidy** - "tell me when this page changes, this price drops or this server goes down", and
  inbox label and archive suggestions that wait for your Allow ([background jobs](background-jobs.md)).
- **Its own PC** - a Debian + XFCE virtual machine with a visible browser, a shared terminal you can watch, a
  searchable `~/library` of documents, and a desktop look it picks itself.
- **Approvals** - anything that sends, buys, deletes or touches the homelab, or installs software on Arty's PC, waits
  for your Approve / Deny.
- **Answered everywhere** - an Allow card goes to the apps, Telegram and Discord at once; answer it on one and it
  closes on all of them, showing who answered ("Allowed by Telegram"). Only the first answer counts.
- **Interrupting withdraws the question** - stop a turn, talk over Arty or send something other than a yes, and the
  Allow card it raised is withdrawn: nothing runs, and a late yes is told the request was withdrawn.
- **Checked coding answers** - code questions read the matching section of the local docs library (or the web) first,
  the code comes back in the reply, and with the optional code runner it is run in a sandbox and fixed before you see it.
  For C, Arty also writes small checks from the examples in your question, runs them against the code (with the memory
  checker on), and fixes the code when it crashes or a result the question states comes out wrong. Other languages can
  be listed in `example_checks` in brain.json; they are off by default because the checks slowed answers without
  making more of them right.
- **Feelings and gestures for a character** - a page that shows a talking character, such as ArtyBox, can ask for
  them: the reply then says when to smile, look worried, nod or wave, and can ask to change into another outfit, which
  the page always checks with you first. The words you read, hear and find in your history stay clean, and other apps
  notice nothing. See `reply_tags` in the [API](API.md).
- **Safe browsing** - logins, CAPTCHAs and bot checks are reported back to you, never got around.
- **Everywhere** - desktop app, Android, iPhone and Quest (beta: your own virtual reality AI), voice, Telegram and Discord, all sharing one memory.
- **Group memory** - off by default in Telegram and Discord groups. Switched on with `/groupmemory`, Arty keeps for
  each person there, in that group only, what to call them, how they like replies, and everyday likes, dislikes and games
  from its own list of words. A job, a town, studies, pets or a hobby is kept only when the person says "remember that
  I ...", and private things are refused. It never mixes in your memory or anyone else's, lets each person see it, have it
  forgotten or opt out, and stops when you leave the group ([the exact rule](API.md#memory-and-history)).
- **Works with [starfire.ai](https://github.com/drew-codes-things/starfire.ai)** - add Arty to starfire as an
  OpenAI-compatible provider and chat with it in the browser, next to the plain models on your engine.
  starfire.ai is getting its own update too: a cleaner look with every control styled in both themes, and
  the layout and features of the big chat apps (chat history in a sidebar, a Stop button, copy, edit and
  regenerate on messages, code blocks with a Copy button, renaming and searching chats, tabbed settings and
  keyboard shortcuts).
