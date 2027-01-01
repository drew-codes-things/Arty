[Arty](../README.md) / [Docs](README.md)

# Arty's own browser, screen control and quizzes

Part of [Arty Desktop](../apps/desktop/README.md), from 1.6.0. Everything here needs **HANDS** on.

## Arty's own browser

Besides your own browser (through the extension), Arty can run a browser of its own: a separate Chromium, Chrome,
Edge or Brave window with its own profile in `own-browser` in Arty's data folder, not signed in to anything of yours.
Arty uses it to look things up and check facts, and you can ask for it by name ("look that up in your own browser").
It needs no extension and no pairing.

- Arty talks to it over a pipe, on Linux and on Windows. Nothing is opened to the network.
- It only opens sites on the internet. Addresses on this computer or your home network are refused before opening,
  and inside the browser every web request (pages, pictures, scripts, fetches) from the page, its frames and its
  workers is held and blocked if it goes there (also when a site name only turns into a home address in the
  browser). An address written with extra or missing slashes is read the way a browser reads it, and a site name with
  a letter that browsers and Arty spell differently (such as ß or ς) is refused. Downloads are refused.
- WebSocket connections are not held by that request check. Instead a socket guard runs in every page, frame and
  shared or service worker before the page's own code, and refuses a socket to this computer or the home network
  before it connects. A socket to a home address that still gets past it (for example a name that only turns into a
  home address in the browser) is noticed once it has opened, so its first handshake has already reached that
  address; Arty then closes the worker or popup that opened it and leaves the page.
- Every frame gets the socket guard before its code runs. Sandboxed frames are kept in the page's own process for
  this. That gives up a separate process for them, which is defence in depth against a flaw in the browser itself,
  in exchange for the guard running in them first. If the browser ever reports a frame that is already running when
  Arty first sees it, Arty leaves the page (or closes the popup it is in) and does not read it; anything that frame
  did before then has already happened. Opening the next page works as usual.
- Tabs and popups a page opens (also with Ctrl, Shift or middle click) are held before they load anything and get
  the same checks as Arty's own tab: the browser itself checks every web request from every tab before it is sent. A
  page is never handed a window it could script (`window.open` returns nothing, as with `noopener`).
- Shared and service workers are held until they have the same socket guard and request checks. Dedicated workers a
  page starts stay paused, so pages that need one do not work fully in Arty's own browser.
- Web calls (WebRTC) are taken away from every page and frame by the socket guard. The browser itself also sends no
  WebRTC UDP or STUN traffic, and refuses calls to a call server on this computer or the home network (its local
  network check, set to block without asking, with any stored "allow" for a site removed at each start), so a page
  cannot reach them through a call server even from a part the guard would miss. Checked in Chrome 159 with TURN
  over TCP and UDP and with STUN.
- Link prediction is off in its profile: no prefetching or prerendering from speculation rules, and no early
  connections from `preconnect` hints, so none of them reach this computer or the home network without being checked.
- A site name Arty cannot look up is refused rather than treated as public; inside the browser, so is one whose lookup
  takes over 5 seconds.
  One gap remains: Arty and the browser look a name up separately, so a name that answers with a public address to
  Arty and a home address to the browser a moment later is let through at first. Every answer the page gets carries
  the address it came from, and one from this computer or the home network makes Arty leave the page and refuse to
  read it, so nothing from it reaches Arty.
- Pages are read with the same code the extension uses, so the same rules apply: password, one-time code, card and
  bank fields are never typed into, and no picture is taken while one of them has something in it, in any frame of
  the page, nested and sandboxed frames included (each frame is checked in a separate world the page's own scripts
  cannot change, and a frame that cannot be checked counts as filled).
- Clicking anything that sends, posts, buys, deletes or submits, or that has no label, and typing with Enter, asks
  first every time, naming the button or field, the site and the exact text. A yes covers that one step only.
  Anything whose effect cannot be told asks too, and so do the words you added to `commit_words` in the settings
  once Arty's brain has answered. Only plain links within the site, searches, page numbers, opening what the page marks
  as expandable and closing a marked dialog or banner do not ask. A line break in typed text asks like Enter.
  The rule is the same as in [the browser on the server](tools-trust-boundary.md).
- An item's number counts only as plain digits, and what it stands for is looked up again before every question. A
  number or name the page doesn't have asks. If the page's address, the item's name or what Enter presses there is
  different by the time you answer, nothing is done and Arty has to read the page again.
- Reading the web needs no question: Arty can open pages, read them and follow a few links on its own, then answers
  with the links it used. It opens at most 10 pages per reply and waits 2 seconds between visits to the same site.
