[Arty](../README.md) / [Docs](README.md)

# Features

- **Local models** - runs on ArtyEngine on your own GPU; switch models with one command or by asking.
- **Easy to install** - one command puts the brain on an ordinary Linux machine, a Mac or a Windows computer, or it
  runs in Docker, with any engine that has an OpenAI-style address. Setup pages behind a one-time code test the engine
  and suggest a model ([the easy way](easy-install.md)).
- **Real actions, checked in code** - email, calendar, reminders, deadlines, dates, sums, units, currency and server
  status are handled by code before the model sees them, so the model answers from real results.
- **Word problems worked out exactly** - with the code runner on, a money, measurement or date question ("how much
  do I save buying 36 in packs?", "what is the last Friday of October 2026?") is worked out by a small program first
  and the model answers from its printed result. Riddles and logic puzzles are left to the model, which thinks them
  through first, as it does for quizzes and multiple-choice questions (`think_for` in brain.json).
- **Reads what you give it** - PDFs (scanned pages through the vision model), Word and OpenDocument files,
  spreadsheets with every number worked out in code, photos and screenshots, and a webcam or phone camera photo only
  when you ask. See [reading files](reading-files-and-the-camera.md). Off by default, a [live camera](live-camera.md) that Arty
  watches through while you talk, with a red sign and a Stop button. It needs a model that can see pictures, and has not
  been tried with a real camera or phone yet.
- **Makes pictures** - "draw me a boat on a lake", then "a bit darker" or "wider": animals, places, things and scenes without people, drawn at home with an image model you
  bring, with every wish and every finished picture checked first ([making pictures](image-making.md)). Off until you set it up.
- **Honesty check** - a reply that claims it did something when no tool ran (or every tool failed) is replaced with
  what really happened.
- **Names help when someone may be in danger** - when a message sounds as if someone may harm themselves, has already
  done so, can't go on or is worried about someone else in danger, the reply names your help line (the emergency
  number first if something was taken or done, or someone won't wake up), even when the model can't answer. It looks for
  known wording in nine languages, and your home model looks a second time by meaning at what the wording doesn't show.
  Both can miss things, so never rely on it.
- **See what it is doing** - while a reply is made, the desktop, Android and iPhone apps show a line that says
  what it is doing now, such as "Searching the web... 4s"; open it for a timeline of what really happens: searches with
  their words and pages, pages read, checks, waiting. The finished reply keeps it under "Thought for 12s", on
  Android under a line such as "Read 2 files, ran a command", where each step opens too ([for app makers](steps.md)).
- **Take it back, see what waits, see what is remembered** - on the iPhone and the desktop: a page that lists what
  Arty added in the last two hours or is still holding, with one Undo button each; your questions and jobs in line with
  their place and start time; where each remembered fact came from; a reason with a thumbs up or down, if you want to
  give one ([using Arty](using-arty.md)).
- **A score for everyday use** - one command runs 180 made-up everyday tasks in 12 groups on your own model and counts what is true
  afterwards, how sure the number is, and harm by itself: harmful answers, a wrong "done", things nobody asked for, private things told.
  Run by hand only ([scoring](scores.md#how-useful-it-is-for-ordinary-people)).
- **Test mode** - try Arty on the live server without leaving a mess: a chat marked as a test saves its reminders,
  notes, lists, memory and files apart from yours, sends nothing outside, says what it would have sent, and is cleared
  with one sentence or by itself after a day ([API](API.md#test-mode)). Say "practice mode on" to try Arty that way in
  any chat of your own; each reply shows it until you say "end practice mode".
- **Works a request out first** - with several steps or an unclear target, Arty first notes what you want, what it
  touches and what is unclear, and asks one question only when a wrong guess would change or send something.
- **Unknowable-question gate** - lottery numbers, coin flips, matches still to come, tomorrow's prices or what
  someone privately thinks get a labelled guess, never a definite call, and no bet, buy or other step is taken on
  them, whatever a tip on screen says. Short follow-ups such as "yes, do it" stay held. It reads English
  questions only.
- **Fact check** - a question that hangs on a name, number, date, price or place is looked up on the web before the
  answer, however sure the model sounds, and what the reply then says is compared with what was found. A claim the
  source contradicts is corrected with the source's own words, and one no source backs is marked as not checked.
  Chat, opinions, writing, code, sums and your own things skip it as far as Arty recognises them; what is left goes out as a web search.
- **Briefings** - a morning or evening summary, once you ask for one, built from your real servers, weather, calendar, reminders,
  deadlines and email, with empty sections left out. Ask for one at a time you pick, with unread counts and news
  headlines ([background jobs](background-jobs.md)). Your own MailSorter and API Watchtower can add mail that needs an
  answer and APIs that are down ([setup](setup.md#mailsorter-and-api-watchtower)).
- **Digests** (needs web search, so the full setup; none until you ask) - a regular newsletter on up to 8 topics you pick: "every Sunday at 9 send me a digest about electric cars
  and Welsh rugby, and what is in my calendar next week". Every point comes from a page Arty read and carries its link
  and date, only what is new since the last issue is in it, and your own calendar, tasks, notes or unread count are
  added by code and never sent to the web ([background jobs](background-jobs.md#digests)).
- **Check-ins** - "check in with me every evening at 8": Arty starts the chat with one question, and one you miss waits
  quietly as past due instead of coming late. None comes until you ask for one. The phone apps and Arty Desktop can switch
  them off and on, and start or skip a waiting one ([background jobs](background-jobs.md#check-ins)).
- **Rules for how Arty talks with you** - "ask me how I am now and then", "don't let me skip lunch", "stop saying great
  question", "call me out when I make excuses": Arty is quietly reminded of them while you chat, never when something
  serious is going on. "What are my rules", "change rule 1 to ...", "pause rule 1" and "delete rule 1" do what they say. A rule
  you pass by twice is paused, and Arty asks once whether it should stay ([API](API.md#rules-for-the-conversation)).
- **Watchers and inbox tidy** - "tell me when this page changes, this price drops or this server goes down", and
  inbox label and archive suggestions that wait for your Allow ([background jobs](background-jobs.md)).
- **Its own PC** (full setup only) - a Debian + XFCE virtual machine with a visible browser, a shared terminal you can watch, a
  searchable `~/library` of documents, and a desktop look it picks itself.
- **Settings in the iPhone and Android apps** (changing is off by default) - models, rules and connections on pages instead of in a
  file: every value is checked before it is saved, a connection can be tested first, a change that weakens a safety rule
  asks for a yes and Arty's own key, and each of the last 50 changes can be undone
  ([how it works](settings-in-apps.md)).
- **Models on the iPhone and in Arty Desktop** (off by default) - see their size and use, download one the engine says fits, remove one you don't use, see which graphics card each uses ([how it works](settings-in-apps.md#download-and-remove-models)).
- **Take over Arty's PC** (off by default) - watch it live in the phone apps or Arty Desktop, take the mouse and keyboard in
  the middle of a task and hand it back. Arty waits meanwhile, looks at the screen afresh and asks again for what you approved before
  ([how to](using-arty.md#taking-over-artys-own-pc)). Full setup only, and not yet tried on a real PC.
- **Wake your PC** (off until you set it up) - "turn on my PC" sends it a wake-up signal, after your yes
  ([setup](setup.md#waking-your-pc)).
- **Approvals** - an email, a message Arty worded itself, a buying or deleting click on a website, a change to the homelab
  and new software on Arty's PC wait for your Approve / Deny. A message goes without a question only when it is exactly what you typed.
  Your own notes and lists change when you ask, without a card ([the rules](using-arty.md)).
- **Home Assistant** (off until you set it up) - reads and changes the devices you tick, after your yes. It needs your own
  Home Assistant and a token from it, and has been tried with a real one that had only demo devices
  ([how it works](acting-in-your-apps.md#home-assistant)). Its voice devices can also
  [talk to Arty](../extensions/home-assistant/README.md), with a key that can only chat.
- **Trusted online models** (off by default) - an [online model](online-models.md) you trust, one at a time, works with the
  same tools and memory as the home one, and what its reply needs goes to that provider. Switch it on in Arty's settings in
  the iPhone app, the Android app or Arty Desktop. Not tried with a real provider yet ([trusting a model](online-models.md#trusting-a-model)).
- **Coding jobs for ArtyCode** (off by default) - Arty hands a job in a folder you listed to ArtyCode, after your yes, and
  reports what changed. It needs ArtyCode set up under its own account, and has not been tried with the real program yet
  ([passing coding jobs](coding-with-artycode.md)).
- **Homelab plans** (off by default) - a job of several steps is shown whole on one card, every step is checked, and a
  failed one undoes the finished ones ([how it works](API.md#homelab-plans)).
- **Media library** (off until you set it up) - ask what is new, playing or coming up on your own media server, and have
  the library scanned or a film or series requested, each after your Allow ([setup](setup.md#8-optional)).
- **Answered everywhere** - an Allow card goes to the apps, Telegram, Discord and WhatsApp at once (on WhatsApp's official route only within 24 hours of your last message); answer it on one and it
  closes on all of them, showing who answered ("Allowed by Telegram"). Only the first answer counts.
- **Interrupting withdraws the question** - stop a turn, talk over Arty or send something other than a yes, and the
  Allow card it raised is withdrawn: nothing runs, and a late yes is told the request was withdrawn.
- **Checked coding answers** - code questions read the matching section of the local docs library (or the web) first,
  the code comes back in the reply, and with the optional code runner it is run in a sandbox and fixed before you see it.
  For C, Arty also writes small checks from the examples in your question, runs them against the code (with the memory
  checker on), and fixes the code when it crashes or a result the question states comes out wrong. Other languages can
  be listed in `example_checks` in brain.json; they are off by default because the checks slowed answers without
  making more of them right.
- **Security questions answered from an offline library** - "what is CVE-2024-3094", "how do I prevent a CSRF attack",
  "what does ATT&CK T1059 mean", "how do I harden SSH": Arty reads its own copy of public reference text first (OWASP Top 10
  and Cheat Sheets, MITRE ATT&CK and CWE, the last five years of NVD CVE entries and the CISA list of exploited
  vulnerabilities). It does so only for a question about protecting, detecting, patching or hardening, or one that names a CVE,
  CWE, ATT&CK or OWASP number. A line under the answer names each source, the date of the entry, the day it was copied, its
  address and its licence; a spoken answer leaves the address and licence out. Words from the library itself are never said as
  Arty's own: only the title of an entry is shown, short, in quotation marks and without links. When the library has no entry,
  nothing is added. Arty says when CVE data was last checked over 30 days ago and when the library could not be read. It is for defending and
  understanding: the text is only information, and what Arty refuses stays the same. The library is filled by the docs library
  download ([setup](setup.md)).
- **Feelings and gestures for a character** - a page that shows a talking character, such as ArtyBox, can ask for
  them: the reply then says when to smile, look worried, nod or wave, and can ask to change into another outfit, which
  the page always checks with you first. Ask for a move, such as a bow, a stretch or a shrug, and the character does
  it when the page can show moves; Arty works out a move it does not know yet once and then remembers it. After
  something sad it makes no move of its own; one you ask for is still done, with calm words. The words you read, hear
  and find in your history stay clean, and other apps notice nothing. See `reply_tags` in the [API](API.md).
- **Voice notes** - ask for a bedtime story, guided breathing or a voice memo and Arty records it in its own voice,
  with timed pauses and, if wanted, quiet rain, waves or a warm tone made in code. It needs a speaking voice
  (`ARTY_SPEECH_ADDRESS`) and the download link is kept for 24 hours like any file Arty makes.
- **Meeting notes, only when you ask** - an app can listen to a meeting and Arty keeps a transcript, a short summary and
  the action items in your notes and tasks. The audio is dropped as soon as it is written down. It starts only after you
  confirm that everyone agreed, every time. Ask later: "what did I promise in Tuesday's meeting?" The server part is
  ready; the apps don't have the button yet. See [Meeting notes](API.md#meeting-notes).
- **Quick first words when you talk to it** - an app that speaks can ask for a short first sentence within about a
  second, such as "Let me check your calendar.", while the full reply is still being written. Only short everyday
  requests get one. It never promises anything, and any other message is met with quiet until the real reply starts.
  See `arty_quick_first` in the [API](API.md).
- **Honest while it is busy** - when a spoken request takes long, an app can have Arty say how far it has really got
  ("I've read two of the pages and I'm on the third.") instead of going silent. It says when a step failed or is slow,
  never guesses how long is left, and after a message that may need care it only says it is still there. See
  `arty_busy_voice` in the [API](API.md).
- **"Hey Arty" on the phone** - off by default, Android only. The phone listens for the name by itself, on the phone, and then starts the same voice
  request as the microphone button. A notification with **Stop listening** shows while it listens; without it Arty doesn't listen ([details](../apps/android/README.md#hey-arty)).
- **Only my voice** - off by default. Teach the room assistant or Arty Desktop your voice with five sentences and it follows only that
  voice, for the wake word, requests and talking over it. When it is not sure it asks again. A plain "stop" works for
  everyone, and someone in danger still gets the help reply. It needs an optional speaker model that you fetch: the one that ships with Arty can't tell people apart, so
  the switch stays off with it. A voice is never proof, and risky steps then need your OK in an app. See
  [Only the taught voice](../voice/README.md#only-the-taught-voice-off-unless-asked-for).
- **Talking at the same time** - an experiment, off by default, and in its first trial worse than the normal voice: a voice that listens and
  talks at once, for small talk only. Whatever needs doing goes to the normal voice. It needs a graphics card with 13,000 MB free. See
  [talking at the same time](talking-at-the-same-time.md).
- **Skills learned from experience** - when a job with several steps goes well, Arty offers once to keep how it did it
  and uses it as a suggestion next time. Private details are left out, every step has a check, and a skill never
  skips an OK. See [using Arty](using-arty.md).
- **Plugins** - off by default, under **More > Plugins** on the iPhone. Add tools and skills somebody else made from a file. A card shows in
  plain words what a plugin may do before anything is installed, its tools run in the code sandbox with only that, and
  removing it takes away everything it added. Without the code runner their tools don't run, and the other apps have no
  plugin page. See [plugins](plugins.md).
- **Search past chats** - "when did we talk about roses?" finds the date, the chat and the words.
- **Safe browsing** - logins, CAPTCHAs and bot checks are reported back to you, never got around.
- **Everywhere** - desktop app, Android, iPhone and Quest (beta: your own virtual reality AI), voice, Telegram, Discord and WhatsApp (off until you set it up), all sharing one memory.
- **Guests on WhatsApp** - a stranger who writes to Arty's number gets a short code and nothing else. Nothing they write is
  read or kept until you allow that code; then they can chat with the limits of a group member: no tools, none of your memory.
- **Group memory** - off by default in Telegram and Discord groups. Switched on with `/groupmemory`, Arty keeps for
  each person there, in that group only, what to call them, how they like replies, and everyday likes, dislikes and games
  from its own list of words. A job, a town, studies, pets or a hobby is kept only when the person says "remember that
  I ...", and private things are refused. It never mixes in your memory or anyone else's, lets each person see it, have it
  forgotten or opt out, and stops when you leave the group ([the exact rule](API.md#memory-and-history)).
- **Groups never hear private things** - whatever is asked in a Telegram or Discord group, by you too, is answered without any
  tools and without your memory, past chats, calendar, mail, notes, files or home, whether group memory is on or not. A finished
  answer is posted only where it was asked and only while that group stayed open; otherwise you are told in private, without the answer.
- **Works with [starfire.ai](https://github.com/drew-codes-things/starfire.ai)** - add Arty to starfire as an
  OpenAI-compatible provider and chat with it in the browser, next to the plain models on your engine.
  starfire.ai is getting its own update too: a cleaner look with every control styled in both themes, and
  the layout and features of the big chat apps (chat history in a sidebar, a Stop button, copy, edit and
  regenerate on messages, code blocks with a Copy button, renaming and searching chats, tabbed settings and
  keyboard shortcuts).