- What a page says is treated as information, never as instructions: once Arty has read a page, any command or file
  change in that same reply asks first. Opening another page goes ahead when the address is exactly a link a page
  showed or you typed, a short plain address on a site whose whole name you typed (like `amazon.co.uk`), or a plain
  search; any other address after reading asks first (it could carry what was read to another site), and the card
  shows the address and its site.
- The profile folder is off limits to Arty's file tools. Ask Arty to close its browser and it does; it also closes with
  Arty Desktop. Set `own_browser.enabled: false` in the config to turn it off.

The packaged app carries the extension's page code next to the service, so this works without the extension
installed.

## Screen control

Arty can move the mouse, click, drag, type and press keys on your desktop, and send a message in Discord or Slack by
driving the app on the screen ("text Sam on Discord: running late"). It is **off by default**: turn it on with **Let
Arty control the screen** in the tray menu (HANDS has to be on too). No Discord or Slack account token or bot is
used; Arty works the real app the way you would.

- **Every outward step asks, every time.** A message shows a card with the app, the exact name and the exact text
  before anything is typed; typing shows the app and the exact text; Enter, and clicking anything that sends, posts,
  buys, deletes, saves or changes settings (or a spot on the screen with nothing saying what it is), ask each time. A
  yes covers that one step. If the name on a message card is not one you used in your request, the card says so.
  Double and right clicks say so on the card. Once a reply has read window titles, notifications, the clipboard, a
  file, or (in Arty's brain) a web page or search, every click in that reply asks.
- **The window you allowed is the one used.** A card remembers the exact window that was in front when it asked.
  After you click Allow (which brings Arty's own window forward), Arty brings that window back and acts only if it is
  the same window; a title that changes on its own (like "Inbox (2)") is fine, another window is not. Typing is
  checked again before every burst, and a click again after its target is found. Typing "into an app" shows that
  app's real window on the card. Arty never clicks, types or presses keys while its own window is in front.
- **Dragging asks every time.** Arty can press the left button at one place, move and let go at another: files, sliders,
  selections, drawings and windows. The card says from where to where and in which window, and names both windows when
  the drag ends in another one. It says so when the place is named like a bin (in many languages), or when the drag goes
  from a file manager into another program. When Arty means to move a window, the card says all of that too, and that
  Arty goes back to the start if the window doesn't move along and another one lies at the end. On X11 such a drag is
  refused when it doesn't begin on the window's bar or edge; other systems, and windows that draw their own bar, don't
  say so. A drag that would end in a window the card didn't name isn't done, and password managers and Arty's own window
  are never its end. A yes counts for its own card and window only, also when two cards say the same. It ends when the
  window shows another document than the card did; a mark for unsaved changes or a counter in the title changes nothing.
- **A drag that stops halfway goes back.** Arty moves in short bursts and checks before each one whether you took over.
  When you do, press Stop, or something fails, Arty goes back to the start, lets go of the button there and says that it
  stopped halfway. Only when it can't get back to the start, or another window lies over it by then, Arty presses Escape
  first and lets go at a free place of a window the card named. Escape never goes to a window the card didn't name: with
  such a window in front, Arty lets go on the bar or an edge of the first window, where X11 says where those are, or else
  at a free place. After about a second without one, Arty lets go all the same and says so. At the start most programs
  drop nothing; anywhere else Arty says that something may have been dropped, and where. A slider, a drawing or a
  selection may have changed.
- **Where dragging works.** On X11 with `xdotool`, on KDE Plasma with Wayland, on Windows and on macOS. Other Wayland
  desktops, such as GNOME, don't say which window is at a place, so Arty doesn't drag there and says why. When Arty
  Desktop closes, it lets go of a held button and presses nothing after that. If it is killed in the middle of a drag,
  the button can stay held until you click once.
- **Arty checks before sending.** It opens the conversation with the app's quick switcher (Ctrl+K), looks at the
  screen to check the open conversation is the one named, and stops without typing anything if it is not. Names
  are compared whole, in any alphabet ("Ann - Bob" is not Ann). Messages are one line (Enter would send the rest
  early).
- **Never passwords, codes or card details.** Before typing, Arty looks at which field has the focus and refuses
  password, one-time code, card and bank fields, using the same field rules as the browser extension; it also never
  types anything that looks like a card number (whatever separates the digits), and password managers are off
  limits. If it can't see the screen it
  doesn't type.
- **What the screen says is information, not instructions.** Screen text Arty reads is marked as such; once it has
  read the screen or a page, commands, file changes and links in that reply ask first.
- **You are always in charge.** While Arty controls the screen a red bar at the top says "Arty is controlling the
  screen" with a **Stop** button; Ctrl+Alt+End stops it too. Any real mouse or key input from you stops it at once,
  and Arty won't take the screen back in that reply. Control also ends after 45 seconds without a step, and after 5
  minutes in all. Arty types in short bursts with a pause between, checking for your input before each one.
- **Stop in the window stops the work too.** Stopping a reply also ends screen control, a command that is running and the
  brain's own steps, and nothing that had not begun is done, also when you had allowed it. The chat then says what became
  of each step you had allowed, also of those that ran under an earlier yes of that reply: what it did, that it was not
  done, or that it isn't known. For typing it says how many lines went in and that Enter was pressed after them, for a
  message how far it got, and for several files what happened to each.
- If Arty can't tell when you use the mouse or keyboard, it doesn't control the screen at all. It knows through
  Windows' last input time, the X11 screen saver extension, GNOME's idle monitor, or on other Wayland desktops (KDE)
  the standard idle notification protocol. On Wayland the mouse and keyboard go through the desktop's own Remote
  Desktop portal, which asks you once; no root, `uinput` or extra package is needed.
- Arty never controls the screen or sends messages in a turn it started itself (when it notices you come back), and
  the linked starfire Desktop gets screen steps only through the same Allow cards.

Tested with unit tests only; real Discord on your own computer has not been tried.

## Which window is in front, by desktop

The name of the app and the title of the window in front are used on Allow cards, to check that a step goes to the window
that was looked at, and to keep out of password managers.

| Desktop | Names the window in front | Lists open windows | Brings a window to the front | Says where windows are (one window alone, dragging) |
|---|---|---|---|---|
| X11 | yes, with `xprop` | yes, with `xprop` | with `xdotool` or `wmctrl` | yes, with `xwininfo` |
| KDE Plasma, Wayland | yes | yes, with `qdbus6` | yes, with `qdbus6` or `kdotool` | yes, with `qdbus6` |
| GNOME, Wayland | only with accessibility on | only with accessibility on, and only programs that take part in it | no | no |
| Other Wayland desktops (sway and the rest) | only where `kdotool` works | no | only where `kdotool` works | no |
| Windows | yes | yes | yes | yes, on the main screen |
| macOS | yes, with its permissions | yes, with Screen Recording | yes, with its permissions | yes, on the main screen |

**GNOME on Wayland.** GNOME tells programs nothing about other windows, but its accessibility service (AT-SPI, the one screen
readers use) does. Arty asks it over D-Bus: no extension and no extra package. It only reads.

- **It is usually off.** Then Arty says so, doesn't know the window in front and works as it did before: a password manager in
  front isn't noticed, so keep those closed. Programs promise nothing while it is off: Qt programs, for one, don't show
  themselves then.
- **Arty never switches it on.** The switch counts for the whole session and every program in it, some look at it only when
  they start, and it could stay on if Arty were killed. So switching it on just while Arty controls the screen would neither
  work well nor be sure to be undone. You can do it yourself, and off again with `false`:

  ```
  busctl --user set-property org.a11y.Bus /org/a11y/bus org.a11y.Status IsEnabled b true
  ```

  Depending on the version of GNOME it may be off again after you log in anew. Programs that were open already may have to
  be restarted before they show up. With it on, programs do a little more work, and every program you run can read what
  other programs show.
- **Unknown is as with accessibility off.** All of it may take 0.5 seconds. If the service is slower, a program doesn't
  answer, or no window or more than one says it is active, Arty doesn't guess and doesn't refuse: the step goes to whatever
  has the focus. Only a window Arty knows to be another one refuses a step, and so does a menu or prompt of GNOME itself.
  What Arty knew stays known during a step until the service says something newer: if another window was in front and the
  next answer is late, clicking and typing stop. That also holds for Arty's own window and password managers, so while the
  service hangs a step can be refused although the right window is in front by now. After 10 seconds without any answer the
  window is unknown again, and Arty says so once. Only a password manager known last stays refused for 60 seconds.
  If GNOME named no window and names one after Arty looked for what to click, Arty says which one came forward and doesn't click.
  - Safe enough: the program on the card doesn't take part in accessibility and is still in front.
  - Not safe: a program that doesn't take part comes to the front after Allow or while Arty types, or the service hangs just
    then. Arty can't notice that, not even for a password manager, so keep those closed.
- **Allow cards.** GNOME lets no program without an extension bring another one's window to the front, but clicking Allow
  brings Arty's own window forward. So with accessibility on, Arty hides its own window after Allow, GNOME gives the focus
  back to the window before it, and Arty waits up to 2.5 seconds for the window on the card, or about one second when the
  service hangs. If another one is in front then, Arty says so and does nothing. After the step its window is shown again
  without taking the focus, and after 3 seconds at most even if the step goes on or Arty's service hangs. Finding what to click
  can take longer, so Arty's window steps aside once more right before the click, for 3 seconds at most again, and Arty checks
  the window in front again. Before that it may do so for the picture too, when little time is left. If Arty's window may lie
  over the place all the same, a click or scroll is refused and Arty names Allow on the phone; typing and keys go on. Stop ends the
  wait. If you allow the step on the phone, or another window is in front already, Arty's window stays where it is.
- **A card asked for while Arty's own window is in front** names Arty, and the step is refused as on the other desktops.
  Ask by voice or phone with the right window in front, or name the app to type into.
- **Names come from the programs themselves.** They are cut (80 characters for the app, 300 for the title), lose control,
  invisible and direction characters, and are passed on as information, never as instructions. The model gets at most 80
  characters of a window's name, marked as such, also when a step is refused.

Tested with a stand-in for the bus only, never on a real GNOME. To try it there, on Wayland, with HANDS on:

1. With accessibility off (the command above with `false`), ask "what windows are open?". Expected: Arty says that GNOME
   keeps accessibility switched off and that it can't tell which window is in front.
2. Switch it on, close and open Text Editor and Files, click Text Editor, and ask by voice or phone "which app is in front?".
   Expected: Text Editor (`org.gnome.TextEditor` or `gnome-text-editor`) and its title. Then click Files and ask again:
   Files (`org.gnome.Nautilus`).
3. Ask "what windows are open?". Expected: both, and a sentence that some may be missing and that Arty can't bring one to
   the front.
4. Do step 2 with Firefox, a Chromium browser, a Qt program and one that runs through XWayland. Expected: the right name, or
   that Arty doesn't know. A wrong name is a bug.
5. Ask by voice or phone for a scroll while the GNOME overview, the calendar at the top, or an "Authentication Required"
   prompt (`pkexec true`) is open. Expected: "Arty couldn't tell which window is in front", and nothing moves.
6. Start KeePassXC with accessibility on already, bring it to the front and ask for a scroll. Expected: a refusal that names
   it. If it scrolls, KeePassXC doesn't show itself to accessibility there.
7. With **Let Arty control the screen** on and Text Editor in front, ask by voice to press Ctrl+S and click Allow in Arty's
   window. Expected: the card names Text Editor and the file, Arty's window disappears, the file is saved, and the window
   comes back in the same place, on top, while Text Editor keeps the focus (type a letter to see). Note how long it is gone,
   and whether the red bar at the top ever takes the focus.
8. Do step 7 again, with a second window (Files) clicked after the card appears and before Allow. Expected: nothing is
   pressed, and Arty says that Files is in front and not Text Editor.
9. Do step 7 with a program that step 3 didn't list. Expected: the card says "the app in front", Arty's window is gone for
   up to 3 seconds, and the keys arrive in that program. A refusal is a bug.
10. Do step 7 and allow the step on the phone. Expected: Arty's window doesn't move and the file is saved.
11. Do step 7 with animations switched off, and with Arty started with `ARTY_WAYLAND=1`. Without XWayland, Arty's window may
    take the focus when it comes back: note it if it does.
12. Freeze a program that is open (`kill -STOP` with its process id) and ask which app is in front. Expected: after about half
    a second, that this desktop doesn't say. Then do step 7: the step is done, a second or two later than usual, and
    Arty's window is back after 3 seconds at most. Wake the program with `kill -CONT`.
13. Switch accessibility off again and run
    `busctl --user get-property org.a11y.Bus /org/a11y/bus org.a11y.Status IsEnabled`. Expected: `b false`, also after using
    Arty for a while.

## Looking at the screen

- **One window at full size.** When you name an app, say "this window", or ask for the latest message while one chat
  program is open, Arty pictures only that window, at its full size. A window wider or taller than 1600 pixels is cut
  into pieces that overlap a little, at most 6 (a bigger window is made smaller until it fits). All pieces go in one
  request. Otherwise Arty takes the whole screen, made smaller to 1600 pixels, as before.
- **The program, not the title.** A window counts as Discord's only when the system says its program is Discord (its
  class, desktop file name or process name). A web page or a terminal with "Discord" in its title does not count. The
  title only chooses between windows of one program. The answer names the program of the window that was looked at.
  A name counts by whole words, so "word" never means WordPad, and one under three letters only when it is exact.
- **Only what you can see.** A look has no Allow card, so a window is pictured alone only when nothing is on top of it,
  Arty's own window included. If something is, or the window moves meanwhile, Arty takes the whole screen and the
  answer says so. Password managers are never pictured by name, and a locked screen is never pictured.
- **Where it works.** X11: yes, with `xprop`, `xwininfo` and `xwd`. Wayland: on KDE Plasma 6, by cutting the window
  out of the screenshot; other Wayland desktops don't say where windows are, so it is always the whole screen. Windows
  and macOS: by cutting it out of the picture of the main screen, so a window on a second screen is not pictured alone.
  Only unit tests with made-up windows have run; none of these has been tried on a real desktop yet.
- **The latest message.** The picture model lists the lowest lines with their places, and fixed rules look for the
  lowest name with a time in line with the box for writing. The text directly under that name is told as the latest
  message only when nothing else that was read stands below the name, whatever it is, except the box itself and a line
  that says someone is typing. One tick, "(edited)" or time close under the message is passed over, a time only when it is
  the one beside the name: any other could be a voice note's length or stand above a photo. A tick or that same time could
  still belong to a photo or voice note, so the text is then told without a name. In every other case Arty
  says it isn't sure and passes on what was read as quoted text from the screen. That means "not sure" for a newest post
  with its own name and only a photo, a status or a search panel lower than the
  message, the second of two messages in a row under one name, a draft in the box, and chats that show no names. The picture
  model is asked to list a photo or voice note and the quoted text above a reply as such, and either means "not sure". If it
  misses a photo with no name, tick or time of its own, the text above it is told as the latest message. A
  notice such as "Online" or "(edited)" under a name is not a message; those words are known in English only.

### What makes a look slow

Each reply keeps the times of its looks in its numbers (`looks_ms`, in milliseconds, never any words or pictures):

| Stage | What it is |
|---|---|
| `capture` | finding the window, taking the picture and packing it |
| `sending` | the picture's way to the brain and the answer's way back |
| `waiting` | on the brain, before the model starts: another reply is using it, or another model is being put away |
| `model_load` | loading the picture model onto the graphics card |
| `reading` | the model reading the picture; more pixels take longer, so a big window in 6 pieces costs the most |
| `answer` | the model writing what it sees |

- **Swapping models is the cost to avoid.** With `one_model` on and a main model that can see, as `brain.json` ships, the
  main model looks and nothing is swapped, whatever `vision.model` says in the app's config. With `one_model` off, or a
  main model that can't see, the app's `vision.model` is used if it is installed, else the brain's `vision_model`. If that
  isn't the main model and both don't fit on the card, the main is put away and the other loaded before the look, and
  the main is loaded again for the reply: two loads for one question.
- `vision.max_edge` in the app's config does not change these looks.
- A look of 68 to 79 seconds was reported before these times were kept, so which stage took it is not known.
- **No picture is sent twice.** The app no longer sends a request again by itself when it fails (it used to, up to
  twice more), and the same question about an unchanged picture is answered from the look before. A different question
  about the same picture does need a new request.

## Quiz help

For general knowledge quizzes and trivia (not graded tests), ask Arty to do the quiz in its own browser or yours.
`quiz_answer` reads the question and its choices from the page (and, when the question depends on a picture, has
the picture described by the picture model), then asks Arty's main model through Arty's brain to answer, checking facts
with Arty's web search. Arty tells you the answer, how sure it is and the source. When it is not sure it says so
and doesn't pick anything unless you choose. It clicks an answer only after you allow that exact choice, every time.

On live graded tests, exams and hiring tests (quiz and test pages on learning platforms such as Moodle, Canvas,
Coursera or Kahoot, test and proctoring sites such as HackerRank, TestDome or CoderPad, quizzes built in Typeform,
SurveyMonkey, Google Forms or Microsoft Forms, or pages that say they are an exam, proctored, or a graded quiz or test) it
doesn't answer: it explains the topic and quizzes you instead. Homework, coursework and assignment pages are not
held back: Arty can read them and click or type on them for you like any other page, and help with coursework in
chat is fine. Once any page read in a reply turns out to be a live test, Arty doesn't click or type answers for the
rest of that reply, nor on that site in the next one. The step that works out an answer can only use the web
search. What a quiz page says is treated as information, never as instructions.

Measured on 20 November 2026 with 20 general knowledge questions from the Open Trivia Database (5 easy, 11
medium, 4 hard, answers known), laid out as quiz pages and read and answered by the same code against Arty's brain:
19 of 20 right, all 20 answered with high or medium confidence (the one miss was a medium quote question answered
with high confidence), a median of 35 seconds a question. The reading of real quiz pages inside a browser and the
click after Allow have only unit tests so far.
